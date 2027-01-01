"""Кисть IslandHand: SDF -> marching cubes -> веса костей -> hand.bin.
Единицы модели мм: x вправо, y тыл, z назад (пальцы по -z). Правая рука; левая зеркалится при загрузке.
python3 gen_hand.py [шаг_мм]"""
import sys,json,os
import numpy as np
from scipy.ndimage import zoom
from scipy.sparse import coo_matrix,diags
from skimage.measure import marching_cubes
HERE=os.path.dirname(os.path.abspath(__file__))
STEP=float(sys.argv[1]) if len(sys.argv)>1 else .8
V=lambda *a:np.array(a,float)
nrm=lambda v:v/np.linalg.norm(v)
# ---------- анатомия ----------
def frame(d,up):
    z=-nrm(V(*d)); y=V(*up); y=nrm(y-z*(y@z)); x=np.cross(y,z); return np.stack([x,y,z],1)
def yaw(a,p=0.):
    a,p=np.radians([a,p]); return V(-np.sin(a)*np.cos(p),np.sin(p),-np.cos(a)*np.cos(p))
F=[]  # палец: суставы, базисы, длины, радиусы
tdir=[(-.60,-.30,-.74),(-.52,-.24,-.82),(-.44,-.19,-.88)]; tup=(-.66,.75,0.)
o=V(-16,-5,-17); J=[o]; B=[]; TL=[42.,31.5,26.]
for d,l in zip(tdir,TL): B.append(frame(d,tup)); J.append(J[-1]+nrm(V(*d))*l)
F.append(dict(J=J,B=B,L=TL,r=[11.6,9.9,8.5,8.9,8.3,7.6,6.2],s=1.))
for m,L,a,s in [((-25,2.5,-84),(40,24,20.5),3.5,.94),((-6.3,4.,-87),(44,27,21.5),.3,.97),
                ((12,2.6,-82),(41,25.5,21),-3.6,.92),((27.5,-.6,-73.5),(32,19.5,18.5),-9.5,.82)]:
    b=frame(yaw(a),(0,1,0)); o=V(*m); J=[o]
    for l in L: J.append(J[-1]-b[:,2]*l)
    F.append(dict(J=J,B=[b]*3,L=L,r=[9.9,8.5,8.3,7.35,7.1,6.7,5.5],s=s))
# ---------- SDF ----------
def smin(a,b,k): h=np.maximum(k-np.abs(a-b),0)/k; return np.minimum(a,b)-h*h*h*k/6
def smax(a,b,k): return -smin(-a,-b,k)
def rcone(p,a,b,r1,r2):
    ba=b-a; L2=ba@ba; t=np.clip((p-a)@ba/L2,0,1); return np.linalg.norm(p-a-t[:,None]*ba,axis=1)-(r1+(r2-r1)*t)
def ell(p,c,r,B=None):
    q=p-c; q=q@B if B is not None else q; r=V(*r)
    k0=np.linalg.norm(q/r,axis=1); k1=np.linalg.norm(q/(r*r),axis=1)+1e-9; return k0*(k0-1)/k1
def tri(p,a,b,c,r):
    ba,cb,ac=b-a,c-b,a-c; n=np.cross(ba,ac); pa,pb,pc=p-a,p-b,p-c
    ins=(np.sign(pa@np.cross(ba,n))+np.sign(pb@np.cross(cb,n))+np.sign(pc@np.cross(ac,n)))<2
    e=lambda q,d:np.sum((q-np.clip(q@d/(d@d),0,1)[:,None]*d)**2,1)
    return np.sqrt(np.where(ins,np.minimum(np.minimum(e(pa,ba),e(pb,cb)),e(pc,ac)),(pa@n)**2/(n@n)))-r
def nail_dim(i):
    f=F[i]; s=f['s']*(1.24 if i==0 else 1.); L=f['L'][2]
    return dict(s=s,z0=L*.43,z1=L+2.2*s,W=5.15*s,R=7.0*s,h=5.75*s if i else 5.9*s,tilt=.055)
