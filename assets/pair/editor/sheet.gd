extends Control
## Source-pixel coordinates, independent of canvas zoom and window scale.
signal changed
signal picked
signal choose_file

const COLORS := [Color("76fff1"), Color("ffce65")]
const INK := Color("152438")
var source_path := ""
var picture: ImageTexture
var names: Array
var boxes := {}
var active := "front"
var zoom := 1.0
var pan := Vector2.ZERO
var drag := ""
var anchor := Vector2.ZERO
var original := Rect2()
var undo: Array[Dictionary] = []


func _ready():
	clip_contents = true
	focus_mode = FOCUS_ALL
	texture_filter = TEXTURE_FILTER_LINEAR_WITH_MIPMAPS
	size_flags_vertical = SIZE_EXPAND_FILL
	custom_minimum_size.y = 205
	resized.connect(reset_zoom)


func set_picture(path: String, marks: Dictionary) -> bool:
	if path.is_empty():
		picture = null
	else:
		var image := Image.load_from_file(path)
		if image == null or image.is_empty():
			return false
		var w := image.get_width()
		var h := image.get_height()
		if mini(w, h) < 48 or maxi(w, h) > 8192 or w * h > 20000000:
			return false
		image.generate_mipmaps()
		picture = ImageTexture.create_from_image(image)
	source_path = path
	set_marks(marks)
	return true


func set_marks(marks: Dictionary):
	undo.clear()
	boxes.clear()
	active = "front"
	for key in names:
		if marks.get(key) is Array and marks[key].size() == 4:
			boxes[key] = marks[key].duplicate()
	reset_zoom()
	picked.emit()


func reset_zoom():
	zoom = 1
	pan = Vector2.ZERO
	queue_redraw()


func factor() -> float:
	var fit := (size - Vector2(20, 20)) / picture.get_size()
	return minf(fit.x, fit.y) * zoom


func offset() -> Vector2:
	return ((size - picture.get_size() * factor()) * 0.5 + pan).round()


func clamp_pan():
	var limit := ((picture.get_size() * factor() - size) * 0.5).max(Vector2.ZERO)
	pan = pan.clamp(-limit - Vector2(10, 10), limit + Vector2(10, 10))


func box(key: String) -> Rect2:
	var m = boxes[key]
	return Rect2(m[0], m[1], m[2] - m[0], m[3] - m[1])


func view_rect(key: String) -> Rect2:
	var r := box(key)
	return Rect2(offset() + r.position * factor(), r.size * factor())


func magnify():
	if not picture or not boxes.has(active):
		return
	reset_zoom()
	var target := box(active)
	var scale_to := (size - Vector2(60, 60)) / target.size
	zoom = clampf(minf(scale_to.x, scale_to.y) / factor(), 1, 30)
	pan = (picture.get_size() * 0.5 - target.get_center()) * factor()
	clamp_pan()
	queue_redraw()


func _draw():
	draw_rect(Rect2(Vector2.ZERO, size), Color("e7ebf1"))
	for y in range(8, int(size.y), 18):
		for x in range(8, int(size.x), 18):
			draw_rect(Rect2(x, y, 2, 2), Color("d1d9e4"))
	if not picture:
		draw_string(get_theme_default_font(), Vector2(0, size.y / 2 + 5),
			"+   Выберите или перетащите изображение", HORIZONTAL_ALIGNMENT_CENTER, size.x, 16, INK)
		return
	draw_texture_rect(picture, Rect2(offset(), picture.get_size() * factor()), false)
	for key in names:
		if key != active and boxes.has(key):
			draw_box(key, false)
	if boxes.has(active):
		draw_box(active, true)


func draw_box(key: String, selected: bool):
	var r := view_rect(key)
	var tint: Color = COLORS[names.find(key)]
	draw_rect(r, Color(INK, 0.7), false, 4)
	draw_rect(r, tint, false, 2)
	var tag := Vector2(r.position.x, maxf(0, r.position.y - 22))
	draw_rect(Rect2(tag, Vector2(20, 20)), tint)
	draw_string(get_theme_default_font(), tag + Vector2(0, 15), "A" if key == "front" else "B",
		HORIZONTAL_ALIGNMENT_CENTER, 20, 13, INK)
	if selected:
		for p in [r.position, r.end, Vector2(r.end.x, r.position.y), Vector2(r.position.x, r.end.y)]:
			draw_rect(Rect2(p - Vector2(5, 5), Vector2(10, 10)), INK)
			draw_rect(Rect2(p - Vector2(4, 4), Vector2(8, 8)), tint)


