extends SceneTree
var studio
var failures = 0


func _initialize():
	run.call_deferred()


func check(ok, label):
	print(("PASS " if ok else "FAIL ") + label)
	if not ok: failures += 1


func mark_test_window():
	# Empty header space shared by the sheet editor and both preview sizes.
	var layer := CanvasLayer.new()
	layer.layer = 50
	root.add_child(layer)
	var badge := Label.new()
	badge.text = "АВТОТЕСТ"
	badge.position = Vector2(300, 16)
	badge.size = Vector2(112, 32)
	badge.mouse_filter = Control.MOUSE_FILTER_IGNORE
	badge.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	badge.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
	badge.add_theme_font_override("font", studio.ui.bold)
	badge.add_theme_font_size_override("font_size", 15)
	badge.add_theme_color_override("font_color", Color("14243a"))
	var background := StyleBoxFlat.new()
	background.bg_color = Color("ffcd5e")
	background.set_corner_radius_all(6)
	badge.add_theme_stylebox_override("normal", background)
	layer.add_child(badge)


func select_sample(index):
	studio.load_demo(index)
	studio.actor.text = ["qa_solo", "qa_duty", "qa_custom"][index]


func check_replaced_sheet(folder: String):
	# Run after the first build, when the previous preview could still be reopened.
	var original: String = studio.skill
	studio.skill = folder
	studio.load_demo(0)
	studio.skill = original
	check(studio.selected == 2 and studio.sheets.head.canvas.picture == null
		and studio.sheets.body.canvas.picture == null, "replaced sheet selects empty custom sheets")
	check(studio.editor.visible and not studio.result.visible and not studio.reopen.visible,
		"replaced sheet hides previous model")
	for i in range(2):
		select_sample(i)
		check(studio.selected == i and studio.sheets.body.canvas.picture != null
			and studio.sheets.head.canvas.picture != null, "original example %d available after restore" % i)


func snapshot(name):
	if DisplayServer.get_name() != "headless":
		for f in range(6): await process_frame
		await RenderingServer.frame_post_draw
		var path = studio.destination.get_base_dir().path_join("screenshots").path_join(name + ".png")
		print("snapshot ", path)
		root.get_texture().get_image().save_png(path)


func mouse(point, delta):
	var click := InputEventMouseButton.new()
	click.button_index = MOUSE_BUTTON_LEFT
	click.button_mask = MOUSE_BUTTON_MASK_LEFT
	click.pressed = true
	click.position = point
	root.push_input(click, true)
	var motion := InputEventMouseMotion.new()
	motion.button_mask = MOUSE_BUTTON_MASK_LEFT
	motion.position = point + delta
	motion.relative = delta
	root.push_input(motion,true)
	click.position = point + delta
	click.button_mask = 0
	click.pressed = false
	root.push_input(click,true)


func count_check():
	var model = JSON.parse_string(FileAccess.get_file_as_string(studio.project.path_join("pair/"+studio.pending_id+"/report.json"))).model
	print(studio.counts.text)
	check(studio.viewer.triangles == model.triangles, "triangles counted")
	check(studio.viewer.bones == model.joints, "bones counted")
	check(studio.viewer.clip_count == model.clips.size(), "clips counted")