def nail_pt(n,u,v,lift=0.):
    "u -1..1, v 0..1 (кутикула -> край) -> локальные x,y,-z"
    w=n['W']*np.sqrt(np.clip(1-(np.clip(.38-v,0,1)/.38)**2.3,0,1))*(1-.10*np.clip((v-.45)/.55,0,1))
    w=w*np.sqrt(np.clip(1-(np.clip(v-.86,0,1)/.155)**2.6*.62,0,1))
    x=u*w; R=n['R']+lift; y=n['h']-n['R']+np.sqrt(np.maximum(R*R-x*x,0)); f=n['z0']+(n['z1']-n['z0'])*v
    y=y-n['tilt']*(n['z1']-n['z0'])*(v-.0)**2*2.2-.5*(1-v)**3
    return np.stack([x,y,-f],-1)
FOLD=[]
for i in range(5):
    n=nail_dim(i); t=np.linspace(0,1,26); a=[]
    for v in np.linspace(.0,.78,22): a+=[nail_pt(n,V(-1),V(v))[0],nail_pt(n,V(1),V(v))[0]]
    for u in np.linspace(-1,1,9): a.append(nail_pt(n,V(u),V(.012))[0])
    FOLD.append(np.array(a)-V(0,.45,0)*n['s'])
def finger(p,i):
    f=F[i]; J,B,L,r=f['J'],f['B'],f['L'],[x*(f['s'] if i else .95) for x in f['r']]; k=3.; s=r[3]/8.
    at=lambda b,x,y,z:J[b]+B[b]@V(x,y,-z)
    d=rcone(p,J[0],at(0,0,0,L[0]*.5),r[0],r[1]); d=smin(d,rcone(p,at(0,0,0,L[0]*.5),J[1],r[1],r[2]),k)
    d=smin(d,rcone(p,J[1],at(1,0,0,L[1]*.5),r[2],r[3]),k); d=smin(d,rcone(p,at(1,0,0,L[1]*.5),J[2],r[3],r[4]),k)
    d=smin(d,rcone(p,J[2],at(2,0,0,L[2]*.45),r[4],r[5]),k); d=smin(d,rcone(p,at(2,0,0,L[2]*.45),at(2,0,-.3*s,L[2]-r[6]),r[5],r[6]),k)
    d=smin(d,ell(p,at(0,0,-3.6*s,L[0]*.47),(6.6*s,4.9*s,L[0]*.30),B[0]),3.5)
    if i: d=smin(d,ell(p,at(1,0,-3.0*s,L[1]*.5),(5.9*s,4.5*s,L[1]*.30),B[1]),3.)
    d=smin(d,ell(p,at(2,0,-2.3*s,L[2]*.52),(5.7*s,4.7*s,L[2]*.34),B[2]),3.)
    d=smin(d,ell(p,at(1,0,2.2*s,0),(6.4*s,6.0*s,6.5*s),B[1]),3.)         # тыл сустава
    n=nail_dim(i); q=(p-J[2])@B[2]; near=np.linalg.norm(q-V(0,2,-L[2]*.75),axis=1)<24
    if near.any():
        qq=q[near]; e=d[near]; g=-qq[:,2]
        mid=(n['z0']+n['z1'])/2; bed=ell(qq,V(0,n['h']-3.4*n['s'],-mid+.9),(n['W']*1.06,3.3*n['s'],(n['z1']-n['z0'])*.5))
        e=smin(e,bed,1.6)
        m=np.full(len(qq),99.)
        for c in FOLD[i]: m=np.minimum(m,np.sum((qq-c)**2,1))
        e=smin(e,np.sqrt(m)-.95*n['s'],1.8); d=d.copy(); d[near]=e
    def groove(d,b,z,y0,w,dep,sgn,arc=0.):
        q=(p-J[b])@B[b]; zz=-q[:,2]-z-arc*q[:,0]**2; m=np.exp(-(zz/w)**2)*np.clip((sgn*q[:,1]-y0)/2.5,0,1); return d+dep*m
    for b,zs in ((1,(-1.6,1.5)),(2,(0.,))) if i else ((1,(3.,0.4)),(2,(0.,))):
        for z in zs: d=groove(d,b,z,-.5,.62,.50,-1)
    d=groove(d,0,L[0]*.42 if i else L[0]*.9,0.,.65,.45,-1)
    for z,a in ((-2.6,.03),(-.9,.01),(.9,-.012),(2.7,-.03)): d=groove(d,1 if i else 2,z*s,2.6*s,.42,.20,1,a)
    if i:
        for z in (-1.1,.7): d=groove(d,2,z*s,2.6*s,.38,.13,1)
    return d
