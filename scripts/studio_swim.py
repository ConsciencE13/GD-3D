"""Спортивный купальник студийной героини: топ на широких лямках и шорты с высокой посадкой.

Вечернее платье натянуто на общий с телом лофт, поэтому раздеть его нельзя: под ним нет тела.
Здесь корпус, таз, ноги и босые стопы строятся заново гладкими сетками, а одежда лежит поверх
отдельной оболочкой с толщиной, кантом и собственным чётким листом ткани (1 px на мм и крупнее).
"""
from __future__ import annotations

import math

import numpy as np
from PIL import Image, ImageDraw

from pair_body import _Mesh, _chain, _mix, _ramp

PX = 1040                 # пикселей ткани на метр
SHEET = (1144, 560)
TOP_V, SHORTS_V = 6, 262  # строки листа, где начинаются топ и шорты
PRINTS = {
    "hibiscus": dict(ground=(245, 234, 217), petal=(214, 52, 84), light=(243, 128, 138), heart=(250, 204, 96),
                     leaf=(38, 124, 120), trim=(206, 44, 78)),
    "lagoon": dict(ground=(24, 92, 116), petal=(246, 226, 196), light=(255, 246, 228), heart=(244, 156, 84),
                   leaf=(74, 176, 168), trim=(244, 140, 92)),
}
N = 80                    # точек в кольце корпуса


def fabric(colors, seed=5):
    """Лист ткани: цветы, листья и точки без наложений, мелкое плетение. Рисуется вчетверо крупнее."""
    k, (w, h) = 4, SHEET
    image = Image.new("RGB", (w*k, h*k), colors["ground"])
    draw, rng, taken = ImageDraw.Draw(image), np.random.default_rng(seed), []

    def spot(radius, tries=400):
        for _ in range(tries):
            p = rng.uniform((0, 0), (w, h))
            if all(np.hypot(*(p-q)) > radius+r for q, r in taken):
                taken.append((p, radius))
                return p*k
        return None

    def shape(at, pts, color):
        draw.polygon([tuple(at+k*np.asarray(q)) for q in pts], fill=color)

    def petal(a, size, wide, notch=.0):
        t = np.linspace(0, 1, 26)
        half = wide*size*np.sin(np.pi*t**.8)**.8
        along = size*t
        side = np.array([math.cos(a), math.sin(a)]), np.array([-math.sin(a), math.cos(a)])
        edge = [along[i]*side[0]+half[i]*side[1] for i in range(26)]
        back = [along[i]*side[0]-half[i]*side[1] for i in range(26)][::-1]
        return edge+[size*(1-notch)*side[0]]+back

    for size in (31, 27, 24, 20, 17)*24:
        at = spot(size+1, 150)
        if at is None:
            continue
        turn = rng.uniform(0, 2*np.pi)
        for side in (-.55, .55):
            shape(at, petal(turn+side+np.pi/5, size*1.22, .17), colors["leaf"])
        for i in range(5):
            a = turn+i*2*np.pi/5
            shape(at, petal(a, size, .46, .09), colors["petal"])
            shape(at, petal(a, size*.72, .22), colors["light"])
            shape(at, petal(a, size*.50, .12), colors["petal"])
        tip = at+k*size*.62*np.array([math.cos(turn+.5), math.sin(turn+.5)])
        draw.line([tuple(at), tuple(tip)], fill=colors["heart"], width=int(2.6*k))
        for q, r in ((at, 3.2), (tip, 3.)):
            draw.ellipse([*(q-r*k), *(q+r*k)], fill=colors["heart"])
    for _ in range(170):
        at = spot(7)
        if at is not None:
            turn = rng.uniform(0, 2*np.pi)
            shape(at, petal(turn, 9, .28), colors["leaf"])
            shape(at, petal(turn+2.2, 7, .3), colors["light"])
    for _ in range(260):
        at = spot(3.4)
        if at is not None:
            draw.ellipse([*(at-1.7*k), *(at+1.7*k)], fill=colors["petal"])
    sheet = np.asarray(image.resize((w, h), Image.Resampling.LANCZOS), dtype=float)
    v, u = np.mgrid[:h, :w]
    weave = 1+.020*np.where((u+v) % 2, 1, -1)+.012*np.where(v % 4 < 2, 1, -1)
    return Image.fromarray(np.clip(sheet*weave[..., None], 0, 255).astype("uint8"))


