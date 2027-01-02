extends Node
## Standard player for a take staged on the reference clock (blocking.json from shotmap.py bake).
## Every frame is a function of its index. Nothing carries over from the previous sample.
## Channels and stage.json are described in references/take_player.md.

const Clock = preload("shot_clock.gd")
const Ik = preload("take_ik.gd")
const Titles = preload("take_text.gd")
const Rig = preload("res://rig.gd")
const SkinBridge = preload("res://skin.gd")

@onready var frame: SubViewport = $Frame
@onready var world: Node3D = $Frame/Stage
@onready var camera: Camera3D = $Frame/Stage/Camera
var folder: String
var clock: Clock
var stage: Dictionary
var job := {}
var actors := {}
var props := {}
var points := {}
var misses := {}
var shapes := {}
var titles: Titles
var backdrop: Node
var lens: MeshInstance3D
var hook: Object
var now := 0.0
var failed := false


func _ready() -> void:
	set_process(false)
	folder = (get_script() as Script).resource_path.get_base_dir()
	var args := OS.get_cmdline_user_args()
	if "--take-job" in args:
		job = _json(args[args.find("--take-job") + 1])
		get_window().unfocusable = true		# служебная съёмка не забирает фокус
	clock = Clock.new(folder.path_join("blocking.json"))
	stage = _json(folder.path_join("stage.json"))
	var look: Dictionary = stage.get("look", {})
	frame.size = Vector2i(job.size[0], job.size[1]) if job.has("size") else Vector2i(clock.data.size[0], clock.data.size[1])
	frame.msaa_3d = {1: 0, 2: 1, 4: 2, 8: 3}[int(look.get("msaa", 4))] as Viewport.MSAA
	if job.get("mode") == "check":
		frame.render_target_update_mode = SubViewport.UPDATE_DISABLED
	var problem := _mount(look)
	if problem != "":
		return _fail(problem)
	problem = _bind()
	if problem != "":
		return _fail(problem)
	if job.is_empty():
		$Screen.texture = frame.get_texture()
		sample(0)
		set_process(true)
	else:
		$Screen.visible = false
		(_check if job.mode == "check" else _render).call_deferred()


func _process(delta: float) -> void:
	now = fposmod(now + delta, clock.data.duration)
	sample(clock.frame_at(now))


func _json(path: String) -> Variant:
	return JSON.parse_string(FileAccess.get_file_as_string(path))


func _fail(message: String) -> void:
	failed = true
	printerr("TAKE_ERROR " + message)
	get_tree().quit(2)


