"""Измерить сходство рендера с видеореференсом по отдельным каналам и найти худшие кадры."""
import argparse
from bisect import bisect_right
import csv
from fractions import Fraction as F
import math
from pathlib import Path
import sys

import av
import numpy as np
from PIL import Image, ImageDraw, ImageFont

import reel
from shotmap import read

CHANNELS = ("structure", "edges", "palette", "exposure", "motion")
RU = dict(structure="композиция", edges="контуры", palette="палитра", exposure="экспозиция", motion="движение")
# Ниже порога канал стоит смотреть глазами. Откуда числа: references/likeness.md.
REVIEW = dict(structure=90, edges=90, palette=80, exposure=80, motion=90)
CALM = 3        # кадра: движение усредняем, чтобы одиночный повтор кадра не забивал список
NOISE = 2.0     # балла: меньшее изменение между версиями не отличаем от шума перекодирования
REACH = 8       # радиус поиска контура в точках своего масштаба
LOCAL = 60      # композиция отдельной зоны: ниже этого там, скорее всего, нет нужного предмета
LAGS = 6        # кадров в каждую сторону при поиске запаздывания
CAVEAT = ("Это измерение отличий от референса, а не оценка художественного качества. "
          "priority служит только для сортировки кадров, решение принимай по каналам и листам.")
LINEAR = np.array([v/12.92 if v <= .04045 else ((v+.055)/1.055)**2.4 for v in np.arange(256)/255], np.float32)
XYZ = np.array([[.4124, .3576, .1805], [.2126, .7152, .0722], [.0193, .1192, .9505]], np.float32)
WHITE = XYZ.sum(1)
SIDES = np.array([[1, 0, .7071, .7071], [0, 1, .7071, -.7071]], np.float32)


