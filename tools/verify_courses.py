"""Replay four synthetic MCP designs through a real local stdio server, without remote generation."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "tests" / "fixtures" / "pilot15"


async def run(names):
    params = StdioServerParameters(
        command=sys.executable, args=["-B", "-X", "utf8", str(ROOT / "mcp_server.py")],
        cwd=str(ROOT), env={**{k: os.environ[k] for k in ("PATH", "LOCAL_TTS_DIR", "OUTPUT_DIR")
                             if os.environ.get(k)}, "MCP_AUTO_MEDIA": "0"})
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()

        async def tool(name, **kwargs):
            result = await client.call_tool(name, kwargs)
            if result.isError:
                raise RuntimeError(result.content[0].text)
            return result.structuredContent

        h = await tool("check_services")
        if not h["ready"] or not h["local_voice"]:
            raise RuntimeError("需要 FFmpeg、FFprobe 与离线普通话配音环境")
        for name in names:
            data = json.loads((CASES / (name + ".json")).read_text(encoding="utf8"))
            source = await tool("inspect_material", material_text=data["material_text"])
            offset = source["next_offset"]
            while offset is not None:
                page = await tool("inspect_material", material_text=data["material_text"], offset=offset)
                assert source["source_hash"] == page["source_hash"]
                offset = page["next_offset"]
            data.update(source_hash=source["source_hash"], render=False, narrator="local", media_mode="existing")
            draft = await tool("create_course", **data)
            key = draft["course_id"]
            print(name, key, draft.get("corrections"), flush=True)
            if (draft["status"] != "draft" or draft["estimated_external_requests"] or
                    draft["media_mode"] != "existing" or draft["narrator"] != "local"):
                raise RuntimeError("本地预检未通过")
            await tool("render_course", course_id=key)
            while True:
                state = await tool("get_task_status", course_id=key, wait_seconds=15)
                if state["status"] not in ("queued", "running"):
                    break
            if state["status"] != "done":
                raise RuntimeError(state)
            result = await tool("review_video", course_id=key)
            export = await tool("export_course", course_id=key)
            print(name, result["seconds"], result["teaching_issues"],
                  export["files"]["screening.mp4"]["path"], flush=True)
            if (result["provider_requests"] or result["voice_provider"] != "local"
                    or not result["mastering"]["passes"] or not result["playable"]
                    or not result["final_audit"]["checks_clear"]):
                raise RuntimeError(result["final_audit"]["issues"])
            if data["course_mode"] == "advanced":
                assert result["director_plan"]["recomposed"] and not result["auto_review"]["text_runs"]
                assert 60 <= result["seconds"] <= 120
                pause = result["exercise_timeline"][0]
                assert pause["subtitles_clear"] and pause["pause_seconds"] == 2
                assert pause["reveal_subtitle_start"] >= pause["pause_end"]
            else:
                assert all(s["strokes"] for s in result["final_audit"]["scenes"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", nargs="*", help="print, equipment, circuit, pinhole")
    args = parser.parse_args()
    available = ["equipment", "print", "pinhole", "circuit"]
    if any(k not in available for k in args.cases):
        parser.error("Unsupported case")
    asyncio.run(run(args.cases or available))
