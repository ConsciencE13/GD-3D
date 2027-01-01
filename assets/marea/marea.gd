extends Node3D
## Seaside platform. Distances in metres. No external meshes, fonts or textures.
const SEA = preload("res://marea_sea.gdshader")
const SUN = preload("res://marea_sky.gdshader")
const INK="162338"
const TEAL="204559"
const CREAM="ffe3ad"
const BULB="fff0b9"
const BRASS="e98f39"
const RED="cf4432"
var mats={}
var rng=RandomNumberGenerator.new()
var waves
var glass
var signal_node
var train=Node3D.new()
var birds=[]
var start=4.6
var show_train=true

func _mat(hex,lit=true):
    var key=hex+str(lit)
    if not mats.has(key):
        var m=StandardMaterial3D.new()
        m.albedo_color=Color(hex)
        m.roughness=.94
        if not lit:
            m.shading_mode=BaseMaterial3D.SHADING_MODE_UNSHADED
        mats[key]=m
    return mats[key]

func _place(parent, mesh, pos, hex, lit=true):
    var n=MeshInstance3D.new()
    n.mesh=mesh
    n.material_override=_mat(hex,lit)
    n.position=pos
    if not lit:
        n.cast_shadow=GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
    parent.add_child(n)
    return n

func _box(parent, pos, size, hex, lit=true):
    var m=BoxMesh.new()
    m.size=size
    return _place(parent,m,pos,hex,lit)

func _rod(parent, a,b, radius,hex,lit=true):
    var m=CylinderMesh.new()
    m.height=a.distance_to(b)
    m.radial_segments=8
    m.rings=0
    m.top_radius=radius
    m.bottom_radius=radius
    var n=_place(parent,m,(a+b)/2.0,hex,lit)
    n.quaternion=Quaternion(Vector3.UP,(b-a).normalized())
    return n

func _sign(parent, pos, words, size, hex):
    var t=Label3D.new()
    parent.add_child(t)
    var font=FontVariation.new()
    font.base_font=ThemeDB.fallback_font
    font.variation_embolden=.7
    t.font=font
    t.font_size=100
    t.pixel_size=size/74.0
    t.outline_size=0
    t.modulate=Color(hex)
    t.text=words
    t.position=pos
    t.alpha_cut=Label3D.ALPHA_CUT_DISCARD
    return t

func _sunlight(angles, color, power, shadow):
    var x=DirectionalLight3D.new()
    x.rotation_degrees=angles
    x.light_color=Color(color)
    x.light_energy=power
    x.shadow_enabled=shadow
    x.directional_shadow_max_distance=18.0
    x.shadow_bias=.023
    x.shadow_normal_bias=.65
    x.light_angular_distance=1.15
    add_child(x)

func mount(spec):
    name="Marea"
    rng.seed=7442
    var props=spec.get("marea",{})
    show_train=props.get("train",true)
    start=props.get("departure",4.6)
    var env=Environment.new()
    env.background_mode=Environment.BG_SKY
    env.sky=Sky.new()
    var mat=ShaderMaterial.new()
    mat.shader=SUN
    env.sky.sky_material=mat
    env.ambient_light_source=Environment.AMBIENT_SOURCE_COLOR
    env.ambient_light_color=Color("d6dbff")
    env.ambient_light_energy=.68
    env.reflected_light_source=Environment.REFLECTION_SOURCE_DISABLED
    var we=WorldEnvironment.new()
    we.environment=env
    add_child(we)
    _sunlight(Vector3(-31,-32,0),"ffe0c2",.85,false)
    _sunlight(Vector3(-19,151,0),"ffb070",2.1,true)
    glass=ShaderMaterial.new()
    glass.shader=preload("res://glass.gdshader")
    _horizon()
    _platform()
    _station(props.get("name","MAREA"))
    if show_train:
        _car()
    sample(0)

