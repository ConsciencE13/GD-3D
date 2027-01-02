#!/usr/bin/env python3
"""Восстановить позу по точкам тела на кадрах: marks.json -> staging.json для shotmap.py.

Точки ставятся на ключевых кадрах глазами или трекером. Решатель подбирает таз, корпус, руки, ноги
и опору (доска, скейт, платформа) сразу на всех ключах: суставы проецируются в точки, колени и локти
гнутся только в свою сторону, стопы стоят на одних и тех же местах опоры, движение плавное.

  python -B scripts/pose_fit.py marks.json staging.json --project PROJECT --actor lina --report fit.json

Точки задаются долями ширины и высоты кадра. Глубину по одному кадру не измерить: её задают
длины костей, контакт стоп и подсказка yaw (0 лицом в камеру, -90 влево, 180 спиной). Формат в
references/pose_fit.md.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

# Матрицы здесь мелкие: потоки BLAS только ждут друг друга. Ставится до numpy.
for name in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(name, "1")

import numpy as np

import rig_levels

POINTS = {"head": "Head", "neck": "Neck", "hipL": "Leg.L", "hipR": "Leg.R", "kneeL": "Shin.L", "kneeR": "Shin.R",
          "ankleL": "Boot.L", "ankleR": "Boot.R", "shoulderL": "Arm.L", "shoulderR": "Arm.R",
          "elbowL": "Forearm.L", "elbowR": "Forearm.R", "wristL": "Hand.L", "wristR": "Hand.R"}
EAR = .043          # м от кости Head (верх шеи) до уровня ушей: там человек ставит точку головы
HINTS = ("yaw", "deck_yaw", "head_yaw", "head_pitch", "head_roll")
TRUST = {"head": .7, "neck": .7, "hipL": .6, "hipR": .6, "shoulderL": .7, "shoulderR": .7}
#        имя, число, спокойное значение, вес спокойного значения, нижний и верхний предел, градусы
LAYOUT = [("hips", 3, (0, 15, 0), (0, .25, .5), (-400, -50, -45), (400, 75, 45)),
          ("spine", 3, (18, 0, 0), (.5, .7, .9), (-25, -50, -35), (80, 50, 35)),
          ("head", 3, (-5, 0, 0), (.6, .5, .9), (-50, -75, -30), (45, 75, 30)),
          ("armL", 3, (0, -10, -55), (.25, .25, .2), (-80, -120, -95), (80, 60, 80)),
          ("elbowL", 1, (25,), (.3,), (2,), (140,)),
          ("armR", 3, (0, 10, 55), (.25, .25, .2), (-80, -60, -80), (80, 120, 95)),
          ("elbowR", 1, (25,), (.3,), (2,), (140,)),
          ("legL", 3, (-50, 10, 10), (.15, .4, .4), (-125, -50, -25), (35, 60, 60)),
          ("kneeL", 1, (60,), (.15,), (3,), (145,)),
          ("legR", 3, (-50, -10, -10), (.15, .4, .4), (-125, -60, -60), (35, 50, 25)),
          ("kneeR", 1, (60,), (.15,), (3,), (145,)),
          ("deck", 3, (0, 0, 0), (0, .25, .25), (-400, -60, -60), (400, 60, 60))]
AT, _n = {}, 0
for _name, _k, *_ in LAYOUT:
    AT[_name] = slice(_n, _n+_k)
    _n += _k
ANGLES = _n
AT["pos"], AT["deck_pos"] = slice(_n, _n+3), slice(_n+3, _n+6)
SIZE = _n+6
REST, CALM, LOW, HIGH = (np.concatenate([np.array(row[k], float) for row in LAYOUT]) for k in (2, 3, 4, 5))


def spin(a):
    """Углы YXZ в градусах, порядок в массиве Y, X, Z -> матрицы (..., 3, 3)."""
    y, x, z = np.moveaxis(np.radians(a), -1, 0)
    cy, sy, cx, sx, cz, sz = np.cos(y), np.sin(y), np.cos(x), np.sin(x), np.cos(z), np.sin(z)
    return np.stack([np.stack([cy*cz+sy*sx*sz, -cy*sz+sy*sx*cz, sy*cx], -1),
                     np.stack([cx*sz, cx*cz, -sx], -1),
                     np.stack([-sy*cz+cy*sx*sz, sy*sz+cy*sx*cz, cy*cx], -1)], -2)


def about(x, axis):
    a = np.zeros((*x.shape[:-1], 3))
    a[..., {"y": 0, "x": 1, "z": 2}[axis]] = x[..., 0]
    return spin(a)


def locals_(x):
    """Локальные повороты костей из параметров. У ног и корпуса первый угол сгиб вокруг X."""
    swap = lambda a: a[..., [1, 0, 2]]           # параметры X, Y, Z -> порядок Y, X, Z
    third, half = swap(x[..., AT["spine"]])/3, swap(x[..., AT["head"]])/2
    out = {"Hips": spin(x[..., AT["hips"]]), "Spine": spin(third), "Spine2": spin(third), "Chest": spin(third),
           "Neck": spin(half), "Head": spin(half)}
    for side, sign in (("L", -1), ("R", 1)):
        out["Arm."+side] = spin(swap(x[..., AT["arm"+side]]))
        out["Forearm."+side] = about(sign*x[..., AT["elbow"+side]], "y")
        out["Leg."+side] = spin(swap(x[..., AT["leg"+side]]))
        out["Shin."+side] = about(x[..., AT["knee"+side]], "x")
    return out


class Model:
    def __init__(self, rest, parents, marks):
        self.rest, self.parents, self.marks = rest, parents, marks
        if odd := set(marks)-{"size", "range", "camera", "deck", "keys", "note"}:
            raise ValueError(f"Незнакомые поля разметки: {', '.join(sorted(odd))}. Есть size, range, camera, deck, keys, note")
        need = set(POINTS.values()) | {"Hips"}
        for name in list(need):
            while parents[name]:
                name = parents[name]
                need.add(name)
        self.order = [n for n in parents if n in need]
        self.frames = sorted(int(k) for k in marks["keys"])
        camera = marks["camera"]
        eye, aim = np.array(camera["pos"], float), np.array(camera["aim"], float)
        z = eye-aim
        z /= np.linalg.norm(z)
        right = np.cross([0, 1, 0], z)
        right /= np.linalg.norm(right)
        self.eye, self.view = eye, np.stack([right, np.cross(z, right), z])
        self.focal, self.aspect = .5/np.tan(np.radians(camera["fov"])/2), marks["size"][0]/marks["size"][1]
        self.deck = marks.get("deck")
        if self.deck is not None and not (self.deck.get("points") and self.deck.get("feet")):
            raise ValueError("В deck нужны points и feet. Размеры серфа лежат в assets/surf/site.json, action.py подставляет их сам. Опоры нет: убери deck совсем")
        names = list(POINTS)
        self.extra = {k: np.array(v, float) for k, v in (self.deck or {}).get("points", {}).items()}
        self.names = names+list(self.extra)
        eyes = [rest[n][1] for n in ("Eye.L", "Eye.R") if n in rest]        # глаза и уши на одной высоте
        self.ear = np.array([0, np.mean(eyes) if eyes else EAR, 0])
        self.edges = {k: self.edge(k) for k in self.extra if k.startswith("rail")}
        self.edges = {k: v for k, v in self.edges.items() if v is not None}
        self.seen = np.full((len(self.frames), len(self.names), 2), np.nan)
        for i, f in enumerate(self.frames):
            for name, at in marks["keys"][str(f)].items():
                if name in self.names:
                    if at is None:                  # точки не видно
                        continue
                    spot = np.array(at if isinstance(at, list) and len(at) == 2 else [np.nan]*2, float)
                    if not (np.isfinite(spot).all() and spot.min() >= -.5 and spot.max() <= 1.5):
                        raise ValueError(f"Кадр {f}, точка {name}: {at}. Нужны доли кадра [x, y] от левого верхнего угла, "
                                         "0..1, не пиксели. Точку далеко за кадром не отмечай")
                    self.seen[i, self.names.index(name)] = at
                elif name not in HINTS:
                    raise ValueError(f"Кадр {f}: неизвестная точка {name}. Есть: {', '.join((*self.names, *HINTS))}")
        self.trust = np.array([TRUST.get(n, 1.) for n in self.names])
        hint = lambda key: np.array([marks["keys"][str(f)].get(key, np.nan) for f in self.frames], float)
        self.yaw, self.deck_yaw = np.degrees(np.unwrap(np.radians(hint("yaw")))), np.degrees(np.unwrap(np.radians(hint("deck_yaw"))))
        # Необязательные, NaN там, где не заданы. Известен поворот, а завала нет: глаза держат на одном уровне.
        face_yaw, roll = hint("head_yaw"), hint("head_roll")
        self.face = np.stack([face_yaw, hint("head_pitch"), np.where(np.isnan(roll) & np.isfinite(face_yaw), 0, roll)], 1)
        self.trust = np.tile(self.trust, (len(self.frames), 1))
        self.trust[np.isfinite(face_yaw), self.names.index("head")] = 1         # поворот известен: точке можно верить
        if np.isnan(self.yaw).any() or (self.deck and np.isnan(self.deck_yaw).any()):
            raise ValueError("На каждом ключе нужна подсказка yaw, а для опоры ещё deck_yaw")
        self.feet = np.array([self.deck["feet"][s] for s in "LR"], float) if self.deck else None

    def skeleton(self, x):
        turn, at, local = {}, {}, locals_(x)
        for name in self.order:
            parent = self.parents[name]
            r = local.get(name)
            if parent is None:
                turn[name], at[name] = r, x[..., AT["pos"]]
            else:
                at[name] = at[parent]+turn[parent]@self.rest[name]
                turn[name] = turn[parent] if r is None else turn[parent]@r
        return at, turn, local

    def edge(self, name):
        """Край опоры от хвоста до носа через эту точку. Отметить можно любое видимое место края, не одно и то же."""
        side, ends = self.extra[name], [v for k, v in self.extra.items() if not k.startswith("rail")]
        front = max(ends, key=lambda v: v[2], default=None)
        back = min(ends, key=lambda v: v[2], default=None)
        if front is None or not back[2] < side[2] < front[2]:
            return None
        part = []
        for end, a in ((back, np.linspace(-.8, 0, 9)[:-1]), (front, np.linspace(0, .8, 9))):
            s, c = np.sin(np.abs(a)*np.pi/2)[:, None], np.cos(a*np.pi/2)[:, None]      # половина овала
            part.append(np.concatenate([end[:1]+(side-end)[:1]*c, side[1:2]+(end-side)[1:2]*s*s, side[2:]+(end-side)[2:]*s], 1))
        return np.concatenate(part)

    def body(self, at, turn):
        """Точки тела там, где их видит человек: все на суставах, голова на уровне ушей."""
        return [at[b]+turn[b]@self.ear if n == "head" else at[b] for n, b in POINTS.items()]

    def face_miss(self, turn, face):
        """На сколько градусов лицо смотрит мимо подсказки: поворот, наклон вниз и завал к правому плечу в сцене. Без подсказки 0."""
        left, ahead = turn["Head"][..., 0], turn["Head"][..., 2]
        now = np.degrees(np.stack([np.arctan2(ahead[:, 0], ahead[:, 2]), np.arcsin(np.clip(-ahead[:, 1], -1, 1)),
                                   np.arcsin(np.clip(left[:, 1], -1, 1))], 1))
        return np.nan_to_num((now-face+180) % 360-180)

    def deck_at(self, x, v):
        """Точка опоры из её осей в сцену: v (3,) или по одной на строку x."""
        return x[:, AT["deck_pos"]]+(spin(x[:, AT["deck"]])@np.broadcast_to(v, (len(x), 3))[..., None])[..., 0]

    def draw(self, x, at, turn, seen):
        """Где точки видны на кадре, [B, N, 2]. У края берётся место, ближайшее к отметке."""
        points = self.body(at, turn)+[self.deck_at(x, v) for v in self.extra.values()]
        drawn = self.project(np.stack(points, 1))
        seen = np.broadcast_to(seen, drawn.shape)
        board = spin(x[:, AT["deck"]])
        for name, line in self.edges.items():
            k, unit = self.names.index(name), np.array([self.aspect, 1])
            q = self.project(x[:, None, AT["deck_pos"]]+line@np.swapaxes(board, 1, 2))*unit
            a, d, p = q[:, :-1], np.diff(q, axis=1), (seen[:, k]*unit)[:, None]
            t = np.clip(((p-a)*d).sum(-1)/np.maximum((d*d).sum(-1), 1e-12), 0, 1)[..., None]
            near = a+t*d
            best = np.argmin(np.nan_to_num(np.linalg.norm(near-p, axis=-1), nan=9), 1)
            at_edge = near[np.arange(len(x)), best]/unit
            drawn[:, k] = np.where(np.isnan(at_edge), drawn[:, k], at_edge)
        return drawn

    def project(self, p):
        q = (p-self.eye)@self.view.T
        depth = np.maximum(-q[..., 2], .2)
        return np.stack([.5+self.focal*q[..., 0]/depth/self.aspect, .5-self.focal*q[..., 1]/depth], -1)

    def residual(self, x, feet, i):
        """Невязки пачки параметров [B, SIZE]. i: номер ключа или массив номеров, по одному на строку."""
        at, turn, _ = self.skeleton(x)
        out = []
        if self.deck:
            out = [(at["Boot."+side]-self.deck_at(x, feet[..., k, :]))/.012 for k, side in enumerate("LR")]
        miss = (self.draw(x, at, turn, self.seen[i])-self.seen[i])*[self.aspect, 1]/.010*self.trust[i][..., None]
        miss = np.nan_to_num(miss)
        out.append((np.sign(miss)*np.sqrt(2*(np.sqrt(1+miss**2/9)-1))*3).reshape(len(x), -1))      # грубая точка не тянет всю позу
        angle = x[:, :ANGLES]
        out += [(angle-REST)*CALM/22, np.maximum(angle-HIGH, 0)/2, np.maximum(LOW-angle, 0)/2]
        out.append((x[:, AT["hips"]][:, :1]-np.reshape(self.yaw[i], (-1, 1)))/14)
        out.append(self.face_miss(turn, self.face[i])/5)
        if self.deck:
            out.append((x[:, AT["deck"]][:, :1]-np.reshape(self.deck_yaw[i], (-1, 1)))/30)
        return np.concatenate(out, 1)

    def start(self):
        x = np.zeros((len(self.frames), SIZE))
        x[:, :ANGLES] = REST
        x[:, 0] = self.yaw
        if self.deck:
            x[:, AT["deck"].start] = self.deck_yaw
        for i in range(len(x)):
            hips = np.nanmean(self.seen[i, [self.names.index("hipL"), self.names.index("hipR")]], 0)
            ray = np.array([(hips[0]-.5)*self.aspect/self.focal, (.5-hips[1])/self.focal, -1])@self.view
            x[i, AT["pos"]] = self.eye+ray*np.linalg.norm(self.eye-np.array(self.marks["camera"]["aim"]))
            x[i, AT["deck_pos"]] = x[i, AT["pos"]]-[0, .7, 0]
        return x

    def solve(self, rounds=90):
        x, feet = self.start(), None if self.feet is None else self.feet.copy()
        n, nf = len(x), 0 if feet is None else 4          # у стопы ищутся X и Z, высота известна
        scale = np.r_[np.full(ANGLES, 1.), np.full(6, .02)]
        stiff = np.r_[np.full(ANGLES, 1/42.), np.full(6, 1/.30)]
        home = feet
        total = n*SIZE+nf
        def spots(v):
            if not nf:
                return None
            f = home.copy()
            f[:, [0, 2]] = v.reshape(2, 2)
            return f
        v = home[:, [0, 2]].ravel() if nf else np.zeros(0)
        gaps = np.diff(self.frames).astype(float)
        def bend(x):
            """Вторая разность: плавность без привязки к равному шагу ключей."""
            speed = np.diff(x, axis=0)/gaps[:, None]
            return np.diff(speed, axis=0)*stiff*6
        def value(x, v):
            r = sum(float((row**2).sum()) for row in self.residual(x, spots(v), np.arange(n)))
            return r+float((bend(x)**2).sum())+(float((((v-home[:, [0, 2]].ravel())/.10)**2).sum()) if nf else 0)
        smooth = np.zeros((max(n-2, 0), n))
        for k in range(n-2):
            smooth[k, k:k+3] = 6/gaps[k], -6/gaps[k]-6/gaps[k+1], 6/gaps[k+1]
        damp, best = 1., value(x, v)
        for _ in range(rounds):
            h, g = np.zeros((total, total)), np.zeros(total)
            # Все ключи и все приращения одним вызовом: строка без приращения и по строке на каждое.
            m = 1+SIZE+nf
            step = np.concatenate([np.zeros((1, SIZE)), np.diag(scale*.05), np.zeros((nf, SIZE))])
            rows = (x[:, None]+step[None]).reshape(n*m, SIZE)
            spot = None
            if nf:
                move = np.concatenate([np.zeros((1+SIZE, nf)), np.eye(nf)*.001])
                spot = np.tile(np.stack([spots(v+d) for d in move]), (n, 1, 1))
            res = self.residual(rows, spot, np.repeat(np.arange(n), m)).reshape(n, m, -1)
            for i in range(n):
                f0, f1 = res[i, 0], res[i, 1:]
                jac = ((f1-f0)/np.r_[scale*.05, np.full(nf, .001)][:, None]).T
                at = np.r_[np.arange(i*SIZE, (i+1)*SIZE), np.arange(n*SIZE, total)]
                h[np.ix_(at, at)] += jac.T@jac
                g[at] += jac.T@f0
            for k in range(SIZE):
                at = np.arange(n)*SIZE+k
                s = smooth*stiff[k]
                h[np.ix_(at, at)] += s.T@s
                g[at] += s.T@(s@x[:, k])
            if nf:
                at = np.arange(n*SIZE, total)
                h[at, at] += 100
                g[at] += 100*(v-home[:, [0, 2]].ravel())
            moved = False
            for _ in range(8):
                d = -np.linalg.solve(h+np.diag(damp*np.diag(h)+1e-6), g)
                new = value(x+d[:n*SIZE].reshape(n, SIZE), v+d[n*SIZE:])
                if new < best:
                    x, v = x+d[:n*SIZE].reshape(n, SIZE), v+d[n*SIZE:]
                    moved, gain, best, damp = True, best-new, new, max(damp*.35, 1e-6)
                    break
                damp *= 4
            if not moved or gain < 1e-5*best:
                break
        return x, spots(v), best


def quaternions(m):
    """xyzw для пачки матриц, знак непрерывен."""
    out = []
    for r in m:
        k = np.array([[r[0, 0]-r[1, 1]-r[2, 2], 0, 0, 0], [r[1, 0]+r[0, 1], r[1, 1]-r[0, 0]-r[2, 2], 0, 0],
                      [r[2, 0]+r[0, 2], r[2, 1]+r[1, 2], r[2, 2]-r[0, 0]-r[1, 1], 0],
                      [r[2, 1]-r[1, 2], r[0, 2]-r[2, 0], r[1, 0]-r[0, 1], np.trace(r)]])
        q = np.linalg.eigh(k)[1][:, -1]
        out.append(q if not out or q@out[-1] >= 0 else -q)
    return np.array(out)


def staging(model, x, feet, who, deck):
    at, turn, local = model.skeleton(x)
    frames = list(model.frames)
    first, last = model.marks.get("range", [frames[0], frames[-1]])     # весь план, если крайние кадры не размечены
    pad = ([0] if first < frames[0] else [])+list(range(len(frames)))+([-1] if last > frames[-1] else [])
    at_frame = [first]*(first < frames[0])+frames+[last]*(last > frames[-1])
    keys = lambda rows, digits=5: [{"mode": "spline", "keys": [[f, *np.round(rows[k], digits).tolist()] for f, k in zip(at_frame, pad)]}]
    camera = model.marks["camera"]
    hold = lambda *v: [{"mode": "hold", "keys": [[at_frame[0], *v], [at_frame[-1], *v]]}]
    tracks = {"camera.pos": hold(*camera["pos"]), "camera.aim": hold(*camera["aim"]), "camera.fov": hold(camera["fov"]),
              f"{who}.root": hold(0, 0, 0), f"{who}.bone.Hips.pos": keys(x[:, AT["pos"]])}
    for name, m in local.items():
        tracks[f"{who}.bone.{name}"] = keys(quaternions(m))
    if model.deck:
        board = spin(x[:, AT["deck"]])
        tracks[deck+".pos"], tracks[deck+".rot"] = keys(x[:, AT["deck_pos"]]), keys(quaternions(board))
        for k, side in enumerate("LR"):
            tracks[f"{who}.step.{side}"] = hold(*np.round(feet[k], 4).tolist())
            fixed = model.deck.get("turn", {}).get(side)
            if fixed is None:       # носок смотрит туда же, куда колено: стопа поворачивается на месте
                ahead = (np.swapaxes(board, 1, 2)@turn["Shin."+side][..., 2, None])[..., 0]
                yaw = np.degrees(np.unwrap(np.arctan2(ahead[:, 0], ahead[:, 2])))
                tracks[f"{who}.step.{side}_rot"] = keys(np.column_stack((0*yaw, yaw, 0*yaw)), 2)
            else:
                tracks[f"{who}.step.{side}_rot"] = hold(0, float(fixed), 0)
    return {"version": 1, "tracks": tracks}


def skeleton(project, actor):
    """Кости героя в метрах: из сохранённой сборки, иначе эталонный рост 176.9 см."""
    if project is None:
        base = rig_levels.Skeleton("core")
        names, rest, parents = base.names, base.rest, base.parents
    else:
        from zipfile import ZipFile
        with ZipFile(project/"source"/actor/"base.gdseed") as z:
            info = json.loads(z.read("info"))
            rest = np.frombuffer(z.read("rest"), "<f4").reshape(-1, 3).astype(float)
        names, parents = info["names"], info["parents"]
    return dict(zip(names, rest)), {n: (names[p] if p >= 0 else None) for n, p in zip(names, parents)}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("marks", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--project", type=Path)
    parser.add_argument("--actor", default="lead", help="ID героя в проекте")
    parser.add_argument("--role", default="lead", help="имя роли в каналах")
    parser.add_argument("--deck", default="board", help="имя предмета-опоры в каналах")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    for path in (args.out, args.report):
        if path and path.exists():
            raise ValueError(f"Уже существует: {path}")
    model = Model(*skeleton(args.project, args.actor), json.loads(args.marks.read_text(encoding="utf8")))
    x, feet, cost = model.solve()
    at, turn, _ = model.skeleton(x)
    points = model.body(at, turn)
    drawn = model.draw(x, at, turn, model.seen)
    px = np.linalg.norm((drawn-model.seen)*model.marks["size"], axis=2)
    report = dict(median_px=round(float(np.nanmedian(px)), 1), body_px=round(float(np.nanmedian(px[:, :len(POINTS)])), 1),
                  edges=list(model.edges), worst=[], feet=None if feet is None else feet.round(3).tolist(), cost=round(cost, 1),
                  by_point={n: round(float(np.nanmean(px[:, k])), 1) for k, n in enumerate(model.names) if np.isfinite(px[:, k]).any()})
    # Проекция отрезка не длиннее самой кости. Больше 1: у героя ролика это звено длиннее нашего.
    report["limb_ratio"] = {}
    for name, a, b in (("torso", "neck", "hip"), ("thigh", "hip", "knee"), ("shin", "knee", "ankle"),
                       ("upper_arm", "shoulder", "elbow"), ("forearm", "elbow", "wrist")):
        ratio = []
        for side in "LR":
            ends = [[n] if n == "neck" else [n+side] for n in (a, b)]
            if a == "neck" and np.isnan(model.seen[:, model.names.index(a), 0]).all():
                ends[0] = ["shoulderL", "shoulderR"]                    # шея не отмечена: меряем от середины плеч
            (p, p2), (q, q2) = ((np.mean([points[model.names.index(n)] for n in names], 0),
                                 np.mean([model.seen[:, model.names.index(n)] for n in names], 0)) for names in ends)
            depth = -((p+q)/2-model.eye)@model.view[2]
            seen = np.linalg.norm((p2-q2)*[model.aspect, 1], axis=1)*depth/model.focal
            ratio.append(seen/np.linalg.norm(p-q, axis=1))
        ratio = np.concatenate(ratio)
        # null: концы звена вместе не отмечены ни на одном кадре, длину сверить не с чем.
        report["limb_ratio"][name] = round(float(np.nanpercentile(ratio, 80)), 2) if np.isfinite(ratio).any() else None
    for k in np.argsort(-np.nan_to_num(px).ravel())[:8]:
        i, j = divmod(int(k), px.shape[1])
        report["worst"].append([model.frames[i], model.names[j], round(float(px[i, j]), 1)])
    if np.isfinite(model.face).any():
        report["face_miss_deg"] = np.abs(model.face_miss(turn, model.face)).max(0).round(1).tolist()
    if model.deck:
        slip = [np.linalg.norm(at["Boot."+s]-model.deck_at(x, feet[k]), axis=1).max()*1000 for k, s in enumerate("LR")]
        report["foot_gap_mm"] = [round(float(v), 1) for v in slip]
    args.out.write_text(json.dumps(staging(model, x, feet, args.role, args.deck), ensure_ascii=False)+"\n", encoding="utf8")
    if args.report:
        args.report.write_text(json.dumps(dict(report, frames=model.frames, drawn=drawn.round(4).tolist(), names=model.names,
                                               angles=x[:, :ANGLES].round(1).tolist()), ensure_ascii=False), encoding="utf8")
    return report


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        print(json.dumps(main(), ensure_ascii=False))
    except (OSError, ValueError, KeyError) as error:
        raise SystemExit(f"pose_fit: {error}") from None
