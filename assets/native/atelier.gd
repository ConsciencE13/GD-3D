extends Control
const UI := preload("res://native/desk.gd")
const Profile := preload("res://native/profile.gd")
const ImportProfile := preload("res://native/import_profile.gd")
const Surface := preload("res://skin.gd")
const Actor := preload("res://native/actor.gd")
const NAMES := {"chest":"Грудная клетка", "waist":"Талия", "hips":"Бёдра", "depth":"Глубина корпуса", "arms":"Объём рук",
	"width":"Ширина лица","jaw":"Линия челюсти","nose":"Выступ носа","eyes":"Размер глаз","spacing":"Расстояние между глазами","smile":"Улыбка","brow":"Наклон бровей"}
const CLIPS := ["","Stand","Walk_In_Place","Head_Turn","Hand_Signal","Jump_Roll"]
const ANGLES := [0.,-38.,-90.,180.]
var alias: String
var folder: String
var source: String
var design: Dictionary
var refs: Array = []
var photo := -1
var split := false
var portrait := true
var direction := 0
var turn_reference := ""
var angle := 0.
var zoom := 1.
var pan := 0.
var s := 1.
var mode := 0
var playing := false
var seconds := 0.
var duration := 1.
var actor: Actor
var skel: Skeleton3D
var player: AnimationPlayer
var camera: Camera3D
var viewport: SubViewport
var screen: TextureRect
var reference: TextureRect
var original: Label
var caption: Label
var hint: Label
var reference_bg: Panel
var pages: Array[Button] = []
var directions: Array[Button] = []
var clips: Array[Button] = []
var compare: Button
var photos: Button
var timeline: HSlider
var time: Label
var play: Button
var controls: Control
var result: Label
var fields := {}
var saved: Dictionary
var cache := {}
var dragging := false
var profile_path: String
var initial_hash: String
var whole := false
var wire: MeshInstance3D
var wire_button: Button
var profile_picker: FileDialog
var source_mesh: ArrayMesh
var part_menu: PopupMenu
var speech_preview := 0
var disabled := {}
const GROUP_LABELS := {"skin":"Кожа","hair":"Волосы","headset":"Гарнитура","shirt":"Поло","pants":"Брюки","footwear":"Обувь"}

func _ready() -> void:
	if "--gd-job" in OS.get_cmdline_user_args():
		get_tree().change_scene_to_file.call_deferred("res://stage.tscn")
		return
	var take: Dictionary = JSON.parse_string(FileAccess.get_file_as_string("res://take.json"))
	alias = take.actors[0].cast
	folder = "res://cast/"+alias+"/"
	source = "res://source/"+alias+"/"
	profile_path = folder+"profile.tres"
	initial_hash = FileAccess.get_sha256(profile_path)
	design = JSON.parse_string(FileAccess.get_file_as_string(source+"design.json"))
	if FileAccess.file_exists(source+"refs.json"):
		refs = JSON.parse_string(FileAccess.get_file_as_string(source+"refs.json")).entries
	split = refs.size()>=2
	s = float(design.cm)/176.9
	if not make_world():
		UI.label(self,"Не удалось открыть нативного персонажа. Проверьте cast.json и ресурсы.",44,110,1150,48,22)
		return
	saved = actor.profile.values()
	make_ui()
	get_window().files_dropped.connect(drop_profile)
	page(true)
	select_clip(0)

func make_world() -> bool:
	viewport = SubViewport.new()
	viewport.size = Vector2i(892,514)
	viewport.own_world_3d = true
	viewport.msaa_3d = Viewport.MSAA_4X
	viewport.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	add_child(viewport)
	var world := Node3D.new()
	viewport.add_child(world)
	var scene := load(folder+"actor.tscn") as PackedScene
	if scene==null:
		return false
	actor = scene.instantiate() as Actor
	if actor==null or not actor.profile:
		return false
	world.add_child(actor)
	skel = actor.get_node("Skeleton3D")
	player = actor.get_node("AnimationPlayer")
	player.callback_mode_process = AnimationMixer.ANIMATION_CALLBACK_MODE_PROCESS_MANUAL
	Surface.capture(actor,null)
	Surface.apply(actor,"source")
	camera = Camera3D.new()
	camera.projection = Camera3D.PROJECTION_ORTHOGONAL
	camera.near = .02
	camera.far = 20.
	world.add_child(camera)
	var bg := MeshInstance3D.new()
	var quad := QuadMesh.new()
	quad.size = Vector2(15.,15.)
	bg.mesh = quad
	var mat := ShaderMaterial.new()
	mat.shader = preload("res://native/backdrop.gdshader")
	bg.material_override = mat
	bg.position.z = -3.
	world.add_child(bg)
	return true

