"""Макияж студийной героини: чистая кожа, веки, радужка, губы, брови, ресницы, цвет и волна волос.

Исходный портрет рисует тёмное пятно вокруг глаз и размытые виски. В движении пятно тянется вместе
с веком, поэтому закрытый глаз выглядел дырой. Всё рисуется после того, как риг нашёл зрачки и губы
на исходном портрете: разметка костей от макияжа не зависит. Координаты в пикселях портрета 1024.
"""
from __future__ import annotations

import json

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

import studio_hair

LOOKS = {
    "natural": dict(iris=((92, 56, 30), (150, 96, 50)), lips=(188, 88, 82), lid=(186, 124, 96), blush=.10, freckles=0),
    "island": dict(iris=((84, 82, 60), (148, 142, 106)), lips=(206, 104, 104), lid=(150, 86, 66), blush=.15, soft=True, freckles=80,
                   hair=((40, 25, 17), (132, 92, 58), (214, 178, 126)), light=((104, 76, 50), (206, 172, 124), (246, 226, 188)),
                   brow=(104, 70, 46), tan=(.87, .83, .81), waves=.020),
}
AXIS = 513.5
LASH_SPOT = (40, 700)                  # тёмное поле под портретом, левый глаз; правый на 8 пикселей дальше
LIGHT_TILE = (850, 551, 1020, 800)     # светлые пряди у лица, свободное место портрета
FRONT = {11, 12, 13, 17, 18, 19, *range(23, 29)}     # порядок прядей pair_fitted.locks: 11 сзади, по 6 на сторону, 6 вперёд
HAIRLINE = [(0, 232), (355, 232), (372, 213), (398, 178), (418, 148), (436, 120), (455, 106), (478, 103), (500, 110), (AXIS, 118)]
BROW = [(366, 232), (384, 226), (400, 225), (420, 229), (440, 238), (460, 248), (484, 256)]
LIPS = [(433, 409), (446, 405), (462, 403), (480, 399.5), (497, 397), (506, 398.5), (AXIS, 402)]
LIPS_LOW = [(AXIS, 444), (488, 442), (466, 435), (448, 423), (433, 409)]


def _ramp(x, lo, hi):
    t = np.clip((x-lo)/(hi-lo), 0, 1)
    return t*t*(3-2*t)


def _fold(x):
    """Портрет почти симметричен: правая половина считается по левой."""
    return np.where(x > AXIS, 2*AXIS-x, x)


def _line(points, x):
    p = np.array(points, float)
    return np.interp(x, p[:, 0], p[:, 1])


def _tint(lum, ramp):
    """Яркость 0..1 -> цвет по трём опорам, рисунок прядей сохраняется."""
    a, b, c = (np.array(v, float) for v in ramp)
    t = np.clip(lum, 0, 1)[..., None]
    return np.where(t < .5, a+(b-a)*t*2, b+(c-b)*(t*2-1))


def _mix(image, color, mask):
    return image+(color-image)*np.clip(mask, 0, 1)[..., None]


def _hair_mask(pixels):
    h, w = pixels.shape[:2]
    y, x = np.mgrid[:h, :w].astype(float)
    edge = _line(HAIRLINE, _fold(x))
    lum = np.asarray(Image.fromarray(pixels.astype("uint8")).convert("L").filter(ImageFilter.GaussianBlur(1)), float)
    near = 1-_ramp(lum, 104, 138)                    # у самой линии роста решает яркость пряди
    return np.where(y < edge-14, 1., np.where(y > edge+16, 0., near))*(y < 300)


