"""Regression tests for original pages, authored lessons, sketches and remote boundaries."""

import asyncio
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from fastapi.testclient import TestClient
from PIL import Image
from app import app
from workflow import materials, engine, delivery
from workflow.curriculum import read_source, compile_course, validate, Design
from workflow.mcp_tools import CourseTools
from workflow.preview import preview_page


def pages():
    b = io.BytesIO()
    a = Image.new("RGB", (320, 240), "brown")
    a.save(
        b,
        format="PDF",
        save_all=True,
        append_images=[Image.new("RGB", (320, 240), "blue")],
    )
    return ("source.pdf", b.getvalue())


def scenario():
    return dict(
        goal="识别下一步",
        criteria=["有明确的负责人员"],
        units=[
            dict(
                kind="demo",
                ref="P01",
                title="交接现场",
                quote="值班主管",
                voice="交给值班主管，明确下一步工作。",
                visual="两位同事传递一张空白便笺",
                motion="一人将便笺递给另一人",
            ),
            dict(
                kind="practice",
                ref="P01",
                title="请判断",
                quote="值班主管",
                voice="如果只写请跟进，少了什么？",
            ),
            dict(
                kind="feedback",
                ref="P01",
                title="核对责任人",
                quote="值班主管",
                voice="缺少负责人。没有指定值班主管，双方都可能等对方处理。",
            ),
        ],
    )


