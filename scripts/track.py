"""Черновые экранные каналы по видео: точки, движение камеры, люди. Неуверенное остаётся null."""
import argparse
from contextlib import ExitStack
import json
import math
from pathlib import Path
import sys
import tempfile

import av
import numpy as np
from PIL import Image, ImageDraw

import reel
from shotmap import bake, clock, read

MODELS = dict(face="face_landmarker*.task", hand="hand_landmarker*.task", pose="pose_landmarker*.task")
# Анатомические стороны исполнителя: правый глаз и правая рука обычно слева на экране.
FACE = dict(eye_r_out=33, eye_r_in=133, eye_l_in=362, eye_l_out=263, nose=1, chin=152,
            mouth_r=61, mouth_l=291, lip_up=13, lip_down=14, brow_r=105, brow_l=334)
HAND = dict(wrist=0, thumb_tip=4, index_base=5, index_tip=8, middle_tip=12, ring_tip=16,
            pinky_base=17, pinky_tip=20)
POSE = dict(shoulder_l=11, shoulder_r=12, elbow_l=13, elbow_r=14, wrist_l=15, wrist_r=16,
            hip_l=23, hip_r=24, knee_l=25, knee_r=26, ankle_l=27, ankle_r=28)


def vision():
    try:
        import cv2
    except ImportError as exc:
        raise ValueError("Для трекинга нужен OpenCV: pip install opencv-python-headless") from exc
    return cv2


def opened(ledger, source):
    """Проверенная разметка, время в секундах и границы планов."""
    meta = read(ledger / "timing.json")
    times, _ = clock(meta)
    if reel.digest(source) != meta["sha256"]:
        raise ValueError("Исходник не соответствует разметке")
    if meta["rotation"]:
        raise ValueError("Сначала сделай копию без поворота в метаданных и разметь её заново")
    return meta, list(map(float, times)), list(zip([0, *meta["cuts"]], [*meta["cuts"], meta["count"]]))


def shots(source, meta, bounds, wanted, convert):
    """Кадры нужных планов. Длинный план лежит во временном файле, а не в памяти."""
    frames = reel.sequence(source, meta["start"], meta["count"])
    with ExitStack() as stack:
        stack.callback(frames.close)
        for k, (lo, hi) in enumerate(bounds):
            store = None
            for i in range(lo, hi):
                frame = next(frames)
                if k not in wanted:
                    continue
                image = convert(frame)
                if store is None:
                    shape = (hi-lo, *image.shape)
                    if math.prod(shape) > 300_000_000:
                        file = stack.enter_context(tempfile.TemporaryFile())
                        store = np.memmap(file, np.uint8, "w+", shape=shape)
                    else:
                        store = np.empty(shape, np.uint8)
                store[i-lo] = image
            if store is not None:
                yield k, lo, hi, store
            store = None


def grey(frame):
    return frame.to_ndarray(format="gray")


def ramp(value, bad, good):
    return float(min(1, max(0, (value-bad) / (good-bad))))


def thin(times, rows, tolerance, distance):
    """Ключи из самих замеров. Линейная интерполяция по PTS отходит от них не дальше допуска."""
    frames = sorted(rows)
    keys = [frames[0]]
    while keys[-1] != frames[-1]:
        a = keys[-1]
        best = a+1
        for b in range(a+2, min(frames[-1], a+600)+1):
            mid = np.arange(a+1, b)
            u = np.array([(times[i]-times[a]) / (times[b]-times[a]) for i in mid])[:, None]
            line = np.add(rows[a], np.subtract(rows[b], rows[a])*u)
            if distance(line, np.array([rows[i] for i in mid])).max() <= tolerance:
                best = b
            elif b-best > 12:
                break
        keys.append(best)
    return keys


def segments(times, rows, bounds, tolerance, distance):
    """Непрерывные участки внутри плана -> сегменты shotmap."""
    runs, last = [], None
    cuts = {lo for lo, _ in bounds}
    for i in sorted(rows):
        if last is None or i != last+1 or i in cuts:
            runs.append({})
        runs[-1][i] = rows[i]
        last = i
    return [dict(mode="linear", keys=[[i, *(round(float(v), 6) for v in run[i])]
                                      for i in thin(times, run, tolerance, distance)]) for run in runs]


def pixels(size):
    return lambda a, b: np.hypot(*((np.asarray(a)-np.asarray(b))*size).T)


def publish(out, meta, tracks, report):
    """plan.json только при наличии замеров. Проверяем его тем же bake, который прочтёт сцена."""
    plan = dict(version=1, tracks=tracks)
    if tracks:
        bake(meta, plan)
    out.mkdir(parents=True, exist_ok=False)
    if tracks:
        reel.write(out / "plan.json", plan)
    with (out / "confidence.json").open("x", encoding="utf-8") as f:
        json.dump(dict(version=1, source_sha256=meta["sha256"], size=meta["size"], **report), f,
                  ensure_ascii=False, separators=(",", ":"))
        f.write("\n")


# --- точки ---------------------------------------------------------------------------------------

