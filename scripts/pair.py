"""Independent two-sheet build for GD-PSX. No reference model is loaded."""
from __future__ import annotations
import hashlib
import io
import json
from pathlib import Path
import shutil

import numpy as np
from PIL import Image, ImageOps
from cast import HOME, PRODUCT, PRODUCT_VERSION, inspect, load_glb, read, sha, valid_id, write, cast_lock
from timeline import need, number, validate
from pair_body import build_body
from pair_head import build_head
from pair_rig import export_glb, rest_pose, RIG_SHA256

EXAMPLES=HOME/'examples'
KATE=HOME/'assets/pair/kate'

def verify_kate():
    expected=read(KATE/'manifest.json')
    for name in ('body.png','head.png','marks.json','kate.glb','report.json','take.json','four_views.json','studio_cyc.gdshader'):
        path=KATE/name
        need(path.is_file() and sha(path)==expected.get(name),f'Kate preset missing or changed: {path}')
    report=read(KATE/'report.json')
    need(report['id']=='kate' and report['model']['sha256']==expected['kate.glb']
         and all(report[k]['input_sha256']==expected[k+'.png'] for k in ('body','head')),
         'Kate source or model mismatch')
    return report

# Platform math libraries (ucrt, glibc with or without FMA) differ in the last
# bits, and zlib builds compress the same atlas differently. Accept rounding
# noise only: 1 um in position, never another topology, UV layout, rig or pixel.
TOLERANCE=dict(POSITION=1e-6,NORMAL=1e-4,TEXCOORD_0=1e-6,COLOR_0=1e-5,WEIGHTS_0=1e-5)

def compare_models(built,reference):
    """Measure a rebuilt GLB against its hash-verified reference. Raise on real drift."""
    def unpack(path):
        doc,buf,digest=load_glb(path)
        def array(i):
            a=doc['accessors'][i]
            view=doc['bufferViews'][a['bufferView']]
            width={'SCALAR':1,'VEC2':2,'VEC3':3,'VEC4':4,'MAT4':16}[a['type']]
            kind={5121:'u1',5123:'<u2',5125:'<u4',5126:'<f4'}[a['componentType']]
            need('byteStride' not in view,'Expected packed GLB arrays')
            return np.frombuffer(buf,kind,a['count']*width,view.get('byteOffset',0)+a.get('byteOffset',0)).reshape(-1,width)
        need(len(doc['meshes'])==1 and len(doc['meshes'][0]['primitives'])==1 and len(doc['images'])==1,'Expected one pair mesh')
        primitive=doc['meshes'][0]['primitives'][0]
        view=doc['bufferViews'][doc['images'][0]['bufferView']]
        with Image.open(io.BytesIO(buf[view.get('byteOffset',0):][:view['byteLength']])) as im:
            pixels=np.asarray(im.convert('RGB'))
        # Buffer layout follows the PNG length. Names follow the chosen ID.
        nodes=[{k:v for k,v in n.items() if k!='name'} if 'mesh' in n else n for n in doc['nodes']]
        scene={k:doc.get(k) for k in ('asset','skins','animations','materials','textures','samplers','extensionsUsed')}
        return doc,array,primitive,pixels,dict(scene,nodes=nodes,extras={k:v for k,v in doc['extras'].items() if k!='id'}),digest
    a,a_array,a_mesh,a_pixels,a_scene,a_sha=unpack(built)
    b,b_array,b_mesh,b_pixels,b_scene,b_sha=unpack(reference)
    if a_sha==b_sha: return dict(mode='bytes')
    lost=[k for k in b_scene if a_scene[k]!=b_scene[k]]
    need(not lost and a_mesh==b_mesh and len(a['accessors'])==len(b['accessors']),
         'Kate mesh, atlas or rig drift: GLB structure '+', '.join(lost))
    need(a_pixels.shape==b_pixels.shape and np.array_equal(a_pixels,b_pixels),'Kate mesh, atlas or rig drift: atlas pixels')
    names={i:k for k,i in b_mesh['attributes'].items()}
    worst={}
    for i in range(len(b['accessors'])):
        x,y=a_array(i),b_array(i)
        name=names.get(i,f'accessor {i}')
        need(x.shape==y.shape and x.dtype==y.dtype,f'Kate mesh, atlas or rig drift: {name} layout')
        gap=float(np.max(abs(x.astype(float)-y),initial=0))
        limit=TOLERANCE.get(name,0)
        need(gap<=limit,f'Kate mesh, atlas or rig drift: {name} differs by {gap:.3g}, limit {limit:g}')
        if name in TOLERANCE: worst[name]=gap
    return dict(mode='tolerance',max_difference=worst)

