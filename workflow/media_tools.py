"""Locate and check the exact FFmpeg executables used by every rendering path."""

import gzip
import os
import shutil
import subprocess
import sys
import tempfile
import zlib
from functools import lru_cache
from pathlib import Path

from filelock import FileLock, Timeout

MEDIA = Path(__file__).resolve().parents[1] / "runtime" / "media"
WINDOWS = sys.platform == "win32"
TOOLS = ("ffmpeg", "ffprobe")


class MediaToolError(ValueError):
    """Actionable error for the web launcher and MCP service check."""


def restore(target):
    """Unpack a missing bundled tool once, even when app.py bypasses the launcher."""
    packed = target.with_suffix(".exe.gz")
    if target.is_file() or not packed.is_file():
        return
    try:
        with FileLock(str(target) + ".lock", timeout=120):
            if target.is_file():
                return
            print(f"首次启动，正在解压 {target.name}…", file=sys.stderr, flush=True)
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as out:
                temporary = Path(out.name)
            try:
                with gzip.open(packed, "rb") as src, temporary.open("wb") as out:
                    shutil.copyfileobj(src, out, length=1024 * 1024)
                    if not out.tell():
                        raise gzip.BadGzipFile("empty executable")
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)
    except (gzip.BadGzipFile, EOFError, zlib.error) as exc:
        raise MediaToolError(f"{packed.name} 不完整，请重新下载免安装包并全部解压到新文件夹。") from exc
    except Timeout as exc:
        raise MediaToolError(f"{target.name} 正在准备，请稍后重新检测。") from exc
    except OSError as exc:
        raise MediaToolError(
            f"无法解压 {target.name}，请检查剩余空间和文件夹写入权限。若公司策略限制程序运行，请联系 IT。"
        ) from exc


def executable(tool):
    if tool not in TOOLS:
        raise ValueError("未知的音视频工具")
    name = tool + ".exe" if WINDOWS else tool
    if WINDOWS:
        target = MEDIA / name
        restore(target)
        if target.is_file():
            return str(target)
    # Source installs may have a system copy. Resolve before changing the child's cwd.
    path = shutil.which(name)
    if path:
        return os.path.abspath(path)
    if WINDOWS and MEDIA.parent.is_dir():
        raise MediaToolError(
            f"缺少 runtime\\media\\{name} 和 {name}.gz。请将完整免安装包全部解压到新文件夹，"
            "双击 Start.cmd。若文件再次消失，请联系公司 IT 核查。"
        )
    raise MediaToolError(
        f"找不到 {name}。源码版需安装包含 ffmpeg 和 ffprobe 的 FFmpeg，并把 bin 目录加入 PATH。"
    )


@lru_cache(maxsize=16)
def _probe(path, size, modified_ns):
    result = subprocess.run(
        [path, "-version"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=15,
        check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if not result.stdout.lower().startswith((Path(path).stem.lower() + " version").encode()):
        raise MediaToolError(f"{Path(path).name} 版本信息异常，请检查 FFmpeg 安装。")
    version = result.stdout.splitlines()[0].split()[2:3]
    if Path(path).stem.lower() != "ffmpeg":
        return
    # Exercise the actual review filter before a job can spend time or money. Probe
    # with two synthetic frames so stripped or backported builds work by capability.
    for mode in (("-fps_mode", "passthrough"), ("-vsync", "0")):
        test = subprocess.run(
            [
                path,
                "-v",
                "error",
                "-xerror",
                "-f",
                "rawvideo",
                "-pixel_format",
                "gray",
                "-video_size",
                "32x18",
                "-i",
                "pipe:0",
                "-an",
                "-vf",
                REVIEW_FILTER,
                *mode,
                "-frames:v",
                "3",
                "-f",
                "rawvideo",
                "pipe:1",
            ],
            input=bytes(576) + bytes([255]) * 576,
            capture_output=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if not test.returncode and len(test.stdout) == 1152 and test.stdout[0] < test.stdout[576]:
            return {"version": version[0].decode(errors="replace") if version else "", "review_mode": mode}
        if b"fps_mode" not in test.stderr:
            break
    raise MediaToolError(
        "FFmpeg 逐帧自检失败。请检查版本是否支持逐帧输出、scale 和 gray，或重新解压完整免安装包后重启 MCP。"
    )


REVIEW_FILTER = "scale=32:18,format=gray"


def check_tool(tool):
    path = executable(tool)
    try:
        info = os.stat(path)
        return _probe(path, info.st_size, info.st_mtime_ns)
    except PermissionError as exc:
        raise MediaToolError(f"已找到 {tool}，但系统拒绝运行。请联系 IT 检查此程序的执行权限。") from exc
    except (subprocess.SubprocessError, OSError) as exc:
        raise MediaToolError(
            f"已找到 {tool}，但无法正常运行。请核对系统版本和程序完整性，或请公司 IT 检查运行限制。"
        ) from exc