def _cubic(knots, values, at):
    """Эрмитов сплайн без выбросов: кольца по высоте сшиваются гладко."""
    knots, values, at = np.asarray(knots, float), np.asarray(values, float), np.asarray(at, float)
    step = np.diff(knots)
    shape = (-1,)+(1,)*(values.ndim-1)
    slope = np.diff(values, axis=0)/step.reshape(shape)
    a, b = slope[:-1], slope[1:]
    both = np.where(a*b > 0, 2*a*b/np.where(a+b == 0, 1, a+b), 0)
    tangent = np.concatenate([slope[:1], both, slope[-1:]])
    k = np.clip(np.searchsorted(knots, at)-1, 0, len(step)-1)
    t = ((at-knots[k])/step[k]).reshape(shape)
    h = step[k].reshape(shape)
    return ((2*t**3-3*t**2+1)*values[k]+(t**3-2*t**2+t)*h*tangent[k]
            + (3*t**2-2*t**3)*values[k+1]+(t**3-t**2)*h*tangent[k+1])


def _torso(trunk):
    """Кольца корпуса из готового лофта: y -> N точек, 0 справа, N/4 спереди, 3N/4 сзади."""
    rings = []
    for i in range(5, 13):
        p = trunk[i]["positions"]
        for row in ((0, 1) if i == 5 else (1,)):
            rings.append(np.vstack((p[row*21:row*21+20], p[42+row*21:42+row*21+20])))
    rings = np.array(rings)
    spectrum = np.fft.rfft(rings, axis=1)
    spectrum[:, 13:] = 0        # мелкая гранёность исходных 40 точек уходит
    fine = np.fft.irfft(spectrum, N, axis=1)*N/40
    knots = np.maximum.accumulate(rings[..., 1].mean(1)+np.arange(len(rings))*1e-6)
    return lambda y: _cubic(knots, fine, np.atleast_1d(y))


def _leg(part, side):
    """Строки ноги: y, центр X, полуширина, центр Z, полуглубина."""
    p = part["positions"][:-34].reshape(2, -1, 9, 3)
    low, high = p.min((0, 2)), p.max((0, 2))
    rows = np.column_stack(((low+high)[:, 0]/2, (high-low)[:, 0]/2, (low+high)[:, 2]/2, (high-low)[:, 2]/2))
    y = p[..., 1].mean((0, 2))
    return lambda at: _cubic(y, rows, np.atleast_1d(at))


def _grid(mesh, points, uv, tone, weight, closed=True, group="swim", flip=False, lift=None):
    """Сетка по строкам точек. Нормали общей поверхности сшивает pair_rig по ключу weld."""
    points = np.asarray(points, float)
    rows, cols = points.shape[:2]
    if closed:
        points = np.concatenate([points, points[:, :1]], 1)
    uv = np.broadcast_to(np.asarray(uv, float), (rows, cols+closed, 2))
    tone = np.broadcast_to(np.asarray(tone, float), (rows, cols+closed))
    cols += closed
    flat = points.reshape(-1, 3)
    i = (np.arange(rows-1)[:, None]*cols+np.arange(cols-1)).ravel()
    faces = np.concatenate([np.column_stack((i, i+1, i+cols)), np.column_stack((i+1, i+cols+1, i+cols))])
    mesh.parts.append(dict(positions=flat.copy(), uv=uv.reshape(-1, 2)/mesh.size,
                           colors=np.repeat(np.clip(tone, 0, 1).reshape(-1, 1), 3, 1),
                           weights=[weight(p) for p in (flat if lift is None else lift.reshape(-1, 3))],
                           faces=faces[:, ::-1] if flip else faces, weld=group))


def _outward(rings):
    """Нормаль кольцевой поверхности с обходом справа налево через перед."""
    along = np.roll(rings, -1, 1)-np.roll(rings, 1, 1)
    up = np.gradient(rings, axis=0)
    n = np.cross(along, up)
    return n/np.maximum(np.linalg.norm(n, axis=2, keepdims=True), 1e-9)


