"""Разметить кадры видеореференса или сравнить готовый рендер с разметкой."""
import argparse
import bisect
import csv
from fractions import Fraction as F
import hashlib
import json
import math
import os
from pathlib import Path
import sys

import av
import numpy as np
from PIL import Image, ImageDraw


REPEAT = .002  # доля пикселей, изменившихся больше чем на 8 из 255. На рилсе повторы до .0008, движение от .006
NEAR = 6  # соседних переходов с каждой стороны: больше паузы между позами при съёмке «через шесть»


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write(path, value):
    with path.open("x", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write("\n")


def at(frame):
    if frame.pts is None:
        raise ValueError('У кадра отсутствует PTS')
    return frame.pts * F(frame.time_base)


def matrix(frame):
    """HD без указанной матрицы проигрыватели читают как BT.709, а swscale как BT.601."""
    unknown = frame.colorspace == 2 and frame.format.name.startswith(("yuv", "nv", "p01"))
    return "ITU709" if unknown and max(frame.width, frame.height) >= 1280 else None


def short_dark(levels):
    """Короткие тёмные интервалы с двумя светлыми соседями."""
    runs = []
    start = None
    for i, level in enumerate(levels):
        if level <= 16:
            if start is None:
                start = i
        elif start is not None:
            if start > 0 and i - start <= 3 and min(levels[start - 1], level) >= 40:
                runs.append([start, i])
            start = None
    return runs


def rhythm(times, end, tick):
    """Отличить постоянную частоту с округлёнными контейнером метками от переменной."""
    n = len(times)
    step = end / n
    if all(t == i * step for i, t in enumerate(times)):
        return "cfr", 1 / step
    # Округление сдвигает метку не дальше одного деления. Крупное деление само меняет ритм.
    mean = times[-1] / (n - 1) if n > 1 else step
    if tick * 8 > mean or abs(end - n * mean) > 2 * tick:
        return "vfr", None
    usual = [F(r * 1000, 1001) for r in (24, 30, 48, 60, 120)] + [F(r) for r in (24, 25, 30, 48, 50, 60, 100, 120)]
    for rate in sorted(usual, key=lambda r: abs(r - 1 / mean)) + [1 / mean]:
        if all(abs(t - i / rate) <= tick for i, t in enumerate(times)):
            return "cfr_rounded", rate if rate in usual else rate.limit_denominator(1001)
    return "vfr", None


def fades(levels):
    """Первые кадры подъёма после плавного ухода в чёрное. Резкие границы находит edges."""
    def gradual(edge, way):
        """Дойти от чёрного до света. Шаг плавного перехода меньше половины подъёма."""
        last, step = levels[edge], 0
        for i in range(edge + way, edge + 61 * way, way):
            if not 0 <= i < len(levels) or levels[i] < last - 2:
                return False
            step, last = max(step, levels[i] - last), levels[i]
            if last >= 40:
                return step < 20
        return False

    found, start = [], None
    for i, level in enumerate([*levels, 255]):
        if level <= 16:
            start = i if start is None else start
        elif start is not None:
            floor = min(levels[start:i]) + 1
            dark = [k for k in range(start, i) if levels[k] <= floor]
            if gradual(dark[0], -1) and gradual(dark[-1], 1):
                found.append(dark[-1] + 1)
            start = None
    return found


def intact(container, name):
    """Кадры первого потока. Обрыв чтения называем по-русски и с номером кадра."""
    i = 0
    try:
        for i, frame in enumerate(container.decode(video=0), 1):
            yield frame
    except av.FFmpegError as exc:
        raise ValueError(f"Файл повреждён или обрезан: {name} не читается после {i} кадров ({exc.strerror})") from exc


def inspect(path, start=0, stop=None, seconds=None):
    if start < 0 or (stop is not None and stop <= start) or (seconds is not None and seconds <= 0):
        raise ValueError("Пустой или отрицательный диапазон")
    if not path.is_file():
        raise ValueError(f"Укажите локальное видео: {path}")
    times, differences, levels, damaged, repeats = [], [], [], [], []
    last = before = None
    with av.open(str(path)) as c:
        if not c.streams.video:
            raise ValueError("Нет видеодорожки")
        stream = c.streams.video[0]
        audio = c.streams.audio
        nominal = stream.average_rate
        # При нескольких потоках FFmpeg теряет отметку об ошибке внутри кадра.
        stream.codec_context.thread_count = 1
        for i, frame in enumerate(intact(c, path.name)):
            if i < start:
                continue
            t = at(frame)
            if not times:
                origin = t
                size = [frame.width, frame.height]
                rotation = frame.rotation
            t -= origin
            if times and t <= times[-1]:
                raise ValueError('Немонотонные PTS')
            if (stop is not None and i >= stop) or (seconds and t >= seconds):
                end = t
                break
            if [frame.width, frame.height] != size:
                raise ValueError('Размер меняется внутри отрывка')
            if frame.rotation != rotation:
                raise ValueError("Поворот меняется внутри отрывка")
            # Декодер прячет ошибку потока и отдаёт испорченную картинку с верной меткой.
            if frame.is_corrupt or frame.decode_error_flags:
                damaged.append(len(times))
            a = frame.reformat(54, 96, 'rgb24', src_colorspace=matrix(frame)).to_ndarray().astype(np.int16)
            levels.append(float(a.mean()))
            differences.append(round(float(np.abs(a - last).mean()), 4) if last is not None else 0)
            last = a
            # Повтор ищем в полном кадре: после сжатия до 54×96 он неотличим от медленного движения.
            gray = frame.to_ndarray(format='gray').astype(np.int16)
            if before is not None and float((np.abs(gray - before) > 8).mean()) < REPEAT:
                repeats.append(len(times))
            before = gray
            times.append(t)
            dt = frame.duration * F(frame.time_base) if frame.duration else None
        else:
            if not times:
                raise ValueError('Пустой диапазон видео')
            if stop is not None and len(times) < stop - start:
                raise ValueError('Исходник короче заданного диапазона')
            if not dt or dt <= 0:
                raise ValueError('Неизвестна длительность последнего кадра. Проверьте контейнер.')
            end = times[-1] + dt
        if seconds and end > seconds:
            upper = start + len(times)
            options = f"{upper - 1} или {upper}" if len(times) > 1 else str(upper)
            raise ValueError(f"Граница между кадрами. Выберите --stop {options}")
        if seconds and end < seconds:
            raise ValueError('Исходник короче запрошенной длительности')
        cadence, rate = rhythm(times, end, F(stream.time_base))
        audio_t = (audio[0].start_time * F(audio[0].time_base)
                   if audio and audio[0].start_time is not None else None)
        return dict(sha256=digest(path), start=start, count=len(times), size=size, rotation=rotation,
                    video_origin=str(origin), duration=str(end), fps=str(rate) if rate else 'VFR', cadence=cadence,
                    nominal_fps=str(nominal), pts=list(map(str, times)), difference=differences,
                    short_dark=short_dark(levels), fades=fades(levels), damaged=damaged,
                    repeats=repeats,
                    audio_streams=len(audio), audio_offset=str(audio_t - origin) if audio_t is not None else None)


def sequence(path, start, n):
    with av.open(str(path)) as container:
        for i, frame in enumerate(container.decode(video=0)):
            if i >= start:
                yield frame
                if i == start + n - 1:
                    return
    raise ValueError(f"При повторном чтении не хватило кадров: {path}")


def thumbnail(frame, width, height):
    rotation = frame.rotation
    if rotation % 90:
        image = frame.to_image(src_colorspace=matrix(frame)).rotate(rotation, expand=True)
        image.thumbnail((width, height))
        return image
    if rotation % 180:
        width, height = height, width
    scale = min(1, width / frame.width, height / frame.height)
    image = frame.to_image(width=max(1, round(frame.width * scale)),
                           height=max(1, round(frame.height * scale)),
                           interpolation="BICUBIC", src_colorspace=matrix(frame))
    return image.rotate(rotation, expand=True) if rotation else image


def sheets(folder, source, meta, render=None):
    n = meta["count"]
    tw, th = 180, 248
    pairs = render is not None
    cols, rows = (3 if pairs else 6), 4
    page = cols * rows
    w = (2 if pairs else 1) * tw + 8
    frames = sequence(source, meta["start"], n)
    result = sequence(render, 0, n) if pairs else None
    folder.mkdir()
    for i, ref in enumerate(frames):
        if i % page == 0:
            canvas = Image.new("RGB", (cols * w, rows * (th + 25)), "#10151b")
            draw = ImageDraw.Draw(canvas)
        x, y = i % cols * w, i % page // cols * (th + 25)
        label = f"{i:05d}    {float(F(meta['pts'][i])):.4f}s"
        draw.text((x + 5, y + 4), label + ("    REF  |  3D" if pairs else ""), fill="#aaf5dc")
        for j, frame in enumerate([ref, next(result)] if pairs else [ref]):
            im = thumbnail(frame, tw - 2, th - 2)
            canvas.paste(im, (x + 4 + j * tw + (tw - im.width) // 2, y + 22 + (th - im.height) // 2))
        if i % page == page - 1 or i == n - 1:
            canvas.save(folder / f"{i // page * page:05d}-{i:05d}.jpg", quality=92)


def edges(meta, threshold):
    if not 0 < threshold <= 255:
        raise ValueError("Порог должен быть больше 0 и не выше 255")
    row = meta['difference']
    found = []
    for i, v in enumerate(row):
        near = row[max(1, i - NEAR):i] + row[i + 1:i + NEAR + 1]
        # Похожие планы дают скачок ниже порога, но он в разы больше соседних шагов.
        if i and (v >= threshold or near and v >= max(threshold / 3, 3 * max(near))):
            found.append(i)
    return sorted({*found, *meta.get('fades', [])})


def check_cuts(cuts, n):
    if (not isinstance(cuts, list) or any(type(i) is not int or not 0 < i < n for i in cuts)
            or cuts != sorted(set(cuts))):
        raise ValueError("Укажите уникальные внутренние склейки по возрастанию")


def shot(index, lo, hi):
    return {
        "id": f"shot-{index:03}", "in": lo, "out_exclusive": hi,
        "location": "", "cast": [], "props": [], "contact": "",
        "camera": {"framing": "", "lens": None, "path": [], "anchors_xy01": []},
        "light": {"direction": "", "palette": []},
        "beats": [{"frame": lo, "action": "", "gaze": "", "support": "", "left_hand": "",
                   "right_hand": "", "object_parent": "", "occluded": []}],
        "entry": {}, "exit": {}, "offscreen_change": "",
        "review_frames": sorted({lo, (lo + hi - 1) // 2, hi - 1}), "deviations": [],
    }


def spans(numbers):
    """[3, 4, 5, 9] -> «3–5, 9»."""
    runs = []
    for i in numbers:
        if runs and i == runs[-1][1] + 1:
            runs[-1][1] = i
        else:
            runs.append([i, i])
    return ", ".join(str(a) if a == b else f"{a}–{b}" for a, b in runs)


def period(rows):
    """Шаг повторов, если его держит большинство промежутков."""
    gaps = [b - a for a, b in zip(rows, rows[1:])]
    step = max(set(gaps), key=gaps.count) if len(gaps) > 1 else 0
    return step if step > 1 and gaps.count(step) >= .6 * len(gaps) else None


def rests(repeats, cuts, count):
    """Повторы по планам: номер плана, кадры и шаг, если он выдержан."""
    bounds = [0, *cuts, count]
    for k, (lo, hi) in enumerate(zip(bounds, bounds[1:]), 1):
        rows = [i for i in repeats if lo < i < hi]
        if not rows:
            continue
        text = f"план {k}: {spans(rows)}"
        if len(rows) == hi - lo - 1:
            text += ", план неподвижен"
        elif period(rows):
            text += f", шаг {period(rows)}"
        yield text


def vacant(path):
    """Занятую папку называем до декодирования, а не после него."""
    if os.path.lexists(path):
        raise FileExistsError(f"Укажите новую папку, уже существует: {path}")


def scan(args):
    vacant(args.out)
    m = inspect(args.source, args.start, args.stop, args.seconds)
    n = m["count"]
    suggested = edges(m, args.threshold)
    cuts = suggested if args.cuts is None else args.cuts
    check_cuts(cuts, n)
    bounds = [0, *cuts, n]
    m.update(cuts=cuts, candidates=suggested, threshold=args.threshold,
             cut_source="suggested" if args.cuts is None else "manual")
    cards = [shot(i, lo, hi) for i, (lo, hi) in enumerate(zip(bounds, bounds[1:]), 1)]
    book = dict(schema=1, scene="reel", take="001", cast=[], props={}, locations={},
                asset_revisions={}, shots=cards, approved=[], open_issues=[], next="")
    out = args.out
    out.mkdir(parents=True, exist_ok=False)
    write(out / "timing.json", m)
    write(out / "continuity.json", book)
    with (out / "frames.csv").open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        fields = "phase contact camera props left_hand right_hand feet gaze deviation review".split()
        writer.writerow(["frame", "source_frame", "seconds", "pts", "shot", "local_frame",
                         "cut", "key", "review_target", "change", *fields])
        for i, t in enumerate(m["pts"]):
            k = bisect.bisect_right(cuts, i)
            card = cards[k]
            key = int(i in card["review_frames"])
            writer.writerow([i, i + m["start"], f"{float(F(t)):.7f}", t, card["id"], i - bounds[k],
                             int(k > 0 and i == bounds[k]), key, key, m["difference"][i],
                             *([""] * len(fields))])
    if args.sheets:
        sheets(out / "sheets", args.source, m)
    rate = "VFR" if m["fps"] == "VFR" else m["fps"] + " fps"
    if m["cadence"] == "cfr_rounded":
        rate += ", метки округлены контейнером"
    print(f"{n} кадров | {rate} | {m['duration']} с | {m['cut_source']} {cuts}")
    if m["short_dark"]:
        print("Проверьте короткие затемнения [начало, конец):", m["short_dark"])
    if m["repeats"]:
        print(f"Повторы кадров: {len(m['repeats'])} |", "; ".join(rests(m["repeats"], cuts, n)))
    if m["damaged"]:
        print(f"Повреждены кадры: {spans(m['damaged'])}. Найдите целый файл или учтите их в сверке")
        return 2
    return 0


def pcm_signature(path, meta):
    """Сравниваем только сэмплы с метками в полуоткрытом видеоокне."""
    origin, duration = F(meta["video_origin"]), F(meta["duration"])
    signature = hashlib.sha256()
    count = 0
    first = fmt = None
    with av.open(str(path)) as container:
        rate = container.streams.audio[0].codec_context.sample_rate
        for frame in container.decode(audio=0):
            offset = (at(frame) - origin) * rate
            if offset >= duration * rate:
                break
            left = max(0, math.ceil(-offset))
            right = min(frame.samples, math.ceil(duration * rate - offset))
            if right <= left:
                continue
            data = frame.to_ndarray()
            if not frame.format.is_planar:
                data = data.reshape(-1, len(frame.layout.channels)).T
            current = (frame.sample_rate, frame.layout.name, str(data.dtype))
            if first is None:
                first = offset + left
                fmt = current
            if fmt != current or rate != frame.sample_rate:
                raise ValueError("Меняется формат аудиодорожки")
            if first >= 1 or offset + left != first + count:
                raise ValueError(f"Пропуск или наложение звука у сэмпла {count}")
            signature.update(data[:, left:right].T.tobytes())
            count += right - left
        if first is None or first + count < duration * rate:
            raise ValueError(f"Звук не покрывает видеоокно, прочитано сэмплов: {count}")
    return dict(format=fmt, samples=count, first_pts=str(first / rate), sha256=signature.hexdigest())


def compare_sound(source, m, render, r):
    if not m["audio_streams"] or not r["audio_streams"]:
        raise ValueError("Нет дорожки для проверки")
    left = pcm_signature(source, m)
    right = pcm_signature(render, r)
    return dict(source=left, render=right, equal=left == right)


def audit(args):
    vacant(args.out)
    m = json.loads((args.ledger / "timing.json").read_text(encoding="utf-8-sig"))
    if m["sha256"] != digest(args.source):
        raise ValueError("Исходник не соответствует разметке")
    check_cuts(m["cuts"], m["count"])
    if len(m["pts"]) != m["count"] or not m["count"] or m["cut_source"] not in ("manual", "suggested"):
        raise ValueError("Повреждена разметка timing.json")
    r = inspect(args.render)
    fields = ("size", "rotation", "count", "pts", "duration")
    failures = [key for key in fields if m[key] != r[key]] + ["damaged"] * bool(r["damaged"])
    threshold = args.threshold if args.threshold is not None else m["threshold"]
    detected = edges(r, threshold)
    cuts = m["cuts"]
    first = next((i for i, (x, y) in enumerate(zip(m["pts"], r["pts"])) if x != y), None)
    report = dict(expected=cuts, cut_source=m["cut_source"], candidates=detected, threshold=threshold,
                  short_dark=dict(source=m["short_dark"], render=r["short_dark"]),
                  check_missing=sorted(set(cuts) - set(detected)),
                  check_extra=sorted(set(detected) - set(cuts)), errors=failures,
                  damaged=dict(source=m.get("damaged"), render=r["damaged"]),
                  first_pts_mismatch=first, visual_review="pending")
    if "repeats" in m:
        # Рисунок удержаний заметен в движении, но ошибкой времени не считается.
        report["repeats"] = dict(missing=sorted(set(m["repeats"]) - set(r["repeats"])),
                                 extra=sorted(set(r["repeats"]) - set(m["repeats"])))
    if args.audio:
        try:
            report["pcm"] = compare_sound(args.source, m, args.render, r)
            if not report["pcm"]["equal"]:
                failures.append("pcm")
        except ValueError as exc:
            failures.append(str(exc))
    review = (report["check_missing"] or report["check_extra"] or m["cut_source"] == "suggested"
              or (args.strict_dark and any(report["short_dark"].values())))
    # Сверено только время. Ролик с чужой картинкой тоже проходит, поэтому статус это называет.
    report["timing_status"] = "failed" if failures else ("review" if review else "timing_matched")
    report["picture"] = "not_compared"
    report["static_shots"] = [
        lo for lo, hi in zip([0, *cuts], [*cuts, m["count"]])
        if hi <= r["count"] and hi - lo > 3 and max(r["difference"][lo + 1:hi]) < 0.2
    ]
    out = args.out
    out.mkdir(parents=True, exist_ok=False)
    write(out / "render.json", r)
    write(out / "audit.json", report)
    if args.sheets and m["count"] == r["count"]:
        sheets(out / "pairs", args.source, m, args.render)
    print(f"{report['timing_status']} | пропуски {report['check_missing']} | лишние {report['check_extra']}"
          " | картинка не сравнивалась")
    if any(report["short_dark"].values()):
        print("Проверьте короткие затемнения:", report["short_dark"])
    if any(report.get("repeats", {}).values()):
        print(f"Удержания кадров расходятся: пропущено {spans(report['repeats']['missing']) or 'нет'}"
              f", лишние {spans(report['repeats']['extra']) or 'нет'}")
    for name, rows in (("исходнике", m.get("damaged")), ("рендере", r["damaged"])):
        if rows:
            print(f"Повреждены кадры в {name}: {spans(rows)}")
    if failures:
        print("Ошибки:", failures)
        return 1
    if review:
        print("Нужна ручная сверка монтажа")
        return 2
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    scan_cli = sub.add_parser("scan", help="Создать новую покадровую разметку")
    scan_cli.add_argument("--start", type=int, default=0, help="Первый исходный кадр, с нуля")
    group = scan_cli.add_mutually_exclusive_group()
    group.add_argument("--stop", type=int, help="Исключённый конечный кадр исходника")
    group.add_argument("--seconds", type=F, help="Длительность от начала до точной границы кадра")
    scan_cli.add_argument("--cuts", type=int, nargs="*", help="Начала планов относительно фрагмента")
    audit_cli = sub.add_parser("audit", help="Сравнить разметку и рендер")
    audit_cli.add_argument("--audio", action="store_true", help="Сравнить PCM первой дорожки")
    audit_cli.add_argument("--strict-dark", action="store_true",
                           help="Требовать сверки при коротком затемнении")
    for cli in (scan_cli, audit_cli):
        cli.add_argument("source", type=Path, help="Локальный видеофайл")
        if cli is audit_cli:
            cli.add_argument("ledger", type=Path, help="Папка с timing.json")
            cli.add_argument("render", type=Path)
        cli.add_argument("out", type=Path, help="Новая папка результата")
        cli.add_argument("--threshold", type=float, default=24 if cli is scan_cli else None,
                         help="Порог изменения RGB для кандидатов в склейки")
        cli.add_argument("--sheets", action="store_true", help="Создать листы всех кадров")
    args = parser.parse_args()
    return scan(args) if args.command == "scan" else audit(args)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        sys.exit(main())
    except (ValueError, OSError, IndexError, KeyError, ZeroDivisionError, av.FFmpegError) as exc:
        sys.exit(f"Ошибка: {exc}")
