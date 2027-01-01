extends Control
## Godot is the local editor. All file processing uses the same CLI as batch builds.
const UI = preload("res://ui.gd")
const Sheet = preload("res://sheet.gd")
const Viewer = preload("res://viewer.gd")
const KEYS := ["body", "head"]
const FIT_NAMES := {"chest":"Грудь", "waist":"Талия", "hips":"Бёдра",
	"arms":"Руки", "legs":"Ноги", "depth":"Глубина"}
const SEPARATES := ["sleeves", "pants", "cargo"]
const KATE := 3
const DEMOS := ["Без фуражки", "При исполнении", "Свои листы", "Кейт · Kate"]
const REF_NAMES := ["Ref3-body.png  +  Ref1_face.png", "Ref3-body.png  +  Ref2-face.png"]
var ui := UI.new()
var python := ""
var skill := ""
var destination := ""
var sheets := {}
var demo_buttons := []
var selected := 0
var baseline := {}
var actor: LineEdit
var cm: LineEdit
var build: LineEdit
var tip: Label
var details := AcceptDialog.new()
var picker := FileDialog.new()
var file_target := ""
var editor: VBoxContainer
var result: VBoxContainer
var viewer := Viewer.new()
var save_title: Label
var save_note: Label
var counts: Label
var grid: Button
var reopen: Button
var clips: BoxContainer
var clothing := ConfirmationDialog.new()
var garments := {}
var fitting := {}
var fit_reset: Button
var angles := {}
var rest_button: Button
var compare_button: Button
var reference := Control.new()
var source_front: AtlasTexture
var busy: ColorRect
var progress: Label
var worker: Thread
var action := ""
var temp_path := ""
var project := ""
var pending_project := ""
var pending_id := ""
var pending_cm := 0.0


func _ready():
	get_window().min_size = Vector2i(950, 600)
	var options := OS.get_cmdline_user_args()
	for i in range(options.size() - 1):
		match options[i]:
			"--skill": skill = options[i + 1]
			"--python": python = options[i + 1]
			"--out": destination = options[i + 1]
	if skill.is_empty():
		skill = ProjectSettings.globalize_path("res://").path_join("../../..").simplify_path()
	var font := SystemFont.new()
	font.font_names = PackedStringArray(["Segoe UI", "Inter", "Noto Sans", "Arial"])
	theme = Theme.new()
	theme.default_font = font
	theme.default_font_size = 15
	editor = ui.row(self, 0, true)
	editor.set_anchors_and_offsets_preset(PRESET_FULL_RECT)
	var top := ui.row(ui.panel(editor, UI.NAVY, Color.TRANSPARENT, 28, 15, 0), 9)
	var logo := Control.new()
	logo.custom_minimum_size.x = 30
	top.add_child(logo)
	logo.draw.connect(func():
		var a := Vector2(14, logo.size.y * 0.5)
		for side in [-1, 1]:
			var dir: int = side * 13
			logo.draw_colored_polygon([a, a + Vector2(dir,-7), a + Vector2(dir,7), a + Vector2(0,14)], Color("5f91ff") if side < 0 else Color("81e9d4"))
		logo.draw_colored_polygon([a, a + Vector2(-13,-7), a + Vector2(0,-14), a + Vector2(13,-7)], Color.WHITE))
	ui.label(top, "GD-3D", 21, UI.WHITE, true)
	ui.label(top, "1.1", 14, Color("abc0db"), true)
	ui.space(top)
	ui.label(top, "Исходники", 14, Color("b5c7dd"))
	for i in DEMOS.size():
		demo_buttons.append(ui.button(top, DEMOS[i], load_demo.bind(i), "dark", "Заменить оба листа и их разметку"))
	var border := ui.panel(editor, Color.TRANSPARENT, Color.TRANSPARENT, 28, 18, 0)
	border.size_flags_vertical = SIZE_EXPAND_FILL
	var center := ui.row(border, 15, true)
	var title := ui.row(center)
	ui.label(title, "Разметка персонажа", 28, UI.NAVY, true)
	ui.space(title)
	reopen = ui.button(title, "Готовая модель", show_result)
	reopen.hide()
	ui.button(title, "Как размечать", help)
	ui.button(title, "Авторазметка", launch.bind("measure"), "on", "Заменить рамки на обоих листах")
	var pair := ui.row(center, 16)
	pair.size_flags_vertical = SIZE_EXPAND_FILL
	for key in KEYS:
		make_sheet(pair, key)
	tip = ui.label(center, "", 14, UI.MUTED)
	tip.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
	var settings := ui.row(ui.panel(center, UI.WHITE, UI.BORDER, 18, 14), 12)
	ui.label(settings, "ID проекта", 15, UI.NAVY, true)
	actor = ui.field(settings, "character", 185, 56)
	actor.size_flags_horizontal = SIZE_EXPAND_FILL
	actor.tooltip_text = "Строчные латинские буквы, цифры, дефис или подчёркивание"
	ui.label(settings, "Рост, см", 15, UI.NAVY, true)
	cm = ui.field(settings, "182", 85, 5)
	ui.label(settings, "Телосложение", 15, UI.NAVY, true)
	build = ui.field(settings, "1", 80, 5)
	build.tooltip_text = "Множитель ширины тела. 1 сохраняет исходные пропорции."
	ui.button(settings, "Собрать персонажа   →", launch.bind("pair"), "cta")
	make_preview()
	make_dialogs()
	load_demo(0)