def read_seeds(path, meta):
    doc = read(path)
    if not isinstance(doc, dict) or doc.get("version") != 1 or not isinstance(doc.get("seeds"), list) or not doc["seeds"]:
        raise ValueError('Ожидается {"version":1,"seeds":[["cup.rim_xy",кадр,x,y],...]}')
    used = set()
    for row in doc["seeds"]:
        if (not isinstance(row, list) or len(row) != 4 or not isinstance(row[0], str)
                or not row[0].endswith("_xy") or type(row[1]) is not int
                or not all(type(v) in (int, float) and 0 <= v < 1 for v in row[2:])):
            raise ValueError(f"Затравка {row}: нужны имя с суффиксом _xy, номер кадра, x и y в долях от 0 до 1")
        if not 0 <= row[1] < meta["count"]:
            raise ValueError(f"Затравка {row}: кадр за пределами фрагмента")
        if (row[0], row[1]) in used:
            raise ValueError(f"Повтор затравки {row[0]} на кадре {row[1]}")
        used.add((row[0], row[1]))
    return doc["seeds"]


class Anchor:
    """Окрестность затравки. Каждый кадр сравнивается с ней самой, поэтому ошибка не копится."""

    def __init__(self, cv2, image, p, side):
        self.cv2, self.side = cv2, side
        c = np.round(p).astype(int)
        half = side//2
        h, w = image.shape
        if not (half+1 <= c[0] < w-half-1 and half+1 <= c[1] < h-half-1):
            raise ValueError("затравка ближе половины окна к краю кадра")
        self.patch = image[c[1]-half:c[1]+half+1, c[0]-half:c[0]+half+1].copy()
        self.centre = np.array([half, half]) + p-c
        a = self.patch.astype(float)
        gy, gx = np.gradient(a)
        g = np.array([[(gx*gx).sum(), (gx*gy).sum()], [(gx*gy).sum(), (gy*gy).sum()]])
        self.weak = float(np.linalg.eigvalsh(g)[0])
        self.power = float(a.var())

    def sigma(self, cc):
        """Оценка сдвига вдоль самого слабого направления. Гладкая кромка даёт большую ошибку."""
        noise = max(4., 2*(1-cc)*self.power)
        return 3*math.sqrt(noise / max(self.weak, 1e-9))

    def fit(self, image, guess, shape):
        """Аффинное уточнение ECC. Возвращает корреляцию, точку и матрицу 2x2."""
        cv2 = self.cv2
        h, w = image.shape
        half = int(self.side*max(1, np.abs(shape).sum(1).max())/2)+12
        x0, y0 = (max(0, int(v)-half) for v in guess)
        crop = image[y0:min(h, y0+2*half+1), x0:min(w, x0+2*half+1)]
        if min(crop.shape) < self.side//2:
            return None
        warp = np.column_stack([shape, guess-[x0, y0]-shape@self.centre]).astype(np.float32)
        try:
            cc, warp = cv2.findTransformECC(self.patch, crop, warp, cv2.MOTION_AFFINE,
                                            (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 60, 1e-4), None, 3)
        except cv2.error:
            return None
        shape = warp[:, :2].astype(float)
        point = shape@self.centre + warp[:, 2] + [x0, y0]
        scale = np.linalg.svd(shape, compute_uv=False)
        if not np.isfinite(point).all() or scale[1] < .3 or scale[0] > 3 or scale[0] > 2.2*scale[1]:
            return None
        return float(cc), point, shape

    def find(self, image, centre, radius, shape):
        """Поиск после потери. Второй похожий участок делает ответ недействительным."""
        cv2 = self.cv2
        h, w = image.shape
        half = self.side//2
        m = np.column_stack([shape, self.centre-shape@self.centre]).astype(np.float32)
        patch = cv2.warpAffine(self.patch, m, (self.side, self.side), borderMode=cv2.BORDER_REPLICATE)
        r = int(radius)+half
        x0, y0 = (max(0, int(v)-r) for v in centre)
        crop = image[y0:min(h, y0+2*r+1), x0:min(w, x0+2*r+1)]
        if min(crop.shape) <= self.side:
            return None
        score = cv2.matchTemplate(crop, patch, cv2.TM_CCOEFF_NORMED)
        _, peak, _, (x, y) = cv2.minMaxLoc(score)
        score[max(0, y-half):y+half+1, max(0, x-half):x+half+1] = -1
        if peak < .75 or peak-score.max() < .12:
            return None
        found = self.fit(image, np.array([x+x0, y+y0])+self.centre, shape)
        if found is None or found[0] < .88:
            return None
        # Сильная деформация подгоняет к затравке чужой, но похожий участок.
        scale = np.linalg.svd(found[2]@np.linalg.inv(shape), compute_uv=False)
        return found if scale[1] > .7 and scale[0] < 1.4 else None


def flow(cv2, a, b, p, side, levels):
    """Пирамидальный поток в общей для двух кадров вырезке."""
    h, w = a.shape
    reach = 5*side
    x0, y0 = (max(0, int(v)-reach) for v in p)
    box = np.s_[y0:min(h, y0+2*reach), x0:min(w, x0+2*reach)]
    q, ok, _ = cv2.calcOpticalFlowPyrLK(a[box], b[box], np.float32([[p-[x0, y0]]]), None,
                                        winSize=(side, side), maxLevel=levels)
    return q[0, 0]+[x0, y0] if ok[0, 0] else None


