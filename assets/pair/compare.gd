extends "res://studio.gd"
## Dual-sheet example. Geometry, lighting, animation and lettering are drawn
## by Godot in the same SubViewport the standard GD-PSX player records.
const Overlay = preload("res://labels.gd")
var deck: Control
var grid_items := []
var grid_active := false


func mount(take: Dictionary):
    super.mount(take)
    var layer := CanvasLayer.new()
    layer.layer = 9
    get_parent().get_parent().add_child(layer)
    deck = Overlay.new()
    deck.total = take.duration
    deck.cards = take.labels
    deck.counts = take.triangles
    layer.add_child(deck)
    deck.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)


func make_grids():
    # De-index a second display surface for barycentric wireframe interpolation.
    # The skin, animated transforms and editable exported GLBs are untouched.
    var shader := load("res://triangles.gdshader") as Shader
    for rig in get_parent().find_children("*","Skeleton3D",true,false):
        for target in rig.find_children("*","MeshInstance3D",true,false):
            var part := target as MeshInstance3D
            if not part.mesh or part.mesh.get_surface_count() != 1:
                continue
            var builder := SurfaceTool.new()
            builder.create_from(part.mesh, 0)
            builder.deindex()
            var mat := ShaderMaterial.new()
            mat.shader = shader
            var src := part.mesh.surface_get_material(0) as BaseMaterial3D
            mat.set_shader_parameter("atlas",src.albedo_texture)
            builder.set_material(mat)
            grid_items.append([part,part.mesh,part.get_surface_override_material(0),builder.commit()])


func sample(t: float):
    super.sample(t)
    deck.advance(t)
    var use_grid := t >= 13.25 and t < 15.5
    if use_grid == grid_active:
        return
    if grid_items.is_empty():
        make_grids()
    for row in grid_items:
        row[0].mesh = row[3] if use_grid else row[1]
        row[0].set_surface_override_material(0,null if use_grid else row[2])
    grid_active = use_grid