func make_sheet(parent, key: String):
	var body := key == "body"
	var card = ui.panel(parent, UI.WHITE, UI.BORDER, 14, 12)
	card.size_flags_horizontal = SIZE_EXPAND_FILL
	var col := ui.row(card, 9, true)
	var row := ui.row(col, 9)
	ui.label(row, "01" if body else "02", 14, UI.BLUE, true)
	ui.label(row, "Фигура" if body else "Голова", 20, UI.NAVY, true)
	var dims := ui.label(row, "", 13, UI.MUTED)
	ui.space(row)
	if body:
		ui.button(row, "Одежда и поза", options_for_body, "quiet")
	var choose := ui.button(row, "Заменить", browse.bind(key))
	var canvas := Sheet.new()
	canvas.names = ["front", "back" if body else "left"]
	col.add_child(canvas)
	var toolbar := ui.row(col, 6)
	var first := ui.button(toolbar, "A   Анфас", select_view.bind(key, "front"))
	var second := ui.button(toolbar, "B   Спина" if body else "B   Профиль", select_view.bind(key, canvas.names[1]))
	var remove := ui.button(toolbar, "×", canvas.remove_alt, "quiet", "Убрать необязательный ракурс B")
	ui.space(toolbar)
	ui.button(toolbar, "К рамке", canvas.magnify, "quiet", "Увеличить активную рамку")
	ui.button(toolbar, "Весь лист", canvas.reset_zoom, "quiet")
	var footer := ui.row(col, 6)
	var gear := ui.button(footer, "", toggle_gear.bind(key), "quiet", "Включить или выключить элементы формы")
	if not body:
		gear.tooltip_text = "Включайте, если на листе головы уже есть фуражка и очки."
	ui.space(footer)
	var note := ui.label(footer, "", 13, UI.MUTED)
	var undo := ui.button(footer, "Отменить", canvas.restore, "quiet", "Отменить последнюю правку рамки")
	sheets[key] = {"canvas":canvas, "first":first, "second":second, "remove":remove,
		"dims":dims,"gear":gear, "choose":choose, "note":note, "undo":undo, "patrol":false}
	canvas.changed.connect(refresh.bind(key))
	canvas.picked.connect(refresh.bind(key))
	canvas.choose_file.connect(browse.bind(key))


func select_view(key: String, view: String):
	var c = sheets[key].canvas
	c.active = view
	c.queue_redraw()
	refresh(key)
	tip.text = "Выделите фигуру от макушки до подошв, включая обе руки." if key == "body" else (
		"Выделите голову от макушки до подбородка, без шеи. Для профиля выберите вид носом влево.")


func toggle_gear(key: String):
	if key == "body" and baseline.get("body", {}).get("cut") == "dress":
		options_for_body()
		return
	sheets[key].patrol = not sheets[key].patrol
	refresh(key)


