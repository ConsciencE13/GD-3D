"""Torso, sweetheart dress and outstretched arms. Guides are measured on plate 1."""
from math import sin, cos, pi, sqrt


S = 1.70 / 951


def pos(x, y, z):
    return x * S, (1040 - y) * S, z * S


def mix(a, b, t):
    return a + (b - a) * t


def interp(y, table):
    for (u, a), (v, b) in zip(table, table[1:]):
        if y <= v:
            return mix(a, b, max(0, (y - u)/(v - u)))
    return table[-1][1]


def weights(y, table):
    for (u, a), (v, b) in zip(table, table[1:]):
        if y <= u or (a == b and y < v):
            return a
        if y < v:
            t = (y-u)/(v-u)
            return {a:1-t, b:t}
    return table[-1][1]


def skin(ao):
    return tuple(round(min(255, k * ao**p)) for k, p in
                 ((235, .74), (173, 1.14), (133, 1.30)))


def silk(ao):
    return tuple(round(min(255, 255 * ao**k)) for k in (.77, 1, 1.1))


def uv_dress(y, f, side, mirror=False):
    # Reserve at least a few texels inside the irregular edges of the lace.
    half = interp(y, [(311,70),(325,77),(345,77),(362,74),(382,65),
                      (402,57),(434,53),(454,54),(476,64),(510,82),
                      (552,95),(600,105),(650,111)])
    u = f * half
    vmin = interp(u, [(0,355),(8,346),(16,339),(25,332),(42,324),
                      (56,321),(63,323),(72,333),(78,344)])
    vmax = interp(u, [(0,637),(25,642),(54,648),(76,648),(92,641),(115,628)])
    v = max(vmin, min(y, vmax))
    if mirror and side > 0 and y <= 406:
        return 550-u, v
    return 550+side*u, v


TORSO = [(203, 'Head'), (232, 'Neck'), (276, 'Chest'), (350,'Chest'),
         (409,'Spine2'), (458,'Spine'), (513,'Hips')]


def build(m, cfg):
    m.bones.update(Hips=pos(0,510,3), Spine=pos(0,458,17),
                   Spine2=pos(0,409,19), Chest=pos(0,334,10),
                   Neck=pos(0,252,1), Head=pos(0,212,0))
    centre = {}
    for side in (1,-1):
        _half(m, side, centre)
    _lacing(m)


