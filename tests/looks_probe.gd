extends SceneTree
## Headless logic check for assets/looks. Run inside an installed project, prints one JSON line.
## Arguments after --: path of a JSON with {captions, take}. Pixels are checked elsewhere.

func _initialize() -> void:
	var job: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(OS.get_cmdline_user_args()[0]))
	var frame := SubViewport.new()
	frame.size = Vector2i(360, 640)
	root.add_child(frame)
	var stage := Node3D.new()
	frame.add_child(stage)
	var camera := Camera3D.new()
	stage.add_child(camera)
	camera.current = true
	var backdrop: Node3D = load("res://bench.gd").new()
	stage.add_child(backdrop)
	backdrop.mount({})
	await process_frame
	var looks: Node = load("res://looks/look.gd").mount(stage, job.take)
	var out := {"problem": looks.problem, "notes": looks.notes, "text": [], "boxes": [], "lamp": [], "plate": [], "crowd": []}
	if looks.problem == "":
		for t: float in job.times:
			camera.position = Vector3(t * .1, 1.5, 3)
			looks.sample(t)
			if looks.captions:
				out.text.append(looks.captions.showing(t))
			if looks.lamps:
				out.lamp.append(looks.lamps.rows.map(func(r): return [r.lamp.light_energy, r.lamp.light_color.to_html(false), r.lamp.visible]))
			if looks.plates:
				out.plate.append(looks.plates.rows.map(func(r):
					var x: Transform3D = r.node.global_transform
					return [r.node.visible, x.origin.x, x.origin.y, x.origin.z, x.basis.get_scale().y]))
		if looks.captions:
			out.boxes = looks.captions.cues.map(func(c): return [c.box.position.x, c.box.position.y, c.box.end.x, c.box.end.y])
		if looks.crowd:
			for c in looks.crowd.crowds:
				for p: Vector3 in c.places: # the headless server keeps no instance data
					out.crowd.append([snappedf(p.x, .001), snappedf(p.y, .001), snappedf(p.z, .001)])
	print("LOOKS_PROBE " + JSON.stringify(out))
	quit()
