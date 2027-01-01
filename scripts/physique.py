"""Cut original, registered garments over an adult RIG-32 figure.

The table is in millimetres on the unscaled bind rig. Body dimensions vary
independently of costume ease, reach, and the final uniform height transform.
"""
from __future__ import annotations

from math import exp, sin, sqrt
from typing import NamedTuple

import numpy as np

from pair_body import _chain, _hand, _leg, _ramp
from pair_rig import rest_pose


class Figure(NamedTuple):
    hip: int        # half widths
    waist: int
    ribs: int
    yoke: int
    slope: int      # shoulder drop
    neck: int
    seat: int       # sagittal half depths
    lumbar: int
    belly: int
    chest: int
    relief: int     # front shaping
    arm: int        # limb radii
    fore: int
    quad: int
    calf: int
    muscle: float


FIGURES = {
    #                         pelvis waist ribs yoke drop neck   seat waist front chest relief   arm fore thigh calf tone
    'woman':          Figure(203, 127, 160, 185, 23, 48, 136, 89, 112, 111, 39, 45, 42,  89, 58, .22),
    'woman_slim':     Figure(184, 113, 145, 172, 28, 43, 116, 79,  94,  97, 29, 38, 37,  76, 50, .12),
    'woman_athletic': Figure(193, 133, 174, 202, 13, 52, 129, 94, 103, 119, 28, 58, 49,  94, 64, .82),
    'woman_full':     Figure(241, 178, 199, 203, 26, 56, 163,119, 162, 137, 51, 66, 55, 111, 73, .14),
    'man':            Figure(177, 155, 182, 200, 17, 57, 119,103, 123, 122, 11, 53, 48,  84, 59, .32),
    'man_muscular':   Figure(185, 144, 219, 224,  9, 69, 134,105, 113, 145, 28, 82, 65, 104, 72, 1.),
    'man_broad':      Figure(192, 166, 208, 239,  6, 64, 128,113, 132, 134, 14, 63, 54,  91, 63, .45),
    'man_full':       Figure(222, 228, 220, 218, 22, 71, 155,149, 222, 160, 20, 73, 59, 105, 70, .12),
}


def _torso(p):
    return _chain(p[1], ['Hips','Spine','Spine2','Chest'], [(.92,1.09),(1.09,1.20),(1.20,1.31)])


def _neck(p):
    return _chain(p[1], ['Chest','Neck','Head'], [(1.41,1.49),(1.49,1.575)])


