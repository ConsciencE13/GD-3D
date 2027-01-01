"""Parametric head in local sheet units, looking along +Z. Jaw, eyes and
mouth are local space deformations of one skin, including the profile."""
from math import sin,cos,pi,exp,sqrt
import numpy as np

K=.241/255
def local(x,y,z):
    return (x*K,1.7-(y-142)*K,z*K)

def gauss(t,scale):
    return exp(-(t/scale)**2)

# image row, half width, centre, midface plane, occiput, central relief
SECTIONS=[
(149,  7, -8,  0,-18,0), (155, 33,-9, 31,-43,0),
(167, 52,-10, 56,-65,0), (182, 68,-9, 73,-84,0),
(197, 78,-7,82,-94,0), (218,84,-6,85,-100,0),
(238, 87,-5,88,-102,0), (250,87,-5,89,-102,1),
(259, 86,-5,88,-102,1), (269,85,-5,84,-101,4),
(277,84,-4,83,-99,6), (284,84,-3,84,-97,7),
(292,84,-3,85,-94,11), (301,83,-2,86,-91,17),
(307,82,-1,86,-88,21), (312,81,0,86,-84,23),
(317,80,1,86,-80,21), (321,79,2,86,-76,13),
(325,78,3,87,-72,6), (331,77,6,87,-63,6),
(336,76,8,87,-54,9), (340,75,10,86,-47,8),
(345,73,13,85,-37,4), (350,72,15,85,-28,4),
(355,70,18,85,-17,8), (359,68,21,85,-8,9),
(364,64,24,85,0,5), (369,58,29,85,10,2),
(375,51,33,85,18,3), (382,43,40,86,26,4),
(388,34,49,86,34,4), (393,25,57,83,43,1),
(396,15,64,80,53,0), (397,6,67,74,62,0)]

def connect(m,row,new,flip=False):
    if row:
        for a,b,c,d in zip(row,row[1:],new[1:],new):
            if flip: m.quad(d,c,b,a)
            else: m.quad(a,b,c,d)
    return new

def head(m,c):
    # Extra samples either side of the philtrum and at eye corners.
    half=[0,.082,.155,.24,.345,.48,.64,.80,.98,1.19,1.4,1.64,1.94,2.25,2.55,2.84,pi]
    angles=[-a for a in reversed(half[1:])]+half[:-1]
    row=None
    for y,r,mid,front,back,relief in SECTIONS:
        new=[]
        for a in angles:
            x=r*sin(a)
            h=abs(x)
            if cos(a)>0:
                # Forehead and cheekbones are broader than an ellipse.
                z=mid+(front-mid)*cos(a)**.72
                tip=gauss(y-313,12)
                width=10+tip*3+14*min(1,max(0,(y-323)/9))
                nasal=gauss(x,width)*relief
                nasal+=4.5*gauss(h-12,6)*gauss(y-317,6)
                nasal-=2.0*gauss(h-9,4)*gauss(y-321,2)
                z+=nasal*(c['nose_projection'] if y<=325 else c['lip_projection'])
                z+=cos(a)**.5*(4.8*gauss(h-45,21)*gauss(y-304,18)
                  -6.8*gauss(h-36,18)*gauss(y-278,11)
                  +3.6*gauss(h-36,25)*gauss(y-256,9)
                  +3.5*gauss(h-36,15)*gauss(y-281,5)
                  -3.4*gauss(h-39,7)*gauss(y-341,9)
                  +2.0*gauss(h-19,11)*gauss(y-353,9))
                if y>366:
                    z+= (c['chin_mm']/.945)*gauss(y-384,17)*cos(a)
            else:
                z=mid+(mid-back)*cos(a)
            jaw=gauss(y-369,29)
            px=x*(1+(c['jaw_width']-1)*jaw)
            py=y+gauss(y-347,12)*gauss(h-36,13)*c['smile_corner_px']
            if cos(a)>0:
                py+=(np.interp(y,[142,194,254,279,316,346,397],c['lines'])-y)*min(1,cos(a)*1.9)
                py-=gauss(y-285,5)*gauss(h-37,18)*c.get('lower_lid_lift',0)
                py+=gauss(y-354,5)*gauss(h,21)*c.get('teeth_show',0)
                px*=1+(c['mouth_width']-1)*gauss(y-346,12)*gauss(h-33,21)
                z+=c.get('cheek_lift',0)*gauss(y-307,15)*gauss(h-44,22)
            px*=1+(c['eye_spacing']-1)*gauss(y-275,21)*gauss(h-35,20)
            # Sample only the facial part of the sheet, fading into skin in the temples.
            ux=350+x if cos(a)>0 else 350+(-89 if a<0 else 89)
            uv=(1000+3*(ux-250),36+3*(y-135))
            shade=1-.15*max(0,-cos(a))-.11*gauss(y-397,6)
            new.append(m.v(local(px,py,z),[255*shade]*3,'Head',uv))
        row=connect(m,row,new+[new[0]],True)
        if y in (149,397):
            p=m.v(local(0,y+(-1 if y==149 else 1),mid),'#C7825E','Head')
            for i,j in zip(row,row[1:]): m.tri(p,j,i) if y==397 else m.tri(p,i,j)
    for side in (-1,1):
        ear(m,side)

def ball(m,center,radii,color,bone='Head',n=8):
    row=None
    for j in range(6):
        ph=-1.54+3.08*j/5
        ring=[]
        for i in range(n):
            a=2*pi*i/n
            pos=np.array(center)+np.array(radii)*[cos(ph)*sin(a),sin(ph),cos(ph)*cos(a)]
            ring.append(m.v(pos,color,bone))
        row=connect(m,row,ring+[ring[0]])

def ear(m,side):
    row=None
    for i,(scale,x,col) in enumerate([(1,74,'#d08760'),(.90,90,'#efad82'),(.72,92,'#eea579'),(.58,84,'#b76f53'),(.26,85,'#c47e5a'),(.035,87,'#e69665')]):
        part=[]
        for j in range(10):
            t=2*pi*j/10
            part.append(m.v(local(side*(x+3*cos(t)),304+31*scale*cos(t),-2+scale*(15*sin(t)+5*cos(t))),col,'Head'))
        row=connect(m,row,part+[part[0]],side>0)
    ball(m,local(side*90,328,4),[.004,.005,.004],'#ffefd9')

def jewel(m,curve):
    # The chains rest on the actual generated clavicle surface.
    for side in (-1,1):
        last=None
        for i in range(len(curve)):
            x,y,z=curve[i]
            center=np.array([side*x,y,z])
            ring=[]
            for j in range(6):
                a=j*pi/3
                ring.append(m.v(center+[side*.00076*cos(a),-.00053*cos(a),.00096*sin(a)],
                       ('#ebdac4','#fffcf0','#fbf5ea','#ebe3da','#a88a75','#ab967c')[j],
                       {'Chest':.96-i*.036,'Neck':.04+i*.036}))
            last=connect(m,last,ring+[ring[0]],side>0)
            if i%3==1: ball(m,center,[.00135]*3,'#fff9ee','Chest',5)
    _,y,z=curve[0]
    ball(m,[0,y-.0035,z+.0015],[.002,.004,.002],'#fff7dd','Chest',6)
    ball(m,[0,y-.010,z+.0047],[.0047,.0078,.0033],'#c7c0b7','Chest',6)
    ball(m,[0,y-.010,z+.007],[.0035,.006,.0027],'#d4edf8','Chest',5)
