"""Exercises use unrelated subjects and only the normal form fields."""

import json
import os
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import app
from workflow.art_direction import direct
from workflow.engine import BASE, workflow_config
from workflow.frames import font_path
from workflow.mcp_tools import CourseTools
from workflow.media import FPS, extend_reading, write_wave
from workflow.motion import IllustratedShot
from workflow.planning import plan
from workflow.teaching import number, relations, resolve_diagram, visual_review
from workflow.timeline import resolve

BASE_DATA = dict(
    audience="值班员工",
    title="练习",
    goal="复算",
    problem="如何复算？",
    video_type="知识讲解",
    duration="1-2分钟",
    media_mode="existing",
)
SAMPLE = "读数是“十”，修正值是“负三”，相加得到“七”。"
QUIZ = """考考你，传感器首次启用，应该输出多少？
A、输出九。B、输出五。C、返回错误。选哪个？
答案是B，首次应该输出五。
假如照抄实现写测试，错答九也能通过。
根据业务规则写出预期，再检查输出。"""


def draft(text, **kwargs):
    return plan({**BASE_DATA, "steps": text, **kwargs}, [], workflow_config())


def diagram(scene):
    return scene.get("direction", {}).get("diagram", {})


def render(scene, at):
    shot = IllustratedShot(scene, "复查", font_path())
    event = next(e for e in reversed(scene["events"]) if e["frame"] <= at)
    return shot.render(at, event)


