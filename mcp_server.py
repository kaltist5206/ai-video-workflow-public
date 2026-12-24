"""Local microcourse MCP server. stdout is reserved for the MCP protocol."""

import argparse
import asyncio
import json
import os
import secrets
import site
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if sys.platform == "win32" and Path(sys.executable).parent == ROOT / "runtime":
    # Embedded Python loads packages via _pth, skipping the pywin32 .pth bootstrap.
    site.addsitedir(str(ROOT / "runtime" / "packages"))

if __name__ == "__main__":
    import atexit
    from workflow.desktop_live import mcp_session
    _lease = mcp_session(ROOT)
    _lease.__enter__()
    atexit.register(_lease.__exit__, None, None, None)

import uvicorn
from dotenv import dotenv_values, load_dotenv, set_key
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from starlette.responses import FileResponse, PlainTextResponse

from launch import HOST, prepare
from workflow.mcp_roles import INSTRUCTIONS, ROLES, SCOPE
from workflow.mcp_tools import CourseTools, export_file, project

READ = (
    "inspect_material",
    "inspect_page",
    "check_services",
    "list_projects",
    "get_storyboard",
    "preview_storyboard",
    "get_task_status",
    "review_video",
    "review_frame",
    "export_course",
)
WRITE = ("create_course", "render_course", "revise_scene")


def client_config():
    return {
        "mcpServers": {
            "ai-video-workflow": {
                "command": sys.executable,
                "args": ["-X", "utf8", "-B", str(ROOT / "mcp_server.py")],
            }
        }
    }


def make_server(tools, port=8765):
    server = FastMCP(
        "ai-video-workflow",
        instructions=INSTRUCTIONS,
        host=HOST,
        port=port,
        stateless_http=True,
        log_level="WARNING",
        max_request_body_size=512 * 1024,
    )
    for name in READ + WRITE:
        server.add_tool(
            getattr(tools, name),
            annotations=ToolAnnotations(
                readOnlyHint=name in READ,
                destructiveHint=False,
                openWorldHint=name in WRITE,
                idempotentHint=name in READ,
            ),
        )

    # Optional shortcuts. The automatic path works even when the client never lists prompts.
    @server.prompt()
    def direct_course(brief: str) -> str:
        """按编剧、导演、视觉设计和审片要求制作微课。只需提供需求。"""
        return INSTRUCTIONS + "\n用户需求\n" + brief

    @server.prompt()
    def review_course(course_id: str) -> str:
        """按成片实测时码检查字幕和画面，给出可定位的修订建议。"""
        return SCOPE + "\n" + ROLES["审片"] + "\n未经用户授权不修改或重新制作。课程编号 " + course_id

    @server.custom_route("/files/{course_id}/{name}", methods=["GET"])
    async def download(request):
        try:
            root = project(request.path_params["course_id"], done=True)
            path = export_file(root, request.path_params["name"])
        except (ValueError, OSError, KeyError):
            return PlainTextResponse("Not found", status_code=404)
        return FileResponse(path, filename=path.name, headers={"Cache-Control": "no-store"})

    return server


class LocalAuth:
    """Protect both the protocol and the file routes, including for browser requests."""

    def __init__(self, app, port, token):
        if not token.isascii() or len(token) < 32 or not token.isprintable() or " " in token:
            raise ValueError("请使用至少 32 位、无空格的随机 ASCII 令牌。")
        self.app = app
        self.hosts = {f"{host}:{port}".encode() for host in (HOST, "localhost")}
        self.header = b"Bearer " + token.encode("ascii")

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope["headers"])
            if headers.get(b"host") not in self.hosts or (
                b"origin" in headers and headers[b"origin"] not in {b"http://" + h for h in self.hosts}
            ):
                return await PlainTextResponse("Forbidden", 403)(scope, receive, send)
            if not secrets.compare_digest(headers.get(b"authorization", b""), self.header):
                return await PlainTextResponse("Unauthorized", 401, headers={"WWW-Authenticate": "Bearer"})(
                    scope, receive, send
                )
        await self.app(scope, receive, send)


