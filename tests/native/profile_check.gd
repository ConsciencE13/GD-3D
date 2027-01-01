extends SceneTree
## Headless UI check on a scratch project. Arguments are old, edited, rejected JSON.

func _initialize() -> void:
	test.call_deferred()

func fail(reason: String) -> void:
	push_error(reason)
	quit(2)

func expected(path: String) -> Dictionary:
	var raw: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(path))
	var result := {}
	for key in raw.values:
		result[key] = int(raw.values[key])
	return result

func test() -> void:
	var files := OS.get_cmdline_user_args()
	var initial := expected(files[0])
	var target := expected(files[1])
	var path := "res://cast/kate/profile.tres"
	var original := FileAccess.get_sha256(path)
	var editor := (load("res://native/atelier.tscn") as PackedScene).instantiate()
	root.add_child(editor)
	await process_frame
	var profile: Resource = editor.get("actor").profile
	if profile.call("values") != initial:
		return fail("Previous CLI import did not persist")
	var buttons := {}
	for button in editor.find_children("*","Button",true,false):
		buttons[button.text] = button
	var edge := 920.0
	for caption in ["Сбросить","Из HTML","Сохранить"]:
		var button: Button = buttons[caption]
		if button.position.x < edge or button.get_rect().end.x > 1254:
			return fail("Overlapping action buttons")
		edge = button.get_rect().end.x
	editor.call("toggle_wire")
	buttons["Из HTML"].pressed.emit()
	await process_frame
	var dialog: FileDialog = editor.get("profile_picker")
	if not dialog.visible:
		return fail("Button did not open a file picker")
	dialog.hide()
	dialog.file_selected.emit(files[1])
	if profile.call("values") != target:
		return fail("Picker did not apply all 12 values")
	root.files_dropped.emit(PackedStringArray([files[0]]))
	if profile.call("values") != initial:
		return fail("Drop did not replace all 12 values")
	root.files_dropped.emit(PackedStringArray([files[1]]))
	root.files_dropped.emit(PackedStringArray([files[2]]))
	root.files_dropped.emit(PackedStringArray([files[0],files[1]]))
	if profile.call("values") != target or editor.get("saved") != initial or original != FileAccess.get_sha256(path):
		return fail("Premature write or rejected input changed values")
	var body: MeshInstance3D = editor.get("skel").get_node("Body")
	for i in body.get_blend_shape_count():
		var key := String(body.mesh.get_blend_shape_name(i))
		var value := float(target[key]) / 100.
		if not is_equal_approx(body.get_blend_shape_value(i),value) or not is_equal_approx(editor.get("wire").get_blend_shape_value(i),value):
			return fail("Shape not applied to character or wireframe")
	for face in [true,false]:
		editor.call("page",face)
		var fields: Dictionary = editor.get("fields")
		for key in fields:
			if int(fields[key][0].value) != target[key]:
				return fail("Slider did not reflect import")
	var chest: HSlider = editor.get("fields").chest[0]
	chest.value = 17
	if profile.get("chest") != 17:
		return fail("Imported values could not be edited")
	target.chest = 17
	buttons["Сохранить"].pressed.emit()
	var stored := ResourceLoader.load(path,"Resource",ResourceLoader.CACHE_MODE_IGNORE)
	if not stored or stored.call("values") != target or editor.get("saved") != target:
		return fail("Save failed")
	editor.free()
	print("UI_OK ",JSON.stringify(target))
	quit(0)
