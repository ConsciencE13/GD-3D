extends RefCounted
## Materials for the five single-surface RIG-32 actors imported with GLTFDocument.

const _SHADER = preload("skin.gdshader")
const _STRIDE := 256
# Measured on the five T-poses in millimetres. Y/Z locate the lip seam,
# X is centred. The last two values are half-width and corner elevation.
const _MOUTH := {
    "mira": Vector4(1558.5, 103.1, 25.0, 0.0),
    "beach_girl": Vector4(1594.0, 109.0, 26.0, -1.5),
    "patrol": Vector4(1583.5, 136.7, 24.5, -3.0),
    "relay": Vector4(1532.0, 135.5, 33.0, 9.5),
    "vibeman": Vector4(1635.5, 119.7, 21.0, -2.7)
}
static var _unlit: Shader
static var _loose: Shader

# Call once after generate_scene, while GLTFState still owns its ImporterMesh.
# ArrayMesh stores COLOR as UNORM8. Keep the original floats without rebuilding
# the mesh, its skin or its animation tracks.
static func capture(rig: Node3D, state: GLTFState) -> void:
    var meshes := rig.find_children("*", "MeshInstance3D", true, false)
    if state == null and rig.has_meta("wardrobe"):
        for part in meshes:
            _capture_part(part,null)
        return
    if meshes.size() != 1 or (state != null and state.meshes.size() != 1):
        push_error("Expected one RIG-32 mesh")
        return
    _capture_part(meshes[0],state)

static func _capture_part(mesh: MeshInstance3D, state: GLTFState) -> void:
    var arrays: Array
    if state == null:
        arrays = mesh.mesh.surface_get_arrays(0)
        arrays[Mesh.ARRAY_COLOR] = mesh.mesh.get_meta("linear_colors")
    else:
        arrays = state.meshes[0].mesh.get_surface_arrays(0)
    var colors: PackedColorArray = arrays[Mesh.ARRAY_COLOR].duplicate()
    # The unused alpha slot in the runtime lookup identifies material regions.
    # Never edit the source mesh, the atlas or any skin channels.
    if state == null and mesh.mesh.has_meta("hair_ranges"):
        var boundary := int(mesh.mesh.get_meta("head_start"))
        for i in boundary:
            colors[i].a = 0.
        var last := 0
        # Loose strands carry their own colour and weights: .4 skips the older lock shading.
        # Single hairs follow the locks in the list and get .43.
        var style: Array = mesh.mesh.get_meta("hair_style",[])
        var group := 0
        for region in mesh.mesh.get_meta("hair_ranges"):
            for i in range(int(region[0]),int(region[1])):
                colors[i].a = .5 if style.is_empty() else .4 if group < int(style[1]) else .43
            group += 1
            last = int(region[1])
        if mesh.mesh.get_meta("pendant",false):
            for i in range(last,boundary):
                colors[i].a = .75
    if colors.size() != mesh.mesh.surface_get_array_len(0) or colors.is_empty():
        push_error("RIG-32 COLOR_0 count differs from the imported vertex count")
        return
    var height := ceili(float(colors.size()) / _STRIDE)
    var count := _STRIDE * height
    # The bottom half stores rest positions so the jaw follows Head without
    # affecting nearby fingers, other actors or the original skeleton.
    var vertices: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
    var normals: PackedVector3Array = arrays[Mesh.ARRAY_NORMAL]
    colors.resize(count * 2)
    for i in vertices.size():
        var p := vertices[i]
        # A T-pose shadow is baked into the underside of the forearm and
        # palm. Estimate that illumination from the rest normal for cinema.
        # The scalar in W never changes the source RGB or its hue.
        var exposure := 1.0
        if absf(p.x) > 0.37 and p.y > 1.22:
            var n := normals[i]
            var energy := 1.0 + 0.25 * n.y + 0.20 * n.z - 0.12 * pow(maxf(-n.y, 0.0), 4.0)
            var arm := smoothstep(0.37, 0.66, absf(p.x)) * smoothstep(1.22, 1.32, p.y)
            exposure = lerpf(1.0, 1.0 / (energy * energy), arm)
        colors[count + i] = Color(p.x, p.y, p.z, exposure)
    var image := Image.create_from_data(_STRIDE, height * 2, false, Image.FORMAT_RGBAF, colors.to_byte_array())
    mesh.set_meta(&"psx_colors", ImageTexture.create_from_image(image))


