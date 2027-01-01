extends SceneTree
## Call only in the isolated QA copy. Exercise the real editor save handler.
func _initialize() -> void:
	run.call_deferred()

func run() -> void:
	var desk = load("res://native/atelier.tscn").instantiate()
	root.add_child(desk)
	var initial: Dictionary = desk.saved.duplicate()
	var key := "jaw"
	var probe := 33 if int(initial[key]) != 33 else -33
	desk.adjust(probe,key)
	desk.page(false)
	desk.adjust(19 if int(initial["waist"]) != 19 else -19, "waist")
	desk.save()
	var disk := ResourceLoader.load(desk.profile_path,"Resource",ResourceLoader.CACHE_MODE_IGNORE)
	if not disk or disk.values() != desk.saved or int(disk.get(key)) != probe or int(disk.get("waist"))==int(initial["waist"]):
		push_error("Profile did not round-trip via F5")
		quit(2)
		return
	desk.adjust(initial["waist"],"waist")
	desk.page(true)
	desk.adjust(initial[key],key)
	desk.save()
	disk = ResourceLoader.load(desk.profile_path,"Resource",ResourceLoader.CACHE_MODE_IGNORE)
	if not disk or disk.values()!=initial:
		push_error("Could not restore the QA profile")
		quit(2)
		return
	desk.open_stage()
	await process_frame
	await process_frame
	if not current_scene or current_scene.scene_file_path!="res://stage.tscn":
		push_error("Could not load the take")
		quit(2)
		return
	print('PROBE_OK {"save":true,"restore":true,"stage":true}')
	quit()
