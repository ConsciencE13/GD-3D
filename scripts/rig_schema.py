"""Public skin contract. Scene control points keep their own names and units."""
RIG = "psx-body-32"
VERSION = "2.0.1"
INDEX = "RIG-32"
GENERATOR = "3D-PSX "+VERSION+" / "+INDEX
SKIN_META = {"skillVersion": VERSION, "rigIndex": INDEX, "skinRig": RIG, "jointCount": 32}
FINGERS = ("Thumb", "Index", "Middle", "Ring", "Little")
SIDES = (".R", ".L")
PARENT = {"Hips": None, "Spine": "Hips", "Spine2": "Spine", "Chest": "Spine2",
          "Neck": "Chest", "Head": "Neck"}
for side in SIDES:
    PARENT["Clavicle"+side] = "Chest"
    for child, parent in [("Arm", "Clavicle"), ("Forearm", "Arm"), ("Hand", "Forearm")]:
        PARENT[child+side] = parent+side
    for finger in FINGERS:
        PARENT[finger+side] = "Hand"+side
    PARENT["Leg"+side] = "Hips"
    for child, parent in [("Shin", "Leg"), ("Boot", "Shin"), ("Toe", "Boot")]:
        PARENT[child+side] = parent+side
NAMES = tuple(PARENT)
EXTRAS = ("Spine2",) + tuple(k+s for s in SIDES for k in ("Clavicle", "Toe", *FINGERS))
DEMO = ("Hand_Signal", "Jump_Roll")
CLIPS = ("Stand", "Walk_In_Place", "Head_Turn", *DEMO)


def _both(*names):
    return {name + side for name in names for side in SIDES}


# Minimum track sets of the five GD-PSX clips. Custom secondary motion can
# add tracks, but replacing a named clip with a single dummy channel fails.
_STANCE = _both("Arm", "Forearm", "Leg", "Shin", "Boot")
REQUIRED_ROTATIONS = {
    "Stand": _STANCE,
    "Walk_In_Place": _STANCE,
    "Head_Turn": _STANCE | {"Head"},
    "Hand_Signal": {"Spine2", "Head"} | _both("Clavicle", "Arm", "Forearm", "Hand", *FINGERS),
    "Jump_Roll": _STANCE | {"Spine", "Spine2", "Chest", "Neck", "Head"}
                 | _both("Clavicle", "Toe", *FINGERS),
}


def _bind_entry(doc, table, index, field):
    # JSON booleans and negative indices must never select a Python array entry.
    rows = doc.get(table)
    if (not isinstance(rows, list) or type(index) is not int or not 0 <= index < len(rows)
            or not isinstance(rows[index], dict)):
        raise ValueError(f"Invalid {field} index into {table}")
    return rows[index]