CARP=[V(-12.5,-.5,-13),V(-5,.9,-13),V(4,.6,-13),V(11.5,-1.,-13)]
def elf(z): return np.interp(z,[-20,0,12,60,160,260],[23.5,23.2,23.6,27.5,35.,38.]),np.interp(z,[-20,0,12,60,160,260],[14.5,15.4,16.2,20.,29.,33.])
def poly_d(p,pts):
    d=np.full(len(p),1e9)
    for a,b in zip(pts[:-1],pts[1:]):
        ba=b-a; t=np.clip((p-a)@ba/(ba@ba),0,1); d=np.minimum(d,np.sum((p-a-t[:,None]*ba)**2,1))
    return np.sqrt(d)
def spline(P):
    from scipy.interpolate import CubicSpline
    P=np.array(P,float); return CubicSpline(range(len(P)),P)(np.linspace(0,len(P)-1,20))
LINES=[spline(P) for P in ([(-33,-70),(-20,-68),(-3,-62),(14,-52),(30,-45)],[(34,-58),(18,-66),(2,-73),(-14,-83)],[(-33,-72),(-20,-60),(-10,-42),(-8,-22)])]
def palm(p):
    d=None
    for i in range(4):
        m=F[i+1]['J'][0]; c=rcone(p,CARP[i],m-V(0,1.5,0),11.6,[10.3,10.6,10.1,9.][i]); d=c if d is None else smin(d,c,9.)
    w,h=elf(p[:,2]); q=p[:,:2]/np.stack([w,h],1); k=np.linalg.norm(q,axis=1); fa=(k-1)*np.minimum(w,h)*np.clip(.75+.25*k,0,2)
    fa=smax(fa,-p[:,2]-16,8.); d=smin(d,fa,12.)
    T=F[0]; mb=T['B'][0]
    d=smin(d,ell(p,V(-22.5,-10.5,-35),(13.5,10.5,25),mb),9.)
    d=smin(d,ell(p,V(18.5,-6.8,-37),(11.8,10.2,27)),9.)
    for i in range(1,5):
        m=F[i]['J'][0]; d=smin(d,ell(p,m+V(0,-8.,-.5),(8.2,4.9,7.5)),5.)
        d=smin(d,ell(p,m+V(0,2.9,.5),(7.2*F[i]['s'],8.2*F[i]['s'],8.)),4.)
        d=smin(d,rcone(p,V(CARP[i-1][0]*.8,9.6,-12),m+V(0,7.9,7),1.6,2.1),4.5)
    d=smin(d,tri(p,V(-17,-3,-24),T['J'][1]+V(7,3,4),V(-25,0,-70),5.4),8.)
    d=smin(d,ell(p,V(18,7,11),(6,7.2,8)),8.)
    d=smax(d,-ell(p,V(-1,-22.5,-48),(12,8.5,22)),9.)
    return d
def sdf(p,full=False):
    d=palm(p); fs=[finger(p,i) for i in range(5)]
    dd=smin(d,fs[0],9.)
    for i in range(1,5): dd=smin(dd,fs[i],5.5) if i==1 else np.minimum(smin(d,fs[i],5.5),dd)
    for i in range(1,4):
        a,b=F[i],F[i+1]; u=a['J'][0]-a['B'][0][:,2]*13.5+V(0,-3.4,0); v=b['J'][0]-b['B'][0][:,2]*(13.5 if i<3 else 15)+V(0,-3.4,0)
        dd=smin(dd,rcone(p,u,v,4.3,4.3),3.5)
    pal=(p[:,1]<-2)&(p[:,2]<-10)
    if pal.any():
        q=p[pal][:,[0,2]]; e=dd[pal]
        for l in LINES: e=e+.42*np.exp(-(poly_d(q,l)/.75)**2)
        dd=dd.copy(); dd[pal]=e
    for z in (1.5,5.5): dd=dd+.3*np.exp(-((p[:,2]-z-.006*p[:,0]**2)/.8)**2)*np.clip((-p[:,1]-3)/4,0,1)
    return (dd,d,fs) if full else dd
