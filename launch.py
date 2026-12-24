"""Local Windows launcher, shared by the source tree and the portable distribution."""

import hashlib
import os
import socket
import sys
import time
import webbrowser
from pathlib import Path

import uvicorn
from filelock import FileLock, Timeout

from workflow.media_tools import MediaToolError, TOOLS, restore

ROOT = Path(__file__).resolve().parent
HOST = "127.0.0.1"


def prepare_voice(voice):
    expected = voice / "model.sha256"
    if not expected.is_file():
        return
    target = voice / "model.onnx"
    digest = expected.read_text(encoding="ascii").strip()
    if target.is_file():
        with target.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() == digest:
                return
    print("正在准备离线普通话配音…", file=sys.stderr, flush=True)
    temporary = voice / "model.tmp"
    try:
        checksum = hashlib.sha256()
        with temporary.open("wb") as out:
            for part in sorted(voice.glob("model.part*")):
                with part.open("rb") as source:
                    while block := source.read(1024 * 1024):
                        checksum.update(block)
                        out.write(block)
        if checksum.hexdigest() != digest:
            raise ValueError("离线语音包不完整，请重新下载并全部解压")
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def prepare(root):
    os.chdir(root)
    # Desktop MCP hosts and the web launcher can start concurrently on first use.
    with FileLock(str(root / ".launcher.prepare.lock"), timeout=120):
        _prepare_runtime(root)


def _prepare_runtime(root):
    prepare_voice(root / "runtime" / "voice")
    media = root / "runtime" / "media"
    if media.is_dir():
        for tool in TOOLS:
            try:
                restore(media / (tool + ".exe"))
            except MediaToolError as exc:
                # Web preflight and check_services also report the problem in the client.
                print(exc, file=sys.stderr, flush=True)
        # Retain compatibility with external scripts, without relying on PATH for rendering.
        if os.pathsep not in str(media):
            os.environ["PATH"] = str(media) + os.pathsep + os.environ.get("PATH", "")
    template = root / ".env.example"
    try:
        with (root / ".env").open("xb") as target:
            target.write(template.read_bytes())
    except FileExistsError:
        pass


def local_socket():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind((HOST, 8000))
    except OSError:
        try:
            sock.bind((HOST, 0))
        except OSError:
            sock.close()
            raise
    return sock


def open_page(port):
    url = f"http://{HOST}:{port}/"
    print(f"微课制作台已启动，请保留此窗口。\n浏览器地址 {url}\n按 Ctrl+C 停止服务。", flush=True)
    if os.getenv("MICROCOURSE_NO_BROWSER") != "1":
        try:
            webbrowser.open(url)
        except (OSError, webbrowser.Error):
            print("请在浏览器中手动打开上方地址。", flush=True)


class LocalServer(uvicorn.Server):
    async def startup(self, sockets=None):
        await super().startup(sockets=sockets)
        if self.started:
            port = self.config.port
            (ROOT / ".launcher.port").write_text(str(port), encoding="ascii")
            open_page(port)


def main():
    print("正在打开微课制作台…", flush=True)
    port_file = ROOT / ".launcher.port"
    lock = FileLock(ROOT / ".launcher.lock")
    try:
        lock.acquire(timeout=0)
    except (Timeout, OSError) as exc:
        # Some Windows compatibility layers report a contested msvcrt lock with errno 0.
        if not isinstance(exc, Timeout) and exc.errno != 0:
            raise
        # A second double click should bring back the existing window, not start another worker.
        for _ in range(50):
            try:
                port = int(port_file.read_text(encoding="ascii"))
                if 0 < port < 65536:
                    open_page(port)
                    return
            except (OSError, ValueError):
                pass
            time.sleep(0.1)
        raise SystemExit("制作台正在启动，请查看已打开的命令窗口。") from None
    try:
        port_file.unlink(missing_ok=True)
        prepare(ROOT)
        from app import app

        with local_socket() as sock:
            config = uvicorn.Config(app, host=HOST, port=sock.getsockname()[1], access_log=False)
            server = LocalServer(config)
            server.run(sockets=[sock])
            if not server.started:
                raise SystemExit("网页启动失败，请查看上方提示。")
    finally:
        port_file.unlink(missing_ok=True)
        lock.release()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except PermissionError:
        sys.exit("当前目录无法写入，请将整个文件夹移到有写入权限的位置。")
