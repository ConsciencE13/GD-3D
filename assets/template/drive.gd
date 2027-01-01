extends RefCounted
## Ведомые кости уровней hands и full. Формула совпадает с scripts/rig_levels.py drive().
## rules хранятся в метаданных скелета rig_drive: bone, source, axis, gain, back, min, max.

static func rules(skeleton: Skeleton3D) -> Array[Dictionary]:
	var out: Array[Dictionary] = []
	for row in skeleton.get_meta(&"rig_drive", []):
		var bone := skeleton.find_bone(row.bone)
		var source := skeleton.find_bone(row.source)
		if bone < 32 or source < 0:
			push_error("Неверное правило рига: " + str(row))
			continue
		out.append({"bone": bone, "source": source, "gain": float(row.gain), "back": float(row.back),
			"axis": Vector3(row.axis[0], row.axis[1], row.axis[2]).normalized(),
			"min": deg_to_rad(row.min), "max": deg_to_rad(row.max)})
	return out

static func value(rule: Dictionary, q: Quaternion, follow := 1.0) -> Quaternion:
	var angle := wrapf(2.0 * atan2(Vector3(q.x, q.y, q.z).dot(rule.axis), q.w), -PI, PI)
	angle *= (rule.gain if angle >= 0.0 else rule.back) * follow
	return Quaternion(rule.axis, clampf(angle, rule.min, rule.max))

const FINGERS := ["Thumb", "Index", "Middle", "Ring", "Little"]
static var _book := {}

## Форма из hands.json. У grip углы берутся между соседними диаметрами, мм эталонной кисти.
static func hand(shape: String, mm := 40.0) -> Dictionary:
	if _book.is_empty():
		_book = JSON.parse_string(FileAccess.get_file_as_string("res://hands.json"))
	if shape == "note" or not _book.has(shape):
		return {}
	var item: Dictionary = _book[shape]
	if not item.has("steps"):
		return item
	var steps: Array = item.steps
	mm = clampf(mm, steps[0].mm, steps[-1].mm)
	var k := 1
	while k < steps.size() - 1 and mm > steps[k].mm:
		k += 1
	var a: Dictionary = steps[k - 1]
	var b: Dictionary = steps[k]
	var t := (mm - float(a.mm)) / (float(b.mm) - float(a.mm))
	var bones := {}
	for name in a.bones:
		var p: Array = a.bones[name]
		var q: Array = b.bones.get(name, [0, 0, 0])
		bones[name] = [lerpf(p[0], q[0], t), lerpf(p[1], q[1], t), lerpf(p[2], q[2], t)]
	return {"mm": mm, "bones": bones, "at": [lerpf(a.at[0], b.at[0], t), lerpf(a.at[1], b.at[1], t), 0.0]}

static func euler(v: Array, side: String) -> Quaternion:
	var m := 1.0 if side == ".R" else -1.0
	return Quaternion.from_euler(Vector3(v[0], m * v[1], m * v[2]) * (PI / 180.0))

## Вызывай после клипа и жестов старых костей. extra: индекс кости -> добавочный поворот.
static func apply(skeleton: Skeleton3D, list: Array[Dictionary], extra := {}, follow := 1.0) -> void:
	for rule in list:
		var q := value(rule, skeleton.get_bone_pose_rotation(rule.source), follow)
		if extra.has(rule.bone):
			q = (q * extra[rule.bone]).normalized()
		skeleton.set_bone_pose_rotation(rule.bone, q)
