"""Exercise course planning, distinct pixels and bounded local repairs across topics."""

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import ImageFont

from app import app
from workflow import review
from workflow.art_direction import direct
from workflow.director import THEMES
from workflow.engine import BASE, workflow_config
from workflow.frames import font_path
from workflow.mcp_tools import CourseTools
from workflow.motion import IllustratedShot
from workflow.planning import plan
from workflow.preview import prepare
from workflow.relations import extended

UNSEEN = {
    "bars": "东岸八人，西岸十二人，北岸零人。",
    "route": "从食堂出发，经过花园，最后抵达图书馆。",
    "tree": "检查项目包括工具、安全帽和防护服。",
    "chain": "信号中断导致数据丢失，进而引发结算错误。",
    "dialogue": "顾客问：“有雨伞吗？”店员回答：“入口可以借伞。”",
    "timeline": "上午八点晨练，九点半上课，下午三点放学。",
    "loop": "先收集，再清理，最后归档，然后返回收集。",
}


def example(key="supply"):
    return json.loads((BASE / "examples" / (key + ".json")).read_text(encoding="utf8"))


def scene_with(text):
    return plan(dict(example(), steps=text), [], workflow_config())["scenes"][0]


def ready(scene):
    return prepare(scene, ImageFont.truetype(font_path(), 42))


