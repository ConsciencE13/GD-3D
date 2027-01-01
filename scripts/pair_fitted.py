"""Landmark-driven sleeveless dress for GD-PSX pair, metres in RIG-32 bind space."""
import math
import numpy as np
from pair_body import _Mesh, _pack, _hand, _chain, _mix, _ramp

def spans(mask, gap=2):
    edges=np.flatnonzero(np.diff(np.r_[False,mask,False].astype('i1')))
    runs=[]
    for l,r in edges.reshape(-1,2):
        if runs and l-runs[-1][1]<=gap:
            runs[-1][1]=int(r)
        else: runs.append([int(l),int(r)])
    return runs

class Section:
    def __init__(self,image,rect,cx):
        a,b,c,d=rect
        if not (0<=a<c<=image.width and 0<=b<d<=image.height and d-b>=24):
            raise ValueError('Invalid fitted view')
        self.rgb=np.asarray(image.crop(rect).convert('RGB'))
        self.h=d-b
        self.cx=cx-a
        self.x=a
        self.y=b
        corners=self.rgb[:max(3,self.h//15)]
        w=max(2,(c-a)//10)
        self.bg=np.median(np.vstack((corners[:,:w],corners[:,-w:])),(0,1))
        self.log=[]
    def edges(self,fraction,anchor,expect,axis='y'):
        h=self.h
        if axis=='y': data=self.rgb
        else: data=self.rgb.transpose(1,0,2)
        i=int(round(fraction*h))
        band=data[max(0,i-max(1,h//320)):i+max(1,h//320)+1]
        if not len(band): return None
        line=np.median(band,0)
        mask=np.max(abs(line-self.bg),axis=1)>24
        if np.ptp(self.bg)<16:
            mask &= (np.ptp(line,axis=1)>15)|(abs(line.mean(1)-self.bg.mean())>45)
        good=[(l,r) for l,r in spans(mask,max(1,round(h*.003))) if l<=anchor<=r and .57*expect<r-l<1.43*expect]
        if not good:return None
        return good[0]
    def width(self,t,default,offset=0.,axis='y',tol=.28):
        h=self.h
        ref=default*h/1.769
        values=[]
        for sign in ([-1,1] if offset else [1]):
            for dt in (-.004,0,.004):
                a=self.cx+sign*offset*h if axis=='y' else offset*h
                q=t if axis=='y' else self.cx/h+sign*t
                e=self.edges(q+dt,a,ref,axis)
                if e:values.append((e[1]-e[0])*1.769/h)
        v=float(np.median(values)) if values else default
        val=float(np.clip(v,default*(1-tol),default*(1+tol)))
        self.log.append(dict(direction=axis,at=round(t,4),samples=len(values),
                             measured_m=round(v,5) if values else None,width_m=round(val,5)))
        return val

def options(spec):
    params=spec.get('fit',{})
    names=('chest','waist','hips','arms','legs','depth')
    if not isinstance(params,dict) or set(params)-set(names):
        raise ValueError('Expected fit with chest, waist, hips, arms, legs, depth')
    values=[params.get(k,1.) for k in names]
    if any(type(x) not in (float,int) or not .80<=x<=1.20 for x in values):
        raise ValueError('fit multipliers must be 0.80..1.20')
    return values

def build_fitted(image,spec,rest,skin):
    for key in ('long_hair','mirror_bodice','pendant'):
        if type(spec.get(key,False)) is not bool: raise ValueError('Invalid '+key)
    if spec.get('gear','none')!='none':
        raise ValueError('Disable equipment for a sleeveless dress')
    chest,waist,hips,arms,legs,depth=options(spec)
    build=float(spec.get('build',1))
    if not .75<=build<=1.30: raise ValueError('Invalid build')
    views,palette,size,atlas=_pack(image,spec,skin)
    front=views[0]
    a,b,c,d=front.box
    h=d-b
    f=Section(image,front.box,front.cx)
    side=None
    if 'side' in spec:
        box=tuple(map(int,spec['side']))
        side=Section(image,box,(box[0]+box[2])/2)
    mesh=_Mesh(size,palette)
    # Find the narrowest section in the bodice and the opening above the knees.
    marks=spec.get('rows',{}).get('front',{})
    def mark(k,default):return (marks[k]-b)/h if k in marks else default
    candidates=[]
    for t in np.linspace(.338,.414,27):
        span=f.edges(t,f.cx,.15*h)
        if span: candidates.append((span[1]-span[0],t))
    wt=mark('waist',float(min(candidates)[1]) if candidates else .38)
    hem=mark('skirt',.594)
    if 'skirt' not in marks:
        for t in np.arange(.49,.661,.003):
            if not f.edges(t,f.cx,.212*h) and all(f.edges(t,f.cx+s*.053*h,.088*h) for s in [-1,1]):
                hem=float(t+.002)
                break
    if not .31<wt<.46 or not max(.48,wt+.05)<hem<.69:
        raise ValueError('Check waist and skirt landmarks')
    chest_t=mark('bust',.275)
    hip_t=mark('hips',wt+.59*(hem-wt))
    if not .235<chest_t<wt-.045 or not wt+.03<hip_t<hem-.02:
        raise ValueError('Check bust, waist, hips, skirt order')
    # The outer edge of hanging hair may be the widest object. Blend
    # shoulder/bust estimates with the armhole rather than tracing the hair.
    def section(t,guess,tol=.24):
        return f.width(t,guess,tol=tol)*.5
    rc=section(chest_t,.326,.16)
    if spec.get('mirror_bodice'):
        rc=min(rc,section(chest_t-.027,.319,.06))
    rw=section(wt,.246)
    rh=section(hip_t,.384,.19)
    re=section(hem-.016,.437,.20)
    if side:
        # Occluding arm and hair can enlarge this measurement. Only take
        # the contiguous central run and limit its influence.
        dz=side.width(wt,.193,tol=.19)/.193
        dh=side.width(hip_t,.265,tol=.18)/.265
    else:dz=dh=1.
    g=build
    waist_y=1.769*(1-wt)
    hip_y=1.769*(1-hip_t)
    hem_y=1.769*(1-hem)
    bust_y=1.769*(1-chest_t)
    def torso_w(p):
        y=p[1]
        if y>1.41:return _chain(y,['Chest','Neck','Head'],[(1.415,1.505),(1.505,1.59)])
        if y<.895:
            s='.L' if p[0]>0 else '.R'
            return _mix('Hips','Leg'+s,.68*_ramp(.905-y,0,.20)*_ramp(abs(p[0]),0,.15))
        return _chain(y,['Hips','Spine','Spine2','Chest'],[(.915,1.09),(1.09,1.20),(1.20,1.32)])
    # Positions are relative to measured rows, texture radii remain
    # independent of sculpt multipliers. No triangle spans the background.
    def garment(row,u,v):
        y,w,z,rz,t,shade,flute,volume=row
        a=math.asin(u)
        fold=flute*math.cos(14*a+.4*v)
        cup=volume*max(0,v)**.55*(1-math.exp(-((abs(u)/.215)**1.45)))
        p=(u*(w+fold),y+flute*.83*math.sin(a*10+v),z+v*(rz+fold)+cup)
        return p,u,t,shade*(.69+.30*abs(v)-.12*u+fold*13)
    def row(y,w,z,rz,t,shade,flute=0,volume=0):
        return (y,g*w,g*z*depth,g*rz*depth,t,shade,flute,g*volume*depth)
    W=rw*waist
    C=rc*chest
    H=rh*hips
    E=max(H*1.02,re*hips)
    skirt=[
        row(hem_y,E,-.013,.155*dh,hem,.92,.007),
        row(hem_y+.014,E-.002,-.013,.15*dh,hem-.011,.99,.006),
        row((hem_y+hip_y)*.5,(H+E)*.5,-.018,.144*dh,(hem+hip_t)*.5,1,.004),
        row(hip_y,H,-.019,.137*dh,hip_t,.98,.001),
        row(.68*hip_y+.32*waist_y,.82*H+.18*W,-.014,.124*dh,.68*hip_t+.32*wt,.96),
        row(.32*hip_y+.68*waist_y,.30*H+.70*W,-.006,.104*dz,.32*hip_t+.68*wt,.96),
        row(waist_y,W,0,.094*dz,wt,1),
        row(waist_y*.66+bust_y*.34,.80*W+.20*C,.002,.098*dz,wt*.66+chest_t*.34,.97),
        row(.38*waist_y+.62*bust_y,.52*W+.48*C,.004,.106,wt*.38+chest_t*.62,.88,0,.007),
        row(waist_y*.15+bust_y*.85,.14*W+.86*C,.007,.114,wt*.15+chest_t*.85,.93,0,.036),
        row(bust_y,C,.01,.121,chest_t,1,0,.042),
        row(.60*bust_y+.40*1.397,.90*C+.016,.008,.115,chest_t*.60+.40*.213,1,0,.035),
        row(.28*bust_y+.72*1.397,.55*C+.08,.002,.1,chest_t*.28+.72*.213,.98,0,.01),
        row(1.397,.19,0,.082,.213,1),
        row(1.44,.181,0,.072,.197,1),
        row(1.455,.145,0,.062,.183,1),
        row(1.469,.07,.001,.054,.171,.98),
        row(1.485,.05,.001,.050,.16,.78),
        row(1.512,.047,.004,.046,.15,.55),
        row(1.55,.047,.01,.046,.14,.46),
        row(1.59,.042,.015,.044,.13,.61)]
    def fabric(u,t,is_front,p):
        # Unwrap by arc length. Reflect the narrow underarm strip so the
        # side panels cannot pull background or hair into the lace.
        arc=math.asin(min(1,abs(u)))*2/math.pi
        q=min(1.32*arc,1.848-1.32*arc)
        if not is_front and len(views)>1 and t>wt+.007:
            v=views[-1]
            y=np.interp(t,[wt,hip_t,hem],[.411,.49,.576])
            r=np.interp(y,[.411,.49,.576],[.059,.088,.10])
            return v.uv(v.cx-math.copysign(q,u)*v.h*r,v.box[1]+v.h*y)
        if not is_front:
            return front.uv(front.cx-q*h*.057,b+h*max(.307,t))
        edge=np.interp(t,[.205,.233,chest_t,(chest_t+wt)/2,wt,(wt+hip_t)/2,hip_t,hem],
                        [.048,.064,.90*rc/1.769,.88*(rc+rw)/3.538,.93*rw/1.769,.87*(rw+rh)/3.538,.92*rh/1.769,.875*re/1.769])
        if t<.226: edge=.032
        if spec.get('mirror_bodice',False): u=-abs(u)
        return front.uv(front.cx+math.copysign(q,u)*h*edge,b+h*min(t,hem-.010))
    for i in range(len(skirt)-1):
        def tex(u,t,front_side,p):
            if i>=13 or (not front_side and i>=10): return palette['skin']
            if i==12 and t<=.214: return front.uv(front.cx+u*h*.031,b+h*.22)
            if not front_side and i>=5:
                q=math.asin(min(1,abs(u)))*2/math.pi
                return front.uv(front.cx-q*h*.058,b+h*(.31+.67*(t-chest_t)))
            return fabric(u,t,front_side,p)
        mesh.loft(skirt[i:i+2],40,garment,tex,torso_w,cap=False)
        if i==12:
            top=mesh.parts[-1]
            top['colors'][21:42]*=.90
    # Separate turned-under edge keeps the garment open over the thighs.
    mesh.loft([row(hem_y+.022,E-.019,-.013,.134*dh,hem,.43,.004),skirt[0]],40,garment,fabric,torso_w,cap=False)
    # Limbs conform to the anchor points of the animation library.
    T=spec.get('pose','T')=='T'
    shoulder=mark('shoulder',.215)
    upper=f.width(.153,.082,shoulder,'x',.24)/.082 if T else 1.
    lower=f.width(.255,.068,shoulder,'x',.25)/.068 if T else 1.
    thigh=f.width(hem+.029,.15,.053,tol=.24)/.15
    knee=mark('knee',.715)
    calf=f.width(knee+.065,.117,.053,tol=.25)/.117
    ankle=f.width(.893,.067,.052,tol=.25)/.067
    # Use the actual fingertip span of a full T. Ignore cropped arms.
    shoulder_x=abs(float(rest['Arm.L'][0]))
    measured_span=1.769*(c-a)/h
    arm_scale=1.
    if T and 1.42<=measured_span<=1.94:
        arm_scale=float(np.clip((measured_span/2-shoulder_x)/(.875-shoulder_x),.80,1.18))
    for suffix,s in [('.L',1),('.R',-1)]:
        ax,ay,az=rest['Arm'+suffix]
        fore=abs(rest['Forearm'+suffix][0])
        hand=abs(rest['Hand'+suffix][0])
        def armweights(p):
            x=abs(p[0])
            return _chain(x,[k+suffix for k in ['Clavicle','Arm','Forearm','Hand']],
                          [(abs(ax)-.065,abs(ax)+.045),(fore-.05,fore+.053),(hand-.026,hand+.023)])
        def limb(r,u,v):
            x,ry,rz,dy,t,c=r
            return (s*x,ay+dy-s*u*ry,az+v*rz),u,t,c*(.67-.24*u*s+.21*v)
        ar=arms*g
        start_arm=len(mesh.parts)
        tube=[(.136,.041,.057,.002),(.172,.046,.061,-.005),(.202,.043,.057,-.008),
              (.225,.043,.052,-.007),(.256,.046,.051,-.002),(.31,.043,.046,-.003),
              (.37,.038,.042,-.002),(.445,.034,.035,0),(.481,.033,.034,0),
              (.51,.037,.037,.001),(.54,.037,.038,.002),(.59,.032,.034,.002),
              (.66,.023,.027,0),(.708,.018,.024,0),(.724,.016,.023,0)]
        def factor(x):
            return np.interp(x,[.145,.25,.39,.50,.59,.71],[1,ar*upper,ar*upper,ar*lower,ar*lower,ar**.5])
        mesh.loft([(x,y*factor(x),z*factor(x),dy,0,1.) for x,y,z,dy in tube],16,limb,'skin',armweights)
        mesh.parts[-1]['tag'] = ('arm',suffix)
        def palm(r,u,v):
            x,y,z,dy,t,c=r
            return limb((x,y*.81,z*.89,dy,t,max(.95,c)),u,v)
        _hand(mesh,rest,suffix,s,palm,armweights,'skin')
        for part in mesh.parts[-6:]:
            pos=part['positions']
            dist=np.maximum(abs(pos[:,0])-.791,0.)
            pos[:,1]-=.009*(dist/.10)**1.5
            pos[:,0]-=s*.16*dist
            pos[:,2]=.005+.91*(pos[:,2]-.005)
            if part is mesh.parts[-6]:
                # Tuck the palm base into the forearm at the wrist.
                k=np.clip((abs(pos[:,0])-.683)/.033,.0,1.)
                pos[:,1]=ay+(pos[:,1]-ay)*(.72+.28*k)
                pos[:,2]=az+(pos[:,2]-az)*(.76+.24*k)
        for part in mesh.parts[start_arm:]:
            x=part['positions'][:,0]
            x+=s*np.maximum(abs(x)-shoulder_x,0)*(arm_scale-1.)
        cx=float(rest['Leg'+suffix][0])-s*.012
        def legweights(p):
            return _chain(p[1],['Boot'+suffix,'Shin'+suffix,'Leg'+suffix,'Hips'],
                          [(.097,.171),(.401,.536),(.78,.93)])
        leg=[(.091,0,.002,.029,.031,.83),(.137,0,0,.032,.033,.9),
             (.183,.002,-.004,.032,.035,.98),(.236,.002,-.009,.036,.041,.96),
             (.302,.004,-.015,.049,.055,1),(.377,.005,-.018,.058,.063,1),
             (.416,.004,-.012,.057,.058,.97),(.457,.001,-.004,.052,.048,.91),
             (.49,0,.003,.049,.052,.96),(.514,-.001,.004,.052,.053,1),
             (.537,-.002,.001,.058,.058,.97),(.603,-.004,-.001,.064,.068,1),
             (.681,-.006,0,.076,.079,.98),(.748,-.002,-.004,.081,.087,.85),
             (.814,-.005,-.008,.084,.089,.62),(.857,-.005,-.011,.083,.087,.62)]
        def leg_scale(y):
            return g*legs*np.interp(y,[.09,.18,.34,.47,.66,.85],[1,ankle,calf,calf**.5,thigh,thigh**.5])
        def leg_place(r,u,v):
            y,dx,z,w,rz,c=r
            return (cx+s*(dx+.009*_ramp(y,.53,.73))+w*u*leg_scale(y),y,z+rz*v*leg_scale(y)),u,y,c*(.57+.37*abs(v)-.17*u+.1*v)
        mesh.loft(leg,16,leg_place,'skin',legweights)
        sandal(mesh,suffix,cx)
    if spec.get('long_hair',False):
        if len(views)<2: raise ValueError('Long hair requires a back view')
        locks(mesh,views[-1])
    if spec.get('pendant',False):
        for s in (-1,1):
            line=[(s*x*g,y,z*g*depth) for x,y,z in [
                (.051,1.481,.012),(.060,1.468,.043),(.057,1.451,.067),
                (.032,1.434,.079),(0,1.417,.087)]]
            trim(mesh,line,.00165,'metal',torso_w)
        mesh.oval([(y,0,z*g*depth,r,r,0,c) for y,z,r,c in [
            (1.396,.089,.001,.79),(1.405,.088,.007,1),(1.413,.088,.006,1),(1.418,.086,.001,.9)]],
            'metal',torso_w,8)
    report=dict(mode='dress',revision=1,arm_scale=arm_scale,views=[dict(box=v.box,rows=v.rows) for v in views],
                front_sections=f.log,side_sections=side.log if side else [],
                landmarks=dict(bust=chest_t,waist=wt,hips=hip_t,skirt=hem),
                chest_width_m=2*C*g,waist_width_m=2*W*g,hip_width_m=2*H*g,
                hidden=['inner thighs','soles','occluded cloth']+([] if side else ['depth']),
                triangles=sum(len(p['faces']) for p in mesh.parts),texture_size=list(atlas.size))
    report['arm_span_m']=float(2*max(p['positions'][:,0].max() for p in mesh.parts))
    return mesh.parts,atlas,report


def sandal(mesh,side,cx):
    """Curved last. Keep the contact hull of the source RIG-32 foot roll."""
    def weight(p):return _mix('Boot'+side,'Toe'+side,_ramp(p[2],.065,.154))
    def cross(r,u,v):
        z,floor,ceiling,half,tone=r
        x=cx+math.copysign(abs(u)**.79,u)*half
        return (x,floor+(ceiling-floor)*(.5-.5*math.copysign(abs(v)**.67,v)),z),u,z,tone*(.78-.22*v-.08*u)
    tread=[(-.079,.075,.024),(-.061655,.073,.035),(-.025,.071,.036),(.012,.052,.034),
           (.043,.023,.036),(.074962,0.,.041),(.104112,.000449,.046),
           (.126758,.001123,.047),(.160337,.004494,.045),(.186593,.010111,.037),
           (.205307,.017975,.026),(.212,.024712,.01)]
    mesh.loft([(z,y,y+.008,w,.83) for z,y,w in tread],12,cross,'gold',weight)
    mesh.oval([(y,cx,z,w,w,0,tone) for y,z,w,tone in
               [(0,-.056,.005655,.32),(.002247,-.068167,.013,.52),(.006741,-.075307,.014,.74),(.013,-.069,.011,.85),(.054,-.062,.007,.96),
                (.069,-.061,.011,.95),(.081,-.055,.023,1)]],'gold',weight,10)
    # Keep the two rocker edges on the foot-roll arc and fill the heel pad.
    pad=mesh.parts[-1]['positions']
    base=pad[:,1]<.007
    pad[base,0]=cx+.66*(pad[base,0]-cx)
    pad[base,2]=np.minimum(pad[base,2],-.055)
    foot=[(-.067,.087,.102,.012),(-.053,.082,.126,.029),(-.029,.079,.14,.033),
          (.002,.07,.141,.034),(.037,.04,.113,.036),(.061,.021,.082,.039),
          (.082,.009,.065,.042),(.112,.008,.055,.044),(.135,.009,.047,.044),
          (.164,.013,.045,.041),(.183,.019,.044,.034),(.198,.026,.038,.019)]
    mesh.loft([(*r,.94) for r in foot],16,cross,'skin',weight)
    for z,y,top,w in [foot[5],foot[8]]:
        mesh.loft([(z+dz,y-.005,top+.004,w+.003,c) for dz,c in
                   [(-.006,.64),(-.004,1),(.004,1),(.006,.73)]],16,cross,'gold',weight)
    trim(mesh,[(cx,.147,.038),(cx,.112,.049),(cx,.088,.062),(cx,.067,.085),(cx,.053,.135)],
         .0038,'gold',weight)
    mesh.oval([(y,cx,0,.035,.038,0,t) for y,t in [(.141,.67),(.143,1),(.151,1),(.153,.78)]],
              'gold',weight,16)


def locks(mesh,back):
    """Tapered hair sections. Roots follow the cranium, tips follow the torso."""
    def weights(p):
        return _chain(p[1],['Spine2','Chest','Neck','Head'],[(1.18,1.33),(1.40,1.54),(1.54,1.612)])
    def strand(rows,offset,span):
        def place(r,u,v):
            x,y,z,w,d,light=r
            # Mapping around the cross-section keeps the fibres visible in profile.
            q=math.sin(math.atan2(u,v)+.59)
            return (x+w*u,y,z+d*v),q,y,light*(.90+.09*abs(v)-.075*u)
        def uv(u,y,front,p):
            t=np.interp(y,[1.04,1.28,1.54,1.74],[.316,.248,.165,.114])
            return back.uv(back.cx+back.h*(offset+u*span),back.box[1]+back.h*t)
        mesh.loft(list(reversed(rows)),10,place,uv,weights)
    for i in range(-5,6):
        a=i/5.
        v=abs(a)
        n=math.cos(i*4.06)
        end=1.086+.027*n+.044*v
        strand([
            (.027*a,1.748,-.034+.023*v,.016,.019,.97),
            (.052*a,1.726-.026*v*v,-.062+.050*v*v,.020,.022,1),
            (.078*a,1.673-.022*v*v,-.078+.065*v*v,.019,.030,1),
            (.091*a,1.59,-.077+.081*v*v,.023,.038,.96),
            (.103*a,1.49,-.088+.078*v*v,.025,.041,.93),
            (.121*a,1.425,-.105+.044*v*v,.029,.038,.93),
            (.137*a,1.309,-.122+.051*v*v,.033,.035,.98),
            (.137*a,1.212,-.124+.046*v*v,.029,.032,.94),
            (.137*a+.008*n,end+.046,-.126+.046*v*v,.014,.018,.76),
            (.138*a+.011*n,end,-.119+.041*v*v,.001,.002,.69)],.043*a,.013)
    # Crown to temple ribbons. The texture flows in the direction of growth.
    for s in [-1,1]:
        for k in range(6):
            a=k/5.
            z=.082-.156*a
            x=.108-.095*(a-.32)**2
            strand([(s*.004,1.765-.017*abs(a-.4),z*.59,.006,.017,.88),
                    (s*x*.40,1.758-.032*abs(a-.39),z*.88,.016,.022,1),
                    (s*(x*.705),1.734-.034*abs(a-.36),z*.9,.014,.021,1),
                    (s*(x-.016),1.672+.01*a,z,.016,.024,1),
                    (s*x,1.602+.025*a,z-.012,.013,.023,1),
                    (s*(x+.004),1.533+.016*a,z-.012,.012,.020,.98),
                    (s*(x+.012),1.452,z-.027,.014,.024,.97),
                    (s*(x+.028),1.408,z-.042,.013,.019,.94),
                    (s*(x+.034),1.31+.009*k,-.069-.047*a,.012,.022,.9),
                    (s*(x+.044),1.137+.009*k,-.072-.042*a,.002,.003,.82)],
                   -.043+.016*k,.012)
    for sign in [-1,1]:
        for i in range(3):
            s=sign
            x=.012*i
            rows=[(.042*s,1.73,.049,.016,.024,.93),
                  ((.071+x*.4)*s,1.674,.068-x,.017,.031,1),
                  ((.083+x*.7)*s,1.60,.073-x,.017,.031,.99),
                  ((.084+x)*s,1.523,.057-x,.019,.034,.94),
                  ((.082+x)*s,1.46,.078-x*.5,.018,.026,.93)]
            if s<0 or i==0:
                rows.extend([((.081+x)*s,1.411,.093-x*.5,.015,.019,.99),
                             ((.056+x)*s,1.365+.009*i,.109-x,.001,.002,.94)])
            else:
                rows.extend([((.106+x)*s,1.403,.09-x*.35,.024,.024,1),
                             ((.135+x)*s,1.329,.105-.80*x,.025,.029,.95),
                             ((.155+x)*s,1.253,.077-x,.023,.027,.93),
                             ((.155+x)*s,1.168+i*.02,.041-x,.013,.015,.9),
                             ((.136+x)*s,1.075+i*.019,.015-x,.002,.003,.77)])
            strand(rows,sign*(.008+i*.013),.015)


def trim(mesh,line,r,material,weight):
    pts=np.array(line)
    tangents=np.gradient(pts,axis=0)
    def place(i,u,v):
        n=tangents[i]/np.linalg.norm(tangents[i])
        x=np.cross(n,[0,0,1] if abs(n[2])<.88 else [1,0,0])
        x/=np.linalg.norm(x)
        return pts[i]+r*(x*u+np.cross(n,x)*v),u,i,.77+.23*v
    mesh.loft(range(len(pts)),6,place,material,weight)
