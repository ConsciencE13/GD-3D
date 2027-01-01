"""Map an arbitrary pair of front and profile panels to a first landmark recipe.
Coordinates use image pixels, independent of sheet layout. Review the recipe
visually for perspective, occluded edges, unusual garment cuts and expression."""
import argparse,json,sys
from pathlib import Path
import numpy as np
from PIL import Image

HERE=Path(__file__).resolve().parent

def transform(src,dst):
    a,top,bottom=src
    b,y,z=dst
    if z<=y: raise ValueError("Top must be above bottom")
    scale=(z-y)/(bottom-top)
    return lambda x:round(b+(x-a)*scale,3),lambda q:round(y+(q-top)*scale,3)

def bounds(path,x,y):
    with Image.open(path) as img:
        if not 0<=x<img.width or not 0<=y<img.height:
            raise ValueError(f'{path.name}: landmark ({x},{y}) outside {img.size}')

def foreground(path):
    with Image.open(path) as img:
        a=np.array(img.convert('RGBA')).astype(float)
    # Exclude neutral chart markings on grey sheets. Do not rely on background colour alone.
    return (np.ptp(a[:,:,:3],axis=-1)>22)&(a[:,:,3]>170)

def snap(mask,y,l,r):
    radius=max(3,round((r-l)*.14))
    y=int(round(y))
    on=np.mean(mask[max(y-2,0):y+3],axis=0)>.5
    edges=np.where(np.diff(np.r_[False,on,False]))[0]
    runs=[(int(a),int(b)) for a,b in edges.reshape(-1,2) if a<.5*(l+r)<b]
    if len(runs)==1:
        a,b=runs[0]
        if max(abs(a-l),abs(b-r))<=radius: return a,b
    return None

def create(args):
    recipe=json.loads((HERE/'measure.json').read_text(encoding='utf8'))
    b,h=recipe['body'],recipe['head']
    for path,group in ((args.body,[args.t[2],args.t[1],args.t[4]]),(args.face,args.front),
                        (args.body,args.side),(args.face,args.profile)):
        x,y,z=group
        bounds(path,x,y)
        bounds(path,x,z)
    l,top,c,r,end=args.t
    if not 0<=l<c<r: raise ValueError('T-pose requires left < centre < right')
    bounds(args.body,r,end)
    x,y=transform([550,89,1040],[c,top,end])
    b['t_pose']=args.t
    b['outer_arm_y']=y(b['outer_arm_y'])
    b['dress_y']=list(map(y,b['dress_y']))
    if args.snap: mask=foreground(args.body)
    snapped=[]
    for key,(row,left,right) in b['widths'].items():
        row,left,right=y(row),x(left),x(right)
        if args.snap and key in ('waist','hip','hem','knee','ankle'):
            match=snap(mask,row,left,right)
            if match:
                left,right=match
                snapped.append(key)
        b['widths'][key]=[row,left,right]
    x,y=transform(b['side_axis'],args.side)
    b['side_axis']=args.side
    for key,(row,left,right) in b['side_depth'].items():
        b['side_depth'][key]=[y(row),x(left),x(right)]
    x,y=transform([350,142,397],args.front)
    h['face_x']=args.front[0]
    h['rows']=list(map(y,h['rows']))
    for k in ('eyes','mouth','hair_edges'):
        h[k]=list(map(x,h[k]))
    x,y=transform(h['side_axis'],args.profile)
    h['side_axis']=args.profile
    h['profile_x']=list(map(x,h['profile_x']))
    recipe['height_m']=args.height
    recipe['style']['photo_root_samples']=[]
    recipe['photo_guides']=[]
    recipe['style']['garment']=args.fabric
    print('Snapped to visible edges:',snapped)
    return recipe

def cli():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--body',required=True,type=Path)
    p.add_argument('--face',required=True,type=Path)
    p.add_argument('--t',required=True,type=int,nargs=5,metavar=('LEFT','TOP','CENTRE','RIGHT','SOLE'))
    for flag in ('side','front','profile'):
        p.add_argument('--'+flag,required=True,type=int,nargs=3,metavar=('AXIS','TOP','BOTTOM'))
    p.add_argument('--height',type=float,default=1.7)
    p.add_argument('--fabric',choices=['satin','sheet'],default='satin')
    p.add_argument('--snap',action='store_true',help='Refine visible silhouette against a grey background')
    p.add_argument('--out',required=True,type=Path)
    args=p.parse_args()
    recipe=create(args)
    with args.out.open('x',encoding='utf8') as f: json.dump(recipe,f,indent=2)
if __name__=='__main__':
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    cli()
