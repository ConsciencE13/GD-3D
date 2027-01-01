extends Node3D
## Пустое место с опорой: пол, дневной свет и плоская доска Props/Board. Для скейта, платформы и проб без своей площадки.
## Размер опоры: take.json, "platform": {"min": [x, y, z], "max": [x, y, z]} в её осях, метры. action.py снимает его с разметки.

func mount(take: Dictionary) -> void:
	var box: Dictionary = take.get("platform", {})
	var low := _v(box.get("min", [-.1, 0, -.4]))
	var high := _v(box.get("max", [.1, .02, .4]))
	var air := WorldEnvironment.new()
	air.name = "Air"
	air.environment = Environment.new()
	air.environment.background_mode = Environment.BG_COLOR
	air.environment.background_color = Color("b9c7d3")
	air.environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	air.environment.ambient_light_color = Color("dfe6ee")
	air.environment.ambient_light_energy = .35
	add_child(air)
	var sun := DirectionalLight3D.new()
	sun.name = "Sun"
	sun.rotation_degrees = Vector3(-48, 35, 0)
	sun.light_energy = .7
	sun.shadow_enabled = true
	add_child(sun)
	var ground := PlaneMesh.new()
	ground.size = Vector2(40, 40)
	_mesh(self, "Floor", ground, Color("7d858c"), Vector3.ZERO)
	var props := Node3D.new()
	props.name = "Props"
	add_child(props)
	var board := Node3D.new()
	board.name = "Board"
	props.add_child(board)
	var slab := BoxMesh.new()
	slab.size = (high - low).max(Vector3.ONE * .01)
	# Верх плиты совпадает с верхней точкой опоры: на нём стоят стопы.
	_mesh(board, "Slab", slab, Color("c9793f"), Vector3((low.x + high.x) * .5, high.y - slab.size.y * .5, (low.z + high.z) * .5))

func sample(_t: float) -> void:
	pass

func _mesh(parent: Node3D, label: String, mesh: PrimitiveMesh, color: Color, at: Vector3) -> void:
	var material := StandardMaterial3D.new()
	material.albedo_color = color
	material.roughness = .9
	mesh.material = material
	var node := MeshInstance3D.new()
	node.name = label
	node.mesh = mesh
	node.position = at
	parent.add_child(node)

func _v(a: Array) -> Vector3:
	return Vector3(a[0], a[1], a[2])
