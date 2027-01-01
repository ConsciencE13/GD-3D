extends SceneTree
## Extract indexed triangle ranges as compact meshes. All share the same Skin.
const Outfit := preload("res://native/wardrobe.gd")

func _initialize() -> void:
	build.call_deferred()

func fail(why: String) -> void:
	push_error(why)
	quit(2)

func subset(data: Array, keep: PackedInt32Array, morph: bool=false) -> Array:
	var out := []
	out.resize(Mesh.ARRAY_MAX)
	for channel in [Mesh.ARRAY_VERTEX,Mesh.ARRAY_NORMAL,Mesh.ARRAY_COLOR,Mesh.ARRAY_TEX_UV,Mesh.ARRAY_BONES,Mesh.ARRAY_WEIGHTS]:
		if data[channel]==null or (morph and channel>Mesh.ARRAY_NORMAL):
			continue
		var stride := 4 if channel in [Mesh.ARRAY_BONES,Mesh.ARRAY_WEIGHTS] else 1
		var values: Variant = data[channel].slice(0,0)
		values.resize(keep.size()*stride)
		for i in keep.size():
			for j in stride:
				values[i*stride+j]=data[channel][keep[i]*stride+j]
		out[channel]=values
	return out

func build() -> void:
	var id := OS.get_cmdline_user_args()[0]
	var folder := "res://cast/"+id+"/"
	var path := folder+"parts/"
	if DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(path))!=OK:
		return fail("Cannot create parts")
	var actor := (load(folder+"actor.tscn") as PackedScene).instantiate()
	var skel := actor.get_node("Skeleton3D") as Skeleton3D
	var body := skel.get_node("Body") as MeshInstance3D
	var src := body.mesh as ArrayMesh
	var arrays := src.surface_get_arrays(0)
	var tri: PackedInt32Array = arrays[Mesh.ARRAY_INDEX]
	arrays[Mesh.ARRAY_COLOR] = src.get_meta("linear_colors")
	var shapes := src.surface_get_blend_shape_arrays(0)
	var parts: Array = src.get_meta("parts")
	var seen := 0
	var fitted: Resource = actor.get("profile")
	actor.set_script(Outfit)
	actor.set("profile",fitted)
	actor.set_meta("wardrobe",true)
	for entry in parts:
		var first := int(entry.start)
		var count := int(entry.count)
		if first!=seen or count%3!=0 or count<=0:
			return fail("Invalid part offsets")
		var inverse := {}
		var keep := PackedInt32Array()
		var indices := tri.slice(first,first+count)
		for i in indices.size():
			var old := indices[i]
			if not inverse.has(old):
				inverse[old]=keep.size()
				keep.append(old)
			indices[i]=inverse[old]
		var data := subset(arrays,keep)
		data[Mesh.ARRAY_INDEX]=indices
		var piece := ArrayMesh.new()
		piece.blend_shape_mode=src.blend_shape_mode
		var local: Array[Array]=[]
		for k in shapes.size():
			piece.add_blend_shape(src.get_blend_shape_name(k))
			local.append(subset(shapes[k],keep,true))
		piece.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES,data,local)
		piece.surface_set_material(0,src.surface_get_material(0))
		piece.set_meta("linear_colors",data[Mesh.ARRAY_COLOR])
		piece.set_meta("source_ids",keep)
		var file: String=path+entry.key+".res"
		if ResourceSaver.save(piece,file,ResourceSaver.FLAG_COMPRESS)!=OK:
			return fail("Cannot save "+file)
		var node := MeshInstance3D.new()
		node.name=entry.key
		node.mesh=load(file)
		node.set_meta("section",entry.section)
		node.set_meta("label_ru",entry.title)
		node.skin=body.skin
		skel.add_child(node)
		node.owner=actor
		node.skeleton=NodePath("..")
		seen+=count
	skel.remove_child(body)
	body.free()
	var scene:=PackedScene.new()
	if seen!=tri.size() or scene.pack(actor)!=OK or ResourceSaver.save(scene,folder+"wardrobe.tscn")!=OK:
		return fail("Cannot save complete wardrobe")
	actor.free()
	var copy := (ResourceLoader.load(folder+"wardrobe.tscn","PackedScene",ResourceLoader.CACHE_MODE_IGNORE_DEEP) as PackedScene).instantiate()
	var bones := copy.get_node("Skeleton3D") as Skeleton3D
	if bones.get_child_count()!=parts.size() or bones.get_bone_count()!=int(bones.get_meta("rig_bones",32)):
		return fail("Bad wardrobe or skeleton size")
	var cursor:=0
	var error:=0.
	for node in bones.get_children():
		var ids: PackedInt32Array=node.mesh.get_meta("source_ids")
		var local: Array=node.mesh.surface_get_arrays(0)
		if node.get_node(node.skeleton)!=bones or node.skin.get_bind_count()!=bones.get_bone_count() or node.get_blend_shape_count()!=12:
			return fail("Missing morph or skin")
		for i in local[Mesh.ARRAY_INDEX]:
			if ids[i]!=tri[cursor]:
				return fail("Reordered triangle on disk")
			cursor+=1
		for i in ids.size():
			if local[Mesh.ARRAY_VERTEX][i]!=arrays[Mesh.ARRAY_VERTEX][ids[i]] or local[Mesh.ARRAY_TEX_UV][i]!=arrays[Mesh.ARRAY_TEX_UV][ids[i]]:
				return fail("Position or UV changed")
			for j in 4:
				if local[Mesh.ARRAY_BONES][i*4+j]!=arrays[Mesh.ARRAY_BONES][ids[i]*4+j]:
					return fail("Weight target changed")
				error=maxf(error,absf(local[Mesh.ARRAY_WEIGHTS][i*4+j]-arrays[Mesh.ARRAY_WEIGHTS][ids[i]*4+j]))
	if cursor!=seen or error>.00002:
		return fail("Coverage or weight error")
	copy.free()
	print("NATIVE_OK ", JSON.stringify({"pieces":parts.size(),"triangles":cursor/3,"weight_error":error}))
	quit(0)
