import base64
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from workflow import providers as api


class Contracts(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        env = patch.dict(os.environ, DEEPSEEK_API_KEY="mock", ARK_API_KEY="mock", TTS_API_KEY="mock")
        env.start()
        self.addCleanup(env.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "result"
        self.requests = []

    def mock(self, *responses):
        def respond(request):
            self.requests.append(request)
            return replies.pop(0)
        replies = list(responses)
        client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        return patch("httpx.AsyncClient", return_value=client)

    async def test_endpoint(self):
        with self.assertRaises(ValueError):
            api.endpoint("http://demo.example.com")
        with self.mock(httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})):
            with patch.dict(os.environ, DEEPSEEK_BASE_URL="https://example.test/v1/chat/completions/"):
                await api.deepseek_generate("试做")
        self.assertEqual(self.requests[0].url.path, "/v1/chat/completions")

    async def test_json_mode(self):
        with self.mock(httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})):
            await api.deepseek_generate("示例")
        data = json.loads(self.requests[0].content)
        self.assertEqual(data["response_format"]["type"], "json_object")
        self.assertEqual(data["thinking"]["type"], "disabled")
        self.assertGreaterEqual(data["max_tokens"], 2048)

    async def test_invalid_rewrite(self):
        for reason, response in [("length", "{}"), ("stop", "  "), ("stop", "[]")]:
            choice = dict(finish_reason=reason, message=dict(content=response))
            with self.mock(httpx.Response(200, json={"choices": [choice]})), self.assertRaises(ValueError):
                await api.deepseek_generate("示例")

    def test_safe_error(self):
        request = httpx.Request("GET", "https://example.test/?token=secret")
        error = httpx.HTTPStatusError("secret", request=request, response=httpx.Response(429))
        self.assertIn("限流", api.explain(error))
        self.assertNotIn("secret", api.explain(error))

    async def test_stay_on_script_failure(self):
        from workflow.engine import BASE, workflow_config, storyboard
        data = json.loads((BASE / "examples/evidence.json").read_text())
        data["rewrite"] = True
        ctx = dict(data=data, root=self.file.parent, config=workflow_config(), base_files=[],
                   warnings=[], overrides={}, frozen={})
        with self.mock(httpx.Response(401)):
            await storyboard(ctx)
        self.assertIn("401", ctx["warnings"][0])
        self.assertEqual(ctx["scenes"][0]["voice"], "你报的是哪一场？")

    def test_facts(self):
        from workflow.engine import preserves_evidence
        for bad in ["下周三", "本周三 123", "本周三失败", "本周三“确定”"]:
            self.assertFalse(preserves_evidence("本周三", bad))
        self.assertTrue(preserves_evidence("本周三", "请在本周三办理"))

    def test_ark_defaults(self):
        with patch.dict(os.environ, SEEDREAM_API_URL="https://ark.cn-beijing.volces.com/api/v3",
                        SEEDREAM_API_KEY="", SEEDANCE_API_KEY="override"):
            self.assertEqual(api.ark_settings("image")[2], "mock")
            self.assertTrue(api.ark_settings("image")[0].endswith("/images/generations"))
            self.assertEqual(api.ark_settings("video")[2], "override")

    def test_dimensions(self):
        for size, valid in [("512x512", False), ("2K", True), ("3840×2160", True), ("50000x20", False)]:
            with patch.dict(os.environ, SEEDREAM_SIZE=size):
                if valid:
                    self.assertIn(api.image_size("doubao-seedream-5-5-test"), ("2K", "3840x2160"))
                else:
                    with self.assertRaises(ValueError):
                        api.image_size("doubao-seedream-5-5-test")

    async def image(self, *replies):
        with self.mock(*replies), patch.dict(os.environ, SEEDREAM_MODEL="test",
                                            SEEDREAM_API_URL="https://example.test/images"):
            return await api.image_generate("情境图", self.file, journal=self.file.with_suffix(".json"))

    async def test_item_failure(self):
        with self.assertRaisesRegex(ValueError, "生成错误"):
            await self.image(httpx.Response(200, json={"data": [{"error": {"message": "secret"}}]}))
        self.assertNotIn("secret", self.file.with_suffix(".json").read_text())

    async def test_inline_image(self):
        with patch.dict(os.environ, SEEDREAM_RESPONSE_FORMAT="b64_json"):
            await self.image(httpx.Response(200, json={"data": [{"b64_json": "eA=="}]}))
        self.assertEqual(self.file.read_bytes(), b"x")
        self.assertEqual(len(self.requests), 1)
        with self.assertRaises(ValueError):
            api.decode_payload("YWJj", 2)

    def test_signed_url(self):
        for url in ("file:///path", "https://127.0.0.1/x", "https://[::1]/", "https://u:p@cdn.test"):
            with self.assertRaises(ValueError):
                api.download_url(url)
        cdn = "https://cdn.test/path?sig=abc%2B"
        self.assertEqual(api.download_url(cdn), cdn)

    async def test_expired_image(self):
        self.file.with_suffix(".json").write_text(json.dumps({"received_at": 1, "result_url": "https://cdn.test/a"}))
        with self.assertRaisesRegex(ValueError, "24"):
            await self.image()
        self.assertFalse(self.requests)

    async def test_no_duplicate_inline(self):
        await self.image(httpx.Response(200, json={"data": [{"b64_json": "eA=="}]}))
        with self.assertRaisesRegex(ValueError, "已结束"):
            await self.image()
        self.assertEqual(len(self.requests), 1)

    def test_video_limits(self):
        from workflow.generated import video_parameters
        name = "doubao-seedance-2-5-test"
        with patch.dict(os.environ, SEEDANCE_FIRST_FRAME_RATIO="16:9"):
            self.assertEqual(video_parameters(name, 4, True)["ratio"], "adaptive")
            self.assertEqual(video_parameters(name, 4, False)["ratio"], "16:9")
        with self.assertRaises(ValueError):
            video_parameters(name, 3, False)

    def test_first_frame(self):
        from workflow.generated import first_frame_data
        from PIL import Image
        Image.new("RGB", (299, 480)).save(self.file, "PNG")
        with self.assertRaises(ValueError):
            first_frame_data(self.file)
        Image.new("RGB", (640, 360)).save(self.file, "JPEG")
        self.assertTrue(first_frame_data(self.file).startswith("data:image/jpeg;base64,"))

    def test_single_soundtrack(self):
        from workflow.generated import video_parameters
        self.assertFalse(video_parameters("doubao-seedance-2-5-test", 4, False)["generate_audio"])
        self.assertNotIn("generate_audio", video_parameters("custom", 4, False))

    def test_wait_budget(self):
        from workflow.generated import wait_budget
        for value in ("-1", "not a number", "86401"):
            with patch.dict(os.environ, VIDEO_WAIT_SECONDS=value), self.assertRaises(ValueError):
                wait_budget()
        with patch.dict(os.environ, VIDEO_WAIT_SECONDS="0"):
            self.assertEqual(wait_budget(), 0)

    async def shot(self, *replies, wait="0"):
        from workflow.generated import scene_asset
        scene = dict(id="S01", media_plan=dict(kind="text_video", prompt="交接", seconds=4))
        root = self.file.parent
        with self.mock(*replies), patch.dict(os.environ, SEEDANCE_MODEL="doubao-seedance-2-5-test",
                                            SEEDANCE_API_URL="https://example.test/tasks",
                                            VIDEO_WAIT_SECONDS=wait):
            await scene_asset(dict(root=root, cache=root, overrides={}, reuse={}), scene, {})
        return scene["generated_media"]

    async def test_query_permission(self):
        record = await self.shot(httpx.Response(200, json={"id": "ok"}), httpx.Response(403), wait="30")
        self.assertIn("权限", record["reason"])
        self.assertFalse(json.loads(self.requests[0].content)["generate_audio"])
        self.assertEqual(record["task_id"], "ok")

    async def test_limit(self):
        record = await self.shot(httpx.Response(200, json={"id": "ok"}),
                                 httpx.Response(429, headers={"Retry-After": "60"}), wait="5")
        self.assertEqual(len(self.requests), 2)
        self.assertIn("已保存", record["reason"])

    async def test_invalid_success(self):
        record = await self.shot(httpx.Response(200, json={"id": "ok"}),
                                 httpx.Response(200, json={"status": "succeeded", "content": None}))
        self.assertIn("缺少视频地址", record["reason"])
        again = await self.shot(httpx.Response(200, json={"id": "wrong", "status": "running"}))
        self.assertIn("格式无效", again["reason"])
        self.assertEqual([r.method for r in self.requests], ["POST", "GET", "GET"])

    def test_usage(self):
        from workflow.generated import reported_usage
        self.assertEqual(reported_usage({"usage": {"total_tokens": 123, "secret": "x", "generated_images": -2}}),
                         {"total_tokens": 123})

    def test_eleven_region(self):
        with patch.dict(os.environ, TTS_PROVIDER="azure", TTS_API_URL="https://api.eu.residency.elevenlabs.io"):
            self.assertEqual(api.voice_service(), "elevenlabs")
            url, _, body = api.elevenlabs_request("测试")
            self.assertTrue(url.startswith("https://api.eu.residency.elevenlabs.io/v1/"))
            self.assertNotIn("language_code", body)

    async def test_no_extra_request_for_invalid_voice(self):
        with self.mock(httpx.Response(404)), self.assertRaises(httpx.HTTPStatusError):
            await api.speech_with_alignment("试音", self.file)
        with self.mock(httpx.Response(200, json={})), self.assertRaises(ValueError):
            await api.speech_with_alignment("试音", self.file)
        self.assertFalse(self.file.exists())

    async def test_keep_misaligned_recording(self):
        from workflow.media import soundtrack, RATE
        from workflow.frames import font_path
        from PIL import ImageFont
        async def aligned(text, path):
            path.write_bytes(b"recording")
            return None
        scene = dict(id="S01", voice="甲，乙。")
        with patch("workflow.media.pcm", return_value=b"xx" * RATE):
            await soundtrack(self.file.parent, scene, ImageFont.truetype(font_path(), 42),
                             True, None, aligned, True)
        self.assertEqual(scene["timing"], "estimated_alignment")
        self.assertEqual(scene["cues"][-1]["end"], 1)

    async def test_azure(self):
        with patch.dict(os.environ, TTS_PROVIDER="azure", TTS_VOICE="en-US-AvaNeural",
                        TTS_API_URL="https://eastasia.tts.speech.microsoft.com"):
            with self.mock(httpx.Response(200, content=b"mp3")):
                await api.speech_generate("A & B < C\x01", self.file)
        req = self.requests[0]
        self.assertEqual(req.url.path, "/cognitiveservices/v1")
        self.assertIn(b'en-US', req.content)
        self.assertIn(b'A &amp; B &lt; C', req.content)
        self.assertNotIn(b"\x01", req.content)

    async def test_voice_html(self):
        with patch.dict(os.environ, TTS_PROVIDER="custom", TTS_API_URL="https://example.test/tts"):
            with self.mock(httpx.Response(200, text="<html>")):
                with self.assertRaisesRegex(ValueError, "有效音频"):
                    await api.speech_generate("试音", self.file)
        self.assertFalse(self.file.exists())

    def test_alias(self):
        from workflow.media import spoken_text
        self.assertEqual(spoken_text("ABC AB", {"ABC": "AB", "AB": "读音"}), "AB 读音")

    def test_bad_speed(self):
        from workflow.local_voice import speed
        for value in ("nan", "0", "fast"):
            with patch.dict(os.environ, LOCAL_TTS_SPEED=value), self.assertRaises(ValueError):
                speed()

    def test_voice_wheels(self):
        from workflow.engine import BASE
        lock = (BASE / "tools/windows-requirements.lock").read_text()
        for name in ("numpy", "sherpa-onnx", "sherpa-onnx-core"):
            self.assertRegex(lock, name + r"==[0-9.]+ --hash=sha256:[a-f0-9]{64}")

    def test_model_allowlist(self):
        import tarfile
        from tools.build_windows import install_voice
        with tarfile.open(self.file, "w:bz2"):
            pass
        with self.assertRaisesRegex(ValueError, "Missing voice files"):
            install_voice(self.file.parent, self.file)

    def test_reassemble(self):
        from launch import prepare_voice
        import hashlib
        root = self.file.parent
        (root / "model.sha256").write_text(hashlib.sha256(b"ab").hexdigest())
        (root / "model.part000").write_bytes(b"a")
        with self.assertRaises(ValueError):
            prepare_voice(root)
        self.assertFalse((root / "model.tmp").exists())
        (root / "model.part001").write_bytes(b"b")
        prepare_voice(root)
        self.assertEqual((root / "model.onnx").read_bytes(), b"ab")

    def test_missing_local_files(self):
        from workflow.local_voice import local_ready, model_dir
        with patch.dict(os.environ, LOCAL_TTS_DIR=str(self.file.parent)):
            self.assertFalse(local_ready())
            with self.assertRaises(ValueError):
                model_dir()

    def test_voice_selection(self):
        with patch("workflow.local_voice.local_ready", return_value=True):
            with patch.dict(os.environ, TTS_API_URL=""):
                self.assertEqual(api.select_voice(), "local")
            with patch.dict(os.environ, TTS_API_URL="https://api.elevenlabs.io/v1"):
                self.assertEqual(api.select_voice(), "elevenlabs")
                self.assertEqual(api.select_voice("local", short=True), "local")
                self.assertIsNone(api.select_voice("silent"))
                self.assertIsNone(api.select_voice(short=True))

    async def test_estimate_local(self):
        from app import EstimateInput, estimate_course
        form = EstimateInput(audience="新人", problem="交接", steps="交接。", duration="1-2分钟",
                             video_type="经验分享", narrator="local")
        with patch("workflow.local_voice.local_ready", return_value=True):
            self.assertEqual((await estimate_course(form))["narrator"], "local")

    def test_reading_hold(self):
        from workflow.media import finish_beat, write_wave
        root = self.file.parent
        scene = dict(id="S01", role="带回工作")
        write_wave(root, scene, b"", 1)
        finish_beat(root, scene, True)
        self.assertEqual(scene["seconds"], 1.96)
        scene["hold_seconds"] = 2
        finish_beat(root, scene, False)
        self.assertEqual(scene["seconds"], 1.96)

    def test_answer_only_after_hold(self):
        from workflow.timeline import plan_events
        scenes = [dict(step=x, voice=x) for x in ("自测：“一”和“二”？", "答案是“二”。")]
        plan_events(scenes, 2)
        self.assertNotIn("answer_option", scenes[0])
        self.assertEqual(scenes[1]["answer_option"], "B")
        scenes[1]["voice"] = "答案是“三”。"
        plan_events(scenes, 2)
        self.assertNotIn("answer_option", scenes[1])

    def test_caption_hold(self):
        from workflow.media import check_cues
        scene = dict(id="S01", role="作答", seconds=3, pause_start=1, cues=[dict(start=0, end=.9, text="选哪项")])
        check_cues(scene)
        self.assertEqual(scene["cues"][0]["end"], 1)
        scene["cues"][0]["end"] = 1.4
        with self.assertRaises(ValueError):
            check_cues(scene)

    def test_ass(self):
        from workflow.delivery import ass_time, ass_line
        self.assertEqual(ass_time(59.999), "0:01:00.00")
        line = ass_line(1, 2, "{\\pos(1,2)}甲\n乙")
        self.assertNotIn(r"\pos", line)
        self.assertIn(r"甲\N乙", line)

    def test_invalid_video(self):
        from workflow.delivery import verify_copy
        with patch("workflow.delivery.command", return_value=b'{"streams": []}'):
            with self.assertRaises(ValueError):
                verify_copy(self.file.parent, "file.mp4", 20)

    def test_render_version(self):
        from workflow.reuse import renderer_signature
        self.assertGreaterEqual(len(set(renderer_signature())), 6)

    def test_chapters(self):
        from workflow.delivery import chapters
        scenes = [dict(step_id=k, step=step, id=str(i), start_seconds=i*2.4, seconds=2.4)
                  for i, (k, step) in enumerate([(1, "开场"), (2, "练习：选谁"), (2, "练习：选谁"), (3, "反馈")])]
        table = chapters(self.file.parent, scenes)
        self.assertEqual([c["start_ms"] for c in table], [0, 2400, 7200])
        self.assertEqual(table[-1]["end_ms"], 9600)

    def test_public_zip_whitelist(self):
        from zipfile import ZipFile
        from workflow.delivery import package
        root = self.file.parent
        for name in ("screening.mp4", "cover.jpg", "subtitles.srt", ".env", "request.json", "source.png"):
            (root / name).write_bytes(b"test")
        with patch("workflow.delivery.command"):
            package(root)
        with ZipFile(root / "delivery.zip") as archive:
            self.assertEqual(set(archive.namelist()), {"cover.jpg", "subtitles.srt", "screening.mp4"})

    def test_current_shot(self):
        from workflow.engine import progress
        state = self.file.parent / "job-state.json"
        state.touch()
        progress(dict(root=self.file.parent, scenes=[1, 2]), "合成", 2, {"id": "S02"})
        self.assertEqual(json.loads(state.read_text())["total"], 2)

    def test_recover_when_one_job_broken(self):
        from workflow.jobs import JobQueue
        root = self.file.parent
        for key, value in [("one", "broken"), ("two", '{"status":"queued"}')]:
            (root / key).mkdir()
            (root / key / "job-state.json").write_text(value)
        queue = JobQueue()
        with patch.object(queue, "start") as start:
            queue.recover(root)
            start.assert_called_once_with(root / "two")

    def test_wrap_quoted_option(self):
        from workflow.frames import font_path
        from workflow.media import balance_caption
        from PIL import ImageFont
        source = "手上有“周五的开课通知”和“周五的本人成\n功记录”，"
        text = balance_caption(source, ImageFont.truetype(font_path(), 42))
        self.assertIn("“周五的本人成功记录”", text)
        self.assertIn("“周五的开课通知”", text)
        self.assertEqual(text.replace("\n", ""), source.replace("\n", ""))

    def test_diagnostics_no_network(self):
        with patch.dict(os.environ, SEEDREAM_API_URL="https://example.test", SEEDREAM_MODEL="test",
                        SEEDREAM_API_KEY="supersecret", VIDEO_WAIT_SECONDS="bad",
                        SEEDANCE_API_URL="https://example.test", SEEDANCE_MODEL="test"):
            with patch("httpx.AsyncClient", side_effect=AssertionError):
                checks = api.service_checks()
        self.assertEqual(checks["Seedream"], "配置齐全")
        self.assertIn("核对", checks["Seedance"])
        self.assertNotIn("supersecret", str(checks))

    async def test_offline_retry(self):
        from app import rebuild
        root = self.file.parent
        original = dict(data=dict(rewrite=True, narrator="auto", media_mode="auto"),
                        assets=[], base_count=0, config={})
        request = root / "request.json"
        request.write_text(json.dumps(original))
        with patch("app.local_ready", return_value=True), patch("app.create_project") as create, patch("app.result_page"):
            await rebuild(root, {}, offline=True)
        data = create.await_args.args[0]
        self.assertEqual((data["rewrite"], data["media_mode"], data["narrator"]), (False, "existing", "local"))
        self.assertEqual(json.loads(request.read_text()), original)

    async def test_first_voice_demo_is_local(self):
        from app import demo
        with patch("app.prepare_project") as prepare, patch("app.enqueue"):
            await demo(narrated=True)
        data = prepare.call_args.args[0]
        self.assertFalse(data["rewrite"])
        self.assertEqual((data["media_mode"], data["narrator"]), ("existing", "local"))

    def test_review_cells(self):
        from workflow.engine import spreadsheet_text
        self.assertEqual(spreadsheet_text("  =1+1"), "'  =1+1")
        self.assertEqual(spreadsheet_text("开场"), "开场")

    def test_spoken_task(self):
        from workflow.timeline import visual_fields
        self.assertEqual(visual_fields("首先要“核对发送记录”，")[0]["label"], "待办")
