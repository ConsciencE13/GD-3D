extends Node3D
## Absolute scene time drives both the imported RIG-32 clips and local gestures.

const CLIPS := [&"Stand", &"Walk_In_Place", &"Head_Turn", &"Hand_Signal", &"Jump_Roll"]
const MANUAL := AnimationMixer.ANIMATION_CALLBACK_MODE_PROCESS_MANUAL
const IMPORT_FPS := 120.0
const Keys := preload("res://keys.gd")
const Drive := preload("res://drive.gd")

var skeleton: Skeleton3D
var model: Node3D
var gltf_state: GLTFState

var _tree: AnimationTree
var _source := AnimationNodeAnimation.new()
var _clips: Array[Dictionary] = []
var _gestures: Dictionary = {}
var _previous: Array[Transform3D] = []
var _rules: Array[Dictionary] = []
var _driven := {}
var _follow := 1.0
var _extra := {}      # добавочный поворот ведомой кости: жест дубля или форма кисти
var _written := {}    # что записал сам риг; отличие означает внешнюю правку
var _base := {}       # поза кистей после pose(), от неё считается hand_pose()


func setup(path: String, actor: Dictionary) -> String:
	if model != null:
		return "Rig already loaded"
	if path.ends_with("/actor.tscn"):
		var packed := load(path) as PackedScene
		if packed:
			model = packed.instantiate() as Node3D
	else:
		var doc := GLTFDocument.new()
		gltf_state = GLTFState.new()
		var err := doc.append_from_file(path, gltf_state)
		if err != OK:
			return "Cannot read %s (%s)" % [path, error_string(err)]
		model = doc.generate_scene(gltf_state, IMPORT_FPS, false, false) as Node3D
	if model == null:
		return "Cannot instantiate %s" % path
	add_child(model)
	var rigs := model.find_children("*", "Skeleton3D", true, false)
	var players := model.find_children("*", "AnimationPlayer", true, false)
	if rigs.size() != 1 or players.size() != 1:
		return "Expected one Skeleton3D and one AnimationPlayer in %s" % path
	skeleton = rigs[0]
	if skeleton.get_bone_count() != int(skeleton.get_meta(&"rig_bones", 32)):
		return "Expected 32 bones in %s" % path
	_rules = Drive.rules(skeleton)
	_follow = float(actor.get("rig_follow", 1.0))
	for rule in _rules:
		_driven[rule.bone] = true
	var player: AnimationPlayer = players[0]
	if player.get_animation_list().size() != CLIPS.size():
		return "Expected five RIG-32 clips in %s" % path
	for clip in CLIPS:
		if not player.has_animation(clip) or player.get_animation(clip).length <= 0.0:
			return "Missing or empty animation %s in %s" % [clip, path]
	var problem := Keys.restore_walk(gltf_state, player, skeleton) if gltf_state != null else ""
	if not problem.is_empty():
		return "%s in %s" % [problem, path]
	problem = _read_tracks(actor, player)
	if not problem.is_empty():
		return problem

	# Both kinds of actors expose a single library with the same five names.
	player.callback_mode_process = MANUAL
	player.active = false
	var graph := AnimationNodeBlendTree.new()
	_source.animation = _clips[0].clip
	graph.add_node(&"Clip", _source, Vector2(-420, 0))
	graph.add_node(&"Time", AnimationNodeTimeSeek.new(), Vector2(-180, 0))
	graph.connect_node(&"Time", 0, &"Clip")
	graph.connect_node(&"output", 0, &"Time")
	_tree = AnimationTree.new()
	_tree.name = "Motion"
	_tree.callback_mode_process = MANUAL
	_tree.deterministic = true
	_tree.tree_root = graph
	model.add_child(_tree)
	_tree.anim_player = _tree.get_path_to(player)
	_tree.active = true
	_previous.resize(skeleton.get_bone_count())
	pose(0.0)
	return ""


func _number(value: Variant) -> bool:
	return (value is int or value is float) and is_finite(float(value))


