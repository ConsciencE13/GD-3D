extends Node3D
## Мыс. Геометрия, свет и материалы создаются на месте, без внешних декораций.
const SkyShader = preload("res://dusk.gdshader")
const SeaShader = preload("res://tide.gdshader")
const HaloShader = preload("res://halo.gdshader")
const WATER := -1.55
const BEARING := Vector2(0.197, 0.065)
const UP := Vector3.UP
var rng := RandomNumberGenerator.new()
var materials := {}
var sky: ShaderMaterial
var sea: ShaderMaterial

func _material(paint: String, flat := false, metal := 0.0) -> StandardMaterial3D:
    var key = [paint, flat, metal]
    if not materials.has(key):
        var m := StandardMaterial3D.new()
        m.albedo_color = Color(paint)
        m.metallic = metal
        m.roughness = 0.77 - metal * 0.52
        m.cull_mode = BaseMaterial3D.CULL_DISABLED
        m.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED if flat else BaseMaterial3D.SHADING_MODE_PER_PIXEL
        materials[key] = m
    return materials[key]

func _mesh(g: Mesh, m: Material, p: Vector3, cast := true) -> MeshInstance3D:
    var node := MeshInstance3D.new()
    node.mesh = g
    node.position = p
    node.material_override = m
    if not cast:
        node.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
    add_child(node)
    return node

func _box(p: Vector3, size: Vector3, paint: String, flat := false, metal := 0.0) -> MeshInstance3D:
    var g := BoxMesh.new()
    g.size = size
    return _mesh(g, _material(paint,flat,metal), p, not flat)

func _tube(p: Vector3, low: float, high: float, h: float, paint: String, flat := false, n := 12, metal := 0.0) -> MeshInstance3D:
    var g := CylinderMesh.new()
    g.height = h
    g.bottom_radius = low
    g.top_radius = high
    g.radial_segments = n
    g.rings = 0
    return _mesh(g, _material(paint,flat,metal), p, not flat)

func _beam(a: Vector3, b: Vector3, radius: float, paint: String, flat := false, n := 6, taper := 1.0) -> MeshInstance3D:
    var g = _tube((a+b)*0.5, radius, radius*taper, a.distance_to(b), paint, flat, n)
    g.quaternion = Quaternion(UP,(b-a).normalized())
    return g

func _orb(p: Vector3, size: Vector3, paint: String, flat := false, n := 10) -> MeshInstance3D:
    var g := SphereMesh.new()
    g.radius = 0.5
    g.height = 1.0
    g.radial_segments = n
    g.rings = 6
    var shape = _mesh(g,_material(paint,flat),p,not flat)
    shape.scale = size
    return shape

func _halo(p: Vector3, size: float, paint: String, rays := 0.0) -> void:
    var g := QuadMesh.new()
    g.size = Vector2.ONE*size
    var m := ShaderMaterial.new()
    m.shader = HaloShader
    m.set_shader_parameter("tint",Color(paint))
    m.set_shader_parameter("rays",rays)
    _mesh(g,m,p,false)

func _tri(st: SurfaceTool, a: Vector3, b: Vector3, c: Vector3, color: Color) -> void:
    st.set_color(color)
    st.add_vertex(a)
    st.add_vertex(b)
    st.add_vertex(c)

func _facets() -> SurfaceTool:
    var st := SurfaceTool.new()
    st.begin(Mesh.PRIMITIVE_TRIANGLES)
    return st

func _finish(st: SurfaceTool) -> void:
    var m := StandardMaterial3D.new()
    m.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
    m.cull_mode = BaseMaterial3D.CULL_DISABLED
    m.vertex_color_use_as_albedo = true
    m.vertex_color_is_srgb = true
    _mesh(st.commit(),m,Vector3.ZERO,false)

func _sun(direction: Vector3, paint: String, power: float, cast := false) -> void:
    var lamp := DirectionalLight3D.new()
    add_child(lamp)
    lamp.light_color = Color(paint)
    lamp.light_energy = power
    lamp.shadow_enabled = cast
    lamp.directional_shadow_max_distance = 8
    lamp.shadow_bias = 0.066
    lamp.shadow_normal_bias = 1.16
    lamp.light_angular_distance = 2.0
    lamp.look_at(-direction, UP)

