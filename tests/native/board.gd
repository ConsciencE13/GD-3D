extends SceneTree
## Show the same angle twice under identical neutral light, then with the real atlas.
const UI := preload("res://native/desk.gd")
func _initialize() -> void:
	render.call_deferred()

func render() -> void:
	var args := OS.get_cmdline_user_args()
	UI.rect(root,UI.INK,0,0,1280,720)
	for i in 2:
		var offset := 640*i
		UI.label(root,"ДО" if not i else "ПОСЛЕ",offset+24,0,192,54,19,UI.MUTED if not i else UI.ACCENT,true)
		UI.label(root,"Поворот на 35°",offset+258,0,352,54,15,UI.MUTED,false,2)
		for j in 2:
			var name := "skin-35.png" if not j else "clay-35.png"
			var frame := Image.load_from_file(args[i].path_join(name))
			var rect := TextureRect.new()
			var cut := frame.get_region(Rect2i(0,172,640,328))
			rect.texture=ImageTexture.create_from_image(cut)
			rect.expand_mode=TextureRect.EXPAND_IGNORE_SIZE
			rect.position=Vector2(offset,54+334*j)
			rect.size=Vector2(640,328)
			root.add_child(rect)
			UI.rect(root,Color("10151cdd"),offset+447,331+j*334,172,32,6)
			UI.label(root,"С текстурой" if not j else "Без текстуры",offset+447,331+j*334,172,32,15,UI.FG,false,1)
	UI.rect(root,UI.INK,638,54,4,666)
	await process_frame
	await RenderingServer.frame_post_draw
	var err:=root.get_texture().get_image().save_png(args[2])
	if err==OK:
		print("BOARD_OK")
	quit(int(err!=OK))
