"""Build a self-contained Godot project, bind GLB and audit from a pair of sheets."""
import argparse, hashlib, json, shutil, sys
from pathlib import Path
from time import perf_counter
import numpy as np
from PIL import Image
from mesh import Mesh
import head,hair,legs,figure,surfaces

HERE=Path(__file__).resolve().parent

def read_recipe(path):
    data=json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if data['schema']!=1 or not 1.15<data['height_m']<2.35:
        raise ValueError('Expected adult human in metres and calibration schema 1')
    for guide in (data['head']['rows'],data['body']['dress_y']):
        if not np.all(np.diff(guide)>0):
            raise ValueError('Landmark rows must be ordered from top to bottom')
    for key,value in data['shape'].items():
        if not np.isfinite(value) or (not key.endswith(('_mm','_px')) and not .5<value<1.65):
            raise ValueError(f'Check parameter {key}')
    return data

def adjust(m,data,parts):
    b,h,c=data['body'],data['head'],data['shape']
    left,top,center,right,bottom=b['t_pose']
    unit=(bottom-top)/951.
    span=(right-left)/(854*unit)
    def width(name,nominal):
        _,l,r=b['widths'][name]
        return (r-l)/nominal/unit
    waist=width('waist',125)*c['waist_width']
    hip=width('hip',204)*c['hip_width']
    sh=width('shoulder',184)*c['shoulder_width']
    hem=width('hem',248)*c['hip_width']
    kz=(b['side_axis'][2]-b['side_axis'][1])/736
    def depth(name,nominal):
        _,l,r=b['side_depth'][name]
        return (r-l)/(nominal*kz)*c['torso_depth']
    dw,dh=depth('waist',78),depth('hip',120)
    w_head=c['head_width']*(h['hair_edges'][1]-h['hair_edges'][0])/133*255/(h['rows'][-1]-h['rows'][0])
    h_head=c['head_length']
    guide_names=['hem','hip','waist','shoulder']
    rows=[bottom-(bottom-top)*.0]+[b['widths'][key][0] for key in guide_names]+[top]
    heights=1.7*(bottom-np.array(rows))/(bottom-top)
    if min(np.diff(heights))<=0:
        raise ValueError('Reference body landmarks out of order')
    def fit(points,mask):
        xyz=np.array(points,float)
        x,y,z=xyz.T.copy()
        a=np.abs(x)
        torso_scale=np.interp(y,[0,.70,.90,1.074,1.398,1.50],[hip,hem,hip,waist,sh,1])
        xx=x*torso_scale
        zz=z*np.interp(y,[.16,.50,.80,.903,1.074,1.36,1.47],[1,1,dh,dh,dw,c['torso_depth'],1])
        arm=(a>.16)&(y>1.242)&(y<1.42)
        xx[arm]=np.sign(x[arm])*np.interp(a[arm],[.16,.763],[.16*sh,.763*span])
        gg=1+(c['arm_girth']-1)*np.clip((a-.16)/.07,0,1)
        y[arm]=1.34+(y[arm]-1.34)*gg[arm]
        zz[arm]=z[arm]*gg[arm]
        thigh=(y<.69) | mask['legs']
        girth=c['leg_girth']*np.interp(y,[.12,.16,.48,.82],[1,width('ankle',36),width('knee',55),hip])
        axis=np.sign(x)*np.interp(y,[.12,.48,.84],[.079,.083,.095])
        xx[thigh]=(axis*hip+(x-axis)*girth)[thigh]
        zz[thigh]=(z*girth)[thigh]
        cranium=mask['head']
        xx[cranium]=x[cranium]*w_head
        zz[cranium]=z[cranium]
        y[cranium]=1.70+(y[cranium]-1.70)*h_head
        yy=np.interp(y,[0,.71325,.9027,1.07434,1.3979,1.70],heights)
        return np.stack([xx,yy,zz],axis=1)*(data['height_m']/1.70)
    mask={k:np.zeros(len(m.positions),bool) for k in ('head','legs')}
    for key in mask: mask[key][slice(*parts[key])]=True
    m.positions=fit(m.positions,mask).tolist()
    joint_masks={'head':np.array([name=='Head' for name in m.bones]),
      'legs':np.array([name.split('.')[0] in ('Leg','Shin','Boot','Toe') for name in m.bones])}
    m.bones=dict(zip(m.bones,fit(list(m.bones.values()),joint_masks).tolist()))
    tint=(surfaces.rgb(data['style']['skin'])/surfaces.rgb('#ebad85'))**2.2
    for i,(col,uv) in enumerate(zip(m.colors,m.uvs)):
        if uv==(8,8) and col[0]>col[1]*1.25 and col[0]>.28:
            m.colors[i]=tuple(np.clip(np.array(col)*tint,0,1))

