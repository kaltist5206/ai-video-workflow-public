"""Portable application updates. No user files or runtime are ever extracted from a ZIP."""

import hashlib
import io
import json
import os
import re
import shutil
import stat
import tempfile
import zipfile
import zlib
from pathlib import Path

import httpx

REPO = "kaltist5206/ai-video-workflow-public"
API = f"https://api.github.com/repos/{REPO}/"
MAX_BYTES = 40 * 1024 * 1024
MANIFEST = "desktop-update.json"
FILES = {
    "web/desktop.svg",
    "MicroCourse.exe",
    "desktop.py",
    "launch.py",
    "app.py",
    "mcp_server.py",
    "uninstall.py",
    "microcourse_workflow_v1.json",
    "使用说明.txt",
    ".env.example",
    "Start.cmd",
    "Uninstall.cmd",
    "MCP-Setup.cmd",
    "Settings.cmd",
    "MCP-HTTP.cmd",
    "Media-Setup.cmd",
    "requirements.txt",
}
REQUIRED = {
    "desktop.py",
    "workflow/engine.py",
    "microcourse_workflow_v1.json",
    "uninstall.py",
    "workflow/desktop_update.py",
    "web/desktop.html",
    "MicroCourse.exe",
}


class UpdateError(ValueError):
    pass


def version(v):
    if not isinstance(v, str) or not re.fullmatch(
        r"(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}", v
    ):
        raise UpdateError("版本号无效。")
    return tuple(map(int, v.split(".")))


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def allowed(name):
    if not isinstance(name, str):
        return False
    if name in FILES:
        return True
    if not re.fullmatch(
        r"(?:workflow/[\w-]+\.py|web/[\w-]+\.(?:js|css|html)|"
        r"web/art/[\w-]+\.png|examples/[\w-]+\.json|docs/[\w.-]+\.md)",
        name,
        re.ASCII,
    ):
        return False
    return not re.fullmatch(
        r"con|prn|aux|nul|com\d|lpt\d", name.rsplit("/", 1)[1].split(".")[0], re.I
    )


def check_names(files):
    if (
        not isinstance(files, dict)
        or not files
        or len(files) > 400
        or not all(allowed(n) for n in files)
        or len(set(n.lower() for n in files)) != len(files)
    ):
        raise UpdateError("升级清单包含重复项或不允许替换的路径。")


def target(root, name):
    p = root / name
    if not allowed(name) or any(
        x.is_symlink() or x.is_junction() for x in (p, p.parent, p.parent.parent)
    ):
        raise UpdateError("升级路径无效，不能包含链接或目录联接。")
    if not p.resolve().is_relative_to(root.resolve()) or (
        p.exists() and not p.is_file()
    ):
        raise UpdateError("无法安全写入应用文件。")
    return p


def manifest(files, release, minimum):
    check_names(files)
    version(release)
    version(minimum)
    return dict(
        format=1,
        repository=REPO,
        version=release,
        minimum=minimum,
        files={n: sha(raw) for n, raw in sorted(files.items())},
    )


def read_package(raw, current, expected=None):
    """Accept a versioned application-only bundle, never a source or runtime archive."""
    if len(raw) > MAX_BYTES:
        raise UpdateError("请选用 windows-fix 增量包，完整安装包请另行解压。")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            members = z.infolist()
            if (
                len(members) > 450
                or sum(m.file_size for m in members) > 64 * 1024 * 1024
            ):
                raise UpdateError("升级包超出大小限制。")
            files = {}
            base = None
            for info in members:
                if info.is_dir():
                    continue
                first, slash, name = info.filename.partition("/")
                if (
                    not slash
                    or not re.fullmatch(r"[a-zA-Z0-9_.-]+", first)
                    or first in (".", "..")
                    or first != (base or first)
                    or name in files
                    or info.flag_bits & 1
                    or stat.S_ISLNK(info.external_attr >> 16)
                    or (name != MANIFEST and not allowed(name))
                ):
                    raise UpdateError(
                        "ZIP 格式不符。请使用本项目的 windows-fix 增量包。"
                    )
                base = first
                files[name] = z.read(info)
            meta = json.loads(files.pop(MANIFEST))
        check_names(files)
        if not REQUIRED <= files.keys() or not isinstance(meta, dict):
            raise UpdateError("升级文件不完整。")
        v, minimum = meta["version"], meta["minimum"]
        if meta != manifest(files, v, minimum) or (expected and v != expected):
            raise UpdateError("版本或 SHA-256 校验失败，请重新下载。")
        if version(v) <= version(current):
            raise UpdateError("只能安装比当前版本更新的增量包。")
        if version(current) < version(minimum):
            raise UpdateError("当前版本过早，请使用完整安装包。")
        if json.loads(files["microcourse_workflow_v1.json"])[
            "version"
        ] != v or not re.search(
            r'^APP_VERSION = "' + re.escape(v) + r'"$',
            files["workflow/engine.py"].decode(),
            re.M,
        ):
            raise UpdateError("课程配置与应用版本不一致。")
        for name, content in files.items():
            if name.endswith(".py"):
                compile(content, name, "exec")
        return v, files
    except UpdateError:
        raise
    except (
        ValueError,
        KeyError,
        zipfile.BadZipFile,
        RuntimeError,
        SyntaxError,
        OSError,
        TypeError,
        NotImplementedError,
        EOFError,
        RecursionError,
        zlib.error,
    ) as exc:
        raise UpdateError(
            "文件损坏或缺少桌面升级清单，请下载最新 windows-fix 包。"
        ) from exc


def directory(root):
    d = root / ".launcher.updates"
    if d.is_symlink() or d.is_junction():
        raise UpdateError("更新目录异常。")
    d.mkdir(exist_ok=True)
    return d


