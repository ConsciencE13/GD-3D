extends Node3D
## A round photographic sweep. Light positions stay fixed during a camera orbit.

const SWEEP := preload("res://studio_cyc.gdshader")
const PENUMBRA := preload("res://studio_shadow.gdshader")
const SIDES := 128
const CURVE := 24
const KEY := Vector3(-0.26, 1.0, 0.78)
# Centre each occluder between a pair of bones. Radii are in metres.
const BODY := [
    ["Head", "Head", 0.125], ["Chest", "Neck", 0.195], ["Hips", "Chest", 0.18],
    ["Hips", "Hips", 0.165],
    ["Arm.R", "Forearm.R", 0.075], ["Arm.L", "Forearm.L", 0.075],
    ["Forearm.R", "Hand.R", 0.06], ["Forearm.L", "Hand.L", 0.06],
    ["Leg.R", "Shin.R", 0.10], ["Leg.L", "Shin.L", 0.10],
    ["Shin.R", "Boot.R", 0.075], ["Shin.L", "Boot.L", 0.075],
]
var _occluders := []
var _shadows: MultiMesh


func mount(spec: Dictionary) -> void:
    name = "Studio"
    var floor_radius := 4.5
    for actor in spec.get("actors", []):
        for point in actor.get("path", []):
            floor_radius = maxf(floor_radius, Vector2(point[1], point[3]).length() + 3.0)
    _cyclorama(floor_radius)

    var env := Environment.new()
    env.tonemap_mode = Environment.TONE_MAPPER_LINEAR
    env.tonemap_exposure = 1.0
    env.background_mode = Environment.BG_COLOR
    env.background_color = Color("97acbf")
    env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
    env.ambient_light_color = Color("e8f0ff")
    env.ambient_light_energy = 0.48
    env.reflected_light_source = Environment.REFLECTION_SOURCE_DISABLED
    var ambient := WorldEnvironment.new()
    ambient.environment = env
    add_child(ambient)
    _light("Key", KEY, Color("fffaf3"), 0.63)
    _light("Fill", Vector3(0.84, 0.16, 0.54), Color("dfeeff"), 0.20)
    _light("Rim", Vector3(0.76, 0.54, -1.0), Color("d4ecff"), 0.83)


func _light(label: String, source: Vector3, tint: Color, energy: float) -> void:
    var lamp := DirectionalLight3D.new()
    lamp.name = label
    lamp.basis = Basis.looking_at(-source)
    lamp.light_color = tint
    lamp.light_energy = energy
    add_child(lamp)


func _cyclorama(radius: float) -> void:
    # Revolve the floor, a quarter circle and the wall as one inward-facing mesh.
    var bend := 2.4
    var profile := PackedVector2Array([Vector2.ZERO])
    for i in range(CURVE + 1):
        var angle := PI * 0.5 * i / CURVE
        profile.append(Vector2(radius + bend * sin(angle), bend * (1.0 - cos(angle))))
    profile.append(Vector2(radius + bend, 12.0))
    profile.append(Vector2(0.0, 12.0))
    var vertices := PackedVector3Array()
    var indices := PackedInt32Array()
    for row in profile.size():
        for i in SIDES:
            var p := profile[row]
            var angle := TAU * i / SIDES
            vertices.append(Vector3(p.x * cos(angle), p.y, p.x * sin(angle)))
            if row > 0:
                var a := (row - 1) * SIDES + i
                var b := (row - 1) * SIDES + (i + 1) % SIDES
                if p.x > 0.0:
                    indices.append_array([a, a + SIDES, b + SIDES])
                if profile[row - 1].x > 0.0:
                    indices.append_array([a, b + SIDES, b])
    var arrays := []
    arrays.resize(Mesh.ARRAY_MAX)
    arrays[Mesh.ARRAY_VERTEX] = vertices
    arrays[Mesh.ARRAY_INDEX] = indices
    var surface := ArrayMesh.new()
    surface.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
    var paper := ShaderMaterial.new()
    paper.shader = SWEEP
    paper.set_shader_parameter("floor_radius", radius)
    var cyclorama := MeshInstance3D.new()
    cyclorama.name = "Cyclorama"
    cyclorama.mesh = surface
    cyclorama.material_override = paper
    cyclorama.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
    add_child(cyclorama)


func _bind_shadows() -> void:
    # Film mounts the set first and poses the cast before the first sample.
    for rig in get_parent().find_children("*", "Skeleton3D", true, false):
        for part in BODY:
            var a: int = rig.find_bone(part[0])
            var b: int = rig.find_bone(part[1])
            if a >= 0 and b >= 0:
                _occluders.append([rig, a, b, part[2]])
    _shadows = MultiMesh.new()
    _shadows.transform_format = MultiMesh.TRANSFORM_3D
    _shadows.use_custom_data = true
    _shadows.mesh = PlaneMesh.new()
    _shadows.instance_count = _occluders.size()
    var batch := MultiMeshInstance3D.new()
    batch.name = "Penumbra"
    batch.multimesh = _shadows
    batch.material_override = ShaderMaterial.new()
    batch.material_override.shader = PENUMBRA
    batch.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
    add_child(batch)


func sample(_t: float) -> void:
    if _shadows == null:
        _bind_shadows()
    for i in _occluders.size():
        var part: Array = _occluders[i]
        var rig: Skeleton3D = part[0]
        var transform_to_stage := global_transform.affine_inverse() * rig.global_transform
        var a := transform_to_stage * rig.get_bone_global_pose(part[1]).origin
        var b := transform_to_stage * rig.get_bone_global_pose(part[2]).origin
        var p := (a + b) * 0.5
        var radius: float = part[3] * transform_to_stage.basis.get_scale().x
        # Higher parts block a smaller fraction of the softbox over a wider area.
        var blur := 0.295 * maxf(0.0, p.y)
        var area := maxf(0.00001, radius * radius + blur * blur)
        var strength := 0.30 * radius * radius / area
        var projection := p - KEY * (p.y / KEY.y)
        projection.y = 0.001
        var axis := (b - a) - KEY * ((b.y - a.y) / KEY.y)
        var width := 2.8 * sqrt(area)
        var reach := sqrt(width * width + 1.4 * axis.length_squared())
        var size := Basis.from_scale(Vector3(width, 1.0, reach))
        if axis.length_squared() > 0.00001:
            size = Basis.looking_at(axis) * size
        _shadows.set_instance_transform(i, Transform3D(size, projection))
        _shadows.set_instance_custom_data(i, Color(strength, 0.0, 0.0))
