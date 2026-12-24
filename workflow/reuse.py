"""Reuse each decoded narration independently from the picture and absolute timeline."""

import asyncio
from functools import lru_cache
import hashlib
import json
import os
import shutil
from pathlib import Path
from . import providers, review
from .cache import copy_file, digest, entry
from .local_voice import hash_file, model_signature
from .media import FPS, RATE, append_pause, pcm, soundtrack, encode_scene
from .timeline import resolve
from .frames import event_frame, load_image
from .motion import animate, bold_face
from .art_direction import resolve_art


def voice_profile(service=None):
    settings = {
        k: os.getenv(k, "")
        for k in (
            "TTS_PROVIDER",
            "TTS_API_URL",
            "TTS_VOICE",
            "ELEVENLABS_VOICE_ID",
            "ELEVENLABS_MODEL",
            "LOCAL_TTS_SPEED",
            "LOCAL_ALIGNMENT_DIR",
        )
    }
    if service == "local":
        # Local cache identity is independent of unrelated cloud keys, URLs and voices.
        settings = {key: settings[key] for key in ("LOCAL_TTS_SPEED", "LOCAL_ALIGNMENT_DIR")}
        settings["TTS_PROVIDER"] = "local"
        settings["local_frontend"] = 2
    if os.getenv("TTS_LANGUAGE") and service != "local":
        settings["TTS_LANGUAGE"] = os.environ["TTS_LANGUAGE"]
    if settings["TTS_PROVIDER"] == "local":
        import importlib.metadata

        settings["engine"] = importlib.metadata.version("sherpa-onnx")
        settings["model_files"] = model_signature()
    if settings["LOCAL_ALIGNMENT_DIR"]:
        root = Path(settings["LOCAL_ALIGNMENT_DIR"])
        settings["align_files"] = [
            hash_file(str(p), p.stat().st_size, p.stat().st_mtime_ns)
            for p in (root / "model.int8.onnx", root / "tokens.txt")
        ]
    if service != "local":
        settings["account"] = digest(os.getenv("TTS_API_KEY", ""))
    return settings


def metric(ctx, name):
    ctx["reuse"][name] = ctx["reuse"].get(name, 0) + 1


VOICE_CACHE_VERSION = "1.3.0"  # Speech processing is compatible with existing paid recordings.


async def record_track(ctx, scene, font, profile):
    root = ctx["root"]
    voiced = ctx["use_voice"]
    if not voiced:
        await soundtrack(root, scene, font, False, None, None, False)
        append_pause(root, scene)
        return

    async def speech(text, out):
        cache_text = (
            text.translate(str.maketrans("；;", "，，")) if profile["TTS_PROVIDER"] == "local" else text
        )
        key = digest([VOICE_CACHE_VERSION, profile, cache_text])
        async with entry(ctx["cache"], "phrases", key) as (folder, hit):
            if not hit:
                if profile["TTS_PROVIDER"] == "local":
                    from .local_voice import synthesize

                    await asyncio.to_thread(synthesize, text, folder / "audio")
                else:
                    await providers.speech_generate(text, folder / "audio")
                await asyncio.to_thread(pcm, folder, folder / "audio")
            copy_file(folder / "audio", out)
            metric(ctx, "phrase_reused" if hit else "phrase_generated")

    key = digest(
        [
            VOICE_CACHE_VERSION,
            profile,
            scene["voice"],
            *(
                ["local-punctuation-v2"]
                if profile["TTS_PROVIDER"] == "local" and any(mark in scene["voice"] for mark in "；;")
                else []
            ),
            (
                {"rules": scene["pronunciations"], "algorithm": "single-pass"}
                if scene.get("pronunciations")
                else {}
            ),
            bool(scene.get("role")),
            ctx["font_digest"],
            FPS,
            RATE,
        ]
    )
    async with entry(ctx["cache"], "voices", key) as (folder, hit):
        if not hit:
            # Generate here with an isolated prefix so a failed attempt cannot publish partial audio.
            local = {
                "id": "voice",
                "voice": scene["voice"],
                "role": scene.get("role"),
                "pronunciations": scene.get("pronunciations", {}),
            }
            await soundtrack(
                folder,
                local,
                font,
                True,
                speech,
                providers.speech_with_alignment,
                providers.is_elevenlabs() and profile["TTS_PROVIDER"] != "local",
            )
            (folder / "track.json").write_text(
                json.dumps({k: local[k] for k in ("cues", "seconds", "frames", "timing")}, ensure_ascii=False),
                encoding="utf8",
            )
        scene.update(json.loads((folder / "track.json").read_text(encoding="utf8")))
        # A pause can change between versions; do not edit a hard-linked cache entry.
        shutil.copyfile(folder / "voice.wav", root / (scene["id"] + ".wav"))
        metric(ctx, "voice_reused" if hit else "voice_generated")
    append_pause(root, scene)


