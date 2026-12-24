"""Build the offline x64 ZIP on Linux or Windows without shipping any user files."""

import argparse
import gzip
import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
NAME = "ai-video-workflow-windows-x64"
NOTO = "https://raw.githubusercontent.com/notofonts/noto-cjk/Sans2.004/"
ASSETS = {
    "voice": (
        "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-melo-tts-zh_en.tar.bz2",
        "826530766943389dad1512371db97997f51676922039268178105d79b5db8217",
    ),
    "python": (
        "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip",
        "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3",
    ),
    "media": (
        "https://www.gyan.dev/ffmpeg/builds/packages/ffmpeg-9.1-essentials_build.zip",
        "b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd",
    ),
    "font": (
        NOTO + "Sans/SubsetOTF/SC/NotoSansSC-Regular.otf",
        "faa6c9df652116dde789d351359f3d7e5d2285a2b2a1f04a2d7244df706d5ea9",
    ),
    "font-license": (
        NOTO + "LICENSE",
        "6a73f9541c2de74158c0e7cf6b0a58ef774f5a780bf191f2d7ec9cc53efe2bf2",
    ),
}


def fetch(cache, key):
    url, digest = ASSETS[key]
    dest = cache / ("OFL.txt" if key == "font-license" else url.rsplit("/", 1)[1])
    if not dest.exists():
        partial = dest.with_suffix(".partial")
        with urllib.request.urlopen(url, timeout=120) as response, partial.open("wb") as stream:
            shutil.copyfileobj(response, stream)
    else:
        partial = dest
    with partial.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError(f"SHA256 mismatch for {partial}")
    if partial != dest:
        partial.replace(dest)
    return dest


def copy_application(dest):
    # Explicit allowlist. Never copy local .env files, uploads, logs, jobs or caches.
    names = [
        "Start.cmd",
        "Uninstall.cmd",
        "Settings.cmd",
        "MCP-Setup.cmd",
        "Media-Setup.cmd",
        "MCP-HTTP.cmd",
        "mcp_server.py",
        "docs/mcp.md",
        "docs/desktop.md",
        "docs/pilot-1.15.md",
        "launch.py",
        "desktop.py",
        "web/desktop.html",
        "web/desktop.css",
        "web/desktop.js",
        "web/desktop.svg",
        "app.py",
        "requirements.txt",
        ".env.example",
        "microcourse_workflow_v1.json",
        "使用说明.txt",
        "examples/evidence.json",
        "examples/stockroom.json",
        "examples/printing.json",
        "examples/handouts.json",
        "examples/tickets.json",
        "examples/supply.json",
        "examples/venue.json",
        "examples/library.json",
        "examples/handoff.json",
        "workflow/*.py",
        "web/index.html",
        "web/style.css",
        "web/form.js",
        "web/studio.js",
        "web/lesson.html",
        "web/studio.css",
        "web/storyboard.js",
        "web/art/general.png",
        "web/art/learning.png",
        "web/art/service.png",
        "web/art/warehouse.png",
    ]
    for name in names:
        paths = list(ROOT.glob(name))
        if not paths:
            raise FileNotFoundError(name)
        for src in paths:
            target = dest / src.relative_to(ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            if src.suffix == ".cmd":
                target.write_bytes(src.read_text(encoding="utf8").replace("\n", "\r\n").encode("utf8"))
            else:
                shutil.copyfile(src, target)


def install_voice(runtime, source):
    voice = runtime / "voice"
    voice.mkdir()
    required = {"model.onnx", "tokens.txt", "lexicon.txt", "date.fst", "number.fst",
                "phone.fst", "new_heteronym.fst", "LICENSE", "README.md"}
    with tarfile.open(source, "r|bz2") as archive:
        for member in archive:
            name = Path(member.name).name
            if not member.isfile() or name not in required or member.name != "vits-melo-tts-zh_en/" + name:
                continue
            required.remove(name)
            with archive.extractfile(member) as stream:
                if name != "model.onnx":
                    (voice / name).write_bytes(stream.read())
                    continue
                sha = hashlib.sha256()
                i = 0
                while chunk := stream.read(40 * 1024 * 1024):
                    sha.update(chunk)
                    (voice / f"model.part{i:03}").write_bytes(chunk)
                    i += 1
                (voice / "model.sha256").write_text(sha.hexdigest(), encoding="ascii")
    if required:
        raise ValueError(f"Missing voice files: {sorted(required)}")


def install_runtime(runtime, cache, wheels):
    with ZipFile(fetch(cache, "python")) as archive:
        archive.extractall(runtime)
    (runtime / "python312._pth").write_bytes(b"python312.zip\r\n.\r\npackages\r\n..\r\nimport site\r\n")
    paths = ["--no-index", "--find-links", str(wheels)] if wheels else []
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--require-hashes",
            "--only-binary=:all:",
            "--no-deps",
            "--no-compile",
            "--platform",
            "win_amd64",
            "--python-version",
            "3.12",
            "--implementation",
            "cp",
            "--abi",
            "cp312",
            *paths,
            "--target",
            str(runtime / "packages"),
            "-r",
            str(ROOT / "tools/windows-requirements.lock"),
        ],
        check=True,
    )
    # No command-line entry points are needed. Their shebangs can contain local build paths.
    for folder in ("bin", "Scripts"):
        shutil.rmtree(runtime / "packages" / folder, ignore_errors=True)
    install_voice(runtime, fetch(cache, "voice"))
    media = runtime / "media"
    media.mkdir()
    with ZipFile(fetch(cache, "media")) as archive:
        for name in ("bin/ffmpeg.exe", "bin/ffprobe.exe", "LICENSE", "README.txt"):
            with (
                archive.open("ffmpeg-9.1-essentials_build/" + name) as data,
                (media / Path(name).name).open("wb") as out,
            ):
                shutil.copyfileobj(data, out)
    shutil.copyfile(fetch(cache, "font"), runtime / "NotoSansSC-Regular.otf")
    shutil.copyfile(fetch(cache, "font-license"), runtime / "OFL.txt")
    (runtime / "SOURCES.txt").write_text(
        "\n".join(url for url, _ in ASSETS.values())
        + "\nChinese voice from MyShell.ai MeloTTS, MIT license in voice/LICENSE"
        + "\nFFmpeg GPLv3, source and build configuration in media/README.txt\n"
        + "https://github.com/FFmpeg/FFmpeg/commit/74e4393595\n"
        + "Python packages and licenses in packages/*.dist-info/\n",
        encoding="utf8",
    )


