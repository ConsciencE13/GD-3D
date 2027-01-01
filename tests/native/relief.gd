extends SceneTree
## Compare face contours with and without the atlas. Restrict the clay pass to the skull.
var folder: String
var desk
var body: MeshInstance3D

func _initialize() -> void:
	folder=OS.get_cmdline_user_args()[0]
	start.call_deferred()

func capture(name: String, angle: float) -> void:
	desk.actor.rotation.y=deg_to_rad(angle)
	desk.viewport.size=Vector2i(640,576)
	desk.camera.size=.285*desk.s
	desk.camera.position.y=1.61*desk.s
	await process_frame
	await process_frame
	await RenderingServer.frame_post_draw
	desk.viewport.get_texture().get_image().save_png(folder.path_join(name+".png"))

func start() -> void:
	desk=load("res://native/atelier.tscn").instantiate()
	root.add_child(desk)
	desk.hide()
	desk.select_clip(0)
	body=desk.skel.get_node("Body")
	for yaw in [-35,-59,-90,35,0,90]:
		await capture("skin%d"%yaw,yaw)
	var shader:=Shader.new()
	shader.code="""shader_type spatial;
	render_mode unshaded,cull_disabled;
	uniform int start;
	varying float face;
	void vertex(){ face=VERTEX_ID>=start ? 1.:0.; }
	void fragment(){
		if (face<.5) discard;
		vec3 n=normalize(NORMAL);
		float l=dot(n,normalize(vec3(.58,.47,.67)));
		ALBEDO=vec3(.76,.80,.83)*(.4+.57*l);
	}
	"""
	var material:=ShaderMaterial.new()
	material.shader=shader
	material.set_shader_parameter("start",int(body.mesh.get_meta("head_start")))
	body.set_surface_override_material(0,material)
	for yaw in [-35,-59,-90,0]:
		await capture("clay%d"%yaw,yaw)
	desk.toggle_wire()
	await capture("mesh",-35.)
	print("SCREENS_OK")
	quit()