func make_ui() -> void:
	UI.rect(self,UI.INK,0,0,1280,720)
	UI.rect(self,Color("181d26"),898,66,382,654)
	UI.rect(self,UI.LINE,0,65,1280,1)
	var icon := UI.new()
	add_child(icon)
	UI.label(self,"GD-3D",70,11,98,43,24,UI.FG,true)
	UI.rect(self,UI.LINE,177,20,1,26)
	UI.label(self,"Редактор персонажа",198,13,253,40,17,UI.MUTED)
	var title: String = {"kate":"Кейт","relay":"Релей","lina":"Лина"}.get(alias,alias.capitalize())
	UI.label(self,title,478,12,140,41,18,UI.FG,true,2)
	UI.label(self,"RIG-32",630,14,76,38,13,UI.ACCENT,true)
	compare = UI.button(self,"Референс",706,14,112,38,toggle_reference)
	photos = UI.button(self,"Фото",826,14,88,38,next_photo)
	photos.visible = refs.size()>2
	compare.visible = refs.size()>1
	if design.has("parts") and refs.is_empty():
		source_mesh=skel.get_node("Body").mesh
		var details := UI.button(self,"Детали  ▾",712,14,116,38,open_parts)
		details.tooltip_text="Состав модели. Под некоторыми предметами нет полной поверхности тела."
		var speech := UI.button(self,"Речь",838,14,96,38,cycle_speech)
		speech.tooltip_text="Улыбка → А → У → И → М. Для реплики со звуком откройте дубль."
		part_menu=PopupMenu.new()
		part_menu.hide_on_checkable_item_selection=false
		part_menu.id_pressed.connect(set_part)
		add_child(part_menu)
		fill_parts()
	UI.button(self,"Открыть дубль",1093,14,162,38,open_stage)
	wire_button = UI.button(self,"Сетка",961,14,92,38,toggle_wire)
	reference_bg = UI.rect(self,Color("454344"),0,66,446,514)
	reference = TextureRect.new()
	reference.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
	reference.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
	reference.mouse_default_cursor_shape = Control.CURSOR_POINTING_HAND
	reference.tooltip_text = "Нажмите, чтобы открыть весь лист или вернуться к ракурсу"
	reference.gui_input.connect(expand_sheet)
	add_child(reference)
	screen = TextureRect.new()
	screen.texture = viewport.get_texture()
	screen.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
	screen.mouse_default_cursor_shape = Control.CURSOR_DRAG
	screen.gui_input.connect(orbit)
	add_child(screen)
	original = UI.label(self,"",24,77,403,28,12,UI.FG,true)
	caption = UI.label(self,"МОДЕЛЬ",475,77,400,28,12,UI.FG,true)
	hint = UI.label(self,"",20,536,410,32,13,UI.FG)
	for i in ANGLES.size():
		directions.append(UI.button(self,["Анфас","3/4","Профиль","Спина"][i],22+105*i,593,97,34,orient.bind(i)))
	UI.label(self,"Мышь — поворот   ·   Колесо — масштаб",457,592,415,34,13,UI.MUTED,false,2)
	UI.rect(self,UI.LINE,22,638,850,1)
	var titles := ["Т-поза","Стойка","Шаг","Поворот","Жест","Кувырок"]
	for i in CLIPS.size():
		clips.append(UI.button(self,titles[i],22+i*92,658,85,36,select_clip.bind(i)))
	play = UI.button(self,"▶",592,658,46,36,toggle_play,17)
	timeline = UI.slider(self,652,665,134,scrub,true)
	time = UI.label(self,"0.00 с",790,658,82,36,14,UI.FG,false,2)
	pages.append(UI.button(self,"Тело",924,87,160,42,page.bind(false),16))
	pages.append(UI.button(self,"Лицо",1092,87,161,42,page.bind(true),16))
	controls = Control.new()
	add_child(controls)
	UI.rect(self,UI.LINE,924,578,329,1)
	result = UI.label(self,"",924,583,330,33,13,UI.MUTED)
	UI.button(self,"Сбросить",924,623,94,42,reset_page)
	var load_button := UI.button(self,"Из HTML",1026,623,98,42,choose_profile)
	load_button.tooltip_text = "Выберите JSON из HTML-редактора или перетащите файл в окно"
	var save_button := UI.button(self,"Сохранить",1132,623,121,42,save,16)
	UI.style(save_button,true,true)
	UI.label(self,"Ctrl + S   Сохранить     /     Пробел   Пауза",924,676,340,26,12,UI.MUTED)

