"""MicroCourse Windows portable supervisor. The update API exists only in its child."""

import asyncio
import ctypes
import json
import os
import secrets
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

from filelock import FileLock, Timeout

from workflow import desktop_update as updates
from workflow.desktop_live import mcp_active, switch_lock

ROOT = Path(__file__).resolve().parent
HOST = "127.0.0.1"
RESTART, APPLY, RESTORE = 41, 42, 43
PORT_FILE = ROOT / ".launcher.port"
SESSION = ROOT / ".launcher.desktop"
READY = ROOT / ".launcher.ready"


def notify(message):
    if os.name == "nt" and os.environ.get("MICROCOURSE_NO_BROWSER") != "1":
        ctypes.windll.user32.MessageBoxW(None, message, "微课制作台", 0x10)
    else:
        print(message, file=sys.stderr)


def open_window(port, secret):
    if os.environ.get("MICROCOURSE_NO_BROWSER") == "1":
        return
    url = f"http://{HOST}:{port}/_desktop#{secret}"
    if os.name == "nt":
        for rel in (
            "Microsoft/Edge/Application/msedge.exe",
            "Google/Chrome/Application/chrome.exe",
        ):
            for key in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
                base = os.environ.get(key)
                if base and (Path(base) / rel).is_file():
                    try:
                        subprocess.Popen(
                            [str(Path(base) / rel), "--app=" + url, "--no-first-run"]
                        )
                        return
                    except OSError:
                        pass
    webbrowser.open(url)


async def probe():
    # No queue recovery, generation, provider calls or access to the host's active chat.
    from mcp_server import make_server, CourseTools

    service = make_server(CourseTools())
    tools = await service.list_tools()
    results = await service.call_tool("check_services", {})
    config = results[1] if isinstance(results, tuple) else json.loads(results[0].text)
    return {
        "version": config["version"],
        "ready": config["ready"],
        "voice": config["local_voice"],
        "ffmpeg": (config.get("ffmpeg") or {}).get("version", ""),
        "tools": len(tools),
    }


