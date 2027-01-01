extends CanvasLayer
## Captions, plaques and on-screen lines over the finished picture. Input: captions.json from captions.py.
## Every sample(t) redraws from absolute time and keeps nothing from the previous frame.
## Sizes and offsets are fractions of frame height, positions are fractions of width and height.

const EPS := 0.00001
const OUTLINE := 1.0 # Godot outline units per pixel of visible rim, see tests
var problem := ""
var book: Dictionary
var cues := []
var badges := []
var _fonts := {}
var _ci: RID
var _size: Vector2
var _folder: String


func mount(data: Dictionary, frame: Vector2, folder: String) -> String:
	layer = 17
	book = data
	_size = frame
	_folder = folder
	_ci = RenderingServer.canvas_item_create()
	RenderingServer.canvas_item_set_parent(_ci, get_canvas())
	RenderingServer.canvas_item_set_default_texture_filter(_ci, RenderingServer.CANVAS_ITEM_TEXTURE_FILTER_LINEAR)
	for cue: Dictionary in book.get("cues", []):
		if not book.styles.has(cue.style):
			return "captions: нет стиля «%s»" % cue.style
		cues.append(_layout(cue, book.styles[cue.style]))
	for row: Dictionary in book.get("badges", []):
		badges.append(row)
	return problem


func _notification(what: int) -> void:
	if what == NOTIFICATION_PREDELETE and _ci.is_valid():
		RenderingServer.free_rid(_ci)


func _font(id: String) -> Font:
	if _fonts.has(id):
		return _fonts[id]
	var path := id if "." in id else "fonts/%s.ttf" % id
	path = path if path.begins_with("res://") else _folder.path_join(path)
	var font: Font
	if FileAccess.file_exists(path):
		var file := FontFile.new()
		file.data = FileAccess.get_file_as_bytes(path)
		file.subpixel_positioning = TextServer.SUBPIXEL_POSITIONING_DISABLED
		file.hinting = TextServer.HINTING_NONE
		if id == "pixel":
			file.antialiasing = TextServer.FONT_ANTIALIASING_NONE
		font = file
	else:
		push_warning("Нет шрифта %s, взят системный шрифт Godot" % path)
		font = ThemeDB.fallback_font
	_fonts[id] = font
	return font


## Pixel glyphs are drawn on an 8 by 8 grid. Any other size makes rows of unequal height.
func _pixels(id: String, size: float) -> int:
	var px := size * _size.y
	return maxi(8, roundi(px / 8.0) * 8) if id == "pixel" else maxi(4, roundi(px))