def _shirt(mesh, f, c, fit, ease):
    # The lumbar arch and abdomen have independent contours. Keep the seam
    # where the two panels meet at z=0. Front shaping fades below the ribs.
    d = fit['depth']
    h, w, b = f.hip*fit['hips'], f.waist*fit['waist'], f.ribs*fit['chest']
    q, a, r = f.seat, f.belly, f.chest
    n, s, l = f.neck, f.yoke+(b-f.ribs)*.35, f.lumbar
    hem = .73*h+.27*w
    # Y, half width, projection forward, projection back, baked fold light
    rows = [(939,hem, .70*q+.30*a, q*.94,.59),
            (946,hem+3, .70*q+.30*a+3, q*.94+3,.88),
            (966,hem-2,.65*q+.35*a,q*.88,.95),
            (974,hem-5,.58*q+.42*a,q*.84,.73),
            (989,.53*h+.47*w+3,.42*q+.58*a+4,.57*q+.43*l,1),
            (1008,.32*h+.68*w,.2*q+.8*a,.32*q+.68*l,.92),
            (1033,.18*h+.82*w+2,a+3,l+5,.99),
            (1061,.055*h+.945*w,a,l,.89),
            (1095,w,a*.96,l,.96),
            (1129,.94*w+.06*b,.82*a+.18*r,l+3,.97),
            (1162,.76*w+.24*b,.56*a+.44*r,.74*l+.26*r,.9),
            (1195,.5*w+.5*b,.27*a+.73*r,.49*l+.51*r,.82),
            (1223,.24*w+.76*b,r*.98,.25*l+.75*r,.91),
            (1260,b,r,r,.96),(1290,b,r*.99,r*1.015,1),
            (1329,b*.99,r*.97,r,1),(1371,.51*b+.49*s,r*.9,r*.96,.98),
            (1410,s,r*.77,r*.85,1),
            (1456-f.slope,s*.93,r*.64,r*.7,.98),
            (1458-f.slope*.53,s*.68,r*.51,r*.61,1),
            (1467,n+19,n*.96,n+7,.92),(1470,n*.84,n*.79,n*.91,.7)]

    def point(row,u,v):
        y,rx,front,back,t = row
        # Diagonal drape at the hip and a larger fold below the armhole.
        pinch = exp(-((y-1004)/67)**2)
        fold = sin(y*.105+abs(u)*5+u)*pinch + .54*sin(16*u+y*.023)*exp(-((y-1190)/113)**2)
        chest = exp(-((y-1273)/(62+23*f.muscle))**2)
        shaping = f.relief*chest*(.75+.35*exp(-((abs(u)-.48)/.31)**2))
        z = (front+shaping if v>0 else back)*d
        x = rx+ease+fold*3
        shade = t*(.72+.255*abs(v)-.095*u+.1*fold)
        return (u*x*.001,y*.001,v*(z+ease+4*fold)*.001),u,y,shade

    def uv(u,y,front,p):
        return (136+(0 if front else 272)+u*124, 12+270*(1479-y)/540)
    mesh.loft(rows,32,point,uv,_torso)

    # Place fasteners on the actual rings, even on a deep or rounded body.
    ys = [row[0] for row in rows]
    def button(x,y,wid,ht,dep,key,lift,tone=1.):
        mesh.box((x,y,0),(wid,ht,dep),key,_torso,tone)
        p = mesh.parts[-1]['positions']
        for vertex in p:
            xx,yy = vertex[:2]*1000
            i = np.searchsorted(ys,yy)
            def panel(row):
                u = min(.98,max(-.98,xx/(row[1]+ease)))
                return point(row,u,sqrt(1-u*u))[0][2]
            vertex[2] += lift + np.interp(yy,ys[i-1:i+1],[panel(row) for row in rows[i-1:i+1]])
    if c['style']=='jacket':
        for side in [-1,1]:
            x = b*.00049*side
            button(x,1.301,.45*b*.001,.031,.010,'trim',.011)
            button(x,1.299,.012,.011,.005,'metal',.018)
        button(0,1.35,.014,.041,.015,'metal',.009)
    if c['style']=='shirt':
        for y in [1.389,1.336,1.282]:
            button(0,y,.011,.011,.007,'accent',.004)


def _collar(mesh,f,c):
    n = f.neck*.00092
    def ring(rows,key,w=_torso):
        mesh.oval([(y,0,z,rx,rz,0,t) for y,z,rx,rz,t in rows],key,w,24)
    ring([(1.42,0,n*1.31,n*1.2,.96),(1.47,0,n*1.14,n*1.07,.89),
          (1.50,.001,n,n,.83),(1.528,.008,n*.94,n*.91,.71),
          (1.56,.016,.044,.043,.61),(1.585,.019,.037,.035,.6)],'skin',_neck)
    ring([(1.433,0,n+.035,n+.037,.64),(1.459,0,n+.038,n+.034,1),
          (1.481,0,n+.022,n+.023,.88),(1.485,0,n+.004,n+.003,.6)],'trim')
    mesh.parts[-1]['positions'][:,1] -= .013
    if c['scarf']:
        for dy,tone in [(0,.77),(.022,1.)]:
            ring([(1.426+dy,.002,n+.045,n+.042,.54),(1.45+dy,.002,n+.054,n+.049,tone),
                  (1.47+dy,.002,n+.039,n+.04,.85)],'trim')
            p = mesh.parts[-1]['positions']
            p[:,1] += (1 if dy else -1)*.14*p[:,0]-.14*p[:,2]-.012
        mesh.box((-.059,1.432,n+.03),(.041,.035,.04),'metal',_torso)
        mesh.box((-.059,1.432,n+.05),(.026,.021,.004),'accent',_torso)
        mesh.box((-.059,1.432,n+.052),(.008,.011,.004),'trim',_torso)