func page(face: bool) -> void:
	portrait = face
	photo = -1
	for i in pages.size():
		UI.style(pages[i],i==int(face),true)
	for item in controls.get_children():
		controls.remove_child(item)
		item.queue_free()
	fields.clear()
	var keys := Profile.FACE if face else Profile.BODY
	var y := 149 if face else 156
	for key in keys:
		UI.label(controls,NAMES[key],925,y,267,24,15,UI.FG)
		var value := UI.label(controls,"",1191,y,60,24,14,UI.ACCENT,true,2)
		var slider := UI.slider(controls,919,y+24,340,adjust.bind(key))
		fields[key]=[slider,value]
		set_field(key,actor.profile.get(key))
		y+=60 if face else 78
	show_reference()
	orient(0)
	status()

func set_field(key: String, value: int) -> void:
	fields[key][0].set_value_no_signal(value)
	fields[key][1].text = ("%+d" % value if value!=0 else "0")+" %"

func adjust(value: float, key: String) -> void:
	actor.profile.set(key,roundi(value))
	if wire:
		wire.set_blend_shape_value(Profile.KEYS.find(key),value*.01)
	set_field(key,roundi(value))
	status()

func status() -> void:
	var dirty: bool = saved!=actor.profile.values()
	result.text = "Есть несохранённые изменения" if dirty else "Параметры сохранены"
	result.add_theme_color_override("font_color",Color("f6c393") if dirty else UI.MUTED)

func reset_page() -> void:
	for key in fields:
		adjust(0,key)

func choose_profile() -> void:
	if not profile_picker:
		profile_picker = FileDialog.new()
		profile_picker.access = FileDialog.ACCESS_FILESYSTEM
		profile_picker.file_mode = FileDialog.FILE_MODE_OPEN_FILE
		profile_picker.title = "Открыть профиль из HTML-редактора"
		profile_picker.add_filter("*.json","Профиль GD-3D")
		profile_picker.file_selected.connect(import_profile)
		add_child(profile_picker)
		var downloads := OS.get_system_dir(OS.SYSTEM_DIR_DOWNLOADS)
		if DirAccess.dir_exists_absolute(downloads):
			profile_picker.current_dir = downloads
	profile_picker.popup_centered_ratio(0.75)

func drop_profile(paths: PackedStringArray) -> void:
	if paths.size() != 1:
		result.text = "Перетащите один файл JSON"
		result.add_theme_color_override("font_color",Color("ffac9a"))
		return
	import_profile(paths[0])

func import_profile(path: String) -> void:
	var loaded := ImportProfile.read_profile(path,alias)
	if loaded.has("error"):
		result.text = loaded.error
		result.add_theme_color_override("font_color",Color("ffac9a"))
		return
	for key in Profile.KEYS:
		var value := int(loaded.values[key])
		actor.profile.set(key,value)
		if wire:
			wire.set_blend_shape_value(Profile.KEYS.find(key),value*.01)
		if fields.has(key):
			set_field(key,value)
	status()
	result.text = "Импортировано. Нажмите «Сохранить»" if saved != actor.profile.values() else "Профиль совпадает с сохранённым"

func save() -> void:
	var error := ImportProfile.save_checked(profile_path,actor.profile,initial_hash)
	if not error.is_empty():
		result.text = error
		result.add_theme_color_override("font_color",Color("ffac9a"))
		return
	initial_hash = FileAccess.get_sha256(profile_path)
	saved = actor.profile.values()
	status()
	result.text = "Сохранено в profile.tres"

func toggle_reference() -> void:
	split = not split or photo>=0
	photo = -1
	show_reference()

