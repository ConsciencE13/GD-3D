extends SceneTree
## Read native Godot assets without instantiating the actor or changing the project.
## godot --headless --path PROJECT --script ABSOLUTE_PATH/export_preview.gd -- ID EMPTY_DIR
const Profile := preload("res://native/profile.gd")

func _initialize() -> void:
	export_preview.call_deferred()

func fail(message: String) -> void:
	push_error(message)
	quit(2)

func save_bytes(path: String, bytes: PackedByteArray) -> bool:
	if bytes.is_empty() or FileAccess.file_exists(path):
		return false
	var file := FileAccess.open(path, FileAccess.WRITE)
	if file == null:
		return false
	file.store_buffer(bytes)
	file.flush()
	var err := file.get_error()
	file.close()
	return err == OK and FileAccess.get_file_as_bytes(path) == bytes

func export_preview() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() != 2 or RegEx.create_from_string("^[a-z][a-z0-9_-]{0,55}$").search(args[0]) == null:
		return fail("Expected actor ID and an absolute path to an empty output directory")
	var folder := args[1].replace("\\", "/")
	if not folder.is_absolute_path() or folder.contains("://"):
		return fail("Expected an absolute filesystem path")
	var output := DirAccess.open(folder)
	if output == null:
		return fail("Cannot open " + folder)
	output.include_hidden = true
	if not output.get_files().is_empty() or not output.get_directories().is_empty():
		return fail("Output directory is not empty: " + folder)

	var base := "res://cast/" + args[0] + "/"
	var profile := load(base + "profile.tres") as Profile
	var mesh := load(base + "mesh.res") as ArrayMesh
	if profile == null or mesh == null or mesh.get_surface_count() != 1:
		return fail("Missing native profile or single-surface ArrayMesh: " + base)
	if mesh.surface_get_primitive_type(0) != Mesh.PRIMITIVE_TRIANGLES:
		return fail("Expected a triangle mesh")
	var material := mesh.surface_get_material(0) as BaseMaterial3D
	if material == null or material.albedo_texture == null:
		return fail("Missing atlas")
	var image := material.albedo_texture.get_image()
	if image == null or image.is_empty():
		return fail("Unreadable atlas")
	var arrays := mesh.surface_get_arrays(0)
	var positions: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
	var normals: PackedVector3Array = arrays[Mesh.ARRAY_NORMAL]
	var uv: PackedVector2Array = arrays[Mesh.ARRAY_TEX_UV]
	var indices: PackedInt32Array = arrays[Mesh.ARRAY_INDEX]
	var size := positions.size()
	var boundary := int(mesh.get_meta("head_start", 0))
	var scale := float(mesh.get_meta("scale_factor", 0.0))
	if boundary <= 0 or boundary >= size or not is_finite(scale) or scale <= 0:
		return fail("Invalid head boundary or scale")
	if indices.is_empty() or indices.size() % 3 != 0:
		return fail("Expected indexed triangles")
	for index in indices:
		if index < 0 or index >= size:
			return fail("Index out of bounds")

	# Match skin.gd's material tags and original float RGB, before COLOR's
	# per-channel 8-bit quantisation. The alpha slot is not transparency.
	var original: PackedColorArray = mesh.get_meta("linear_colors", PackedColorArray())
	if original.size() != size or normals.size() != size or uv.size() != size:
		return fail("Invalid per-vertex array length")
	var colors := original.duplicate()
	for i in size:
		if not positions[i].is_finite() or not normals[i].is_finite() or not uv[i].is_finite():
			return fail("Nonfinite vertex data")
		var c := colors[i]
		if not Vector3(c.r, c.g, c.b).is_finite():
			return fail("Nonfinite vertex color")
		colors[i].a = 0.0 if i < boundary else 1.0
	var last := 0
	for span in mesh.get_meta("hair_ranges", []):
		if span.size() != 2 or int(span[0]) < last or int(span[0]) >= int(span[1]) or int(span[1]) > boundary:
			return fail("Invalid hair range")
		last = int(span[1])
		for i in range(int(span[0]), last):
			colors[i].a = 0.5
	if mesh.get_meta("pendant", false):
		if last == 0 or last == boundary:
			return fail("Missing pendant range")
		for i in range(last, boundary):
			colors[i].a = 0.75

	# sculpt.gd stores NORMALIZED targets as absolute vertex positions.
	# WebGL uses base + sum(delta * signed_profile_percent / 100).
	var shapes := mesh.surface_get_blend_shape_arrays(0)
	if Profile.KEYS.size() != 12 or shapes.size() != Profile.KEYS.size():
		return fail("Expected all twelve native blend shapes")
	var normalized := mesh.blend_shape_mode == Mesh.BLEND_SHAPE_MODE_NORMALIZED
	var deltas := PackedVector3Array()
	deltas.resize(size * shapes.size())
	for k in shapes.size():
		var key: String = Profile.KEYS[k]
		var target: PackedVector3Array = shapes[k][Mesh.ARRAY_VERTEX]
		if mesh.get_blend_shape_name(k) != key or target.size() != size:
			return fail("Unexpected shape order or vertex count for " + key)
		var face: bool = key in Profile.FACE
		var changed := false
		for i in size:
			var d := target[i] - positions[i] if normalized else target[i]
			if not d.is_finite() or (d != Vector3.ZERO and face != (i >= boundary)):
				return fail("Invalid displacement or incorrect shape mode for " + key)
			if normalized and positions[i].distance_to(target[i] - d) > 0.000001:
				return fail("Cannot recover rest position for " + key)
			changed = changed or d != Vector3.ZERO
			deltas[k * size + i] = d
		if not changed:
			return fail("Empty shape: " + key)
	var meta := {"keys": Profile.KEYS, "values": profile.values(), "scale_factor": scale,
		"vertices": size, "indices": indices.size()}
	if mesh.has_meta("parts"):
		meta["parts"] = mesh.get_meta("parts")
	# Keep the Godot winding and UV convention. Valid indices are nonnegative,
	# so their 32-bit representation can be read directly as Uint32Array.
	var files := {"positions.bin": positions.to_byte_array(), "uv.bin": uv.to_byte_array(),
		"colors.bin": colors.to_byte_array(), "normals.bin": normals.to_byte_array(),
		"indices.bin": indices.to_byte_array(), "shapes.bin": deltas.to_byte_array(),
		"atlas.png": image.save_png_to_buffer(),
		"meta.json": JSON.stringify(meta, "", false, true).to_utf8_buffer()}
	if files["positions.bin"].size() != size * 12 or files["uv.bin"].size() != size * 8:
		return fail("Preview requires a float32 build of Godot")
	for name in files:
		if not save_bytes(folder.path_join(name), files[name]):
			return fail("Could not write and verify " + name)
	print("PREVIEW_OK ", JSON.stringify(meta))
	quit(0)
