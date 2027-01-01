"""Parametric face, pigment and sculpted hair on the local portrait section grid."""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageColor

from pair_head import Portrait, ANGLES, CHIN, _grid, _part, _project, _smooth
from pair_body import _Mesh


def rgb(color):
    return np.asarray(ImageColor.getrgb(color), dtype=float)


def paint(grid, face, palette, width, height):
    # Paint in millimetres on the actual deformed surface. No planar decals
    # or mirrored eyes on the nape. +Z points towards the camera.
    x,y,z = (_project(grid,ANGLES,np.linspace(0,1,len(grid)),width,height)*1000).transpose(2,0,1)
    x = x/face["width"]
    y = (CHIN+.254)*1000-y
    a = np.abs(x)
    front = _smooth(28,66,z)
    skin = rgb(palette["skin"])
    hair = rgb(palette["hair"])
    iris = rgb(palette["eyes"])
    shade = .87+.15*_smooth(-15,120,z)-.10*x/95-.15*_smooth(220,254,y)
    out = shade[...,None]*skin

    def blend(mask, color, opacity=1.):
        alpha = (mask*opacity*front)[...,None]
        out[:] += alpha*(color-out)
    def spot(px,py,rx,ry):
        return np.exp(-((a-px)/rx)**2-((y-py)/ry)**2)

    blend(spot(45,161,21,17), [193,63,54],.31)
    blend(spot(0,170,17,10), [184,64,45],.26)
    blend(spot(29,134,27,14), skin*.43,.49)
    blend(spot(41,148,22,6), skin*1.2,.49)
    blend(spot(0,154,4,18), [255,225,198],.33)
    blend(spot(0,171,6,3), [255,211,175],.64)
    blend(spot(0,179,15,5), skin*.43,.75)
    blend(spot(8,178,3,1.5), [68,32,29])
    blend(spot(0,219,18,3), skin*.57,.73)
    if face["freckles"]:
        for i,(u,v) in enumerate([(33,158),(42,154),(49,159),(41,163),(35,166),
                                 (24,161),(19,157),(28,153),(13,163),(51,166),(28,167)]):
            u = u+np.sign(x)*((i*7)%5-2)
            v = v+np.sign(x)*((i*11)%7-3)
            blend(spot(u,v,1.25+i%2*.25,.9+i%3*.25),skin*.41,.60)
    if face["beard"]:
        border = 212-.65*a+10*np.exp(-((a-19)/12)**2)
        blend(_smooth(border-1,border+2,y),hair,.89)
        # Continuous tapered upper lip with a shallow notch and fine edge.
        center = 193.5 + .012*a*a + 1.6*np.exp(-(a/4.)**2)
        radius = 4.6 - 2.4*_smooth(15,29,a)
        band = (1-_smooth(radius-.45,radius+.65,np.abs(y-center)))*(1-_smooth(25,29,a))
        blend(band,hair*.86,.97)
    # Cupid's bow, single lip seam, warm reflected light and raised corners.
    u = a/25.
    seam = 205 - 7*face["smile"]*u**2 + 1.4*np.exp(-(u/.18)**2)
    blend(((y>seam-5+4*u**2)&(y<seam+6-6*u**2)&(u<1)),[159,58,53],.82)
    blend((abs(y-seam-3)<1.5)&(u<.48),[248,155,128],.72)
    blend((abs(y-seam)<1.5)&(u<1.04),[71,29,31])
    # Almond sclera, dark limbal ring, iris, pupil, eyelids, catchlight.
    ex = (a-32*face["spacing"])/face["eyes"]
    ey = (y-139)/face["eyes"]+.095*ex
    arc = np.maximum(0,1-(ex/17)**2)
    upper,lower = -7*arc,5.5*arc
    eye = (ey>=upper)&(ey<=lower)&(arc>0)
    dist = np.hypot(ex,ey+1)
    ink = np.array([39,22,26])
    blend(eye,[251,235,216])
    blend(eye&(dist<8),ink)
    blend(eye&(dist<6.6),iris)
    blend(eye&(dist<6.1)&(ey>1),iris*1.4)
    blend(eye&(dist<4),[18,17,22])
    blend(eye&(ey<upper+1.6),ink,.39)
    blend((ex>-17)&(ex<20)&(ey>upper-2.8)&(ey<upper+.2),ink)
    blend((ex>2)&(ex<16)&(abs(ey-lower)<.8),ink,.68)
    blend(eye&(np.hypot(ex+2.7*np.sign(x),ey+2.8)<2.05),[255,255,255])
    brow = 120-5*np.maximum(0,1-((ex-5)/22)**2)-.20*face["brow"]*ex
    blend((abs(y-brow)<3.5-.10*np.maximum(0,ex))&(ex>-19)&(ex<23),hair*.68)
    if face["hair"]!="bald":
        # Root pigment under the shell, including the part above the temple.
        out[y<49] = hair*.76
    return Image.fromarray(np.clip(out,0,255).astype("uint8"))


