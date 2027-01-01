"""Measure orthographic captures. Ratios are fractions of visible height;
an absolute delta is in percentage points, never a similarity score."""
import argparse,json,hashlib,sys
from pathlib import Path
from PIL import Image
import numpy as np

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def measure(directory,guide):
    def capture(name):
        img=np.asarray(Image.open(directory/(name+'.png')).convert('RGB')).astype('int16')
        fg=np.max(abs(img-img[1,1]),axis=-1)>21
        y,x=np.where(fg)
        if len(x)<.02*fg.size: raise ValueError('Empty view: '+name)
        if name in ('front','back','side','quarter') and (0 in (y.min(),x.min()) or y.max()==len(img)-1 or x.max()==img.shape[1]-1):
            raise ValueError('Clipped body view: '+name)
        return img,fg,int(y.min()),int(y.max()-y.min()+1)
    titles=['front','back','side','quarter','face','face_34','profile','profile_r','face_r','hair']
    digests={name:sha(directory/(name+'.png')) for name in titles}
    if len(set(digests.values()))!=len(titles): raise ValueError('Duplicate cameras')
    for name in titles: capture(name)
    rgb,front,y0,h=capture('front')
    _,side,s0,hs=capture('side')
    left,top,c,right,bottom=guide['t_pose']
    fh=bottom-top
    result={}
    def ratio(key,expected,found):
        result[key]={'guide':round(expected,5),'render':round(found,5),
          'delta_percentage_points':round(100*(found-expected),3)}
    def span(row):
        ix=np.flatnonzero(row)
        if not len(ix): raise ValueError('Missing silhouette')
        return float(ix[-1]-ix[0]+1)
    ratio('fingertips',(right-left)/fh,span(np.any(front,axis=0))/h)
    for name in ('hip','hem','knee','ankle'):
        y,x1,x2=guide['widths'][name]
        row=front[round(y0+(y-top)*h/fh)]
        if name in ('knee','ankle'): row=row[:len(row)//2]
        ratio(name,(x2-x1)/fh,span(row)/h)
    for name in ('hip','waist'):
        _,t,sole=guide['side_axis']
        y,x1,x2=guide['side_depth'][name]
        row=side[round(s0+(y-t)*hs/(sole-t))]
        # Reject a detached lock of hair in front of or behind the body.
        edges=np.where(np.diff(np.r_[False,row,False]))[0]
        width=max(b-a for a,b in edges.reshape(-1,2))
        ratio('profile_'+name,(x2-x1)/(sole-t),width/hs)
    return {'view_sha256':digests,'silhouette':result,
            'manual_review':['expression and eyes','profile and underside of chin','neck transition',
                             'cloth intersections under motion','covered or ambiguous landmarks']}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('build',type=Path)
    p.add_argument('--out',type=Path)
    args=p.parse_args()
    folder=args.build
    recipe=json.loads((folder/'recipe.json').read_text(encoding='utf8'))
    meta=json.loads((folder/'build.json').read_text(encoding='utf8'))
    if sha(folder/'godot'/'subject.glb')!=meta['sha256']: raise ValueError('Asset changed since generation')
    report=measure(folder/'views',recipe['body'])
    report['asset_sha256']=meta['sha256']
    result=json.dumps(report,indent=2)
    if args.out:
        with args.out.open('x',encoding='utf8') as f: f.write(result)
    print(json.dumps(report['silhouette'],indent=2))
if __name__=='__main__':
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    main()
