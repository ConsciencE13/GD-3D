extends RefCounted
## Two-bone arm with a pole. The result depends only on the arguments, never on the last frame.


## Put the tip of the hand on a world point. `pole` is a world direction for the elbow.
## With `turn` (world Basis or null) the hand also keeps that orientation.
static func reach(rig: Skeleton3D, side: String, target: Vector3, tip: Vector3,
		pole: Vector3, turn: Variant = null, mix: float = 1.0) -> void:
	_solve(rig, ["Arm." + side, "Forearm." + side, "Hand." + side], Vector3.FORWARD, target, tip, pole, turn, mix)


## Same solver for a leg: `tip` is a point of the sole in the axes of Boot, `pole` points the knee.
static func step(rig: Skeleton3D, side: String, target: Vector3, tip: Vector3,
		pole: Vector3, turn: Variant = null, mix: float = 1.0) -> void:
	_solve(rig, ["Leg." + side, "Shin." + side, "Boot." + side], Vector3.BACK, target, tip, pole, turn, mix)


## `bent` is the side the middle joint points to in the T-pose: elbow back, knee forward.
static func _solve(rig: Skeleton3D, chain: Array, bent: Vector3, target: Vector3, tip: Vector3,
		pole: Vector3, turn: Variant, mix: float) -> void:
	var upper := rig.find_bone(chain[0])
	var lower := rig.find_bone(chain[1])
	var hand := rig.find_bone(chain[2])
	var to_rig := rig.global_transform.affine_inverse()
	var base := rig.get_bone_global_pose(rig.get_bone_parent(upper))
	var shoulder := base * rig.get_bone_pose_position(upper)
	var goal := to_rig * target
	var link := rig.get_bone_pose_position(lower)
	var end := rig.get_bone_pose_position(hand)
	var palm := Basis.IDENTITY
	if turn == null:
		# The wrist keeps its local pose, so the tip is rigid in forearm space.
		end += Basis(rig.get_bone_pose_rotation(hand)) * tip
	else:
		palm = to_rig.basis.orthonormalized() * (turn as Basis)
		goal -= palm * tip
	var a := link.length()
	var b := end.length()
	var span := goal - shoulder
	var along := span.normalized() if span.length() > 1e-6 else Vector3.DOWN
	var dist := clampf(span.length(), absf(a - b) + 1e-5, a + b - 1e-5)
	var out := to_rig.basis * pole
	out -= along * out.dot(along)
	if out.length() < 1e-5:
		out = along.cross(Vector3.RIGHT if absf(along.x) < 0.9 else Vector3.UP)
	out = out.normalized()
	var foot := (a * a - b * b + dist * dist) / (2.0 * dist)
	var elbow := shoulder + along * foot + out * sqrt(maxf(0.0, a * a - foot * foot))
	var hinge := along.cross(out)
	var first := _axes(elbow - shoulder, hinge) * _axes(link, link.cross(bent)).transposed()
	var second := _axes(shoulder + along * dist - elbow, hinge) * _axes(end, end.cross(bent)).transposed()
	_blend(rig, upper, base.basis.orthonormalized().transposed() * first, mix)
	_blend(rig, lower, first.transposed() * second, mix)
	if turn != null:
		_blend(rig, hand, second.transposed() * palm, mix)


## Orient the hand in world space without moving the arm.
static func orient(rig: Skeleton3D, side: String, turn: Basis, mix: float = 1.0) -> void:
	var hand := rig.find_bone("Hand." + side)
	var world := rig.global_basis.orthonormalized() * rig.get_bone_global_pose(rig.get_bone_parent(hand)).basis.orthonormalized()
	_blend(rig, hand, world.transposed() * turn, mix)


static func _axes(x: Vector3, hint: Vector3) -> Basis:
	x = x.normalized()
	var z := (hint - x * hint.dot(x)).normalized()
	return Basis(x, z.cross(x), z)


static func _blend(rig: Skeleton3D, bone: int, local: Basis, mix: float) -> void:
	var q := local.get_rotation_quaternion()
	if mix < 1.0:
		q = rig.get_bone_pose_rotation(bone).slerp(q, clampf(mix, 0.0, 1.0))
	rig.set_bone_pose_rotation(bone, q)
