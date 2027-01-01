"""Original garment cuts and controls over the local metre rig. No sheet projection."""
from __future__ import annotations

import hashlib
import json
import math

import numpy as np
from PIL import Image, ImageColor, ImageDraw

from pair import _digest, publish_model
from pair_body import _Mesh, _chain, _hand, _leg
from pair_rig import RIG_SHA256, rest_pose
from design_face import portrait
from physique import tailor


def fabric(colors, clothes, tailored=False):
    """The torso has two registered UV islands. Other parts pick padded swatches."""
    palette = {}
    rgb = {k:colors[k] for k in ("skin","coat","accent","trim","pants","boots")}
    rgb.update(rubber="#1a2028", metal="#ddae63")
    atlas = Image.new("RGB", (544,352), rgb["coat"])
    draw = ImageDraw.Draw(atlas)
    for i,(key,value) in enumerate(rgb.items()):
        x = i*48
        draw.rectangle((x,304,x+47,351),value)
        palette[key] = (x+24,328)
    style = clothes["style"]
    for k in (0,272):
        def band(y, h, color):
            draw.rectangle((k,y,k+271,y+h-1), rgb[color])
        if style == "jacket":
            band(0,58,"trim")
            band(264,35,"trim")
            if k==0:
                draw.rectangle((128,0,143,276),rgb["trim"])
                draw.rectangle((134,0,137,276),rgb["metal"])
                for y in range(25,267,5):
                    draw.line((133,y,138,y),rgb["trim"])
        if clothes["stripes"]:
            # Chevron across the shoulder blades, piping and a high-vis waist band.
            for y,h in ((62,12),(204,16),(224,4)):
                if k==0:
                    for x in [0,144]:
                        draw.rectangle((x,y,x+127,y+h),rgb["accent"])
                else:
                    draw.line([(k,y),(k+136,y+27),(k+271,y)], rgb["accent"], h)
        elif style=="sweater":
            for y in range(65,260,23):
                band(y,3,"trim")
    data = np.array(atlas).astype(float)
    y,x = np.indices((300,atlas.width))
    # Fine two-thread weave in the actual texture, no random state or image input.
    data[:300] *= (.976+.023*((x+y)%2)-.026*((x-y)%5==0))[...,None]
    if tailored:
        return _woven(data,palette,rgb,clothes)
    return _Mesh(atlas.size,palette), Image.fromarray(data.astype("uint8"))


def _woven(data,palette,rgb,c):
    """Directional wrinkles, stitching and pocket shadows in flat pattern space."""
    y,x = np.indices((300,544))
    u = (x%272-136)/124
    v = y/300
    def ridge(d,w):
        z = d/w
        return np.exp(-(z-1.15)**2)*.5-np.exp(-z*z)
    # Folds run from the side seam towards the lower placket.
    side = abs(u)
    shade = .99-.11*side**3
    shade += .19*ridge(v+.15*side+.035*u-.93,.024)*side**.6
    shade += .14*ridge(v-.13*side-.71,.019)*side
    shade += .14*ridge(v+.15*side-.57,.026)*side
    shade += .15*ridge(side+.18*v-.84,.026)
    shade += .12*ridge(side-.32*v-.46,.052)*v
    shade += .11*ridge(v-.90,.006)
    shade += .07*ridge(v-.883,.002)*(x%6<4)
    if c['style']=='shirt':
        front = (x<272)&(y<119)
        shade += (.26*ridge(side-.086,.012)+.21*ridge(y-116,1.5))*front*(side<.10)
        shade -= .11*front*(side<.086)
        shade += .18*ridge(v-.136-.09*(1-side**2),.014)*(x>=272)
    if c['style']=='jacket':
        # Draw the pocket body directly on the shell so it follows every
        # bend. Flap and snap are separately raised geometry.
        edge = np.maximum(abs(side-.49)-.205,abs(y-119)/131-.18)
        shade += (.34*ridge(edge,.017)-.095*(edge<0))*(x<272)
        shade -= .22*((edge<0)&(y<111)&(x<272))
        shade += .12*ridge(side-.49,.026)*(x<272)*(edge<0)
    data[:300] *= shade[...,None]
    # Each leg gets a complete front and back panel, with room for both
    # side seams. Grain, cross-folds, pocket welt and topstitching.
    y,x = np.indices((448,544))
    u = (x%272-136)/124
    v = y/448
    tint = .98+.032*np.sin(x*1.71+y*1.34)-.06*((x+2*y)%7==1)
    tint += .14*ridge(u+.08*np.sin(v*16)-.12,.23)
    active = np.exp(-((v-.575)/.085)**2)+np.exp(-((v-.862)/.082)**2)
    for offset,slope in [(0,.038),(.041,-.022),(.069,-.037)]:
        tint += .19*ridge(v% .30-.208-offset+slope*u,.011)*active
    tint += .17*ridge(v-.21-.065*u,.018)*np.exp(-((v-.2)/.13)**2)
    tint += .17*ridge(v-.15+.07*u,.015)*np.exp(-((v-.2)/.13)**2)
    tint += .34*ridge(u-.88,.024)+.15*ridge(u-.82,.01)*(y%6<4)
    line = v-.16+.15*u*u
    tint += .39*ridge(line,.012)*(x<272)*(u>.02)*(v<.156)
    tint += .21*ridge(line-.021,.004)*(x<272)*(u>.02)*(v<.17)*(x%6<4)
    tint += .22*ridge(np.maximum(abs(u)-.56,abs(v-.122)*7-.41),.023)*(x>271)
    tint -= .25*np.exp(-((v-.054)/.043)**2)
    cloth = np.array(ImageColor.getrgb(rgb["pants"]))*tint[...,None]
    atlas = np.concatenate([data,cloth],axis=0)
    return _Mesh((544,800),palette),Image.fromarray(atlas.clip(0,255).astype('uint8'))