class Sculpt(Portrait):
    def __init__(self, face, palette):
        self.face, self.palette = face,palette
        self.im = self.left = self.right = self.back = self.cap = None
        self.top,self.bottom,self.h,self.metres,self.px = 0,254,254,.254,.001
        self.e,self.n,self.m = .548*254,.687*254,.807*254
        self.ratio = face["width"]
        self.ear = (.610,.622)
        self.parts,self.stats = [],[]

    def wrap(self, grid, rect, hat):
        x,y,z = grid.transpose(2,0,1)
        x *= 1+(self.face["jaw"]-1)*_smooth(0,.052,1.566-y)
        z += (self.face["nose"]-1)*.029*np.exp(-(x/.015)**2-((y-1.574)/.023)**2)*_smooth(.06,.09,z)
        self.mouth_z = float(z[np.argmin(abs(y[:,0]-1.542)),len(ANGLES)//2])
        u = (ANGLES/(2*np.pi)+.5)*1023+.5
        # The texture is sampled in the same nonuniform row parameter
        # as _project. This preserves the alignment around lips and eyes.
        v = np.linspace(.5,511.5,len(grid))
        uv = np.stack(np.meshgrid(u/1024,v/576),axis=-1)
        self.parts.append(_part(grid,uv,_grid(*grid.shape[:2])))
        self.atlas = Image.new("RGB",(1024,576),self.palette["hair"])
        self.atlas.paste(paint(grid,self.face,self.palette,1024,512))

    def hair(self):
        style = self.face["hair"]
        if style=="bald":
            return
        # Independent shell with a swept fringe, recessed return edge, and
        # silhouette variations at both temples and the back of the head.
        angle = np.linspace(-np.pi,np.pi,57)
        u,v = np.sin(angle),np.cos(angle)
        side = _smooth(.64,1.19,np.abs(angle))
        rear = _smooth(1.26,2.44,np.abs(angle))
        bob = style=="bob"
        puff = .009 if bob else .002
        low = 1.683-.036*np.exp(-((angle-.49)/.34)**2)+.012*np.exp(-((angle+.37)/.21)**2)
        end = 1.509 if bob else 1.636
        low += (end-low)*side - (0 if bob else .079)*rear + .007*np.cos(11*angle)
        crown = 1.769 if style!="crest" else 1.757
        points = []
        tones = []
        for t,inset in [(0,0),(.12,0),(.22,0),(.31,0),(.39,0),(.49,0),(.62,0),(.77,0),
                        (.90,0),(.98,0),(1,0),(1,.024)]:
            y = crown-(crown-low)*t*t
            rr = np.interp(crown-y,[0,.004,.014,.028,.05,.081,.114],
                           [.025,.32,.54,.73,.87,.97,1.])
            ridge = .0032*np.cos(17*angle+3*t)+.0021*np.sin(9*angle)
            dx = (.094+puff+ridge)*rr-inset
            dz = (.11+.022*np.maximum(0,v)+ridge+puff)*rr-inset
            x = u*dx*self.ratio-.003*(1-t)
            z = v*dz+.013
            points.append(np.stack((x,y+inset*.30,z),axis=1))
            shine = .54+.23*v-.12*u+.17*np.cos(17*angle+3*t)+.27*np.exp(-((t-.42)/.16)**2)
            tones.extend(np.clip(shine*(.37 if inset else 1),.16,1))
        colors = np.repeat(np.array(tones)[:,None],3,axis=1)
        faces = _grid(len(points),len(angle))
        cap = [[0,i+1,i] for i in range(1,len(angle)-2)]
        self.parts.append(_part(points,[[.25,.96]]*len(tones),np.vstack([faces,cap]),colors))
        extra = _Mesh(self.atlas.size,{"hair":(80,550)})
        if style=="bun":
            rows = [(1.624,.022,.025),(1.643,.051,.041),(1.695,.055,.051),
                    (1.732,.039,.038),(1.746,.012,.019)]
            extra.oval([(y,0,-.104,r,d,0,.91) for y,r,d in rows],"hair",lambda p:{"Head":1.})
        if style=="crest":
            rows = [(1.675,.026,.094),(1.747,.031,.094),(1.781,.019,.077),(1.802,.007,.041)]
            extra.oval([(y,.012,0,r,d,0,.97) for y,r,d in rows],"hair",lambda p:{"Head":1.})
        self.parts += extra.parts


def portrait(face,palette,figure=None):
    head = Sculpt(face,palette)
    if isinstance(figure,str) and figure.startswith(("woman","man")):
        from portrait import build
        return build(head,figure.startswith("woman"))
    head.surface()
    head.hair()
    report = dict(controls=face, mouth_mm=[1542.,round(1000*head.mouth_z,3),round(26*head.ratio,3),-1.])
    return head.parts,head.atlas,report