class Director(unittest.TestCase):
    def test_seven_unrelated_subjects_animate_and_settle(self):
        for kind, text in UNSEEN.items():
            with self.subTest(kind=kind):
                scene = ready(scene_with(text))
                d = scene["direction"]["diagram"]
                self.assertEqual(kind, d["kind"])
                for part in d["parts"]:
                    self.assertIn(part["anchor"], text)
                starts = [e["frame"] for e in d["events"]]
                self.assertEqual(sorted(set(starts)), starts)
                self.assertGreaterEqual(scene["frames"] - starts[-1] - d["settle_frames"], 38)
                shot = IllustratedShot(scene, "陌生主题", font_path())
                frames = [
                    shot.render(n, None).resize((300, 168)).tobytes()
                    for n in (starts[-1] - 1, starts[-1] + 3, scene["frames"] - 1)
                ]
                self.assertEqual(len(set(frames)), 3)

    def test_ambiguous_relationships(self):
        for text in (
            "东岸八人，西岸十二元，北岸六人。",
            "东岸八人，东岸十二人，北岸六人。",
            "东岸约八人，西岸十二人，北岸六人。",
            "东岸负八人，西岸十二人，北岸六人。",
            "东岸零人，西岸零人，北岸零人。",
            "八点集合，七点散会。",
            "九点半开会，九点八十分结束。",
            "检查项目不包括工具、材料和设备。",
            "先收集，再清理，最后归档，然后返回办公室。",
            "信号中断可能导致数据丢失，进而导致结算错误。",
            "假如从食堂出发，经过花园，最后抵达图书馆。",
            "顾客问：“答案是什么”，店员回答：“选第三项”。",
        ):
            self.assertIsNone(extended(text), text)

    def test_six_themes_distinct_and_per_course(self):
        snapshots = set()
        for name in THEMES:
            q = plan(dict(example(), design_theme=name), [], workflow_config())
            self.assertEqual(q["director_plan"]["theme"], name)
            self.assertEqual(q["director_plan"]["exercises"], 1)
            self.assertEqual(q["director_plan"]["sequence"][0]["from"], "S01")
            s = ready(q["scenes"][0])
            snapshots.add(
                IllustratedShot(s, "同一个标题", font_path()).render(32, None).resize((128, 72)).tobytes()
            )
        self.assertEqual(len(snapshots), 6)
        with self.assertRaises(ValueError):
            plan(dict(example(), design_theme="nonsense"), [], workflow_config())

    def test_old_config_and_quoted_or_manual_material(self):
        data = dict(example(), steps=UNSEEN["bars"].replace("，", "；"))
        cfg = workflow_config()
        modern = plan(data, [], cfg)
        self.assertEqual(len(modern["scenes"]), 1)
        direct(modern, data, cfg, {"S01": {"art": "general:3"}})
        shot = modern["scenes"][0]
        self.assertTrue(shot["directing"]["locked"])
        self.assertIsNone(review.refine(shot))
        self.assertNotIn("theme", shot["direction"])
        cfg["presentation"].pop("director")
        older = plan(data, [], cfg)
        self.assertNotIn("director_plan", older)
        self.assertGreater(len(older["scenes"]), 1)
        self.assertNotIn("director_plan", plan(dict(data, visual_style="classic"), [], workflow_config()))

    def test_short_lead_in_tracks_next_clause(self):
        from workflow.motion import story_beats

        scene = dict(
            direction={"theme": "cinema"},
            cues=[
                dict(start=0.1, text="注意，"),
                dict(start=0.96, text="资料归档之前，"),
                dict(start=2.12, text="记下日期。"),
            ],
        )
        self.assertEqual(story_beats(scene)[1], (24, "资料归档之前"))

    def test_no_dialogue_answer_before_reply(self):
        s = ready(scene_with(UNSEEN["dialogue"]))
        a = IllustratedShot(s, "借伞", font_path())
        when = s["direction"]["diagram"]["events"][1]["frame"]
        s2 = ready(scene_with(UNSEEN["dialogue"].replace("入口可以借伞", "可以去问前台")))
        b = IllustratedShot(s2, "借伞", font_path())
        self.assertEqual(a.render(when - 1, None).tobytes(), b.render(when - 1, None).tobytes())
        self.assertNotEqual(a.render(when + 20, None).tobytes(), b.render(when + 20, None).tobytes())

    def test_repeat_preserves_speech_and_manual_images(self):
        raw = plan(example(), [], workflow_config())["scenes"][6]
        s = ready(raw)
        self.assertEqual(s["direction"]["framing"], "重点提取")
        self.assertTrue(raw["direction"]["art"])
        self.assertEqual(s["direction"]["art"], [])
        self.assertEqual(s["voice"], raw["voice"])
        self.assertIsNone(review.refine(dict(raw, generated_asset="original.png")))

    def test_web_previews_new_examples_without_jobs(self):
        with (
            tempfile.TemporaryDirectory() as root,
            patch.dict(os.environ, OUTPUT_DIR=root),
            TestClient(app) as client,
        ):
            for key, theme in [("supply", "business"), ("venue", "cinema")]:
                d = client.get("/example?topic=" + key).json()
                result = client.post("/preview", data=d).json()
                self.assertEqual(result["director_plan"]["theme"], theme)
                self.assertEqual(result["external_requests"], 0)
                self.assertEqual(len(result["scenes"][2]["frames"]), 3)
                self.assertTrue(result["scenes"][2]["directing"]["reason"])
            self.assertFalse(list(Path(root).glob("*/request.json")))

    def test_real_static_video_rejected_only_for_expected_changes(self):
        from workflow.media import command
        from PIL import Image

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            clip = root / "still.mp4"
            poster = root / "poster.jpg"
            Image.new("RGB", (64, 36), "blue").save(poster)
            command(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=blue:s=1280x720:r=25",
                    "-frames:v",
                    "30",
                    clip.name,
                ],
                root,
            )
            s = dict(
                frames=30,
                assets=[],
                direction=dict(diagram=dict(kind="route", events=[dict(frame=0), dict(frame=19)])),
            )
            self.assertIn("未检测到", review.inspect_segment(clip, poster, s))
            s["direction"]["diagram"]["kind"] = "practice"
            self.assertIsNone(review.inspect_segment(clip, poster, s))
            s["frames"] = 31
            self.assertIn("31", review.inspect_segment(clip, poster, s))

    def test_decode_bounded_one_rebuild_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "S01.mp4"
            path.write_bytes(b"defect")
            other = Path(tmp) / "previous.mp4"
            os.link(path, other)
            ctx = dict(plan=dict(director_plan={"theme": "board"}))
            s = dict(id="S01", assets=[], frames=3, start_seconds=10)
            attempts = []

            def build(p, _):
                attempts.append(p)
                p.write_bytes(b"repaired")

            with patch.object(review, "inspect_segment", side_effect=["坏缓存", None]):
                self.assertTrue(review.verify(ctx, s, path, None, build))
            self.assertEqual(len(attempts), 1)
            self.assertEqual(path.read_bytes(), b"repaired")
            self.assertEqual(other.read_bytes(), b"defect")
            with patch.object(review, "inspect_segment", return_value="仍然失败"):
                with self.assertRaisesRegex(ValueError, "S01"):
                    review.verify(ctx, s, path, None, build)
            self.assertEqual(len(attempts), 2)


class MCP(unittest.IsolatedAsyncioTestCase):
    async def test_offline_theme_selection(self):
        tools = CourseTools()
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, OUTPUT_DIR=tmp):
            self.assertEqual(len(tools.check_services()["design_themes"]), 7)
            r = await tools.create_course(
                example="venue", media_mode="existing", narrator="silent", design_theme="board", render=False
            )
            self.assertEqual(r["director_plan"]["theme"], "board")
            self.assertEqual(r["estimated_external_requests"], 0)
            self.assertEqual(r["scenes"][3]["diagram"]["kind"], "timeline")
            self.assertEqual(r["status"], "draft")
