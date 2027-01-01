"""Part lines are splines shared by adjacent polygonal locks. The roots
follow Head. Weight gradually moves to the chest below the nape."""
from math import pi,sin,cos
import numpy as np
from head import local,connect
# Each control row runs from hairline through temple to the centre back.
ROWS=[
[(0,194,85),(0,180,80),(0,166,64),(0,153,42),(0,145,18),(0,143,-8),(0,145,-32),(0,149,-52),(0,156,-70),(0,165,-83),(0,178,-97),(0,192,-108)],
[(27,201,86),(27,185,83),(27,170,68),(27,155,45),(27,147,18),(26,144,-8),(25,146,-32),(24,150,-53),(21,157,-71),(17,166,-86),(10,180,-99),(0,193,-109)],
[(51,227,76),(56,207,78),(59,191,66),(59,179,45),(59,169,18),(57,163,-9),(54,163,-41),(48,167,-67),(39,175,-85),(28,182,-96),(14,192,-106),(0,203,-113)],
[(64,268,62),(72,249,70),(80,232,56),(86,221,39),(88,214,14),(86,206,-17),(80,199,-51),(69,198,-75),(55,201,-97),(39,207,-109),(20,214,-115),(0,220,-119)],
[(68,306,57),(80,298,66),(92,287,54),(99,273,34),(102,265,10),(101,259,-20),(96,254,-53),(85,251,-80),(70,251,-100),(51,253,-114),(27,255,-121),(0,258,-124)],
[(75,362,53),(92,355,60),(105,347,41),(111,339,16),(112,332,-10),(108,323,-43),(99,315,-68),(90,311,-92),(72,307,-109),(51,305,-122),(28,303,-128),(0,302,-130)],
[(81,424,66),(98,416,57),(114,414,36),(119,405,1),(118,400,-35),(110,394,-69),(96,387,-95),(83,380,-114),(68,373,-126),(48,367,-137),(25,361,-141),(0,360,-142)],
[(72,477,101),(95,481,90),(120,475,76),(128,462,24),(140,457,-54),(122,465,-109),(109,469,-130),(92,466,-142),(74,462,-150),(51,457,-153),(26,456,-155),(0,455,-155)],
[(57,510,125),(103,550,144),(138,559,111),(148,541,67),(156,541,-88),(144,557,-129),(127,561,-149),(103,565,-158),(80,571,-164),(54,571,-169),(27,572,-172),(0,574,-172)],
[(54,528,137),(123,653,175),(169,695,109),(175,656,62),(179,717,-102),(164,735,-139),(132,741,-155),(116,762,-168),(89,744,-181),(52,758,-184),(30,743,-186),(0,762,-190)]
]
def build(m,c):
    for side in (-1,1):
        a=np.array(ROWS,dtype=float)
        # Longer lock over the subject's left collarbone; other side swept back.
        if side<0:
            a[-2,0]=[60,503,114]
            a[-1,0]=[48,522,130]
            a[-2,1]=[96,516,117]
            a[-1,1]=[96,550,140]
            a[-2,2]=[121,522,98]
            a[-1,2]=[115,562,131]
            a[-2:,3]=[[152,543,55],[178,662,30]]
        else:
            a[-2,0]=[64,499,117]
            a[-1,0]=[51,525,131]
            a[-2,1]=[101,548,157]
            a[-1,1]=[135,649,182]
            a[-2,2]=[135,550,137]
            a[-1,2]=[157,697,145]
        # Keep the front tresses in front of the clavicles. Preserve an open
        # slit between those tresses and the hair that falls down the back.
        a[6,:5,2]=[79,84,74,43,-53]
        a[7,:5,2]=[115,124,105,89,-106]
        a[8,:5,2]=[147,165,159,115,-121]
        a[9,:5,2]=[163,211,187,149,-122]
        a[6:10,3,0]-=[3,6,13,15]
        a[2:6,0,0]-=[4,4,4,4]
        if side<0:
            a[8:10,2:4,1]=[[508,493],[549,522]]
            a[9,:4,2]=[157,175,161,141]
            a[9,:4,0]=[50,82,99,129]
        else:
            a[8,:4,0]=[65,102,134,145]
            a[9,:4,0]=[48,107,155,167]
            a[9,:4,1]=[514,633,753,730]
            a[9,:4,2]=[153,228,213,182]
        a[9,4:,1]+=[21,-24,25,-21,25,-6,14,-12] if side>0 else [-15,19,-32,-9,7,18,-7,-12]
        a[9,4:,0]+=[0,-3,14,-5,9,-11,2,0]
        a[:,5:,2]-=np.array([0,3,12,17,24,23,21,14,9,4])[:,None]*np.linspace(0,1,7)
        # The two swaths separate over a shoulder, not over an empty space.
        a[6,3:5]=[[119,451,27],[122,449,-46]]
        a[7,3]=[127,489,86]
        a[7,4]=[125,484,-85]
        a[7:,4:,2]+=np.array([6,12,16])[:,None]
        a[5,3:5,1]+=[21,27]
        a[0:5,0,2]+=[4,5,6,9,6]
        a[1:4,1,2]+=[3,4,3]
        a[2:6,0,0]-=[1,2,1.5,1.]
        a[1:5,:,1]+=np.array([1,0,-1,-2])[:,None]
        a[0,:,1]+=1
        a[1,:,1]+=1
        a[2,3:9,1]-=2
        if side>0:
            a[9,1:4,0]+=[2,12,2]
            a[9,1:4,2]=[215,194,150]
            a[8,0,1]-=1
            a[8,3,2]+=10
        else:
            a[8,0:4,2]=[142,148,135,109]
            a[9,0:4,2]=[155,161,135,116]
            a[9,0:4,1]=[510,536,569,522]
        a[3:6,0,2]-=[4,9,7]
        a[1,0,1]+=4
        a[2,0,0]-=2
        a[1,3:7,1]+=1.2
        a[0,3:7,1]-=2
        a[5:9,0:3,0]+=np.array([0,2,-2,-6])[:,None]
        a[9,0,0]-=12
        a[9,1,0]-=6
        a[3:6,1,2]-=[2,6,4]
        a[3:6,0,0]+=[2,2,1]
        a[1:,0,0]+=c['hair_opening_mm']
        a[2:,1,0]+=.4*c['hair_opening_mm']
        a[1:,:,0]*=side
        a[:,:,1]+=np.maximum(0,a[:,:,1]-430)*(c['hair_length']-1)
        a[0,:,0]=0
        def vert(p,u,v,b=.99):
            x,y,z=p
            t=np.clip((y-340)/210,0,1)
            b*=.92+.08*np.clip((y-145)/70,0,1)
            b*=.87+.13*np.clip(abs(x)/13,0,1) if y<188 else 1.
            return m.v(local(x,y,z),(255*b,)*3,{'Head':1-t,'Chest':t},(30+u*69,1000+v*934))
        # Soft ridges in the width of each lock, with separate pointed ends.
        def point(i,j,u):
            f=(1-u)*a[i,j]+u*a[i,j+1]
            if i:
                n=np.array([f[0],min(0,(f[1]-240)*1.9),f[2]])
                f+=(sin(pi*u)*3.0)*n/(np.linalg.norm(n)+.1)
                f[0]+=side*sin(.86*i+.7*j)*.7
            return f
        last=None
        # Spline midpoints soften the coarse polygonal kinks in profile.
        def sample(t,j,u):
            i=int(t)
            if i==t: return point(i,j,u)
            p,q,r,s=[point(k,j,u) for k in (max(0,i-1),i,i+1,min(9,i+2))]
            return (q+r)*.5625-(p+s)*.0625
        for i in np.arange(17)*.5:
            ring=[]
            for j in range(11):
                for u in [0,.5]:
                    ring.append(vert(sample(i,j,u),j+u,i/9,.915+.072*sin(pi*u)))
            ring.append(vert(sample(i,10,1),11,i/9))
            if last and i>6:
                connect(m,last[:7],ring[:7],side>0)
                connect(m,last[8:],ring[8:],side>0)
                if i==6.5:
                    p=vert(np.array([119*side,457,1]),3.55,.72,.85)
                    for f,g in [(last[6],last[7]),(last[7],last[8]),(ring[6],last[6]),(last[8],ring[8])]:
                        m.tri(f,g,p) if side<0 else m.tri(g,f,p)
            else:
                connect(m,last,ring,side>0)
            last=ring
        for j in range(11):
            if j==3: continue
            prev=last[2*j:2*j+3]
            for t in (.52,.87,1.):
                ring=[]
                for u in (0,.5,1):
                    k=.5+.25*sin(j*12+side*4)
                    narrow=t**(2.1+cos(j*5.1))*.975 if j<=2 else t**(7+3*cos(j*5.1))*.91
                    w=u*(1-narrow)+k*narrow
                    p=(1-t)*point(8,j,w)+t*point(9,j,w)
                    p[1]+=t*t*(15*sin(j*4.21+side)+6*(1-abs(2*u-1)))
                    p[0]+=side*sin(t*pi)*cos(j+1)*6.3
                    if j<=2:
                        p[2]+=sin(t*pi)*7
                        p[1]+=t**2*(9+sin(j*16)*14)
                        p[0]-=side*t*4
                    elif j>4:
                        p[0]+=side*t*sin(j*32.+side)*10
                        p[2]+=t**3*(sin(j)*4+3)
                    ring.append(vert(p,j+u,(8+t)/9,.90+.1*sin(pi*u)))
                prev=connect(m,prev,ring,side>0)
        # Inner, shaded curtain. Only the outside edge spans to the nape.
        last=None
        for i in range(4,10):
            ring=[]
            for j in (4,5,7,9,11):
                p=a[i,j].copy()
                p[0]*=.79
                p[2]+=np.interp(j,[4,5,7,11],[-16,4,19,29])
                if i==9:p[1]-=29+15*cos(j*2.8)
                ring.append(vert(p,j,i/9,.72))
            last=connect(m,last,ring,side<0)
        # Dark root and a small highlight on either side of the central part.
        prev=None
        for j in range(9):
            p=a[0,j].copy()
            p[2]+=max(0,2.5-.49*j)
            p[1]-=max(0,min(.35,.27*j))
            q=p.copy()
            q[0]+=side*(.64+.62*sin(pi*j/10))
            part=[m.v(local(*p),'#cfad85','Head'),m.v(local(*q),'#a37a57','Head')]
            prev=connect(m,prev,part,side>0)
        # Thin flyaways with individual paths, cut to fine points.
        for j,off in [(0,.06),(1,.32),(2,.65),(4,.5),(5,.7),(7,.16),(8,.4),(9,.52)]:
            last=None
            for i in range(1,10):
                p=point(i,j,off)
                n=np.array([p[0],min(0,p[1]-240),p[2]])
                n=n/(np.linalg.norm(n)+.1)
                offset=np.array([-n[2],0,n[0]])
                r=1.1+(1+sin(j*16))*1.25
                if i==9:
                    p[1]+=20*cos(3*j+side)
                    r=.17
                p+=n*(1+np.clip((i-2)*.55,0,2.5))
                p+=offset*3*sin(j+.55*i)
                ring=[vert(p+f*r*offset,j+off+f*.033,i/9,1) for f in (-1,1)]
                last=connect(m,last,ring,side>0)
