import asyncio
import json
import os
import subprocess
import tempfile
import unittest
from io import BytesIO, StringIO
from pathlib import Path
from unittest.mock import patch

import httpx
from dotenv import dotenv_values
from fastapi.testclient import TestClient
from PIL import Image

from app import app
from workflow.engine import BASE, workflow_config
from workflow.frames import event_frame, font_path
from workflow.generated import scene_asset
from workflow.jobs import JobQueue
from workflow.planning import plan
from workflow.providers import provider_counts


def sample(name):
    return json.loads((BASE / "examples" / (name + ".json")).read_text())


class MediaPlans(unittest.TestCase):
    def test_zero_cost_estimates_and_evidence_protection(self):
        with TestClient(app) as client:
            cases = [
                (sample("handoff"), {"S02": "image", "S04": "image_video"}),
                (sample("stockroom"), {"S03": "text_video"}),
                (sample("evidence"), {}),
                (dict(sample("handoff"), media_mode="existing"), {}),
                (dict(sample("handoff"), video_type="操作演示"), {}),
                (dict(sample("handoff"), steps="递给同事。"), {}),
            ]
            for data, expected in cases:
                with self.subTest(name=data["title"], mode=data.get("media_mode")):
                    res = client.post("/estimate", json=data)
                    self.assertEqual(res.status_code, 200, res.text)
                    estimate = res.json()["media_estimate"]
                    picked = {s["scene"]: s["kind"] for s in estimate["scenes"] if s["kind"] != "card"}
                    self.assertEqual(picked, expected)
                    for p in estimate["scenes"]:
                        self.assertNotIn("预约确认邮件", p.get("prompt", ""))
        config = workflow_config()
        del config["generated_media"]
        self.assertNotIn("media_estimate", plan(sample("handoff"), [], config))

    def test_field_sequence_survives_background_at_both_aspects(self):
        scene = plan(sample("handoff"), [], workflow_config())["scenes"][7]
        fields = scene["fields"]
        self.assertEqual(len(fields), 3)
        scene["cues"] = []
        events = [{"kind": "context"}] + [dict(kind="field", active=i) for i in range(3)]
        for size in ((1200, 320), (320, 1200)):
            pics = [Image.new("RGB", size, "#527363")]
            frames = [event_frame(scene, e, pics, "交接", font_path()) for e in events]
            self.assertEqual(len({f.tobytes() for f in frames}), 4)
            self.assertEqual(len({f.crop((876, 210, 1223, 485)).tobytes() for f in frames}), 1)
            self.assertEqual(len({f.crop((56, 196, 850, 554)).tobytes() for f in frames}), 4)


