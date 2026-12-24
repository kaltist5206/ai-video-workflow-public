"""Content checks, page boundaries and the shared web/MCP preview contract."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import ImageFont

from workflow.art_direction import direct
from workflow.engine import BASE, workflow_config
from workflow.frames import font_path
from workflow.lesson import locate_pages
from workflow.mcp_tools import CourseTools
from workflow.motion import IllustratedShot
from workflow.planning import plan
from workflow.preview import prepare, preview_page


def data(text, **kw):
    return {
        "title": "借阅交接",
        "goal": "核对交接内容",
        "steps": text,
        "duration": "2-4分钟",
        "video_type": "知识讲解",
        **kw,
    }


def planned(text, **kw):
    return plan(data(text, **kw), [], workflow_config())


def pages(d):
    return [v["scenes"] for v in d["director_plan"]["lesson"]["pages"]]


def pic(scene, at=-1):
    face = font_path()
    ready = prepare(scene, ImageFont.truetype(face, 42))
    frame = IllustratedShot(ready, "课程标题", face)
    return frame.render(ready["frames"] - 1 if at < 0 else at, None).tobytes()


class Pages(unittest.TestCase):
    steps = "流程分三步：领取、核对、归还。\n领取，记下楼层。\n核对，确认物品数量。\n归还，交给值班人。"

    def test_history_changes_only_dependent_pages(self):
        text = self.steps + "\n总结，核对无误再走。"
        a = planned(text)
        b = planned(text.replace("楼层", "时间"))
        self.assertEqual(pages(a), [["S01", "S02", "S03", "S04"], ["S05"]])
        old = a["scenes"]
        new = b["scenes"]
        self.assertEqual(pic(old[0]), pic(new[0]))
        for i in (1, 2, 3):
            self.assertNotEqual(pic(old[i]), pic(new[i]))
        self.assertEqual(pic(old[4]), pic(new[4]))
        self.assertEqual(old[3]["direction"]["diagram"]["sheet"]["history"], ["记下楼层", "确认物品数量"])
        self.assertNotIn("交给值班人", json.dumps(old[2]["direction"], ensure_ascii=False))

    def test_natural_paragraph_and_heading(self):
        self.assertEqual(pages(planned("登记时漏掉了编号。因此两个同名物品无法区分。")), [["S01", "S02"]])
        self.assertEqual(pages(planned("登记时漏掉了编号。\n因此两个同名物品无法区分。")), [["S01"], ["S02"]])
        d = planned("登记物品编号。\n记录缺损情况。", shot_details=[{"screen": "交接单"}] * 2)
        self.assertEqual(pages(d), [["S01", "S02"]])
        self.assertEqual(d["scenes"][1]["direction"]["diagram"]["sheet"]["heading"], "交接单")

    def test_timing_and_no_early_explanation(self):
        first = "误区，只写书名。\n原因，同名书无法定位。\n做法，"
        a = planned(first + "逐本核对，登记书号。")
        b = planned(first + "逐本核对，登记条码。")
        self.assertEqual(pages(a), [["S01", "S02", "S03"]])
        for x, y in zip(a["scenes"][:2], b["scenes"][:2]):
            self.assertEqual(pic(x), pic(y))
        x, y = a["scenes"][-1], b["scenes"][-1]
        last = prepare(x, ImageFont.truetype(font_path(), 42))["direction"]["diagram"]["events"][-1]
        self.assertEqual(pic(x, last["frame"] - 1), pic(y, last["frame"] - 1))
        self.assertNotEqual(pic(x), pic(y))
        for i, s in enumerate(a["scenes"]):
            s.update(start_seconds=3 * i, seconds=3)
        locate_pages(a)
        page = a["director_plan"]["lesson"]["pages"][0]
        self.assertEqual((page["start"], page["end"]), (0, 9))

    def test_screenshots_manual_edits_and_old_configs(self):
        text = "过去，按书名登记。\n现在，用书号登记。"
        self.assertEqual(pages(planned(text)), [["S01", "S02"]])
        self.assertEqual(
            pages(plan(data(text), [("original.png", b"a")], workflow_config())), [["S01"], ["S02"]]
        )
        for row in (
            {"visual": "书架"},
            {"motion": "拉近"},
            {"screen": "另一页"},
            {"left": "一", "right": "二"},
        ):
            self.assertEqual(pages(planned(text, shot_details=[row, {}])), [["S01"], ["S02"]])
        result = planned(text)
        direct(result, data(text), workflow_config(), {"S02": {"art": "general:1"}})
        self.assertEqual(pages(result), [["S01"], ["S02"]])
        self.assertEqual(result["scenes"][1]["direction"]["selection"], "general:1")
        classic = planned(text, visual_style="classic")
        self.assertNotIn("director_plan", classic)
        old = workflow_config()
        old["presentation"].pop("lesson_pages")
        self.assertNotIn("lesson", plan(data(text), [], old)["director_plan"])

    def test_no_invented_material(self):
        a = planned("要点分三类：日期、责任、数量。")
        b = a["director_plan"]["lesson"]
        self.assertEqual(a["target_range"], [120, 240])
        self.assertTrue(a["short_preview"])
        self.assertIn("日期、责任、数量", "".join(b["suggestions"]))
        self.assertEqual(len(a["scenes"]), 1)
        self.assertFalse(a["material_issues"])

    def test_readable_page_titles_and_duplicate_claims(self):
        text = "请把交接内容写清楚。"
        result = planned(text + "\n" + text)
        lesson = result["director_plan"]["lesson"]
        self.assertEqual(lesson["pages"][0]["title"], text[:-1])
        self.assertIn("S02 与 S01 旁白重复", "".join(lesson["suggestions"]))
        self.assertEqual([s["voice"] for s in result["scenes"]], [text, text])

    def test_question_boundary_and_distractor(self):
        a = planned(
            "误区，只记书名。\n原因，存在重名。\n自测，该写什么？\nA、颜色。B、书号。选哪个？\n答案 B，书号。"
        )
        self.assertEqual(pages(a), [["S01", "S02"], ["S03", "S04", "S05"]])
        self.assertEqual(a["scenes"][3]["hold_seconds"], 2)
        self.assertNotIn("answer_option", a["scenes"][3])
        self.assertIn("揭晓只给了结论", "".join(a["director_plan"]["lesson"]["suggestions"]))

    def test_incomplete_and_oversize_groups(self):
        a = planned(self.steps.replace("核对，确认", "记录，确认"))
        self.assertTrue(all(len(g) == 1 for g in pages(a)))
        b = planned("过去，按书名登记。\n现在，" + "同名" * 20 + "。")
        self.assertEqual(pages(b), [["S01"], ["S02"]])


class Authoring(unittest.IsolatedAsyncioTestCase):
    async def test_web_and_mcp_have_identical_free_plans(self):
        data = json.loads((BASE / "examples/library.json").read_text(encoding="utf8"))
        preview = preview_page(data, [], workflow_config())
        self.assertEqual(preview["external_requests"], 0)
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, OUTPUT_DIR=root):
            tools = CourseTools()
            result = await tools.create_course(
                example="library", media_mode="existing", narrator="silent", render=False
            )
            plan = result["director_plan"]["lesson"]
            self.assertEqual(plan, preview["director_plan"]["lesson"])
            self.assertGreaterEqual(plan["grouped_pages"], 5)
            self.assertEqual(plan["suggestions"], [])
            self.assertFalse(any(Path(root).rglob("*.mp4")))
            self.assertIn("director_plan.lesson", tools.check_services()["production_guide"]["roles"]["导演"])