func refresh(key: String):
	var s = sheets[key]
	var c = s.canvas
	s.dims.text = "%d × %d" % [c.picture.get_width(), c.picture.get_height()] if c.picture else ""
	s.dims.tooltip_text = c.source_path
	s.choose.text = "Заменить" if c.picture else "Открыть"
	ui.paint(s.first, "on" if c.active == "front" else "")
	ui.paint(s.second, "on" if c.active != "front" else "")
	s.remove.visible = c.boxes.has(c.names[1])
	s.gear.text = ("✓   " if s.patrol else "+   ") + ("Снаряжение" if key == "body" else "Фуражка и очки")
	ui.paint(s.gear, "gear" if s.patrol else "quiet")
	if key == "body":
		var dress: bool = baseline.get("body", {}).get("cut") == "dress"
		if dress:
			s.gear.text = "✓   Платье"
			ui.paint(s.gear, "gear")
		s.gear.tooltip_text = "Изменить одежду" if dress else "Включить или выключить элементы формы"
	s.undo.visible = not c.undo.is_empty()
	if c.boxes.has(c.active):
		var rect: Rect2 = c.box(c.active)
		s.note.text = "%d × %d px" % [rect.size.x, rect.size.y]
		s.note.tooltip_text = str(c.boxes[c.active])
	else:
		s.note.text = "Нарисуйте рамку" if c.picture else "PNG, JPG, WebP"


func make_dialogs():
	add_child(details)
	add_child(picker)
	add_child(clothing)
	clothing.title = "Одежда, поза и пропорции"
	var columns := ui.row(clothing, 20)
	var choices := ui.row(columns, 6, true)
	ui.label(choices, "Фигура на листе", 17, UI.WHITE, true)
	for line in [["pose", "Т-поза с разведёнными руками"], ["dress", "Короткое платье без рукавов"],
			["long_hair", "Длинные волосы до талии"],
			["pendant", "Цепочка с подвеской"],
			["sleeves", "Короткие рукава"],
			["pants", "Шорты"], ["cargo", "Накладные карманы"]]:
		var check := CheckBox.new()
		choices.add_child(check)
		check.text = line[1]
		garments[line[0]] = check
	garments.dress.toggled.connect(update_cut)
	ui.label(choices, "Платье отключает снаряжение,\nрукава, шорты и карманы.", 13, Color("bdcde4"))
	columns.add_child(VSeparator.new())
	var adjustments := ui.row(columns, 10, true)
	var title := ui.row(adjustments)
	ui.label(title, "Пропорции", 17, UI.WHITE, true)
	ui.space(title)
	fit_reset = ui.button(title, "Сбросить", reset_fit, "dark", "Вернуть все значения к 100 %")
	var controls := GridContainer.new()
	controls.columns = 3
	controls.add_theme_constant_override("h_separation", 12)
	controls.add_theme_constant_override("v_separation", 10)
	adjustments.add_child(controls)
	for key in FIT_NAMES:
		ui.label(controls, FIT_NAMES[key], 15, UI.WHITE)
		var slider := HSlider.new()
		controls.add_child(slider)
		slider.custom_minimum_size.x = 165
		slider.min_value = 80
		slider.max_value = 120
		slider.step = 1
		slider.tick_count = 5
		var value := ui.label(controls, "", 15, UI.WHITE, true)
		value.custom_minimum_size.x = 54
		value.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
		slider.value_changed.connect(func(percent): value.text = "%d %%" % roundi(percent))
		fitting[key] = slider
	reset_fit()
	ui.label(adjustments, "Для платья. 100 % сохраняет мерки с листа.", 13, Color("bdcde4"))
	clothing.ok_button_text = "Сохранить"
	clothing.cancel_button_text = "Отмена"
	clothing.confirmed.connect(save_body_options)
	picker.file_mode = FileDialog.FILE_MODE_OPEN_FILE
	picker.access = FileDialog.ACCESS_FILESYSTEM
	picker.use_native_dialog = true
	picker.filters = PackedStringArray(["*.png, *.jpg, *.jpeg, *.webp ; Изображения"])
	picker.file_selected.connect(func(path): replace_sheet(file_target, path))
	get_window().files_dropped.connect(drop_sheet)
	busy = ColorRect.new()
	busy.color = Color(UI.NAVY, 0.62)
	add_child(busy)
	busy.set_anchors_and_offsets_preset(PRESET_FULL_RECT)
	var holder := CenterContainer.new()
	busy.add_child(holder)
	holder.set_anchors_and_offsets_preset(PRESET_FULL_RECT)
	var col := ui.row(ui.panel(holder, UI.WHITE, UI.BORDER, 32, 25), 17, true)
	progress = ui.label(col, "", 20, UI.NAVY, true)
	var bar := ProgressBar.new()
	col.add_child(bar)
	bar.indeterminate = true
	bar.show_percentage = false
	bar.custom_minimum_size = Vector2(350, 8)
	bar.add_theme_stylebox_override("background", ui.style(UI.CLOUD))
	bar.add_theme_stylebox_override("fill", ui.style(UI.BLUE))
	busy.hide()