def follow(cv2, frames, times, lo, seed, p, step, side, gap):
    """Один проход от затравки. Строка: x, y, уверенность, fb, корреляция, причина."""
    anchor = Anchor(cv2, frames[seed-lo], p, side)
    unit = side/31
    shape, speed = np.eye(2), np.zeros(2)
    good, where, last = seed, p, p
    lost, back_at = False, None
    rows = {seed: (*p, min(1., ramp(anchor.sigma(1), 1.2*unit, .3*unit)), 0., 1., "затравка")}
    h, w = frames.shape[1:]
    for i in range(seed+step, lo+len(frames) if step > 0 else lo-1, step):
        image, before = frames[i-lo], frames[i-step-lo]
        dt = abs(times[i]-times[good])
        if lost and dt > gap:
            break
        row = None
        if not lost:
            # Крупная пирамида держит быстрый ход, мелкая не уводит точку на соседний рисунок.
            starts = [flow(cv2, before, image, last, side, n) for n in (3, 1)]+[where+speed*dt]
            found = [v for g in starts if g is not None and (v := anchor.fit(image, g, shape))]
            row = (*last, 0., None, None, "нет совпадения"), shape
            if found:
                best = max(found, key=lambda v: v[0])
                backs = [q for n in (3, 1) if (q := flow(cv2, image, before, best[1], side, n)) is not None]
                fb = min((float(np.hypot(*(q-last))) for q in backs), default=math.inf)
                row = judge(anchor, *best, fb, unit, float(np.hypot(*(best[1]-last))), "")
        if row is None or row[0][2] < .5:
            # Поток не сошёлся: ищем саму затравку рядом с ожидаемым местом. Ответ должен быть единственным.
            reach = min(2*side+np.hypot(*speed)*dt, max(w, h)/4)
            result = anchor.find(image, where+speed*dt/2, reach, shape)
            if result:
                row = judge(anchor, *result, None, unit, 0., "найдена поиском")
        if row is None:
            continue
        rows[i], fresh = row
        q = np.array(rows[i][:2])
        if not (side/2 <= q[0] < w-side/2 and side/2 <= q[1] < h-side/2):
            rows[i] = (*rows[i][:2], 0., *rows[i][3:5], "край кадра")
        again, lost = lost, rows[i][2] < .5
        if lost and back_at is not None and abs(i-back_at) < 3:
            for j in range(back_at, i, step):
                if j in rows:
                    rows[j] = (*rows[j][:2], min(rows[j][2], .4), *rows[j][3:5], "короткий возврат")
        if not lost:
            if again:
                back_at = i
            if back_at is not None:
                rows[i] = (*rows[i][:2], min(rows[i][2], .8), *rows[i][3:5], "после возврата")
            speed = np.clip((q-where)/dt, -40*side, 40*side)
            good, where, last, shape = i, q, q, fresh
    return rows


def judge(anchor, cc, q, shape, fb, unit, way, reason):
    """Уверенность равна самой слабой из проверок."""
    parts = {"непохоже на затравку": ramp(cc, .6, .92), "мало текстуры": ramp(anchor.sigma(cc), 1.2*unit, .3*unit)}
    if fb is not None:
        parts["нет обратного хода"] = ramp(fb, 2*unit+.03*way, .3*unit+.01*way)
        fb = fb if math.isfinite(fb) else None
    weak = min(parts, key=parts.get)
    conf = parts[weak]
    return (*q, conf, fb, cc, weak if conf < .5 else reason), shape


def merge(runs, limit):
    """Свести проходы от нескольких затравок одного плана. Расхождение снимает уверенность."""
    rows, closure = {}, 0.
    for i in sorted(set().union(*(r for _, r in runs))):
        got = sorted((abs(i-s), r[i]) for s, r in runs if i in r)
        exact = [r for d, r in got if d == 0]
        sure = [(d, r) for d, r in got if r[2] >= .5]
        if exact or len(sure) < 2:
            rows[i] = exact[0] if exact else max((r for _, r in got), key=lambda r: r[2])
            continue
        (da, a), (db, b) = sure[:2]
        apart = math.hypot(a[0]-b[0], a[1]-b[1])
        closure = max(closure, apart)
        k = da/(da+db)
        rows[i] = (a[0]*(1-k)+b[0]*k, a[1]*(1-k)+b[1]*k, min(a[2], b[2]) if apart <= limit else 0.,
                   max(a[3] or 0, b[3] or 0), min(a[4], b[4]), "" if apart <= limit else "затравки расходятся")
    return rows, closure