func _mount(look: Dictionary) -> String:
	var take: Variant = _json("res://take.json") if FileAccess.file_exists("res://take.json") else {}
	if stage.get("set", "") != "":
		backdrop = load("res://%s.gd" % stage.set).new()
		world.add_child(backdrop)
		backdrop.mount(take)
	var cast: Dictionary = _json("res://cast.json") if stage.actors.size() > 0 else {}
	for id in stage.actors:
		var spec: Dictionary = stage.actors[id]
		var source: Dictionary = cast[spec.cast]
		var a := Rig.new()
		a.name = id
		world.add_child(a)
		var native: bool = source.ref == "native"
		var path := "res://cast/%s/actor.tscn" % spec.cast if native else "res://cast/%s.glb" % spec.cast
		var problem := a.setup(path, {"clips": [{"at": 0.0, "clip": spec.get("clip", "Stand")}]})
		if problem != "":
			return problem
		if job.get("mode") != "check":
			SkinBridge.capture(a.model, a.gltf_state)
			SkinBridge.apply(a.model, spec.get("skin", look.get("skin", "cinema")))
		a.gltf_state = null
		a.scale = Vector3.ONE * float(spec.get("scale", 1.0))
		actors[id] = {"node": a, "rig": a.skeleton, "native": native, "bones": [], "late": [], "reach": spec.get("reach", {}), "step": spec.get("step", {}),
			"hands": spec.get("hands", []), "drive": null, "rules": [], "follow": float(spec.get("rig_follow", 1.0))}
		# Rig levels above RIG-32 derive phalanges and twist bones from the old ones.
		if a.skeleton.has_meta(&"rig_drive") and ResourceLoader.exists("res://drive.gd"):
			actors[id].drive = load("res://drive.gd")
			actors[id].rules = actors[id].drive.rules(a.skeleton)
	for track: String in clock.data.tracks:
		var cut := track.find(".bone.")
		if cut > 0:
			var bone := track.substr(cut + 6)
			var move := bone.ends_with(".pos")
			var rig: Skeleton3D = actors[track.left(cut)].rig
			var row := [track, rig.find_bone(bone.trim_suffix(".pos")), move]
			if row[1] < 0:
				return track + ": у актёра нет такой кости"
			# A channel on a derived bone replaces the rule, so it is written after the driver.
			var derived: bool = actors[track.left(cut)].rules.any(func(rule): return rule.bone == row[1])
			actors[track.left(cut)]["late" if derived else "bones"].append(row)
	for id in stage.props:
		var spec: Dictionary = stage.props[id]
		var node := _scene_node(spec.get("node", id))
		if node == null:
			return "%s: в площадке нет единственного узла «%s»" % [id, spec.get("node", id)]
		props[id] = {"node": node, "rest": node.global_transform.orthonormalized(), "scale": node.global_basis.get_scale(),
			"shown": node.visible, "parents": spec.get("parents", ["world"]), "grip": spec.get("grip", {}),
			"settle": float(spec.get("settle", .12)), "runs": []}
	for track: String in clock.data.tracks:
		if not track.ends_with("_xy"):
			continue
		var at: Dictionary = stage.get("points", {}).get(track, {})
		if at.is_empty() and ".reach." in track:
			var id := track.get_slice(".", 0)
			var side := track.trim_suffix("_xy").right(1)
			at = {"on": "%s.Hand.%s" % [id, side], "at": actors[id].reach.get(side, {}).get("tip", [0, 0, 0])}
		if not at.is_empty():
			if not _known(at.on):
				return "%s: неизвестная опора «%s»" % [track, at.on]
			points[track] = at
	if clock.data.tracks.has("focus.depth"):
		_focus(stage.get("focus", {}))
	_grade(look)
	titles = Titles.new()
	frame.add_child(titles)
	var trouble := titles.mount(stage.get("text", {}), folder)
	if stage.get("hook", "") != "":
		hook = load(stage.hook).new()
	return trouble


func _scene_node(path: String) -> Node3D:
	if backdrop == null:
		return null
	# A full path from the scene root, or a name that occurs once.
	for root in [backdrop] + backdrop.get_children():
		var exact := root.get_node_or_null(path) as Node3D
		if exact:
			return exact
	var found := []
	for node in backdrop.find_children("*", "Node3D", true, false):
		if String(node.name).to_lower() == path.to_lower():
			found.append(node)
	return found[0] if found.size() == 1 else null


func _focus(spec: Dictionary) -> void:
	lens = MeshInstance3D.new()
	var quad := QuadMesh.new()
	quad.size = Vector2(2, 2)
	lens.mesh = quad
	lens.extra_cull_margin = 100.0
	lens.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	var material := ShaderMaterial.new()
	material.shader = load(folder.path_join("focus.gdshader"))
	material.render_priority = -110
	material.set_shader_parameter("aperture", float(spec.get("aperture", 2.4)))
	material.set_shader_parameter("clear_m", float(spec.get("clear_m", .285)))
	lens.material_override = material
	lens.position.z = -1.0
	camera.add_child(lens)