func update_cut(dress: bool):
	for key in SEPARATES:
		garments[key].disabled = dress
	garments.pendant.disabled = not dress
	garments.long_hair.disabled = not dress or not sheets.body.canvas.boxes.has("back")
	garments.long_hair.tooltip_text = "Для длинных волос выберите платье и выделите спину рамкой B."
	fit_reset.disabled = not dress
	for slider in fitting.values():
		slider.editable = dress


func reset_fit():
	for slider in fitting.values():
		slider.value = 100


func options_for_body():
	var body: Dictionary = baseline.get("body", {})
	garments.pose.button_pressed = body.get("pose", "T") == "T"
	garments.dress.button_pressed = body.get("cut") == "dress"
	update_cut(garments.dress.button_pressed)
	garments.pendant.button_pressed = body.get("pendant", false)
	garments.long_hair.button_pressed = body.get("long_hair", false) and not garments.long_hair.disabled
	garments.sleeves.button_pressed = body.get("sleeves") == "short"
	garments.pants.button_pressed = body.get("pants") == "short"
	garments.cargo.button_pressed = body.get("cargo", false)
	for key in fitting:
		fitting[key].value = 100 * body.get("fit", {}).get(key, 1.0)
	clothing.popup_centered(Vector2i(740, 420))


func save_body_options():
	var body: Dictionary = baseline.get("body", {})
	if (body.get("pose", "T") == "T") != garments.pose.button_pressed:
		body.erase("rows")
	body.pose = "T" if garments.pose.button_pressed else "A"
	body.erase("long_hair")
	body.erase("pendant")
	if garments.dress.button_pressed:
		body.cut = "dress"
		if garments.pendant.button_pressed:
			body.pendant = true
		if garments.long_hair.button_pressed and sheets.body.canvas.boxes.has("back"):
			body.long_hair = true
		sheets.body.patrol = false
		body.gear = "none"
		for key in SEPARATES:
			body.erase(key)
	else:
		body.erase("cut")
		for key in ["sleeves", "pants"]:
			body[key] = "short" if garments[key].button_pressed else "long"
		body.cargo = garments.cargo.button_pressed
	var fit := {}
	for key in fitting:
		fit[key] = roundi(fitting[key].value) / 100.0
	if not garments.dress.button_pressed or fit.values().all(func(v): return v == 1.0):
		body.erase("fit")
	else:
		body.fit = fit
	baseline["body"] = body
	refresh("body")


func notify(message: String, title := "Студия персонажа"):
	details.title = title
	details.dialog_text = message
	details.dialog_autowrap = true
	details.popup_centered(Vector2i(555, 310))


func help():
	notify("A — обязательный анфас. B — спина или профиль носом влево. Удалите B крестиком, если этого ракурса нет.\n\nФигура — от подошв до макушки, с руками. Голова — до подбородка, без шеи. Включайте «Фуражка и очки», только если они есть на листе головы.\n\nЛевой кнопкой нарисуйте рамку, передвиньте её или потяните за край. Shift позволяет рисовать поверх старой рамки. Колесо меняет масштаб, правая кнопка двигает лист.\n\nАвторазметка заменяет рамки обоих листов. Если на листе несколько рядов, проверьте, что в рамку попал нужный ракурс. Смена исходников вверху сбрасывает правки.", "Разметка двух листов")


