extends Node3D
const CLIPS = ["Stand","Walk_In_Place","Head_Turn","Hand_Signal","Jump_Roll"]
const TITLES = ["Стойка","Шаг","Поворот головы","Жест рукой","Кувырок"]
@onready var player: AnimationPlayer = $Actor.find_children("*","AnimationPlayer",true,false)[0]
@onready var bones: Skeleton3D = $Actor.find_children("*","Skeleton3D",true,false)[0]
@onready var body: MeshInstance3D = $Actor.find_children("*","MeshInstance3D",true,false)[0]
var close := false
var height := 1.7
var gallery := []
var slot := 0
var active_clip := 0

func _paint() -> void:
	var source: StandardMaterial3D = body.mesh.surface_get_material(0)
	var paint := ShaderMaterial.new()
	paint.shader = preload("res://source.gdshader")
	paint.set_shader_parameter("atlas",source.albedo_texture)
	body.set_surface_override_material(0,paint)

func _ready() -> void:
	if FileAccess.file_exists("res://gallery.json"):
		gallery = JSON.parse_string(FileAccess.get_file_as_string("res://gallery.json"))
		$Display/Help.text = "← →   Герой       1–5   Движение       T   Т-поза       F   Портрет       Пробел   Пауза       Мышь   Поворот"
		_info()
	height = body.get_aabb().size.y
	_paint()
	get_viewport().msaa_3d = Viewport.MSAA_4X
	_zoom()
	_play(0)

func _info() -> void:
	$Display/Title.text = "GD-3D   /   %02d · %02d   /   %s" % [slot+1,gallery.size(),gallery[slot].id]

func _swap(delta: int) -> void:
	if gallery.is_empty():
		return
	slot = posmod(slot+delta, gallery.size())
	var old: Node3D = $Actor
	var scene: PackedScene = load(gallery[slot].path)
	var next := scene.instantiate() as Node3D
	next.rotation = old.rotation
	remove_child(old)
	old.queue_free()
	next.name = "Actor"
	add_child(next)
	player = next.find_children("*","AnimationPlayer",true,false)[0]
	bones = next.find_children("*","Skeleton3D",true,false)[0]
	body = next.find_children("*","MeshInstance3D",true,false)[0]
	height = body.get_aabb().size.y
	_paint()
	_info()
	_zoom()
	_play(active_clip)

func _play(index: int) -> void:
	active_clip = index
	player.stop()
	player.speed_scale = 1
	if index < 0:
		bones.reset_bone_poses()
		$Display/Clip.text = "Т-поза"
		return
	var clip: String = CLIPS[index]
	player.get_animation(clip).loop_mode = Animation.LOOP_LINEAR
	player.play(clip)
	player.advance(0)
	$Display/Clip.text = TITLES[index]

func _zoom() -> void:
	$Camera.size = height * (.34 if close else 1.27)
	$Camera.position.y = height * (.90 if close else .50)

func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventMouseMotion and (event.button_mask & MOUSE_BUTTON_MASK_LEFT):
		$Actor.rotate_y(event.relative.x * .009)
	if event is InputEventKey and event.pressed and not event.echo:
		var key: int = event.physical_keycode
		if key >= KEY_1 and key <= KEY_5:
			_play(key - KEY_1)
		elif key == KEY_T:
			_play(-1)
		elif key == KEY_SPACE:
			player.speed_scale = 1 if player.speed_scale == 0 else 0
		elif key == KEY_F:
			close = not close
			_zoom()
		elif key == KEY_LEFT or key == KEY_RIGHT:
			_swap(1 if key == KEY_RIGHT else -1)
		elif key == KEY_ESCAPE:
			get_tree().quit()
