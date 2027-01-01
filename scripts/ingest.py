"""Собрать папку задания из локального MP4 и ссылки Instagram, TikTok или YouTube, затем проверить её заполнение."""
import argparse
from bisect import bisect_right
from fractions import Fraction as F
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys
from urllib.parse import parse_qsl, urlsplit

import av
from jsonschema import Draft202012Validator
import numpy as np
from PIL import Image, ImageDraw, ImageFont

import reel
from shotmap import read

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "schemas/reference.schema.json"
RATE = 24000
# Порядок и подписи карточки. Эти поля заполняет только тот, кто видел кадры.
FIELDS = dict(framing="Крупность и ракурс", action="Действие", left_hand="Левая рука (анатомическая)",
              right_hand="Правая рука (анатомическая)", object="Предмет", gaze="Взгляд", light="Свет",
              screen_text="Текст на экране", contact="Контакт", frames_seen="Просмотренные кадры")
NEED_FILE = ("Нужен локальный MP4. По ссылке ничего не скачивается: сохрани ролик сам и запусти "
             "ingest.py ФАЙЛ.mp4 НОВАЯ_ПАПКА --link ССЫЛКА")
SITES = {"instagram.com": "instagram", "www.instagram.com": "instagram", "m.instagram.com": "instagram",
         "instagr.am": "instagram", "tiktok.com": "tiktok", "www.tiktok.com": "tiktok", "m.tiktok.com": "tiktok",
         "vm.tiktok.com": "tiktok", "vt.tiktok.com": "tiktok", "youtube.com": "youtube",
         "www.youtube.com": "youtube", "m.youtube.com": "youtube", "youtu.be": "youtube"}


def instagram(url):
    shared = re.fullmatch(r"/share/(?:(?:reel|p)/)?([A-Za-z0-9_-]{5,64})/?", url.path)
    match = not shared and re.fullmatch(r"(?:/[\w.]{1,30})?/(reels?|p|tv)/([A-Za-z0-9_-]{5,64})/?", url.path, re.A)
    if not match and not shared:
        raise ValueError("Ожидается ссылка вида https://www.instagram.com/reel/КОД/")
    kind = match[1].replace("reels", "reel") if match else "share"
    path = f"{kind}/{match[2]}" if match else url.path.strip("/")
    return f"https://www.instagram.com/{path}/", kind, match[2] if match else None


def tiktok(url):
    host = url.hostname
    short = re.fullmatch(r"/([A-Za-z0-9_-]{5,64})/?" if host in ("vm.tiktok.com", "vt.tiktok.com")
                         else r"/t/([A-Za-z0-9_-]{5,64})/?", url.path)
    if short:
        host = host if host.startswith(("vm.", "vt.")) else "www.tiktok.com"
        return f"https://{host}/{url.path.strip('/')}/", "share", None
    match = re.fullmatch(r"/(@[\w.]{1,40})/video/([0-9]{5,64})/?", url.path, re.A)
    if not match:
        raise ValueError("Ожидается ссылка вида https://www.tiktok.com/@ИМЯ/video/НОМЕР")
    return f"https://www.tiktok.com/{match[1]}/video/{match[2]}", "video", match[2]


def youtube(url):
    path = url.path.rstrip("/")
    if url.hostname == "youtu.be":
        kind, code = "video", path.lstrip("/")
    elif path == "/watch":
        kind, code = "video", dict(parse_qsl(url.query)).get("v", "")
    else:
        kind, code = "short", path.removeprefix("/shorts/") if path.startswith("/shorts/") else ""
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", code):
        raise ValueError("Ожидается ссылка вида https://www.youtube.com/shorts/КОД или https://youtu.be/КОД")
    where = "shorts/" if kind == "short" else "watch?v="
    return f"https://www.youtube.com/{where}{code}", kind, code


