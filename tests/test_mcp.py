"""Exercise the actual SDK transport as well as local project and file boundaries."""

import asyncio
import base64
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from PIL import Image

from app import app
from mcp_server import READ, WRITE, LocalAuth, client_config, make_server
from workflow import engine
from workflow.generated import read_json, write_json
from workflow.mcp_tools import CourseTools, Shot, export_file, inbox_image, project


class Projects(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(
            patch.dict(
                os.environ,
                OUTPUT_DIR=tmp.name,
                TTS_API_KEY="local-secret",
                DEEPSEEK_API_KEY="local-secret",
                ARK_API_KEY="local-secret",
            )
        )
        self.tools = CourseTools()
        self.addAsyncCleanup(self.tools.queue.stop)

    async def create(self, **kwargs):
        result = await self.tools.create_course(narrator="silent", render=False, **kwargs)
        return result["course_id"]

    async def test_unsubmitted_draft_stays_off_web_and_out_of_workers(self):
        with patch("workflow.mcp_tools.local_ready", return_value=False):
            result = await self.tools.create_course(example="evidence", render=False)
        course = result["course_id"]
        self.assertEqual(result["status"], "draft")
        self.assertEqual(result["narrator"], "silent")
        self.assertEqual(result["estimated_external_requests"], 0)
        self.assertNotIn("local-secret", json.dumps(result))
        req = read_json(project(course) / "request.json")["data"]
        self.assertFalse(req["rewrite"])
        self.assertEqual(req["media_mode"], "existing")
        self.assertTrue(any(s["hold_seconds"] > 0 for s in result["scenes"]))
        with TestClient(app) as client:
            self.assertNotIn(course, client.get("/library").text)
            self.assertEqual(client.get(f"/jobs/{course}").status_code, 404)
            self.assertFalse(app.state.queue.tasks)
        self.assertEqual(self.tools.get_storyboard(course, 0, 1)["next_offset"], 1)
        with self.assertRaises(ValueError):
            self.tools.export_course(course)

    async def test_recovery_and_repeated_submit_do_not_run_web_jobs(self):
        course = await self.create(example="stockroom")
        self.assertEqual(self.tools.list_projects()["projects"][0]["course_id"], course)
        root = project(course)
        other = self.root / ("b" * 32)
        other.mkdir()
        write_json(other / "request.json", {})
        write_json(other / "job-state.json", {"status": "queued"})
        with self.assertRaises(ValueError):
            self.tools.get_storyboard(other.name)
        with patch.object(self.tools.queue, "start") as start:
            self.tools.recover()
            start.assert_not_called()
            await self.tools.render_course(course)
            self.tools.recover()
            self.assertEqual([call.args[0] for call in start.call_args_list], [root, root])
            write_json(root / "job-state.json", {"status": "running", "current": 5})
            state = await self.tools.render_course(course)
            self.assertEqual(state["current"], 5)
            write_json(root / "job-state.json", {"status": "failed"})
            self.assertEqual((await self.tools.render_course(course))["status"], "failed")
            self.assertEqual(
                (await self.tools.render_course(course, retry_failed=True))["status"], "queued"
            )
            req = read_json(root / "request.json")
            req["data"]["media_mode"] = "auto"
            write_json(root / "request.json", req)
            start.reset_mock()
            self.tools.recover()
            start.assert_not_called()
            with self.assertRaises(ValueError):
                await self.tools.render_course(course)

    async def test_scene_revision_is_independent(self):
        original = await self.create(example="handoff")
        child = await self.tools.revise_scene(
            original, "S01", voice="请问，这份交接单里还缺什么？", art="service:3", render=False
        )
        self.assertNotEqual(original, child["course_id"])
        self.assertEqual(child["scenes"][0]["art"], ["service:3"])
        self.assertEqual(child["scenes"][0]["voice"], "请问，这份交接单里还缺什么？")
        prev = self.tools.get_storyboard(original)
        self.assertNotEqual(prev["scenes"][0]["voice"], child["scenes"][0]["voice"])
        self.assertEqual(prev["scenes"][1]["voice"], child["scenes"][1]["voice"])
        self.assertEqual(read_json(project(child["course_id"]) / "request.json")["parent"], original)
        with self.assertRaises(ValueError):
            await self.tools.revise_scene(original, "S99", voice="缺失")
        with self.assertRaises(ValueError):
            await self.tools.revise_scene(original, "S01", focus=[2, 3, 8, 10])

    async def test_screenshot_binding_is_scoped_and_snapshotted(self):
        inbox = self.root / "mcp-inbox"
        inbox.mkdir()
        Image.new("RGB", (120, 64), "white").save(inbox / "定位 图.png")
        cfg = engine.workflow_config()
        with (
            patch.object(engine, "BASE", self.root),
            patch.object(engine, "workflow_config", return_value=cfg),
        ):
            for name in (
                "../out.png",
                "C:\\a.png",
                "test.jpg:stream",
                ".env",
                "https://localhost/img.png",
            ):
                with self.assertRaises(ValueError):
                    inbox_image(name)
            if os.name != "nt":
                (inbox / "link.png").symlink_to(inbox / "定位 图.png")
                with self.assertRaises(ValueError):
                    inbox_image("link.png")
            result = await self.tools.create_course(
                title="核对结果",
                steps="找到记录。\n读出状态。",
                shot_details=[
                    Shot(asset="定位 图.png", focus=[0, 0, 50, 50]),
                    Shot(asset="定位 图.png", result="已确认。"),
                ],
                video_type="操作演示",
                narrator="silent",
                render=False,
            )
            (inbox / "定位 图.png").unlink()
            req = read_json(project(result["course_id"]) / "request.json")
            self.assertEqual(len(req["assets"]), 1)
            child = await self.tools.revise_scene(
                result["course_id"], "S01", focus=[20, 20, 60, 60], render=False
            )
            self.assertEqual(child["scenes"][0]["focus"], [20, 20, 60, 60])

    async def test_download_auth_and_scope(self):
        course = await self.create(example="stockroom")
        root = project(course)
        write_json(root / "job-state.json", {"status": "done"})
        (root / "subtitles.srt").write_text("测试", encoding="utf8")
        for bad in ("request.json", "../.env", "assets", ".env"):
            with self.assertRaises(ValueError):
                export_file(root, bad)
        if os.name != "nt":
            (root / "review.csv").symlink_to(root / "request.json")
            with self.assertRaises(ValueError):
                export_file(root, "review.csv")
        with self.assertRaises(ValueError):
            LocalAuth(None, 8765, "short")
        server = make_server(self.tools)
        auth = LocalAuth(server.streamable_http_app(), 8765, "t" * 40)
        with TestClient(auth, base_url="http://127.0.0.1:8765") as client:
            path = f"/files/{course}/subtitles.srt"
            self.assertEqual(client.get(path).status_code, 401)
            self.assertEqual(client.post("/mcp").status_code, 401)
            client.headers["Authorization"] = "Bearer " + "t" * 40
            self.assertEqual(client.get(path, headers={"Origin": "https://example.org"}).status_code, 403)
            self.assertEqual(client.get(path, headers={"Host": "external.example"}).status_code, 403)
            self.assertEqual(client.get(path).text, "测试")
            self.assertEqual(client.get(f"/files/{course}/request.json").status_code, 404)


class Transport(unittest.IsolatedAsyncioTestCase):
    async def test_stdio_from_another_directory_render_and_reconnect(self):
        cfg = client_config()["mcpServers"]["ai-video-workflow"]
        self.assertTrue(Path(cfg["command"]).is_absolute())
        self.assertTrue(Path(cfg["args"][-1]).is_absolute())
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, OUTPUT_DIR=tmp):
            params = StdioServerParameters(
                **cfg, cwd=tmp, env={"OUTPUT_DIR": tmp, "TTS_API_KEY": "not-for-model"}
            )
            async with (
                asyncio.timeout(90),
                stdio_client(params) as streams,
                ClientSession(*streams) as session,
            ):
                await session.initialize()
                advertised = await session.list_tools()
                self.assertEqual({t.name for t in advertised.tools}, set(READ + WRITE))
                prompt = await session.get_prompt("direct_course", arguments={"brief": "核对交接人"})
                self.assertIn("核对交接人", prompt.messages[0].content.text)
                bad = await session.call_tool("export_course", {"course_id": "../web"})
                self.assertTrue(bad.isError)
                result = await session.call_tool(
                    "create_course",
                    {
                        "problem": "谁接手？",
                        "steps": "请核对负责人。",
                        "goal": "核对交接人。",
                        "narrator": "silent",
                    },
                )
                self.assertFalse(result.isError, result.content)
                course = result.structuredContent["course_id"]
                args = {"course_id": course}
                for _ in range(4):
                    result = await session.call_tool("get_task_status", {**args, "wait_seconds": 15})
                    if result.structuredContent["status"] == "done":
                        break
                self.assertEqual(result.structuredContent["status"], "done", result)
                self.assertIn("review_video", result.structuredContent["guidance"])
                board = await session.call_tool("get_storyboard", {**args, "include_cues": True})
                cue = board.structuredContent["scenes"][0]["subtitles"][0]
                self.assertGreater(cue["end"], cue["start"])
                self.assertIn("负责人", cue["text"])
                prompt = await session.get_prompt("review_course", arguments=args)
                self.assertIn(course, prompt.messages[0].content.text)
                frame = await session.call_tool("review_frame", {**args, "second": 0.4})
                self.assertFalse(frame.isError, frame.content)
                self.assertEqual(frame.content[0].mimeType, "image/jpeg")
                self.assertEqual(base64.b64decode(frame.content[0].data)[:2], b"\xff\xd8")
                bad = await session.call_tool("review_frame", {**args, "second": 500})
                self.assertTrue(bad.isError)
            async with stdio_client(params) as streams, ClientSession(*streams) as session:
                await session.initialize()
                qa = (await session.call_tool("review_video", args)).structuredContent
                self.assertTrue(qa["playable"])
                self.assertTrue(qa["review_points"])
                self.assertTrue(all(0 <= p["second"] < qa["seconds"] for p in qa["review_points"]))
                self.assertIn("review_frame", qa["guidance"])
                self.assertFalse(qa["human_approved"])
                self.assertFalse(qa["provider_requests"])
                files = (await session.call_tool("export_course", args)).structuredContent["files"]
                self.assertNotIn("not-for-model", str(files))
                self.assertNotIn("request.json", files)
                for name in ("screening.mp4", "subtitles.srt", "qa_report.json", "delivery.zip"):
                    self.assertTrue(Path(files[name]["path"]).is_file())
            with TestClient(app) as client:
                self.assertIn(course, client.get("/library").text)
                self.assertEqual(client.get(f"/jobs/{course}").status_code, 200)