func next_photo() -> void:
	split = true
	photo = (photo+1)%(refs.size()-2)
	show_reference()

func expand_sheet(event: InputEvent) -> void:
	if event is InputEventMouseButton and event.button_index==MOUSE_BUTTON_LEFT and event.pressed and photo<0:
		whole=not whole
		show_reference()

func show_reference() -> void:
	UI.style(compare,split and photo<0)
	UI.style(photos,photo>=0)
	photos.text = ("Фото %d" % (photo+1)) if photo>=0 else "Фото"
	for item in [original,reference,reference_bg,hint]:
		item.visible = split
	var start := 448 if split else 0
	screen.position = Vector2(start,66)
	screen.size = Vector2(896-start,514)
	viewport.size = Vector2i(screen.size)
	caption.position.x = start+24
	update_camera()
	if not split:
		return
	var idx := (photo+2) if photo>=0 else int(portrait)
	var row: Dictionary = refs[idx]
	original.text = ("ФОТО  /  %02d" % (1+photo)) if photo>=0 else ("ЛИСТ  /  ЛИЦО" if portrait else "ЛИСТ  /  ТЕЛО")
	if not cache.has(idx):
		var path: String = source+row.file
		if FileAccess.get_sha256(path)!=row.sha256:
			reference.texture = null
			hint.text = "Исходник изменён. Проверьте файл."
			return
		var image := Image.load_from_file(ProjectSettings.globalize_path(path))
		if image==null:
			return
		cache[idx] = ImageTexture.create_from_image(image)
	var sheet: Texture2D = cache[idx]
	hint.text = ""
	reference.position = Vector2(9,107)
	reference.size = Vector2(428,454)
	if photo>=0 or whole:
		reference.texture = sheet
		return
	var marks: Dictionary = (design.head if portrait else design.body).merged(row.get("views",{}))
	var view: String = (["front","quarter","left","back"] if portrait else ["front","quarter","side","back"])[direction]
	if mode==3 and direction==0 and portrait and marks.has(turn_reference):
		view=turn_reference
		original.text += "     •     3/4"
	if not portrait and direction==0 and mode!=0 and marks.has("stand"):
		view="stand"
	if not marks.has(view):
		view = "front"
	var b: Array = marks[view]
	var r := Rect2(b[0],b[1],b[2]-b[0],b[3]-b[1])
	if portrait:
		r = r.grow_individual(.21*r.size.x,0,.21*r.size.x,.45*r.size.y)
		if design.has("figure") and str(design.figure).begins_with("woman"):
			r.size.y=minf(r.size.y,433.-r.position.y)
	if view=="front" and direction!=0:
		hint.text = "На листе показан анфас"
	if not portrait and view=="front":
		original.text = "ЛИСТ  /  ТЕЛО     •     %d см" % int(design.cm)
	var region := AtlasTexture.new()
	region.atlas = sheet
	region.region = r.intersection(Rect2(Vector2.ZERO,sheet.get_size()))
	region.filter_clip = true
	reference.texture = region
	update_camera()

func orient(i: int) -> void:
	whole=false
	direction = i
	angle = ANGLES[i]
	zoom = 1.
	pan = 0.
	for j in ANGLES.size():
		UI.style(directions[j],i==j)
	show_reference()

func orbit(event: InputEvent) -> void:
	if event is InputEventMouseButton:
		if event.button_index==MOUSE_BUTTON_LEFT:
			dragging=event.pressed
		if event.pressed and event.button_index in [MOUSE_BUTTON_WHEEL_UP,MOUSE_BUTTON_WHEEL_DOWN]:
			zoom = clampf(zoom*(.9 if event.button_index==MOUSE_BUTTON_WHEEL_UP else 1.11),.49,2.1)
	if event is InputEventMouseMotion and dragging:
		angle += event.relative.x*.52
		pan = clampf(pan+event.relative.y*camera.size/514.,-1.3,1.)
		for button in directions:
			UI.style(button,false)
	update_camera()

