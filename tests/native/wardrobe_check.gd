extends SceneTree

const Surface := preload("res://skin.gd")
const BASE := "res://cast/relay/"
const CLIPS := [&"Stand", &"Walk_In_Place", &"Head_Turn", &"Hand_Signal", &"Jump_Roll"]

func _initialize() -> void:
	run.call_deferred()

func fail(message: String) -> void:
	push_error(message)
	quit(2)

func snapshot_pose(skeleton: Skeleton3D) -> Array[Transform3D]:
	var joints: Array[Transform3D] = []
	for i in skeleton.get_bone_count():
		joints.append(skeleton.get_bone_pose(i))
	return joints

func edge_keys(edges: Dictionary, triangles: PackedInt32Array, welded: PackedInt32Array) -> void:
	for i in range(0, triangles.size(), 3):
		for j in 3:
			var a := welded[triangles[i + j]]
			var b := welded[triangles[i + (j + 1) % 3]]
			if a != b:
				var edge := Vector2i(mini(a, b), maxi(a, b))
				edges[edge] = edges.get(edge, 0) + 1

func edge_stats(edges: Dictionary) -> Dictionary:
	var boundary := 0
	var nonmanifold := 0
	for incidence in edges.values():
		boundary += int(incidence == 1)
		nonmanifold += int(incidence > 2)
	return {"boundary": boundary, "nonmanifold": nonmanifold}

