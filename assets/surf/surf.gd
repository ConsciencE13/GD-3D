extends Node3D
## Серф: волна, след и брызги доски, берег с пальмами, горы, закат.
## Картинка задана ключами surf_keys.json и положением Props/Board. Кадр зависит только от t.
## Формат ключей: references/surf.md.
const WATER = preload("res://surf_water.gdshader")
const SPRAY = preload("res://surf_spray.gdshader")
const SHELL = preload("res://surf_shell.gdshader")
const SKY = preload("res://surf_sky.gdshader")
const LAND = preload("res://surf_land.gdshader")
const MARKS := 16
const SET_LAYER := 2			# площадка видна камере, но не зеркалу

var keys: Dictionary
var fps := 24.0
var board: MeshInstance3D
var water: ShaderMaterial
var shared: Array[ShaderMaterial] = []
var sprays := []
var shells := []
var shore := Node3D.new()
var twin: SubViewport
var twin_camera: Camera3D
var rng := RandomNumberGenerator.new()
var lace: Texture2D
var cloud: Texture2D
var ripple: Texture2D
var feather: Texture2D


func mount(take: Dictionary = {}) -> void:
	var own: Dictionary = take.get("surf", {})
	keys = _json(own.get("keys", "surf_keys.json"))
	# Обводка под один ролик включается только явно: она заменяет общие полотна и брызги.
	if own.has("trace"):
		keys.merge(_json(own.trace), true)
	for name in own:
		if name != "keys" and name != "trace":
			keys[name] = own[name]
	fps = float(keys.get("fps", 24))
	rng.seed = int(keys.get("seed", 31))
	_textures()
	_light()
	_sky()
	add_child(shore)
	_mountains()
	_beach()
	_water()
	_board()
	for spec: Dictionary in keys.get("spray", []):
		_spray(spec)
	for spec: Dictionary in keys.get("shell", []):
		_shell(spec)
	_twin()


func _json(name: String) -> Dictionary:
	return JSON.parse_string(FileAccess.get_file_as_string("res://" + name))


## Значение ключей [[кадр, числа...], ...] в дробном кадре. Кривая не выходит за соседние ключи.
static func key(rows: Array, f: float) -> Array:
	if not rows[0] is Array:
		return rows
	if f <= rows[0][0]:
		return rows[0].slice(1)
	var i := 0
	while i < rows.size() and rows[i][0] <= f:
		i += 1
	if i == rows.size():
		return rows[i - 1].slice(1)
	var a: Array = rows[i - 1]
	var b: Array = rows[i]
	var h: float = b[0] - a[0]
	var u: float = (f - a[0]) / h
	var out := []
	for k in range(1, a.size()):
		var d: float = (b[k] - a[k]) / h
		var ma := 0.0
		var mb := 0.0
		if i > 1:
			var c: float = (a[k] - rows[i - 2][k]) / (a[0] - rows[i - 2][0])
			ma = 2.0 * c * d / (c + d) if c * d > 0.0 else 0.0
		if i + 1 < rows.size():
			var c: float = (rows[i + 1][k] - b[k]) / (rows[i + 1][0] - b[0])
			mb = 2.0 * c * d / (c + d) if c * d > 0.0 else 0.0
		var u2 := u * u
		var u3 := u2 * u
		out.append((2*u3 - 3*u2 + 1) * a[k] + (u3 - 2*u2 + u) * h * ma + (3*u2 - 2*u3) * b[k] + (u3 - u2) * h * mb)
	return out


func _v(a: Array) -> Vector3:
	return Vector3(a[0], a[1], a[2])