def _half(m, s, centre):
    suf = '.L' if s == 1 else '.R'
    clav, upper = 'Clavicle'+suf, 'Arm'+suf
    # Rings run from sternum to spine. The shoulder opening is sewn directly
    # onto the first arm loop so a posed deltoid cannot pull off the torso.
    def quad(a,b,c,d):
        if s == 1:
            m.quad(a,b,c,d)
        else:
            m.quad(d,c,b,a)

    join_side = {}

    def sew(a, b):
        for i in range(20):
            if None not in (a[i], a[i+1], b[i], b[i+1]):
                if i == 9:
                    quad(join_side.get(a[i],a[i]),join_side.get(b[i],b[i]),b[i+1],a[i+1])
                else:
                    quad(a[i],b[i],b[i+1],a[i+1])

    def row(points, textile=False, uvref=None):
        out = []
        for i, p in enumerate(points):
            if p is None:
                out.append(None)
                continue
            x, y, z, ao = p
            key = (i, y, z, textile)
            if i in (0,20) and key in centre:
                out.append(centre[key])
                continue
            bone = weights(y,TORSO)
            if 246 <= y <= 319 and x >= 35 and not textile:
                w = min(.96,(x-35)/57) * interp(y,[(247,.45),(259,1),(289,.95),(316,.42)])
                a = max(0,min(1,(x-71)/21)) * .67
                bone = {'Chest':1-w,clav:w*(1-a),upper:w*a}
            if textile:
                src = points if uvref is None else uvref
                if y > 510:
                    # The waist stays anchored to the pelvis. The hem is
                    # carried by the nearest thigh, with a smooth transition
                    # across the front and back centre folds. Match the
                    # lining weights by column, independently of its inset.
                    carry = interp(src[i][1],[(510,0),(551,.63),(589,.86),
                                               (624,.95),(642,.99),(653,1)])
                    t = min(1, x / points[12][0] / .32)
                    blend = .5 + s*.25*t*(3-t*t)
                    bone = {'Hips':1-carry,'Leg.L':carry*blend,
                            'Leg.R':carry*(1-blend)}
                    bone = {k:v for k,v in bone.items() if v>0}
                # Unfold the side panel instead of stretching its grazing
                # projection. The back uses lace from the waist, not the cups.
                f = {10:.68,11:.42,12:.13,13:.40,14:.64}.get(i,src[i][0]/src[12][0])
                sy=src[i][1]
                by=406+.97*(406-sy) if sy<406 else sy
                uv = uv_dress(by if i>=10 else sy,f,s,i<10)
                out.append(m.v(pos(s*x,y,z),silk(ao),bone,uv))
                if sy<=406 and i==9:
                    join_side[out[-1]]=m.v(pos(s*x,y,z),silk(ao),bone,uv_dress(by,f,s))
            else:
                out.append(m.v(pos(s*x,y,z),skin(ao),bone))
            if i in (0,20):
                centre[key] = out[-1]
        return out

    prev = None
    # Short tilted neck, widening to the trapezius. One darker plane at
    # either side of the larynx tapers away near the collarbone.
    for y,rx,rz,cz,drop,ao in ((190,28,30,0,0,.78),(216,25,26,0,0,.83),
                              (237,26,26.5,0,0,.92),(247,35,32,-1,4,.98)):
        points=[]
        for i in range(21):
            theta = (i/12 if i<=12 else 1+(i-12)/8) * pi/2
            st,ct=sin(theta),cos(theta)
            muscle = interp(i,[(0,-.5),(3,-.6),(5,1),(7,-.6),(10,0)])
            points.append((rx*st if i != 20 else 0,y+drop*ct,
                           cz+(rz+muscle)*ct,ao+.017*muscle-.037*st))
        ring = row(points)
        if prev:
            sew(prev,ring)
        prev = ring

    # Shoulder, clavicle, subclavicular plane and axillary folds.
    shoulder = [
        (0,257,37.5,.92),(5,259,39,.94),(12,260,41,.98),
        (20,261,42.5,1.02),(29,261,43,1.04),(39,260,42.7,1.04),
        (48,259,41,1.03),(55,258,39,1.01),(61,259,37,1.01),
        (66,260,35,.99),(71,265,32,.99),(82,260,20,1.01),
        (92,258,0,1.03),(82,260,-23,1.02),(71,265,-34,1.0),
        (63,259,-34,1.0),(53,255,-35,.99),(41,252,-36,.98),
        (28,250,-36,.97),(13,249,-35,.94),(0,249,-33,.93)]
    clavicle = [
        (0,279,52,1),(5,278,52,1),(12,276,52,.99),
        (20,274,51,.98),(29,272,50,.97),(39,270,49,.97),
        (48,269,47,.97),(55,268,45,.99),(61,269,43,1),
        (66,273,42,.99),(72,280,36,.98),None,None,None,
        (72,280,-39,.98),(63,271,-39,.97),(53,268,-42,.97),
        (41,266,-43,1),(28,264,-42,.98),(13,263,-41,.96),(0,262,-38,.92)]
    sternum = [
        (0,292,59,.98),(5,292,60,.99),(12,291,61,.99),
        (20,290,62,1.0),(29,289,62,1.01),(39,287,60,1.01),
        (48,286,57,1),(55,285,54,.99),(61,286,51,.99),
        (66,291,48,.97),(75,299,35,.91),None,None,None,
        (75,299,-37,.92),(64,292,-42,.98),(53,289,-45,.99),
        (41,286,-46,1.0),(28,284,-46,1.01),(13,283,-44,.98),(0,282,-41,.92)]
    underarm = [
        (0,304,62,.94),(4,304,65,.97),(10,303,68,.98),
        (17,301,70,1.0),(26,299,72,1.02),(36,298,72,1.03),
        (46,297,69,1.02),(54,297,65,1.01),(61,298,60,.99),
        (68,303,53,.96),(75,311,34,.88),(81,314,18,.82),
        (90,315,0,.79),(81,314,-19,.82),(75,311,-32,.88),
        (65,310,-41,.97),(54,308,-46,.99),(41,307,-49,1),
        (28,307,-50,1.01),(13,306,-48,.99),(0,306,-45,.92)]
    socket=[]
    for pts in [shoulder,clavicle,sternum,underarm]:
        r = row(pts)
        sew(prev,r)
        socket.append(r)
        prev=r
    a,b,c,d=socket
    opening = [a[12],a[11],a[10],b[10],c[10],d[10],d[11],
               d[12],d[13],d[14],c[14],b[14],a[14],a[13]]
    _arm(m,s,suf,opening,quad)

    # The centre and the sides of the neckline drop independently.
    rim = [
        (0,347,72,.97),(3,344,81,.98),(9,338,88,1),(16,332,92,1),
        (24,326,95,1),(34,320,95,1),(44,316,92,1),(54,313,86,1),
        (64,313,78,1),(72,316,67,1),(78,321,55,1),(81,328,38,1),
        (82,335,17,1),(81,342,-2,1),(77,348,-19,1),(69,353,-31,1),
        (59,357,-39,1),(46,359,-44,1),(31,361,-47,1),
        (15,362,-46,1),(0,363,-44,1)]
    for t in (.55,1):
        pts=[]
        for i, (a,b) in enumerate(zip(underarm,rim)):
            x,y,z,ao=[mix(u,v,t) for u,v in zip(a,b)]
            if i<12:
                z += sin(t*pi)*interp(i,[(0,-2),(1,0),(3,3),(6,1.5),(10,0)])
            shade=interp(i,[(0,.68),(1,.82),(2,.95),(4,1.03),(7,1.02),
                            (9,.97),(11,.86),(13,.87),(16,.99),(18,1),(20,.91)])
            pts.append((x,y,z,shade-(.07 if t==1 else 0)))
        r=row(pts)
        sew(prev,r)
        prev=r

    # Narrow raised piping, dark contact line and shaped cup panels.
    prev=row([(x,y,z,.78) for x,y,z,_ in rim],True,rim)
    for scale,dy,shade in [(1.012,-.9,.91),(1.025,.25,1),(1.026,1.6,.90)]:
        pts=[(x*scale,y+dy,17+(z-17)*scale,shade) for x,y,z,_ in rim]
        r=row(pts,True,rim)
        sew(prev,r)
        prev=r
    cups = [
        (0,356,78,.82),(4,355,87,.89),(10,352,96,.95),(17,348,103,.99),
        (26,345,106,1),(36,342,107,1),(46,340,106,1),(57,339,103,1),
        (67,340,99,1),(75,342,89,1),(81,344,74,.98),(85,347,52,.96),
        (85,352,18,.94),(82,356,-3,.95),(77,360,-21,.96),(69,364,-31,.98),
        (58,366,-39,.98),(45,369,-43,.99),(31,371,-45,.99),
        (15,372,-45,.99),(0,373,-44,.96)]
    lower = [
        (0,371,77,.91),(4,372,82,.92),(10,373,88,.95),(17,374,93,.96),
        (25,375,97,.97),(35,376,99,.95),(45,376,99,.95),(55,375,96,.97),
        (64,373,89,.99),(72,371,80,.99),(78,369,68,.98),(81,366,48,.96),
        (81,365,18,.95),(79,369,-2,.95),(74,372,-19,.96),(66,375,-30,.97),
        (55,378,-36,.99),(43,380,-40,.99),(29,381,-42,.99),
        (14,382,-42,1),(0,383,-41,.96)]
    crest = []
    for i,(a,b) in enumerate(zip(cups,lower)):
        x,y,z,ao=[mix(u,v,.48) for u,v in zip(a,b)]
        bulge=interp(i,[(0,0),(2,2.2),(5,5.4),(7,4.7),(10,2.5),(12,0)])
        crest.append((x+.2*bulge,y,z+bulge,ao))
    for pts in (cups,crest,lower):
        r=row(pts,True)
        sew(prev,r)
        prev=r

    # The fitted bodice opens into a short, gently scalloped flared hem.
    # Each section is specified as Y, half-width, front, back and fold depth.
    arc = [0,.048,.12,.21,.31,.43,.55,.67,.78,.875,.945,.987,1]
    arc += [cos(pi*i/16) for i in range(1,9)]
    arc[20]=0
    hem_sections=[]
    for y,rx,front,back,fold in [
            (388,69,78,-39,0),(406,64,74,-33,0),(435,61,72,-27,0),
            (453,63,73,-29,0),(474,72,76,-37,.12),(510,92,81,-53,.45),
            (551,106,85,-68,.75),(589,114,90,-69,1.5),
            (624,119,92,-66,2.6),(653,124,94,-64,3.9)]:
        cy=(front+back)*.5
        depth=(front-back)*.5
        pts=[]
        for i,f in enumerate(arc):
            angle = (i/12 if i<=12 else 1+(i-12)/8) * pi/2
            ripple = .62*sin(11*angle*s)+.45*cos(16*angle)+.25*cos(7*angle*s)
            g=sqrt(max(0,1-f*f)) * (1 if i<=12 else -1)
            x=f*(rx+fold*ripple)
            z=cy+g*(depth+fold*ripple)
            h=y
            shade=.985+.012*min(1,fold)*ripple
            if y==388 and i<12:
                z+=interp(i,[(0,-1),(2,1),(5,8),(7,10),(10,3),(12,0)])
                h+=interp(i,[(0,-4),(5,2),(8,0),(12,-6)])
                shade-=.09
            if i>12 and 474<=y<=589:
                z-=interp(i,[(12,0),(15,1),(17,4.5),(18,5),(20,0)])*min(1,fold)
            if y>=510:
                shade -= max(0,-ripple)*.02*fold
            if y==653:
                h+= -4*cos(angle*8)+2*sin(13*angle*s)+1.8*cos(20*angle)
                if i in (10,14):
                    h-=8
            pts.append((x,h,z,shade))
        if y>=510:
            hem_sections.append(pts)
        r=row(pts,True)
        sew(prev,r)
        prev=r
        if y == 406 and s > 0:
            # Duplicate the UV row where the mirrored bodice meets the skirt.
            prev=row(pts,True,[(x,406.01,z,a) for x,_,z,a in pts])
    lining=[(x*.981,y-.4,15+(z-15)*.981,.74) for x,y,z,_ in pts]
    r=row(lining,True,pts)
    sew(prev,r)
    # Inner hem faces inward and remains visible from a lower viewpoint.
    for section in reversed(hem_sections[:-1]):
        lining=[(x*.977,y,11+(z-11)*.977,.60) for x,y,z,_ in section]
        inner=row(lining,True,section)
        sew(r,inner)
        r=inner