def kate_inputs(body,head):
    return (Path(body).resolve()==(KATE/'body.png').resolve() and
            Path(head).resolve()==(KATE/'head.png').resolve())

# The included manual calibrations are matched separately. Replacing a single
# sheet must not reset the other. The images are example inputs, never meshes.
_SHEETS={'body.png':('body','marks'),'head.png':('head','marks'),'duty.png':('head','duty')}
_BUILTIN=(*_SHEETS,'marks.json','duty.json')


def _patrol_hashes():
    # Keep unrelated user projects usable even without the example pack.
    try:
        data=read(HOME/'assets/pair/patrol.json')
        if isinstance(data,dict):
            return {n:data[n] for n in _BUILTIN if isinstance(data.get(n),str) and len(data[n])==64}
    except (ValueError,OSError):
        pass
    return {}


PATROL=_patrol_hashes()
EXAMPLE_KEYS={PATROL[n]:meta for n,meta in _SHEETS.items() if n in PATROL}
MAX_PIXELS=20_000_000


def verify_demo(names=_BUILTIN):
    for name in names:
        path=EXAMPLES/name
        need(name in PATROL and path.is_file() and sha(path)==PATROL[name],
             f'Patrol reference missing or changed: {name}. Restore the original or choose your own sheets.')


def _builtin_sheet(path):
    path=Path(path)
    return path.name.lower() in _SHEETS and path.parent.resolve()==EXAMPLES.resolve()


def _sheet_digest(path):
    path=Path(path)
    digest=sha(path)
    if _builtin_sheet(path):
        need(digest==PATROL.get(path.name.lower()),f'Patrol reference changed: {path.name}')
    return digest


def _sheet_keys(body,head):
    b,h=_sheet_digest(body),_sheet_digest(head)
    need(b!=h,'Use different images for the costume and portrait sheets')
    bk,hk=EXAMPLE_KEYS.get(b),EXAMPLE_KEYS.get(h)
    need((not bk or bk[0]=='body') and (not hk or hk[0]=='head'),
         'The supplied portrait and costume sheets are reversed')
    # Both presets contain a full body calibration. Read only the chosen one.
    if bk and hk:
        bk=('body', hk[1])
    return bk,hk


def load_image(path, *, keep_alpha=False):
    with Image.open(path,formats=('PNG','JPEG','WEBP')) as im:
        need(48<=min(im.size) and im.width*im.height<=MAX_PIXELS and max(im.size)<=8192,
             'Use a sheet of at most 20 MP and 8192 px per side, at least 48 px per side')
        im=ImageOps.exif_transpose(im)
        if 'A' in im.getbands() or 'transparency' in im.info:
            rgba=im.convert('RGBA')
            if keep_alpha:
                return rgba
            bg=Image.new('RGB',im.size,(245,245,245))
            bg.paste(rgba,mask=rgba.getchannel('A'))
            return bg
        return im.convert('RGB')


def _runs(mask,minimum):
    edges=np.flatnonzero(np.diff(np.r_[False,mask,False].astype('i1')))
    return [(int(a),int(b)) for a,b in edges.reshape(-1,2) if b-a>=minimum]


