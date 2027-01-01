"""Projected evening fabrics and fitted RIG-32 garments for the native studio."""
import math

import numpy as np
from PIL import Image, ImageFilter

from pair_body import _Mesh, _chain, _mix, _ramp
from pair_fitted import trim


DRESS = {
    "woman": (21, 91, 80),
    "woman_slim": (43, 80, 125),
    "woman_athletic": (102, 48, 87),
    "woman_full": (75, 67, 112),
}
SHIRT_TINT = {
    "man": (.74, .94, .98),
    "man_broad": (1., 1., 1.),
    "man_muscular": (.81, .91, .78),
    "man_full": (.89, .77, .82),
}
COLORS = dict(
    brass=(186, 142, 72), gold=(226, 182, 105), pale_gold=(247, 215, 151),
    garnet=(126, 39, 53), jade=(68, 155, 105), pearl=(239, 229, 204),
    leather=(49, 36, 30), edge=(87, 63, 47), sole=(35, 29, 27),
    shoe=(61, 45, 36), gloss=(99, 67, 47), twine=(114, 87, 60),
    dark=(24, 36, 52), seam=(43, 56, 71), silver=(186, 193, 194),
    face=(27, 56, 62), index=(213, 226, 223), tuck=(57, 84, 85),
)


def _bounds(points):
    low, high = np.min(points, 0), np.max(points, 0)
    return (low + high) / 2, (high - low) / 2