class Modes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(
            patch.dict(
                os.environ,
                OUTPUT_DIR=tmp.name,
                ARK_API_KEY="",
                SEEDANCE_API_KEY="",
                SEEDREAM_API_KEY="",
            )
        )
        self.config = engine.workflow_config()

    def test_feedback_as_a_subject_and_not_as_an_answer(self):
        src, files = read_source(None, "反馈渠道包括电话和邮件。\n练习册上有记录栏。", "simple")
        data = compile_course(src, files, "simple")
        self.assertEqual([u["kind"] for u in data["curriculum"]["units"]], ["explain"] * 2)

    def test_answer_marker_cannot_be_on_the_practice_page(self):
        src, _ = read_source(None, "请交给值班主管。", "advanced")
        design = scenario()
        design["units"][1]["title"] = "答案：值班主管"
        with self.assertRaisesRegex(ValueError, "提前出现答案"):
            validate(src, design, "advanced")

    def test_notes_use_deck_order_not_names(self):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            z.writestr(
                "ppt/presentation.xml",
                '<p xmlns:r="rid"><sldIdLst><sldId r:id="b"/><sldId r:id="a"/></sldIdLst></p>',
            )
            z.writestr(
                "ppt/_rels/presentation.xml.rels",
                '<r><x Id="a" Target="slides/slide1.xml"/><x Id="b" Target="slides/slide2.xml"/></r>',
            )
            for i in (1, 2):
                z.writestr(
                    f"ppt/slides/slide{i}.xml", f"<sld><p><t>标题{i}</t></p></sld>"
                )
                z.writestr(
                    f"ppt/slides/_rels/slide{i}.xml.rels",
                    f'<r><x Id="a" Target="../notesSlides/notesSlide{i}.xml"/></r>',
                )
                z.writestr(
                    f"ppt/notesSlides/notesSlide{i}.xml",
                    f'<root><sp><ph type="sldNum"/><p><t>999</t></p></sp><sp><ph type="body"/><p><t>讲稿{i}</t></p></sp></root>',
                )
        src, _ = materials.inspect(("deck.pptx", b.getvalue()))
        self.assertEqual(materials.scripts(src, ""), ["讲稿2", "讲稿1"])

    def test_standard_export_keeps_captions_separate(self):
        src, assets = read_source(pages(), "", "standard")
        data = compile_course(src, assets, "standard", script="起点。\n终点。", narrator="silent")
        root = asyncio.run(engine.create_project(data, assets))
        streams = engine.inspect_video(root)["streams"]
        self.assertEqual({s["codec_type"] for s in streams}, {"audio", "video"})
        self.assertIn("起点", (root / "subtitles.srt").read_text(encoding="utf8"))
        with zipfile.ZipFile(root / "delivery.zip") as z:
            self.assertTrue({"video.mp4", "subtitles.srt", "screening.mp4"} <= set(z.namelist()))

    def test_original_pages(self):
        src, assets = read_source(pages(), "", "standard")
        self.assertEqual(len(assets), 2)
        self.assertEqual([s["images"] for s in src["pages"]], [1, 1])
        for bad in ("第1页：甲", "第2页：乙\n第2页：乙", "只有一页", ""):
            with self.assertRaises(ValueError):
                materials.scripts(src, bad)
        d = compile_course(
            src,
            assets,
            "standard",
            script="第2页：自测。答案是甲。\n第1页：第一句。\n再讲一句。",
            smart=True,
        )
        p = engine.plan(d, assets, self.config)
        self.assertEqual(
            [s["voice"] for s in p["scenes"]],
            ["第一句。 再讲一句。", "自测。答案是甲。"],
        )
        self.assertFalse(
            any(s.get("direction") or s["hold_seconds"] for s in p["scenes"])
        )
        self.assertEqual(d["media_mode"], "existing")
        b = preview_page(d, assets, self.config)
        self.assertEqual(len({f["src"] for f in b["scenes"][0]["frames"]}), 1)
        self.assertNotEqual(
            b["scenes"][0]["frames"][0]["src"], b["scenes"][1]["frames"][0]["src"]
        )

    def test_sketch_two_domains_and_no_network(self):
        for text, tags in [
            ("阳光照耀，水分充足，植物生长。", ["sun", "water", "plant"]),
            ("检查包装，接过书本，交给同事。", ["search", "book", "person"]),
        ]:
            s, f = read_source(None, text, "simple")
            d = compile_course(s, f, "simple", smart=True, brief="蓝色钢笔")
            p = engine.plan(d, f, self.config)
            sketch = p["scenes"][0]["sketch"]
            self.assertEqual([a["icon"] for a in sketch["objects"]], tags)
            self.assertEqual(sketch["palette"], "blue")
            b = preview_page(d, f, self.config)
            self.assertGreater(len(set(f["src"] for f in b["scenes"][0]["frames"])), 1)
            self.assertEqual(b["planned_images"] + b["planned_videos"], 0)

    def test_sketch_strokes(self):
        src, f = read_source(None, "光线直线传播，经过小孔。", "simple")
        u = dict(
            kind="demo",
            title="传播方向",
            ref="P01",
            voice="光线直线传播，经过小孔。",
            quote="光线",
            labels=["光线", "小孔"],
            strokes=[
                dict(group=1, points=[[0, 0], [50, 50]]),
                dict(group=2, points=[[50, 50], [99, 99]]),
            ],
        )
        obj = dict(goal="观察光线", criteria=["能指出方向"], units=[u])
        d = compile_course(src, f, "simple", design=obj)
        b = preview_page(d, f, self.config)
        self.assertNotEqual(
            b["scenes"][0]["frames"][0]["src"], b["scenes"][0]["frames"][-1]["src"]
        )
        u["strokes"][1]["points"] = [[0, 0], [101, 100]]
        with self.assertRaises(ValueError):
            validate(src, obj, "simple")

    def test_evidence_and_exercise(self):
        src, _ = read_source(None, "请交给值班主管。", "advanced")
        for key, val in (
            ("quote", "虚构规则"),
            ("ref", "P02"),
            ("voice", "正确的判断才是对的。"),
        ):
            obj = scenario()
            obj["units"][-1][key] = val
            with self.assertRaises(ValueError):
                validate(src, obj, "advanced")
        obj = scenario()
        obj["units"].pop()
        with self.assertRaises(ValueError):
            validate(src, obj, "advanced")
        with self.assertRaises(ValueError):
            read_source(None, "更换材料。", "advanced", source_hash=src["sha256"])
        with self.assertRaises(ValueError):
            read_source(None, "更换材料。", "advanced", {"P03": "错页"})

    def test_advanced_generation_and_pause(self):
        src, f = read_source(None, "请交给值班主管。", "advanced")
        d = compile_course(src, f, "advanced", design=scenario(), smart=True)
        with patch(
            "workflow.scene_briefs.available_services",
            return_value={"Seedream": "配置齐全", "Seedance": "配置齐全"},
        ):
            plan = engine.plan(d, f, self.config)
            self.assertEqual(plan["media_estimate"]["videos"], 1)
            self.assertEqual(plan["media_estimate"]["images"], 1)
            self.assertEqual(plan["scenes"][1]["hold_seconds"], 2)
            self.assertTrue(
                all(s["media_plan"]["kind"] == "card" for s in plan["scenes"][1:])
            )

    def test_lesson_not_executable(self):
        with tempfile.TemporaryDirectory() as t:
            path = Path(t)
            delivery.write_lesson(
                path,
                dict(
                    title="</script><script>bad()",
                    learning_goal="核对",
                    course_mode="advanced",
                    scenes=[
                        dict(
                            hold_seconds=2,
                            pause_start=3,
                            start_seconds=0,
                            screen="自测",
                            role="作答",
                            voice="问题",
                        ),
                        dict(role="揭晓", start_seconds=5, voice="答案"),
                    ],
                ),
            )
            html = (path / "lesson.html").read_text(encoding="utf8")
            self.assertNotIn("</script><script>bad()", html)
            self.assertIn('"end": 5', html)

    def test_web_modes_and_replay(self):
        with TestClient(app) as c:
            r = c.post(
                "/studio/prepare",
                data=dict(mode="standard", script="单独一行"),
                files={"material": pages()},
            )
            self.assertEqual(r.status_code, 422)
            r = c.post(
                "/studio/prepare",
                data=dict(
                    mode="simple", text="接过书本，检查书页。", narrator="silent"
                ),
            )
            self.assertEqual(r.status_code, 200, r.text[:100])
            task = r.json()["task"]
            with patch.object(
                app.state.queue, "submit", wraps=app.state.queue.submit
            ) as submit:
                for _ in range(2):
                    self.assertEqual(c.post(f"/studio/{task}/render").status_code, 200)
                submit.assert_called_once()
            r = c.post(
                "/studio/prepare",
                data=dict(mode="standard", author_ai=True),
                files={"material": pages()},
            )
            self.assertEqual(r.status_code, 422)

    def test_web_ai_validates_and_reuses_design(self):
        with (
            TestClient(app) as c,
            patch(
                "workflow.providers.deepseek_generate", return_value=scenario()
            ) as gen,
        ):
            r = c.post(
                "/studio/prepare",
                data=dict(
                    mode="advanced",
                    text="交给值班主管。",
                    author_ai=True,
                    narrator="silent",
                ),
            )
            self.assertEqual(r.status_code, 200, r.text[:120])
            self.assertEqual(r.json()["author"], "DeepSeek 编剧")
            self.assertEqual(c.get("/studio/" + r.json()["task"]).status_code, 200)
            gen.assert_awaited_once()


class MCP(unittest.IsolatedAsyncioTestCase):
    async def test_inbox_and_draft(self):
        with tempfile.TemporaryDirectory() as t, patch.dict(os.environ, OUTPUT_DIR=t):
            with self.assertRaises(ValueError):
                materials.inbox("../inbox.txt", Path(t))
            tools = CourseTools()
            s = await tools.inspect_material(material_text="请交给值班主管。")
            model = Design.model_validate(scenario())
            d = await tools.create_course(
                course_mode="advanced",
                material_text="请交给值班主管。",
                source_hash=s["source_hash"],
                curriculum=model,
                narrator="silent",
                render=False,
            )
            self.assertEqual(d["scene_count"], 3)
            self.assertEqual(d["scenes"][1]["ref"], "P01")
            self.assertEqual(d["estimated_external_requests"], 0)
            with self.assertRaises(ValueError):
                await tools.create_course(
                    course_mode="simple",
                    material_text="讲稿。",
                    narrator="silent",
                    media_mode="smart",
                    render=False,
                )