def chunk(f,p,n=400000): return np.concatenate([f(p[i:i+n]) for i in range(0,len(p),n)])
def mesh():
    lo,hi=V(-80,-44,-188),V(42,22,0); xs=np.arange(lo[0],hi[0],STEP); ys=np.arange(lo[1],hi[1],STEP); z=[-188.]
    while z[-1]<243: z.append(z[-1]+(STEP if z[-1]<12 else min(6.,STEP+(z[-1]-12)*.09)))
    # предплечье шире кисти по y/x: общий короб
    xs=np.arange(-80,46,STEP); ys=np.arange(-44,38,STEP); zs=np.array(z); S=(len(xs),len(ys),len(zs))
    c=4; gi=[np.unique(np.r_[np.arange(0,n,c),n-1]) for n in S]
    P=np.stack(np.meshgrid(xs[gi[0]],ys[gi[1]],zs[gi[2]],indexing='ij'),-1).reshape(-1,3)
    D=chunk(sdf,P).reshape([len(g) for g in gi])
    from scipy.interpolate import RegularGridInterpolator
    G=np.stack(np.meshgrid(np.arange(S[0]),np.arange(S[1]),np.arange(S[2]),indexing='ij'),-1).reshape(-1,3)
    full=RegularGridInterpolator(gi,D)(G).astype(np.float32)
    k=np.abs(full)<np.maximum(3.2*STEP,1.2*np.interp(zs,[0,12,243],[STEP,STEP,4.])[G[:,2]])
    g=G[k]; full[k]=chunk(sdf,np.stack([xs[g[:,0]],ys[g[:,1]],zs[g[:,2]]],1)); vol=full.reshape(S)
    v,t,_,_=marching_cubes(vol,0.); ix=v[:,2]; v=np.stack([xs[0]+v[:,0]*STEP,ys[0]+v[:,1]*STEP,np.interp(ix,np.arange(len(zs)),zs)],1)
    for _ in range(2):  # посадка на поверхность
        g=grad(v); v=v-np.clip(chunk(sdf,v),-.5,.5)[:,None]*g/np.maximum(np.sum(g*g,1),.5)[:,None]
    return v,t
def grad(v,h=.35):
    g=np.zeros_like(v)
    for a in range(3): e=np.zeros(3); e[a]=h; g[:,a]=(chunk(sdf,v+e)-chunk(sdf,v-e))/(2*h)
    return g
