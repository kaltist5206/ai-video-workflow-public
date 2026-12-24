"""Regressions for Windows portable builds without a working global PATH."""

import gzip
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import app
from workflow import media_tools
from workflow.mcp_tools import CourseTools
from workflow.media import command


class BundledTools(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.media = Path(folder.name) / "微课 (A)" / "runtime" / "media"
        self.media.mkdir(parents=True)
        self.enterContext(patch.object(media_tools, "MEDIA", self.media))
        self.enterContext(patch.object(media_tools, "WINDOWS", True))
        self.enterContext(patch.dict(os.environ, PATH="", PATHEXT=".BAT", OUTPUT_DIR=folder.name))

    def test_portable_paths_and_gzip_restore_do_not_require_the_launcher(self):
        for name in ("ffmpeg", "ffprobe"):
            path = self.media / (name + ".exe")
            packed = path.with_suffix(".exe.gz")
            packed.write_bytes(gzip.compress(b"binary"))
            with patch.object(shutil, "which", side_effect=AssertionError("unexpected PATH lookup")):
                self.assertEqual(media_tools.executable(name), str(path))
                self.assertEqual(path.read_bytes(), b"binary")
                packed.write_bytes(b"invalid")
                self.assertEqual(media_tools.executable(name), str(path))
                with patch("workflow.media.subprocess.run") as run:
                    command([name, "-version"], self.media.parent)
                    self.assertEqual(run.call_args.args[0][0], str(path))
        self.assertEqual(os.environ["PATH"], "")

    def test_corrupt_gzip_leaves_no_partial_binary(self):
        target = self.media / "ffmpeg.exe"
        target.with_suffix(".exe.gz").write_bytes(gzip.compress(b"partial")[:-4])
        with self.assertRaisesRegex(media_tools.MediaToolError, "ffmpeg.exe.gz 不完整"):
            media_tools.executable("ffmpeg")
        self.assertFalse(target.exists())
        self.assertFalse(list(self.media.glob("tmp*")))

    def test_denied_is_not_reported_as_missing(self):
        (self.media / "ffmpeg.exe").write_bytes(b"binary")
        with (
            patch.object(subprocess, "run", side_effect=PermissionError),
            self.assertRaisesRegex(media_tools.MediaToolError, "拒绝运行"),
        ):
            media_tools.check_tool("ffmpeg")
        with (
            patch.object(subprocess, "run", side_effect=OSError),
            self.assertRaisesRegex(media_tools.MediaToolError, "无法正常运行"),
        ):
            media_tools.check_tool("ffmpeg")

    def test_missing_probe_shows_actionable_message_and_can_be_rechecked(self):
        (self.media / "ffmpeg.exe").write_bytes(b"binary")
        with (
            patch.object(media_tools, "_probe"),
            patch.object(shutil, "which", return_value=None),
            TestClient(app) as client,
        ):
            result = client.get("/")
            self.assertEqual(result.status_code, 503)
            self.assertIn("ffprobe.exe.gz", result.text)
            self.assertIn("重新检测", result.text)
            self.assertIn("ffprobe.exe.gz", CourseTools().check_services()["error"])
            (self.media / "ffprobe.exe").write_bytes(b"binary")
            self.assertEqual(client.get("/").status_code, 200)
            self.assertTrue(CourseTools().check_services()["ready"])

    def test_unbundled_system_tools_are_resolved_before_cwd_changes(self):
        with patch.object(shutil, "which", return_value="bin/ffmpeg.exe") as which:
            self.assertEqual(media_tools.executable("ffmpeg"), os.path.abspath("bin/ffmpeg.exe"))
            which.assert_called_once_with("ffmpeg.exe")
