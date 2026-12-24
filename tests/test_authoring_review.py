"""Regression cases for Kimi-style parameter errors and audit failures."""
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from workflow import authoring, curriculum, engine, final_audit, progression, sketch
from workflow.frames import font_path
from workflow.mcp_tools import CourseTools
from workflow.preview import pictures


def design(*units):
    return dict(goal="能识别异常", criteria=["能说明理由"], units=list(units))


def unit(**kw):
    return dict(dict(kind="demo", title="核对依据", ref="P01",
                     quote="查看记录", voice="请查看记录。"), **kw)


def pen(group, color="ink", **kw):
    return dict(group=group, color=color, points=[[10, 20], [50, 30]], **kw)


class Authoring(unittest.TestCase):
    def setUp(self):
        self.src, _ = curriculum.read_source(None, "查看记录，设备为A17。\n代号B17，重量12公斤。\n设备为A17。", "advanced")

    def validate(self, item, mode="advanced"):
        return curriculum.validate(self.src, design(item), mode)

    def test_unique_correction_and_token_boundaries(self):
        u = unit(quote="代号B17", voice="确认B17的重量12公斤，不能按12件验收。")
        result = self.validate(u)
        self.assertEqual(result["units"][0]["ref"], "P02")
        self.assertTrue(result["corrections"])
        self.assertIn("12件", result["warnings"][0])
        self.assertEqual(authoring.facts("300 份，12 公斤"), {"300份","12公斤"})
        self.assertFalse(authoring.supports("A17", "A170"))
        self.assertEqual(authoring.facts("Ｔ１７、B17、12.5%、QF-726"), {"T17","B17","12.5%","QF-726"})

    def test_multiple_sources_preserve_primary_quote(self):
        u = unit(voice="B17重12公斤。")
        r = self.validate(u)
        self.assertEqual(r["unused"], ["P03"])
        self.assertEqual(r["units"][0]["ref"], "P01")
        self.assertTrue(all(f["status"] == "补充定位" for f in r["units"][0]["evidence"]))
        u = unit(voice="A17是哪一台？", ref="P02", quote="代号B17")
        self.assertIn("P01、P03", self.validate(u)["warnings"][0])
        u["citations"] = [dict(ref="P03", quote="设备为A17")]
        self.assertEqual(self.validate(u)["units"][0]["evidence"][0]["pages"], ["P03"])

    def test_ambiguous_quote_rejected_and_example_marked(self):
        with self.assertRaisesRegex(ValueError, "短引"):
            self.validate(unit(ref="P02", quote="设备为A17"))
        r = self.validate(unit(example=True, voice="设备换成C17。"))
        self.assertEqual(r["units"][0]["evidence"][0]["status"], "示例假设")
        self.assertTrue(r["units"][0]["voice"].startswith("教学示例"))

    def test_reversed_explicit_rule_requires_review(self):
        src, _ = curriculum.read_source(None, "查看记录，不得自行开封。", "advanced")
        item = unit(voice="可以自行开封。")
        r = curriculum.validate(src, design(item), "advanced")
        self.assertIn("可能相反", r["warnings"][0])
        self.assertEqual(r["units"][0]["voice"], item["voice"])

    def test_first_frame_no_material_promoted(self):
        r = self.validate(unit(motion="一双手放下卡片"))
        self.assertNotIn("查看记录", r["units"][0]["visual"])
        self.assertIn("首帧", r["corrections"][0])

    def test_schema_before_mcp_and_color_split(self):
        u = unit(voice="先画导线，再看橙色箭头，最后画蓝色箭头。", labels=["导线。", "橙色箭头"],
                 strokes=[pen(0), pen(8, "highlight"), pen(8, "accent")])
        obj = curriculum.Design.model_validate(design(u))
        r = curriculum.validate(self.src, obj, "simple")
        item = r["units"][0]
        self.assertEqual(item["labels"], ["导线","橙色箭头","蓝色箭头"])
        self.assertEqual([s["group"] for s in item["strokes"]], [1,2,3])
        self.assertTrue(r["corrections"])

    def test_unmatched_labels_and_coordinates_do_not_auto_invent(self):
        for stroke in [pen(1), pen(1, anchor="不存在")]:
            with self.assertRaises(ValueError):
                self.validate(unit(labels=["不在原文"], strokes=[stroke]), "simple")
        with self.assertRaises(ValueError):
            self.validate(unit(strokes=[dict(group=1, points=[[5,5],[101,100]])]), "simple")

    def test_measured_anchor_across_subtitle_boundary(self):
        cues = [dict(text="先看蓝", start=0, end=1.5), dict(text="色线路。", start=1.5, end=2.5)]
        self.assertAlmostEqual(sketch.anchor_time(cues,"蓝色线路",0,0)[1],1.0)
        from workflow.teaching import resolve_diagram
        scene = dict(cues=cues, frames=75, direction=dict(diagram=dict(kind="hypothesis", parts=[dict(anchor="蓝色线路")])))
        resolve_diagram(scene)
        self.assertEqual(scene["direction"]["diagram"]["events"][0]["frame"],25)
        self.assertEqual(sketch.partial_line([(0,0),(5,0),(5,5)],.7), [(0,0),(5,0),(5,2)])

    def test_adjacent_board_reuse_only(self):
        scenes = [dict(unit_kind=k, ref="P01", sketch=dict(board="a", subject="",strokes=[pen(1)]))
                  for k in ("demo","explain","practice","feedback","demo")]
        sketch.continue_board(scenes)
        self.assertEqual([len(s["sketch"]["underlay"]) for s in scenes], [0,1,0,0,0])

    def test_reported_corrections_reach_draft(self):
        with TemporaryDirectory() as tmp, patch.dict("os.environ", OUTPUT_DIR=tmp):
            result = asyncio.run(CourseTools().create_course(
                material_text="查看记录。", source_hash=curriculum.read_source(None,"查看记录。","simple")[0]["sha256"],
                course_mode="simple",render=False,media_mode="existing",
                narrator="silent", curriculum=curriculum.Design.model_validate(
                    design(unit(labels=["记录。"], strokes=[pen(6)])))))
            self.assertTrue(result["corrections"])
            self.assertEqual(result["status"],"draft")
            self.assertEqual(result["estimated_external_requests"],0)

    def test_recompose_preserves_audio_ids_and_renders(self):
        text = "查看记录，一栏一栏确认信息。请先找出当前版本号，再对照标识和签收人，联系值班同事核实情况，最后请对方读回记录。"
        src, files = curriculum.read_source(None,text,"advanced")
        units = [unit(kind=k,subject="记录核对",title=t,voice=text)
                 for k,t in zip(("hook","explain","demo","contrast","apply"),("导入","记录","当班人","标识","总结"))]
        data = curriculum.compile_course(src,files,"advanced",design=design(*units), narrator="silent")
        d = engine.plan(data,files,engine.workflow_config())
        self.assertEqual(d["director_plan"]["recomposed"][0]["scenes"],["S02","S03","S04"])
        first = d["scenes"][1]
        self.assertNotIn("当班人",str(first["direction"]["sequence_board"]))
        frames = list(pictures(first,"记录核对",{},font_path()))
        self.assertNotEqual(frames[0][1].tobytes(),frames[-1][1].tobytes())
        self.assertEqual([s["voice"] for s in d["scenes"]],[text]*5)
        for key,value in (("assets",["图"]),("unit_kind","practice"),("media_plan",{"kind":"image"})):
            self.assertFalse(progression.eligible(dict(first, direction=dict(first["direction"],layout="story",framing="重点提取"),**{key:value})))