class Teaching(unittest.TestCase):
    def test_relations_between_unseen_topics(self):
        for text, kind in [
            ("先取出底片，再用软刷清理，最后放入保护袋。", "path"),
            ("如果发现冰层，就绕到南门，否则继续直行。", "fork"),
            ("过去人工核对，现在扫码核对。", "contrast"),
            ("因为门口积水，所以改走北门。", "cause"),
            ("温度从负三度升至五度。", "change"),
            ("共有两组，十二台机器，三名同学，二十个工位。", "facts"),
            ("假如传感器失效，显示值会失真。", "hypothesis"),
        ]:
            with self.subTest(text=text):
                self.assertEqual(relations(text)["kind"], kind)
                s = draft(text)["scenes"][0]
                s.update(frames=150, cues=[dict(start=0, end=5, text=text)])
                resolve_diagram(s)
                s["events"] = resolve(s)
                early, late = render(s, 1), render(s, 143)
                self.assertNotEqual(early.tobytes(), late.tobytes())
                self.assertEqual(
                    early.crop((0, 592, 1280, 720)).tobytes(), late.crop((0, 592, 1280, 720)).tobytes()
                )

    def test_verified_arithmetic(self):
        self.assertEqual(number("一万两千"), 12000)
        self.assertIsNone(number("一百二"))
        for text, sign, values in [
            (SAMPLE, "+", ["10", "−3", "7"]),
            ("净值是12.5元，扣除2.5元，剩下10元。", "−", ["12.5", "2.5", "10"]),
            ("15-7=8", "−", ["15", "7", "8"]),
            ("8 × 4 = 32", "×", ["8", "4", "32"]),
            ("24÷6=4", "÷", ["24", "6", "4"]),
            ("上午三份，下午五份，一共八份。", "+", ["3", "5", "8"]),
        ]:
            with self.subTest(text=text):
                g = relations(text)
                self.assertEqual(g["operator"], sign)
                self.assertEqual([p["value"] for p in g["parts"]], values)

    def test_reject_ambiguous_or_inconsistent_facts(self):
        for line in (
            "10 + 5 = 12",
            "4÷0=0",
            "原料十公斤，加上五元，合计十五元。",
            "票数从五张降到四十张。",
            "实际从10元调整为20件。",
            "明天可能从8人变成12人。",
            "一共三件，能加上两件吗？",
            "请在2025-02-03签到。",
            "旧值从3月到5月。",
            "温度没有从三度降到二度。",
        ):
            with self.subTest(line=line):
                self.assertIsNone(relations(line))

    def test_reading_tail_retimes_audio_and_video_together(self):
        s = draft(SAMPLE)["scenes"][0]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_wave(root, s, b"", 4)
            s["cues"] = [
                dict(text=SAMPLE, start=0, end=4, character_starts=[i * 0.14 for i in range(len(SAMPLE))])
            ]
            count = resolve_diagram(s)
            old = diagram(s)["events"][-1]["frame"]
            self.assertGreater(count, 0)
            self.assertEqual(diagram(s)["events"][-1]["timing"], "character")
            extend_reading(root, s, count)
            s["start_seconds"] = 0
            self.assertEqual(resolve_diagram(s), 0)
            with wave.open(str(root / "S01.wav")) as w:
                self.assertEqual(w.getnframes() / w.getframerate(), s["seconds"])
            self.assertGreaterEqual(visual_review([s])["diagrams"][0]["final_state_seconds"], 1.5)
            s["cues"][0]["character_starts"] = [i * 0.09 for i in range(len(SAMPLE))]
            resolve_diagram(s)
            self.assertLess(diagram(s)["events"][-1]["frame"], old)
            self.assertEqual(s["cues"][0]["end"], 4)
            s["events"] = resolve(s)
            self.assertEqual(sum(e["frames"] for e in s["events"]), s["frames"])
            self.assertNotEqual(render(s, 2).tobytes(), render(s, s["frames"] - 1).tobytes())

    def test_quiz_and_counterexample_retain_origin_and_never_leak(self):
        intro, q, a, wrong, correct = draft(QUIZ)["scenes"]
        self.assertEqual(
            [diagram(s)["kind"] for s in [intro, q, a, wrong, correct]],
            ["prompt", "practice", "feedback", "hypothesis", "verify"],
        )
        self.assertEqual([p["value"] for p in diagram(intro)["parts"]], ["传感器首次启用", "应该输出多少？"])
        intro.update(
            frames=110,
            cues=[
                dict(start=0, end=2, text="考考你，传感器首次启用，"),
                dict(start=2, end=4, text="应该输出多少？"),
            ],
        )
        self.assertEqual(resolve_diagram(intro), 0)
        intro["events"] = resolve(intro)
        self.assertEqual(diagram(intro)["events"][1]["frame"], 50)
        self.assertNotEqual(render(intro, 40).tobytes(), render(intro, 70).tobytes())
        self.assertEqual(diagram(q)["stem"], diagram(a)["stem"])
        self.assertEqual(diagram(q)["parts"], diagram(a)["parts"])
        self.assertNotIn("expected", diagram(wrong))
        self.assertEqual(diagram(correct)["expected"], "5")
        self.assertEqual(diagram(correct)["observed"], "9")
        self.assertEqual(diagram(correct)["evidence"], ["S03", "S04"])
        self.assertEqual(q["hold_seconds"], 2)
        q.update(
            frames=125,
            pause_start=3,
            cues=[dict(start=i, end=i + 0.85, text=p) for i, p in enumerate(q["voice"].split("。")[:3])],
        )
        q["events"] = resolve(q)
        self.assertEqual(q["events"][-1]["frames"], 2 * FPS)

        def options_at(n):
            return render(q, n).crop((45, 249, 1235, 475)).tobytes()

        self.assertEqual(options_at(76), options_at(124))
        self.assertNotIn("answer_option", q)
        other = draft(QUIZ.replace("首次应该输出五", "首次应该输出二"))["scenes"]
        self.assertNotEqual(diagram(other[-1]).get("kind"), "verify")

    def test_step_memory_resets_and_hides_future_text(self):
        scenes = draft(
            "第一步，采集样本，记下温度。第二步，密封样本，避免混入杂质。第一步，清洁台面。第二步，整理工具。"
        )["scenes"]
        self.assertNotIn("密封", json.dumps(diagram(scenes[0]), ensure_ascii=False))
        self.assertEqual([len(diagram(s)["parts"]) for s in scenes], [1, 2, 1, 2])
        self.assertNotIn("采集", str(diagram(scenes[-1])))

    def test_protected_sources_and_old_saved_configs(self):
        data = dict(BASE_DATA, steps=SAMPLE)
        cfg = workflow_config()
        for entry, files in [
            (data, [("record.png", b"uploaded")]),
            (dict(data, visual_style="classic"), []),
            (dict(data, video_type="操作演示"), []),
            (dict(data, shot_details=[dict(left="证据一", right="证据二")]), []),
        ]:
            self.assertNotIn("direction", plan(entry, files, cfg)["scenes"][0])
        graph = plan(data, [], cfg)
        direct(graph, data, cfg, {"S01": {"art": "service:1"}})
        self.assertEqual(graph["scenes"][0]["direction"]["selection"], "service:1")
        cfg["presentation"].pop("teaching_diagrams")
        self.assertEqual(plan(data, [], cfg)["scenes"][0]["direction"]["layout"], "evidence")

    def test_web_plan_local_even_when_smart_available(self):
        sample = json.loads((BASE / "examples" / "printing.json").read_text())
        sample.update(media_mode="smart", narrator="silent")
        with (
            TestClient(app) as client,
            patch(
                "workflow.scene_briefs.available_services",
                return_value=dict(Seedream="配置齐全", Seedance="配置齐全"),
            ),
        ):
            self.assertEqual(client.get("/example?topic=printing").status_code, 200)
            info = client.post("/estimate", json=sample).json()
        kinds = {diagram(s).get("kind") for s in info["scenes"]}
        self.assertTrue({"path", "fork", "steps", "formula", "change", "action"} <= kinds)
        for s in info["scenes"]:
            if diagram(s):
                self.assertNotIn("prompt", s["media_plan"])
                self.assertEqual(s["media_plan"]["kind"], "card")
        self.assertGreater(info["visual_plan"]["diagrams"], 8)


class CourseDraft(unittest.IsolatedAsyncioTestCase):
    async def test_mcp_replans_revision_without_paid_requests(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, OUTPUT_DIR=tmp):
            tools = CourseTools()
            a = await tools.create_course(**BASE_DATA, steps=SAMPLE, narrator="silent", render=False)
            self.assertEqual(a["scenes"][0]["diagram"]["kind"], "formula")
            b = await tools.revise_scene(
                a["course_id"], "S01", voice="先打开水阀，再观察液位，最后关闭水阀。", render=False
            )
            self.assertEqual(b["scenes"][0]["diagram"]["kind"], "path")
            self.assertEqual(b["estimated_external_requests"], 0)
            self.assertFalse(list(Path(tmp).glob("*/video.mp4")))
            await tools.queue.stop()
