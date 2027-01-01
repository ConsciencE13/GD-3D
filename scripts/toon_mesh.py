"""Гладкие сетки семейства toon: поля расстояний, голова, рот из шести форм, веки, волосы.

Все функции чистые и повторяемые. Координаты головы: метры, начало в кости Head, лицо смотрит в +Z.
"""
from __future__ import annotations

import numpy as np

SHAPES = ("closed", "open", "wide", "round", "teeth", "smile")
RING = 48


def ellipsoid(p, c, r):
    q = p-np.asarray(c, float)
    a = np.linalg.norm(q/r, axis=-1)
    b = np.linalg.norm(q/np.square(r), axis=-1)
    return np.where(b > 1e-9, a*(a-1)/np.maximum(b, 1e-9), -min(r))


def capsule(p, a, b, ra, rb=None):
    a, b = np.asarray(a, float), np.asarray(b, float)
    d = b-a
    h = np.clip((p-a)@d/max(d@d, 1e-12), 0, 1)
    return np.linalg.norm(p-a-h[..., None]*d, axis=-1)-(ra+((ra if rb is None else rb)-ra)*h)


def torus(p, c, axis, big, small, squash=1.):
    q = p-np.asarray(c, float)
    n = np.asarray(axis, float)/np.linalg.norm(axis)
    h = q@n
    flat = np.linalg.norm(q-h[..., None]*n, axis=-1)
    return np.hypot(flat-big, h/squash)-small


def union(k, *fields):
    out = fields[0]
    for f in fields[1:]:
        h = np.maximum(k-np.abs(out-f), 0)/k
        out = np.minimum(out, f)-h*h*h*k/6
    return out


def carve(k, a, b):
    return -union(k, -a, b)


def gradient(field, p, e=5e-4):
    g = np.stack([field(p+d)-field(p-d) for d in np.eye(3)*e], axis=-1)
    return g/np.maximum(np.linalg.norm(g, axis=-1, keepdims=True), 1e-9)


def surface(field, low, high, step):
    """Surface nets: один узел на ячейку со сменой знака, затем два шага к точной поверхности."""
    axes = [np.arange(a, b+step, step) for a, b in zip(low, high)]
    grid = np.stack(np.meshgrid(*axes, indexing="ij"), axis=-1)
    v = np.stack([field(slab) for slab in grid])
    inside = v < 0
    if inside[[0, -1]].any() or inside[:, [0, -1]].any() or inside[:, :, [0, -1]].any():
        raise ValueError("Форма выходит за сетку построения")
    if not inside.any():
        raise ValueError("Пустая форма")
    shape = np.array(v.shape)-1
    total, count = np.zeros((*shape, 3)), np.zeros(shape)
    for axis in range(3):
        u, w = [i for i in range(3) if i != axis]
        a, b = np.take(v, range(shape[axis]), axis), np.take(v, range(1, shape[axis]+1), axis)
        cross = (a < 0) != (b < 0)
        t = np.where(cross, a/np.where(cross, a-b, 1), 0)
        for du in (0, 1):
            for dw in (0, 1):
                cut = [slice(None)]*3
                cut[u], cut[w] = slice(du, du+shape[u]), slice(dw, dw+shape[w])
                c, s = cross[tuple(cut)], t[tuple(cut)]
                total[..., axis] += c*s
                total[..., u] += c*du
                total[..., w] += c*dw
                count += c
    live = count > 0
    index = np.full(shape, -1)
    index[live] = np.arange(live.sum())
    p = (np.argwhere(live)+total[live]/count[live][:, None])*step+[a[0] for a in axes]
    faces = []
    for axis in range(3):
        u, w = (axis+1) % 3, (axis+2) % 3
        a = np.take(inside, range(shape[axis]), axis)
        b = np.take(inside, range(1, shape[axis]+1), axis)
        for sign in (True, False):
            at = np.argwhere((a == sign) & (b != sign))
            du, dw = np.eye(3, dtype=int)[u], np.eye(3, dtype=int)[w]
            ring = [index[tuple((at-o).T)] for o in (du+dw, dw, 0*du, du)]
            quad = np.stack(ring if sign else ring[::-1], axis=1)
            faces += [quad[:, [0, 1, 2]], quad[:, [0, 2, 3]]]
    for _ in range(2):
        p = p-np.clip(field(p), -step, step)[:, None]*gradient(field, p)
    return p, gradient(field, p), np.concatenate(faces)


