extends SceneTree
## Build directly from the supplied numeric design, without GLTFDocument or an editor import.
const Sculpt := preload("res://native/sculpt.gd")
const Actor := preload("res://native/actor.gd")
const Profile := preload("res://native/profile.gd")
const Audit := preload("res://native/audit.gd")
var source := ZIPReader.new()
var info: Dictionary
var destination: String

func _initialize() -> void:
	start.call_deferred()

func fail(message: String) -> void:
	push_error(message)
	quit(2)

func store(resource: Resource, name: String) -> bool:
	var path := destination.path_join(name)
	var flags := 0
	if path.ends_with(".res"):
		flags |= ResourceSaver.FLAG_COMPRESS
	var err := ResourceSaver.save(resource,path,flags)
	if err != OK:
		fail("Cannot write %s: %s" % [path, error_string(err)])
	else:
		resource.take_over_path(path)
	return err == OK

func start() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() not in [1,2]:
		return fail("Expected SOURCE_ID [NEW_VARIANT]")
	var valid := RegEx.create_from_string("^[a-z][a-z0-9_-]{0,55}$")
	for item in args:
		if valid.search(item) == null:
			return fail("Invalid ID")
	var base := "res://source/"+args[0]
	if source.open(base+"/base.gdseed") != OK:
		return fail("Cannot read "+base)
	info = JSON.parse_string(source.read_file("info").get_string_from_utf8())
	if info.version != 1 or info.names.size() < 32 or info.names.size() != info.parents.size() or info.clips.size() != 5:
		return fail("Expected a native RIG-32 design")
	destination = ("res://variants/"+args[1]) if args.size()==2 else ("res://cast/"+args[0])
	var absolute := ProjectSettings.globalize_path(destination)
	if DirAccess.dir_exists_absolute(absolute) or DirAccess.make_dir_recursive_absolute(absolute) != OK:
		return fail("Use a new directory: "+destination)
	var actor := Actor.new()
	actor.name = "Character"
	var skel := Skeleton3D.new()
	skel.name = "Skeleton3D"
	actor.add_child(skel)
	skel.owner = actor
	var rest := source.read_file("rest").to_vector3_array()
	var skin := Skin.new()
	for i in info.names.size():
		skel.add_bone(info.names[i])
		skel.set_bone_parent(i,int(info.parents[i]))
		skel.set_bone_rest(i,Transform3D(Basis.IDENTITY,rest[i]))
	if info.names.size() > 32:
		skel.set_meta("rig_bones",info.names.size())
		skel.set_meta("rig_level",info.rig_level)
		skel.set_meta("rig_groups",info.rig_groups)
		skel.set_meta("rig_drive",info.rig_drive)
	skel.reset_bone_poses()
	for i in info.names.size():
		skin.add_named_bind(info.names[i],skel.get_bone_global_rest(i).affine_inverse())
	if not store(skin,"skin.tres"):
		return
	var png := Image.new()
	if png.load_png_from_buffer(source.read_file("atlas")) != OK:
		return fail("Broken atlas")
	var atlas := ImageTexture.create_from_image(png)
	if not store(atlas,"atlas.res"):
		return
	var arrays := []
	arrays.resize(Mesh.ARRAY_MAX)
	arrays[Mesh.ARRAY_VERTEX] = source.read_file("p").to_vector3_array()
	arrays[Mesh.ARRAY_NORMAL] = source.read_file("n").to_vector3_array()
	arrays[Mesh.ARRAY_TEX_UV] = source.read_file("uv").to_vector2_array()
	arrays[Mesh.ARRAY_BONES] = source.read_file("joints").to_int32_array()
	arrays[Mesh.ARRAY_WEIGHTS] = source.read_file("weights").to_float32_array()
	var color := PackedColorArray()
	for c in source.read_file("color").to_vector3_array():
		color.append(Color(c.x,c.y,c.z,1.0))
	arrays[Mesh.ARRAY_COLOR] = color
	var indices := source.read_file("tri").to_int32_array()
	for i in range(0,indices.size(),3):
		var swap := indices[i+1]
		indices[i+1] = indices[i+2]
		indices[i+2] = swap
	arrays[Mesh.ARRAY_INDEX] = indices
	var mesh := Sculpt.build(arrays,info)
	if info.has("parts"):
		mesh.set_meta("parts",info.parts)
	if not info.get("hair_ranges",[]).is_empty():
		mesh.set_meta("hair_ranges",info.hair_ranges)
		mesh.set_meta("pendant",bool(info.get("pendant",false)))
		if info.has("hair_style"):
			mesh.set_meta("hair_style",info.hair_style)
		mesh.set_meta("chin",float(info.mouth_mm[0])/(1000.*float(info.scale))-.051)
	var material := StandardMaterial3D.new()
	material.albedo_texture = atlas
	material.cull_mode = BaseMaterial3D.CULL_DISABLED
	material.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	material.vertex_color_use_as_albedo = true
	material.texture_filter = BaseMaterial3D.TEXTURE_FILTER_LINEAR
	mesh.surface_set_material(0,material)
	if not store(mesh,"mesh.res"):
		return
	var body := MeshInstance3D.new()
	body.name = "Body"
	body.mesh = mesh
	body.skin = skin
	skel.add_child(body)
	body.owner = actor
	body.skeleton = NodePath("..")
	var anim := AnimationPlayer.new()
	anim.name = "AnimationPlayer"
	var library := motion()
	if not store(library,"motion.res"):
		return
	anim.add_animation_library(&"", library)
	actor.add_child(anim)
	anim.owner = actor
	var profile := Profile.new()
	if args.size()==2:
		var saved := load("res://cast/"+args[0]+"/profile.tres") as Resource
		if saved == null:
			return fail("Missing base profile")
		for key in Profile.KEYS:
			profile.set(key,saved.get(key))
	if not store(profile,"profile.tres"):
		return
	actor.profile = profile
	var scene := PackedScene.new()
	if scene.pack(actor) != OK or not store(scene,"actor.tscn"):
		return fail("Cannot pack actor")
	actor.free()
	source.close()
	var report := Audit.verify(base,destination)
	if report.has("error"):
		return fail(report.error)
	print("NATIVE_OK ",JSON.stringify(report))
	quit(0)

func motion() -> AnimationLibrary:
	var library := AnimationLibrary.new()
	for name in info.clips:
		var clip := Animation.new()
		clip.resource_name = name
		for key in info.tracks:
			if not key.begins_with(name+"."):
				continue
			var bits: PackedStringArray = key.split(".",true,2)
			var q := bits[1]=="rotation"
			var track := clip.add_track(Animation.TYPE_ROTATION_3D if q else Animation.TYPE_POSITION_3D)
			clip.track_set_path(track,NodePath("Skeleton3D:"+bits[2]))
			clip.track_set_interpolation_type(track,Animation.INTERPOLATION_LINEAR)
			var values := source.read_file(key).to_float32_array()
			var stride := 5 if q else 4
			clip.length = values[values.size()-stride]
			for i in range(0,values.size(),stride):
				if q:
					clip.rotation_track_insert_key(track,values[i],Quaternion(values[i+1],values[i+2],values[i+3],values[i+4]))
				else:
					clip.position_track_insert_key(track,values[i],Vector3(values[i+1],values[i+2],values[i+3]))
		library.add_animation(name,clip)
	return library
