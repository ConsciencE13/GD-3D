"""Уровни рига core, hands, full. Схема костей хранится в assets/rig/levels.json.

Первые 32 кости всегда RIG-32. Расширение применяется к готовым частям сетки до упаковки,
поэтому уровень core не проходит через этот модуль и остаётся побитово прежним.
"""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path

import numpy as np

if __package__:
    from . import pair_rig, rig_schema as schema
else:
    import pair_rig
    import rig_schema as schema

HOME = Path(__file__).resolve().parents[1]
DATA = HOME/"assets/rig/levels.json"
HAND = HOME/"assets/rig/hand.npz"
CHOICES = ("core", "hands", "full")


class Unsupported(ValueError):
    """Сетка не подходит для группы костей. Текст попадает в отчёт сборки."""


@lru_cache(maxsize=1)
def book():
    data = json.loads(DATA.read_text(encoding="utf8"))
    if data.get("format") != "gd-3d-rig/1" or tuple(data["order"]) != CHOICES:
        raise ValueError("Неизвестный формат уровней рига")
    return data


def _mirror(value, side, axial=False):
    x, y, z = map(float, value)
    if side == ".R":
        return [x, y, z]
    return [x, -y, -z] if axial else [-x, y, z]


def groups(level, present=None):
    """Имена групп уровня. present перечисляет необязательные группы, найденные у героя."""
    if level not in CHOICES:
        raise ValueError("Уровень рига: core, hands или full")
    item = book()["levels"][level]
    optional = item.get("optional", [])
    extra = optional if present is None else present
    if not set(extra) <= set(optional):
        raise ValueError("Лишняя группа костей")
    return [g for g in item["groups"] if g not in optional or g in extra]


def table(level, present=None):
    """Новые кости после первых 32: [{bone, parent, at_mm, rule?}] в порядке скелета."""
    rows = []
    for name in groups(level, present):
        group = book()["groups"][name]
        for side in (schema.SIDES if group.get("sides") else ("",)):
            for row in group["bones"]:
                own = side or ".R"
                item = dict(bone=row["bone"]+side, group=name, at=_mirror(row["at"], own),
                            parent=row["parent"]+(side if row["parent"]+".R" in known() else ""))
                if "rule" in row:
                    rule = dict(row["rule"])
                    rule["source"] += side
                    rule["axis"] = _mirror(rule["axis"], own, axial=True)
                    item["rule"] = rule
                rows.append(item)
    return rows


@lru_cache(maxsize=1)
def known():
    """Имена, которые существуют только с суффиксом стороны, в виде правой кости."""
    found = {n for n in schema.NAMES if n.endswith(".R")}
    for group in book()["groups"].values():
        if group.get("sides"):
            found.update(row["bone"]+".R" for row in group["bones"])
    return frozenset(found)


def names(level="core", present=None):
    return schema.NAMES+tuple(row["bone"] for row in table(level, present))


def record_names(entry):
    """Кости исполнителя по записи cast.json. Отсутствие поля rig означает core."""
    rig = entry.get("rig")
    if rig is None:
        return schema.NAMES
    if not isinstance(rig, dict) or set(rig) != {"level", "groups"} or rig["level"] == "core":
        raise ValueError("Повреждена запись уровня рига")
    optional = set(book()["levels"].get(rig["level"], {}).get("optional", []))
    result = names(rig["level"], [g for g in rig["groups"] if g in optional])
    if list(rig["groups"]) != groups(rig["level"], [g for g in rig["groups"] if g in optional]):
        raise ValueError("Группы костей не соответствуют уровню")
    return result


def twist(quaternion, axis):
    """Угол в градусах вокруг единичной оси для массива кватернионов xyzw."""
    q = np.atleast_2d(np.asarray(quaternion, float))
    a = np.asarray(axis, float)
    angle = np.degrees(2*np.arctan2(q[:, :3]@(a/np.linalg.norm(a)), q[:, 3]))
    return (angle+180)%360-180


