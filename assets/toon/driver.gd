extends RefCounted
## Слой toon: живая голова, мимика и манера "рывок и удержание" поверх клипов RIG-32.
## Состояние считается только из абсолютного времени, поэтому любой кадр можно взять отдельно.
## at_time(запись роли, актёр, t) зовёт film.gd. pose_face(роль, {...}) ставит мимику одним вызовом.

const DIR := "res://toon/"
const LAG := [2.0/30.0, 4.0/30.0]
const SHAPES := ["closed", "open", "wide", "round", "teeth", "smile"]
var roles := {}
var play := {}
var _loaded := false


func at_time(entry: Dictionary, actor: Node3D, t: float) -> void:
	if not _loaded:
		_loaded = true
		if FileAccess.file_exists(DIR+"play.json"):
			play = JSON.parse_string(FileAccess.get_file_as_string(DIR+"play.json")).roles
	if not roles.has(entry.id):
		roles[entry.id] = _mount(entry, actor)
	var r: Dictionary = roles[entry.id]
	if r.is_empty():
		return
	# Волосы помнят две прошлые позы головы. Они вычисляются заново, ничего не накапливается.
	var past := []
	for back in LAG:
		past.append(_stage(entry, actor, r, maxf(t-back, 0.0)))
	var now := _stage(entry, actor, r, t)
	r.root.global_transform = now
	var inverse := now.affine_inverse()
	r.hair.set_shader_parameter("lag_near", Projection(inverse*past[0]))
	r.hair.set_shader_parameter("lag_far", Projection(inverse*past[1]))
	pose_face(entry.id, face_at(entry.id, t))


## Мимика роли в момент t: gaze (градусы), blink 0..1, lids, brow, mouth {форма: вес}, squash.
func face_at(id: String, t: float) -> Dictionary:
	var p: Dictionary = play.get(id, {})
	var g := _track(p.get("gaze", []), t, 2)
	var l := _track(p.get("lids", []), t, 3)
	var b := _track(p.get("brow", []), t, 3)
	var m := _track(p.get("mouth", []), t, 6)
	var s := _track(p.get("squash", []), t, 1)
	var shut := 0.0
	for at in p.get("blink", []):
		var u: float = (t-at)*1000.0
		shut = maxf(shut, minf(smoothstep(-1.0, 34.0, u), 1.0-smoothstep(50.0, 117.0, u)))
	var mouth := {}
	for i in 6:
		mouth[SHAPES[i]] = m[i]
	if p.get("mouth", []).is_empty():
		mouth.closed = 1.0
	return {"gaze": Vector2(g[0], g[1]), "blink": shut, "lids": Vector3(l[0], l[1], l[2]),
			"brow": Vector3(b[0], b[1], b[2]), "mouth": mouth, "squash": s[0] if s[0] > 0.0 else 1.0}