func _horizon():
    var plane=PlaneMesh.new()
    plane.size=Vector2(360,245)
    var water=_place(self,plane,Vector3(0,-1.72,-80),INK,false)
    waves=ShaderMaterial.new()
    waves.shader=SEA
    water.material_override=waves
    # Layered headlands use unlit palette steps to keep the haze stable across shots.
    for layer in range(3):
        var back=[-111.0,-81.0,-58.0][layer]
        var points=PackedVector3Array()
        var heights=[]
        for i in range(73):
            var x=(i-36)*4.8
            var u=x/abs(back)
            var h=(.055+.045*sin(u*7.1+layer*1.7)+rng.randf_range(.0,.042))*abs(back)
            h*=smoothstep(.06,.53,abs(u+.055))
            heights.append(h-(1.05+layer*.13))
        for i in range(72):
            var x=(i-36)*4.8
            var a=Vector3(x,heights[i],back)
            var b=Vector3(x+4.8,heights[i+1],back)
            var c=Vector3(x,-5,back)
            var d=Vector3(x+4.8,-5,back)
            points.append_array(PackedVector3Array([a,b,c,b,d,c]))
        var arr=[]
        arr.resize(Mesh.ARRAY_MAX)
        arr[Mesh.ARRAY_VERTEX]=points
        var mesh=ArrayMesh.new()
        mesh.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES,arr)
        var ridge=_place(self,mesh,Vector3.ZERO,["cf7978","a46072","6e526b"][layer],false)
        ridge.material_override.cull_mode=BaseMaterial3D.CULL_DISABLED
    for i in range(84):
        var x=rng.randf_range(-84,-18)
        var y=rng.randf_range(1,6)*(.8+.2*cos(x*.4))
        var z=rng.randf_range(-54,-45)
        var p=Vector3(x,y*.5-1.8,z)
        var w=rng.randf_range(1.1,2.9)
        _box(self,p,Vector3(w,y,1.1),["6f546c","834e64","744c66","5e4963"][i%4],false)
        if i%3==0:
            _box(self,Vector3(x,y-2.2,z+.6),Vector3(.64,.19,.05),"ffac6f",false)
        for row in range(1,int(y)):
            for col in [-1,0,1]:
                if rng.randf()>.54:
                    var tone=["ffb063","bb7272","654458","d88964"][rng.randi_range(0,3)]
                    _box(self,Vector3(x+col*w*.272,y-1.76-row*.89,z+.625),Vector3(w*.135,.31,.04),tone,false)
        if i%5==0:
            _rod(self,Vector3(x,y-1.88,z),Vector3(x,y-.68,z),.036,"62475e",false)
            _box(self,Vector3(x,y-.92,z),Vector3(.49,.035,.05),"62475e",false)
    # Signal tower on a rocky breakwater.
    var point=Vector3(5.2,-1.72,-28)
    for i in range(14):
        var rock=point+Vector3(rng.randf_range(-3,5),-.35,rng.randf_range(-1.0,1))
        _box(self,rock,Vector3(2.5,1.8,1.7),"51455d",false).rotation.z=rng.randf_range(-.55,.55)
    for i in range(4):
        var y=.39+i*.81
        _rod(self,point+Vector3.UP*y,point+Vector3.UP*(y+.82),.57-.055*i,["48435b","ffaf79","9c474f","ffc78c"][i],false)
    _rod(self,point+Vector3.UP*3.62,point+Vector3.UP*3.77,.64,INK,false)
    _rod(self,point+Vector3.UP*3.77,point+Vector3.UP*4.32,.32,BULB,false)
    _rod(self,point+Vector3.UP*4.32,point+Vector3.UP*4.56,.48,RED,false)
    _rod(self,point+Vector3.UP*4.55,point+Vector3.UP*5.0,.034,INK,false)
    for i in range(7):
        var bird=Node3D.new()
        add_child(bird)
        for s in [-1,1]:
            var wing=Node3D.new()
            bird.add_child(wing)
            _box(wing,Vector3(.154*s,0,0),Vector3(.32,.041,.09),"4a354d",false)
            _box(wing,Vector3(.424*s,-.032,0),Vector3(.24,.025,.045),"4a354d",false).rotation.z=-s*.28
        birds.append(bird)