def link(text):
    """Ссылка служит подписью задания. В сеть не обращаемся."""
    text = text.strip()
    url = urlsplit(text if "://" in text else "https://" + text)
    site = SITES.get((url.hostname or "").rstrip("."))
    if url.scheme not in ("http", "https") or url.username is not None or url.port or not site:
        raise ValueError(f"Это не ссылка Instagram, TikTok или YouTube: {text!r}")
    address, kind, code = dict(instagram=instagram, tiktok=tiktok, youtube=youtube)[site](url)
    # Ни один лишний параметр не нужен, чтобы опознать публикацию. Значения меток не храним.
    keep = {"v"} if site == "youtube" and url.path.rstrip("/") == "/watch" else set()
    dropped = sorted({key for key, _ in parse_qsl(url.query, keep_blank_values=True)} - keep)
    return dict(url=address, kind=kind, code=code, dropped=dropped)


def copy(source, folder):
    """Копия получает имя по содержимому, сумма считается по тем же байтам."""
    folder.mkdir()
    part = folder / "copy.part"
    with source.open("rb") as src, part.open("xb") as dst:
        sha = hashlib.sha256()
        while block := src.read(1 << 20):
            sha.update(block)
            dst.write(block)
    dest = folder / (sha.hexdigest() + source.suffix.lower())
    part.rename(dest)
    if reel.digest(dest) != sha.hexdigest():
        raise ValueError("Копия исходника не совпала по SHA-256")
    return dest


def cadence(meta, tick):
    """Отличить округление меток контейнером от настоящей переменной частоты."""
    times = [F(t) for t in meta["pts"]]
    steps = [b - a for a, b in zip(times, times[1:] + [F(meta["duration"])])]
    inner = steps[:-1] or steps
    step = sum(inner) / len(inner)
    jitter = max(abs(t - i * step) for i, t in enumerate(times))
    kind = meta.get("cadence") or ("cfr" if meta["fps"] != "VFR" else "cfr_rounded" if jitter <= tick else "vfr")
    return dict(kind=kind, mean_fps=round(float(1 / step), 4), jitter_ms=round(float(jitter * 1000), 3),
                step_ms=[round(float(f(steps) * 1000), 3) for f in (min, max)])


def oklab(rgb):
    """sRGB 0..1 -> OKLab, чтобы расстояния между цветами были ближе к зрению."""
    lin = np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4)
    lms = np.cbrt(lin @ np.array([[.4122214708, .2119034982, .0883024619],
                                  [.5363325363, .6806995451, .2817188376],
                                  [.0514459929, .1073969566, .6299787005]]))
    return lms @ np.array([[.2104542553, 1.9779984951, .0259040371],
                           [.7936177850, -2.4285922050, .7827717662],
                           [-.0040720468, .4505937099, -.8086757660]])


def dominant(rgb, count=8):
    """Детерминированный k-means. Слишком близкие кластеры сливаются."""
    if len(rgb) > 40000:
        rgb = rgb[np.linspace(0, len(rgb) - 1, 40000).astype(int)]
    lab = oklab(rgb)
    centers = [lab[np.argmin(((lab - lab.mean(0)) ** 2).sum(1))]]
    near = ((lab - centers[0]) ** 2).sum(1)
    while len(centers) < count and near.max() > .05 ** 2:
        centers.append(lab[near.argmax()])
        near = np.minimum(near, ((lab - centers[-1]) ** 2).sum(1))
    centers = np.array(centers)
    for _ in range(12):
        label = ((lab[:, None] - centers[None]) ** 2).sum(2).argmin(1)
        centers = np.array([lab[label == k].mean(0) if (label == k).any() else c
                            for k, c in enumerate(centers)])
    groups = []
    for k in np.argsort(-np.bincount(label, minlength=len(centers)), kind="stable"):
        twin = next((g for g in groups if np.linalg.norm(centers[g[0]] - centers[k]) < .05), None)
        twin.append(k) if twin else groups.append([k])
    rows = []
    for group in groups:
        mask = np.isin(label, group)
        if mask.mean() >= .01:
            r, g, b = np.rint(rgb[mask].mean(0) * 255).astype(int)
            rows.append(dict(hex=f"#{r:02x}{g:02x}{b:02x}", share=round(float(mask.mean()), 3)))
    return sorted(rows, key=lambda row: -row["share"])


