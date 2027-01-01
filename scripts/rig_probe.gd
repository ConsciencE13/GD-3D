extends SceneTree
## Companion to audit_rig.py. Use the same setup and manual AnimationTree as the stage.

const Rig := preload("res://rig.gd")
const MODELS := ["mira", "beach_girl", "patrol", "relay", "vibeman"]
const SAMPLES := {"Stand": 49, "Walk_In_Place": 1025, "Head_Turn": 49, "Hand_Signal": 49, "Jump_Roll": 433}
const INTERVAL := 4.0 # Longer than each clip. No looping, fading or additional gestures.


func _initialize() -> void:
	call_deferred("_check_all")


func _check_all() -> void:
	var version := Engine.get_version_info()
	var events := []
	for clip in SAMPLES:
		events.append({"clip": clip, "at": INTERVAL * events.size(), "loop": false})
	for id in MODELS:
		var path := "res://" + str(id) + ".glb"
		var rig := Rig.new()
		root.add_child(rig)
		var err := rig.setup(path, {"clips": events})
		if not err.is_empty():
			push_error(err)
			rig.free()
			quit(1)
			return
		var data := inspect(rig, str(id))
		rig.free()
		if data.is_empty():
			push_error("%s: expected one skinned mesh, one Skeleton3D and one AnimationPlayer" % id)
			quit(1)
			return
		data["godot"] = version.string
		data["fps"] = Rig.IMPORT_FPS
		data["sha256"] = FileAccess.get_sha256(path)
		var output := FileAccess.open("res://" + str(id) + ".json", FileAccess.WRITE)
		output.store_string(JSON.stringify(data, "", true, true))
		output.close()
		print("%s: %d joints, %d binds, %d vertices, %d indices" %
			[id, data.bones.size(), data.binds.size(), data.vertices, data.indices])
	print("RIG_AUDIT_OK")
	quit(0)


func matrix(t: Transform3D) -> Array:
	var b := t.basis
	return [b.x.x, b.y.x, b.z.x, t.origin.x, b.x.y, b.y.y, b.z.y, t.origin.y, b.x.z, b.y.z, b.z.z, t.origin.z]


func walk_keys(anim: Animation) -> Dictionary:
	var result := {}
	for track in anim.get_track_count():
		var rotation := anim.track_get_type(track) == Animation.TYPE_ROTATION_3D
		if anim.track_get_interpolation_type(track) != Animation.INTERPOLATION_LINEAR:
			return {}
		var name := str(anim.track_get_path(track).get_subname(0))
		var label := name + ("/rotation" if rotation else "/translation")
		var keys := []
		for i in anim.track_get_key_count(track):
			var v = anim.track_get_key_value(track, i)
			var key := [anim.track_get_key_time(track, i), v.x, v.y, v.z]
			if rotation:
				key.append(v.w)
			keys.append(key)
		result[label] = keys
	return result


func inspect(rig: Rig, id: String) -> Dictionary:
	var scene := rig.model
	var meshes := scene.find_children("*", "MeshInstance3D", true, false)
	var skeletons := scene.find_children("*", "Skeleton3D", true, false)
	var players := scene.find_children("*", "AnimationPlayer", true, false)
	if meshes.size() != 1 or skeletons.size() != 1 or players.size() != 1:
		return {}
	var mesh: MeshInstance3D = meshes[0]
	var skeleton: Skeleton3D = skeletons[0]
	var anim: AnimationPlayer = players[0]
	var skin := mesh.skin
	if not skin or mesh.get_node_or_null(mesh.skeleton) != skeleton or mesh.mesh.get_surface_count() != 1:
		return {}
	var arrays := mesh.mesh.surface_get_arrays(0)
	var points: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
	var uv: PackedVector2Array = arrays[Mesh.ARRAY_TEX_UV]
	var ids: PackedInt32Array = arrays[Mesh.ARRAY_BONES]
	var weights: PackedFloat32Array = arrays[Mesh.ARRAY_WEIGHTS]
	var triangles: PackedInt32Array = arrays[Mesh.ARRAY_INDEX]
	var data := {
		"bones": [], "binds": [], "clips": [],
		"skeleton_global": matrix(skeleton.global_transform),
		"mesh_global": matrix(mesh.global_transform),
		"vertices": points.size(), "indices": triangles.size(), "slots": ids.size(),
		"format": mesh.mesh.surface_get_format(0), "primitive": mesh.mesh.surface_get_primitive_type(0),
		"animations": Array(anim.get_animation_list()),
		"walk_keys": walk_keys(anim.get_animation(&"Walk_In_Place"))
	}
	for i in skeleton.get_bone_count():
		data.bones.append({
			"name": str(skeleton.get_bone_name(i)), "parent": skeleton.get_bone_parent(i),
			"rest": matrix(skeleton.get_bone_rest(i)),
			"global_rest": matrix(skeleton.get_bone_global_rest(i))
		})
	var bind_to_bone := PackedInt32Array()
	for i in skin.get_bind_count():
		var name := skin.get_bind_name(i)
		var bone := skeleton.find_bone(name) if name != &"" else skin.get_bind_bone(i)
		if bone < 0 or bone >= skeleton.get_bone_count():
			push_error("%s: unresolved bind %d" % [id, i])
			return {}
		bind_to_bone.append(bone)
		data.binds.append({"name": str(name), "bone": bone, "pose": matrix(skin.get_bind_pose(i))})
	var out := FileAccess.open("res://" + id + ".bin", FileAccess.WRITE)
	out.store_buffer(points.to_byte_array())
	out.store_buffer(uv.to_byte_array())
	out.store_buffer(ids.to_byte_array())
	out.store_buffer(weights.to_byte_array())
	out.store_buffer(triangles.to_byte_array())
	for clip in SAMPLES:
		if not anim.has_animation(clip):
			push_error("%s: missing %s" % [id, clip])
			return {}
		var start: float = INTERVAL * data.clips.size()
		var length := anim.get_animation(clip).length
		if length >= INTERVAL:
			return {}
		var count: int = SAMPLES[clip]
		var key_count := 0
		for track in anim.get_animation(clip).get_track_count():
			key_count = maxi(key_count, anim.get_animation(clip).track_get_key_count(track))
		data.clips.append({"name": clip, "length": length, "samples": count, "keys": key_count})
		var frame := PackedFloat32Array()
		frame.resize(12 * skin.get_bind_count())
		for sample in count:
			rig.pose(start + length * float(sample) / (count - 1))
			skeleton.force_update_all_bone_transforms()
			for i in bind_to_bone.size():
				var m := skeleton.get_bone_global_pose(bind_to_bone[i]) * skin.get_bind_pose(i)
				var b := m.basis
				var off := 12 * i
				frame[off] = b.x.x
				frame[off + 1] = b.y.x
				frame[off + 2] = b.z.x
				frame[off + 3] = m.origin.x
				frame[off + 4] = b.x.y
				frame[off + 5] = b.y.y
				frame[off + 6] = b.z.y
				frame[off + 7] = m.origin.y
				frame[off + 8] = b.x.z
				frame[off + 9] = b.y.z
				frame[off + 10] = b.z.z
				frame[off + 11] = m.origin.z
			out.store_buffer(frame.to_byte_array())
	out.close()
	return data