func run() -> void:
	var original := (load(BASE + "actor.tscn") as PackedScene).instantiate() as Node3D
	var wardrobe := (load(BASE + "wardrobe.tscn") as PackedScene).instantiate() as Node3D
	root.add_child(original)
	root.add_child(wardrobe)
	var master := original.get_node("Skeleton3D") as Skeleton3D
	var rig := wardrobe.get_node("Skeleton3D") as Skeleton3D
	var body := master.get_node("Body") as MeshInstance3D
	var player := wardrobe.get_node("AnimationPlayer") as AnimationPlayer
	var source_player := original.get_node("AnimationPlayer") as AnimationPlayer
	if not wardrobe.is_node_ready() or rig.get_bone_count() != 32 or player.get_animation_list().size() != 5:
		return fail("Wardrobe is not ready or rig/clip count differs")
	for i in 32:
		if rig.get_bone_name(i) != master.get_bone_name(i) or rig.get_bone_parent(i) != master.get_bone_parent(i) or rig.get_bone_rest(i) != master.get_bone_rest(i):
			return fail("Rest or hierarchy mismatch at index %d" % i)
	var arrays := body.mesh.surface_get_arrays(0)
	var indices: PackedInt32Array = arrays[Mesh.ARRAY_INDEX]
	var welded := PackedInt32Array()
	var vertices := {}
	for p: Vector3 in arrays[Mesh.ARRAY_VERTEX]:
		var key := Vector3i((p * 100000.).round())
		if not vertices.has(key):
			vertices[key] = vertices.size()
		welded.append(vertices[key])
	var expected_edges := {}
	edge_keys(expected_edges, indices, welded)
	var sections := {}
	var section_edges := {}
	var total := 0
	var weight_error := 0.0
	var base_shapes := body.mesh.surface_get_blend_shape_arrays(0)
	for node in rig.get_children():
		var part := node as MeshInstance3D
		if part == null or part.skin != body.skin or part.get_node(part.skeleton) != rig or not part.visible or not part.has_meta("psx_colors"):
			return fail("Missing skin, default visibility or runtime color capture at %s" % node.name)
		var material := part.get_surface_override_material(0) as ShaderMaterial
		if material == null or material.get_shader_parameter("atlas") == null or not material.get_shader_parameter("use_float_colors"):
			return fail("Ready did not set up the runtime source fill at %s" % node.name)
		var section := str(node.get_meta("section", ""))
		if section.is_empty() or str(node.get_meta("label_ru", "")).is_empty():
			return fail("Missing section or label")
		sections[section] = sections.get(section, 0) + 1
		if not section_edges.has(section):
			section_edges[section] = {}
		var geometry := part.mesh.surface_get_arrays(0)
		var map: PackedInt32Array = part.mesh.get_meta("source_ids")
		var local: PackedInt32Array = geometry[Mesh.ARRAY_INDEX]
		var rejoined := PackedInt32Array()
		for v in local:
			var src := map[v]
			if total >= indices.size() or src != indices[total]:
				return fail("Triangle coverage changed at %s" % node.name)
			total += 1
			rejoined.append(src)
		edge_keys(section_edges[section], rejoined, welded)
		for i in map.size():
			for channel in [Mesh.ARRAY_VERTEX, Mesh.ARRAY_TEX_UV]:
				if geometry[channel][i] != arrays[channel][map[i]]:
					return fail("Split data differs for %s channel %d" % [node.name, channel])
			for slot in 4:
				if geometry[Mesh.ARRAY_BONES][4 * i + slot] != arrays[Mesh.ARRAY_BONES][4 * map[i] + slot]:
					return fail("Split weight target changed at %s" % node.name)
				weight_error = maxf(weight_error, absf(geometry[Mesh.ARRAY_WEIGHTS][4 * i + slot] - arrays[Mesh.ARRAY_WEIGHTS][4 * map[i] + slot]))
		var part_shapes := part.mesh.surface_get_blend_shape_arrays(0)
		if part_shapes.size() != 12 or part.get_blend_shape_count() != 12:
			return fail("Expected 12 shape slots per piece")
		for morph in part_shapes.size():
			var key: StringName = part.mesh.get_blend_shape_name(morph)
			if key != body.mesh.get_blend_shape_name(morph) or not is_equal_approx(part.get_blend_shape_value(morph), body.get_blend_shape_value(morph)):
				return fail("Profile application differs at %s" % node.name)
			for i in map.size():
				if not part_shapes[morph][Mesh.ARRAY_VERTEX][i].is_equal_approx(base_shapes[morph][Mesh.ARRAY_VERTEX][map[i]]):
					return fail("Shape target differs at %s" % node.name)
	if total != indices.size() or weight_error > .00002:
		return fail("Split indices or weights out of bounds")
	var same := snapshot_pose(rig)
	for section in sections:
		wardrobe.call("show_section", section, false)
		for node in rig.get_children():
			if node.visible == (node.get_meta("section") == section):
				return fail("Visibility leaked into another section")
		wardrobe.call("show_section", section, true)
		if snapshot_pose(rig) != same:
			return fail("Visibility switch changed rest pose")
	var evaluated := {}
	for name in CLIPS:
		if not player.has_animation(name) or player.get_animation(name) != source_player.get_animation(name):
			return fail("Missing or independent animation resource %s" % name)
		player.play(name)
		source_player.play(name)
		player.advance(0.)
		source_player.advance(0.)
		var length := player.get_animation(name).length
		for proportion in [0., .25, .5, .75, .99]:
			player.seek(length * proportion, true)
			source_player.seek(length * proportion, true)
			var states := snapshot_pose(rig)
			if states != snapshot_pose(master):
				return fail("Pose differs in %s at %f" % [name, length * proportion])
			for joint in states:
				if not joint.is_finite():
					return fail("Nonfinite bone pose")
		evaluated[name] = 5
	Surface.apply(wardrobe, "cinema")
	var face := wardrobe.get_meta("psx_skin") as ShaderMaterial
	if face != (rig.get_node("face") as MeshInstance3D).get_surface_override_material(0):
		return fail("Speech does not target only the face")
	var speech := {}
	for row in [["round", .9, -.7], ["wide", .75, .7], ["open", .9, 0.], ["closed", 0., 0.]]:
		wardrobe.call("speak", row[1], row[2])
		var amount: float = face.get_shader_parameter("speech")
		var shape: float = face.get_shader_parameter("lip_shape")
		if not is_equal_approx(amount, row[1]) or not is_equal_approx(shape, row[2]) or not face.get_shader_parameter("relay_bite"):
			return fail("Speech state did not arrive in face shader: %s" % row[0])
		for part in rig.get_children():
			var layer: ShaderMaterial = part.get_surface_override_material(0)
			var other: Variant = layer.get_shader_parameter("speech")
			if layer != face and other != null and float(other) != 0.:
				return fail("Speech leaked to %s" % part.name)
		speech[row[0]] = [amount, shape]
	var edges := {"all": edge_stats(expected_edges)}
	for section in section_edges:
		edges[section] = edge_stats(section_edges[section])
	print("WARDROBE_OK ", JSON.stringify({"pieces": rig.get_child_count(), "sections": sections,
		"triangles": total / 3, "weight_error": weight_error, "sampled": evaluated, "speech": speech,
		"edges": edges, "weld_m": .00001}))
	original.free()
	wardrobe.free()
	quit(0)