def points(args):
    cv2 = vision()
    meta, times, bounds = opened(args.ledger, args.source)
    seeds = read_seeds(args.seeds, meta)
    size = np.array(meta["size"])
    side = args.patch or max(15, round(min(size)*.03)) | 1
    if side < 9 or side % 2 == 0 or side > min(size)//4:
        raise ValueError("--patch: нечётное число от 9 до четверти меньшей стороны")
    if not 0 < args.px < 100 or not 0 < args.min <= 1 or args.gap < 0:
        raise ValueError("Проверь --px, --min и --gap")
    home = [next(k for k, (lo, hi) in enumerate(bounds) if lo <= s[1] < hi) for s in seeds]
    runs, problems = {}, []
    for k, lo, hi, frames in shots(args.source, meta, bounds, set(home), grey):
        for (name, i, x, y), at in zip(seeds, home):
            if at != k:
                continue
            p = np.array([x, y])*size-.5  # OpenCV считает от центра пикселя, сцена от края
            try:
                ahead = follow(cv2, frames, times, lo, i, p, 1, side, args.gap)
                back = follow(cv2, frames, times, lo, i, p, -1, side, args.gap)
            except ValueError as exc:
                problems.append(f"{name} на {i}: {exc}")
                continue
            runs.setdefault(name, {}).setdefault(k, []).append((i, {**back, **ahead}))
    tracks, raw, summary = {}, {}, {}
    for name in dict.fromkeys(s[0] for s in seeds):
        rows, info = [None]*meta["count"], []
        for k, got in runs.get(name, {}).items():
            merged, closure = merge(got, max(3, side/6))
            lo, hi = bounds[k]
            for i, r in merged.items():
                rows[i] = [round((r[0]+.5)/size[0], 6), round((r[1]+.5)/size[1], 6), round(r[2], 3),
                           None if r[3] is None else round(r[3], 3), None if r[4] is None else round(r[4], 3), r[5]]
            held = [i for i, r in merged.items() if r[2] >= args.min]
            info.append(dict(shot=k, frames=hi-lo, measured=len(held), first=min(held, default=None),
                             last=max(held, default=None),
                             gaps=sorted(set(range(min(held), max(held)+1))-set(held)) if held else [],
                             closure_px=round(closure, 2) if len(got) > 1 else None,
                             lost=[[i, r[5] or "ниже --min"] for i, r in sorted(merged.items()) if r[2] < args.min]))
        sure = {i: r[:2] for i, r in enumerate(rows) if r and r[2] >= args.min}
        if sure:
            tracks[name] = segments(times, sure, bounds, args.px, pixels(size))
        raw[name], summary[name] = rows, info
    publish(args.out, meta, tracks, dict(
        kind="points", fields=["x", "y", "confidence", "fb_px", "correlation", "reason"], min_confidence=args.min,
        thin_px=args.px, patch=side, problems=problems, summary=summary, rows=raw))
    if args.sheets:
        overlay(args.out / "sheets", args.source, meta, raw, args.min)
    whole = not problems
    for name, info in summary.items():
        for s in info:
            whole &= s["measured"] == s["frames"]
            n = sum(len(seg["keys"]) for seg in tracks.get(name, []))
            print(f"{name}: план {s['shot']+1}, измерено {s['measured']} из {s['frames']}, ключей всего {n}")
    for text in problems:
        print("Пропуск:", text)
    return 0 if whole else 2


def overlay(folder, source, meta, rows, minimum):
    """Контактный лист: круг измерен, крест потерян на этом кадре."""
    folder.mkdir()
    cols, tw = 6, 220
    th = round(meta["size"][1]*tw/meta["size"][0])
    wanted = [i for i in range(meta["count"]) if any(r[i] for r in rows.values())]
    names = list(rows)
    frames = reel.sequence(source, meta["start"], meta["count"])
    shown = 0
    for i, frame in enumerate(frames):
        if i not in wanted:
            continue
        slot = shown % 24
        if slot == 0:
            canvas = Image.new("RGB", (cols*tw, 4*(th+14)), "#10151b")
            draw = ImageDraw.Draw(canvas)
            first = i
        x0, y0 = slot % cols*tw, slot//cols*(th+14)
        canvas.paste(frame.to_image(width=tw-2, height=th), (x0, y0+14))
        draw.text((x0+3, y0+1), f"{i:05d}", fill="#aaf5dc")
        for k, name in enumerate(names):
            r = rows[name][i]
            if r:
                x, y = x0+r[0]*tw, y0+14+r[1]*th
                if r[2] >= minimum:
                    draw.ellipse((x-3, y-3, x+3, y+3), outline="#00ff66", width=2)
                else:
                    draw.line((x-4, y-4, x+4, y+4), fill="#ff3030", width=2)
                    draw.line((x-4, y+4, x+4, y-4), fill="#ff3030", width=2)
                draw.text((x+5, y-5), str(k+1), fill="white")
        shown += 1
        if slot == 23 or i == wanted[-1]:
            canvas.save(folder / f"{first:05d}-{i:05d}.jpg", quality=90)


# --- камера --------------------------------------------------------------------------------------

def similarity(m, centre):
    """Матрица 2x3 -> сдвиг центра, масштаб, поворот в градусах."""
    d = m[:, :2]@centre + m[:, 2]-centre
    return [*d, math.hypot(m[0, 0], m[1, 0]), math.degrees(math.atan2(m[1, 0], m[0, 0]))]


def corners(rows, size):
    """Положение четырёх углов кадра для каналов [dx, dy, масштаб, поворот]."""
    rows = np.atleast_2d(rows)
    c = np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]])*size/2
    a = np.radians(rows[:, 3])
    r = np.stack([np.cos(a), -np.sin(a), np.sin(a), np.cos(a)], 1).reshape(-1, 2, 2)*rows[:, 2, None, None]
    return np.einsum("nij,kj->nki", r, c) + (rows[:, :2]*size)[:, None]


