"""Mirrored legs and champagne T-strap sandals. Local pattern dimensions in mm."""
from math import cos, sin, pi, floor, sqrt


def _mix(a, b, t):
    return tuple(x + (y - x)*t for x, y in zip(a, b))


def _tone(rgb, f):
    return tuple(min(255, round(c*f)) for c in rgb)


def _add(p, offset):
    return tuple(a+b for a,b in zip(p,offset))


def _cross(a,b):
    return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])


def _unit(v, scale=1):
    k=scale/max(1e-8, sqrt(sum(x*x for x in v)))
    return tuple(x*k for x in v)


def _sub(a,b):
    return tuple(x-y for x,y in zip(a,b))


# y, lateral centre, depth, half-width, front radius, rear radius, skin tone.
# The inside head of the calf is a little lower than the outside head.
_LEG = (
    (870,95, 0,73,76,76,.77),
    (840,95, 6,77,82,82,.78),
    (800,95,12,79,89,89,.80),
    (760,95,19,80,93,93,.84),
    (720,95,26,80,94,94,.88),
    (680,94,32,78,92,92,.96),
    (580,90,39,63,76,76,1.0),
    (522,86,41,53,66,61,.99),
    (492,84,40,49,62,57,.97),
    (472,83,39,48,60,57,.97),
    (450,84,35,47,54,56,.96),
    (414,87,24,53,54,65,.99),
    (376,90,17,57,54,70,1.0),
    (336,89,15,52,51,65,1.0),
    (270,84,12,42,44,55,.99),
    (213,81,12,33,40,44,.98),
    (178,79,13,29,37,39,.98),
)

# A section runs around the ankle then turns into a transverse foot section.
# Rows specify width, centre offset, and (height,depth) from instep to sole.
# The sandal pattern is sampled directly on this same surface.
_FOOT = (
    (30, 0, ((154,54),(154,49),(154,33),(154,13),(154,-6),(154,-20),(154,-26))),
    (33, 0, ((135,64),(135,57),(135,39),(134,13),(134,-9),(134,-23),(134,-31))),
    (32, 0, ((118,74),(117,68),(113,52),(110,20),(111,-12),(110,-29),(110,-38))),
    (32, 0, ((100,85),(99,80),(94,61),(90,33),(92,5),(94,-21),(95,-35))),
    (33,-1, ((84,99),(83,94),(77,80),(70,56),(72,39),(76,22),(82,7))),
    (36, 0, ((68,115),(66,110),(60,98),(49,82),(48,73),(52,65),(54,62))),
    (42, 1, ((53,135),(51,132),(44,126),(28,114),(18,107),(13,104),(11,102))),
    (45, 1, ((40,152),(38,153),(34,149),(22,142),(14,141),(10,138),(9,137))),
    (43, 0, ((32,161),(32,160),(28,157),(20,156),(14,155),(11,153),(10,153))),
)

# Sole cross sections from rear to toe, measured along the same shoe last.
# z, top, bottom, radius, offset
_SOLE = (
    (-42,97,90, 6,0), (-38,96,88,20,0), (-25,94,85,30,0),
    (-10,91,81,34,0), (  8,85,74,34,0), (30,77,65,33,0),
    ( 54,63,50,33,1), ( 72,46,32,35,2), (90,25,12,40,2),
    (104,14, 3,44,2), (117,10, 0,47,2), (141,10, 0,48,1),
    (160,10, 0,46,0), (176,11, 1,43,-3),(189,12, 2,37,-8),
    (198,13, 3,28,-14),(204,14,4,16,-18),(207,14,5,6,-19),
)


def build(m, cfg):
    for side, suffix in ((-1,'.R'), (1,'.L')):
        _leg(m, side, suffix)


