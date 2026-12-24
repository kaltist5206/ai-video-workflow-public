import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from PIL import Image

from app import app
from workflow.engine import workflow_config
from workflow.frames import event_frame, font_path
from workflow.media import FPS
from workflow.planning import plan
from workflow.timeline import plan_events, resolve

DATA = dict(
    title="选择材料",
    audience="员工",
    problem="无法确认",
    goal="能指出依据",
    duration="1-2分钟",
    video_type="知识讲解",
)


class TimelineTests(unittest.TestCase):
    def test_inline_quiz_waits_before_answer(self):
        for steps in ("自测：“甲”和“乙”怎么选？答案是“乙”。", "自测：“甲”和“乙”怎么选，答案是“乙”。"):
            scenes = plan(dict(DATA, steps=steps), [], workflow_config())["scenes"]
            plan_events(scenes, 2)
            self.assertEqual([s["role"] for s in scenes], ["作答", "揭晓"])
            self.assertEqual(scenes[0]["hold_seconds"], 2)
            self.assertNotIn("答案", scenes[0]["voice"])
            scene = scenes[0]
            scene.update(
                cues=[dict(text="“甲”", start=0.2, end=0.9), dict(text="“乙”", start=1, end=2)],
                pause_start=2,
                frames=4 * FPS,
            )
            events = resolve(scene)
            self.assertEqual(events[-1]["kind"], "think")
            self.assertEqual(events[-1]["frames"], 2 * FPS)
            self.assertEqual(sum(e["frames"] for e in events), scene["frames"])

    def test_measured_field_moves_with_the_voice(self):
        scene = dict(
            role="观察证据",
            fields=[dict(value="红", label="颜色", anchor="红")],
            frames=100,
            assets=[],
            hold_seconds=0,
            cues=[dict(text="颜色红", start=0.1, end=3, character_starts=[0.1, 0.4, 1.36])],
        )
        self.assertEqual(resolve(scene)[-1]["frame"], 34)
        scene["cues"][0]["character_starts"][-1] = 1.96
        self.assertEqual(resolve(scene)[-1]["frame"], 49)

    def test_uploaded_screenshot_focus_at_multiple_aspects(self):
        scene = dict(screen="定位", voice="选择入口", step="选择入口", purpose="定位", focus=[20, 20, 20, 20])
        for size in [(900, 240), (240, 900)]:
            pic = Image.new("RGB", size, "white")
            face = font_path()
            full = event_frame(scene, {"kind": "context"}, [pic], "核对入口", face)
            focus = event_frame(scene, {"kind": "focus"}, [pic], "核对入口", face)
            self.assertNotEqual(full.tobytes(), focus.tobytes())
            self.assertIn((255, 182, 81), focus.crop((40, 90, 740, 590)).getdata())

    def test_failure_retry_and_old_configuration(self):
        config = workflow_config()
        config.pop("timeline")
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            (base / "old.json").write_text(json.dumps(config), encoding="utf8")
            env = dict(
                OUTPUT_DIR=directory,
                WORKFLOW_CONFIG=str(base / "old.json"),
                TTS_API_URL="",
                TTS_PROVIDER="",
                SEEDREAM_API_URL="",
            )
            with patch.dict(os.environ, env), TestClient(app) as client:
                with patch.dict(
                    "workflow.engine.HANDLERS", {"render": AsyncMock(side_effect=RuntimeError("模拟失败"))}
                ):
                    res = client.post("/generate", data=dict(DATA, steps="检查记录。"))
                self.assertEqual(res.status_code, 422)
                (req,) = base.glob("*/request.json")
                response = client.post("/jobs/" + req.parent.name + "/retry")
                self.assertEqual(response.status_code, 200, response.text)
                course = next(p for p in base.glob("*/course.json") if p.parent != req.parent)
                saved = json.loads(course.read_text())
                self.assertNotIn("events", saved["scenes"][0])
                self.assertTrue((course.parent / "video.mp4").exists())
                self.assertEqual(
                    json.loads((course.parent / "workflow_run.json").read_text())["parent"], req.parent.name
                )


