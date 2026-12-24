"""Generate selected scene assets and resume an accepted video task by its provider ID."""

import asyncio
import base64
import hashlib
import json
import os
import re
import shutil
import time
import uuid
from urllib.parse import quote

import httpx

from . import providers
from .cache import digest, entry
from .frames import load_image
from .media import command


def write_json(path, data):
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    tmp.replace(path)


def read_json(path):
    return json.loads(path.read_text(encoding="utf8"))


def fingerprint(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def reported_usage(body):
    usage = body.get("usage", {})
    allowed = ("completion_tokens", "total_tokens", "generated_images", "output_tokens")
    if not isinstance(usage, dict):
        return {}
    return {k: usage[k] for k in allowed if type(usage.get(k)) is int and usage[k] >= 0}


def video_info(path):
    info = json.loads(
        command(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height:format=duration",
                "-of",
                "json",
                path.name,
            ],
            path.parent,
        )
    )
    if not info["streams"]:
        raise ValueError("短片缺少画面轨道")
    seconds = float(info["format"]["duration"])
    size = info["streams"][0]
    if not 0.4 <= seconds <= 120 or not 0 < size["width"] * size["height"] <= 33_177_600:
        raise ValueError("视频时长或尺寸不适合短课")
    # Decode to the end. Coarse luma samples distinguish a freeze from usable motion
    # and locate an active interval when the provider returns a longer take.
    raw = command(
        [
            "ffmpeg",
            "-v",
            "error",
            "-xerror",
            "-i",
            path.name,
            "-map",
            "0:v:0",
            "-an",
            "-vf",
            "fps=5,scale=48:27",
            "-pix_fmt",
            "gray",
            "-f",
            "rawvideo",
            "-",
        ],
        path.parent,
    )
    step = 48 * 27
    frames = [raw[i : i + step] for i in range(0, len(raw), step)]
    motion = [round(sum(abs(x - y) for x, y in zip(a, b)) / step, 3) for a, b in zip(frames, frames[1:])]
    if max(motion, default=0) < 0.35:
        raise MediaUnavailable("源片抽帧未检测到明显运动")
    return dict(seconds=seconds, motion_samples=motion, **size)


class MediaUnavailable(ValueError):
    """A reviewable fallback, including a provider job that is still recoverable."""


async def fetch_clip(client, url, path):
    providers.count_call("video_download")
    async with client.stream("GET", providers.download_url(url)) as result:
        result.raise_for_status()
        size = 0
        with path.open("wb") as out:
            async for part in result.aiter_bytes():
                size += len(part)
                if size > 96 * 1024 * 1024:
                    raise MediaUnavailable("短片超过 96 MB")
                out.write(part)
    return await asyncio.to_thread(video_info, path)


def video_settings():
    return providers.ark_settings("video")


def backoff(response, delay):
    hint = response.headers.get("Retry-After", "").strip()
    return max(delay, int(hint)) if hint.isdigit() and len(hint) <= 8 else delay


async def sleep_or_cancel(root, delay):
    until = time.monotonic() + delay
    while (remaining := until - time.monotonic()) > 0:
        if (root / "cancel-media").exists():
            return
        await asyncio.sleep(min(0.5, remaining))


def wait_budget():
    try:
        seconds = int(os.getenv("VIDEO_WAIT_SECONDS", "300"))
    except ValueError:
        seconds = -1
    if not 0 <= seconds <= 86400:
        raise MediaUnavailable("VIDEO_WAIT_SECONDS 需为 0 到 86400 的整数，0 只查询一次")
    return seconds


def video_parameters(model, seconds, first_frame):
    family = model.startswith("doubao-seedance-2-")
    if family and not 4 <= seconds <= (30 if model.startswith("doubao-seedance-2-5-") else 15):
        raise MediaUnavailable("Seedance 2.x 至少需要 4 秒，请核对片段时长")
    ratio = "16:9"
    if first_frame:
        ratio = os.getenv("SEEDANCE_FIRST_FRAME_RATIO", "").strip() or ("adaptive" if family else ratio)
        if model.startswith("doubao-seedance-2-5-"):
            ratio = "adaptive"
    params = dict(seconds=seconds, ratio=ratio)
    if family or model.startswith("doubao-seedance-1-5-pro-"):
        params["generate_audio"] = False
    return params


def first_frame_data(path):
    if path.stat().st_size >= 30_000_000:
        raise MediaUnavailable("首帧须小于 30 MB，请降低图片分辨率")
    raw = path.read_bytes()
    picture = load_image(raw)
    w, h = picture.size
    if not 300 <= min(w, h) <= max(w, h) <= 6000 or not 0.4 <= w / h <= 2.5:
        raise MediaUnavailable("首帧边长应为 300 到 6000 像素，宽高比需在 0.4 到 2.5 之间")
    mime = "jpeg" if raw.startswith(b"\xff\xd8") else "png"
    return f"data:image/{mime};base64," + base64.b64encode(raw).decode("ascii")