func update_camera() -> void:
	actor.rotation.y = deg_to_rad(angle)
	var h := .46 if portrait else 2.04
	var center := (1.586 if portrait else .90)
	if split and photo<0 and not whole:
		# Match the actual crop in pixels, from the crown to the floor
		# or from the crown to the lower edge of the chin on the face sheet.
		var box: Array = design.head.front if portrait else design.body.front
		var pixels := 454./1.45 if portrait else 454.
		# AtlasTexture keeps its aspect ratio. A wide profile may be
		# limited by the panel width instead of its height.
		if portrait and reference.texture is AtlasTexture:
			var rect := (reference.texture as AtlasTexture).region
			pixels=minf(pixels,428.*rect.size.y/(1.45*rect.size.x))
		if not portrait and direction==0 and mode==0:
			pixels=minf(pixels,428.*(box[3]-box[1])/(box[2]-box[0]))
		var physical := .254 if portrait else 1.769
		h=physical*514./pixels
		center=1.769-physical*(.5-11./pixels+(.225 if portrait else 0.))
	if not portrait and mode==5:
		h = 2.48
	camera.size = h*s*zoom
	camera.position = Vector3(0,center*s+pan,3.)

func select_clip(i: int) -> void:
	mode = i
	for j in CLIPS.size():
		UI.style(clips[j],j==i)
	player.stop()
	skel.reset_bone_poses()
	seconds = 0.
	playing = i!=0
	if i:
		player.play(CLIPS[i])
		duration = player.current_animation_length
		player.seek(0,true)
		if i in [2,5] and portrait:
			page(false)
	elif not portrait:
		orient(direction)
	show_reference()
	sample()

func toggle_play() -> void:
	if mode==0:
		select_clip(1)
		return
	playing=not playing
	sample()

func scrub(t: float) -> void:
	if not mode:
		timeline.set_value_no_signal(0)
		return
	playing=false
	seconds=t*duration
	sample()

func sample() -> void:
	if mode:
		player.seek(seconds,true)
	Surface.frame_hair(actor,skel,not wire or not wire.visible)
	if source_mesh:
		Surface.speak(actor,skel,[0.,.94,.94,.76,0.][speech_preview],"relay",[0.,0.,-1.,1.,0.][speech_preview],1. if speech_preview==4 else 0.)
	var wanted := ""
	if mode==3 and direction==0 and portrait:
		var yaw := rad_to_deg(skel.get_bone_global_pose(skel.find_bone("Head")).basis.get_euler().y)
		if absf(yaw)>19.:
			wanted = "quarter_r" if yaw>0 else "quarter"
	if wanted!=turn_reference:
		turn_reference=wanted
		show_reference()
	time.text = "%.2f с" % seconds
	play.text = "Ⅱ" if playing else "▶"
	timeline.set_value_no_signal(seconds/duration)

func _process(delta: float) -> void:
	if playing:
		seconds=fposmod(seconds+delta,duration)
		sample()

func cycle_speech() -> void:
	speech_preview=(speech_preview+1)%5
	sample()
	result.text=["Улыбка","Открытая гласная · А","Округлённая · У","Широкая · И","Смыкание губ · М"][speech_preview]

func fill_parts() -> void:
	part_menu.clear()
	part_menu.add_item("Показать всё",0)
	for section in GROUP_LABELS:
		var id: int=100+GROUP_LABELS.keys().find(section)
		part_menu.add_check_item(GROUP_LABELS[section],id)
		part_menu.set_item_checked(part_menu.item_count-1,true)
		for i in design.parts.size():
			var piece: Dictionary=design.parts[i]
			if piece.section==section:
				part_menu.add_check_item("    "+piece.title,1+i)
				part_menu.set_item_checked(part_menu.item_count-1,true)

func open_parts() -> void:
	part_menu.popup(Rect2i(get_window().position+Vector2i(672,52),Vector2i(340,552)))

