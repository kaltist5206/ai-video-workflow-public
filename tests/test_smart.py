"""Synthetic examples only. No external services or credentials are required."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import app
from mcp_server import configure_media
from workflow.engine import workflow_config, visuals
from workflow.frames import font_path
from workflow.mcp_tools import CourseTools, Shot, project
from workflow.motion import IllustratedShot, visible_fields
from workflow.planning import plan
from workflow.timeline import resolve


SETTINGS = dict(
    MCP_AUTO_MEDIA="1",
    ARK_API_KEY="test-secret",
    SEEDREAM_API_KEY="",
    SEEDANCE_API_KEY="",
    SEEDREAM_API_URL="https://example.invalid/images",
    SEEDANCE_API_URL="https://example.invalid/tasks",
    SEEDREAM_MODEL="image-test",
    SEEDANCE_MODEL="video-test",
)
LINES = [
    "如何把一棵幼苗移入新盆，才不会碰伤根系？",
    "准备干净的花盆和松软的基质，先将桌面的工具摆放整齐，留出可以操作的空间。",
    "第一步，观察根系。",
    "第二步，托稳根部。",
    "翻开养护记录，找出上次换盆的日期，检查有没有没记下来的问题。",
    "把新花盆放到窗边的托盘，观察叶片有没有卷起来，用纸笔记下植物的情况。",
    "一周以后把观察笔记拿出来，和同事一起看看有没有新叶展开，再记录下一次观察的时间。",
    "考考你，遇到不确定的情况，应该怎么办？",
    "A、直接拔出。",
    "B、先托住泥团。",
    "C、只拉叶尖。",
    "选哪个？",
    "答案是B，因为这样不会直接拉扯茎叶。",
    "把你观察到的情况写进当天的工作记录，再和同事一起复核。",
]
BASE = dict(
    title="换盆演示",
    video_type="知识讲解",
    duration="1-2分钟",
    steps="\n".join(LINES),
    goal="保护根系",
)


class LocalMediaSetup(unittest.TestCase):
    def test_opt_in_preserves_local_settings_and_never_prints_the_key(self):
        from dotenv import dotenv_values

        with (
            tempfile.TemporaryDirectory() as temp,
            patch.dict(os.environ, {}, clear=True),
            patch("builtins.print") as output,
        ):
            root = Path(temp)
            env = root / ".env"
            env.write_text("CUSTOM=keep\nSEEDREAM_MODEL=custom-id\n", encoding="utf8")
            (root / ".env.example").write_text(
                "SEEDREAM_MODEL=normal\nSEEDREAM_API_URL=https://example.invalid/images\n", encoding="utf8"
            )
            with (
                patch("builtins.input", return_value="1"),
                patch("getpass.getpass", return_value="mock-test-key"),
            ):
                configure_media(root)
            fields = dotenv_values(env)
            self.assertEqual(fields["MCP_AUTO_MEDIA"], "1")
            self.assertEqual(fields["ARK_API_KEY"], "mock-test-key")
            self.assertEqual(fields["SEEDREAM_MODEL"], "custom-id")
            self.assertEqual(fields["CUSTOM"], "keep")
            self.assertIn("SEEDREAM_API_URL", fields)
            with patch("builtins.input", return_value="0"):
                configure_media(root)
            self.assertEqual(dotenv_values(env)["MCP_AUTO_MEDIA"], "0")
            self.assertNotIn("mock-test-key", str(output.call_args_list))


class SmartPlans(unittest.TestCase):
    def setUp(self):
        cfg = patch.dict(os.environ, SETTINGS)
        cfg.start()
        self.addCleanup(cfg.stop)
        self.cfg = workflow_config()

    def estimate(self, **kw):
        data = {**BASE, "media_mode": "smart", **kw}
        return plan(data, [], self.cfg)["media_estimate"]

    def test_novel_topic_without_visual_input_and_web_parity(self):
        estimate = self.estimate()
        self.assertEqual((estimate["images"], estimate["videos"]), (4, 1))
        (clip,) = [s for s in estimate["scenes"] if s["kind"] == "image_video"]
        self.assertIn("换盆", clip["seed_prompt"])
        self.assertEqual(clip["reference"], clip["scene"])
        self.assertIn("动作", clip["prompt"])
        with TestClient(app) as client:
            response = client.post(
                "/estimate",
                json={
                    **BASE,
                    "media_mode": "smart",
                    "problem": "如何换盆？",
                    "audience": "员工",
                },
            )
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["media_estimate"]["scenes"], estimate["scenes"])

    def test_opt_in_cost_and_exclusions(self):
        for opts in (
            {"steps": "拿起花盆。"},
            {"video_type": "操作演示"},
            {"media_mode": "existing"},
        ):
            info = self.estimate(**opts)
            self.assertEqual(info["images"] + info["videos"], 0)
        data = {
            **BASE,
            "media_mode": "smart",
            "steps": "\n".join(["第一位同事的电话为 15512345678。", "请点击“已确认”按钮。", *LINES]),
        }
        draft = plan(data, [("demo.png", b"demo")], self.cfg)
        for s in draft["scenes"]:
            if s["assets"] or s["fields"] or s["role"] in ("作答", "揭晓"):
                self.assertNotIn("prompt", s["media_plan"])
        self.assertNotIn("15512345678", json.dumps(draft["media_estimate"]))
        with patch.dict(os.environ, SEEDANCE_API_URL=""):
            self.assertEqual(self.estimate()["videos"], 0)
            self.assertEqual(self.estimate()["images"], 4)
        with patch.dict(os.environ, SEEDREAM_API_URL=""):
            info = self.estimate()
            self.assertEqual(info["images"], 0)
            self.assertIn("text_video", [s["kind"] for s in info["scenes"]])
        with patch.dict(os.environ, ARK_API_KEY=""):
            info = self.estimate()
            self.assertEqual((info["images"], info["videos"]), (0, 0))
            self.assertIn("未填密钥", str(info["notes"]))

    def test_quiz_across_lines_pause_and_reveal(self):
        scenes = plan(BASE, [], self.cfg)["scenes"]
        q, a = scenes[-3:-1]
        self.assertEqual(q["hold_seconds"], 2)
        self.assertEqual(a["answer_choices"], ["直接拔出", "先托住泥团", "只拉叶尖"])
        self.assertEqual(a["answer_option"], "B")
        self.assertNotIn("答案", q["voice"])
        self.assertEqual(q["pronunciations"]["B："], "第二项，")
        q.update(
            frames=125,
            pause_start=3,
            cues=[dict(start=i, end=i + 0.9, text=p) for i, p in enumerate(q["voice"].split("。")[:3])],
        )
        events = resolve(q)
        self.assertEqual(events[-1]["frames"], 50)
        self.assertEqual([len(visible_fields(q, e)) for e in events], [1, 2, 3, 3])
        a.update(frames=90, cues=[dict(start=0, end=3, text=a["voice"])])
        self.assertEqual(a["direction"]["layout"], "solution")
        self.assertEqual(
            IllustratedShot(a, "复核", font_path()).render(10, resolve(a)[0]).size,
            (1280, 720),
        )
        step = next(s for s in scenes if s["direction"]["layout"] == "sequence")
        step.update(frames=60, cues=[dict(start=0, end=2, text=step["voice"])])
        shot = IllustratedShot(step, "复核", font_path())
        self.assertNotEqual(
            shot.render(0, resolve(step)[0]).tobytes(),
            shot.render(20, resolve(step)[0]).tobytes(),
        )

    def test_inline_quiz_and_private_text_guard(self):
        text = "自测，A、等一等，B、去确认，C、先离开，选哪个，答案是B，因为能得到准确信息。"
        scenes = plan({**BASE, "steps": text}, [], self.cfg)["scenes"]
        self.assertEqual([s["role"] for s in scenes], ["作答", "揭晓"])
        self.assertEqual(scenes[-1]["answer_option"], "B")
        info = self.estimate(title="联络 15512345678")
        self.assertEqual(info["images"], 0)
        self.assertNotIn("15512345678", str(info))

    def test_budget_is_bounded(self):
        self.cfg["generated_media"]["smart"] = {"max_images": 1, "max_videos": 0}
        self.assertEqual(self.estimate()["images"], 1)
        self.assertEqual(self.estimate()["videos"], 0)

    def test_fixture_download_is_restricted_to_the_local_service(self):
        from workflow.providers import download_url

        base = "http://127.0.0.1:18700"
        with patch.dict(os.environ, MEDIA_PROVIDER_MODE="fixture", SEEDREAM_API_URL=base + "/images"):
            self.assertEqual(download_url(base + "/original.png"), base + "/original.png")
            for url in (base + "/other", base + "/original.png?x=1", "http://127.0.0.1:18701/original.png"):
                with self.assertRaises(ValueError):
                    download_url(url)
        with patch.dict(os.environ, MEDIA_PROVIDER_MODE="live", SEEDREAM_API_URL=base + "/images"):
            with self.assertRaises(ValueError):
                download_url(base + "/original.png")


class SmartMCP(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, OUTPUT_DIR=tmp.name, **SETTINGS)
        env.start()
        self.addCleanup(env.stop)
        self.tools = CourseTools()
        self.addAsyncCleanup(self.tools.queue.stop)

    async def test_no_key_leak_no_charge_in_draft_and_local_override(self):
        with patch("workflow.providers.image_generate") as endpoint:
            result = await self.tools.create_course(**BASE, narrator="silent", render=False)
            endpoint.assert_not_called()
        self.assertEqual(result["estimated_external_requests"], 5)
        self.assertIn("未获授权请停在草稿", str(result["guidance"]["checks"]))
        self.assertEqual(result["media_mode"], "smart")
        self.assertNotIn("test-secret", json.dumps([result, self.tools.check_services()]))
        offline = await self.tools.create_course(
            **BASE, narrator="silent", media_mode="existing", render=False
        )
        self.assertEqual(offline["estimated_external_requests"], 0)
        with patch.dict(os.environ, MCP_AUTO_MEDIA="0"):
            self.assertEqual(self.tools.check_services()["default_media_mode"], "existing")
            with self.assertRaises(ValueError):
                await self.tools.render_course(result["course_id"])
            with self.assertRaises(ValueError):
                await self.tools.create_course(**BASE, media_mode="smart", render=False)

    async def test_public_brief_takes_precedence_and_edit(self):
        rows = [Shot() for _ in LINES]
        rows[1] = Shot(visual="蓝色花盆和米色围裙", motion="拿起花铲再放平")
        result = await self.tools.create_course(**BASE, narrator="silent", shot_details=rows, render=False)
        clip = result["scenes"][1]["media_plan"]
        self.assertEqual(clip["kind"], "image_video")
        self.assertIn("米色围裙", clip["seed_prompt"])
        self.assertNotIn("松软的基质", str(clip))
        self.assertNotIn(BASE["title"], str(clip))
        edited = await self.tools.revise_scene(
            result["course_id"], "S02", visual="一把木柄花铲", render=False
        )
        self.assertIn("木柄花铲", edited["scenes"][1]["media_plan"]["seed_prompt"])
        self.assertEqual(edited["scenes"][1]["voice"], result["scenes"][1]["voice"])
        self.assertNotEqual(edited["course_id"], result["course_id"])

    async def test_first_frame_failure_skips_video(self):
        result = await self.tools.create_course(**BASE, narrator="silent", render=False)
        root = project(result["course_id"])
        draft = json.loads((root / "course.json").read_text())
        scene = next(s for s in draft["scenes"] if s["media_plan"]["kind"] == "image_video")
        ctx = dict(
            parent=None,
            root=root,
            scenes=[scene],
            cache=root / "cache",
            overrides={},
            plan=draft,
            data=BASE,
            reuse={},
        )
        with (
            patch(
                "workflow.providers.image_generate",
                side_effect=ValueError("test-secret"),
            ),
            patch("workflow.generated.obtain_video") as video,
        ):
            await visuals(ctx)
            video.assert_not_called()
        self.assertEqual(scene["source"], "illustration")
        self.assertEqual(scene["first_frame_media"]["status"], "已降级")
        self.assertNotIn("test-secret", str(scene["first_frame_media"]))
        self.assertEqual(scene["generated_media"]["reason"], "参考首帧未生成")