func sample(t: float) -> void:
	var f := t * fps
	var here := board.global_transform.orthonormalized()
	for m in shared:
		m.set_shader_parameter("clock_s", t)
	var s: Array = key(keys.shore, f)
	shore.position = Vector3(s[0], s[1], 0)
	var body: Array = key(keys.body, f)
	water.set_shader_parameter("body", Vector4(body[0], body[1], body[2], body[3]))
	for name in ["crest", "curl", "froth"]:
		water.set_shader_parameter(name, PackedFloat32Array(key(keys[name], f)))
	var run: Array = key(keys.flow, f)
	water.set_shader_parameter("flow", Vector2(run[0], run[1]))
	var g: Array = key(keys.glint, f)
	water.set_shader_parameter("glint", Vector4(g[0], g[1], g[2], g[3]))
	water.set_shader_parameter("board_inv", here.affine_inverse())
	water.set_shader_parameter("ride", here * Vector3(0, -.055, 0))
	var a := PackedVector4Array()
	var b := PackedVector4Array()
	for spec: Dictionary in keys.foam:
		var power: float = key(spec.power, f)[0]
		if power <= .01 or a.size() == MARKS:
			continue
		var p := _spot(spec, "a", f, here)
		var q := _spot(spec, "b", f, here)
		a.append(Vector4(p.x, p.y, p.z, key(spec.r, f)[0]))
		b.append(Vector4(q.x, q.y, q.z, power))
	water.set_shader_parameter("marks", a.size())
	a.resize(MARKS)
	b.resize(MARKS)
	water.set_shader_parameter("mark_a", a)
	water.set_shader_parameter("mark_b", b)
	var line: Array = key(keys.crest, f)
	var top: float = line.max()
	var lean := rad_to_deg(asin(clampf(here.basis.x.y, -1, 1)))	# > 0: борт +x выше
	var turn := Basis(Vector3.UP, atan2(here.basis.z.x, here.basis.z.z))
	var sea := _sea(f, here)
	for row in shells:
		var spec: Dictionary = row[0]
		var gain := _lean(spec, lean)
		var power: float = key(spec.power, f)[0] * gain
		row[1].visible = power > .01
		if power <= .01:
			continue
		var net := PackedVector3Array()
		var flat: Array = key(spec.net, f)
		for i in 15:
			var p := Vector3(flat[i * 3], flat[i * 3 + 1], flat[i * 3 + 2])
			if spec.get("on", "world") == "board":
				p = _ride_point(spec, p, gain, here, turn, sea)
			net.append(p)
		row[2].set_shader_parameter("net", net)
		row[2].set_shader_parameter("power", power)
		row[2].set_shader_parameter("rim", top)
		row[2].set_shader_parameter("cover", _v(key(spec.cover, f)))
	for row in sprays:
		var spec: Dictionary = row[0]
		var power: float = key(spec.power, f)[0] * _lean(spec, lean)
		row[1].visible = power > .01
		if power <= .01:
			continue
		var m: ShaderMaterial = row[2]
		m.set_shader_parameter("amount", power)
		m.set_shader_parameter("from_a", _spot(spec, "a", f, here))
		m.set_shader_parameter("from_b", _spot(spec, "b", f, here))
		var aim := turn if spec.get("aim", "world") == "board" else Basis.IDENTITY
		m.set_shader_parameter("speed_a", aim * _v(key(spec.va, f)))
		m.set_shader_parameter("speed_b", aim * _v(key(spec.vb, f)))
	_look_twin(here)


## Точка ключа в мире. on: board считает её в осях доски, on_a и on_b задают концы раздельно.
func _spot(spec: Dictionary, end: String, f: float, here: Transform3D) -> Vector3:
	var p := _v(key(spec[end], f))
	return here * p if spec.get("on_" + end, spec.get("on", "world")) == "board" else p


## Доля силы по крену доски: lean [от, до] в градусах, 0 при от, 1 при до. Без lean всегда 1.
func _lean(spec: Dictionary, lean: float) -> float:
	if not spec.has("lean"):
		return 1.0
	return smoothstep(float(spec.lean[0]), float(spec.lean[1]), lean)


## Точка полотна on: board. x в сторону борта, z вдоль курса от доски, y это высота над водой.
## Наклон доски полотно не повторяет: пена лежит на воде, а не на плоскости доски.
func _ride_point(spec: Dictionary, p: Vector3, gain: float, here: Transform3D, turn: Basis, sea: Dictionary) -> Vector3:
	var back := maxf(-p.z - .75, 0.0)
	# След гнётся к центру поворота: это сторона заглублённого борта.
	var side := p.x - float(spec.get("bend", 0)) * here.basis.x.y * back * back
	var q := here.origin + turn * Vector3(side, 0, p.z)
	var rise := p.y * (.5 + .5 * gain) if spec.has("lean") else p.y
	q.y = _water_y(q.x, q.z, sea) + rise
	return q


# --- высота воды -------------------------------------------------------------

