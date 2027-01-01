extends RefCounted
## All regions use RIG-32 rest coordinates in metres. The original UV and skin stay fixed.
const Profile := preload("res://native/profile.gd")
enum Region { FIXED, TORSO, ARM, FRONT_LOCK }

static func _bell(x: float, radius: float) -> float:
	# Compact support keeps remote vertices exactly at their rest positions.
	var f := maxf(0.0, 1.0 - x*x/(4.0*radius*radius))
	return f*f*f*f

## Studio proportions move the chest, waist and hips. data.body_heights holds
## [new, original] rest heights so that the body shapes keep their anatomy.
## from = 0 maps a moved height back to the original one, 1 does the reverse.
static func _height(y: float, table: Array, from: int) -> float:
	if table.is_empty():
		return y
	var low := 0
	var high := table.size()-1
	while high-low > 1:
		var mid := (low+high) >> 1
		if float(table[mid][from]) <= y:
			low = mid
		else:
			high = mid
	var a := float(table[low][from])
	var b := float(table[high][from])
	return lerpf(table[low][1-from], table[high][1-from], (y-a)/(b-a))

## Proportions also narrow the bind space. Below the ankle nothing is stretched,
## so the first step of the table gives the factor.
static func _width(table: Array) -> float:
	return 1.0 if table.is_empty() else float(table[1][0])/float(table[1][1])

static func _body_regions(ids: PackedInt32Array, v: PackedVector3Array, data: Dictionary) -> PackedByteArray:
	var regions := PackedByteArray()
	regions.resize(int(data.head_start))
	# pair_rig._skin sorts the four slots by decreasing influence. In the T-pose
	# the sleeves overlap the bodice spatially but belong to the arm chain.
	for i in regions.size():
		var bone: String = data.names[ids[4*i]]
		match bone.get_slice(".", 0):
			"Clavicle", "Arm", "Forearm", "ArmTwist", "ForearmTwist", "ForearmTwist2":
				regions[i] = Region.ARM
			"Hips", "Leg", "LegTwist", "Spine", "Spine2", "Chest", "Neck":
				regions[i] = Region.TORSO
	# The lock tips also have spine weights. Only strands reaching down
	# in front of the bodice need clearance when the torso expands.
	var scale := float(data.scale)
	var table: Array = data.get("body_heights", [])
	var top := _height(1.33, table, 1)
	var front := .020*_width(table)
	for span in data.get("hair_ranges", []):
		var region := Region.FIXED
		for i in range(int(span[0]), int(span[1])):
			if v[i].y < top*scale and v[i].z > front*scale:
				region = Region.FRONT_LOCK
				break
		for i in range(int(span[0]), int(span[1])):
			regions[i] = region
	return regions

## h is the height of p on the unchanged body: all torso masks are placed there.
static func _body_delta(key: String, p: Vector3, reach: float, h: float) -> Vector3:
	match key:
		"chest":
			var chest := _bell(h-1.28, .125) * (1.0-smoothstep(1.35, 1.45, h))
			return Vector3(p.x*.145, 0, p.z*.105) * chest
		"waist":
			return Vector3(p.x*.18, 0, p.z*.16) * _bell(h-1.095, .108)
		"hips":
			return Vector3(p.x*.15, 0, p.z*.13) * _bell(h-.875, .158)
		"depth":
			var depth := smoothstep(.66, .89, h) * (1.0-smoothstep(1.32, 1.46, h))
			return Vector3(0, 0, p.z*.16) * depth
		"arms":
			# Undo the reach adjustment about the shoulder, then fade out
			# before the first palm ring (X = .6838 in the original rig).
			var x := .204469 + (absf(p.x)-.204469)/reach
			var arm := smoothstep(.16, .253, x) * (1.0-smoothstep(.58, .68, x))
			return Vector3(0, p.y-1.404321, p.z-.004494) * .22 * arm
	return Vector3.ZERO

static func _landmarks(v: PackedVector3Array, first: int, end: int, scale: float, mouth_y: float) -> Vector3:
	# Both generators use pair_head.SECTIONS. Counting from the chin works
	# even when a cap replaces the top rings. The lift is already baked in.
	var rows := PackedFloat32Array()
	for i in range(first, end):
		var y := v[i].y / scale
		if rows.is_empty() or not is_equal_approx(rows[-1], y):
			rows.append(y)
	if rows.size() >= 23 and absf(rows[-10]-mouth_y) < .0005:
		return Vector3(rows[-23], rows[-17], rows[-1])
	# Older seeds did not store the end of the face grid.
	return Vector3(mouth_y+.066, mouth_y+.031, mouth_y-.049)