def _detect(im,kind):
    """Conservative first pass for unlabelled, flat-background sheets."""
    from pair_detect import detect_multiview
    detected=detect_multiview(im,kind)
    if detected: return detected
    small=im.copy()
    small.thumbnail((1280,1280),Image.Resampling.BILINEAR)
    rgb=np.asarray(small,dtype='i2')
    h,w=rgb.shape[:2]
    bg=np.median(np.vstack([rgb[:3].reshape(-1,3),rgb[-3:].reshape(-1,3),
                            rgb[:,:3].reshape(-1,3),rgb[:,-3:].reshape(-1,3)]),axis=0)
    mask=np.max(abs(rgb-bg),axis=-1)>29
    # Ignore the headings and registration lines of the grey multi-view
    # layout. Locate the *upper* row before looking for horizontal gaps.
    if np.ptp(bg)<16 and 60<bg.mean()<215:
        mask&=(np.ptp(rgb,axis=2)>20)|(rgb.mean(2)<bg.mean()-25)
    bands=_runs(mask.sum(1)>.042*w,max(8,.13*h))
    def box(a,y,b,Y):
        return [round(a*im.width/w),round(y*im.height/h),round(b*im.width/w),round(Y*im.height/h)]
    if bands:
        y,Y=bands[0]
        dh=Y-y
        cols=_runs(mask[y:Y].sum(0)>max(3,dh*.036),w*.026)
        if kind=='head' and len(cols)==6 and len(bands)>=2 and dh<h*.49:
            # Front, two obliques, two opposing profiles and back. Exclude
            # flared shoulders of a bust, and the lower wireframe row.
            a,b=cols[0]
            width=mask[y:y+round(.63*dh),a:b].any(0).sum()
            peaked=width<.82*(b-a)
            stop=y+round(dh*(.812 if peaked else .802))
            d={'gear':'patrol' if peaked else 'none'}
            for name,k in [('front',0),('left',2),('right',3),('back',5)]:
                a,b=cols[k]
                xs=np.flatnonzero(mask[y:stop-round(.1*dh),a:b].any(0))
                if len(xs): d[name]=box(int(a+xs[0]),y,int(a+xs[-1]+1),stop)
            if 'front' in d: return d
        if kind=='body' and len(cols)>=7 and dh>h*.46:
            # Long thin hands can introduce several tiny gaps in the column
            # projection. The last six panels are the relaxed views.
            arm_zone=mask[y+int(.16*dh):y+int(.30*dh),:cols[-6][0]]
            xs=np.flatnonzero(arm_zone.any(0))
            if len(xs) and .75*dh<xs[-1]-xs[0]<1.35*dh:
                l,r=cols[-4]
                return dict(front=box(int(xs[0]),y,int(xs[-1]+1),Y),back=box(l,y,r,Y),
                            gear='none',build=1.,pose='T',pants='long',sleeves='short',cargo=False)
    runs=_runs(mask.sum(0)>h*.017,max(8,w*.048))
    boxes=[]
    for a,b in runs:
        rows=_runs(mask[:,a:b].sum(1)>(b-a)*.031,max(10,h*.21))
        if not rows: continue
        y,Y=max(rows,key=lambda span:span[1]-span[0])
        if kind=='head' and (Y-y)/(b-a)>1.36:
            # Portrait with a neck: refine the chin in the editor.
            Y=min(Y,round(y+(b-a)*1.39))
        box=[round(a*im.width/w),round(y*im.height/h),round(b*im.width/w),round(Y*im.height/h)]
        boxes.append(box)
    if not boxes:
        boxes=[[0,0,im.width,im.height]]
    d={'front':boxes[0], 'gear':'none'}
    if len(boxes)==2:
        d['back' if kind=='body' else 'left']=boxes[1]
    if kind=='body':
        x,y,X,Y=boxes[0]
        d.update(build=1.,pose='T' if X-x>.72*(Y-y) else 'A',pants='long',sleeves='long',cargo=False)
    return d


def measure(body,head):
    if kate_inputs(body,head):
        verify_kate()
        return read(KATE/'marks.json')
    bk,hk=_sheet_keys(body,head)
    out={'cm':175}
    for kind,path,matched in (('body',body,bk),('head',head,hk)):
        if matched:
            name=matched[1]+'.json'
            # An external sheet still works if its optional preset is unavailable.
            try:
                verify_demo([name])
            except (OSError,ValueError):
                if _builtin_sheet(path):
                    raise
            else:
                example=read(EXAMPLES/name)
                out[kind]=example[kind]
                if kind=='body': out['cm']=example['cm']
                continue
        out[kind]=_detect(load_image(path),kind)
    return out


