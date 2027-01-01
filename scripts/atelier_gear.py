"""Small, rigid accessories fitted to the sculpted RIG-32 bind surface, in metres."""
from __future__ import annotations

import numpy as np

if __package__:
    from .rig_schema import NAMES
else:
    from rig_schema import NAMES


def _linear(code):
    rgb = np.array(list(bytes.fromhex(code)), float)/255.
    return np.where(rgb <= .04045, rgb/12.92, ((rgb+.055)/1.055)**2.4)


def _circle(n):
    a = np.arange(n)*2*np.pi/n
    return np.column_stack([np.cos(a), np.sin(a)])


class _Part:
    """One rigid assembly, made from closed bevelled solids."""
    def __init__(self, bone, origin=(0.,0.,0.), yaw=0.):
        self.bone = bone
        self.origin = np.asarray(origin)
        c,s = np.cos(yaw),np.sin(yaw)
        self.basis = np.array([[c,0,-s],[0,1,0],[s,0,c]])
        self.p, self.f, self.rgb = [], [], []

    def rings(self, layers, color):
        count = len(layers[0])
        start = len(self.p)
        for j,(points,value) in enumerate(zip(layers,(.42,.71,.98,1.),strict=True)):
            k = len(self.p)
            self.p.extend(points)
            self.rgb.extend([_linear(color)*value]*count)
            if j:
                for i in range(count):
                    a,b = k+i,k+(i+1)%count
                    self.f.extend([(a-count,b-count,b),(a-count,b,a)])
        for i in range(1,count-1):
            self.f.extend([(start,start+i+1,start+i),(k,k+i,k+i+1)])

    def plate(self, x, y, width, height, back, front, color, *, sides=0, angle=0.):
        contour = (_circle(sides) if sides else np.array([
            [-.82,-1],[.82,-1],[1,-.76],[1,.76],[.82,1],[-.82,1],[-1,.76],[-1,-.76]]))
        c,s = np.cos(angle),np.sin(angle)
        xy = (contour*[width/2,height/2]) @ np.array([[c,s],[-s,c]])
        b = min((front-back)*.23, min(width,height)*.12)
        layers = [np.column_stack((xy*scale+[x,y], np.full(len(xy),z)))
                  for z,scale in ((back,.9),(back+b,1.),(front-b,1.),(front,.9))]
        self.rings(layers,color)

    def finish(self):
        return dict(positions=np.asarray(np.asarray(self.p) @ self.basis + self.origin,np.float32),
                    faces=np.asarray(self.f,np.int32), rgb=np.asarray(self.rgb,np.float32),
                    bone=self.bone)


def _panel(pos, bone, x, y, yaw, radius):
    # Front tangent to the garment. The fitting plate straddles this surface.
    strip = pos[(abs(pos[:,0]-x)<radius)&(abs(pos[:,1]-y)<radius)&(pos[:,2]>0)]
    if not len(strip):
        raise ValueError("Missing garment surface for "+bone)
    z = np.max(strip[:,2]+(strip[:,0]-x)*np.tan(yaw))
    return _Part(bone,[x,y,z],yaw)


def _pouch(pos, athletic):
    # The belt overlaps Hips. Both rear loops enter the denim under its top edge.
    hip = pos[(pos[:,1]>.85)&(pos[:,1]<.94)]
    x = np.max(abs(hip[:,0]))*.49*(-1 if athletic else 1)
    piece = _panel(pos,"Hips",x,.911,np.sign(x)*.45,.056)
    add = piece.plate
    leather, flap, metal = (("41202b","963d26","ffcd75") if athletic else
                            ("43292b","955039","ffcf78"))
    for dx in (-.035,.035):
        add(dx,.042,.020,.059,-.042,.007,leather)
        add(dx,.058,.024,.009,-.016,.009,metal)
    add(0,0,.126,.091,-.027,.027,leather)
    add(0,-.004,.118,.076,.023,.032,flap)
    add(0,.021,.127,.053,.019,.036,leather)
    add(0,.022,.121,.045,.033,.039,flap)
    add(0,-.004,.024,.046,.029,.043,leather)
    add(0,-.009,.026,.019,.041,.046,metal)
    add(0,-.009,.014,.008,.045,.048,leather)
    for dx in (-.048,.048):
        add(dx,.026,.008,.008,.037,.042,metal,sides=8)
    return piece.finish()


