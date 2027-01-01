#!/usr/bin/env python3
"""Решить хват плоского предмета: пальцы вместе, подушечки на кромке, без проникновений.

Форма считается на запечённой кисти assets/rig/hand.npz, поэтому зазор и нахлёст измерены
по настоящей сетке, а не по костям. Результат: запись для hands.json.

  python -B scripts/rig_grasp.py flip --box 50 22 96 --out flip.json
  python -B scripts/rig_grasp.py remote --box 45 20 160 --save PROJECT   # добавить в PROJECT/hands.json

Если подушечка дальше 2.5 мм от предмета или палец входит в него глубже 3 мм, отчёт перечисляет это в
problems, код выхода 2, а --save ничего не пишет. --force сохраняет такой хват, --replace заменяет форму
с тем же именем в проекте.

Оси правой кисти: пальцы -X, тыл +Y, большой палец +Z. Предмет лежит на ладони, длина по Z.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

import numpy as np

import rig_hand
import rig_levels as levels

FINGERS = ("Thumb", "Index", "Middle", "Ring", "Little")
PALM = -17.5          # мм: ладонь кисти 180 мм у середины пясти
LIMITS = dict(flex=(-15, 95), yaw=(-14, 14), roll=(-12, 12), pip=(0, 108), dip=(0, 72))
PAD_GAP, DEEP = 2.5, -3.   # мм: дальше подушечка висит, глубже палец проходит сквозь предмет


def turn(axis, angle):
    """Поворот вокруг единичной оси, угол в радианах."""
    x, y, z = axis
    k = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    return np.eye(3)+np.sin(angle)*k+(1-np.cos(angle))*k@k


def euler(degrees):
    """Порядок Godot: YXZ."""
    x, y, z = np.radians(degrees)
    return turn((0, 1, 0), y)@turn((1, 0, 0), x)@turn((0, 0, 1), z)


def degrees(m):
    x = np.arcsin(np.clip(-m[1, 2], -1, 1))
    return [float(v) for v in np.degrees([x, np.arctan2(m[0, 2], m[2, 2]), np.arctan2(m[1, 0], m[1, 1])])]


class Hand:
    """Кисть 180 мм в миллиметрах от запястья: сетка, веса, суставы, оси сгиба."""
    def __init__(self):
        p, _, ids, w, _, first = rig_hand.shaped()
        with np.load(rig_hand.ASSET) as data:
            self.joints, self.flex = data["joints"]*1000, data["flex"]
        self.p, self.first = p*1000, first
        self.w = np.zeros((len(p), 17))
        np.put_along_axis(self.w, ids.astype(int), w, 1)
        rules = {r["bone"]: r for r in levels.Skeleton("hands").rules()}
        self.rules = {f: [rules[f+k+".R"] for k in "23"] for f in FINGERS}
        self.own = [np.flatnonzero(self.w[:, 2+3*i:5+3*i].sum(1) > .35) for i in range(5)]
        self.pads = []
        for i in range(5):
            a, b = self.joints[i, 2:4]
            along = (b-a)/np.linalg.norm(b-a)
            palmar = np.cross(self.flex[i, 2], along)
            spot = a+.62*(b-a)+palmar*6.5
            own = self.own[i][self.own[i] < first]
            self.pads.append(int(own[((self.p[own]-spot)**2).sum(1).argmin()]))

    def bend(self, i, base, pip, dip, points):
        """Вершины пальца после поворота основания (3x3) и двух межфаланговых сгибов, градусы."""
        j = self.joints[i]
        r1 = base
        r2 = r1@turn(self.flex[i, 1], np.radians(pip))
        r3 = r2@turn(self.flex[i, 2], np.radians(dip))
        o1 = j[0]
        o2 = o1+r1@(j[1]-j[0])
        o3 = o2+r2@(j[2]-j[1])
        v, w = self.p[points], self.w[points]
        rest = 1-w[:, 2+3*i:5+3*i].sum(1)
        return (rest[:, None]*v + w[:, 2+3*i, None]*((v-j[0])@r1.T+o1)
                + w[:, 3+3*i, None]*((v-j[1])@r2.T+o2) + w[:, 4+3*i, None]*((v-j[2])@r3.T+o3))


def slab(points, centre, half, tilt, round_=2.5):
    """Знаковое расстояние до плиты со скруглением, мм."""
    q = np.abs((points-centre)@tilt)-(half-round_)
    return np.linalg.norm(np.maximum(q, 0), axis=1)+np.minimum(q.max(1), 0)-round_


def least(f, x, low, high, rounds=60):
    """Левенберг-Марквардт с границами и числовой производной."""
    x, damp = np.clip(x, low, high), 1.
    r = f(x)
    for _ in range(rounds):
        jac = np.column_stack([(f(x+np.eye(len(x))[k]*.05)-r)/.05 for k in range(len(x))])
        h = jac.T@jac
        step = np.linalg.solve(h+damp*np.diag(np.diag(h)+1e-6), -jac.T@r)
        trial = np.clip(x+step, low, high)
        new = f(trial)
        if new@new < r@r:
            done = abs(r@r-new@new) < 1e-7*(r@r)
            x, r, damp = trial, new, damp*.4
            if done:
                break
        else:
            damp *= 3
            if damp > 1e8:
                break
    return x


def natural(hand, i, x):
    """Основание из сгиба, разведения и скручивания. Для большого пальца это вектор поворота в градусах."""
    if i == 0:
        angle = np.linalg.norm(x[:3])
        return turn(np.asarray(x[:3])/angle, np.radians(angle)) if angle > 1e-6 else np.eye(3)
    return turn((0, 1, 0), np.radians(x[1]))@turn((1, 0, 0), np.radians(x[2]))@turn(hand.flex[i, 0], np.radians(x[0]))


def solve(box, over=11., shift=(0., 0.), pitch=15.2, thumb="edge", lean=None):
    """box: ширина, толщина, длина в мм кисти 180. over: насколько подушечки заходят на лицевую сторону.

    lean: наклон предмета в плоскости ладони, градусы. Низ ближе к запястью, как у расслабленной руки.
    """
    hand = Hand()
    w, t, length = map(float, box)
    if not (30 <= w <= 92 and 4 <= t <= 40 and length >= 60):
        raise ValueError("Плита: ширина 30..92, толщина 4..40, длина от 60 мм кисти длиной 180 мм")
    half = np.array([w, t, length])/2
    if lean is None:            # узкий предмет ложится по диагонали, широкий ровнее
        lean = float(np.interp(w, [50, 72], [-28, -22]))
    # Широкий предмет уходит к запястью: подушечкам нужно достать до дальней кромки.
    centre = np.array([-110+.22*(w-50)+w/2+shift[0], PALM-half[1]-.5, .44*min(half[2], 60.)+.6*max(0., w-50)+shift[1]])
    tilt = turn((0, 1, 0), np.radians(lean))
    put = lambda *v: centre+tilt@np.array(v, float)     # точка предмета -> оси кисти
    front = -half[1]
    bones, report = {}, {}
    mid = 1.5
    for i in range(1, 5):
        reach = over*(1. if i < 4 else .8)
        goal = put(-half[0]+reach, front, (mid-(i-1))*pitch-centre[2])
        points = hand.own[i][::3]
        pad = [hand.pads[i]]
        def cost(x):
            base = natural(hand, i, x)
            deep = np.minimum(slab(hand.bend(i, base, x[3], x[4], points), centre, half, tilt)-.15, 0)
            miss = hand.bend(i, base, x[3], x[4], pad)[0]-goal
            return np.concatenate((miss*[.5, 1., 1.3], 1.6*deep,
                                   [.05*(x[4]-.50*x[3]), .03*x[1], .05*x[2], .02*(x[0]-25)]))
        bounds = np.array([LIMITS[k] for k in ("flex", "yaw", "roll", "pip", "dip")], float).T
        x = min((least(cost, np.array(s, float), *bounds) for s in ((25, 0, 0, 60, 30), (10, 0, 0, 85, 40), (45, 0, 0, 45, 25))),
                key=lambda v: cost(v)@cost(v))
        record(hand, bones, report, i, x, centre, half, tilt)
    # Большой палец вдоль ближней кромки ("edge") или поперёк лицевой стороны ("face").
    j = hand.joints[0]
    if thumb == "edge":
        # Слегка согнутый палец: высота цели следует из его длины, иначе основание выворачивает.
        goals = [put(half[0]-6., front, z) for z in np.arange(half[2]-8, -half[2]/2, -2.)]
        goals = [g for g in goals if g[2] > 28] or goals[:1]
        near = min(goals, key=lambda g: abs(np.linalg.norm(g-j[0])-70.))
        # Широкий предмет: до лицевой стороны палец не достаёт и прижимается к боковой кромке.
        side = min((put(half[0], 0, z) for z in np.arange(half[2]-8, -half[2]/2, -2.)),
                   key=lambda g: abs(np.linalg.norm(g-j[0])-66.))
        aims = [(near, np.array([-.50, -.10, .86]), np.array([0., 1, 0])),
                (side, np.array([-.25, -.20, .95]), tilt@np.array([-.85, .53, 0]))]
    else:
        aims = [(put(4., front, 24.-centre[2]), np.array([-.9, 0, .45]), np.array([0., 1, 0]))]
    points = hand.own[0][::3]
    def cost(x, goal, along, facing):
        base = natural(hand, 0, x)
        deep = np.minimum(slab(hand.bend(0, base, x[3], x[4], points), centre, half, tilt)-.15, 0)
        r3 = base@turn(hand.flex[0, 1], np.radians(x[3]))@turn(hand.flex[0, 2], np.radians(x[4]))
        tip = r3@((j[3]-j[2])/np.linalg.norm(j[3]-j[2]))
        pad = np.cross(r3@hand.flex[0, 2], tip)        # подушечка смотрит на предмет
        miss = hand.bend(0, base, x[3], x[4], [hand.pads[0]])[0]-goal
        return np.concatenate(((miss@tilt)*[1., 1.2, .12], 3.5*deep, 3*(tip-along/np.linalg.norm(along)), 4*(pad-facing),
                               .05*np.asarray(x[:3]), [max(0., np.linalg.norm(x[:3])-38)], [.04*(x[4]-x[3]), .03*x[3]]))
    low, high = np.array([[-34, -34, -34, -5, -10], [34, 34, 34, 50, 55]], float)
    starts = ((0, 0, 0, 10, 10), (25, 20, 15, 10, 10), (0, -25, 0, 10, 10), (25, -15, 10, 20, 10), (25, 25, -20, 25, 20))
    def worth(x):
        """Зазор подушечки и глубина нахлёста, мм: по ним выбирается способ держать."""
        base = natural(hand, 0, x)
        deep = slab(hand.bend(0, base, x[3], x[4], hand.own[0]), centre, half, tilt).min()
        return abs(slab(hand.bend(0, base, x[3], x[4], [hand.pads[0]]), centre, half, tilt)[0])+max(0., -deep)
    found = []
    for k, aim in enumerate(aims):
        f = lambda v: cost(v, *aim)
        found.append(min((least(f, np.array(s, float), low, high) for s in starts), key=lambda v: f(v)@f(v)))
    x = found[0] if len(found) == 1 or worth(found[0]) < worth(found[1])+1.5 else found[1]
    record(hand, bones, report, 0, x, centre, half, tilt)
    return dict(size=[round(v, 1) for v in (w, t, length)], at=[round(float(v), 1) for v in centre],
                turn=[0, round(float(lean), 1), 0], bones=bones), report


def record(hand, bones, report, i, x, centre, half, tilt):
    """Записать углы так, как их читает риг: фаланга это добавка к ведомому сгибу."""
    name = FINGERS[i]
    base = natural(hand, i, x)
    angles = [round(v, 1) for v in degrees(base)]
    bones[name] = angles
    source = quaternion(euler(angles))
    for k, rule, angle in zip("23", hand.rules[name], x[3:]):
        led = matrix(levels.drive(rule, source[None])[0])
        bones[name+k] = [round(v, 1) for v in degrees(led.T@turn(hand.flex[i, int(k)-1], np.radians(angle)))]
    body = slab(hand.bend(i, base, x[3], x[4], hand.own[i]), centre, half, tilt)
    pad = hand.bend(i, base, x[3], x[4], [hand.pads[i]])
    report[name] = dict(pad_gap_mm=round(float(slab(pad, centre, half, tilt)[0]), 1), deepest_mm=round(float(body.min()), 1),
                        pad=[round(float(v), 1) for v in pad[0]], angles=[round(float(v), 1) for v in x])


def problems(report):
    """Что в хвате не так, словами и миллиметрами. Пусто: все подушечки на предмете."""
    found = []
    for name, row in report.items():
        if abs(row["pad_gap_mm"]) > PAD_GAP:
            found.append(f"{name}: подушечка не касается предмета, зазор {abs(row['pad_gap_mm'])} мм")
        if row["deepest_mm"] < DEEP:
            found.append(f"{name}: палец входит в предмет на {-row['deepest_mm']} мм")
    return found


def write(path, book):
    """Целиком или никак: рядом временный файл, затем замена."""
    handle, temporary = tempfile.mkstemp(prefix=".hands-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf8") as stream:
            json.dump(book, stream, ensure_ascii=False, indent=1)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def quaternion(m):
    """xyzw, w >= 0."""
    w = np.sqrt(max(0., 1+np.trace(m)))/2
    if w > 1e-3:
        v = np.array([m[2, 1]-m[1, 2], m[0, 2]-m[2, 0], m[1, 0]-m[0, 1]])/(4*w)
        return np.r_[v, w]
    values, vectors = np.linalg.eigh((m+m.T)/2)
    return np.r_[vectors[:, values.argmax()], 0.]


def matrix(q):
    x, y, z, w = q/np.linalg.norm(q)
    return np.array([[1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w)], [2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w)],
                     [2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)]])


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("name", help="имя формы: латиница, не занятая встроенной формой")
    parser.add_argument("--box", type=float, nargs=3, required=True, metavar=("W", "T", "L"), help="мм предмета")
    parser.add_argument("--hand", type=float, default=180, help="длина кисти героя, мм")
    parser.add_argument("--over", type=float, default=11, help="заход подушечек на лицевую сторону, мм")
    parser.add_argument("--shift", type=float, nargs=2, default=(0, 0), metavar=("X", "Z"), help="сдвиг предмета, мм")
    parser.add_argument("--lean", type=float, help="наклон предмета в ладони, градусы; без ключа по ширине")
    parser.add_argument("--thumb", choices=("edge", "face"), default="edge")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--out", type=Path)
    group.add_argument("--save", type=Path, metavar="PROJECT")
    parser.add_argument("--replace", action="store_true", help="заменить форму с тем же именем в PROJECT/hands.json")
    parser.add_argument("--force", action="store_true", help="сохранить хват, даже если в нём есть problems")
    args = parser.parse_args()
    if not args.name.isidentifier() or args.name == "note":
        raise ValueError("Имя формы: латинские буквы, цифры и подчёркивание")
    if args.replace and args.out:
        raise ValueError("--replace меняет форму в проекте и нужен только с --save")
    if args.hand <= 0:
        raise ValueError("--hand: длина кисти в миллиметрах")
    # Всё, что известно до расчёта, проверяется сразу: он идёт около минуты.
    if args.out:
        if args.out.exists():
            raise ValueError(f"Файл уже есть: {args.out}")
        path, book = args.out, {}
    else:
        if args.name in levels.hand_book():
            raise ValueError("Это имя занято встроенной формой")
        path = args.save/"hands.json"
        book = json.loads(path.read_text(encoding="utf8"))
        if args.name in book and not args.replace:
            raise ValueError(f"Форма {args.name} уже есть в {path}. Другое имя или --replace")
    k = 180/args.hand
    item, report = solve([v*k for v in args.box], args.over, [v*k for v in args.shift], thumb=args.thumb, lean=args.lean)
    found = problems(report)
    saved = bool(args.out) or args.force or not found
    if saved:
        write(path, {**book, args.name: item})
    return dict(name=args.name, saved=saved, problems=found, fingers=report), 2 if found and not args.force else 0


def run():
    """Код выхода: 0 хват годен или принят через --force, 2 в нём есть problems."""
    result, code = main()
    print(json.dumps(result, ensure_ascii=False))
    return code


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        sys.exit(run())
    except (OSError, ValueError, KeyError) as error:
        raise SystemExit(f"rig_grasp: {error}") from None
