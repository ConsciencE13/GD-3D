extends SceneTree
## Run via --headless --path <editor copy> --script <test_fitting.gd>
## -- --skill <gd-psx> --python <python> --out <empty directory>.
var failures := 0


func _initialize():
	run.call_deferred()


func check(ok: bool, label: String):
	print(("PASS " if ok else "FAIL ") + label)
	if not ok:
		failures += 1


func run():
	var studio = load("res://main.tscn").instantiate()
	root.add_child(studio)
	if not studio.valid_demo(0):
		print("FAIL missing or changed example")
		quit(1)
		return
	var original = studio.current_marks()
	studio.options_for_body()
	studio.clothing.hide()
	studio.save_body_options()
	check(studio.current_marks() == original, "default options preserve marks")
	check(not studio.fitting.waist.editable and studio.garments.long_hair.disabled, "standard mode")
	studio.garments.dress.button_pressed = true
	check(studio.fitting.waist.editable and not studio.garments.long_hair.disabled, "dress adjustments")
	studio.garments.long_hair.button_pressed = true
	for key in studio.SEPARATES:
		check(studio.garments[key].disabled, key + " unavailable in dress mode")
	studio.fitting.arms.value = 75
	studio.fitting.depth.value = 125
	studio.save_body_options()
	var body = studio.current_marks().body
	check(body.cut == "dress" and body.gear == "none" and not body.has("sleeves")
		and not body.has("pants") and not body.has("cargo"), "exclusive dress mode")
	check(body.fit.size() == 6 and body.fit.arms == 0.8 and body.fit.depth == 1.2, "fit and limits")
	check(body.get("long_hair", false), "long hair with back")
	studio.sheets.body.canvas.remove_alt()
	studio.options_for_body()
	studio.clothing.hide()
	check(not studio.current_marks().body.has("long_hair") and studio.garments.long_hair.disabled,
		"no hair without back")
	studio.sheets.body.canvas.restore()
	check(studio.current_marks().body.get("long_hair", false), "undo restores hair")
	studio.options_for_body()
	studio.clothing.hide()
	studio.garments.dress.button_pressed = false
	studio.save_body_options()
	check(not studio.current_marks().body.has("long_hair") and not studio.current_marks().body.has("fit"),
		"leaving dress clears dress settings")
	studio.garments.dress.button_pressed = true
	studio.reset_fit()
	studio.save_body_options()
	body = studio.current_marks().body
	check(not body.has("fit"), "reset proportions")
	studio.garments.dress.button_pressed = false
	studio.save_body_options()
	body = studio.current_marks().body
	check(not body.has("cut") and not studio.garments.pants.disabled, "restore separates")
	studio.baseline.body.side = original.body.front.duplicate()
	check(studio.current_marks().body.side == original.body.front, "preserve side box")
	studio.load_demo(0)
	studio.actor.text = "qa_fitting"
	studio.launch("pair")
	while studio.worker:
		await process_frame
	var viewer = studio.viewer
	if not viewer.animator:
		print("FAIL ", studio.details.dialog_text)
		quit(1)
		return
	studio.play("Walk_In_Place")
	viewer.animator.advance(0.3)
	studio.compare()
	for i in range(3):
		await process_frame
	check(studio.reference.visible and viewer.source_aspect > 0 and viewer.bind_bounds.has_volume(),
		"front and bind mesh available")
	var rig = viewer.model.find_children("*", "Skeleton3D", true, false)[0]
	var aligned := true
	for bone in rig.get_bone_count():
		aligned = aligned and rig.get_bone_rest(bone).is_equal_approx(rig.get_bone_pose(bone))
	check(aligned and not viewer.animator.is_playing(), "return to bind pose")
	for angle in studio.angles:
		studio.turn(angle)
		check(viewer.camera.projection == Camera3D.PROJECTION_ORTHOGONAL
			and is_equal_approx(viewer.pivot.rotation_degrees.y, float(angle)), "angle %d" % angle)
	studio.play("Stand")
	check(viewer.animator.is_playing() and not studio.reference.visible, "return to clip")
	studio.perspective(true)
	check(viewer.camera.projection == Camera3D.PROJECTION_PERSPECTIVE, "return to portrait")
	print("END TEST failures ", failures)
	quit(failures)