class RemoteTasks(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.clip = self.base / "fixture.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=160x90:rate=25",
                "-t",
                "0.6",
                "-c:v",
                "libx264",
                str(self.clip),
            ],
            check=True,
        )
        self.env = patch.dict(
            os.environ,
            dict(
                SEEDANCE_API_KEY="fake",
                SEEDANCE_MODEL="fake",
                SEEDANCE_API_URL="https://fixture.invalid/tasks",
                VIDEO_WAIT_SECONDS="0",
                MEDIA_PROVIDER_MODE="fixture",
            ),
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        self.factory = httpx.AsyncClient
        self.counts = {}
        token = provider_counts.set(self.counts)
        self.addCleanup(provider_counts.reset, token)

    async def run_shot(self, root_name, respond, library=None, kind="text_video"):
        root = self.base / root_name
        root.mkdir(exist_ok=True)
        ctx = dict(root=root, cache=self.base / "cache", overrides={}, reuse={})
        scene = dict(
            id="S02",
            media_plan=dict(kind=kind, prompt="安全描述", seconds=4, reference="S01" if library else None),
        )

        def client(**kwargs):
            return self.factory(transport=httpx.MockTransport(respond), **kwargs)

        with patch("workflow.generated.httpx.AsyncClient", side_effect=client):
            await scene_asset(ctx, scene, library or {})
        return scene["generated_media"]

    async def test_ark_template_with_shared_key_and_both_video_modes(self):
        template = (BASE / ".env.example").read_text(encoding="utf8")
        settings = dotenv_values(stream=StringIO(template))
        for name in ("ARK_API_KEY", "SEEDREAM_API_KEY", "SEEDANCE_API_KEY"):
            self.assertEqual(settings[name], "")
        settings = dotenv_values(
            stream=StringIO(template.replace("ARK_API_KEY=\n", "ARK_API_KEY=test-only\n"))
        )
        base = "https://ark.cn-beijing.volces.com/api/v3"
        images = base + "/images/generations"
        tasks = base + "/contents/generations/tasks"
        frame = BytesIO()
        Image.new("RGB", (640, 360)).save(frame, "PNG")

        def respond(req):
            url = str(req.url)
            if url.startswith("https://cdn.invalid/"):
                self.assertNotIn("authorization", req.headers)
                return httpx.Response(
                    200, content=frame.getvalue() if url.endswith(".png") else self.clip.read_bytes()
                )
            self.assertEqual(req.headers["authorization"], "Bearer test-only")
            if req.method == "GET":
                self.assertEqual(url, tasks + "/test-task")
                return httpx.Response(
                    200, json={"status": "succeeded", "content": {"video_url": "https://cdn.invalid/clip"}}
                )
            body = json.loads(req.content)
            if url == images:
                self.assertEqual(body["model"], "doubao-seedream-5-5-261028")
                self.assertEqual((body["size"], body["response_format"]), ("2816x1584", "url"))
                return httpx.Response(200, json={"data": [{"url": "https://cdn.invalid/frame.png"}]})
            self.assertEqual(url, tasks)
            self.assertEqual(body["model"], "doubao-seedance-2-5-260628")
            self.assertEqual((body["ratio"], body["duration"]), (expected_ratio, 4))
            if expected_ratio == "adaptive":
                ref = body["content"][1]
                self.assertEqual(ref["role"], "first_frame")
                self.assertTrue(ref["image_url"]["url"].startswith("data:image/png;base64,"))
            else:
                self.assertEqual(len(body["content"]), 1)
            return httpx.Response(200, json={"id": "test-task"})

        def client(**kwargs):
            return self.factory(transport=httpx.MockTransport(respond), **kwargs)

        ctx = dict(root=self.base, cache=self.base / "cache", overrides={}, reuse={})
        library = {}
        with (
            patch.dict(os.environ, settings),
            patch("workflow.generated.httpx.AsyncClient", side_effect=client),
        ):
            for topic, expected_ratio in (("handoff", "adaptive"), ("stockroom", "16:9")):
                for scene in plan(sample(topic), [], workflow_config())["scenes"]:
                    await scene_asset(ctx, scene, library)
                    if "motion_asset" in scene:
                        self.assertEqual(scene["generated_media"]["parameters"]["ratio"], expected_ratio)
        self.assertEqual(self.counts["image"], 1)
        self.assertEqual(self.counts["video_create"], 2)
        self.assertEqual(ctx["reuse"]["video_generated"], 2)

    async def test_ambiguous_submission_is_not_billed_again(self):
        def lost(req):
            raise httpx.ReadTimeout("lost ack", request=req)

        one = await self.run_shot("first", lost)
        two = await self.run_shot("retry", lost)
        self.assertIn("待核对", one["reason"])
        self.assertIn("待核对", two["reason"])
        self.assertEqual(self.counts, {"video_create": 1})

    async def test_pending_id_survives_restart_and_expired_download(self):
        urls = []

        def respond(req):
            urls.append((req.method, req.url.path))
            if req.method == "POST":
                body = json.loads(req.content)
                self.assertEqual(len(body["content"]), 1)
                return httpx.Response(200, json={"id": "first-id"})
            if req.url.path == "/tasks/first-id":
                job = (
                    {"status": "running"}
                    if len(urls) == 2
                    else {"status": "succeeded", "content": {"video_url": "https://cdn.invalid/clip"}}
                )
                return httpx.Response(200, json=job)
            return (
                httpx.Response(403)
                if len(urls) == 4
                else httpx.Response(200, content=self.clip.read_bytes())
            )

        pending = await self.run_shot("first", respond)
        self.assertEqual(pending["task_id"], "first-id")
        retry = await self.run_shot("retry", respond)
        self.assertEqual(retry["status"], "已降级")
        done = await self.run_shot("restart", respond)
        reused = await self.run_shot("other", respond)
        self.assertEqual(done["status"], "已生成")
        self.assertEqual(reused["status"], "已复用")
        self.assertEqual(done["original_sha256"], reused["original_sha256"])
        self.assertEqual(self.counts, dict(video_create=1, video_query=3, video_download=2))

    async def test_known_failure_and_invalid_media_are_traceable(self):
        def respond(req):
            if req.method == "POST":
                return httpx.Response(200, json={"id": "bad"})
            if req.url.path.endswith("/bad"):
                return httpx.Response(
                    200,
                    json={"status": "succeeded", "content": {"video_url": "https://cdn.invalid/output"}},
                )
            return httpx.Response(200, content=b"not a video")

        out = await self.run_shot("broken", respond)
        self.assertEqual(out["status"], "已降级")
        self.assertEqual(out["task_id"], "bad")
        self.assertNotIn("file", out)
        self.assertFalse((self.base / "broken" / "S02-motion.mp4").exists())

    async def test_shared_jobs_create_only_one_remote_clip(self):
        def respond(req):
            if req.method == "POST":
                return httpx.Response(200, json={"id": "shared"})
            if req.url.path == "/tasks/shared":
                return httpx.Response(
                    200,
                    json={"status": "succeeded", "content": {"video_url": "https://cdn.invalid/output"}},
                )
            return httpx.Response(200, content=self.clip.read_bytes())

        # Install the transport once across both concurrent calls.
        def client(**kwargs):
            return self.factory(transport=httpx.MockTransport(respond), **kwargs)

        async def caller(name):
            root = self.base / name
            root.mkdir()
            scene = dict(id="S02", media_plan=dict(kind="text_video", prompt="安全描述", seconds=4))
            await scene_asset(dict(root=root, cache=self.base / "cache", overrides={}, reuse={}), scene, {})
            return scene["generated_media"]["status"]

        with patch("workflow.generated.httpx.AsyncClient", side_effect=client):
            self.assertEqual(
                sorted(await asyncio.gather(caller("a"), caller("b"))), sorted(["已生成", "已复用"])
            )
        self.assertEqual(self.counts["video_create"], 1)

    async def test_queue_recovers_interrupted_project_once(self):
        root = self.base / "saved"
        root.mkdir()
        (root / "job-state.json").write_text('{"status":"running","stage":"画面处理"}')
        queue = JobQueue()
        with patch("workflow.jobs.execute_project") as execute:
            queue.recover(self.base)
            queue.recover(self.base)
            await asyncio.gather(*queue.tasks.values())
            execute.assert_awaited_once_with(root)
        self.assertEqual(json.loads((root / "job-state.json").read_text())["status"], "done")


class ImageRecovery(unittest.IsolatedAsyncioTestCase):
    async def test_download_retry_keeps_image_receipt(self):
        from workflow.providers import image_generate

        calls = []

        def reply(req):
            calls.append(req.method)
            if req.method == "POST":
                return httpx.Response(200, json={"data": [{"url": "https://cdn.invalid/receipt"}]})
            return httpx.Response(503 if len(calls) == 2 else 200, content=b"image-bytes")

        factory = httpx.AsyncClient
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(
                os.environ,
                dict(
                    SEEDREAM_API_URL="https://example.invalid/images",
                    SEEDREAM_API_KEY="test",
                    SEEDREAM_MODEL="test",
                ),
            ),
            patch(
                "workflow.providers.httpx.AsyncClient",
                side_effect=lambda **kw: factory(transport=httpx.MockTransport(reply), **kw),
            ),
        ):
            root = Path(tmp)
            with self.assertRaises(httpx.HTTPStatusError):
                await image_generate("描述", root / "a", journal=root / "receipt")
            await image_generate("描述", root / "a", journal=root / "receipt")
            self.assertEqual(calls, ["POST", "GET", "GET"])
            self.assertEqual((root / "a").read_bytes(), b"image-bytes")