def _arm(mesh,f,c,fit,ease,rest,side,s):
    start = len(mesh.parts)
    arm,fore,wrist = [abs(rest[b+side][0]) for b in ('Arm','Forearm','Hand')]
    _,ay,az = rest['Arm'+side]
    # A narrower cut tucks the inside sleeve seam under the shoulder.
    # Preserve every joint centre, especially the finger controls.
    inset = 1. if f == FIGURES['woman_slim'] else .8 if f == FIGURES['woman'] else 0.
    def weights(p):
        x = abs(p[0])
        # Feather the clavicle into the ribcage. After the arm turns down,
        # the upper arc of the sleeve forms the outer deltoid.
        inner = inset*_ramp(ay-p[1],.005,.057)
        return _chain(x,[k+side for k in ('Clavicle','Arm','Forearm','Hand')],
                      [(arm-.061-.023*inner,arm+.070-.069*inner),(fore-.054,fore+.06),(wrist-.034,wrist+.027)])
    def limb(row,u,v):
        x,ry,rz,dy,t,shade = row
        return (s*x,ay+dy-s*u*ry,az+v*rz),u,t,shade*(.76-.18*s*u+.12*v)
    a, b = f.arm*fit['arms'], f.fore*fit['arms']
    a *= 1-.115*inset
    b *= 1-.12*inset
    g = a+ease*(1-.19*inset)+2
    m = f.muscle
    cap = 59-f.slope*.78+(g-47)*.34
    shoulder = (f.yoke-190)*.45
    short = c['sleeves']=='short'
    # Project the muscle bellies outward from the elbow, taper at the wrist.
    def sweep(rows,key):
        def place(row,u,v):
            x,r,z,dy,tone = row
            fold = sin(x*.116+v*3+s*u)*exp(-((x-470)/91)**2) if key=='coat' else 0
            # Bias the low arc of the sleeve toward the ribcage. The
            # outside arc stays rounded as the arm swings down from bind.
            tuck = _ramp(x,135,218)*(1-_ramp(x,280,416))
            arc = _ramp(x,156,228)*(1-.42*_ramp(x,280,515)-.58*_ramp(x,515,714))
            dy -= inset*(22*arc+10*tuck*max(0,s*u))
            return limb((.001*x,.001*(r+2*fold),.001*(z+3*fold),.001*dy,0,tone+.12*fold),u,v)
        mesh.loft(rows,20,place,key,weights)

    outer = [(102,39,45,-9,.65),(139,cap*.85,.97*cap,-5,.92),
             (166,cap,1.22*cap,-12,1),(191,cap*1.01,1.26*cap,-14+shoulder*.4,1),
             (215,cap*1.06,1.24*cap,-12+shoulder*.67,.98),
             (243,g*1.055,g*1.17,-6+shoulder,.99),
             (267,g,g*1.1,-6+shoulder,.96),(290,g*.94,g,-5+shoulder,.84),
             (311,g*.98,g,-5+shoulder,.98)]
    if short:
        end = 324
        radius = g
        skin = [(307,a*.87,a*.98,-4+shoulder,.52),(341,a,a*1.03,-6+shoulder,.95),
                (365,a*(1+.11*m),a,-6+shoulder,1),(402,a*.94,a*.92,-4+shoulder,.92),
                (439,b*.96,b*.94,0+shoulder,.96),(463,b*.83,b*.88,2+shoulder,.78),
                (481,b*.86,b*.92,3+shoulder,.9),(509,b,b,2+shoulder,.99),
                (536,b*(1+.06*m),b,3+shoulder*.88,1),(575,b*.89,b*.94,3+shoulder*.69,.95),
                (624,b*.72,b*.78,shoulder*.5,.96),(668,20+b*.22,23+b*.22,0,.93),(690,23+b*.11,26+b*.12,0,.91),
                (717,23,30,0,.78)]
        sweep(skin,'skin')
    else:
        k = b+ease+5
        outer += [(348,g,g,-7+shoulder,.99),(401,g*.92,g*.94,-5+shoulder,.91),
                  (443,k,k,-3+shoulder,.98),(459,k*.9,k*.92,shoulder,.75),
                  (472,k*1.02,k,shoulder,1),(486,k*.9,k*.91,shoulder,.8),
                  (518,k*1.05,k*1.01,shoulder,.99),(549,k,k,shoulder*.7,.96),
                  (619,k*.79,k*.82,shoulder*.3,.93),(639,k*.78,k*.8,0,.84),
                  (659,k*.85,k*.86,0,1),(678,36,39,0,.72)]
        end = 680
        radius = 34+k*.13
    sweep(outer,'coat')
    dy = -5+shoulder if short else 0
    sweep([(end-18, radius*.99,radius,dy,.73),(end-12,radius*1.04,radius*1.04,dy,1),
           (end+10,radius*1.01,radius*1.01,dy,.91),(end+13,radius*.9,radius*.9,dy,.69)],'trim')
    if c['stripes']:
        for x,w,r in [(256,22,1.05),(285,8,1.0)]:
            sweep([(x,g*r,g*r*1.09,-5+shoulder,1),(x+w,g*r*.99,g*r*1.06,-5+shoulder,.96)],'accent')
    palm = len(mesh.parts)
    _hand(mesh,rest,side,s,limb,weights,'trim' if c['gloves'] else 'skin')
    if inset:
        # Narrow the palm without moving its wrist or finger pivots.
        hand = mesh.parts[palm]['positions']
        hand[:,1] = ay+(hand[:,1]-ay)*(1-.115*inset)
        hand[:,2] = az+(hand[:,2]-az)*(1-.045*inset)
        for part in mesh.parts[palm+1:]:
            p = part['positions']
            digit = next(name for row in part['weights'] for name in row if name!='Hand'+side)
            # Distal phalanges taper toward the fingertips. Keep each
            # knuckle at the original bind position even at full reach.
            joint = rest[digit]
            p[:] = joint+(p-joint)*(1-.11*inset)
    for part in mesh.parts[start:]:
        x = part['positions'][:,0]
        x[:] = s*arm+(x-s*arm)*fit['reach']