func _layout(cue: Dictionary, s: Dictionary) -> Dictionary:
	var words := []
	var key: Dictionary = s.get("key", {})
	var limit: float = s.width * _size.x
	var fit := 1.0
	for attempt in 2:
		words.clear()
		var widest := 0.0
		for w: Dictionary in cue.words:
			var hot: bool = w.get("key", false)
			var id: String = key.get("font", s.font) if hot else s.font
			var size := _pixels(id, s.size * fit * (key.get("scale", 1.0) if hot else 1.0))
			var text: String = w.text
			if s.get("upper", false) or (hot and key.get("upper", false)):
				text = text.to_upper()
			var font := _font(id)
			var width := font.get_string_size(text, HORIZONTAL_ALIGNMENT_LEFT, -1, size).x
			for c in text:
				if not font.has_char(c.unicode_at(0)):
					problem = "captions: в шрифте «%s» нет знака «%s» (%s)" % [id, c, text]
			widest = maxf(widest, width)
			var tint: String = w.get("color", key.get("color", s.color) if hot else s.color)
			words.append({"text": text, "font": font, "size": size, "w": width, "at": w.at, "end": w.end, "key": hot,
				"color": Color(tint), "box": key.get("box", "") if hot else "", "pixel": id == "pixel",
				"space": font.get_string_size(" ", HORIZONTAL_ALIGNMENT_LEFT, -1, size).x,
				"break": w.get("break", false)})
		if widest <= limit:
			break
		fit = limit / widest * .98
	if key.get("own_line", false):
		for i in range(1, words.size()):
			if words[i].key != words[i - 1].key:
				words[i]["break"] = true
	var count := _wrap(words, limit).size()
	# Narrow the block while the line count holds, so the last line is not a lone word.
	var low := 0.0
	var high := limit
	for i in 12:
		var mid := (low + high) * .5
		var rows := _wrap(words, mid)
		if rows.size() == count and rows.all(func(r): return r.w <= limit and (r.w <= mid or r.words.size() == 1)):
			high = mid
		else:
			low = mid
	var lines := _wrap(words, high)
	var gap := 0.0
	var top := 0.0
	var wide := 0.0
	for line in lines:
		line.h = 0.0
		for w in line.words:
			line.h = maxf(line.h, w.size * s.line)
		top += line.h
		wide = maxf(wide, line.w)
	var safe: Dictionary = book.get("safe", {})
	var middle: float = cue.get("y", s.y) * _size.y
	middle = clampf(middle, safe.get("top", .08) * _size.y + top * .5, (1.0 - safe.get("bottom", .17)) * _size.y - top * .5)
	var x: float = cue.get("x", .5) * _size.x
	var side: float = maxf(safe.get("side", .06) * _size.x, .0) + wide * .5
	x = clampf(x, side, maxf(side, _size.x - side))
	var y := -top * .5
	for line in lines:
		var at: float = -line.w * .5
		for w in line.words:
			w.pos = Vector2(at, y + line.h * .5 + w.size * .36)
			at += w.w + w.space
		y += line.h + gap
	return {"in": cue["in"], "out": cue.out, "style": s, "words": words, "center": Vector2(x, middle).round(),
		"box": Rect2(Vector2(x - wide * .5, middle - top * .5), Vector2(wide, top))}


func _wrap(words: Array, limit: float) -> Array:
	var lines := [{"words": [], "w": 0.0}]
	for w in words:
		var line: Dictionary = lines[-1]
		var step: float = w.w if line.words.is_empty() else line.w + w.space + w.w
		if not line.words.is_empty() and (w["break"] or step > limit):
			line = {"words": [], "w": 0.0}
			lines.append(line)
			step = w.w
		line.words.append(w)
		line.w = step
	return lines


func sample(t: float) -> void:
	RenderingServer.canvas_item_clear(_ci)
	t += EPS
	for row in badges:
		if t >= row["in"] and t < row.out:
			_badge(row, t)
	for cue in cues:
		if t >= cue["in"] and t < cue.out:
			_cue(cue, t)
	RenderingServer.canvas_item_add_set_transform(_ci, Transform2D.IDENTITY)


## Visible text at t, for checks without a picture.
func showing(t: float) -> Array:
	return cues.filter(func(c): return t + EPS >= c["in"] and t + EPS < c.out).map(
		func(c): return " ".join(c.words.map(func(w): return w.text)))


