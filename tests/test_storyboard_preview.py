"""Production planner, preview and render-path invariants on unrelated Chinese topics."""

import base64
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image, ImageFont

from app import app
from workflow.art_direction import direct
from workflow.engine import BASE, workflow_config
from workflow.frames import font_path
from workflow.mcp_tools import CourseTools, project
from workflow.motion import IllustratedShot
from workflow.planning import plan
from workflow.preview import prepare

DATA = {
    "problem": "怎样判断？",
    "title": "单元练习",
    "audience": "员工",
    "goal": "举一反三",
    "video_type": "知识讲解",
    "duration": "1-2分钟",
    "media_mode": "existing",
    "visual_style": "illustrated",
}
COUNT = "道具库存从二十件降到十二件。道具库存十二件，加上四件，合计十六件。道具库存从十六件降到十件。"
STATE = "借阅状态从可借变为借出。借阅状态由借出转为归还。借阅状态由归还转为可借。"


def draft(text, **kwargs):
    return plan(dict(DATA, steps=text, **kwargs), [], workflow_config())


def kind(s):
    return s.get("direction", {}).get("diagram", {}).get("kind")


class Planning(unittest.TestCase):
    def test_connected_clauses_and_paraphrases(self):
        for expected, examples in {
            "fork": ["如果水位过高，就关闭闸门；否则继续监测。", "有余票时立即出票，没余票时加入候补。"],
            "cause": ["由于路面结冰；因此活动延期。", "水管破裂，场馆因此暂停开放。"],
            "contrast": ["以前人工登记；现在扫码签到。", "登记由手写签名改为电子签名。"],
            "path": ["先检查接头；再打开开关；最后观察读数。", "扫描条码后核对品名，确认完再装箱。"],
            "change": ["读数从三十度，降到二十度。", "平均耗时原为十分钟，现已缩短至八分钟。"],
            "formula": ["已有十枚，减去四枚；剩下六枚。", "集邮册本有十枚，取走四枚，还剩六枚。"],
            "facts": ["配发教材，八本词典、五张地图。", "餐盒准备二十个，托盘准备五个。"],
        }.items():
            for line in examples:
                with self.subTest(line=line):
                    scenes = draft(line)["scenes"]
                    self.assertEqual([kind(s) for s in scenes], [expected])
                    self.assertEqual(scenes[0]["voice"], line)
        steps = draft("一、穿戴护具。二、检查绳索。三、整理器材。")["scenes"]
        self.assertEqual([len(s["direction"]["diagram"]["parts"]) for s in steps], [1, 2, 3])

    def test_alternative_relations_need_explicit_evidence(self):
        for text, expected, values in (
            ("已报名的学员进入会场，其他学员等候通知。", "fork", ["已报名的学员", "进入会场", "等候通知"]),
            ("出入口结冰导致车辆绕行。", "cause", ["出入口结冰", "车辆绕行"]),
            ("收到货物后先核对箱数，接着签收单据。", "path", ["收到货物", "核对箱数", "签收单据"]),
        ):
            s = draft(text)["scenes"][0]
            self.assertEqual(kind(s), expected)
            self.assertEqual([p["value"] for p in s["direction"]["diagram"]["parts"]], values)
        for text in ("出入口结冰可能导致车辆绕行。", "维修并未导致延期。", "天晴了，大家去上班。"):
            self.assertIsNone(kind(draft(text)["scenes"][0]))

    def test_manual_material_legacy_and_quiz_boundaries(self):
        text = "如果有凭证，就签收；否则退回。"
        cfg = workflow_config()
        data = dict(DATA, steps=text)
        self.assertEqual(len(plan(data, [("a.png", b"data")], cfg)["scenes"]), 2)
        self.assertEqual(len(draft(text, visual_style="classic")["scenes"]), 2)
        self.assertEqual(len(draft(text, shot_details=[dict(left="甲", right="乙")])["scenes"]), 2)
        cfg["presentation"].pop("relation_planning")
        self.assertEqual(len(plan(data, [], cfg)["scenes"]), 2)
        s = draft("自测，A、收货；B、退回；选哪个？答案是B，未核验。")["scenes"]
        self.assertEqual([x["role"] for x in s], ["作答", "揭晓"])
        self.assertEqual(s[0]["hold_seconds"], 2)
        self.assertNotIn("未核验", str(s[0]["direction"]))
        self.assertNotIn("answer_option", s[0])

    def test_guarded_numerics_before_external_media(self):
        for text in (
            "预算十美元，加上五元，合计十五元。",
            "六箱，加上四件，共计十箱。",
            "十港币，加上五元，合计十五元。",
            "两米乘以三米，等于六米。",
            "五件加上三件等于九件。",
            "目标是时长从十分钟降至三分钟。",
            "据说订单从十件下降到六件，还没核实。",
            "水温从八度升至三度。",
            "库存从十箱降到三箱；但还没核实。",
        ):
            with self.subTest(text=text):
                d = draft(text, media_mode="smart")
                self.assertTrue(d["visual_plan"]["checks"])
                self.assertFalse(any(kind(s) in ("change", "formula") for s in d["scenes"]))
                self.assertEqual(d["scenes"][0]["media_plan"]["kind"], "card")

    def test_same_number_different_meaning_stops_linking(self):
        for line in (
            "甲组人数从十人降到八人。乙组人数从八人降到六人。",
            "存量从十箱降到八箱。存量从八件降到六件。",
            "库存从十件降到八件。库存从九件降到四件。",
            "库存从十件降到八件。请先核对。库存从八件降到四件。",
            "库存从十件降到八件。预计库存从八件降到四件。",
            "运输状态从待发货变为已发货。退货状态从已发货变为已签收。",
            "库存从二百件降到八十件。库存从八十件降到四十件。",
        ):
            with self.subTest(line=line):
                self.assertFalse(draft(line)["visual_plan"]["links"])
        d = draft(COUNT)
        direct(d, dict(DATA, steps=COUNT), workflow_config(), {"S02": {"art": "service:1"}})
        self.assertFalse(d["visual_plan"]["links"])

    def test_exact_pixel_continuity_and_animated_intermediate_frames(self):
        face = font_path()
        for text in (COUNT, STATE):
            d = draft(text)
            self.assertEqual(len(d["visual_plan"]["links"]), 2)
            previous = None
            for scene in d["scenes"]:
                s = prepare(scene, ImageFont.truetype(face, 42))
                shot = IllustratedShot(s, "演示", face)
                cut = s["direction"]["diagram"]["events"][-1]["frame"]

                def pixels(n):
                    return shot.render(n, s["events"][0]).tobytes()

                if previous:
                    self.assertEqual(previous == pixels(0), True, s["id"])
                previous = pixels(s["frames"] - 1)
                self.assertGreaterEqual(s["frames"] - cut - 15, 38)
                self.assertNotEqual(pixels(cut - 1) == pixels(cut + 6), True)
                self.assertNotEqual(pixels(cut + 6) == previous, True)


