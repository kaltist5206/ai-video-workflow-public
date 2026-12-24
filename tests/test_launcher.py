import gzip
import json
import os
import socket
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import app
from launch import HOST, local_socket, main, prepare
from tools.build_windows import copy_application


class WindowsStart(unittest.TestCase):
    def test_package_allows_foreign_working_directory_and_preserves_settings(self):
        with tempfile.TemporaryDirectory() as temp, chdir(temp), patch.dict(os.environ):
            root = Path(temp) / "微课 (A)"
            copy_application(root)
            self.assertFalse((root / ".env").exists())
            self.assertFalse((root / "outputs").exists())
            self.assertIn(b'pushd "%~dp0" || goto :badpath\r\n', (root / "Start.cmd").read_bytes())
            self.assertIn(b"\r\n", (root / "Settings.cmd").read_bytes())
            media = root / "runtime" / "media"
            media.mkdir(parents=True)
            packed = media / "ffmpeg.exe.gz"
            packed.write_bytes(gzip.compress(b"test binary"))
            prepare(root)
            self.assertEqual((media / "ffmpeg.exe").read_bytes(), b"test binary")
            packed.write_bytes(b"do not unpack again")
            prepare(root)
            self.assertEqual(Path.cwd(), root.resolve())
            self.assertEqual(os.environ["PATH"].split(os.pathsep)[0], str(media))
            self.assertEqual(Path(".env").read_bytes(), Path(".env.example").read_bytes())
            Path(".env").write_text("ARK_API_KEY=test-only", encoding="utf8")
            prepare(root)
            self.assertEqual(Path(".env").read_text(), "ARK_API_KEY=test-only")

    def test_second_click_opens_the_existing_server(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("launch.ROOT", Path(tmp)),
            patch("launch.FileLock") as lock,
            patch("launch.open_page") as open_page,
        ):
            (Path(tmp) / ".launcher.port").write_text("45212", encoding="ascii")
            lock.return_value.acquire.side_effect = OSError(0, "Error")
            main()
            open_page.assert_called_once_with(45212)

    def test_local_socket_falls_back_if_busy(self):
        with socket.socket() as occupied:
            try:
                occupied.bind((HOST, 8000))
                occupied.listen()
            except OSError:
                pass
            with local_socket() as bound:
                host, port = bound.getsockname()
                self.assertEqual(host, HOST)
                self.assertNotIn(port, (0, 8000))

    def test_demo_and_library_without_paid_calls(self):
        with (
            tempfile.TemporaryDirectory() as temp,
            patch.dict(
                os.environ,
                OUTPUT_DIR=temp,
                TTS_API_URL="https://invalid.example",
                TTS_API_KEY="never-include-in-html",
                SEEDREAM_API_KEY="never-include-in-html",
                SEEDANCE_API_KEY="never-include-in-html",
            ),
            TestClient(app) as client,
        ):
            home = client.get("/")
            self.assertIn("试做本地短片", home.text)
            self.assertNotIn("never-include-in-html", home.text)
            self.assertIn("还没有作品", client.get("/library").text)
            with patch.object(app.state.queue, "start"):
                result = client.post("/demo", follow_redirects=False)
                self.assertEqual(result.status_code, 303)
                request = next(Path(temp).glob("*/request.json"))
                data = json.loads(request.read_text(encoding="utf8"))["data"]
                self.assertEqual(data["media_mode"], "existing")
                self.assertFalse(data["rewrite"])
                self.assertTrue(data["local_demo"])
                self.assertIn(result.headers["location"], client.get("/library").text)
                request.write_text(json.dumps({"data": {"title": "<h2>新片</h2>"}}), encoding="utf8")
                self.assertIn("&lt;h2&gt;新片", client.get("/library").text)
                request.write_text("broken", encoding="utf8")
                self.assertEqual(client.get("/library").status_code, 200)
