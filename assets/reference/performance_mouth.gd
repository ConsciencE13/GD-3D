extends Node3D
## Place on a neutral muzzle. All measurements are in the local Head rest frame.
const SURFACE = preload("performance_mouth.gdshader")
const PARTS = ["Cavity", "UpperTeeth", "Tongue", "UpperLip", "LowerLip"]
const COLS = 84
const ROWS = 14
var _rig: Skeleton3D
var _head: int
var _anchor: Vector3
var _materials: Array[ShaderMaterial] = []

func mount(skeleton: Skeleton3D, seam: Vector3, width_mm: float, curve: float,
		upper_srgb: Color, lower_srgb: Color, fullness := 1.0) -> void:
	assert(_materials.is_empty() and skeleton.find_bone("Head") >= 0)
	_rig = skeleton
	_head = _rig.find_bone("Head")
	_anchor = seam
	var grid := SurfaceTool.new()
	grid.begin(Mesh.PRIMITIVE_TRIANGLES)
	for j in ROWS + 1:
		for i in COLS + 1:
			var uv := Vector2(float(i) / COLS, float(j) / ROWS)
			grid.set_uv(uv)
			grid.set_normal(Vector3.BACK)
			grid.add_vertex(Vector3((uv.x - .5) * .07, (uv.y - .5) * .048, .0))
			if i == 0 or j == 0:
				continue
			var k := j * (COLS + 1) + i
			for n in [k-COLS-2, k-1, k, k-COLS-2, k, k-COLS-1]:
				grid.add_index(n)
	var mesh := grid.commit()
	var rim := Shader.new()
	rim.code = "#define LIP_EDGE\n" + SURFACE.code
	for layer in PARTS.size():
		var piece := MeshInstance3D.new()
		piece.name = PARTS[layer]
		piece.mesh = mesh
		piece.custom_aabb = AABB(Vector3(-.055,-.048,-.04), Vector3(.11,.085,.082))
		piece.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
		var mat := ShaderMaterial.new()
		mat.shader = rim if layer >= 3 else SURFACE
		mat.render_priority = 1 if layer >= 3 else 0
		mat.set_shader_parameter("profile", Vector3(width_mm * .5, curve, fullness))
		mat.set_shader_parameter("top_color", Vector3(upper_srgb.r, upper_srgb.g, upper_srgb.b))
		mat.set_shader_parameter("bottom_color", Vector3(lower_srgb.r, lower_srgb.g, lower_srgb.b))
		mat.set_shader_parameter("part", layer)
		_materials.append(mat)
		piece.material_override = mat
		add_child(piece)
	pose(0., 0., 0.)

func pose(opening: float, shape: float, smile: float, pressure := 0., asymmetry := 0., bite := false) -> void:
	global_transform = _rig.global_transform * _rig.get_bone_global_pose(_head) * Transform3D(Basis.IDENTITY, _anchor)
	var a := clampf(opening, 0., 1.)
	var expression := Vector4(a, clampf(shape, -1., 1.), clampf(pressure, 0., 1.), clampf(asymmetry,-1.,1.))
	for m in _materials:
		m.set_shader_parameter("expression", expression)
		m.set_shader_parameter("corners", clampf(smile,-1.,1.))
	get_child(1).visible = a > .055 and not bite
	get_child(2).visible = a > .11 and not bite