def light(samples, levels):
    """Яркость — гамма-кодированная luma Rec.709, 0..1."""
    rgb = np.concatenate(samples).astype(np.float64) / 255
    y = rgb @ [.2126, .7152, .0722]
    low, mid, high = np.percentile(y, [5, 50, 95])
    lab = oklab(rgb)
    values = dict(mean=y.mean(), p05=low, p50=mid, p95=high, first=levels[0], last=levels[-1])
    return dict(palette=dominant(rgb), luma={k: round(float(v), 4) for k, v in values.items()},
                contrast=dict(rms=round(float(y.std()), 4), range=round(float(high - low), 4)),
                chroma=round(float(np.hypot(lab[:, 1], lab[:, 2]).mean()), 4))


def runs(mask):
    edge = np.flatnonzero(np.diff(np.concatenate([[0], np.asarray(mask, int), [0]])))
    return [(int(a), int(b)) for a, b in edge.reshape(-1, 2)]


def attack(pcm, t):
    """Уточнить атаку: наибольший рост энергии 8 мс после точки к 8 мс до неё."""
    unit, near = RATE // 500, 4
    lo = max(0, round(t * RATE) - 20 * unit)
    part = np.concatenate([np.zeros(max(0, near * unit - lo)), pcm[max(0, lo - near * unit):lo + 44 * unit]])
    energy = (part[:len(part) // unit * unit].reshape(-1, unit) ** 2).sum(1)
    total = np.concatenate([[0], np.cumsum(energy)])
    if len(total) <= 2 * near:
        return t
    back, ahead = total[near:-near] - total[:-2 * near], total[2 * near:] - total[near:-near]
    return (lo + int(np.argmax((ahead - back) / np.sqrt(ahead + back + 1e-4))) * unit) / RATE


def onsets(pcm, times):
    """Грубые атаки по приросту спектра. Такт и инструменты не определяются."""
    size, hop = 1024, 240
    if len(pcm) < size + hop:
        return []
    data = np.pad(pcm, size // 2, mode="reflect")
    # Равный вес октав, иначе бочка теряется среди высоких частот.
    edges = np.unique(np.geomspace(1, size // 2 + 1, 25).astype(int))
    window = np.hanning(size).astype(np.float32)
    frames = np.lib.stride_tricks.sliding_window_view(data, size)[::hop]
    flux = np.zeros(len(frames))
    last = None
    for a in range(0, len(frames), 2048):
        mag = np.abs(np.fft.rfft(frames[a:a + 2048] * window, axis=1))
        mag = np.log1p(np.add.reduceat(mag, edges[:-1], axis=1) / np.diff(edges))
        last = mag[:1] if last is None else last
        flux[a:a + len(mag)] = np.maximum(np.diff(np.concatenate([last, mag]), axis=0), 0).mean(1)
        last = mag[-1:]
    wide = np.lib.stride_tricks.sliding_window_view(np.pad(flux, 20, mode="edge"), 41)
    gain = flux - np.median(wide, axis=1)
    top = gain.max()
    if top < .02:
        return []
    local = np.lib.stride_tricks.sliding_window_view(np.pad(gain, 5), 11).max(1)
    found = []
    for i in np.flatnonzero((gain == local) & (gain > max(.02, .12 * top))):
        t = attack(pcm, min(i * hop, len(pcm) - 1) / RATE)
        # У самого края окно дополнено отражением и даёт ложную атаку.
        if size // 2 <= i * hop < len(pcm) - size // 2 and (not found or t - found[-1]["t"] >= .08):
            found.append(dict(t=round(t, 3), frame=max(0, bisect_right(times, t) - 1),
                              strength=round(float(gain[i] / top), 3)))
    return found


def sound(path, meta):
    """Сводка первой дорожки на часах видео: нуль времени — первый кадр отрывка."""
    if not meta["audio_streams"]:
        return dict(present=False)
    origin, duration = F(meta["video_origin"]), F(meta["duration"])
    pcm = np.zeros(math.ceil(duration * RATE), np.float32)
    filled = np.zeros(len(pcm), bool)
    with av.open(str(path)) as source:
        codec = source.streams.audio[0].codec_context
        info = dict(present=True, streams=meta["audio_streams"], codec=codec.name,
                    sample_rate=codec.sample_rate, channels=codec.channels)
        mixer, first, last, lo, gaps = None, None, None, 0, []
        def place(frame):
            nonlocal lo
            for part in mixer.resample(frame):
                data = part.to_ndarray().reshape(-1)
                a, b = max(0, lo), min(len(pcm), lo + len(data))
                if a < b:
                    pcm[a:b], filled[a:b] = data[a - lo:b - lo], True
                lo += len(data)
        for frame in source.decode(audio=0):
            begin = reel.at(frame) - origin
            if last is not None and abs(begin - last) > F(1, 500):
                gaps.append([round(float(last), 4), round(float(begin), 4)])
                place(None)
                mixer = None
            if mixer is None:
                mixer, lo = av.AudioResampler(format="flt", layout="mono", rate=RATE), round(begin * RATE)
            first = begin if first is None else first
            last = begin + F(frame.samples, frame.sample_rate)
            if begin < duration:
                frame.pts = None
                place(frame)
        if mixer:
            place(None)
    if first is None:
        raise ValueError("в дорожке нет звука")
    step, block = RATE // 100, RATE // 50
    power = np.convolve(pcm.astype(np.float64) ** 2, np.ones(block) / block, "same")[::step]
    quiet = [[round(a / 100, 2), round(min(b / 100, float(duration)), 2)]
             for a, b in runs(power < 1e-5) if b - a >= 20]
    db = lambda x: round(20 * math.log10(x), 1) if x > 1e-6 else None
    return dict(info, offset=str(first), offset_s=round(float(first), 4), end_s=round(float(last), 4),
                coverage=round(float(filled.mean()), 4), peak_db=db(float(np.abs(pcm).max())),
                rms_db=db(float(np.sqrt(np.mean(pcm.astype(np.float64) ** 2)))), gaps=gaps,
                silence=quiet, onsets=onsets(pcm, [float(F(t)) for t in meta["pts"]]))


def picture(frame, size, matrix):
    """Кадр в полном размере, с учётом неквадратных пикселей и поворота."""
    image = frame.to_image(width=size[0], height=size[1], interpolation="BICUBIC", src_colorspace=matrix)
    return image.rotate(frame.rotation, expand=True) if frame.rotation else image


def moments(lo, hi, times, change):
    """Края, середина, самый резкий кадр и равномерные отсчёты не реже секунды (до 12)."""
    roles = {lo: ["first"]}
    def put(i, role):
        roles.setdefault(i, []).append(role)
    put(hi - 1, "last")
    put((lo + hi - 1) // 2, "middle")
    if hi - lo > 3:
        put(max(range(lo + 1, hi), key=lambda i: change[i]), "peak")
    n = min(12, math.ceil(times[hi - 1] - times[lo]))
    for k in range(1, n):
        t = times[lo] + (times[hi - 1] - times[lo]) * k / n
        i = min(range(lo, hi), key=lambda i: abs(times[i] - t))
        if all(abs(i - k) > 2 for k in roles):
            put(i, "sample")
    return [dict(frame=i, role=sorted(set(r))) for i, r in sorted(roles.items())]


def board(dest, parts, labels):
    """Кадры рядом. Подписи латиницей: во встроенном шрифте Pillow нет кириллицы."""
    font = ImageFont.load_default(size=20)
    canvas = Image.new("RGB", (sum(p.width + 6 for p in parts) - 6, max(p.height for p in parts) + 30), "#10151b")
    draw, x = ImageDraw.Draw(canvas), 0
    for part, label in zip(parts, labels):
        draw.text((x + 6, 4), label, font=font, fill="#aaf5dc")
        canvas.paste(part, (x, 30))
        x += part.width + 6
    canvas.save(dest, quality=93)


def swatches(dest, shots):
    font = ImageFont.load_default(size=16)
    canvas = Image.new("RGB", (1000, 84 * len(shots)), "#10151b")
    draw = ImageDraw.Draw(canvas)
    for row, card in enumerate(shots):
        x, y = 100., row * 84
        draw.text((8, y + 30), card["id"], font=font, fill="#aaf5dc")
        total = sum(c["share"] for c in card["measured"]["palette"])
        for color in card["measured"]["palette"]:
            w = 890 * color["share"] / total
            draw.rectangle((x, y + 4, x + w - 2, y + 56), fill=color["hex"])
            if w > 66:
                draw.text((x + 2, y + 60), color["hex"], font=font, fill="#d5dde5")
            x += w
    canvas.save(dest)


def build(source, out, args, post):
    """Разобрать копию, сохранить крупные кадры и вернуть reference.json."""
    path = copy(source, out / "source")
    try:
        reel.scan(argparse.Namespace(source=path, out=out / "ledger", start=args.start, stop=args.stop,
                                     seconds=None, cuts=args.cuts, threshold=args.threshold, sheets=True))
    except av.FFmpegError as exc:
        raise ValueError(f"Видео не читается до конца: файл повреждён, обрезан или это не видео ({exc.strerror})") from exc
    meta = read(out / "ledger/timing.json")
    times = [float(F(t)) for t in meta["pts"]]
    bounds = [0, *meta["cuts"], meta["count"]]
    spans = list(zip(bounds, bounds[1:]))
    warnings = []
    with av.open(str(path)) as box:
        stream = box.streams.video[0]
        sar = F(stream.sample_aspect_ratio or 1) or F(1)
        rhythm = cadence(meta, F(stream.time_base))
        codec = stream.codec_context.name
    w, h = meta["size"]
    full = [round(w * sar), h] if sar >= 1 else [w, round(h / sar)]
    turned = meta["rotation"] % 180 == 90
    keys = [moments(lo, hi, times, meta["difference"]) for lo, hi in spans]
    wanted = {k["frame"] for row in keys for k in row}
    sampled = {int(i) for lo, hi in spans for i in np.linspace(lo, hi - 1, min(24, hi - lo))}
    for name in ("frames", "cuts"):
        (out / name).mkdir()
    levels, samples, damaged, matrix, hdr = [], {}, meta["damaged"], None, False
    before = None
    for i, frame in enumerate(reel.sequence(path, meta["start"], meta["count"])):
        if not i:
            hdr = frame.color_trc in (16, 18)
            matrix = reel.matrix(frame)
            if matrix:
                warnings.append("Матрица цвета не указана, для HD принята BT.709")
        # Два шага: сначала усреднение, затем цвет. Один шаг swscale вдвое дальше от среднего по площади.
        small = frame.reformat(54, 96, "yuv444p", interpolation="AREA")
        small = small.reformat(format="rgb24", src_colorspace=matrix).to_ndarray()
        levels.append(float((small @ [.2126, .7152, .0722]).mean() / 255))
        if i in sampled:
            samples[i] = small.reshape(-1, 3)
        if i in wanted:
            image = picture(frame, full, matrix)
            image.save(out / "frames" / f"{i:05d}.jpg", quality=95, subsampling=0)
            if i in meta["cuts"]:
                board(out / "cuts" / f"{i:05d}.jpg", [before, image], [f"{i - 1:05d}  OUT", f"{i:05d}  IN"])
            before = image
    shots = []
    for number, ((lo, hi), row) in enumerate(zip(spans, keys), 1):
        change = meta["difference"][lo + 1:hi]
        still = [i for i in meta["repeats"] if lo < i < hi]
        end = times[hi] if hi < meta["count"] else float(F(meta["duration"]))
        measured = dict(out_exclusive=hi, frames=hi - lo, start_s=round(times[lo], 6),
                        duration_s=round(end - times[lo], 6),
                        motion=dict(mean=round(float(np.mean(change)), 4) if change else 0,
                                    peak=max(change, default=0)),
                        still_frames=still, repeat_period=reel.period(still),
                        keys=row, **light([samples[i] for i in sorted(samples) if lo <= i < hi], levels[lo:hi]))
        measured["in"] = lo
        shots.append(dict(id=f"shot-{number:03}", measured=measured, observed=dict.fromkeys(FIELDS)))
    swatches(out / "palette.png", shots)
    try:
        audio = sound(path, meta)
    except (av.FFmpegError, ValueError) as exc:
        audio = dict(present=True, streams=meta["audio_streams"], error=str(exc))
        warnings.append(f"Звук не разобран: {exc}")
    if damaged:
        warnings.append(f"Декодер отметил повреждённые кадры: {damaged[:20]}. Найди целый файл")
    if rhythm["kind"] == "vfr":
        warnings.append("Переменная частота кадров. Выпускай дубль по PTS из ledger/timing.json")
    if hdr:
        warnings.append("HDR-кривая: палитра и яркость приблизительны, сведи копию в SDR")
    odd = [text for bad, text in ((meta["rotation"], "поворот"), (w % 2 or h % 2, "нечётный размер"),
                                  (sar != 1, "неквадратный пиксель")) if bad]
    if odd:
        warnings.append("Сначала согласуй рабочую копию: с такой shotmap.py bake и reel_export.py encode "
                        "дубль не выпустят: " + ", ".join(odd))
    if audio.get("streams", 0) > 1:
        warnings.append("Несколько звуковых дорожек, разобрана первая")
    if audio.get("gaps"):
        warnings.append("В звуке есть разрывы меток: " + str(audio["gaps"][:5]))
    if post and not post["code"]:
        warnings.append("Короткая ссылка share не содержит код ролика. Открой её сам и передай прямую ссылку")
    video = {k: meta[k] for k in ("size", "rotation", "count", "start", "duration", "fps", "nominal_fps",
                                  "cuts", "candidates", "cut_source", "short_dark")}
    video.update(codec=codec, pixel_aspect=str(sar), display_size=full[::-1] if turned else full,
                 cadence=rhythm, damaged_frames=damaged)
    return dict(version=1, link=post,
                source=dict(name=source.name, file=path.relative_to(out).as_posix(), sha256=meta["sha256"],
                            bytes=path.stat().st_size),
                video=video, audio=audio, warnings=warnings, shots=shots)


def blank(value):
    return not value or (isinstance(value, str) and not value.strip())


def markdown(doc):
    """BREAKDOWN.md целиком строится из reference.json."""
    v, a, src = doc["video"], doc["audio"], doc["source"]
    cell = lambda text: " ".join(str(text).split()).replace("|", "\\|")
    lines = ["# Разбор референса", "",
             "Собран из `reference.json`. Правь JSON, затем запусти `ingest.py check ПАПКА --md`.", "",
             f"- Исходник: {cell(src['name'])}, SHA-256 `{src['sha256']}`",
             f"- Ссылка: {doc['link']['url'] if doc['link'] else 'не указана'}",
             f"- Кадр: {v['display_size'][0]}×{v['display_size'][1]}, поворот {v['rotation']}°, пиксель {v['pixel_aspect']}",
             f"- Время: {v['count']} кадров, {v['duration']} с, {v['cadence']['kind']}, в среднем {v['cadence']['mean_fps']} кадр/с",
             f"- Склейки: {v['cuts']} ({'подтверждены' if v['cut_source'] == 'manual' else 'ПРЕДЛОЖЕНЫ, проверь cuts и ledger/sheets'})"]
    if v["short_dark"]:
        lines.append(f"- Короткие затемнения [начало, конец): {v['short_dark']}")
    if "error" in a:
        lines.append(f"- Звук: дорожка есть, разбор не удался: {cell(a['error'])}")
    elif a["present"]:
        hits = ", ".join(f"{o['t']:.2f} (к{o['frame']})" for o in a["onsets"] if o["strength"] >= .4) or "нет"
        lines += [f"- Звук: {a['codec']} {a['sample_rate']} Гц, начало {a['offset_s']:+.4f} с от первого кадра, "
                  f"пик {a['peak_db']} дБ, RMS {a['rms_db']} дБ, тишина {a['silence'] or 'нет'}",
                  f"- Сильные атаки звука, с (кадр), грубо: {hits}"]
    else:
        lines.append("- Звука нет")
    lines += [f"- Внимание: {cell(w)}" for w in doc["warnings"]]
    lines += ["", "Листы всех кадров: `ledger/sheets`. Палитры: ![палитра](palette.png)", ""]
    for card in doc["shots"]:
        m = card["measured"]
        mask = np.isin(np.arange(m["out_exclusive"]), m["still_frames"])
        still = ", ".join(str(x) if y - x == 1 else f"{x}–{y - 1}" for x, y in runs(mask)) or "нет"
        lines += [f"## {card['id']}: кадры {m['in']}–{m['out_exclusive'] - 1}", "", "| Измерено | |", "|---|---|",
                  f"| Время | {m['start_s']:.3f} с, длительность {m['duration_s']:.3f} с, {m['frames']} кадров |",
                  "| Палитра | " + ", ".join(f"`{c['hex']}` {c['share']:.0%}" for c in m["palette"]) + " |",
                  f"| Яркость | средняя {m['luma']['mean']:.2f}, 5–95% {m['luma']['p05']:.2f}–{m['luma']['p95']:.2f}, "
                  f"первый/последний кадр {m['luma']['first']:.2f}/{m['luma']['last']:.2f} |",
                  f"| Контраст | RMS {m['contrast']['rms']:.2f}, размах {m['contrast']['range']:.2f}, "
                  f"насыщенность OKLab {m['chroma']:.3f} |",
                  f"| Движение | среднее {m['motion']['mean']:.2f}, пик {m['motion']['peak']:.2f} из 255 |",
                  f"| Повторы и почти неподвижные кадры | {still}"
                  + (f". Повтор каждые {m['repeat_period']} кадров" if m["repeat_period"] else "") + " |", "",
                  " ".join(f"[{k['frame']}](frames/{k['frame']:05d}.jpg)" for k in m["keys"])
                  + (f" · склейка [до/после](cuts/{m['in']:05d}.jpg)" if m["in"] else ""), "",
                  "| Увидено в кадре | |", "|---|---|"]
        lines += [f"| {title} | {'**НЕ ЗАПОЛНЕНО**' if blank(card['observed'][key]) else cell(card['observed'][key])} |"
                  for key, title in FIELDS.items()]
        lines.append("")
    body = "\n".join(lines)
    return body + f"\n<!-- {hashlib.sha256(body.encode()).hexdigest()} -->\n"


def untouched(text):
    body, _, tail = text.rpartition("\n<!-- ")
    return tail.strip() == hashlib.sha256(body.encode()).hexdigest() + " -->"


def ingest(args):
    if args.source is None or "://" in args.source or args.source.split("/")[0].lower() in SITES:
        raise ValueError(NEED_FILE)
    post = link(args.link) if args.link else None
    source = Path(args.source)
    if not source.is_file():
        raise ValueError(f"Файл не найден: {source}. {NEED_FILE}")
    if args.out is None:
        raise ValueError("Укажи новую папку задания вторым аргументом")
    out = args.out.resolve()
    if out.is_relative_to(ROOT):
        raise ValueError("Держи папку задания вне репозитория навыка")
    if os.path.lexists(out):
        raise ValueError(f"Папка уже существует: {out}")
    part = out.with_name(f".{out.name}.{os.getpid()}.part")
    part.mkdir(parents=True)
    try:
        doc = build(source, part, args, post)
        problem = next(Draft202012Validator(read(SCHEMA)).iter_errors(doc), None)
        if problem:
            raise ValueError(f"{problem.json_path}: {problem.message}")
        reel.write(part / "reference.json", doc)
        (part / "BREAKDOWN.md").write_text(markdown(doc), "utf-8", newline="\n")
        part.rename(out)
    finally:
        shutil.rmtree(part, ignore_errors=True)
    for text in doc["warnings"]:
        print("Внимание:", text)
    print(f"{out} | планов {len(doc['shots'])} | дальше заполни observed в reference.json")
    return 0


def inspect(folder):
    """Вернуть документ, ошибки целостности и список незаполненного."""
    doc = read(folder / "reference.json")
    errors = [f"{e.json_path}: {e.message}" for e in Draft202012Validator(read(SCHEMA)).iter_errors(doc)]
    if errors:
        return doc, errors, []
    meta = read(folder / "ledger/timing.json")
    source = (folder / doc["source"]["file"]).resolve()
    if not source.is_relative_to(folder.resolve()) or not source.is_file():
        errors.append("Нет копии исходника")
    elif not reel.digest(source) == doc["source"]["sha256"] == meta["sha256"]:
        errors.append("SHA-256 исходника, разметки и reference.json расходятся")
    bounds = [0, *meta["cuts"], meta["count"]]
    shots = doc["shots"]
    if ([[c["measured"]["in"], c["measured"]["out_exclusive"]] for c in shots] != list(map(list, zip(bounds, bounds[1:])))
            or any(doc["video"][k] != meta[k] for k in ("cuts", "count", "duration", "cut_source"))):
        errors.append("Границы планов не совпадают с ledger/timing.json")
    if len({c["id"] for c in shots}) != len(shots):
        errors.append("Повторяются ID планов")
    images = [f"frames/{k['frame']:05d}.jpg" for c in shots for k in c["measured"]["keys"]]
    images += [f"cuts/{i:05d}.jpg" for i in meta["cuts"]]
    errors += [f"Нет файла {name}" for name in images if not (folder / name).is_file()]
    todo = []
    if doc["video"]["cut_source"] != "manual":
        todo.append("склейки не подтверждены: просмотри cuts и ledger/sheets, собери новую папку с --cuts")
    for card in shots:
        missing = [key for key in FIELDS if blank(card["observed"][key])]
        if missing:
            todo.append(f"{card['id']}: " + ", ".join(missing))
        lo, hi = card["measured"]["in"], card["measured"]["out_exclusive"]
        if alien := [i for i in card["observed"]["frames_seen"] or [] if not lo <= i < hi]:
            errors.append(f"{card['id']}: frames_seen вне плана {alien}")
    return doc, errors, todo


def check(args):
    doc, errors, todo = inspect(args.out)
    for text in errors:
        print("Ошибка:", text)
    for text in todo:
        print("Не заполнено:", text)
    if errors:
        return 1
    page, text = args.out / "BREAKDOWN.md", markdown(doc)
    old = page.read_text("utf-8") if page.is_file() else None
    if args.md and old != text:
        if old is not None and not untouched(old):
            raise ValueError("BREAKDOWN.md правили вручную. Перенеси правки в reference.json и удали файл")
        temp = page.with_suffix(".part")
        temp.write_text(text, "utf-8", newline="\n")
        temp.replace(page)
        print("BREAKDOWN.md обновлён")
    elif old != text:
        print("BREAKDOWN.md отстаёт от reference.json, обнови его ключом --md")
    print("Осталось пунктов:" if todo else "Карточки заполнены, содержание сверяй глазами.", len(todo) or "")
    return 2 if todo else 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["check"]:
        parser = argparse.ArgumentParser(prog="ingest.py check", description="Перечислить незаполненное")
        parser.add_argument("out", type=Path, help="Папка задания")
        parser.add_argument("--md", action="store_true", help="Пересобрать BREAKDOWN.md из reference.json")
        return check(parser.parse_args(argv[1:]))
    parser = argparse.ArgumentParser(description=__doc__, epilog="Проверка готовой папки: ingest.py check OUT")
    parser.add_argument("source", nargs="?", help="Локальный MP4")
    parser.add_argument("out", nargs="?", type=Path, help="Новая папка задания вне репозитория")
    parser.add_argument("--link", help="Ссылка на рилс, TikTok или Shorts, только подпись")
    parser.add_argument("--start", type=int, default=0, help="Первый исходный кадр, с нуля")
    parser.add_argument("--stop", type=int, help="Исключённый конечный кадр исходника")
    parser.add_argument("--cuts", type=int, nargs="*", help="Проверенные начала планов относительно отрывка, "
                        "указывай после путей")
    parser.add_argument("--threshold", type=float, default=24, help="Порог кандидатов в склейки")
    return ingest(parser.parse_args(argv))


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        sys.exit(main())
    except (ValueError, OSError, KeyError, TypeError, ZeroDivisionError, av.FFmpegError) as exc:
        sys.exit(f"Ошибка: {exc}")
