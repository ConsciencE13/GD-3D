extends RefCounted
## A background crowd on MultiMesh. The seed fixes places, clothes and phases; only absolute time moves it.

const PEOPLE := preload("crowd.gdshader")
const MOTIONS := {"idle": 0, "walk": 1, "cheer": 2}
const PACE := {"idle": [.18, .32], "walk": [.95, 1.45], "cheer": [.7, 1.1]}
const SHIRTS := ["#e7ded0", "#4f6d8c", "#b5473c", "#d9a441", "#5d7f5a", "#8a6f9b", "#2f3a46", "#c98b6b"]
const SKINS := ["#f0c8a4", "#e0ac83", "#c68c60", "#a06a42", "#7a4b2e", "#593520", "#eab894", "#d39b70"]
const HAIRS := ["#1d1613", "#3a2618", "#5b3a22", "#8a5d33", "#c59a5b", "#6e6a66", "#2a2220", "#7a3b20"]
const PANTS := ["#2c3340", "#46566b", "#5a4a3a", "#8b8171", "#1f2024", "#6c7480", "#3c4a3e", "#a59a86"]
var crowds := []
var _v: PackedVector3Array
var _n: PackedVector3Array
var _a: PackedVector2Array
var _b: PackedVector2Array


func mount(list: Array, spec: Dictionary, holder: Node) -> String:
	for row: Dictionary in list:
		var people := _places(row)
		if people.is_empty():
			return "crowd.%s: в зоне нет свободного места" % row.id
		var m := ShaderMaterial.new()
		m.shader = PEOPLE
		m.set_shader_parameter("motion", MOTIONS[row.get("motion", "idle")])
		m.set_shader_parameter("route", float(row.get("route", 24)))
		for pair in [["skins", SKINS], ["hairs", HAIRS], ["pants", PANTS]]:
			m.set_shader_parameter(pair[0], _palette(row.get(pair[0], pair[1])))
		var air: Dictionary = row.get("air", spec.get("air", {}))
		if not air.is_empty():
			var c := Color(air.get("color", "#b8cbe0"))
			m.set_shader_parameter("air_color", Vector3(c.r, c.g, c.b))
			m.set_shader_parameter("air_density", float(air.density))
			m.set_shader_parameter("air_from", float(air.get("from", 0)))
		for kind in 3:
			var some := people.filter(func(p): return p.kind == kind)
			if some.is_empty():
				continue
			var mm := MultiMesh.new()
			mm.transform_format = MultiMesh.TRANSFORM_3D
			mm.use_colors = true
			mm.use_custom_data = true
			mm.mesh = _person(kind)
			mm.instance_count = some.size()
			for i in some.size():
				mm.set_instance_transform(i, some[i].xf)
				mm.set_instance_color(i, some[i].shirt)
				mm.set_instance_custom_data(i, some[i].data)
			var node := MultiMeshInstance3D.new()
			node.name = "Crowd_%s_%d" % [row.id, kind]
			node.multimesh = mm
			node.material_override = m
			node.custom_aabb = AABB(Vector3.ONE * -500, Vector3.ONE * 1000)
			node.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_ON if row.get("shadow", false) else GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
			holder.add_child(node)
			crowds.append({"row": row, "node": node, "material": m, "places": some.map(func(p): return p.xf.origin)})
	return ""


func sample(t: float) -> void:
	for c in crowds:
		c.material.set_shader_parameter("now", t)
		c.node.visible = t + .00001 >= c.row.get("in", 0) and t + .00001 < c.row.get("out", INF)


static func _palette(list: Array) -> PackedVector3Array:
	var out := PackedVector3Array()
	for i in 8:
		var c := Color(list[i % list.size()])
		out.append(Vector3(c.r, c.g, c.b))
	return out


## Jittered cells in a rectangle.
func _places(row: Dictionary) -> Array:
	var rng := RandomNumberGenerator.new()
	rng.seed = int(row.get("seed", 1))
	var z: Array = row.area
	var wide: float = z[2] - z[0]
	var deep: float = z[3] - z[1]
	var count := int(row.count)
	var cells := []
	var gap := sqrt(wide * deep / count)
	var nx := maxi(1, ceili(wide / gap))
	var nz := maxi(1, ceili(float(count) / nx))
	for j in nz:
		for i in nx:
			cells.append(Vector3(z[0] + (i + .5 + rng.randf_range(-.34, .34)) * wide / nx, float(row.get("y", 0)),
				z[1] + (j + .5 + rng.randf_range(-.34, .34)) * deep / nz))
	# Shuffle with our own generator: Array.shuffle would use the global seed.
	for i in range(cells.size() - 1, 0, -1):
		var j := rng.randi_range(0, i)
		var c: Vector3 = cells[i]
		cells[i] = cells[j]
		cells[j] = c
	var shirts: Array = row.get("shirts", SHIRTS)
	var tall: Array = row.get("height", [1.58, 1.88])
	var mode: String = row.get("motion", "idle")
	var pace: Array = row.get("pace", PACE[mode])
	var out := []
	for p: Vector3 in cells:
		# Draw all random values before any skip, so a new keep_out circle does not change the others.
		var kind := rng.randi_range(0, 2)
		var size := rng.randf_range(tall[0], tall[1]) / 1.76
		var girth := rng.randf_range(.9, 1.16)
		var turn: float = row.get("face", 0) + rng.randf_range(-1, 1) * float(row.get("face_jitter", 14))
		var back := rng.randf() < float(row.get("two_way", 0))
		var shirt := Color(shirts[rng.randi_range(0, shirts.size() - 1)]) * rng.randf_range(.88, 1.08)
		var data := Color(rng.randf(), rng.randf_range(pace[0], pace[1]), float(rng.randi_range(0, 511)), 0)
		if row.get("keep_out", []).any(func(k): return Vector2(p.x - k[0], p.z - k[1]).length() < k[2]):
			continue
		if row.has("look_at"):
			turn = rad_to_deg(atan2(row.look_at[0] - p.x, row.look_at[1] - p.z)) + turn - row.get("face", 0)
		var xf := Transform3D(Basis(Vector3.UP, deg_to_rad(turn + (180 if back else 0))) * Basis.from_scale(Vector3(size * girth, size, size * girth)), p)
		out.append({"kind": kind, "xf": xf, "shirt": shirt, "data": data})
		if out.size() == count:
			break
	return out