func _practical(p: Vector3, paint: String, power: float, reach: float) -> void:
    var light := OmniLight3D.new()
    add_child(light)
    light.position = p
    light.light_color = Color(paint)
    light.light_energy = power
    light.omni_range = reach
    light.omni_attenuation = 1.2

func _twilight() -> void:
    var world := WorldEnvironment.new()
    var e := Environment.new()
    e.background_mode = Environment.BG_COLOR
    e.background_color = Color("ffc085")
    e.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
    e.ambient_light_color = Color("a4b4ff")
    e.ambient_light_energy = 0.45
    e.tonemap_mode = Environment.TONE_MAPPER_LINEAR
    e.tonemap_exposure = 1
    world.environment = e
    add_child(world)
    _sun(Vector3(0.99,0.52,0.39),"ffba79",0.95,true)
    _sun(Vector3(0.47,0.25,-0.9),"ff9a49",2.65)
    _sun(Vector3(-0.70,0.31,-0.58),"83bfff",1.84)
    var dome := SphereMesh.new()
    dome.radius = 232
    dome.height = 464
    sky = ShaderMaterial.new()
    sky.shader = SkyShader
    sky.set_shader_parameter("sun",BEARING)
    _mesh(dome,sky,Vector3.ZERO,false)
    var ocean := PlaneMesh.new()
    ocean.size = Vector2(650,450)
    sea = ShaderMaterial.new()
    sea.shader = SeaShader
    sea.set_shader_parameter("sun",BEARING)
    _mesh(ocean,sea,Vector3(0,WATER,-205),false)

# Triangulated rock rings with lighter facets along the western edge.
func _rock(st: SurfaceTool, x: float, z: float, rx: float, rz: float, h: float, palette: Array, top := 0.44, n := 13) -> void:
    var rings: Array = []
    var a0 := rng.randf_range(0.0,0.3)
    for i in range(n):
        var angle = a0 + i*TAU/n + rng.randf_range(-0.11,0.11)
        var spoke = Vector3(cos(angle)*rx,0,sin(angle)*rz)*rng.randf_range(0.91,1.09)
        var foot = Vector3(x,WATER,z)
        var lo = foot+spoke-UP*0.65
        var mid = foot+spoke*rng.randf_range(top*0.45+0.39,0.89)+UP*h*rng.randf_range(0.29,0.69)
        var hi = foot+spoke*top+UP*h*rng.randf_range(0.81,1.015)
        rings.append([lo,mid,hi])
    for i in range(n):
        var a = rings[i]
        var b = rings[(i+1)%n]
        var k = 0.0 if a[1].x<x-0.15*rx else 0.08
        for j in range(2):
            var c = Color(palette[j]).lerp(Color(palette[j+1]),rng.randf_range(0.06,0.8))
            _tri(st,a[j],b[j],b[j+1],c.darkened(k))
            _tri(st,a[j],b[j+1],a[j+1],c.lightened(rng.randf_range(0.015,0.06)))
        _tri(st,a[2],b[2],Vector3(x,WATER+h,z),Color(palette[2]).darkened(rng.randf_range(0,0.12)))

func _cottage(p: Vector3, w: float, wall: String) -> void:
    _box(p+UP*w*0.31,Vector3(1.0,0.62,0.72)*w,wall)
    for s in [-1.0,1.0]:
        var roof = _box(p+Vector3(s*0.26,0.72,0)*w,Vector3(0.65,0.13,0.85)*w,"9b403c")
        roof.rotation.z = -s*0.45
        _box(p+Vector3(s*0.22,0.37,0.37)*w,Vector3(0.14,0.24,0.035)*w,"ffcd78",true)
    _box(p+Vector3(-0.496,0.37,-0.05)*w,Vector3(0.035,0.18,0.21)*w,"ffc366",true)
    _box(p+Vector3(0.26,0.92,-0.14)*w,Vector3(0.14,0.40,0.16)*w,"c98777")