def _arm(m,s,suf,opening,quad):
    upper,fore,palm = (n+suf for n in ('Arm','Forearm','Hand'))
    clav='Clavicle'+suf
    m.bones[clav]=pos(s*26,267,2)
    m.bones[upper]=pos(s*95,287,0)
    m.bones[fore]=pos(s*203,292,-2)
    m.bones[palm]=pos(s*332,294,1)
    skinning=[(121,upper),(174,upper),(229,fore),(320,fore),(345,palm)]

    def bridge(a,b):
        for i in range(len(a)):
            quad(a[i-1],a[i],b[i],b[i-1])

    def cap(ring,pt,bone,col):
        end=m.v(pos(s*pt[0],pt[1],pt[2]),col,bone)
        for i in range(len(ring)):
            if s==1:
                m.tri(ring[i-1],ring[i],end)
            else:
                m.tri(ring[i],ring[i-1],end)

    prev=opening
    # Deltoid, biceps, elbow, extensor belly, wrist, metacarpals.
    for x,y,z,ry,rz,twist in [
        (106,287,0,26,25,0),(125,290,0,22,24,0),
        (148,291,.5,21,23,0),(181,292,-.5,18.5,20,-.02),
        (195,292,-1,17.8,18,-.02),(203,292.5,-2,17.3,17.5,0),
        (212,293,-1,18.1,18,.04),(240,293.5,.5,20,21,.07),
        (273,294,2,16.6,18,.10),(304,294,2,13.3,15.7,.12),
        (327,294,1,10.9,14.5,.13),(336,294,1,10.3,14.3,.11),
        (351,294.5,2,10.2,20.1,.07),(365,294.5,1,8.4,22,.04),
        (374,294.8,.5,6.7,20,.04)]:
        ring=[]
        bone=weights(x,skinning)
        if x==106:
            bone={upper:.8,clav:.2}
        for i in range(14):
            t=i*pi/7
            ct,st=cos(t),sin(t)
            xx=x
            yy=y-ry*ct + rz*st*twist
            zz=z+rz*st
            shade=1-.09*max(0,-ct)-.025*abs(st)
            if x==106:
                xx-=6*max(0,-ct)
                shade-=.04*max(0,-ct)
            elif x==125:
                xx-=4*st
            elif x<=181:
                zz+=max(0,st)*1.4
            elif x==203:
                zz+=min(st,0)*1.9
                shade-=.03*max(st,0)
            elif x==240:
                yy-=st*ct*1.6
            elif x>=351:
                # Flatten the palm and slope the row of knuckles.
                yy=y-ry*(1 if ct>=0 else -1)*abs(ct)**.68 + rz*st*twist
                zz=z+rz*(1 if st>=0 else -1)*abs(st)**.79
                xx+=min(1,(x-351)/22)*(2.8*st-1.4*st**2)
                shade+=.014*cos(zz*.59)*max(0,ct)
            ring.append(m.v(pos(s*xx,yy,zz),skin(shade),bone))
        bridge(prev,ring)
        prev=ring
    cap(prev,(378,294.5,.4),palm,skin(.92))

    # Fingers are shaped from proximal to distal phalanx, with their own
    # pivots. The thumb's axis rolls toward the palm as its tip drops.
    for name,x0,y0,z0,x1,y1,z1,radius in [
            ('Thumb',344,296,8.5,395,310,35,7.1),
            ('Index',367,295,14.8,423,303,21,5.6),
            ('Middle',369,294,5.0,428,302,6.3,5.7),
            ('Ring',367,294,-5.1,422,303,-7,5.25),
            ('Little',364,294,-14.5,409,304,-20,4.65)]:
        finger=name+suf
        thumb=name=='Thumb'
        m.bones[finger]=pos(s*(x0+3),y0,z0)
        prev=None
        nail=[]
        for f,r,dip in [(0,.72,0),(.20,1.02,-.8),(.47,.91,-.75),
                        (.66,.84,-.45),(.79,.8,-.18),(.935,.71,0),(.975,.48,0)]:
            x=mix(x0,x1,f)
            y=mix(y0,y1,f)+dip
            z=mix(z0,z1,f)
            roll=.03
            if thumb:
                y+=2.7*sin(f*pi)
                z+=7*sin(f*pi)
                roll=.72+.45*f
            dy,dz=-cos(roll),sin(roll)
            bone={palm:.68,finger:.32} if f==0 else finger
            ring=[]
            for i in range(8):
                theta=i*pi/4
                h,w=cos(theta)*radius*r,sin(theta)*radius*r
                shade=.99-.08*max(0,-cos(theta))-.05*abs(sin(theta))
                if f==0:
                    shade-=.07
                ring.append(m.v(pos(s*x,y+h*dy+w*dz,z+h*dz-w*dy),skin(shade),bone))
            if prev:
                bridge(prev,ring)
            if f>=.66:
                patch=[]
                width={.66:.26,.79:.57,.935:.54,.975:.32}[f]
                polish=(255,223,216) if f>=.935 else (246,176,161)
                for offset in (-width,0,width):
                    h=radius*r*(1.035-.4*abs(offset))+.09
                    w=radius*r*offset
                    patch.append(m.v(pos(s*x,y+h*dy+w*dz,z+h*dz-w*dy),polish,finger))
                if nail:
                    for j in (0,1):
                        quad(nail[j],nail[j+1],patch[j+1],patch[j])
                nail=patch
            prev=ring
        cap(prev,(x1,y1,z1),finger,skin(.97))


