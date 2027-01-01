@tool
extends Node3D
## Independently visible skinned pieces share the original animation paths.
const Surface := preload("res://skin.gd")
@export var profile: Resource

func _ready() -> void:
	if not Engine.is_editor_hint():
		Surface.capture(self,null)
		Surface.apply(self,"source")
	if profile and not profile.changed.is_connected(refresh):
		profile.changed.connect(refresh)
	refresh()

func refresh() -> void:
	if not profile or not has_node("Skeleton3D"):
		return
	for piece in $Skeleton3D.get_children():
		if piece is MeshInstance3D:
			for i in piece.get_blend_shape_count():
				var key: StringName = piece.mesh.get_blend_shape_name(i)
				piece.set_blend_shape_value(i, float(profile.get(key)) * .01)

func speak(amount: float, shape: float = 0., seal: float = 0.) -> void:
	Surface.speak(self,$Skeleton3D,amount,"relay",shape,seal)

func show_section(section: String, enabled: bool) -> void:
	for piece in $Skeleton3D.get_children():
		if piece.get_meta("section","")==section:
			piece.visible = enabled