func browse(key: String):
	file_target = key
	picker.title = "Лист фигуры" if key == "body" else "Лист головы"
	picker.popup_centered_ratio(0.7)


func drop_sheet(paths: PackedStringArray):
	if not editor.visible or busy.visible or paths.is_empty():
		return
	var key := "body" if get_local_mouse_position().x < size.x / 2 else "head"
	replace_sheet(key, paths[0])


func replace_sheet(key: String, path: String):
	if path.get_extension().to_lower() not in ["png","jpg","jpeg","webp"] or not sheets[key].canvas.set_picture(path, {}):
		notify("Выберите PNG, JPEG или WebP. Каждая сторона должна быть от 48 до 8192 пикселей, весь лист — до 20 мегапикселей.")
		return
	baseline[key] = {}
	sheets[key].patrol = false
	if selected != 2:
		actor.text = fresh("character")
	choose_demo(2)
	refresh(key)
	tip.text = "Нарисуйте рамку A, затем B при наличии второго ракурса. Можно начать с авторазметки."


func fresh(initial: String) -> String:
	var name_id := initial
	var suffix := 1
	while occupied(name_id):
		suffix += 1
		name_id = initial.left(55 - str(suffix).length()) + "_" + str(suffix)
	return name_id


func occupied(id: String) -> bool:
	var path := destination.path_join(id)
	return DirAccess.dir_exists_absolute(path) or FileAccess.file_exists(path)


func choose_demo(index: int):
	reopen.hide()
	selected = index
	for i in DEMOS.size():
		ui.paint(demo_buttons[i], "lit" if selected == i else "dark")


func valid_demo(index: int) -> bool:
	var manifest := skill.path_join("assets/pair/kate/manifest.json" if index == KATE else "assets/pair/patrol.json")
	if not FileAccess.file_exists(manifest):
		return false
	var expected = JSON.parse_string(FileAccess.get_file_as_string(manifest))
	if not expected is Dictionary:
		return false
	var files := ["body.png", "head.png" if index != 1 else "duty.png", "marks.json" if index != 1 else "duty.json"]
	if index == KATE:
		files.append_array(["kate.glb","report.json","take.json","four_views.json","studio_cyc.gdshader"])
	for file in files:
		var path := skill.path_join("assets/pair/kate" if index == KATE else "examples").path_join(file)
		if not FileAccess.file_exists(path) or not expected.get(file) is String or expected[file].length() != 64:
			return false
		if FileAccess.get_sha256(path) != expected[file]:
			return false
	return true


func source_names() -> String:
	if selected == KATE:
		return "Кейт · Kate"
	if selected < 2:
		return REF_NAMES[selected]
	return "%s  +  %s" % [sheets.body.canvas.source_path.get_file(), sheets.head.canvas.source_path.get_file()]


func load_demo(index: int):
	var examples := skill.path_join("assets/pair/kate" if index == KATE else "examples")
	if index != 2 and not valid_demo(index):
		if selected != 2:
			load_demo(2)
		tip.text = "Исходники Кейт не прошли проверку. Проверьте assets/pair/kate." if index == KATE else "Исходники патрульного не прошли проверку. Откройте свои листы или восстановите исходный комплект."
		return
	baseline = {}
	if index != 2:
		var path := examples.path_join("marks.json" if index != 1 else "duty.json")
		if not FileAccess.file_exists(path):
			load_demo(2)
			return
		baseline = JSON.parse_string(FileAccess.get_file_as_string(path))
	choose_demo(index)
	for key in KEYS:
		var file := "body.png" if key == "body" else ("head.png" if index != 1 else "duty.png")
		var section = baseline.get(key, {})
		var s = sheets[key]
		s.patrol = section.get("gear") == "patrol"
		if not s.canvas.set_picture(examples.path_join(file) if index != 2 else "", section):
			notify("Не удалось открыть " + file)
			load_demo(2)
			return
		refresh(key)
	actor.text = fresh(["solo", "duty", "character", "kate"][index])
	cm.text = str(baseline.get("cm", 182))
	build.text = str(baseline.get("body", {}).get("build", 1))
	if index == KATE:
		tip.text = "Кейт · Kate     /     Рост 170 см. Разметка уже настроена. Нажмите «Собрать персонажа»."
		return
	tip.text = ("Патрульный    ·    " + source_names() + "    ·    Колесо — масштаб, правая кнопка — перемещение листа.") if index != 2 else (
		"Откройте или перетащите оба листа в соответствующие поля. Затем нажмите «Авторазметка» или задайте рамки вручную.")


