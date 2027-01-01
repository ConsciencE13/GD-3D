"""Local RIG-32 portrait fitting. Morph in bind space before body scaling."""
from typing import NamedTuple

import numpy as np
from PIL import Image, ImageColor

if __package__:
    from .rig_schema import NAMES
else:
    from rig_schema import NAMES


class Profile(NamedTuple):
    width: float
    jaw: float
    cheek: float
    nose: float
    eye: float
    brow: float
    smile: float
    crown: float
    sweep: float
    hair: str
    accent: str


# Widths are ratios. Local offsets, height and sweep are in mm.
PRESETS = {
    "woman": Profile(.97,.93,2,-2,1.04,1,3,-5,13,"#502b1c","#bc4947"),
    "woman_slim": Profile(.95,.93,1,-2,1.02,0,3,1,-9,"#e4b56a","#32b8ad"),
    "woman_athletic": Profile(1.035,1.07,4,3,.94,-2,1,-13,-29,"#973d20","#cc5031"),
    "woman_full": Profile(1.06,1.04,4,1,1.04,1,-1,4,9,"#472738","#a45583"),
    "man": Profile(.97,.94,1,-3,1.07,2,-2,-13,9,"#34241b","#40a580"),
    "man_broad": Profile(1.045,1.08,3,4,.97,-1,2,4,-4,"#1e191b","#18405c"),
    "man_muscular": Profile(1.075,1.08,4,3,.96,-3,-5,-33,-13,"#201914","#ffb42a"),
    "man_full": Profile(1.07,1.08,4,-2,1.06,3,5,-12,7,"#462634","#692d51"),
}

# Chin, lip line, nose tip, pupil and crown of the original actor.
LANDMARKS = {
    "mira": (1514,1559,1596,1642,1800),
    "beach_girl": (1544,1592,1623,1656,1820),
    "kate": (1456,1504,1532,1566,1700),
    "patrol": (1528,1570,1614,1646,1820),
    "relay": (1478,1532,1576,1612,1800),
    "vibeman": (1582,1629,1660,1698,1850),
}


def smooth(a,b,x):
    t = np.clip((x-a)/(b-a),0,1)
    return t*t*(3-2*t)


def color(value):
    return np.array(ImageColor.getrgb(value),dtype=float)


def dye(atlas, box, tint, mid, strength=1., select=None):
    """Retain the value gradients and small highlights of a painted island."""
    original = np.asarray(atlas.crop(box),dtype=np.float32)
    light = original @ np.array([.31,.57,.12],np.float32)
    target = color(tint)*(light[...,None]/mid)**.83
    target += (original-light[...,None])*.11
    if select:
        strength = (strength*select(original,light))[...,None]
    result = original+strength*(target-original)
    atlas.paste(Image.fromarray(np.clip(result,0,255).astype("uint8")),box)