async def serve(transport, port):
    http = transport == "streamable-http"
    base = f"http://{HOST}:{port}"
    tools = CourseTools(base if http else None)
    server = make_server(tools, port)
    try:
        if http:
            token = os.getenv("MICROCOURSE_MCP_TOKEN")
            key = token or secrets.token_urlsafe(32)
            app = LocalAuth(server.streamable_http_app(), port, key)
            print(f"MCP 地址 {base}/mcp", file=sys.stderr, flush=True)
            if not token:
                print(f"本次连接专用，请勿分享\nAuthorization: Bearer {key}", file=sys.stderr, flush=True)
            config = uvicorn.Config(
                app, host=HOST, port=port, access_log=False, log_level="warning", ws="none"
            )
            tools.recover()
            await uvicorn.Server(config).serve()
        else:
            tools.recover()
            await server.run_stdio_async()
    finally:
        await tools.queue.stop()


def configure_media(root):
    """Local interactive setup only. Never exposed as an MCP tool or JSON field."""
    from getpass import getpass
    from workflow.scene_briefs import available_services

    env = root / ".env"
    template = root / ".env.example"
    if not env.exists():
        with env.open("xb") as out:
            out.write(template.read_bytes())
    print("智能配图会把可外发的画面描述、动作和生成首帧发给方舟。")
    print("未提供画面描述时使用标题和本镜旁白节选。生成可能计费，网页也会读取同一组密钥。")
    print("仅限已获准外发的脱敏课程。密钥仅保存在本机 .env，勿发到聊天中。")
    choice = input("输入 1 开启 MCP 自动生成，0 关闭，回车取消 > ").strip()
    if choice not in {"1", "0"}:
        print("已取消。")
        return
    if choice == "1":
        settings = dotenv_values(env, encoding="utf-8-sig")
        if not any(
            settings.get(k) or os.getenv(k) for k in ("ARK_API_KEY", "SEEDREAM_API_KEY", "SEEDANCE_API_KEY")
        ):
            token = getpass("请输入方舟 API Key（输入不显示，回车取消）> ").strip()
            if not token or any(c.isspace() for c in token):
                print("未写入密钥，未开启。")
                return
            set_key(str(env), "ARK_API_KEY", token)
        # Only add missing model settings on older installations. Keep custom endpoints.
        for key, value in dotenv_values(template).items():
            if (
                key.startswith(("SEEDREAM_", "SEEDANCE_"))
                and not key.endswith("_KEY")
                and key not in settings
                and value
            ):
                set_key(str(env), key, value)
    set_key(str(env), "MCP_AUTO_MEDIA", choice, quote_mode="never")
    load_dotenv(env, encoding="utf-8-sig")
    if choice == "1":
        for name, status in available_services().items():
            print(name, status)
        print("仅检查本机配置，尚未联网核验模型权限或余额。")
    print("已保存。请在公司客户端断开并重新启动 MCP 服务，原 JSON 可继续使用。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--write-config", action="store_true")
    parser.add_argument("--print-config", action="store_true")
    parser.add_argument("--configure-media", action="store_true")
    args = parser.parse_args()
    if args.configure_media:
        configure_media(ROOT)
        return
    if args.write_config or args.print_config:
        text = json.dumps(client_config(), ensure_ascii=False, indent=2) + "\n"
        if args.write_config:
            if (ROOT / "runtime" / "python.exe").exists():
                prepare(ROOT)
            (ROOT / "MCP-config.json").write_text(text, encoding="utf-8")
            (ROOT / "mcp-inbox").mkdir(exist_ok=True)
        if args.print_config:
            print(text, end="")
        return
    if not 1 <= args.port <= 65535:
        parser.error("端口应在 1–65535 之间。")
    os.chdir(ROOT)
    if (ROOT / "runtime" / "python.exe").exists():
        prepare(ROOT)
    load_dotenv(ROOT / ".env", encoding="utf-8-sig")
    asyncio.run(serve(args.transport, args.port))


if __name__ == "__main__":
    main()
