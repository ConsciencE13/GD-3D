@tool
extends Node3D
## The inspector edits only the external profile. Shape weights live on this instance.
@export var profile: Resource:
	set(value):
		if profile != null and profile.changed.is_connected(refresh):
			profile.changed.disconnect(refresh)
		profile = value
		if profile != null:
			profile.changed.connect(refresh)
		refresh()

func _ready() -> void:
	refresh()

func refresh() -> void:
	if not is_inside_tree() or profile == null or not has_node("Skeleton3D/Body"):
		return
	var body := get_node("Skeleton3D/Body") as MeshInstance3D
	for i in body.get_blend_shape_count():
		var key: StringName = body.mesh.get_blend_shape_name(i)
		body.set_blend_shape_value(i, float(profile.get(key)) * 0.01)
