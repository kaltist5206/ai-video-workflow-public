"""Native Windows check. Run with python -X utf8 -m tools.check_windows_removal."""

import ctypes
import gzip
import os
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZipFile

from tools.build_removal import build
from tools.build_windows import add_uninstaller, copy_application, fetch


def call(cwd, command, answers, expected):
    p = subprocess.run(command, input=answers, cwd=cwd, capture_output=True, timeout=120, check=False)
    if p.returncode != expected or p.stderr:
        raise RuntimeError((p.returncode, p.stdout.decode("utf8", "replace")[-1000:],
                            p.stderr.decode("utf8", "replace")[-1000:]))
    return p.stdout


def exercise(folder, archive, codepage):
    kernel = ctypes.windll.kernel32
    if not kernel.SetConsoleCP(codepage) or not kernel.SetConsoleOutputCP(codepage):
        raise ctypes.WinError()
    print(f"Testing Windows cmd.exe on code page {codepage}", flush=True)
    root = folder / f"微课 (test)! {codepage}"
    copy_application(root)
    runtime = root / "runtime"
    with ZipFile(archive) as embedded:
        embedded.extractall(runtime)
    (runtime / "media").mkdir()
    for name in ("ffmpeg", "ffprobe"):
        (runtime / "media" / (name + ".exe.gz")).write_bytes(gzip.compress(b"fixture"))
    add_uninstaller(root)
    sentinel = root / "outputs" / "课程.txt"
    sentinel.parent.mkdir()
    sentinel.write_bytes(b"preserve")
    cmd = [os.environ["COMSPEC"], "/d", "/c", "Uninstall.cmd"]
    call(root, cmd, b"NO\r\nX\r\n", 2)
    assert (root / "Start.cmd").exists()
    if codepage == 936:
        call(root, cmd, b"UNINSTALL\r\nX\r\n", 0)
    else:
        dest = folder / "kit"
        build(folder / "kit.zip", runtime, {"test": root / "uninstall.py"})
        with ZipFile(folder / "kit.zip") as z:
            z.extractall(dest)
        (root / "Uninstall.cmd").unlink()
        call(dest, [str(dest / "runtime/python.exe"), "-I", "-B", "-S", "-X", "utf8", "remove.py"],
             f'"{root / "Start.cmd"}"\r\nUNINSTALL\r\n'.encode(), 0)
    assert sentinel.read_bytes() == b"preserve"
    assert not (root / "Start.cmd").exists()
    assert not (root / "Uninstall.cmd").exists()
    assert not (root / "uninstall.py").exists()
    assert not runtime.exists()


def main():
    if os.name != "nt":
        raise SystemExit("Use a Windows runner.")
    kernel = ctypes.windll.kernel32
    allocated = not kernel.GetConsoleCP()
    if allocated and not kernel.AllocConsole():
        raise ctypes.WinError()
    old_in, old_out = kernel.GetConsoleCP(), kernel.GetConsoleOutputCP()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            archive = fetch(folder, "python")
            for codepage in (936, 65001):
                exercise(folder, archive, codepage)
    finally:
        kernel.SetConsoleCP(old_in)
        kernel.SetConsoleOutputCP(old_out)
        if allocated:
            kernel.FreeConsole()


if __name__ == "__main__":
    main()
