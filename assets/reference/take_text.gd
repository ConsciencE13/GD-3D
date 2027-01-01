extends CanvasLayer
## Screen titles above the grade. Sizes are fractions of the frame height.

const ANCHORS := {"left": Vector2(0, .5), "center": Vector2(.5, .5), "right": Vector2(1, .5),
	"top_left": Vector2.ZERO}
var _items := {}


func mount(specs: Dictionary, folder: String) -> String:
	layer = 16
	var frame := Vector2(get_viewport().size)
	for id in specs:
		var s: Dictionary = specs[id]
		var font: Font = ThemeDB.fallback_font
		if s.get("font", "") != "":
			var file := FontFile.new()
			var path := folder.path_join(s.font)
			var err := file.load_bitmap_font(path) if path.get_extension() == "fnt" else file.load_dynamic_font(path)
			if err != OK:
				return "text.%s: шрифт не читается: %s" % [id, path]
			if s.get("sharp", false):
				file.antialiasing = TextServer.FONT_ANTIALIASING_NONE
				file.hinting = TextServer.HINTING_NONE
				file.subpixel_positioning = TextServer.SUBPIXEL_POSITIONING_DISABLED
			font = file
		var style := LabelSettings.new()
		style.font = font
		style.font_size = maxi(1, roundi(float(s.get("size", .03)) * frame.y))
		style.font_color = Color(s.get("color", "#ffffff"))
		style.outline_size = roundi(float(s.get("outline", 0)) * frame.y)
		style.outline_color = Color(s.get("outline_color", "#000000"))
		var label := Label.new()
		label.text = s.get("text", id)
		label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
		label.label_settings = style
		if s.get("sharp", false):
			label.texture_filter = CanvasItem.TEXTURE_FILTER_NEAREST
		label.visible = false
		add_child(label)
		_items[id] = {"label": label, "at": s.get("at", [.5, .5]), "anchor": ANCHORS[s.get("anchor", "center")]}
	return ""


## row: null hides the title, [opacity] uses the position from stage.json, [opacity, x, y] overrides it.
func sample(id: String, row: Variant) -> void:
	var item: Dictionary = _items[id]
	var label: Label = item.label
	label.visible = row != null and row[0] > 0.0
	if not label.visible:
		return
	label.modulate.a = row[0]
	var at: Array = row.slice(1) if row.size() == 3 else item.at
	label.size = label.get_minimum_size()
	label.position = (Vector2(at[0], at[1]) * Vector2(get_viewport().size) - label.size * item.anchor).round()