def drive(rule, quaternion):
    """Кватернионы ведомой кости. Та же формула работает в assets/template/drive.gd."""
    angle = twist(quaternion, rule["axis"])
    angle = np.where(angle >= 0, angle*rule["gain"], angle*rule["back"])
    half = np.radians(np.clip(angle, rule["min"], rule["max"]))/2
    axis = np.asarray(rule["axis"], float)
    axis = axis/np.linalg.norm(axis)
    return np.column_stack((np.sin(half)[:, None]*axis, np.cos(half)))


@lru_cache(maxsize=1)
def hand_book():
    return json.loads((HOME/"assets/template/hands.json").read_text(encoding="utf8"))


def hand_shape(name, side, amount=1., diameter_mm=None, level="full", book=None):
    """Форма кисти для actors[].bones: {кость: [x, y, z]} в градусах. Герою core фаланги не пишутся.
    book: свой набор форм вместо встроенного, например из hands.json проекта."""
    shapes = {k: v for k, v in (hand_book() if book is None else book).items() if k != "note"}
    if name not in shapes or side not in schema.SIDES:
        raise ValueError("Форма кисти: "+", ".join(shapes)+"; сторона .R или .L")
    item = shapes[name]
    if "steps" in item:
        steps = item["steps"]
        mm = np.clip(40 if diameter_mm is None else diameter_mm, steps[0]["mm"], steps[-1]["mm"])
        sizes = [s["mm"] for s in steps]
        bones = {b: [float(np.interp(mm, sizes, [s["bones"].get(b, [0, 0, 0])[k] for s in steps]))
                     for k in range(3)] for b in steps[0]["bones"]}
    else:
        bones = item["bones"]
    allowed = names(level)
    return {bone+side: [round(v*amount, 2) for v in _mirror(euler, side, axial=True)]
            for bone, euler in bones.items() if bone+side in allowed}


class Skeleton:
    """Имена, родители, локальный покой (м, рост основы) и правила выбранного уровня."""
    def __init__(self, level, arm=1., hand=1., present=None):
        self.level, self.hand = level, hand
        self.report = {}
        self.groups = groups(level, present)
        self.rows = table(level, present)
        self.names = names(level, present)
        self.joint = {name: i for i, name in enumerate(self.names)}
        parents = dict(schema.PARENT, **{r["bone"]: r["parent"] for r in self.rows})
        self.parents = [self.joint.get(parents[n], -1) for n in self.names]
        with pair_rig._library() as keys:
            rest = keys["rest"].copy()
        for side in schema.SIDES:
            for bone in ("Forearm", "Hand", *schema.FINGERS):
                rest[self.joint[bone+side], 0] *= arm
        for name in self.groups:
            group = book()["groups"][name]
            for side in schema.SIDES:
                for bone, at in group.get("moves", {}).items():
                    rest[self.joint[bone+side]] = np.array(_mirror(at, side))/1000*hand
        self.rest = np.vstack((rest, *[np.array(r["at"])[None]/1000*self._unit(r, arm)
                                       for r in self.rows]))

    def place(self, world):
        """Поставить измеренные кости в мировые точки основы. Родители уже на месте или в том же списке."""
        here = self.world()
        here.update({k: np.asarray(v, float) for k, v in world.items()})
        for name in world:
            i = self.joint[name]
            self.rest[i] = here[name]-here[self.names[self.parents[i]]]

    def _unit(self, row, arm):
        """Кисть масштабируется целиком, точки скручивания следуют длине руки."""
        return {"fingers": self.hand, "twist": arm if row["at"][0] else 1.}.get(row["group"], 1.)

    def world(self):
        out = self.rest.copy()
        for i, parent in enumerate(self.parents):
            if parent >= 0:
                out[i] += out[parent]
        return dict(zip(self.names, out))

    def tracks(self, keys):
        """Дорожки ведомых костей для пяти клипов. Исходные дорожки не меняются."""
        result = {}
        for clip in schema.CLIPS:
            for row in self.rows:
                rule = row.get("rule")
                source = f"{clip}.rotation.{rule['source']}" if rule else None
                if source in keys:
                    data = np.asarray(keys[source])
                    out = np.column_stack((data[:, 0], drive(rule, data[:, 1:])))
                    result[f"{clip}.rotation.{row['bone']}"] = out.astype("<f4")
        return result

    def rules(self):
        return [dict(bone=r["bone"], **r["rule"]) for r in self.rows if "rule" in r]