class MotionEncoding(unittest.TestCase):
    def test_actual_source_frames_and_voice_length_survive_composition(self):
        import hashlib
        from workflow.media import encode_scene
        from workflow.generated import video_info, MediaUnavailable

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            Image.new("RGB", (1280, 720), "white").save(root / "S01.png")

            def ffmpeg(args):
                return subprocess.run(
                    ["ffmpeg", "-v", "error", "-y", *args], cwd=root, check=True, capture_output=True
                ).stdout

            ffmpeg(["-loop", "1", "-i", "S01.png", "-t", "0.6", "-c:v", "libx264", "still.mp4"])
            with self.assertRaises(MediaUnavailable):
                video_info(root / "still.mp4")
            ffmpeg(
                [
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=size=160x90:rate=25",
                    "-t",
                    "2",
                    "-c:v",
                    "libx264",
                    "src.mp4",
                ]
            )
            scene = dict(
                id="S01",
                motion_asset="src.mp4",
                motion_source_frame=5,
                motion_frames=20,
                frames=35,
                seconds=1.4,
            )
            encode_scene(root, scene, root / "cut.mp4")
            info = json.loads(
                subprocess.check_output(
                    ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(root / "cut.mp4")]
                )
            )
            self.assertEqual([s["codec_type"] for s in info["streams"]], ["video"])
            self.assertEqual(info["streams"][0]["nb_frames"], "35")

            def sample(file, frame, crop=""):
                return ffmpeg(
                    [
                        "-i",
                        file,
                        "-vf",
                        f"select=eq(n\\,{frame})," + crop + "scale=32:18",
                        "-frames:v",
                        "1",
                        "-pix_fmt",
                        "gray",
                        "-f",
                        "rawvideo",
                        "-",
                    ]
                )

            samples = [sample("cut.mp4", i, "crop=710:400:285:177,") for i in (0, 10, 19, 34)]
            for i, frame in enumerate((5, 15, 24)):
                src = sample("src.mp4", frame)
                self.assertLess(sum(abs(x - y) for x, y in zip(samples[i], src)) / len(src), 5)
            self.assertEqual(len({hashlib.sha256(s).digest() for s in samples[:3]}), 3)
            self.assertLess(sum(abs(x - y) for x, y in zip(samples[2], samples[3])) / len(samples[2]), 1)