async def obtain_video(ctx, scene, path, reference, key, record):
    url, model, token = video_settings()
    url = providers.endpoint(url)
    wait = wait_budget()
    journal_dir = ctx["cache"] / "video-tasks"
    journal_dir.mkdir(parents=True, exist_ok=True)
    journal = journal_dir / (key + ".json")
    state = read_json(journal) if journal.exists() else {}
    plan = scene["media_plan"]
    headers = {"Authorization": "Bearer " + token}

    def status(stage):
        record.update(status=stage, task_id=state.get("id"), task_key=key)
        write_json(ctx["root"] / "media-progress.json", record)

    record["task_key"] = key
    if not state.get("id") and state.get("status") in ("submitting", "unknown"):
        raise MediaUnavailable("提交结果待核对，未重复创建远端任务")
    async with httpx.AsyncClient(timeout=45) as client:
        if not state.get("id"):
            content = [dict(type="text", text=plan["prompt"])]
            if reference:
                encoded = await asyncio.to_thread(first_frame_data, reference)
                content.append(
                    dict(
                        type="image_url",
                        image_url={"url": encoded},
                        role="first_frame",
                    )
                )
            params = record["parameters"]
            payload = dict(model=model, content=content, ratio=params["ratio"], duration=params["seconds"])
            if "generate_audio" in params:
                payload["generate_audio"] = params["generate_audio"]
            state = dict(status="submitting", created_at=time.time(), model=model, scene=scene["id"])
            write_json(journal, state)
            status("提交中")
            providers.count_call("video_create")
            try:
                result = await client.post(url, json=payload, headers=headers)
                if 400 <= result.status_code < 500 and result.status_code != 408:
                    state.update(status="rejected", http_status=result.status_code)
                    write_json(journal, state)
                    raise MediaUnavailable(f"创建任务被拒绝（HTTP {result.status_code}）")
                result.raise_for_status()
                remote_id = result.json()["id"]
                if not isinstance(remote_id, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,180}", remote_id):
                    raise ValueError("任务编号无效")
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                if state["status"] == "rejected":
                    raise
                state.update(status="unknown")
                write_json(journal, state)
                raise MediaUnavailable("提交结果待核对，未重复创建远端任务") from exc
            state.update(id=remote_id, status="accepted")
            write_json(journal, state)
        endpoint = url + "/" + quote(state["id"], safe="")
        status("查询远端任务")
        deadline = time.monotonic() + wait
        delay = 1
        while True:
            if (ctx["root"] / "cancel-media").exists():
                raise MediaUnavailable("本次制作已停止等待；共享远端任务保留以供复用")
            downloading = False
            interval = delay
            try:
                providers.count_call("video_query")
                reply = await client.get(endpoint, headers=headers)
                reply.raise_for_status()
                job = reply.json()
                if not isinstance(job, dict) or job.get("id", state["id"]) != state["id"]:
                    raise MediaUnavailable("远端任务返回的状态格式无效")
                stage = job.get("status", "unknown")
                if stage not in ("queued", "running", "succeeded", "completed", "failed", "cancelled", "canceled", "expired"):
                    raise MediaUnavailable("无法识别远端状态，已保留任务编号供核对")
                state.update(status=stage)
                write_json(journal, state)
                if stage in ("succeeded", "completed"):
                    status("下载和校验")
                    content = job.get("content")
                    if not isinstance(content, dict) or not content.get("video_url"):
                        raise MediaUnavailable("任务已完成但缺少视频地址，重试将查询原编号")
                    downloading = True
                    details = await fetch_clip(client, content["video_url"], path)
                    details["provider_usage"] = reported_usage(job)
                    return details
                if stage in ("failed", "cancelled", "canceled", "expired"):
                    raise MediaUnavailable(f"远端任务已结束（{stage}），请在微调本镜中选择重新生成")
                status("生成中" if stage == "running" else "排队中")
            except httpx.HTTPStatusError as exc:
                code = exc.response.status_code
                interval = backoff(exc.response, delay)
                if not downloading and code in (401, 403, 404):
                    raise MediaUnavailable(providers.explain(exc, "查询原任务")) from exc
                if code not in (403, 404, 408, 429) and code < 500:
                    raise
                # A signed output URL may have expired. Query the original ID for a fresh one.
            except httpx.RequestError:
                pass
            if time.monotonic() + interval > deadline:
                raise MediaUnavailable("远端任务已保存，重试可继续查询或下载")
            await sleep_or_cancel(ctx["root"], interval)
            delay = min(10, delay * 2)