func _cue(cue: Dictionary, t: float) -> void:
	var s: Dictionary = cue.style
	var span: float = maxf(.001, s.get("enter_ms", 0) / 1000.0)
	var by_word: bool = s.mode == "word"
	var view := Transform2D(0.0, cue.center)
	if not by_word:
		view = view * _entry(s, clampf((t - cue["in"]) / span, 0, 1))
	var ready := []
	for w in cue.words:
		var alpha := 1.0
		var blur := 0.0
		var xf := view
		if by_word:
			var p := clampf((t - w.at) / span, 0, 1)
			if t < w.at:
				alpha = s.get("wait", 0)
			else:
				alpha = lerpf(maxf(.35, s.get("wait", 0)), 1, p) if s.enter == "blur" or s.enter == "fade" else 1.0
				if s.enter == "blur":
					blur = (1 - p) * w.size * .16
				var mid: Vector2 = w.pos + Vector2(w.w * .5, -w.size * .36)
				xf = view * Transform2D(0, mid) * _entry(s, p) * Transform2D(0, -mid)
			alpha = lerpf(alpha, s.get("said", 1.0), clampf((t - w.end) / .2, 0, 1))
		elif s.enter == "fade" or s.enter == "blur":
			var p := clampf((t - cue["in"]) / span, 0, 1)
			alpha = p
			blur = (1 - p) * w.size * .16 if s.enter == "blur" else 0.0
		if alpha > 0:
			ready.append([w, xf, alpha, blur])
	var rim := Color(s.get("outline_color", "#000000"))
	var thick: float = s.get("outline", 0) * _size.y
	var shade: Array = s.get("shadow", [0, 0])
	var drop := Vector2(shade[0], shade[1]) * _size.y
	for r in ready:
		var w: Dictionary = r[0]
		if w.box != "":
			RenderingServer.canvas_item_add_set_transform(_ci, r[1])
			_frame(Rect2(w.pos + Vector2(-w.size * .18, -w.size * .92), Vector2(w.w + w.size * .36, w.size * 1.2)), Color(w.box, r[2]))
	if drop != Vector2.ZERO:
		for r in ready:
			_text(r, drop, thick, Color(s.get("shadow_color", rim.to_html(false)), .85), s)
	if thick > 0:
		for r in ready:
			_text(r, Vector2.ZERO, thick, rim, s)
	for r in ready:
		_text(r, Vector2.ZERO, 0, r[0].color, s)


func _entry(s: Dictionary, p: float) -> Transform2D:
	if s.enter != "pop" or p >= 1:
		return Transform2D.IDENTITY
	var k := 1 - (1 - p) * (1 - p)
	return Transform2D(deg_to_rad(s.get("tilt", 0) * (1 - k)), Vector2.ONE * lerpf(s.get("from", .8), 1, k), 0, Vector2.ZERO)


func _text(r: Array, shift: Vector2, thick: float, tint: Color, s: Dictionary) -> void:
	var w: Dictionary = r[0]
	tint.a *= r[2]
	RenderingServer.canvas_item_add_set_transform(_ci, r[1])
	var spots := [shift]
	if r[3] > .3:
		# A ring of faint copies stands in for a blur. Cheap and independent of the previous frame.
		spots = []
		tint.a *= .16
		for i in 12:
			spots.append(shift + Vector2.from_angle(i * 2.39996) * r[3] * sqrt((i + .5) / 12.0))
	for at: Vector2 in spots:
		var pos: Vector2 = w.pos + at
		if thick <= 0:
			w.font.draw_string(_ci, pos, w.text, HORIZONTAL_ALIGNMENT_LEFT, -1, w.size, tint)
		elif s.get("outline_style", "round") == "square":
			var o := maxf(1, roundf(thick))
			for d: Vector2 in [Vector2(-o, -o), Vector2(0, -o), Vector2(o, -o), Vector2(-o, 0), Vector2(o, 0), Vector2(-o, o), Vector2(0, o), Vector2(o, o)]:
				w.font.draw_string(_ci, pos + d, w.text, HORIZONTAL_ALIGNMENT_LEFT, -1, w.size, tint)
		else:
			w.font.draw_string_outline(_ci, pos, w.text, HORIZONTAL_ALIGNMENT_LEFT, -1, w.size, maxi(1, roundi(thick * OUTLINE)), tint)


func _frame(r: Rect2, tint: Color) -> void:
	var b := maxf(1.5, _size.y * .0016)
	for bar in [Rect2(r.position, Vector2(r.size.x, b)), Rect2(r.position + Vector2(0, r.size.y - b), Vector2(r.size.x, b)),
			Rect2(r.position, Vector2(b, r.size.y)), Rect2(r.position + Vector2(r.size.x - b, 0), Vector2(b, r.size.y))]:
		RenderingServer.canvas_item_add_rect(_ci, bar, tint)
	for corner in [Vector2.ZERO, Vector2(r.size.x, 0), Vector2(0, r.size.y), r.size]:
		RenderingServer.canvas_item_add_rect(_ci, Rect2(r.position + corner - Vector2.ONE * b * 1.6, Vector2.ONE * b * 3.2), tint)