func pose_face(id: String, f: Dictionary) -> void:
	var r: Dictionary = roles[id]
	var d: Dictionary = r.data
	var gaze: Vector2 = f.get("gaze", Vector2.ZERO)*PI/180.0
	var lids: Vector3 = f.get("lids", Vector3.ZERO)
	var brow: Vector3 = f.get("brow", Vector3.ZERO)
	var shut: float = f.get("blink", 0.0)
	# Веко идёт за взглядом вниз и вверх.
	var top: float = lerpf(clampf(d.upper*(1.0+lids.x)+gaze.y*0.55, -0.1, 1.45), -0.20, shut)
	var low: float = lerpf(clampf(-d.lower*(1.0-lids.y)+gaze.y*0.25, -1.4, -0.05), -0.22, shut)
	top = maxf(top, low+0.02)
	for i in 2:
		var side := -1.0 if i == 0 else 1.0
		var tilt: float = lids.z*side*(1.0-shut)*0.45
		r.uppers[i].basis = Basis(Vector3.BACK, tilt)*Basis(Vector3.RIGHT, -top)
		r.lowers[i].basis = Basis(Vector3.BACK, -tilt*0.3)*Basis(Vector3.RIGHT, -low)
		r.eyes[i].set_shader_parameter("gaze", gaze)
		r.eyes[i].set_shader_parameter("lids", Vector4(top, tilt, low, -tilt*0.3))
		var raise: float = brow.x if i == 1 else brow.y
		var pivot: Vector3 = r.brow_at[i]
		var centre := Vector3(0, d.centre[1], d.centre[2])
		var roll := Transform3D(Basis(Vector3.BACK, brow.z*side*0.42), pivot)*Transform3D(Basis(), -pivot)
		var lift := Transform3D(Basis(Vector3.RIGHT, -(raise-0.25*shut)*0.16), centre)*Transform3D(Basis(), -centre)
		r.brows[i].transform = lift*roll
	var weight := {}
	var total := 0.0
	for s in SHAPES:
		weight[s] = maxf(0.0, f.get("mouth", {"closed": 1.0}).get(s, 0.0))
		total += weight[s]
	var mix := {"jaw": 0.0, "smile": 0.0, "upper": 0.0, "lower": 0.0, "tongue": 0.0, "back": 0.0, "upper_z": 0.0, "lower_z": 0.0}
	var hole := PackedVector2Array()
	hole.resize(48)
	for s in SHAPES:
		var w: float = weight[s]/total if total > 0.0 else (1.0 if s == "closed" else 0.0)
		for k in mix:
			mix[k] += w*float(d.mouth[s][k])
		for i in 48:
			hole[i] += Vector2(d.hole[s][i][0], d.hole[s][i][1])*w
		if s != "closed":
			for part in [r.lips, r.bag]:
				part.set("blend_shapes/"+s, w)
	var box := Rect2(hole[0], Vector2.ZERO)
	for q in hole:
		box = box.expand(q)
	r.skin.set_shader_parameter("hole", hole)
	r.skin.set_shader_parameter("hole_box", Vector4(box.position.x, box.position.y, box.end.x, box.end.y))
	r.skin.set_shader_parameter("jaw", mix.jaw)
	r.skin.set_shader_parameter("smile", mix.smile)
	r.upper.position.y = mix.upper
	r.lower.position.y = mix.lower
	r.tongue.position.y = mix.tongue
	# При закрытом рте зубы уходят вглубь и не прошивают подбородок.
	r.upper.position.z = mix.upper_z-mix.back
	r.lower.position.z = mix.lower_z-mix.back
	r.tongue.position.z = mix.lower_z-mix.back
	# Сжатие от шеи с сохранением объёма.
	var q: float = f.get("squash", 1.0)
	r.root.transform.basis = r.root.transform.basis*Basis.from_scale(Vector3(1.0/sqrt(q), q, 1.0/sqrt(q)))


## Поза роли в момент t: путь, клип, затем рывки. Возвращает мировую рамку головы.
func _stage(e: Dictionary, a: Node3D, r: Dictionary, t: float) -> Transform3D:
	var j := 0
	while j+1 < e.path.size() and t >= e.path[j+1][0]:
		j += 1
	var x = e.path[j]
	var y = e.path[mini(j+1, e.path.size()-1)]
	var w := clampf((t-x[0])/maxf(0.000001, y[0]-x[0]), 0.0, 1.0)
	if e.get("ease", "linear") == "smooth":
		w = smoothstep(0.0, 1.0, w)
	a.position = Vector3(x[1], x[2], x[3]).lerp(Vector3(y[1], y[2], y[3]), w)
	a.rotation.y = lerp_angle(deg_to_rad(x[4]), deg_to_rad(y[4]), w)
	a.pose(t)
	var p: Dictionary = play.get(e.id, {})
	var sk: Skeleton3D = a.skeleton
	for side in r.carry:
		_turn(sk, r.carry[side][0], r.carry[side][1])
	var tracks: Dictionary = p.get("bones", {})
	for bone in tracks:
		var v := _track(tracks[bone], t, 3)
		_turn(sk, sk.find_bone(bone), Vector3(v[0], v[1], v[2]))
	# В удержании живёт только медленное дыхание.
	var air := sin(t*TAU/3.1+r.phase)
	_turn(sk, r.chest, Vector3(-0.7*air, 0, 0))
	_turn(sk, r.head, Vector3(0.5*air, 0, 0.3*sin(t*TAU/4.3+r.phase)))
	var m := _track(p.get("move", []), t, 3)
	a.model.position = r.home+Vector3(m[0], m[1], m[2])
	return sk.global_transform*sk.get_bone_global_pose(r.head)


func _turn(sk: Skeleton3D, bone: int, degrees: Vector3) -> void:
	var q := Quaternion.from_euler(degrees*(PI/180.0))
	sk.set_bone_pose_rotation(bone, (sk.get_bone_pose_rotation(bone)*q).normalized())


