extends SceneTree
## Exercise the real F5 controls and capture the resulting viewport. No edits on disk.
var path: String
var desk
func _initialize() -> void:
	path = OS.get_cmdline_user_args()[0]
	run.call_deferred()

func capture(label: String) -> void:
	await process_frame
	await process_frame
	await RenderingServer.frame_post_draw
	var im := root.get_texture().get_image()
	if im.save_png(path.path_join(label+".png"))!=OK:
		quit(2)

func run() -> void:
	desk = load("res://native/atelier.tscn").instantiate()
	root.add_child(desk)
	await capture("face")
	if desk.design.has("parts"):
		for k in range(5):
			desk.cycle_speech()
			await capture("speech"+str(k))
		desk.set_part(102)
		await capture("no_headset")
		desk.set_part(0)
		desk.page(false)
		desk.select_clip(1)
		desk.scrub(.25)
		desk.set_part(100)
		desk.set_part(101)
		desk.set_part(102)
		await capture("costume")
		desk.set_part(0)
		desk.page(true)
	desk.select_clip(3)
	for k in [17,26,37,51,61,77,92]:
		desk.scrub(.01*k)
		await capture("turn"+str(k))
	desk.select_clip(0)
	desk.adjust(-85,"jaw")
	desk.adjust(79,"eyes")
	desk.adjust(-90,"smile")
	await capture("face_edit")
	desk.reset_page()
	desk.orient(2)
	await capture("profile")
	desk.orient(1)
	if desk.refs.size()>2:
		desk.next_photo()
		await capture("photo")
	desk.page(false)
	await capture("body")
	desk.adjust(80,"waist")
	desk.adjust(70,"hips")
	await capture("body_edit")
	desk.reset_page()
	desk.orient(3)
	await capture("back")
	desk.orient(2)
	await capture("side")
	desk.orient(1)
	if desk.split:
		desk.toggle_reference()
	desk.select_clip(3)
	desk.scrub(.34)
	await capture("motion")
	desk.toggle_wire()
	await capture("wire")
	print("SCREENS_OK")
	quit()