func _grade(look: Dictionary) -> void:
	if look.get("grade", 0) == 0 and look.get("dither", 0) == 0 and look.get("pixel", 1) == 1:
		return
	var layer := CanvasLayer.new()
	layer.layer = 8
	frame.add_child(layer)
	var rect := ColorRect.new()
	rect.size = frame.size
	var material := ShaderMaterial.new()
	material.shader = load("res://grade.gdshader")
	material.set_shader_parameter("intensity", float(look.get("grade", 0)))
	material.set_shader_parameter("dither", float(look.get("dither", 0)))
	material.set_shader_parameter("pixel", float(look.get("pixel", 1)))
	rect.material = material
	layer.add_child(rect)


# --- channels ---------------------------------------------------------------

func value(track: String, i: int) -> Variant:
	var rows: Variant = clock.data.tracks.get(track)
	return null if rows == null else rows[i]


## Last specified value inside [from, i]. A cut never leaks a value into the next shot.
func held(track: String, i: int, from: int) -> Variant:
	var rows: Variant = clock.data.tracks.get(track)
	if rows != null:
		for j in range(i, from - 1, -1):
			if rows[j] != null:
				return rows[j]
	return null


func shot_start(i: int) -> int:
	while i > 0 and clock.data.shot[i - 1] == clock.data.shot[i]:
		i -= 1
	return i


func _v(a: Array) -> Vector3:
	return Vector3(a[0], a[1], a[2])


func _q(a: Array) -> Quaternion:
	if a.size() == 4:
		return Quaternion(a[0], a[1], a[2], a[3]).normalized()
	return Quaternion.from_euler(_v(a) * (PI / 180.0))


## "world", "ACTOR", "ACTOR.BONE", "PROP" or a node of the set.
func _known(on: String) -> bool:
	var id := on.get_slice(".", 0)
	return (on == "world" or props.has(on) or actors.has(on)
		or (actors.has(id) and actors[id].rig.find_bone(on.trim_prefix(id + ".")) >= 0) or _scene_node(on) != null)


func place(on: String) -> Transform3D:
	var id := on.get_slice(".", 0)
	if on == "world":
		return Transform3D.IDENTITY
	if props.has(on):
		return props[on].node.global_transform.orthonormalized()
	if actors.has(id):
		if on == id:
			return actors[id].node.global_transform.orthonormalized()
		var rig: Skeleton3D = actors[id].rig
		return (rig.global_transform * rig.get_bone_global_pose(rig.find_bone(on.trim_prefix(id + ".")))).orthonormalized()
	return _scene_node(on).global_transform.orthonormalized()


## Offsets in stage.json are metres of the unscaled model, so an actor's scale applies to them.
func spot(at: Dictionary) -> Vector3:
	var id: String = at.on.get_slice(".", 0)
	var size: float = actors[id].node.scale.x if actors.has(id) else 1.0
	return place(at.on) * (_v(at.get("at", [0, 0, 0])) * size)


# --- one frame --------------------------------------------------------------

func sample(i: int) -> void:
	pose(i)
	for id in props:
		_set_prop(props[id], _prop(id, i, _run(props[id], i)))
		var shown: Variant = value(id + ".visible", i)
		props[id].node.visible = props[id].shown if shown == null else shown[0] > .5
	if backdrop != null and backdrop.has_method("sample"):
		backdrop.sample(clock.data.pts[i])
	if lens != null:
		var depth: Variant = value("focus.depth", i)
		lens.visible = depth != null
		if depth != null:
			lens.material_override.set_shader_parameter("focus_m", depth[0])
	for id in stage.get("text", {}):
		titles.sample(id, value("text." + id, i))
	if hook != null:
		hook.sample(self, i)
	for track in points:
		if value(track, i) != null:
			clock.observe(camera, track, i, spot(points[track]))


## Camera and actors. Binding a prop to a hand needs them at other frames too.
func pose(i: int) -> void:
	_camera(i)
	for id in actors:
		_actor(id, i)