def _tagged(parts, kind, side):
    return [i for i, p in enumerate(parts) if p.get("tag") == (kind, side)]


def _hands(trunk, skeleton, fit, *, image=None, coat=None, **_):
    import rig_hand
    style = dict(fit.get("hand_style", {}))
    if "polish" in style:       # пиксель образца на портрете -> UV общего атласа
        x, y = style["polish"]
        style["polish"] = (x/coat.width, (coat.height+4+y)/coat.height)
    for side in schema.SIDES:
        old = _tagged(trunk, "hand", side)
        if len(old) != 6:
            raise Unsupported("у сетки нет размеченной кисти (ожидались ладонь и пять пальцев)")
        arm = _tagged(trunk, "arm", side)
        part = rig_hand.place(trunk[old[0]], trunk[arm[0]] if arm else None, skeleton, side,
                              **style)
        for index in reversed(old[1:]):
            del trunk[index]
        trunk[old[0]] = part


def _stops(u, stops):
    """Доли соседних костей для положения u вдоль звена, плавно между опорными точками."""
    if u <= stops[0][1]:
        return {stops[0][0]: 1.}
    for (a, lo), (b, hi) in zip(stops, stops[1:]):
        if u < hi:
            t = (u-lo)/(hi-lo)
            t = t*t*(3-2*t)
            return {a: 1-t, b: t}
    return {stops[-1][0]: 1.}


def _twist(trunk, skeleton, fit, **_):
    """Разделить вес длинных звеньев между концами. Форма покоя и чужие веса не меняются."""
    world = skeleton.world()
    for side in schema.SIDES:
        for split in book()["groups"]["twist"]["splits"]:
            bone = split["bone"]+side
            start = world[bone]
            line = world[split["to"]+side]-start
            stops = [(name+side, at) for name, at in split["stops"]]
            for part in trunk:
                for i, row in enumerate(part["weights"]):
                    if bone in row:
                        row = dict(row)
                        value = row.pop(bone)
                        u = float((part["positions"][i]-start)@line/(line@line))
                        for name, share in _stops(u, stops).items():
                            row[name] = row.get(name, 0.)+value*share
                        part["weights"][i] = row


def _face(trunk, skeleton, fit, *, skull, head, image, coat):
    import rig_face
    if image is None:
        raise Unsupported("нет портрета головы")
    try:
        skull[0], bones, report = rig_face.build(skull[0], skull[1:3], image, coat, head["mouth_mm"])
    except ValueError as error:
        raise Unsupported(str(error)) from None
    skeleton.place(bones)
    skeleton.report["face"] = report


def _strands(trunk):
    """Отдельные пряди ниже плеч: {цепочка: части}. Передние без пары уходят в боковые."""
    chains = {k: [] for k in ("HairFront.R", "HairFront.L", "HairSide.R", "HairSide.L", "HairBack")}
    for part in trunk:
        p = part["positions"]
        if p[:, 1].max() <= 1.61 or p[:, 1].min() > 1.40:
            continue
        tip = p[np.argsort(p[:, 1])[:10]].mean(0)
        side = ".L" if tip[0] > 0 else ".R"
        name = "HairFront"+side if tip[2] > -.02 else "HairBack" if abs(tip[0]) < .055 else "HairSide"+side
        chains[name].append(part)
    if not (chains["HairFront.R"] and chains["HairFront.L"]):
        for side in schema.SIDES:
            chains["HairSide"+side] += chains.pop("HairFront"+side)
    if not (chains["HairSide.R"] and chains["HairSide.L"]):
        return {}
    return {k: v for k, v in chains.items() if v}


def _hair_groups(trunk):
    found = _strands(trunk)
    kinds = {"hair_side": "HairSide.R", "hair_back": "HairBack", "hair_front": "HairFront.R"}
    return [group for group, chain in kinds.items() if chain in found]