def _lacing(m):
    """Double satin braid on the fitted back panel and a shallow basque."""
    def surface(x,y):
        rear=interp(y,[(373,-44),(383,-41),(388,-39),(406,-33),
                       (435,-27),(453,-29),(474,-37),(510,-53)])
        curve=interp(y,[(383,.006),(406,.0064),(435,.0068),
                        (453,.0065),(474,.0044),(510,.0024)])
        return rear+curve*abs(x)*max(13,abs(x))+.008*max(0,abs(x)-24)**2

    def strip(points,radius,rise):
        prev=None
        for j,(x,y) in enumerate(points):
            x0,y0=points[max(0,j-1)]
            x1,y1=points[min(len(points)-1,j+1)]
            dx,dy=x1-x0,y1-y0
            length=sqrt(dx*dx+dy*dy)
            line=[]
            for t,depth,col in [(-1,0,'#9b6547'),(-.1,.5,'#ffe4b9'),(1,0,'#c68f68')]:
                u=x-radius*t*dy/length
                v=y+radius*t*dx/length
                z=surface(u,v)-rise-depth
                line.append(m.v(pos(u,v,z),col,weights(v,TORSO)))
            if prev:
                for i in (0,1):
                    m.quad(prev[i],line[i],line[i+1],prev[i+1])
            prev=line

    loops=[(15,384),(14,398),(12.5,412),(11,426),(10,440),
           (9,454),(8,468),(7,482),(5,495)]
    for sign in (-1,1):
        strip([(sign*x,y) for x,y in loops],2.25,1.15)
        for (x,y),(u,v) in zip(loops,loops[1:]):
            strip([(sign*x,y),(0,(y+v)*.5),(-sign*u,v)],1.15,2.9+sign*.45)
        strip([(0,501),(sign*14,497),(sign*30,492),(sign*45,486),
               (sign*55,480)],2.4,1.7)
