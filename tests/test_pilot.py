from array import array
import base64
import math
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
import wave

import httpx
from fastapi.testclient import TestClient
from PIL import Image, ImageFont

from app import app
from workflow import providers
from workflow.engine import BASE, preflight, workflow_config
from workflow.frames import font_path
from workflow.media import RATE, aligned_cues, captions, soundtrack
from workflow.planning import plan


DATA = dict(
    title="核对报名",
    audience="首次报名的员工",
    goal="找到报名成功的记录",
    problem="场次错误",
    steps="打开“培训中心”。选择 SAP A12。\n检查记录。\n确认日期。",
    video_type="操作演示",
    duration="1-2分钟",
)
ROWS = [
    {"asset": "入口.png", "focus": [2, 3, 28, 40]},
    {},
    {"asset": "入口.png", "after": "成功.png", "result": "已报名。"},
]


def png(color):
    out = io.BytesIO()
    Image.new("RGB", (200, 120), color).save(out, "PNG")
    return out.getvalue()


class PilotTests(unittest.TestCase):
    def test_mapping_and_plan_are_stable_after_reorder(self):
        files = [("成功.png", png("white")), ("入口.png", png("red"))]
        data = dict(DATA, shot_details=ROWS)
        draft = plan(data, files, workflow_config())
        self.assertEqual(draft, plan(data, files[::-1], workflow_config()))
        scenes = draft["scenes"]
        self.assertEqual([s["step_id"] for s in scenes], [1, 1, 2, 3, 3])
        self.assertEqual(scenes[0]["asset_ids"], scenes[1]["asset_ids"])
        self.assertEqual(scenes[0]["focus"], [2, 3, 28, 40])
        self.assertEqual(scenes[-1]["assets"], ["入口.png", "成功.png"])
        self.assertEqual(scenes[2]["source"], "text")
        self.assertIn("S03", draft["next_action"])
        self.assertEqual(scenes[1]["voice"], "选择 SAP A12。")
        self.assertTrue(draft["short_preview"])

    def test_invalid_bindings_and_preflight(self):
        for change in (
            {"asset": "不存在.png"},
            {"asset": "a", "focus": [90, 10, 20, 100]},
            {"after": "a"},
            {"focus": [1, 1, 10, 10]},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                plan(dict(DATA, shot_details=[change, {}, {}]), [("a", b"test")], workflow_config())
        with patch("workflow.engine.shutil.which", return_value=None):
            with self.assertRaisesRegex(ValueError, "ffmpeg"):
                preflight([{"type": "render"}])
            self.assertIsNone(preflight([{"type": "storyboard"}]))

    def test_short_material_has_no_paid_calls_and_identifies_evidence(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(
                os.environ,
                dict(
                    OUTPUT_DIR=folder,
                    TTS_API_URL="https://example.test",
                    SEEDREAM_API_URL="https://example.test",
                    DEEPSEEK_API_KEY="test",
                    WORKFLOW_CONFIG="microcourse_workflow_v1.json",
                ),
            ),
            patch.object(httpx.AsyncClient, "post", side_effect=AssertionError("unexpected provider call")),
        ):
            with TestClient(app) as client:
                response = client.post(
                    "/estimate", json={**DATA, "shot_details": ROWS, "filenames": ["成功.png", "入口.png"]}
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(list(Path(folder).iterdir()), [])
                response = client.post(
                    "/generate",
                    data={**DATA, "rewrite": "true", "shot_details": json.dumps(ROWS)},
                    files=[
                        ("files", ("成功.png", png("white"), "image/png")),
                        ("files", ("入口.png", png("red"), "image/png")),
                    ],
                )
                self.assertEqual(response.status_code, 200, response.text)
                (root,) = Path(folder).iterdir()
                report = json.loads((root / "qa_report.json").read_text())
                self.assertTrue(report["playable"])
                self.assertEqual(report["publication_status"], "短预览")
                self.assertLess(report["delta_from_range"], 0)
                self.assertEqual(report["target_range"], [60, 120])
                self.assertEqual(report["evidence"][-1]["assets"], ["入口.png", "成功.png"])
                log = json.loads((root / "workflow_run.json").read_text())
                self.assertEqual(log["provider_requests"], {})
                self.assertIn("app_version", log)
                self.assertIn("config_version", log)
                self.assertEqual(client.get("/download/" + root.name + "/subtitles.vtt").status_code, 200)

    def test_target_and_captions(self):
        data = json.loads((BASE / "examples/evidence.json").read_text())
        draft = plan(data, [], workflow_config())
        self.assertLessEqual(60, draft["estimated_seconds"])
        self.assertLessEqual(draft["estimated_seconds"], 90)
        font = ImageFont.truetype(font_path(), 42)
        text = "请检查课程编号 A12，核对日期。" + ("确认场次和实际报名日期" * 12)
        parts = captions(text, font)
        self.assertEqual("".join(parts).replace("\n", ""), text)
        for part in parts:
            self.assertLessEqual(len(part.splitlines()), 2)
            self.assertTrue(all(font.getlength(line) <= 860 for line in part.splitlines()))
        alignment = dict(
            characters=list("甲，乙。"),
            character_start_times_seconds=[0, 0.2, 0.5, 0.8],
            character_end_times_seconds=[0.2, 0.3, 0.8, 1.0],
        )
        self.assertEqual(aligned_cues(["甲，", "乙。"], alignment, 1)[1]["start"], 0.5)
        self.assertIsNone(aligned_cues(["甲，", "丙。"], alignment, 1))


class VoiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_with_timestamps_protocol(self):
        def reply(req):
            self.assertTrue(req.url.path.endswith("/testvoice/with-timestamps"))
            self.assertEqual(req.headers["xi-api-key"], "test")
            self.assertEqual(json.loads(req.content)["text"], "测试")
            return httpx.Response(
                200,
                json={
                    "audio_base64": base64.b64encode(b"audio").decode(),
                    "alignment": {"characters": ["测", "试"]},
                },
            )

        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, {"TTS_API_KEY": "test", "ELEVENLABS_VOICE_ID": "testvoice"}),
        ):
            path = Path(folder) / "voice.mp3"
            client = httpx.AsyncClient(transport=httpx.MockTransport(reply))
            with patch("workflow.providers.httpx.AsyncClient", return_value=client):
                self.assertEqual(
                    (await providers.speech_with_alignment("测试", path))["characters"], ["测", "试"]
                )
                self.assertEqual(path.read_bytes(), b"audio")

    async def test_fallback_uses_measured_audio_not_character_weights(self):
        async def phrase(text, path):
            samples = int((0.36 if text.startswith("甲") else 0.72) * RATE)
            with wave.open(str(path), "wb") as out:
                out.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
                out.writeframes(
                    array(
                        "h", (int(7000 * math.sin(2 * math.pi * 440 * i / RATE)) for i in range(samples))
                    ).tobytes()
                )

        with tempfile.TemporaryDirectory() as folder:
            scene = dict(id="S01", voice="甲，乙。")
            await soundtrack(
                Path(folder),
                scene,
                ImageFont.truetype(font_path(), 42),
                True,
                phrase,
                AsyncMock(return_value=None),
                True,
            )
            self.assertEqual(scene["timing"], "measured_phrase")
            self.assertAlmostEqual(scene["cues"][1]["start"], 0.36, places=3)
            self.assertAlmostEqual(scene["seconds"], 1.08, places=3)

    async def test_silent_provider_audio_reports_the_failed_stage(self):
        async def silent_response(text, path):
            with wave.open(str(path), "wb") as out:
                out.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
                out.writeframes(bytes(2 * RATE))

        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(ValueError, "纯静音"):
                await soundtrack(
                    Path(folder),
                    {"id": "S01", "voice": "测试。"},
                    ImageFont.truetype(font_path(), 42),
                    True,
                    silent_response,
                    AsyncMock(),
                    False,
                )

    async def test_valid_alignment_is_used_for_muxed_voice(self):
        from workflow.media import inspect_video, render_media

        async def with_times(text, path):
            samples = RATE
            with wave.open(str(path), "wb") as out:
                out.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
                out.writeframes(
                    array(
                        "h", (int(7000 * math.sin(2 * math.pi * 440 * i / RATE)) for i in range(samples))
                    ).tobytes()
                )
            return dict(
                characters=list(text),
                character_start_times_seconds=[0, 0.18, 0.57, 0.81],
                character_end_times_seconds=[0.18, 0.25, 0.81, 1.0],
            )

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            scene = dict(id="S01", voice="甲，乙。")
            no_fallback = AsyncMock(side_effect=AssertionError("valid alignment should not resynthesize"))
            await soundtrack(
                root, scene, ImageFont.truetype(font_path(), 42), True, no_fallback, with_times, True
            )
            self.assertEqual(scene["timing"], "elevenlabs_alignment")
            Image.new("RGB", (1280, 720), "navy").save(root / "S01.png")
            render_media(dict(root=root, scenes=[scene], use_voice=True))
            self.assertIn("00:00:00,570 -->", (root / "subtitles.srt").read_text())
            info = inspect_video(root)
            self.assertEqual({s["codec_type"] for s in info["streams"]}, {"audio", "video", "subtitle"})
            self.assertAlmostEqual(float(info["format"]["duration"]), 1, delta=0.08)
