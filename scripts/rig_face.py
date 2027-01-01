"""Лицевая группа уровня full: уплотнить сетку лица, прорезать рот и раздать веса.

Глаза и губы остаются рисунком портрета: веко, радужка и губы сдвигают саму развёртку, поэтому
в покое лицо совпадает с исходным. Новая геометрия только внутри рта: полость, зубы, язык.
Координаты вычислений: метры основы 176.9 см, углы и строки развёртки в пикселях портрета 1024 x 512.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

EYES = Path(__file__).resolve().parents[1]/"assets/rig/eyes.json"
LID = np.radians(40)      # поворот LidUp, при котором глаз закрыт
CLOSE_LOW = np.radians(12)
LOW = .20                 # доля щели, которую проходит нижнее веко
PALE = (.996, .992)       # белая клетка атласа портрета


def _smooth(x, lo, hi):
    t = np.clip((x-lo)/(hi-lo), 0., 1.)
    return t*t*(3.-2.*t)


def _cubic(knots, values, at):
    """Монотонный эрмитов сплайн по первой оси без выбросов. Узлы сохраняются точно."""
    step = np.diff(knots)
    slope = np.diff(values, axis=0)/step[:, None]
    a, b = slope[:-1], slope[1:]
    wa, wb = 2*step[1:]+step[:-1], step[1:]+2*step[:-1]
    safe = a*b > 0
    mid = np.zeros_like(a)
    mixed = (wa[:, None]/np.where(safe, a, 1)+wb[:, None]/np.where(safe, b, 1))
    mid[safe] = np.broadcast_to((wa+wb)[:, None], a.shape)[safe]/mixed[safe]
    m = np.vstack((slope[:1], mid, slope[-1:]))
    i = np.clip(np.searchsorted(knots, at, side="right")-1, 0, len(knots)-2)
    h = step[i][:, None]
    t = ((at-knots[i])/step[i])[:, None]
    p, q = values[i], values[i+1]
    return p+(q-p)*t*t*(3-2*t)+h*t*(1-t)*((1-t)*m[i]-t*m[i+1])


class Marks:
    """Опорные точки рисунка: глаза из assets/rig/eyes.json либо по зрачкам, шов губ по портрету."""
    def __init__(self, image, coat, uv, grid):
        self.grey = np.asarray(image.convert("L"), float)
        self.width = image.width
        size = [max(coat.width, image.width), coat.height+image.height+4]
        book = json.loads(EYES.read_text(encoding="utf8"))
        found = [k for k, v in book.items() if isinstance(v, dict) and v.get("atlas") == size]
        self.source = "контуры "+found[0] if found else "оценка по зрачкам, проверь моргание"
        item = book[found[0] if found else "default"]
        self.gap, scale = item["gap"], 1.
        if found:
            self.centre = np.array([item["centre"][0], item["centre"][1]-coat.height-4], float)
        else:
            self._pupils(uv, grid)
            scale = self.gap/item["gap"]
        self.lids = np.array(item["lids"], float)*scale
        self.brow, self.crease, self.lash = (item[k]*scale for k in ("brow", "crease", "lash"))
        self.half = (self.lids[-1, 0]-self.lids[0, 0])/2
        self.shift = (self.lids[-1, 0]+self.lids[0, 0])/2
        self.open = np.ptp(self.lids[:, 1:], axis=1).max()

    def _pupils(self, uv, grid):
        x0 = uv[:, grid.shape[1]//2, 0].mean()*self.width
        row = uv[-23, 0, 1]*self.grey.shape[0]          # строка глаз SECTIONS, 23-я от подбородка
        v, u = np.mgrid[-11:12, -25:26]
        disc = np.hypot(u, v) <= 11
        white = (np.abs(np.abs(u)-20) <= 3) & (np.abs(v-1) <= 4)
        found = []
        for side in (-1, 1):
            cols = np.arange(round(x0+side*78)-24, round(x0+side*78)+25)
            rows = np.arange(round(row)-14, round(row)+15)
            if rows[0] < 4 or rows[-1] > 505:
                raise ValueError("глаза вне портрета")
            # Радужка: тёмный круг, по бокам которого светлый белок. У брови и ресниц такого контраста нет.
            best = None
            for j in rows[4:-4]:
                for i in cols[4:-4]:
                    tile = self.grey[j-11:j+12, i-25:i+26]
                    dark, side_light = tile[disc].mean(), tile[white].mean()
                    score = dark-side_light+.25*abs(i-(x0+side*78))+.5*abs(j-row)
                    if best is None or score < best[0]:
                        best = score, i, j, side_light-dark
            if best[3] < 22:
                raise ValueError("не найдены зрачки")
            found.append((best[1]-x0, best[2]))
        (left, a), (right, b) = found
        if abs(a-b) > 9 or abs(right+left) > 12:
            raise ValueError("зрачки несимметричны")
        self.centre = np.array([x0+(left+right)/2, (a+b)/2])
        self.gap = (right-left)/2

    def seam(self, half):
        """Самый тёмный непрерывный путь между губами: смещение строки для колонок -half..half."""
        x0 = round(self.centre[0])
        y0 = self.mouth
        rows = np.arange(round(y0)-15, round(y0)+16)
        cols = np.arange(x0-half, x0+half+1)
        cost = self.grey[np.ix_(rows, cols)].T
        total = cost[half]+.15*np.abs(rows-y0)**1.5
        start = int(total.argmin())
        path = np.zeros(len(cols))
        for side in (1, -1):
            at = start
            path[half] = rows[at]
            for k in range(1, half+1):
                near = np.arange(max(0, at-1), min(len(rows), at+2))
                line = cost[half+side*k]
                ahead = cost[min(max(half+side*(k+3), 0), 2*half)]
                at = int(near[(line[near]+.6*ahead[near]+1.2*np.abs(near-at)).argmin()])
                path[half+side*k] = rows[at]
        x = np.linspace(-1, 1, len(cols))
        fit = np.polyfit(x, path, 6)
        # Симметричная кривая: рисунок губ повёрнут мало, а риг двигает обе стороны одинаково.
        curve = lambda s: (np.polyval(fit, s)+np.polyval(fit, -s))/2
        error = float(np.abs(path-np.polyval(fit, x)).mean())
        if error > 2.5:
            raise ValueError("не найден шов губ")
        return curve, error


class Grid:
    """Сетка wrap() из pair_head: строки по высоте, колонки по углу."""
    def __init__(self, part):
        rows, cols = part["grid"]
        self.p = part["positions"].reshape(rows, cols, 3)
        self.uv = part["uv"].reshape(rows, cols, 2)
        self.shape = rows, cols
        self.y = self.p[:, 0, 1]

    def sample(self, px, size):
        """Положение и UV для массива пиксельных координат [строки, колонки, 2]."""
        u, v = px[..., 0]/size[0], px[..., 1]/size[1]
        ku, kv = self.uv[0, :, 0], self.uv[:, 0, 1]
        rows, cols = self.shape
        # Сначала вдоль строк портрета по общим колонкам, затем по углу для каждой вершины.
        flat_u = u[0]
        across = _cubic(ku, self.p.transpose(1, 0, 2).reshape(cols, -1), flat_u)
        across = across.reshape(len(flat_u), rows, 3)
        out = np.empty((*u.shape, 3))
        for c in range(len(flat_u)):
            out[:, c] = _cubic(kv, across[c], v[:, c])
        return out


def _lines(old, extra, gap):
    """Объединить исходные и новые линии сетки, убрав почти совпадающие."""
    keep = list(extra)
    for value in old:
        if min(abs(value-e) for e in extra) > gap:
            keep.append(value)
    return np.array(sorted(keep))


def build(part, caps, image, coat, mouth_mm):
    """Вернуть (новая часть лица, кости {имя: мировая точка}, отчёт). caps: донышки той же головы."""
    if "grid" not in part:
        raise ValueError("у головы нет регулярной сетки лица")
    grid = Grid(part)
    size = np.array(image.size, float)
    kv = grid.uv[:, 0, 1]*size[1]
    top, bottom = grid.y[0], grid.y[-1]
    if len(grid.y) < 23:
        raise ValueError("у головы нестандартная сетка лица")
    marks = Marks(image, coat, grid.uv, grid)
    to_px = lambda y: np.interp(-y, -grid.y, kv)
    marks.mouth = float(to_px(mouth_mm[0]/1000))
    mm = (top-bottom)*1000/(kv[-1]-kv[0])            # мм на строку портрета
    mid = grid.shape[1]//2
    cx = grid.uv[0, mid, 0]*size[0]
    wide = float(np.abs(grid.p[np.argmin(abs(grid.y-mouth_mm[0]/1000)), :, 0]).max())
    half = int(round(np.degrees(np.arcsin(min(.8, mouth_mm[2]*1.04/1000/wide)))/360*(size[0]-1)))
    seam, error = marks.seam(half)

    ex, ey, gap, width = marks.centre[0], marks.centre[1], marks.gap, marks.half
    def eye(x):
        """Нормированное положение в глазу и контуры век, px."""
        u = np.abs(x-ex)-gap
        hi, lo = (ey+np.interp(u, marks.lids[:, 0], marks.lids[:, k]) for k in (1, 2))
        n = (u-marks.shift)/width
        # Доля полного хода века: у углов щель сходится, движения почти нет.
        return n, (lo-hi)/marks.open*(1-_smooth(np.abs(n), .97, 1.06)), hi, lo

    # Линии сетки: ровные шаги около глаз и рта, вне лица прежние.
    cols = _lines(grid.uv[0, :, 0]*size[0], np.concatenate((
        ex+np.r_[-1, 1][:, None]*(gap+marks.shift+width*np.linspace(-1.1, 1.1, 15))[None], )).ravel().tolist()
        + (cx+half*np.sin(np.linspace(-1, 1, 23)*np.pi/2)).tolist(), 2.2)
    cols = cols[np.r_[True, np.diff(cols) > 1.1]]
    for side in (-1, 1):                              # углы рта всегда есть в сетке
        cols[np.argmin(abs(cols-(cx+side*half)))] = cx+side*half
    upper, lower = ey-.65*marks.open*.5, ey+.75*marks.open*.5
    line = float(seam(0.))
    band = np.concatenate((np.linspace(ey-marks.brow*1.5, upper, 15), np.linspace(upper, lower, 9)[1:],
                           np.linspace(lower, lower+26, 9)[1:], np.linspace(line-26, line, 13),
                           np.linspace(line, line+30, 14)[1:]))
    rows = _lines(kv, band, 2.0)
    iu, il, im = (int(np.argmin(abs(rows-v))) for v in (upper, lower, line))
    v = np.repeat(rows[:, None], len(cols), 1)
    for c, x in enumerate(cols):
        n, almond, hi, lo = eye(x)
        k = 1-_smooth(abs(n), 1., 1.9)
        a, b = rows[iu]+(hi-rows[iu])*k, rows[il]+(max(lo, hi+.5)-rows[il])*k
        v[:, c] = np.interp(rows, [0, ey-marks.brow*1.5, rows[iu], rows[il], lower+26, 600],
                            [0, ey-marks.brow*1.5, a, max(b, a+.5), lower+26, 600])
        s = (x-cx)/half
        k = 1-_smooth(abs(s), 1., 2.2)
        at = line+(float(seam(np.clip(s, -1, 1)))-line)*k
        v[:, c] = np.interp(v[:, c], [0, line-26, rows[im], line+30, 600], [0, line-26, at, line+30, 600])
    px = np.stack((np.repeat(cols[None], len(rows), 0), v), -1)
    p = grid.sample(px, size)
    uv = px/size
    nr, nc = len(rows), len(cols)
    index = np.arange(nr*nc).reshape(nr, nc)

    # Прорезь: строка im удваивается внутри углов рта. Верхняя губа сохраняет старые номера.
    inside = np.flatnonzero(np.abs(cols-cx) < half-.5)
    lower_row = index[im].copy()
    lower_row[inside] = nr*nc+np.arange(len(inside))
    quads = []
    for r in range(nr-1):
        a = lower_row if r == im else index[r]
        b = index[r+1]
        quads.append(np.stack((a[:-1], b[:-1], a[1:], b[1:]), -1))
    q = np.concatenate(quads)
    faces = np.concatenate((q[:, [0, 1, 2]], q[:, [2, 1, 3]]))
    flat = np.concatenate((p.reshape(-1, 3), p[im, inside]))
    tex = np.concatenate((uv.reshape(-1, 2), uv[im, inside]))
    spot = np.concatenate((px.reshape(-1, 2), px[im, inside]))
    below = np.zeros(len(flat), bool)
    below[nr*nc:] = True
    weights, bones = _weights(flat, spot, below, marks, eye, seam, cx, half, mm, p, px)
    out = dict(part, positions=flat, uv=tex, colors=np.ones_like(flat), weights=weights, faces=faces)
    out.pop("grid")
    out["lids"] = dict(centre=marks.centre.tolist(), gap=float(marks.gap), rows=marks.lids.tolist())
    ring = np.r_[inside[0]-1, inside, inside[-1]+1]
    _mouth(out, index[im][ring], lower_row[ring], line)
    _follow(caps, flat[:nr*nc], weights)
    report = dict(eyes=marks.source, seam_error_px=round(error, 2), vertices=len(out["positions"]),
                  mouth_half_mm=round(float(mouth_mm[2])*1.04, 1), closed=dict(LidUp=40, LidLow=-12))
    return out, bones, report


def _weights(pos, spot, below, marks, eye, seam, cx, half, mm, p, px):
    x, y = spot.T
    side = np.where(x >= marks.centre[0], 1, -1)
    n, almond, hi, lo = eye(x)
    span = np.maximum(lo-hi, .5)
    f = {}
    # Глаз. Верхнее веко проходит 80% щели, нижнее 20%; между ними рисунок сжимается в линию ресниц.
    q = (y-hi)/span
    crease = marks.crease
    lid = np.where(q < 0, 1-_smooth(hi-y, marks.lash, marks.lash+crease), np.clip((1-LOW-q)/(1-LOW), 0, 1))
    low = np.where(q > 1, 1-_smooth(y-lo, 0., 20.), np.clip((q-1+LOW)/LOW, 0, 1))
    near = np.abs(n) < 1.06
    # Лицо уходит назад к виску, плечо вращения там короче. Вес равен нужному ходу, делённому на полный.
    sheet = p[:, :, 1:]
    col = np.clip(np.searchsorted(px[0, :, 0], x), 0, px.shape[1]-1)
    def depth(row_px):
        return np.array([np.interp(v, px[:, c, 1], sheet[:, c, 1]) for v, c in zip(row_px, col)])
    gapm = almond*marks.open*mm/1000
    eye_y = np.array([np.interp(marks.centre[1]-.5, px[:, c, 1], sheet[:, c, 0]) for c in col])
    need = 1.06*(1-LOW)*gapm                           # лёгкий нахлёст, чтобы не светился белок
    edge_z = np.where(near, depth(hi), 1.)
    rise = np.where(near, (lo+hi)/2-hi, 0.)*mm/1000
    limit = edge_z-(need-rise*(1-np.cos(LID)))/np.sin(LID)
    pivot_z = float(limit[near & (almond > .12)].min())
    pivot_y = float(np.median(eye_y))
    def travel(angle):
        return (pos[:, 1]-pivot_y)*(np.cos(angle)-1)-(pos[:, 2]-pivot_z)*np.sin(angle)
    f["LidUp"] = np.where(near, np.clip(need*lid/np.maximum(-travel(LID), 1e-4), 0, 1), 0.)
    f["LidLow"] = np.where(near, np.clip(LOW*gapm*low/np.maximum(travel(-CLOSE_LOW), 1e-4), 0, 1), 0.)
    inner = (1-_smooth(np.abs(n), .52, .97))*(q > 0)*(q < 1)*near
    f["Eye"] = inner*(1-f["LidUp"]-f["LidLow"])
    brow = marks.centre[1]-marks.brow
    bell = lambda a, b, sa, sb: np.exp(-(a/sa)**2-(b/sb)**2)
    dx = np.abs(x-marks.centre[0])-marks.gap
    # Две кости делят одну полосу брови: равный поворот поднимает её без излома.
    strip = .92*bell(0., y-brow, 1., 17.)*(1-_smooth(np.abs(dx), .9*marks.half, 1.75*marks.half))
    outer = _smooth(dx, -.95*marks.half, .85*marks.half)
    f["BrowIn"] = strip*(1-outer)
    f["BrowOut"] = strip*outer
    f["Cheek"] = .80*bell(dx-.15*marks.half, y-marks.centre[1]-62, 34., 27.)

    # Рот. d: расстояние ниже шва, px. Верхний край почти стоит, нижний идёт с челюстью, углы на .42.
    s = (x-cx)/half
    a = np.abs(s)
    line = np.array([float(seam(np.clip(v, -1, 1))) for v in s])
    d = np.where(below, 0., y-line)
    down = below | (d > .01)
    edge = 1-np.maximum(0., 1-a*a)**.62               # овальное раскрытие
    top = .42*edge*(1-_smooth(-d, 0., 30.))
    deep = .42+.58*np.maximum(1-edge, _smooth(d, 0., 26.))
    jaw = np.where(down, deep, top)
    k = 3.+(a-1)*half*.9                              # за углом рта разрыв превращается в переход
    soft = .42*(1-_smooth(-d, 0., 24.+k))*(d <= 0)+(.42+.58*_smooth(d, 0., 24.+k*.5))*(d > 0)
    jaw = np.where(a >= 1, soft, jaw)
    turn = np.abs(x-cx)*.3519                          # угол вокруг головы, градусы
    jaw = jaw*(1-_smooth(turn, 38., 100.))*_smooth(pos[:, 2], .012, .052)
    lip = bell(s*half, 0, 46., 1.)
    upper = .85*lip*(1-_smooth(-d, 2., 24.))*~down*(1-edge)
    under = .85*lip*(1-_smooth(d, 4., 28.))*down*(1-edge)
    corner = .78*bell((a-1)*half, d, 24., 21.)
    f["LipCorner"] = corner

    rows = []
    for i in range(len(pos)):
        tag = ".L" if side[i] > 0 else ".R"
        row = {name+tag: float(v[i]) for name, v in f.items() if v[i] > .012}
        total = sum(row.values())
        if total > 1:
            row = {k_: v/total for k_, v in row.items()}
            total = 1.
        free = 1-total
        row["LipUp"] = free*upper[i]
        free -= row["LipUp"]
        row["LipLow"] = free*jaw[i]*under[i]
        row["Jaw"] = free*jaw[i]*(1-under[i])
        row["Head"] = free*(1-jaw[i])
        best = sorted(((v, k_) for k_, v in row.items() if v > .004), reverse=True)[:4]
        total = sum(v for v, _ in best)
        rows.append({k_: v/total for v, k_ in best})

    def surface(u, v):
        c = int(np.argmin(np.abs(px[0, :, 0]-u)))
        r = int(np.argmin(np.abs(px[:, c, 1]-v)))
        return p[r, c]
    bones = {}
    for tag, sign in ((".R", -1), (".L", 1)):
        at = surface(marks.centre[0]+sign*marks.gap, marks.centre[1])
        pivot = np.array([at[0], pivot_y, pivot_z])
        for name in ("Eye", "LidUp", "LidLow"):
            bones[name+tag] = pivot+(0, 0, {"Eye": 0., "LidUp": 1e-4, "LidLow": 2e-4}[name])
        for name, u, v in (("BrowIn", marks.gap-.55*marks.half, brow+3), ("BrowOut", marks.gap+.5*marks.half, brow-2),
                           ("Cheek", marks.gap+.15*marks.half, marks.centre[1]+62)):
            at = surface(marks.centre[0]+sign*u, v)
            bones[name+tag] = np.array([at[0]*.5, at[1], .01])
        at = surface(cx+sign*half, float(seam(1.)))
        bones["LipCorner"+tag] = np.array([at[0]*.5, at[1], .01])
    eyes = surface(marks.centre[0]+marks.gap, marks.centre[1])[1]
    lips = surface(cx, float(seam(0.)))
    bones["Jaw"] = np.array([0., eyes-.026, .012])
    bones["LipUp"] = np.array([0., lips[1]+.004, .02])
    bones["LipLow"] = np.array([0., lips[1]-.006, .02])
    return rows, bones


def _follow(caps, face, weights):
    """Донышко подбородка повторяет веса крайней строки лица."""
    for cap in caps:
        for i, point in enumerate(cap["positions"][:-1]):
            cap["weights"][i] = weights[int(((face-point)**2).sum(1).argmin())]
        cap["weights"][-1] = cap["weights"][(len(cap["positions"])-1)//2]


def _mouth(part, upper, lower, line):
    """Полость, два ряда зубов и язык за сомкнутыми губами. В покое всё скрыто."""
    pos, uv, col = list(part["positions"]), list(part["uv"]), list(part["colors"])
    weights, faces = list(part["weights"]), list(part["faces"])
    edge = part["positions"][upper]
    n = len(upper)
    s = np.linspace(-1, 1, n)
    def add(points, color, skin):
        first = len(pos)
        pos.extend(points)
        uv.extend([PALE]*len(points))
        col.extend(np.broadcast_to(color, (len(points), 3)))
        weights.extend(skin)
        return np.arange(first, first+len(points))
    def strip(a, b, flip=False):
        for i in range(len(a)-1):
            t = [(a[i], b[i], a[i+1]), (a[i+1], b[i], b[i+1])]
            faces.extend([f[::-1] for f in t] if flip else t)
    last = []
    for ids, sign in ((upper, 1), (lower, -1)):
        skin = [part["weights"][i] for i in ids]
        ring = ids
        for back, rise, tone in ((.0035, .0006, (.30, .075, .06)), (.010, .0055, (.10, .018, .014)),
                                 (.026, .0085, (.030, .005, .004))):
            pts = edge.copy()
            round_ = np.sqrt(np.maximum(0, 1-s*s))
            pts[:, 2] -= back*(.35+.65*round_)
            pts[:, 1] += sign*rise*round_
            pts[:, 0] *= 1-.12*back/.026
            fresh = add(pts, tone, skin)
            strip(ring, fresh, sign < 0)
            ring = fresh
        last.append(ring)
    strip(last[0], last[1])
    middle = edge[n//2]
    reach = np.abs(edge[:, 0]).max()
    for owner, high, low, back in (("Head", .0060, -.0035, .0062), ("Jaw", -.0015, -.0085, .0085)):
        t = np.linspace(-1, 1, 31)
        x = t*reach*.80
        z = np.interp(x, edge[:, 0], edge[:, 2])-back-.004*t*t
        gapped = np.where(np.arange(31) % 3 == 0, .42, .80)*(1-.45*t*t)
        rows = []
        for y in (high, (high+low)/2, low+.0006*(1-t*t)):
            pts = np.column_stack((x, np.broadcast_to(middle[1]+y, x.shape), z))
            rows.append(add(pts, gapped[:, None]*[1., .94, .84], [{owner: 1.}]*31))
        strip(rows[0], rows[1])
        strip(rows[1], rows[2])
    rows = []
    for k, (back, rise) in enumerate(((.010, -.0068), (.013, -.0042), (.019, -.0036), (.028, -.0060))):
        t = np.linspace(-1, 1, 9)
        pts = np.column_stack((t*reach*.50, middle[1]+rise-.004*t*t, np.full(9, middle[2]-back)-.004*t*t))
        rows.append(add(pts, np.array([.46, .13, .11])*(1-.22*k), [{"Jaw": 1.}]*9))
    for a, b in zip(rows, rows[1:]):
        strip(b, a)
    pos, faces = np.array(pos), np.array(faces)
    a, b, c = pos[faces.T]
    live = np.linalg.norm(np.cross(b-a, c-a), axis=1) > 1e-10      # сходящиеся углы рта и век
    part.update(positions=pos, uv=np.array(uv), colors=np.array(col, float),
                weights=weights, faces=faces[live])
