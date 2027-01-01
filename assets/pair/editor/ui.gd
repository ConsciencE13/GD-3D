extends RefCounted
## Control factory shared by the two sheets and the preview.
const NAVY := Color("14243a")
const BLUE := Color("2156d6")
const MUTED := Color("576a80")
const CLOUD := Color("edf2fa")
const BORDER := Color("d7dfea")
const WHITE := Color.WHITE
var bold := SystemFont.new()


func _init():
	bold.font_names = PackedStringArray(["Segoe UI", "Inter", "Noto Sans", "Arial"])
	bold.font_weight = 680


func style(bg: Color, stroke := Color.TRANSPARENT, radius := 8, pad := 0, vertical := -1) -> StyleBoxFlat:
	var box := StyleBoxFlat.new()
	box.bg_color = bg
	box.set_corner_radius_all(radius)
	if stroke.a > 0:
		box.border_color = stroke
		box.set_border_width_all(1)
	box.set_content_margin_all(pad)
	if vertical >= 0:
		box.content_margin_top = vertical
		box.content_margin_bottom = vertical
	return box


func panel(parent, fill := WHITE, stroke := BORDER, pad := 16, vertical := -1, radius := 12) -> PanelContainer:
	var card := PanelContainer.new()
	parent.add_child(card)
	card.add_theme_stylebox_override("panel", style(fill, stroke, radius, pad, vertical))
	return card


func row(parent, gap := 10, column := false) -> BoxContainer:
	var box: BoxContainer = VBoxContainer.new() if column else HBoxContainer.new()
	parent.add_child(box)
	box.add_theme_constant_override("separation", gap)
	return box


func space(parent):
	var gap := Control.new()
	parent.add_child(gap)
	gap.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	gap.size_flags_vertical = Control.SIZE_EXPAND_FILL


func label(parent, text, px := 15, tint := NAVY, strong := false) -> Label:
	var item := Label.new()
	parent.add_child(item)
	item.text = text
	item.add_theme_color_override("font_color", tint)
	item.add_theme_font_size_override("font_size", px)
	if strong:
		item.add_theme_font_override("font", bold)
	return item


func button(parent, title, action: Callable, kind := "", hint := "") -> Button:
	var control := Button.new()
	parent.add_child(control)
	control.text = title
	control.tooltip_text = hint
	control.add_theme_font_size_override("font_size", 15 if kind == "cta" else 14)
	control.add_theme_font_override("font", bold)
	control.mouse_default_cursor_shape = Control.CURSOR_POINTING_HAND
	control.custom_minimum_size.y = 42 if kind == "cta" else 34
	control.pressed.connect(action)
	control.size_flags_vertical = Control.SIZE_SHRINK_CENTER
	paint(control, kind)
	return control


func paint(control: Button, kind := ""):
	var bg := WHITE
	var stroke := BORDER
	var fg := NAVY
	var pad := 12
	match kind:
		"cta":
			bg = BLUE
			fg = WHITE
			stroke = BLUE
			pad = 25
		"on":
			bg = Color("e2ebff")
			fg = Color("1546b3")
			stroke = Color("bfd1ff")
		"dark":
			bg = Color("263950")
			fg = WHITE
			stroke = Color("364d67")
		"lit":
			bg = WHITE
			fg = NAVY
			stroke = WHITE
		"quiet":
			fg = MUTED
			stroke = Color.TRANSPARENT
			bg = Color.TRANSPARENT
			pad = 8
		"gear":
			bg = Color("dcf5ee")
			stroke = Color.TRANSPARENT
			fg = Color("116557")
			pad = 8
	var hover := Color("1847be") if kind == "cta" else Color("dbe7ff")
	control.add_theme_stylebox_override("normal", style(bg, stroke, 7, pad, 4))
	control.add_theme_stylebox_override("hover", style(hover, stroke, 7, pad, 4))
	control.add_theme_stylebox_override("pressed", style(Color("c8dafd"), stroke, 7, pad, 4))
	control.add_theme_stylebox_override("focus", style(Color.TRANSPARENT, Color("6091fb"), 7))
	control.add_theme_color_override("font_color", fg)
	control.add_theme_color_override("font_hover_color", WHITE if kind == "cta" else NAVY)
	control.add_theme_color_override("font_pressed_color", NAVY)
	control.add_theme_color_override("font_focus_color", fg)


func field(parent, initial: String, width: int, limit: int) -> LineEdit:
	var edit := LineEdit.new()
	parent.add_child(edit)
	edit.text = initial
	edit.max_length = limit
	edit.custom_minimum_size.x = width
	edit.size_flags_vertical = Control.SIZE_SHRINK_CENTER
	edit.add_theme_stylebox_override("normal", style(Color("f5f8fc"), BORDER, 7, 11, 7))
	edit.add_theme_stylebox_override("focus", style(WHITE, BLUE, 7, 11, 7))
	edit.add_theme_color_override("font_color", NAVY)
	edit.add_theme_color_override("caret_color", BLUE)
	edit.add_theme_color_override("selection_color", Color("c9dcff"))
	edit.add_theme_color_override("font_selected_color", NAVY)
	edit.select_all_on_focus = true
	return edit