def model(data,body,face,photos):
    c=data['shape']
    h=data['head']
    duration=h['side_axis'][2]-h['side_axis'][1]
    profile=h['profile_x']
    c=c.copy()
    if duration<=0 or profile[2]>=profile[1]: raise ValueError('Head profile must face left, with a visible nose tip')
    c['nose_projection']*=((profile[1]-profile[2])/duration)/ (20/255)
    c['lip_projection']*=np.clip(1+((profile[1]-profile[3])*255/duration-5)/14,.67,1.4)
    guide=data.get('photo_guides',[])
    marked=[]
    for i,path in enumerate(photos):
        annotation=guide[i] if i<len(guide) else {}
        if i==0 and not guide: annotation={'root':data['style'].get('photo_root_samples',[])}
        marked.append((path,annotation))
    measured=np.array(h['rows'],float)
    c['lines']=(142+255*(measured-measured[0])/(measured[-1]-measured[0])).tolist()
    c['eye_spacing']*=(h['eyes'][1]-h['eyes'][0])/(h['hair_edges'][1]-h['hair_edges'][0])*(133/77)
    c['mouth_width']=(h['mouth'][1]-h['mouth'][0])/(h['hair_edges'][1]-h['hair_edges'][0])*(133/77)
    for param in ('jaw_width','eye_spacing','mouth_width'):
        notes=[a[param] for _,a in marked if param in a]
        if notes:
            w=data['style']['photo_weight']
            c[param]=(1-w)*c[param]+w*float(np.median(notes))
    c['chin_mm']+=np.clip(((profile[1]-profile[4])/duration)*241,-8,8)
    m=Mesh()
    surfaces.skin(m,face,data)
    surfaces.garment(m,body,data)
    root=surfaces.strands(m,data['style'],marked)
    parts={}
    def part(name,fn):
        start=len(m.positions)
        fn()
        parts[name]=(start,len(m.positions))
    part('figure',lambda:figure.build(m,c))
    part('legs',lambda:legs.build(m,c))
    part('head',lambda:(head.head(m,c),hair.build(m,c)))
    if data['style']['pendant']:
        curve=[(0,1.361,.096),(.008,1.366,.093),(.018,1.371,.090),
          (.026,1.376,.087),(.035,1.382,.084),(.041,1.388,.081),
          (.046,1.394,.075),(.050,1.400,.068),(.052,1.405,.061),
          (.052,1.411,.050),(.051,1.417,.041),(.051,1.420,.026),(.050,1.421,.007)]
        part('pendant',lambda:head.jewel(m,curve))
    import complexion
    complexion.texture(m,parts,data['style'])
    adjust(m,data,parts)
    # Apply final unit scale to vertices and pivots together, after coiffure changes.
    factor=data['height_m']/np.ptp(m.positions,axis=0)[1]
    m.positions=(np.asarray(m.positions)*factor).tolist()
    m.bones={name:(np.array(v)*factor).tolist() for name,v in m.bones.items()}
    return m,parts,root

def source(path,role):
    with Image.open(path) as im: size=im.size
    return dict(role=role,name=path.name,pixels=size,sha256=hashlib.sha256(path.read_bytes()).hexdigest())

def main():
    t=perf_counter()
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--recipe',type=Path,default=HERE/'measure.json')
    p.add_argument('--body',type=Path,required=True)
    p.add_argument('--face',type=Path,required=True)
    p.add_argument('--photo',type=Path,action='append',default=[])
    p.add_argument('--out',type=Path,required=True)
    args=p.parse_args()
    out=args.out.resolve()
    if out.exists() and any(out.iterdir()): p.error('Choose an empty output folder')
    data=read_recipe(args.recipe)
    inputs=[source(args.body,'body'),source(args.face,'head')]
    inputs.extend(source(photo,'photo') for photo in args.photo)
    m,parts,hair_root=model(data,args.body,args.face,args.photo)
    out.mkdir(exist_ok=True,parents=True)
    project=out/'godot'
    project.mkdir()
    for f in ('studio.gd','studio.tscn','sheets.gd','project.godot'):
        if (HERE/f).exists(): shutil.copyfile(HERE/f,project/f)
    dest=project/'subject.glb'
    m.save(dest)
    (out/'recipe.json').write_text(json.dumps(data,indent=2),encoding='utf-8')
    info=dict(inputs=inputs,estimated=['depth of occluded anatomy','back of dress','ear shape','hair volume'],
      vertices=m.exported_count,triangles=len(m.faces),bones=len(m.bones),source_vertex_ranges=parts,
      span_m=np.ptp(m.positions,axis=0).round(5).tolist(),hair_root=hair_root,
      sha256=hashlib.sha256(dest.read_bytes()).hexdigest(),build_seconds=round(perf_counter()-t,3))
    (out/'build.json').write_text(json.dumps(info,indent=2),encoding='utf-8')
    print(dest,json.dumps(info))
if __name__=='__main__':
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    main()