def add_uninstaller(project):
    """Called only on the clean distribution tree, never on a user's live install."""
    hashes = {}
    if (project / "uninstall.py").exists() or any(
        (project / p).exists() for p in (".env", "outputs", "mcp-inbox", "MCP-config.json", ".git")
    ):
        raise ValueError("Expected a clean staging directory")
    for item in sorted(project.rglob("*")):
        if item.is_symlink():
            raise ValueError(f"Unexpected symlink in Windows build: {item}")
        if item.is_file():
            with item.open("rb") as stream:
                hashes[item.relative_to(project).as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()

    # Include only the exact first-run expansions of the packaged media tools and voice.
    for tool in ("ffmpeg", "ffprobe"):
        name = f"runtime/media/{tool}.exe"
        with gzip.open(project / (name + ".gz"), "rb") as stream:
            hashes[name] = hashlib.file_digest(stream, "sha256").hexdigest()
    voice = project / "runtime/voice/model.sha256"
    if voice.exists():
        hashes["runtime/voice/model.onnx"] = voice.read_text(encoding="ascii").strip()
    for lock in (".launcher.lock", ".launcher.prepare.lock",
                 "runtime/media/ffmpeg.exe.lock", "runtime/media/ffprobe.exe.lock"):
        hashes[lock] = hashlib.sha256(b"").hexdigest()

    template = (ROOT / "uninstall.py").read_text(encoding="utf8")
    assert template.count("MANIFEST = {}") == 1
    source = template.replace("MANIFEST = {}", "MANIFEST = " + json.dumps(hashes, indent=1, sort_keys=True))
    (project / "uninstall.py").write_text(source, encoding="utf8", newline="\n")


def build_desktop(project, zig="zig"):
    """Build the small GUI launcher from source with Zig 0.13.0."""
    subprocess.run([zig, "cc", "-target", "x86_64-windows-gnu", "-Os", "-s",
                    "-Wl,--subsystem,windows", "desktop.c", "desktop.rc", "-lkernel32",
                    "-luser32", "-o", str((project / "MicroCourse.exe").resolve())],
                   cwd=ROOT / "tools/windows", check=True)


def build(out, cache, wheels=None, zig="zig"):
    out.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    archive = out / (NAME + ".zip")
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "ai-video-workflow"
        copy_application(project)
        build_desktop(project, zig)
        install_runtime(project / "runtime", cache, wheels)
        for tool in (project / "runtime" / "media").glob("*.exe"):
            packed = tool.with_suffix(".exe.gz")
            with tool.open("rb") as src, gzip.GzipFile(packed, "wb", compresslevel=5, mtime=0) as dst:
                shutil.copyfileobj(src, dst, length=1024 * 1024)
            tool.unlink()
        add_uninstaller(project)
        with ZipFile(archive, "w", ZIP_DEFLATED, compresslevel=5) as bundle:
            for f in sorted(project.rglob("*")):
                if f.is_file():
                    bundle.write(f, f.relative_to(tmp))
    with archive.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    archive.with_suffix(".zip.sha256").write_text(f"{digest}  {archive.name}\n", encoding="ascii")
    print(archive, digest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument("--cache", type=Path, default=ROOT / "dist" / "cache")
    parser.add_argument("--wheels", type=Path, help="Optional pre-downloaded Windows wheel directory")
    parser.add_argument("--zig", default="zig", help="Zig 0.13.0 compiler executable")
    args = parser.parse_args()
    build(args.out, args.cache, args.wheels, args.zig)