## Всё, что нужно _water_y в этом кадре. Повторяет sheet() из surf_water.gdshader без губы.
func _sea(f: float, here: Transform3D) -> Dictionary:
	var run: Array = key(keys.flow, f)
	var sea := {"body": key(keys.body, f), "crest": key(keys.crest, f), "flow": Vector2(run[0], run[1]),
		"step": float(keys.get("knot_step", .75)), "fit": float(keys.get("fit", 1)), "ride": here * Vector3(0, -.055, 0),
		"under": here.affine_inverse()}
	var ride: Vector3 = sea.ride
	var b: Array = sea.body
	var a := asin(clampf((ride.z - b[0]) / (b[2] - b[0]), 0, 1) * sin(1.36))
	sea.rest = b[1] + (_knot(sea.crest, ride.x, sea.step) - b[1]) * (1.0 - cos(a)) / (1.0 - cos(1.36))
	return sea


func _knot(a: Array, x: float, step: float) -> float:
	var k := clampf(x / step + 2.0, 0.0, 3.999)
	var i := int(k)
	var f := k - i
	var p0: float = a[maxi(i - 1, 0)]
	var p1: float = a[i]
	var p2: float = a[i + 1]
	var p3: float = a[mini(i + 2, 4)]
	return p1 + .5 * f * (p2 - p0 + f * (2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3 + f * (3.0 * (p1 - p2) + p3 - p0)))


func _water_y(x: float, z: float, sea: Dictionary) -> float:
	var b: Array = sea.body
	var depth := clampf((z - b[0]) / (b[2] - b[0]), 0, 1)
	var a := asin(depth * sin(1.36))
	var f := a / 1.36
	var y: float = b[1] + (_knot(sea.crest, x, sea.step) - b[1]) * (1.0 - cos(a)) / (1.0 - cos(1.36))
	var flow: Vector2 = sea.flow
	var p := Vector2(x, b[0] - z if z > b[0] else f * 2.3) - flow
	var swell := .030 * sin(p.x * 1.9 + p.y * 1.1) + .022 * sin(p.x * -1.3 + p.y * 3.1 + 1.7) + .012 * sin(p.x * 4.3 + p.y * 4.9 + .6)
	var ride: Vector3 = sea.ride
	var dz := z - ride.z
	var wide := exp(-pow((x - ride.x) / 2.4, 2) - (pow(dz / 1.7, 2) if dz > 0.0 else 0.0)) * (1.0 - smoothstep(0.0, .85, f))
	y = y + swell * (1.0 - .55 * f) + (ride.y - sea.rest) * wide * float(sea.fit)
	# Прогиб под днищем: без него пена висит над наклонённым хвостом.
	var under: Transform3D = sea.under
	var l := under * Vector3(x, y, z)
	var shift := -(l.y + .052) / maxf(under.basis.y.y, .3)
	var near := exp(-pow(l.x / .42, 2) - pow((l.z + .28) / .55, 2)) * float(sea.fit)
	var over := exp(-pow(l.x / .55, 2) - pow((l.z - .05) / 1.05, 2)) * float(sea.fit)
	return y + shift * (minf(over * 1.25, 1.0) if shift < 0.0 else near)


# --- отражение ---------------------------------------------------------------

## Вторая камера под водой видит только слой 1: актёров и доску. Силуэт даёт тень и отражение.
func _twin() -> void:
	if DisplayServer.get_name() == "headless" or not keys.get("mirror", true):
		return
	twin = SubViewport.new()
	twin.size = Vector2i(540, 960)
	twin.transparent_bg = true
	twin.msaa_3d = Viewport.MSAA_2X
	twin.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	add_child(twin)
	twin_camera = Camera3D.new()
	twin_camera.cull_mask = 1
	twin_camera.near = .05
	twin_camera.far = 30
	var air := Environment.new()
	air.background_mode = Environment.BG_CLEAR_COLOR
	air.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	air.ambient_light_color = Color(.9, .9, .9)
	twin_camera.environment = air
	twin.add_child(twin_camera)
	twin_camera.current = true
	water.set_shader_parameter("mirror", twin.get_texture())
	water.set_shader_parameter("mirror_on", 1.0)