def _hair(trunk, skeleton, fit, **_):
    """Доля Chest и Spine2 у прядей переходит цепочке. Корни на Head и Neck остаются прежними."""
    top, bones = 1.49, {}
    for name, parts in _strands(trunk).items():
        stem, dot, side = name.partition(".")
        p = np.concatenate([q["positions"] for q in parts])
        low = float(p[:, 1].min())+.02
        levels = [top-(top-low)*k/3 for k in range(3)]
        chain = [f"{stem}{k+1}{dot}{side}" for k in range(3)]
        for bone, y in zip(chain, levels):
            near = p[np.argsort(np.abs(p[:, 1]-y))[:24]]
            bones[bone] = np.array([near[:, 0].mean(), y, near[:, 2].mean()])
        length = top-low
        stops = [(chain[0], .12), (chain[1], .50), (chain[2], .84)]
        for part in parts:
            for i, row in enumerate(part["weights"]):
                value = row.get("Chest", 0.)+row.get("Spine2", 0.)
                if value > 0:
                    row = {k: v for k, v in row.items() if k not in ("Chest", "Spine2")}
                    for bone, share in _stops((top-part["positions"][i][1])/length, stops).items():
                        row[bone] = value*share
                    part["weights"][i] = row
    skeleton.place(bones)


STEPS = {"fingers": _hands, "twist": _twist, "face": _face}


def build(level, trunk, skull, fit, head, image=None, coat=None):
    """Расширить части на месте и вернуть Skeleton. Unsupported не меняет входные части."""
    arm = float(fit.get("arm_scale", 1.))
    hand = float(np.clip(arm, *book()["groups"]["fingers"]["hand_scale"]))
    optional = _hair_groups(trunk) if level == "full" else []
    skeleton = Skeleton(level, arm, hand, present=optional)
    for name in skeleton.groups:
        if name in STEPS:
            STEPS[name](trunk, skeleton, fit, skull=skull, head=head, image=image, coat=coat)
    if optional:
        _hair(trunk, skeleton, fit)
    return skeleton


def choose(requested, trunk, skull, fit, head, image=None, coat=None):
    """Выбрать уровень. None означает лучший возможный, явный уровень не понижается молча.

    Возвращает (Skeleton или None для core, trunk, skull, отчёт).
    """
    from copy import deepcopy
    auto = requested is None
    want = book()["default_new"] if auto else requested
    if want not in CHOICES:
        raise ValueError("Уровень рига: core, hands или full")
    reasons = []
    for level in reversed(CHOICES[1:CHOICES.index(want)+1]):
        body, face = deepcopy(trunk), deepcopy(skull)
        try:
            skeleton = build(level, body, face, fit, head, image, coat)
        except Unsupported as error:
            if not auto:
                raise ValueError(f"Риг {level} невозможен: {error}. Убери --rig или выбери уровень ниже") from None
            reasons.append(f"{level}: {error}")
            continue
        report = dict(skeleton.report, level=level, requested=requested or "auto", bones=len(skeleton.names),
                      groups=skeleton.groups, lowered=reasons)
        return skeleton, body, face, report
    return None, trunk, skull, dict(level="core", requested=requested or "auto", bones=32, groups=[], lowered=reasons)


def read_seed(path):
    """Массивы base.gdseed без Godot."""
    from zipfile import ZipFile
    with ZipFile(path) as z:
        info = json.loads(z.read("info"))
        form = dict(p=("<f4", 3), rest=("<f4", 3), joints=("<i4", 4), weights=("<f4", 4), tri=("<u4", 3))
        data = {k: np.frombuffer(z.read(k), t).reshape(-1, n) for k, (t, n) in form.items()}
        tracks = {k: np.frombuffer(z.read(k), "<f4").reshape(-1, 5 if ".rotation." in k else 4) for k in info["tracks"]}
    return info, data, tracks