def _badge(pos, police, muscular):
    if police:
        panel = _panel(pos,"Chest",-.126,1.397,-.32,.03)
        panel.plate(0,0,.072,.025,-.021,.004,"393747")
        panel.plate(0,0,.070,.023,.002,.006,"d4ae60")
        for i,color in enumerate(("386882","f1d293","9b353d","f1d293","386882")):
            panel.plate((i-2)*.013,0,.0125,.016,.005,.008,color)
    else:
        panel = _panel(pos,"Chest",.104,1.32,.29,.044)
        edge,detail = ("ffae22","ffdc65") if muscular else ("eed58c","66e1cc")
        panel.plate(0,0,.064,.064,-.019,.006,edge,sides=12)
        panel.plate(0,0,.054,.054,.005,.008,"172d37",sides=12)
        for i,h in enumerate((.015,.032,.022)):
            panel.plate((i-1)*.011,0,.007,h,.007,.010,detail)
    return panel.finish()


def _wrist(points, figure):
    # Estimate tapered sections from surface rings, independent of vertex duplication.
    rings = []
    row = np.round(points[:,0],3)
    for x in np.unique(row):
        group = points[row==x,1:]
        low,high = group.min(0),group.max(0)
        if min(high-low)>.025:
            rings.append([x,*((low+high)/2),*((high-low)/2)])
    if len(rings)<2:
        raise ValueError("Missing forearm sections")
    table = np.asarray(rings)
    x0 = table[0,0]+.036
    def sample(x):
        return np.array([np.interp(x,table[:,0],v) for v in table[:,1:].T])
    piece = _Part("Forearm.R")
    def band(offset,width,depth,color):
        outline = _circle(16)
        layers = []
        for t,d in ((-.5,-.001),(-.31,depth),(.31,depth),(.5,-.001)):
            x = x0+offset+t*width
            y,z,a,b = sample(x)
            layers.append(np.column_stack([np.full(16,x),outline*[a+d,b+d]+[y,z]]))
        piece.rings(layers,color)
    if figure == "woman_full":
        for offset,width,depth,color in [(-.013,.010,.005,"ffe1a3"),(.001,.013,.006,"944d81"),
                                         (.016,.009,.005,"ffcc76")]:
            band(offset,width,depth,color)
        y,z,a,b = sample(x0+.001)
        piece.plate(x0+.001,y,.016,.020,z+b+.001,z+b+.010,"f9d285",sides=8)
        piece.plate(x0+.001,y,.010,.013,z+b+.008,z+b+.013,"fff4db",sides=6)
    elif figure == "woman_slim":
        band(0,.052,.004,"166175")
        for offset,color in ((-.015,"32e0d1"),(0,"fff0b3"),(.015,"32e0d1")):
            band(offset,.014,.006,color)
    else:
        trim = {"man":"89d5bd","man_muscular":"ffc134","man_full":"e8ba7a"}[figure]
        band(0,.037,.004,"312231" if figure=="man_full" else "142437")
        for offset in (-.015,.015):
            band(offset,.004,.005,trim)
        y,z,a,b = sample(x0)
        dial = _Part("Forearm.R",(x0,y,z+b))
        dial.plate(0,0,.055,.055,-.009,.009,"313640",sides=16)
        dial.plate(0,0,.051,.051,.007,.012,trim,sides=16)
        dial.plate(0,0,.043,.043,.011,.014,"172433",sides=16)
        for u,v in _circle(4):
            dial.plate(.016*u,.016*v,.004,.004,.013,.0155,"fff1cd",sides=6)
        dial.plate(.005,.003,.014,.003,.014,.016,"f1e5cd",angle=.56)
        dial.plate(-.003,.005,.014,.003,.014,.0165,trim,angle=2.1)
        dial.plate(0,0,.005,.005,.016,.018,"ffffff",sides=6)
        piece.f.extend(np.asarray(dial.f)+len(piece.p))
        piece.p.extend(np.asarray(dial.p)+dial.origin)
        piece.rgb.extend(dial.rgb)
    return piece.finish()