# --- a person of about 250 triangles, 1.76 m tall, facing +Z -----------------

func _person(kind: int) -> ArrayMesh:
	_v = PackedVector3Array()
	_n = PackedVector3Array()
	_a = PackedVector2Array()
	_b = PackedVector2Array()
	var skirt := kind == 1
	_tube([[.90, .150, .100], [1.02, .135, .092], [1.28, .185, .115], [1.42, .170, .095], [1.47, .065, .060]], Vector2.ZERO, 1, 0, 0, 8)
	_tube([[.80, .155, .108], [.93, .152, .104]] if not skirt else [[.50, .235, .190], [.93, .145, .100]], Vector2.ZERO, 2, 0, 0, 8)
	_tube([[1.45, .050, .050], [1.54, .050, .052]], Vector2.ZERO, 0, 0, 0, 6)
	_tube([[1.515, .045, .060], [1.56, .078, .088], [1.66, .088, .100], [1.73, .070, .082], [1.76, .020, .030]], Vector2(0, .012), 0, 0, 0, 8)
	if kind == 0:
		_tube([[1.655, .096, .106], [1.73, .086, .096], [1.785, .030, .040]], Vector2(0, -.008), 3, 0, 0, 8)
	elif kind == 1:
		_tube([[1.34, .110, .040], [1.52, .118, .062], [1.66, .104, .090], [1.74, .090, .098], [1.79, .030, .040]], Vector2(0, -.040), 3, 0, 0, 8)
	else:
		_tube([[1.685, .100, .112], [1.75, .088, .098], [1.785, .030, .040]], Vector2(0, -.002), 1, 0, 0, 8)
		_tube([[1.678, .075, .070], [1.692, .072, .066]], Vector2(0, .125), 1, 0, 0, 6)
	for s in [-1, 1]:
		_tube([[.48, .060, .066], [.90, .088, .092]], Vector2(s * .095, 0), 0 if skirt else 2, 1, s, 6)
		_tube([[.06, .042, .046], [.34, .058, .062], [.50, .060, .066]], Vector2(s * .095, 0), 0 if skirt else 2, 2, s, 6)
		_tube([[.0, .050, .125], [.05, .048, .115], [.10, .040, .050]], Vector2(s * .095, .045), 4, 2, s, 6)
		_tube([[1.10, .044, .046], [1.38, .056, .058], [1.44, .040, .044]], Vector2(s * .215, 0), 1, 3, s, 6)
		_tube([[.78, .022, .040], [.88, .034, .040], [1.14, .042, .044]], Vector2(s * .215, 0), 0, 4, s, 6)
	var arrays := []
	arrays.resize(Mesh.ARRAY_MAX)
	arrays[Mesh.ARRAY_VERTEX] = _v
	arrays[Mesh.ARRAY_NORMAL] = _n
	arrays[Mesh.ARRAY_TEX_UV] = _a
	arrays[Mesh.ARRAY_TEX_UV2] = _b
	var mesh := ArrayMesh.new()
	mesh.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
	return mesh


## Rings [y, half width, half depth] with flat faces and closed ends.
func _tube(rings: Array, at: Vector2, part: int, joint: int, side: int, sides: int) -> void:
	var at_ring := func(r: Array, i: int) -> Vector3:
		var a := TAU * (i + .5) / sides
		return Vector3(at.x + cos(a) * r[1], r[0], at.y + sin(a) * r[2])
	for k in rings.size() - 1:
		for i in sides:
			var p: Vector3 = at_ring.call(rings[k], i)
			var q: Vector3 = at_ring.call(rings[k], i + 1)
			var r: Vector3 = at_ring.call(rings[k + 1], i + 1)
			var s: Vector3 = at_ring.call(rings[k + 1], i)
			_face([p, r, q], part, joint, side)
			_face([p, s, r], part, joint, side)
	for cap in [[rings[0], false], [rings[-1], true]]:
		for i in range(1, sides - 1):
			var p: Vector3 = at_ring.call(cap[0], 0)
			var q: Vector3 = at_ring.call(cap[0], i)
			var r: Vector3 = at_ring.call(cap[0], i + 1)
			_face([p, r, q] if cap[1] else [p, q, r], part, joint, side)


func _face(f: Array, part: int, joint: int, side: int) -> void:
	# Godot front faces are clockwise, so the outward normal is (c - a) x (b - a).
	var n: Vector3 = (f[2] - f[0]).cross(f[1] - f[0]).normalized()
	for p in f:
		_v.append(p)
		_n.append(n)
		_a.append(Vector2(part, joint))
		_b.append(Vector2(side, 0))