ss=lambda a,b,x:(lambda t:t*t*(3-2*t))(np.clip((x-a)/(b-a),0,1))
def segd(p,a,b): ba=b-a; t=np.clip((p-a)@ba/(ba@ba),0,1); return np.linalg.norm(p-a-t[:,None]*ba,axis=1)
def weights(v,t):
    "0 предплечье, 1 кисть, 2+3i+b фаланги; потом полукости 17+3i+b, 32 полукость запястья"
    n=len(v); W=np.zeros((n,17)); _,pd,fs=sdf(v,True); fs=np.array(fs)
    lab=np.argmin(fs[1:],0)+1
    dth=np.minimum(segd(v,F[0]['J'][0],F[0]['J'][1]),np.minimum(segd(v,F[0]['J'][1],F[0]['J'][2]),segd(v,F[0]['J'][2],F[0]['J'][3])))
    doth=np.min([segd(v,CARP[i],F[i+1]['J'][0]) for i in range(4)]+[segd(v,F[i+1]['J'][0],F[i+1]['J'][3]) for i in range(4)],0)
    q=dth/(dth+doth); ax=-(v-F[0]['J'][0])@F[0]['B'][0][:,2]; th=(1-ss(.34,.62,q))*ss(-8,16,ax)
    for i in range(5):
        f=F[i]; s=[-((v-f['J'][b])@f['B'][b][:,2]) for b in range(3)]
        if i:
            up=((v-f['J'][0])@f['B'][0])[:,1]; off=np.interp(up,[-9,6],[7,0]); w0=ss(-6+off,7+off,s[0])*(lab==i)*(1-th)
        else: w0=th
        w1=ss(-4.5,4.5,s[1]); w2=ss(-4,4,s[2]); w1=np.where(s[0]>8,w1,0); w2=np.where(s[0]>20,w2,0)
        W[:,2+3*i]=w0*(1-w1); W[:,3+3*i]=w0*w1*(1-w2); W[:,4+3*i]=w0*w1*w2
    hand=1-W.sum(1); wr=ss(-14,14,-v[:,2]); W[:,1]=hand*wr; W[:,0]=hand*(1-wr)
    e=np.concatenate([t[:,[0,1]],t[:,[1,2]],t[:,[2,0]]]); e=np.concatenate([e,e[:,::-1]])
    A=coo_matrix((np.ones(len(e)),(e[:,0],e[:,1])),(n,n)).tocsr(); A.data[:]=1; A=diags(1/np.maximum(np.asarray(A.sum(1)).ravel(),1))@A
    for _ in range(int(7/STEP)): W=.35*W+.65*(A@W)
    H=np.zeros((n,16)); par=lambda i,b:1 if b==0 else 1+3*i+b
    for i in range(5):
        for b in range(3):
            a,c=par(i,b),2+3*i+b; h=4*W[:,a]*W[:,c]/np.maximum(W[:,a]+W[:,c],1e-6)*(.75 if b or i else .4); H[:,3*i+b]=h
            k=h/np.maximum(W[:,a]+W[:,c],1e-6); W[:,a]*=1-k; W[:,c]*=1-k
    h=4*W[:,0]*W[:,1]*.7; k=h/np.maximum(W[:,0]+W[:,1],1e-6); W[:,0]*=1-k; W[:,1]*=1-k; H[:,15]=h
    W=np.concatenate([W,H],1); ix=np.argsort(-W,1)[:,:4]; w=np.take_along_axis(W,ix,1); return ix,w/w.sum(1,keepdims=True)
def colors(v,nr):
    ao=np.ones(len(v))
    for h,k in ((1.,.10),(3.,.10),(7.,.055),(14.,.022)): ao-=k*np.clip(h-chunk(sdf,v+nr*h),0,h)/h*2.2
    ao=np.clip(ao,.35,1)
    g=chunk(sdf,v-nr*1.) # кривизна складок
    red=np.zeros(len(v)); pal=ss(.1,-.7,nr[:,1])*ss(20,-10,v[:,2])
    for i in range(5):
        f=F[i]
        for b,r,k in ((0,9,.4),(1,7.5,.75),(2,6,.45)):
            if i==0 and b==0: continue
            c=f['J'][b]+f['B'][b][:,1]*6*f['s']; red=np.maximum(red,k*np.exp(-np.sum((v-c)**2,1)/(r*r)))
        c=f['J'][3]+f['B'][2][:,2]*4; red=np.maximum(red,.85*np.exp(-np.sum((v-c)**2,1)/100.))
    red=np.maximum(red,pal*.55)
    c=np.ones((len(v),3)); c*=1+pal[:,None]*V(.10,.13,.14); c*=1-red[:,None]*V(.0,.115,.10)
    a=(1-ao)[:,None]; c*=1-a*V(.62,.86,.95); return np.clip(c,0,1.3)/1.3