func _look_twin(here: Transform3D) -> void:
	if twin == null:
		return
	var main := get_viewport().get_camera_3d()
	if main == null:
		return
	var size := get_viewport().get_visible_rect().size
	var want := Vector2i(maxi(roundi(size.x * .75), 16), maxi(roundi(size.y * .75), 16))
	if twin.size != want:
		twin.size = want
	var level := (here * Vector3(0, -.05, -.1)).y
	var eye := main.global_position
	var ahead := -main.global_basis.z
	var up := main.global_basis.y
	eye.y = 2.0 * level - eye.y
	ahead.y = -ahead.y
	up.y = -up.y
	# Правый базис: картинка выходит перевёрнутой по Y, шейдер читает её как 1 - y.
	up = -up
	twin_camera.global_transform = Transform3D(Basis(ahead.cross(up).normalized(), up, -ahead), eye)
	twin_camera.fov = main.fov
	twin_camera.keep_aspect = main.keep_aspect


# --- материалы -----------------------------------------------------------------

func _noise(kind: FastNoiseLite.NoiseType, freq: float, octaves: int, salt: int) -> FastNoiseLite:
	var n := FastNoiseLite.new()
	n.noise_type = kind
	n.frequency = freq
	n.fractal_octaves = octaves
	n.seed = rng.seed + salt
	return n


func _textures() -> void:
	var c := _noise(FastNoiseLite.TYPE_CELLULAR, .018, 3, 1)
	c.cellular_return_type = FastNoiseLite.RETURN_DISTANCE2_SUB
	c.cellular_jitter = 1.0
	c.domain_warp_enabled = true
	c.domain_warp_amplitude = 26.0
	c.domain_warp_frequency = .012
	var net := c.get_seamless_image(512, 512, true)
	net.generate_mipmaps()
	lace = ImageTexture.create_from_image(net)
	# Перья брызг: гребни плавного шума, без граней ячеек, поверх мелкое зерно.
	var plume := _noise(FastNoiseLite.TYPE_SIMPLEX_SMOOTH, .010, 6, 4)
	plume.fractal_type = FastNoiseLite.FRACTAL_RIDGED
	plume.fractal_gain = .62
	plume.domain_warp_enabled = true
	plume.domain_warp_amplitude = 18.0
	plume.domain_warp_frequency = .01
	var air := plume.get_seamless_image(512, 512)
	air.generate_mipmaps()
	feather = ImageTexture.create_from_image(air)
	var soft := _noise(FastNoiseLite.TYPE_SIMPLEX_SMOOTH, .011, 5, 2).get_seamless_image(512, 512)
	soft.convert(Image.FORMAT_RGB8)
	soft.generate_mipmaps()
	cloud = ImageTexture.create_from_image(soft)
	var wave := _noise(FastNoiseLite.TYPE_SIMPLEX_SMOOTH, .012, 4, 3)
	wave.domain_warp_enabled = true
	wave.domain_warp_amplitude = 14.0
	var bump := wave.get_seamless_image(512, 512)
	bump.convert(Image.FORMAT_RGBA8)
	bump.bump_map_to_normal_map(9.0)
	bump.generate_mipmaps()
	ripple = ImageTexture.create_from_image(bump)


func _material(shader: Shader) -> ShaderMaterial:
	var m := ShaderMaterial.new()
	m.shader = shader
	m.set_shader_parameter("lace", lace)
	m.set_shader_parameter("cloud", cloud)
	m.set_shader_parameter("feather", feather)
	shared.append(m)
	return m


func _put(mesh: Mesh, m: Material, parent: Node = self) -> MeshInstance3D:
	var node := MeshInstance3D.new()
	node.mesh = mesh
	node.material_override = m
	node.layers = SET_LAYER
	node.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	node.extra_cull_margin = 200.0
	parent.add_child(node)
	return node


func _light() -> void:
	var node := WorldEnvironment.new()
	var air := Environment.new()
	air.background_mode = Environment.BG_COLOR
	air.background_color = Color("f0cfa2")
	air.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	air.ambient_light_color = Color("d8cfd0")
	air.ambient_light_energy = .5
	node.environment = air
	add_child(node)
	for row in keys.get("lights", []):
		var sun := DirectionalLight3D.new()
		sun.rotation_degrees = _v(row.turn)
		sun.light_color = Color(row.color)
		sun.light_energy = row.energy
		sun.shadow_enabled = row.get("shadow", false)
		sun.directional_shadow_max_distance = 12
		add_child(sun)