def _cord(mesh, line, material, weight, wide, thick, normals=None, closed=False, tone=1.):
    """Кант или шнур овального сечения вдоль линии. wide вдоль поверхности, thick наружу."""
    line = np.asarray(line, float)
    tangent = np.roll(line, -1, 0)-np.roll(line, 1, 0) if closed else np.gradient(line, axis=0)
    tangent /= np.linalg.norm(tangent, axis=1, keepdims=True)
    out = np.tile([0., 0., 1.], (len(line), 1)) if normals is None else np.asarray(normals, float)
    out = out-(out*tangent).sum(1, keepdims=True)*tangent
    out /= np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-9)
    across = np.cross(tangent, out)
    a = np.arange(8)*np.pi/4
    ring = (line[:, None]+np.cos(a)[None, :, None]*across[:, None]*wide
            + np.sin(a)[None, :, None]*out[:, None]*thick)
    if closed:
        ring = np.concatenate([ring, ring[:1]])
    _grid(mesh, ring, mesh.palette[material], tone*(.90+.10*np.sin(a))[None, [*range(8), 0]], weight,
          group=f"cord{len(mesh.parts)}")


def _spine(p):
    return _chain(p[1], ["Hips", "Spine", "Spine2", "Chest", "Neck"],
                  [(.915, 1.09), (1.09, 1.20), (1.2, 1.32), (1.415, 1.505)])


def _leg_weight(side):
    names = ["Boot"+side, "Shin"+side, "Leg"+side, "Hips"]
    return lambda p: _chain(p[1], names, [(.097, .171), (.401, .536), (.78, .93)])


def _hip_weight(side):
    """Пояс держится таза и поясницы, штанина идёт за бедром."""
    leg = _leg_weight(side)
    return lambda p: _spine(p) if p[1] > .935 else leg(p)


def _foot(mesh, side, cx):
    s = 1 if side == ".L" else -1
    weight = lambda p: _mix("Boot"+side, "Toe"+side, _ramp(p[2], .075, .145))

    def cross(row, u, v):
        z, floor, top, half, dx, tone = row
        flat = math.copysign(abs(v)**(.55 if v > 0 else 1.), v)
        return ((cx+s*dx+math.copysign(abs(u)**.86, u)*half, floor+(top-floor)*(.5-.5*flat), z), u, z,
                tone*(.93-.08*v))

    foot = [(-.066, .016, .046, .013, 0, .95), (-.058, .005, .070, .025, 0, 1), (-.040, 0, .100, .031, 0, 1),
            (-.018, .001, .124, .0325, 0, 1), (.004, .003, .124, .0325, 0, 1), (.018, .004, .114, .0340, -.001, 1), (.040, .007, .091, .037, -.001, 1),
            (.068, .006, .069, .041, 0, 1), (.096, .002, .052, .0445, .001, 1), (.120, 0, .041, .045, .001, 1),
            (.139, .001, .032, .042, 0, 1), (.149, .004, .026, .036, -.002, .96)]
    mesh.loft(foot, 22, cross, "skin", weight)
    toes = [(-.0275, .186, .0135, .025), (-.0095, .187, .0092, .019), (.0065, .179, .0086, .0175),
            (.0210, .168, .0082, .0165), (.0335, .155, .0078, .0155)]
    for dx, tip, half, top in toes:
        root = tip-.050
        rows = [(root, .004, top+.004, half*.86, dx, .97), (root+.020, .003, top+.003, half*.94, dx, 1),
                (tip-.016, .001, top, half, dx, 1), (tip-.006, .002, top*.90, half*.90, dx, 1),
                (tip-.001, .005, top*.68, half*.55, dx, .96)]
        mesh.loft(rows, 10, cross, "skin", weight)
        nail = [(tip-.0135, top*.90, top+.0006, half*.44, dx, .95), (tip-.011, top*.90, top+.0012, half*.62, dx, 1),
                (tip-.006, top*.72, top*.94+.0010, half*.60, dx, 1), (tip-.003, top*.60, top*.80+.0008, half*.40, dx, .95)]
        mesh.loft(nail, 8, cross, "polish", weight)