def body(spec):
    fit, c = spec["body"], spec["clothes"]
    mesh, atlas = fabric(spec["palette"],c,"figure" in spec)
    if "figure" in spec:
        return tailor(mesh,atlas,spec)
    # Recipes from before named figures retain their exact original geometry.
    rest = rest_pose()
    def torso(p):
        return _chain(p[1],["Hips","Spine","Spine2","Chest"],[(.92,1.09),(1.09,1.20),(1.20,1.31)])
    def neck(p):
        return _chain(p[1],["Chest","Neck","Head"],[(1.41,1.49),(1.49,1.575)])
    def oval(rows,color,w=torso):
        mesh.oval([(y,0,z,rx,rz,0,t) for y,z,rx,rz,t in rows],color,w,20)

    hip = fit["hips"]
    bulk = {"shirt":.93,"jacket":1.05,"sweater":1.0}[c["style"]]
    bust,waist = .197*fit["chest"]*bulk, .181*fit["waist"]*bulk
    thick = fit["depth"]*bulk
    # Geometry reaches inside the trouser waistband. Keep the deltoid close
    # to the fixed shoulder joint for small and large chest circumferences.
    hem = max(.183*hip,waist)
    profiles = [(.928,hem*.94,max(.121*hip,.107*thick),.60),(.95,hem*1.02,max(.13*hip,.12*thick),.83),
                (.994,hem*1.02,.127*thick,.91),(1.013,hem,.122*thick,1.),
                (1.043,waist*1.02,.116*thick,.89),(1.099,waist,.111*thick,1.),
                (1.185,(waist+bust)*.5,.12*thick,.95),(1.28,bust,.138*thick,1.),
                (1.339,bust*1.018,.128*thick,.97),(1.405,.19+(bust-.19)*.38,.108*thick,.96),
                (1.442,.15,.092*thick,1.),(1.465,.10,.071*thick,.96),(1.474,.058,.058,.70)]
    def surface(row,u,v):
        y,rx,rz,t = row
        fold = math.sin(16*u+38*y)*max(0,1-abs(y-1.04)*10)
        return (u*rx,y,(rz+.004*fold)*v),u,y,t*(.80+.18*abs(v)-.095*u+.06*fold)
    def uv(u,y,front,p):
        return (136+(0 if front else 272)+u*124,12+270*(1.474-y)/.546)
    mesh.loft(profiles,24,surface,uv,torso)
    oval([(1.419,0,.065,.067,.9),(1.47,0,.061,.059,.9),(1.50,.001,.054,.053,.84),
          (1.53,.007,.052,.048,.71),(1.58,.019,.041,.039,.61)],"skin",neck)
    oval([(1.426,0,.095,.10,.72),(1.456,0,.099,.089,1.),(1.484,0,.076,.071,.8)],
         "trim" if c["style"]=="sweater" or c["scarf"] else "coat")
    if c["scarf"]:
        for dy,tone in [(0,.84),(.025,1.)]:
            oval([(1.428+dy,.002,.105,.099,.64),(1.45+dy,.002,.108,.104,tone),
                  (1.47+dy,.002,.095,.092,.97)],"trim")
            q = mesh.parts[-1]["positions"]
            q[:,1] += (1 if dy else -1)*.11*q[:,0]-.17*q[:,2]
        mesh.box((-.067,1.444,.079),(.043,.039,.061),"metal",torso)
        mesh.box((-.067,1.444,.109),(.029,.023,.004),"accent",torso)
        mesh.box((-.067,1.444,.111),(.009,.012,.004),"trim",torso)
    if c["style"]=="jacket":
        # Curved chest follows the same silhouette and spine weights as the shell.
        for sign in (-1,1):
            for cy,h,key,brightness in [(1.263,.119,"coat",.70),(1.306,.037,"trim",1.),
                                       (1.302,.013,"metal",1.)]:
                mesh.box((sign*.47*bust,cy,.0),(.015 if key=="metal" else .47*bust,h,.019),key,torso,brightness)
                p = mesh.parts[-1]["positions"]
                ys,xs,zs,_ = zip(*profiles)
                p[:,2] += np.interp(p[:,1],ys,zs)*np.sqrt(1-(p[:,0]/np.interp(p[:,1],ys,xs))**2)
                p[:,2] += {"coat":.002,"trim":.012,"metal":.021}[key]
        mesh.box((0,1.359,.132*thick),(.015,.05,.018),"metal",torso)
    if c["style"]=="shirt":
        for y,rx,rz,t in profiles[3:-2]:
            mesh.box((0,y,rz),(.012,.012,.008),"accent",torso)
    for side,s in [(".L",1),(".R",-1)]:
        def joint(name):
            return rest[name+side]
        arm,fore,wrist = [abs(joint(b)[0]) for b in ("Arm","Forearm","Hand")]
        def arm_skin(p):
            return _chain(abs(p[0]), [k+side for k in ("Clavicle","Arm","Forearm","Hand")],
                          [(arm-.056,arm+.058),(fore-.053,fore+.056),(wrist-.034,wrist+.027)])
        def arm_surface(row,u,v):
            x,ry,rz,dy,t,c = row
            return (s*x,joint("Arm")[1]+dy-s*u*ry,joint("Arm")[2]+v*rz),u,t,c*(.85-.18*s*u+.08*v)

        start = len(mesh.parts)
        def sleeve(rows,key):
            mesh.loft([(x,r,r*1.05,dy,0,t) for x,r,dy,t in rows],16,arm_surface,key,arm_skin)
        girth = fit["arms"]*bulk
        short = c["sleeves"]=="short"
        outer = [(.126,.047,-.016,.64),(.175,.068,-.011,.90),(.217,.079,-.008,1.),
                 (.263,.081,-.01,1.),(.342,.072,-.008,.95),(.407,.07,-.006,.91)]
        if not short:
            outer += [(.47,.063,-.006,.87),(.525,.069,-.002,1.),(.594,.061,0,.96),
                      (.64,.055,0,.94),(.661,.057,0,.98),(.677,.043,0,.85)]
        sleeve([(x,r*girth,d,t) for x,r,d,t in outer],"coat")
        x = .404 if short else .68
        r = (.073 if short else .05)*girth
        sleeve([(x-.017,r,0,.75),(x-.01,r*1.07,0,1.),(x+.022,r*.95,0,.97)], "trim")
        if c["stripes"]:
            for x,w in [(.30,.031),(.342,.012)]:
                sleeve([(x,.082*girth,-.009,.97),(x+w,.079*girth,-.009,1.)],"accent")
        if short:
            sleeve([(.392,.052,-.005,.61),(.445,.049,-.004,.96),(.478,.046,0,.84),
                    (.531,.05,0,1.),(.613,.036,0,.99),(.698,.03,0,.85)],"skin")
        _hand(mesh,rest,side,s,arm_surface,arm_skin,"trim" if c["gloves"] else "skin")
        for part in mesh.parts[start:]:
            x = part["positions"][:,0]
            x[:] = s*arm+(x-s*arm)*fit["reach"]
        _leg(mesh,[],joint,side,s,hip,c["pants"]=="short",c["cargo"],False,None,
             lambda y: 1+(fit["depth"]-1)*min(1.,max(0.,(y-.3)*2)))
    report = dict(mode=c["style"], arm_scale=fit["reach"], chest_width_m=2*bust,
                  waist_width_m=2*waist, controls=fit, clothes=c)
    return mesh.parts, atlas, report


def build(project, actor_id, spec):
    trunk,coat,fit = body(spec)
    skull,face,profile = portrait(spec["face"], spec["palette"], spec.get("figure"))
    def proof(parts,atlas):
        return dict(mesh_atlas_sha256=_digest(parts,atlas),
                    triangles=sum(len(p["faces"]) for p in parts),uv_px=list(atlas.size))
    report = dict(format="gd-psx-pair/0.9",input_mode="design",generator_version="1.2.0" if spec.get("figure") else "1.1.0",
                  id=actor_id,rig_sha256=RIG_SHA256,body=proof(trunk,coat),head=proof(skull,face),
                  body_fit=fit,head_fit=profile,skin_rgb=ImageColor.getrgb(spec["palette"]["skin"]),
                  recipe_sha256=hashlib.sha256(json.dumps(spec, sort_keys=True, ensure_ascii=False,
                                                           separators=(",",":")).encode()).hexdigest())
    return publish_model(project,actor_id,spec,report,trunk,coat,skull,face)
