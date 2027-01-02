extends SceneTree
## Проверка rig.gd на героях уровней без кадра: ACTOR. Печатает RUNTIME_OK {json}.
const Rig := preload("res://rig.gd")
const Drive := preload("res://drive.gd")

func _initialize() -> void:
	run.call_deferred()

func poses(sk: Skeleton3D) -> Array:
	var out := []
	for i in sk.get_bone_count():
		out.append(sk.get_bone_pose_rotation(i))
	return out

func gap(a: Array, b: Array) -> float:
	var worst := 0.0
	for i in a.size():
		worst = maxf(worst, (a[i] as Quaternion).angle_to(b[i]) if absf(a[i].dot(b[i])) < .99999999 else 0.0)
	return rad_to_deg(worst)

func run() -> void:
	var actor := OS.get_cmdline_user_args()[0]
	var rig := Rig.new()
	root.add_child(rig)
	var problem := rig.setup("res://cast/%s/actor.tscn" % actor, {"clips": [{"at": 0.0, "clip": "Hand_Signal"}],
		"bones": {"Index.R": [[0.0, 0, 0, 40]]}})
	if problem != "":
		push_error(problem)
		return quit(2)
	var sk: Skeleton3D = rig.skeleton
	var out := {"bones": sk.get_bone_count()}
	rig.pose(1.8)
	var first := poses(sk)
	rig.refresh_derived()
	rig.refresh_derived()
	out.refresh_idempotent = gap(first, poses(sk))
	rig.pose(1.8)
	out.pose_repeat = gap(first, poses(sk))
	var index := sk.find_bone("Index.R")
	var mid := sk.find_bone("Index2.R")
	var tip := sk.find_bone("Index3.R")
	if mid >= 0:
		# Внешняя правка старой кости ведёт фаланги, явная фаланга остаётся.
		var mine := Quaternion(Vector3.FORWARD, .33)
		sk.set_bone_pose_rotation(index, Quaternion(Vector3.BACK, deg_to_rad(60)))
		sk.set_bone_pose_rotation(mid, mine)
		rig.refresh_derived()
		rig.refresh_derived()
		out.explicit_kept = rad_to_deg(sk.get_bone_pose_rotation(mid).angle_to(mine))
		out.tip_deg = rad_to_deg(sk.get_bone_pose_rotation(tip).get_angle())
		rig.pose(1.8)
		sk.set_bone_pose_rotation(index, Quaternion(Vector3.BACK, deg_to_rad(60)))
		var same := sk.get_bone_pose_rotation(mid)
		rig.refresh_derived(["Index2.R"])
		out.named_kept = rad_to_deg(sk.get_bone_pose_rotation(mid).angle_to(same))
	rig.pose(1.8)
	out.hands = {}
	for shape in ["relaxed", "fist", "point", "pinch", "grip", "glass", "phone", "flip", "flip_open", "phone_hold", "phone_selfie", "phone_call"]:
		var ok: bool = rig.hand_pose("R", shape, .5) and rig.hand_pose("L", shape, 1.0, .05)
		var once := poses(sk)
		rig.hand_pose("R", shape, .5)
		rig.hand_pose("L", shape, 1.0, .05)
		rig.refresh_derived()
		out.hands[shape] = gap(once, poses(sk)) if ok else -1.0
	rig.hand_pose("R", "fist", 0.0)
	rig.hand_pose("L", "fist", 0.0)
	out.zero_amount = gap(first, poses(sk))
	rig.hand_pose("L", "fist")
	rig.hand_pose("R", "fist")
	var left := sk.get_bone_global_pose(sk.find_bone("Hand.L")).affine_inverse() * sk.get_bone_global_pose(sk.find_bone("Little.L"))
	var right := sk.get_bone_global_pose(sk.find_bone("Hand.R")).affine_inverse() * sk.get_bone_global_pose(sk.find_bone("Little.R"))
	out.mirror_mm = 1000.*(left.origin*Vector3(-1, 1, 1)).distance_to(right.origin)
	var object: Transform3D = rig.hand_object("R", "glass")
	out.object_mm = [object.origin.x*1000., object.origin.y*1000.]
	out.size = rig.hand_size("R")
	# Ведомые значения против дорожек, запечённых Python.
	rig._gestures = {}
	rig.pose(1.8)
	var anim: Animation = rig.model.get_node("AnimationPlayer").get_animation("Hand_Signal")
	var worst := 0.0
	for rule in rig._rules:
		var name: String = sk.get_bone_name(rule.bone)
		var track := anim.find_track(NodePath("Skeleton3D:"+name), Animation.TYPE_ROTATION_3D)
		if track >= 0:
			worst = maxf(worst, rad_to_deg(anim.rotation_track_interpolate(track, 1.8).angle_to(sk.get_bone_pose_rotation(rule.bone))))
	out.python_gap_deg = worst
	print("RUNTIME_OK ", JSON.stringify(out))
	quit(0)
