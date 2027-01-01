extends Node
## Entry point for styles, captions, plates, crowd and keyed lamps. See references/looks.md.
##   var looks = load("res://looks/look.gd").mount(stage, take)   after the set and the actors exist
##   if looks.problem != "": fail
##   looks.sample(t)                                               at the end of the player's sample
## apply_look(stage, look) does the style alone. Without `preset` nothing in the picture changes.

const Lamps = preload("lights.gd")
const Plates = preload("plates.gd")
const Crowd = preload("crowd.gd")
const Captions = preload("captions.gd")
const OBJECT := preload("object.gdshader")
const FINISH := preload("finish.gdshader")
const ACTOR_LAYER := 1 << 18
const DENSITY := &"look_density"

var problem := ""
var notes := []
var style := {}
var stage: Node3D
var lamps
var plates
var crowd
var captions
var finish: ShaderMaterial
var keys := {}
var _fps := 24.0
static var _shaders := {}


static func mount(where: Node3D, spec: Dictionary) -> Node:
	var me: Node = apply_look(where, spec.get("look", {}))
	if me.problem == "":
		me._extras(spec)
	return me


static func apply_look(where: Node3D, look: Variant) -> Node:
	var me: Node = new()
	me.name = "Looks"
	me.stage = where
	where.add_child(me)
	me.problem = me._style({"preset": look} if look is String else look)
	return me


static func _read(path: String) -> Variant:
	return JSON.parse_string(FileAccess.get_file_as_string(path)) if FileAccess.file_exists(path) else null


func _folder() -> String:
	return (get_script() as Script).resource_path.get_base_dir()


static func _merge(a: Dictionary, b: Dictionary) -> Dictionary:
	var out := a.duplicate(true)
	for k in b:
		out[k] = _merge(out[k], b[k]) if out.get(k) is Dictionary and b[k] is Dictionary else b[k]
	return out


func _style(look: Dictionary) -> String:
	if not look.has("preset"):
		if look.has("finish"):
			_finish(look.finish)
		keys = look.get("finish_keys", {})
		if not keys.is_empty() and finish == null:
			_finish({})
		return ""
	var preset: Variant = _read(_folder().path_join(look.preset + ".json"))
	if not preset is Dictionary or not preset.has("surface"):
		return "look: нет стиля «%s»" % look.preset
	style = _merge(preset, look)
	keys = style.get("finish_keys", {})
	var mine := []
	var actors := _actors()
	for entry in actors:
		if not "GD_LOOK" in entry.material.shader.code:
			return "look: в проекте старый skin.gdshader, обнови его командой looks.py install"
		_actor(entry)
		mine.append(entry.mesh)
	_objects(mine)
	_environment(style.get("env", {}))
	if not style.get("finish", {}).is_empty() or not keys.is_empty():
		_finish(style.get("finish", {}))
	return ""


func _extras(spec: Dictionary) -> void:
	_fps = float(spec.get("fps", 24))
	var list: Array = spec.get("lights", style.get("lights", []))
	if not list.is_empty():
		lamps = Lamps.new()
		problem = lamps.mount(list, stage, self)
	if problem == "" and spec.has("plates"):
		plates = Plates.new()
		problem = plates.mount(spec.plates, spec, self)
	if problem == "" and spec.has("crowd"):
		crowd = Crowd.new()
		problem = crowd.mount(spec.crowd, spec, self)
		if not style.is_empty():
			for c in crowd.crowds:
				_surface(c.material, _merge(style.surface, {"facet": 0, "painted": style.surface.get("painted", 0)}))
	if problem == "" and spec.has("captions"):
		var book: Variant = _read("res://" + spec.captions) if spec.captions is String else spec.captions
		if not book is Dictionary or not book.has("styles"):
			problem = "captions: нет собранного файла %s, сделай его captions.py bake" % str(spec.captions).left(80)
			return
		captions = Captions.new()
		stage.get_viewport().add_child(captions)
		problem = captions.mount(book, Vector2(stage.get_viewport().size), _folder())


func sample(t: float) -> void:
	if lamps:
		lamps.sample(t)
	if plates:
		plates.sample(t, stage.get_viewport().get_camera_3d(), Vector2(stage.get_viewport().size))
	if crowd:
		crowd.sample(t)
	if captions:
		captions.sample(t)
	if finish:
		finish.set_shader_parameter("frame_id", float(floori(t * _fps + .001) % 4096))
		for id in keys:
			finish.set_shader_parameter(id, Lamps.value(keys[id], t)[0])


# --- surfaces ----------------------------------------------------------------

func _actors() -> Array:
	var out := []
	for mesh: MeshInstance3D in stage.find_children("*", "MeshInstance3D", true, false):
		for i in mesh.get_surface_override_material_count():
			var m := mesh.get_surface_override_material(i) as ShaderMaterial
			if m and m.shader and "uniform sampler2D atlas" in m.shader.code and "vec3 sample_linear(" in m.shader.code:
				out.append({"mesh": mesh, "material": m})
	return out