def background(cv2, p, q, size, held, base):
    """Группы согласованного движения. Фон ближе к периметру и не обязан быть самым большим."""
    left = np.arange(len(p))
    groups = []
    cell = np.minimum((q/size*6).astype(int), 5)
    rim = (cell[:, 0] % 5 == 0) | (cell[:, 1] == 0)
    centre = (size-1)/2

    def screen(m):
        dx, dy, *rest = similarity(m[:2], centre)
        return corners([dx/size[0], dy/size[1], *rest], size)
    slack = 1.2+.02*float(np.median(np.hypot(*(q-p).T)))
    for _ in range(3):
        if len(left) < 10:
            break
        m, ok = cv2.estimateAffinePartial2D(p[left], q[left], method=cv2.RANSAC, ransacReprojThreshold=slack,
                                            maxIters=1000, confidence=.995, refineIters=10)
        if m is None or ok.sum() < 8:
            break
        ids = left[ok.ravel() > 0]
        cells = {tuple(c) for c in cell[ids]}
        edge = {tuple(c) for c in cell[ids[rim[ids]]]}
        # Неподвижное за весь план почти всегда фон. Ранее выбранный фон удерживает выбор.
        still = np.abs(screen(np.vstack([m, [0, 0, 1]])@base)-screen(np.eye(3))).max() < 1.5
        mine = float(held[ids].sum()/max(1, held.sum()))
        groups.append(((len(cells)+2*len(edge))*(1+still)*(1+2*mine), m, ids, len(cells)))
        left = left[ok.ravel() == 0]
    if not groups:
        return None
    groups.sort(key=lambda g: -g[0])
    score, m, ids, spread = groups[0]
    every = len({tuple(c) for c in cell})
    conf = min(ramp(len(ids), 8, 30), ramp(spread/every, .15, .5), ramp(len(ids)/len(p), .15, .4))
    rival = 0.
    for other in groups[1:]:
        apart = np.abs(screen(other[1])-screen(m)).max()
        if apart > 3:
            rival = max(rival, other[0]/score)
    conf *= 1-ramp(rival, .65, 1)
    fit = p[ids]@m[:, :2].T+m[:, 2]
    residual = float(np.sqrt(((fit-q[ids])**2).sum(1).mean()))
    return m, ids, conf, rival, residual