func _lighthouse(base: Vector3) -> void:
    var ivory = "eed5b2"
    var crimson = "ce3537"
    var iron = "242039"
    # The gallery, roof, copper ribs and panes are individual 3D parts.
    for row in [
        [0.0,0.40,1.085,1.02,"56465e"],
        [0.40,1.67,0.98,0.90,ivory],
        [1.67,2.82,0.90,0.82,crimson],
        [2.82,3.97,0.82,0.74,ivory],
        [3.97,5.02,0.74,0.67,crimson],
        [5.02,5.42,0.68,0.95,ivory],
        [5.42,5.57,1.08,1.08,iron],
        [5.57,5.85,0.63,0.63,crimson],
        [5.85,6.71,0.58,0.58,"ffd35e"],
        [6.71,6.84,0.75,0.75,iron],
        [6.84,7.30,0.78,0.12,crimson],
        [7.30,7.43,0.14,0.11,iron],
        [7.43,7.99,0.042,0.025,iron]
    ]:
        _tube(base+UP*(row[0]+row[1])*0.5,row[2],row[3],row[1]-row[0],row[4],row[0]==5.85,16)
    for i in range(12):
        var a = Vector3(cos(i*TAU/12.0),0,sin(i*TAU/12.0))
        var b = Vector3(cos((i+1)*TAU/12.0),0,sin((i+1)*TAU/12.0))
        _tube(base+UP*5.84+a*1.008,0.022,0.022,0.58,iron,true,6)
        _beam(base+UP*6.11+a*1.008,base+UP*6.11+b*1.008,0.023,iron,true)
        if i%2 == 0:
            _tube(base+UP*6.28+a*0.586,0.042,0.042,0.88,iron,true,6)
    for k in [1.05,2.31,3.46,4.56]:
        var p = base + UP*k + Vector3(-0.31,0,0.95)*(1.02-0.065*k)
        _box(p,Vector3(0.195,0.371,0.065),iron,true).rotation.y = -0.313
        _box(p+Vector3(-0.02,0,0.04),Vector3(0.121,0.295,0.03),"ffc469",true).rotation.y = -0.313
    var lamp = base+Vector3(-0.22,6.27,0.6)
    _orb(lamp,Vector3.ONE*0.54,"fffbe9",true)
    _halo(lamp+Vector3(0,0,0.36),8.1,"ff963c",1.15)
    _orb(base+UP*8.0,Vector3.ONE*0.11,"ff633a",true)

func _harbour() -> void:
    var st = _facets()
    var lavender = ["d87c84","e38987","ed9490"]
    var mauve = ["8c517c","995679","ab6389"]
    var indigo = ["41345e","503764","52345f"]
    var shore = ["1b1b37","362344","433450"]
    for i in range(21):
        var x: float = -80.0 + i*8.0
        var h: float = 0.64 + clampf((absf(x-19.0)-15)*0.34,0.0,11.0)*rng.randf_range(0.43,1.1)
        _rock(st,x,-136,13.0,9.0,h,lavender,0.18)
    for i in range(13):
        var x: float = -54.0+i*5.1
        _rock(st,x,-92,6.5,6,0.97+minf(12,maxf(0,absf(x-9)-9)*0.25)*rng.randf_range(0.325,0.84),mauve,0.29)
    _rock(st,38,-97,13,11,5.25,mauve)
    for i in range(7):
        _rock(st,-31.0+i*4.38,-48,6,5,8.9-i*1.27,indigo,0.23)
    _rock(st,18.9,-44.0,7.8,5.3,3.46,shore,0.64)
    _rock(st,15.4,-44.0,3.95,4.33,3.68,shore,0.67)
    _rock(st,14.1,-44.0,2.8,3.5,2.73,shore,0.62)
    for i in range(18):
        var px = rng.randf_range(10.4,21.5)
        var z = rng.randf_range(-43,-36)
        var r = rng.randf_range(0.16,1.32)
        _rock(st,px,z,r,r*0.7,r*rng.randf_range(0.4,1.27),shore,0.35,7)
    _finish(st)
    _lighthouse(Vector3(15.35,1.95,-44))
    _cottage(Vector3(16.9,1.86,-43.5),1.86,"ffd599")
    _cottage(Vector3(12.95,1.13,-44.0),1.29,"e99970")
    _cottage(Vector3(18.49,1.73,-43.1),1.14,"f7b483")
    for i in range(23):
        var pos = Vector3(rng.randf_range(17.3,20.9) if i<14 else rng.randf_range(12.58,14.2),1.46 if i<14 else 1.13,rng.randf_range(-46.0,-42.15))
        var h = rng.randf_range(0.56,2.01)
        _tube(pos+UP*h*0.46,h*0.19,0.017,h,"282941" if i%2 else "47334b",true,7)