def _check_marks(spec,body,head,back=None):
    def point(p,n):
        return type(p) is list and len(p)==n and all(number(x) for x in p)
    need(isinstance(spec,dict) and number(spec.get('cm')) and 120<=spec['cm']<=230,'cm must be 120..230')
    for role,im,names in [('body',body,('front','back','patch','boot','side')),('head',head,('front','left','right','back'))]:
        marks=spec.get(role)
        need(isinstance(marks,dict) and 'front' in marks,'Missing '+role+'.front')
        need(marks.get('gear','none') in ('none','patrol'),'Invalid '+role+'.gear')
        for name in names:
            if name not in marks: continue
            box=marks[name]
            need(point(box,4),f'{role}.{name} expects [x, y, right, bottom]')
            a,b,c,d=map(round,box)
            extent=5 if name in ('patch','boot') else 24
            source=back if role=='body' and name=='back' and back is not None else im
            need(0<=a<c<=source.width and 0<=b<d<=source.height and min(c-a,d-b)>=extent,
                 f'{role}.{name} crop outside image or too small')
            marks[name]=[a,b,c,d]
        if role=='head':
            for k in ('eye_y','nose_y','mouth_y'):
                need(k not in marks or number(marks[k]),'Invalid '+k)
            if 'ear' in marks:
                need(point(marks['ear'],2) and 'left' in marks,'ear requires a left profile')
                x,y=marks['ear']
                a,b,c,d=marks['left']
                need(a<x<c and b<y<d,'ear outside the left profile')
        else:
            need(marks.get('pose','T') in ('T','A'),'Expected T or A pose')
            need(all(marks.get(k,'long') in ('short','long') for k in ('sleeves','pants')),'Invalid garment length')
            need(type(marks.get('cargo',False)) is bool,'cargo must be boolean')
            need(number(marks.get('build',1)) and .75<=marks.get('build',1)<=1.3,'Invalid build')
            if 'skin' in marks:
                need(point(marks['skin'],2) and all(0<=round(q)<r for q,r in zip(marks['skin'],im.size)),'Invalid skin sample')
            rows=marks.get('rows',{})
            need(isinstance(rows,dict) and all(isinstance(r,dict) and all(number(q) for q in r.values()) for r in rows.values()),'Invalid body rows')
            for view,points in rows.items():
                need(view in ('front','back') and view in marks,'Rows require a matching view')
                a,b,c,d=marks[view]
                for key,v in points.items():
                    horizontal=key=='axis' or (key in ('cuff','wrist') and marks.get('pose','T')=='T')
                    need((a<=v<c if horizontal else b<=v<d),f'{view}.{key} outside body view')


def _digest(parts,texture):
    h=hashlib.sha256()
    for part in parts:
        for key in ('positions','uv','colors','faces'):
            h.update(np.ascontiguousarray(part[key],dtype='<u4' if key=='faces' else '<f4').tobytes())
        h.update(json.dumps(part['weights'],sort_keys=True,separators=(',',':'),default=float).encode())
    h.update(texture.tobytes())
    return h.hexdigest()


def _atlas(body,head,coat,face):
    w=max(coat.width,face.width)
    h=coat.height+face.height+4
    a=Image.new('RGB',(w,h))
    for parts,im,y in [(body,coat,0),(head,face,coat.height+4)]:
        a.paste(im,(0,y))
        for part in parts:
            part['uv']=(np.asarray(part['uv'])*im.size+[0,y])/[w,h]
    return a


def _skin(image,marks):
    box=marks['front']
    x,y,X,Y=box
    u,v=map(round,marks.get('skin',[(x+X)*.5,y+.128*(Y-y)]))
    area=image.crop((max(0,u-3),max(0,v-3),min(image.width,u+4),min(image.height,v+4)))
    return tuple(int(q) for q in np.median(np.asarray(area),axis=(0,1)))


def _take(alias,scale):
    def shot(at,eye,aim,ortho):
        return dict(at=at,eye=[v*scale for v in eye],aim=[v*scale for v in aim],
                    ortho=ortho*scale,focus='lead')
    return dict(version='0.1',title=PRODUCT+' / '+alias,width=1280,height=720,fps=24,duration=7.,
                set='studio',look=dict(skin='source',msaa=4,grade=0,dither=0,pixel=1),
                actors=[dict(id='lead',cast=alias,path=[[0,0,0,0,0],[.55,0,0,0,0],[1.9,0,0,0,-46],
                       [2.65,0,0,0,-46],[3.65,0,0,0,-90],[4,0,0,0,-90],
                       [5.55,0,0,0,-180],[6.95,0,0,0,-272]],clips=[dict(at=0,clip='Stand')])],
                shots=[shot(0,[0,1.60,3],[0,1.60,0],.445),
                       shot(2,[0,1.37,3],[0,1.37,0],.92),
                       shot(4,[0,1.07,3],[0,.89,0],1.98)])