def occlusion(field, p, n):
    """Затенение щелей из того же поля: 1 открыто, 0 закрыто."""
    a = sum(w*np.clip(field(p+n*d)/d, 0, 1) for d, w in ((.012, .35), (.03, .35), (.07, .3)))
    return np.clip(a, 0, 1)


def normals(p, faces):
    n = np.zeros_like(p)
    cross = np.cross(p[faces[:, 1]]-p[faces[:, 0]], p[faces[:, 2]]-p[faces[:, 0]])
    for i in range(3):
        np.add.at(n, faces[:, i], cross)
    return n/np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)


def strip(rows, sides, closed=True):
    """Индексы полосы rows x sides."""
    i, j = np.meshgrid(np.arange(rows-1), np.arange(sides if closed else sides-1), indexing="ij")
    i, j = i.ravel(), j.ravel()
    k = (j+1) % sides
    a, b, c, d = i*sides+j, i*sides+k, (i+1)*sides+k, (i+1)*sides+j
    return np.concatenate([np.stack([a, b, c], 1), np.stack([a, c, d], 1)])


def smooth(a, b, x):
    t = np.clip((x-a)/(b-a), 0, 1)
    return t*t*(3-2*t)


def lumps(seed, amount, scale):
    """Низкочастотная неровность руки лепщика: сумма синусов с фиксированным зерном."""
    rng = np.random.default_rng(seed)
    waves, phase = rng.normal(size=(7, 3))*scale, rng.uniform(0, 6.283, 7)
    return lambda p: amount*np.sin(p@waves.T+phase).mean(axis=-1)*2.


class Head:
    """Поле головы и всё, что к ней примеряется."""

    def __init__(self, face, clay, seed):
        self.f = f = face
        self.w, self.h, self.d = f["size"]
        self.c = np.array([0, self.h*.92, .012])
        self.noise = lumps(seed, .0022 if clay else 0., 34.)
        self.mouth = self.c+[0, -f["mouth_y"]*self.h, 0]
        self.eyes = []
        self.sockets = []
        x, y, rx, ry = f["eye"]
        for side in (-1, 1):
            e = self.c+[side*x*self.w, y*self.h, 0]
            r = np.array([rx*self.w, ry*self.h, .5*(rx*self.w+ry*self.h)])
            e[2] = self.depth(e[None, :2])[0]-r[2]*f["eye_sink"]
            self.eyes.append((e, r))
        self.sockets = self.eyes

    def field(self, p):
        f, w, h, d, c = self.f, self.w, self.h, self.d, self.c
        skull = ellipsoid(p, c+[0, .10*h, -.01], (w*.97, h*.92, d))
        jaw = ellipsoid(p, c+[0, -.45*h, .02], (w*f["jaw"], h*.56, d*.86))
        out = union(.14, skull, jaw)
        q = np.stack([np.abs(p[..., 0]), p[..., 1], p[..., 2]], axis=-1)
        out = union(.07, out, ellipsoid(q, c+[.56*w, -.36*h, .58*d], np.array([.34, .28, .34])*w*f["cheek"]))
        # Ухо: толстая чаша с вмятиной.
        r = f["ear"]*w
        ear = c+[w*.97+r*.42, -.04*h, -.02]
        cup = ellipsoid(q, ear, (r*.80, r, r*.46))
        cup = carve(.014, cup, ellipsoid(q, ear+[r*.16, r*.04, r*.42], (r*.46, r*.62, r*.36)))
        out = union(.022, out, cup)
        nw, nh, nd = np.array(f["nose"])*w
        tip = np.array([0, c[1]-f["nose_y"]*h, c[2]+d*.93+nd*.35])
        out = union(f["nose_blend"], out, ellipsoid(p, tip, (nw, nh, nd)))
        for e, s in self.sockets:
            out = union(.020, out, ellipsoid(p, e-[0, 0, s[2]*.14], s*1.02))
            out = carve(.012, out, ellipsoid(p, e, s*1.035))
        neck = capsule(p, [0, -.05, -.004], c-[0, .4*h, .02], .062)
        return union(.05, out, neck)+self.noise(p)

    def depth(self, xy):
        """Передняя Z поверхности на прямой, параллельной Z."""
        p = np.column_stack([xy, np.full(len(xy), .5)])
        for _ in range(90):
            p[:, 2] -= np.clip(self.field(p)*.8, -.02, .05)
        return p[:, 2]

    def drop(self, p):
        """Доли челюсти и щеки: те же числа уходят в UV2 и работают в toon.gdshader."""
        my = self.mouth[1]
        front = smooth(-.05, .10, p[:, 2])
        jaw = (1-smooth(my-.055, my+.004, p[:, 1]))*front*smooth(-.10, -.02, p[:, 1])
        x = np.abs(p[:, 0])
        cheek = np.exp(-((x-.50*self.w)/.05)**2-((p[:, 1]-my-.035)/.045)**2)*front
        return np.column_stack([jaw, cheek])

    def moved(self, p, jaw, smile):
        k = self.drop(p)
        side = np.sign(p[:, 0])
        return (p+np.outer(k[:, 0]*jaw, [0, -1, -.25])
                + (k[:, 1]*smile)[:, None]*np.column_stack([side*.35, np.ones(len(p)), np.full(len(p), .55)]))

    def project(self, xy, jaw, smile):
        """Точка деформированной кожи под заданными X, Y."""
        q = np.array(xy, float)
        for _ in range(6):
            p = np.column_stack([q, self.depth(q)])
            out = self.moved(p, jaw, smile)
            q += (xy-out[:, :2])*.9
        return np.column_stack([xy, out[:, 2]])