static func _variant(code: String, defines: Array) -> Shader:
	var lines := code.split("\n")
	while lines.size() and lines[0].begins_with("#define "):
		lines.remove_at(0)
	var text := ""
	for d in defines:
		text += "#define %s\n" % d
	text += "\n".join(lines)
	if not _shaders.has(text):
		var s := Shader.new()
		s.code = text
		_shaders[text] = s
	return _shaders[text]


static func _vec(v: Variant) -> Variant:
	if v is String:
		var c := Color(v)
		return Vector3(c.r, c.g, c.b)
	if v is Array:
		return Vector3(v[0], v[1], v[2]) if v.size() == 3 else Vector2(v[0], v[1])
	return float(v)


func _surface(m: ShaderMaterial, values: Dictionary) -> void:
	for k in values:
		m.set_shader_parameter("look_" + k, _vec(values[k]))


## Keeps the material itself and all its parameters: speech, lip contact and hair go on working.
func _actor(entry: Dictionary) -> void:
	var m: ShaderMaterial = entry.material
	var source: bool = m.shader.code.begins_with("#define GDPSX_SOURCE") or style.get("skin", "") == "source"
	m.shader = _variant(m.shader.code, ["GDPSX_SOURCE", "GD_LOOK"] if source else ["GD_LOOK"])
	_surface(m, style.surface)
	var mm: Dictionary = style.get("texel_mm", {})
	var mesh: MeshInstance3D = entry.mesh
	var neck := -1000.0
	var skeleton := mesh.get_node_or_null(mesh.skeleton) as Skeleton3D
	if skeleton and skeleton.find_bone("Head") >= 0 and skeleton.find_bone("Neck") >= 0:
		neck = lerpf(skeleton.get_bone_global_rest(skeleton.find_bone("Neck")).origin.y,
			skeleton.get_bone_global_rest(skeleton.find_bone("Head")).origin.y, .15)
	m.set_shader_parameter("look_neck", neck)
	var atlas: Texture2D = m.get_shader_parameter("atlas")
	var cells := Vector2.ZERO
	if atlas and atlas.get_width() > 1:
		var d := _density(mesh.mesh, Vector2(atlas.get_size()), neck)
		cells = Vector2(float(mm.get("face", 0)) * d.x, float(mm.get("body", 0)) * d.y) * .001
	elif mm.get("face", 0) > 0 or mm.get("body", 0) > 0:
		notes.append("%s: цвет хранится в вершинах, атласа нет, размер текселя не действует" % entry.mesh.name)
	m.set_shader_parameter("look_cells", cells)
	m.set_shader_parameter("look_patch", float(mm.get("body", 0)) * .001)
	if style.surface.get("painted", 0) > 0:
		# Lamps of the set were balanced for lit skin. A painted actor takes light only from keyed lamps.
		mesh.layers = ACTOR_LAYER
		for lamp: Light3D in stage.find_children("*", "Light3D", true, false):
			lamp.light_cull_mask &= ~ACTOR_LAYER


## Atlas pixels per metre of the face and of the body: the median over triangles, for the body weighted by area.
## The face is the front of the head only. Hair and the back of the head are usually painted far coarser.
static func _density(mesh: Mesh, size: Vector2, neck: float) -> Vector2:
	if mesh.has_meta(DENSITY):
		return mesh.get_meta(DENSITY)
	var a := mesh.surface_get_arrays(0)
	var v: PackedVector3Array = a[Mesh.ARRAY_VERTEX]
	var uv: PackedVector2Array = a[Mesh.ARRAY_TEX_UV] if a[Mesh.ARRAY_TEX_UV] else PackedVector2Array()
	if uv.is_empty():
		return Vector2.ZERO
	var ix: PackedInt32Array = a[Mesh.ARRAY_INDEX] if a[Mesh.ARRAY_INDEX] else PackedInt32Array(range(v.size()))
	var bands := [[], []]
	for i in range(0, ix.size(), 3):
		var p := v[ix[i]]
		var normal := (v[ix[i + 2]] - p).cross(v[ix[i + 1]] - p)
		var solid := normal.length()
		if p.y > neck and (absf(p.x) > .07 or p.y > neck + .24 or normal.z < .4 * solid):
			continue
		var flat := absf(((uv[ix[i + 1]] - uv[ix[i]]) * size).cross((uv[ix[i + 2]] - uv[ix[i]]) * size))
		if solid > 1e-10 and flat > solid * 4e4: # below 0.2 px/mm the colour lives in vertices, not in the atlas
			bands[0 if p.y > neck else 1].append([sqrt(flat / solid), solid])
	var out := []
	for k in 2:
		var band: Array = bands[k]
		band.sort_custom(func(x, y): return x[0] < y[0])
		# The face counts triangles: eyes and lips are dense both in the mesh and in the atlas.
		if k == 0:
			out.append(band[band.size() / 2][0] if band.size() else 0.0)
			continue
		var half: float = band.reduce(func(s, x): return s + x[1], 0.0) * .5
		var mid := 0.0
		for x in band:
			half -= x[1]
			if half <= 0:
				mid = x[0]
				break
		out.append(mid)
	mesh.set_meta(DENSITY, Vector2(out[0], out[1]))
	return mesh.get_meta(DENSITY)


