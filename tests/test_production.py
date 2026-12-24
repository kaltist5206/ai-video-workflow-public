"""Regressions for real portable renders, cross-shot explanations and review handoff."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import ImageFont

from workflow import media_tools, review
from workflow.art_direction import direct
from workflow.engine import workflow_config
from workflow.frames import font_path
from workflow.local_voice import local_readings
from workflow.mcp_tools import CourseTools
from workflow.media import spoken_text
from workflow.motion import IllustratedShot, story_beats
from workflow.planning import plan
from workflow.preview import prepare
from workflow.quiz import SOLUTION
from workflow.relations import inventory


def course(steps, **settings):
    data = dict(title="社区服务", video_type="知识讲解", duration="1-2分钟", steps=steps, **settings)
    return plan(data, [], workflow_config())


class FrameProbe(unittest.TestCase):
    def probe(self, responses):
        run = self.enterContext(
            patch.object(
                subprocess,
                "run",
                side_effect=[subprocess.CompletedProcess([], 0, b"ffmpeg version 9.1-test\n"), *responses],
            )
        )
        result = media_tools._probe.__wrapped__("ffmpeg.exe", 1, 1)
        return result, [c.args[0] for c in run.call_args_list]

    success = subprocess.CompletedProcess([], 0, bytes(576) + b"\xff" * 576, b"")

    def test_removed_vsync_not_used(self):
        result, calls = self.probe([self.success])
        self.assertEqual(result["version"], "9.1-test")
        self.assertEqual(result["review_mode"], ("-fps_mode", "passthrough"))
        self.assertNotIn("-vsync", calls[-1])
        with (
            patch.object(review, "check_tool", return_value=result),
            patch.object(review, "command", return_value=self.success.stdout) as command,
        ):
            self.assertIsNone(review.inspect_segment(Path("S01.mp4"), None, {"frames": 2}))
            args = command.call_args.args[0]
            self.assertIn("passthrough", args)
            self.assertNotIn("-vsync", args)

    def test_legacy_only_on_unsupported_flag(self):
        failure = subprocess.CompletedProcess([], 8, b"", b"Unrecognized option 'fps_mode'")
        result, calls = self.probe([failure, self.success])
        self.assertEqual(result["review_mode"], ("-vsync", "0"))
        self.assertEqual(len(calls), 3)

    def test_bad_filter_and_wrong_output_block_before_retry(self):
        for failure in (
            subprocess.CompletedProcess([], 8, b"", b"No such filter"),
            subprocess.CompletedProcess([], 0, bytes(1152), b""),
        ):
            with self.assertRaisesRegex(media_tools.MediaToolError, "逐帧自检"):
                self.probe([failure])
        with (
            patch.object(review, "check_tool", return_value={"review_mode": ("-fps_mode", "passthrough")}),
            patch.object(review, "command", side_effect=RuntimeError("Option not found")),
            self.assertRaises(media_tools.MediaToolError),
        ):
            review.verify(
                {"plan": {"director_plan": True}},
                {"frames": 2},
                Path("bad.mp4"),
                None,
                lambda *args: self.fail("do not rebuild"),
            )


class DirectorRuns(unittest.TestCase):
    def test_text_runs_after_art_changes(self):
        shots = [
            dict(
                id=f"S0{i}",
                start_seconds=i * 2,
                seconds=2,
                direction=dict(layout="story", framing="重点提取"),
            )
            for i in range(6)
        ]
        shots[2]["generated_asset"] = "image.jpg"
        result = review.report(dict(scenes=shots, plan=dict(director_plan=True)), dict(review=[]))
        self.assertEqual(result["text_runs"], [dict(first="S03", last="S05", count=3, start=6, end=12)])
        self.assertIn("6.00–12.00", result["review"][0])

    def test_counted_labels_and_compound_names(self):
        p = inventory("它包含四部分：目的、行为、结构、约束与风险。")
        self.assertFalse(p["ordered"])
        self.assertEqual([v["value"] for v in p["parts"]], ["目的", "行为", "结构", "约束与风险"])
        self.assertTrue(inventory("分三步：领取、清点和归还。")["ordered"])
        for sentence in (
            "三步：借出、归还。",
            "四步：登记、登记、清点、入库。",
            "可能有三项：交接、收货、签字。",
            "下午三点，登记、核对、签名。",
        ):
            self.assertIsNone(inventory(sentence))

    def test_reuse_in_order_until_a_break(self):
        text = "分三步：领取、清点、归还。\n领取，核实领用人。\n清点，逐件核实。\n归还，拿回原处。"
        d = course(text)
        self.assertEqual(len(d["visual_plan"]["links"]), 3)
        for i, scene in enumerate(d["scenes"][1:]):
            diagram = scene["direction"]["diagram"]
            self.assertEqual(diagram["current"], i)
            self.assertEqual(diagram["labels"], ["领取", "清点", "归还"])
        changed = course(text.replace("清点，逐件", "记录，逐件"))
        self.assertEqual(len(changed["visual_plan"]["links"]), 1)
        self.assertFalse(course(text, visual_style="classic")["visual_plan"]["links"])
        data = dict(title="领用", steps=text, video_type="知识讲解")
        direct(d, data, workflow_config(), overrides={"S02": {"art": "general:1"}})
        self.assertEqual(d["scenes"][1]["direction"]["selection"], "general:1")
        self.assertFalse(d["visual_plan"]["links"])

    def test_preview_and_unspoken_labels(self):
        def frames(text):
            scene = course(text)["scenes"][0]
            s = prepare(scene, ImageFont.truetype(font_path(), 42))
            shot = IllustratedShot(s, "设备管理", font_path())
            marks = s["direction"]["diagram"]["events"]
            return [shot.render(n, None).tobytes() for n in (marks[-1]["frame"] - 1, s["frames"] - 1)]

        a, b = frames("三步：领取、清点、归还。"), frames("三步：领取、清点、入库。")
        self.assertEqual(a[0], b[0])
        self.assertNotEqual(a[1], b[1])

    def test_unrelated_measures_stay_separate(self):
        scene = course("13 个 HTTP 接口，约 1.2 万行代码。")["scenes"][0]
        diagram = scene["direction"]["diagram"]
        self.assertEqual(diagram["kind"], "facts")
        self.assertEqual(
            [(p["value"], p["label"]) for p in diagram["parts"]],
            [("13 个", "HTTP 接口"), ("约 1.2 万行", "代码")],
        )

    def test_transfer_needs_literal_endpoints(self):
        for line, expected in (
            ("看一次真实迁移，服务从 C++ 迁移到 Java。", ["C++", "Java"]),
            ("交接从纸质表单切换为在线登记。", ["纸质表单", "在线登记"]),
        ):
            p = course(line)["scenes"][0]["direction"]["diagram"]
            self.assertEqual([q["value"] for q in p["parts"]], expected)
        for line in ("计划从北京迁移到上海。", "系统暂未从甲切换至乙。", "如果系统从旧版迁移到新版。"):
            direction = course(line)["scenes"][0]["direction"]
            self.assertNotIn("transition", direction.get("diagram", {}))

    def test_complete_quote_in_closing_shot(self):
        words = '不要说"等一等，明天再办"。'
        self.assertEqual(story_beats(dict(role="带回工作", voice=words, cues=[])), [(0, words[:-1])])


class QuizClock(unittest.TestCase):
    def test_letter_with_or_without_copula(self):
        for prefix in ("答案 B：", "答案B，", "答案是 B，", "正确答案：B，", "答案为B。"):
            scenes = course(f"自测，A、等待，B、处理，选哪个，{prefix}情况紧急。")["scenes"]
            q, a = scenes[:2]
            self.assertNotIn("答案", q["voice"])
            self.assertEqual(a["answer_option"], "B")
            self.assertEqual(a["direction"]["diagram"]["kind"], "feedback")
            self.assertEqual(q["hold_seconds"], 2)
            self.assertNotIn("answer_option", q)
        for line in ("答案 B 或 C", "答案 BC", "答案 A、B", "答案 C++", "答案是B和C", "答案不是B"):
            self.assertIsNone(SOLUTION.match(line), line)

    def test_absolute_times_across_multiple_exercises(self):
        scenes = course("自测，先做什么？\nA、核实。B、等待。选哪个？\n答案 A：防止遗漏。\n练习，请判断。")[
            "scenes"
        ]
        for i, scene in enumerate(scenes):
            scene.update(start_seconds=10 * i, seconds=10, cues=[dict(start=0.1, end=8)])
            if scene["hold_seconds"]:
                scene["pause_start"] = 8
        rows = review.exercise_timeline(scenes)
        self.assertEqual(len(rows), 2)
        first = rows[0]
        self.assertEqual(
            (
                first["question_start"],
                first["options_start"],
                first["pause_start"],
                first["pause_end"],
                first["reveal_start"],
                first["reveal_subtitle_start"],
            ),
            (0, 10, 18, 20, 20, 20.1),
        )
        self.assertTrue(first["answer_linked"] and first["subtitles_clear"])
        self.assertIsNone(rows[1]["reveal_start"])
        scenes[1]["cues"][0]["end"] = 8.01
        self.assertFalse(review.exercise_timeline(scenes)[0]["subtitles_clear"])


class Pronunciation(unittest.IsolatedAsyncioTestCase):
    def test_local_terms_and_override(self):
        text = "把 C++ 迁移到 Java，用 HTTP 传输。"
        self.assertEqual(
            spoken_text(text, local_readings(text)), "把 C plus plus 迁移到 Java，用 H T T P 传输。"
        )
        self.assertEqual(local_readings("C+++ HTTPAdapter"), {})
        self.assertNotIn("HTTP", local_readings("HTTPS"))
        self.assertEqual(
            review.pronunciation_checks(
                [
                    dict(
                        id="S03",
                        start_seconds=14,
                        cues=[dict(text="用 C++。", start=0.25)],
                        pronunciations={"C++": "C 加加"},
                    )
                ]
            )[0],
            dict(scene_id="S03", term="C++", reading="C 加加", cue_start=14.25),
        )

    async def test_reading_only_revision_keeps_original(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, OUTPUT_DIR=root):
            tools = CourseTools()
            draft = await tools.create_course(
                title="例子",
                steps="核对部门代号。\n请检查 API。",
                narrator="silent",
                media_mode="existing",
                render=False,
                pronunciations={"API": "A P I"},
            )
            args = dict(course_id=draft["course_id"], scene_id="S02", render=False)
            revised = await tools.revise_scene(**args, pronunciations={"API": "接口"})
            self.assertNotEqual(revised["course_id"], draft["course_id"])
            old = tools.get_storyboard(draft["course_id"])["scenes"]
            self.assertEqual(old[0]["pronunciations"], {})
            self.assertEqual(old[1]["pronunciations"]["API"], "A P I")
            self.assertEqual(revised["scenes"][1]["pronunciations"]["API"], "接口")
            self.assertEqual(revised["scenes"][1]["voice"], "请检查 API。")
            with self.assertRaises(ValueError):
                await tools.revise_scene(**args, pronunciations={"API": " "})
            self.assertFalse((Path(root) / revised["course_id"] / "video.mp4").exists())
