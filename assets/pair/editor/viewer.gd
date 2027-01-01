extends SubViewportContainer
## The generated GLB is read from the new project, without Godot's editor importer.
signal framing_changed
signal rotated
var view := SubViewport.new()
var camera := Camera3D.new()
var pivot := Node3D.new()
var model: Node
var animator: AnimationPlayer
var height := 1.82
var distance := 1.0
var level := 0.5
var wire := false
var triangles := 0
var bones := 0
var clip_count := 0
var surfaces := []
var source_aspect := 0.0
var bind_bounds := AABB()

# GLES / ANGLE need not support polygon line mode. The preview uses one
# corner per index, so interpolating the three basis vectors gives the
# exact edges of each animated triangle. No additional skeleton is needed.
const GRID := preload("res://triangles.gdshader")


func _ready():
	size_flags_vertical = SIZE_EXPAND_FILL
	size_flags_horizontal = SIZE_EXPAND_FILL
	resized.connect(frame)
	stretch = true
	mouse_default_cursor_shape = CURSOR_DRAG
	add_child(view)
	view.own_world_3d = true
	view.msaa_3d = Viewport.MSAA_4X
	view.render_target_update_mode = SubViewport.UPDATE_WHEN_VISIBLE
	view.gui_disable_input = true
	view.add_child(pivot)
	view.add_child(camera)
	camera.environment = Environment.new()
	camera.environment.background_mode = Environment.BG_COLOR
	camera.environment.background_color = Color("dfe6ee")
	camera.environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	camera.environment.ambient_light_color = Color.WHITE
	camera.fov = 32


func load_actor(path: String, cm: float) -> bool:
	surfaces.clear()
	bind_bounds = AABB()
	source_aspect = 0
	triangles = 0
	bones = 0
	clip_count = 0
	wire = false
	if is_instance_valid(animator):
		animator.stop()
	animator = null
	if is_instance_valid(model):
		pivot.remove_child(model)
		model.queue_free()
		model = null
	var loader := GLTFDocument.new()
	var state := GLTFState.new()
	if loader.append_from_file(path, state) != OK:
		return false
	model = loader.generate_scene(state)
	if not model:
		return false
	pivot.add_child(model)
	var players := model.find_children("*", "AnimationPlayer", true, false)
	if not players.is_empty():
		animator = players[0]
		clip_count = animator.get_animation_list().size()
	for skeleton in model.find_children("*", "Skeleton3D", true, false):
		bones += skeleton.get_bone_count()
	for node in model.find_children("*", "MeshInstance3D", true, false):
		var source: ArrayMesh = node.mesh
		if source == null:
			continue
		var bounds := source.get_aabb()
		bind_bounds = bind_bounds.merge(bounds) if bind_bounds.has_volume() else bounds
		for index in source.get_surface_count():
			if source.surface_get_primitive_type(index) == Mesh.PRIMITIVE_TRIANGLES:
				var count := source.surface_get_array_index_len(index)
				if count <= 0:
					count = source.surface_get_array_len(index)
				triangles += floori(count / 3.0)
		surfaces.append({"node":node, "original":source, "grid":null})
	height = cm * 0.01
	if animator and animator.has_animation("Stand"):
		animator.play("Stand")
		animator.advance(0.0)
	pose(false)
	return true


func grid_mesh(source: ArrayMesh) -> ArrayMesh:
	var shader := GRID
	var mesh := ArrayMesh.new()
	for index in source.get_surface_count():
		var surface := SurfaceTool.new()
		surface.create_from(source, index)
		surface.deindex()
		var mat := ShaderMaterial.new()
		mat.shader = shader
		var original := source.surface_get_material(index) as BaseMaterial3D
		if original:
			mat.set_shader_parameter("atlas", original.albedo_texture)
		surface.set_material(mat)
		surface.commit(mesh)
	return mesh


func set_grid(enabled: bool):
	wire = enabled
	for part in surfaces:
		if wire and part.grid == null:
			part.grid = grid_mesh(part.original)
		part.node.mesh = part.grid if wire else part.original


func pose(closeup: bool):
	camera.projection = Camera3D.PROJECTION_PERSPECTIVE
	distance = 0.28 if closeup else 1.0
	level = 0.889 if closeup else 0.5
	pivot.rotation = Vector3.ZERO
	frame()


func ortho(degrees: int):
	camera.projection = Camera3D.PROJECTION_ORTHOGONAL
	pivot.rotation_degrees.y = degrees
	level = 0.5
	distance = 1.0
	frame()


func rest():
	if animator:
		animator.stop()
	if model:
		for skeleton in model.find_children("*", "Skeleton3D", true, false):
			skeleton.reset_bone_poses()
	ortho(0)


func frame():
	if camera.projection == Camera3D.PROJECTION_ORTHOGONAL:
		var extent := bind_bounds.size.y if bind_bounds.size.y > 0 else height
		var span := maxf(bind_bounds.size.x, extent * source_aspect)
		var aspect := maxf(size.x, 1) / maxf(size.y, 1)
		camera.size = maxf(extent, span / aspect) * 1.10 * distance
		camera.position = Vector3(0, bind_bounds.position.y + extent * level, height * 2)
		framing_changed.emit()
		return
	camera.position = Vector3(0, height * level, height * distance * 2.04)


func _gui_input(event):
	if event is InputEventMouseMotion:
		if event.button_mask & MOUSE_BUTTON_MASK_LEFT:
			pivot.rotation.y += event.relative.x * 0.009
			if event.relative.x != 0:
				rotated.emit()
			level = clampf(level + event.relative.y * distance / size.y, 0.0, 1.1)
			frame()
	elif event is InputEventMouseButton and event.pressed:
		if event.button_index in [MOUSE_BUTTON_WHEEL_UP, MOUSE_BUTTON_WHEEL_DOWN]:
			distance = clampf(distance * (0.88 if event.button_index == MOUSE_BUTTON_WHEEL_UP else 1.14), 0.16, 2.0)
			frame()