async def scene_asset(ctx, scene, library):
    plan = scene.get("media_plan", {})
    kind = plan.get("kind", "card")
    if kind not in ("image", "text_video", "image_video"):
        return
    image = kind == "image"
    url, model, token = providers.ark_settings("image" if image else "video")
    reference = library.get(plan.get("reference"))
    ref_path = ctx["root"] / reference["file"] if reference else None
    variant = ctx["overrides"].get(scene["id"], {}).get("media_variant", "original")
    provider = "Seedream" if image else "Seedance"
    mode = os.getenv("MEDIA_PROVIDER_MODE", "live")
    record = dict(
        kind=kind,
        provider=provider,
        mode=mode,
        model=model or None,
        variant=variant,
        reference=plan.get("reference"),
        reference_sha256=reference["sha256"] if reference else None,
        prompt_version=1,
        status="等待生成",
        scene=scene["id"],
    )
    scene["generated_media"] = record
    since = time.monotonic()
    try:
        if ctx["overrides"].get(scene["id"], {}).get("media_disabled"):
            ref_path = None
            raise MediaUnavailable("员工已选择本镜使用教学卡")
        if (ctx["root"] / "cancel-media").exists():
            raise MediaUnavailable("本次生成已取消")
        if not all((url, model, token)):
            raise MediaUnavailable(f"{provider} 尚未配置地址、模型或凭据")
        if kind == "image_video" and not ref_path:
            raise MediaUnavailable("参考首帧未生成")
        if image:
            try:
                params = dict(size=providers.image_size(model))
                if providers.image_format() != "url":
                    params["response_format"] = providers.image_format()
            except ValueError as exc:
                raise MediaUnavailable(str(exc)) from exc
        else:
            params = video_parameters(model, plan["seconds"], kind == "image_video")
        record["parameters"] = params
        key = digest(
            [
                provider,
                mode,
                url,
                digest(token),
                model,
                plan["prompt"],
                1,
                params,
                record["reference_sha256"],
                variant,
            ]
        )
        name = scene["id"] + ("-illustration.png" if image else "-motion.mp4")
        record["task_key"] = key
        async with entry(ctx["cache"], "images-v2" if image else "videos", key) as (folder, hit):
            path = folder / ("original.png" if image else "original.mp4")
            if not hit:
                if image:
                    write_json(ctx["root"] / "media-progress.json", dict(record, status="生成图片"))
                    journal = ctx["cache"] / "image-tasks" / (key + ".json")
                    journal.parent.mkdir(parents=True, exist_ok=True)
                    await providers.image_generate(plan["prompt"], path, journal=journal)
                    decoded = load_image(path.read_bytes())
                    decoded.save(folder / "first-frame.png")
                    details = dict(width=decoded.width, height=decoded.height,
                                   provider_usage=read_json(journal).get("provider_usage", {}) if journal.exists() else {})
                else:
                    details = await obtain_video(ctx, scene, path, ref_path, key, record)
                    details["task_id"] = record["task_id"]
                write_json(folder / "metadata.json", dict(details, original_sha256=fingerprint(path)))
            details = read_json(folder / "metadata.json")
            # Stored originals retain their exact bytes. The first-frame file is always PNG.
            if image:
                with path.open("rb") as source:
                    if source.read(2) == b"\xff\xd8":
                        name = scene["id"] + "-illustration.jpg"
            shutil.copyfile(path, ctx["root"] / name)
            if image:
                poster = scene["id"] + "-reference.png"
                shutil.copyfile(folder / "first-frame.png", ctx["root"] / poster)
                library[scene["id"]] = dict(file=poster, sha256=fingerprint(ctx["root"] / poster))
                scene["generated_asset"] = poster
                record.update(reference_file=poster, first_frame_sha256=library[scene["id"]]["sha256"])
            else:
                scene["motion_asset"] = name
                if ref_path:
                    scene["generated_asset"] = ref_path.name
            scene["source"] = "fixture" if mode == "fixture" else provider.lower()
            record.update(
                details,
                file=name,
                asset_id=details["original_sha256"],
                status="已复用" if hit else "已生成",
            )
            counter = ("image" if image else "video") + ("_reused" if hit else "_generated")
            ctx["reuse"][counter] = ctx["reuse"].get(counter, 0) + 1
        if image:
            receipt = ctx["cache"] / "image-tasks" / (key + ".json")
            if receipt.exists():
                write_json(receipt, {"status": "received", "sha256": details["original_sha256"]})
    except (ValueError, RuntimeError, httpx.HTTPError, OSError, KeyError, IndexError) as exc:
        reason = (
            str(exc)
            if isinstance(exc, MediaUnavailable)
            else providers.explain(exc, provider) if isinstance(exc, httpx.HTTPError)
            else f"素材服务或文件校验失败（{type(exc).__name__}）"
        )
        record.update(status="已降级", reason=reason, fallback="reference" if ref_path else "card")
        if ref_path:
            scene.update(generated_asset=ref_path.name, source="reference")
    finally:
        record["elapsed_seconds"] = round(time.monotonic() - since, 3)
        write_json(ctx["root"] / "media-progress.json", record)
