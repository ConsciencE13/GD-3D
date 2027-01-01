extends RefCounted
## Compare a fresh load from disk with the original binary arrays, including every key.
const Profile := preload("res://native/profile.gd")

static func verify(base: String, folder: String) -> Dictionary:
	var archive := ZIPReader.new()
	if archive.open(base+"/base.gdseed") != OK:
		return {"error":"Unreadable design"}
	var packed := ResourceLoader.load(folder+"/actor.tscn","PackedScene",ResourceLoader.CACHE_MODE_IGNORE_DEEP) as PackedScene
	if packed == null:
		return {"error":"Unreadable PackedScene"}
	var actor := packed.instantiate()
	var result := compare(actor,archive)
	archive.close()
	actor.free()
	return result

static func compare(actor: Node, archive: ZIPReader) -> Dictionary:
	var info: Dictionary = JSON.parse_string(archive.read_file("info").get_string_from_utf8())
	var skel := actor.get_node("Skeleton3D") as Skeleton3D
	var body := actor.get_node("Skeleton3D/Body") as MeshInstance3D
	var player := actor.get_node("AnimationPlayer") as AnimationPlayer
	var bones: int = info.names.size()
	if bones<32 or skel.get_bone_count()!=bones or body.skin.get_bind_count()!=bones or int(skel.get_meta("rig_bones",32))!=bones or body.get_node(body.skeleton)!=skel:
		return {"error":"Skeleton or Skin"}
	var rest := archive.read_file("rest").to_vector3_array()
	var max_bind := 0.
	for i in bones:
		var name: String = info.names[i]
		if skel.get_bone_name(i)!=name or skel.get_bone_parent(i)!=int(info.parents[i]) or body.skin.get_bind_name(i)!=name:
			return {"error":"Incorrect hierarchy or bind slot: "+name}
		var difference := skel.get_bone_global_rest(i)*body.skin.get_bind_pose(i)
		max_bind = maxf(max_bind,difference.origin.length())
		if difference.basis != Basis.IDENTITY or max_bind>1e-6 or skel.get_bone_rest(i).origin.distance_to(rest[i])>1e-6:
			return {"error":"Rest or bind: "+name}
	var mesh := body.mesh as ArrayMesh
	var arrays := mesh.surface_get_arrays(0)
	var weights: PackedFloat32Array = arrays[Mesh.ARRAY_WEIGHTS]
	var ids: PackedInt32Array = arrays[Mesh.ARRAY_BONES]
	var src := archive.read_file("weights").to_float32_array()
	var count := int(info.vertices)
	var used := {}
	if ids != archive.read_file("joints").to_int32_array() or weights.size()!=4*count or src.size()!=weights.size():
		return {"error":"Vertex indices or skin slots"}
	var worst := 0.
	var norm := 0.
	for i in count:
		var total := 0.
		for j in range(4*i,4*i+4):
			if not is_finite(weights[j]) or ids[j]<0 or ids[j]>=bones:
				return {"error":"Invalid weights"}
			worst = maxf(worst,absf(weights[j]-src[j]))
			total += weights[j]
			if weights[j]>0:
				used[ids[j]]=true
		norm = maxf(norm,absf(total-1))
	if used.size()!=bones or worst>1./65535.+1e-7 or norm>4./65535.+1e-7:
		return {"error":"Lost weight or bone: "+str([worst,norm,used.size()])}
	var p := archive.read_file("p").to_vector3_array()
	var tri := archive.read_file("tri").to_int32_array()
	var uv := archive.read_file("uv").to_vector2_array()
	var col := archive.read_file("color").to_vector3_array()
	var stored: PackedColorArray = mesh.get_meta("linear_colors")
	if p!=arrays[Mesh.ARRAY_VERTEX] or uv!=arrays[Mesh.ARRAY_TEX_UV] or stored.size()!=count:
		return {"error":"Base vertices, UV or colors"}
	for i in count:
		if stored[i]!=Color(col[i].x,col[i].y,col[i].z):
			return {"error":"Linear RGB"}
	var indices: PackedInt32Array = arrays[Mesh.ARRAY_INDEX]
	for i in range(0,tri.size(),3):
		if indices[i]!=tri[i] or indices[i+1]!=tri[i+2] or indices[i+2]!=tri[i+1]:
			return {"error":"Winding"}
	var png := Image.new()
	var atlas: Image = mesh.surface_get_material(0).albedo_texture.get_image()
	if png.load_png_from_buffer(archive.read_file("atlas"))!=OK or atlas==null or png.get_data()!=atlas.get_data():
		return {"error":"Atlas pixels"}
	var shapes := mesh.surface_get_blend_shape_arrays(0)
	if shapes.size()!=Profile.KEYS.size() or actor.get("profile")==null:
		return {"error":"Shape count or profile"}
	for index in shapes.size():
		var key: String = Profile.KEYS[index]
		if mesh.get_blend_shape_name(index)!=key:
			return {"error":"Shape order"}
		var vertices: PackedVector3Array = shapes[index][Mesh.ARRAY_VERTEX]
		var changed := 0
		for i in count:
			if not vertices[i].is_finite():
				return {"error":"Invalid vertex"}
			if vertices[i]!=p[i]:
				changed+=1
				if (key in Profile.FACE)!=(i>=info.head_start):
					return {"error":"Shape crosses regions: "+key}
		if not changed:
			return {"error":"Empty shape: "+key}
	var keys := 0
	var tracks := 0
	var max_time := 0.
	var max_value := 0.
	if player.get_animation_list().size()!=5:
		return {"error":"Animation library"}
	for name in info.clips:
		if not player.has_animation(name):
			return {"error":"Missing clip: "+name}
		tracks+=player.get_animation(name).get_track_count()
	if tracks!=info.tracks.size():
		return {"error":"Track count"}
	for k in info.tracks:
		var bits: PackedStringArray = k.split(".",true,2)
		var clip := player.get_animation(bits[0])
		var rot := bits[1]=="rotation"
		var path := NodePath("Skeleton3D:"+bits[2])
		var track := clip.find_track(path,Animation.TYPE_ROTATION_3D if rot else Animation.TYPE_POSITION_3D)
		var original := archive.read_file(k).to_float32_array()
		var stride := 5 if rot else 4
		if track<0 or clip.track_get_key_count(track)*stride!=original.size() or clip.length!=original[-stride]:
			return {"error":"Track or length: "+k}
		if clip.track_get_interpolation_type(track)!=Animation.INTERPOLATION_LINEAR:
			return {"error":"Interpolation: "+k}
		for j in clip.track_get_key_count(track):
			keys+=1
			var start := stride*j
			max_time=maxf(max_time,absf(clip.track_get_key_time(track,j)-original[start]))
			var value = clip.track_get_key_value(track,j)
			for axis in range(stride-1):
				max_value=maxf(max_value,absf(value[axis]-original[start+1+axis]))
	if max_time>1e-7 or max_value>1e-6:
		return {"error":"Key precision: "+str([max_time,max_value])}
	return {"godot":Engine.get_version_info().string,"bones":bones,"weighted":used.size(),"clips":info.clips,
		"vertices":count,"triangles":info.triangles,"atlas":[png.get_width(),png.get_height()],
		"shapes":shapes.size(),"tracks":tracks,"keys":keys,"weight_error":worst,"sum_error":norm,
		"bind_error":max_bind,"key_time_error":max_time,"key_component_error":max_value}
