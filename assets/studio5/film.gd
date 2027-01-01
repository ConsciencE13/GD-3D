extends Node

const SkinBridge = preload("res://skin.gd")
const Actor = preload("res://rig.gd")
const Contact = preload("res://contact.gdshader")
const Grade = preload("res://grade.gdshader")

@onready var frame: SubViewport = $Frame
@onready var world: Node3D = $Frame/Stage
@onready var camera: Camera3D = $Frame/Stage/Camera
var spec: Dictionary
var job: Dictionary
var actors := {}
var cast_data: Dictionary
var backdrop
var running := false
var now := 0.0
var players := []
var shot_index := 0
const GDPSX_SAVED_TAKES := ["group","portraits"]

# F5 uses the inspector. Batch jobs select the same JSON as gd.py.
@export_file("*.json") var first_take: String = "res://take.json"
@export_file("*.json") var second_take: String = "res://takes/portraits.json"

func _ready():
    var args = OS.get_cmdline_user_args()
    if "--gd-job" in args:
        job = JSON.parse_string(FileAccess.get_file_as_string(args[args.find("--gd-job")+1]))
        get_window().unfocusable = true
    var selected := "res://take.json"
    if job.is_empty():
        selected = second_take if get_tree().get_meta("portrait_view",false) else first_take
    elif job.has("take"):
        if not job.take in GDPSX_SAVED_TAKES:
            return _fail("Unknown studio5 take")
        selected = "res://takes/%s.json" % job.take
    spec = JSON.parse_string(FileAccess.get_file_as_string(selected))
    cast_data = JSON.parse_string(FileAccess.get_file_as_string("res://cast.json"))
    var look = spec.look
    var headless = job.get("mode","play") == "check"
    frame.size = Vector2i(int(job.get("width",spec.width)), int(job.get("height",spec.height)))
    frame.msaa_3d = {1:0, 2:1, 4:2, 8:3}[int(look.get("msaa",4))]
    if headless:
        frame.render_target_update_mode = SubViewport.UPDATE_DISABLED
    if not headless:
        backdrop = load("res://%s.gd" % spec.set).new()
        world.add_child(backdrop)
        backdrop.mount(spec)
        _grade(look)
    for entry in spec.actors:
        var a = Actor.new()
        a.name = entry.id
        world.add_child(a)
        var source = cast_data[entry.cast]
        var path = "res://cast/%s.glb" % entry.cast
        if FileAccess.get_sha256(path) != source.sha256:
            return _fail("Unexpected GLB digest: " + path)
        var problem = a.setup(path, entry)
        if not problem.is_empty():
            return _fail(problem)
        if not headless:
            SkinBridge.capture(a.model, a.gltf_state)
            SkinBridge.apply(a.model, entry.get("skin",look.get("skin","cinema")))
        a.gltf_state = null
        a.scale = Vector3.ONE * float(entry.get("scale",1.0))
        var speech_key = source.ref
        if source.get("mouth_mm", []).size() == 4:
            var m = source.mouth_mm
            speech_key = Vector4(m[0], m[1], m[2], m[3])
        actors[entry.id] = {"node":a, "ref":speech_key, "feet":[]}
        if not headless and look.get("contact",true):
            for side in [".R",".L"]:
                var disk = MeshInstance3D.new()
                disk.mesh = PlaneMesh.new()
                disk.mesh.size = Vector2(.35,.46) * a.scale.x
                disk.material_override = ShaderMaterial.new()
                disk.material_override.shader = Contact
                disk.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
                world.add_child(disk)
                actors[entry.id].feet.append([disk, a.skeleton.find_bone("Boot"+side)])
    if job.is_empty():
        if not get_window().is_embedded() and get_window().mode == Window.MODE_WINDOWED:
            var size_limit := DisplayServer.screen_get_usable_rect(get_window().current_screen).size
            var size_factor := minf(1.0,minf(size_limit.x*0.84/frame.size.x,size_limit.y*0.83/frame.size.y))
            get_window().size = Vector2i(Vector2(frame.size)*size_factor)
            get_window().move_to_center()
        $Screen.texture = frame.get_texture()
        for item in spec.get("audio",[]):
            var p = AudioStreamPlayer.new()
            p.stream = AudioStreamWAV.load_from_file("res://"+item.file)
            p.volume_db = linear_to_db(item.get("gain",1.0))
            add_child(p)
            players.append([p,item.get("at",0)])
        running = true
        sample(0)
        _resync()
    else:
        $Screen.visible = false
        _batch.call_deferred()