func _camera(i: int) -> void:
	var eye := _v(value("camera.pos", i))
	var q: Variant = value("camera.quat", i)
	var basis: Basis
	if q != null:
		basis = Basis(_q(q))
	else:
		var aim := _v(value("camera.aim", i)) - eye
		var roll: Variant = value("camera.roll", i)
		basis = Basis.looking_at(aim, Vector3.FORWARD if absf(aim.normalized().y) > .99999 else Vector3.UP)
		if roll != null:
			basis *= Basis(Vector3.BACK, deg_to_rad(roll[0]))
	camera.transform = Transform3D(basis, eye)
	camera.fov = value("camera.fov", i)[0]


func _actor(id: String, i: int) -> void:
	var a: Dictionary = actors[id]
	var node: Node3D = a.node
	var rig: Skeleton3D = a.rig
	var root: Variant = held(id + ".root", i, shot_start(i))
	node.position = Vector3.ZERO if root == null else _v(root)
	node.rotation = Vector3(0, deg_to_rad(root[3]) if root != null and root.size() == 4 else 0.0, 0)
	node.pose(clock.data.pts[i])
	var extra := {}
	for side in ["L", "R"]:
		var own := "%s.hand.%s" % [id, side]
		var row: Variant = value(own, i)
		if row != null:
			var low := int(floorf(row[0]))
			_hand(a, rig, [a.hands[low], a.hands[mini(low + 1, a.hands.size() - 1)]], row[0] - low, "." + side, extra)
		elif not clock.data.tracks.has(own):
			var grip := _grip("%s.Hand.%s" % [id, side], i)
			if grip[1] > 0.0:
				_hand(a, rig, ["clip", grip[0]], grip[1], "." + side, extra)
	_bones(rig, a.bones, i)
	for side in ["L", "R"]:
		_step(id, side, i)
		_reach(id, side, i)
	if a.drive != null:
		for rule: Dictionary in a.rules:
			var q: Quaternion = a.drive.value(rule, rig.get_bone_pose_rotation(rule.source), a.follow)
			if extra.has(rule.bone):
				q = (q * (extra[rule.bone] as Quaternion)).normalized()
			rig.set_bone_pose_rotation(rule.bone, q)
		_bones(rig, a.late, i)
	if a.native:
		SkinBridge.frame_hair(node.model, rig)


func _bones(rig: Skeleton3D, list: Array, i: int) -> void:
	for row in list:
		var v: Variant = value(row[0], i)
		if v == null:
			continue
		if row[2]:
			rig.set_bone_pose_position(row[1], _v(v))
		else:
			rig.set_bone_pose_rotation(row[1], _q(v))


## Fingers of a hand without its own channel close on the object whose grip names a shape, CLOSE seconds around the hold.
const CLOSE := 0.2
func _grip(on: String, i: int) -> Array:
	var best := ["", 0.0]
	var first := shot_start(i)
	for id in props:
		var p: Dictionary = props[id]
		var slot: int = p.parents.find(on)
		if slot < 1 or not p.grip.get(on) is String:
			continue
		for way in [-1, 1]:
			var j := i
			while j >= first and j < clock.data.pts.size() and clock.data.shot[j] == clock.data.shot[i]:
				var gap: float = absf(clock.data.pts[j] - clock.data.pts[i])
				if gap >= CLOSE:
					break
				var row: Variant = held(id + ".parent", j, first)
				if row != null and int(row[0]) == slot:
					var near := 1.0 - smoothstep(0.0, CLOSE, gap)
					if near > best[1]:
						best = [p.grip[on], near]
					break
				j += way
	return best


