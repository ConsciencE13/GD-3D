extends Node3D
## Small neutral set for checking styles: floor, wall, crates, a textured panel, a lamp post with a lens.

func _box(label: String, at: Vector3, size: Vector3, paint: String, turn := 0.0, texture: Texture2D = null) -> void:
	var node := MeshInstance3D.new()
	node.name = label
	node.mesh = BoxMesh.new()
	node.mesh.size = size
	node.position = at
	node.rotation_degrees.y = turn
	var m := StandardMaterial3D.new()
	m.albedo_color = Color(paint)
	m.albedo_texture = texture
	m.roughness = 1
	m.metallic_specular = 0
	node.material_override = m
	add_child(node)


func mount(_spec: Dictionary) -> void:
	var world := WorldEnvironment.new()
	var env := Environment.new()
	env.background_mode = Environment.BG_COLOR
	env.background_color = Color("8fb4cf")
	env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	env.ambient_light_color = Color("dfe8ff")
	env.ambient_light_energy = .45
	world.environment = env
	add_child(world)
	for row in [[Vector3(-.6, 1, .8), "fff3e0", .95, true], [Vector3(.9, .3, .4), "d8e6ff", .3, false]]:
		var sun := DirectionalLight3D.new()
		sun.basis = Basis.looking_at(-row[0])
		sun.light_color = Color(row[1])
		sun.light_energy = row[2]
		sun.shadow_enabled = row[3]
		sun.directional_shadow_max_distance = 9
		add_child(sun)
	var image := Image.create(256, 256, false, Image.FORMAT_RGB8)
	for y in 256:
		for x in 256:
			var ring := int(Vector2(x - 128, y - 128).length() / 18) % 2
			image.set_pixel(x, y, Color("d8b06a") if ring else Color("7a4a2c"))
	_box("Floor", Vector3(0, -.05, 0), Vector3(8, .1, 8), "8a7b68")
	_box("Wall", Vector3(0, 1.5, -1.6), Vector3(8, 3, .1), "b9a68e")
	_box("Panel", Vector3(.95, 1.35, -1.5), Vector3(.7, .7, .06), "ffffff", 0, ImageTexture.create_from_image(image))
	_box("CrateA", Vector3(-.85, .3, -.7), Vector3(.6, .6, .6), "3f6d72", 24)
	_box("CrateB", Vector3(-.75, .78, -.75), Vector3(.36, .36, .36), "b5563c", -12)
	_box("Post", Vector3(-1.25, 1.2, -1.2), Vector3(.08, 2.4, .08), "3a3a40")
	_box("Lens", Vector3(-1.25, 2.1, -1.08), Vector3(.2, .2, .1), "5a1414")


func sample(_t: float) -> void:
	pass
