extends SceneTree
## Use the same lens and Head_Turn clock for the two versions of the actor.
const UI := preload("res://native/desk.gd")
var desk
var side := false
var folder := ""
var prior: TextureRect
var elapsed: Label
var progress: Panel
var stream: FileAccess

func _initialize() -> void:
	var args := OS.get_cmdline_user_args()
	folder=args[0]
	side=args[1]=="after"
	start.call_deferred()

func compose() -> void:
	UI.rect(root,UI.INK,0,0,1280,720)
	prior=TextureRect.new()
	var current:=TextureRect.new()
	current.texture=desk.viewport.get_texture()
	for item in [prior,current]:
		item.expand_mode=TextureRect.EXPAND_IGNORE_SIZE
		item.position=Vector2(0 if item==prior else 640,62)
		item.size=Vector2(640,658)
		root.add_child(item)
	UI.rect(root,UI.INK,639,62,2,658)
	UI.label(root,"ДО",28,0,130,62,19,UI.MUTED,true)
	UI.label(root,"ПОСЛЕ",668,0,130,62,19,UI.ACCENT,true)
	UI.label(root,"GD-3D    /    ПОВОРОТ ГОЛОВЫ",200,0,415,62,15,UI.MUTED,false,2)
	elapsed=UI.label(root,"",1000,0,251,62,16,UI.MUTED,false,2)
	progress=UI.rect(root,UI.ACCENT,0,716,4,4)
	stream=FileAccess.open(folder.path_join("review.rgb"),FileAccess.WRITE)

func start() -> void:
	desk=load("res://native/atelier.tscn").instantiate()
	root.add_child(desk)
	desk.hide()
	if desk.split:
		desk.toggle_reference()
	desk.select_clip(3)
	desk.scrub(0.)
	if absf(desk.duration-3.2)>.001:
		quit(2)
		return
	if side:
		compose()
	for i in 96:
		desk.scrub(i/96.)
		desk.viewport.size=Vector2i(640,658)
		desk.camera.size=.49*desk.s
		desk.camera.position.y=1.564*desk.s
		var path:=folder.path_join("before_%03d.png"%i)
		if side:
			prior.texture=ImageTexture.create_from_image(Image.load_from_file(path))
			elapsed.text="%.2f  /  3.20 с"%(i/30.)
			progress.size.x=1280.*(i+1)/96.
		await process_frame
		await RenderingServer.frame_post_draw
		if side:
			var frame := root.get_texture().get_image()
			if i in [0,25,74]:
				frame.save_png(folder.path_join("frame_%02d.png"%i))
			frame.convert(Image.FORMAT_RGB8)
			stream.store_buffer(frame.get_data())
		else:
			desk.viewport.get_texture().get_image().save_png(path)
	if side:
		stream.close()
	print("COMPARISON_OK")
	quit()