## In a hand channel 0 is the clip, whole numbers are the poses of `hands`, fractions blend two neighbours.
## Rotations of derived bones go to `extra`: the driver adds them to its own value.
func _hand(a: Dictionary, rig: Skeleton3D, pair: Array, blend: float, side: String, extra: Dictionary) -> void:
	if shapes.is_empty():
		shapes = _json(folder.path_join("hands.json"))
	var names := {}
	for key in pair:
		for bone: String in shapes.get(key, {}):
			if bone.ends_with(side):
				names[bone] = true
	for bone in names:
		var index := rig.find_bone(bone)
		if index < 0:
			continue
		var derived: bool = a.rules.any(func(rule): return rule.bone == index)
		var ends := []
		for key in pair:
			if shapes.get(key, {}).has(bone):
				ends.append(_q(shapes[key][bone]))
			else:
				ends.append(Quaternion.IDENTITY if derived else rig.get_bone_pose_rotation(index))
		var q: Quaternion = ends[0].slerp(ends[1], blend)
		if derived:
			extra[index] = q
		else:
			rig.set_bone_pose_rotation(index, q)


## A foot planted on the world or on a moving support (`step.L.on`). The knee keeps the side
## it has in the bone pose, so a fitted leg only loses its slip.
func _step(id: String, side: String, i: int) -> void:
	var key := "%s.step.%s" % [id, side]
	var point: Variant = value(key, i)
	if point == null:
		return
	var blend: Variant = value(key + "_mix", i)
	var mix: float = 1.0 if blend == null else blend[0]
	var turn: Variant = value(key + "_rot", i)
	var node: Node3D = actors[id].node
	var rig: Skeleton3D = actors[id].rig
	var spec: Dictionary = actors[id].step.get(side, {})
	var base := support(spec.get("on", "world"), i)
	if turn != null:
		turn = base.basis * Basis(_q(turn))
	var target := base * _v(point)
	var joint := func(bone: String) -> Vector3:
		return (rig.global_transform * rig.get_bone_global_pose(rig.find_bone(bone + side))).origin
	var hip: Vector3 = joint.call("Leg.")
	var pole: Vector3 = joint.call("Shin.") - (hip + joint.call("Boot.")) * .5
	if pole.length() < .01:
		pole = node.global_basis * Vector3.BACK
	var guide: Variant = value(key + "_pole", i)
	if guide != null:
		pole = _v(guide) - hip
	var tip := _v(spec.get("tip", [0, 0, 0]))
	Ik.step(rig, side, target, tip, pole, turn, mix)
	if mix >= 1.0:
		var got := (rig.global_transform * rig.get_bone_global_pose(rig.find_bone("Boot." + side))) * tip
		if not misses.has(key) or got.distance_to(target) > misses[key][0]:
			misses[key] = [got.distance_to(target), i]


## Where a support stands on frame i. Props are placed after actors, so read its channels directly.
func support(on: String, i: int) -> Transform3D:
	if props.has(on):
		return _prop(on, i, {"from": shot_start(i), "on": "world", "start": null})
	return place(on)


func _reach(id: String, side: String, i: int) -> void:
	var key := "%s.reach.%s" % [id, side]
	var point: Variant = value(key, i)
	var seen: Variant = value(key + "_xy", i)
	var turn: Variant = value(key + "_rot", i)
	var blend: Variant = value(key + "_mix", i)
	var mix: float = 1.0 if blend == null else blend[0]
	if turn != null:
		turn = Basis(_q(turn))
	var node: Node3D = actors[id].node
	var rig: Skeleton3D = actors[id].rig
	var spec: Dictionary = actors[id].reach.get(side, {})
	if point == null and seen == null:
		if turn != null:
			Ik.orient(rig, side, turn, mix)
		return
	var target := _v(point) if point != null else clock.target(camera, key + "_xy", i, seen[2])
	var out := -1.0 if side == "R" else 1.0
	var pole: Vector3 = node.global_basis * _v(spec.get("pole", [.35 * out, -1, -.45]))
	var guide: Variant = value(key + "_pole", i)
	if guide != null:
		pole = _v(guide) - (rig.global_transform * rig.get_bone_global_pose(rig.find_bone("Arm." + side))).origin
	var tip := _v(spec.get("tip", [0, 0, 0]))
	Ik.reach(rig, side, target, tip, pole, turn, mix)
	if mix >= 1.0:
		var got := (rig.global_transform * rig.get_bone_global_pose(rig.find_bone("Hand." + side))) * tip
		if not misses.has(key) or got.distance_to(target) > misses[key][0]:
			misses[key] = [got.distance_to(target), i]