def _atlas(trunk, coat, figure):
    new = Image.new("RGB", (coat.width, coat.height + 392))
    new.paste(coat)
    for part in trunk:
        uv = part["uv"]
        pos = uv[:, 1] * coat.height
        # Some neck islands already refer to the subsequent face atlas.
        uv[:, 1] = (pos + (pos > coat.height) * (new.height - coat.height)) / new.height
    palette = {}
    for i, (key, rgb) in enumerate(COLORS.items()):
        x, y = (i % 18) * 24, coat.height + 8 + (i // 18) * 24
        new.paste(rgb, (x, y, x + 24, y + 24))
        palette[key] = (x + 12, y + 12)
    if figure in DRESS:
        # Project separately from the front and rear. Broad light gradients
        # survive, while the new satin weave and colours define the fabric.
        base = np.array(DRESS[figure], dtype=float)
        for i, bounds in enumerate(((300, 251, 554, 560), (954, 297, 1084, 456))):
            x0, y0, x1, y1 = bounds
            crop = coat.crop((int(x0 * coat.width / 1171), int(y0 * coat.height / 999),
                              int(x1 * coat.width / 1171), int(y1 * coat.height / 999)))
            projected = crop.resize((256, 320)).convert("L").filter(ImageFilter.GaussianBlur(14))
            shade = np.asarray(projected, dtype=float)
            shade = np.clip((shade / np.median(shade) - 1) * .58, -.18, .24)
            v, u = np.mgrid[:320, :256]
            folds = .093 * np.sin(u / 26 + .005 * v) + .052 * np.cos(u / 9 - v / 55)
            weave = .025 * np.cos((u + v) * np.pi * .67) + .017 * np.cos((2*u-v) * np.pi * .56)
            cloth = np.clip(base * (1 + shade + folds + weave)[..., None], 0, 255)
            tile = np.pad(cloth.astype("uint8"), ((8, 8), (8, 8), (0, 0)), mode="edge")
            x, y = i * 272, coat.height + 56
            new.paste(Image.fromarray(tile), (x, y))
            palette["fabric" + str(i)] = (x + 8, y + 8)
    return new, _Mesh(new.size, palette)


def _fixed(part, mesh, name):
    part["uv"][:] = np.array(mesh.palette[name]) / mesh.size


def _skin(part, index):
    return lambda p: part["weights"][index]


def _nearest_skin(part):
    positions = part["positions"]
    return lambda p: part["weights"][np.argmin(np.sum((positions - p)**2, axis=1))]


def _spine(p):
    return _chain(p[1], ["Hips", "Spine", "Spine2", "Chest", "Neck"],
                  [(.915, 1.09), (1.09, 1.20), (1.2, 1.32), (1.415, 1.505)])


def _oval_ring(part, n, row, rows):
    half = n // 2 + 1
    first = row * half
    reverse = rows * half + first
    return np.vstack((part["positions"][first:first + half - 1],
                      part["positions"][reverse:reverse + half - 1]))


def _ring_band(mesh, ring, offsets, material, weight):
    center = np.mean(ring, 0)
    def place(row, u, v):
        phase = math.atan2(u, v)
        j = int(round((phase % (2*math.pi)) * len(ring) / (2*math.pi))) % len(ring)
        radial, height, tone = row
        p = ring[(j + len(ring)//4) % len(ring)].copy()
        p[[0, 2]] = center[[0, 2]] + (p - center)[[0, 2]] * radial
        p[1] += height
        return p, u, v, tone
    mesh.loft(offsets, len(ring), place, material, weight, cap=False)


def _bead(mesh, location, radii, material, weight, sides=12):
    x, y, z = location
    rx, ry, rz = radii
    rows = [(y + ry*t, x, z, rx*r, rz*r, 0., c) for t, r, c in
            [(-1., .12, .5), (-.66, .74, .76), (0., 1., .95), (.66, .74, 1.), (1., .12, .88)]]
    mesh.oval(rows, material, weight, sides)


def _patch(mesh, rows, material, weight, shade=1.):
    points = np.asarray(rows, dtype=float)
    width = points.shape[1]
    positions = points.reshape(-1, 3)
    n = len(positions)
    front = [(a, a+1, a+width) for y in range(len(rows)-1) for x in range(width-1)
             for k in [y*width+x] for a in [k]]
    front += [(a+1, a+width+1, a+width) for y in range(len(rows)-1) for x in range(width-1)
              for a in [y*width+x]]
    # Both faces retain their own normals for the open, turned collar.
    mesh.parts.append(dict(
        positions=np.vstack((positions, positions)),
        uv=np.tile(np.asarray(mesh.palette[material]) / mesh.size, (2*n, 1)),
        colors=np.vstack((np.full((n, 3), shade), np.full((n, 3), shade*.69))),
        weights=[weight(p) for p in positions] * 2,
        faces=np.vstack((front, np.asarray(front)[:, ::-1] + n)),
    ))


def _dress_body(trunk, mesh):
    for i in (*range(15), 20):
        points = trunk[i]["positions"]
        x, y, z = points.T
        side = np.clip(x / .18, -1, 1)
        hem = 1 - np.clip((y - .725) / .24, 0, 1)
        # Fluid above-knee skirt with a longer point on the right hip.
        y += hem * (.035 + .047*side - .011*np.cos(8*side))
        x *= 1 - .070*hem
        z *= 1 - .025*hem
        neckline = np.interp(y, [1.25, 1.28, 1.33, 1.395, 1.44], [0, .07, .37, 1, 0])
        front = _ramp_array(z, -.022, .024)
        fall = front*(-.046 + .05*side + .023*side*side) + (1-front)*(-.065 + .030*side)
        y += fall * neckline
        trunk[i]["weld"] = "dress"      # полосы лофта светятся как одна поверхность
        if i in (13, 14):
            continue
        for layer in range(2):
            section = slice(layer*42, (layer+1)*42)
            angle = np.tile(np.arange(21) / 20, 2)
            u0, v0 = mesh.palette["fabric" + str(layer)]
            uv = np.column_stack((u0 + 255*angle,
                                  v0 + 319*np.clip((1.447-y[section])/.755, 0, 1)))
            trunk[i]["uv"][section] = uv / mesh.size
            light = .94 + .07*np.sin(np.pi*angle) if layer == 0 else .92 + .06*np.sin(np.pi*angle)
            trunk[i]["colors"][section] = np.clip(trunk[i]["colors"][section] * light[:, None], 0, 1)

    hem = _oval_ring(trunk[0], 40, 0, 2)
    neck = _oval_ring(trunk[12], 40, 1, 2)
    belt = _oval_ring(trunk[5], 40, 1, 2)
    _ring_band(mesh, hem, [(1.002, -.001,.7),(1.019,.003,.94),(1.019,.007,1),(1.002,.011,.7)],
               "brass", _nearest_skin(trunk[0]))
    _ring_band(mesh, neck, [(1.002,-.011,.72),(1.012,-.007,1),(1.012,-.003,1),(1.002,.001,.7)],
               "gold", _nearest_skin(trunk[12]))
    _ring_band(mesh, belt, [(1.,-.010,.65),(1.025,-.007,.94),(1.025,.004,1),(1.,.007,.7)],
               "tuck", _spine)
    _ring_band(mesh, belt, [(1.025,-.004,.7),(1.032,-.002,.96),(1.032,.001,1),(1.025,.003,.7)],
               "brass", _spine)

    # Both straps follow the actual fitted shoulder surface. Derive every
    # cross-section from its adjacent ring, including the top of the yoke.
    for sign in (-1, 1):
        steps = sign*.114+np.array([-.011,-.004,.004,.011])
        def station(index, back, dy, dz):
            start = 63 if back else 21
            points = trunk[index]["positions"][start:start+21]
            points = points[np.argsort(points[:,0])]
            return np.column_stack((steps, np.interp(steps,points[:,0],points[:,1])+dy,
                                    np.interp(steps,points[:,0],points[:,2])+dz))

        yoke = trunk[15]["positions"]
        edge = [yoke[i*21:(i+1)*21] for i in (0, 1)]
        outer = np.array([row[np.argmax(sign*row[:,0])] for row in edge])
        ax = abs(outer[::-1,0])
        crown = np.column_stack((steps, np.interp(abs(steps),ax,outer[::-1,1])+.003,
                                 np.interp(abs(steps),ax,outer[::-1,2])))
        strap = [station(12,False,-.010,.002), station(13,False,.001,.003),
                 station(14,False,.003,.002), crown, station(14,True,.003,-.002),
                 station(13,True,.001,-.003), station(12,True,-.010,-.002)]
        _patch(mesh, strap, "tuck", _spine)
        trim(mesh, [row[0] for row in strap], .0012, "brass", _spine)
        trim(mesh, [row[-1] for row in strap], .0012, "brass", _spine)


def _ramp_array(x, lo, hi):
    t = np.clip((x-lo)/(hi-lo), 0, 1)
    return t*t*(3-2*t)


def _bracelet(mesh, arm, sign, x, width, lift, material):
    points = arm["positions"]
    rings = np.unique(points[:, 0])
    x = rings[np.argmin(abs(rings-x))]
    center, radius = _bounds(points[abs(points[:, 0]-x) < .0001])
    ry, rz = radius[1:] + lift
    weights = _nearest_skin(arm)
    def cross(row, u, v):
        dx, scale, tone = row
        return (x+dx, center[1]+sign*ry*u*scale, center[2]+rz*v*scale), u, v, tone
    rows = [(-width/2,.94,.69),(-width*.39,1,.89),(width*.39,1,1),(width/2,.94,.79)]
    mesh.loft(rows, 24, cross, material, weights, cap=False)
    return center, radius, weights


def _sandal(mesh, parts, side):
    sole, heel, foot, *old_straps = parts
    _fixed(sole, mesh, "leather")
    _fixed(heel, mesh, "brass")
    cx = (foot["positions"][:,0].min() + foot["positions"][:,0].max()) / 2
    pad = heel["positions"]
    pad[:, 0] = cx + (pad[:, 0] - cx)*(1.13-.20*pad[:, 1]/.08)
    weights = lambda p: _mix("Boot"+side, "Toe"+side, _ramp(p[2], .065, .154))
    toe_strap = old_straps[1]
    _fixed(toe_strap, mesh, "tuck")
    toe = toe_strap["positions"]
    toe[:,2] += .185*(toe[:,0]-cx)
    strap = old_straps[-1]
    _fixed(strap, mesh, "tuck")
    for offset in (-.015, .015):
        trim(mesh, [(cx-.032,.044,.116+offset), (cx-.024,.059,.113+offset),
                    (cx-.009,.064,.105+offset), (cx+.011,.063,.094+offset),
                    (cx+.028,.049,.075+offset), (cx+.039,.031,.068+offset)],
             .0035, "gold", weights)
    outer = -1 if side == ".R" else 1
    mesh.box((cx+.035*outer,.147,.010), (.011,.016,.018), "brass", weights)
    mesh.box((cx+.041*outer,.147,.011), (.005,.008,.010), "leather", weights)
    _bead(mesh, (cx+.043*outer,.147,.011), (.003,.002,.003), "gold", weights, 8)
    return [sole, heel, foot, toe_strap, strap]


def _woman(trunk, mesh):
    _dress_body(trunk, mesh)
    left = _sandal(mesh, trunk[29:36], ".L")
    right = _sandal(mesh, trunk[44:51], ".R")
    extras = trunk[51:]
    if len(extras) >= 3 and [len(t["positions"]) for t in extras[-3:]] == [54,54,58]:
        extras = extras[:-3]
    trunk[:] = trunk[:29] + left + trunk[36:44] + right + extras
    for sign in (-1, 1):
        head = lambda p: {"Head":1.}
        x = sign*.078
        trim(mesh, [(x,1.579,.017), (x+sign*.003,1.560,.022), (x+sign*.004,1.541,.025)],
             .00155, "gold", head)
        _bead(mesh, (x+sign*.004,1.533,.025), (.006,.010,.005), "jade", head, 10)
    center, radius, weight = _bracelet(mesh, trunk[21], 1, .605, .013, .004, "brass")
    for x in (center[0]-.005, center[0]+.005):
        _bracelet(mesh, trunk[21], 1, x, .003, .0057, "gold")
    _bead(mesh, (center[0],center[1]+radius[1]+.007,center[2]),
          (.0055,.0035,.007), "jade", weight, 10)
    # A separate polished clasp on the fitted waist band.
    ring = _oval_ring(trunk[5], 40, 1, 2)
    p = ring[np.argmax(ring[:, 2])].copy()
    p[2] *= 1.042
    _bead(mesh, p, (.016,.011,.0055), "brass", _spine)
    p[2] += .005
    _bead(mesh, p, (.011,.007,.0035), "jade", _spine)


def _front_surface(part, y, x, n=24, rows=13):
    rings = np.array([_oval_ring(part, n, i, rows)[:n//2+1] for i in range(rows)])
    z = [np.interp(x, r[:, 0], r[:, 2]) for r in rings]
    return np.interp(y, np.mean(rings[:, :, 1], 1), z)


def _collar(mesh, torso, throat, cloth_rgb):
    # Cloth swatches come from the shoulder area rather than the opening.
    name = "collar"
    mesh.palette[name] = mesh.palette["shirt"]
    neck = _oval_ring(throat, 24, 4, 11)
    # Raised folded collar stand. The front break leaves the shirt open.
    band = []
    for q in np.vstack((neck[11:], neck[:1])):
        p = q.copy()
        p[[0,2]] *= 1.075
        band.append([p+[0,-.021,0], p+[0,-.009,0], p+[0,-.003,0]])
    _patch(mesh, band, name, _spine, .94)
    for s in (-1,1):
        pattern = []
        for inner, outer in [((.047,1.489),(.072,1.486)), ((.048,1.465),(.097,1.459)),
                             ((.059,1.441),(.101,1.424)), ((.078,1.419),(.092,1.393))]:
            row = []
            for t in (0,.35,.72,1):
                x,y = np.array(inner)*(1-t) + np.array(outer)*t
                z = _front_surface(torso, y, s*x)
                row.append([s*x,y,z+.004+.010*math.sin(math.pi*t)])
            pattern.append(row)
        _patch(mesh, pattern, name, _spine)
    for y in (1.305, 1.216, 1.135, 1.057):
        x = .007
        z = _front_surface(torso, y, x)
        _bead(mesh, (x, y, z+.003), (.0043,.0043,.0023), "pearl", _spine, 10)


def _shoemaker(mesh, sole, upper, side):
    _fixed(sole, mesh, "sole")
    _fixed(upper, mesh, "shoe")
    center, ext = _bounds(upper["positions"])
    x = center[0]
    shoe = _nearest_skin(upper)
    # Welt stitching and lightly rounded cap on a loafer last.
    ring = _oval_ring(upper, 20, 0, 6)
    _ring_band(mesh, ring, [(1,.001,.6),(1.031,.0025,.93),(1.028,.005,1),(1,.006,.72)],
               "edge", shoe)
    toe = _oval_ring(upper, 20, 2, 6)
    order = toe[np.argsort(toe[:,0])]
    path = []
    for t in np.linspace(-.88,.88,15):
        xx = x+t*ext[0]
        candidates = order[abs(order[:,0]-xx) < .019]
        if len(candidates):
            p = candidates[np.argmax(candidates[:,2])]
            path.append((xx,p[1]+.002,p[2]+.002))
    if len(path) > 2:
        trim(mesh, path, .0012, "twine", shoe)
    foot_center = np.mean(toe, 0)
    z = foot_center[2]+.026
    y = .102
    mesh.box((x,y,z), (.092,.008,.025), "edge", shoe)
    for dx in (-.021,.021):
        mesh.box((x+dx,y+.004,z-.001), (.018,.005,.023), "brass", shoe)
    mesh.box((x,y+.009,z), (.042,.005,.007), "brass", shoe)


def _man(trunk, mesh, coat, figure):
    shirt = trunk[0]
    # Projected front and back cloth stay on the source. The early folded
    # collar pieces use a separate clean pixel swatch in the additions.
    uv = shirt["uv"][11*13+9]
    p = np.rint(uv * coat.size).astype(int)
    rgb = np.asarray(coat.getpixel(tuple(p)), dtype=float)
    tint = np.asarray(SHIRT_TINT[figure])
    where = (471, coat.height - 274)
    rgb = tuple(np.clip(np.rint(rgb*np.sqrt(tint)), 0, 255).astype(int))
    coat.paste(rgb, (where[0]-8,where[1]-8,where[0]+8,where[1]+8))
    mesh.palette["shirt"] = where
    for i in (0, 2, 13):
        trunk[i]["colors"] *= tint
    _collar(mesh, shirt, trunk[1], rgb)
    for side, start in ((".L",2),(".R",13)):
        sleeve = trunk[start]
        skin = trunk[start+1]
        sign = 1 if side == ".L" else -1
        # Stay in the cuff's shaped local cross-section rather than the
        # centre of the arm: a separate 3D rolled seam with linen stitches.
        cuff = _oval_ring(sleeve, 16, 8, 10)
        ring_center, radii = _bounds(cuff)
        transitions = ((-.006,.99,.92),(-.004,1.035,1),(.004,1.035,1),(.005,.99,.84))
        def cross(row,u,v):
            dx,k,c = row
            return (ring_center[0]+sign*dx,ring_center[1]+radii[1]*k*u*sign,
                    ring_center[2]+radii[2]*k*v),u,v,c
        mesh.loft(transitions, 20, cross, "shirt", _nearest_skin(sleeve), cap=False)
        trousers = trunk[start+8]
        trousers["colors"] *= np.array([.78,.85,.98])
        _shoemaker(mesh, trunk[start+9], trunk[start+10], side)
        if side == ".L":
            c, r, weights = _bracelet(mesh, skin, 1, .664, .024, .006, "leather")
            x, y, z = c[0], c[1]+r[1]+.008, c[2]
            _bead(mesh, (x,y,z), (.022,.008,.023), "silver", weights, 20)
            _bead(mesh, (x,y+.006,z), (.018,.003,.019), "face", weights, 24)
            for j in range(12):
                a = j * math.pi/6
                _bead(mesh, (x+.014*math.sin(a),y+.009,z+.014*math.cos(a)),
                      (.0016,.0010,.0016), "index", weights, 6)
            trim(mesh, [(x-.006,y+.010,z-.003),(x,y+.010,z),(x+.003,y+.010,z+.010)],
                 .0011, "silver", weights)
    # Shift the leather waist above the trouser seam. All pieces follow the hips.
    belt = _oval_ring(shirt, 24, 0, 13)
    h = lambda p: {"Hips":1.}
    _ring_band(mesh, belt, [(1.018,.003,.60),(1.046,.007,.94),(1.046,.035,1),(1.019,.040,.72)],
               "leather", h)
    ox, _, oz = belt[np.argmax(belt[:,2])]
    y = np.mean(belt[:,1])+.021
    z = oz*1.055+.003
    for dx in (-.023,.023):
        mesh.box((ox+dx,y,z), (.005,.031,.007), "silver", h)
    for dy in (-.014,.014):
        mesh.box((ox,y+dy,z), (.044,.005,.007), "silver", h)
    mesh.box((ox+.010,y,z+.002), (.024,.003,.006), "silver", h)
    for dx in (-.052,-.081,.053,.082):
        mesh.box((ox+dx,y,z-.002-.30*abs(dx)), (.009,.041,.011), "dark", h)


def dress(trunk, coat, figure):
    """Fit costume in bind space, append skinned details, return the RGB atlas."""
    if figure not in DRESS and figure not in SHIRT_TINT:
        raise ValueError(f"Unknown studio figure {figure}")
    tailored, mesh = _atlas(trunk, coat, figure)
    if figure in DRESS:
        _woman(trunk, mesh)
    else:
        _man(trunk, mesh, tailored, figure)
    trunk.extend(mesh.parts)
    return tailored
