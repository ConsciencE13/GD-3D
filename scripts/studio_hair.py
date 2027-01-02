"""Пляжная причёска студийной героини: длинные волнистые пряди, каждая своей сеткой.

Прозрачности нет: мягкий край дают сужающиеся пряди и тонкие волоски, поэтому картинка не зависит
от порядка отрисовки и не мигает. Прядь начинается у пробора, обходит голову по дуге и падает вниз.
Координаты в метрах позы покоя до масштаба роста. Кости волос ставит rig_levels по этим же частям.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

STYLES = ("locks", "beach")
# Корень, длина, концы и выгоревшие пряди, sRGB. Тени и блики считаются от этих четырёх цветов.
COLORS = {
    "sun": ((76, 45, 27), (156, 100, 56), (214, 162, 100), (240, 200, 138)),
    "honey": ((92, 56, 30), (170, 112, 56), (212, 158, 90), (232, 190, 126)),
    "chestnut": ((44, 25, 17), (88, 50, 31), (126, 76, 46), (150, 98, 62)),
    "copper": ((82, 32, 16), (150, 62, 28), (194, 96, 46), (222, 134, 74)),
    "black": ((16, 13, 13), (32, 26, 26), (52, 42, 40), (78, 64, 60)),
}
KEYS = ("root", "length", "tip", "streak")
TILE = (150, 556, 578, 794)         # образец прядей в портрете 1024 x 832
CENTRE = np.array([0., 1.655, .015])
SIDES = 6


def palette(value):
    """Имя набора или JSON {"root": "#4a2f1e", "length": ..., "tip": ..., "streak": ...}."""
    if value in COLORS:
        return dict(zip(KEYS, ([int(v) for v in row] for row in COLORS[value])))
    path = Path(value)
    if not path.is_file():
        raise ValueError(f"Цвет волос «{value}»: нет такого набора и файла. Наборы: {', '.join(COLORS)}")
    row = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(row, dict) or set(row) != set(KEYS):
        raise ValueError("Цвет волос: нужны ключи "+", ".join(KEYS))
    out = {}
    for key in KEYS:
        text = str(row[key]).lstrip("#")
        try:
            out[key] = [int(text[k:k+2], 16) for k in (0, 2, 4)]
        except ValueError:
            out[key] = []
        if len(text) != 6 or len(out[key]) != 3:
            raise ValueError(f"Цвет волос, {key}: нужен вид #rrggbb")
    return out


def _ramp(x, lo, hi):
    t = np.clip((np.asarray(x, float)-lo)/(hi-lo), 0, 1)
    return t*t*(3-2*t)


def _linear(rgb):
    c = np.asarray(rgb, float)/255
    return np.where(c < .04045, c/12.92, ((c+.055)/1.055)**2.4)


def _unit(v):
    return v/np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)


def _ray(azimuth, height):
    a, h = np.radians(azimuth), np.radians(height)
    return np.stack((np.sin(a)*np.cos(h), np.sin(h), np.cos(a)*np.cos(h)), -1)


class Head:
    """Радиус черепа по направлению из центра и передняя и задняя поверхность корпуса с плечами."""
    def __init__(self, skull, trunk):
        p = np.asarray(skull[0]["positions"], float)
        p = p[p[:, 1] > 1.53]-CENTRE
        self.size = np.linalg.norm(p, axis=1)
        self.rays = p/self.size[:, None]
        body = np.concatenate([q["positions"] for q in trunk if q["positions"][:, 1].max() < 1.61 and q["positions"][:, 1].max() > .9])
        self.xs, self.ys = np.linspace(0, .26, 27), np.linspace(1.02, 1.50, 49)
        self.front = np.full((49, 27), -9.)
        self.back = np.full((49, 27), 9.)
        for i, y in enumerate(self.ys):
            row = body[np.abs(body[:, 1]-y) < .014]
            for k, x in enumerate(self.xs):
                near = row[np.abs(np.abs(row[:, 0])-x) < .012]
                if len(near):
                    self.front[i, k], self.back[i, k] = near[:, 2].max(), near[:, 2].min()

    def on(self, rays, lift):
        near = np.argsort(-(rays@self.rays.T), axis=1)[:, :4]
        gap = 1-np.einsum("ij,ikj->ik", rays, self.rays[near])
        w = 1/np.maximum(gap, 1e-5)
        size = (self.size[near]*w).sum(1)/w.sum(1)
        return CENTRE+rays*(size+lift)[:, None]

    def clear(self, p, ahead, margin):
        """Отодвинуть точки от груди или спины на margin. Выше плеч ничего не меняется."""
        i = np.clip(np.round((p[:, 1]-1.02)/.01).astype(int), 0, 48)
        k = np.clip(np.round(np.abs(p[:, 0])/.01).astype(int), 0, 26)
        face = self.front[i, k] if ahead else self.back[i, k]
        solid = (np.abs(face) < 5) & (p[:, 1] < 1.495)
        need = face+margin if ahead else face-margin
        out = p.copy()
        out[:, 2] = np.where(solid, np.maximum(p[:, 2], need) if ahead else np.minimum(p[:, 2], need), p[:, 2])
        return out


def _smooth_path(points, count):
    """Центростремительная кривая через точки, равный шаг по длине."""
    p = np.asarray(points, float)
    knots = np.concatenate(([0], np.cumsum(np.maximum(np.linalg.norm(np.diff(p, axis=0), axis=1), 1e-5)**.5)))
    slope = np.gradient(p, knots, axis=0)
    at = np.linspace(0, knots[-1], count*6)
    i = np.clip(np.searchsorted(knots, at)-1, 0, len(p)-2)
    h = (knots[i+1]-knots[i])[:, None]
    t = (at-knots[i])[:, None]/h
    q = (2*t**3-3*t**2+1)*p[i]+(t**3-2*t**2+t)*h*slope[i]+(3*t**2-2*t**3)*p[i+1]+(t**3-t**2)*h*slope[i+1]
    run = np.concatenate(([0], np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))))
    even = np.linspace(0, run[-1], count)
    return np.stack([np.interp(even, run, q[:, k]) for k in range(3)], 1), even


def _blur(p, turns):
    for _ in range(turns):
        p = p.copy()
        p[1:-1] = p[1:-1]*.5+(p[:-2]+p[2:])*.25
    return p


def _guide(head, side, azimuth, depth, tip, rng, count):
    """Осевая линия: пробор, дуга по голове, падение. depth 0 внешний слой, 1 внутренний."""
    ahead = azimuth < 82
    start = np.interp(azimuth, [50, 62, 78, 100, 130, 180], [35, 41, 54, 72, 98, 126])+rng.normal(0, 2.2)
    rays = _ray(0, start) if start <= 90 else _ray(180, 180-start)
    rays = _unit(rays+np.array([side*(rng.uniform(.030, .075) if start < 62 else rng.uniform(-.03, .05)), 0, 0]))
    goal = _ray(side*azimuth, -6.)
    angle = np.arccos(np.clip(rays@goal, -1, 1))
    t = np.linspace(0, 1, 9)
    arc = (np.sin((1-t)*angle)[:, None]*rays+np.sin(t*angle)[:, None]*goal)/np.sin(angle)
    body = (1-depth)*.013+.003
    top = head.on(_unit(arc), .0015+body*_ramp(t, 0, .45)+.003*(1-depth)*np.sin(t*np.pi))
    a = np.radians(azimuth)
    ys = np.array([1.60, 1.55, 1.50, 1.45, 1.40, 1.34, 1.27, 1.20, 1.13, 1.06])
    ys = np.append(ys[ys > tip+.02], tip)
    wide = np.interp(ys, [1.06, 1.2, 1.3, 1.40, 1.48, 1.55, 1.62], [.120, .134, .137, .132, .122, .110, .096])
    deep = np.interp(ys, [1.06, 1.2, 1.3, 1.40, 1.48, 1.55, 1.62], [.118, .134, .136, .124, .116, .110, .104])
    swing = a+np.radians(np.interp(azimuth, [50, 70, 82], [16, 8, 0]))*_ramp(-ys, -1.60, -1.47) if ahead else np.full(len(ys), a)
    x = side*np.sin(swing)*(wide-.016*depth)
    z = .008+np.cos(swing)*(deep-.020*depth)
    if ahead:
        z = np.where(ys < 1.47, np.maximum(z, .02), z)
    fall = np.stack((x, ys, z), 1)
    path = np.concatenate((top, fall))
    path[9:] = head.clear(path[9:], ahead, .012+.016*(1-depth))
    line, run = _smooth_path(_blur(path, 2), count)
    return _blur(head.clear(line, ahead, .010+.012*(1-depth)), 2), run, ahead


def _frame(line):
    """Касательная, направление наружу и вбок для каждого сечения."""
    along = _unit(np.gradient(line, axis=0))
    axis = np.stack((np.zeros(len(line)), np.minimum(line[:, 1], 1.655), np.full(len(line), .008)), 1)
    out = line-axis
    out = _unit(out-(out*along).sum(1, keepdims=True)*along)
    return along, out, np.cross(along, out)


def _wave(line, run, phase, size, seed):
    along, out, across = _frame(line)
    grow = _ramp(-line[:, 1], -1.66, -1.42)
    length = np.interp(line[:, 1], [1.05, 1.60], [.105, .145])*(1+.06*np.sin(seed))
    turn = np.concatenate(([0], np.cumsum(np.diff(run)/length[1:])))*2*np.pi+phase
    sway = size*(.10*_ramp(run, .03, .12)+.90*grow)
    return line+across*(sway*np.sin(turn))[:, None]+out*(.55*sway*(1+np.cos(turn)))[:, None], turn


def _weights(y):
    """Корни на голове, дальше шея и грудь. Низ rig_levels отдаёт цепочке костей волос."""
    head, chest = _ramp(y, 1.50, 1.59), 1-_ramp(y, 1.40, 1.52)
    low = (1-_ramp(y, 1.18, 1.33))*chest
    rows = []
    for h, c, s in zip(head, chest, low):
        row = {"Head": h, "Neck": 1-h-c, "Chest": c-s, "Spine2": s}
        row = {k: float(v) for k, v in row.items() if v > 1e-4}
        total = sum(row.values())
        rows.append({k: v/total for k, v in row.items()})
    return rows


class Comb:
    def __init__(self, colors, rng):
        self.rng = rng
        self.colors = {k: _linear(v) for k, v in colors.items()}
        self.parts = []

    def tone(self, run, y, share, light):
        """Цвет по длине: тёмный корень, середина, выгоревшие концы; share доля светлой пряди."""
        c = self.colors
        a, b = _ramp(run, .03, .15)[:, None], _ramp(-y, -1.56, -1.20)[:, None]
        base = c["root"]*(1-a)+c["length"]*a
        base = base*(1-b)+c["tip"]*b
        k = share*_ramp(run, .02, .13)[:, None]
        return (base*(1-k)+c["streak"]*k)*light

    def tress(self, line, run, turn, width, thick, share, light, bright, sides=SIDES, spin=.5, root=.10, late=.60):
        """Сплющенная трубка. Последнее сечение сходится в точку, дно темнее лица."""
        along, out, across = _frame(line)
        n, s = len(line), np.linspace(0, 1, len(line))
        twist = spin*np.sin(turn*.5+self.rng.uniform(0, 6))*_ramp(s, .2, .6)
        flat = across*np.cos(twist)[:, None]+out*np.sin(twist)[:, None]
        high = out*np.cos(twist)[:, None]-across*np.sin(twist)[:, None]
        body = (root+(1-root)*_ramp(s, -.02, .20))*np.maximum(1-_ramp(s, late, 1.02), .012)**.8
        a = np.linspace(0, 2*np.pi, sides+1) if sides > 1 else np.array([np.pi, 0.])     # 1: плоская лента
        ring = (line[:, None]+flat[:, None]*(np.cos(a)*width)[None, :, None]*body[:, None, None]
                + high[:, None]*(np.sin(a)*thick)[None, :, None]*np.minimum(body*1.25, 1)[:, None, None])
        # Свет в самой пряди: гребень волны светлее ложбины, изнанка темнее лица, край темнее середины.
        normal = flat[:, None]*(np.cos(a)/width)[None, :, None]+high[:, None]*(np.sin(a)/thick)[None, :, None]
        face = (_unit(normal)*out[:, None]).sum(-1)
        key = _unit(np.array([.25, .80, .55]))
        gloss = np.maximum(1-((along@key)[:, None]*.9)**2, 0)**3
        shade = (.70+.30*_ramp(face, -.7, .5))*(.90+.24*gloss*np.maximum(face, 0))*(.90+.13*np.cos(turn)*_ramp(-line[:, 1], -1.6, -1.4))[:, None]
        color = self.tone(run, line[:, 1], share, light)[:, None]*(shade*bright)[..., None]
        x0, y0, x1, y1 = TILE
        u0 = self.rng.uniform(0, x1-x0-70)
        u = x0+u0+34*(1+np.cos(a))*(.9 if sides > 1 else .25)
        uv = np.stack((np.broadcast_to(u, (n, sides+1)), np.broadcast_to((y0+(y1-y0)*(.02+.96*s))[:, None], (n, sides+1))), -1)
        rows = np.arange((n-1)*(sides+1)).reshape(n-1, sides+1)[:, :-1].reshape(-1, 1)
        w = sides+1
        faces = np.vstack((rows+[0, 1, w], rows+[1, w+1, w]))
        corner = ring.reshape(-1, 3)[faces]
        ahead = normal.reshape(-1, 3)[faces[:, 0]] if sides > 1 else np.concatenate((out[:-1], out[:-1]))
        if (np.cross(corner[:, 1]-corner[:, 0], corner[:, 2]-corner[:, 0])*ahead).sum() < 0:
            faces = faces[:, [0, 2, 1]]         # лицевая сторона наружу, иначе сглаженная нормаль гаснет
        weights = _weights(line[:, 1])
        self.parts.append(dict(positions=ring.reshape(-1, 3), uv=np.zeros((n*w, 2)), colors=np.clip(color, 0, 1).reshape(-1, 3),
                               weights=[weights[i] for i in range(n) for _ in range(w)], faces=faces,
                               weld=f"lock{len(self.parts)}", tile=uv.reshape(-1, 2), soften=((0., 1.50, -.01), .58 if sides > 1 else .92)))

    def merge(self, start, name):
        """Тонкие волоски одной группы одной частью: меньше записей, та же сетка."""
        group, self.parts = self.parts[start:], self.parts[:start]
        if not group:
            return
        at = np.cumsum([0]+[len(p["positions"]) for p in group[:-1]])
        self.parts.append(dict(positions=np.concatenate([p["positions"] for p in group]), uv=np.concatenate([p["uv"] for p in group]), tile=np.concatenate([p["tile"] for p in group]),
                               colors=np.concatenate([p["colors"] for p in group]), weights=sum((p["weights"] for p in group), []),
                               faces=np.concatenate([p["faces"]+k for p, k in zip(group, at)]), weld="lock"+name, fine=True,
                               soften=group[0]["soften"]))


HAIRLINE = [(0, 1.709), (5, 1.714), (13, 1.718), (21, 1.716), (28, 1.707), (34, 1.694), (41, 1.679), (50, 1.662), (58, 1.645)]


def _baby(head, rng):
    """Короткие волоски линии роста: корень в коже, дальше лежат вдоль края назад и вниз."""
    for k in range(150):
        turn = rng.uniform(1, 56)
        side, reach = (-1 if k % 2 else 1), rng.uniform(.022, .060)*(.6+.4*min(turn/30, 1))
        angle = turn+np.linspace(0, 1, 9)*np.degrees(reach/.115)*rng.uniform(.75, 1.1)
        ys = np.interp(angle, *np.array(HAIRLINE).T)+rng.uniform(-.0015, .007)
        ys = ys+np.linspace(0, 1, 9)**1.5*rng.uniform(-.006, .012)
        flat = np.sqrt(.105**2-(ys-CENTRE[1])**2)
        a = np.radians(angle)
        rays = _unit(np.stack((side*np.sin(a)*flat*.86, ys-CENTRE[1], np.cos(a)*flat), 1))
        line = head.on(rays, .0006+np.linspace(0, 1, 9)**1.3*rng.uniform(.001, .007))
        line, run = _smooth_path(line, 10)
        yield line, run, rng.uniform(.00035, .0007), rng.uniform(.0, .35)


def _beach(head, colors):
    rng = np.random.default_rng(23)
    comb = Comb(colors, rng)
    fine = {}
    for side in (-1, 1):
        # Слои: тёмная подложка, основная масса, верхние светлые. Угол 0 спереди, 180 сзади.
        for depth, count, width, light, bright in ((1., 13, .0220, 1., .42), (.45, 17, .0165, 1., .80), (0., 19, .0130, 1., 1.05)):
            first = {1.: 70, .45: 54, 0.: 50}[depth]
            for k in range(count):
                azimuth = np.clip(first+(179-first)*(k+.5*rng.uniform(.3, 1.7)*(depth < 1))/count, first, 179)
                ahead = azimuth < 82
                tip = (1.25 if ahead else 1.105)+rng.uniform(-.045, .055)+.01*depth+.02*(depth == 0)*np.cos(k*2.2)
                line, run, ahead = _guide(head, side, azimuth, depth, tip, rng, 46 if depth < 1 else 24)
                phase = 2.1*np.sin(np.radians(azimuth)*2.1)+side*.7+rng.normal(0, .28)
                size = (.0200-.008*depth)*rng.uniform(.8, 1.2)
                wavy, turn = _wave(line, run, phase, size, k*1.7+depth)
                front = float(1-_ramp(azimuth, 66, 104))
                share = np.clip(rng.choice([.06, .22, .55], p=[.45, .35, .20])+.50*front*(depth < 1), 0, .92)*(depth < 1)
                comb.tress(wavy, run, turn, width*rng.uniform(.8, 1.2), .0052+.002*depth, share, light*rng.uniform(.84, 1.10), bright)
                if depth < 1:
                    along, out, across = _frame(wavy)
                    edge = depth == 0 and k < 3             # край у лица рассыпается на отдельные волоски
                    for j in range(7 if edge else 3 if depth == 0 else 1):
                        s = np.linspace(0, 1, len(line))
                        off = side*rng.uniform(-2.1, .3)*width if edge else rng.uniform(-1, 1)*width*1.15
                        rise = rng.uniform(.001, .005) if edge else rng.uniform(.002, .009)
                        spread = _ramp(s, .04, .42) if edge else _ramp(s, .12, .7)
                        more = across*(off*spread+.006*rng.uniform(-1, 1)*np.sin(turn*.63+j*2)*spread)[:, None]+out*(rise*spread)[:, None]
                        longer = line.copy()
                        longer[:, 1] -= rng.uniform(-.045, .018)*s**3
                        fine.setdefault((side, ahead), []).append(
                            (longer+(wavy-line)*rng.uniform(.8, 1.15)+more, run, turn, rng.uniform(.0009, .0019), share*.6+.25, rng.uniform(.9, 1.2)))
    for line, run, width, share in _baby(head, rng):
        side = 1 if line[0, 0] > 0 else -1
        fine.setdefault((side, True), []).append((line, run, run*30, width, share, rng.uniform(.8, 1.05)))
    for side in (-1, 1):                                    # пушок над силуэтом
        for k in range(26):
            azimuth = rng.uniform(60, 178)
            line, run, ahead = _guide(head, side, azimuth, 0., 1.30+rng.uniform(-.1, .08), rng, 34)
            wavy, turn = _wave(line, run, rng.uniform(0, 6), .016, k)
            out = _frame(wavy)[1]
            s = np.linspace(0, 1, len(line))
            wavy = wavy+out*(rng.uniform(.004, .012)*np.sin(np.pi*np.clip(s*rng.uniform(1.1, 2.2), 0, 1))+.004*s)[:, None]
            fine.setdefault((side, ahead), []).append((wavy, run, turn, rng.uniform(.0007, .0012), rng.uniform(.3, .8), 1.15))
    for (side, ahead), rows in fine.items():
        start = len(comb.parts)
        for line, run, turn, width, share, bright in rows:
            comb.tress(line, run, turn, width, width*.7, min(share, .9), 1., bright, sides=1, spin=.3, root=.5, late=.35)
        comb.merge(start, f"fine{side}{int(ahead)}")
    return comb.parts


def style(trunk, skull, name, colors):
    """Заменить пряди листа выбранной причёской. Остальные части и их порядок прежние."""
    if name == "locks":
        return
    old = [i for i, part in enumerate(trunk) if np.max(part["positions"][:, 1]) > 1.61]
    parts = _beach(Head(skull, trunk), colors)
    for i in reversed(old):
        del trunk[i]
    for ear in skull[3:5]:              # уши лежат под волосами, их тёмный край не должен торчать из-за щеки
        ear["positions"][:, 0] -= np.sign(ear["positions"][:, 0])*.007
    trunk[old[0]:old[0]] = parts


def texture(pixels):
    """Рисунок волосков в свободной плитке портрета: почти белый, цвет прядей лежит в вершинах."""
    x0, y0, x1, y1 = TILE
    rng = np.random.default_rng(5)
    h, w = y1-y0+12, x1-x0+12
    grain = np.zeros((h, w))
    for step, power in ((2, .08), (5, .13), (13, .13), (31, .06)):
        knots = rng.uniform(-1, 1, (4, w//step+3))
        rows = np.stack([np.interp(np.arange(w)/step, np.arange(w//step+3), row) for row in knots])
        at = np.linspace(0, 3, h)
        i = np.minimum(at.astype(int), 2)
        f = _ramp(at-i, 0, 1)[:, None]
        grain += power*(rows[i]*(1-f)+rows[i+1]*f)
    pixels[y0-6:y1+6, x0-6:x1+6] = (255*np.clip(.76+grain, 0, 1))[..., None]*np.array([1., .985, .955])
    return pixels


def place(trunk, coat):
    """UV новых прядей после сборки общего атласа: одежда, четыре пустых строки, портрет."""
    for part in trunk:
        tile = part.pop("tile", None)
        if tile is not None:
            part["uv"] = (tile+[0, coat.height+4])/coat.size