# --- props ------------------------------------------------------------------
# A run is a stretch of one shot with one owner. Runs are bound once at start:
# a grab keeps the offset seen at the contact frame, a release keeps the last held pose.

func _bind() -> String:
	var count: int = clock.data.pts.size()
	for id in props:
		var p: Dictionary = props[id]
		var last := -1
		for i in count:
			var first := i == shot_start(i)
			var row: Variant = held(id + ".parent", i, shot_start(i))
			var owner_id := 0 if row == null else int(row[0])
			if not first and owner_id == last:
				continue
			last = owner_id
			var on: String = p.parents[owner_id]
			var run := {"from": i, "on": on, "start": null}
			if on != "world":
				pose(i)
				var hand := place(on)
				if not first:
					run.offset = hand.affine_inverse() * _prop(id, i, p.runs.back())
				elif value(id + ".pos", i) != null:
					run.offset = hand.affine_inverse() * _prop(id, i, {"from": i, "on": "world", "start": null})
				elif p.grip.has(on):
					var g: Variant = p.grip[on]
					if g is String:
						# A named hand shape knows where its object sits in the palm.
						run.offset = actors[on.get_slice(".", 0)].node.hand_object(on.right(1), g)
					else:
						run.offset = Transform3D(Basis(_q(g.get("rot", [0, 0, 0]))), _v(g.get("at", [0, 0, 0])))
				else:
					return "%s: план с кадра %d начинается с предметом в руке. Задай %s.pos на этом кадре или grip" % [id, i, id]
			elif not first:
				pose(i - 1)
				run.start = _prop(id, i - 1, p.runs.back())
			p.runs.append(run)
	return ""


func _run(p: Dictionary, i: int) -> Dictionary:
	var k: int = p.runs.size() - 1
	while p.runs[k].from > i:
		k -= 1
	return p.runs[k]


func _prop(id: String, i: int, run: Dictionary) -> Transform3D:
	var p: Dictionary = props[id]
	if run.on != "world":
		return place(run.on) * run.offset
	var base: Transform3D = p.rest if run.start == null else run.start
	var at := base.origin
	var turn := base.basis.get_rotation_quaternion()
	var row: Variant = held(id + ".pos", i, run.from)
	if row != null:
		at = _v(row)
		if run.start != null:
			# Ease the gap between the released pose and the staged one instead of jumping.
			var k := _first(id + ".pos", run.from)
			at += (base.origin - _v(value(id + ".pos", k))) * _rest_weight(k, i, p.settle)
	row = held(id + ".rot", i, run.from)
	if row != null:
		var q := _q(row)
		if run.start != null:
			var k := _first(id + ".rot", run.from)
			var gap := turn * _q(value(id + ".rot", k)).inverse()
			q = Quaternion.IDENTITY.slerp(gap, _rest_weight(k, i, p.settle)) * q
		turn = q
	return Transform3D(Basis(turn), at)


func _first(track: String, i: int, end := 1 << 30) -> int:
	while i < end and value(track, i) == null:
		i += 1
	return i


func _rest_weight(from: int, i: int, settle: float) -> float:
	var age: float = clock.data.pts[i] - clock.data.pts[from]
	return 1.0 - smoothstep(0.0, settle, age) if settle > 0.0 else 0.0


func _set_prop(p: Dictionary, x: Transform3D) -> void:
	p.node.global_transform = Transform3D(x.basis.scaled_local(p.scale), x.origin)


# --- jobs -------------------------------------------------------------------

