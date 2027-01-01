"""Multiview head fitting. Input coordinates are sheet pixels, not mesh indices.

A sequence of measured horizontal sections is joined in a common frame.
Widths come from the front, depths from the two profiles if present. The
texture is baked in the parameter space of the real sections, with overlaps
at the temples and nape. Only this module reads the portrait.
"""
from __future__ import annotations
import math
import numpy as np
from PIL import Image

CHIN = 1.493
# Row, normalised half width, relief of central crest, depth of the back.
# Row reference is hairline-to-chin space, with the eyes at .548.
SECTIONS = [
    (0,.003,0,.00),(.018,.123,0,.05),(.05,.198,0,.145),(.095,.261,0,.2),
    (.155,.31,0,.265),(.22,.333,0,.30),(.29,.339,0,.32),(.37,.335,0,.33),
    (.446,.321,0,.32),(.487,.318,.004,.31),(.509,.307,.013,.305),
    (.531,.296,.036,.30),(.548,.291,.042,.29),(.564,.291,.042,.286),
    (.594,.292,.058,.278),(.621,.291,.074,.268),(.652,.285,.088,.255),
    (.672,.28,.097,.248),(.687,.279,.096,.242),(.701,.276,.078,.237),
    (.714,.272,.049,.232),(.727,.269,.019,.226),(.746,.267,.009,.219),
    (.772,.262,.010,.195),(.791,.258,.016,.170),(.807,.253,.01,.147),
    (.82,.253,.017,.135),(.84,.25,.02,.105),(.862,.247,.013,.072),
    (.887,.239,.009,.028),(.91,.22,.009,-.031),(.938,.181,.006,-.099),
    (.965,.135,.002,-.172),(.987,.087,0,-.245),(1,.002,0,-.297)]
ANGLES = np.radians([-180,-165,-150,-135,-123,-111,-100,-91,-84,-77,-70,-63,-56,
                     -49,-42,-35,-28,-22,-16,-11,-7,-3.5,0,3.5,7,11,16,22,28,35,
                     42,49,56,63,70,77,84,91,100,111,123,135,150,165,180])
W,H = 1024, 832


def _smooth(a,b,x):
    f=np.clip((x-a)/(b-a),0.,1.)
    return f*f*(3.-2.*f)


