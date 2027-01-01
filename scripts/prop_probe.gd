extends SceneTree
## Compare two detached PackedScenes without adding them to the running stage.
## Static geometry only. Use conservative mesh bounds in the support frame.

const EPS := 0.001


func _initialize() -> void:
	var params := OS.get_cmdline_user_args()[0]
	var job: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(params))
	var source: PackedScene = load("res://environment.tscn")
	var draft: PackedScene = load(job.draft)
	var result := {"error": "Could not load both PackedScenes"}
	if source != null and draft != null:
		var before := source.instantiate()
		var after := draft.instantiate()
		if before != null and after != null:
			result = inspect(before, after, job)
		if before != null:
			before.free()
		if after != null:
			after.free()
	var out := FileAccess.open(params.get_base_dir().path_join("result.json"), FileAccess.WRITE)
	out.store_string(JSON.stringify(result, "", true, true))
	out.close()
	quit()


func coords(v: Vector3) -> Array:
	return [v.x, v.y, v.z]


func inspect(before: Node, after: Node, job: Dictionary) -> Dictionary:
	var prop := after.get_node_or_null(NodePath(job.path)) as Node3D
	var base := after.get_node_or_null(NodePath(job.support)) as MeshInstance3D
	if prop == null or str(after.get_path_to(prop)) != job.path:
		return {"error": "Missing prop: " + job.path}
	if prop.get_class() not in ["Node3D", "MeshInstance3D"]:
		return {"error": "Expected a Node3D or MeshInstance3D prop root"}
	if base == null or not base.mesh is BoxMesh or base == prop or prop.is_ancestor_of(base):
		return {"error": "Expected a separate BoxMesh support: " + job.support}
	var previous := before.get_node_or_null(NodePath(job.path)) as Node3D
	if previous == null or before.name != after.name:
		return {"error": "Missing original prop or changed scene root"}
	var nodes := after.find_children("*", "", true, false)
	if nodes.size() != before.find_children("*", "", true, false).size():
		return {"error": "Scene inventory changed"}
	nodes.push_front(after)
	var frames := {}
	var moving: Array[MeshInstance3D] = []
	var fixed: Array[MeshInstance3D] = []
	for node in nodes:
		var path := after.get_path_to(node)
		var old := before.get_node_or_null(path)
		if old == null or node.get_class() != old.get_class():
			return {"error": "Changed node: " + str(path)}
		if node != after and (node.owner != after or old.owner != before):
			return {"error": "Expected scene root as owner: " + str(path)}
		var local := Transform3D.IDENTITY
		if node is Node3D:
			local = node.transform
			if node.top_level or not local.is_finite():
				return {"error": "Unsupported top_level or nonfinite transform: " + str(path)}
			var expected: Transform3D = old.transform
			if node == prop and job.to != null:
				expected.origin = Vector3(job.to[0], job.to[1], job.to[2])
			if local != expected:
				return {"error": "Unexpected local transform: " + str(path)}
		# A non-spatial parent breaks the chain of Node3D transforms.
		if node != after and node is Node3D and node.get_parent() is Node3D:
			frames[node] = frames[node.get_parent()] * local
		else:
			frames[node] = local
		if prop.is_ancestor_of(node) and not node is Node3D and node.get_child_count() > 0:
			return {"error": "Non-spatial group inside prop: " + str(path)}
		if node is MeshInstance3D and node.mesh != null:
			if node == prop or prop.is_ancestor_of(node):
				moving.append(node)
			else:
				fixed.append(node)
		elif prop.is_ancestor_of(node) and (node is Camera3D or node is Light3D):
			return {"error": "Prop would move a camera or light: " + str(path)}
	if moving.is_empty():
		return {"error": "No mesh in prop: " + job.path}
	var frame: Transform3D = frames[base]
	var axes := frame.basis
	if absf(axes.determinant()) < 1e-9 or not axes.y.normalized().is_equal_approx(Vector3.UP) \
			or absf(axes.x.normalized().y) > 1e-5 or absf(axes.z.normalized().y) > 1e-5:
		return {"error": "Expected a horizontal, upright support"}
	var inv := frame.affine_inverse()
	var surface := base.get_aabb()
	var gap := INF
	var obstacles := {}
	for mesh in fixed:
		if mesh != base:
			obstacles[mesh] = (inv * frames[mesh]) * mesh.get_aabb()
	var margin := Vector3(EPS / axes.x.length(), EPS / axes.y.length(), EPS / axes.z.length())
	for mesh in moving:
		var bounds: AABB = (inv * frames[mesh]) * mesh.get_aabb()
		if not bounds.is_finite() or not bounds.has_volume():
			return {"error": "Expected solid prop geometry: " + str(mesh.name)}
		gap = minf(gap, (bounds.position.y - surface.end.y) * axes.y.length())
		if bounds.position.x < surface.position.x - margin.x or bounds.position.z < surface.position.z - margin.z \
				or bounds.end.x > surface.end.x + margin.x or bounds.end.z > surface.end.z + margin.z:
			return {"error": "Prop outside support: " + job.support}
		for other in obstacles:
			var part := bounds.intersection(obstacles[other])
			if part.size.x > margin.x and part.size.y > margin.y and part.size.z > margin.z:
				return {"error": "Possible intersection with " + str(after.get_path_to(other))}
	if absf(gap) > EPS:
		return {"error": "Incorrect support gap (m): " + str(gap)}
	return {
		"engine": Engine.get_version_info().string, "path": job.path, "support": job.support,
		"from": coords(previous.position), "to": coords(prop.position), "gap_m": gap,
		"nodes_checked": nodes.size(), "meshes_checked": moving.size(), "obstacles": obstacles.size(),
	}
