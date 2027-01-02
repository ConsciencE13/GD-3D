#!/usr/bin/env python3
"""Решить хват плоского предмета: пальцы вместе, подушечки на кромке, без проникновений.

Телефон держится иначе, чем плита, поэтому у него свой режим --phone: hold (в одной руке, большой палец
над экраном), selfie (большой палец у кнопки съёмки внизу), call (у уха, на экране пальцев нет). Пальцы идут
по тыльной стороне наискось и заходят за дальнюю кромку; в hold и selfie мизинец поддерживает снизу.

Форма считается на запечённой кисти assets/rig/hand.npz, поэтому зазор и нахлёст измерены
по настоящей сетке, а не по костям. Результат: запись для hands.json.

  python -B scripts/rig_grasp.py flip --box 50 22 96 --out flip.json
  python -B scripts/rig_grasp.py remote --box 45 20 160 --save PROJECT   # добавить в PROJECT/hands.json
  python -B scripts/rig_grasp.py call_hold --box 78 9 162 --phone hold --actor lead --save PROJECT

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
PHONE_USES = ("hold", "selfie", "call")
HAND_MM = 180.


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
    """Основание из сгиба, разведения и скручивания. Для большого пальца это вектор поворота в градусах,
    шестое число, если есть, поворачивает его вокруг своей оси: так подушечка разворачивается к экрану."""
    if i == 0:
        angle = np.linalg.norm(x[:3])
        base = turn(np.asarray(x[:3])/angle, np.radians(angle)) if angle > 1e-6 else np.eye(3)
        if len(x) > 5:
            own = hand.joints[0, 1]-hand.joints[0, 0]
            base = base@turn(own/np.linalg.norm(own), np.radians(x[5]))
        return base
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


def chain(hand, i, base, pip, dip):
    """Суставы пальца после сгибов и повороты трёх фаланг."""
    j = hand.joints[i]
    turns = [base, base@turn(hand.flex[i, 1], np.radians(pip))]
    turns.append(turns[1]@turn(hand.flex[i, 2], np.radians(dip)))
    at = [j[0]]
    for k in range(3):
        at.append(at[k]+turns[k]@(j[k+1]-j[k]))
    return np.array(at), turns


def under(hand, i, bone, share):
    """Вершина кожи с ладонной стороны фаланги."""
    a, b = hand.joints[i, bone], hand.joints[i, bone+1]
    spot = a+share*(b-a)+np.cross(hand.flex[i, bone], (b-a)/np.linalg.norm(b-a))*9
    own = hand.own[i][hand.own[i] < hand.first]
    return int(own[((hand.p[own]-spot)**2).sum(1).argmin()])


def best(cost, starts, low, high):
    return min((least(cost, np.array(s, float), low, high, rounds=40) for s in starts), key=lambda v: cost(v)@cost(v))


class Phone:
    """Телефон в кисти 180 мм при заданном месте. Оси предмета: X ширина, пальцы уходят за кромку -X,
    Y толщина, экран смотрит в -Y (от ладони), Z длина. far: где дальняя кромка на высоте среднего пальца."""
    # Высота нижнего торца под мизинцем, мм кисти. Для селфи телефон сидит выше: большой палец достаёт до низа экрана.
    BOTTOM = dict(hold=-40., selfie=-22., call=-40.)

    def __init__(self, box, use, far, lean, depth, shift):
        self.box, self.use, self.lean = box, use, lean
        w, t, length = box
        self.half = np.array(box)/2
        self.tilt = turn((0, 1, 0), np.radians(lean))
        c, s = np.cos(np.radians(lean)), np.sin(np.radians(lean))
        z = self.BOTTOM[use]-.15*w*s+self.half[2]*c+shift[1]
        x = far+shift[0]+self.half[0]*c-(6-z-self.half[0]*s)/c*s
        self.centre = np.array([x, PALM-self.half[1]-.5-depth, z])

    def inside(self, points):
        return (points-self.centre)@self.tilt

    def gap(self, points):
        return slab(points, self.centre, self.half, self.tilt)

    def along(self, hand_z, x):
        """Длина по предмету там, где прямая x = const пересекает высоту hand_z кисти."""
        c, s = np.cos(np.radians(self.lean)), np.sin(np.radians(self.lean))
        return (hand_z-self.centre[2]+x*s)/c

    def finger(self, hand, i, done):
        """Указательный..мизинец: подушечка за дальней кромкой, основная фаланга лежит на тыле телефона."""
        half = self.half
        shelf = i == 4 and self.use != "call"
        height = (25.5, 6.5, -14., -34.)[i-1]
        if shelf:                       # мизинец полкой под нижним торцом
            goal = np.array([-half[0]+.3*self.box[0], -.2*half[1], -half[2]-.5])
            facing, weight = np.array([0., 0, 1]), np.array([.25, .6, 1.4])
        else:                           # подушечка на боковой грани, на экран заходит только край
            front = -.75 if self.use != "call" else .2
            goal = np.array([-half[0]-.2, front*half[1], self.along(height, -half[0])])
            facing, weight = np.array([.8, .6, 0]), np.array([.7, .45, .25])
        facing = facing/np.linalg.norm(facing)
        points = np.r_[hand.own[i][::3], hand.pads[i], under(hand, i, 0, .65), under(hand, i, 1, .5)]
        tip = (hand.joints[i, 3]-hand.joints[i, 2])/np.linalg.norm(hand.joints[i, 3]-hand.joints[i, 2])
        near = None
        if i-1 in done:
            other = done[i-1]
            near = np.concatenate([other[:3]+u*(other[1:]-other[:3]) for u in (0, .5, 1)])

        def cost(x):
            base = natural(hand, i, x)
            skin = hand.bend(i, base, x[3], x[4], points)
            gaps = self.gap(skin)
            pad, hug = skin[-3], gaps[-2:]
            joints, turns = chain(hand, i, base, x[3], x[4])
            normal = np.cross(turns[2]@hand.flex[i, 2], turns[2]@tip)@self.tilt
            crowd = np.zeros(3)
            if near is not None:        # соседние пальцы не врастают друг в друга
                crowd = np.maximum(0, 15-np.linalg.norm(joints[1:, None]-near[None], axis=2).min(1))
            end = self.inside(joints[3])
            covers = 0. if shelf or end[1] > 0 else max(0., end[0]+half[0]-5)
            prior = [.35*covers, .09*(x[0]-18), .05*(x[3]-55), .10*(x[4]-.6*x[3]),
                     (.10 if shelf else .16)*(x[1]-(0, -2, 0, 2, 0)[i]), .08*x[2]]
            return np.concatenate(((self.inside(pad)-goal)*weight, (.6 if shelf else 1)*3*(normal-facing),
                                   1.8*np.minimum(gaps[:-3]-.15, 0), [1.5*gaps[-3]],
                                   (.05 if shelf else np.array([.6, .12]))*np.clip(hug, -2, 30), .7*crowd, prior))

        limits = [LIMITS[k] for k in ("flex", "yaw", "roll", "pip", "dip")]
        if i == 4:                      # мизинец отводится дальше остальных
            limits[1], limits[2] = (-32, 14), (-26, 26)
        starts = [(25, 0, 0, 55, 30), (10, 0, 0, 80, 45), (10, 0, 0, 100, 65), (45, 0, 0, 40, 25)]
        if shelf:
            starts.append((30, -25, 0, 40, 25))
        return best(cost, starts, *np.array(limits, float).T)

    def thumb(self, hand):
        half, w = self.half, self.box[0]
        bend, roll = (18, 14), -65.
        if self.use == "hold":          # подушечка на стекле у середины
            goal = np.array([half[0]-.3*w, -half[1]-.3, 0.])
            goal[2] = self.along(48, goal[0])
            weight, facing, way = (.3, 3., .06), (0., 1, 0), (-.8, 0, .6)
        elif self.use == "selfie":      # у кнопки съёмки внизу экрана
            goal = np.array([.05*w, -half[1]-.3, -half[2]+34])
            weight, facing, way = (.2, 3., .5), (0., 1, 0), (-.9, 0, .25)
        else:                           # вдоль боковой кромки, чуть согнут
            goal = np.array([half[0]+.3, 0., self.along(45, half[0])])
            weight, facing, way = (1.2, .5, .08), (-1., 0, 0), (0., 0, 1)
            bend, roll = (34, 30), 0.
        weight, facing = np.array(weight), np.array(facing)
        way = np.array(way)/np.linalg.norm(way)
        points = np.r_[hand.own[0][::3], hand.pads[0]]
        tip = (hand.joints[0, 3]-hand.joints[0, 2])/np.linalg.norm(hand.joints[0, 3]-hand.joints[0, 2])

        def cost(x):
            base = natural(hand, 0, x)
            skin = hand.bend(0, base, x[3], x[4], points)
            _, turns = chain(hand, 0, base, x[3], x[4])
            point = turns[2]@tip
            normal = np.cross(turns[2]@hand.flex[0, 2], point)@self.tilt
            return np.concatenate(((self.inside(skin[-1])-goal)*weight, 3*(normal-facing), 1.2*(point@self.tilt-way),
                                   2.5*np.minimum(self.gap(skin[:-1])-.15, 0), .05*x[:3],
                                   [.6*max(0., np.linalg.norm(x[:3])-52), .08*(x[3]-bend[0]), .08*(x[4]-bend[1]),
                                    .02*(x[5]-roll)]))

        low, high = np.array([[-50, -50, -50, -5, -10, -85], [50, 50, 50, 55, 60, 20]], float)
        starts = ((0, 0, 0, 15, 10), (25, 20, 15, 15, 10), (0, -25, 0, 15, 10), (25, -15, 10, 25, 15),
                  (25, 25, -20, 25, 20), (-20, -20, 20, 20, 15), (20, -30, -20, 20, 15))
        return best(cost, [s+(roll,) for s in starts], low, high)

    def solve(self, hand):
        bones, report, done = {}, {}, {}
        for i in range(1, 5):
            x = self.finger(hand, i, done)
            done[i] = chain(hand, i, natural(hand, i, x), x[3], x[4])[0]
            record(hand, bones, report, i, x, self.centre, self.half, self.tilt)
        record(hand, bones, report, 0, self.thumb(hand), self.centre, self.half, self.tilt)
        # Ладонь: всё, что не палец. Кожа у большого пальца мягкая, но не глубже общего порога.
        skin = pose(hand, bones)
        rest = np.setdiff1d(np.arange(len(skin)), np.concatenate(hand.own))
        report["Palm"] = dict(deepest_mm=round(float(self.gap(skin[rest]).min()), 1))
        item = dict(size=[round(v, 1) for v in self.box], at=[round(float(v), 1) for v in self.centre],
                    turn=[0, round(float(self.lean), 1), 0], bones=bones)
        return item, report


def pose(hand, bones):
    """Вся кисть по записи hands.json, мм от запястья."""
    total, share = np.zeros_like(hand.p), np.zeros(len(hand.p))
    for i, name in enumerate(FINGERS):
        turns = [euler(bones[name])]
        source = quaternion(turns[0])[None]
        for k, rule in zip("23", hand.rules[name]):
            turns.append(turns[-1]@matrix(levels.drive(rule, source)[0])@euler(bones[name+k]))
        joint, at = hand.joints[i], [hand.joints[i, 0]]
        for n in (1, 2):
            at.append(at[-1]+turns[n-1]@(joint[n]-joint[n-1]))
        for n in range(3):
            weight = hand.w[:, 2+3*i+n]
            total += weight[:, None]*((hand.p-joint[n])@turns[n].T+at[n])
            share += weight
    return total+(1-share)[:, None]*hand.p


def solve_phone(box, use="hold", lean=None, shift=(0., 0.)):
    """Естественный хват телефона. box: ширина, толщина, длина в мм кисти 180. use: hold, selfie, call.

    Место телефона подбирается: пробуется обычное, а если пальцы висят или тонут, соседние.
    """
    if use not in PHONE_USES:
        raise ValueError("--phone: "+", ".join(PHONE_USES))
    box = tuple(map(float, box))
    w, t, length = box
    if not (55 <= w <= 92 and 6 <= t <= 14 and 115 <= length <= 190):
        raise ValueError("Телефон: ширина 55..92, толщина 6..14, длина 115..190 мм кисти длиной 180 мм. "
                         "Другие плоские предметы решаются без --phone")
    hand = Hand()
    far = -112-.5*(w-72)
    tilt = -16. if lean is None else float(lean)
    places = [(far, tilt, -2.5), (far+6, tilt, -2.5), (far-7, tilt, -2.5), (far, tilt, -1.), (far+6, tilt, -4.)]
    if lean is None:
        places += [(far, -23., -2.5), (far, -10., -2.5)]
    found = None
    for place, angle, depth in places:
        item, report = Phone(box, use, place, angle, depth, shift).solve(hand)
        count = len(problems(report))
        if found is None or count < found[0]:
            found = count, item, report
        if not count:
            break
    return found[1], found[2]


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
        if abs(row.get("pad_gap_mm", 0)) > PAD_GAP:
            found.append(f"{name}: подушечка не касается предмета, зазор {abs(row['pad_gap_mm'])} мм")
        if row["deepest_mm"] < DEEP:
            found.append(f"{name}: {'ладонь' if name == 'Palm' else 'палец'} входит в предмет на {-row['deepest_mm']} мм")
    return found


def actor_hand(project, actor):
    """Длина кисти героя, мм: по кости среднего пальца, как rig.gd hand_size()."""
    seed = Path(project)/"source"/actor/"base.gdseed"
    if not seed.is_file():
        raise ValueError(f"--actor: нет {seed}. Длину кисти задай ключом --hand")
    info, data, _ = levels.read_seed(seed)
    if "Middle2.R" not in info["names"]:
        raise ValueError(f"--actor: у героя {actor} нет фаланг, формы пальцев ему не подходят")
    return float(np.linalg.norm(data["rest"][info["names"].index("Middle.R")]))/.0873*HAND_MM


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
    size = parser.add_mutually_exclusive_group()
    size.add_argument("--hand", type=float, help="длина кисти героя, мм; без ключа 180")
    size.add_argument("--actor", metavar="ID", help="взять длину кисти у героя ID из проекта --save")
    parser.add_argument("--phone", choices=PHONE_USES, help="телефон: в руке, селфи, разговор у уха")
    parser.add_argument("--over", type=float, help="заход подушечек на лицевую сторону, мм; без ключа 11")
    parser.add_argument("--shift", type=float, nargs=2, default=(0, 0), metavar=("X", "Z"), help="сдвиг предмета, мм")
    parser.add_argument("--lean", type=float, help="наклон предмета в ладони, градусы; без ключа по ширине")
    parser.add_argument("--thumb", choices=("edge", "face"), help="без ключа edge")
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
    if args.hand is not None and args.hand <= 0:
        raise ValueError("--hand: длина кисти в миллиметрах")
    if args.phone and (args.over is not None or args.thumb):
        raise ValueError("--phone сам ставит пальцы: убери --over и --thumb")
    if args.actor and args.out:
        raise ValueError("--actor берёт героя из проекта и нужен только с --save")
    length = args.hand or (actor_hand(args.save, args.actor) if args.actor else HAND_MM)
    # Всё, что известно до расчёта, проверяется сразу: он идёт около минуты.
    if args.out:
        if args.out.exists():
            raise ValueError(f"Файл уже есть: {args.out}")
        path, book = args.out, {}
    else:
        if args.name in levels.hand_book():
            raise ValueError("Это имя занято встроенной формой")
        path = args.save/"hands.json"
        if not path.is_file():
            raise ValueError(f"--save: {args.save} не проект GD-3D, в нём нет hands.json")
        book = json.loads(path.read_text(encoding="utf8"))
        if args.name in book and not args.replace:
            raise ValueError(f"Форма {args.name} уже есть в {path}. Другое имя или --replace")
    k = HAND_MM/length
    box, shift = [v*k for v in args.box], [v*k for v in args.shift]
    if args.phone:
        item, report = solve_phone(box, args.phone, args.lean, shift)
    else:
        item, report = solve(box, 11 if args.over is None else args.over, shift, thumb=args.thumb or "edge", lean=args.lean)
    found = problems(report)
    saved = bool(args.out) or args.force or not found
    if saved:
        write(path, {**book, args.name: item})
    # Пальцы дубля лежат отдельной копией в reference, без обновления останутся прежними.
    later = dict(next="Повтори take.py init --update, иначе пальцы в дубле останутся прежними") \
        if saved and args.save and (args.save/"reference/stage.json").is_file() else {}
    return dict(name=args.name, saved=saved, hand_mm=round(length, 1), problems=found, fingers=report, **later), \
        2 if found and not args.force else 0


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
