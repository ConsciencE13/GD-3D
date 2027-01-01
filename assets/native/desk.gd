extends Control
## Small drawing primitives for the studio, in logical 1280 x 720 coordinates.
const FG := Color("f4f5f8")
const MUTED := Color("abb4c5")
const ACCENT := Color("87e4cc")
const INK := Color("10151c")
const LINE := Color("323a47")

static func box(col: Color, radius: int=7, border: Color=Color.TRANSPARENT) -> StyleBoxFlat:
	var style := StyleBoxFlat.new()
	style.bg_color = col
	style.set_corner_radius_all(radius)
	if border.a>0:
		style.set_border_width_all(1)
		style.border_color = border
	return style

static func rect(root: Node, color: Color, x: int,y: int,w: int,h: int, radius: int=0) -> Panel:
	var panel := Panel.new()
	panel.position = Vector2(x,y)
	panel.size = Vector2(w,h)
	panel.add_theme_stylebox_override("panel",box(color,radius))
	panel.mouse_filter = Control.MOUSE_FILTER_IGNORE
	root.add_child(panel)
	return panel

static func label(root: Node, value: String, x: int,y: int,w: int,h: int, point:=15, tint:=FG, bold:=false, align:=0) -> Label:
	var title := Label.new()
	title.text = value
	title.add_theme_color_override("font_color",tint)
	title.add_theme_font_size_override("font_size",point)
	if bold:
		var font := FontVariation.new()
		font.base_font = ThemeDB.fallback_font
		font.variation_embolden = .6
		title.add_theme_font_override("font",font)
	title.horizontal_alignment = align
	title.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
	title.position = Vector2(x,y)
	title.size = Vector2(w,h)
	title.mouse_filter = Control.MOUSE_FILTER_IGNORE
	root.add_child(title)
	return title

static func button(root: Node, title: String, x: int,y: int,w: int,h: int, action: Callable, point:=14) -> Button:
	var b := Button.new()
	b.text = title
	b.position = Vector2(x,y)
	b.size = Vector2(w,h)
	b.focus_mode = Control.FOCUS_NONE
	b.mouse_default_cursor_shape = Control.CURSOR_POINTING_HAND
	b.add_theme_font_size_override("font_size",point)
	b.add_theme_stylebox_override("hover",box(Color("384652")))
	b.add_theme_color_override("font_hover_color",Color.WHITE)
	b.add_theme_stylebox_override("pressed",box(ACCENT))
	b.add_theme_color_override("font_pressed_color",INK)
	style(b,false)
	b.pressed.connect(action)
	root.add_child(b)
	return b

static func style(b: Button, selected: bool, primary:=false) -> void:
	var bg := Color("222833")
	var fg := MUTED
	if selected:
		bg = ACCENT if primary else Color("263e40")
		fg = INK if primary else ACCENT
	b.add_theme_stylebox_override("normal",box(bg))
	b.add_theme_color_override("font_color",fg)

static func slider(root: Node, x: int,y: int,w: int, change: Callable, timeline:=false) -> HSlider:
	var slide := HSlider.new()
	slide.min_value = 0 if timeline else -100
	slide.max_value = 1 if timeline else 100
	slide.step = .0001 if timeline else 1
	slide.position = Vector2(x,y)
	slide.size = Vector2(w,22)
	slide.focus_mode = Control.FOCUS_NONE
	slide.mouse_default_cursor_shape = Control.CURSOR_POINTING_HAND
	for part in ["slider","grabber_area","grabber_area_highlight"]:
		var bar := box(Color("404855") if part=="slider" else (Color("9ba9be") if not timeline else ACCENT),2)
		bar.content_margin_top = 2
		bar.content_margin_bottom = 2
		slide.add_theme_stylebox_override(part,bar)
	for key in ["grabber","grabber_highlight"]:
		var dot := Image.create(16,16,false,Image.FORMAT_RGBA8)
		for j in 16:
			for i in 16:
				var d := Vector2(i-7.5,j-7.5).length()
				var c := ACCENT if key=="grabber" else Color.WHITE
				c.a = 1.-smoothstep(5.6,6.7,d)
				dot.set_pixel(i,j,c)
		slide.add_theme_icon_override(key,ImageTexture.create_from_image(dot))
	slide.value_changed.connect(change)
	root.add_child(slide)
	return slide

func _draw() -> void:
	var p := Vector2(40,33)
	for i in 3:
		var a := -PI*.5+TAU*i/3.
		var points := PackedVector2Array([p])
		for j in 3:
			points.append(p+Vector2.from_angle(a+j*PI/3.)*17)
		draw_colored_polygon(points,[Color("86e4cb"),Color("47a795"),Color("dbfff6")][i])
		draw_polyline(points+PackedVector2Array([p]),INK,1.6,true)