func _sky() -> void:
	var quad := QuadMesh.new()
	quad.size = Vector2(520, 320)
	_put(quad, _material(SKY)).position = Vector3(0, 40, -225)


# --- вода -------------------------------------------------------------------------

func _water() -> void:
	var cols := 260
	var at := PackedFloat32Array()
	for i in 46:
		at.append(i / 46.0)
	for i in 96:
		at.append(1.0 + i / 96.0)
	for i in 61:
		at.append(2.0 + pow(i / 60.0, 1.15))
	var points := PackedVector3Array()
	var uv := PackedVector2Array()
	var index := PackedInt32Array()
	for s in at:
		for i in cols + 1:
			var x := 2.0 * i / cols - 1.0
			points.append(Vector3(x * 3, 0, -s))
			uv.append(Vector2(x, s))
	# Вода не пишет глубину, чтобы полотна пены не ныряли под неё: дальние ряды идут первыми.
	for r in range(at.size() - 2, -1, -1):
		for i in cols:
			var k := r * (cols + 1) + i
			index.append_array([k, k + cols + 1, k + 1, k + 1, k + cols + 1, k + cols + 2])
	var data := []
	data.resize(Mesh.ARRAY_MAX)
	data[Mesh.ARRAY_VERTEX] = points
	data[Mesh.ARRAY_TEX_UV] = uv
	data[Mesh.ARRAY_INDEX] = index
	var mesh := ArrayMesh.new()
	mesh.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, data)
	water = _material(WATER)
	water.render_priority = -100
	water.set_shader_parameter("ripple", ripple)
	water.set_shader_parameter("fit", Vector3(2.4, 1.7, float(keys.get("fit", 1))))
	water.set_shader_parameter("knot_step", float(keys.get("knot_step", .75)))
	_put(mesh, water).name = "Water"


## Полотно пены, натянутое на сетку из трёх рядов по пять точек.
func _shell(spec: Dictionary) -> void:
	var m := _material(SHELL)
	for name in ["body", "torn", "lift", "salt", "silk"]:
		if spec.has(name):
			m.set_shader_parameter(name, float(spec[name]))
	m.set_shader_parameter("soft", float(spec.get("soft", keys.get("soft", 0))))
	for name in ["span", "speed", "ends"]:
		if spec.has(name):
			m.set_shader_parameter(name, Vector2(spec[name][0], spec[name][1]))
	m.set_shader_parameter("tone", _v(spec.get("tone", [1, 1, 1])))
	m.set_shader_parameter("along", 1.0 if spec.get("along", false) else 0.0)
	m.render_priority = mini(-40 + shells.size(), -1)
	var grid := PlaneMesh.new()
	grid.size = Vector2.ONE
	grid.subdivide_width = 47
	grid.subdivide_depth = 23
	var node := _put(grid, m)
	node.name = "Shell_" + str(spec.id)
	node.custom_aabb = AABB(Vector3(-30, -10, -40), Vector3(60, 30, 60))
	shells.append([spec, node, m])


func _spray(spec: Dictionary) -> void:
	var mode: int = {"drops": 0, "puffs": 1, "sheet": 2}[spec.kind]
	for layer in int(spec.get("layers", 1)):
		var m := _material(SPRAY)
		m.set_shader_parameter("mode", mode)
		m.set_shader_parameter("salt", fposmod(float(spec.get("salt", 0)) + layer * .381 + sprays.size() * .173, 7.0))
		m.set_shader_parameter("life", float(spec.life))
		m.set_shader_parameter("gravity", float(spec.get("g", -6)))
		m.set_shader_parameter("jitter", _v(spec.get("jitter", [.3, .3, .3])) * (1.0 + .35 * layer))
		m.set_shader_parameter("solid", float(spec.get("solid", 0)))
		m.set_shader_parameter("root", 0.0 if spec.get("on", "world") == "board" else 1.0)
		if spec.has("size"):
			m.set_shader_parameter("size", Vector2(spec.size[0], spec.size[1]))
		if spec.has("grain"):
			m.set_shader_parameter("grain", Vector2(spec.grain[0], spec.grain[1]))
		# У слоёв общий центр, поэтому без явного порядка он зависел бы от истории показа.
		m.render_priority = mini(sprays.size() + (50 if spec.get("on", "world") == "board" else 0), 127)
		var node: GeometryInstance3D
		if mode == 2:
			var grid := PlaneMesh.new()
			grid.size = Vector2.ONE
			grid.subdivide_width = 47
			grid.subdivide_depth = 31
			node = _put(grid, m)
		else:
			var many := MultiMesh.new()
			many.transform_format = MultiMesh.TRANSFORM_3D
			many.use_custom_data = true
			many.mesh = QuadMesh.new()
			many.instance_count = int(spec.count)
			for i in many.instance_count:
				many.set_instance_transform(i, Transform3D.IDENTITY)
				many.set_instance_custom_data(i, Color((i + rng.randf()) / many.instance_count, rng.randf(), rng.randf(), rng.randf()))
			var crowd := MultiMeshInstance3D.new()
			crowd.multimesh = many
			crowd.material_override = m
			crowd.layers = SET_LAYER
			crowd.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
			add_child(crowd)
			node = crowd
		node.custom_aabb = AABB(Vector3(-30, -10, -40), Vector3(60, 30, 60))
		sprays.append([spec, node, m])


