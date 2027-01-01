extends RefCounted
## Lamps with keys on absolute time: headlights, traffic light, dome lamp, hazard lights, photo flash.

var rows := []


static func value(keys: Array, t: float, mode := "linear") -> Array:
	var j := 0
	while j + 1 < keys.size() and t + .00001 >= keys[j + 1][0]:
		j += 1
	var a: Array = keys[j]
	if mode == "step" or j + 1 == keys.size() or t <= a[0]:
		return a.slice(1)
	var b: Array = keys[j + 1]
	var w := clampf((t - a[0]) / (b[0] - a[0]), 0, 1)
	if mode == "smooth":
		w = smoothstep(0.0, 1.0, w)
	var out := []
	for i in range(1, a.size()):
		out.append(Color(a[i]).lerp(Color(b[i]), w) if a[i] is String else lerpf(a[i], b[i], w))
	return out


## Extra brightness on top of the keys: single flashes and a periodic blinker.
static func burst(row: Dictionary, t: float) -> float:
	var sum := 0.0
	for p: Dictionary in row.get("pulses", []):
		var rise: float = maxf(.0001, p.get("rise", .02))
		var d: float = t + .00001 - p.at
		if d >= 0 and d < rise:
			sum += p.peak * d / rise
		elif d >= rise:
			sum += p.peak * exp(-(d - rise) / maxf(.0001, p.get("fall", .12) / 3.0))
	if row.has("blink"):
		var b: Dictionary = row.blink
		if t + .00001 >= b.get("from", 0) and t < b.get("to", INF):
			sum += b.peak if fposmod(t + .00001 - b.get("from", 0), b.period) < b.period * b.get("duty", .5) else 0.0
	return sum


static func _v(a: Array) -> Vector3:
	return Vector3(a[0], a[1], a[2])


func mount(list: Array, stage: Node3D, holder: Node) -> String:
	for row: Dictionary in list:
		var lamp: Light3D
		if row.has("node"):
			lamp = _find(stage, row.node) as Light3D
			if lamp == null:
				return "lights.%s: в площадке нет лампы «%s»" % [row.id, row.node]
		else:
			match row.get("kind", "omni"):
				"spot": lamp = SpotLight3D.new()
				"sun": lamp = DirectionalLight3D.new()
				_: lamp = OmniLight3D.new()
			lamp.name = "Lamp_" + row.id
			lamp.light_specular = row.get("specular", 1.0)
			lamp.shadow_enabled = row.get("shadow", false)
			lamp.shadow_bias = .03
			if lamp is OmniLight3D:
				lamp.omni_range = row.get("range", 4.0)
				lamp.omni_attenuation = row.get("falloff", 1.0)
			elif lamp is SpotLight3D:
				lamp.spot_range = row.get("range", 12.0)
				lamp.spot_angle = row.get("angle", 28.0)
				lamp.spot_attenuation = row.get("falloff", 1.0)
			else:
				lamp.directional_shadow_max_distance = row.get("range", 12.0)
			holder.add_child(lamp)
		var lens: GeometryInstance3D
		if row.has("lens"):
			lens = _find(stage, row.lens) as GeometryInstance3D
			if lens == null:
				return "lights.%s: в площадке нет стекла лампы «%s»" % [row.id, row.lens]
			_own_lens(lens)
		rows.append({"row": row, "lamp": lamp, "lens": lens})
	return ""


static func _find(stage: Node3D, id: String) -> Node:
	var node := stage.get_node_or_null(id)
	return node if node else stage.find_child(id.get_file(), true, false)


## The glowing glass needs a material of its own, or all lamps sharing it would light up together.
func _own_lens(lens: GeometryInstance3D) -> void:
	var m := lens.material_override
	if m == null and lens is MeshInstance3D:
		m = lens.get_active_material(0)
	lens.material_override = m.duplicate() if m else StandardMaterial3D.new()


static func _keys(row: Dictionary, id: String, fallback: Variant) -> Array:
	var v: Variant = row.get(id, fallback)
	if v is Array and not v.is_empty() and v[0] is Array:
		return v
	return [[0.0] + (v if v is Array else [v])]


func sample(t: float) -> void:
	for item in rows:
		var row: Dictionary = item.row
		var mode: String = row.get("ease", "linear")
		var lamp: Light3D = item.lamp
		var power: float = value(_keys(row, "energy", 1.0), t, mode)[0] + burst(row, t)
		var tint := Color(value(_keys(row, "color", "#ffffff"), t, mode)[0])
		lamp.light_energy = maxf(0, power)
		lamp.visible = power > .0005
		lamp.light_color = tint
		if row.has("pos"):
			lamp.position = _v(value(_keys(row, "pos", null), t, mode))
		if row.has("aim"):
			var aim := _v(value(_keys(row, "aim", null), t, mode))
			var from := lamp.position if row.has("pos") else Vector3.ZERO
			var way := aim - from
			lamp.basis = Basis.looking_at(way, Vector3.FORWARD if absf(way.normalized().y) > .999 else Vector3.UP)
		if item.lens:
			var glow := clampf(power / maxf(.001, row.get("lens_full", 1.0)), 0, 1)
			var m: Material = item.lens.material_override
			if m is ShaderMaterial:
				m.set_shader_parameter("glow", tint * glow)
			else:
				m.emission_enabled = true
				m.emission = tint
				m.emission_energy_multiplier = glow
