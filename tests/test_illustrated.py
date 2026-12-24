import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image, ImageFont

from app import app
from workflow.art_direction import ART, direct, resolve_art
from workflow.engine import BASE, workflow_config
from workflow.frames import font_path
from workflow.media import balance_caption
from workflow.motion import IllustratedShot, artwork, full_frame, visible_fields
from workflow.planning import plan
from workflow.timeline import resolve


def example(name):
    return json.loads((BASE / "examples" / (name + ".json")).read_text(encoding="utf8"))


def frame_states(scene, samples):
    shot = IllustratedShot(scene, "复核", font_path())
    return [shot.render(n, next(e for e in reversed(scene["events"]) if e["frame"] <= n)) for n in samples]


class IllustratedWorkflow(unittest.TestCase):
    def test_cached_caption_keeps_punctuation_with_last_word(self):
        face = ImageFont.truetype(font_path(), 42)
        original = "另一份写了“蓝色周转盒已放入教学区二号位”\n。"
        adjusted = balance_caption(original, face)
        self.assertEqual(adjusted.replace("\n", ""), original.replace("\n", ""))
        self.assertIn("\n“蓝色", adjusted)
        self.assertTrue(all(face.getlength(r) <= 860 for r in adjusted.splitlines()))

    def test_assets_and_legacy_paths(self):
        unique = {
            hashlib.sha256(artwork(f"{group}:{index}", "test").tobytes()).digest()
            for group, cells in ART.items()
            for index in range(len(cells))
        }
        self.assertEqual(len(unique), 16)
        base = example("handoff")
        cfg = workflow_config()
        draft = plan(base, [], cfg)
        self.assertEqual(draft["scenes"][3]["direction"]["layout"], "transfer")
        self.assertEqual(draft["scenes"][7]["direction"]["layout"], "evidence")
        self.assertEqual(draft["scenes"][-2]["direction"]["layout"], "quiz")
        for data in (dict(base, video_type="操作演示"), dict(base, visual_style="classic")):
            self.assertFalse(any("direction" in s for s in plan(data, [], cfg)["scenes"]))
        bound = plan(base, [("截图.png", b"image")], cfg)
        self.assertTrue(all(not s.get("direction") for s in bound["scenes"] if s["assets"]))
        cfg.pop("presentation")
        self.assertNotIn("visual_plan", plan(base, [], cfg))

    def test_retime_cuts_and_explicit_art(self):
        cfg = workflow_config()
        data = example("handoff")
        draft = plan(data, [], cfg)
        first = draft["scenes"][1]
        first.update(
            frames=150, cues=[{"start": 0, "text": "今天上午"}, {"start": 1.72, "text": "查看邮件"}]
        )
        resolve_art(first)
        self.assertEqual(first["direction"]["cut_frame"], 43)
        resolve_art(first)
        self.assertEqual(len(first["direction"]["art"]), 2)
        neighbour = draft["scenes"][2]["direction"]
        direct(draft, data, cfg, {"S02": {"art": neighbour["art"][0]["key"]}})
        self.assertEqual(draft["scenes"][2]["direction"], neighbour)
        first["cues"][1]["start"] = 2.8
        direct(draft, data, cfg)
        resolve_art(first)
        self.assertEqual(first["direction"]["cut_frame"], 70)
        direct(draft, data, cfg, {"S02": {"art": "general:3"}})
        resolve_art(first)
        self.assertNotIn("cut_frame", first["direction"])
        self.assertEqual(first["direction"]["art"][0]["key"], "general:3")

    def test_visible_action_is_not_a_held_frame(self):
        for topic, index in [("handoff", 3), ("stockroom", 2)]:
            with self.subTest(topic=topic):
                scene = plan(example(topic), [], workflow_config())["scenes"][index]
                scene.update(frames=100, cues=[{"start": 0, "end": 0.5, "text": scene["voice"]}])
                scene["events"] = resolve(scene)
                frames = frame_states(scene, [0, 47, 92])
                self.assertEqual(len({img.tobytes() for img in frames}), 3)

    def test_quiz_has_two_neutral_options_and_exact_countdown(self):
        scene = plan(example("evidence"), [], workflow_config())["scenes"][5]
        scene.update(
            frames=125,
            pause_start=3,
            cues=[
                {"text": "周五的开课通知", "start": 0.4, "end": 1.2},
                {"text": "周五的本人成功记录", "start": 1.6, "end": 2.6},
            ],
        )
        scene["events"] = resolve(scene)
        self.assertEqual([len(visible_fields(scene, e)) for e in scene["events"]], [0, 1, 2, 2])
        self.assertEqual(scene["events"][-1]["frames"], 50)
        early, late = frame_states(scene, [76, 121])
        self.assertEqual(
            early.crop((50, 250, 1220, 515)).tobytes(), late.crop((50, 250, 1220, 515)).tobytes()
        )
        self.assertNotEqual(
            early.crop((50, 540, 1220, 590)).tobytes(), late.crop((50, 540, 1220, 590)).tobytes()
        )

    def test_full_frame_motion_and_generated_image(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=size=320x180:rate=25",
                    "-t",
                    "0.6",
                    str(root / "source.mp4"),
                ],
                check=True,
            )
            for photos in ([], [Image.new("RGB", (460, 300), "teal")]):
                shot = {
                    "id": "S01",
                    "motion_asset": "source.mp4",
                    "motion_source_frame": 1,
                    "motion_frames": 10,
                    "frames": 24,
                }
                full_frame(root, shot, font_path(), photos, root / "cut.mp4", root / "poster.jpg")
                data = json.loads(
                    subprocess.check_output(
                        ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(root / "cut.mp4")]
                    )
                )["streams"]
                self.assertEqual(len(data), 1)
                self.assertEqual(
                    (data[0]["nb_frames"], data[0]["width"], data[0]["height"]), ("24", 1280, 720)
                )
                with Image.open(root / "poster.jpg") as still:
                    self.assertEqual(still.size, (480, 270))
                    if not photos:
                        self.assertGreater(len(set(still.crop((0, 200, 480, 264)).getdata())), 100)

    def test_web_gallery_silent_render_and_shot_override(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(
                os.environ,
                {
                    "TTS_PROVIDER": "",
                    "TTS_API_URL": "",
                    "OUTPUT_DIR": tmp,
                    "SEEDREAM_API_URL": "",
                    "SEEDANCE_API_URL": "",
                },
            ),
            TestClient(app) as client,
        ):
            self.assertEqual(
                client.get("/example?topic=handoff").json()["title"], example("handoff")["title"]
            )
            self.assertEqual(client.get("/example?topic=../app").status_code, 404)
            data = dict(example("handoff"), steps="现在开始。")
            result = client.post("/generate", data=data)
            self.assertEqual(result.status_code, 200, result.text)
            root = next(Path(tmp).glob("*/course.json")).parent
            self.assertIn("图解分镜", result.text)
            self.assertEqual(
                client.get(f"/jobs/{root.name}/poster/S01").headers["content-type"], "image/jpeg"
            )
            self.assertEqual(client.get(f"/jobs/{root.name}/poster/S99").status_code, 404)
            info = json.loads((root / "qa_report.json").read_text())
            self.assertEqual(info["publication_status"], "短预览")
            self.assertEqual(info["technical"]["expected_frames"], info["technical"]["video_frames"])
            hashes = subprocess.check_output(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    str(root / "video.mp4"),
                    "-map",
                    "0:v",
                    "-f",
                    "framemd5",
                    "-",
                ]
            ).splitlines()
            self.assertGreater(len({r.split(b",")[-1] for r in hashes if not r.startswith(b"#")}), 10)
            route = f"/jobs/{root.name}/edit/S01"
            self.assertIn("替换本镜插画", client.get(route).text)
            self.assertEqual(
                client.post(route, data={"voice": "现在开始。", "art": "../test"}).status_code, 422
            )
            self.assertEqual(
                client.post(route, data={"voice": "现在开始。", "art": "learning:1"}).status_code, 200
            )
            child = next(p for p in Path(tmp).glob("*/course.json") if p.parent != root)
            self.assertEqual(
                json.loads(child.read_text())["scenes"][0]["direction"]["selection"], "learning:1"
            )
            self.assertEqual(
                json.loads((child.parent / "workflow_run.json").read_text())["provider_requests"], {}
            )
            self.assertEqual(
                (child.parent / "subtitles.srt").read_bytes(), (root / "subtitles.srt").read_bytes()
            )
