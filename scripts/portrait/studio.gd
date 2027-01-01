extends Node3D

var actor: Node3D
var cam: Camera3D
var rig: Skeleton3D
var player: AnimationPlayer
var height := 1.70
var yaw := 0.0
var pitch := 0.0
var target := .85
var span := 1.92
var controls: Label

func light(source: Vector3, power: float, color: Color):
    var lamp := DirectionalLight3D.new()
    add_child(lamp)
    lamp.position = source
    lamp.look_at(Vector3.ZERO)
    lamp.light_color = color
    lamp.light_energy = power
    lamp.light_specular = 0.18

func _ready():
    var gltf := GLTFDocument.new()
    var data := GLTFState.new()
    var err := gltf.append_from_buffer(FileAccess.get_file_as_bytes("res://subject.glb"),"res://",data)
    if err != OK:
        push_error("GLB load failure %s" % err)
        get_tree().quit(2)
        return
    actor = gltf.generate_scene(data)
    add_child(actor)
    rig = actor.find_children("*","Skeleton3D",true,false)[0]
    player = actor.find_children("*","AnimationPlayer",true,false)[0]
    var skin: MeshInstance3D = actor.find_children("*","MeshInstance3D",true,false)[0]
    height = skin.mesh.get_aabb().size.y
    print("HEIGHT ",height," BONES ",rig.get_bone_count()," CLIPS ",player.get_animation_list())
    if rig.get_bone_count() != 32 or player.get_animation_list().size() < 5:
        get_tree().quit(3)
        return
    cam = Camera3D.new()
    add_child(cam)
    cam.projection = Camera3D.PROJECTION_ORTHOGONAL
    var env := Environment.new()
    cam.environment = env
    env.background_mode = Environment.BG_COLOR
    env.background_color = Color("393841")
    env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
    env.ambient_light_color = Color("fff6f0")
    env.ambient_light_energy = .57
    light(Vector3(-3,4,5),.66,Color("fff6f0"))
    light(Vector3(4,1.1,3),.35,Color("e2eeff"))
    light(Vector3(2,3,-3),.80,Color("ffead7"))
    light(Vector3(-3,1,-4),.36,Color("dfe8ff"))
    var args := OS.get_cmdline_user_args()
    if args.has("verify"):
        for title in player.get_animation_list():
            player.play(title)
            for t in [0.,.33,.5,.8,1.]:
                player.seek(t*player.current_animation_length,true)
                for i in rig.get_bone_count():
                    if not rig.get_bone_global_pose(i).is_finite():
                        get_tree().quit(5)
                        return
        print("BIND_AND_POSES_OK")
        get_tree().quit()
        return
    if args.has("render"):
        var folder := args[args.find("render")+1]
        DirAccess.make_dir_recursive_absolute(folder)
        var capture := SubViewport.new()
        add_child(capture)
        capture.size = Vector2i(2048,1820) if args.has("hd") else Vector2i(1080,960)
        capture.msaa_3d=Viewport.MSAA_4X
        capture.render_target_update_mode=SubViewport.UPDATE_ALWAYS
        cam.reparent(capture)
        cam.current=true
        var shots = [["front",0,.85,1.88],["quarter",-38,.85,1.88],["side",-90,.85,1.88],["back",180,.85,1.88],
          ["face",0,1.538,.405],["face_34",-40,1.538,.405],["profile",-90,1.538,.405],
          ["face_r",42,1.538,.405],["profile_r",90,1.538,.405],["hair",180,1.538,.405]]
        if args.has("draft"): shots=[shots[4],shots[5],shots[6],shots[0],shots[1],shots[2],shots[3]]
        if args.has("poses"):
            for pair in [["Stand",.35],["Walk_In_Place",.25],["Head_Turn",.28],["Hand_Signal",.52],["Jump_Roll",.52]]:
                var jump=pair[0]=="Jump_Roll"
                shots.append([pair[0],-21,1.17 if jump else .90,2.68 if jump else 2.14,pair[1]])
        for shot in shots:
            if shot.size()==5:
                player.play(shot[0])
                player.seek(player.current_animation_length*shot[4],true)
                player.pause()
            place(shot[1],shot[2],shot[3])
            await RenderingServer.frame_post_draw
            await RenderingServer.frame_post_draw
            var img := capture.get_texture().get_image()
            var result := img.save_png(folder.path_join(shot[0]+".png"))
            if result != OK:
                push_error("Cannot save image")
                get_tree().quit(4)
                return
        capture.render_target_update_mode=SubViewport.UPDATE_DISABLED
        if not args.has("draft"):
            var sheet := SubViewport.new()
            sheet.disable_3d=true
            sheet.render_target_update_mode=SubViewport.UPDATE_ALWAYS
            add_child(sheet)
            var board=preload("res://sheets.gd").new()
            sheet.add_child(board)
            if not await board.save_views(folder):
                get_tree().quit(6)
                return
        print("TURNAROUND_OK ",shots.size())
        get_tree().quit()
        return
    controls = Label.new()
    controls.text = "   1–4  BODY     5–8  PORTRAIT      T  RESET     SPACE  MOTION      DRAG  ORBIT     WHEEL  ZOOM"
    controls.add_theme_font_size_override("font_size",14)
    controls.modulate = Color("e8d2ba")
    controls.position = Vector2(14,15)
    add_child(controls)
    place(0,.85,1.94)

func place(deg,center,size_y):
    yaw = float(deg)
    target = center
    span = size_y
    cam.size = span*height/1.70
    actor.rotation_degrees.y = yaw
    var focus := Vector3(0,target*height/1.70,0)
    cam.position = focus+Vector3(0,sin(pitch)*4,cos(pitch)*4)
    cam.look_at(focus)

var clip_idx := 0
func _unhandled_input(event):
    if event is InputEventKey and event.pressed and not event.echo:
        var n = event.keycode-KEY_1
        if n>=0 and n<8:
            pitch=0.0
            place([0,-38,-90,180][n%4],.85 if n<4 else 1.538,1.94 if n<4 else .43)
        if event.keycode==KEY_T:
            player.stop()
            rig.reset_bone_poses()
            pitch=0.0
            place(0,.85,1.94)
        if event.keycode==KEY_SPACE:
            var clips=player.get_animation_list()
            var clip=clips[clip_idx%clips.size()]
            if clip=="Jump_Roll": place(yaw,1.17,2.68)
            elif span>2.5: place(yaw,.85,1.94)
            player.play(clip)
            clip_idx+=1
    if event is InputEventMouseMotion and event.button_mask & MOUSE_BUTTON_MASK_LEFT:
        pitch = clampf(pitch-event.relative.y*.004,-1.2,1.2)
        place(yaw+event.relative.x*.4,target,span)
    if event is InputEventMouseButton and event.pressed:
        if event.button_index in [MOUSE_BUTTON_WHEEL_DOWN,MOUSE_BUTTON_WHEEL_UP]:
            var step=1.10 if event.button_index==MOUSE_BUTTON_WHEEL_DOWN else 1./1.10
            var size_y = clampf(span*step,.12,3.0)
            place(yaw,target+(span-size_y)*(.5-event.position.y/get_viewport().get_visible_rect().size.y),size_y)