@lru_cache(maxsize=1)
def renderer_signature():
    # A documentation, form or provider-only release should not invalidate unchanged shots.
    code = Path(__file__).parent
    return [
        hashlib.sha256((code / module).read_bytes()).hexdigest()
        for module in (
            "sketch.py",
            "progression.py",
            "frames.py",
            "media.py",
            "motion.py",
            "vignettes.py",
            "diagrams.py",
            "lesson_board.py",
            "design.py",
            "kinetic.py",
            "director.py",
            "review.py",
            "relations.py",
            "teaching.py",
            "art_direction.py",
            "timeline.py",
            "reuse.py",
        )
    ]


async def render_segment(ctx, scene):
    root = ctx["root"]
    if scene.get("course_mode") in ("standard","simple"):
        from .curriculum import sheet_events
        scene["events"]=sheet_events(scene)
    elif scene.get("role"):
        scene["events"] = resolve(scene)
        resolve_art(scene)
        changed = review.refine(scene)
        if changed:
            ctx.setdefault("repairs", []).append(changed)
    if "media_plan" in scene:
        scene["media_plan"]["target_frame_range"] = [0, scene["frames"]]
    ignored = {"directing", "start_seconds", "id", "first_frame_media", "generated_media", "media_plan"}
    if scene.get("direction"):
        # These hold the entire input paragraph, including other shots' sentences.
        # Illustrated frames consume only the local voice, fields, cues and direction.
        ignored.update(("step", "action"))
    inputs = [
        renderer_signature(),
        7,
        ctx["data"]["title"],
        scene["id"],
        ctx["font_digest"],
        FPS,
        {k: v for k, v in scene.items() if k not in ignored},
    ]
    if scene.get("direction"):
        p = Path(bold_face(ctx["font"]))
        inputs.append(hash_file(str(p), p.stat().st_size, p.stat().st_mtime_ns))
    if scene.get("motion_asset"):
        inputs.append("full_frame_v1" if scene.get("direction") else "inset")
        info = scene["generated_media"]
        motion_frames = min(scene["frames"], round(min(info["seconds"], scene["media_plan"]["seconds"]) * FPS))
        scene["motion_frames"] = max(1, motion_frames)
        changes = info.get("motion_samples", [])
        window = max(1, round(scene["motion_frames"] * 5 / FPS))
        start_index = max(range(max(1, len(changes) - window + 1)), key=lambda i: sum(changes[i : i + window]))
        scene["motion_source_frame"] = start_index * (FPS // 5)
        info["source_frame_range"] = [
            scene["motion_source_frame"],
            scene["motion_source_frame"] + scene["motion_frames"],
        ]
        info["motion_frame_range"] = [0, scene["motion_frames"]]
        inputs.extend([info["original_sha256"], scene["motion_frames"], scene["motion_source_frame"]])
    if scene.get("generated_asset"):
        p = root / scene["generated_asset"]
        inputs.append(hash_file(str(p), p.stat().st_size, p.stat().st_mtime_ns))

    poster = root / (scene["id"] + "-poster.jpg")

    def build(target, preview):
        if scene.get("sketch", {}).get("strokes"):
            animate(root, scene, ctx["data"]["title"], ctx["font"], [], target, preview)
            return
        if scene.get("direction"):
            pictures = []
            if scene["direction"]["layout"] in ("establish", "sequence") and scene.get("generated_asset"):
                pictures.append(load_image((root / scene["generated_asset"]).read_bytes()))
            animate(root, scene, ctx["data"]["title"], ctx["font"], pictures, target, preview)
            return
        if scene.get("events"):
            pictures = [load_image(ctx["images"][n]) for n in scene["assets"]]
            if scene.get("generated_asset"):
                pictures.append(load_image((root / scene["generated_asset"]).read_bytes()))
            for event in scene["events"]:
                if scene.get("course_mode")=="simple":
                    from .sketch import draw
                    frame=draw(scene,event,ctx["font"])
                else:
                    frame = event_frame(scene, event, pictures, ctx["data"]["title"], ctx["font"])
                frame.save(root / f"{scene['id']}-{event['frame']}.png")
        encode_scene(root, scene, target)

    target = root / (scene["id"] + ".mp4")
    if not ctx["use_voice"]:
        await asyncio.to_thread(build, target, poster)
        await asyncio.to_thread(review.verify, ctx, scene, target, poster, build)
        return
    async with entry(ctx["cache"], "segments", digest(inputs)) as (folder, hit):
        if not hit:
            await asyncio.to_thread(build, folder / "segment.mp4", folder / "poster.jpg")
        repaired = await asyncio.to_thread(
            review.verify, ctx, scene, folder / "segment.mp4", folder / "poster.jpg", build
        )
        if scene.get("direction"):
            copy_file(folder / "poster.jpg", poster)
        copy_file(folder / "segment.mp4", target)
        metric(ctx, "segment_repaired" if repaired else ("segment_reused" if hit else "segment_generated"))
