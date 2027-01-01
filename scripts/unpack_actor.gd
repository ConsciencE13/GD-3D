extends SceneTree
# Keep the generated asset free of importer scripts and external GLB dependencies.
const Keys = preload("res://keys.gd")
const CLIPS = ["Stand","Walk_In_Place","Head_Turn","Hand_Signal","Jump_Roll"]
var actor: Node3D
var rig: Skeleton3D
var player: AnimationPlayer
var body: MeshInstance3D
var prefix := "res://" + OS.get_environment("GD_ACTOR_FOLDER")

func _initialize() -> void:
	call_deferred("_run")

func _fail(reason: String) -> void:
	printerr(reason)
	quit(1)

func _own(item: Node) -> void:
	for child in item.get_children():
		child.owner = actor
		_own(child)

func _store(resource: Resource, path: String) -> bool:
	var flags := ResourceSaver.FLAG_CHANGE_PATH
	if path.ends_with(".res"):
		flags |= ResourceSaver.FLAG_COMPRESS
	var target := prefix + path
	if ResourceSaver.save(resource, target, flags) != OK:
		return false
	resource.take_over_path(target)
	return true

func _save() -> bool:
	var mesh := body.mesh
	for i in mesh.get_surface_count():
		var mat := mesh.surface_get_material(i) as StandardMaterial3D
		if mat == null or mat.albedo_texture == null or not _store(mat.albedo_texture, "atlas_%d.res" % i):
			return false
		if not _store(mat, "material_%d.tres" % i):
			return false
	if not _store(mesh, "mesh.res") or not _store(body.skin, "skin.res"):
		return false
	if not _store(player.get_animation_library(&""), "clips.res"):
		return false
	_own(actor)
	var scene := PackedScene.new()
	return scene.pack(actor) == OK and _store(scene, "Actor.tscn")

func _digest(data: Variant) -> String:
	var digest := HashingContext.new()
	digest.start(HashingContext.HASH_SHA256)
	digest.update(var_to_bytes(data))
	return digest.finish().hex_encode()

func _measure() -> Dictionary:
	var parts := []
	var binds := []
	var bones := []
	for i in rig.get_bone_count():
		bones.append([rig.get_bone_name(i),rig.get_bone_parent(i)])
	for i in body.skin.get_bind_count():
		var bind := body.skin.get_bind_pose(i)
		var values := []
		for v in [bind.origin,bind.basis.x,bind.basis.y,bind.basis.z]:
			values.append_array([v.x,v.y,v.z])
		binds.append([body.skin.get_bind_bone(i),body.skin.get_bind_name(i),values])
	for i in body.mesh.get_surface_count():
		var a := body.mesh.surface_get_arrays(i)
		var mat := body.mesh.surface_get_material(i) as StandardMaterial3D
		var tex := mat.albedo_texture
		if tex == null or tex.get_width() < 1 or tex.get_height() < 1:
			return {}
		parts.append({"vertices":a[Mesh.ARRAY_VERTEX].size(),"mesh":_digest(a),
			"weights":_digest([a[Mesh.ARRAY_BONES],a[Mesh.ARRAY_WEIGHTS]]),
			"texture":[tex.get_width(),tex.get_height(),_digest(tex.get_image().get_data())]})
	var clips := {}
	var poses := []
	player.callback_mode_process = AnimationMixer.ANIMATION_CALLBACK_MODE_PROCESS_MANUAL
	for clip in CLIPS:
		var anim := player.get_animation(clip)
		var tracks := []
		for i in anim.get_track_count():
			tracks.append([str(anim.track_get_path(i)),anim.track_get_key_count(i)])
		clips[clip] = [anim.length,_digest(tracks)]
		player.play(clip)
		for phase in [0.0,0.23,0.51,0.78,0.999]:
			player.seek(phase*anim.length,true)
			var frame := []
			for i in rig.get_bone_count():
				var pose := rig.get_bone_global_pose(i)
				for p in [pose.origin,pose.basis.x,pose.basis.y,pose.basis.z]:
					frame.append_array([p.x,p.y,p.z])
			poses.append(frame)
	return {"skeleton":bones, "bind_count":binds.size(), "binds":binds,
		"surfaces":parts, "clips":clips, "poses":poses}

func _run() -> void:
	var args := OS.get_cmdline_user_args()
	var state := GLTFState.new()
	if args.is_empty():
		var scene := load(prefix + "Actor.tscn") as PackedScene
		if scene != null:
			actor = scene.instantiate() as Node3D
	else:
		var doc := GLTFDocument.new()
		if doc.append_from_file(args[0], state) != OK:
			return _fail("Failed to import model")
		actor = doc.generate_scene(state,120.0,false,false) as Node3D
	if actor == null:
		return _fail("No actor")
	root.add_child(actor)
	var rigs := actor.find_children("*","Skeleton3D",true,false)
	var mesh := actor.find_children("*","MeshInstance3D",true,false)
	var players := actor.find_children("*","AnimationPlayer",true,false)
	if rigs.size()!=1 or players.size()!=1 or mesh.size()!=1:
		return _fail("Expected one rig, player and mesh")
	rig = rigs[0]
	player = players[0]
	body = mesh[0]
	if rig.get_bone_count()!=32 or player.get_animation_list().size()!=5 or body.skin==null:
		return _fail("Incomplete RIG-32")
	if not args.is_empty():
		var problem := Keys.restore_walk(state, player, rig)
		if not problem.is_empty():
			return _fail(problem)
		if not _save():
			return _fail("Saving the editable actor failed")
	var report := _measure()
	if report.is_empty():
		return _fail("Missing texture")
	var file := FileAccess.open("res://result.json",FileAccess.WRITE)
	file.store_string(JSON.stringify(report,"",true,true))
	file.close()
	print("GD-3D_ACTOR_OK")
	quit()
