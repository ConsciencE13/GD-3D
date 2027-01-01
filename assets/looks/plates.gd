extends RefCounted
## Painted layers at different depths (2.5D). A layer stands still in the world, so a moving camera
## gives true parallax. Its size comes from the shot camera: scale 1 fills the frame at any depth.

const PLATE := preload("plate.gdshader")
var rows := []
var shots := []
var _length := INF


func mount(list: Array, spec: Dictionary, holder: Node) -> String:
	shots = spec.get("shots", [])
	var order := list.duplicate()
	order.sort_custom(func(a, b): return a.depth > b.depth)
	for i in order.size():
		var row: Dictionary = order[i]
		var path: String = "res://" + row.file
		var image := Image.new()
		var bytes := FileAccess.get_file_as_bytes(path)
		var err := ERR_FILE_NOT_FOUND
		if not bytes.is_empty():
			err = image.load_png_from_buffer(bytes) if path.get_extension().to_lower() == "png" else image.load_jpg_from_buffer(bytes)
		if err != OK:
			return "plates.%s: картинка не читается: %s" % [row.id, path]
		if not row.has("camera") and (shots.is_empty() or not shots[0].has("eye")):
			return "plates.%s: в дубле нет камер планов, задай camera: {eye, aim, fov}" % row.id
		if image.detect_alpha() != Image.ALPHA_NONE:
			image.convert(Image.FORMAT_RGBA8)
			image.fix_alpha_edges()
		image.generate_mipmaps()
		var texture := ImageTexture.create_from_image(image)
		var node := MeshInstance3D.new()
		node.name = "Plate_" + row.id
		node.mesh = QuadMesh.new()
		node.mesh.size = Vector2.ONE
		node.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
		node.extra_cull_margin = 1000
		var m := ShaderMaterial.new()
		m.shader = PLATE
		# Far layers are drawn first. Actors are opaque and stay correct through the depth buffer.
		m.render_priority = -100 + mini(i, 90)
		m.set_shader_parameter("tex", texture)
		m.set_shader_parameter("tex_near", texture)
		m.set_shader_parameter("nearest", row.get("nearest", false))
		var haze: Variant = row.get("haze", 0.0)
		var air: Dictionary = spec.get("air", {})
		if not row.has("haze") and not air.is_empty():
			haze = 1.0 - exp(-maxf(0, row.depth - air.get("from", 0)) * air.density)
		m.set_shader_parameter("haze", haze)
		var mist := Color(row.get("haze_color", air.get("color", "#b8cbe0")))
		m.set_shader_parameter("haze_color", Vector3(mist.r, mist.g, mist.b))
		var tint := Color(row.get("tint", "#ffffff"))
		m.set_shader_parameter("tint", Vector3(tint.r, tint.g, tint.b))
		m.set_shader_parameter("blur", float(row.get("blur", 0)))
		node.material_override = m
		holder.add_child(node)
		rows.append({"row": row, "node": node, "material": m, "aspect": float(image.get_width()) / image.get_height()})
	return ""


static func _pose(c: Dictionary) -> Transform3D:
	var eye := Vector3(c.eye[0], c.eye[1], c.eye[2])
	var way := Vector3(c.aim[0], c.aim[1], c.aim[2]) - eye
	var up := Vector3.FORWARD if absf(way.normalized().y) > .99999 else Vector3.UP
	return Transform3D(Basis.looking_at(way, up) * Basis(Vector3.BACK, deg_to_rad(c.get("roll", 0))), eye)


func sample(t: float, camera: Camera3D, frame: Vector2) -> void:
	var shot := 0
	while shot + 1 < shots.size() and shots[shot + 1].has("at") and shots[shot + 1].at <= t:
		shot += 1
	for item in rows:
		var row: Dictionary = item.row
		var node: MeshInstance3D = item.node
		node.visible = (not row.has("shots") or shot in row.shots.map(func(n): return int(n))) \
			and t + .00001 >= row.get("in", 0) and t + .00001 < row.get("out", INF)
		if not node.visible:
			continue
		var base: Dictionary = row.get("camera", shots[shot] if shot < shots.size() else {})
		var since: float = t - maxf(row.get("in", 0), 0.0 if row.has("camera") else float(base.get("at", 0)))
		var tall: float = base.ortho if base.has("ortho") else 2 * row.depth * tan(deg_to_rad(base.fov) * .5)
		var wide := tall * frame.x / frame.y
		var h := tall * float(row.get("scale", 1))
		if row.get("fit", "height") == "cover":
			h *= maxf(1, frame.x / frame.y / item.aspect)
		var at: Array = row.get("at", [.5, .5])
		var drift: Array = row.get("drift", [0, 0])
		var sway: Dictionary = row.get("sway", {})
		var swing: float = sin(TAU * (t / sway.period + sway.get("phase", 0))) if not sway.is_empty() else 0.0
		var spot := Vector2(at[0] + drift[0] * since + swing * sway.get("x", 0), at[1] + drift[1] * since + swing * sway.get("y", 0))
		var pose := _pose(base)
		var p: float = row.get("parallax", 1.0)
		if p != 1:
			# 0 is glued to the lens, 1 stands in the world, above 1 exaggerates the shift.
			var now := camera.global_transform
			pose = Transform3D(Basis(now.basis.get_rotation_quaternion().slerp(pose.basis.get_rotation_quaternion(), minf(p, 1))),
				now.origin.lerp(pose.origin, p))
		var tilt := deg_to_rad(float(row.get("turn", 0)) + swing * sway.get("turn", 0))
		var local := Transform3D(Basis(Vector3.BACK, tilt) * Basis.from_scale(Vector3(h * item.aspect * (-1 if row.get("flip", false) else 1), h, 1)),
			Vector3((spot.x - .5) * wide, (.5 - spot.y) * tall, -row.depth))
		node.global_transform = pose * local
		item.material.set_shader_parameter("opacity", float(row.get("opacity", 1)))