# --- берег ------------------------------------------------------------------------

func _sun_on(n: Vector3) -> float:
	return clampf(n.dot(Vector3(.80, .42, .42)), 0, 1)


func _paint(st: SurfaceTool, p: Vector3, c: Color, bend: float, fog: float) -> void:
	st.set_color(c)
	st.set_uv(Vector2(bend, fog))
	st.add_vertex(p)


func _ridge(rows: Array, x: float) -> float:
	for i in range(1, rows.size()):
		if x <= rows[i][0]:
			var u := clampf((x - rows[i - 1][0]) / (rows[i][0] - rows[i - 1][0]), 0, 1)
			return lerpf(rows[i - 1][1], rows[i][1], u * u * (3 - 2 * u) * .5 + u * .5)
	return rows[-1][1]


## Гора это поле высот: хребет по точкам, склоны с промоинами вниз к берегу.
func _mountains() -> void:
	for spec: Dictionary in keys.mountains:
		var rough := _noise(FastNoiseLite.TYPE_SIMPLEX, 1.0, 4, int(spec.get("salt", 7)))
		rough.fractal_type = FastNoiseLite.FRACTAL_RIDGED
		var fine := _noise(FastNoiseLite.TYPE_SIMPLEX, 1.0, 3, 11)
		var cols := 300
		var rows := 70
		var x0: float = spec.ridge[0][0]
		var x1: float = spec.ridge[-1][0]
		var grid := []
		for r in rows + 1:
			var d := float(r) / rows
			var line := PackedVector3Array()
			for i in cols + 1:
				var x := lerpf(x0, x1, float(i) / cols)
				var lean := x + d * float(spec.get("lean", 14)) + 2.2 * fine.get_noise_2d(x * .05, d * 1.5)
				var top := _ridge(spec.ridge, lean if r > 0 else x + 2.2 * fine.get_noise_2d(x * .05, 0))
				top += .45 * fine.get_noise_2d(x * .16, 3.0) * (1 - d)
				var rib := rough.get_noise_2d(lean * .030, d * .45 + 4.0) * .5 + .5
				var rib2 := rough.get_noise_2d(lean * .085 + 9.0, d * .9) * .5 + .5
				var body := top * pow(1 - d, .95)
				var cut := sin(PI * clampf(d * 1.05 + .03, 0, 1))
				line.append(Vector3(x, body - cut * top * (.24 * (1 - rib) + .05 * (1 - rib2)), spec.z + d * float(spec.deep) + cut * 13.0 * rib + cut * 2.5 * rib2))
			grid.append(line)
		var st := SurfaceTool.new()
		st.begin(Mesh.PRIMITIVE_TRIANGLES)
		var shade := Color(spec.shade)
		var sunny := Color(spec.light)
		for r in rows + 1:
			for i in cols + 1:
				var dx: Vector3 = grid[r][mini(i + 1, cols)] - grid[r][maxi(i - 1, 0)]
				var dy: Vector3 = grid[maxi(r - 1, 0)][i] - grid[mini(r + 1, rows)][i]
				var n := dx.cross(dy).normalized()
				var lit := smoothstep(-.05, 1.0, _sun_on(n))
				var low := 1.0 - clampf(grid[r][i].y / float(spec.tall), 0, 1)
				_paint(st, grid[r][i], shade.lerp(sunny, lit), 0, lerpf(spec.fog[0], spec.fog[1], pow(low, 1.3)))
		for r in rows:
			for i in cols:
				var k := r * (cols + 1) + i
				for v in [k, k + 1, k + cols + 1, k + 1, k + cols + 2, k + cols + 1]:
					st.add_index(v)
		var m := _material(LAND)
		m.set_shader_parameter("grain", .34)
		_put(st.commit(), m)


