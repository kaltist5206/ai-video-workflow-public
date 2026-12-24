"""Side-effect free previews. No project, queue, audio, provider or encoder is needed."""

import base64
import io
import math
from copy import deepcopy

from PIL import Image, ImageDraw, ImageFont

from .art_direction import resolve_art
from .frames import compose, event_frame, font_path, load_image
from .media import FPS, balance_caption, captions, silent_cues
from .motion import IllustratedShot
from .planning import asset_names, plan
from .teaching import resolve_diagram
from .timeline import resolve
from .review import refine

PAGE_SIZE = 8
SIZE = (512, 288)


def prepare(scene, font):
    """Follow the silent soundtrack clock without creating temporary WAV files."""
    s = deepcopy(scene)
    parts = captions(s["voice"], font)
    if not parts:
        raise ValueError("旁白不能为空。")
    s["cues"], length = silent_cues(parts)
    s["frames"] = max(1, math.ceil(length * FPS - 1e-8))
    if s.get("hold_seconds"):
        s["pause_start"] = s["frames"] / FPS
        s["frames"] += math.ceil(s["hold_seconds"] * FPS - 1e-8)
    s["frames"] += resolve_diagram(s)
    s["seconds"] = s["frames"] / FPS
    for cue in s["cues"]:
        cue["text"] = balance_caption(cue["text"], font)
    s["events"] = resolve(s) if s.get("role") else []
    if s.get("course_mode") in ("standard","simple"):
        from .curriculum import sheet_events
        s["events"]=sheet_events(s)
        return s
    resolve_art(s)
    refine(s)
    return s


def samples(scene):
    """Show the initial evidence, the change and a settled conclusion or think hold."""
    diagram = scene.get("direction", {}).get("diagram", {})
    events = diagram.get("events") or scene["events"]
    last = scene["frames"] - 1
    if scene.get("sketch", {}).get("strokes"):
        completed = [min(last, e["frame"] + e["draw_frames"] - 1) for e in events if e.get("draw_frames")]
        if completed:
            return [completed[0], completed[len(completed)//2], last]
    if len(events) < 2:
        return [round(last * t) for t in (0.15, 0.55, 0.96)]
    marks = [e["frame"] for e in events]
    begin = min(marks[0] + 14, marks[1] - 1)
    if len(marks) >= 3:
        middle = min(marks[len(marks) // 2] + 14, marks[-1] - 1)
    elif diagram:
        middle = marks[-1] + 7
    else:
        middle = marks[-1]
    return [max(0, min(last, n)) for n in (begin, middle, last)]


def pictures(scene, title, images, face):
    s = prepare(scene, ImageFont.truetype(face, 42))
    yield from prepared_pictures(s, title, images, face)


def prepared_pictures(s, title, images, face):
    shot = IllustratedShot(s, title, face) if s.get("direction") else None
    assets = [load_image(images[name]) for name in s["assets"]]
    for frame in samples(s):
        event = next((e for e in reversed(s["events"]) if e["frame"] <= frame), None)
        if s.get("course_mode")=="standard":
            picture=assets[0]
        elif s.get("course_mode")=="simple":
            from .sketch import draw
            picture=draw(s,event,face)
        elif shot:
            picture = shot.render(frame, event)
        elif event:
            picture = event_frame(s, event, assets, title, face)
        else:
            picture = compose(s, assets, title, face)
        yield frame, picture.resize(SIZE, Image.Resampling.LANCZOS)


def jpeg(picture):
    out = io.BytesIO()
    picture.save(out, "JPEG", quality=87)
    return out.getvalue()


def explanation(scene):
    if scene.get("course_mode")=="simple":return "手绘讲解 · "+" → ".join(o["label"] for o in scene["sketch"]["objects"])
    direction = scene.get("direction", {})
    d = direction.get("diagram", {})
    track = d.get("continuity")
    if track:
        link = track.get("previous")
        if link:
            return f"沿用 {link} 的{track['subject']} · " + d["parts"][0]["value"] + track["unit"]
        return "开始连续演示 · " + track["subject"]
    if d:
        if d["kind"] == "detail":
            return f"沿用 {d['origin']} 的总览，聚焦{d['labels'][d['current']]}"
        if d["kind"] == "outline":
            return "依次呈现 · " + "、".join(p["value"] for p in d["parts"])
        if d["kind"] == "fork":
            return "判断条件 · " + d["parts"][0]["value"] + "，按满足与否分别展示结果"
        if d["kind"] in ("practice", "feedback", "prompt"):
            return "作答停顿后才展示答案与理由"
        if d["kind"] == "steps":
            return "只显示已经讲到的步骤"
        return "依据原文 · " + " → ".join(p["anchor"] for p in d["parts"])
    if scene["assets"]:
        return "保留上传的原图 · " + "、".join(scene["assets"])
    if scene["comparison"]:
        return "保留手工对照材料"
    return "根据本镜旁白和教学任务选择本地画面"


def preview_page(data, files, config, offset=0):
    draft = plan(data, files, config)
    shots = draft["scenes"]
    if not 0 <= offset < len(shots):
        raise ValueError("预览页超出范围。")
    face = font_path()
    images = dict(zip(asset_names(files), (content for _, content in files)))
    rows = []
    font = ImageFont.truetype(face, 42)
    for raw in shots[offset : offset + PAGE_SIZE]:
        s = prepare(raw, font)
        frames = [
            {
                "second": round(n / FPS, 2),
                "src": "data:image/jpeg;base64," + base64.b64encode(jpeg(pic)).decode("ascii"),
            }
            for n, pic in prepared_pictures(s, data["title"], images, face)
        ]
        media = s.get("media_plan", {}).get("kind")
        rows.append(
            {
                "scene_id": s["id"],
                "step": s["step_id"],
                "voice": s["voice"],
                "layout": s.get("direction", {}).get("name", s["purpose"]),
                "frames": frames,
                "reason": explanation(s),
                "directing": s.get("directing"),
                "check": s.get("check", ""),
                "placeholder": media in ("image", "image_video", "text_video"),
            }
        )
    visual = draft.get("visual_plan", {})
    est = draft.get("media_estimate", {})
    return {
        "scene_count": len(shots),
        "director_plan": draft.get("director_plan"),
        "scenes": rows,
        "offset": offset,
        "page_size": PAGE_SIZE,
        "estimated_seconds": draft["estimated_seconds"],
        "issues": draft["issues"],
        "checks": visual.get("checks", []),
        "links": visual.get("links", []),
        "planned_images": est.get("images", 0),
        "planned_videos": est.get("videos", 0),
        "external_requests": 0,
        "timing": "silent_estimate",
    }


def contact_sheet(scene, title, images):
    face = font_path()
    w, h = SIZE
    sheet = Image.new("RGB", (3 * w, h + 43), "#101e45")
    d = ImageDraw.Draw(sheet)
    font = ImageFont.truetype(face, 21)
    for i, (n, pic) in enumerate(pictures(scene, title, images, face)):
        sheet.paste(pic, (i * w, 0))
        d.text((i * w + 12, h + 7), f"{scene['id']}  本地预览  +{n / FPS:.2f} 秒", font=font, fill="white")
    return jpeg(sheet)