def _temples(image, hair, rng, first=285):
    """Боковые полосы размытой проекции -> ровная кожа, край волос из отдельных прядей."""
    h, w = image.shape[:2]
    y, x = np.mgrid[:h, :w].astype(float)
    f = _fold(x)
    rows = np.clip(np.arange(500), first, 455)
    left, right = image[rows, 404:420].mean(1), image[rows, 607:623].mean(1)
    tone = (left+right)/2
    soft = np.stack([np.convolve(np.pad(tone[:, c], 60, "edge"), np.hanning(121)/np.hanning(121).sum(), "valid") for c in range(3)], 1)
    shade = np.interp(np.arange(500), [0, 300, 430, 500], [1.0, 1.0, .95, .86])[:, None]
    skin = np.zeros_like(image)
    skin[:500] = (soft*shade)[:, None]
    skin[500:] = skin[499]
    skin *= 1+rng.normal(0, .010, (h, w, 1))
    side = (1-_ramp(f, 352, 412))*(y < 500)
    side *= _ramp(y, 222, 262)+(f < 360)*(1-_ramp(y, 222, 262))*(hair < .5)
    out = _mix(image, skin, side)
    # Висок: край волос спускается к уху наискось, пряди наклонены назад и тают на концах.
    low = np.interp(f, [0, 250, 300, 340, 375], [300, 292, 268, 240, 212])
    lean = np.where(x > AXIS, 1, -1)*.62*(y-200)
    def strands(step, power):
        knots = rng.uniform(-power, power, 2*w//step)
        return np.interp((x-lean+w/2)/step, np.arange(len(knots)), knots)
    low = low+strands(13, 11)+strands(4, 9)
    source = np.where(y < 150, y, 150+(y-150)*58/np.maximum(low-142, 58)).astype(int)
    strand = image[np.clip(source, 0, h-1), x.astype(int)]
    cover = (1-_ramp(y, low-16, low+5))*(y >= 150)*(1-_ramp(f, 352, 376))
    edge = _ramp(f, 352, 372)
    return _mix(out, strand, cover), np.where(y < 150, hair, np.minimum(hair*edge+cover, 1))


def _clean_hair(image, hair):
    """Точки кожи внутри волос остались от проекции: берём медиану соседей."""
    smooth = np.asarray(Image.fromarray(image.astype("uint8")).filter(ImageFilter.MedianFilter(9)), float)
    lum, base = image.mean(2), smooth.mean(2)
    x = np.arange(image.shape[1])
    far = (_fold(x) < 340)[None]
    return _mix(image, smooth, (np.abs(lum-base) > 26)*far*(hair > .5))


def _blur(values, radius):
    """Гладкое среднее: три прохода окна, края повторяются."""
    out = np.asarray(values, float)
    for axis in (0, 1):
        for _ in range(3):
            pad = [(radius+1, radius) if k == axis else (0, 0) for k in range(out.ndim)]
            total = np.cumsum(np.pad(out, pad, "edge"), axis)
            size = total.shape[axis]
            out = (np.take(total, range(2*radius+1, size), axis)-np.take(total, range(size-2*radius-1), axis))/(2*radius+1)
    return out


def _around(image, hole, hair):
    """Цвет кожи вокруг закрашиваемого пятна: продолжается внутрь без видимой границы."""
    keep = np.clip(1-hole, 0, 1)**2*(1-_ramp(_blur(hair, 4), .01, .12))+1e-6     # тёмный край волос в кожу не тянем
    return _blur(image*keep[..., None], 17)/_blur(keep, 17)[..., None]


class Eye:
    """Контуры века в пикселях портрета, общие для рисунка и для геометрии ресниц."""
    def __init__(self, lids):
        self.cx, self.cy, self.gap, self.rows = lids["centre"][0], lids["centre"][1], lids["gap"], np.array(lids["rows"], float)

    def local(self, x):
        u = np.abs(x-self.cx)-self.gap
        hi, lo = (self.cy+np.interp(u, self.rows[:, 0], self.rows[:, k]) for k in (1, 2))
        return u, hi, lo


def _eyes(image, eye, style, rng, hair=None):
    h, w = image.shape[:2]
    y, x = np.mgrid[:h, :w].astype(float)
    u, hi, lo = eye.local(x)
    f = _fold(x)
    a, b = eye.rows[0, 0], eye.rows[-1, 0]           # внутренний и внешний угол
    inside = (u > a-1) & (u < b+1)
    brow = _line(BROW, f)
    # Кожа века: берётся цвет щеки и чуть темнеет к складке, тёмное пятно уходит целиком.
    skin = np.median(image[300:330, 420:470].reshape(-1, 3), 0)
    lid = skin*.45+np.array(style["lid"], float)*.55
    above = _ramp(y, brow+1.5, brow+7)*(1-_ramp(y, hi-2.5, hi-.5))
    reach = _ramp(u, a-26, a-6)*(1-_ramp(u, b+34, b+56))
    wing = (u > b-4)*_ramp(y, brow+2, brow+9)*(1-_ramp(y, 292, 306))*(1-_ramp(u, b+34, b+56))
    under = _ramp(y, lo+1.5, lo+4)*(1-_ramp(y, 300, 318))*_ramp(u, a+6, a+20)*(1-_ramp(u, b+34, b+56))
    crease = np.exp(-((y-(hi-10.5+3*np.abs(u/b)**2))/2.6)**2)*_ramp(u, a+4, a+22)*(1-_ramp(u, b-2, b+14))
    glow = np.exp(-((y-(hi-5))/3.5)**2)*np.exp(-(u/18)**2)
    tone = lid*(1-.30*crease+.10*glow-.10*_ramp(y, brow+2, hi-10)*(1-_ramp(y, hi-12, hi)))[..., None]
    grain = 1+rng.normal(0, .012, (h, w, 1))
    nose = (u < a+2)*_ramp(y, brow+1.5, brow+7)*(1-_ramp(y, hi-4, hi+24))*(1-_ramp(a-u, 4, 24))
    if style.get("soft"):
        # Пятно портрета закрывает кожа вокруг него, тени ложатся сверху облаком без своей границы.
        above = _ramp(y, brow+1.5, brow+5)*(1-_ramp(y, hi-2.5, hi-.5))*(u > a-30)
        gap = _ramp(u, a-3, a+1)*(1-_ramp(u, b, b+4))*_ramp(y, hi-2.5, hi-.5)*(1-_ramp(y, lo+1, lo+3))
        patch = _ramp(y, brow+1.5, brow+5)*(1-gap)*(1-_ramp(u, b+30, b+62))*(1-_ramp(y, 300, 330))*_ramp(u, a-34, a-14)
        shown = np.maximum(patch, ((u > a-2) & (u < b+3) & (y > hi-4) & (y < lo+4))*1.)
        dark = np.maximum(shown, (y > brow-24)*(y < brow+6)*(f > 356)*(f < 498))
        image = _mix(image, _around(image, dark, hair)*grain, .98*patch)
        wide = np.exp(-(np.maximum(np.abs(u-(a+b)/2)-(b-a)*.36, 0)/15)**2)
        lift = np.maximum(hi-y, 0)*(y > brow)
        veil = wide*above*(.62*np.exp(-(lift/9)**2)+.20*np.exp(-(lift/22)**2))*(.70+.30*_ramp(u, a+10, b))
        image = _mix(image, np.array(style["lid"], float), veil)
        image = image*(1-wide*above*(.26*np.exp(-((lift-11.5)/2.8)**2))+.10*above*glow*wide)[..., None]
        low = np.exp(-(np.maximum(y-lo, 0)/7)**2)*(y > lo)*_ramp(u, a+14, b)*(1-_ramp(u, b, b+12))
        image = _mix(image, np.array(style["lid"], float), .30*low)
    else:
        image = _mix(image, tone*grain, .94*np.maximum(np.maximum(above*reach*(u >= a+2), nose*.9), wing*.94))
        image = _mix(image, (skin*np.array([.97, .93, .92]))*grain, .86*under)
    # Белок и радужка.
    open_ = inside*_ramp(y, hi-.6, hi+.8)*(1-_ramp(y, lo-.8, lo+.6))*_ramp(u, a+1, a+4)*(1-_ramp(u, b-3, b))
    corner = np.exp(-((u-a-5)/5)**2)
    white = np.array([198, 186, 177.])*(1-.16*np.abs(u/b)**3)[..., None]-corner[..., None]*[12, 62, 58]
    white = white*(1-.42*np.exp(-((y-hi)/4.2)**2))[..., None]
    image = _mix(image, white, open_)
    dark, light = (np.array(v, float) for v in style["iris"])
    iris_y = eye.cy+.8
    signed = np.where(x < eye.cx, x-(eye.cx-eye.gap), x-(eye.cx+eye.gap))
    r = np.hypot(signed, y-iris_y)
    angle = np.arctan2(y-iris_y, signed)
    fibre = .5+.5*np.sin(angle*23+2.3*np.sin(angle*7))
    t = _ramp(r, 5, 13)*(.72+.28*fibre)+.18*np.clip((y-iris_y)/12, 0, 1)
    color = dark+(light-dark)*np.clip(t, 0, 1.1)[..., None]
    color = color*(1-.78*_ramp(r, 12.2, 15.6))[..., None]*(1-.50*np.exp(-((y-hi)/4.6)**2))[..., None]
    color = _mix(color, np.array([14, 10, 9.]), 1-_ramp(r, 5.4, 6.8))
    for ox, oy, size, power in ((-4.6, -5.2, 2.5, .96), (4.4, 4.8, 1.5, .42)):
        color = _mix(color, np.array([255, 252, 246.]), power*(1-_ramp(np.hypot(signed-ox, y-iris_y-oy), size-.9, size+.7)))
    image = _mix(image, color, open_*(1-_ramp(r, 15., 16.2)))
    # Линия ресниц с лёгкой стрелкой, нижняя тонкая.
    lash = np.array([24, 15, 13.])
    wide = np.interp(u, [a, 0, b], [1.0, 2.3, 3.0])
    line = np.exp(-(np.maximum(np.abs(y-(hi-.9))-wide*.5, 0)/.75)**2)*_ramp(u, a-1, a+6)*(1-_ramp(u, b-1, b+2))
    tail = (y-(eye.cy+np.interp(b, eye.rows[:, 0], eye.rows[:, 1])-.55*(u-b)))
    line = np.maximum(line, np.exp(-(tail/np.maximum(1.9-.16*(u-b), .3))**2)*(u > b-2)*(1-_ramp(u, b+7, b+11)))
    image = _mix(image, lash, .95*line)
    low = np.exp(-((y-(lo+.8))/.95)**2)*_ramp(u, a+14, a+34)*(1-_ramp(u, b-1, b+2))
    return _mix(image, np.array([70, 42, 34.]), .62*low)


def _brows(image, color):
    h, w = image.shape[:2]
    y, x = np.mgrid[:h, :w].astype(float)
    f = _fold(x)
    lum = image.mean(2)
    band = _ramp(y, _line(BROW, f)-21, _line(BROW, f)-16)*(1-_ramp(y, _line(BROW, f), _line(BROW, f)+4))*(f > 362)*(f < 492)
    hairs = band*(1-_ramp(lum, 78, 132))
    return _mix(image, np.array(color, float)*(.72+.9*(lum/255))[..., None], .88*hairs)


def _arch(image, hair):
    """Внутренний конец брови выше и мягче: прямой низкий конец читался злым взглядом."""
    h, w = image.shape[:2]
    y, x = np.mgrid[:h, :w].astype(float)
    f = _fold(x)
    rise = 6.5*_ramp(f, 424, 478)*(1-_ramp(f, 492, 508))*_ramp(y, 190, 222)*(1-_ramp(y, 252, 270))
    at = np.minimum(y+rise, h-1.001)
    i, k = at.astype(int), np.arange(w)[None]
    t = (at-i)[..., None]
    out = image[i, k]*(1-t)+image[i+1, k]*t
    brow = _line(BROW, f)-6.5*_ramp(f, 424, 478)
    band = _ramp(y, brow-26, brow-18)*(1-_ramp(y, brow+2, brow+8))
    fade = band*_ramp(f, 452, 494)*(1-_ramp(f, 496, 504))
    return _mix(out, _around(out, (band > .05)*((f > 356) & (f < 500)), hair), .62*fade)


def _lips(image, color, soft=False):
    h, w = image.shape[:2]
    k = 4
    upper = LIPS+[(2*AXIS-x, y-1.) for x, y in LIPS[-2::-1]]
    lower = [(2*AXIS-x, y) for x, y in LIPS_LOW[::-1][1:-1]]+LIPS_LOW[:-1]
    shape = Image.new("L", (w*k, 120*k))
    ImageDraw.Draw(shape).polygon([(x*k, (y-360)*k) for x, y in upper+lower], fill=255)
    mask = np.zeros((h, w))
    mask[360:480] = np.asarray(shape.resize((w, 120), Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(1.1)), float)/255
    lum = np.asarray(Image.fromarray(image.astype("uint8")).convert("L"), float)
    base = np.median(lum[mask > .9])
    if soft:            # светлая кайма портрета у верхней губы остаётся в коже, край растушёван
        inner = _ramp(_blur(mask, 2), .62, .98)
        lum = lum*inner+np.minimum(lum, base)*(1-inner)
        mask = _blur(mask, 1)
    gain = np.clip(lum/base, .18, 1.9)**.82
    return _mix(image, np.clip(np.array(color, float)*.90*gain[..., None]+np.maximum(gain-1.15, 0)[..., None]*60, 0, 255), mask)


def _cheeks(image, style, rng):
    h, w = image.shape[:2]
    y, x = np.mgrid[:h, :w].astype(float)
    f = _fold(x)
    blush = np.exp(-((f-412)/40)**2-((y-345)/32)**2)
    image = image*(1-style["blush"]*blush[..., None]*np.array([.05, .55, .42]))
    for _ in range(style["freckles"]):
        a = rng.normal(0, 1)
        px, py = AXIS+rng.choice([-1, 1])*abs(rng.normal(0, 58)), 326+a*17
        size, power = rng.uniform(.6, 1.15), rng.uniform(.10, .27)
        y0, x0 = int(py), int(px)
        v, q = np.mgrid[y0-4:y0+5, x0-4:x0+5]
        spot = np.exp(-((q-px)**2+(v-py)**2)/(2*size**2))*power
        image[y0-4:y0+5, x0-4:x0+5] *= 1-spot[..., None]*[.45, .70, .80]
    return image


def paint(face, look, lids, colors=None):
    """Вернуть портрет с макияжем. lids: контуры глаз из rig_face или из eyes.json. colors: цвет пляжной причёски."""
    style, rng = LOOKS[look], np.random.default_rng(11)
    if colors:
        style = dict(style, hair=(np.array(colors["root"])*.55, np.array(colors["root"])*.45+np.array(colors["length"])*.55, colors["tip"]))
    image = np.asarray(face.convert("RGB"), float).copy()
    low = min(500, image.shape[0])
    hair = _hair_mask(image)
    image[:low], hair[:low] = (v[:low] for v in _temples(image, hair, rng, 325 if style.get("soft") else 285))
    image = _clean_hair(image, hair)
    portrait = image[:low]
    portrait = _eyes(portrait, Eye(lids), style, rng, hair[:low])
    if "brow" in style:
        portrait = _brows(portrait, style["brow"])
    if style.get("soft"):
        portrait = _arch(portrait, hair[:low])
    portrait = _lips(portrait, style["lips"], style.get("soft", False))
    portrait = _cheeks(portrait, style, rng)
    image[:low] = portrait
    if "tan" in style:
        eye = Eye(lids)
        y, x = np.mgrid[:image.shape[0], :image.shape[1]].astype(float)
        u, hi, lo = eye.local(x)
        keep = hair.copy()
        keep = np.maximum(keep, ((u > eye.rows[0, 0]) & (u < eye.rows[-1, 0]) & (y > hi) & (y < lo)))
        keep[500:] = 1
        keep[548:603, 4:107] = 0
        keep[549:673, 604:798] = 0                    # ушные раковины
        image = image*(1+(np.array(style["tan"])-1)*(1-keep)[..., None])
    if "hair" in style:
        lum = image.mean(2)
        value = np.clip((lum-14)/118, 0, 1)**.72
        root = np.interp(np.arange(image.shape[0]), [0, 70, 230], [.62, .84, 1.])[:, None]
        image = _mix(image, _tint(value*root, style["hair"]), hair)
    if colors:
        image = studio_hair.texture(image)
    elif "hair" in style:
        tile = image[550:800, 144:584].mean(2)
        value = np.clip((tile-12)/105, 0, 1)**.70
        fall = np.interp(np.arange(250), [0, 60, 250], [.62, .90, 1.42])[:, None]
        x0, y0, x1, y1 = LIGHT_TILE
        image[550:800, 144:584] = _tint(value*fall, style["hair"])
        image[y0:y1, x0:x1] = _tint(value[:y1-y0, 60:60+x1-x0]*np.minimum(fall[:y1-y0]*1.1, 1.1), style["light"])
    return Image.fromarray(np.clip(image, 0, 255).astype("uint8"))


def tan(coat, look):
    """Тот же загар для фотографии плеч и образца кожи тела."""
    factor = LOOKS[look].get("tan")
    return coat if factor is None else Image.fromarray((np.asarray(coat.convert("RGB"), float)*factor).astype("uint8"))


def comb(trunk, face, coat, look):
    """Волна и светлые передние пряди. Кольца пряди уплотняются, иначе волна ломается на гранях."""
    style = LOOKS[look]
    if "waves" not in style:
        return
    locks = [p for p in trunk if p["positions"][:, 1].max() > 1.61]
    for index, part in enumerate(locks):
        if (len(part["positions"])-22) % 12:
            continue
        rows = (len(part["positions"])-22)//12
        fine = (rows-1)*4+1
        at = np.linspace(0, rows-1, fine)
        low = np.minimum(at.astype(int), rows-2)
        t = (at-low)[None, :, None, None]
        grow = lambda v: v[:, low]*(1-t)+v[:, low+1]*t
        ring = part["positions"][:-22].reshape(2, rows, 6, 3)
        tangent = np.gradient(ring, axis=1)
        h00, h10, h01, h11 = 2*t**3-3*t**2+1, t**3-2*t**2+t, 3*t**2-2*t**3, t**3-t**2
        p = h00*ring[:, low]+h10*tangent[:, low]+h01*ring[:, low+1]+h11*tangent[:, low+1]
        uv, color = (grow(np.asarray(part[k])[:-22].reshape(2, rows, 6, -1)) for k in ("uv", "colors"))
        old = part["weights"][:-22]
        weights = []
        for s in range(2):
            for k in range(fine):
                for c in range(6):
                    a, b = (old[(s*rows+r)*6+c] for r in (low[k], low[k]+1))
                    f = float(at[k]-low[k])
                    row = {n: a.get(n, 0)*(1-f)+b.get(n, 0)*f for n in {*a, *b}}
                    weights.append({n: v for n, v in row.items() if v > 1e-4})
        grid = np.arange(2*fine*6).reshape(2, fine, 6)
        quad = np.stack((grid[:, :-1, :-1], grid[:, :-1, 1:], grid[:, 1:, :-1], grid[:, 1:, 1:]), -1).reshape(-1, 4)
        faces = np.concatenate((quad[:, [0, 1, 2]], quad[:, [2, 1, 3]]))
        y = p[..., 1].copy()
        # Кончик сходится на нет: плоский срез читался рваной лентой.
        thin = np.clip((y-y.min())/.085, .03, 1)**.62
        middle = p.mean((0, 2), keepdims=True)
        p[..., [0, 2]] = middle[..., [0, 2]]+(p-middle)[..., [0, 2]]*thin[..., None]
        size = style["waves"]*_ramp(-y, -1.615, -1.40)
        phase = 2*np.pi*y/.150+.55*np.sin(index*1.9)
        p[..., 0] += size*np.sin(phase)
        p[..., 2] += .55*size*np.cos(phase)*(-1 if p[..., 2].mean() < 0 else 1)
        part.update(positions=p.reshape(-1, 3), uv=uv.reshape(-1, 2), colors=color.reshape(-1, 3), weights=weights, faces=faces,
                    weld=f"lock{index}")
        if index in FRONT:
            x0, y0, x1, y1 = LIGHT_TILE
            part["uv"] = np.array(part["uv"])
            part["light"] = (x0+3, y0+3, x1-3, y1-3)


def lighten(trunk, coat):
    """Перевести UV светлых прядей на их образец. Общий атлас: одежда, 4 пустых строки, портрет."""
    for part in trunk:
        box = part.pop("light", None)
        if box is not None:
            uv = part["uv"]
            low, span = uv.min(0), np.maximum(np.ptp(uv, axis=0), 1e-6)
            k = (uv-low)/span
            part["uv"] = np.column_stack((box[0]+k[:, 0]*(box[2]-box[0]),
                                          coat.height+4+box[1]+k[:, 1]*(box[3]-box[1])))/coat.size


def lashes(skull, lids, size, soft=False):
    """Ресницы отдельными клиньями на кромке верхнего века. Двигаются вместе с веком."""
    face, eye = skull[0], Eye(lids)
    px = face["uv"]*size
    a, b = eye.rows[0, 0], eye.rows[-1, 0]
    points, weights, faces = [], [], []
    for sign in (-1, 1):
        for k, t in enumerate(np.linspace(.12 if soft else .16, 1.0, 38 if soft else 21)):
            u = a+(b-a)*t
            x = eye.cx+sign*(eye.gap+u)
            _, hi, _ = eye.local(np.array(x))
            near = np.argsort(((px-[x, hi-.4])**2).sum(1))[:3]
            w = 1/np.maximum(np.hypot(*(px[near]-[x, hi-.4]).T), .05)
            root = (face["positions"][near]*(w/w.sum())[:, None]).sum(0)+[0, 0, .0004]
            out = np.array([sign*(.10+1.05*max(t-.35, -.2)), .52+.12*np.sin(k*2.1), .95-.45*t])
            out /= np.linalg.norm(out)
            long = (.0022+.0031*t)*(1+.10*np.sin(k*3.7))
            bend = root+out*long*.55+[0, -.0006, .0006]
            tip = root+out*long+[0, .0012, 0]
            side = np.array([.00034, .00008*sign, 0])
            if soft:    # гуще и тоньше, пучками: соседние кончики сходятся, внешние загнуты вверх и в сторону
                long *= 1.22+.16*np.sin(k*2.3)
                lean = np.array([sign*(.16+.55*t)+.10*(1-k % 3), .30, .0])
                bend = root+out*long*.5+[0, -.0005, .0008]
                tip = root+(out+lean*.5)*long*.92+[0, .0012, 0]
                side *= .62
            base = len(points)
            points += [root-side, root+side, bend-side*.75, bend+side*.75, tip]
            weights += [dict(face["weights"][near[0]])]*5
            faces += [(base, base+1, base+2), (base+2, base+1, base+3), (base+2, base+3, base+4)]
    count = len(points)
    # Слой мимики перерисовывает глаз, и цвет, взятый из зрачка, менялся. soft берёт пустое тёмное поле портрета.
    # Точки LASH_SPOT знает и слой мимики: под нарисованным закрытым веком он эти ресницы прячет.
    spots, tone = ([LASH_SPOT, (LASH_SPOT[0]+8, LASH_SPOT[1])], .16) if soft else ([(eye.cx-eye.gap, eye.cy+.8)]*2, .9)
    skull.append(dict(positions=np.array(points), uv=np.repeat(np.array(spots)/size, count//2, 0),
                      colors=np.full((count, 3), tone), weights=weights, faces=np.array(faces)))


def default_lids():
    from rig_face import EYES
    item = json.loads(EYES.read_text(encoding="utf8"))["default"]
    k = 76.7/item["gap"]
    return dict(centre=[AXIS, 268.], gap=76.7, rows=(np.array(item["lids"], float)*k).tolist())


class Finish:
    """Последний шаг перед упаковкой: сетка уже с костями, портрет ещё исходный."""
    def __init__(self, look, colors=None):
        self.look, self.colors = look, colors

    def __call__(self, trunk, skull, coat, face):
        lids = skull[0].get("lids")
        face = paint(face, self.look, lids or default_lids(), self.colors)
        lighten(trunk, coat)
        studio_hair.place(trunk, coat)
        if lids:
            lashes(skull, lids, np.array(face.size, float), LOOKS[self.look].get("soft", False))
        # Крупные грани щеки и носа дают рваный свет. Нормаль частично берётся у гладкого овала.
        for part in skull[:1]:
            part["soften"] = ((0., 1.60, -.012), .42)
        return face