func _platform():
    # A single collision plane. All scripted actors keep their soles at world y=0.
    var ground=StaticBody3D.new()
    add_child(ground)
    var shape=CollisionShape3D.new()
    shape.shape=BoxShape3D.new()
    shape.shape.size=Vector3(38,.30,8)
    shape.position=Vector3(0,-.15,2.54)
    ground.add_child(shape)
    _box(self,shape.position,shape.shape.size-Vector3(0,.014,0),"433443")
    for j in range(9):
        for i in range(-8,9):
            var c=["967170","957474","a17e76","987876","886777"][(i*i+j*7+53)%5]
            _box(self,Vector3(i*1.37+float(j%2)*.685,-.046,j*.847-1.003),Vector3(1.36,.092,.836),c)
    _box(self,Vector3(0,.003,-.935),Vector3(29,.005,.216),"de9235")
    _box(self,Vector3(0,.003,-1.303),Vector3(29,.005,.088),CREAM)
    for i in range(-42,43):
        _box(self,Vector3(i*.243,.008,-.932),Vector3(.095,.007,.156),"ffbd60")
    for z in [-2.32,-3.74]:
        _box(self,Vector3(0,-.49,z),Vector3(60,.18,.109),TEAL)
        _box(self,Vector3(0,-.38,z),Vector3(60,.04,.146),"b17752")
    for i in range(-18,19):
        _box(self,Vector3(i*1.3,-.665,-3),Vector3(.30,.165,2.4),"7e5154")
    for i in range(-10,12):
        var x=i*2.43
        _rod(self,Vector3(x,-1.46,-4.52),Vector3(x,.32,-4.52),.041,INK)
    for h in [.29,-.12]:
        _rod(self,Vector3(-31,h,-4.52),Vector3(31,h,-4.52),.037,TEAL)
    for i in range(-3,4):
        var x=i*8.8+4.8
        _rod(self,Vector3(x,-1,-5.01),Vector3(x,4.47,-5.01),.078,TEAL)
        _rod(self,Vector3(x,3.6,-5.01),Vector3(x,4.18,-3.28),.039,TEAL)
        _rod(self,Vector3(x,4.18,-5.3),Vector3(x,4.18,-2.48),.063,INK)
        for k in range(10):
            var u=k/10.0
            var v=(k+1)/10.0
            for l in [0.0,.27]:
                var p=Vector3(x+u*8.8,3.96-sin(u*PI)*(.18+l),-3.04-l)
                var q=Vector3(x+v*8.8,3.96-sin(v*PI)*(.18+l),-3.04-l)
                _rod(self,p,q,.014,INK,false)

func _station(stop):
    # Enamel railway sign, shelter and varnished bench.
    for x in [-6.38,-2.23]:
        _box(self,Vector3(x,1.65,-.59),Vector3(.145,3.3,.19),TEAL)
        _box(self,Vector3(x,.17,-.59),Vector3(.26,.34,.32),INK)
        for h in [.60,.71]:
            _box(self,Vector3(x,h,-.59),Vector3(.148,.053,.195),BRASS)
        _rod(self,Vector3(x,2.69,-.59),Vector3(x,3.18,.59),.049,TEAL)
    for i in range(18):
        _box(self,Vector3(-7+i*.36,3.28,.54),Vector3(.38,.09,3.2),[RED,CREAM][i%2])
    _box(self,Vector3(-4.06,3.15,.54),Vector3(6.6,.18,3.26),TEAL)
    for i in range(4):
        _box(self,Vector3(-2.23,3.04,.02+i*.09),Vector3(1.74,.063,.06),BULB,false)
    var board=Node3D.new()
    add_child(board)
    board.position=Vector3(-1.805,2.146,-.446)
    board.scale=Vector3(.925,.925,.925)
    board.rotation_degrees.y=17
    _box(board,Vector3.ZERO,Vector3(1.68,.50,.084),INK)
    _box(board,Vector3(0,0,.044),Vector3(1.635,.456,.014),CREAM)
    _box(board,Vector3(0,0,.055),Vector3(1.606,.427,.014),"124450")
    _box(board,Vector3(-.61,0,.067),Vector3(.386,.422,.014),"e46435")
    _sign(board,Vector3(-.613,.008,.084),"07",.184,BULB)
    _sign(board,Vector3(.19,.04,.074),stop,.167,BULB)
    _box(board,Vector3(.16,-.127,.078),Vector3(.913,.018,.015),BULB,false)
    for side in [-1,1]:
        _box(board,Vector3(.585,-.126+side*.024,.078),Vector3(.087,.018,.013),BULB,false).rotation.z=-side*.63
    for x in [-3.13,-1.53]:
        _box(self,Vector3(x,.25,.15),Vector3(.065,.5,.56),INK)
        _box(self,Vector3(x,.57,-.063),Vector3(.06,.84,.062),TEAL).rotation.x=-.13
    for i in range(4):
        _box(self,Vector3(-2.33,.5,.39-i*.137),Vector3(2.08,.073,.121),"a84d32")
    for i in range(3):
        _box(self,Vector3(-2.33,.64+i*.143,-.084-i*.019),Vector3(2.08,.12,.053),"bd6442")
    # Far signal mast, two lenses and a maintenance ladder.
    var m=Vector3(-5.98,0,-4.79)
    _rod(self,m+Vector3.DOWN,m+Vector3.UP*2.42,.068,INK)
    _box(self,m+Vector3.UP*2.25,Vector3(.355,.773,.245),INK)
    for i in range(2):
        var p=m+Vector3(0,2.08+.336*i,.118)
        var lens=_rod(self,p,p+Vector3.BACK*.03,.124,"403445",false)
        if i==1:
            signal_node=lens
        _box(self,p+Vector3(0,.144,.043),Vector3(.31,.025,.207),INK)