func _panel(r: Rect2, tint: Color, round_px: float, corners := [true, true]) -> void:
	var box := StyleBoxFlat.new()
	box.bg_color = tint
	box.corner_radius_top_left = int(round_px) if corners[0] else 0
	box.corner_radius_top_right = box.corner_radius_top_left
	box.corner_radius_bottom_left = int(round_px) if corners[1] else 0
	box.corner_radius_bottom_right = box.corner_radius_bottom_left
	box.draw(_ci, r)


func _line(text: String, size: int, centre: Vector2, tint: Color, font: Font) -> void:
	var w := font.get_string_size(text, HORIZONTAL_ALIGNMENT_LEFT, -1, size).x
	font.draw_string(_ci, (centre + Vector2(-w * .5, size * .36)).round(), text, HORIZONTAL_ALIGNMENT_LEFT, -1, size, tint)


## "tag" is one line on a rounded plate. "calendar" is a tear-off leaf: top, large main, bottom.
func _badge(row: Dictionary, t: float) -> void:
	var font := _font(row.get("font", "bold"))
	var size := _pixels(row.get("font", "bold"), row.get("size", .026))
	var paper := Color(row.get("color", "#f7f0dc"))
	var ink := Color(row.get("ink", "#a3161c"))
	var band := Color(row.get("band", "#d8392b"))
	var at := Vector2(row.at[0], row.at[1]) * _size
	# Drops in over five thirtieths of a second and leaves over three. No overshoot is needed at this speed.
	var inside := clampf((t - row["in"]) / (5.0 / 30.0), 0, 1)
	var outside := clampf((row.out - t) / (3.0 / 30.0), 0, 1)
	var k := minf(1 - pow(1 - inside, 3), outside)
	var plate: Vector2
	if row.kind == "calendar":
		plate = Vector2(size * 3.3, size * 3.6)
		for part in [[row.get("top", ""), 1.0], [row.get("bottom", ""), .9]]:
			plate.x = maxf(plate.x, font.get_string_size(part[0], HORIZONTAL_ALIGNMENT_LEFT, -1, int(size * part[1])).x + size * .9)
		plate.x = maxf(plate.x, font.get_string_size(row.main, HORIZONTAL_ALIGNMENT_LEFT, -1, int(size * 1.9)).x + size * .9)
	else:
		plate = Vector2(font.get_string_size(row.text, HORIZONTAL_ALIGNMENT_LEFT, -1, size).x + size * 1.3, size * 1.75)
	plate = plate.round()
	# at is the centre. Keep the plate inside the frame margins.
	var edge: float = book.get("safe", {}).get("side", .06) * _size.x
	at.x = clampf(at.x, edge + plate.x * .5, _size.x - edge - plate.x * .5)
	if row.kind == "calendar":
		at.y -= (1 - k) * (at.y + plate.y)
	var r := Rect2((at - plate * .5).round(), plate)
	RenderingServer.canvas_item_add_set_transform(_ci, Transform2D.IDENTITY if row.kind == "calendar"
		else Transform2D(0, Vector2.ONE * lerpf(.6, 1, k), 0, at * (1 - lerpf(.6, 1, k))))
	var rad := size * (.28 if row.kind == "calendar" else .5)
	_panel(Rect2(r.position + Vector2(0, size * .12), r.size), Color(0, 0, 0, .28), rad)
	_panel(r, paper, rad)
	if row.kind == "calendar":
		if row.get("string", true):
			RenderingServer.canvas_item_add_rect(_ci, Rect2(at.x - 1, 0, 2, maxf(0, r.position.y)), Color(1, 1, 1, .8))
		_panel(Rect2(r.position, Vector2(plate.x, size * 1.15)), band, rad, [true, false])
		_line(row.get("top", ""), int(size * .8), r.position + Vector2(plate.x * .5, size * .58), paper, font)
		_line(row.main, int(size * 1.7), r.position + Vector2(plate.x * .5, size * 1.95), ink, font)
		_line(row.get("bottom", ""), int(size * .72), r.position + Vector2(plate.x * .5, size * 3.02), ink, font)
	else:
		_line(row.text, size, r.get_center(), Color(row.get("ink", "#241a14")), font)