func _read_tracks(actor: Dictionary, player: AnimationPlayer) -> String:
	var events = actor.get("clips", [])
	if not events is Array:
		return "clips must be an array"
	if events.is_empty():
		events = [{"at": 0.0, "clip": "Stand"}]
	for event in events:
		if not event is Dictionary or not event.get("clip") in CLIPS:
			return "Unknown RIG-32 clip in %s" % str(event)
		for field in ["at", "fade", "speed", "offset", "offset_sec"]:
			if event.has(field) and not _number(event[field]):
				return "Expected a finite number for %s.%s" % [event.clip, field]
		if event.get("fade", 0.0) < 0.0 or not event.get("loop", true) is bool:
			return "Expected a nonnegative fade and boolean loop for %s" % event.clip
		var clip := StringName(event.clip)
		var at := float(event.get("at", 0.0))
		if not _clips.is_empty() and at <= _clips.back().at:
			return "Clip start times must increase"
		_clips.append({
			"clip": clip, "at": at, "length": player.get_animation(clip).length,
			"fade": float(event.get("fade", 0.0)), "speed": float(event.get("speed", 1.0)),
			"offset": float(event.get("offset", event.get("offset_sec", 0.0))),
			"loop": event.get("loop", true)
		})

	var bones = actor.get("bones", {})
	if not bones is Dictionary:
		return "bones must be a dictionary"
	for bone in bones:
		if not (bone is String or bone is StringName):
			return "Expected a RIG-32 bone name"
		var index := skeleton.find_bone(bone)
		if index < 0:
			return "Unknown RIG-32 bone %s" % bone
		if not bones[bone] is Array or bones[bone].is_empty():
			return "Missing keys for %s" % bone
		var keys: Array[Dictionary] = []
		for key in bones[bone]:
			if not key is Array or key.size() != 4 or not key.all(_number):
				return "Expected [seconds, x, y, z] for %s" % bone
			var at := float(key[0])
			if not keys.is_empty() and at <= keys.back().at:
				return "Key times must increase for %s" % bone
			var euler := Vector3(key[1], key[2], key[3]) * (PI / 180.0)
			keys.append({"at": at, "rotation": Quaternion.from_euler(euler)})
		_gestures[index] = keys
	return ""


func _sample(event: Dictionary, t: float) -> void:
	var local := (t - float(event.at)) * float(event.speed) + float(event.offset)
	local = fposmod(local, event.length) if event.loop else clampf(local, 0.0, event.length)
	# Some channels are absent even across all five clips, e.g. Hips rotation.
	# Reset them too, so a gesture cannot feed back into the next sample.
	skeleton.reset_bone_poses()
	_source.animation = event.clip
	_tree.set("parameters/Time/seek_request", local)
	_tree.advance(0.0)


func pose(t: float) -> void:
	_time = t
	# Find the oldest clip that still contributes, including overlapping fades.
	var last := _clips.size() - 1
	while last > 0 and t < _clips[last].at:
		last -= 1
	var first := last
	while first > 0 and t < _clips[first].at + _clips[first].fade:
		first -= 1
	_sample(_clips[first], t)
	for i in range(first + 1, last + 1):
		var incoming := _clips[i]
		var weight := smoothstep(0.0, incoming.fade, t - incoming.at)
		if weight <= 0.0:
			continue
		for joint in _previous.size():
			_previous[joint] = skeleton.get_bone_pose(joint)
		_sample(incoming, t)
		# Transform3D uses shortest-arc slerp between the two local orientations.
		for joint in _previous.size():
			var current := skeleton.get_bone_pose(joint)
			skeleton.set_bone_pose(joint, _previous[joint].interpolate_with(current, weight))
	_extra = {}
	for joint in _gestures:
		if _driven.has(joint):
			_extra[joint] = _gesture(_gestures[joint], t)
			continue
		var base := skeleton.get_bone_pose_rotation(joint)
		var delta := _gesture(_gestures[joint], t)
		skeleton.set_bone_pose_rotation(joint, (base * delta).normalized())
	# Фаланги и скручивание следуют старым костям уже с учётом жеста.
	_written.clear()
	refresh_derived()
	for joint in _hand_bones():
		_base[joint] = skeleton.get_bone_pose_rotation(joint)