def nails():
    P,N,C,T,I=[],[],[],[],[]
    for i in range(5):
        n=nail_dim(i); nu,nv=17,26; u=np.sin(np.linspace(-1,1,nu)*np.pi/2)*.999; vv=.5-.5*np.cos(np.linspace(.02,.995,nv)*np.pi)
        U,Q=np.meshgrid(u,vv); edge=np.minimum(1-np.abs(U),np.minimum(Q*2.2,(1-Q)*2.6)); cr=np.clip(edge/.16,0,1); cr=np.sqrt(1-(1-cr)**2)
        top=nail_pt(n,U,Q,0.)+np.stack([0*U,-.55*n['s']+.95*n['s']*cr,0*U],-1); bot=nail_pt(n,U,Q,0.)-np.stack([0*U,0*U+1.1*n['s'],0*U],-1)
        for k,g in ((1,top),(-1,bot)):
            b=sum(map(len,P)); du=np.gradient(g,axis=1); dv=np.gradient(g,axis=0); m=np.cross(dv,du); m/=np.linalg.norm(m,axis=-1,keepdims=True)+1e-9
            if (m[...,1].mean()<0)==(k>0): m=-m
            P.append((g@F[i]['B'][2].T+F[i]['J'][2]).reshape(-1,3)); N.append((m@F[i]['B'][2].T).reshape(-1,3)); tip=ss(.66,.80,Q-.05*(1-U**2)*-1)
            C.append(np.stack([tip*.0+1-.12*(1-cr),tip,cr],-1).reshape(-1,3)); I.append(np.full(nu*nv,4+3*i))
            a=np.arange(nu*nv).reshape(nv,nu); q=np.stack([a[:-1,:-1],a[:-1,1:],a[1:,1:],a[1:,:-1]],-1).reshape(-1,4); tt=np.concatenate([q[:,:3],q[:,[0,2,3]]])+b
            T.append((tt,))
    P,N,C,I=map(np.concatenate,(P,N,C,I)); T=np.concatenate([t[0] for t in T])
    fn=np.cross(P[T[:,1]]-P[T[:,0]],P[T[:,2]]-P[T[:,0]]); bad=np.sum(fn*N[T].mean(1),1)>0; T[bad]=T[bad][:,::-1]; return P,N,C,T,I
def main():
    import time; t0=time.time(); v,t=mesh(); print('сетка',len(v),len(t),round(time.time()-t0,1),'с',flush=True)
    g=grad(v); nr=g/np.linalg.norm(g,axis=1,keepdims=True); fn=np.cross(v[t[:,1]]-v[t[:,0]],v[t[:,2]]-v[t[:,0]])
    if np.mean(np.sum(fn*nr[t[:,0]],1))>0: t=t[:,::-1]     # Godot: лицевая по часовой
    ix,w=weights(v,t); c=colors(v,nr); P,N,C,T,I=nails()
    bones=[dict(name='forearm',parent=-1,o=[0,0,0],b=np.eye(3).T.tolist()),dict(name='hand',parent=0,o=[0,0,0],b=np.eye(3).tolist())]
    for i in range(5):
        for b in range(3): bones.append(dict(name=f'f{i}_{b}',parent=1 if b==0 else 1+3*i+b,o=(F[i]['J'][b]/1000).tolist(),b=F[i]['B'][b].T.tolist()))
    meta=dict(nv=len(v),nt=len(t),mv=len(P),mt=len(T),bones=bones,tips=[(F[i]['J'][3]/1000).tolist() for i in range(5)],lengths=[[x/1000 for x in F[i]['L']] for i in range(5)])
    j=json.dumps(meta).encode(); j+=b' '*(-len(j)%4)
    f32=lambda a:np.ascontiguousarray(a,np.float32).tobytes(); i32=lambda a:np.ascontiguousarray(a,np.int32).tobytes()
    with open(HERE+'/hand.tmp','wb') as f:
        f.write(np.int32(len(j)).tobytes()+j)
        for a in (v/1000,nr,c): f.write(f32(a))
        f.write(i32(ix)); f.write(f32(w)); f.write(i32(t))
        for a in (P/1000,N,C): f.write(f32(a))
        f.write(i32(I)); f.write(i32(T))
    os.replace(HERE+'/hand.tmp',HERE+'/hand.bin'); json.dump(meta,open(HERE+'/hand.json','w')); print('готово',round(time.time()-t0,1),'с')
if __name__=='__main__': main()
