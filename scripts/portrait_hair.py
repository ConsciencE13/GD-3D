"""Sectioned haircut, anisotropic strand texture, ear helix and lobe."""
import numpy as np
from PIL import Image, ImageColor
from pair_head import _part, _grid, _smooth as smooth
from pair_body import _Mesh


def haircut(head, source, female):
    hair = np.asarray(ImageColor.getrgb(head.palette["hair"]),float)
    skin = np.asarray(ImageColor.getrgb(head.palette["skin"]),float)
    style = head.face["hair"]
    bob = style == "bob"
    bun = style == "bun"
    short = style in ("crest","crop") and not female
    ratio = head.ratio
    # Use an isolated internal tile so collar and atlas edges never bleed.
    head.atlas.paste(tuple(skin.astype(int)), (0,518,16,534))
    for s in (-1,1):
        phi = np.linspace(0,2*np.pi,19)
        verts, colors = [], []
        for r,d,shade in [(1,66,.68),(.92,77,.90),(.79,82,1.),(.63,80,.73),
                          (.52,76,.54),(.39,78,.76),(.25,80,.86),(.03,77,.52)]:
            alt = r*np.cos(phi)
            y = 1590+26*alt
            x = s*(d+4*alt)*ratio
            z = 10+13*r*np.sin(phi)*(1+.17*alt)-7*alt
            verts.append(np.stack((x,y,z),axis=-1)*.001)
            colors.extend([[shade,shade**1.6,shade**1.7]]*len(phi))
        head.parts.append(_part(verts,[[.008,.91]]*len(colors),
                                _grid(len(verts),len(phi),s<0),colors))
    if style=="bald":
        return
    grain = source[48:245,12:240].mean(axis=-1)/156
    grain = np.concatenate([grain,grain[:,::-1]],axis=1)
    grain = np.tile(grain,(1,2))
    shade = (.26 + .78*grain**1.6)[...,None]
    ribbon = np.clip(hair*shade+(grain[...,None]-.83)*16,0,255).astype("uint8")
    tex = Image.fromarray(ribbon).resize((960,51))
    head.atlas.paste(tex,(32,519))
    def uv(u,v):
        return np.stack(((32.5+u*959)/1024,(519.5+v*50)/576),axis=-1)
    def surface(a,t,extra=0):
        side = smooth(.45,1.05,abs(a))
        rear = smooth(1.24,2.45,abs(a))
        edge = 1688-14*np.exp(-((a+.28)/.32)**2)+9*np.exp(-((a-.15)/.16)**2)
        if short:
            edge = 1662+5*np.sin(a*4+.4)+8*np.sin(a*7)*side
        elif female:
            side = smooth(.50,1.03,abs(a))
            edge = 1690-28*smooth(.025,.67,abs(a-.15))
        elif bun:
            edge = 1681+14*np.sin(a*3)**2
        edge += ((1501 if bob else 1649 if short else 1636)-edge)*side
        edge -= (5 if bob else 72 if short else 83)*rear
        if not female:
            edge += 4*np.sin(17*a)+3*np.sin(9*a)
        top = 1766 if bob else 1762
        low = (top-edge)*t*t
        y = top-low
        rr = np.interp(low,[0,4,16,28,51,80,113,175,260],
                       [.009,.32,.59,.73,.895,.98,1.,1.01,.96 if bob else .77])
        wave = 2.6*np.cos(17*a+2*t)+1.5*np.sin(11*a+3*t)
        r = 100 if bob else 97 if short else 96
        q = 114 if bob else 112
        x = np.sin(a)*(rr*(r+wave)+extra)
        z = np.cos(a)*(rr*(q+12*np.cos(a)+wave)+extra)
        z += 8-5*smooth(146,237,low)
        if female:
            # Recess the upper layers beneath the locks at the temples.
            z -= 9*(1-smooth(.48,1.09,abs(a)))*smooth(38,66,low)
            z -= 13*(1-smooth(.90,1.22,abs(a)))*smooth(113,141,low)
        if short:
            z -= 5*smooth(0,1,np.cos(a))*rr
            x += 6*np.sin(t*np.pi)*(1-side)
            y += 4*np.sin(t*np.pi)*(1-side)
        return np.stack((x*ratio,y,z),axis=-1)
    t,a = np.meshgrid(np.r_[np.linspace(0,1,14),1],np.linspace(-np.pi,np.pi,81),indexing="ij")
    shell = surface(a,t)
    shell[-1] = surface(a[-1],t[-1],-21)
    shell[-1,:,1] += 14
    tone = .72+.08*np.cos(a)-.12*np.sin(a)+.18*np.cos(17*a+2*t)
    tone[-1] *= .31
    cap = [[0,i+1,i] for i in range(1,a.shape[1]-2)]
    head.parts.append(_part(shell*.001,uv(a/(2*np.pi)+.5,t),
                            np.vstack((_grid(*a.shape),cap)),np.clip(tone.ravel()[:,None],.2,1)))
    # Overlapping ridged wedges. Each tip follows its own arc and narrows
    # independently of the adjoining wedge, including the swept front locks.
    def lock(center, step, width, thickness, length, texpos):
        d,k = np.meshgrid([-.98,-.5,.12,.66,.99],np.linspace(0,1,10))
        u = center + step*(k-.44)+width*d*(1-.98*k**3)
        t = .22 + .78*k
        bulge = thickness*(1-d*d)*np.sin(np.pi*k*.91)-3+4*k
        pos = surface(u,t,bulge)
        pos[...,1] -= (length+12*(1-abs(d)))*k**5
        pos[...,2] += 4*np.cos(u)*k**3
        bright = .67+.27*(1-abs(d))+.11*np.sin(k*6)
        head.parts.append(_part(pos*.001,uv(texpos+.04*d,k),_grid(*k.shape),
                                np.clip(bright.ravel()[:,None],.3,1)))
    for i,angle in enumerate(np.linspace(-np.pi,np.pi,30,endpoint=False)):
        if abs(angle)<(.82 if female else .54):
            continue
        sweep = .17*np.sign(angle)+.085*np.sin(i*4)
        thick = 12 if bob else (6 if bun else 10)
        length = ((11 if bob else 5)*np.sin(7*i)-3)
        lock(angle,sweep,.175,thick,length,.06+(i*.274)% .87)
    if female and (bob or bun):
        # Each guide moves from the off-centre part, over the temple, then
        # down the cheek. The shorter bun ends just above the ear.
        for side in (-1,1):
            guide = np.array([
                (18,1754,49,2), (18,1736,90,9), (17,1703,122,21),
                ((-17 if side<0 else 40),1680,129,22),
                ((-45 if side<0 else 58),1659,120,20),
                (side*72,1626,86,15),(side*76,1584,81,15),
                (side*74,1532,87,13),(side*68,1497,96,12),
                (side*(73 if side<0 else 65),1470 if side<0 else 1479,98,.6)])
            if bun:
                guide = guide[:6].copy()
                guide[-2] = (side*60,1660,104,20)
                guide[-1] = (side*87,1636,49,4)
            # Interpolate the guides with cubic tangents to round the part
            # without straightening the final tapered tips.
            along = np.linspace(0,len(guide)-1,len(guide)*3-2)
            d,k = np.meshgrid([-.99,-.6,-.15,.28,.72,1.],along)
            v = np.minimum(along.astype(int),len(guide)-2)
            t = (along-v)[:,None]
            tangent = np.gradient(guide.astype(float),axis=0)
            f = t*t*(3-2*t)
            path = (1-f)*guide[v]+f*guide[v+1]
            path += t*(1-t)*((1-t)*tangent[v]-t*tangent[v+1])
            x,y,z,w = (c[:,None] for c in path.T)
            # Ridge alignment rotates continuously from horizontal to vertical.
            spin = smooth(1,5,k)
            for j in (0,1):
                spread = d*(.80 if j else .94)+j*.66
                xx = x+side*spread*w*(.18+.82*spin)
                yy = y+spread*w*(1-spin)
                zz = z+(1-d*d)*6-spread*w*.42*spin-j*5
                zz -= smooth(1,3,k)*(1-smooth(3,5,k))
                if bob:
                    xx += side*j*7*smooth(4,8,k)
                    yy += j*23*smooth(5,9,k)
                pos = np.stack((xx*ratio,yy,zz),axis=-1)
                bright = (.79+.20*(1-abs(d))-.12*j)*(.84+.16*smooth(0,2,k))
                braid_uv = uv(.31+.11*side+.25*j+.063*d,k/(len(guide)-1))
                head.parts.append(_part(pos*.001,braid_uv,_grid(*k.shape,side<0),
                                        bright.ravel()[:,None]))
        if bob:
            # Tapered forelock crossing the part with a curved, loose end.
            d,k = np.meshgrid([-1.,-.48,.03,.56,1.],np.linspace(0,1,13))
            width = 11*(1-.97*k**2)
            x = 20-51*k**1.25+width*d
            y = 1723-78*k+10*np.sin(np.pi*k)-width*d*.41
            z = 104+32*np.sin(k*2.38)+4*(1-d*d)-5*k
            pos = np.stack((x*ratio,y,z),axis=-1)
            head.parts.append(_part(pos*.001,uv(.47+.039*d,k),_grid(*k.shape),
                                    (.84-.21*abs(d)).ravel()[:,None]))
    elif short and style=="crop":
        for i in range(7):
            lock(-.50+.153*i,.40,.16,15+3*np.cos(i),-9+4*np.sin(5*i),.12+i*.12)
    elif style not in ("crest","bun"):
        for i,(a,step,w,length) in enumerate([(-.37,-.49,.29,4),(.36,.45,.24,1),
                                                (-.025,-.48,.20,11),(.28,.42,.16,4)]):
            lock(a,step,w,17-i*1.5,length,.13+i*.19)
    if bun or style=="crest":
        mesh = _Mesh(head.atlas.size,{"knot":(19,551)})
        if bun:
            rows = [(1.604,.022,.025),(1.626,.047,.041),(1.681,.055,.053),
                    (1.717,.039,.038),(1.732,.012,.019)]
        else:
            rows = [(1.675,.026,.094),(1.747,.031,.094),(1.781,.019,.077),(1.802,.007,.041)]
        mesh.oval([(y,0,-.104 if bun else 0,r,d,0,.88) for y,r,d in rows],"knot",lambda p:{"Head":1.})
        for part in mesh.parts:
            x,y,z = part["positions"].T
            part["uv"] = uv(.35+2.2*x+1.3*z,.5+5*(y-y.mean()))
        head.parts.extend(mesh.parts)
