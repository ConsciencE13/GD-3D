extends RefCounted
## One instance per player. Bind the selected role only after SkinBridge.apply.
const Layer = preload("face.gdshader")
var book: Dictionary
var bound := {}

func _init() -> void:
	var path: String = get_script().resource_path.get_base_dir().path_join("performance.json")
	book = JSON.parse_string(FileAccess.get_file_as_string(path))
	var files: Dictionary = book.get("source", {}).get("files", {})
	for name in files:
		var file: String = "res://" + name
		if FileAccess.file_exists(file) and FileAccess.get_sha256(file) != files[name]:
			push_warning("Слой лица устарел: %s изменён после expression.py. Проверь validate.py и пересобери слой" % name)

func _bind(role: String, model: Node3D, skeleton: Skeleton3D) -> bool:
	var face := model.get_meta(&"psx_skin", null) as ShaderMaterial
	var head := skeleton.find_bone("Head")
	if face == null or head < 0:
		push_error("Expression requires psx_skin and Head on " + role)
		return false
	var p: Dictionary = book.roles[role].profile
	var atlas := face.get_shader_parameter("atlas") as Texture2D
	if atlas == null or atlas.get_width() != int(p.atlas[0]) or atlas.get_height() != int(p.atlas[1]):
		push_error("Check atlas calibration for " + role)
		return false
	# Never mutate a shared material or its profile. Keep all original parameters.
	var copy := ShaderMaterial.new()
	# Carry every leading define: source colors, and the style chosen by looks/look.gd.
	var head_lines := ""
	for line in face.shader.code.split("\n"):
		if not line.begins_with("#define "):
			break
		head_lines += line + "\n"
	if head_lines != "":
		var source := Shader.new()
		source.code = head_lines + Layer.code
		copy.shader = source
	else:
		copy.shader = Layer
	for param in face.shader.get_shader_uniform_list():
		var value: Variant = face.get_shader_parameter(param.name)
		if value != null:
			copy.set_shader_parameter(param.name, value)
	var instances := 0
	for mesh in model.find_children("*","MeshInstance3D",true,false):
		for i in mesh.get_surface_override_material_count():
			if mesh.get_surface_override_material(i) == face:
				mesh.set_surface_override_material(i,copy)
				instances += 1
	if instances == 0:
		push_error("Face material not attached to " + role)
		return false
	model.set_meta(&"psx_skin",copy)
	copy.set_shader_parameter("ex_eyes", Vector4(p.eyes[0],p.eyes[1],p.eyes[2],p.eyes[3]))
	copy.set_shader_parameter("ex_shape", Vector4(p.shape[0],p.shape[1],p.shape[2],p.shape[3]))
	copy.set_shader_parameter("ex_iris", Vector3(p.iris[0],p.iris[1],p.iris[2]))
	bound[role] = [model.get_instance_id(), copy, head]
	return true

func at_time(role: String, model: Node3D, skeleton: Skeleton3D, seconds: float) -> Dictionary:
	return drive(role,model,skeleton,frame_at(seconds))

func frame_at(seconds: float) -> int:
	# Floor lookup, including the first exposure after a cut.
	var i := maxi(0, book.pts.bsearch(seconds+0.00000001, false)-1)
	# A typed time such as 1.1333333 means the next exposure, unless the player is still before its cut.
	if i+1 < book.pts.size() and book.pts[i+1]-seconds < 0.0005 and not book.cuts.has(float(i+1)):
		i += 1
	return i

func drive(role: String, model: Node3D, skeleton: Skeleton3D, i: int) -> Dictionary:
	if not book.roles.has(role):
		return {}
	if i < 0 or i >= book.pts.size():
		push_error("Expression frame out of range")
		return {}
	var row: Array = book.roles[role].frames[i]
	if row.is_empty():
		return {}
	if not bound.has(role) or bound[role][0] != model.get_instance_id():
		if not _bind(role,model,skeleton):
			return {}
	var face: ShaderMaterial = bound[role][1]
	var head: int = bound[role][2]
	var basis := skeleton.get_bone_global_pose(head).basis * skeleton.get_bone_global_rest(head).basis.inverse()
	face.set_shader_parameter("ex_head", basis)
	var gaze := Vector2(row[0],row[1]).limit_length(1.)
	face.set_shader_parameter("ex_look", Vector4(gaze.x,gaze.y,row[10],row[11]))
	face.set_shader_parameter("ex_brows", Vector4(row[2],row[3],row[4],row[5]))
	face.set_shader_parameter("ex_cheeks", Vector4(row[6],row[7],row[8],row[9]))
	var controls := {"smile":row[8],"pressure":row[9],"asymmetry":row[4]}
	if row.size() >= 15 and row[12] != null:
		controls.merge({"opening":row[12],"shape":row[13],"seal":row[14]})
	return controls