func _objects(actors: Array) -> void:
	var rule: Dictionary = style.get("objects", {})
	if rule.get("off", false):
		return
	var values := _merge(style.surface, rule)
	values.erase("off")
	values.erase("texture_texels")
	var made := {}
	var kept := 0
	for node: GeometryInstance3D in stage.find_children("*", "GeometryInstance3D", true, false):
		var mesh: Mesh = node.mesh if node is MeshInstance3D else node.multimesh.mesh if node is MultiMeshInstance3D and node.multimesh else null
		if mesh == null or node in actors or node.has_meta("look_keep"):
			continue
		var whole := node.material_override
		for i in (1 if whole else mesh.get_surface_count()):
			var old: Material = whole
			if old == null:
				old = node.get_active_material(i) if node is MeshInstance3D else mesh.surface_get_material(i)
			if old == null:
				old = StandardMaterial3D.new()
			if not _plain(old):
				kept += 1
				continue
			if not made.has(old):
				made[old] = _object(old, values, rule)
			if whole or not node is MeshInstance3D:
				node.material_override = made[old]
			else:
				node.set_surface_override_material(i, made[old])
	if kept:
		notes.append("%d материалов площадки оставлены как есть: прозрачные, неосвещённые или со своим шейдером" % kept)


static func _plain(m: Material) -> bool:
	return m is BaseMaterial3D and m.transparency == BaseMaterial3D.TRANSPARENCY_DISABLED \
		and m.shading_mode != BaseMaterial3D.SHADING_MODE_UNSHADED and not m.uv1_triplanar \
		and m.billboard_mode == BaseMaterial3D.BILLBOARD_DISABLED and m.next_pass == null


func _object(old: BaseMaterial3D, values: Dictionary, rule: Dictionary) -> ShaderMaterial:
	var m := ShaderMaterial.new()
	var sides := {BaseMaterial3D.CULL_BACK: "", BaseMaterial3D.CULL_FRONT: "cull_front, ", BaseMaterial3D.CULL_DISABLED: "cull_disabled, "}
	m.shader = OBJECT if sides[old.cull_mode] == "" else _variant(OBJECT.code.replace("render_mode ", "render_mode " + sides[old.cull_mode]), [])
	_surface(m, values)
	var size: float = style.get("texel_mm", {}).get("objects", 0)
	m.set_shader_parameter("tint", old.albedo_color)
	m.set_shader_parameter("vertex_tint", old.vertex_color_use_as_albedo)
	m.set_shader_parameter("uv_scale", Vector2(old.uv1_scale.x, old.uv1_scale.y))
	m.set_shader_parameter("uv_offset", Vector2(old.uv1_offset.x, old.uv1_offset.y))
	if old.emission_enabled:
		m.set_shader_parameter("glow", old.emission * old.emission_energy_multiplier)
	if old.albedo_texture:
		m.set_shader_parameter("tex", old.albedo_texture)
		m.set_shader_parameter("has_tex", true)
		# The physical size of a texture pixel is unknown here. Cap the density instead: 128 texels across.
		var cap: float = rule.get("texture_texels", 128.0)
		m.set_shader_parameter("look_cells", Vector2.ONE * (maxf(1, old.albedo_texture.get_width() / cap) if size > 0 else 0.0))
	m.set_shader_parameter("look_patch", size * .001)
	m.set_shader_parameter("look_seed", float(hash(old.albedo_color.to_html()) % 97))
	return m


func _environment(e: Dictionary) -> void:
	if e.is_empty():
		return
	var found := stage.find_children("*", "WorldEnvironment", true, false)
	var world: WorldEnvironment = found[0] if found.size() else null
	if world == null:
		world = WorldEnvironment.new()
		world.environment = Environment.new()
		add_child(world)
	var env := world.environment.duplicate() as Environment
	world.environment = env
	if e.has("ambient_color"):
		env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
		env.ambient_light_color = Color(e.ambient_color)
	if e.has("ambient_energy"):
		env.ambient_light_energy = e.ambient_energy
	if e.has("background"):
		env.background_mode = Environment.BG_COLOR
		env.background_color = Color(e.background)
	var strongest: Light3D
	for lamp: Light3D in stage.find_children("*", "Light3D", true, false):
		lamp.light_energy *= e.get("stage_light", 1.0)
		if strongest == null or lamp.light_energy > strongest.light_energy:
			strongest = lamp
	if strongest and e.has("sun_color"):
		strongest.light_color = strongest.light_color * Color(e.sun_color)


func _finish(values: Dictionary) -> void:
	var layer := CanvasLayer.new()
	layer.layer = 9
	stage.get_viewport().add_child(layer)
	var rect := ColorRect.new()
	rect.size = stage.get_viewport().size
	rect.mouse_filter = Control.MOUSE_FILTER_IGNORE
	finish = ShaderMaterial.new()
	finish.shader = FINISH
	for k in values:
		finish.set_shader_parameter(k, _vec(values[k]))
	rect.material = finish
	layer.add_child(rect)
