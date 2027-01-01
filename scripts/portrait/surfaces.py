"""UV baking from calibrated sheet regions. Inputs are only read at build time.
No photo planes or reference files are needed to pose the resulting asset."""
import numpy as np
from PIL import Image

def rgb(s):
    return np.array(tuple(bytes.fromhex(s.lstrip('#'))),float)

def texels(image,x,y):
    h,w=image.shape[:2]
    if x.min() < 0 or x.max() > w-2 or y.min()<0 or y.max()>h-2:
        raise ValueError('Sampling window outside its sheet. Recheck the landmark recipe.')
    u,v=x.astype(int),y.astype(int)
    a,b=(x-u)[...,None],(y-v)[...,None]
    return ((1-a)*image[v,u]+a*image[v,u+1])*(1-b)+((1-a)*image[v+1,u]+a*image[v+1,u+1])*b

def pixels(a):
    return Image.fromarray(np.clip(a,0,255).astype('uint8'))

def load(path):
    with Image.open(path) as im:
        return np.asarray(im.convert('RGB'))

def skin(m,sheet,recipe):
    h=recipe['head']
    base=rgb(recipe['style']['skin'])
    v,u=np.mgrid[0:825,0:600]/3
    x=u-100
    y=v+135
    cy=h['rows']
    # A piecewise UV map prevents moving the smile when the eyes are repositioned.
    sy=np.interp(y,[142,194,254,279,316,346,397],cy)
    sx=h['face_x']
    dx=np.interp(x,[-100,-66,-38,0,39,67,100],
            [h['hair_edges'][0]-sx-34,h['hair_edges'][0]-sx,h['eyes'][0]-sx,0,
            h['eyes'][1]-sx,h['hair_edges'][1]-sx,h['hair_edges'][1]-sx+33])
    mouth=np.interp(x,[-100,-38,0,39,100],[-100,h['mouth'][0]-sx,0,h['mouth'][1]-sx,100])
    dx+=(mouth-dx)*np.clip(1-abs(y-346)/22,0,1)
    edge=np.interp(y,[191,196,205,218,239,250,267,279,294,312,340,361,379,397],
                   [0,3,20,32,46,51,57,60,62,65,68,62,43,22])
    if sheet is not None:
        src=texels(load(sheet),sx+np.clip(dx,-.34*(cy[-1]-cy[0]),.34*(cy[-1]-cy[0])),sy)
        # Blend into temple tone before the hairline or neck can enter the map.
        alpha=np.clip(.5+(edge-abs(x))/5,0,1)*np.clip((y-193)/4,0,1)
        rim=base*(.87-.135*np.clip((y-348)/41,0,1))[...,None]*[1,.92,.87]
        img=(src*base/rgb('#ebad85'))*alpha[...,None]+rim*(1-alpha[...,None])
    else:
        raise ValueError('Missing head turnaround')
    m.atlas.paste(pixels(img),(1000,36))

def garment(m,path,recipe):
    b=recipe['body']
    # Map seams and hem line by line. The visible panel is mirrored where hair overlaps it.
    y,x=np.mgrid[291:695,391:710].astype(float)
    rows=[312,350,439,535,641,662]
    dy=np.interp(y,rows,b['dress_y'])
    master=np.interp(y,rows,[76,84,62.5,99,125.5,125.5])
    band=[(b['t_pose'][4]-b['t_pose'][1])/951]*2
    ratio=band+[(r-l)/w for (_,l,r),w in zip((b['widths'][k] for k in ('waist','hip','hem')),(125,205,250))]
    factor=np.interp(y,rows,ratio+[ratio[-1]])
    dx=(x-550)/master
    safe=np.clip(dx,-.89,.89)*master
    safe=np.where((y<411)&(safe>0),-safe,safe)
    style=recipe['style']
    if style['garment']=='sheet':
        panel=texels(load(path),b['t_pose'][2]+safe*factor,dy)*rgb(style['fabric'])/rgb('#ddad8c')
    elif style['garment']=='satin':
        f=.85+.105*np.sin(dx*8+y*.006)+.05*np.cos(dx*20)
        panel=rgb(style['fabric'])*f[...,None]
    else:
        raise ValueError('Choose sheet or satin for garment')
    m.atlas.paste(pixels(panel),(391,291))

def strands(m,style,photos):
    # Longitudinal albedo bands run with the locks all the way from the part to the hem.
    rng=np.random.default_rng(7331)
    v,u=np.mgrid[0:1000,0:835]
    s=u+6*np.sin(v*.006+u*.03)+.9*np.cos(v*.011+u*.042)
    a=np.zeros_like(s)
    for n,w in ((67,.068),(177,.052),(380,.033),(760,.017)):
        vals=rng.normal(0,w,n)
        a+=np.interp(s,np.linspace(-8,846,n),vals)
    a+=.051*np.sin(s*.095)+.034*np.sin(s*.043+v*.008)
    a+=.09*np.exp(-((v-223)/109)**2)+.09*np.exp(-((v-691)/173)**2)
    g=np.clip((v+11)/459,0,1)**.67
    root=rgb(style['hair_root'])
    samples=[]
    for path,guide in photos:
        marks=guide.get('root',[])
        if marks:
            img=load(path)
            for x,y in marks:
                if not (0<=x<img.shape[1] and 0<=y<img.shape[0]):
                    raise ValueError('Check hair root samples in '+str(path))
            samples.append(np.median([img[int(y),int(x)] for x,y in marks],axis=0))
    if samples:
        w=style['photo_weight']
        root=root*(1-w)+np.median(samples,axis=0)*w
    color=root+(rgb(style['hair'])-root)*g[...,None]
    data=color*(1+a[...,None]*[.93,1.06,1.15])*.91
    m.atlas.paste(pixels(data),(0,970))
    return root.round(2).tolist()
