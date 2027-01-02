#!/usr/bin/env python3
"""Обводка пены по пикселям исходника -> полотна площадки surf в метрах.

  python -B assets/surf/surf_trace.py PIXELS.json PROJECT/surf_trace.json --blocking PROJECT/reference/blocking.json

PIXELS.json: {"size": [ширина, высота], "shell": [{"id": ..., "keys": [[кадр, гребень, край, выгиб], ...], поля полотна}]}.
Кадр это номер кадра исходника, гребень и край это по пять точек [x, y]. Выгиб середины в пикселях (по умолчанию 0)
или пять точек середины. Камера и доска берутся из blocking.json, вода из ключей площадки.
Потом в take.json: "surf": {"trace": "surf_trace.json"}. Порядок: references/surf.md.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys
sys.dont_write_bytecode = True

SKILL_KEYS = Path(__file__).resolve().with_name("surf_keys.json")


def need(condition, message):
    if not condition:
        raise ValueError(message)


def value(rows, f):
    """Значение ключей в кадре f: та же монотонная кубика, что в surf.gd."""
    if not isinstance(rows[0], list):
        return rows
    if f <= rows[0][0]:
        return rows[0][1:]
    i = 0
    while i < len(rows) and rows[i][0] <= f:
        i += 1
    if i == len(rows):
        return rows[-1][1:]
    a, b = rows[i-1], rows[i]
    h = b[0]-a[0]
    u = (f-a[0])/h
    out = []
    for k in range(1, len(a)):
        d = (b[k]-a[k])/h
        ma = mb = 0.0
        if i > 1:
            c = (a[k]-rows[i-2][k])/(a[0]-rows[i-2][0])
            ma = 2*c*d/(c+d) if c*d > 0 else 0.0
        if i+1 < len(rows):
            c = (rows[i+1][k]-b[k])/(rows[i+1][0]-b[0])
            mb = 2*c*d/(c+d) if c*d > 0 else 0.0
        u2, u3 = u*u, u*u*u
        out.append((2*u3-3*u2+1)*a[k]+(u3-2*u2+u)*h*ma+(3*u2-2*u3)*b[k]+(u3-u2)*h*mb)
    return out


def knot(a, x, step):
    k = min(max(x/step+2, 0.0), 3.999)
    i = int(k)
    f = k-i
    p0, p1, p2, p3 = a[max(i-1, 0)], a[i], a[i+1], a[min(i+2, 4)]
    return p1+.5*f*(p2-p0+f*(2*p0-5*p1+4*p2-p3+f*(3*(p1-p2)+p3-p0)))


def water(keys, f, board):
    """Высота стены волны y(x, z) на кадре ключей f, с подъёмом под доской, без ряби."""
    zb, yb, zc = value(keys["body"], f)[:3]
    crest = value(keys["crest"], f)
    step, fit = keys.get("knot_step", .75), keys.get("fit", 1)

    def rise(x, z):
        depth = min(max((z-zb)/(zc-zb), 0.0), 1.0)
        a = math.asin(depth*math.sin(1.36))
        return a/1.36, yb+(knot(crest, x, step)-yb)*(1-math.cos(a))/(1-math.cos(1.36))

    def high(x, z):
        share, y = rise(x, z)
        if board is None:
            return y
        bx, by, bz = board
        dz = z-bz
        s = min(share/.85, 1.0)
        wide = math.exp(-((x-bx)/2.4)**2-((dz/1.7)**2 if dz > 0 else 0))*(1-s*s*(3-2*s))
        return y+(by-.055-rise(bx, bz)[1])*wide*fit

    return high, zc


def camera(tracks, i):
    """Глаз, базис (вправо, вверх, назад) и вертикальный fov кадра i, как в take_player."""
    eye = tracks["camera.pos"][i]
    if tracks.get("camera.quat"):
        x, y, z, w = tracks["camera.quat"][i]
        basis = [(1-2*(y*y+z*z), 2*(x*y+z*w), 2*(x*z-y*w)),
                 (2*(x*y-z*w), 1-2*(x*x+z*z), 2*(y*z+x*w)),
                 (2*(x*z+y*w), 2*(y*z-x*w), 1-2*(x*x+y*y))]
    else:
        back = unit([e-a for e, a in zip(eye, tracks["camera.aim"][i])])
        right = unit(cross((0, 1, 0), back))
        up = cross(back, right)
        roll = math.radians(tracks["camera.roll"][i][0]) if tracks.get("camera.roll") else 0.0
        c, s = math.cos(roll), math.sin(roll)
        basis = [[c*r+s*u for r, u in zip(right, up)], [c*u-s*r for r, u in zip(right, up)], back]
    return eye, basis, tracks["camera.fov"][i][0]


def cross(a, b):
    return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])


def unit(a):
    n = math.sqrt(sum(v*v for v in a))
    need(n > 1e-9, "камера: взгляд не определён")
    return tuple(v/n for v in a)


def land(pixel, size, view, high, zc):
    """Точка, где луч из пикселя встречает воду. Выше гребня это отвесная плоскость за ним."""
    eye, (right, up, back), fov = view
    focal = size[1]/2/math.tan(math.radians(fov)/2)
    u, v = (pixel[0]-size[0]/2)/focal, (size[1]/2-pixel[1])/focal
    ray = [u*r+v*s-b for r, s, b in zip(right, up, back)]
    k = .5
    while k < 14:
        q = [e+d*k for e, d in zip(eye, ray)]
        if q[2] <= zc or q[1] <= high(q[0], q[2]):
            break
        k += .01
    return [round(v, 3) for v in q]


def middle(crest, edge, bulge):
    """Средний ряд: посередине между гребнем и краем, выгнут вбок на bulge пикселей."""
    if isinstance(bulge, list):
        return bulge
    out = []
    for (px, py), (qx, qy) in zip(crest, edge):
        dx, dy = qx-px, qy-py
        n = math.hypot(dx, dy) or 1
        out.append(((px+qx)/2+bulge*dy/n, (py+qy)/2-bulge*dx/n))
    return out


def trace(doc, blocking, keys, deck="board"):
    """Вернуть {"shell": [...]} для surf.trace. Остальные поля PIXELS.json переходят как есть."""
    size = doc.get("size")
    need(isinstance(size, list) and len(size) == 2 and min(size) > 0, "нужно size: [ширина, высота]")
    need(doc.get("shell"), "нет списка shell")
    pts, tracks = blocking["pts"], blocking["tracks"]
    for name in ("camera.pos", "camera.fov"):
        need(name in tracks, f"в blocking.json нет канала {name}")
    fps, used, shells = keys.get("fps", 24), set(), []
    for spec in doc["shell"]:
        who = spec.get("id")
        need(who and who not in used, f"у каждого полотна свой id: {who!r}")
        used.add(who)
        for name in ("cover", "power"):
            need(name in spec, f"{who}: нет поля {name}")
        net, last = [], -1
        for row in spec.get("keys", []):
            need(len(row) in (3, 4), f"{who}: ключ это [кадр, гребень, край, выгиб]")
            i, crest, edge = row[:3]
            need(isinstance(i, int) and last < i < len(pts), f"{who}: кадры по возрастанию, от 0 до {len(pts)-1}")
            last = i
            lines = [crest, middle(crest, edge, row[3] if len(row) == 4 else 0), edge]
            need(all(len(line) == 5 and all(len(p) == 2 for p in line) for line in lines), f"{who}, кадр {i}: в ряду пять точек [x, y]")
            f = round(pts[i]*fps, 3)
            board = tracks.get(f"{deck}.pos")
            high, zc = water(keys, f, board and board[i])
            view = camera(tracks, i)
            net.append([f, *(v for line in lines for p in line for v in land(p, size, view, high, zc))])
        need(net, f"{who}: нет ключей")
        # Ключи силы и плотности тоже даны в кадрах исходника.
        timed = {name: [[round(pts[r[0]]*fps, 3), *r[1:]] for r in spec[name]]
                 for name in ("cover", "power") if isinstance(spec[name][0], list)}
        shells.append({**{k: v for k, v in spec.items() if k != "keys"}, **timed, "net": net})
    return {**{k: v for k, v in doc.items() if k not in ("size", "shell")}, "shell": shells}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("pixels", type=Path, help="обводка в пикселях")
    parser.add_argument("out", type=Path, help="куда писать surf_trace.json")
    parser.add_argument("--blocking", type=Path, required=True, help="blocking.json сцены: камера и доска")
    parser.add_argument("--keys", type=Path, default=SKILL_KEYS, help="ключи площадки: гребень и подошва волны")
    parser.add_argument("--deck", default="board", help="имя опоры в каналах")
    args = parser.parse_args(argv)
    for path in (args.pixels, args.blocking, args.keys):
        need(path.is_file(), f"Не найдено: {path}")
    keys = json.loads(args.keys.read_text("utf-8-sig"))
    doc = trace(json.loads(args.pixels.read_text("utf-8-sig")), json.loads(args.blocking.read_text("utf-8-sig")), keys, args.deck)
    args.out.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":"))+"\n", "utf-8")
    return dict(out=str(args.out), shells=[s["id"] for s in doc["shell"]], take={"surf": {"trace": args.out.name}})


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        print(json.dumps(main(), ensure_ascii=False, indent=1))
    except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
        raise SystemExit(f"surf_trace: {error}") from None
