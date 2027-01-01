"""Build a skinned body from an upright, tightly framed costume sheet.

The measured projection stays separate from the fixed metre rig. Front and back
UV islands use independent registrations. No scene transforms are baked in.
"""
import math
from dataclasses import dataclass

import numpy as np
from PIL import Image


def _ramp(x, lo, hi):
    t = max(0., min(1., (x - lo) / (hi - lo)))
    return t * t * (3 - 2*t)


def _mix(a, b, t):
    return {k: v for k, v in ((a, 1-t), (b, t)) if v > 0}


def _chain(x, names, centers):
    for i, (lo, hi) in enumerate(centers):
        if x < hi:
            return _mix(names[i], names[i+1], _ramp(x, lo, hi))
    return {names[-1]: 1.}


@dataclass
class _View:
    box: tuple
    atlas_x: int
    rows: dict
    sign: int
    crop: np.ndarray

    def __post_init__(self):
        x, y, r, b = self.box
        self.h = b-y
        self.cx = self.rows.get('axis', (x+r)/2)
        # Fit this view independently. Specified landmarks override estimates.
        for name, frac in dict(neck=.17, shoulder=.222, hem=.445, crotch=.563,
                               knee=.738, ankle=.94).items():
            self.rows.setdefault(name, y+frac*self.h)
        cuts = [self.rows[n] for n in ('neck','hem','crotch','knee','ankle')]
        if not (y < cuts[0] < cuts[1] < cuts[2] < cuts[3] < cuts[4] < b):
            raise ValueError('Expected neck < hem < crotch < knee < ankle inside view')
        if not x < self.cx < r:
            raise ValueError('axis must be inside view')
        corner = self.crop[:max(3, self.h//12), :max(3, (r-x)//8)]
        self.bg = np.median(corner, (0,1)).astype('float32')
        self.lines = {}
        self.samples = []

    def extent(self, row, anchor, fallback):
        """Width of the foreground run containing the anchor, in sheet px."""
        x,y,r,b = self.box
        c = min(r-x-1, max(0, round(anchor-x)))
        j = min(b-y-1, max(0, round(row-y)))
        # Both legs use the same rows. Keep only their 1-D masks and never
        # allocate a floating-point buffer for an entire high-res panel.
        if j not in self.lines:
            band = self.crop[max(0,j-2):j+3]
            foreground = np.max(np.abs(band-self.bg), axis=2) > 17
            self.lines[j] = foreground.mean(axis=0) > .5
        line = self.lines[j]
        left = np.flatnonzero(~line[:c])
        right = np.flatnonzero(~line[c:])
        a = (left[-1]+1 if left.size else 0)+x
        z = (c+right[0] if right.size else r-x)+x
        used = .58*fallback < z-a < 1.18*fallback
        self.samples.append(dict(row=round(row), edges=[int(a),int(z)], used=bool(used)))
        if not used:
            return anchor, fallback/2
        return (a+z)/2, (z-a)/2

    def uv(self, x, y):
        a,b,c,d = self.box
        return (min(c-1,max(a,x))-a+self.atlas_x+.5, min(d-1,max(b,y))-b+8.5)


def _pack(image, spec, skin, back_image=None):
    # Pad all boundaries; no mip/filter bleed from unrelated sheet panels.
    if image.mode != 'RGB':
        image = image.convert('RGB')
    rgb = np.asarray(image)
    views, panels, extras = [], [], {}
    w, h = 8, 8
    for key in ('front','back','patch','boot'):
        if key not in spec:
            continue
        a,b,c,d = box = tuple(map(int, spec[key]))
        source = np.asarray(back_image) if key=='back' and back_image is not None else rgb
        if not (0 <= a < c <= source.shape[1] and 0 <= b < d <= source.shape[0]):
            raise ValueError('Invalid '+key+' crop')
        panel = source[b:d,a:c]
        panels.append((w, panel))
        if key in ('front','back'):
            rows = dict(spec.get('rows', {}).get(key, {}))
            views.append(_View(box, w, rows, 1 if key=='front' else -1, panel))
        else:
            extras[key] = (w+.5, 8.5, c-a-1, d-b-1)
        w += c-a+16
        h = max(h,d-b+16)
    if 'front' not in spec:
        raise ValueError('Missing front view')
    w = max(w,192)  # six colour cells, even on a very small source sheet
    atlas = np.zeros((h+32,w,3),np.uint8)
    for u, panel in panels:
        ph,pw = panel.shape[:2]
        atlas[:ph+16,u-8:u+pw+8] = np.pad(panel, ((8,8),(8,8),(0,0)),mode='edge')
    if spec.get('gear') == 'patrol':
        # Preserve the microphone for detail UVs. Replace the projected cord
        # below it with adjacent cloth where the new 3-D lead will run.
        view = views[0]
        left,top = view.box[:2]
        hem = view.rows['hem']
        axis = view.atlas_x + view.cx - left
        for y in range(max(0,round(hem-.244*view.h)), min(view.box[3],round(hem-.045*view.h))):
            t = (y-hem)/view.h
            x = axis+view.h*np.interp(t,[-.244,-.194,-.147,-.045],[.083,.091,.101,.111])
            band = max(2,round(view.h*(.005 if t<-.186 else .01)))
            a,b = round(x)-band,round(x)+band
            if a-band > view.atlas_x and b < view.atlas_x+view.box[2]-left:
                row = atlas[y-top+8]
                # Borrow the corresponding fold on the opposite side rather
                # than stretching a horizontal strip of the badge or pocket.
                a = max(a,round(axis+.083*view.h))
                b = max(a,round(axis+.116*view.h))
                if b < view.atlas_x+view.box[2]-left:
                    limit = np.interp(t,[-.244,-.176,-.162,-.045],[.091,.091,.070,.067])
                    donor = np.rint(axis-limit*view.h-(np.arange(a,b)-a)*.29).astype(int)
                    donor = donor.clip(view.atlas_x,view.atlas_x+view.box[2]-left-1)
                    row[a:b] = row[donor]
    colors = dict(skin=skin, leather=(34,30,27), metal=(179,171,158), ink=(15,15,17),
                  gold=(222,173,88), rubber=(26,24,23))
    for i,(name,color) in enumerate(colors.items()):
        atlas[h:,i*32:i*32+32] = color
        extras[name] = (i*32+16,h+16)
    size = (w,h+32)
    out = Image.fromarray(atlas)
    out.thumbnail((2048,2048),Image.Resampling.LANCZOS)
    return views, extras, size, out


class _Mesh:
    """Sweep ordered cross sections. Split UVs at projection boundaries."""
    def __init__(self, size, palette):
        self.size = size
        self.palette = palette
        self.parts = []

    def loft(self, rings, n, placement, tex, weights, cap=True):
        pos, uv, col, skin, faces = [], [], [], [], []
        def vertex(item, front, shade=1.):
            p,s,t,c,w = item
            pos.append(p)
            u,v = self.palette[tex] if isinstance(tex,str) else tex(s,t,front,p)
            uv.append((u/self.size[0], v/self.size[1]))
            col.append([max(.03,min(1.,c*shade))]*3)
            skin.append(w)
            return len(pos)-1

        grid = []
        for ri,row in enumerate(rings):
            layer = []
            for i in range(n):
                phase = 2*math.pi*i/n
                u,v = math.sin(phase),math.cos(phase)
                p,s,t,c = placement(row,u,v)
                layer.append((p,s,t,c,weights(p)))
            grid.append(layer)
        for front,start in ((True,-n//4),(False,n//4)):
            prev = []
            for layer in grid:
                curr = [vertex(layer[i%n], front) for i in range(start,start+n//2+1)]
                for i in range(len(prev)-1):
                    faces.extend([(prev[i],prev[i+1],curr[i]),
                                  (curr[i],prev[i+1],curr[i+1])])
                prev = curr
        if cap:
            for layer,top in ((grid[0],False),(grid[-1],True)):
                center = np.mean([e[0] for e in layer],0)
                cap_item = (center,0,layer[0][2],.74,weights(center))
                k = vertex(cap_item,True)
                edge = [vertex(item,True,.75) for item in layer]
                for i,a in enumerate(edge):
                    b = edge[(i+1)%n]
                    faces.append((k,a,b) if top else (k,b,a))
        self.parts.append(dict(positions=np.array(pos),uv=np.array(uv),
                               colors=np.array(col),weights=skin,faces=np.array(faces)))

    def oval(self, rings, tex, weights, n=16, power=1.):
        def place(r,u,v):
            y,x,z,rx,rz,t,c = r
            a = math.copysign(abs(u)**power,u)
            b = math.copysign(abs(v)**power,v)
            return (x+rx*a,y,z+rz*b),a,t,c*(.81+.17*abs(v)-.085*u)
        self.loft(rings,n,place,tex,weights)

    def box(self, xyz, dims, tex, weights, tone=1.):
        x,y,z = xyz
        w,h,d = dims
        e = min(h*.16, .006)
        rows = [(y+dy,x,z,w*s/2,d*s/2,.5-dy/h,tone*f)
                for dy,s,f in [(-h/2,.86,.57),(-h/2+e,1,.86),(h/2-e,1,1),(h/2,.88,.91)]]
        self.oval(rows,tex,weights,12,.29)


def build_body(image, spec, rest, skin, *, side_sections=None, back_image=None):
    """Return mesh parts, RGB atlas and serializable fit diagnostics."""
    for key, values in dict(sleeves=('long','short'), pants=('long','short'),
                            pose=('T','A'), gear=('none','patrol')).items():
        if spec.get(key,values[0]) not in values:
            raise ValueError(f'Unknown {key}, expected one of {values}')
    if spec.get('cut','standard') not in ('standard','dress'):
        raise ValueError('Unknown body.cut')
    if spec.get('cut')=='dress':
        from pair_fitted import build_fitted
        return build_fitted(image,spec,rest,skin)
    views, palette, size, atlas = _pack(image,spec,skin,back_image)
    front = views[0]
    build = float(spec.get('build',1))
    gear = spec.get('gear','none') == 'patrol'
    short = spec.get('sleeves','long') == 'short'
    shorts = spec.get('pants','long') == 'short'
    tpose = spec.get('pose','T') == 'T'
    if not .75 <= build <= 1.3:
        raise ValueError('build must be in [0.75,1.30]')
    mesh = _Mesh(size,palette)
    def view(f):
        return front if f else views[-1]

    def spine(p):
        return _chain(p[1],['Hips','Spine','Spine2','Chest'],
                      [(.92,1.09),(1.09,1.20),(1.20,1.31)])

    def neck(p):
        return _chain(p[1],['Chest','Neck','Head'],[(1.41,1.49),(1.49,1.575)])

    def hips(p):
        return {'Hips':1.}

    # One continuous profile for the shirt and trousers. Fade back to the
    # original neck and shoe geometry at the ends of the measured region.
    if side_sections:
        knots = sorted((s['at'], s['scale']) for s in side_sections.values())
        heights, factors = zip((.17, 1.), *knots, (.91, 1.))

    def depth(y):
        return np.interp(1-y/1.769, heights, factors) if side_sections else 1.

    chest_fits = []
    for v in views:
        r = v.rows
        cuts = []
        for t,f in ((.49,.235),(.71,.216),(.89,.204)):
            center,radius = v.extent(r['neck']+(r['hem']-r['neck'])*t,v.cx,v.h*f)
            cuts.append(radius/v.h)
        chest_fits.append(cuts)
    chest,waist,hem = np.clip(np.mean(chest_fits,0),.089,.129)*1.765*build
    waist = min(chest,waist)
    def shirt(u,t,f,p):
        v = view(f)
        r = v.rows
        if v.sign<0 and gear:
            # Relaxed arms occlude the rear underarm seam on the second view.
            radius = np.interp(t,[0,.13,.32,.49,.71,.89,1],
                               [.051,.095,.090,.083,.079,.087,.09])
        else:
            radius = np.interp(t,[0,.13,.32,.49,.71,.89,1],
                               [.051,.109,.124,*chest_fits[0],.10])
        if gear and v.sign>0:
            # The folded leaves replace their flat projections. Keep the
            # textured collar in the occluded region below the new fold.
            radius += (1-abs(u)**2)*np.interp(t,[0,.035,.071,.146,.22],[0,.054,.05,.024,0])
        if gear and v.sign<0:
            t = max(t,.115-.038*abs(u))
        return v.uv(v.cx+v.sign*v.h*radius*.933*u, r['neck']+(r['hem']-r['neck'])*t)

    # Lumbar hollow, ribcage, shoulder yoke and tucked-in folds.
    trunk = [(.944,hem*.92,.104,-.003,1.02,.77),(.989,hem*.97,.112,0,.978,.92),
             (1.014,hem*1.03,.119,.001,.925,1.),(1.036,hem*.99,.116,0,.883,.9),
             (1.093,waist*.99,.115,.002,.74,.99),(1.177,chest*.97,.121,.002,.55,.98),
             (1.277,chest*1.025,.134,.005,.356,.99),(1.339,chest*1.04,.13,.002,.24,1.),
             (1.388,chest*1.012,.114,-.004,.146,1.),(1.427,chest*.87,.097,-.006,.071,.98),
             (1.447,.142*build,.085,-.005,.035,.96),(1.466,.099*build,.074,-.005,.008,.96),
             (1.478,.054*build,.057,-.005,.002,.78)]
    def torso(r,u,v):
        y,rx,rz,z,t,c = r
        fold = .004*math.sin(17*u+47*y)*max(0,1-abs(y-1.03)*9)
        return (u*rx,y,z+(rz*build+fold)*v*depth(y)),u,t,c*(.78+.22*abs(v)-.086*u)
    mesh.loft(trunk,24,torso,shirt,spine)
    def throat(row,u,v):
        y,z,w,d,shade = row
        ridge = math.exp(-((abs(u)-.53)/.21)**2)*max(0.,v)
        tendon = .003*ridge if 1.435<y<1.518 else 0.
        c = shade*(.94-.105*u-.12*abs(u)+.12*ridge)
        return (u*w*build,y,z+(d+tendon)*v*build),u,y,c

    def neck_uv(u,y,f,p):
        # Small clean swatch below the jaw. The angle, hue and shading at the
        # neck stay tied to the costume sheet even when the head is replaced.
        x = front.cx+u*front.h*.022
        t = np.interp(y,[1.425,1.46,1.50,1.538],[.015,.009,-.001,-.006])
        return front.uv(x, front.rows['neck']+front.h*t)
    mesh.loft([(1.411,.021,.039,.073,.91),(1.426,.02,.049,.076,.99),
               (1.448,.009,.067,.073,1.),(1.472,-.003,.066,.064,1.),
               (1.49,-.003,.061,.059,.92),(1.508,.002,.058,.054,.82),
               (1.524,.007,.055,.05,.74),(1.537,.012,.051,.044,.69),
               (1.55,.017,.046,.041,.66),(1.561,.019,.041,.037,.67),
               (1.572,.023,.034,.032,.68)],
              24,throat,neck_uv if gear else 'skin',neck)

    def flesh(u,t,f,p):
        # The right and left forearms on the sheet have distinct light.
        x = abs(p[0])
        side = 1 if p[0]>0 else -1
        offset = np.interp(x,[.37,.48,.54,.62,.704,.764,.9],[.25,.263,.281,.323,.359,.298,.347])
        radius = np.interp(x,[.37,.481,.54,.63,.71,.762,.9],[.015,.021,.021,.014,.009,.016,.01])
        return front.uv(front.cx+side*front.h*offset, front.rows['shoulder']-side*u*radius*front.h)
    skin_tex = flesh if gear and tpose else 'skin'

    # Source rectangle relative to the measured central axis and hem.
    def detail(x0,y0,x1,y1):
        def uv(u,t,f,p):
            return front.uv(front.cx+(x0+(x1-x0)*(.5+.5*u))*front.h,
                            front.rows['hem']+(y0+(y1-y0)*t)*front.h)
        return uv

    def panel(key):
        x,y,w,h = palette[key]
        return lambda u,t,f,p: (x+(.5+.5*u)*w,y+max(0,min(t,1))*h)

    if gear:
        _patrol(mesh,detail,spine,hips,build)

    for side,s in (('.L',1),('.R',-1)):
        def joint(name):
            return rest[name+side]
        arm,fore,hand = [abs(joint(k)[0]) for k in ('Arm','Forearm','Hand')]
        ay,az = joint('Arm')[1:]
        def arm_weights(p):
            x = abs(p[0])
            return _chain(x,[k+side for k in ('Clavicle','Arm','Forearm','Hand')],
                          [(arm-.056,arm+.058),(fore-.053,fore+.056),(hand-.034,hand+.027)])
        def sleeve(u,t,f,p):
            v = front
            r = v.rows
            if tpose:
                width = (r.get('cuff',v.cx+.236*v.h) if short else r.get('wrist',v.cx+.385*v.h))-v.cx
                x = v.cx+s*(.114*v.h+(width-.114*v.h)*t*.957)
                y = r['shoulder']+(.006-s*u*(.033 if not short and t>.7 else .038))*v.h
            else:
                y = r['shoulder']+t*(r.get('cuff' if short else 'wrist',v.box[1]+v.h*(.329 if short else .48))-r['shoulder'])
                x = v.cx+s*v.h*(.131+(.04 if short else .094)*t)-u*.031*v.h
            return v.uv(x,y)

        def limb(row,u,v):
            x,ry,rz,dy,t,c = row
            return (s*x,ay+dy-s*u*ry*build,az+v*rz*build),u,t,c*(.85-.22*u*s+.075*v)
        cloth = [(.139,.039,.054,-.006,0,.73),(.171,.055,.077,-.012,.01,.91),
                 (.188,.066,.089,-.014,.02,.95),(.22,.079,.091,-.011,.112,1),
                 (.266,.081,.085,-.009,.31,.98),
                 (.341,.074,.074,-.009,.62,.94)]
        if short:
            cloth += [(.371,.074,.076,-.011,.795,.96),(.374,.08,.08,-.011,.806,.83),
                      (.41,.08,.079,-.011,.987,1),(.414,.077,.078,-.011,.99,.85)]
        else:
            cloth = [(*row[:4],row[4]*.4,row[5]) for row in cloth]
            cloth += [(.433,.07,.071,-.008,.44,1),(.477,.068,.068,-.006,.55,.94),
                      (.518,.071,.07,-.004,.626,.97),(.634,.053,.057,0,.86,1),
                      (.66,.055,.054,0,.90,.96),(.665,.044,.046,0,.91,.84),(.70,.043,.045,0,.99,1)]
        mesh.loft(cloth,16,limb,sleeve,arm_weights)
        if short:
            mesh.loft([(.376,.052,.051,-.005,0,.6),(.416,.054,.051,-.005,0,.77),
                       (.456,.048,.045,-.003,0,.95),(.48,.046,.044,0,0,.88),
                       (.51,.05,.048,0,0,1.),(.554,.048,.044,.001,0,1.),
                       (.625,.035,.036,.002,0,1.),(.685,.027,.031,0,0,.96),
                       (.724,.024,.032,0,0,.87)],16,limb,skin_tex,arm_weights)
            mesh.parts[-1]['tag'] = ('arm',side)
        if 'patch' in palette:
            def patch(row,u,v):
                x,ry,rz,dy,t,c = row
                a = u*.64
                # Match the actual 16-sided tube, including its flat facets.
                arc = np.arange(5)*math.pi/8
                depth = np.interp(abs(a),np.sin(arc),np.cos(arc))
                return (s*x,ay+dy+ry*build*depth,az+a*rz*build),u,t,c
            _patch(mesh,cloth,patch,panel('patch'),arm_weights,s)
        if gear and s==1:
            mesh.loft([(x,y,z,0,0,c) for x,y,z,c in
                      [(.653,.034,.038,.62),(.657,.038,.042,.95),(.68,.038,.042,1),(.684,.035,.038,.7)]],
                      16,limb,'leather',arm_weights)
            mesh.box((.669,ay+.039*build,az),(.042,.014,.042),'metal',arm_weights)
            mesh.box((.669,ay+.047*build,az),(.034,.007,.034),'ink',arm_weights)
        _hand(mesh,rest,side,s,limb,arm_weights,skin_tex)
        _leg(mesh,views,joint,side,s,build,shorts,spec.get('cargo',False),gear,
             panel('boot') if 'boot' in palette else None,depth)
    report = dict(views=[dict(box=v.box,rows=v.rows,sections=v.samples) for v in views],
                  hidden=['inner sleeves','shoe soles','inner legs','torso depth']
                  + ([] if len(views)>1 else ['back']), texture_size=list(atlas.size),
                  chest_width_m=float(2*chest), waist_width_m=float(2*waist),
                  triangles=sum(len(p['faces']) for p in mesh.parts))
    if side_sections:
        report['hidden'].remove('torso depth')
        report['side_sections']=side_sections
    return mesh.parts,atlas,report

def _hand(mesh,rest,side,s,limb,weights,skin_tex):
    wrist = rest['Hand'+side]
    x = abs(wrist[0])
    mesh.loft([(x+dx,ry,rz,dy,0,c) for dx,ry,rz,dy,c in [
        (-.024,.023,.029,0,.8),(.008,.023,.031,0,.92),(.043,.024,.044,0,1),
        (.075,.019,.045,-.002,.98),(.098,.014,.039,-.002,.82)]],
        12,limb,skin_tex,weights)
    mesh.parts[-1]['tag'] = ('hand',side)
    for finger,length,radius,spread in [
        ('Thumb',.069,.014,.034),('Index',.083,.010,.006),('Middle',.091,.010,.002),
        ('Ring',.083,.0098,-.002),('Little',.065,.0088,-.006)]:
        origin = rest[finger+side]
        def finger_point(row,u,v):
            d,r,c = row
            offset = -d*.014 if finger=='Thumb' else -.013*d*d
            return (origin[0]+s*d*length,origin[1]+offset-s*u*r*radius,
                    origin[2]+spread*d+v*r*radius),u,d,c*(.89-.17*s*u+.05*v)
        def bone(p):
            w = _ramp(abs(p[0])-abs(origin[0]),-.01,.019)
            return _mix('Hand'+side,finger+side,w)
        mesh.loft([(-.17,1,.78),(.12,1.03,.95),(.46,.94,.95),(.54,.89,.77),
                   (.60,.89,.96),(.84,.82,.99),(1.,.48,.95)],8,finger_point,skin_tex,bone)
        mesh.parts[-1]['tag'] = ('hand',side)


def _patch(mesh,cloth,place,texture,weights,s):
    # Curved shoulder patch tracks the sleeve sections, also when the arm drops.
    pos,uv,skin,faces,col = [],[],[],[],[]
    columns = 11
    for t in np.linspace(0,1,12):
        x = .245+.098*t
        row = [np.interp(x,[r[0] for r in cloth],[r[i] for r in cloth]) for i in range(6)]
        row[1] += .0016
        for u in np.linspace(-1,1,columns):
            span = np.interp(t,[0,.18,.52,.80,1],[.43,.73,.82,.55,.15])
            shift = (t-.5)*.72
            p = place(row,u*s*span,0)[0]
            i = len(pos)
            pos.append(p)
            uv.append(np.array(texture(u*span+shift,t,True,p))/mesh.size)
            skin.append(weights(p))
            col.append([1-abs(u)*.15]*3)
            if i>=columns and u>-1:
                faces.extend([(i-columns-1,i-columns,i),(i-columns-1,i,i-1)])
    mesh.parts.append(dict(positions=pos,uv=uv,colors=col,weights=skin,faces=faces))


def _leg(mesh,views,joint,side,s,build,shorts,cargo,gear,boot,depth):
    cx = joint('Leg')[0]
    knee = joint('Shin')[1]
    ankle = joint('Boot')[1]
    toe = joint('Toe')[2]
    def weights(p):
        return _chain(p[1],['Boot'+side,'Shin'+side,'Leg'+side,'Hips'],
                      [(ankle-.025,ankle+.058),(knee-.08,knee+.08),(.775,.934)])
    def shoe_weights(p):
        return _mix('Boot'+side,'Toe'+side,_ramp(p[2],toe-.048,toe+.041))

    sections = {}
    for v in views:
        r = v.rows
        rows = [r['hem']+(r['crotch']-r['hem'])*(.29 if gear else 0),
                r['crotch'],r['knee'],r['ankle']]
        measures = []
        for t,width,offset in [(0,.10,.052),(1,.102,.053),(1.34,.099,.061),
                               (2,.087,.063),(2.5,.085,.067),(2.91,.076,.066)]:
            row = np.interp(t,range(4),rows)
            anchor = v.cx+v.sign*s*offset*v.h
            center,radius = v.extent(row,anchor,v.h*width)
            measures.append((t,center,radius))
        sections[v.sign] = (rows,np.array(measures).T)
    def pants(u,t,f,p):
        v = views[0] if f else views[-1]
        rows,(ts,centers,radii) = sections[v.sign]
        margin = .91 if f else .835
        if t < 1.33 and u*s > .6:
            margin *= np.interp(t,[0,.7,1.34,1.68],[.66,.83,1. if f else .78,1])
        x = np.interp(t,ts,centers)+v.sign*u*margin*np.interp(t,ts,radii)
        return v.uv(x,np.interp(t,range(4),rows))

    if views:
        _,(_,_,radii) = sections[1]
        rad = radii*1.765/views[0].h
    else:
        # Parameter builds use colour cells and the metre rig directly.
        rad = [0,0,.089,.073,.062]
        pants = lambda *args: mesh.palette['pants']
    thigh = np.clip(rad[2],.075,.101)
    shin = np.clip(rad[3],.063,.085)
    cuff = np.clip(rad[-1],.054,.079)
    # Each upper leg grows into one half of the pelvis. A flat medial edge
    # closes the crotch instead of leaving a gap between two cylinders.
    def leg(r,u,v):
        y,w,d,z,t,c = r
        blend = _ramp(y,.751,.865)
        a = s*u
        phi = math.asin(a)
        angle = max(0.,(phi+.92)*math.pi/(math.pi+1.84))
        upper_x = .188*math.sin(angle)-.001
        upper_z = .13*math.copysign(math.cos(angle),v)
        if phi < -.92:
            upper_z *= abs(v)/math.cos(.92)
        x = (cx+w*u*build)*(1-blend)+s*upper_x*build*blend
        zz = z+(d*v*(1-blend)+upper_z*blend)*build*depth(y)
        q = (x-cx)/max(.06,w*build)*(1-blend)+s*(2*upper_x/.188-1)*blend
        return (x,y,zz),q,t,c*(.8+.185*abs(v)-.075*u)

    upper = [(.587,thigh*.95,.097,.004,1.68,.96),
             (.684,thigh*1.02,.107,.001,1.32,1),(.758,.095,.114,-.003,1.05,.96),
             (.791,.096,.117,-.007,.86,.98),(.835,.094,.122,-.007,.61,1),
             (.883,.09,.115,-.005,.33,.99),(.942,.089,.108,0,.02,.79),
             (.971,.085,.104,0,0,.76)]
    lower = [(.098,cuff,.079,.002,2.992,.7),(.115,cuff*1.025,.081,0,2.971,.88),
             (.166,cuff*.98,.078,0,2.85,.84),(.181,cuff*1.06,.087,-.002,2.79,.94),
             (.218,cuff,.078,-.004,2.67,1.),(.311,shin*1.07,.09,-.008,2.43,.96),
             (.417,shin,.082,.001,2.14,.98),(.456,shin*.97,.08,.005,2.03,.93),
             (.478,shin*1.02,.087,.006,1.97,1),(.507,shin*1.01,.083,.003,1.91,.91)]
    if shorts:
        mesh.loft([(.542,thigh,.092,0,1.78,.97),(.552,thigh,.095,0,1.75,.87)]+upper,
                  16,leg,pants,weights)
        mesh.oval([(y,cx,z,r*build,d*build,y,c) for y,r,d,z,c in [
            (.101,.034,.041,0,.65),(.16,.037,.045,0,.81),(.317,.056,.069,-.011,1),
            (.411,.051,.057,.002,.97),(.469,.054,.058,.006,.98),
            (.536,.065,.073,.002,.84),(.59,.073,.081,.001,.55)]],'skin',weights)
    else:
        mesh.loft(lower+upper,16,leg,pants,weights)
    if cargo:
        for cy,h,f in ((.645,.144,.89),(.698,.044,1.)):
            mesh.box((cx+s*thigh*.93*build,cy,.005),(.046,h,.123),
                     lambda u,t,front,p: pants(s*(.83-.29*p[2]/.061),1.25+.4*t,front,p),
                     weights,f)

    # Ground profile and toe pivot match the metre rig in its bind pose.
    def shoe(r,u,v):
        y,w,heel,tip,t,c = r
        phase = math.copysign(abs(v)**.79,v)
        z = heel+(tip-heel)*(.5+.5*phase)
        x = cx+math.copysign(abs(u)**.77,u)*w*(1+.075*v)+s*.037*z
        return (x,y,z),-phase,t,c*(.83+.13*abs(v)-.105*u)
    # Convex support points of the rig's foot roll, in metres (z, y).
    # Width and tread can vary without lowering these points below the floor.
    sole = [(-.092,.018,.028),(-.089307,.006741,.042),(-.081167,.002247,.053),
            (-.061655,0.,.061),(-.025,0.,.064),(.032,.003,.063),(.074962,0.,.067),
            (.104112,.000449,.067),(.126758,.001123,.067),(.160337,.004494,.064),
            (.186593,.010111,.057),(.205307,.017975,.041),(.212,.024712,.022)]
    def tread(row,u,v):
        z,floor,half = row
        y = floor+(.034+.31*floor-floor)*(.5-.5*math.copysign(abs(v)**.25,v))
        x = cx+math.copysign(abs(u)**.27,u)*half+s*.037*z
        return (x,y,z),u,z,.68-.24*v-.09*u
    top = [(.029,.063,-.089,.208,.78,.88),(.051,.065,-.087,.206,.69,.96),
           (.067,.063,-.082,.195,.61,1.),(.083,.061,-.079,.142,.501,.96),
           (.111,.056,-.071,.095,.35,1.),(.152,.051,-.062,.059,.24,.62)]
    mesh.loft(sole,12,tread,'rubber',shoe_weights)
    def leather(u,t,f,p):
        if not views:
            return mesh.palette['boots']
        if boot:
            a = np.interp(t,[.24,.35,.50,.61,.69,.78],[.46,.369,.273,.10,.08,.08])
            k = min(.91,max(a,.93-(p[2]+.09)*2.83))
            return boot(2*k-1,t+.146*(.5-k),f,p)
        v = views[0] if f else views[-1]
        rows,(_,centers,radii) = sections[v.sign]
        return v.uv(centers[-1]+v.sign*(p[0]-cx)*.65*radii[-1]/.067,
                    rows[-1]+(v.box[3]-rows[-1])*t)
    mesh.loft(top,20,shoe,leather,shoe_weights)
    if gear:
        for i in range(4):
            mesh.box((cx,.09+i*.009,.134-i*.017),(.069,.005,.011),'leather',shoe_weights)


def _collar(mesh,detail,spine,build):
    """Folded band with two pointed leaves. All points move with the chest."""
    def strip(rows, reverse=False):
        pos,uv,weights,colors,faces = [],[],[],[],[]
        width = len(rows[0])
        for i,row in enumerate(rows):
            for j,(point,st,c) in enumerate(row):
                index = len(pos)
                pos.append(point)
                uv.append(np.asarray(st)/mesh.size)
                weights.append(spine(point))
                colors.append([c,c,c])
                if i and j:
                    a,b,d = index-width-1,index-width,index-1
                    faces.extend([(a,d,b),(d,index,b)] if reverse else [(a,b,d),(d,b,index)])
        mesh.parts.append(dict(positions=np.array(pos),uv=np.array(uv),colors=np.array(colors),
                               weights=weights,faces=np.array(faces)))

    # The collar curls over at the nape and slopes down toward the sternum.
    cloth = detail(-.080,-.244,-.068,-.213)
    band = []
    for y,w,d,t,tone in [(1.442,.09,.083,1.,.54),(1.453,.092,.084,.94,.79),
                         (1.48,.083,.075,.45,.98),(1.493,.072,.071,.03,1),
                         (1.492,.066,.067,.08,.76),(1.457,.062,.061,.88,.48)]:
        row = []
        for a in np.linspace(.83,2*math.pi-.83,27):
            u,v = math.sin(a),math.cos(a)
            pt = (u*w*build,y-.022*max(v,0.)**2,(-.004+d*v)*build)
            row.append((pt,cloth(u,t,True,pt),tone*(.91-.08*u)))
        band.append(row)
    strip(band)

    for s in (-1,1):
        # Each row runs from the fold against the skin to the outer seam.
        leaf = []
        for inner,outer,t,tone in [
            ((.054,1.488,.042),(.075,1.486,.011),.02,.9),
            ((.038,1.464,.073),(.089,1.461,.062),.30,1),
            ((.034,1.439,.098),(.097,1.43,.093),.58,.99),
            ((.063,1.42,.109),(.104,1.405,.105),.82,.95),
            ((.101,1.389,.106),(.106,1.388,.104),.98,.84),
            ((.101,1.387,.102),(.106,1.386,.101),1.,.50),
            ((.096,1.39,.086),(.104,1.389,.085),1.,.46)]:
            row = []
            for u in (0,.31,.7,1):
                x,y,z = np.array(inner)*(1-u)+np.array(outer)*u
                point = (s*x*build,y,(z+.005*math.sin(math.pi*u))*build)
                row.append((point,cloth(.84-u,t,True,point),tone*(.92+.07*math.sin(math.pi*u))))
            leaf.append(row)
        strip(leaf,s==1)


def _patrol(mesh,detail,spine,hips,build):
    # Utility belt, buckle, paired pouches, rear pouch and holster.
    belt = detail(.018,.004,.024,.035)
    def buckle(u,t,f,p):
        return belt(u,(.976-t)/.069,f,p)
    mesh.oval([(y,0,0,w*build,d*build,y,c) for y,w,d,c in [
        (.907,.192,.133,.6),(.912,.198,.14,.9),(.967,.20,.137,1),(.976,.192,.129,.75)]],
        buckle,hips,24)
    for x,y,z,w,h,d,rect in [
        (0,.942,.142,.056,.068,.014,(-.016,.001,.015,.038)),
        (.121,.934,.121,.083,.115,.049,(.046,-.005,.087,.054)),
        (-.128,.921,.114,.047,.088,.044,(-.083,.003,-.063,.052)),
        (.192,.926,.013,.061,.158,.102,(.098,-.013,.123,.068)),
        (.102,.928,-.124,.064,.111,.052,(.05,-.005,.075,.052)),
        (-.198,.885,-.008,.068,.181,.115,(-.127,.002,-.111,.092))]:
        mesh.box((x*build,y,z*build),(w,h,d),detail(*rect),hips)
    mesh.box((-.209*build,.981,.007),(.043,.106,.057),'leather',hips)
    mesh.box((.193*build,1.026,.013),(.012,.088,.013),'ink',hips)
    for s in [-1,1]:
        for x in (.055,.091):
            mesh.box((s*x*build,.945,.137*build),(.009,.009,.007),'metal',hips)
        mesh.box((s*.165*build,.944,.082*build),(.022,.073,.031),'ink',hips)
        mesh.box((s*.143*build,1.447,.004),(.123*build,.028,.056),
                 detail(-.108,-.267,-.059,-.26),spine)
        strap = mesh.parts[-1]['positions']
        strap[:,1] -= (abs(strap[:,0])/build-.143)*.28
        mesh.box((s*.106*build,1.473,.004),(.012,.006,.012),'gold',spine)
    _collar(mesh,detail,spine,build)
    mesh.box((.144*build,1.43,.097*build),(.059,.076,.041),
             detail(.064,-.285,.095,-.247),spine)
    mesh.box((.139*build,1.473,.098*build),(.011,.025,.011),'leather',spine)
    # Coiled microphone lead, weighted continuously to the moving torso.
    a = np.linspace(0,1,138)
    p = np.clip((a-.12)/.61,0,1)*2*math.pi*16
    y = .985+.419*a
    x = (.19-.049*a+.009*np.sin(math.pi*a))*build+.007*np.sin(p)
    # Route the cable outside the badge, retaining both connector positions.
    x += .017*build*np.sin(math.pi*np.clip((y-1.18)/.224,0.,1.))**2
    z = (.057+.055*a+.029*np.sin(math.pi*a))*build+.007*np.cos(p)
    xyz = np.column_stack((x,y,z))
    def normalized(q):
        return q/np.linalg.norm(q,axis=1,keepdims=True)
    tangent = normalized(np.gradient(xyz,axis=0))
    left = normalized(np.cross(tangent,[0.,0.,1.]))
    forward = np.cross(left,tangent)
    def wire(i,u,v):
        return xyz[i]+.0037*(left[i]*u+forward[i]*v),u,i,1.
    mesh.loft(range(len(a)),8,wire,'ink',spine)