def mouth_book(face, width):
    """Полуширина, подъём верхней губы, спуск нижней, углы, степень, челюсть, щека."""
    w = face["mouth_w"]*width
    h = w*face["mouth_open"]
    return {"closed": (w*.86, .0006, .0006, face["mood"]*.012, 1., 0., 0.),
            "open": (w*.78, h*.26, h*.42, .002, .9, .012, 0.),
            "wide": (w*.98, h*.46, h*1.02, .004, .82, .034, .004),
            "round": (w*.44, h*.40, h*.50, 0., 1., .014, -.003),
            "teeth": (w*1.02, h*.26, h*.28, .004, .6, .005, .004),
            "smile": (w*1.16, h*.06, h*.60, .020, .75, .012, .012)}


def curve(row):
    w, up, down, corner, power, _, _ = row
    a = np.arange(RING)*2*np.pi/RING
    s, c = np.sin(a), np.cos(a)
    high = np.where(s >= 0, up, down)*np.sign(s)*np.abs(s)**power
    return np.column_stack([w*c, high+corner*c*c])


def lips(head, clay):
    """Валик губ, полость, зубы и язык: одна топология, шесть положений."""
    f, my = head.f, head.mouth[1]
    book = mouth_book(f, head.w)
    a = np.arange(RING)*2*np.pi/RING
    out_xy = np.column_stack([.45*np.cos(a), np.sin(a)])
    out_xy /= np.linalg.norm(out_xy, axis=1, keepdims=True)
    thick = f["lip"]*head.w*(.42+.58*np.abs(np.sin(a))**.8)
    sides, rim = 14, []
    b = np.arange(sides)*2*np.pi/sides
    bag_rows = 7
    face_z = head.depth(head.mouth[None, :2])[0]
    shapes, curves, info = {}, [], {}
    for name in SHAPES:
        row = book[name]
        edge = curve(row)+[0, my]
        curves.append(edge)
        centre = edge+out_xy*(thick*.86)[:, None]
        skin = head.project(centre, row[5], row[6])
        ring = np.empty((RING, sides, 3))
        ring[:, :, :2] = centre[:, None]+out_xy[:, None]*(np.cos(b)[None, :, None]*thick[:, None, None])
        ring[:, :, 2] = skin[:, 2, None]+np.sin(b)[None]*thick[:, None]*(1.0 if clay else .72)+thick[:, None]*.05
        bag = []
        mid = edge.mean(axis=0)
        for i in range(bag_rows):
            t = i/(bag_rows-1)
            flat = edge+out_xy*(thick*.5)[:, None] if i == 0 else mid+(edge-mid)*(1.12-.55*t*t)+out_xy*.004
            bag.append(np.column_stack([flat, skin[:, 2]-.004-t*.075]))
        shapes[name] = (ring.reshape(-1, 3), np.concatenate(bag))
        high, low = edge[RING//4, 1], edge[3*RING//4, 1]
        gap = high-low
        # Зубы стоят за губой своей формы: подбородок уходит назад вместе с челюстью.
        near = head.project(np.array([[0, high], [0, low]]), row[5], row[6])[:, 2]-.017
        show = {"closed": 0., "open": .30, "wide": .26, "round": .12, "teeth": .52, "smile": .62}[name]
        base = {"closed": 0., "open": .0, "wide": .16, "round": 0., "teeth": .52, "smile": .0}[name]
        info[name] = dict(jaw=row[5], smile=row[6], upper_z=float(near[0]), lower_z=float(near[1])-{"open": .022, "smile": .030, "round": .022}.get(name, 0.), upper=float(high-gap*show), lower=float(low+gap*base),
                          back={"closed": .035, "round": .012}.get(name, 0.),
                          tongue=float(low+gap*{"wide": .20, "open": .12, "smile": .10}.get(name, -.1)))
    lip_faces = strip(RING, sides)
    lip_faces = np.concatenate([lip_faces, _wrap(RING, sides)])[:, ::-1]
    bag_faces = strip(bag_rows, RING)
    return dict(shapes=shapes, curves=np.array(curves), info=info, lip_faces=lip_faces,
                bag_faces=bag_faces, z=float(face_z), width=f["mouth_w"]*head.w,
                lip_sides=sides, bag_rows=bag_rows)


def _wrap(rows, sides):
    j = np.arange(sides)
    k = (j+1) % sides
    a, b = (rows-1)*sides+j, (rows-1)*sides+k
    return np.concatenate([np.stack([a, b, k], 1), np.stack([a, k, j], 1)])


def teeth(head, clay, seed, upper=True):
    """Ряд зубов. Начало координат на режущем крае, Y вверх для верхнего ряда."""
    w = head.f["mouth_w"]*head.w
    rng = np.random.default_rng(seed+upper)
    n, tall = (6 if upper else 7) if clay else 8, .022
    bend = .55/head.w
    def field(p):
        q = p.copy()
        q[..., 2] += bend*q[..., 0]**2
        rows = []
        pitch = 2.1*w/n
        for i in range(n):
            x = (i-(n-1)/2)*pitch
            j = rng2[i] if clay else np.zeros(3)
            size = np.array([pitch*(.50 if clay else .56), tall*.52, .0075])
            c = np.array([x+j[0]*.0012, (1 if upper else -1)*(tall*.5+abs(j[1])*.0022), j[2]*.0012])
            d = np.abs(q-c)-size+.0055
            rows.append(np.linalg.norm(np.maximum(d, 0), axis=-1)+np.minimum(d.max(axis=-1), 0)-.0055)
        return union(.002 if clay else .006, *rows)
    rng2 = rng.normal(size=(n, 3))
    x = 1.25*w
    return surface(field, (-x, -.045, -.05), (x, .045, .02), .0022)


def shell(rows=18, sides=34, sweep=2.9, inner=1.0, outer=1.075):
    """Веко: оболочка единичного шара от переднего края назад. Край скруглён, угол 0 смотрит в +Z."""
    roll = [(inner, .03), (inner+.012, .0), ((inner+outer)/2, -.022), (outer-.012, .0)]
    ring = roll+[(outer, a) for a in np.linspace(.035, sweep, rows)]
    b = np.linspace(-np.pi/2, np.pi/2, sides)
    p = np.array([[(r*np.sin(x), r*np.cos(x)*np.sin(a), r*np.cos(x)*np.cos(a)) for x in b] for r, a in ring])
    edge = np.repeat(np.clip(1-np.arange(len(ring))/5., 0, 1), sides)
    p = p.reshape(-1, 3)
    faces = strip(len(ring), sides, False)
    n = normals(p, faces)
    flip = (n*p).sum() < 0
    return p, -n if flip else n, faces[:, ::-1] if flip else faces, edge


def ball(rows=28, sides=44):
    a, b = np.linspace(0, np.pi, rows), np.arange(sides)*2*np.pi/sides
    p = np.stack([np.outer(np.sin(a), np.cos(b)), np.outer(np.sin(a), np.sin(b)),
                  np.outer(np.cos(a), np.ones(sides))], axis=-1).reshape(-1, 3)
    return p, p.copy(), strip(rows, sides)[:, ::-1]


def tube(path, radius, sides=12, grooves=0, twist=0., flat=1.):
    """Жгут вдоль ломаной с перенесённым репером. Возвращает и долю длины для отставания."""
    path, radius = np.asarray(path, float), np.asarray(radius, float)
    tangent = np.gradient(path, axis=0)
    tangent /= np.linalg.norm(tangent, axis=1, keepdims=True)
    side = np.cross(tangent[0], [.31, .17, .93])
    side /= np.linalg.norm(side)
    a = np.arange(sides)*2*np.pi/sides
    rows = []
    for i, (c, t) in enumerate(zip(path, tangent)):
        side = side-t*(side@t)
        side /= np.linalg.norm(side)
        up = np.cross(t, side)
        r = radius[i]*(1+.14*np.cos(grooves*a+twist*i/len(path)) if grooves else np.ones(sides))
        rows.append(c+np.outer(r*np.cos(a), side)+np.outer(r*np.sin(a)*flat, up))
    p = np.concatenate([*rows, path[:1], path[-1:]])
    n, last = len(path), len(path)*sides
    j = np.arange(sides)
    k = (j+1) % sides
    faces = np.concatenate([strip(n, sides), np.stack([np.full(sides, last), k, j], 1),
                            np.stack([np.full(sides, last+1), last-sides+j, last-sides+k], 1)])
    share = np.concatenate([np.repeat(np.linspace(0, 1, n), sides), [0, 1]])
    return p, normals(p, faces), faces, share


def scalp(head, count, seed, hairline):
    """Корни волос: спираль по черепу без лица, ушей и затылка ниже линии шеи."""
    i = np.arange(count*3)
    y = 1-(i+.5)*1.55/(count*3)
    a = i*2.399963+seed
    r = np.sqrt(np.maximum(0, 1-y*y))
    d = np.column_stack([r*np.cos(a), y, r*np.sin(a)])
    front = smooth(.05, .75, d[:, 2])
    keep = d[:, 1] > np.where(d[:, 2] > 0, hairline*front+(1-front)*.12, .12+.62*d[:, 2])
    d = d[keep]
    d = d[np.linspace(0, len(d)-1, min(count, len(d))).astype(int)]
    return d, head.c+[0, .10*head.h, -.01]+d*[head.w*.97, head.h*.92, head.d]


def hair_balls(head, spec, seed, step):
    rng = np.random.default_rng(seed)
    d, root = scalp(head, spec["count"], seed, spec["hairline"])
    r = spec["radius"]*rng.uniform(.82, 1.18, len(d))*(1+.45*np.clip(d[:, 1], 0, 1))
    c = root+d*r[:, None]*.45
    for x, y, z, size in spec.get("buns", []):
        at = head.c+np.array([x*head.w, y*head.h, z*head.d])
        for v in np.array([(0, 0, 0), (1, .2, .3), (-1, .1, .4), (.1, 1, .2), (.1, -.9, .5), (.2, .2, 1), (0, .3, -1)]):
            c = np.vstack([c, at+v*size*.62])
            r = np.append(r, size*(.74 if v.any() else .95))
    def field(p):
        # Ближайшие шары решают форму: сглаживание экспонентой одинаково для любого порядка.
        out = np.zeros(p.shape[:-1])
        for centre, radius in zip(c, r):
            out += np.exp(-np.clip((np.linalg.norm(p-centre, axis=-1)-radius)*spec["crease"], -40, 40))
        return -np.log(np.maximum(out, 1e-30))/spec["crease"]
    low, high = (c-r[:, None]).min(0)-.03, (c+r[:, None]).max(0)+.03
    p, n, faces = surface(field, low, high, step)
    away = np.linalg.norm((p-head.c-[0, .10*head.h, -.01])/[head.w, head.h, head.d], axis=1)
    share = smooth(1.02, max(1.25, float(away.max())), away)
    return p, n, faces, share, occlusion(field, p, n)


def hair_locks(head, spec, seed):
    rng = np.random.default_rng(seed)
    d, root = scalp(head, spec["count"], seed, spec["hairline"])
    parts, base = [], 0
    for v, p0 in zip(d, root):
        size = spec["length"]*rng.uniform(.75, 1.2)*(.55+.45*smooth(-.4, .7, v[1]))
        sweep = np.array(spec["sweep"], float)*[np.sign(v[0]) if abs(v[0]) > .12 else rng.choice([-1, 1]), 1, 1]
        go = v*spec["lift"]+sweep+rng.normal(size=3)*spec["mess"]
        go /= np.linalg.norm(go)
        t = np.linspace(0, 1, 13)[:, None]
        bend = np.cross(go, rng.normal(size=3))
        path = p0-v*.018+go*size*t+np.array([0, -spec["fall"], 0])*size*t**2.4+bend*size*spec["curl"]*np.sin(t*np.pi*1.25)
        # Прядь не прошивает череп: точка внутри выталкивается наружу.
        for _ in range(3):
            q = head.field(path)-.010
            path = path-np.minimum(q, 0)[:, None]*gradient(head.field, path)
        width = spec["radius"]*rng.uniform(.8, 1.2)
        radius = width*np.sqrt(np.clip(1-(t[:, 0]*.985)**2.6, .0, 1))*(.82+.3*np.sin(t[:, 0]*np.pi))
        p, n, faces, share = tube(path, np.maximum(radius, .0012), 11, 3, rng.uniform(2, 5), .8)
        shade = rng.uniform(.84, 1.12)
        parts.append((p, n, faces+base, share, np.full(len(p), shade)))
        base += len(p)
    return [np.concatenate(k) for k in zip(*parts)]


def clay_detail(size=1024, seed=5):
    """Бесшовная карта глины: RG = наклон, B = высота. Мелкое зерно, следы пальцев, дуги папиллярных линий."""
    rng = np.random.default_rng(seed)
    f = np.fft.fftfreq(size)*size
    k = np.hypot(f[:, None], f[None])
    def noise(centre, spread):
        n = np.fft.ifft2(np.fft.fft2(rng.normal(size=(size, size)))*np.exp(-((k-centre)/spread)**2)).real
        return n/n.std()
    high = noise(7, 5)*1.5+noise(28, 14)*.55+noise(110, 50)*.16
    u = np.arange(size)/size
    gx, gy = np.meshgrid(u, u)
    warp = noise(6, 3)*.004
    for _ in range(26):
        x, y, a = rng.uniform(), rng.uniform(), rng.uniform(0, np.pi)
        dx, dy = (gx-x+.5) % 1-.5, (gy-y+.5) % 1-.5
        p, q = dx*np.cos(a)+dy*np.sin(a), -dx*np.sin(a)+dy*np.cos(a)
        r = np.hypot(p/.055, q/.078)
        window = np.clip(1-r**2, 0, 1)**.8
        lines = np.sin((np.hypot(p*1.25, q-.022)+warp)*2*np.pi/.0098)
        high += window*(lines*.50-2.0)
    high -= high.mean()
    dy, dx = (np.roll(high, -1, 0)-np.roll(high, 1, 0))/2, (np.roll(high, -1, 1)-np.roll(high, 1, 1))/2
    rgb = np.stack([.5+dx*.55, .5+dy*.55, .5+high*.11], axis=-1)
    return np.rint(np.clip(rgb, 0, 1)*255).astype("uint8")