func current_marks() -> Dictionary:
	var marks := baseline.duplicate(true)
	marks["cm"] = cm.text.replace(",", ".").to_float()
	for key in KEYS:
		var s = sheets[key]
		var current: Dictionary = s.canvas.boxes
		var section: Dictionary = marks.get(key, {})
		for angle in s.canvas.names:
			if current.get(angle) != section.get(angle):
				# Other head landmarks and body rows are tied to the old crop.
				if key == "head":
					section.clear()
				else:
					section.erase("rows")
					section.erase(angle)
		section.merge(current, true)
		section.gear = "patrol" if s.patrol else "none"
		marks[key] = section
	marks.body.build = build.text.replace(",", ".").to_float()
	if not marks.body.has("back") or marks.body.get("cut") != "dress":
		marks.body.erase("long_hair")
	return marks


func launch(command: String):
	if worker:
		return
	if selected != 2 and not valid_demo(selected):
		load_demo(selected)
		return
	if not python or not destination or not skill:
		notify("Запустите студию через команду gd.py с каталогом для сохранения проектов.")
		return
	for key in KEYS:
		if not sheets[key].canvas.picture:
			notify("Нужны оба листа. Откройте фигуру и голову.")
			return
		if command == "pair" and not sheets[key].canvas.boxes.has("front"):
			notify("Выделите анфас на обоих листах или нажмите «Авторазметка».")
			return
	action = command
	if DirAccess.make_dir_recursive_absolute(destination) != OK:
		notify("Не удалось создать папку проектов. Проверьте права записи.")
		return
	temp_path = destination.path_join(".marks-" + Crypto.new().generate_random_bytes(16).hex_encode() + ".json")
	var args := PackedStringArray(["-B", skill.path_join("scripts/gd.py"), command])
	if command == "pair":
		pending_id = actor.text.strip_edges()
		var valid := RegEx.create_from_string("^[a-z][a-z0-9_-]{0,55}$")
		var reserved := RegEx.create_from_string("^(aux|con|nul|prn|com[0-9]|lpt[0-9])$")
		if not valid.search(pending_id) or reserved.search(pending_id):
			notify("Начните ID со строчной латинской буквы. Допустимы строчные латинские буквы, цифры, дефис и подчёркивание.")
			return
		if occupied(pending_id):
			notify("Такой проект уже существует. Выберите свободный ID, например " + fresh(pending_id) + ".")
			return
		var spec := current_marks()
		if not cm.text.replace(",", ".").is_valid_float() or not (spec.cm >= 120 and spec.cm <= 230):
			notify("Укажите рост от 120 до 230 сантиметров.")
			return
		if not build.text.replace(",", ".").is_valid_float() or not (spec.body.build >= 0.75 and spec.body.build <= 1.3):
			notify("Укажите телосложение от 0,75 до 1,30.")
			return
		pending_project = destination.path_join(pending_id)
		pending_cm = spec.cm
		var file := FileAccess.open(temp_path, FileAccess.WRITE)
		if not file:
			notify("Не удалось сохранить временный файл разметки.")
			return
		file.store_string(JSON.stringify(spec))
		file.close()
		args.append_array([pending_project, pending_id, "--spec", temp_path])
	else:
		args.append_array(["--out", temp_path])
	for key in KEYS:
		args.append_array(["--" + key, sheets[key].canvas.source_path])
	progress.text = "Собираем модель и риг…" if command == "pair" else "Размечаем исходные листы…"
	if get_viewport().gui_get_focus_owner():
		get_viewport().gui_get_focus_owner().release_focus()
	busy.show()
	editor.process_mode = PROCESS_MODE_DISABLED
	worker = Thread.new()
	if worker.start(execute.bind(python, args)) != OK:
		worker = null
		busy.hide()
		editor.process_mode = PROCESS_MODE_INHERIT
		discard_marks()
		notify("Не удалось запустить обработку.")