def hips_range(info):
    """Где может быть таз героя с пропорциями относительно обычной дорожки.

    Стоя он выше ровно на удлинение ног, в позах клипов остаётся в этих пределах с запасом 6 см.
    Возвращает (удлинение ног в метрах, множитель роста), низ и верх.
    """
    import studio_proportions as form
    values = info["proportions"]
    unit = form.Form(values).unit
    legs = ((values["shin"]-1)*(form.KNEE-form.ANKLE) + (values["thigh"]-1)*(form.HIP-form.KNEE))*info["scale"]*unit
    return (legs, unit), min(0., legs)-.06, max(0., legs)+.06


def audit(project, actor):
    """Сверить уровень рига нативного героя: рецепт, запись исполнителя, кости, веса, клипы, правила."""
    def need(ok, text):
        if not ok:
            raise ValueError(f"{actor}: {text}")
    project = Path(project)
    entry = json.loads((project/"cast.json").read_text(encoding="utf8"))[actor]
    need(entry.get("ref") == "native", "проверка уровней нужна только нативным героям")
    info, data, tracks = read_seed(project/"source"/actor/"base.gdseed")
    recipe = json.loads((project/"source"/actor/"design.json").read_text(encoding="utf8"))
    level = entry.get("rig", {}).get("level", "core")
    need(level == info.get("rig_level", "core") == recipe.get("rig", "core"),
         "уровень в рецепте, сетке и cast.json различается")
    bones = record_names(entry)
    need(tuple(info["names"]) == bones and entry["joints"] == len(bones), "состав костей не соответствует уровню")
    need(tuple(info["names"][:32]) == schema.NAMES and info["parents"][:32] ==
         [pair_rig.JOINT.get(p, -1) for p in schema.PARENT.values()], "изменены первые 32 кости")
    need(all(-1 <= p < i for i, p in enumerate(info["parents"][32:], 32)), "родитель идёт после кости")
    w, ids = data["weights"].astype(float), data["joints"]
    need(w.shape[1] == 4 and np.isfinite(w).all() and (w >= 0).all() and abs(w.sum(1)-1).max() < 1e-5,
         "веса не нормированы")
    need(ids.min() >= 0 and ids.max() < len(bones), "номер кости вне скелета")
    need(set(np.unique(ids[w > 0])) == set(range(len(bones))), "есть кости без веса")
    rules = {r["bone"]: r for r in info.get("rig_drive", [])}
    with pair_rig._library() as keys:
        source = [k for k in keys.files if k != "rest"]
        for key in source:
            value = keys[key].copy()
            if ".translation." in key and "proportions" in info:    # таз пересчитан под длину ног
                need(info["proportions"] == recipe.get("proportions"), "пропорции в рецепте и сетке различаются")
                need(key in tracks and np.array_equal(tracks[key][:, 0], value[:, 0]), "изменено время дорожки "+key)
                legs, low, high = hips_range(info)
                moved = tracks[key][:, 1:] - value[:, 1:].astype(float)*info["scale"]*legs[1]
                need(np.abs(moved[:, [0, 2]]).max() < 1e-4, "таз сдвинут в сторону: "+key)
                need(low <= moved[:, 1].min() and moved[:, 1].max() <= high, "высота таза не от этих пропорций: "+key)
                need(not key.startswith("Stand.") or np.abs(moved[:, 1]-legs[0]).max() < .02,
                     "высота таза не от этих пропорций: "+key)
                continue
            if ".translation." in key:
                value[:, 1:] = (value[:, 1:].astype(float)*info["scale"]).astype("<f4")
            need(key in tracks and np.array_equal(tracks[key], value), "изменена дорожка "+key)
    for key in set(tracks)-set(source):
        clip, _, bone = key.split(".", 2)
        need(bone in rules, "лишняя дорожка "+key)
        rule = rules[bone]
        base = tracks[f"{clip}.rotation.{rule['source']}"]
        need(np.allclose(tracks[key][:, 1:], drive(rule, base[:, 1:]), atol=1e-6), "дорожка не по правилу "+key)
    return dict(actor=actor, level=level, bones=len(bones), groups=entry.get("rig", {}).get("groups", []),
                vertices=len(w), influences_max=int((w > 0).sum(1).max()), clips=info["clips"],
                source_tracks=len(source), driven_tracks=len(tracks)-len(source))