func _terrace() -> void:
    _box(Vector3(0,-0.14,0.3),Vector3(4.8,0.17,3.2),"493245")
    for i in range(20):
        _box(Vector3(-2.28+0.24*i,-0.028,0.3),Vector3(0.234,0.056,3.2),"875247" if i%3 else "764144")
    # Painted rail slopes away from the camera. The brass trim catches the sun.
    var iron = "203346"
    var paint = "245a64"
    var wire = "bc8255"
    var a = Vector3(-1.9,0.908,-1.02)
    var b = Vector3(1.9,0.908,-0.24)
    for r in [[0.0,0.044,paint],[0.041,0.012,wire],[-0.087,0.012,iron],[-0.282,0.022,paint]]:
        _beam(a+UP*r[0],b+UP*r[0],r[1],r[2],false,12)
    for i in range(6):
        var pos: Vector3 = a.lerp(b,0.101+i*0.189)
        _tube(pos-UP*0.44,0.04,0.038,0.981,paint)
        for h in [0.06,-0.061,-0.292]:
            _tube(pos+UP*h,0.055,0.055,0.022,iron)
            _tube(pos+UP*(h+0.009),0.056,0.056,0.007,wire)
        _orb(pos+UP*0.08,Vector3(0.09,0.052,0.09),wire)
    var start = Vector3(-1.435,0.923,-0.942)
    _tube(start+UP*0.25,0.066,0.064,2.35,"463246")
    for k in [0.09,0.122,0.154,0.662,1.057]:
        _tube(start+UP*k,0.069,0.069,0.023,"e59a61",false,12,0.32)

func _lamps() -> void:
    var brass = "c68045"
    var iron = "33223b"
    var hook = Vector3(-1.435,1.888,-0.942)
    var light = Vector3(-1.089,1.547,-0.85)
    _beam(hook,light+UP*0.341,0.019,iron)
    _beam(hook-UP*0.183,light+Vector3(-0.077,0.341,-0.025),0.011,brass)
    _beam(light+UP*0.341,light+UP*0.145,0.005,iron)
    _tube(light,0.089,0.099,0.23,"ff9d44",true,8)
    _tube(light+UP*0.016,0.09,0.098,0.152,"ffcf61",true,8)
    _tube(light+UP*0.036,0.095,0.098,0.079,"ffeda2",true,8)
    for i in range(8):
        var axis = Vector3(cos(TAU*i/8.0),0,sin(TAU*i/8.0))
        _beam(light+axis*0.087-UP*0.109,light+axis*0.101+UP*0.116,0.0054,iron)
    for side in [-1,1]:
        _tube(light+UP*0.116*side,0.106,0.106,0.016,iron,false,8,0.36)
        _tube(light+UP*0.129*side,0.094,0.09,0.009,brass,false,8,0.46)
    _tube(light+UP*0.156,0.128,0.023,0.048,iron,false,8)
    _tube(light+UP*0.186,0.029,0.019,0.021,brass,false,8)
    _orb(light-UP*0.157,Vector3(0.055,0.062,0.055),brass)
    _halo(light+Vector3(0,0,0.135),0.91,"ff762bac")
    _practical(light+Vector3(0.121,0.01,0.117),"ff8749",0.24,1.45)

# Folded leaves have a raised midrib and separate warm and cool planes.
func _leaf(st: SurfaceTool, start: Vector3, end: Vector3, bend: Vector3, width: float, a: Color, b: Color) -> void:
    var along = (end-start).normalized()
    var side = Vector3(along.y,-along.x,0.22).normalized()*width
    var p = start
    var l = start
    var r = start
    for i in range(1,6):
        var t = i*0.2
        var arc = sin(PI*t)
        var span = arc*(1.14-0.46*t)
        var q = start.lerp(end,t)+bend*arc
        var mid = q + Vector3(0,0,0.49*width*span)
        var left = q-side*span
        var right = q+side*span
        _tri(st,p,l,left,a.darkened(0.036*i))
        _tri(st,p,left,mid,a)
        _tri(st,p,r,right,b)
        _tri(st,p,right,mid,b.lightened(0.023))
        p = mid
        l = left
        r = right