class ConfigurationAndRecovery(unittest.TestCase):
    def test_deployer_can_select_default_and_add_visual_vocabulary(self):
        config = workflow_config()
        cfg = config["generated_media"]
        cfg["default_mode"] = "existing"
        data = dict(sample("stockroom"), media_mode="default")
        self.assertEqual(plan(data, [], config)["media_estimate"]["videos"], 0)
        data["media_mode"] = "text_video"
        data["steps"] = data["steps"].replace("放到货架上", "送往教学柜")
        cfg["extra_actions"] = [
            dict(
                name="移送",
                keywords=["送往教学柜"],
                setting="无字教学柜前一份练习材料",
                movement="工作人员将材料移到教学柜内",
            )
        ]
        picked = next(
            s for s in plan(data, [], config)["media_estimate"]["scenes"] if s["kind"] == "text_video"
        )
        self.assertIn("将材料移到教学柜内", picked["prompt"])

    def test_resume_does_not_write_through_previous_hardlink(self):
        from workflow.cache import copy_file

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a, b, dest = (root / name for name in ("first", "second", "output"))
            a.write_bytes(b"first")
            b.write_bytes(b"second")
            copy_file(a, dest)
            copy_file(a, dest)
            copy_file(b, dest)
            self.assertEqual(a.read_bytes(), b"first")
            self.assertEqual(dest.read_bytes(), b"second")