static func execute(binary: String, args: PackedStringArray) -> Dictionary:
	var output := []
	var code := OS.execute(binary, args, output, true, false)
	return {"code":code,"text":"\n".join(output).strip_edges()}


func _process(_delta):
	if not worker or worker.is_alive():
		return
	var response: Dictionary = worker.wait_to_finish()
	worker = null
	busy.hide()
	editor.process_mode = PROCESS_MODE_INHERIT
	if response.code:
		notify(response.text.right(540) if response.text else "Не удалось запустить Python.", "Ошибка обработки")
	elif action == "measure":
		var data = JSON.parse_string(FileAccess.get_file_as_string(temp_path)) if FileAccess.file_exists(temp_path) else null
		if data is Dictionary and data.has("body") and data.has("head"):
			baseline = data
			for key in KEYS:
				sheets[key].patrol = data[key].get("gear") == "patrol"
				sheets[key].canvas.set_marks(data[key])
			tip.text = "Если на листе несколько рядов, проверьте рамки. Включайте «Фуражка и очки», только если они есть на листе головы."
		else:
			notify("Команда не вернула разметку двух листов.")
	else:
		project = pending_project
		var file := project.path_join("cast/" + pending_id + ".glb")
		var ok := viewer.load_actor(file, pending_cm)
		capture_front()
		update_grid()
		save_title.text = pending_id + ".glb"
		save_note.text = source_names() + "    ·    " + project
		save_note.tooltip_text = source_names() + "\n" + project
		reopen.show()
		for button in clips.get_children():
			button.disabled = not ok or not viewer.animator or not viewer.animator.has_animation(button.name)
		actor.text = fresh(pending_id)
		show_result()
		if not ok:
			notify("Проект сохранён, но Godot не открыл модель.\n" + file)
	discard_marks()


func discard_marks():
	if temp_path and FileAccess.file_exists(temp_path):
		DirAccess.remove_absolute(temp_path)
	temp_path = ""


func _exit_tree():
	if worker:
		worker.wait_to_finish()
		discard_marks()


func make_preview():
	result = ui.row(self, 0, true)
	result.set_anchors_and_offsets_preset(PRESET_FULL_RECT)
	var header := ui.row(ui.panel(result, UI.NAVY, Color.TRANSPARENT, 24, 15, 0))
	ui.button(header, "←   К разметке", show_editor, "dark")
	save_title = ui.label(header, "", 19, UI.WHITE, true)
	save_title.size_flags_horizontal = SIZE_EXPAND_FILL
	save_title.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
	ui.button(header, "В полный рост", perspective.bind(false), "dark")
	ui.button(header, "Портрет", perspective.bind(true), "dark")
	grid = ui.button(header, "Сетка", toggle_grid, "dark", "Показать грани треугольников на модели")
	ui.button(header, "GLB", reveal.bind("glb"), "dark", "Показать модель в папке")
	ui.button(header, "Мерки", reveal.bind("marks"), "dark", "Показать разметку в папке")
	ui.button(header, "Открыть папку", func(): OS.shell_open(project), "lit")
	var views := ui.row(result, 1)
	views.size_flags_vertical = SIZE_EXPAND_FILL
	views.add_child(reference)
	reference.size_flags_horizontal = SIZE_EXPAND_FILL
	reference.clip_contents = true
	reference.draw.connect(draw_front)
	reference.hide()
	views.add_child(viewer)
	viewer.framing_changed.connect(reference.queue_redraw)
	viewer.rotated.connect(mark_angle.bind(null))
	var bottom := ui.row(ui.panel(result, UI.WHITE, UI.BORDER, 24, 12, 0), 10, true)
	var toolbar := ui.row(bottom, 6)
	ui.label(toolbar, "Ортография", 14, UI.MUTED, true)
	var titles := {0:"Анфас", -45:"Три четверти", -90:"Профиль", 180:"Спина"}
	for degrees in titles:
		angles[degrees] = ui.button(toolbar, titles[degrees], turn.bind(degrees))
	ui.space(toolbar)
	rest_button = ui.button(toolbar, "Т-поза", rest, "", "Остановить анимацию и вернуть кости в исходную позу")
	compare_button = ui.button(toolbar, "Сравнить с листом", compare, "", "Слева — рамка анфаса при сборке, справа — Т-поза модели")
	var row := ui.row(bottom)
	clips = ui.row(row, 6)
	for item in [["Stand","Стойка"],["Walk_In_Place","Ходьба"],["Head_Turn","Поворот"],["Hand_Signal","Жест"],["Jump_Roll","Кувырок"]]:
		var button := ui.button(clips, item[1], play.bind(item[0]))
		button.name = item[0]
	ui.space(row)
	ui.label(row, "Клип — анимация  ·  Мышь — поворот  ·  Колесо — масштаб", 14, UI.MUTED)
	var stats := ui.row(bottom, 18)
	save_note = ui.label(stats, "", 14, UI.MUTED)
	save_note.size_flags_horizontal = SIZE_EXPAND_FILL
	save_note.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
	counts = ui.label(stats, "", 14, UI.NAVY, true)
	result.hide()