def check_skin_indices(doc):
    """Validate joint and inverse bind references before indexing a packed PSX skin."""
    skins, nodes = doc.get("skins"), doc.get("nodes")
    if not isinstance(skins, list) or len(skins) != 1 or not isinstance(skins[0], dict):
        raise ValueError("Expected one entry in skins")
    if not isinstance(nodes, list) or not all(isinstance(n, dict) for n in nodes):
        raise ValueError("Invalid nodes")
    skin = skins[0]
    ids = skin.get("joints")
    if (not isinstance(ids, list) or not ids
            or any(type(i) is not int or not 0 <= i < len(nodes) for i in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError("Invalid skins[0].joints indices")
    index = skin.get("inverseBindMatrices")
    ib = _bind_entry(doc, "accessors", index, "skins[0].inverseBindMatrices")
    if (type(ib.get("count")) is not int or ib["count"] != len(ids) or
            ib.get("type") != "MAT4" or ib.get("componentType") != 5126):
        raise ValueError("Invalid inverseBindMatrices array")
    view = _bind_entry(doc, "bufferViews", ib.get("bufferView"), "inverseBindMatrices.bufferView")
    buf = _bind_entry(doc, "buffers", view.get("buffer"), "inverseBindMatrices.bufferView.buffer")
    offset, size = ib.get("byteOffset", 0), view.get("byteLength")
    start, total = view.get("byteOffset", 0), buf.get("byteLength")
    if (any(type(n) is not int or n < 0 for n in (offset, size, start, total))
            or start + size > total or offset + ib["count"] * 16 * 4 > size):
        raise ValueError("inverseBindMatrices exceeds its bufferView")
    return skin


def check_structure(doc):
    if (not isinstance(doc, dict) or not isinstance(doc.get("extras"), dict)
            or not isinstance(doc.get("asset"), dict)
            or doc["asset"].get("version") != "2.0"
            or type(doc["extras"].get("jointCount")) is not int
            or any(doc["extras"].get(k)!=v for k,v in SKIN_META.items())
            or doc["asset"].get("generator")!=GENERATOR):
        raise ValueError("Invalid 2.0.1 RIG-32 metadata")
    skin = check_skin_indices(doc)
    ids, nodes = skin["joints"], doc["nodes"]
    if (tuple(nodes[i].get("name") for i in ids) != NAMES
            or type(skin.get("skeleton")) is not int or skin["skeleton"] != ids[0]
            or skin.get("name") != RIG):
        raise ValueError("Invalid PSX-32 skin")
    for i, name in zip(ids, NAMES):
        expected = [ids[j] for j, child in enumerate(NAMES) if PARENT[child] == name]
        children = nodes[i].get("children", [])
        if (not isinstance(children, list) or any(type(j) is not int for j in children)
                or sorted(children) != sorted(expected)):
            raise ValueError("Invalid hierarchy at "+name)
    attached = [i for i, n in enumerate(nodes) if "mesh" in n or "skin" in n]
    if (len(attached) != 1 or attached[0] in ids or
            any(type(nodes[attached[0]].get(k)) is not int or nodes[attached[0]][k] != 0
                for k in ("mesh", "skin"))):
        raise ValueError("Expected one mesh node attached to skin 0")
    mesh = nodes[attached[0]]
    if ("matrix" in mesh or mesh.get("translation", [0, 0, 0]) != [0, 0, 0]
            or mesh.get("scale", [1, 1, 1]) != [1, 1, 1]
            or mesh.get("rotation", [0, 0, 0, 1]) != [0, 0, 0, 1]):
        raise ValueError("Expected an identity transform for the skinned mesh")
    scene = _bind_entry(doc, "scenes", doc.get("scene", 0), "scene")
    roots = scene.get("nodes")
    if (not isinstance(roots, list) or any(type(i) is not int for i in roots)
            or sorted(roots) != sorted([attached[0], ids[0]]) or nodes[attached[0]].get("children")):
        raise ValueError("Expected the skinned mesh and Hips as scene roots")
    check_channels(doc, ids)


def _keys(doc, index, kind, width):
    a = _bind_entry(doc, "accessors", index, "animation accessor")
    view = _bind_entry(doc, "bufferViews", a.get("bufferView"), "animation bufferView")
    buf = _bind_entry(doc, "buffers", view.get("buffer"), "animation buffer")
    n, off = a.get("count"), a.get("byteOffset", 0)
    start, size, total = view.get("byteOffset", 0), view.get("byteLength"), buf.get("byteLength")
    if (a.get("type") != kind or a.get("componentType") != 5126 or "sparse" in a
            or a.get("normalized", False) is not False or view.get("byteStride", width) != width
            or any(type(i) is not int or i < 0 for i in (n, off, start, size, total))
            or n < 2 or (start + off) % 4 or off + width*n > size or start + size > total
            or view["buffer"] != 0 or "uri" in buf):
        raise ValueError(f"Invalid packed animation accessor {index} ({kind})")
    return n


def check_channels(doc, joints):
    """Validate the same packed tracks consumed by the Godot walk importer."""
    clips = doc.get("animations")
    if (not isinstance(clips, list) or not all(isinstance(c, dict) for c in clips)
            or tuple(c.get("name") for c in clips) != CLIPS):
        raise ValueError("Incomplete RIG-32 clip set")
    for clip in clips:
        name, channels = clip["name"], clip.get("channels")
        if not isinstance(channels, list) or not channels:
            raise ValueError(f"Missing channels in {name}")
        seen, used = set(), set()
        for channel in channels:
            target = channel.get("target") if isinstance(channel, dict) else None
            if not isinstance(target, dict):
                raise ValueError(f"Invalid target in {name}")
            node, path = target.get("node"), target.get("path")
            if (type(node) is not int or node not in joints or path not in ("rotation", "translation")
                    or (node, path) in seen):
                raise ValueError(f"Invalid or duplicate track in {name}")
            seen.add((node, path))
            s = _bind_entry(clip, "samplers", channel.get("sampler"), name)
            used.add(channel["sampler"])
            kind, width = ("VEC4", 16) if path == "rotation" else ("VEC3", 12)
            if (s.get("interpolation", "LINEAR") != "LINEAR"
                    or _keys(doc, s.get("input"), "SCALAR", 4) != _keys(doc, s.get("output"), kind, width)):
                raise ValueError(f"Invalid linear keys in {name}")
        if len(used) != len(clip["samplers"]):
            raise ValueError(f"Unused sampler in {name}")
        named = {(doc["nodes"][node]["name"], path) for node, path in seen}
        required = {(bone, "rotation") for bone in REQUIRED_ROTATIONS[name]}
        required.add(("Hips", "translation"))
        if not required <= named:
            raise ValueError(f"Missing tracks in {name}: {sorted(required - named)}")