def _leg(m, side, suffix):
    thigh, shin, boot, toe = (s+suffix for s in ('Leg','Shin','Boot','Toe'))
    skin=(235,173,133)

    def world(p):
        x,y,z=p
        return (side*x*.001, y*.001, z*.001)

    # Turn each forefoot out slightly. Keep the centre of the ankle in place.
    def last(p):
        u,y,z=p
        return (79+u+.045*max(0,z-34),y,13+(z-13)*.884-.04*u)

    m.bones[thigh]=world((95,870,0))
    m.bones[shin]=world((83,476,39))
    m.bones[boot]=world((79,145,13))
    m.bones[toe]=world(last((0,25,139)))

    def foot(p,c,weight=None):
        if weight is None:
            t=min(1,max(0,(p[2]-126)/30))
            weight=boot if t==0 else toe if t==1 else {boot:1-t,toe:t}
        return m.v(world(last(p)),c,weight)

    def quad(a,b,c,d):
        m.quad(a,b,c,d) if side==1 else m.quad(a,d,c,b)

    def cap(r,top=True):
        order=r if top==(side==1) else r[::-1]
        for b,c in zip(order[1:],order[2:]):
            m.tri(order[0],b,c)

    def link(a,b):
        if a is not None:
            for i in range(len(a)):
                quad(a[i-1],b[i-1],b[i],a[i])

    prev=None
    for y,x,z,rx,fwd,back,shade in _LEG:
        ring=[]
        t=max(0,min(1,(515-y)/78))
        weight=thigh if t==0 else shin if t==1 else {thigh:1-t,shin:t}
        if y==178:
            weight={shin:.78,boot:.22}
        for i in range(12):
            a=i*pi/6
            s,c=sin(a),cos(a)
            knee=max(0,1-abs(y-482)/44)
            calf=max(0,1-abs(y-374)/90)
            height=y - knee*(9*c+3*s) + calf*6*s
            # A bony kneecap, shin ridge, flatter inner adductors and Achilles.
            width=rx*s
            if y>520:
                width+=max(0,-s)*max(0,c)*4
            if 210<y<380 and c<0:
                width*=1-.12*abs(c)
            depth=z+c*(fwd if c>0 else back)
            depth+=max(0,c)**8 * (4*knee+2*calf)
            inner=max(0,-s)*max(0,min(1,(y-485)/180))
            tone=shade*(1-.13*inner**3-.055*knee*max(0,-c)+.017*max(0,c))
            ring.append(m.v(world((x+width,height,depth)),_tone(skin,tone),weight))
        if prev is None:
            cap(ring)
        link(prev,ring)
        prev=ring

    def node(i,j):
        width,shift,yz=_FOOT[i]
        k=abs((j+6)%12-6)
        y,z=yz[k]
        sign=1 if j%12<=6 else -1
        # Broaden the plantar contact, and lift the inside edge of the arch.
        u=width*sin(k*pi/6)
        if i>=4 and k>3:
            u*=1.08
        if sign<0 and k>=3 and i in (4,5):
            y+=2
        return (shift+sign*u,y,z)

    def surface(t,j):
        i=min(len(_FOOT)-2,max(0,floor(t)))
        k=floor(j)
        return _mix(*(_mix(node(r,k),node(r,k+1),j-k) for r in (i,i+1)),t-i)

    for i in range(len(_FOOT)):
        ring=[]
        for j in range(12):
            k=min(j,12-j)
            ao=.99-.10*(k/6)**2
            if i>=4 and k>=4:
                ao-=.09
            if i==8:
                ao-=.07
            ring.append(foot(node(i,j),_tone(skin,ao),{shin:.42,boot:.58} if i==0 else None))
        link(prev,ring)
        prev=ring
    cap(prev,False)

    # Individual toes with a curved, pale rose lacquer plate on each nail.
    for x,w,h,tip in ((-31,12.2,11.4,200),(-10,9.5,10.7,198),
                      (7,8.5,9.5,193),(22,7.6,8.8,185),(35,6.8,7.8,175)):
        prev=None
        def digital(u,v,t):
            return (x*(.93+.07*t)+u,9.7+h+v+2*t,146+(tip-146)*t)
        for t,r in ((0,.87),(.38,1),(.71,.98),(.91,.9),(1,.61)):
            ring=[]
            for j in range(8):
                a=j*pi/4
                p=digital(w*r*sin(a),h*(r*cos(a)-max(0,t-.71)*.5),t)
                tone=.9+.10*cos(a)-.06*abs(sin(a))-.05*(t==0)
                ring.append(foot(p,_tone(skin,tone),toe))
            if prev is None:
                cap(ring)
            link(prev,ring)
            prev=ring
        cap(prev,False)
        nails=[]
        for t,r,v,c in ((.59,.54,1.03,'#d78974'),(.73,.64,1.03,'#efb2a0'),
                        (.89,.61,.89,'#ffcfbd'),(.95,.48,.75,'#fce6d9')):
            row=[foot(digital(w*r*b,h*(v-.12*abs(b)),t),c,toe) for b in (-1,0,1)]
            if nails:
                for j in (0,1):
                    quad(nails[-1][j],row[j],row[j+1],nails[-1][j+1])
            nails.append(row)
        rim=([row[0] for row in nails]+[nails[-1][1]]+
             [row[2] for row in reversed(nails)]+[nails[0][1]])
        bed=foot(digital(0,h*.52,.76),'#b76f56',toe)
        if side>0:
            rim.reverse()
        for j in range(len(rim)):
            m.tri(rim[j-1],rim[j],bed)

    # Leather outsole, burnished welt and piping. The changing cross section
    # carries the arch into a thin forefoot and a slightly lifted toe spring.
    prev=None
    for z,top,bottom,r,dx in _SOLE:
        ring=[]
        for sign in (1,-1):
            arc=((r-2,top,'#dfab84'),(r,top-1.5,'#ffdda2'),
                 (r,bottom+2,'#926039'),(r-1.5,bottom,'#573726'))
            if sign<0:
                arc=arc[::-1]
            for u,y,c in arc:
                ring.append(foot((dx+u*sign,y,z),c))
        if prev is None:
            cap(ring)
        link(prev,ring)
        prev=ring
    cap(prev,False)

    # Heel cup flares into the sole. A darker rubber tip meets the floor.
    prev=None
    for y,z,rx,rz,c in (
        (89,-16,27,22,(153,105,66)), (79,-15,23,22,(139,91,52)),
        (66,-13,14,14,(121,80,50)), (49,-12,8,8,(151,108,69)),
        (24,-13,5,5,(194,148,95)), ( 5,-14,5.4,5.4,(245,192,136)),
        ( 4,-14,5.8,5.8,(74,46,26)), ( 0,-14,5.8,5.8,(55,35,26))
    ):
        ring=[]
        for j in range(10):
            a=2*pi*j/10
            p=(rx*sin(a),y,z+rz*cos(a))
            ring.append(foot(p,_tone(c,1+.18*cos(3*a)+.10*cos(5*a))))
        if prev is None:
            cap(ring)
        link(prev,ring)
        prev=ring
    cap(prev,False)

    def on_skin(t,j):
        p=surface(t,j)
        down=_sub(surface(t+.05,j),surface(t-.05,j))
        across=_sub(surface(t,j+.05),surface(t,j-.05))
        return p,_unit(_cross(down,across))

    def strap(path,width,seed=0,loop=False):
        # A thin closed ribbon. Paint alternating reflections across its crest.
        first=prev=None
        flash=('#ffe9cd','#bc8653','#fff3d5','#b78050','#f5c599',
               '#fffdfb','#edbe91','#cc9364','#fffbea')
        for i,(p,n) in enumerate(path):
            if loop:
                tangent=_sub(path[(i+1)%len(path)][0],path[i-1][0])
            else:
                tangent=_sub(path[min(i+1,len(path)-1)][0],path[max(0,i-1)][0])
            across=_unit(_cross(n,tangent),width/2)
            c=flash[(seed+i)%len(flash)]
            ring=[]
            for w,d,color in ((0,2.6,c),(1,2.3,flash[(seed+i+2)%len(flash)]),
                              (1,-.7,'#6f4422'),(-1,-.7,'#62361f'),(-1,2.3,'#ba834e')):
                q=tuple(x+u*w+v*d for x,u,v in zip(p,across,n))
                # Match the weight gradient of the skin under the ankle strap.
                k=min(.55, max(0, .42*(q[1]-135)/19)) if q[2]<65 else 0
                ring.append(foot(q,color,{shin:k,boot:1-k} if k else None))
            if prev is None:
                first=ring
                if not loop:
                    cap(ring)
            link(prev,ring)
            prev=ring
        if loop:
            link(prev,first)
        else:
            cap(prev,False)

    def mount(z,sign):
        # Interpolate the exact edge, including the asymmetric medial waist.
        for a,b in zip(_SOLE,_SOLE[1:]):
            if a[0]<=z<=b[0]:
                _,top,_,r,dx=_mix(a,b,(z-a[0])/(b[0]-a[0]))
                return ((dx+(r-1.5)*sign,top-4,z),(sign,0,0))
        raise ValueError("Strap outside sole")

    # V-shaped ankle strap and side stays.
    ankle=[on_skin(.24+.94*max(0,cos(j*pi/6)),j) for j in range(-6,6)]
    strap(ankle,7,3,loop=True)
    for sign in (-1,1):
        stay=[on_skin(t,sign*j) for t,j in
              ((.23,3.5),(.95,3.38),(2,3.42),(2.85,3.69))]
        stay.append(mount(12,sign))
        strap(stay,7.5,4)

    # Twin bands wrap the vamp and metatarsals and end on the sole edge.
    for t,drop,width,end in ((5.52,.51,8,78),(6.8,.68,9,119)):
        path=[on_skin(t-drop*(j/3)**2,j) for j in (-3,-2,-1,-.5,0,.5,1,2,3)]
        strap([mount(end,-1),*path,mount(end,1)],width,1)

    strap([on_skin(t,0) for t in (1.18,2,3,4,5,5.52)],6)

    # Faceted gold settings at the T intersections and outer ankle clasp.
    for t,j,radius in ((1.18,0,5.1),(5.52,0,4.7),(.24,3.5,5.2)):
        p,n=on_skin(t,j)
        axis=_unit(_cross((0,1,0),n))
        other=_cross(n,axis)
        prev=None
        for r,h,colors in ((radius,2,('#b67b43','#faca8c')),
                           (radius*.87,4,('#fff5cf','#de995e')),
                           (radius*.54,5,('#f1ce9f','#fff9ef'))):
            ring=[]
            for k in range(8):
                a=pi*k/4
                q=tuple(x+h*u+r*(v*cos(a)+w*sin(a)) for x,u,v,w in zip(p,n,axis,other))
                skin_mix=.42*(p[1]-135)/19
                weight={shin:skin_mix,boot:1-skin_mix} if skin_mix>0 else None
                ring.append(foot(q,colors[k%2],weight))
            if prev is not None:
                link(ring,prev)
            else:
                cap(ring,False)
            prev=ring
        cap(prev)