def register(cv2, frames, times, lo, ignore, gap):
    """Движение фона относительно первого кадра плана на уменьшенных кадрах."""
    n, h, w = frames.shape
    size, centre = np.array([w, h]), np.array([w-1, h-1])/2
    mask = np.full((h, w), 255, np.uint8)
    for x0, y0, x1, y1 in ignore:
        mask[int(y0*h):math.ceil(y1*h), int(x0*w):math.ceil(x1*w)] = 0

    def features(image):
        # Поровну на ячейку: контрастный актёр или надпись не вытесняют мягкий фон.
        found = []
        for y in range(8):
            for x in range(6):
                box = np.s_[y*h//8:(y+1)*h//8, x*w//6:(x+1)*w//6]
                got = cv2.goodFeaturesToTrack(image[box], 10, .05, max(5, min(w, h)//50), mask=mask[box])
                if got is not None:
                    found.append(got[:, 0]+[x*w//6, y*h//8])
        points = np.concatenate(found).astype(np.float32) if found else np.empty((0, 2), np.float32)
        weak = cv2.cornerMinEigenVal(image, 5)
        return points[[weak[int(y), int(x)] > 2e-5 for x, y in points]] if len(points) else points

    base = np.eye(3)
    ref = cur = features(frames[0])
    held = np.ones(len(ref), bool)
    fresh, good = len(ref), 0
    rows = {0: [0., 0., 1., 0., float(len(ref) >= 10), 0., 0.]}
    seeds = (0, ref)
    for i in range(1, n):
        if times[lo+i]-times[lo+good] > max(gap, 1.5*(times[lo+i]-times[lo+i-1])):
            break
        if len(cur) < 10:
            rows[i] = None
            continue
        q, a, _ = cv2.calcOpticalFlowPyrLK(frames[good], frames[i], cur[:, None], None, winSize=(21, 21), maxLevel=4)
        back, b, _ = cv2.calcOpticalFlowPyrLK(frames[i], frames[good], q, None, winSize=(21, 21), maxLevel=4)
        q = q[:, 0]
        ok = ((a & b).ravel() > 0) & (np.hypot(*(back[:, 0]-cur).T) < .6) & ((q >= 0) & (q < size)).all(1)
        found = background(cv2, ref[ok], q[ok], size, held[ok], base) if ok.sum() >= 10 else None
        if found is None or found[2] < .3:
            rows[i] = None
            continue
        m, ids, conf, rival, residual = found
        total = np.vstack([m, [0, 0, 1]])@base
        s = similarity(total[:2], centre)
        rows[i] = [s[0]/w, s[1]/h, s[2], s[3], conf, rival, residual]
        keep = np.flatnonzero(ok)
        belongs = np.zeros(len(keep), bool)
        belongs[ids] = True
        ref, cur, good = ref[keep], q[keep], i
        held = belongs if conf >= .5 else held[keep]
        if seeds[0] == 0 and np.array_equal(base, np.eye(3)):
            seeds = (0, ref[belongs])
        if len(ref) < .5*fresh:
            # Новый набор: прежний фон остаётся предпочтительным, остальное получает равные права.
            new = features(frames[i])
            near = np.array([np.hypot(*(cur[held]-p).T).min() < 12 if held.any() else False for p in new], bool)
            ref = cur = new
            held, fresh, base = near if near.any() else np.ones(len(new), bool), len(new), total
    return rows, (seeds[1]+.5)/size


def classify(times, rows, size):
    """Тип по экранному движению. Наезд и зум, панорама и проезд здесь неразличимы."""
    got = [i for i, r in sorted(rows.items()) if r and r[4] >= .5]
    span = times[max(got)]-times[min(got)] if got else 0
    info = dict(kind="неопределённый", measured=len(got), seconds=round(span, 3))
    if len(got) < 4 or len(got) < .6*len(times):
        return dict(info, note="мало надёжных кадров")
    a = np.array([rows[i][:4] for i in got])
    t = np.array([times[i] for i in got])
    diag = float(np.hypot(*size))
    path = corners(a, size)
    move = np.percentile(np.sqrt(((path-path[0])**2).sum(2)).max(1), 90)
    u = (t-t[0])/(t[-1]-t[0])*2-1
    signal = np.column_stack([a[:, :2]*size, np.log(a[:, 2])*diag/2, np.radians(a[:, 3])*diag/2])
    design = np.vander(u, min(4, len(got)-1))
    smooth = design@np.linalg.lstsq(design, signal, rcond=None)[0]
    shake = float(np.sqrt(((signal-smooth)**2).sum(1).mean()))
    net = smooth[-1]-smooth[0]
    # Слишком короткий план не отличает дрожание от начала движения.
    info.update(corner_shift_px=round(float(move), 2), shake_px=round(shake, 3),
                shift_px=[round(float(v), 2) for v in net[:2]], scale=round(float(np.exp(net[2]*2/diag)), 4),
                roll_deg=round(float(np.degrees(net[3]*2/diag)), 3))
    slide, zoom, roll = float(np.hypot(*net[:2])), abs(float(net[2])), abs(float(net[3]))
    shaky = shake > .0012*diag
    if move < .004*diag:
        kind = "статичный"
    elif shaky and shake > .08*max(slide, zoom, roll):
        kind = "ручная камера"
    elif max(slide, zoom, roll) < .004*diag:
        kind = "возвратное движение"
    elif zoom >= max(slide, roll):
        kind = "наезд" if net[2] > 0 else "отъезд"
    elif slide >= roll:
        kind = "панорама"
        info["camera_turns"] = (("влево" if net[0] > 0 else "вправо") if abs(net[0]) >= abs(net[1])
                                else ("вверх" if net[1] > 0 else "вниз"))
    else:
        kind = "вращение"
    parts = dict(сдвиг=slide, масштаб=zoom, поворот=roll, дрожание=shake if shaky else 0)
    info.update(kind=kind, components={k: round(v, 2) for k, v in parts.items() if v > .003*diag})
    if span < .5:
        info["note"] = "план короче 0.5 с: тип предварительный"
    return info


def camera(args):
    cv2 = vision()
    meta, times, bounds = opened(args.ledger, args.source)
    if not 0 < args.px < 100 or args.gap < 0:
        raise ValueError("Проверь --px и --gap")
    for x0, y0, x1, y1 in args.ignore:
        if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
            raise ValueError("--ignore: X0 Y0 X1 Y1 в долях кадра")
    size = np.array(meta["size"])
    k = min(1, 720/min(size))
    small = tuple(int(round(v*k)) for v in size)

    def convert(frame):
        image = grey(frame)
        return cv2.resize(image, small, interpolation=cv2.INTER_AREA) if k < 1 else image

    sure, rows, plans, seeds = {}, [None]*meta["count"], [], []
    for index, lo, hi, frames in shots(args.source, meta, bounds, range(len(bounds)), convert):
        got, marks = register(cv2, frames, times, lo, args.ignore, args.gap)
        for i, r in got.items():
            if r:
                rows[lo+i] = [round(float(v), 6) for v in r]
                if r[4] >= .5:
                    sure[lo+i] = r[:4]
        info = classify(times[lo:hi], got, size)
        rival = max((r[5] for r in got.values() if r), default=0)
        if rival > .35:
            info["layers"] = "есть второй слой движения: актёр, титр или параллакс"
        plans.append(dict(shot=index, start=lo, stop=hi, **info,
                          max_rival=round(rival, 3),
                          residual_px=round(max((r[6] for r in got.values() if r), default=0)/k, 3)))
        # По одной хорошей точке фона на ячейку: заготовка для points.
        taken = set()
        for x, y in marks:
            cell = int(x*3), int(y*3)
            if cell not in taken and .05 < x < .95 and .05 < y < .95:
                taken.add(cell)
                seeds.append([f"bg.s{index+1:03}_{len(taken)}_xy", lo, round(float(x), 6), round(float(y), 6)])
    tracks = {}
    if sure:
        tracks["camera.screen"] = segments(times, sure, bounds, args.px, lambda a, b: np.sqrt(
            ((corners(a, size)-corners(b, size))**2).sum(2)).max(1))
    publish(args.out, meta, tracks, dict(
        kind="camera", fields=["dx", "dy", "scale", "roll_deg", "confidence", "rival", "residual_px_working"],
        thin_px=args.px, shots=plans, rows=rows))
    if seeds:
        reel.write(args.out / "seeds.json", dict(version=1, seeds=seeds))
    for p in plans:
        print(f"План {p['shot']+1} [{p['start']}, {p['stop']}): {p['kind']}, измерено {p['measured']} из {p['stop']-p['start']}"
              + (f", сдвиг {p['shift_px']} px, масштаб {p['scale']}, дрожание {p['shake_px']} px" if "scale" in p else ""))
    return 0 if all(p["measured"] == p["stop"]-p["start"] and p["kind"] != "неопределённый" for p in plans) else 2


# --- люди ----------------------------------------------------------------------------------------

def detector(folder, people, minimum):
    """MediaPipe Tasks в режиме отдельных кадров: без скрытого сглаживания и переноса через склейку."""
    if folder is None or not folder.is_dir():
        raise ValueError("Укажи --models DIR с файлами face_landmarker.task, hand_landmarker.task, "
                         "pose_landmarker_*.task. Пакет mediapipe их не содержит, скрипт ничего не скачивает")
    files = {kind: sorted(folder.glob(mask)) for kind, mask in MODELS.items()}
    if not any(files.values()):
        raise ValueError(f"В {folder} нет моделей: {', '.join(MODELS.values())}")
    for kind, found in files.items():
        if len(found) > 1:
            raise ValueError(f"Оставь одну модель {kind}: {[f.name for f in found]}")
    try:
        import mediapipe as mp
        from mediapipe.tasks import python as tasks
        from mediapipe.tasks.python import vision as v
    except ImportError as exc:
        raise ValueError("Для людей нужен пакет: pip install mediapipe") from exc

    def base(kind):
        # Буфер вместо пути: кириллица в пути Windows не мешает.
        return tasks.BaseOptions(model_asset_buffer=files[kind][0].read_bytes())
    tools = {}
    try:
        if files["face"]:
            tools["face"] = v.FaceLandmarker.create_from_options(v.FaceLandmarkerOptions(
                base_options=base("face"), num_faces=people, min_face_detection_confidence=minimum,
                min_face_presence_confidence=minimum, output_face_blendshapes=True))
        if files["hand"]:
            tools["hand"] = v.HandLandmarker.create_from_options(v.HandLandmarkerOptions(
                base_options=base("hand"), num_hands=2*people, min_hand_detection_confidence=minimum,
                min_hand_presence_confidence=minimum))
        if files["pose"]:
            tools["pose"] = v.PoseLandmarker.create_from_options(v.PoseLandmarkerOptions(
                base_options=base("pose"), num_poses=people, min_pose_detection_confidence=minimum,
                min_pose_presence_confidence=minimum))
    except (RuntimeError, ValueError, OSError) as exc:
        for tool in tools.values():
            tool.close()
        raise ValueError(f"Модель не открылась: {exc}") from exc

    def detect(frame):
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(frame.to_ndarray(format="rgb24")))
        found = []
        if "face" in tools:
            r = tools["face"].detect(image)
            for j, marks in enumerate(r.face_landmarks):
                blend = {c.category_name: c.score for c in r.face_blendshapes[j]} if r.face_blendshapes else {}
                extra = {}
                if blend:
                    extra = dict(blink=[blend["eyeBlinkLeft"], blend["eyeBlinkRight"]], jaw=[blend["jawOpen"]])
                # У точек лица нет собственной уверенности: 1 означает лишь "лицо найдено".
                found.append(("face", {n: (marks[i].x, marks[i].y, 1.) for n, i in FACE.items()}, extra, None))
        if "hand" in tools:
            r = tools["hand"].detect(image)
            for marks, side in zip(r.hand_landmarks, r.handedness):
                found.append(("hand", {n: (marks[i].x, marks[i].y, float(side[0].score)) for n, i in HAND.items()}, {}, None))
        if "pose" in tools:
            for marks in tools["pose"].detect(image).pose_landmarks:
                found.append(("pose", {n: (marks[i].x, marks[i].y, min(marks[i].visibility or 0, marks[i].presence or 0))
                                       for n, i in POSE.items()}, {}, None))
        return found

    def close():
        for tool in tools.values():
            tool.close()
    return detect, close, {k: [f[0].name, reel.digest(f[0])] for k, f in files.items() if f}


def assign(found, slots, size, limit):
    """Ближайший к прежнему положению слот того же вида. Между планами личность не переносим."""
    pairs = []
    for j, (kind, marks, *_) in enumerate(found):
        centre = np.mean([m[:2] for m in marks.values()], 0)*size
        for name, old in slots.items():
            if name.startswith(kind):
                pairs.append((float(np.hypot(*(centre-old))), j, name))
    taken = {}
    for apart, j, name in sorted(pairs):
        if apart <= limit and j not in taken and name not in taken.values():
            taken[j] = name
    for j, (kind, marks, *_) in enumerate(found):
        if j not in taken:
            k = sum(name.startswith(kind) for name in slots)
            taken[j] = f"{kind}{k}"
        slots[taken[j]] = np.mean([m[:2] for m in marks.values()], 0)*size
    return taken


def sides(rows, prefix, size):
    """Анатомическая сторона кисти только по совпадению с запястьем позы."""
    votes = {}
    for (name, i), r in rows.items():
        if not name.startswith(prefix+".hand") or not name.endswith(".wrist_xy"):
            continue
        near = [(float(np.hypot(*((np.array(r[:2])-p[:2])*size))), other[-4]) for other in {n for n, j in rows if j == i}
                if other.startswith(prefix+".pose") and ".wrist_" in other and (p := rows[other, i])[2] >= .5]
        if near and min(near)[0] < .06*max(size):
            votes.setdefault(name.rsplit(".", 1)[0], []).append(min(near)[1])
    return {k: max(set(v), key=v.count) for k, v in votes.items() if max(map(v.count, v)) >= .8*len(v)}


def observe(frames, meta, bounds, detect, size):
    """Сырые наблюдения {(имя, кадр): (x, y, уверенность)} и числовые каналы лица."""
    rows, extras, hands = {}, {}, {}
    for k, (lo, hi) in enumerate(bounds):
        slots, prefix = {}, f"s{k+1:03}"
        for i in range(lo, hi):
            found = detect(next(frames))
            names = assign(found, slots, size, .12*max(size))
            for j, (_, marks, extra, _) in enumerate(found):
                for part, (x, y, c) in marks.items():
                    rows[f"{prefix}.{names[j]}.{part}_xy", i] = (x, y, c if 0 <= x < 1 and 0 <= y < 1 else 0.)
                for part, values in extra.items():
                    extras[f"{prefix}.{names[j]}.{part}", i] = values
        hands.update(sides(rows, prefix, size))
    return rows, extras, hands


def people(args, source=detector):
    meta, times, bounds = opened(args.ledger, args.source)
    if not 0 < args.px < 100 or not 0 < args.min <= 1 or not 1 <= args.people <= 8:
        raise ValueError("Проверь --px, --min и --people")
    size = np.array(meta["size"])
    detect, close, models = source(args.models, args.people, args.min)
    frames = reel.sequence(args.source, meta["start"], meta["count"])
    try:
        rows, extras, hands = observe(frames, meta, bounds, detect, size)
    finally:
        frames.close()
        close()
    tracks, raw = {}, {}
    for name in sorted({n for n, _ in rows}):
        mine = {i: r for (n, i), r in rows.items() if n == name}
        raw[name] = [[round(float(v), 6) for v in mine[i]] if i in mine else None for i in range(meta["count"])]
        sure = {i: r[:2] for i, r in mine.items() if r[2] >= args.min}
        if sure:
            tracks[name] = segments(times, sure, bounds, args.px, pixels(size))
    for name in sorted({n for n, _ in extras}):
        mine = {i: r for (n, i), r in extras.items() if n == name}
        tracks[name] = segments(times, mine, bounds, .03, lambda a, b: np.abs(a-b).max(1))
    publish(args.out, meta, tracks, dict(
        kind="people", basis="model", fields=["x", "y", "confidence"], min_confidence=args.min, thin_px=args.px,
        models=models, hand_side=hands, rows=raw,
        notes=["Модель дорисовывает закрытые суставы, это не измерение",
               "У точек лица уверенность 1 означает только найденное лицо",
               "Номер человека действует внутри одного плана"]))
    for name in sorted({n.rsplit(".", 1)[0] for n in raw}):
        frames_seen = {i for n, i in rows if n.startswith(name+".")}
        print(f"{name}: найден на {len(frames_seen)} кадрах" + (f", сторона {hands[name]}" if name in hands else ""))
    if not raw:
        print("Никого не найдено")
    return 0 if raw else 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("points", help="Провести точки от затравок внутри плана")
    c = sub.add_parser("camera", help="Оценить экранное движение фона и тип плана")
    h = sub.add_parser("people", help="Лицо, кисти и поза через MediaPipe")
    for item in (p, c, h):
        item.add_argument("ledger", type=Path, help="Папка с timing.json")
        item.add_argument("source", type=Path, help="Тот же MP4")
        if item is p:
            item.add_argument("seeds", type=Path)
        item.add_argument("out", type=Path, help="Новая папка результата")
        item.add_argument("--px", type=float, default=3 if item is h else 1, help="Допуск прореживания в пикселях")
    p.add_argument("--patch", type=int, help="Сторона окна, нечётная. По умолчанию 3%% меньшей стороны")
    p.add_argument("--sheets", action="store_true", help="Листы с отметками")
    for item in (p, h):
        item.add_argument("--min", type=float, default=.5, help="Нижняя уверенность для plan.json")
    for item in (p, c):
        item.add_argument("--gap", type=float, default=1.5 if item is p else .5, help="Сколько секунд искать потерянное")
    c.add_argument("--ignore", type=float, nargs=4, action="append", default=[], metavar=("X0", "Y0", "X1", "Y1"),
                   help="Прямоугольник надписи или актёра в долях кадра")
    h.add_argument("--models", type=Path, help="Папка с файлами .task")
    h.add_argument("--people", type=int, default=1)
    args = parser.parse_args()
    if args.out.exists():
        raise ValueError(f"Каталог уже есть: {args.out}")
    return dict(points=points, camera=camera, people=people)[args.cmd](args)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        sys.exit(main())
    except (ValueError, OSError, KeyError, TypeError, IndexError, ZeroDivisionError, av.FFmpegError) as exc:
        sys.exit(f"Ошибка: {exc}")