def sculpt(base,figure,pos,joints,weights,uv,rgb,atlas,controls=None):
    """Fit an original, unscaled catalogue mesh. Preserve UVs and skinning."""
    p = PRESETS[figure]._replace(**(controls or {}))
    chin,lip,tip,eye,top = LANDMARKS[base]
    influence = (weights*(joints==NAMES.index("Head"))).sum(axis=1)
    active = influence>0
    if not active.any():
        return
    x,y,z = (pos[active].astype(float)*1000).T
    u,v = (uv[active]*atlas.size).T
    a = abs(x)
    s = np.sign(x)
    front = smooth(30,90,z)
    def focus(px,py,rx,ry):
        return front*np.exp(-((a-px)/rx)**2-((y-py)/ry)**2)
    face = smooth(chin-14,lip+8,y)
    jaw = (1-smooth(lip-8,tip+7,y))*smooth(-42,55,z)
    cheek = focus(51,tip+9,25,28)
    orbit = focus(33,eye,25,13)
    arch = focus(33,eye+17,27,10)
    hair = smooth(eye+16,top-10,y)
    dx = x*((p.width-1)*face+(p.jaw-1)*jaw)+s*p.cheek*cheek
    dx += s*(a-33)*orbit*(p.eye-1)+hair*p.sweep
    dy = p.brow*arch*(a-28)/15 + (y-eye)*(p.eye-1)*orbit
    dy += p.smile*focus(28 if base!="relay" else 41,lip,13,15)+p.crown*hair
    dz = p.nose*focus(0,tip,14,21)+.65*p.cheek*cheek+1.9*orbit
    dz += (p.jaw-1)*40*focus(0,chin+16,33,19)
    tint = np.ones((len(x),3))
    if base=="mira":
        # Back hair island also supplies the detached locks and forelock.
        dye(atlas,(401,0,542,179),p.hair,33,.92)
        dye(atlas,(596,842,639,866),p.accent,93,.62,
            lambda c,l: smooth(35,75,c[...,0]-c[...,1])*smooth(-12,0,c[...,2]-c[...,1]))
        locks = (u>400)&(u<542)&(v<179)
        ends = locks*smooth(0,268,1610-y)
        if figure=="woman_athletic":
            # A graded cut without a horizontal kink at the shoulder.
            cut = locks*np.maximum(0,1625-y)
            dy += .31*cut
            dx += ends*(-.095*x+12)
            dz += ends*12
        else:
            dx += ends*(.065*x-16)
            dz -= ends*9
        # Earrings occupy a white swatch shared by the body.
        tint[(u<3)&(a>71)&(y<1590)] = [.64,.86,.88] if figure=="woman" else [1,.88,.55]
    elif base=="beach_girl":
        def strand(c,l):
            return smooth(12,42,c[...,0]-c[...,2])
        dye(atlas,(463,4,740,420),p.hair,165,.74,strand)
        dye(atlas,(58,9,337,396),p.accent,196,.84,
            lambda c,l: smooth(112,154,l)*(1-smooth(18,39,c[...,0]-c[...,2])))
        brim = (v>1998)&(y>1680)
        tint[brim] = [.098,.76,.68]
        tint[(v>1998)&(y<1682)&(z>64)] = [.45,.93,.87]
        flare = smooth(120,169,a)*smooth(0,184,1660-y)
        dx += 13*s*flare
        dz -= 11*flare
    elif base=="kate":
        # The lower atlas holds the head projection. Isolate gold strands
        # by hue and position so lips and skin retain their pigmentation.
        def gold(c,l):
            yy,xx = np.indices(l.shape)
            radius = np.interp(yy,[0,104,111,122,140,172,201,229,247,274,303,351,408,451,480,512],
                              [0,0,15,38,54,69,80,93,94,111,130,132,139,149,170,191])
            edge = np.maximum(smooth(radius-4,radius+4,abs(xx-512)),1-smooth(104,110,yy))
            return edge*smooth(3,17,c[...,1]-c[...,2])*smooth(0,16,c[...,0]-c[...,2])
        dye(atlas,(0,1003,1024,1515),p.hair,154,.95,gold)
        # Strands fade to Chest weights at the tips. Tint their dedicated
        # UV strip as a whole to avoid a seam below the shoulder.
        dye(atlas,(972,89,1064,229),p.hair,160,.95)
        mane = (v<231)&(u>967)
        dx += mane*s*7*smooth(0,125,1586-y)
    elif base=="relay":
        dye(atlas,(760,51,932,132),p.hair,28,.88)
        if figure=="man_muscular":
            # Keep the smile visible inside the shaved edge of the beard.
            cut=np.interp(a,[0,19,34,46,61,79,100],[1503,1505,1511,1526,1559,1592,1620])
            beard=(1-smooth(cut-3,cut+5,y))*smooth(1458,1493,y)*smooth(1,39,z)
            grain=np.sin(1.78*x+2*y)*np.sin(.63*x-y)*.07
            tint*=1-beard[:,None]*(.8+grain[:,None])
        dz -= hair*(12 if figure=="man_muscular" else 4)
        tint[(v<3)&(u<3)&(y>1644)] = [.82,.76,.69]
    elif base=="vibeman":
        # Keep the knitted stars cream, dye only their dark background.
        dye(atlas,(1000,5,2038,255),p.accent,39,.96,
            lambda c,l: 1-smooth(68,160,l))
        dye(atlas,(12,768,90,1000),p.hair,35,.68)
        dy -= 4*smooth(0,85,a)*hair
    elif base=="patrol":
        crown = smooth(1665,1711,y)
        tint *= 1+crown[:,None]*(np.array([.47,.83,1.])-1)
        tint[(v<3)&(u<3)&(z>95)&(y>1618)&(y<1669)] = [.46,.84,.91]
        dz += 6*crown*smooth(100,167,z)
    move = np.column_stack((dx,dy,dz))*.001
    pos[active] += move*smooth(0,.77,influence[active])[:,None]
    rgb[active,:3] = np.clip(rgb[active,:3]*tint,0,1)