## Пересчитать фаланги, скручивание и веки после внешней правки костей или IK.
## Можно вызывать сколько угодно раз. Ведомая кость, которую после pose() изменили снаружи,
## остаётся как есть. Имена в keep тоже не трогаются, даже если совпали с прежним значением.
func refresh_derived(keep: Array = []) -> void:
	for rule in _rules:
		var i: int = rule.bone
		var now := skeleton.get_bone_pose_rotation(i)
		if keep.has(skeleton.get_bone_name(i)) or (_written.has(i) and not _same(now, _written[i])):
			continue
		var q := Drive.value(rule, skeleton.get_bone_pose_rotation(rule.source), _follow)
		if _extra.has(i):
			q = (q * _extra[i]).normalized()
		skeleton.set_bone_pose_rotation(i, q)
		_written[i] = skeleton.get_bone_pose_rotation(i)


static func _same(a: Quaternion, b: Quaternion) -> bool:
	return absf(a.dot(b)) > 1.0 - 1e-7


func _hand_bones(side := "") -> Array[int]:
	var out: Array[int] = []
	for s in ([".R", ".L"] if side == "" else [side]):
		for finger in Drive.FINGERS:
			for k in ["", "2", "3"]:
				var i := skeleton.find_bone(finger + k + s)
				if i >= 0:
					out.append(i)
	return out


## Именованная форма кисти: relaxed, fist, point, pinch, grip, glass, phone_hold, phone_selfie, phone_call, flip, flip_open.
## side "L" или "R". amount 0 оставляет позу клипа, 1 ставит форму целиком. diameter в метрах для grip.
## Вызывай после pose(). Повторный вызов с теми же числами даёт ту же позу. false при неизвестном имени.
func hand_pose(side: String, shape: String, amount := 1.0, diameter := 0.04) -> bool:
	var s := "." + side.trim_prefix(".")
	var size := hand_size(side)
	var form := Drive.hand(shape, diameter / maxf(size, 1e-6) * 1000.0)
	if form.is_empty() or not s in [".L", ".R"]:
		push_error("Нет формы кисти %s или стороны %s" % [shape, side])
		return false
	amount = clampf(amount, 0.0, 1.0)
	for i in _hand_bones(s):
		var name := skeleton.get_bone_name(i).trim_suffix(s)
		var goal := Drive.euler(form.bones.get(name, [0, 0, 0]), s)
		if _driven.has(i):
			var gesture: Quaternion = _gesture_of(i)
			_extra[i] = gesture.slerp(goal, amount)
			_written.erase(i)
		else:
			skeleton.set_bone_pose_rotation(i, (_base.get(i, Quaternion.IDENTITY) as Quaternion).slerp(goal, amount))
	refresh_derived()
	return true


var _time := 0.0

func _gesture_of(i: int) -> Quaternion:
	return _gesture(_gestures[i], _time) if _gestures.has(i) else Quaternion.IDENTITY


## Во сколько раз кисть актёра больше эталонной (длина 180 мм), без масштаба узла.
func hand_size(side: String) -> float:
	var s := "." + side.trim_prefix(".")
	var i := skeleton.find_bone("Middle" + s)
	return skeleton.get_bone_rest(i).origin.length() / (0.0873 if _rules.size() > 0 else 0.0908)


## Куда поставить предмет относительно кости Hand: центр в метрах, ось предмета по Z с наклоном turn формы.
## Для grip передай тот же diameter. У форм без предмета возвращает точку между подушечками или центр ладони.
func hand_object(side: String, shape: String, diameter := 0.04) -> Transform3D:
	var s := "." + side.trim_prefix(".")
	var size := hand_size(side)
	var form := Drive.hand(shape, diameter / maxf(size, 1e-6) * 1000.0)
	var at: Array = form.get("at", [-70, -28, 0])
	return Transform3D(Basis(Drive.euler(form.get("turn", [0, 0, 0]), s)), Vector3(at[0] * (1.0 if s == ".R" else -1.0), at[1], at[2]) * size * 0.001)


func _gesture(keys: Array[Dictionary], t: float) -> Quaternion:
	if t <= keys[0].at:
		return keys[0].rotation
	for i in range(1, keys.size()):
		if t < keys[i].at:
			var a := keys[i - 1]
			var b := keys[i]
			return a.rotation.slerp(b.rotation, smoothstep(a.at, b.at, t))
	return keys.back().rotation