class Control:
    def __init__(self, root, port, secret, version, notice):
        self.root = root
        self.host = f"{HOST}:{port}"
        self.secret = secret
        self.version = version
        self.notice = notice
        self.instance = secrets.token_hex(12)
        self.last = time.monotonic()
        self.pending = None
        self.action = None
        self.in_flight = 0
        self.operation = asyncio.Lock()
        self.server = None

    def busy(self, app):
        return bool(self.in_flight or app.state.queue.tasks)

    def state(self, app):
        return dict(
            version=self.version,
            instance=self.instance,
            ready=not bool(app.state.setup_error),
            busy=self.busy(app),
            mcp=mcp_active(self.root),
            previous=updates.previous(self.root),
            notice=self.notice,
            closing=self.action is not None,
        )

    async def command(self, app, op, raw):
        if op == "status":
            return self.state(app)
        if op == "test":
            return await probe()
        if op in ("check", "import"):
            self.pending = None
            if op == "check":
                release, raw = await asyncio.to_thread(updates.online, self.version)
                if not raw:
                    return {"latest": release}
            else:
                release, _ = await asyncio.to_thread(
                    updates.read_package, raw, self.version
                )
            digest = updates.sha(raw)
            self.pending = (release, digest, raw)
            return dict(latest=release, digest=digest, size=len(raw))
        if op not in ("restart", "apply", "quit", "restore"):
            raise updates.UpdateError("未知操作。")
        if self.busy(app):
            raise updates.UpdateError("有制作或提交任务，请等任务完成再试。")
        if op in ("apply", "restore"):
            if mcp_active(self.root):
                raise updates.UpdateError(
                    "AiWork 正在使用此目录。请断开微课 MCP 后重试，更新后再连接。"
                )
            if op == "restore":
                if not updates.previous(self.root):
                    raise updates.UpdateError("此目录没有可恢复的上一版。")
            else:
                if not self.pending or raw != self.pending[1].encode():
                    raise updates.UpdateError("请重新检查更新并核对版本。")
                updates.atomic(
                    updates.directory(self.root) / "next.zip", self.pending[2]
                )
        self.action = dict(apply=APPLY, restart=RESTART, restore=RESTORE, quit=0)[op]
        asyncio.get_running_loop().call_later(0.4, self.stop)
        return {"accepted": True}

    def stop(self):
        self.server.should_exit = True

    async def watchdog(self, app):
        while True:
            await asyncio.sleep(15)
            if self.busy(app) or self.operation.locked():
                self.last = time.monotonic()
            # Closing the window must never interrupt a render.
            if time.monotonic() - self.last > 180 and self.action is None:
                self.action = 0
                self.stop()
                return

    def mount(self, app):
        from fastapi import Request
        from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse

        @app.middleware("http")
        async def gate(request: Request, call_next):
            if request.headers.get("host") != self.host:
                return PlainTextResponse("Forbidden", 403)
            mutation = request.method not in (
                "GET",
                "HEAD",
            ) and not request.url.path.startswith("/_desktop/")
            if (
                mutation
                and request.headers.get("origin", "http://" + self.host)
                != "http://" + self.host
            ):
                return PlainTextResponse("Forbidden", 403)
            if mutation and self.action is not None:
                return PlainTextResponse("制作台正在重启。", 503)
            if mutation:
                self.in_flight += 1
            try:
                return await call_next(request)
            finally:
                if mutation:
                    self.in_flight -= 1

        @app.get("/_desktop", include_in_schema=False)
        async def home():
            return HTMLResponse(
                (self.root / "web/desktop.html").read_text(encoding="utf8"),
                headers={
                    "Cache-Control": "no-store",
                    "X-Frame-Options": "DENY",
                    "Referrer-Policy": "no-referrer",
                    "Content-Security-Policy": "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
                },
            )

        @app.post("/_desktop/{op}", include_in_schema=False)
        async def handle(request: Request, op: str):
            if request.headers.get(
                "origin"
            ) != "http://" + self.host or not secrets.compare_digest(
                request.headers.get("x-desktop", "").encode(), self.secret.encode()
            ):
                return PlainTextResponse("Forbidden", 403)
            self.last = time.monotonic()
            if op == "status":
                return self.state(app)
            if self.action is not None or self.operation.locked():
                return JSONResponse({"error": "已有操作正在进行，请稍后再试。"}, 409)
            async with self.operation:
                try:
                    data = bytearray()
                    async for chunk in request.stream():
                        data.extend(chunk)
                        if len(data) > (updates.MAX_BYTES if op == "import" else 1024):
                            raise updates.UpdateError("请选择小于 40 MB 的增量升级包。")
                    return await self.command(app, op, bytes(data))
                except updates.UpdateError as error:
                    return JSONResponse({"error": str(error)}, 400)
                except Exception:
                    return JSONResponse(
                        {"error": "操作未完成，请检查文件、网络和目录写入权限。"}, 400
                    )


def worker():
    from launch import prepare

    prepare(ROOT)
    import uvicorn
    from app import app
    from workflow.engine import APP_VERSION

    settings = json.loads(sys.stdin.readline())
    if settings["expected"] and settings["expected"] != APP_VERSION:
        return 2
    with socket.socket() as sock:
        if os.name != "nt":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((HOST, settings["port"]))
        port = sock.getsockname()[1]
        ctl = Control(ROOT, port, settings["secret"], APP_VERSION, settings["notice"])
        ctl.mount(app)

        class Server(uvicorn.Server):
            async def startup(self, sockets=None):
                await super().startup(sockets=sockets)
                if not self.started:
                    return
                if settings["expected"] and app.state.setup_error:
                    self.should_exit = True
                    return
                self.watch = asyncio.create_task(ctl.watchdog(app))
                updates.atomic(
                    READY,
                    json.dumps(
                        dict(port=port, version=APP_VERSION, nonce=settings["nonce"])
                    ).encode(),
                )

        ctl.server = Server(
            uvicorn.Config(app, host=HOST, port=port, access_log=False, ws="none")
        )
        ctl.server.run(sockets=[sock])
        return ctl.action if ctl.action is not None else 2