def _sheet_relief(grid):
    """Fit the underlying oval independently from the midline profile.

    Measurements in millimetres for the calibrated 254 mm head. Keep the
    exact row heights, angular samples, seams, caps, weights and UV topology.
    """
    y = 1000*(grid[:,:,1]-CHIN)
    theta = ANGLES[None,:]
    c = np.cos(theta)
    # Height above chin, half-width, centre depth, facial plane, occiput.
    # The lowest rows roll underneath the jaw towards the neck.
    profile=np.array([
        [0,.6,93,93.4,92.6],[3.4,20,88,108,65],[9,31,77,114,44],
        [16,42,63,116,24],[24,51,47,116,6],[37,60,29,116,-18],
        [51,67,20,117,-36],[65,72,14,117,-50],[82,76,10,117,-63],
        [96,78,9,116,-72],[115,80,9,113,-80],[133,83,10,117,-86],
        [151,85,12,119,-89],[168,87,13,119,-88],[185,87,14,117,-84],
        [211,75,17,110,-72],[254,1,28,28.4,27.6]
    ],dtype=float)
    def curve(data,x):
        # Cubic Hermite with derivatives in millimetres, independent of
        # nonuniform vertical sampling. Constrain tangents at extrema.
        k=data[:,0]
        d=data[:,1:]
        slopes=np.diff(d,axis=0)/np.diff(k)[:,None]
        a,b=slopes[:-1],slopes[1:]
        mid=np.divide(2*a*b,a+b,out=np.zeros_like(a),where=a*b>0)
        m=np.vstack((slopes[0],mid,slopes[-1]))
        i=np.clip(np.searchsorted(k,x)-1,0,len(k)-2)
        h=k[i+1]-k[i]
        t=np.clip((x-k[i])/h,0,1)[...,None]
        return d[i]+(d[i+1]-d[i])*(t*t*(3-2*t))+h[...,None]*t*(1-t)*((1-t)*m[i]-t*m[i+1])
    width,center,plane,rear=curve(profile,y).transpose(2,0,1)
    x=width*np.sin(theta)
    ax=np.abs(x)
    z=center+np.where(c>0,(plane-center)*np.maximum(0,c)**.865,(center-rear)*c)
    def blob(cx,cy,sx,sy):
        return np.exp(-((ax-cx)/sx)**2-((y-cy)/sy)**2)
    # Eyes, upper lids and cheekbones are local. The crest of the nose
    # and the lip peaks never become an offset to an entire latitude.
    features=-6.2*blob(32,115,22,11)+2.2*blob(31,134,26,10)
    features+=5.6*blob(43,91,25,19)+2.1*blob(36,69,22,14)
    ridge=curve(np.array([[0,0],[66,0],[72,6],[76,16],[79,21.4],[82,23.5],[86,23.6],
                          [92,20],[104,14],[117,9],[133,3],[146,0],[254,0.]]),y)[...,0]
    features+=ridge*np.exp(-(x/(13.2+3.1*np.exp(-((y-80)/6)**2)))**2)
    features+=6.3*blob(12,79,6.4,5.2)-2.4*blob(8,75,5,2.6)
    # A smooth mouth pad supports both lips, with a shallow furrow at the smile.
    lip_y=y-4.4*np.minimum(1.,(ax/33.)**2)
    lips=7.3*np.exp(-((y-55)/20)**2)
    lips+=6.2*np.exp(-((lip_y-59)/7.4)**2)+5.3*np.exp(-((lip_y-42)/8.7)**2)
    lips-=1.7*np.exp(-((lip_y-51)/4.8)**2)
    features+=lips*np.exp(-(ax/27.)**2)-1.5*blob(33,56,7,8)
    features+=2.6*blob(41,61,15,17)+4.6*blob(0,15,24,12)+.4*blob(0,31,21,5)
    z+=features*_smooth(.08,.52,c)
    # Retain the measured crown under the separate hair and both closure rings.
    f=_smooth(0,3,y)*(1-_smooth(148,199,y))
    grid[:,:,0]+=(x*.001-grid[:,:,0])*f
    grid[:,:,2]+=(z*.001-grid[:,:,2])*f
    # The side contour on the sheet includes the outer locks. Hide the
    # underlying scalp there without narrowing the visible forehead.
    tuck=.21*np.exp(-((y-212)/31.)**2)*_smooth(.52,.91,np.abs(np.sin(theta)))
    grid[:,:,0]*=1.-tuck


def _bilinear(im,x,y):
    u=np.clip(x,0,im.shape[1]-1.001)
    v=np.clip(y,0,im.shape[0]-1.001)
    i,j=u.astype(int),v.astype(int)
    xw,yw=(u-i)[...,None],(v-j)[...,None]
    return ((1-yw)*((1-xw)*im[j,i]+xw*im[j,i+1])+
            yw*((1-xw)*im[j+1,i]+xw*im[j+1,i+1]))


def _part(xyz,uv,faces,colors=None):
    p=np.reshape(xyz,(-1,3))
    return dict(positions=p,uv=np.clip(np.reshape(uv,(-1,2)),0,1),
                colors=np.ones_like(p) if colors is None else np.broadcast_to(colors,p.shape).copy(),
                weights=[{'Head':1.}]*len(p),faces=faces)


def _grid(r,c,reverse=False):
    rows=np.arange((r-1)*c).reshape(r-1,c)[:,:-1].reshape(-1,1)
    f=np.vstack((rows+[0,c,1],rows+[1,c,c+1]))
    return f[:,::-1] if reverse else f


