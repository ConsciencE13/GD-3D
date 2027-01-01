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
from pathlib import Path
import sys

import numpy as np

import rig_levels

POINTS = {"head": "Head", "neck": "Neck", "hipL": "Leg.L", "hipR": "Leg.R", "kneeL": "Shin.L", "kneeR": "Shin.R",
          "ankleL": "Boot.L", "ankleR": "Boot.R", "shoulderL": "Arm.L", "shoulderR": "Arm.R",
          "elbowL": "Forearm.L", "elbowR": "Forearm.R", "wristL": "Hand.L", "wristR": "Hand.R"}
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
        names = list(POINTS)
        self.extra = {k: np.array(v, float) for k, v in (self.deck or {}).get("points", {}).items()}
        self.names = names+list(self.extra)
        self.seen = np.full((len(self.frames), len(self.names), 2), np.nan)
        for i, f in enumerate(self.frames):
            for name, at in marks["keys"][str(f)].items():
                if name in self.names:
                    self.seen[i, self.names.index(name)] = at
                elif name not in ("yaw", "deck_yaw"):
                    raise ValueError(f"Кадр {f}: неизвестная точка {name}. Есть: {', '.join(self.names)}, yaw, deck_yaw")
        self.trust = np.array([TRUST.get(n, 1.) for n in self.names])
        hint = lambda key: np.array([marks["keys"][str(f)].get(key, np.nan) for f in self.frames], float)
        self.yaw, self.deck_yaw = np.degrees(np.unwrap(np.radians(hint("yaw")))), np.degrees(np.unwrap(np.radians(hint("deck_yaw"))))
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

    def project(self, p):
        q = (p-self.eye)@self.view.T
        depth = np.maximum(-q[..., 2], .2)
        return np.stack([.5+self.focal*q[..., 0]/depth/self.aspect, .5-self.focal*q[..., 1]/depth], -1)

    def residual(self, x, feet, i):
        """Невязки одного ключа для пачки параметров [B, SIZE]."""
        at, _, _ = self.skeleton(x)
        points = [at[POINTS[n]] for n in POINTS]
        out = []
        if self.deck:
            board = spin(x[:, AT["deck"]])
            put = lambda v: x[:, AT["deck_pos"]]+(board@np.broadcast_to(v, (len(x), 3))[..., None])[..., 0]
            points += [put(v) for v in self.extra.values()]
            for k, side in enumerate("LR"):
                out.append((at["Boot."+side]-put(feet[..., k, :]))/.012)
        miss = (self.project(np.stack(points, 1))-self.seen[i])*[self.aspect, 1]/.010*self.trust[:, None]
        miss = np.nan_to_num(miss)
        out.append((np.sign(miss)*np.sqrt(2*(np.sqrt(1+miss**2/9)-1))*3).reshape(len(x), -1))      # грубая точка не тянет всю позу
        angle = x[:, :ANGLES]
        out += [(angle-REST)*CALM/22, np.maximum(angle-HIGH, 0)/2, np.maximum(LOW-angle, 0)/2]
        out.append((x[:, AT["hips"]][:, :1]-self.yaw[i])/14)
        if self.deck:
            out.append((x[:, AT["deck"]][:, :1]-self.deck_yaw[i])/30)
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
            r = sum(float((self.residual(x[i:i+1], spots(v), i)**2).sum()) for i in range(n))
            return r+float((bend(x)**2).sum())+(float((((v-home[:, [0, 2]].ravel())/.10)**2).sum()) if nf else 0)
        smooth = np.zeros((max(n-2, 0), n))
        for k in range(n-2):
            smooth[k, k:k+3] = 6/gaps[k], -6/gaps[k]-6/gaps[k+1], 6/gaps[k+1]
        damp, best = 1., value(x, v)
        for _ in range(rounds):
            h, g = np.zeros((total, total)), np.zeros(total)
            for i in range(n):
                step = np.concatenate([np.diag(scale*.05), np.zeros((nf, SIZE))])
                move = np.concatenate([np.zeros((SIZE, nf)), np.eye(nf)*.001])
                f0 = self.residual(x[i:i+1], spots(v), i)[0]
                spot = np.stack([spots(v+m) for m in move]) if nf else None
                f1 = self.residual(x[i]+step, spot, i)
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
    at, _, _ = model.skeleton(x)
    board = spin(x[:, AT["deck"]])
    points = [at[POINTS[n]] for n in POINTS]+[x[:, AT["deck_pos"]]+board@v for v in model.extra.values()]
    drawn = model.project(np.stack(points, 1))
    px = np.linalg.norm((drawn-model.seen)*model.marks["size"], axis=2)
    report = dict(median_px=round(float(np.nanmedian(px)), 1), worst=[], feet=None if feet is None else feet.round(3).tolist(), cost=round(cost, 1),
                  by_point={n: round(float(np.nanmean(px[:, k])), 1) for k, n in enumerate(model.names) if np.isfinite(px[:, k]).any()})
    # Проекция отрезка не длиннее самой кости. Больше 1: у героя ролика это звено длиннее нашего.
    report["limb_ratio"] = {}
    for name, a, b in (("torso", "neck", "hip"), ("thigh", "hip", "knee"), ("shin", "knee", "ankle"),
                       ("upper_arm", "shoulder", "elbow"), ("forearm", "elbow", "wrist")):
        ratio = []
        for side in "LR":
            p, q = (n if n == "neck" else n+side for n in (a, b))
            i, j = model.names.index(p), model.names.index(q)
            depth = -((points[i]+points[j])/2-model.eye)@model.view[2]
            seen = np.linalg.norm((model.seen[:, i]-model.seen[:, j])*[model.aspect, 1], axis=1)*depth/model.focal
            ratio.append(seen/np.linalg.norm(points[i]-points[j], axis=1))
        ratio = np.concatenate(ratio)
        report["limb_ratio"][name] = round(float(np.nanpercentile(ratio, 80)), 2)
    for k in np.argsort(-np.nan_to_num(px).ravel())[:8]:
        i, j = divmod(int(k), px.shape[1])
        report["worst"].append([model.frames[i], model.names[j], round(float(px[i, j]), 1)])
    if model.deck:
        slip = [np.linalg.norm(at["Boot."+s]-(x[:, AT["deck_pos"]]+board@feet[k]), axis=1).max()*1000 for k, s in enumerate("LR")]
        report["foot_gap_mm"] = [round(float(v), 1) for v in slip]
    args.out.write_text(json.dumps(staging(model, x, feet, args.role, args.deck), ensure_ascii=False)+"\n", encoding="utf8")
    if args.report:
        args.report.write_text(json.dumps(dict(report, frames=model.frames, drawn=drawn.round(4).tolist(), names=model.names,
                                               angles=x[:, :ANGLES].round(1).tolist()), ensure_ascii=False), encoding="utf8")
    return report


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        print(json.dumps(main(), ensure_ascii=False))
    except (OSError, ValueError, KeyError) as error:
        raise SystemExit(f"pose_fit: {error}") from None