def atomic(path, raw):
    path.parent.mkdir(exist_ok=True, parents=True)
    temp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with temp:
            temp.write(raw)
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def previous(root):
    path = directory(root) / "previous.json"
    return json.loads(path.read_bytes())["version"] if path.is_file() else ""


def load_backup(root, name):
    d = directory(root)
    info = json.loads((d / name).read_bytes())
    version(info["version"])
    check_names(info["files"])
    folder = info["folder"]
    if not re.fullmatch(r"save-[a-zA-Z0-9_-]+", folder):
        raise UpdateError("备份目录异常。")
    files = {}
    for n, h in info["files"].items():
        path = target(d / folder, n)
        files[n] = None if h is None else path.read_bytes()
        if h is not None and sha(files[n]) != h:
            raise UpdateError("备份校验失败，请使用完整包恢复。")
    return info["version"], files


def write_set(root, files):
    for n, data in files.items():
        p = target(root, n)
        if data is None:
            p.unlink(missing_ok=True)
        elif not p.exists() or sha(p.read_bytes()) != sha(data):
            atomic(p, data)


def recover(root):
    d = directory(root)
    journal = d / "pending.json"
    if journal.exists():
        _, files = load_backup(root, journal.name)
        write_set(root, files)
        prior = json.loads(journal.read_bytes())
        journal.unlink()
        retire(d, prior)
        return True
    return False


def begin(root, current, files):
    """Write a complete, durable undo record before touching any application file."""
    check_names(files)
    version(current)
    d = directory(root)
    if (d / "pending.json").exists():
        raise UpdateError("上次升级尚未恢复。")
    if shutil.disk_usage(d).free < 96 * 1024 * 1024:
        raise UpdateError("请先为应用和备份预留 96 MB 可用空间。")
    backup = Path(tempfile.mkdtemp(dir=d, prefix="save-"))
    info = dict(version=current, folder=backup.name, files={})
    try:
        for n in files:
            src = target(root, n)
            info["files"][n] = None
            if src.is_file():
                raw = src.read_bytes()
                atomic(backup / n, raw)
                info["files"][n] = sha(raw)
        atomic(d / "pending.json", json.dumps(info, ensure_ascii=False).encode())
        write_set(root, files)
    except Exception:
        recover(root)
        shutil.rmtree(backup, ignore_errors=True)
        raise


def finish(root):
    d = directory(root)
    old = d / "previous.json"
    prior = json.loads(old.read_bytes()) if old.is_file() else None
    os.replace(d / "pending.json", old)
    retire(d, prior)


def retire(d, prior):
    # Only retire files in the last recorded snapshot, never arbitrary user folders.
    if prior and re.fullmatch(r"save-[a-zA-Z0-9_-]+", prior["folder"]):
        folder = d / prior["folder"]
        for n, h in prior["files"].items():
            try:
                p = target(folder, n)
                if h and p.is_file() and sha(p.read_bytes()) == h:
                    p.unlink()
                    while p.parent != d:
                        p = p.parent
                        p.rmdir()
            except (OSError, UpdateError):
                pass


def fetch(path):
    """Read this public project's release API and ZIPs without sending credentials."""
    if path == "releases/latest":
        url = API + path
    elif re.fullmatch(r"releases/download/v([0-9]+[.][0-9]+[.][0-9]+)/windows-fix-v\1[.]zip", path):
        url = f"https://github.com/{REPO}/{path}"
    else:
        raise UpdateError("更新路径无效。")
    try:
        with httpx.Client(timeout=45, follow_redirects=False) as client:
            for step in range(3):
                with client.stream("GET", url) as res:
                    if res.is_redirect:
                        link = httpx.URL(res.headers["location"])
                        if (link.scheme != "https" or link.port or link.userinfo
                                or link.host not in {"release-assets.githubusercontent.com",
                                                     "objects.githubusercontent.com"}):
                            raise UpdateError("下载地址异常，已停止。")
                        url = link
                        continue
                    if res.status_code in (403, 429):
                        raise UpdateError("GitHub 访问受限，请稍后重试，或从发布页下载本地升级包。")
                    if res.status_code == 404:
                        raise UpdateError("暂未找到正式版或升级包，请查看发布页。")
                    res.raise_for_status()
                    data = bytearray()
                    for chunk in res.iter_bytes(65536):
                        data.extend(chunk)
                        if len(data) > MAX_BYTES:
                            raise UpdateError("更新过大，请使用完整包。")
                    return bytes(data)
        raise UpdateError("下载重定向次数过多，请从发布页下载本地升级包。")
    except (OSError, httpx.HTTPError, KeyError, UnicodeError) as exc:
        raise UpdateError("未能连接 GitHub，请检查网络或选择本地升级包。") from exc


def online(current):
    data = json.loads(fetch("releases/latest"))
    tag = data["tag_name"]
    if not tag.startswith("v") or data.get("draft") or data.get("prerelease"):
        raise UpdateError("未找到正式版。")
    v = tag[1:]
    if version(v) <= version(current):
        return v, None
    name = f"windows-fix-{tag}.zip"
    assets = [a for a in data.get("assets", []) if a.get("name") == name]
    if len(assets) != 1:
        raise UpdateError("此版本没有增量升级包，请在发布页下载完整包。")
    raw = fetch(f"releases/download/{tag}/{name}")
    digest = assets[0].get("digest")
    if digest and digest != "sha256:" + sha(raw):
        raise UpdateError("升级包与发布页 SHA-256 不一致，已停止。")
    read_package(raw, current, expected=v)
    return v, raw