def _shorts_ring(y, leg, side):
    """Одна половина шорт: 30 точек снаружи от середины переда до середины спины и 14 внутри."""
    s = 1 if side == ".L" else -1
    half = _cubic([.80, .835, .87, .915, .965, 1.005, 1.045],
                  [[.168, .088, .104], [.175, .091, .118], [.179, .094, .126], [.179, .096, .127],
                   [.167, .094, .114], [.1570, .0945, .113], [.1475, .0950, .104]], [y])[0]
    w, front, back = half
    a = np.linspace(0, np.pi, 30)
    depth = np.where(np.cos(a) > 0, front, back)
    hip = np.column_stack((w*np.sin(a)**.86, np.full(30, y), depth*np.sign(np.cos(a))*abs(np.cos(a))**.92))
    cleft = .010*_ramp(y, .815, .86)*(1-_ramp(y, .93, .99))      # неглубокая ложбинка по шву сзади
    hip[:, 2] += cleft*np.exp(-(hip[:, 0]/.030)**2)*(np.cos(a) < 0)
    inner = np.linspace(0, 1, 16)[1:-1]
    wall = np.column_stack((np.full(14, .0004), np.full(14, y), hip[-1, 2]+(hip[0, 2]-hip[-1, 2])*inner))
    x, r, z, q = leg(min(y, .855))[0]
    lo, hi = np.radians(-38), np.radians(218)
    b = np.concatenate([np.linspace(lo, hi, 30), np.linspace(hi, lo+2*np.pi, 16)[1:-1]])
    tube = np.column_stack((abs(x)+(r+.0065)*np.sin(b), np.full(44, y), z+(q+.0065)*np.cos(b)))
    k = 1-_ramp(y, .785, .868)
    ring = np.vstack((hip, wall))*(1-k)+tube*k
    ring[:, 0] = np.maximum(ring[:, 0], .0004)*s
    return ring