def sheet_geometry(actor_id,body,head,spec,views=None):
    """Measure the sheets and fit both meshes before selecting an output format."""
    if views is None:
        _sheet_keys(body,head)
        b=load_image(body)
        h=load_image(head)
        body_sha,head_sha=sha(body),sha(head)
    else:
        b,h=views.front,views.face
        body_sha,head_sha=(views.inputs[k]['sha256'] for k in ('front','face'))
    back=views.back if views else None
    _check_marks(spec,b,h,back)
    shade=_skin(b,spec['body'])
    trunk,coat,fit=build_body(b,spec['body'],rest_pose(),shade,
                              side_sections=views.sections if views else None,back_image=back)
    skull,face,profile=build_head(h,spec['head'],background=views.face_bg if views else None)
    scale=spec['cm']/176.9
    def proof(parts,texture,key,digest,img):
        return dict(input_sha256=digest,input_px=list(img.size),mesh_atlas_sha256=_digest(parts,texture),
                    triangles=sum(len(p['faces']) for p in parts),uv_px=list(texture.size),kind=key)
    if fit.get('mode')=='dress':
        # Align the head at the actual crown, including uncapped portraits.
        lift=1.769-max(float(part['positions'][:,1].max()) for part in skull)
        for part in skull: part['positions'][:,1]+=lift
        profile['mouth_mm'][0]+=lift*1000
        profile['lift_m']=lift
        fit['dimensions_cm']={key:round(fit[key+'_width_m']*scale*100,2) for key in ('chest','waist','hip')}
    report=dict(format='gd-psx-pair/0.9',generator_version=PRODUCT_VERSION,id=actor_id,rig_sha256=RIG_SHA256,
                body=proof(trunk,coat,'body',body_sha,b),head=proof(skull,face,'head',head_sha,h),
                body_fit=fit,head_fit=profile,skin_rgb=shade)
    if views is not None:
        report.update(input_mode='three_views',inputs=views.inputs)
        profile['hidden']=['face profile','back of head','occluded ears']
    return report,trunk,coat,skull,face


def _build(project,actor_id,body,head,spec,views=None):
    return publish_model(project,actor_id,spec,*sheet_geometry(actor_id,body,head,spec,views))


def publish_model(project,actor_id,spec,report,trunk,coat,skull,face):
    """Shared receipt, rig and atlas contract for image and parameter builds."""
    fit,profile=report['body_fit'],report['head_fit']
    scale=spec['cm']/176.9
    atlas=_atlas(trunk,skull,coat,face)
    output=project/'cast'/(actor_id+'.glb')
    report['model']=export_glb(output,actor_id,trunk+skull,atlas,scale,arm_scale=fit.get("arm_scale",1.))
    strict=report.get('input_mode') in ('three_views','design')
    if strict:
        from rig_schema import NAMES
        model=report['model']
        need(model['weighted_joints']==len(NAMES) and model['dropped_triangles']==0,
             'Incomplete skin or collapsed geometry')
    package=project/'pair'/actor_id
    package.mkdir(parents=True)
    write(package/'marks.json',spec)
    write(package/'report.json',report)
    entry=dict(inspect(output,require_all=strict),ref='pair',reference_sha256=None,format='gd-psx-pair/0.9',
               report_sha256=sha(package/'report.json'),marks_sha256=sha(package/'marks.json'),
               mouth_mm=[round(float(q)*scale,3) for q in profile['mouth_mm']])
    return entry,report