func _fail(message):
    push_error(message)
    get_tree().quit(2)

func _grade(look):
    if look.get("grade",0)==0 and look.get("dither",0)==0 and look.get("pixel",1)==1:
        return
    var layer = CanvasLayer.new()
    layer.layer = 8
    frame.add_child(layer)
    var rect = ColorRect.new()
    rect.size = frame.size
    var mat = ShaderMaterial.new()
    mat.shader = Grade
    mat.set_shader_parameter("intensity",float(look.get("grade",0)))
    mat.set_shader_parameter("dither",float(look.get("dither",0)))
    mat.set_shader_parameter("pixel",float(look.get("pixel",1)))
    rect.material = mat
    layer.add_child(rect)

func _resync():
    for item in players:
        var pos = now-item[1]
        item[0].stop()
        if running and pos>=0 and pos<item[0].stream.get_length():
            item[0].play(pos)

func _process(delta):
    if not running:
        return
    var last = now
    now = fposmod(now + delta,spec.duration)
    if now<last:
        _resync()
    for item in players:
        if last<item[1] and now>=item[1]:
            item[0].play(now-item[1])
    sample(now)

func _unhandled_key_input(e):
    if not job.is_empty() or not e.pressed or e.echo:
        return
    match e.keycode:
        KEY_TAB:
            get_tree().set_meta("portrait_view",not get_tree().get_meta("portrait_view",false))
            get_tree().reload_current_scene()
            return
        KEY_UP, KEY_DOWN:
            var jump := 1 if e.keycode == KEY_DOWN else -1
            var next_index := posmod(shot_index+jump,spec.shots.size())
            now = float(spec.shots[next_index].at)
            running = false
        KEY_SPACE: running = not running
        KEY_R:
            now = 0
            running = true
        KEY_RIGHT, KEY_LEFT:
            running = false
            var step = 1.0 if e.keycode==KEY_RIGHT else -1.0
            now = clampf((round(now*spec.fps)+step)/spec.fps,0.0,spec.duration-1.0/spec.fps)
        KEY_ESCAPE: get_tree().quit()
        _: return
    sample(now)
    _resync()

func _v(a):
    return Vector3(a[0],a[1],a[2])

func _index(list,t):
    var i = 0
    while i+1 < list.size() and float(list[i+1].at)<=t:
        i+=1
    return i

func _pair(track,t):
    var j = 0
    while j+1<track.size() and t>=track[j+1][0]:
        j += 1
    var a = track[j]
    var b = track[mini(j+1,track.size()-1)]
    return [a,b,clampf((t-a[0])/maxf(.000001,b[0]-a[0]),0,1)]

func _bone(a,id):
    return (a.skeleton.global_transform*a.skeleton.get_bone_global_pose(id)).origin