func _beach() -> void:
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	var beach: Dictionary = keys.beach
	var z: float = beach.z
	var y: float = beach.y
	# Песок двумя полосами: сухая и мокрая у воды.
	var bands := [[z + 9.0, -.30, Color(.62, .55, .44)], [z + 6.0, .02, Color(.74, .60, .44)], [z + 4.5, .16, Color(.90, .71, .52)], [z - 2.0, .62, Color(.87, .69, .50)]]
	for b in bands.size() - 1:
		for i in 60:
			var q := []
			for c in [[i, b], [i + 1, b], [i, b + 1], [i + 1, b + 1]]:
				var x: float = -45.0 + c[0] * 1.5
				q.append([Vector3(x, y + bands[c[1]][1] + .10 * sin(x * .31) + .05 * sin(x * .83), bands[c[1]][0]), bands[c[1]][2]])
			for k in [0, 1, 2, 1, 3, 2]:
				_paint(st, q[k][0], q[k][1], 0, .10)
	# Дальний лес в дымке, перед ним низкие кусты разной высоты с просветами.
	for i in int(beach.get("forest", 0)):
		var deep := rng.randf()
		var x := rng.randf_range(-29, 29)
		var tall := 1.5 + 1.1 * sin(x * .9 + 2.0 * deep) * sin(x * .37 + 1.0) + rng.randf() * 1.3
		_bush(st, Vector3(x, y + .5, z - 5.0 - deep * 7.0), Vector3(.9 + rng.randf() * .8, tall, .8), lerpf(.42, .66, deep), 70, 1.1)
	for i in int(beach.bushes):
		var deep := rng.randf()
		var x := rng.randf_range(-27, 27)
		var patch := .5 + .5 * sin(x * .62 + 1.0) * sin(x * .27 + 4.4)
		var tall := (.35 + .75 * patch + rng.randf() * .45) * lerpf(.6, 1.5, deep)
		_bush(st, Vector3(x, y + .42 + deep * .35, z + 1.2 - deep * 4.5), Vector3(.55 + rng.randf() * .7, tall, .7), lerpf(.06, .36, deep), 120, .62)
	for row in beach.palms:
		_palm(st, Vector3(row[0], y + .5, z - 1.0 - row[3]), row[1], row[2], clampf(.02 + row[3] * .062, 0, .8))
	_put(st.commit(), _material(LAND), shore)


## Куст из листьев: светлые верхушки справа, тёмная середина.
func _bush(st: SurfaceTool, p: Vector3, size: Vector3, fog: float, leaves := 95, leaf := 1.0) -> void:
	var warm := rng.randf()
	for i in leaves:
		var d := Vector3(rng.randfn(), absf(rng.randfn()), rng.randfn()).normalized() * pow(rng.randf(), .4)
		var at := p + d * size
		var tone := clampf(.10 + .50 * d.y + .30 * d.x + rng.randf_range(-.18, .18), 0, 1)
		var c := Color(.13, .15, .06).lerp(Color(.66, .57, .22).lerp(Color(.40, .45, .15), warm), pow(tone, 1.2))
		var side := Vector3(rng.randf_range(-1, 1), rng.randf_range(-.4, .9), 0).normalized() * rng.randf_range(.16, .36) * leaf
		var wide := Vector3(-side.y, side.x, 0) * .42
		_paint(st, at - side - wide, c * .85, .1, fog)
		_paint(st, at - side + wide, c, .1, fog)
		_paint(st, at + side, c * 1.12, .1, fog)