static func apply(rig: Node3D, mode: String) -> void:
    if mode != "source" and mode != "cinema":
        push_error("Expected source or cinema")
        return
    if mode == "source" and _unlit == null:
        _unlit = Shader.new()
        _unlit.code = "#define GDPSX_SOURCE\n" + _SHADER.code
    for node in rig.find_children("*", "MeshInstance3D", true, false):
        var mesh := node as MeshInstance3D
        if mesh.mesh == null or mesh.mesh.get_surface_count() != 1:
            continue
        var original := mesh.mesh.surface_get_material(0) as BaseMaterial3D
        if original == null:
            push_error("RIG-32 material is missing")
            continue
        # Parametric characters from one_shot.py store the entire albedo in COLOR_0.
        # A white multiplier preserves this input without inventing a UV atlas.
        var atlas: Texture2D = original.albedo_texture
        if atlas == null:
            var white = Image.create(1,1,false,Image.FORMAT_RGB8)
            white.fill(Color.WHITE)
            atlas = ImageTexture.create_from_image(white)
        var material := ShaderMaterial.new()
        material.shader = _unlit if mode == "source" else _SHADER
        if mode == "cinema" and mesh.mesh.has_meta("hair_style"):
            if _loose == null:
                _loose = Shader.new()
                _loose.code = "#define GD_HAIR\n" + _SHADER.code
            material.shader = _loose
        material.set_shader_parameter(&"atlas", atlas)
        material.set_shader_parameter(&"roughness", original.roughness)
        if mesh.mesh.has_meta("hair_ranges"):
            material.set_shader_parameter(&"native_scale",mesh.mesh.get_meta("scale_factor"))
            material.set_shader_parameter(&"chin_y",mesh.mesh.get_meta("chin"))
        if mesh.has_meta(&"psx_colors"):
            material.set_shader_parameter(&"colors", mesh.get_meta(&"psx_colors"))
            material.set_shader_parameter(&"use_float_colors", true)
        else:
            push_warning("Missing ActorSkin.capture() — using 8-bit COLOR_0")
        mesh.set_surface_override_material(0, material)
        if not rig.has_meta("wardrobe") or mesh.name=="face":
            rig.set_meta(&"psx_skin", material)


static func frame_hair(rig: Node3D, skeleton: Skeleton3D, enabled: bool=true) -> void:
    if not rig.has_meta("psx_skin"):
        return
    var material: ShaderMaterial = rig.get_meta("psx_skin")
    var head := skeleton.find_bone("Head")
    var delta := skeleton.get_bone_global_pose(head) * skeleton.get_bone_global_rest(head).affine_inverse()
    material.set_shader_parameter("hair_head",delta)
    material.set_shader_parameter("follow_head",enabled)

# Уровень full: те же каналы mouth и lip_shape двигают кости. Поворот добавляется к жесту дубля,
# повторный вызов в том же кадре не накапливается.
static func _jaw(rig: Node3D, skeleton: Skeleton3D, amount: float, shape: float) -> void:
    var turn := {"Jaw": Vector3(10.*amount, 0., 0.)}
    for side in [[".L", 1.], [".R", -1.]]:
        turn["LipCorner"+side[0]] = Vector3(-1.5*maxf(shape,0.), side[1]*(5.*maxf(shape,0.)+9.*minf(shape,0.)), 0.)*amount
    var last: Dictionary = rig.get_meta(&"psx_jaw", {})
    for name in turn:
        var i := skeleton.find_bone(name)
        var base := skeleton.get_bone_pose_rotation(i)
        if last.has(name) and absf(base.dot(last[name][1])) > 1.-1e-7:
            base = last[name][0]
        skeleton.set_bone_pose_rotation(i, (base*Quaternion.from_euler(turn[name]*PI/180.)).normalized())
        last[name] = [base, skeleton.get_bone_pose_rotation(i)]
    rig.set_meta(&"psx_jaw", last)

# Optional runtime effect. Call after posing. Zero resets to the untouched GLB.
static func speak(rig: Node3D, skeleton: Skeleton3D, amount: float, reference: Variant, shape: float = 0.0, seal: float = 0.0) -> void:
    if not rig.has_meta(&"psx_skin"):
        return
    var material: ShaderMaterial = rig.get_meta(&"psx_skin")
    if is_instance_valid(skeleton) and skeleton.find_bone("Jaw") >= 0:
        material.set_shader_parameter(&"speech", 0.0)
        _jaw(rig, skeleton, clampf(amount, 0., 1.), clampf(shape, -1., 1.))
        return
    material.set_shader_parameter(&"lip_shape", clampf(shape,-1.0,1.0))
    var atlas := material.get_shader_parameter(&"atlas") as Texture2D
    var relay: bool = reference == _MOUTH.relay if reference is Vector4 else (reference is String and reference=="relay")
    material.set_shader_parameter(&"relay_bite",relay and atlas != null and atlas.get_size() == Vector2(3136,1344))
    material.set_shader_parameter(&"lip_seal", clampf(seal,0.,1.) if amount<.001 else 0.)
    if amount <= 0.0 or (not reference is Vector4 and not _MOUTH.has(reference)) or not is_instance_valid(skeleton):
        material.set_shader_parameter(&"speech", 0.0)
        return
    var head := skeleton.find_bone("Head")
    if head < 0:
        material.set_shader_parameter(&"speech", 0.0)
        return
    var pose := skeleton.get_bone_global_pose(head)
    var delta := pose.basis * skeleton.get_bone_global_rest(head).basis.inverse()
    material.set_shader_parameter(&"head_basis", delta)
    material.set_shader_parameter(&"mouth", reference if reference is Vector4 else _MOUTH[reference])
    material.set_shader_parameter(&"speech", clampf(amount, 0.0, 1.0))
