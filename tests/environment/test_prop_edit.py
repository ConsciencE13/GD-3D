"""Run with GD_PROP_TEST=1 to include the real headless PackedScene checks."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/"scripts"))
import gd
import prop_edit
import checkpoint


SAMPLE = """
[node name="Table" type="Node3D" parent="."]
position = Vector3(0, 0.8, 0)
rotation_degrees = Vector3(0, 14, 0)

[node name="Top" type="MeshInstance3D" parent="Table"]
mesh = SubResource("Mesh_ground")

[node name="Item" type="Node3D" parent="Table"]
position = Vector3(1, 0.1, 0)

[node name="Cube" type="MeshInstance3D" parent="Table/Item"]
position = Vector3(0, 0.1, 0)
scale = Vector3(0.1, 1, 0.1)
mesh = SubResource("Mesh_ground")

[node name="Item" type="MeshInstance3D" parent="Props"]
position = Vector3(-1, 1, 0)
scale = Vector3(0.1, 1, 0.1)
mesh = SubResource("Mesh_ground")
"""


class PropEdit(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name).resolve()/"scene"
        with patch.object(sys, "argv", ["gd.py", "init", str(self.project), "--set", "empty"]):
            gd.main()
        self.scene = self.project/"environment.tscn"
        self.source = self.scene.read_bytes() + SAMPLE.encode()
        self.scene.write_bytes(self.source)

    def test_only_one_position_or_origin(self):
        for old, new in [
            ("position = Vector3(1, .1, 0)", "position = Vector3(2, 0.1, 0)"),
            ("transform = Transform3D(0, 0, 1, 0, 1, 0, -1, 0, 0, 1, .1, 0)",
             "transform = Transform3D(0, 0, 1, 0, 1, 0, -1, 0, 0, 2, 0.1, 0)"),
        ]:
            raw = SAMPLE.replace("position = Vector3(1, 0.1, 0)", old + " ; ручная правка")
            raw = raw.replace('parent="Table"]', 'parent="Table" unique_id=12]').replace("\n", "\r\n")
            updated = prop_edit.patch_position(raw.encode(), "Table/Item", (2, .1, 0))
            self.assertEqual(updated.decode(), raw.replace(old, new))
        missing = self.source.replace(b"position = Vector3(1, 0.1, 0)\n", b"")
        self.assertEqual(prop_edit.patch_position(missing, "Table/Item", (1, .1, 0)), self.source)

    def test_missing_ambiguous_and_unsafe_paths(self):
        for path in ("Table/Missing", "../Item", "/Table/Item", "Table//Item", "Table/Item:position", "%Item"):
            with self.assertRaises(ValueError):
                prop_edit.edit(self.project, path, "Table/Top", (0, .1, 0), True)
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            prop_edit.patch_position(self.source*2, "Table/Item", (0, .1, 0))
        with self.assertRaisesRegex(ValueError, "finite"):
            prop_edit.patch_position(self.source, "Table/Item", (0, float("nan"), 0))
        self.assertEqual(self.scene.read_bytes(), self.source)

    def test_concurrent_save_preserved(self):
        def editor_save(*_args):
            self.scene.write_bytes(self.source + b"; edited\n")
            return {}
        with patch.object(prop_edit, "probe", side_effect=editor_save):
            with self.assertRaisesRegex(ValueError, "changed during inspection"):
                prop_edit.edit(self.project, "Table/Item", "Table/Top", (2, .1, 0), True)
        self.assertEqual(self.scene.read_bytes(), self.source + b"; edited\n")

    @unittest.skipUnless(os.getenv("GD_PROP_TEST") == "1", "opt in to Godot")
    def test_owner_support_neighbours_and_resume(self):
        checkpoint.save(self.project, revision=0, modules=["environment"], done="Scene", next_step="Move")
        saved = self.source.replace(b"Vector3(-1, 1, 0)", b"Vector3(-1.15, 1, 0)")
        self.scene.write_bytes(saved)
        self.assertEqual(checkpoint.load(self.project)["changed"], ["environment.tscn"])
        for pos, why in [((1, .3, 0), "gap"), ((4, .1, 0), "outside"), ((-1, .1, 0), "intersection")]:
            with self.assertRaisesRegex(ValueError, why):
                prop_edit.edit(self.project, "Table/Item", "Table/Top", pos, True)
            self.assertEqual(self.scene.read_bytes(), saved)
        unowned = saved.replace(b'parent="Table/Item"]', b'parent="Table/Item" owner="Table"]')
        self.scene.write_bytes(unowned)
        with self.assertRaisesRegex(ValueError, "owner"):
            prop_edit.edit(self.project, "Table/Item", "Table/Top", (2, .1, 0), True)
        self.assertEqual(self.scene.read_bytes(), unowned)
        self.scene.write_bytes(saved)
        preview = prop_edit.edit(self.project, "Table/Item", "Table/Top", (2, .1, 0))
        self.assertFalse(preview["applied"])
        self.assertEqual(self.scene.read_bytes(), saved)
        result = prop_edit.edit(self.project, "Table/Item", "Table/Top", (2, .1, 0), True)
        self.assertTrue(result["applied"])
        self.assertEqual(self.scene.read_bytes(), saved.replace(b"Vector3(1, 0.1, 0)", b"Vector3(2, 0.1, 0)"))

    @unittest.skipUnless(os.getenv("GD_PROP_TEST") == "1", "opt in to Godot")
    def test_editor_transform_and_tilted_table(self):
        matrix = b"transform = Transform3D(0, 0, 1, 0, 1, 0, -1, 0, 0, 1, 0.1, 0)"
        saved = self.source.replace(b"position = Vector3(1, 0.1, 0)", matrix)
        self.scene.write_bytes(saved.replace(b"Vector3(0, 14, 0)", b"Vector3(4, 14, 0)"))
        with self.assertRaisesRegex(ValueError, "horizontal"):
            prop_edit.edit(self.project, "Table/Item", "Table/Top", (2, .1, 0), True)
        self.scene.write_bytes(saved)
        prop_edit.edit(self.project, "Table/Item", "Table/Top", (2, .1, 0), True)
        self.assertEqual(self.scene.read_bytes(), saved.replace(matrix, matrix.replace(b"1, 0.1", b"2, 0.1")))