def _trousers(mesh,f,c,fit,rest,side,s):
    # Keep the original split pelvis, toe rocker, joints and weight gradients.
    # Reshape each ring about the leg axis, centring the upper rows at the crotch.
    def joint(b):
        return rest[b+side]
    cx = abs(joint('Leg')[0])
    start = len(mesh.parts)
    short = c['pants']=='short'
    _leg(mesh,[],joint,side,s,1,short,c['cargo'],False,None,lambda y: 1.)
    hip = f.hip*fit['hips']/188
    quad = f.quad/89 * sqrt(fit['hips'])
    calf = f.calf/60
    # The upper edge of the trousers sits inside the shirt, including
    # under a narrow waist. Upper quadriceps ease into the iliac crest.
    waist = f.waist*fit['waist']/188
    top = .71*hip+.245*waist
    mid = .19*min(quad,hip*1.06)+.81*hip
    for i,part in enumerate(mesh.parts[start:-2]):
        p = part['positions']
        x,y,z = p.T
        skin = short and i==1
        if i==0:
            # Project each half of the pelvis separately, meeting at the fly.
            u = np.clip((s*x-cx)/.097,-1.,1.)
            uv = part['uv']
            # _Mesh.loft splits the panel seam and duplicates its two edges.
            rear = np.zeros(len(p),dtype=bool)
            count = (len(p)-2*17)//2
            rear[count:2*count] = True
            uv[:,0] = (136+124*u+272*rear)/544
            uv[:,1] = (362+424*(.971-y)/.873)/800
        t = np.clip((y-.71)/.125,0,1)
        anchor = s*cx*(1-t)
        # Further apart on the heavy profiles; knees track the bind pivot.
        span = np.interp(y,[.1,.18,.31,.41,.47,.53,.59,.68,.757,.83,.88,.94,.971],
                         [.89,.84,.87*calf,.79*calf,.77*calf,.88*quad,.89*quad,min(quad,(hip+.02)**.88),
                          mid,hip,hip*.987,top,top*.895])
        depth = np.interp(y,[.1,.18,.31,.41,.47,.53,.59,.68,.76,.83,.88,.94,.971],
                          [.87,.85,.88*calf,.8*calf,.84*calf,.88*quad,.9*quad,quad,
                           mid,f.seat/130,f.seat/131,f.seat/149,f.seat/176])
        if skin:
            span = np.interp(y,[.1,.16,.31,.4,.47,.55],[1,1,calf,calf*.91,calf,quad])
            depth = span
        x[:] = anchor+(x-anchor)*span+s*np.maximum(0,span-1)*.070*(1-t)**2
        if i==0 and not short:
            # Radial compression at boot opening, retaining the trouser cuff.
            y[:] = np.maximum(y,.126+(y-.098)*.37)
            part['weights'] = [_chain(v[1],['Boot'+side,'Shin'+side,'Leg'+side,'Hips'],
                                 [(.078,.161),(.390,.550),(.775,.934)]) for v in p]
        z[:] *= depth*(1+(fit['depth']-1)*np.clip((y-.3)*2,0,1))
        z[:] -= np.interp(y,[.12,.325,.469,.7,.85,.97],[0,.007,-.002,0,.014,0])
        if i==0:
            u = (x-s*cx)*10
            fold = np.sin(72*y+u*3+s)*np.exp(-((y-.49)/.09)**2)
            fold += np.sin(46*y+u*4)*np.exp(-((y-.17)/.08)**2)
            fold += .84*np.sin(82*y+abs(x)*18)*np.exp(-((y-.79)/.07)**2)
            z[:] *= 1+.05*fold
            part['colors'] *= np.clip(.90+.16*fold-.12*np.exp(-((y-.93)/.035)**2),.4,1)[:,None]
    _boots(mesh,joint,side,cx*s)