## Доля пути рывка: разгон на 2-3 кадре, перелёт около 7%, точная остановка.
static func snap(u: float) -> float:
	if u <= 0.0:
		return 0.0
	var v := 1.25*u*u/(u+0.25)
	var tail := exp(-4.5*v)*(cos(5.5*v)+4.5/5.5*sin(5.5*v))
	return 1.0-tail*(1.0-smoothstep(1.0, 1.5, u))


## Ключ: [время, длительность, вид, значения...]. Сумма ступеней не зависит от порядка опроса.
static func _track(keys: Array, t: float, size: int) -> PackedFloat64Array:
	var out := PackedFloat64Array()
	out.resize(size)
	for i in keys.size():
		var k: Array = keys[i]
		if i > 0 and t <= k[0]:
			break
		var u: float = 1.0 if i == 0 else (t-k[0])/k[1]
		var w := 1.0 if i == 0 else (snap(u) if k[2] == 1 else smoothstep(0.0, 1.0, u))
		for j in size:
			out[j] += (k[j+3]-(keys[i-1][j+3] if i > 0 else 0.0))*w
	return out


func _mount(entry: Dictionary, a: Node3D) -> Dictionary:
	var path := DIR+str(entry.cast)+".json"
	if not FileAccess.file_exists(path):
		return {}
	var d: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(path))
	var raw := FileAccess.get_file_as_bytes(DIR+str(entry.cast)+".bin")
	var mesh := {}
	for key in d.meshes:
		mesh[key] = _mesh(d.meshes[key], raw)
	var sk: Skeleton3D = a.skeleton
	var r := {"data": d, "head": sk.find_bone("Head"), "chest": sk.find_bone("Spine2"), "home": a.model.position,
			"phase": float(d.seed)*1.7, "eyes": [], "uppers": [], "lowers": [], "brows": [], "brow_at": [], "carry": {}}
	for s in [[".R", -1.0], [".L", 1.0]]:
		r.carry[s[0]] = [sk.find_bone("Arm"+s[0]), Vector3(0, 0, float(d.carry)*s[1])]
	var root := Node3D.new()
	root.name = "Toon"
	a.add_child(root)
	r.root = root
	r.skin = _paint(d, {"head": true, "hole_count": 48})
	r.hair = _paint(d, {"hair": true, "lag": d.lag, "grain": d.look.grain*0.7})
	_add(root, mesh.head, r.skin)
	_add(root, mesh.hair, r.hair)
	r.lips = _add(root, mesh.lips, _paint(d, {"gloss": d.look.gloss*1.5, "grain": d.look.grain*0.5}))
	var bag := ShaderMaterial.new()
	bag.shader = load(DIR+"mouth.gdshader")
	bag.set_shader_parameter("tint", Color(d.colors.gum))
	r.bag = _add(root, mesh.bag, bag)
	var bone := _paint(d, {"grain": d.look.grain*0.35, "gloss": 0.35, "scatter_amount": 0.1})
	r.upper = _add(root, mesh.upper, bone)
	r.lower = _add(root, mesh.lower, bone)
	r.tongue = _add(root, mesh.tongue, _paint(d, {"gloss": 0.4}))
	var thread := _paint(d, {})
	for i in 2:
		var eye := Node3D.new()
		root.add_child(eye)
		eye.position = Vector3(d.eyes[i][0], d.eyes[i][1], d.eyes[i][2])
		eye.scale = Vector3(d.eyes[i][3], d.eyes[i][4], d.eyes[i][5])
		var m := ShaderMaterial.new()
		m.shader = load(DIR+"eye.gdshader")
		for key in ["iris", "iris_low", "white"]:
			m.set_shader_parameter(key, Color(d.colors[key]))
		m.set_shader_parameter("iris_size", d.iris)
		m.set_shader_parameter("pupil_size", d.pupil)
		m.set_shader_parameter("clay", d.look.clay)
		_add(eye, mesh.ball, m)
		r.eyes.append(m)
		var upper := _add(eye, mesh.lid, thread)
		if mesh.has("lash%d" % i):
			_add(upper, mesh["lash%d" % i], thread)
		r.uppers.append(upper)
		r.lowers.append(_add(eye, mesh.under, thread))
		r.brows.append(_add(root, mesh["brow%d" % i], thread))
		r.brow_at.append(Vector3(d.brows[i][0], d.brows[i][1], d.brows[i][2]))
	_dress(a, d)
	return r