func _palm(st: SurfaceTool, foot: Vector3, tall: float, lean: float, fog: float) -> void:
	var rings := 9
	var tip := Vector3.ZERO
	var last := []
	for r in rings + 1:
		var u := float(r) / rings
		var at := foot + Vector3(lean * u * u, tall * u, 0)
		var w := lerpf(.11, .055, u) * (1.0 + .10 * (r % 2))
		var row := [at - Vector3(w, 0, 0), at + Vector3(w * .2, 0, w), at + Vector3(w, 0, 0)]
		if r > 0:
			for k in 2:
				var c := Color(.20, .16, .10) if k == 0 else Color(.38, .29, .17)
				for v in [last[k], last[k + 1], row[k], last[k + 1], row[k + 1], row[k]]:
					_paint(st, v, c, .25 * u, fog)
		last = row
		tip = at
	var fronds := 24
	var turn := rng.randf() * TAU
	for i in fronds:
		var a := turn + TAU * i / fronds + rng.randf_range(-.15, .15)
		var rise := rng.randf_range(-.45, 1.35)
		var far := rng.randf_range(1.55, 2.15) * (.66 + tall * .062)
		var out := Vector3(cos(a), 0, sin(a))
		var side := Vector3(-sin(a), 0, cos(a))
		var n := 15
		var prev := tip
		for j in range(1, n + 1):
			var u := float(j) / n
			var at := tip + out * far * (u - .12 * u * u) * cos(rise * .55) + Vector3.UP * far * (rise * u * .95 - (.44 + .34 * rise) * u * u)
			var along := (at - prev).normalized()
			var leaf := far * .25 * sin(PI * pow(u * .93 + .04, .75)) + .03
			var facing := clampf(.42 + .33 * out.x + .35 * (1 - u) * rise + rng.randf_range(-.12, .12), 0, 1)
			var c := Color(.09, .12, .05).lerp(Color(.55, .49, .20), facing * facing * .4 + facing * .6)
			var spine := Vector3.UP * .018
			for v in [prev - spine, prev + spine, at]:
				_paint(st, v, Color(.45, .40, .19), .3 + .7 * u, fog)
			for s in [-1.0, 1.0]:
				var end: Vector3 = at + side * s * leaf * .72 + along * leaf * .62 - Vector3.UP * leaf * (.38 + .35 * u)
				_paint(st, prev, c * .9, .3 + .6 * u, fog)
				_paint(st, prev.lerp(at, .8), c, .3 + .6 * u, fog)
				_paint(st, end, c * 1.1, .4 + .7 * u, fog)
			prev = at


# --- доска ------------------------------------------------------------------------

## Форма та же, что в проверочной сцене: хвост z = -0.75, нос z = 0.95, верх y около 0.
func _board() -> void:
	var props := Node3D.new()
	props.name = "Props"
	add_child(props)
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	var rows := 48
	var n := 24
	for i in rows + 1:
		var u := float(i) / rows
		var z := lerpf(-.75, .95, u)
		var half := .255 * pow(sin(PI * pow(u, .86)), .62) + .0005
		var mid := .05 * pow(maxf((z + .1) / 1.05, 0), 2.2) + .02 * pow(maxf((-.35 - z) / .4, 0), 2.0)
		for k in n:
			var a := TAU * k / n
			var d := sin(a)
			st.set_uv(Vector2(.5 + cos(a) * half * 1.9, u))
			st.add_vertex(Vector3(cos(a) * half, mid - .030 + (.030 if d > 0 else .034) * signf(d) * pow(absf(d), .6) * minf(1, half * 9), z))
	for i in rows:
		for k in n:
			var a := i * n + k
			var b := i * n + (k + 1) % n
			for v in [a, b, a + n, b, b + n, a + n]:
				st.add_index(v)
	st.generate_normals()
	var m := StandardMaterial3D.new()
	if FileAccess.file_exists("res://board.png"):
		m.albedo_texture = ImageTexture.create_from_image(Image.load_from_file("res://board.png"))
	else:
		m.albedo_color = Color("e0358c")
	m.roughness = .28
	m.metallic_specular = .6
	m.cull_mode = BaseMaterial3D.CULL_DISABLED
	board = MeshInstance3D.new()
	board.name = "Board"
	board.mesh = st.commit()
	board.material_override = m
	board.transform = Transform3D(Basis.from_euler(Vector3(-.10, -.75, .06)), Vector3(.1, .08, .25))
	props.add_child(board)