func _frond(st: SurfaceTool, start: Vector3, end: Vector3, bend: Vector3, length: float, n: int) -> void:
    var last = start
    for i in range(1,n+1):
        var f = float(i)/n
        var origin = start.lerp(end,f)+bend*sin(f*PI)
        _beam(last,origin,0.009*(1.2-f),"162537",true)
        last = origin
        var d = length*rng.randf_range(0.73,1.08)*sqrt(1.1-f)
        for s in [-1.0,1.0]:
            var tail = origin + Vector3(d*(0.34+f),s*d*(0.72-0.21*f)-0.24*f*d,s*d*0.39)
            var a = Color("10343d") if s<0 else Color("12273b")
            _leaf(st,origin,tail,Vector3(0.008,0.12*d,0.014),rng.randf_range(0.018,0.043)*(1.16-0.55*f),a,Color("111a32"))

func _flowers(st: SurfaceTool, base: Vector3, height: float, n: int, spread: float) -> void:
    var greens = ["184959","275662","113342","122c3b","14454a","2a6265"]
    var reds = ["f33e62","fa5a57","d62b60","f54a72","ef314b"]
    for i in range(n):
        var root = base+Vector3(rng.randf_range(-spread,spread),0,rng.randf_range(-0.064,0.064))
        var tip = root+Vector3(rng.randf_range(-0.25,0.2),height*rng.randf_range(0.28,1.09),rng.randf_range(-0.097,0.097))
        var dark = Color(greens[rng.randi_range(0,greens.size()-1)])
        _leaf(st,root,tip,Vector3(0,0.072,0),rng.randf_range(0.031,0.068),dark,dark.darkened(0.44))
    for i in range(n/4):
        var p = base+Vector3(rng.randf_range(-spread,spread),height*rng.randf_range(0.32,0.89),rng.randf_range(0.044,0.148))
        _beam(base,p,0.005,"153a3a",true)
        var axis = rng.randf_range(0.0,TAU)
        var sc = rng.randf_range(0.039,0.068)
        for j in range(5):
            var a = axis+TAU*j/5
            var dir = Vector3(cos(a),0.88*sin(a),0.2)
            var c = Color(reds[rng.randi_range(0,reds.size()-1)])
            _leaf(st,p,p+dir*sc,Vector3(0,0,-sc*0.23),sc*0.45,c,c.darkened(0.24))
        _orb(p+Vector3(0,0,sc*0.29),Vector3.ONE*sc*0.282,"ffbb4e",true,6)

func _garden() -> void:
    var st = _facets()
    _frond(st,Vector3(-1.35,1.95,-0.58),Vector3(-0.53,2.054,-0.44),Vector3(0,0.13,0.036),0.356,22)
    _frond(st,Vector3(-1.26,1.943,-0.31),Vector3(-0.742,1.908,-0.21),Vector3(0,0.079,0.03),0.268,15)
    _frond(st,Vector3(-1.29,1.901,-0.44),Vector3(-1.401,1.591,-0.49),Vector3(0,0.051,0),0.21,10)
    _flowers(st,Vector3(1.084,0.685,-0.128),0.547,27,0.13)
    _flowers(st,Vector3(0.771,0.702,-0.09),0.354,26,0.168)
    _flowers(st,Vector3(-1.399,0.711,-0.71),0.65,36,0.12)
    _flowers(st,Vector3(-1.145,0.677,-0.53),0.44,19,0.163)
    _finish(st)

func _flight() -> void:
    var st = _facets()
    var pigment = Color("473049")
    for row in [[4.64,8.98,-31,1.0,-0.17],[5.97,9.61,-31,0.67,0.08],[7.21,8.22,-31,0.82,-0.19],[5.43,8.22,-31,0.53,0.15]]:
        var origin = Vector3(row[0],row[1],row[2])
        for s in [-1.0,1.0]:
            var bend = origin+Vector3(s*0.39,0.195+s*row[4]*0.49,0.16)*row[3]
            var tip = origin+Vector3(s*0.82,0.25+s*row[4],-0.07)*row[3]
            var high = bend+Vector3(0,0.127,-0.14)*row[3]
            _tri(st,origin,bend,high,pigment)
            _tri(st,origin,origin+Vector3(0,0.119,-0.24)*row[3],high,pigment)
            _tri(st,bend,high,tip,pigment)
    _finish(st)

func mount(_spec: Dictionary) -> void:
    rng.seed = 73241
    _twilight()
    _harbour()
    _terrace()
    _lamps()
    _garden()
    _flight()

func sample(t: float) -> void:
    sky.set_shader_parameter("clock_s",t)
    sea.set_shader_parameter("clock_s",t)