def wear(trunk, coat, print_name="hibiscus"):
    """Заменить платье и туфли телом в купальнике. Вернуть общий атлас одежды."""
    if print_name not in PRINTS:
        raise ValueError(f"Неизвестный принт {print_name}. Есть: {', '.join(PRINTS)}")
    colors = PRINTS[print_name]
    top = coat.height+36
    atlas = Image.new("RGB", (max(coat.width, SHEET[0]+8), top+SHEET[1]+4))
    atlas.paste(coat)
    for part in trunk:
        uv = part["uv"]*coat.size
        uv[:, 1] += (uv[:, 1] > coat.height)*(atlas.height-coat.height)
        part["uv"] = uv/atlas.size
    skin = coat.getpixel((16, coat.height-16))
    palette = {"skin": (16, coat.height-16)}
    for i, (key, rgb) in enumerate(dict(trim=colors["trim"], cord=colors["ground"], gold=(226, 182, 105),
                                        polish=(232, 120, 150), deep=tuple(int(v*.80) for v in skin)).items()):
        x = 40+i*28
        atlas.paste(rgb, (x, coat.height+6, x+24, coat.height+30))
        palette[key] = (x+12, coat.height+18)
    atlas.paste(fabric(colors), (4, top))
    mesh = _Mesh(atlas.size, palette)
    body, legs = _torso(trunk), {".L": _leg(trunk[28], ".L"), ".R": _leg(trunk[43], ".R")}
    turn = np.arange(N+1)/N
    front = np.sin(2*np.pi*turn-0)                       # +1 спереди, -1 сзади

    # Открытая кожа корпуса: одна гладкая сетка от пояса до ключиц.
    y = np.linspace(1.000, 1.397, 34)
    rings = body(y)
    rings[0, :, [0, 2]] *= .985
    shade = np.ones((len(y), N+1))
    middle = np.exp(-((rings[:, :, 0][:, [*range(N), 0]])/.010)**2)*np.maximum(front, 0)
    shade -= .07*middle*np.exp(-((y-1.14)/.075)**2)[:, None]
    _grid(mesh, rings, palette["skin"], shade, _spine, group="torso")
    navel = body([1.083])[0, N//4]
    a = np.arange(14)*2*np.pi/14
    oval = [[navel+[.0042*r*math.cos(b), .0062*r*math.sin(b), .0012+.0010*(r > .5)-.0016*(r > .9)] for b in a] for r in (1.5, .95, .6, .02)]
    _grid(mesh, oval, palette["skin"], np.array([1., .90, .52, .36])[:, None], _spine, group="navel", flip=True)

    # Топ: оболочка на 4 мм выше кожи, верх и низ идут по своим линиям.
    low = 1.172+.006*np.cos(4*np.pi*turn[:-1])
    high = 1.344+.034*np.maximum(front[:-1], 0)**.8+.020*np.maximum(-front[:-1], 0)
    t = np.linspace(0, 1, 26)
    heights = low+(high-low)*t[:, None]
    dense_y = np.linspace(1.16, 1.397, 60)
    dense = body(dense_y)
    dense = dense+_outward(dense)*.0045
    shell = np.empty((len(t), N, 3))
    for j in range(N):
        order = np.maximum.accumulate(dense[:, j, 1]+np.arange(60)*1e-7)
        for c in range(3):
            shell[:, j, c] = np.interp(heights[:, j], order, dense[:, j, c])
    # Ткань натянута между выпуклостями, поэтому впадина посередине мягче, чем у тела.
    for row, v in zip(shell, heights[:, N//4]):
        near = np.exp(-((v-1.285)/.055)**2)
        row[:, 2] += .010*near*np.exp(-(row[:, 0]/.034)**2)*(row[:, 2] > 0)
    u = 4+turn*.985*PX
    rows_v = top+TOP_V+(high.max()-np.concatenate([heights, heights[:, :1]], 1))*PX
    soft = np.ones((len(t), N+1))
    soft -= .10*np.exp(-(t/.10)**2)[:, None]+.05*np.exp(-((1-t)/.08)**2)[:, None]
    out = _outward(shell)
    _grid(mesh, shell, np.dstack((np.broadcast_to(u, rows_v.shape), rows_v)), soft, _spine, group="top")
    _cord(mesh, shell[-1]+out[-1]*.0004, "trim", _spine, .0042, .0024, out[-1], closed=True)
    _cord(mesh, shell[0]+out[0]*.0004, "trim", _spine, .0060, .0026, out[0], closed=True)

    # Лямки повторяют плечо по кольцам кокетки, с толщиной и кантом по краям.
    for sign in (-1, 1):
        steps = sign*.110+np.linspace(-.0155, .0155, 7)

        def station(index, back, dy, dz):
            p = trunk[index]["positions"][(63 if back else 21):][:21]
            p = p[np.argsort(p[:, 0])]
            return np.column_stack((steps, np.interp(steps, p[:, 0], p[:, 1])+dy, np.interp(steps, p[:, 0], p[:, 2])+dz))
        yoke = trunk[15]["positions"]
        outer = np.array([yoke[i*21:(i+1)*21][np.argmax(sign*yoke[i*21:(i+1)*21, 0])] for i in (0, 1)])[::-1]
        crown = np.column_stack((steps, np.interp(abs(steps), abs(outer[:, 0]), outer[:, 1])+.004,
                                 np.interp(abs(steps), abs(outer[:, 0]), outer[:, 2])))
        anchor = lambda j: shell[-3][np.argsort(np.linalg.norm(shell[-3][:, [0, 2]]-[sign*.110, j], axis=1))[0]]
        start, stop = anchor(.10), anchor(-.10)
        first = np.column_stack((steps, np.full(7, start[1]), np.full(7, start[2]-.004)))
        last = np.column_stack((steps, np.full(7, stop[1]), np.full(7, stop[2]+.004)))
        knots = np.array([first, station(12, False, .0, .0055), station(13, False, .002, .005), station(14, False, .004, .003), crown,
                          station(14, True, .004, -.003), station(13, True, .002, -.005), station(12, True, .0, -.0055), last])
        strap = _cubic(np.arange(len(knots)), knots, np.linspace(0, len(knots)-1, 33))
        n = np.cross(np.gradient(strap, axis=1), np.gradient(strap, axis=0))
        n /= np.maximum(np.linalg.norm(n, axis=2, keepdims=True), 1e-9)
        if n[0, 3, 2] < 0:
            n = -n
        run = np.linspace(0, .36, 33)
        uv = np.empty((33, 7, 2))
        uv[..., 0], uv[..., 1] = (4+(.05+.5*(sign > 0)+run)[:, None]*PX*np.ones(7)), top+TOP_V+30+np.linspace(0, .031, 7)*PX
        _grid(mesh, strap+n*.0012, uv, 1, _spine, closed=False, group=f"strap{sign}")
        for edge in (0, -1):
            _cord(mesh, strap[:, edge]+n[:, edge]*.0008, "trim", _spine, .0022, .0020, n[:, edge])

    # Шорты: две половины со швом посередине, пояс и кант штанин.
    levels = np.concatenate([np.linspace(.802, .90, 14), np.linspace(.915, 1.032, 10)])
    for side, s in ((".L", 1), (".R", -1)):
        half = np.array([_shorts_ring(v, legs[side], side) for v in levels])
        weight = _hip_weight(side)
        # Край штанины приподнят к наружному шву, внутри остаётся у промежности.
        outer = np.clip((abs(half[:, :, 0])-.05)/.11, 0, 1)
        half[:, :, 1] += .030*outer**1.5*np.exp(-((levels-levels[0])/.050)**2)[:, None]
        dist = np.r_[0, np.cumsum(np.linalg.norm(np.diff(half[12], axis=0), axis=1)), 0]
        dist[-1] = dist[-2]+np.linalg.norm(half[12, -1]-half[12, 0])
        across = 4+(.012+(.53 if s < 0 else 0)+np.minimum(dist, .555))*PX
        v = top+SHORTS_V+(levels.max()-np.concatenate([half, half[:, :1]], 1)[..., 1])*PX
        tone = np.ones((len(levels), 45))
        tone[:, 30:44] = .80
        tone -= .10*np.exp(-((levels-levels[0])/.008)**2)[:, None]
        _grid(mesh, half, np.dstack(np.broadcast_arrays(across[None], v)), tone, weight, group="shorts", flip=s < 0)
        hem = half[0]
        normal = hem-hem.mean(0)
        normal[:, 1] = 0
        _cord(mesh, hem, "trim", weight, .0045, .0026, normal, closed=True)
    waist = np.vstack((_shorts_ring(1.032, legs[".L"], ".L")[:30], _shorts_ring(1.032, legs[".R"], ".R")[1:29][::-1]))
    normal = (waist-waist.mean(0))*[1, 0, 1]
    _cord(mesh, waist-[0, .004, 0], "trim", _spine, .0100, .0030, normal, closed=True)
    # Шнурок спереди: узел, две петли, два хвоста с наконечниками.
    knot = waist[0]+[0, -.006, .004]
    bow = lambda pts: [knot+np.array(p) for p in pts]
    for s in (-1, 1):
        t = np.linspace(0, 1, 13)
        loop = bow(np.column_stack((s*.030*np.sin(np.pi*t)**.8+s*.004*t, -.020*t*(1-t)*4+.011*np.sin(2*np.pi*t), .004*np.sin(np.pi*t))))
        _cord(mesh, loop, "cord", _spine, .0017, .0017)
        tail = bow(np.column_stack((s*(.018*t+.004*np.sin(3*t)), -.064*t, .003+.002*np.sin(np.pi*t))))
        _cord(mesh, tail, "cord", _spine, .0017, .0017)
        _cord(mesh, [tail[-1]+[0, d, 0] for d in (.003, -.003, -.008)], "trim", _spine, .0025, .0025)
    _cord(mesh, bow([(-.005, 0, .003), (-.002, .001, .005), (.002, .001, .005), (.005, 0, .003)]), "cord", _spine, .0038, .0034)

    # Ноги без граней и босые стопы вместо туфель.
    for side, s in ((".L", 1), (".R", -1)):
        at = np.concatenate([np.linspace(.092, .17, 6), np.linspace(.19, .845, 36)])
        rows = legs[side](at)
        a = 2*np.pi*np.arange(29)/28
        ring = np.empty((len(at), 28, 3))
        ring[..., 0] = rows[:, :1]+rows[:, 1:2]*np.sin(a[:-1]-np.pi/2)
        ring[..., 1] = at[:, None]
        ring[..., 2] = rows[:, 2:3]+rows[:, 3:4]*np.cos(a[:-1]-np.pi/2)
        knee = np.exp(-((at-.478)/.026)**2)[:, None]*np.exp(-((ring[..., 0]-rows[:, :1])/.026)**2)*(ring[..., 2] > rows[:, 2:3])
        ring[..., 2] += .005*knee
        tone = .93+.07*np.abs(np.cos(a-np.pi/2))[None]-.05*np.exp(-((at-.452)/.012)**2)[:, None]*np.maximum(np.cos(a-np.pi/2), 0)[None]**4
        _grid(mesh, ring, palette["skin"], tone, _leg_weight(side), group="leg"+side)
        _foot(mesh, side, float(legs[side](.12)[0, 0]))

    drop = {*range(13), 20, 28, *range(29, 36), 43, *range(44, 51)}
    trunk[:] = [p for i, p in enumerate(trunk) if i not in drop]+mesh.parts
    return atlas