func set_part(id: int) -> void:
	var group: String=GROUP_LABELS.keys()[id-100] if id>=100 else ""
	var show := id==0 or not part_menu.is_item_checked(part_menu.get_item_index(id))
	var keep := PackedInt32Array()
	var data := source_mesh.surface_get_arrays(0)
	var hidden := {}
	for i in design.parts.size():
		var part: Dictionary=design.parts[i]
		if id==0 or id==i+1 or part.section==group:
			if show:
				disabled.erase(i)
			else:
				disabled[i]=true
		part_menu.set_item_checked(part_menu.get_item_index(1+i),not disabled.has(i))
		if disabled.has(i):
			hidden[part.section]=true
		else:
			keep.append_array(data[Mesh.ARRAY_INDEX].slice(int(part.start),int(part.start+part.count)))
	for i in GROUP_LABELS.size():
		part_menu.set_item_checked(part_menu.get_item_index(100+i),not hidden.has(GROUP_LABELS.keys()[i]))
	var body := skel.get_node("Body") as MeshInstance3D
	var lines_on := wire!=null and wire.visible
	if wire!=null:
		wire.queue_free()
		wire=null
	body.visible=not keep.is_empty()
	var material := actor.get_meta("psx_skin") as ShaderMaterial
	if disabled.is_empty() or keep.is_empty():
		body.mesh=source_mesh
	else:
		var filtered := ArrayMesh.new()
		filtered.blend_shape_mode=source_mesh.blend_shape_mode
		for i in source_mesh.get_blend_shape_count():
			filtered.add_blend_shape(source_mesh.get_blend_shape_name(i))
		# ANGLE can rebase gl_VertexID to the lowest active index. Include
		# the origin as a zero-area primitive for the rest-colour lookup.
		data[Mesh.ARRAY_INDEX]=PackedInt32Array([0,0,0])+keep
		filtered.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES,data,source_mesh.surface_get_blend_shape_arrays(0))
		filtered.surface_set_material(0,source_mesh.surface_get_material(0))
		body.mesh=filtered
	body.set_surface_override_material(0,material)
	body.material_override=material
	actor.refresh()
	if lines_on and body.visible:
		toggle_wire()
	result.text="Видимость только для просмотра"

func _unhandled_key_input(event: InputEvent) -> void:
	if not actor or not event.pressed or event.echo:
		return
	if event.keycode==KEY_SPACE:
		toggle_play()
	if event.keycode==KEY_S and event.ctrl_pressed:
		save()

func open_stage() -> void:
	if saved!=actor.profile.values():
		result.text = "Перед просмотром сохраните правки"
		return
	get_tree().change_scene_to_file("res://stage.tscn")

func toggle_wire() -> void:
	var body := skel.get_node("Body") as MeshInstance3D
	if wire:
		wire.visible = not wire.visible
		UI.style(wire_button,wire.visible)
		sample()
		return
	# Explicit edges work with ANGLE, where polygon wireframe can draw solid triangles.
	var mesh := body.mesh as ArrayMesh
	var arrays := mesh.surface_get_arrays(0)
	var idx: PackedInt32Array = arrays[Mesh.ARRAY_INDEX]
	var edges := PackedInt32Array()
	for i in range(0,idx.size(),3):
		edges.append_array(PackedInt32Array([idx[i],idx[i+1],idx[i+1],idx[i+2],idx[i+2],idx[i]]))
	arrays[Mesh.ARRAY_INDEX]=edges
	arrays[Mesh.ARRAY_TANGENT]=null
	var lines := ArrayMesh.new()
	for i in mesh.get_blend_shape_count():
		lines.add_blend_shape(mesh.get_blend_shape_name(i))
	var shapes := mesh.surface_get_blend_shape_arrays(0)
	for row in shapes:
		row[Mesh.ARRAY_TANGENT] = null
	lines.blend_shape_mode = mesh.blend_shape_mode
	lines.add_surface_from_arrays(Mesh.PRIMITIVE_LINES,arrays,shapes)
	wire=MeshInstance3D.new()
	wire.mesh=lines
	wire.skin=body.skin
	skel.add_child(wire)
	wire.skeleton = NodePath("..")
	skel.set_bone_pose_position(0,skel.get_bone_pose_position(0))
	sample()
	for i in mesh.get_blend_shape_count():
		wire.set_blend_shape_value(i,body.get_blend_shape_value(i))
	var mat := ShaderMaterial.new()
	var shader := Shader.new()
	shader.code = "shader_type spatial; render_mode unshaded,cull_disabled,depth_draw_never; void vertex(){ VERTEX += normalize(INV_VIEW_MATRIX[2].xyz * mat3(MODEL_MATRIX))*.0007; } void fragment(){ ALBEDO = vec3(0.03,0.19,0.17); ALPHA = 0.5; }"
	mat.shader = shader
	wire.material_override = mat
	UI.style(wire_button,true)