def _boots(mesh,joint,side,cx):
    # A contrasting welt and crossing laces. Follow the upper's instep
    # and the same toe blend as the boot to keep the contact hull intact.
    toe = joint('Toe')[2]
    def weight(p):
        return _chain(p[2],['Boot'+side,'Toe'+side],[(toe-.048,toe+.041)])
    for i in range(4):
        y = .082+i*.012
        z = np.interp(y,[.067,.083,.111,.152],[.195,.142,.095,.059])
        mesh.box((cx,y,z),(.071,.009,.013),'rubber',weight,.88)
        p = mesh.parts[-1]['positions']
        p[:,1] += (p[:,0]-cx)*(-.1 if i%2 else .1)
        p[:,2] -= (p[:,1]-y)*1.53+2.1*(p[:,0]-cx)**2
        mesh.parts[-1]['weights'] = [weight(v) for v in p]
    mesh.oval([(.120,cx,-.002,.053,.069,0,.57),(.124,cx,-.002,.055,.07,0,1.),
               (.14,cx,-.002,.054,.066,0,.92),(.146,cx,-.002,.048,.06,0,.61)],
              'boots',weight,20)


def tailor(mesh,atlas,spec):
    f = FIGURES[spec['figure']]
    c,fit = spec['clothes'],spec['body']
    rest = rest_pose()
    ease = {'shirt':3,'sweater':9,'jacket':13}[c['style']]
    _shirt(mesh,f,c,fit,ease)
    neck_slot = len(mesh.parts)
    _collar(mesh,f,c)
    for side,s in [('.L',1),('.R',-1)]:
        _arm(mesh,f,c,fit,ease,rest,side,s)
        _trousers(mesh,f,c,fit,rest,side,s)
    # Actual skin and garment cross-sections in unscaled bind metres, not
    # the pattern table. Exclude pockets, sleeves and collar from the tape.
    def measure(vertices, y, axis=0):
        return round(float(np.ptp(vertices[np.isclose(vertices[:,1],y),axis])),6)
    trunk, neck = mesh.parts[0]['positions'], mesh.parts[neck_slot]['positions']
    legs = np.concatenate([part['positions'] for part in mesh.parts])
    report = dict(chest_width_m=measure(trunk,1.26), waist_width_m=measure(trunk,1.095),
                  neck_width_m=measure(neck,1.5), hip_width_m=measure(legs,.835),
                  belly_depth_m=measure(trunk,1.033,2), chest_depth_m=measure(trunk,1.29,2),
                  shoulder_drop_m=f.slope/1000,
                  figure=spec['figure'], mode=c['style'], arm_scale=fit['reach'],
                  controls=fit, clothes=c)
    return mesh.parts,atlas,report
