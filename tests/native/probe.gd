extends SceneTree
## Run in a fresh Godot process for each edit, reload and rebuilt variant.
const Audit := preload("res://native/audit.gd")
const Rig := preload("res://rig.gd")

func _initialize() -> void:
	run.call_deferred()


func fail(reason: String) -> void:
	push_error(reason)
	quit(2)


func run() -> void:
	var args := OS.get_cmdline_user_args()
	var folder := "res://"+args[1]
	var audit := Audit.verify("res://source/"+args[0], folder)
	if audit.has("error"):
		return fail(audit.error)

	var take: Dictionary = JSON.parse_string(FileAccess.get_file_as_string("res://take.json"))
	var role: Dictionary = take.actors[0]
	var rig := Rig.new()
	root.add_child(rig)
	var problem := rig.setup(folder+"/actor.tscn", role)
	if not problem.is_empty():
		return fail(problem)
	var actor := rig.model
	var profile: Resource = actor.get("profile")
	var body := actor.get_node("Skeleton3D/Body") as MeshInstance3D
	var player := actor.get_node("AnimationPlayer") as AnimationPlayer
	var mesh := body.mesh as ArrayMesh
	var atlas: Texture2D = mesh.surface_get_material(0).albedo_texture
	var resources := {
		"profile.tres": profile, "mesh.res": mesh, "atlas.res": atlas,
		"skin.tres": body.skin, "motion.res": player.get_animation_library(&"")
	}
	for name in resources:
		if resources[name].resource_path != folder.path_join(name):
			return fail("Unexpected local resource path for "+name)

	var before: Dictionary = profile.call("values")
	if args[2] == "edit":
		# Exercise the real scene, both slider signals and the editor save handler.
		var main: String = ProjectSettings.get_setting("application/run/main_scene")
		var editor := (load(main) as PackedScene).instantiate()
		root.add_child(editor)
		var targets := {"chest":48 if before.chest != 48 else -48,
			"jaw":-37 if before.jaw != -37 else 37}
		for key in targets:
			editor.call("page", key == "jaw")
			var slider: HSlider = editor.get("fields")[key][0]
			slider.value = targets[key]
			if profile.get(key) != targets[key]:
				return fail("Slider did not update "+key)
		editor.call("save")
		if editor.get("saved") != profile.call("values"):
			return fail("Atelier failed to save the profile")
		editor.free()

	var applied := {}
	var profile_values: Dictionary = profile.call("values")
	var shapes := mesh.surface_get_blend_shape_arrays(0)
	var digest := HashingContext.new()
	digest.start(HashingContext.HASH_SHA256)
	for i in body.get_blend_shape_count():
		var key := String(mesh.get_blend_shape_name(i))
		var weight := body.get_blend_shape_value(i)
		if not is_equal_approx(weight, float(profile_values[key]) * 0.01):
			return fail("Profile was not applied to "+key)
		applied[key] = roundi(weight * 100.0)
		for field in [Mesh.ARRAY_VERTEX, Mesh.ARRAY_NORMAL]:
			digest.update(shapes[i][field].to_byte_array())
	var result := {"audit":audit, "before":before, "applied":applied,
		"shapes_sha256":digest.finish().hex_encode()}
	digest.start(HashingContext.HASH_SHA256)
	var arrays := mesh.surface_get_arrays(0)
	for field in [Mesh.ARRAY_BONES, Mesh.ARRAY_WEIGHTS]:
		digest.update(arrays[field].to_byte_array())
	result.weights_sha256 = digest.finish().hex_encode()

	# The stage report covers six landmarks. Compare all 32 local poses on every frame too.
	digest.start(HashingContext.HASH_SHA256)
	var slot := 0
	var previous := PackedByteArray()
	var moving := {}
	for i in int(take.fps * take.duration):
		var t := i / float(take.fps)
		if slot+1 < role.clips.size() and t >= role.clips[slot+1].at:
			slot += 1
		var event: Dictionary = role.clips[slot]
		rig.pose(t)
		var joints: Array[Transform3D] = []
		for j in rig.skeleton.get_bone_count():
			joints.append(rig.skeleton.get_bone_pose(j))
		var pose := var_to_bytes(joints)
		digest.update(pose)
		if t-1.0/take.fps >= event.at + event.get("fade", 0.0) and pose != previous:
			moving[event.clip] = true
		previous = pose
	for clip in audit.clips:
		if clip != "Stand" and not moving.has(clip):
			return fail("No motion after fade in "+clip)
	result.poses_sha256 = digest.finish().hex_encode()
	rig.free()
	print("PROBE_OK ", JSON.stringify(result))
	quit(0)
