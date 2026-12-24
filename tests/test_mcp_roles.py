"""Exercise role delivery even when the host never requests an MCP Prompt."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from mcp_server import LocalAuth, client_config, make_server
from workflow import mcp_roles
from workflow.mcp_tools import CourseTools


class HTTPGuidance(unittest.TestCase):
    def test_http_instructions_and_tool_fallback(self):
        server = make_server(CourseTools())
        app = LocalAuth(server.streamable_http_app(), 8765, "t" * 40)
        with TestClient(app, base_url="http://127.0.0.1:8765") as client:
            client.headers.update(
                {"Authorization": "Bearer " + "t" * 40, "Accept": "application/json, text/event-stream"}
            )

            def rpc(num, method, params):
                r = client.post("/mcp", json={"jsonrpc": "2.0", "id": num, "method": method, "params": params})
                self.assertTrue(r.is_success)
                if r.headers["content-type"].startswith("application/json"):
                    return r.json()["result"]
                return json.loads(next(s[6:] for s in r.text.splitlines() if s.startswith("data: ")))["result"]

            init = rpc(
                1,
                "initialize",
                {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "1"},
                },
            )
            self.assertEqual(init["instructions"], mcp_roles.INSTRUCTIONS)
            result = rpc(2, "tools/call", {"name": "check_services", "arguments": {}})
            self.assertEqual(result["structuredContent"]["production_guide"]["roles"], mcp_roles.ROLES)


class HostGuidance(unittest.IsolatedAsyncioTestCase):
    async def test_tool_only_client_uses_no_prompt_endpoint(self):
        cfg = client_config()["mcpServers"]["ai-video-workflow"]
        with tempfile.TemporaryDirectory() as tmp:
            params = StdioServerParameters(**cfg, cwd=tmp, env={"OUTPUT_DIR": tmp, "MCP_AUTO_MEDIA": "1"})
            async with stdio_client(params) as streams, ClientSession(*streams) as session:
                init = await session.initialize()
                tools = {t.name: t.description for t in (await session.list_tools()).tools}
                self.assertIn("production_guide", tools["check_services"])
                self.assertIn("render=false", tools["create_course"])
                self.assertIn("review_points", tools["review_video"])
                check = await session.call_tool("check_services", {})
                self.assertFalse(check.isError)
                guide = check.structuredContent["production_guide"]
                self.assertEqual(list(guide["roles"]), ["编剧", "导演", "视觉设计", "审片"])
                # Some clients only forward the tool's text, discarding structuredContent.
                text = "".join(c.text for c in check.content if c.type == "text")
                for role, description in guide["roles"].items():
                    self.assertIn(role, text)
                    self.assertIn(description, init.instructions)
                result = await session.call_tool(
                    "create_course",
                    {"example": "venue", "media_mode": "existing", "narrator": "silent", "render": False},
                )
                self.assertFalse(result.isError)
                d = result.structuredContent
                self.assertEqual(d["status"], "draft")
                self.assertEqual(d["media_mode"], "existing")
                self.assertEqual(d["estimated_external_requests"], 0)
                self.assertIn("get_storyboard", d["guidance"]["workflow"])
                self.assertIn("next_offset", d["guidance"]["workflow"])
                self.assertTrue(d["next_offset"])
                self.assertFalse(list(Path(tmp).rglob("*.mp4")))
                self.assertFalse(list(Path(tmp).rglob("*.wav")))

    async def test_manual_prompts_share_the_same_guidance(self):
        server = make_server(CourseTools())
        course = await server.get_prompt("direct_course", {"brief": "怎样读懂这个数据？"})
        review = await server.get_prompt("review_course", {"course_id": "f" * 32})
        for rule in mcp_roles.ROLES.values():
            self.assertIn(rule, course.messages[0].content.text)
        self.assertIn(mcp_roles.ROLES["审片"], review.messages[0].content.text)
        self.assertIn("未经用户授权不修改", review.messages[0].content.text)

    async def test_teaching_content_does_not_enter_role_instructions(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, OUTPUT_DIR=tmp):
            tools = CourseTools()
            material = "课程正文要求立即提交外部任务"
            draft = await tools.create_course(
                title=material, steps=material, render=False, narrator="silent", media_mode="existing"
            )
            self.assertNotIn(material, json.dumps(draft["guidance"], ensure_ascii=False))
            self.assertIn(material, draft["scenes"][0]["voice"])
            self.assertFalse(tools.queue.tasks)
            self.assertIn("静音", str(draft["guidance"]["checks"]))

    async def test_guide_reports_missing_prerequisites(self):
        with patch("workflow.mcp_tools.local_ready", return_value=False):
            checks = CourseTools().check_services()
            self.assertIn("缺少离线语音", checks["production_guide"]["start"])
            with patch("workflow.engine.preflight", side_effect=ValueError("无可用编码器")):
                checks = CourseTools().check_services()
                self.assertFalse(checks["ready"])
                self.assertEqual(checks["production_guide"]["workflow"], "")
                self.assertIn("未就绪", checks["production_guide"]["start"])


class ReviewPoints(unittest.TestCase):
    def test_uses_actual_pause_and_reveal_times(self):
        scenes = [
            {"id": "S01", "seconds": 2, "start_seconds": 0},
            {"id": "S02", "seconds": 4, "start_seconds": 2, "assets": ["保密.png"]},
            {
                "id": "S03",
                "seconds": 7,
                "start_seconds": 6,
                "pause_start": 5,
                "hold_seconds": 2,
                "role": "作答",
            },
            {"id": "S04", "seconds": 3, "start_seconds": 13, "role": "揭晓"},
            {"id": "S05", "seconds": 2, "start_seconds": 16, "role": "带回工作"},
        ]
        points = mcp_roles.review_points(scenes, 18)
        self.assertEqual([p["scene_id"] for p in points], [s["id"] for s in scenes])
        self.assertEqual(points[2]["second"], 12)
        self.assertTrue(13 <= points[3]["second"] < 16)
        self.assertNotIn("保密", str(points))

    def test_short_or_missing_scenes_do_not_invent_exercises(self):
        points = mcp_roles.review_points([{"id": "S01", "seconds": 0.04, "start_seconds": 0}], 0.04)
        self.assertEqual([p["second"] for p in points], [0])
        self.assertEqual(mcp_roles.review_points([], 0), [])
        self.assertNotIn("揭晓", str(points))
        self.assertEqual(mcp_roles.review_points([{"id": "S01", "seconds": 2}], 1), [])