func run():
	studio = load("res://main.tscn").instantiate()
	root.add_child(studio)
	var args := OS.get_cmdline_user_args()
	var fixture := args.find("--qa-replaced")
	if not studio.valid_demo(0) or not studio.valid_demo(1):
		print("FAIL Проверьте assets/pair/patrol.json и файлы встроенных примеров")
		quit(1)
		return
	if "--test-build" in args and (fixture < 0 or fixture + 1 >= args.size()):
		print("FAIL Запустите тест через tests/smoke_editor.py для подготовки копии листов")
		quit(1)
		return
	mark_test_window()
	studio.actor.text = "qa_solo"
	for f in range(4): await process_frame
	check(studio.editor.size.x >= 1200,"editor width")
	print("font ",studio.theme.default_font.get_font_name())
	await snapshot("editor")
	var body = studio.sheets.body.canvas
	var old = body.box("front")
	mouse(body.global_position + body.view_rect("front").get_center(), Vector2(10,0))
	check(body.box("front").position != old.position, "mouse drag in canvas")
	body.restore()
	check(body.box("front") == old, "mouse drag undone")
	var head_button = studio.sheets.head.second
	mouse(head_button.get_global_rect().get_center(),Vector2.ZERO)
	check(studio.sheets.head.canvas.active == "left", "profile tab selected")
	for i in range(2):
		select_sample(i)
		var path = studio.skill.path_join("examples/" + ("marks.json" if i == 0 else "duty.json"))
		var original = JSON.parse_string(FileAccess.get_file_as_string(path))
		check(studio.current_marks() == original, "example %d original marks preserved" % i)
		var head = studio.sheets.head.canvas
		check(head.picture != null, "head image")
		head.remove_alt()
		var adjusted = studio.current_marks()
		check(not adjusted.head.has("left") and not adjusted.head.has("ear"), "profile calibration reset")
		head.restore()
		check(studio.current_marks() == original, "undo profile")
		head.magnify()
		check(head.zoom > 1, "zoom")
		head.remember()
		head.drag = "move"
		head.original = head.box("front")
		head.anchor = head.original.position
		head.drag_to(head.view_rect("front").position + Vector2(20,20))
		check(not studio.current_marks().head.has("ear"), "editing clears stale head marks")
		head.restore()
		head.drag = ""
		check(studio.current_marks() == original, "undo move")
	await snapshot("zoom")
	select_sample(2)
	check(studio.sheets.head.canvas.picture == null, "blank state")
	await snapshot("empty")
	studio.replace_sheet("head",studio.skill.path_join("examples/head.png"))
	studio.replace_sheet("body",studio.skill.path_join("examples/body.png"))
	check(studio.current_marks().head == {"gear":"none"}, "new face has no metadata")
	studio.options_for_body()
	await snapshot("choices")
	studio.clothing.hide()
	if "--test-build" in OS.get_cmdline_user_args():
		studio.launch("measure")
		while studio.worker: await process_frame
		check(studio.sheets.head.canvas.boxes.has("front"), "measure CLI")
		if studio.details.visible:
			print(studio.details.dialog_text)
			studio.details.hide()
		select_sample(0)
		studio.launch("pair")
		while studio.worker: await process_frame
		if studio.details.visible:
			print(studio.details.dialog_text)
			studio.details.hide()
		check(studio.result.visible and studio.viewer.model, "project loaded")
		check(studio.viewer.animator != null, "animator")
		if studio.viewer.animator:
			print("animations ", studio.viewer.animator.get_animation_list())
			studio.play("Stand")
			await snapshot("viewer")
			studio.viewer.pose(true)
			await snapshot("portrait")
			count_check()
			mouse(studio.grid.get_global_rect().get_center(), Vector2.ZERO)
			check(studio.viewer.wire, "grid enabled")
			await snapshot("grid")
			studio.viewer.pose(false)
			studio.play("Walk_In_Place")
			check(studio.viewer.animator.current_animation == "Walk_In_Place", "walk started")
			studio.viewer.animator.seek(0.33, true)
			await snapshot("walking")
			studio.show_editor()
			check_replaced_sheet(args[fixture + 1])
			if failures:
				quit(1)
				return
			await snapshot("duty")
			studio.launch("pair")
			while studio.worker: await process_frame
			if studio.details.visible:
				print(studio.details.dialog_text)
				studio.details.hide()
			check(studio.result.visible and studio.viewer.model and studio.viewer.pivot.get_child_count() == 1, "second actor loaded")
			check(studio.viewer.animator != null, "second animator")
			check(not studio.viewer.wire,"grid off when replacing model")
			count_check()
			await snapshot("viewer_duty")
			studio.viewer.pose(true)
			await snapshot("portrait_duty")
			mouse(studio.viewer.get_global_rect().get_center(), Vector2(-76,0))
			check(studio.viewer.pivot.rotation.y < -0.5, "rotate GLB by mouse")
			await snapshot("turn_duty")
			studio.toggle_grid()
			studio.play("Hand_Signal")
			studio.viewer.distance = 0.42
			studio.viewer.level = 0.82
			studio.viewer.frame()
			studio.viewer.animator.seek(0.62,true)
			await snapshot("grid_duty")
			root.size = Vector2i(950,600)
			await snapshot("grid_small")
			check(studio.result.get_combined_minimum_size().x <= studio.size.x, "all controls fit")
			studio.toggle_grid()
			check(studio.viewer.surfaces[0].node.mesh == studio.viewer.surfaces[0].original, "original mesh restored")
			for anim in ["Walk_In_Place","Head_Turn","Hand_Signal","Jump_Roll","Stand"]:
				studio.play(anim)
				await process_frame
				check(studio.viewer.animator.current_animation == anim, "second " + anim)
	for f in range(3): await process_frame
	print("END TEST failures ",failures)
	quit(failures)