def start(port, secret, expected, notice):
    nonce = secrets.token_hex(16)
    READY.unlink(missing_ok=True)
    child = subprocess.Popen(
        [sys.executable, "-B", "-X", "utf8", str(ROOT / "desktop.py"), "--worker"],
        cwd=ROOT,
        stdin=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        child.stdin.write(
            json.dumps(
                dict(
                    port=port,
                    secret=secret,
                    nonce=nonce,
                    expected=expected,
                    notice=notice,
                )
            ).encode()
            + b"\n"
        )
        child.stdin.close()
        until = time.monotonic() + 150
        while time.monotonic() < until and child.poll() is None:
            if READY.exists():
                data = json.loads(READY.read_bytes())
                if data["nonce"] == nonce and (
                    not expected or expected == data["version"]
                ):
                    return child, data["port"], data["version"]
            time.sleep(0.1)
        raise RuntimeError("启动自检未通过")
    except Exception:
        if child.poll() is None:
            child.terminate()
        child.wait()
        raise


def run():
    secret = secrets.token_urlsafe(32)
    port, active, action = 0, "", None
    notice = ""
    while True:
        lock = switch_lock(ROOT)
        changing = action in (APPLY, RESTORE)
        expected = ""
        child = None
        try:
            lock.acquire(timeout=4)
            try:
                if updates.directory(ROOT).joinpath("pending.json").exists():
                    if mcp_active(ROOT):
                        raise RuntimeError("请先退出 AiWork，再恢复上次更新。")
                    updates.recover(ROOT)
                    notice = "检测到未完成的更新，已恢复旧版。"
                if changing:
                    if mcp_active(ROOT):
                        raise updates.UpdateError("检测到新连接的 MCP，更新已取消。")
                    if action == APPLY:
                        path = updates.directory(ROOT) / "next.zip"
                        expected, files = updates.read_package(
                            path.read_bytes(), active
                        )
                        path.unlink()
                    else:
                        expected, files = updates.load_backup(ROOT, "previous.json")
                    updates.begin(ROOT, active, files)
                    notice = (
                        "已更新至 " if action == APPLY else "已恢复至 "
                    ) + expected
                if action == RESTART:
                    notice = "制作台已重启。"
                child, port, active = start(port, secret, expected, notice)
                if changing:
                    updates.finish(ROOT)
            except Exception as exc:
                if not changing:
                    raise
                if child is not None and child.poll() is None:
                    child.terminate()
                    child.wait()
                updates.recover(ROOT)
                notice = (
                    str(exc)
                    if isinstance(exc, updates.UpdateError)
                    else "更新失败，已恢复原版本。请检查磁盘空间和文件占用。"
                )
                child, port, active = start(port, secret, active, notice)
        finally:
            lock.release()
        updates.atomic(PORT_FILE, str(port).encode())
        updates.atomic(SESSION, json.dumps([port, secret]).encode())
        if action is None:
            open_window(port, secret)
        action = child.wait()
        if action not in (RESTART, APPLY, RESTORE):
            if action:
                raise RuntimeError("制作服务意外停止。")
            return


def main():
    os.chdir(ROOT)
    lock = FileLock(ROOT / ".launcher.lock", timeout=0)
    try:
        lock.acquire()
    except (Timeout, OSError):
        for _ in range(50):
            if SESSION.exists():
                open_window(*json.loads(SESSION.read_bytes()))
                return
            time.sleep(0.1)
        notify("原制作台仍在运行，请关闭原命令窗口后再打开桌面版。")
        return
    try:
        for file in (PORT_FILE, SESSION, READY):
            file.unlink(missing_ok=True)
        run()
    finally:
        for file in (PORT_FILE, SESSION, READY):
            file.unlink(missing_ok=True)
        lock.release()


if __name__ == "__main__":
    if "--worker" in sys.argv:
        sys.exit(worker())
    try:
        main()
    except Exception:
        notify(
            "无法启动制作台，请确认完整解压到可写目录。若更新被中断，请退出 AiWork 后重新打开。"
        )
        sys.exit(1)