static func _face_delta(key: String, p: Vector3, mouth: Vector4, marks: Vector3, locks: bool) -> Vector3:
	# The mouth half-width follows the portrait's horizontal scale.
	var ratio := clampf(mouth.z/.027, .75, 1.3)
	var x := absf(p.x)/ratio
	var eye := x-.032
	var dy := p.y-marks.x
	var lip := p.y-mouth.x
	var front := smoothstep(.045, .090, p.z)
	# A gradual centreline falloff prevents folding at the bridge when
	# the eyes are enlarged and their spacing is reduced simultaneously.
	var side := front * minf(1.0, x/.019)
	var temple := 1.0
	if locks:
		temple = (.18+.82*smoothstep(.055, .122, p.z)) * (1.0-.7*smoothstep(.035, .073, x))
	match key:
		"width":
			var crown := 1.0-smoothstep(.001, .075, dy) if locks else 1.0
			return Vector3(p.x*.135, 0, 0) * temple * crown
		"jaw":
			var jaw := (1.0-smoothstep(-.02, .05, lip)) * smoothstep(-.032, .036, p.z)
			return Vector3(p.x*.18, 0, p.z*.038) * temple * jaw
		"nose":
			return Vector3(0, 0, .014) * _bell(x, .016) * _bell(p.y-marks.y, .019) * front
		"eyes":
			var mask := _bell(eye, .029) * _bell(dy, .018) * side
			return Vector3(signf(p.x)*eye*ratio*.34, dy*.42, .0016) * mask
		"spacing":
			return Vector3(signf(p.x)*.006*ratio, 0, 0) * _bell(eye, .032) * _bell(dy, .024) * side
		"smile":
			var corner := _bell(x-.02835, .018) * _bell(lip-mouth.w-.0025, .017)
			return Vector3(signf(p.x)*.003, .009, -.002) * corner * side
		"brow":
			var slope := .008 * clampf(eye/.016, -1.0, 1.0)
			return Vector3(0, slope, 0) * _bell(eye, .029) * _bell(dy-.023, .012) * side
	return Vector3.ZERO

static func _normals(v: PackedVector3Array, triangles: PackedInt32Array, fallback: PackedVector3Array) -> PackedVector3Array:
	var out := PackedVector3Array()
	out.resize(v.size())
	for k in range(0,triangles.size(),3):
		var a := triangles[k]
		var b := triangles[k+1]
		var c := triangles[k+2]
		# Godot draws clockwise front faces.
		var n := (v[c]-v[a]).cross(v[b]-v[a])
		out[a] += n
		out[b] += n
		out[c] += n
	for i in v.size():
		out[i] = out[i].normalized() if out[i].length_squared()>1e-22 else fallback[i]
	return out

static func build(arrays: Array, data: Dictionary) -> ArrayMesh:
	var result := ArrayMesh.new()
	result.blend_shape_mode = Mesh.BLEND_SHAPE_MODE_NORMALIZED
	var poses: Array[Array] = []
	var positions: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
	var s := float(data.scale)
	var m: Array = data.mouth_mm
	var mouth := Vector4(m[0],m[1],m[2],m[3])/(1000.*s)
	var split := int(data.head_start)
	var face_end := split + int(data.get("face_count", positions.size()-split))
	var marks := _landmarks(positions, split, face_end, s, mouth.x)
	if data.has("landmarks_mm"):
		var pts: Array = data.landmarks_mm
		marks = Vector3(pts[0],pts[1],pts[2])*.001
	var locks: bool = not data.get("hair_ranges", []).is_empty()
	var reach := float(data.get("arm_scale", 1.0))
	var regions := _body_regions(arrays[Mesh.ARRAY_BONES], positions, data)
	var table: Array = data.get("body_heights", [])
	var narrow := _width(table)
	var heights := PackedFloat64Array()
	heights.resize(split)
	for i in split:
		heights[i] = _height((positions[i]/s).y, table, 0)
	for key in Profile.KEYS:
		result.add_blend_shape(key)
		var shape := []
		shape.resize(Mesh.ARRAY_MAX)
		var v := positions.duplicate()
		if key in Profile.FACE:
			for i in range(split, v.size()):
				var p := positions[i]/s
				# Keep the chin cap sealed. Only overall width follows the
				# rest of the head, including the independent design haircut.
				if i >= face_end and key != "width" and not (key == "jaw" and is_equal_approx(p.y, marks.z)):
					continue
				var change := _face_delta(key, p, mouth, marks, locks)
				if data.get("portrait","")=="relay":
					# Reduce extreme slopes near the painted smile and keep the
					# headband aligned with the temporals when widening the face.
					if key=="smile":
						change *= .58
					if key=="width":
						change *= .80
				v[i] += change*s
		else:
			var region := Region.ARM if key == "arms" else Region.TORSO
			var adjust_locks: bool = locks and key in ["chest", "waist", "depth"]
			for i in split:
				if regions[i] == region:
					v[i] += _body_delta(key, positions[i]/s, reach, heights[i])*s
				elif adjust_locks and regions[i] == Region.FRONT_LOCK:
					# Translate each cross section as a unit, preserving the
					# strand thickness. Fade to zero below the shoulder.
					var p := positions[i]/s
					var anchor := Vector3(signf(p.x)*.145*narrow, p.y, .064*narrow)
					var follow := 1.0-smoothstep(1.325, 1.405, heights[i])
					v[i] += _body_delta(key, anchor, reach, heights[i])*follow*s
		shape[Mesh.ARRAY_VERTEX] = v
		shape[Mesh.ARRAY_NORMAL] = _normals(v,arrays[Mesh.ARRAY_INDEX],arrays[Mesh.ARRAY_NORMAL])
		poses.append(shape)
	result.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES,arrays,poses)
	result.set_meta("linear_colors",arrays[Mesh.ARRAY_COLOR])
	result.set_meta("head_start",int(data.head_start))
	result.set_meta("scale_factor",s)
	return result
