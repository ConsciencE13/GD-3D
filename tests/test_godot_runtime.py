"""Godot startup profile and diagnostics, without launching an editor."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import gd


class GodotRuntimeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name)/"Проект с пробелами"
        self.project.mkdir()
        (self.project/"project.godot").write_text("config_version=5\n", encoding="utf8")
        self.runtime = self.project/".godot"/"gd-3d-runtime"

    def test_profile_only_changes_child_environment(self):
        original = os.environ.get("APPDATA")
        with patch.object(gd, "WIN", True):
            env = gd.profile_env(self.runtime)
        self.assertEqual(os.environ.get("APPDATA"), original)
        for key in ("APPDATA", "LOCALAPPDATA", "TMP", "TEMP"):
            self.assertEqual(Path(env[key]), (self.runtime/key).resolve())
        self.assertTrue((Path(env["APPDATA"])/"Godot"/"app_userdata").is_dir())

    def test_engine_variable_order(self):
        with patch.dict(os.environ, {"GODOT4": "/opt/four", "GODOT": "/opt/any"}):
            self.assertEqual(gd.find_binary(), "/opt/four")
            os.environ["GODOT4"] = ""
            self.assertEqual(gd.find_binary(), "/opt/any")
            del os.environ["GODOT4"]
            self.assertEqual(gd.find_binary(), "/opt/any")
            del os.environ["GODOT"]
            with patch.object(gd.shutil, "which", return_value=None), \
                 patch.dict(os.environ, {"LOCALAPPDATA": str(self.project)}), \
                 self.assertRaisesRegex(ValueError, "GODOT4.*GODOT"):
                gd.find_binary()

    def test_limit_counts_from_last_frame(self):
        frames = self.project/"frames"
        frames.mkdir()
        code = ("import sys,time,pathlib\nfor i in range(int(sys.argv[2])):\n"
                " time.sleep(float(sys.argv[3])); (pathlib.Path(sys.argv[1])/str(i)).touch()\n"
                "print('done',flush=True)\nif sys.argv[4]=='hang': time.sleep(60)")
        def job(count, pause, end):
            return [sys.executable, "-c", code, str(frames), str(count), str(pause), end]
        ready = lambda: len(list(frames.iterdir()))
        # Вся работа дольше лимита, но каждый кадр успевает: рендер доходит до конца.
        started = time.monotonic()
        self.assertEqual(gd.run(job(8, .5, "end"), self.project, 2.5, progress=ready), "done")
        self.assertGreater(time.monotonic()-started, 4)
        for p in frames.iterdir():
            p.unlink()
        with self.assertRaisesRegex(ValueError, "нет нового кадра 2 с, готово 3"):
            gd.run(job(3, .01, "hang"), self.project, 2, progress=ready)
        # Без счётчика кадров остаётся общий лимит.
        with self.assertRaises(gd.subprocess.TimeoutExpired):
            gd.run(job(0, 0, "hang"), self.project, 1)

    def test_invalid_profile_stops_before_launch(self):
        self.runtime.mkdir(parents=True)
        (self.runtime/"APPDATA").write_text("file instead of directory", encoding="utf8")
        with patch.object(gd,"WIN",True), patch.object(gd,"find_binary",return_value="godot"), \
             patch.object(gd,"_spawn") as spawn:
            with self.assertRaisesRegex(OSError, "Godot cannot write to .*APPDATA"):
                gd.open_project(self.project)
        spawn.assert_not_called()

    def test_editor_saves_process_diagnostics(self):
        proc = MagicMock()
        proc.__enter__.return_value = proc
        proc.pid = 123
        with patch.object(gd,"WIN",True), patch.object(gd,"find_binary",return_value="godot"), \
             patch.object(gd,"_spawn",return_value=proc) as spawn:
            proc.wait.return_value = 0
            result = gd.open_project(self.project)
            proc.wait.return_value = 0xC0000005
            with self.assertRaisesRegex(ValueError,"0xC0000005"):
                gd.open_project(self.project)
        cmd = spawn.call_args.args[0]
        self.assertIn("--editor", cmd)
        self.assertEqual(cmd[cmd.index("--path")+1], str(self.project))
        folders = list((self.runtime/"runs").iterdir())
        self.assertEqual(len(folders), 2)
        reports = [json.loads((folder/"run.json").read_text(encoding="utf8")) for folder in folders]
        self.assertEqual({report["exit_code"] for report in reports},{0, 0xC0000005})
        self.assertTrue(all(report["pid"]==123 and "end" in report for report in reports))
        self.assertTrue(Path(result["console"]).is_file())