def box(a, k):
    h, w = a.shape[:2]
    return a.reshape(h//k, k, w//k, k, *a.shape[2:]).mean((1, 3))


def curve(t):
    return np.where(t > .008856, np.cbrt(t), 7.787*t + 16/116)


def working_size(size, limit):
    scale = min(1, limit/max(size))
    return tuple(max(64, 16*round(v*scale/16)) for v in size)


def shrink(frame, size):
    """Кадр в рабочем размере после поворота контейнера."""
    w, h = size[::-1] if frame.rotation % 180 else size
    a = frame.reformat(w, h, "rgb24", interpolation="AREA", src_colorspace=reel.matrix(frame)).to_ndarray()
    return np.rot90(a, frame.rotation//90 % 4)


def keep_map(size, masks):
    w, h = size
    keep = np.ones((h, w), np.float32)
    for x0, y0, x1, y1 in masks or []:
        if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
            raise ValueError("Маска: X0 Y0 X1 Y1 в долях кадра, X0<X1 и Y0<Y1")
        keep[int(y0*h):math.ceil(y1*h), int(x0*w):math.ceil(x1*w)] = 0
    if keep.mean() < .1:
        raise ValueError("Маска закрывает больше 90% кадра")
    return keep


def contour(z):
    """Тонкие контуры: сила после подавления немаксимумов и бит направления (8 секторов на 180°)."""
    p = np.pad(z, 2, mode="edge")
    p = (p[:-2] + 2*p[1:-1] + p[2:])/4
    p = (p[:, :-2] + 2*p[:, 1:-1] + p[:, 2:])/4
    gx, gy = (p[1:-1, 2:] - p[1:-1, :-2])/2, (p[2:, 1:-1] - p[:-2, 1:-1])/2
    force = np.sqrt(gx*gx + gy*gy)
    ax, ay, q = np.abs(gx), np.abs(gy), np.pad(force, 1)
    flat, steep = ay < .41421*ax, ax <= .41421*ay
    rising = gx*gy > 0
    peak = np.zeros(force.shape, bool)
    for side, a, b in ((flat, q[1:-1, 2:], q[1:-1, :-2]), (steep, q[2:, 1:-1], q[:-2, 1:-1]),
                       (~flat & ~steep & rising, q[2:, 2:], q[:-2, :-2]),
                       (~flat & ~steep & ~rising, q[2:, :-2], q[:-2, 2:])):
        peak |= side & (force >= a) & (force > b)
    at = np.flatnonzero(peak & (force > 1))     # порог контура не опускается ниже .7*1.5
    turn = np.arctan2(gy.ravel()[at], gx.ravel()[at]) % np.pi/np.pi*8
    bits = np.zeros(force.size, np.uint8)
    bits[at] = np.left_shift(np.uint8(1), np.minimum(turn, 7).astype(np.uint8))
    bits = bits.reshape(force.shape)
    return np.where(peak, force, 0), bits


def grow(a, diagonal):
    b = a.copy()
    b[1:] |= a[:-1]
    b[:-1] |= a[1:]
    c = b if diagonal else a
    d = b.copy() if diagonal else b
    d[:, 1:] |= c[:, :-1]
    d[:, :-1] |= c[:, 1:]
    return d


def distance(here, there, level, keep):
    """Расстояние от сильных контуров here до ближайших похоже направленных контуров there."""
    at = np.flatnonzero((here[0] > level) & (keep > .99))
    bits = here[1].ravel()[at]
    target = there[1]*(there[0] > .7*level)
    target = target | target << 1 | target >> 7 | target >> 1 | target << 7
    target[keep < .99] = 255    # о закрытой области ничего не утверждаем
    result = np.full(at.size, REACH, np.float32)
    for r in range(REACH):
        hit = (target.ravel()[at] & bits) > 0
        result[hit & (result == REACH)] = r
        target = grow(target, r % 2)
    return at, result


def features(rgb, keep):
    lin = LINEAR[rgb]
    light = 116*curve(lin @ XYZ[1]) - 16
    total = keep.sum()
    mean = float((light*keep).sum()/total)
    spread = math.sqrt(float(((light - mean)**2*keep).sum()/total))
    gain = 20/max(spread, 4)
    z = (light - mean)*gain*keep   # смена экспозиции в L* почти линейна и здесь сокращается
    solid = box(keep, 8)
    low = box(lin*keep[..., None], 8)/np.maximum(solid, 1e-6)[..., None]
    fx, fy, fz = np.moveaxis(curve(low @ XYZ.T/WHITE), 2, 0)
    z4 = box(z, 4)
    return dict(gain=gain, solid=solid > .5, light=116*fy - 16, ab=np.stack([500*(fx - fy), 200*(fy - fz)], 2),
                z=[z4, box(z4, 2), box(z4, 4)], fine=contour(z), rough=contour(z4))


def window(a, k=7):
    """Среднее в окне k×k с повтором края."""
    for axis in (0, 1):
        pad = [(0, 0), (0, 0)]
        pad[axis] = (k//2 + 1, k//2)
        s = np.pad(a, pad, mode="edge").cumsum(axis, dtype=np.float64)
        a = (s[k:] - s[:-k])/k if axis == 0 else (s[:, k:] - s[:, :-k])/k
    return a


def similarity(a, b):
    """Контраст и структура SSIM. Среднюю яркость окна не учитываем."""
    ma, mb = window(a), window(b)
    va, vb = window(a*a) - ma*ma, window(b*b) - mb*mb
    return np.clip((2*(window(a*b) - ma*mb) + 9)/(va + vb + 9), 0, 1)


def pool(a, grid):
    for axis, n in enumerate(grid[::-1]):
        a = np.add.reduceat(a, np.arange(n)*a.shape[axis]//n, axis)
    return a


def flow(now, old, change, solid, grid):
    """Одна скорость на зону сетки по Лукасу и Канаде, в точках карты 1/8 за кадр."""
    middle = np.where(solid, (now["light"] + old["light"])/2, now["light"][solid].mean())*now["gain"]
    gy, gx = np.gradient(window(middle, 3))
    inner = window(solid.astype(np.float32), 3) > .99
    xx, yy, xy, xt, yt = (pool(v*inner, grid) for v in (gx*gx, gy*gy, gx*gy, gx*change, gy*change))
    calm = .05*(xx + yy) + .04*solid.size/(grid[0]*grid[1])     # в гладкой зоне скорость стремится к нулю
    xx, yy = xx + calm, yy + calm
    return np.stack([xy*yt - yy*xt, xy*xt - xx*yt], 2)/(xx*yy - xy*xy)[..., None]


def zone(cells, weight):
    """Худшая клетка: столбец A.. слева, строка 1.. сверху. Почти закрытые маской пропускаем."""
    cells = np.where(weight > .25*weight.max(), np.abs(cells), 0)
    y, x = np.unravel_index(int(cells.argmax()), cells.shape)
    return f"{chr(65 + x)}{y + 1}" if cells[y, x] > 1e-6 else ""


def contour_gap(r, t, keep, grid):
    """Средний промах контуров 0..REACH, доли потерянных и лишних, карта по зонам."""
    level = max(1.5, float(np.percentile(r[0][keep > .99], 96)))
    parts = distance(r, t, level, keep), distance(t, r, level, keep)
    n = sum(d.size for _, d in parts)
    gaps, counts = np.zeros(r[0].size, np.float32), np.zeros(r[0].size, np.float32)
    for at, d in parts:
        gaps[at] += d
        counts[at] += 1
    gaps, counts = (pool(v.reshape(r[0].shape), grid) for v in (gaps, counts))
    near = np.concatenate([d for _, d in parts])
    near = near[near < REACH]
    return dict(mean=sum(float(d.sum()) for _, d in parts)/n if n else 0., parts=parts,
                lost=[float((d == REACH).mean()) if d.size else 0. for _, d in parts],
                px=float(near.mean()) if near.size else None,
                cells=gaps/(counts + .25*counts.mean() + 1e-6))


def compare(r, t, keep, grid, past=None, trail=None):
    """Каналы одного кадра: баллы 0..100, величины в единицах и зона худшего отличия."""
    weight = {k: box(keep, k) for k in (4, 8, 16)}
    share = {k: np.maximum(pool(w, grid), 1e-6) for k, w in weight.items()}
    score, zones, maps, raw = {}, {}, {}, {}

    loss = [(1 - similarity(a, b), k) for a, b, k in zip(r["z"], t["z"], (4, 8, 16))]
    loss.append((np.minimum(1, np.abs(r["z"][2] - t["z"][2])/30), 16))
    score["structure"] = 100*(1 - sum(float((m*weight[k]).sum()/weight[k].sum()) for m, k in loss)/4)
    cells = sum(pool(m*weight[k], grid)/share[k] for m, k in loss)/4
    zones["structure"] = zone(cells, share[16])
    raw["_cells"] = np.where(share[16] > .25*share[16].max(), 100*(1 - cells), np.nan)
    maps["structure"] = [m for m, _ in loss]

    fine, rough = (contour_gap(r[k], t[k], m, grid) for k, m in (("fine", keep), ("rough", weight[4])))
    score["edges"] = 100*(1 - (fine["mean"] + rough["mean"])/2/REACH)
    zones["edges"] = zone(fine["cells"] + rough["cells"], share[4])
    raw.update(edge_px=fine["px"], edge_lost=fine["lost"][0], edge_extra=fine["lost"][1])
    maps["edges"] = fine["parts"]

    solid = r["solid"]
    cells = lambda m: pool(np.where(solid, m, 0), grid)/share[8]
    x, y = r["light"][solid], t["light"][solid]
    k = float(np.clip((x.mean() + 16)/(y.mean() + 16), .5, 2))
    a, b = r["ab"], t["ab"]*k    # цветность при той же экспозиции
    color = float(np.abs(np.diff([np.sort(v[solid] @ SIDES, axis=0) for v in (a, b)], axis=0)).mean())
    score["palette"] = 100*math.exp(-color/12)
    maps["palette"] = np.hypot(*np.moveaxis(b - a, 2, 0))*solid
    zones["palette"] = zone(np.hypot(*(cells((b - a)[..., i]) for i in (0, 1))), share[8])
    mean = (b - a)[solid].mean(0)
    chroma = [float(np.hypot(*v[solid].T).mean()) for v in (a, b)]
    raw.update(color=color, da=float(mean[0]), db=float(mean[1]), chroma=(chroma[1] + 1)/(chroma[0] + 1))

    tone = float(np.abs(np.sort(x) - np.sort(y)).mean())
    score["exposure"] = 100*math.exp(-tone/15)
    maps["exposure"] = np.where(solid, t["light"] - r["light"], 0)
    zones["exposure"] = zone(cells(maps["exposure"]), share[8])
    raw.update(tone=tone, dL=float((y - x).mean()), ev=3*math.log2((y.mean() + 16)/(x.mean() + 16)))

    score["motion"] = None
    if past:
        both = solid & past[0]["solid"]
        u, v = ((now["light"] - old["light"])*now["gain"]*both for now, old in zip((r, t), past))
        speeds = [np.dstack([flow(a, b, d, both, grid), pool(np.abs(d), grid)/share[8]])
               for a, b, d in zip((r, t), past, (u, v))]
        raw["_flow"] = [a.ravel() for a in speeds]
        trail = [] if trail is None else trail
        trail[:] = [*trail, speeds][-CALM:]
        left, right = np.mean(trail, 0)
        energy = left[..., 2], right[..., 2]
        left, right = left[..., :2], right[..., :2]
        speed = [np.hypot(*np.moveaxis(d, 2, 0)) for d in (left, right)]
        gap = np.hypot(*np.moveaxis(right - left, 2, 0)), np.abs(energy[1] - energy[0])
        # Поток ловит направление и скорость, энергия ловит дрожь и локальную жизнь без общего сдвига.
        losses = [g/(sum(float(d.sum()) for d in pair) + floor*g.size)
                  for g, pair, floor in zip(gap, (speed, energy), (.03, .25))]
        score["motion"] = 100*(1 - sum(float(g.sum()) for g in losses)/2)
        zones["motion"] = zone(sum(losses), share[8])
        y, x = (int(zones["motion"][1:]) - 1, ord(zones["motion"][0]) - 65) if zones["motion"] else (0, 0)
        raw.update(motion_ratio=(float(energy[1].sum()) + .05*energy[1].size)/(float(energy[0].sum()) + .05*energy[0].size),
                   move_ref=left[y, x]*8, move_take=right[y, x]*8)
        maps["motion"] = window(np.abs(v)) - window(np.abs(u))
    severity = {c: (100 - v)/(100 - REVIEW[c]) for c, v in score.items() if v is not None}
    return dict(score=score, zones=zones, raw=raw, maps=maps, severity=severity,
                channel=max(severity, key=severity.get),
                priority=math.sqrt(sum(v*v for v in severity.values())/len(severity)))


def lag(series):
    """Сдвиг рендера во времени по корреляции скоростей зон внутри плана. Плюс: рендер отстаёт."""
    found = {}
    a, b = (np.array(v, np.float32) for v in zip(*series)) if series else ([], [])
    for k in range(-LAGS, LAGS + 1):
        n = len(a) - abs(k)
        if n >= 8:
            x, y = a[max(0, -k):][:n], b[max(0, k):][:n]
            x, y = x - x.mean(0), y - y.mean(0)
            found[k] = float((x*y).sum()/math.sqrt(float((x*x).sum()*(y*y).sum()) + 1e-3))
    best = max(found, key=lambda k: (found[k], -abs(k)), default=0)
    if not found or found[best] < .4 or best and found[best] - found[0] < .05:
        return dict(frames=None, match=rounded(found.get(best)), match_at_zero=rounded(found.get(0)))
    return dict(frames=best, match=rounded(found[best]), match_at_zero=rounded(found[0]))


def held(series, first):
    """Одиночные почти повторённые кадры: [в референсе, в рендере]. Общая остановка сюда не входит."""
    result = []
    for values in zip(*series):
        force = np.array(values).reshape(len(values), -1, 3)[..., 2].mean(1)
        near = np.lib.stride_tricks.sliding_window_view(np.pad(force, 2, mode="reflect"), 5) if len(force) > 4 else []
        result.append([first + i for i, v in enumerate(near) if v[2] < .3*np.median(v) and np.median(v) > .1])
    return result or [[], []]


def frames(path, meta, start, closed):
    """Кадры по порядку с проверкой часов относительно timing.json."""
    n, origin, i = meta["count"], None, -1
    with av.open(str(path)) as c:
        c.streams.video[0].codec_context.thread_type = "AUTO"
        for i, frame in enumerate(c.decode(video=0), -start):
            if i < 0:
                continue
            if i == n:
                break
            origin = reel.at(frame) if origin is None else origin
            if reel.at(frame) - origin != F(meta["pts"][i]):
                raise ValueError(f"{path}: другое время кадра {i}. Сначала устрани ошибки reel.py audit")
            yield frame
        if i + 1 < n or closed and i >= n:
            raise ValueError(f"{path}: {'меньше' if i + 1 < n else 'больше'} {n} кадров. "
                             "Сначала устрани ошибки reel.py audit")


def probe(path, full):
    """Проверить пропорции показа. Черновик меньшего размера допустим."""
    with av.open(str(path)) as c:
        frame = next(c.decode(video=0), None) if c.streams.video else None
        if frame is None:
            raise ValueError(f"Нет видеокадров: {path}")
        if frame.rotation % 90:
            raise ValueError(f"{path}: поворот не кратен 90 градусам")
        w, h = (frame.height, frame.width) if frame.rotation % 180 else (frame.width, frame.height)
        matrix = int(frame.colorspace)      # 2: в файле не указана
    if abs(w*full[1]/(h*full[0]) - 1) > .01:
        raise ValueError(f"{path}: пропорции {w}x{h} не совпадают с референсом {full[0]}x{full[1]}")
    return dict(file=path.name, sha256=reel.digest(path), size=[w, h], matrix=matrix)


def walk(job, wanted=None):
    """Синхронный проход. В памяти только текущие и предыдущие признаки."""
    meta = job["meta"]
    runs = [frames(job["source"], meta, meta["start"], False), *(frames(p, meta, 0, True) for p in job["paths"])]
    starts, old = {0, *meta["cuts"]}, None
    trails = [[] for _ in job["paths"]]
    for i, group in enumerate(zip(*runs, strict=True)):
        if wanted is not None and wanted.isdisjoint(range(i, i + CALM + 1)):
            old = None
            continue
        keep = job["keep"][job["span"][0] <= i < job["span"][1]]
        pixels = [shrink(frame, job["size"]) for frame in group]
        now = [features(a, keep) for a in pixels]
        if i in starts or old is None:
            trails = [[] for _ in trails]
        found = [compare(now[0], t, keep, job["grid"], None if i in starts or old is None else (old[0], old[j]),
                         trails[j - 1]) for j, t in enumerate(now[1:], 1)]
        if wanted is None or i in wanted:
            yield i, found, pixels
        old = now


def rounded(v, digits=2):
    return None if v is None else round(float(v), digits)


def middle(rows, name, where="score", level=50):
    values = [row[where][name] for row in rows if row[where].get(name) is not None]
    return rounded(np.percentile(values, level)) if values else None


def delta(row, c):
    now, old = (r["score"][c] for r in row)
    return np.nan if now is None else now - old


def shots(meta, rows, lags):
    result = []
    for k, (lo, hi) in enumerate(zip([0, *meta["cuts"]], [*meta["cuts"], meta["count"]])):
        part = [row[0] for row in rows[lo:hi]]
        item = {"id": f"shot-{k + 1:03}", "in": lo, "out_exclusive": hi,
                "score": {c: middle(part, c) for c in CHANNELS},
                "low10": {c: middle(part, c, level=10) for c in CHANNELS},
                "worst_frame": lo + max(range(hi - lo), key=lambda j: part[j]["priority"]),
                "measure": {c: middle(part, c, "raw") for c in MEASURES}, "lag": lag(lags[0][k]),
                "held": dict(zip(("source", "take"), held(lags[0][k], lo + 1)))}
        cells = np.median([p["raw"]["_cells"] for p in part], 0)
        low = [(float(v), f"{chr(65 + x)}{y + 1}") for (y, x), v in np.ndenumerate(cells) if v < LOCAL]
        item["weak_zones"] = {name: rounded(v) for v, name in sorted(low)[:6]}
        item["review"] = [c for c, v in item["score"].items() if v is not None and v < REVIEW[c]]
        if len(lags) > 1:
            item["change"] = {c: rounded(np.nanmedian(v)) if np.isfinite(v).any() else None
                              for c in CHANNELS for v in [np.array([delta(row, c) for row in rows[lo:hi]])]}
            item["lag_before"] = lag(lags[1][k])
        result.append(item)
    return result


MEASURES = ("edge_px", "edge_lost", "edge_extra", "color", "da", "db", "chroma", "tone", "dL", "ev", "motion_ratio")


def pick(order, cuts, count):
    """Худшие кадры без соседей-двойников: не ближе 12 кадров внутри плана."""
    chosen = []
    for i in map(int, order):
        if all(abs(i - j) >= 12 or bisect_right(cuts, i) != bisect_right(cuts, j) for j in chosen):
            chosen.append(i)
            if len(chosen) == count:
                break
    return chosen


def hint(channel, raw):
    """Коротко: что именно отличается в худшем канале."""
    if channel == "edges":
        px = "" if raw["edge_px"] is None else f", промах найденных {raw['edge_px']:.1f} px"
        return f"потеряно {raw['edge_lost']:.0%}, лишних {raw['edge_extra']:.0%}{px}"
    if channel == "palette":
        return f"ΔE {raw['color']:.1f}, a {raw['da']:+.1f}, b {raw['db']:+.1f}, насыщенность ×{raw['chroma']:.2f}"
    if channel == "exposure":
        return f"ΔL {raw['dL']:+.1f}, около {raw['ev']:+.2f} EV"
    if channel == "motion":
        old, now = ("{:+.0f} {:+.0f}".format(*raw[k]) for k in ("move_ref", "move_take"))
        return f"размах ×{raw['motion_ratio']:.2f}, в зоне референс ({old}), рендер ({now}) px/кадр"
    return "массы света и формы стоят иначе"


def progress(rows, cuts, top):
    gain = {c: np.array([delta(row, c) for row in rows]) for c in CHANNELS}
    total = np.array([old["priority"] - now["priority"] for now, old in rows])
    lower = np.min([np.nan_to_num(v) for v in gain.values()], 0)
    better = [i for i in np.argsort(-total, kind="stable")
              if total[i] > .02 and max(np.nan_to_num(v[i]) for v in gain.values()) > NOISE]
    return dict(noise=NOISE, channels={c: dict(better=int((v > NOISE).sum()), worse=int((v < -NOISE).sum()))
                                       for c, v in gain.items()},
                better_frames=pick(better, cuts, top),
                worse_frames=pick([i for i in np.argsort(lower, kind="stable") if lower[i] < -NOISE], cuts, top))


def heat(value):
    """Чёрный, красный, жёлтый, белый для 0..1."""
    v = np.clip(value, 0, 1)[..., None]*3 - np.arange(3)
    return (np.clip(v, 0, 1)*255).astype(np.uint8)


def picture(row, rgb):
    """Карта худшего канала в рабочем размере."""
    channel, data = row["channel"], row["maps"][row["channel"]]
    h, w = rgb.shape[:2]
    full = lambda a: np.kron(a, np.ones((h//a.shape[0], w//a.shape[1]), np.float32))
    if channel == "edges":
        image = np.repeat((rgb.mean(2, keepdims=True)*.35).astype(np.uint8), 3, 2)
        for (at, d), color in zip(data, ((255, 70, 60), (60, 200, 255))):
            mark = np.zeros(h*w, bool)
            mark[at[d >= 2]] = True
            image[grow(mark.reshape(h, w), False)] = color
        return image
    if channel == "structure":
        return heat(sum(map(full, data))/4)
    if channel == "palette":
        return heat(full(data)/40)
    plus = np.clip(full(data)/(40 if channel == "exposure" else 20), -1, 1)[..., None]
    return np.where(plus > 0, plus*(255, 150, 60), -plus*(60, 150, 255)).astype(np.uint8)


# Встроенный шрифт Pillow не содержит кириллицы, поэтому подписи листов латиницей.
LEGEND = dict(structure="bright = layout differs", edges="red = lost, blue = extra",
              palette="bright = color differs", exposure="orange = 3D brighter, blue = darker",
              motion="orange = 3D moves more, blue = less")


def sheet(path, title, row, pixels, grid):
    h, w = pixels[0].shape[:2]
    channel, area = row["channel"], row["zones"].get(row["channel"], "")
    names = ["REF", "3D", f"{channel.upper()} {area}: {LEGEND[channel]}", "BEFORE"]
    images = [pixels[0], pixels[1], picture(row, pixels[0]), *pixels[2:]]
    font = ImageFont.load_default(size=max(9, min(15, w//22)))
    canvas = Image.new("RGB", (len(images)*(w + 6) - 6, h + 44), "#10151b")
    draw = ImageDraw.Draw(canvas)
    scores = "  ".join(f"{c} {v:.0f}" for c, v in row["score"].items() if v is not None)
    draw.text((6, 3), f"{title}   {scores}", font=font, fill="#aaf5dc")
    for j, (name, image) in enumerate(zip(names, images)):
        x = j*(w + 6)
        canvas.paste(Image.fromarray(np.ascontiguousarray(image)), (x, 44))
        draw.text((x + 6, 24), name, font=font, fill="#f6c489")
        if area:
            gx, gy = ord(area[0]) - 65, int(area[1:]) - 1
            draw.rectangle([x + gx*w//grid[0], 44 + gy*h//grid[1], x + (gx + 1)*w//grid[0] - 1,
                            43 + (gy + 1)*h//grid[1]], outline="#ffffff", width=2)
    canvas.save(path, quality=92)


def table(path, meta, rows):
    with path.open("x", encoding="utf-8-sig", newline="") as f:
        out = csv.writer(f)
        out.writerow(["frame", "source_frame", "seconds", "shot", *CHANNELS, "worst", "zone", "priority",
                      *(f"zone_{c}" for c in CHANNELS), *MEASURES,
                      *(f"change_{c}" for c in CHANNELS if len(rows[0]) > 1)])
        for i, found in enumerate(rows):
            row = found[0]
            out.writerow([i, i + meta["start"], f"{float(F(meta['pts'][i])):.7f}",
                          f"shot-{bisect_right(meta['cuts'], i) + 1:03}", *(rounded(row["score"][c]) for c in CHANNELS),
                          row["channel"], row["zones"].get(row["channel"], ""), rounded(row["priority"], 3),
                          *(row["zones"].get(c, "") for c in CHANNELS),
                          *(rounded(row["raw"].get(k), 3) for k in MEASURES),
                          *("" if np.isnan(v) else rounded(v) for c in CHANNELS if len(found) > 1
                            for v in [delta(found, c)])])


def measure(args):
    if args.out.exists():
        raise ValueError(f"Выбери новую папку результата: {args.out}")
    if args.top < 1 or args.size < 128:
        raise ValueError("Нужны --top от 1 и --size от 128")
    meta = read(args.ledger/"timing.json")
    if meta["sha256"] != reel.digest(args.source):
        raise ValueError("Исходник не соответствует разметке")
    reel.check_cuts(meta["cuts"], meta["count"])
    n, cuts = meta["count"], meta["cuts"]
    lo, hi = args.mask_frames or (0, n)
    if args.mask_frames and (not args.mask_text or not 0 <= lo < hi <= n):
        raise ValueError("--mask-frames: нужны --mask-text и непустой диапазон [начало, конец) внутри разметки")
    full = meta["size"][::-1] if meta["rotation"] % 180 else meta["size"]
    paths = [args.take] + ([args.before] if args.before else [])
    takes = [probe(p, full) for p in paths]
    size = working_size(full, args.size)
    job = dict(source=args.source, paths=paths, meta=meta, size=size, span=(lo, hi),
               keep=[keep_map(size, m) for m in (None, args.mask_text)],
               grid=(4, 6) if full[1] >= full[0] else (6, 4))
    name = lambda i: f"shot-{bisect_right(cuts, i) + 1:03}"
    rows, lags = [], [[[] for _ in range(len(cuts) + 1)] for _ in paths]
    for i, found, _ in walk(job):
        for row, series in zip(found, lags):
            del row["maps"]
            if "_flow" in row["raw"]:
                series[bisect_right(cuts, i)].append(row["raw"].pop("_flow"))
            for key in ("edge_px", "move_ref", "move_take"):    # в точках референса
                if row["raw"].get(key) is not None:
                    row["raw"][key] = row["raw"][key]*max(full)/max(size)
        rows.append(found)
    order = np.argsort([-row[0]["priority"] for row in rows], kind="stable")
    bad = pick([i for i in order if rows[i][0]["priority"] > .02], cuts, args.top)
    worst = [dict(frame=i, source_frame=i + meta["start"], seconds=round(float(F(meta["pts"][i])), 4), shot=name(i),
                  channel=row["channel"], zone=row["zones"].get(row["channel"], ""),
                  hint=hint(row["channel"], row["raw"]), priority=rounded(row["priority"], 3),
                  score={c: rounded(v) for c, v in row["score"].items()}, zones=row["zones"],
                  review=[c for c, v in row["severity"].items() if v > 1]) for i in bad for row in [rows[i][0]]]
    change = progress(rows, cuts, args.top) if args.before else None
    report = dict(schema=1, caveat=CAVEAT, source_sha256=meta["sha256"], take=takes[0],
                  before=takes[1] if args.before else None, count=n, cut_source=meta["cut_source"],
                  working_size=list(size), grid=list(job["grid"]), mask=args.mask_text or [], mask_frames=[lo, hi],
                  review_below=REVIEW, weak_zone_below=LOCAL, score={c: middle([row[0] for row in rows], c) for c in CHANNELS},
                  shots=shots(meta, rows, lags), worst=worst, change=change, visual_review="pending")
    args.out.mkdir(parents=True)
    reel.write(args.out/"likeness.json", report)
    table(args.out/"frames.csv", meta, rows)
    if args.sheets:
        names = {}
        for folder, chosen in (("worst", bad), ("worse", change["worse_frames"] if change else [])):
            for k, i in enumerate(chosen, 1):
                (args.out/folder).mkdir(exist_ok=True)
                names.setdefault(i, []).append(args.out/folder/f"{k:02}-{i:05}-{rows[i][0]['channel']}.jpg")
        for i, found, pixels in walk(job, set(names)) if names else ():
            for path in names[i]:
                sheet(path, f"{i:05d}  {float(F(meta['pts'][i])):.3f}s  {name(i)}", found[0], pixels, job["grid"])
    show(report)
    return report


def show(report):
    print("Медианы по планам (100 = совпадает, * = ниже порога просмотра)")
    for s in report["shots"]:
        line = "  ".join(f"{RU[c]} {'–' if v is None else format(v, '.0f'):>3}{'*' if c in s['review'] else ' '}"
                         for c, v in s["score"].items())
        lag = s["lag"]["frames"]
        print(f"{s['id']} [{s['in']}, {s['out_exclusive']})  {line}"
              + (f"  {'отстаёт' if lag > 0 else 'спешит'} на {abs(lag)} кадр." if lag else "")
              + (f"  слабые зоны {' '.join(s['weak_zones'])}" if s["weak_zones"] else ""))
        if s["held"]["source"] != s["held"]["take"]:
            print("  повторы кадров: в референсе", s["held"]["source"] or "нет", "| в рендере", s["held"]["take"] or "нет")
    print("Худшие кадры:" if report["worst"] else "Измеримых отличий нет")
    for w in report["worst"]:
        print(f"  {w['frame']:05d}  {w['shot']}  {RU[w['channel']]} {w['score'][w['channel']]:.0f}, "
              f"зона {w['zone'] or '–'}: {w['hint']}")
    if report["change"]:
        print("Против прошлой версии, кадров лучше / хуже:", "  ".join(
            f"{RU[c]} {v['better']}/{v['worse']}" for c, v in report["change"]["channels"].items()))
        if report["change"]["worse_frames"]:
            print("  Проверь ухудшения:", report["change"]["worse_frames"])
    if report["take"]["matrix"] == 2:
        print("У рендера не указана цветовая матрица: при стороне от 1280 читаем как BT.709, иначе как BT.601. "
              "Палитре верь после записи метки")
    if report["cut_source"] != "manual":
        print("Склейки в разметке не подтверждены, сводка по планам условна")
    print(CAVEAT)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Видеореференс")
    parser.add_argument("ledger", type=Path, help="Папка reel.py scan с timing.json")
    parser.add_argument("take", type=Path, help="Рендер с теми же PTS")
    parser.add_argument("out", type=Path, help="Новая папка результата")
    parser.add_argument("--mask-text", type=float, nargs=4, action="append", metavar=("X0", "Y0", "X1", "Y1"),
                        help="Не учитывать прямоугольник, доли кадра. Можно повторять")
    parser.add_argument("--mask-frames", type=int, nargs=2, metavar=("IN", "OUT"),
                        help="Кадры действия маски [IN, OUT), по умолчанию все")
    parser.add_argument("--before", type=Path, help="Прошлая версия рендера для сравнения")
    parser.add_argument("--sheets", action="store_true", help="Листы худших кадров с картой отличий")
    parser.add_argument("--top", type=int, default=12, help="Сколько худших кадров показать")
    parser.add_argument("--size", type=int, default=640, help="Длинная сторона при измерении")
    measure(parser.parse_args())
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        sys.exit(main())
    except (ValueError, OSError, IndexError, KeyError, ZeroDivisionError, av.FFmpegError) as exc:
        sys.exit(f"Ошибка: {exc}")
