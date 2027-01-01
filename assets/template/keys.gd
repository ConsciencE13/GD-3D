extends RefCounted
## Recover RIG-32 walk channels before the AnimationTree caches the library.
## The importer's uniform time grid misses the original foot-contact keys.

const WIDTH := {"SCALAR": 1, "VEC3": 3, "VEC4": 4}


static func _entry(items: Array, index: int) -> Dictionary:
	return items[index] if index >= 0 and index < items.size() else {}


static func _floats(doc: Dictionary, bytes: PackedByteArray, index: int, kind: String) -> PackedFloat32Array:
	# The generator writes tightly packed FLOAT accessors in one embedded buffer.
	var a := _entry(doc.accessors, index)
	if a.get("componentType") != 5126 or a.get("type") != kind or a.has("sparse") or a.get("normalized", false):
		return PackedFloat32Array()
	var view := _entry(doc.bufferViews, int(a.get("bufferView", -1)))
	var stride := 4 * int(WIDTH[kind])
	if view.get("buffer") != 0 or view.get("byteStride", stride) != stride:
		return PackedFloat32Array()
	var base := int(view.get("byteOffset", 0))
	var offset := int(a.get("byteOffset", 0))
	var size := int(a.get("count", 0)) * stride
	if base < 0 or offset < 0 or size < 2 * stride or offset + size > int(view.get("byteLength", 0)):
		return PackedFloat32Array()
	var start := base + offset
	if start % 4 != 0 or start + size > bytes.size():
		return PackedFloat32Array()
	return bytes.slice(start, start + size).to_float32_array()


static func restore_walk(state: GLTFState, player: AnimationPlayer, skeleton: Skeleton3D) -> String:
	var doc := state.json
	var walk := {}
	for clip in doc.get("animations", []):
		if clip.get("name") == "Walk_In_Place":
			walk = clip
	if not walk.has("channels") or not walk.has("samplers") or state.buffers.size() != 1:
		return "Expected an embedded Walk_In_Place clip"
	var anim := player.get_animation(&"Walk_In_Place")
	var path := player.get_node(player.root_node).get_path_to(skeleton)
	var bytes: PackedByteArray = state.buffers[0]
	var tracks := {}
	for channel in walk.channels:
		var target: Dictionary = channel.get("target", {})
		var node := _entry(doc.nodes, int(target.get("node", -1)))
		var sampler := _entry(walk.samplers, int(channel.get("sampler", -1)))
		if not node.has("name") or sampler.is_empty():
			return "Invalid walk target or sampler"
		if not target.get("path") in ["rotation", "translation"] or sampler.get("interpolation", "LINEAR") != "LINEAR":
			return "Expected LINEAR walk rotations and translations"
		var rotation: bool = target.path == "rotation"
		var type := Animation.TYPE_ROTATION_3D if rotation else Animation.TYPE_POSITION_3D
		var bone := NodePath("%s:%s" % [path, node.name])
		var track := anim.find_track(bone, type)
		if track < 0 or tracks.has(track):
			return "Missing or duplicate walk track for %s" % bone
		var times := _floats(doc, bytes, int(sampler.get("input", -1)), "SCALAR")
		var kind := "VEC4" if rotation else "VEC3"
		var values := _floats(doc, bytes, int(sampler.get("output", -1)), kind)
		var width := int(WIDTH[kind])
		if times.is_empty() or values.size() != times.size() * width or times[0] != 0.0 or times[-1] != anim.length:
			return "Invalid walk accessors for %s" % bone
		var keys := []
		for i in times.size():
			if not is_finite(times[i]) or (i > 0 and times[i] <= times[i - 1]):
				return "Invalid walk times for %s" % bone
			var k := i * width
			if rotation:
				var q := Quaternion(values[k], values[k + 1], values[k + 2], values[k + 3])
				if not q.is_finite() or absf(q.length() - 1.0) > 0.00001:
					return "Invalid walk rotation for %s" % bone
				keys.append(q)
			else:
				var v := Vector3(values[k], values[k + 1], values[k + 2])
				if not v.is_finite():
					return "Invalid walk translation for %s" % bone
				keys.append(v)
		tracks[track] = {"times": times, "values": keys}

	# Validate the entire replacement first. Keep imported paths, track order and flags.
	if tracks.is_empty() or tracks.size() != anim.get_track_count():
		return "Incomplete Walk_In_Place clip"
	for index in tracks:
		var data: Dictionary = tracks[index]
		for i in range(anim.track_get_key_count(index) - 1, -1, -1):
			anim.track_remove_key(index, i)
		anim.track_set_interpolation_type(index, Animation.INTERPOLATION_LINEAR)
		for i in data.times.size():
			anim.track_insert_key(index, data.times[i], data.values[i])
	return ""