def gear(base, figure, pos, joints, weights):
    """Return closed coloured meshes, each bound to a single RIG-32 bone."""
    choices = {"mira":("woman","woman_athletic","woman_full"),
               "beach_girl":("woman_slim","woman_full"),"kate":("woman_full",),
               "patrol":("man_broad",),"relay":("man","man_muscular"),
               "vibeman":("man_full","man_muscular")}
    if figure not in choices.get(base,()):
        raise ValueError("No accessory fitting for this base and figure")
    if (pos.ndim != 2 or pos.shape[1] != 3 or joints.shape != (len(pos),4)
            or weights.shape != joints.shape or not np.isfinite(pos).all()):
        raise ValueError("Expected finite T-pose mesh and four skin influences per vertex")
    if base == "mira":
        return [_pouch(pos,figure=="woman_athletic")]
    if base == "patrol":
        return [_badge(pos,True,False)]
    forearm = (weights*(joints==NAMES.index("Forearm.R"))).sum(1)
    items = [_wrist(pos[forearm>.49],figure)]
    if base == "relay":
        items.append(_badge(pos,False,figure=="man_muscular"))
    return items


def sports_glasses():
    """Bend a double rim around the bridge and extend the arms to the ears."""
    frame=_Part("Head",(0,1.642,.112))
    for s in (-1,1):
        frame.plate(s*.041,0,.070,.043,-.006,.001,"391927",sides=10,angle=s*.13)
        frame.plate(s*.041,0,.066,.039,.000,.003,"f6be56",sides=10,angle=s*.13)
        frame.plate(s*.041,0,.061,.035,.002,.005,"42213a",sides=10,angle=s*.13)
        frame.plate(s*.042,.005,.052,.015,.004,.006,"813944",sides=8,angle=s*.13)
        frame.plate(s*.038,.011,.030,.002,.005,.007,"ffd8ad",angle=s*.13)
        frame.plate(s*.076,.008,.009,.007,-.061,.001,"54202d")
        frame.plate(s*.073,.008,.007,.006,.001,.004,"fff3b3")
    frame.plate(0,.005,.026,.006,-.003,.002,"e7a94c")
    part=frame.finish()
    x,y,z=part["positions"].T
    z-=.038*(x/.077)**2
    return part


def headband():
    piece=_Part("Head",(0,1.659,.01))
    for bottom,top,col in ((-.015,.015,"202438"),(-.013,-.010,"ffb829"),(.010,.013,"ffb829")):
        # Short padded segments follow the oval rather than crossing the hairline.
        for i in range(22):
            a=2*np.pi*i/22
            panel=_Part("Head",(.109*np.sin(a),1.659,.011+.122*np.cos(a)),a)
            panel.plate(0,(bottom+top)/2,.040,top-bottom,-.013,.003 if bottom==-.015 else .005,col)
            new=panel.finish()
            offset=len(piece.p)
            piece.p.extend(new["positions"]-piece.origin)
            piece.rgb.extend(new["rgb"])
            piece.f.extend(new["faces"]+offset)
    piece.plate(0,0,.035,.024,.121,.129,"ffb625",sides=10)
    piece.plate(0,0,.018,.009,.128,.131,"27283a",angle=.4)
    return piece.finish()