func _state() -> PackedFloat64Array:
	var out := PackedFloat64Array()
	var list := [camera.global_transform]
	for id in actors:
		var rig: Skeleton3D = actors[id].rig
		for bone in rig.get_bone_count():
			list.append(rig.global_transform * rig.get_bone_global_pose(bone))
	for id in props:
		list.append(props[id].node.global_transform)
	for x: Transform3D in list:
		for v in [x.basis.x, x.basis.y, x.basis.z, x.origin]:
			out.append_array([v.x, v.y, v.z])
	out.append(camera.fov)
	return out


func _row(x: Transform3D) -> Array:
	var q := x.basis.orthonormalized().get_rotation_quaternion()
	return [x.origin.x, x.origin.y, x.origin.z, q.x, q.y, q.z, q.w]


func _check() -> void:
	var count: int = clock.data.pts.size()
	var states := []
	var trace := {}
	for id in props:
		trace[id] = []
		for on in props[id].parents:
			if on != "world":
				trace[on] = []
	var soles := {}
	for i in count:
		sample(i)
		states.append(_state())
		_soles(i, soles)
		for id in trace:
			trace[id].append(_row(place(id)))
	# The same frames in another order must give the same scene.
	var drift := 0.0
	for k in count:
		var i := count - 1 - k
		sample(i)
		var again := _state()
		for j in again.size():
			drift = maxf(drift, absf(again[j] - states[i][j]))
	var runs := {}
	for id in props:
		runs[id] = []
		for run in props[id].runs:
			var gap := [0.0, 0.0]
			if run.start != null:
				# Distance from the released pose to the first staged one. The player eases it over `settle`.
				var end := _run_end(run.from, props[id].runs)
				var k := _first(id + ".pos", run.from, end)
				if k < end:
					gap[0] = run.start.origin.distance_to(_v(value(id + ".pos", k)))
				k = _first(id + ".rot", run.from, end)
				if k < end:
					gap[1] = rad_to_deg(run.start.basis.get_rotation_quaternion().angle_to(_q(value(id + ".rot", k))))
			runs[id].append({"from": run.from, "on": run.on, "settle_m": gap[0], "settle_deg": gap[1]})
	_finish({"projected": clock.measured, "trace": trace, "runs": runs, "misses": misses, "soles": soles, "order_drift": drift,
		"points": points.keys(), "engine": Engine.get_version_info().string})


# --- soles on a support -----------------------------------------------------
# step.* only says where the ankle should be. Whether the shoe touches the support is read from both meshes.

## Lowest points of the sole in the axes of the support, frame by frame, and the support triangles under them.
func _soles(i: int, out: Dictionary) -> void:
	for id: String in actors:
		for side in ["L", "R"]:
			var key := "%s.step.%s" % [id, side]
			var on: String = actors[id].step.get(side, {}).get("on", "world")
			var blend: Variant = value(key + "_mix", i)
			if not props.has(on) or value(key, i) == null or (blend != null and blend[0] < 1.0):
				continue
			if not out.has(key):
				out[key] = {"on": on, "skin": _sole_skin(actors[id].rig, side), "frames": [], "points": [], "faces": [], "mesh": false}
			var row: Dictionary = out[key]
			var rig: Skeleton3D = actors[id].rig
			var base := place(on).affine_inverse() * rig.global_transform
			var spots := []
			for bone: int in row.skin:
				var x := base * rig.get_bone_global_pose(bone)
				for v: Vector3 in row.skin[bone]:
					spots.append(x * v)
			spots.sort_custom(func(a: Vector3, b: Vector3) -> bool: return a.y < b.y)
			row.frames.append(i)
			row.points.append(spots.slice(0, 24).map(func(v: Vector3) -> Array: return [v.x, v.y, v.z]))
	if i < clock.data.pts.size() - 1:
		return
	for key: String in out:
		out[key].erase("skin")
		var meshes := _meshes(props[out[key].on].node)
		out[key].mesh = not meshes.is_empty()
		out[key].faces = _faces(out[key].on, meshes, out[key].points)