class ReuseTests(unittest.TestCase):
    def test_picture_and_one_sentence_have_independent_provider_costs(self):
        import wave
        from array import array
        import math
        from workflow.providers import count_call

        async def fake_tts(text, output):
            count_call("tts")
            with wave.open(str(output), "wb") as track:
                track.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
                track.writeframes(
                    array(
                        "h", (int(4000 * math.sin(2 * math.pi * 350 * i / 48000)) for i in range(48000))
                    ).tobytes()
                )

        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            config = workflow_config()
            config["targets"]["回归"] = 2
            cfg = base / "config.json"
            cfg.write_text(json.dumps(config))
            env = dict(
                OUTPUT_DIR=directory,
                WORKFLOW_CONFIG=str(cfg),
                TTS_PROVIDER="custom",
                TTS_API_URL="https://example.invalid/tts",
                TTS_API_KEY="mock-tts-key",
                SEEDREAM_API_URL="",
                LOCAL_ALIGNMENT_DIR="",
            )
            with (
                patch.dict(os.environ, env),
                patch("workflow.providers.speech_generate", side_effect=fake_tts),
                TestClient(app) as client,
            ):
                first = client.post(
                    "/generate", data=dict(DATA, steps="查看通知。\n核对记录。", duration="回归")
                )
                self.assertEqual(first.status_code, 200, first.text)
                (req,) = base.glob("*/request.json")
                root = req.parent
                original_request = req.read_bytes()
                initial = json.loads((root / "workflow_run.json").read_text())
                self.assertEqual(initial["provider_requests"]["tts"], 2)
                import io

                img = io.BytesIO()
                Image.new("RGB", (230, 540), "blue").save(img, "PNG")
                edit = client.post(
                    f"/jobs/{root.name}/edit/S02",
                    data={"voice": "核对记录。", "focus": "5,5,20,15"},
                    files={"replacement": ("图.png", img.getvalue(), "image/png")},
                )
                self.assertEqual(edit.status_code, 200, edit.text)
                records = [json.loads(p.read_text()) for p in base.glob("*/workflow_run.json")]
                (revised,) = [r for r in records if r["parent"] == root.name]
                self.assertEqual(revised["reuse"]["voice_reused"], 2)
                self.assertEqual(revised["provider_requests"], {})
                (child,) = [
                    p.parent
                    for p in base.glob("*/request.json")
                    if json.loads(p.read_text())["parent"] == root.name
                ]
                edit = client.post(
                    f"/jobs/{child.name}/edit/S02",
                    data={"voice": "核对 SAP。", "pronunciations": "SAP=艾斯诶皮"},
                )
                self.assertEqual(edit.status_code, 200, edit.text)
                logs = [json.loads(p.read_text()) for p in base.glob("*/workflow_run.json")]
                (revised,) = [r for r in logs if r["parent"] == child.name]
                self.assertEqual(revised["provider_requests"]["tts"], 1)
                self.assertEqual(revised["reuse"]["voice_reused"], 1)
                (result,) = [
                    p.parent
                    for p in base.glob("*/request.json")
                    if json.loads(p.read_text())["parent"] == child.name
                ]
                self.assertIn("SAP", (result / "subtitles.srt").read_text())
                self.assertEqual((root / "request.json").read_bytes(), original_request)


class ExperienceTemplateTests(unittest.TestCase):
    def test_three_authored_materials_create_a_grounded_exercise(self):
        from workflow.engine import BASE

        data = json.loads((BASE / "examples/handoff.json").read_text())
        self.assertEqual(len(data["steps"].splitlines()), 3)
        self.assertNotIn("shot_details", data)
        draft = plan(data, [], workflow_config())
        scenes = draft["scenes"]
        plan_events(scenes, 2)
        self.assertEqual(scenes[-2]["role"], "作答")
        self.assertEqual(scenes[-2]["hold_seconds"], 2)
        self.assertIn("今天下午两点", scenes[-1]["voice"])
        self.assertNotIn("今天下午两点", scenes[-2]["voice"])
        self.assertTrue(draft["learning_goal"])
