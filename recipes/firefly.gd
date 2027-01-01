extends "res://headland.gd"
## A clock-driven glass butterfly. All wings and antennae are real meshes.
var insect := Node3D.new()
var wings := []
var trail := []
var stops = [
    [0.0, Vector3(-0.079,1.817,0.33)],
    [0.45, Vector3(-0.072,1.822,0.27)],
    [0.60, Vector3(-0.043,1.80,0.25)],
    [0.76, Vector3(0.17,1.79,0.25)],
    [1.2, Vector3(0.32,1.755,0.12)],
    [1.65, Vector3(0.343,1.685,0.1)],
    [2.03, Vector3(0.343,1.685,0.1)],
    [2.34, Vector3(0.39,1.82,0.13)],
    [2.74, Vector3(0.20,1.935,0.43)],
    [3.15, Vector3(-0.093,1.85,0.38)],
    [3.55, Vector3(-0.19,1.797,0.34)],
    [4.0, Vector3(-0.079,1.817,0.33)]
]

func mount(spec: Dictionary) -> void:
    super.mount(spec)
    add_child(insect)
    var body = _orb(Vector3.ZERO,Vector3(.012,.052,.015),"3a2541",true)
    body.reparent(insect,false)
    for side in [-1.0,1.0]:
        var wing := Node3D.new()
        insect.add_child(wing)
        wings.append(wing)
        _beam(Vector3(0,.018,0),Vector3(.014*side,.042,.007),.001,"301a3c",true).reparent(insect,false)
        var rim = [Vector2(.002,.013),Vector2(.035,.047),Vector2(.076,.048),Vector2(.068,.010),Vector2(.043,-.003),Vector2(.058,-.017),Vector2(.043,-.039),Vector2(.019,-.032),Vector2(.002,-.012)]
        for i in range(rim.size()-1):
            var v0 = Vector3(0,.002,.001)
            var v1 = Vector3(rim[i].x*side,rim[i].y,0)
            var v2 = Vector3(rim[i+1].x*side,rim[i+1].y,0)
            var st := SurfaceTool.new()
            st.begin(Mesh.PRIMITIVE_TRIANGLES)
            for v in [v0,v1,v2]:
                st.add_vertex(v)
            st.generate_normals()
            var paint = ["9dfff3","46e7e3","20b3df","32e9ff","92fff1","3e9eff","4bfff7","c2fffb"][i]
            _mesh(st.commit(),_material(paint,true),Vector3.ZERO,false).reparent(wing,false)
            _beam(v1,v2,.0023,"14345f",true).reparent(wing,false)
            if i%2==0:
                _beam(v0,v1,.001,"205ba1",true).reparent(wing,false)
            _orb(v1.lerp(v2,.5)*.84+Vector3(0,0,.001),Vector3.ONE*.006,"ffffce",true).reparent(wing,false)
    _halo(Vector3.ZERO,.45,"35efff88")
    get_child(-1).reparent(insect,false)
    _practical(Vector3.ZERO,"72faff",.09,.46)
    get_child(-1).reparent(insect,false)
    for i in 14:
        trail.append(_orb(Vector3.ZERO,Vector3.ONE*.005,"bffffe",true,5))

func _route(t:float) -> Vector3:
    var phase = fposmod(t,4.0)
    var j = 0
    while j < stops.size()-2 and phase >= stops[j+1][0]:
        j+=1
    var w = (phase-stops[j][0])/(stops[j+1][0]-stops[j][0])
    var n = stops.size()-1
    return stops[j][1].cubic_interpolate(stops[j+1][1],stops[(j+n-1)%n][1],stops[(j+2)%n][1],w) + Vector3.UP*(.009*sin(t*TAU*3.0))

func sample(t:float) -> void:
    super.sample(t)
    insect.position = _route(t)
    var flap = .45 + .80*sin(t*TAU*4.5)
    insect.rotation = Vector3(.08, .28*sin(t*TAU),-.35*cos(t*PI*.5))
    wings[0].rotation.y=flap
    wings[1].rotation.y=-flap
    for i in trail.size():
        var delay = (i+1)*.018
        trail[i].position=_route(t-delay)+Vector3(sin(i*5.),-0.6,cos(i*3.))*delay*.15
        trail[i].scale=Vector3.ONE*.006*(1.-i/15.)