## Vertices of the foot near its rest floor, each in the space of its own bone.
func _sole_skin(rig: Skeleton3D, side: String) -> Dictionary:
	var low := INF
	var rows := {}
	for mesh: MeshInstance3D in rig.find_children("*", "MeshInstance3D", true, false):
		if mesh.skin == null or mesh.mesh == null:
			continue
		for s in mesh.mesh.get_surface_count():
			var data := mesh.mesh.surface_get_arrays(s)
			if data[Mesh.ARRAY_BONES] == null:
				continue
			var wide: int = data[Mesh.ARRAY_BONES].size() / data[Mesh.ARRAY_VERTEX].size()
			for k in data[Mesh.ARRAY_VERTEX].size():
				var best := 0
				for j in wide:
					if data[Mesh.ARRAY_WEIGHTS][k * wide + j] > data[Mesh.ARRAY_WEIGHTS][k * wide + best]:
						best = j
				var bind: int = data[Mesh.ARRAY_BONES][k * wide + best]
				var bone := mesh.skin.get_bind_bone(bind)
				if bone < 0:
					bone = rig.find_bone(mesh.skin.get_bind_name(bind))
				if bone < 0 or not rig.get_bone_name(bone) in ["Boot." + side, "Toe." + side]:
					continue
				var v: Vector3 = mesh.skin.get_bind_pose(bind) * data[Mesh.ARRAY_VERTEX][k]
				var at := rig.get_bone_global_rest(bone) * v
				low = minf(low, at.y)
				rows[at.snappedf(.004)] = [bone, v, at.y]
	var out := {}
	for row: Array in rows.values():
		if row[2] < low + .03:
			if not out.has(row[0]):
				out[row[0]] = []
			out[row[0]].append(row[1])
	return out


func _meshes(node: Node3D) -> Array:
	var out := node.find_children("*", "MeshInstance3D", true, false).filter(func(m: MeshInstance3D) -> bool: return m.visible)
	if node is MeshInstance3D:
		out.append(node)
	return out.filter(func(m: MeshInstance3D) -> bool: return m.mesh != null)


func _faces(on: String, meshes: Array, rows: Array) -> Array:
	var inside := place(on).affine_inverse()
	var area := Rect2()
	for k in rows.size():
		for v: Array in rows[k]:
			area = area.expand(Vector2(v[0], v[2])) if area.has_area() or k > 0 else Rect2(v[0], v[2], .001, .001)
	area = area.grow(.02)
	var out := []
	for mesh: MeshInstance3D in meshes:
		var x := inside * mesh.global_transform
		var list := mesh.mesh.get_faces()
		for k in range(0, list.size(), 3):
			var a := x * list[k]
			var b := x * list[k + 1]
			var c := x * list[k + 2]
			if area.intersects(Rect2(a.x, a.z, 0, 0).expand(Vector2(b.x, b.z)).expand(Vector2(c.x, c.z)), true):
				out.append([a.x, a.y, a.z, b.x, b.y, b.z, c.x, c.y, c.z])
	return out


func _run_end(from: int, runs: Array) -> int:
	for run in runs:
		if run.from > from:
			return run.from
	return clock.data.pts.size()


func _render() -> void:
	var drawn := [0]
	var count := func(): drawn[0] += 1
	RenderingServer.frame_post_draw.connect(count)
	var err := await clock.capture(frame, sample, job.rgb, job.frames.map(func(x): return int(x)), true)
	# Leave no script callable on the server when the engine exits.
	RenderingServer.frame_post_draw.disconnect(count)
	if err != OK:
		return _fail("Съёмка прервана: " + error_string(err))
	_finish({"draws": drawn[0], "engine": Engine.get_version_info().string,
		"gpu": RenderingServer.get_video_adapter_name()})


func _finish(report: Dictionary) -> void:
	var file := FileAccess.open(job.report, FileAccess.WRITE)
	if file == null or not file.store_string(JSON.stringify(report, "", false, true)):
		return _fail("Отчёт не записан")
	file.close()
	print("TAKE_OK")
	get_tree().quit()
