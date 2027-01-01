"""Поставить запечённую кисть assets/rig/hand.npz на запястье вместо шести старых трубок."""
from __future__ import annotations

from pathlib import Path

import numpy as np

ASSET = Path(__file__).resolve().parents[1]/"assets/rig/hand.npz"
CUT = .013      # рукав кожи предплечья кончается за столько метров до запястья
BLEND = .034    # на этой длине сечение кисти переходит в сечение предплечья


def _smooth(x, lo, hi):
    t = np.clip((x-lo)/(hi-lo), 0., 1.)
    return t*t*(3.-2.*t)


def _sections(part):
    """Кольца трубки предплечья: |x|, центр и полуоси по Y и Z."""
    p = part["positions"]
    at = np.round(np.abs(p[:, 0]), 5)
    rows = []
    for x in np.unique(at):
        ring = p[at == x]
        size = np.ptp(ring[:, 1:], axis=0)/2
        if len(ring) >= 8 and size.min() > .004:
            mid = (ring[:, 1:].max(0)+ring[:, 1:].min(0))/2
            rows.append([x, *mid, *size])
    return np.array(rows)


def _cut_sleeve(part, wrist, fore):
    """Отвести конец трубки от запястья. Число вершин, UV и грани прежние."""
    rows = _sections(part)
    limit = wrist-CUT
    p = part["positions"]
    x = np.abs(p[:, 0])
    sign = np.sign(np.mean(p[:, 0]))
    ends = [np.interp(limit, rows[:, 0], rows[:, k]) for k in range(1, 5)]
    late = np.unique(rows[rows[:, 0] > limit-.004][:, 0])
    for n, at in enumerate(late):
        sel = np.abs(x-at) < 2e-5
        cy, cz, ry, rz = rows[np.argmin(np.abs(rows[:, 0]-at)), 1:]
        shrink = 1. if n == 0 else .80
        p[sel, 1] = ends[0]+(p[sel, 1]-cy)/ry*ends[2]*shrink
        p[sel, 2] = ends[1]+(p[sel, 2]-cz)/rz*ends[3]*shrink
        p[sel, 0] = sign*(limit+.0015*n)
        for i in np.flatnonzero(sel):
            part["weights"][i] = {fore: 1.}
    return limit, ends


def light(n):
    """Запечённый свет T-позы. skin.gd делит его на квадрат той же энергии, ладонь остаётся чуть светлее тыла."""
    energy = 1+.25*n[:, 1]+.20*n[:, 2]-.12*np.maximum(-n[:, 1], 0)**4
    return .66*energy**1.6


def _normals(p, f):
    n = np.zeros_like(p)
    face = np.cross(p[f[:, 1]]-p[f[:, 0]], p[f[:, 2]]-p[f[:, 0]])
    for column in f.T:
        np.add.at(n, column, face)
    return n/np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)


def shaped(slim=0.):
    """Запечённая кисть. slim 0..1 сужает пальцы к кончику и слегка вытягивает ногти, кончик большого короче.

    Суставы, веса, порядок вершин и грани прежние, поэтому формы кисти подходят обоим вариантам.
    """
    with np.load(ASSET) as data:
        p, f = data["p"].astype(float), data["faces"].astype(int)
        ids, w = data["bones"], data["weights"]
        tint, first = data["tint"].astype(float), int(data["nails"])
        joints, flex = data["joints"], data["flex"]
    if slim:
        for i, line in enumerate(joints):
            own = (np.where((ids >= 2+3*i) & (ids < 5+3*i), w, 0)).sum(1)
            step = np.diff(line, axis=0)
            size = np.linalg.norm(step, axis=1)
            way = step/size[:, None]
            along = np.stack([((p-a)*d).sum(1) for a, d in zip(line[:3], way)], 1)
            k = np.where(along[:, 2] > 0, 2, np.where(along[:, 1] > 0, 1, 0))
            row = np.arange(len(p))
            at = along[row, k]
            axis = line[k]+way[k]*at[:, None]
            done = np.r_[0, np.cumsum(size)][k]+at
            # Основание не трогаем: там палец переходит в ладонь.
            if i == 0:          # концевая фаланга большого пальца
                tip = np.maximum(along[:, 2], 0)*(own > .5)
                p = p-way[2]*(tip*.12*slim)[:, None]
                axis = axis-way[2]*(tip*.12*slim)[:, None]
            narrow = np.interp(done/size.sum(), [.10, .45, .75, 1.], [0., .05, .10, .17])*slim
            p = axis+(p-axis)*(1-narrow*_smooth(own, .3, .95))[:, None]
            nail = np.zeros(len(p), bool)
            nail[first:] = own[first:] > .5
            t = ((p[nail]-line[2])*way[2]).sum(1)
            grow = np.clip((t-t.min())/np.ptp(t), 0, 1)
            dorsal = -np.cross(flex[i, 2], way[2])
            p[nail] += (way[2]*(.0010*grow**1.5)[:, None]+dorsal*(.0005-.0008*grow**2)[:, None])*slim
    return p, f, ids, w, tint, first


