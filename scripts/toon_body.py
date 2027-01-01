"""Тело семейства toon на костях RIG-32: одежда, толстые кисти, веса и GLB с пятью клипами каталога."""
from __future__ import annotations

import hashlib
import io

import numpy as np
from PIL import Image

import pair_rig
import rig_schema as schema
import toon_mesh as m

CELLS = ("skin", "shirt", "sleeve", "trim", "pants", "shoe", "sole", "hair", "eye", "pupil")
FINGERS = {"Thumb": (.018, .058, .045), "Index": (.088, .036, .040), "Middle": (.094, .004, .043),
           "Ring": (.088, -.027, .037), "Little": (.086, -.033, .035)}


def joints(body):
    """Мировые центры суставов в метрах. Пропорции мультяшные, имена и родители RIG-32."""
    leg, torso, arm, wide = body["leg"], body["torso"], body["arm"], body["shoulder"]
    hips = .055+leg
    y = lambda k: hips+torso*k
    at = {"Hips": (0, hips, 0), "Spine": (0, y(.22), 0), "Spine2": (0, y(.45), 0), "Chest": (0, y(.66), 0),
          "Neck": (0, y(1), 0), "Head": (0, y(1)+.045, .004)}
    for s, k in ((".R", -1), (".L", 1)):
        row = {"Clavicle": (.03, y(.84), 0), "Arm": (wide, y(.84), 0), "Forearm": (wide+arm*.5, y(.84), 0),
               "Hand": (wide+arm, y(.84), 0), "Leg": (body["stance"], hips-.005, 0),
               "Shin": (body["stance"], .055+leg*.48, .002), "Boot": (body["stance"], .055, 0),
               "Toe": (body["stance"], .025, .07)}
        h = np.array(row["Hand"])
        for name, (x, z, _) in FINGERS.items():
            row[name] = h+np.array([x*.62 if name != "Thumb" else x, -.002, z*.9])*body["hand"]
        at.update({n+s: (v[0]*k, v[1], v[2]) for n, v in row.items()})
    return {n: np.array(at[n], float) for n in schema.NAMES}


def _weights(p, J, bones, soft):
    """Вес по расстоянию до отрезков костей. Конец кости это сустав ребёнка."""
    ends = {"Head": J["Head"]+[0, .3, 0], "Hips": J["Spine"], "Chest": J["Neck"], "Neck": J["Head"]}
    for s in schema.SIDES:
        k = -1 if s == ".R" else 1
        ends.update({"Clavicle"+s: J["Arm"+s], "Hand"+s: J["Middle"+s], "Toe"+s: J["Toe"+s]+[0, 0, .05]})
        for f in schema.FINGERS:
            ends[f+s] = J[f+s]+[k*.05, 0, 0] if f != "Thumb" else J[f+s]+[k*.03, 0, .05]
    for n in schema.NAMES:
        child = next((c for c in schema.NAMES if schema.PARENT[c] == n), None)
        ends.setdefault(n, J[child] if child else J[n])
    d = np.stack([m.capsule(p, J[b], ends[b]+1e-6, 0.) for b in bones], axis=1)
    w = np.exp(-(d-d.min(1, keepdims=True))/soft)
    w[w < .03] = 0
    w /= w.sum(1, keepdims=True)
    return [{b: float(v) for b, v in zip(bones, row) if v > 0} for row in w]


def _part(p, n, faces, cell, weights, ao):
    uv = np.tile([(CELLS.index(cell)+.5)/16, .5], (len(p), 1))
    return dict(positions=p, uv=uv, colors=np.repeat(ao[:, None], 3, 1), faces=faces, weights=weights)