func capture_front():
	# Keep the crop used for this build even after the user edits the sheet.
	var body = sheets.body.canvas
	source_front = AtlasTexture.new()
	source_front.atlas = body.picture
	source_front.region = body.box("front")
	source_front.filter_clip = true
	set_comparison(false)


func draw_front():
	if not source_front or not reference.visible:
		return
	var pixels := reference.size.y * viewer.bind_bounds.size.y / viewer.camera.size
	var extent := Vector2(pixels * viewer.source_aspect, pixels)
	var origin := Vector2((reference.size.x - extent.x) * 0.5,
		reference.size.y * 0.5 - pixels * (1.0 - viewer.level))
	reference.draw_rect(Rect2(Vector2.ZERO, reference.size), UI.CLOUD)
	reference.draw_texture_rect(source_front, Rect2(origin, extent), false)


func set_comparison(enabled: bool):
	reference.visible = enabled
	viewer.source_aspect = source_front.region.size.aspect() if enabled else 0.0
	ui.paint(compare_button, "gear" if enabled else "")
	viewer.frame()


func compare():
	if reference.visible:
		set_comparison(false)
	elif source_front:
		rest()
		set_comparison(true)


func mark_angle(degrees):
	for angle in angles:
		ui.paint(angles[angle], "on" if angle == degrees else "")


func turn(degrees: int):
	viewer.ortho(degrees)
	mark_angle(degrees)


func perspective(closeup: bool):
	set_comparison(false)
	viewer.pose(closeup)
	mark_angle(null)


func rest():
	viewer.rest()
	mark_angle(0)
	ui.paint(rest_button, "on")
	for button in clips.get_children():
		ui.paint(button)


func toggle_grid():
	viewer.set_grid(not viewer.wire)
	update_grid()


func update_grid():
	grid.disabled = viewer.triangles == 0
	rest_button.disabled = viewer.bones == 0
	compare_button.disabled = rest_button.disabled or not source_front
	for button in angles.values():
		button.disabled = grid.disabled
	grid.text = "✓  Сетка" if viewer.wire else "Сетка"
	ui.paint(grid, "gear" if viewer.wire else "dark")
	counts.text = "Треугольники  %d     ·     Кости  %d     ·     Клипы  %d" % [viewer.triangles, viewer.bones, viewer.clip_count]


func reveal(item: String):
	var id := project.get_file()
	var file := "cast/" + id + ".glb" if item == "glb" else "pair/" + id + "/marks.json"
	OS.shell_show_in_file_manager(project.path_join(file))


func play(clip: String):
	if viewer.animator:
		set_comparison(false)
		ui.paint(rest_button)
		viewer.animator.play(clip, 0.15)
		viewer.animator.seek(0.0, true)
		for button in clips.get_children():
			ui.paint(button, "on" if button.name == clip else "")


func show_editor():
	result.hide()
	editor.show()


func show_result():
	editor.hide()
	result.show()
	perspective(false)
	play("Stand")
