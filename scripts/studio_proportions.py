"""Пропорции героя: длина бедра, голени, корпуса, плеча и предплечья.

Одна гладкая функция двигает сетку тела, одежду, пряди и опорные точки костей, поэтому они не расходятся.
Растёт только середина звена. Колено, локоть, кисть, стопа, таз, грудь, шея и голова переезжают целиком и
сохраняют размер: форма хвата, обувь и лицо остаются прежними. Высота таза в клипах пересчитывается по сетке,
чтобы опора осталась на полу.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

import pair_rig
import rig_schema as schema

LIMITS = {"thigh": (.80, 1.35), "shin": (.80, 1.40), "torso": (.80, 1.15), "upper_arm": (.80, 1.30), "forearm": (.80, 1.40)}
PRESETS = {
    # Длинные ноги и предплечья, короткий корпус. Подобрано по точкам героини серфа, рост woman 176,5 см.
    "longlegs": dict(thigh=1.14, shin=1.28, torso=.88, upper_arm=1.04, forearm=1.24),
}
HIP, KNEE, ANKLE, NECK = (float(pair_rig.rest_pose()[n][1]) for n in ("Leg.L", "Shin.L", "Boot.L", "Neck"))
WAIST = (.930, 1.345)       # корпус меняется между тазом и проймой, рукав и плечо едут целиком
SOLE = .035                 # ниже этой высоты берём каждую вершину подошвы


def load(value):
    """Имя набора или JSON-файл -> полный словарь множителей. Пропущенное звено равно 1."""
    if value is None:
        return None
    if value in PRESETS:
        data = PRESETS[value]
    else:
        path = Path(value)
        if not path.is_file():
            raise ValueError(f"Нет файла пропорций {value}. Готовые наборы: {', '.join(PRESETS)}")
        data = json.loads(path.read_text(encoding="utf8"))
    return check(data)


def check(data):
    if not isinstance(data, dict) or not data or set(data) - set(LIMITS):
        raise ValueError("Пропорции: словарь с ключами "+", ".join(LIMITS))
    for key, value in data.items():
        low, high = LIMITS[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise ValueError(f"Пропорции: {key} от {low} до {high}, получено {value}")
    return {key: float(data.get(key, 1.)) for key in LIMITS}


def _grow(value, lo, hi, soft=.25):
    """Доля удлинения 0..1 вдоль звена: у концов наклон нулевой, в середине ровный."""
    r = (hi-lo)*soft

    def area(t):
        t = np.maximum(t, 0.)
        return np.where(t < 1, t**3-t**4/2, t-.5)
    return r*(area((value-lo)/r)-area((value-hi)/r+1))/(hi-lo-r)


def _ramp(value, lo, hi):
    t = np.clip((value-lo)/(hi-lo), 0., 1.)
    return t*t*(3-2*t)


def _rotations(tracks, clip, names, times):
    """Локальные матрицы всех костей клипа в заданные моменты, линейно между ключами."""
    out = np.tile(np.eye(3), (len(times), len(names), 1, 1))
    for i, name in enumerate(names):
        key = f"{clip}.rotation.{name}"
        if key not in tracks:
            continue
        rows = np.asarray(tracks[key], float)
        k = np.clip(np.searchsorted(rows[:, 0], times, "right")-1, 0, max(len(rows)-2, 0))
        a, b = rows[k], rows[np.minimum(k+1, len(rows)-1)]
        t = np.clip((times-a[:, 0])/np.maximum(b[:, 0]-a[:, 0], 1e-9), 0, 1)[:, None]
        q, other = a[:, 1:], b[:, 1:]
        q = q*(1-t)+other*np.where((q*other).sum(1, keepdims=True) < 0, -1, 1)*t
        x, y, z, w = (q/np.linalg.norm(q, axis=1, keepdims=True)).T
        out[:, i] = np.stack([np.stack([1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w)], -1),
                              np.stack([2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w)], -1),
                              np.stack([2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)], -1)], -2)
    return out


def lowest(rest, parents, turns, hips, points, ids, weights):
    """Высота самой низкой точки сетки в каждом кадре. hips: положения таза в метрах."""
    world_m, world_p, bind = [], [], []
    for i, parent in enumerate(parents):
        if parent < 0:
            world_m.append(turns[:, i])
            world_p.append(hips)
            bind.append(rest[i])
        else:
            world_m.append(world_m[parent]@turns[:, i])
            world_p.append(world_p[parent]+world_m[parent]@rest[i])
            bind.append(bind[parent]+rest[i])
    low = np.full(len(hips), np.inf)
    total = np.zeros((len(hips), len(points)))
    for i in np.unique(ids[weights > 0]):
        share = np.where(ids == i, weights, 0.).sum(1)
        at = np.flatnonzero(share > 0)
        y = (points[at]-bind[i])@world_m[i][:, 1].T+world_p[i][:, 1]
        total[:, at] += (y*share[at, None]).T
    return np.minimum(low, total.min(1))


class Form:
    """Пропорции одного героя. arm: размах рук листа. Координаты основы, рост 176.9 см.

    Шея после сдвига возвращается на прежнюю высоту основы (unit), а масштаб растёт на столько же. Метры от
    этого не меняются, зато свет, пряди, камеры атласа и ползунки формы ищут шею и голову там же, где раньше.
    """
    def __init__(self, values, arm=1.):
        self.values = check(values)
        rest = pair_rig.rest_pose()
        self.shoulder = float(rest["Arm.L"][0])
        self.elbow = self.shoulder+float(rest["Forearm.L"][0]-rest["Arm.L"][0])*arm
        self.wrist = self.elbow+float(rest["Hand.L"][0]-rest["Forearm.L"][0])*arm
        self.rise = sum((self.values[k]-1)*size for k, size in
                        (("shin", KNEE-ANKLE), ("thigh", HIP-KNEE), ("torso", NECK-HIP)))
        self.unit = NECK/(NECK+self.rise)

    def _up(self, y):
        v = self.values
        return (y+(v["shin"]-1)*(KNEE-ANKLE)*_grow(y, ANKLE, KNEE)
                + (v["thigh"]-1)*(HIP-KNEE)*_grow(y, KNEE, HIP)+(v["torso"]-1)*(NECK-HIP)*_grow(y, *WAIST))

    def move(self, points):
        """Точки основы -> новые точки основы. Годится для вершин и для костей."""
        p = np.array(points, float)
        x, y = np.abs(p[..., 0]), p[..., 1].copy()
        v = self.values
        longer = ((v["upper_arm"]-1)*(self.elbow-self.shoulder)*_grow(x, self.shoulder, self.elbow)
                  + (v["forearm"]-1)*(self.wrist-self.elbow)*_grow(x, self.elbow, self.wrist))
        p[..., 0] += np.sign(p[..., 0])*longer*_ramp(y, 1.20, 1.30)      # подол ниже рук не трогаем
        p[..., 1] = self._up(y)
        return p*self.unit

    def parts(self, *groups):
        """Копии частей сетки с новыми точками. Веса, UV и грани прежние."""
        out = []
        for parts in groups:
            out.append([])
            for part in parts:
                part = dict(part, positions=self.move(part["positions"]))
                if part.get("soften"):
                    centre, amount = part["soften"]
                    part["soften"] = self.move(centre), amount
                out[-1].append(part)
        return out

    def rest(self, local, parents):
        """Локальный покой костей: те же точки, сдвинутые вместе с сеткой."""
        world = np.array(local, float)
        for i, parent in enumerate(parents):
            if parent >= 0:
                world[i] += world[parent]
        moved = self.move(world)
        return np.array([moved[i]-(moved[p] if p >= 0 else 0) for i, p in enumerate(parents)])

    def mouth(self, mm):
        return [float(self._up(np.array(mm[0]/1000))*self.unit*1000), *(float(v)*self.unit for v in mm[1:])]

    def heights(self, mm):
        return [float(v) for v in self._up(np.array(mm)/1000)*self.unit*1000]

    def body_heights(self):
        """Таблица [[новая, прежняя], ...] в единицах основы, шаг 1 см.

        sculpt.gd переводит по ней высоту вершины в прежнюю, чтобы ползунки тела действовали на ту же анатомию.
        """
        y = np.arange(191)/100
        return np.column_stack((self._up(y)*self.unit, y)).round(6).tolist()

    def reach(self):
        """Размах для ползунка «руки»: запястье основы на месте нового."""
        rest = pair_rig.rest_pose()
        return float((self.move([self.wrist, 1.404, 0])[0]-self.shoulder)/(rest["Hand.L"][0]-self.shoulder))

    def contact(self, parts, joint):
        """Точки для поиска опоры: вся подошва и каждая пятая вершина остального тела."""
        points, ids, weights = [], [], []
        for part in parts:
            p = np.asarray(part["positions"], float)
            pick = np.flatnonzero((p[:, 1] < SOLE) | (np.arange(len(p)) % 5 == 0))
            i, w = pair_rig._skin([part["weights"][k] for k in pick], len(pick), joint)
            points.append(p[pick])
            ids.append(i.astype(int))
            weights.append(w.astype(float))
        self.touch = tuple(np.concatenate(v) for v in (points, ids, weights))

    def settle(self, clip, rows, tracks, names, parents, local, scale):
        """Дорожка таза в метрах: просвет под самой низкой точкой тот же, что у прежнего тела."""
        points, ids, weights = self.touch
        times, hips = np.asarray(rows[:, 0], float), np.asarray(rows[:, 1:], float)*scale
        turns = _rotations(tracks, clip, names, times)
        before = lowest(np.asarray(local)*scale, parents, turns, hips, points*scale, ids, weights)
        size = scale/self.unit
        after = lowest(self.rest(local, parents)*size, parents, turns, hips, self.move(points)*size, ids, weights)
        out = np.column_stack((rows[:, 0], hips))
        out[:, 2] += before-after
        return out.astype("<f4")


def stature(values, cm):
    """Рост с новыми пропорциями, см. Голова и стопы прежние."""
    return round(cm*(1+Form(values).rise/1.769), 1)