class FinalAudit(unittest.TestCase):
    def check_file(self, pixel=180, audio=-90, bad_caption=False, frames=50):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            s = dict(id="S01",start_seconds=0,frames=50,seconds=2,hold_seconds=1,pause_start=1,
                     cues=[dict(text="练习",start=0,end=1)],
                     events=[dict(frame=0,draw_frames=12,anchor="练习",start=0,timing_source="character")])
            (root/"subtitles.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\n练习\n\n",encoding="utf8")
            (root/"subtitles.vtt").write_text("WEBVTT\n\n00:00:00.000 --> 00:00:01.000\n"+("泄题" if bad_caption else "练习"),encoding="utf8")
            frame = bytes([pixel])*(final_audit.W*final_audit.H)
            with patch.object(final_audit,"blocks",return_value=iter([frame]*frames)), \
                 patch.object(final_audit,"audio_levels",return_value=[-20]*25+[audio]*25):
                return final_audit.inspect(root,[s],True,True)

    def test_freeze_and_audio_and_subtitles_are_independent(self):
        result = self.check_file(audio=-20,bad_caption=True)
        self.assertTrue(result["complete"])
        self.assertFalse(result["checks_clear"])
        self.assertEqual({i["node"] for i in result["issues"]},{"简笔画","字幕","作答"})
        self.assertTrue(result["captions"]["srt"]["matches"])
        self.assertFalse(result["captions"]["vtt"]["matches"])

    def test_black_and_truncated(self):
        r = self.check_file(pixel=0,frames=20)
        self.assertFalse(r["complete"])
        self.assertEqual(r["decoded_frames"],20)
        self.assertEqual({i["node"] for i in r["issues"]},{"画面","简笔画","整片检查"})