func _add(parent: Node3D, mesh: Mesh, material: Material) -> MeshInstance3D:
	var node := MeshInstance3D.new()
	node.mesh = mesh
	node.material_override = material
	parent.add_child(node)
	return node


func _paint(d: Dictionary, extra: Dictionary) -> ShaderMaterial:
	var m := ShaderMaterial.new()
	m.shader = load(DIR+"toon.gdshader")
	for key in d.look:
		m.set_shader_parameter(key, Color(d.look[key]) if d.look[key] is String else d.look[key])
	if d.look.clay > 0.0:
		m.set_shader_parameter("detail", _detail())
	for key in extra:
		m.set_shader_parameter(key, extra[key])
	return m


var _clay: ImageTexture

func _detail() -> ImageTexture:
	if _clay == null:
		var image := Image.load_from_file(DIR+"clay.png")
		image.generate_mipmaps()
		_clay = ImageTexture.create_from_image(image)
	return _clay


## Тело из GLB получает точку сборки в CUSTOM0, иначе фактура поплывёт по согнутой руке.
func _dress(a: Node3D, d: Dictionary) -> void:
	for node in a.model.find_children("*", "MeshInstance3D", true, false):
		var old: Mesh = node.mesh
		var arrays := old.surface_get_arrays(0)
		arrays[Mesh.ARRAY_CUSTOM0] = arrays[Mesh.ARRAY_VERTEX].to_byte_array().to_float32_array()
		arrays[Mesh.ARRAY_CUSTOM1] = arrays[Mesh.ARRAY_NORMAL].to_byte_array().to_float32_array()
		arrays[Mesh.ARRAY_TANGENT] = null
		var fresh := ArrayMesh.new()
		fresh.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays, [], {}, _format())
		node.mesh = fresh
		var m := _paint(d, {"swatch": true, "stripe": Color(d.colors.stripe),
				"stripe_rate": Vector2(d.stripes[0], d.stripes[1])})
		var swatches := Image.create(16, 1, false, Image.FORMAT_RGB8)
		for i in d.cells.size():
			swatches.set_pixel(i, 0, Color(d.cells[i]))
		m.set_shader_parameter("atlas", ImageTexture.create_from_image(swatches))
		node.material_override = m


static func _format() -> int:
	return (Mesh.ARRAY_CUSTOM_RGB_FLOAT << Mesh.ARRAY_FORMAT_CUSTOM0_SHIFT) | (Mesh.ARRAY_CUSTOM_RGB_FLOAT << Mesh.ARRAY_FORMAT_CUSTOM1_SHIFT)


func _mesh(book: Dictionary, raw: PackedByteArray) -> ArrayMesh:
	var take := func(key: String) -> PackedByteArray:
		return raw.slice(int(book[key][0]), int(book[key][0])+int(book[key][1]))
	var arrays := []
	arrays.resize(Mesh.ARRAY_MAX)
	arrays[Mesh.ARRAY_VERTEX] = take.call("p").to_vector3_array()
	arrays[Mesh.ARRAY_NORMAL] = take.call("n").to_vector3_array()
	arrays[Mesh.ARRAY_TEX_UV2] = take.call("uv2").to_vector2_array()
	arrays[Mesh.ARRAY_COLOR] = take.call("color").to_color_array()
	arrays[Mesh.ARRAY_INDEX] = take.call("index").to_int32_array()
	arrays[Mesh.ARRAY_CUSTOM0] = take.call("rest").to_float32_array()
	arrays[Mesh.ARRAY_CUSTOM1] = take.call("n").to_float32_array()
	var mesh := ArrayMesh.new()
	var morphs := []
	if book.has("p_open"):
		mesh.blend_shape_mode = Mesh.BLEND_SHAPE_MODE_NORMALIZED
		for s in SHAPES.slice(1):
			mesh.add_blend_shape(s)
			var one := []
			one.resize(Mesh.ARRAY_MAX)
			one[Mesh.ARRAY_VERTEX] = take.call("p_"+s).to_vector3_array()
			one[Mesh.ARRAY_NORMAL] = take.call("n_"+s).to_vector3_array()
			morphs.append(one)
	mesh.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays, morphs, {}, _format())
	return mesh