def build(body, clay, seed, step):
    """Части в T-позе. Цвет вершины это только затенение щелей, оттенок лежит в атласе."""
    J, parts = joints(body), []
    noise = m.lumps(seed+9, .0016 if clay else 0., 40.)
    fat, hips, chest = body["belly"], J["Hips"], J["Chest"]
    sides = ((".R", -1), (".L", 1))

    def torso(p):
        a = m.ellipsoid(p, hips+[0, .045, .008], np.array([.118, .105, .108])*fat)
        b = m.ellipsoid(p, chest+[0, .0, -.002], (body["shoulder"]*.98, .088, .083))
        return m.union(.09, a, b)

    def sleeves(p):
        q = np.stack([np.abs(p[..., 0]), p[..., 1], p[..., 2]], -1)
        return m.capsule(q, J["Arm.L"]-[.03, .004, 0], J["Hand.L"]-[.012, 0, 0], .047, .046)

    def shirt(p):
        out = m.union(.035, torso(p), sleeves(p))
        cut = np.maximum(hips[1]-.012-p[..., 1], np.abs(p[..., 0])-J["Hand.L"][0]+.010)
        return -m.union(.016, -out, -cut)+noise(p)

    def legs(p):
        q = np.stack([np.abs(p[..., 0]), p[..., 1], p[..., 2]], -1)
        pelvis = m.ellipsoid(p, hips+[0, .018, .004], np.array([.108, .066, .096])*fat)
        leg = m.capsule(q, J["Leg.L"], J["Boot.L"]+[0, .022, -.004], .060, body["cuff"])
        return -m.union(.012, -m.union(.03, pelvis, leg), p[..., 1]-J["Boot.L"][1]-.014)+noise(p)

    def shoe(p):
        q = np.stack([np.abs(p[..., 0]), p[..., 1], p[..., 2]], -1)
        b = J["Boot.L"]
        up = m.union(.03, m.ellipsoid(q, [b[0]+.004, .036, .058], (.056, .043, .074)),
                     m.capsule(q, b+[0, -.01, -.008], b+[0, .024, -.006], .050))
        return -m.union(.006, -up, p[..., 1]-.013)+noise(p)

    def sole(p):
        q = np.stack([np.abs(p[..., 0]), p[..., 1], p[..., 2]], -1)
        b = J["Boot.L"]
        flat = m.union(.03, m.ellipsoid(q*[1, 0, 1], [b[0]+.004, 0, .058], (.060, .05, .079)),
                       m.ellipsoid(q*[1, 0, 1], [b[0], 0, -.008], (.055, .05, .055)))
        d = np.stack([flat, np.abs(p[..., 1]-.011)-.010], -1)+.005
        return np.linalg.norm(np.maximum(d, 0), axis=-1)+np.minimum(d.max(-1), 0)-.005

    size = body["hand"]
    def hand(p):
        q = np.stack([np.abs(p[..., 0]), p[..., 1], p[..., 2]], -1)
        h = J["Hand.L"]
        k = (q-h)/size
        out = m.union(.02, m.ellipsoid(k, [.040, 0, .004], (.050, .028, .047)), m.capsule(k, [-.05, 0, 0], [.01, 0, 0], .027))
        for name, z in (("Index", .031), ("Middle", .002), ("Ring", -.027)):
            a = [.060, 0, z*.9]
            b = [.060+FINGERS[name][2]*1.05, -.004, z*1.12]
            out = m.union(.010, out, m.capsule(k, a, b, .0175, .0165))
        out = m.union(.014, out, m.capsule(k, [.014, -.002, .026], [.052, -.006, .068], .0185, .0165))
        return out*size+noise(p)*.6

    def trims(p):
        q = np.stack([np.abs(p[..., 0]), p[..., 1], p[..., 2]], -1)
        h = J["Hand.L"]
        cuff = m.torus(q, h-[.014, 0, 0], [1, 0, 0], .040, .0125, 1.25)
        collar = m.torus(p, J["Neck"]+[0, .004, .0], [0, 1, .12], .068, .021, 1.1)
        return np.minimum(cuff, collar)+noise(p)*.5

    def hood(p):
        out = m.torus(p, J["Neck"]+[0, .002, -.030], [0, 1, -.35], .078, .030, 1.15)
        return m.union(.03, out, m.ellipsoid(p, J["Neck"]+[0, -.035, -.092], (.070, .062, .038)))

    reach = J["Hand.L"][0]+.17*size
    spine = ["Hips", "Spine", "Spine2", "Chest"]
    arms = [n+s for s, _ in sides for n in ("Clavicle", "Arm", "Forearm", "Hand")]
    legs_b = [n+s for s, _ in sides for n in ("Leg", "Shin", "Boot")]
    hand_b = [n+s for s, _ in sides for n in ("Forearm", "Hand", *schema.FINGERS)]
    top = J["Neck"][1]
    whole = lambda p: np.minimum.reduce([shirt(p), legs(p), shoe(p), hand(p)])
    plan = [(shirt, "shirt", spine+arms, .020, (-.0, hips[1]-.05, -.20*fat), (reach, top+.09, .20*fat)),
            (legs, "pants", ["Hips", *legs_b], .020, (0, .03, -.2), (.22*fat, hips[1]+.14, .2)),
            (shoe, "shoe", [n+s for s, _ in sides for n in ("Boot", "Toe")], .016, (0, -.03, -.12), (.2, .18, .2)),
            (sole, "sole", [n+s for s, _ in sides for n in ("Boot", "Toe")], .016, (0, -.03, -.12), (.2, .06, .2)),
            (hand, "skin", hand_b, .009, (0, top-.25, -.13), (reach, top+.1, .15)),
            (trims, "trim", ["Chest", "Neck", *[n+s for s, _ in sides for n in ("Forearm", "Hand")]], .010,
             (0, top-.15, -.14), (reach, top+.07, .14))]
    if body["hood"]:
        plan.append((hood, "shirt", ["Chest", "Neck"], .03, (0, top-.16, -.2), (.2, top+.09, .12)))
    for field, cell, bones, soft, low, high in plan:
        low = np.array([-high[0], low[1], low[2]])
        fine = step*.62 if field in (hand, trims, sole) else step
        p, n, faces = m.surface(field, low, np.array(high), fine)
        weights = _weights(p, J, bones, soft)
        ao = np.clip(.25+.75*m.occlusion(whole, p, n), 0, 1)
        row = _part(p, n, faces, cell, weights, ao)
        if field is shirt:
            # Рукава красятся полосой вдоль руки, грудь полосой по высоте.
            far = np.abs(p[:, 0]) > J["Arm.L"][0]+.006
            row["uv"][far, 0] = (CELLS.index("sleeve")+.5)/16
        parts.append(row)
    # Шея и запасная неподвижная голова держат веса Neck и Head в самом GLB.
    return J, parts


