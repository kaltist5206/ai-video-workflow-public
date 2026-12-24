"""Desktop package boundaries, process coordination and interrupted updates."""

import asyncio
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from fastapi import FastAPI
from fastapi.testclient import TestClient

import desktop
from workflow import desktop_update as updates
from workflow.desktop_live import mcp_session, mcp_active, switch_lock


def archive(version="1.17.0", modify=None, minimum="1.16.0"):
    files = {k: b"" for k in updates.REQUIRED}
    files["workflow/engine.py"] = f'APP_VERSION = "{version}"\n'.encode()
    files["microcourse_workflow_v1.json"] = json.dumps({"version": version}).encode()
    meta = updates.manifest(files, version, minimum)
    files[updates.MANIFEST] = json.dumps(meta).encode()
    files.update(modify or {})
    stream = io.BytesIO()
    with ZipFile(stream, "w") as z:
        for name, data in files.items():
            z.writestr("workflow-fix/" + name, data)
    return stream.getvalue()


class DesktopTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.app = FastAPI()
        self.app.state.queue = SimpleNamespace(tasks={})
        self.app.state.setup_error = ""
        self.controller = desktop.Control(self.root, 9012, "this-session", "1.16.0", "")
        self.controller.mount(self.app)
        self.origin = "http://127.0.0.1:9012"
        self.headers = {"Origin": self.origin, "X-Desktop": "this-session"}
        self.client = TestClient(self.app, base_url=self.origin, headers=self.headers)
        self.addCleanup(self.client.close)

    def test_release_and_compatibility(self):
        data = archive()
        v, files = updates.read_package(data, "1.16.0")
        self.assertEqual(v, "1.17.0")
        self.assertIn("desktop.py", files)
        for cur in ("1.17.0", "1.18.0", "1.15.9"):
            with self.assertRaises(updates.UpdateError):
                updates.read_package(data, cur)
        with self.assertRaises(updates.UpdateError):
            updates.read_package(data, "1.16.0", "1.17.1")

    def test_reject_corrupt_protected_or_unsafe_files(self):
        for bad in (
            "../.env",
            ".env",
            "runtime/python.exe",
            "outputs/mine",
            "web/../main.js",
            "mcp-inbox/notes",
            "MCP-config.json",
            "workflow/CON.py",
            "desktop.py",
            "web/unsafe:stream",
            "extra\\desktop.py",
            "uninstall.py",
        ):
            with self.subTest(bad=bad), self.assertRaises(updates.UpdateError):
                updates.read_package(archive(modify={bad: b"tampered"}), "1.16.0")
        with self.assertRaises(updates.UpdateError):
            updates.read_package(b"broken", "1.16.0")

    def test_public_repository_and_release_integrity(self):
        self.assertEqual(updates.REPO, "kaltist5206/ai-video-workflow-public")
        self.assertEqual(updates.API, "https://api.github.com/repos/" + updates.REPO + "/")
        for tag in ({"tag_name": "v1.17.0", "assets": []},
                    {"tag_name": "v1.17.0", "assets": [
                        {"name": "windows-fix-v1.17.0.zip", "digest": "sha256:bad"}]}):
            with patch.object(updates, "fetch", side_effect=[json.dumps(tag), archive()]):
                with self.assertRaises(updates.UpdateError):
                    updates.online("1.16.0")

    def test_public_zip_download(self):
        import httpx
        requests = []
        def serve(request):
            requests.append(request)
            if request.url.host == "github.com":
                return httpx.Response(302, headers={"location": "https://release-assets.githubusercontent.com/test"})
            return httpx.Response(200, content=b"zip")
        client = httpx.Client(transport=httpx.MockTransport(serve))
        with patch.object(updates.httpx, "Client", return_value=client):
            route = "releases/download/v1.17.0/windows-fix-v1.17.0.zip"
            self.assertEqual(updates.fetch(route), b"zip")
        self.assertEqual(str(requests[0].url), "https://github.com/" + updates.REPO + "/" + route)
        self.assertTrue(all("authorization" not in r.headers for r in requests))

    def test_stable_release_only(self):
        with patch.object(
            updates, "fetch", return_value=b'{"tag_name":"v1.16.0"}'
        ) as request:
            self.assertEqual(updates.online("1.16.0"), ("1.16.0", None))
            self.assertEqual(request.call_count, 1)
        with patch.object(
            updates, "fetch", side_effect=[b'{"tag_name":"v1.17.0","assets":[{"name":"windows-fix-v1.17.0.zip"}]}', archive()]
        ) as request:
            self.assertEqual(updates.online("1.16.0")[0], "1.17.0")
            self.assertEqual(request.call_args.args[0], "releases/download/v1.17.0/windows-fix-v1.17.0.zip")
        with patch.object(
            updates, "fetch", return_value=b'{"tag_name":"v1.17.0","prerelease":true}'
        ):
            with self.assertRaises(updates.UpdateError):
                updates.online("1.16.0")

    def test_authentication_and_origin(self):
        for header in (
            {"X-Desktop": "wrong"},
            {"Host": "elsewhere"},
            {"Origin": "https://elsewhere"},
        ):
            r = self.client.post("/_desktop/quit", headers=header)
            self.assertEqual(r.status_code, 403)
        self.assertIsNone(self.controller.action)
        self.assertEqual(
            self.client.post("/_desktop/status").json()["version"], "1.16.0"
        )

    def test_inflight_and_mcp_sessions(self):
        self.app.state.queue.tasks[1] = True
        self.assertEqual(self.client.post("/_desktop/restart").status_code, 400)
        self.app.state.queue.tasks.clear()
        self.controller.in_flight = 1
        self.assertEqual(self.client.post("/_desktop/quit").status_code, 400)
        self.controller.in_flight = 0
        raw = archive()
        response = self.client.post("/_desktop/import", content=raw)
        self.assertEqual(response.json()["digest"], updates.sha(raw))
        self.assertEqual(
            self.client.post(
                "/_desktop/apply", content="not-the-confirmed-digest"
            ).status_code,
            400,
        )
        with mcp_session(self.root):
            self.assertTrue(mcp_active(self.root))
            self.assertEqual(
                self.client.post(
                    "/_desktop/apply", content=updates.sha(raw)
                ).status_code,
                400,
            )
        self.assertFalse(mcp_active(self.root))
        with switch_lock(self.root):
            with self.assertRaises(SystemExit), mcp_session(self.root):
                self.fail()
        self.assertIsNone(self.controller.action)

    def test_backup_and_rollback(self):
        users = (
            ".env",
            "MCP-config.json",
            "outputs/example",
            "mcp-inbox/example",
            "runtime/python.exe",
        )
        for name in users:
            p = self.root / name
            p.parent.mkdir(exist_ok=True)
            p.write_bytes(b"kept")
        original = self.root / "app.py"
        original.write_bytes(b"original")
        replacement = {"app.py": b"new", "web/desktop.js": b"new"}
        updates.begin(self.root, "1.16.0", replacement)
        self.assertEqual(original.read_bytes(), b"new")
        self.assertTrue(updates.recover(self.root))
        self.assertFalse(list(updates.directory(self.root).glob("save-*")))
        self.assertFalse((self.root / "web/desktop.js").exists())
        self.assertEqual(original.read_bytes(), b"original")
        updates.begin(self.root, "1.16.0", replacement)
        updates.finish(self.root)
        version, files = updates.load_backup(self.root, "previous.json")
        self.assertEqual(version, "1.16.0")
        updates.begin(self.root, "1.17.0", files)
        updates.finish(self.root)
        self.assertEqual(original.read_bytes(), b"original")
        self.assertEqual(updates.previous(self.root), "1.17.0")
        self.assertTrue(all((self.root / n).read_bytes() == b"kept" for n in users))

    def test_write_failure_restores_changed_files(self):
        path = self.root / "app.py"
        path.write_bytes(b"old")
        real = updates.atomic

        def fail_second(p, raw):
            if p == self.root / "desktop.py":
                raise PermissionError("locked")
            real(p, raw)

        with (
            patch.object(updates, "atomic", side_effect=fail_second),
            self.assertRaises(PermissionError),
        ):
            updates.begin(
                self.root, "1.16.0", {"app.py": b"changed", "desktop.py": b"changed"}
            )
        self.assertEqual(path.read_bytes(), b"old")

    def test_local_probe_filters_details(self):
        result = asyncio.run(desktop.probe())
        self.assertEqual(set(result), {"version", "voice", "ffmpeg", "tools", "ready"})
        self.assertGreaterEqual(result["tools"], 13)

    def test_packaged_desktop_uses_accepted_paths(self):
        from tools.build_windows import copy_application

        copy_application(self.root)
        names = {
            p.relative_to(self.root).as_posix(): p.read_bytes()
            for p in self.root.rglob("*")
            if p.is_file()
        }
        updates.check_names(names)
        self.assertTrue(
            updates.REQUIRED - {"MicroCourse.exe", "uninstall.py"} <= names.keys()
        )
        for filename in (
            "web/desktop.html",
            "web/desktop.js",
            "web/desktop.css",
            "web/desktop.svg",
        ):
            self.assertIn(filename, names)
