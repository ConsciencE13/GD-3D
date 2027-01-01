"""Measure neutral face contours and all 128 signed shape corners on two native projects.

Use the actual ArrayMesh in an isolated Godot project. Measurements are in model
millimetres. They exclude hair, caps, pose, texture and lighting. A smaller local
interpolation residual means a smoother outline, not necessarily a better likeness.
"""
import argparse
from itertools import product
import json
from pathlib import Path
import shutil
import sys
import tempfile
from zipfile import ZipFile

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import cast
import gd


EXTRACT = """extends SceneTree
func _initialize() -> void:
    var path := OS.get_cmdline_user_args()[0]
    var mesh := load(path) as ArrayMesh
    assert(mesh.blend_shape_mode == Mesh.BLEND_SHAPE_MODE_NORMALIZED)
    var base := mesh.surface_get_arrays(0)
    var shapes := mesh.surface_get_blend_shape_arrays(0)
    var out := FileAccess.open("res://arrays.bin", FileAccess.WRITE)
    out.store_buffer(base[Mesh.ARRAY_INDEX].to_byte_array())
    out.store_buffer(base[Mesh.ARRAY_VERTEX].to_byte_array())
    var names := PackedStringArray()
    for j in mesh.get_blend_shape_count():
        names.append(mesh.get_blend_shape_name(j))
    for key in ["width", "jaw", "nose", "eyes", "spacing", "smile", "brow"]:
        var i := names.find(key)
        assert(i >= 0)
        out.store_buffer(shapes[i][Mesh.ARRAY_VERTEX].to_byte_array())
    out.close()
    print("ARRAYS_OK")
    quit()
"""


def read_face(root, engine):
    actor = cast.valid_id(cast.read(root / "take.json")["actors"][0]["cast"])
    with ZipFile(root / "source" / actor / "base.gdseed") as z:
        info = json.loads(z.read("info"))
        rest = np.frombuffer(z.read("p"), "<f4").reshape(-1, 3)
    with tempfile.TemporaryDirectory(prefix="gd-contour-") as tmp:
        folder = Path(tmp)
        dest = folder / "cast" / actor
        dest.mkdir(parents=True)
        for name in ("mesh.res", "atlas.res"):
            shutil.copyfile(root / "cast" / actor / name, dest / name)
        (folder / "project.godot").write_text("config_version=5\n", encoding="utf8")
        (folder / "read.gd").write_text(EXTRACT, encoding="utf8")
        log = gd.run([engine, "--headless", "--path", folder, "--log-file", folder / "log",
                      "--quit-after", "15", "--script", "res://read.gd", "--",
                      f"res://cast/{actor}/mesh.res"], folder, 60, gd.profile_env(folder))
        if "ARRAYS_OK" not in log:
            raise ValueError(log[-1800:])
        with (folder / "arrays.bin").open("rb") as f:
            tri = np.fromfile(f, "<i4", 3 * info["triangles"]).reshape(-1, 3)
            points = np.fromfile(f, "<f4").reshape(8, info["vertices"], 3)
    if not np.array_equal(rest, points[0]) or not np.isfinite(points).all():
        raise ValueError(f"Unexpected mesh or invalid coordinates in {root}")
    first = info["head_start"]
    end = first + info["face_count"]
    inside = ((tri >= first) & (tri < end)).all(axis=1)
    return points[:, first:end].astype(float) * 1000, tri[inside] - first


def extremes(points, tri):
    def normals(p):
        a, b, c = p[tri.T]
        return np.cross(b - a, c - a)

    base = points[0]
    reference = normals(base)
    area = np.linalg.norm(reference, axis=1)
    if not len(area) or np.any(area == 0):
        raise ValueError("Empty or degenerate base face")
    deltas = points[1:] - base
    minimum, cosine, failed = 1., 1., 0
    for weights in product((-1, 1), repeat=len(deltas)):
        n = normals(base + np.einsum("i,ijk->jk", weights, deltas))
        length = np.linalg.norm(n, axis=1)
        dot = np.sum(n * reference, axis=1)
        failed += int(np.any(dot <= 0))
        minimum = min(minimum, np.min(length / area))
        cosine = min(cosine, np.min(dot / np.maximum(length * area, 1e-30)))
    return {"tested": 2**len(deltas), "degenerate_or_flipped": failed,
            "min_area_ratio": round(minimum, 4), "min_normal_cosine": round(cosine, 4)}


def measure(root, engine):
    points, tri = read_face(root, engine)
    heights, rows = np.unique(points[0, :, 1], return_inverse=True)
    rows = rows.ravel()
    heights -= heights[0]
    sample = (heights[1:-1] >= 12) & (heights[1:-1] <= 120)
    if not sample.any():
        raise ValueError("Expected horizontal face sections above the chin")
    # Project both yaw directions. Each latitude's outward extent is measured
    # against the chord through its neighbours at their actual, uneven heights.
    fraction = np.diff(heights)[:-1] / (heights[2:] - heights[:-2])
    x, _, z = points[0].T
    rms = {}
    for angle in (35, 45, 55):
        a = np.radians(angle)
        errors = []
        for side in (-1, 1):
            edge = np.full(len(heights), -np.inf)
            np.maximum.at(edge, rows, side*x*np.cos(a) + z*np.sin(a))
            chord = edge[:-2] + fraction * (edge[2:] - edge[:-2])
            errors.append((edge[1:-1] - chord)[sample])
        rms[str(angle)] = round(float(np.sqrt(np.mean(np.square(errors)))), 4)
    return {"rows": int(sample.sum()), "rms_mm": rms, "corners": extremes(points, tri)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    binary, _ = gd.engine()
    result = {k: measure(root, binary) for k, root in vars(args).items()}
    print(json.dumps(result, allow_nan=False))
    sys.exit(int(result["after"]["corners"]["degenerate_or_flipped"] > 0))
