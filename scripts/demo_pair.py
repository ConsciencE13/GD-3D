"""Build two takes of the same officer as one editable Godot project."""
from pathlib import Path
import argparse
import json
import shutil
import sys
from cast import HOME,PRODUCT,read,write,verify
from gd import publish_dir,empty_dir
from pair import EXAMPLES,create,verify_demo
from timeline import need,validate


def compare(model_a,model_b):
    def actor(alias,sign):
        # Lateral spacing changes on cuts, never in a visible frame.
        def key(t,distance,yaw):
            return [t,sign*distance,0,0,yaw]
        return dict(id=alias,cast=alias,path=[
          key(0,.297,0),key(.63,.297,0),key(1.84,.297,-41),key(2.75,.297,-78),
          key(3.05,.297,-87),key(3.999,.297,-31),key(4,1.02,-31),
          key(5.25,1.02,-131),key(6.25,1.02,-211),key(7.5,1.02,-311),key(8.499,1.02,-391),
          key(8.5,1.02,-391),key(9.4,1.02,-373),key(10.6,1.02,-415),key(11.74,1.02,-437),
          key(11.75,.75,-373),key(12.85,.75,-364),key(14,.75,-349),
          key(15.49,.75,-322),key(15.5,.297,38),key(16.25,.297,25),
          key(17.6,.297,0),key(18,.297,0)],
          clips=[dict(at=0,clip='Stand'),dict(at=8.5,clip='Walk_In_Place',offset=.12),
                 dict(at=11.75,clip='Hand_Signal',loop=False),dict(at=15.5,clip='Stand')],
          bones={'Head':[[0,0,0,0],[.76,0,-3,-1],[2,-2,-5,0],[3.04,0,-3,0],
                         [3.92,0,0,0],[11.8,0,0,0],[13.3,-2,6,0],[14.65,0,0,0],
                         [15.5,1,0,0],[16.4,-1,-5,0],[17.71,0,0,0]]})
    def camera(start,aim,height):
        x=.085 if start==11.75 else 0
        return dict(at=start,eye=[x,aim+(.36 if height>2 else 0),3.7],aim=[x,aim,0],ortho=height,focus='solo')
    return dict(version='0.1',title=PRODUCT+' / Патрульный',width=1600,height=900,
                duration=18,fps=24,set='compare',look=dict(skin='source',msaa=4,grade=0,dither=0,pixel=1),
                actors=[actor('solo',-1),actor('duty',1)],
                shots=[camera(0,1.587,.667),camera(4,.899,2.4),camera(8.5,.899,2.4),
                       camera(11.75,1.365,1.69),camera(15.5,1.587,.667)],
                labels=[[0,'Портрет   /   2 варианта'],[4,'Поворот   /   360°'],[8.5,'Шаг на месте'],
                        [11.75,'Жест рукой'],[13.25,'Сетка в движении'],[15.5,'RIG-32   /   5 клипов']],
                triangles=[model_a['triangles'],model_b['triangles']])


def build(p):
    verify_demo()
    p=p.resolve()
    need(not p.is_relative_to(HOME),'Choose a folder outside the skill installations')
    empty_dir(p)
    with publish_dir(p.parent,'.demo-') as tmp:
        root=tmp/'film'
        a=create(root,'solo',EXAMPLES/'body.png',EXAMPLES/'head.png',read(EXAMPLES/'marks.json'))
        b=create(root,'duty',EXAMPLES/'body.png',EXAMPLES/'duty.png',read(EXAMPLES/'duty.json'),True)
        need(a['body']==b['body'] and a['head']!=b['head'],'Unexpected coupling between the two sheets')
        for f in ['compare.gd','labels.gd']:
            shutil.copyfile(HOME/'assets/pair'/f,root/f)
        shutil.copyfile(HOME/'assets/pair/editor/triangles.gdshader',root/'triangles.gdshader')
        take=compare(a['model'],b['model'])
        validate(take,root)
        verify(root,{},take['actors'])
        write(root/'take.json',take)
        path=root/'project.godot'
        path.write_text(path.read_text(encoding='utf8').replace(PRODUCT+' / solo',take['title']),encoding='utf8')
        root.rename(p)
    return dict(project=str(p),body_sha256=a['body'],solo=a['model'],duty=b['model'])


if __name__=='__main__':
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    ap=argparse.ArgumentParser(description=PRODUCT+" · "+__doc__)
    ap.add_argument('--version',action='version',version=PRODUCT)
    ap.add_argument('project',type=Path)
    try: print(json.dumps(build(ap.parse_args().project),ensure_ascii=False))
    except (ValueError,OSError) as exc: raise SystemExit(str(exc)) from None