func _car():
    add_child(train)
    train.name="Express_07"
    for k in range(2):
        var car=Node3D.new()
        train.add_child(car)
        car.position=Vector3(4.55+9.26*k,0,-3.05)
        _box(car,Vector3(0,1.14,0),Vector3(9.06,2.32,2.15),"bc3b25")
        _box(car,Vector3(0,1.67,0),Vector3(9.095,1.225,2.166),"efcca0")
        _box(car,Vector3(0,1.67,0),Vector3(9.11,.968,2.18),"1d3548")
        _box(car,Vector3(0,.38,0),Vector3(9.09,.077,2.18),CREAM)
        _box(car,Vector3(0,.51,0),Vector3(9.09,.033,2.18),BRASS)
        _box(car,Vector3(0,2.34,0),Vector3(9.15,.133,2.23),INK)
        _box(car,Vector3(0,2.47,0),Vector3(8.83,.155,1.93),TEAL)
        for x in [-3.34,3.34]:
            _box(car,Vector3(x,1.13,1.098),Vector3(1.08,2.23,.063),"ce5836")
            for s in [-1,1]:
                _box(car,Vector3(x+.25*s,1.68,1.136),Vector3(.388,.785,.024),INK)
                _box(car,Vector3(x+.25*s,1.68,1.151),Vector3(.34,.743,.01),"faa567",false)
            _box(car,Vector3(x,1.11,1.139),Vector3(.025,2.21,.021),INK)
            for s in [-1,1]:
                _box(car,Vector3(x+.075*s,1.075,1.15),Vector3(.04,.23,.048),INK)
                _box(car,Vector3(x+.075*s,1.095,1.18),Vector3(.025,.166,.024),CREAM)
            _box(car,Vector3(x,.28,1.151),Vector3(1.073,.038,.015),BRASS)
            _box(car,Vector3(x,2.205,1.14),Vector3(.88,.034,.035),INK)
            _box(car,Vector3(x,-.13,0),Vector3(1.9,.34,1.96),INK)
        for i in range(-2,3):
            var x=i*1.082
            _box(car,Vector3(x,1.69,1.1),Vector3(.972,.811,.04),"ffb567",false).material_override=glass
            _box(car,Vector3(x,1.26,1.14),Vector3(1.0,.048,.071),INK)
            _box(car,Vector3(x,2.12,1.14),Vector3(1.0,.021,.071),TEAL)
            _box(car,Vector3(x,1.929,1.132),Vector3(.971,.059,.033),"ffebaf",false)
            _box(car,Vector3(x-.287,1.69,1.138),Vector3(.034,.816,.057),TEAL)
            _box(car,Vector3(x,1.39,1.131),Vector3(.953,.17,.058),"82515a")
        _box(car,Vector3(-4.2,1.671,1.10),Vector3(.453,.795,.043),"fd995b",false)
        _sign(car,Vector3(2.027,.797,1.106),"07",.262,BULB)
        for j in range(4):
            _box(car,Vector3(-1.93,.68+j*.061,1.12),Vector3(.8,.023,.064),INK)
        for j in range(3):
            _box(car,Vector3(-.64+.194*j,.799,1.117),Vector3(.128,.427,.035),CREAM,false).rotation.z=-.62
        _sign(car,Vector3(.62,.809,1.116),"M A R E A",.131,BULB)
        _box(car,Vector3(-4.565,1.69,0),Vector3(.02,.775,1.89),"39485d")
        for j in [-1,1]:
            var p=Vector3(-4.55,.70,.735*j)
            _rod(car,p,p+Vector3.LEFT*.074,.154,BULB,false)
        _box(car,Vector3(0,2.64,0),Vector3(2.37,.31,1.38),TEAL)
        for i in [-1,1]:
            var a=Vector3(1,2.56,.48*i)
            var b=Vector3(0,3.14,.48*i)
            _rod(car,a,b,.032,INK)
            _rod(car,b,Vector3(1,3.64,.48*i),.032,INK)
        _rod(car,Vector3(1,3.64,-.83),Vector3(1,3.64,.83),.043,INK)

func sample(t:float):
    waves.set_shader_parameter("clock_s",t)
    if show_train:
        train.position.x=6.8-(t-start)*10.36
        glass.set_shader_parameter("clock_s",(t-start)*10.36/8.9)
    signal_node.material_override=_mat("ff4026" if t>start-.67 else "6dffcf",false)
    for i in range(birds.size()):
        var n=birds[i]
        var u=2.0*t+i*4.1
        n.position=Vector3(-13.5+t*1.79+i*1.25,5.36+sin(u*.4)*.45+.28*(i%3),-20.0-i*1.39)
        for k in range(2):
            n.get_child(k).rotation.z=(2*k-1)*(.23+.43*sin(u*2.16))