func sample(t:float):
    var old_shot := shot_index
    shot_index = _index(spec.shots,t)
    var sh = spec.shots[shot_index]
    if job.is_empty() and (t==0.0 or old_shot!=shot_index):
        get_window().title = "%s   •   %s    |    Tab • Дубль" % [spec.get("title","Студия"),sh.get("label","")]
    var end = spec.shots[shot_index+1].at if shot_index+1<spec.shots.size() else spec.duration
    var f = clampf((t-sh.at)/(end-sh.at),0,1)
    if sh.get("ease","smooth") == "smooth":
        f = smoothstep(0.0,1.0,f)
    if sh.has("ortho"):
        camera.projection=Camera3D.PROJECTION_ORTHOGONAL
        camera.size=lerpf(sh.ortho,sh.get("ortho_to",sh.ortho),f)
    else:
        camera.projection=Camera3D.PROJECTION_PERSPECTIVE
        camera.fov = lerpf(sh.fov,sh.get("fov_to",sh.fov),f)
    var eye = _v(sh.eye).lerp(_v(sh.get("to",sh.eye)),f)
    var aim = _v(sh.aim).lerp(_v(sh.get("aim_to",sh.aim)),f)
    var roll = deg_to_rad(lerpf(sh.get("roll",0),sh.get("roll_to",sh.get("roll",0)),f))
    var direction = aim - eye
    var up = Vector3.FORWARD if absf(direction.normalized().y)>.99999 else Vector3.UP
    camera.transform = Transform3D(Basis.looking_at(direction,up)*Basis(Vector3.BACK,roll),eye)
    for e in spec.actors:
        var rec = actors[e.id]
        var a = rec.node
        var key = _pair(e.path,t)
        var x = key[0]
        var y = key[1]
        var w = key[2]
        if e.get("ease","linear")=="smooth":
            w = smoothstep(0.0,1.0,w)
        a.position = Vector3(x[1],x[2],x[3]).lerp(Vector3(y[1],y[2],y[3]),w)
        a.rotation.y = lerp_angle(deg_to_rad(x[4]),deg_to_rad(y[4]),w)
        a.pose(t)
        if backdrop != null and e.has("mouth"):
            var p = _pair(e.mouth,t)
            var shape := 0.0
            if e.has("lip_shape"):
                var lip_key = _pair(e.lip_shape,t)
                shape = lerpf(lip_key[0][1],lip_key[1][1],lip_key[2])
            SkinBridge.speak(a.model, a.skeleton, lerpf(p[0][1],p[1][1],p[2]),rec.ref,shape)
        for pair in rec.feet:
            var b = _bone(a,pair[1])
            pair[0].position = Vector3(b.x,a.position.y+.003,b.z) + a.basis.z*.042
            pair[0].rotation.y = a.rotation.y
            pair[0].material_override.set_shader_parameter("strength",.68*(1.0-smoothstep(.12,.49,(b.y-a.position.y)/a.scale.x)))
    if backdrop != null:
        backdrop.sample(t)

func _report(t):
    var pose = {}
    for key in actors:
        var a = actors[key].node
        var row = {}
        for n in ["Head","Hips","Boot.R","Boot.L","Hand.L","Hand.R"]:
            var xyz = _bone(a,a.skeleton.find_bone(n))
            var q = camera.unproject_position(xyz)/Vector2(frame.size)
            row[n]=[xyz.x,xyz.y,xyz.z,q.x,q.y,camera.is_position_behind(xyz)]
        pose[key] = row
    return {"t":t,"shot":shot_index,"actors":pose}

func _batch():
    var rows = []
    var out_dir = job.dir
    var stream
    if job.mode=="render":
        stream = FileAccess.open(out_dir+"/movie.rgb",FileAccess.WRITE)
        if stream==null:
            return _fail("Cannot open output stream")
    if job.mode!="check":
        sample(job.times[0])
        await RenderingServer.frame_post_draw
    for i in range(job.times.size()):
        var t = job.times[i]
        sample(t)
        rows.append(_report(t))
        if job.mode=="check":
            continue
        # The viewport already draws this frame. A forced draw would render it twice.
        await RenderingServer.frame_post_draw
        var image = frame.get_texture().get_image()
        if image==null or image.is_empty() or image.get_size()!=frame.size:
            return _fail("No rendered image")
        image.convert(Image.FORMAT_RGB8)
        if stream:
            if not stream.store_buffer(image.get_data()):
                return _fail("Writing RGB frames failed")
        elif image.save_png(out_dir+"/%04d.png"%i)!=OK:
            return _fail("Cannot save PNG")
    if stream:
        stream.close()
    var report = FileAccess.open(out_dir+"/poses.json",FileAccess.WRITE)
    report.store_string(JSON.stringify({"frames":rows,"take":job.get("take",""),"engine":Engine.get_version_info().string,"gpu":RenderingServer.get_video_adapter_name()}))
    report.close()
    print("GD-3D_OK ", rows.size())
    get_tree().quit()