def still_head(J, head, hair, step):
    """Неподвижная голова внутри GLB: модель полна и без слоя toon. Живой слой её прячет."""
    at, out = J["Head"], []
    p, n, faces = m.surface(head.field, (-.40, -.16, -.32), (.40, .56, .40), step)
    low = m.smooth(-.02, -.07, p[:, 1]) if False else 1-m.smooth(-.06, -.01, p[:, 1])
    w = [{"Head": float(1-.9*v), "Neck": float(.9*v)} if v > 0 else {"Head": 1.} for v in low]
    out.append(_part(p+at, n, faces, "skin", w, np.ones(len(p))))
    for e, r in head.eyes:
        for c, s, cell in ((e, r, "eye"), (e+[0, 0, r[2]*.62], r*.47, "pupil")):
            q, nn, f = m.ball(14, 20)
            out.append(_part(q*s+c+at, nn, f, cell, [{"Head": 1.}]*len(q), np.ones(len(q))))
    q, nn, f = hair
    out.append(_part(q+at, nn, f, "hair", [{"Head": 1.}]*len(q), np.ones(len(q))))
    for row in out:
        row["uv"][:, 1] = .9
    return out


def export(path, key, J, parts, palette):
    """GLB с собственными смещениями суставов и клипами каталога, масштабированными по высоте таза."""
    atlas = Image.new("RGB", (256, 32))
    for i, cell in enumerate(CELLS):
        atlas.paste(tuple(palette[cell]), (i*16, 0, i*16+16, 32))
    geometry, _ = pair_rig._geometry(parts, 1.)
    local = np.array([J[n]-(J[schema.PARENT[n]] if schema.PARENT[n] else 0) for n in schema.NAMES])
    png = io.BytesIO()
    atlas.save(png, "PNG")
    glb = pair_rig._Glb(key)
    with pair_rig._library() as data:
        glb.rig(local)
        glb.mesh(geometry, png.getvalue())
        glb.motion(data, float(J["Hips"][1]/data["rest"][0][1]))
    raw = glb.pack()
    with path.open("xb") as f:
        f.write(raw)
    return dict(sha256=hashlib.sha256(raw).hexdigest(), vertices=len(geometry[0]), triangles=len(geometry[-1]),
                height_m=round(float(geometry[0][:, 1].max()), 4))
