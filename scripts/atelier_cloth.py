"""Parametric textile pigments and original motifs in each local garment's UV space."""
import numpy as np
from PIL import Image,ImageDraw

def tint(base,figure,atlas,color,accent):
    dst=np.array(atlas.convert("RGB"))
    main=np.array(color,dtype=np.float32)
    edge=np.array(accent,dtype=np.float32)
    def blend(box,design):
        x0,y0,x1,y1=box
        panel=dst[y0:y1,x0:x1]
        y,x=np.mgrid[y0:y1,x0:x1].astype('f')
        rgb=panel.astype('f')
        w,dye=design(x,y,*rgb.transpose(2,0,1))
        a=np.clip(w,0,1)[...,None]
        panel[:]=np.clip(rgb*(1-a)+dye*a,0,255).round().astype('u1')
    def ink(luma,lines):
        return np.clip(luma,.16,2.3)[...,None]*np.where(lines[...,None],edge,main)
    def badge(cx,cy,r,kind):
        layer=Image.new("RGBA",atlas.size)
        g=ImageDraw.Draw(layer)
        c=tuple(map(int,edge))+(240,)
        dark=(20,27,39,215)
        if kind=="track":
            for i in (-1,1):
                x=cx+i*r*.64
                g.line([(x+r*.45,cy-r),(x-r*.23,cy+r),(x+.18*r,cy+r)],fill=dark,width=max(3,int(r*.65)))
                g.line([(x+r*.45,cy-r),(x-r*.23,cy+r),(x+.18*r,cy+r)],fill=c,width=max(2,int(r*.36)))
        if kind=="sun":
            g.ellipse((cx-r,cy-r,cx+r,cy+r),fill=dark,outline=c,width=max(1,r//10))
            for i in range(5):
                z=int(r*(.76**2-((i-2)*.28)**2)**.5)
                y=cy+int((i-2)*.28*r)
                g.line((cx-z,y,cx+z,y),width=max(1,int(.18*r)),fill=(255,209-i*22,100,230))
            g.polygon([(cx-r*.66,cy+r*.5),(cx-r*.22,cy-r*.1),(cx+.05*r,cy+r*.23),(cx+.29*r,cy),(cx+.78*r,cy+r*.5)],fill=dark)
        if kind=="star":
            for i in [0,1]:
                dx=r*(1-.25*i)
                dy=r*(.25+.75*i)
                g.polygon([(cx-dx,cy),(cx,cy-dy),(cx+dx,cy),(cx,cy+dy)],fill=c)
        x0,y0,x1,y1=layer.getbbox()
        stamp=np.asarray(layer.crop((x0,y0,x1,y1))).astype('f')
        pix=dst[y0:y1,x0:x1]
        a=stamp[:,:,3:]/255.
        pix[:]=np.clip(pix*(1-a)+stamp[:,:,:3]*a,0,255).astype('u1')
    if base=="mira":
        sport=figure=="woman_athletic"
        def cotton(x,y,r,g,b):
            mask=(b-g-3)/15*((r>g+27)&(r>b+24))
            stripe=(abs(y-273)<1.5)|(abs(y-267)<1)
            if sport:
                stripe|=(abs((y-237)-.32*abs(x-99))<3)&(x<190)
                stripe|=(abs((y-245)-.32*abs(x-99))<1)&(x<190)
            luma=((r*1.45+g+b)/545.)**1.6
            return mask,ink(luma*(1+.037*np.cos(x*2.5)),stripe)
        blend((0,108,665,295),cotton)
        def jean(x,y,r,g,b):
            mask=(b-r+1)/30*((b>g)&(y>313))
            wash=np.array([.42,.37,.45] if sport else [.68,.79,.88])
            return mask,np.stack((r,g,b),axis=-1)*wash+np.maximum(b-145,0)[...,None]*.52
        blend((0,303,665,458),jean)
        badge(100,207 if sport else 219,16 if sport else 22,"track" if sport else "sun")
    if base=="beach_girl":
        def waves(x,y,r,g,b):
            tile=(x>940)&(x<1340)&(y>1045)&(y<1495)
            mask=(b-g-9)/24*(r>g+18)
            stripe=tile&((y+np.sin(x*.024)*34)%86<12)
            return mask,ink((r+g+b)/482.,stripe)
        blend((0,453,2048,2048),waves)
    if base=="kate":
        def lace(x,y,r,g,b):
            seam=(np.abs(b-g)<46)&(r>g+3)&(y>=246-.54*np.minimum(abs(x-436),50))
            dye=((.65*r+.20*g+.15*b)/161.)**2.2
            spark=np.maximum((g-159)/72,0)**1.5
            return seam,main*dye[...,None]+edge*spark[...,None]*.67
        # Only the dress islands. Keep the arms and necklace skin-coloured.
        blend((285,222,575,603),lace)
        blend((915,260,1119,480),lace)
    if base=="relay":
        pro=figure=="man_muscular"
        def polo(x,y,r,g,b):
            hit=(r-1.62*g-20)/42*(r>b*1.6)
            bands=(abs(y-533)<4)|(abs(y-524)<2)
            if pro:
                bands|=(abs(y-455+.34*(x-461))<13)|(abs(y-478+.34*(x-461))<3)
                bands|=(abs(y-357)<3)&(abs(x-457)>93)
            else:
                bands|=(abs(y-433)<2)|(abs(y-445)<2)
            return hit,ink((r+g*.67)/233.,bands)
        blend((246,268,660,566),polo)
        blend((1518,255,1840,589),polo)

    if base=="patrol":
        def twill(x,y,r,g,b):
            return (b-r-1)/19*(g>r),ink((r+g+b)/389.,abs(y-431)<2)
        blend((259,272,679,523),twill)
        blend((1321,147,1856,531),twill)
    if base=="vibeman":
        def jersey(x,y,r,g,b):
            return np.ones_like(x),ink((r+g+b)/76., (abs(y-968)<4)|(abs(y-980)<2))
        blend((103,745,825,1024),jersey)
        def tartan(x,y,r,g,b):
            m=np.minimum(r/236,1)
            a=np.array([28,28,43])
            line=((x+5)%124<3)|((y-14)%80<3)
            return np.ones_like(x),np.where(line[:,:,None],main*.85,a+(edge-a)*m[...,None])
        blend((1012,276,2000,942),tartan)
        badge(223,855,54,"sun")
    atlas.paste(Image.fromarray(dst))