func hit(r: Rect2, point: Vector2) -> String:
	if not r.grow(6).has_point(point):
		return ""
	var h := "l" if absf(point.x - r.position.x) <= 6 else ("r" if absf(point.x - r.end.x) <= 6 else "")
	var v := "t" if absf(point.y - r.position.y) <= 6 else ("b" if absf(point.y - r.end.y) <= 6 else "")
	return "move" if h + v == "" else h + v


func remember():
	if undo.size() >= 30:
		undo.pop_front()
	undo.append(boxes.duplicate(true))


func restore():
	if undo.is_empty():
		return
	boxes = undo.pop_back()
	picked.emit()
	changed.emit()
	queue_redraw()


func remove_alt():
	if boxes.has(names[1]):
		remember()
		boxes.erase(names[1])
	active = "front"
	picked.emit()
	changed.emit()
	queue_redraw()


func _gui_input(event):
	if not picture:
		mouse_default_cursor_shape = CURSOR_POINTING_HAND
		if event is InputEventMouseButton and event.pressed and event.button_index == MOUSE_BUTTON_LEFT:
			choose_file.emit()
		return
	if event is InputEventKey and event.pressed:
		if event.is_command_or_control_pressed() and event.keycode == KEY_Z:
			restore()
			accept_event()
		return
	if event is InputEventMouseMotion:
		if drag == "pan":
			pan += event.relative
			clamp_pan()
			queue_redraw()
		elif not drag.is_empty():
			drag_to(event.position)
		else:
			var action := hit(view_rect(active), event.position) if boxes.has(active) else ""
			mouse_default_cursor_shape = {"move":CURSOR_MOVE,"lt":CURSOR_FDIAGSIZE,"rb":CURSOR_FDIAGSIZE,
				"rt":CURSOR_BDIAGSIZE,"lb":CURSOR_BDIAGSIZE,"l":CURSOR_HSIZE,"r":CURSOR_HSIZE,
				"t":CURSOR_VSIZE,"b":CURSOR_VSIZE}.get(action, CURSOR_CROSS)
	elif event is InputEventMouseButton:
		if event.button_index in [MOUSE_BUTTON_WHEEL_UP, MOUSE_BUTTON_WHEEL_DOWN]:
			if event.pressed and drag == "":
				var center: Vector2 = (event.position - offset()) / factor()
				zoom = clampf(zoom * (1.25 if event.button_index == MOUSE_BUTTON_WHEEL_UP else 0.8), 1, 30)
				pan = Vector2.ZERO if zoom == 1 else event.position - size * 0.5 + (picture.get_size() * 0.5 - center) * factor()
				clamp_pan()
				queue_redraw()
			accept_event()
			return
		if not event.pressed:
			drag = ""
		elif event.button_index in [MOUSE_BUTTON_RIGHT, MOUSE_BUTTON_MIDDLE]:
			drag = "pan"
		elif event.button_index == MOUSE_BUTTON_LEFT:
			grab_focus()
			anchor = ((event.position - offset()) / factor()).clamp(Vector2.ZERO, picture.get_size()).round()
			drag = "draw"
			if boxes.has(active) and not event.shift_pressed:
				var action := hit(view_rect(active), event.position)
				if action:
					drag = action
					original = box(active)
			remember()


func drag_to(point: Vector2):
	var extent := picture.get_size()
	var at := ((point - offset()) / factor()).clamp(Vector2.ZERO, extent).round()
	var r := original
	if drag == "draw":
		r = Rect2(anchor, at - anchor).abs()
	elif drag == "move":
		r.position = (original.position + at - anchor).clamp(Vector2.ZERO, extent - original.size)
	else:
		var lo := r.position
		var hi := r.end
		if "l" in drag: lo.x = at.x
		if "r" in drag: hi.x = at.x
		if "t" in drag: lo.y = at.y
		if "b" in drag: hi.y = at.y
		r = Rect2(lo, hi - lo).abs()
	if minf(r.size.x, r.size.y) < 24:
		return
	var values := [roundi(r.position.x), roundi(r.position.y), roundi(r.end.x), roundi(r.end.y)]
	if boxes.get(active) != values:
		boxes[active] = values
		changed.emit()
		queue_redraw()
