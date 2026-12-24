import ast
import gzip
import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import uninstall
from tools.build_removal import LAUNCH, released_manifest
from tools.build_windows import add_uninstaller, copy_application


class PortableUninstall(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "微课 (A)!"
        copy_application(self.root)
        for n in uninstall.BOOT:
            self.write(n, b"interpreter")
        for name in ("ffmpeg", "ffprobe"):
            self.write("runtime/media/" + name + ".exe.gz", gzip.compress(b"original"))
        self.write("runtime/voice/model.sha256", hashlib.sha256(b"voice").hexdigest().encode())
        add_uninstaller(self.root)
        tree = ast.parse((self.root / "uninstall.py").read_text(encoding="utf8"))
        self.files = ast.literal_eval(next(
            node.value for node in tree.body
            if isinstance(node, ast.Assign) and node.targets[0].id == "MANIFEST"
        ))

    def write(self, name, data=b"user"):
        p = self.root / name
        p.parent.mkdir(exist_ok=True, parents=True)
        p.write_bytes(data)
        return p

    def test_bootstraps_are_ascii_crlf_and_do_not_switch_code_pages(self):
        for payload in ((self.root / uninstall.ENTRY).read_bytes(), LAUNCH):
            self.assertTrue(payload.isascii())
            self.assertTrue(payload.endswith(b"\r\n"))
            lines = payload.split(b"\r\n")
            self.assertFalse(any(b"\r" in line or b"\n" in line for line in lines))
            self.assertNotIn(b"chcp", payload.lower())
        self.assertNotIn(b"uninstall.cmd", LAUNCH.lower())

    def test_recovery_never_executes_installed_code_and_handles_missing_entry(self):
        script = self.root / "uninstall.py"
        files = released_manifest(script.read_bytes())
        key = files["workflow/engine.py"]
        releases = {key: {"version": "test", "files": files}}
        (self.root / uninstall.ENTRY).unlink()
        script.write_bytes(b"raise SystemExit('damaged file')")
        safe = self.write("outputs/my video.mp4")
        root, release = uninstall.recovery_target(f'"{self.root / "Start.cmd"}"', releases)
        self.assertEqual(root, self.root)
        with patch("builtins.input", return_value="UNINSTALL"), patch("builtins.print"):
            self.assertEqual(uninstall.run(root, release["files"], external=True), 0)
        self.assertFalse((root / "Start.cmd").exists())
        self.assertTrue(script.exists())
        self.assertEqual(safe.read_bytes(), b"user")

    def test_recovery_refuses_unknown_versions_and_unsafe_paths(self):
        for value in (".", str(self.root), str(self.root / ".."), str(self.root.parent)):
            with self.subTest(value=value), self.assertRaises(ValueError):
                uninstall.recovery_target(value, {})
        self.assertTrue((self.root / "Start.cmd").is_file())

    def test_recovery_cancel_retains_the_old_launcher(self):
        files = released_manifest((self.root / "uninstall.py").read_bytes())
        key = files["workflow/engine.py"]
        releases = {key: {"version": "test", "files": files}}
        with patch.object(uninstall, "RECOVERY", releases), patch("builtins.print"), \
                patch("builtins.input", side_effect=[str(self.root), ""]):
            self.assertEqual(uninstall.main(), 2)
        self.assertTrue((self.root / uninstall.ENTRY).exists())

    def test_keep_personal_material_and_changed_files(self):
        self.assertIn(b"\r\n", (self.root / "Uninstall.cmd").read_bytes())
        keep = [self.write(n) for n in (
            ".env", "MCP-config.json", "mcp-inbox/课程.pdf", "outputs/.cache/voice.wav",
            "outputs/原片.mp4", "我的材料.docx", "microcourse_workflow_v1.json",
            "workflow/extra.py", "runtime/voice/custom.onnx", "runtime/media/ffprobe.exe",
        )]
        remove = [
            self.write("runtime/voice/model.onnx", b"voice"),
            self.write("runtime/media/ffmpeg.exe", b"original"),
            self.write(".launcher.lock", b""),
        ]
        with patch("builtins.input", return_value="UNINSTALL"), patch("builtins.print"):
            self.assertEqual(uninstall.run(self.root, self.files), 0)
        self.assertTrue(all(p.read_bytes() == b"user" for p in keep))
        self.assertFalse(any(p.exists() for p in remove))
        self.assertFalse((self.root / "runtime/python.exe").exists())
        self.assertFalse((self.root / "Start.cmd").exists())
        self.assertFalse((self.root / "uninstall.py").exists())
        # The parent cmd reads its final block and removes itself after Python exits.
        self.assertTrue((self.root / "Uninstall.cmd").is_file())

    def test_cancel_and_eof_never_remove(self):
        for value in ("", "Y", "uninstall", EOFError()):
            with patch("builtins.input", side_effect=[value]), patch("builtins.print"), \
                    patch("uninstall.remove") as remove:
                self.assertEqual(uninstall.run(self.root, self.files), 2)
                remove.assert_not_called()
        self.assertTrue((self.root / "Start.cmd").exists())

    def test_reject_wrong_version_and_checkout(self):
        self.write(".git", b"gitdir: other")
        with self.assertRaises(ValueError):
            uninstall.plan(self.root, self.files)
        (self.root / ".git").unlink()
        self.write("workflow/engine.py", b"other version")
        with self.assertRaises(ValueError):
            uninstall.plan(self.root, self.files)
        self.assertTrue((self.root / "Start.cmd").exists())

    def test_preflight_busy_or_changed_after_preview(self):
        selected, _ = uninstall.plan(self.root, self.files)
        with patch("uninstall.windows_preflight", side_effect=PermissionError("busy")), self.assertRaises(PermissionError):
            uninstall.remove(self.root, selected)
        self.write("web/index.html", b"changed after preview")
        with self.assertRaises(ValueError):
            uninstall.remove(self.root, selected)
        self.assertTrue((self.root / "Start.cmd").is_file())
        self.assertTrue((self.root / "runtime/python.exe").is_file())

    def test_no_traversal_or_protected_directories(self):
        for n in ("../user", "runtime/../../file", "runtime\\..\\file", "/root", "x:thing",
                  "C:/file", ".env", "outputs/data", "MCP-config.json", "mcp-inbox/course"):
            with self.subTest(name=n), self.assertRaises(ValueError):
                uninstall.checked_path(self.root, n)

    @unittest.skipIf(os.name == "nt", "Windows symlinks may require elevated privileges")
    def test_symlink_in_place_of_a_directory_stops_removal(self):
        selected, _ = uninstall.plan(self.root, self.files)
        folder = self.root / "web"
        moved = self.root.parent / "outside"
        folder.rename(moved)
        folder.symlink_to(moved, target_is_directory=True)
        with self.assertRaises(ValueError):
            uninstall.remove(self.root, selected)
        self.assertTrue((moved / "index.html").is_file())
        self.assertTrue((self.root / "Start.cmd").is_file())