def place(palm, sleeve, skeleton, side, slim=0., polish=None):
    """polish: UV образца лака в атласе. Без него ногти берут цвет кожи."""
    p, f, ids, w, tint, first = shaped(slim)
    if polish is not None:
        tone = tint[first:].max(1, keepdims=True)
        tint[first:] = 1.5*(tone/tone.max())**1.5
    n = _normals(p, f)
    world = skeleton.world()
    wrist = world["Hand"+side]
    p = p*skeleton.hand
    colors = light(n)[:, None]*tint
    if sleeve is not None:
        limit, (cy, cz, ry, rz) = _cut_sleeve(sleeve, abs(wrist[0]), "Forearm"+side)
        # До среза кисть лежит под кожей предплечья, дальше плавно выходит на её сечение.
        k = _smooth(p[:, 0], CUT-BLEND, CUT-.001)
        rim = p[:first][np.abs(p[:first, 0]-CUT) < .003]
        size = np.ptp(rim[:, 1:], axis=0)/2
        mid = (rim[:, 1:].max(0)+rim[:, 1:].min(0))/2
        # Трубка гранёная, поэтому последнее кольцо уходит чуть глубже её вписанной окружности.
        tuck = 1.-.022*_smooth(p[:, 0], CUT-.006, CUT+.001)-.05*_smooth(p[:, 0], CUT, CUT+.008)
        ray = (p[:, 1:]-mid)/size
        ray /= np.maximum(np.linalg.norm(ray, axis=1, keepdims=True), 1e-9)
        goal = ray*[ry, rz]*tuck[:, None]+[cy-wrist[1], cz-wrist[2]]
        k[first:] = 0
        p[:, 1:] = p[:, 1:]*(1-k[:, None])+goal*k[:, None]
        # Тон последнего кольца предплечья по углу, чтобы стык не читался полосой.
        edge = np.abs(np.abs(sleeve["positions"][:, 0])-limit) < 2e-5
        rim = (sleeve["positions"][edge, 1:]-[cy, cz])/[ry, rz]
        near = np.argsort(((ray[:, None]-rim[None])**2).sum(2), axis=1)[:, :4]
        tone = sleeve["colors"][edge][near].max(1)  # крышка трубки темнее, берём кожу
        # skin.gd делит цвет на энергию нормали. У рукава и кисти нормали разные: уравнять итог, а не цвет.
        flat = np.column_stack((np.zeros(len(ray)), ray/[ry, rz]))
        flat /= np.maximum(np.linalg.norm(flat, axis=1, keepdims=True), 1e-9)
        tone = tone*((light(n)/light(flat))**1.25)[:, None]
        mix = _smooth(p[:, 0], CUT-.040, CUT-.006)[:, None]
        mix[first:] = 0
        colors = colors*(1-mix)+tone*mix
    # Кисть и срез предплечья обязаны двигаться вместе: одна функция от расстояния до запястья.
    share = _smooth(-p[:, 0], -CUT+.001, .017)
    if side == ".L":
        p[:, 0] *= -1
        f = f[:, ::-1]
        n[:, 0] *= -1
    p += wrist
    names = ["Forearm"+side, "Hand"+side]+[b+k+side for b in ("Thumb", "Index", "Middle", "Ring", "Little")
                                           for k in ("", "2", "3")]
    weights = []
    for a, b, hand in zip(ids, w, share):
        row = {names[j]: float(v) for j, v in zip(a, b) if v > 0}
        root = row.pop(names[0], 0.)+row.pop(names[1], 0.)
        for name, value in ((names[0], root*(1-hand)), (names[1], root*hand)):
            if value > 1e-4:
                row[name] = value
        weights.append(row)
    colors = np.clip(colors, .03, 1.)
    uv = np.repeat(np.median(palm["uv"], axis=0)[None], len(p), axis=0)
    if polish is not None:
        uv[first:] = polish
    return dict(positions=p, uv=uv, colors=colors, weights=weights, faces=f, tag=("hand", side))