class WebPreview(unittest.TestCase):
    def test_no_external_requests_or_job_even_with_rewrite_and_smart(self):
        data = json.loads((BASE / "examples/handouts.json").read_text())
        data.update(media_mode="smart", narrator="auto", rewrite="true", background="true")
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, OUTPUT_DIR=tmp, DEEPSEEK_API_KEY="dummy"),
            TestClient(app) as c,
            patch(
                "workflow.scene_briefs.available_services",
                return_value={"Seedream": "配置齐全", "Seedance": "配置齐全"},
            ),
            patch("httpx.AsyncClient.send", side_effect=AssertionError),
            patch("subprocess.Popen", side_effect=AssertionError),
            patch("workflow.local_voice.synthesize", side_effect=AssertionError),
        ):
            r = c.post("/preview", data=data)
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.headers["Cache-Control"], "no-store")
            page = r.json()
            self.assertEqual(page["external_requests"], 0)
            self.assertGreater(page["planned_images"], 0)
            self.assertTrue(page["links"])
            next_page = c.post("/preview?offset=8", data=data).json()
            self.assertEqual(len(page["scenes"]) + len(next_page["scenes"]), page["scene_count"])
            self.assertEqual(len(page["scenes"][0]["frames"]), 3)
            self.assertEqual(c.post("/preview?offset=99", data=data).status_code, 422)
            self.assertFalse(list(Path(tmp).glob("*/course.json")))
            self.assertFalse(app.state.queue.tasks)

    def test_evidence_and_focus_use_uploaded_pixels(self):
        for size in ((120, 360), (800, 200)):
            buf = io.BytesIO()
            Image.new("RGB", size, "#00ff00").save(buf, "PNG")
            data = dict(
                DATA,
                steps="先查记录，再放大状态。",
                video_type="操作演示",
                shot_details=json.dumps([dict(asset="e.png", focus=[15, 20, 40, 60])]),
            )
            with TestClient(app) as c:
                r = c.post("/preview", data=data, files={"files": ("e.png", buf.getvalue(), "image/png")})
                self.assertEqual(r.status_code, 200)
                frames = r.json()["scenes"][0]["frames"]
                self.assertNotEqual(frames[0]["src"], frames[-1]["src"])
                pic = Image.open(io.BytesIO(base64.b64decode(frames[-1]["src"].split(",")[1])))
                self.assertEqual(pic.size, (512, 288))
                self.assertGreater(pic.getpixel((392, 150))[1], 210)


class MCPPreview(unittest.IsolatedAsyncioTestCase):
    async def test_preview_draft_and_revised_draft_without_mutation(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, OUTPUT_DIR=tmp):
            tools = CourseTools()
            data = await tools.create_course(
                steps=STATE, title="图书借阅", render=False, media_mode="existing", narrator="silent"
            )
            job = data["course_id"]
            root = project(job)
            old = (root / "course.json").read_bytes()
            pic = await tools.preview_storyboard(job, "S02")
            self.assertEqual(Image.open(io.BytesIO(pic.data)).size, (1536, 331))
            with self.assertRaises(ValueError):
                await tools.preview_storyboard(job, "S99")
            child = await tools.revise_scene(job, "S02", voice="请核对借书人。", render=False)
            self.assertEqual(child["links"], [])
            self.assertEqual(len(data["links"]), 2)
            self.assertEqual((root / "course.json").read_bytes(), old)
            self.assertFalse(tools.queue.tasks)
            await tools.queue.stop()