def _edge(im,box,t,background):
    x,y,X,Y=box
    line=im[min(Y-1,y+round((Y-y-1)*t)),x:X]
    mask=np.max(np.abs(line.astype(float)-background),axis=1)>25
    inds=np.flatnonzero(mask)
    if len(inds)<(X-x)*.035:
        return None
    return x+inds[0],x+inds[-1]


def _project(grid,angles,rows,width,height):
    # Interpolate the same sample coordinates as the mesh. Vertical density
    # follows physical heights, so lips don't lose a band of texels.
    u=np.linspace(-np.pi,np.pi,width)
    v=np.linspace(0,1,height)
    def axis_indices(q,knots):
        i=np.clip(np.searchsorted(knots,q)-1,0,len(knots)-2)
        return i,(q-knots[i])/(knots[i+1]-knots[i])
    i,f=axis_indices(u,angles)
    j,g=axis_indices(v,rows)
    tmp=(grid[:,i,:]*(1-f[None,:,None])+grid[:,i+1,:]*f[None,:,None])
    return tmp[j]*(1-g[:,None,None])+tmp[j+1]*g[:,None,None]


class Portrait:
    def __init__(self,image,spec,background=None):
        self.im=np.asarray(image)
        self.spec=spec
        self.cap=spec.get('gear')=='patrol'
        x,y,X,Y=spec['front']
        self.cx=(x+X-1)*.5
        self.w=X-x
        self.h=Y-y
        self.top=y
        self.bottom=Y
        self.metres=.276 if self.cap else .254
        self.px=self.metres/self.h
        self.e=spec.get('eye_y',y+self.h*(.596 if self.cap else .548))
        self.n=spec.get('nose_y',y+self.h*(.699 if self.cap else .686))
        self.m=spec.get('mouth_y',y+self.h*(.811 if self.cap else .808))
        if not self.top<self.e<self.n<self.m<Y:
            raise ValueError('Expected eye_y, nose_y and mouth_y from top to bottom inside the front view')
        self.left=spec.get('left')
        self.right=spec.get('right')
        self.back=spec.get('back')
        self.ratio=np.clip((self.w/self.h)/(.917 if self.cap else .71),.76,1.17)
        self.bg=(np.median(self.im[::max(1,image.height//46),::max(1,image.width//100)],axis=(0,1))
                 if background is None else np.asarray(background,dtype=float))
        self.ear=(.582,.637) if self.cap else (.610,.622)
        if self.left and 'ear' in spec:
            a,b,c,d=self.left
            ex,ey=spec['ear']
            self.ear=((ex-a)/(c-a),(ey-b)/(d-b))
        self.atlas=Image.new('RGB',(W,H),(47,34,27))
        self.atlas.paste((255,255,255),(1016,820,1024,832))
        self.parts=[]
        self.stats=[]

    def source_y(self,t):
        return np.interp(t,[0,.548,.687,.807,1],
                         [self.top+(.075*self.h if self.cap else 0),self.e,self.n,self.m,self.bottom])

    def z_at(self,t,s):
        # Distinguish the midline from the eye sockets and the stock of a cap.
        # The side contours are sampled independently in their own coordinates.
        fallback=np.interp(t,[0,.05,.11,.24,.43,.5,.55,.60,.687,.72,.8,.855,.94,1],
                           [.04,.265,.421,.425,.451,.459,.454,.488,.535,.471,.472,.452,.453,.34])
        depths=[]
        backs=[]
        v=(self.source_y(t)-self.top)/self.h
        for side,box in enumerate((self.left,self.right)):
            if not box: continue
            a,b,c,d=box
            ends=_edge(self.im,box,v,self.bg)
            if ends is None: continue
            l,r=ends
            f=(l-a if not side else c-1-r)/(c-a)
            n=(r-a if not side else c-1-l)/(c-a)
            depths.append((self.ear[0]-f)*(c-a)/(d-b)*self.metres/.254)
            backs.append((n-self.ear[0])*(c-a)/(d-b)*self.metres/.254)
        if depths and (.51 if self.cap else .014)<t<.98:
            fallback=float(np.clip(np.mean(depths),fallback-.080,fallback+.075))
        if backs and (.54 if self.cap else .04)<t<.72:
            s=float(np.clip(np.mean(backs),s-.055,s+.055))
        return fallback*.254+.008,-s*.254+.008

    def surface(self):
        theta=ANGLES
        # Parametric Sculpt shares the latitude grid but has no image marks.
        marks=getattr(self,"spec",{})
        fit_lower = .71 if marks.get("separate_locks",False) else .861
        sa=np.sin(theta)
        ca=np.cos(theta)
        mats=[]
        times=[]
        for t,r,relief,s in SECTIONS:
            sy=self.source_y(t)
            v=(sy-self.top)/self.h
            if self.cap and t<.29: continue
            edges=_edge(self.im,self.spec['front'],v,self.bg) if self.im is not None else None
            width=r*.254*self.ratio
            # Long hair widens the apparent lower face between the cheek and chin.
            if edges and (.49 if self.cap else .014)<t<fit_lower and not .48<t<.76:
                sample=(edges[1]-edges[0]+1)*.5*self.px
                width=np.clip(sample,width*.90,width*1.11)
            zf,zb=self.z_at(t,s)
            if self.cap:
                # Don't fit the sunglasses' front edge as flesh, or extend the
                # forehead through the band under the visor.
                zf=min(zf,np.interp(t,[.29,.37,.446,.487,.52,.548,.594,.652,.685,.72,.8,1],
                                   [.079,.088,.101,.115,.122,.126,.131,.143,.15,.139,.134,.13]))
                if t<=.446:
                    width=min(width,np.interp(t,[.29,.37,.446],[.074,.078,.079]))
                    zb=max(zb,-.068)
            # As the jaw closes its widest point migrates forward from the ears.
            zc=np.interp(t,[0,.045,.13,.32,.59,.76,.864,.93,.975,1],
                         [.028,.022,.013,.008,.008,.012,.027,.057,.081,.093])
            zc=min(zf-.0001,max(zb+.0001,zc))
            if t==0 or t==1:
                zf,zb=zc+.0004,zc-.0004
            x=sa*width
            y=np.full_like(x,CHIN+(self.bottom-sy)*self.px)
            # Narrow bridge, slight flare of the nostrils, recessed orbits,
            # slightly broader jaw. All offsets are in the rest pose.
            sigma=np.interp(t,[0,.45,.54,.63,.68,.706,.732,.8,.87,1],
                            [.034,.03,.011,.010,.0115,.016,.013,.025,.026,.025])
            ridge=relief*.254
            bridge=ridge*np.exp(-.5*(x/sigma)**2)
            eyes=np.exp(-((np.abs(x)-.032)/.018)**2-((t-.552)/.040)**2)
            cheek=np.exp(-((np.abs(x)-.047)/.022)**2-((t-.64)/.065)**2)
            exp=np.interp(t,[0,.26,.53,.74,.87,1],[1,.75,.72,.73,.63,1])
            front=zc+np.maximum(0,ca)**exp*(zf-zc-ridge)+bridge-.0052*eyes+.0038*cheek
            back=zc-np.abs(ca)*(zc-zb)
            z=np.where(ca>=0,front,back)
            # Ear rim extruded from the measured side patch. The indentation
            # and outer lip use the same UVs, so no second ear is projected.
            center_y=CHIN+(1-self.ear[1])*self.metres
            q=np.hypot((z-.008)/.019,(y-center_y)/.029)
            x+=np.sign(x)*np.exp(-((q-.62)/.47)**2)*.009*(np.abs(sa)>.82)
            x+=np.sign(x)*.004*np.exp(-(q/.87)**4)*(np.abs(sa)>.82)
            mats.append(np.stack((x,y,z),axis=1))
            times.append(float(t))
            self.stats.append([round(float(sy),2),round(float(width)*2000,2),
                               round(float(zf)*1000,2),round(float(zb)*1000,2)])
        g=np.array(mats)
        if marks.get("sheet_relief"):
            _sheet_relief(g)
            for row,stat in zip(g,self.stats):
                stat[1:]=[round(float(n)*1000,2) for n in
                          (np.ptp(row[:,0]),row[:,2].max(),row[:,2].min())]
            self.mouth_depth=g[-10,len(ANGLES)//2,2]
        self.wrap(g,(0,0,1024,512),False)
        # Close the scalp and the underside to prevent pinholes in low-angle views.
        for i in (0,len(g)-1):
            pts=g[i]
            rgb=[.012,.009,.006] if not i else [.30,.105,.05]
            fs=np.array([[len(pts),k,k+1] for k in range(len(pts)-1)])
            self.parts.append(_part(np.vstack((pts,pts.mean(0))),[[.996,.992]]*(len(pts)+1),
                                    fs[:,::-1] if i else fs,rgb))

    def wrap(self,g,rect,hat):
        ox,oy,w,h=rect
        rows,cols=g.shape[:2]
        u=ANGLES/(2*np.pi)+.5
        t=(g[0,0,1]-g[:,0,1])/(g[0,0,1]-g[-1,0,1])
        if np.any(np.diff(t)<=0): raise ValueError('Head sections must descend')
        uv=np.stack(np.meshgrid((ox+.5+u*(w-1))/W,(oy+.5+t*(h-1))/H),axis=-1)
        self.parts.append(_part(g,uv,_grid(rows,cols)))
        if not hat and not self.cap:
            self.parts[-1]['grid']=(rows,cols)
        # Bake in strips to keep working set independent of portrait resolution.
        angles=np.linspace(-180,180,w)[None,:]
        a=np.abs(angles)
        f=_smooth(49 if not hat else 38,75 if not hat else 68,a)[...,None]
        bmix=_smooth(114,144,a)[...,None]
        xyz=_project(g,ANGLES,t,w,h).astype('f4')
        for start in range(0,h,50):
            p=xyz[start:start+50]
            x,y,z=p.transpose(2,0,1)
            v=1-(y-CHIN)/self.metres
            fx=self.cx+x/self.px
            fy=self.top+v*self.h
            fx=np.clip(fx,self.cx-self.w*.476,self.cx+self.w*.476)
            if self.cap and not hat: fy=np.maximum(fy,self.top+.493*self.h)
            if not hat and not self.cap:
                fy=np.maximum(fy,self.top+np.maximum(4,(abs(x)/.081)**2*42))
            if hat:
                # The visor is independent. Don't paint its edge on the band.
                fy=np.minimum(fy,self.top+.416*self.h)
            def partial(sx,sy,mask):
                buf=np.zeros(sx.shape+(3,),dtype=float)
                buf[:,mask]=_bilinear(self.im,sx[:,mask],sy[:,mask])
                return buf
            front=partial(fx,fy,a[0]<(68 if hat else 75)) if self.left or self.right else _bilinear(self.im,fx,fy)
            samples=[]
            for side,box in enumerate((self.left or self.right,self.right or self.left)):
                if not box:
                    samples.append(front)
                    continue
                l,top,r,bottom=box
                flipped=(box==self.right)
                norm=self.ear[0]-(z-.008)/self.metres*(bottom-top)/(r-l)
                if not self.cap:
                    # Bring the oblique temple projection to the same hairline
                    # as the front. Ease out before reaching the eyes or ears.
                    norm+=.115*(1-_smooth(51,82,a))*(1-_smooth(.425,.543,v))*_smooth(.105,.225,v)
                if flipped: norm=1-norm
                sx=l+np.clip(norm,.024,.974)*(r-l)
                sy=top+v*(bottom-top)
                if not hat and self.cap: sy=np.maximum(sy,top+.484*(bottom-top))
                mask=(angles[0]>=0) if not side else (angles[0]<0)
                mask &= a[0]>(38 if hat else 49)
                if self.back: mask &= a[0]<144
                samples.append(partial(sx,sy,mask))
            side=np.where((angles>=0)[...,None],samples[0],samples[1])
            if self.back:
                l,top,r,bottom=self.back
                bx=(l+r-1)/2-x/self.metres*(bottom-top)
                by=top+np.minimum(v,.86 if self.cap else .995)*(bottom-top)
                rear=partial(np.clip(bx,l+1,r-2),by,a[0]>114)
            else:
                # Without a back, hold the profile's nape colour. With front
                # only use the crown, not mirrored facial features.
                if self.left or self.right: rear=side
                else:
                    colour=_bilinear(self.im,np.array([self.cx]),np.array([self.top+.14*self.h]))
                    rear=colour.reshape(1,1,3)
                    side=(1-_smooth(56,97,a)[...,None])*front+_smooth(56,97,a)[...,None]*rear
            rgb=(1-bmix)*((1-f)*front+f*side)+bmix*rear
            if self.spec.get("separate_locks",False) and not self.cap:
                # Oblique sheets show hair in front of the cheeks. Continue
                # the visible cheek pigment under the separate geometry.
                flank=_smooth(33,57,a)*_smooth(.35,.58,v)
                under=_smooth(.819,.908,v)*_smooth(12,35,a)
                edge=_smooth(.039,.054,abs(x))*_smooth(.55,.66,v)
                mask=np.maximum(np.maximum(flank,under),edge)
                # Avoid mapping the lip corners or eyes onto the ramus.
                yy=self.top+self.h*np.clip(.656+.14*(v-.666),.615,.684)
                fx_cheek=self.cx+np.sign(x)*self.h*.145
                tone=_bilinear(self.im,fx_cheek,yy)
                shade=1.-.27*_smooth(42,102,a)-.20*_smooth(.76,.972,v)
                rgb=rgb*(1-mask[...,None])+tone*(shade*mask)[...,None]
                if self.spec.get("sheet_relief"):
                    # End the projection above the last row of the reference.
                    # Pixels below this line are the shadow on the neck.
                    underside=_smooth(.947,.994,v)[...,None]
                    rgb=rgb*(1-underside)+tone*(.79-.16*_smooth(20,85,a)[...,None])*underside
            # Keep the background outside the polar caps and profile edge.
            bg=(np.max(np.abs(rgb-self.bg),axis=2)<19)&((v<.37)|(v>.84)|(a>84))
            if bg.any():
                rgb[bg]=_bilinear(self.im,self.cx+x[bg]/self.px*.78,np.clip(fy[bg],self.top+.077*self.h,self.bottom-2))
            if not hat and self.cap:
                # The sheet contains the glasses. Fill the hidden skin once,
                # so a second pair isn't projected sideways on the cheeks.
                ax=abs(x)
                q=np.hypot((ax-.037)/.036,(v-.598)/.093)
                blend=(1-_smooth(.86,1.22,q))*(1-_smooth(56,72,a))*_smooth(.004,.018,ax)
                blend=np.maximum(blend,(1-_smooth(.012,.044,abs(v-.564)))*_smooth(.049,.066,ax)*(1-_smooth(72,80,a)))
                blend=np.maximum(blend,(1-_smooth(.46,.521,v))*(1-_smooth(42,71,a)))
                below=_bilinear(self.im,np.clip(self.cx+x/self.px*.8,self.cx-.235*self.w,self.cx+.235*self.w),
                                self.top+self.h*(.716+.04*np.clip(q,0,1)))
                under=below*(.73+.24*_smooth(.43,1.08,q))[...,None]
                rgb=rgb*(1-blend[...,None])+under*blend[...,None]
                rgb*=1-.27*(1-_smooth(.48,.565,v))[...,None]
                # Close the bottom of the mandible inside skin, even where
                # collar pixels touch the chin on the profile sheet.
                edge=_smooth(.94,.99,v)[...,None]
                chin_sample=_bilinear(self.im,np.asarray(self.cx),np.asarray(self.top+.924*self.h))
                rgb=rgb*(1-edge)+chin_sample*.88*edge
            if hat:
                # Leather under the peaked crown is a separate dark band.
                k=_smooth(.372,.396,v)[...,None]
                leather=np.array([29.,27.,25.])*(.73+.4*np.maximum(0,np.cos(np.radians(angles))))[...,None]
                rgb=rgb*(1-k)+k*leather
            self.atlas.paste(Image.fromarray(np.clip(rgb+.5,0,255).astype('uint8')),(ox,oy+start))

    def hardware(self):
        # Police cap with swept crown, stiff leather peak and raised insignia.
        cx,scale=self.cx,self.px
        # Height, half-width, front, back and side centre in millimetres.
        rings=[(276,1,132,130,131),(270,30,132,91,115),
               (255,67,130,37,87),(240,90,126,-14,56),(221,114,121,-67,22),
               (210,123,119,-86,8),(189,120,117,-102,0),
               (180,109,112,-108,0),(171,94,109,-102,0),
               (168,88,110,-94,1),(150,86,111,-89,1),(143,85,111,-87,1)]
        g=[]
        for ht,w,front,back,mid in rings:
            a=np.cos(ANGLES)
            z=mid+np.where(a>0,(front-mid)*np.maximum(0,a)**.74,(mid-back)*a)
            g.append(np.stack((w*np.sin(ANGLES)*self.ratio,np.full_like(a,ht+CHIN*1000),z),1)*.001)
        g=np.array(g)
        self.wrap(g,(0,520,768,304),True)
        for k in (0,-1):
            row=g[k]
            fs=np.array([[len(row),i,i+1] for i in range(len(row)-1)])
            self.solid(np.vstack((row,row.mean(0))),fs[:,::-1] if k else fs,(21,25,32))
        # Orthographic sub-projection of the base colour of the badge/lenses.
        x,y,X,Y=self.spec['front']
        crop=Image.fromarray(self.im[y:Y,x:X]).resize((232,292),Image.Resampling.BICUBIC)
        self.atlas.paste(crop,(776,520))
        def uv(dx,dy):
            return ((776.5+(.5+dx/143)*231)/W,(520.5+dy/156*291)/H)
        def local(dx,dy,z):
            return (dx*.00177*self.ratio,CHIN+.276*(1-dy/156),z)
        # Curved visor, front edge defined as its own strip.
        a=np.linspace(-1,1,21)
        grid=[]
        for inset,drop in [(0,0),(.71,.004),(1,.009),(1,.013),(.20,.005)]:
            k=np.sqrt(1-a*a)
            z=.036+.067*k+inset*(.006+.053*k**.66)
            v=CHIN+.161-.010*k-drop*(.15+.85*k)
            grid.append(np.stack((.086*a,np.broadcast_to(v,z.shape),z),axis=1))
        uvwhite=[.996,.992]
        c=np.repeat(np.array([[.006,.007,.008],[.019,.018,.017],[.012,.012,.013],
                              [.004,.004,.004],[.005,.005,.005]]),len(a),axis=0)
        self.parts.append(_part(grid,[uvwhite]*len(c),_grid(5,len(a)),c))
        badge=[(0,9),(5,13),(10,13),(13,17),(11,22),(14,29),(13,37),
               (9,42),(0,46),(-9,42),(-13,37),(-14,29),(-11,22),(-13,17),(-10,13),(-5,13)]
        verts=[(0,27)]+badge
        crest=[local(i,j,.139-.00042*j-.00015*abs(i)) for i,j in verts]
        self.parts.append(_part(crest,
                            [uv(i,j) for i,j in verts],
                            [[0,1+(i+1)%len(badge),1+i] for i in range(len(badge))]))
        rim=np.asarray(crest[1:]+[crest[1]])
        self.solid(np.vstack((rim,rim-[0,0,.013])),_grid(2,len(rim)),(108,98,83))
        # Thin bevel following each aviator rim plus hinge, temple and bridge.
        for sign in (-1,1):
            outline=[(4,88),(7,84),(13,82),(20,81),(30,81),(36,84),(38,88),
                     (37,96),(34,102),(30,106),(22,107),(14,104),(8,99),(5,94)]
            def glass(u,v):
                return local(u*sign,v,.141-.00036*u-.000020*u*u-.000009*(v-94)**2)
            points=[glass(i,j) for i,j in outline]
            center=glass(21,93)
            n=len(points)
            fs=[[0,1+(i+1)%n,1+i] for i in range(n)]
            if sign<0: fs=[f[::-1] for f in fs]
            uv_lens=[uv(21*sign,93)]+[uv((21+(i-21)*.86)*sign,93+(j-93)*.84) for i,j in outline]
            self.parts.append(_part([center]+points,uv_lens,fs))
            self.tube(points+[points[0]],.00115,(48,38,32))
            self.tube([points[6],(.076*sign,CHIN+.119,.081),(.080*sign,CHIN+.119,.026),
                       (.078*sign,CHIN+.105,-.009)],.0022,(45,35,26))
            self.tube([(.004*sign,CHIN+.130,.140),(.039*sign,CHIN+.130,.124),
                       (.067*sign,CHIN+.12,.097)],.0011,(56,46,32))
            # brass side stud on the band
            loop=[(sign*.086,CHIN+.16+.006*math.sin(t),.027+.006*math.cos(t))
                  for t in np.linspace(0,math.tau,11)]
            fs=np.array([[0,i+1,i+2] for i in range(10)])
            self.solid([(sign*.089,CHIN+.16,.027)]+loop,fs[:,::-1] if sign>0 else fs,(163,128,81))
        self.tube([(-.014,CHIN+.118,.14),(0,CHIN+.121,.142),(.014,CHIN+.118,.14)],.0018,(36,29,22))
        self.tube([(-.009,CHIN+.13,.138),(.009,CHIN+.13,.138)],.0011,(60,48,31))
        # A curved seam picks up the light along the lower edge of the band.
        edge=np.linspace(-1.29,1.29,22)
        self.tube([(.0865*np.sin(q)*self.ratio,CHIN+.151,.001+.111*np.cos(q)**.74) for q in edge],
                  .0013,(57,50,44))

    def solid(self,p,f,rgb):
        self.parts.append(_part(p,[[.996,.992]]*len(p),f,(np.array(rgb)/255.)**2.2))

    def tube(self,centers,r,rgb):
        points=np.array(centers)
        geom=[]
        for i,p in enumerate(points):
            axis=points[min(i+1,len(points)-1)]-points[max(0,i-1)]
            axis/=np.linalg.norm(axis)
            a=np.cross(axis,[0,0,1] if abs(axis[2])<.94 else [0,1,0])
            a/=np.linalg.norm(a)
            b=np.cross(axis,a)
            for angle in np.linspace(0,math.tau,6):
                geom.append(p+r*(np.cos(angle)*a+np.sin(angle)*b))
        self.solid(geom,_grid(len(points),6,True),rgb)


def build_head(image,spec,*,background=None):
    h=Portrait(image,spec,background)
    h.surface()
    if h.cap: h.hardware()
    mouth_z=getattr(h,"mouth_depth",h.z_at(.807,.15)[0])
    report=dict(section_units=['sheet_y_px','width_mm','front_z_mm','back_z_mm'],
                sections=h.stats,profiles=[k for k in ('left','right','back') if k in spec],
                gear=spec.get('gear','none'),mouth_mm=[round(1000*(CHIN+(h.bottom-h.m)*h.px),2),
                round(1000*mouth_z,2),round(27*h.ratio,2),-1.0])
    return h.parts,h.atlas,report
