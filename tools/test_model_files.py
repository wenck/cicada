"""The daemon's required-file manifest is the only copy; these tests keep it that way.

Run: python3 -m unittest discover -s tools -p 'test_*.py'
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from asr_service import model_files

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(path):
    with open(os.path.join(REPO, path), encoding="utf-8") as f:
        return f.read()


class Manifest(unittest.TestCase):
    def test_the_list_covers_config_and_weights(self):
        # config.json alone used to look complete while every request 500ed.
        self.assertIn("config.json", model_files.REQUIRED_FILES)
        self.assertIn("model.safetensors", model_files.REQUIRED_FILES)

    def test_a_half_copied_directory_names_what_is_missing(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "config.json"), "w").close()
            self.assertEqual(model_files.missing_files(d), ["model.safetensors", "tokenizer_config.json"])
            self.assertFalse(model_files.check_model_files(d))

    def test_a_complete_directory_passes(self):
        with tempfile.TemporaryDirectory() as d:
            for f in model_files.REQUIRED_FILES:
                open(os.path.join(d, f), "w").close()
            self.assertEqual(model_files.missing_files(d), [])
            self.assertTrue(model_files.check_model_files(d))

    def test_an_extra_file_is_not_missing(self):
        # A directory with more than the required files (tokenizer.json, merges.txt…) is complete.
        with tempfile.TemporaryDirectory() as d:
            for f in list(model_files.REQUIRED_FILES) + ["tokenizer.json", "merges.txt"]:
                open(os.path.join(d, f), "w").close()
            self.assertTrue(model_files.check_model_files(d))

    def test_the_app_keeps_no_second_copy_of_the_list(self):
        # LocalASRService.swift used to hardcode the three names. It now asks the daemon
        # (`--required-files`); a literal file name there would be the duplicate this guards against.
        swift = read("Sources/Cicada/LocalASRService.swift")
        for name in model_files.REQUIRED_FILES:
            self.assertIsNone(re.search(r'"%s"' % re.escape(name), swift),
                              "%s is hardcoded in LocalASRService.swift; ask the daemon instead" % name)
        self.assertIn("--required-files", swift)

    def test_the_daemon_reports_the_manifest_on_health_and_required_files(self):
        entry = read("tools/local_asr_service.py")
        self.assertIn("--required-files", entry)
        surface = read("tools/asr_service/app.py")
        self.assertIn("REQUIRED_FILES", surface)


class RequiredFilesEntryPoint(unittest.TestCase):
    """`--required-files` carries the directory and the file list, and needs no model stack."""

    def run_entry(self, env=None):
        return subprocess.run(
            [sys.executable, os.path.join(REPO, "tools", "local_asr_service.py"), "--required-files"],
            capture_output=True, text=True, env=env)

    def test_it_prints_the_directory_and_files(self):
        r = self.run_entry()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout),
                         {"dir": model_files.MODEL_DIR, "files": list(model_files.REQUIRED_FILES)})

    def test_it_does_not_import_the_model_stack(self):
        # Poison the model stack: importing any of it makes the entry point fail.
        with tempfile.TemporaryDirectory() as d:
            for name in ("fastapi", "numpy", "soundfile", "uvicorn", "mlx", "mlx_qwen3_asr"):
                with open(os.path.join(d, name + ".py"), "w") as f:
                    f.write("raise ImportError('must not be imported')\n")
            env = dict(os.environ)
            env["PYTHONPATH"] = d + os.pathsep + env.get("PYTHONPATH", "")
            r = self.run_entry(env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["dir"], model_files.MODEL_DIR)


if __name__ == "__main__":
    unittest.main()
