extends SceneTree
## Кадры проверочных поз рига. Аргументы: ACTOR POSES.json OUT_DIR WIDTH HEIGHT
## Поза: {name, bones:{кость:[x,y,z] градусы}, at:кость, eye:[мм], aim:[мм], size:мм, grip:мм, mouth:0..1}
const Drive := preload("res://drive.gd")
const ActorSkin := preload("res://skin.gd")

func _initialize() -> void:
	run.call_deferred()

func run() -> void:
	var args := OS.get_cmdline_user_args()
	var poses: Array = JSON.parse_string(FileAccess.get_file_as_string(args[1]))
	root.size = Vector2i(int(args[3]), int(args[4]))
	root.content_scale_mode = Window.CONTENT_SCALE_MODE_DISABLED
	root.msaa_3d = Viewport.MSAA_4X
	var model: Node3D = load("res://cast/%s/actor.tscn" % args[0]).instantiate()
	root.add_child(model)
	ActorSkin.capture(model, null)
	ActorSkin.apply(model, "cinema")
	var sk := model.get_node("Skeleton3D") as Skeleton3D
	model.get_node("AnimationPlayer").active = false
	var rules := Drive.rules(sk)
	var world := WorldEnvironment.new()
	world.environment = Environment.new()
	world.environment.background_mode = Environment.BG_COLOR
	world.environment.background_color = Color(.23, .25, .28)
	world.environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	world.environment.ambient_light_color = Color(.72, .78, .9)
	world.environment.ambient_light_energy = .55
	root.add_child(world)
	var key := DirectionalLight3D.new()
	key.shadow_enabled = true
	key.directional_shadow_max_distance = 4.
	key.shadow_bias = .02
	root.add_child(key)
	var cam := Camera3D.new()
	cam.projection = Camera3D.PROJECTION_ORTHOGONAL
	cam.near = .01
	root.add_child(cam)
	cam.current = true
	var rod := MeshInstance3D.new()
	var tube := CylinderMesh.new()
	tube.height = .16
	rod.mesh = tube
	var paint := StandardMaterial3D.new()
	paint.albedo_color = Color(.30, .52, .72)
	rod.material_override = paint
	root.add_child(rod)
	var s: float = model.get_node("Skeleton3D/Body").mesh.get_meta("scale_factor")
	for pose in poses:
		sk.reset_bone_poses()
		var extra := {}
		for name in pose.get("bones", {}):
			var i := sk.find_bone(name)
			if i < 0:
				continue
			var e: Array = pose.bones[name]
			var q := Quaternion.from_euler(Vector3(e[0], e[1], e[2])*(PI/180.))
			sk.set_bone_pose_rotation(i, q)
			extra[i] = q
		Drive.apply(sk, rules, extra, float(pose.get("follow", 1.)))
		var m: Array = [1492., 120., 28., -1.]
		ActorSkin.frame_hair(model, sk)
		if pose.has("mouth") and FileAccess.file_exists("res://cast.json"):
			m = JSON.parse_string(FileAccess.get_file_as_string("res://cast.json"))[args[0]].mouth_mm
			ActorSkin.speak(model, sk, pose.mouth, Vector4(m[0], m[1], m[2], m[3]))
		else:
			ActorSkin.speak(model, sk, 0., Vector4(m[0], m[1], m[2], m[3]))
		var at := sk.get_bone_global_pose(sk.find_bone(pose.get("at", "Hand.R")))
		var v := func(a): return Vector3(a[0], a[1], a[2])*.001*s
		var aim: Vector3 = at.origin+v.call(pose.get("aim", [-90, 0, 0]))
		var eye: Vector3 = at.origin+v.call(pose.eye)
		cam.size = float(pose.get("size", 260))*.001*s
		cam.look_at_from_position(eye, aim, Vector3.UP if absf((eye-aim).normalized().y) < .97 else Vector3(0, 0, -1))
		key.transform = cam.transform
		key.rotate_object_local(Vector3.UP, -.75)
		key.rotate_object_local(Vector3.RIGHT, -.6)
		key.light_energy = 1.1
		rod.visible = pose.has("grip")
		if rod.visible:
			tube.top_radius = float(pose.grip[0])*.001*s
			tube.bottom_radius = tube.top_radius
			rod.transform = Transform3D(Basis(Vector3.RIGHT, PI/2.), at.origin+v.call(pose.grip.slice(1)))
		await process_frame
		await process_frame
		await process_frame
		var image := root.get_texture().get_image()
		image.save_png(args[2].path_join(pose.name+".png"))
	print("POSES_OK ", poses.size())
	quit(0)
