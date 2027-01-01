"""Diffuse skin atlas in sRGB with local hue changes and contact shadows.
Details stay in bind-space. No specular streaks baked into the complexion."""
import numpy as np
from surfaces import pixels,rgb

def texture(m,parts,style):
    tone=rgb(style['skin'])
    rng=np.random.default_rng(7)
    def sample(x,y,lower):
        a=np.abs(x)
        def mask(u,v,dx,dy):
            return np.exp(-((a-u)/dx)**2-((y-v)/dy)**2)
        if lower:
            warmth=.95*mask(.085,.469,.057,.052)+.74*mask(.08,.147,.042,.036)+.28*mask(.06,.62,.05,.116)
            shade=1-.065*mask(.0,.61,.048,.185)-.095*mask(.085,.73,.154,.084)
            shade+=.027*mask(.10,.35,.023,.112)+.03*mask(.113,.57,.042,.112)
        else:
            warmth=.72*mask(.367,1.34,.057,.084)+.6*mask(.69,1.34,.059,.054)
            warmth+=.35*mask(.148,1.349,.063,.06)+.38*mask(.071,1.25,.082,.058)
            collar=1.373+.017*np.sin((a-.024)*28.)
            shade=1-.178*mask(.015,1.474,.061,.055)-.08*mask(.108,1.324,.042,.11)
            shade+=.032*mask(.063,collar,.066,.008)-.028*mask(.056,collar-.015,.048,.012)
            shade+=.022*mask(.285,1.346,.087,.023)+.015*mask(.47,1.348,.076,.018)
            shade-=.039*mask(.016,1.396,.018,.013)
        base=tone*np.array([.855,.801,.775] if lower else [.884,.829,.819])
        if not lower:
            shade-=.12*mask(.076,1.38,.025,.10)+.078*mask(.05,1.435,.035,.08)
            warmth+=.7*mask(.03,1.42,.09,.073)
            shade+=.04*mask(.07,1.287,.055,.05)
            shade-=.055*mask(.01,1.305,.02,.04)
            shade+=.05*mask(.23,1.361,.134,.026)
        # Small flat planes, warm folds and cool halftones instead of a smooth uniform ramp.
        facets=np.zeros_like(x)
        for scale,strength in [(75,.007),(157,.004)]:
            u=(x*scale+y*18)%1
            v=(y*scale*.77)%1
            j=np.floor(x*scale+y*18)
            k=np.floor(y*scale*.77)
            f=np.sin((j+19)*37.7+k*84.2+(u>v)*38.12)*strength
            facets+=f
        noise=rng.normal(0,1.2,x.shape)
        mottling=.67*np.sin(y*77+x*42)*np.cos(y*43-x*81)
        return (base*(shade+facets)[...,None]+warmth[...,None]*[2,-9,-4]+
                (noise+mottling)[...,None]+mottling[...,None]*[.3,.25,-.4])
    # Two orthographic UV charts on connected regions only. Footwear has a separate palette.
    for label,x0,y0,w,h,cx,cy,scale in [
          ('figure',32,22,933,261,499,141,584),
          ('legs',14,312,351,630,190,906,653)]:
        j,i=np.mgrid[y0:y0+h,x0:x0+w]
        lower=label=='legs'
        m.atlas.paste(pixels(sample((i-cx)/scale,(cy-j)/scale+(0 if lower else 1.337),lower)),(x0,y0))
        start,stop=parts[label]
        # Never blend shoe hardware or jewellery into a skin patch.
        parent={}
        def find(k):
            while k!=parent.setdefault(k,k):
                parent[k]=parent[parent[k]]
                k=parent[k]
            return k
        for a,b,c in m.faces:
            if not start<=a<stop or m.uvs[a]!=(8,8): continue
            parent[find(b)]=find(a)
            parent[find(c)]=find(a)
        use=set()
        for idx in parent:
            x,y,z=m.positions[idx]
            col=m.colors[idx]
            if y>(.16 if lower else 1.26) or (lower and .159<z<.200 and .015<y<.039 and abs(col[2]/(col[0]+.0001)-.283)<.016):
                use.add(find(idx))
        # Keep whole components in a single UV chart, including detached digits.
        nail_islands={find(i) for i in parent if not lower and abs(m.positions[i][0])>.58 and m.colors[i][2]>.40}
        for idx in parent:
            if find(idx) not in use or find(idx) in nail_islands: continue
            x,y,z=m.positions[idx]
            if not lower and find(idx)!=find(start) and abs(x)<.57: continue
            if lower and y>.145: m.facets[idx]=style.get('planes',.59)
            if not lower and abs(x)<.585: m.facets[idx]=style.get('planes',.59)*(.95 if abs(x)>.124 else .56)
            s=np.clip((m.colors[idx][0]/.831)**.43,.56,1.08)
            ao=np.clip(s**.86,.64,1.)
            if lower: ao=.2+.8*ao
            m.uvs[idx]=(cx+x*scale,cy-(y-(0 if lower else 1.337))*scale)
            m.colors[idx]=(ao,ao**1.08,ao**1.10)