def create(project,actor_id,body,head,spec,add=False,*,side=None,view_options=None,design=False):
    from gd import publish_dir,empty_dir,TEMPLATE
    project=Path(project).resolve()
    need(not project.is_relative_to(HOME.resolve()),'Use a project outside the installation')
    original=None
    if design:
        need(side is None and body is None and head is None,'Design expects a recipe only')
        from design import validate_recipe
        validate_recipe(spec)
    elif side is None and kate_inputs(body,head):
        reference=verify_kate()
        if spec==read(KATE/'marks.json'):
            original=reference
    valid_id(actor_id)
    need(actor_id not in ('con','prn','aux','nul') and not (len(actor_id)==4 and actor_id[:3] in ('com','lpt') and actor_id[-1].isdigit()),'Reserved ID')
    if add:
        need((project/'project.godot').is_file() and (project/'cast.json').is_file() and (project/'take.json').is_file(),'Missing project')
        for rel in ('cast','cast.json','pair'):
            need((project/rel).resolve()==project/rel,'Expected local cast and pair paths')
        bank=read(project/'cast.json')
        need(isinstance(bank,dict) and all(isinstance(item,dict) and item.get('sha256') and item.get('ref')
            for item in bank.values()),'Cannot add to a malformed cast registry')
        glb=project/'cast'/(actor_id+'.glb')
        dest=project/'pair'/actor_id
        need(actor_id not in bank and not glb.exists() and not dest.exists() and not glb.is_symlink() and not dest.is_symlink(),'Use a new cast ID')
    else:
        empty_dir(project)
    views=None
    if side is not None:
        from pair_views import prepare
        need(spec is None,'Separate views require automatic marks')
        views=prepare(body,side,head,load_image,**(view_options or {}))
        spec=views.marks
    elif isinstance(spec,dict):
        need('side_view' not in spec,'Use three_views.py with the original side image')
    with publish_dir(project if add else project.parent,'.pair-') as temp:
        root=temp/'scene'
        if not add:
            shutil.copytree(TEMPLATE,root,ignore=shutil.ignore_patterns('.godot','*.uid','*.import'))
            (root/'audio').mkdir()
            file=root/'project.godot'
            file.write_text(file.read_text(encoding='utf8').replace('GD-3D • Marea',PRODUCT+' / '+actor_id),encoding='utf8')
        (root/'cast').mkdir(parents=True)
        if design:
            from design_mesh import build
            entry,report=build(root,actor_id,spec)
        else:
            entry,report=_build(root,actor_id,body,head,spec,views)
        if original:
            # Hashes cover 64-bit weights and signs of near-zero sums, so they only
            # match on the platform of the reference. Measure the exported model.
            proof=lambda r:[{q:v for q,v in r[k].items() if q!='mesh_atlas_sha256'} for k in ('body','head')]
            need(proof(report)==proof(original) and report['rig_sha256']==original['rig_sha256'],
                 'Kate mesh, atlas or rig drift')
            matched=compare_models(root/'cast'/(actor_id+'.glb'),KATE/'kate.glb')

        if add:
            with cast_lock(project):
                bank=read(project/'cast.json')
                need(isinstance(bank,dict),'Invalid cast registry')
                need(actor_id not in bank and not glb.exists() and not dest.exists() and not glb.is_symlink() and not dest.is_symlink(),'Use a new cast ID')
                dest.parent.mkdir(exist_ok=True)
                glb.parent.mkdir(exist_ok=True)
                bank[actor_id]=entry
                (root/'cast'/glb.name).rename(glb)
                try:
                    (root/'pair'/actor_id).rename(dest)
                    try: write(project/'cast.json',bank)
                    except Exception:
                        dest.rename(root/'pair'/actor_id)
                        raise
                except Exception:
                    glb.rename(root/'cast'/glb.name)
                    raise
        else:
            if original:
                state=read(KATE/'take.json')
                angles=read(KATE/'four_views.json')
                for take in (state,angles):
                    for actor in take['actors']: actor['cast']=actor_id
                    validate(take,root)
                write(root/'four_views.json',angles)
                shutil.copyfile(KATE/'studio_cyc.gdshader',root/'studio_cyc.gdshader')
                project_text=file.read_text('utf8').replace('width=1280','width=448').replace('height=720','height=840')
                file.write_text(project_text.replace(PRODUCT+' / '+actor_id,PRODUCT+' / Kate · Кейт' if actor_id=='kate' else PRODUCT+' / '+actor_id),'utf8')
            else:
                state=_take(actor_id,spec['cm']/176.9)
            validate(state,root)
            write(root/'take.json',state)
            write(root/'cast.json',{actor_id:entry})
            root.rename(project)
    return dict(project=str(project),id=actor_id,glb=str(project/'cast'/(actor_id+'.glb')),
                report=str(project/'pair'/actor_id/'report.json'),body=report['body']['mesh_atlas_sha256'],
                head=report['head']['mesh_atlas_sha256'],model=report['model'],
                **({'reference_match':matched} if original else {}))
