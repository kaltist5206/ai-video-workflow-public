"""Export an H.264 presentation copy with permanently visible subtitles."""
import json
import os
from zipfile import ZipFile
import re
import shutil
import tempfile
from pathlib import Path

from PIL import ImageFont

from .media import command

ASS = """[Script Info]
ScriptType: v4.00+
PlayResX: 1280
PlayResY: 720
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Lesson,{family},54,&H00FFFFFF,&H00FFFFFF,&H240F192E,&H240F192E,0,0,0,0,100,100,0,0,3,5,0,2,24,24,23,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def ass_time(seconds):
    h, rest = divmod(round(seconds * 100), 360000)
    m, rest = divmod(rest, 6000)
    s, cs = divmod(rest, 100)
    return f"{h}:{m:02}:{s:02}.{cs:02}"


def ass_line(start, end, text):
    # Plain text only. A user-entered ASS command must never reposition a caption.
    clean = text.translate(str.maketrans({"\\": "＼", "{": "｛", "}": "｝", "\r": ""}))
    clean = clean.replace("\n", r"\N")
    return f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Lesson,,0,0,0,,{clean}\n"


def screening(ctx):
    root = ctx["root"]
    face = Path(ctx["font"])
    family = ImageFont.truetype(str(face), 40).getname()[0].replace(",", " ")
    content = [ASS.format(family=family)]
    for scene in ctx["scenes"]:
        at = scene["start_seconds"]
        for cue in scene["cues"]:
            content.append(ass_line(at + cue["start"], at + cue["end"], cue["text"]))
    (root / "screen.ass").write_text("".join(content), encoding="utf-8")
    temp = root / "screen-render.mp4"
    try:
        with tempfile.TemporaryDirectory(dir=root) as directory:
            folder = Path(directory)
            shutil.copyfile(face, folder / ("font" + face.suffix))
            command(["ffmpeg", "-v", "error", "-y", "-i", "video.mp4",
                     *(["-i", "chapters.ffmeta", "-map_chapters", "1"] if ctx.get("chapters") else []),
                     "-map", "0:v:0", "-map", "0:a:0", "-vf", "ass=screen.ass:fontsdir=" + folder.name,
                     "-c:v", "libx264", "-crf", "17", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                     "-c:a", "copy", "-movflags", "+faststart", temp.name], root)
        check = verify_copy(root, temp.name, sum(s["frames"] for s in ctx["scenes"]))
        os.replace(temp, root / "screening.mp4")
        return check
    finally:
        temp.unlink(missing_ok=True)

def verify_copy(root, name, frames):
    data = json.loads(command(["ffprobe", "-v", "error", "-show_streams", "-of", "json", name], root))
    tracks = {item["codec_type"]: item for item in data["streams"]}
    video = tracks.get("video", {})
    audio = tracks.get("audio", {})
    if not (video.get("codec_name") == "h264" and video.get("pix_fmt") == "yuv420p"
            and (video.get("width"), video.get("height")) == (1280, 720)
            and video.get("avg_frame_rate") == "25/1" and int(video.get("nb_frames", 0)) == frames
            and audio.get("codec_name") == "aac" and audio.get("sample_rate") == "48000"
            and abs(float(audio.get("duration", -1)) - frames / 25) <= 0.1):
        raise ValueError("放映版编码、帧数或音频时长异常")
    command(["ffmpeg", "-v", "error", "-xerror", "-i", name, "-map", "0:v", "-map", "0:a",
             "-f", "null", "-"], root)
    return {"file": "screening.mp4", "frames": frames, "decode": "完整解码通过",
            "audio_delta_seconds": round(float(audio["duration"]) - frames / 25, 4)}

def chapters(root, scenes):
    """Place chapter boundaries on measured shot starts, never on duration estimates."""
    table = []
    last = None
    for scene in scenes:
        source = scene.get("step", "").strip()
        marker = re.match(r"^(第[一二三四五六七八九十百\d]+[章节部分]+|演示|变体|案例|练习|自测|反馈|总结)[ ·：:、]*", source)
        step = scene["step_id"]
        at = round(scene["start_seconds"] * 1000)
        if not table or scene.get("unit_id") or (marker and step != last):
            title = (scene.get("screen") or re.split("[。！？；]", source)[0] or scene["id"])[:32]
            table.append(dict(start_ms=at, scene=scene["id"], title=title))
        last = step
    if len(table) < 2:
        return []
    end = round((scenes[-1]["start_seconds"] + scenes[-1]["seconds"]) * 1000)
    lines = [";FFMETADATA1"]
    for i, item in enumerate(table):
        item["end_ms"] = table[i+1]["start_ms"] if i+1 < len(table) else end
        title = re.sub(r"([\\=;#])", r"\\\1", " ".join(item["title"].splitlines()))
        lines.extend(["[CHAPTER]", "TIMEBASE=1/1000", f"START={item['start_ms']}",
                      f"END={item['end_ms']}", "title=" + title])
    (root / "chapters.ffmeta").write_text("\n".join(lines) + "\n", encoding="utf8")
    (root / "chapters.json").write_text(json.dumps(table, ensure_ascii=False, indent=2), encoding="utf8")
    return table

def write_lesson(root,course):
    if course.get("course_mode")!="advanced":
        return
    scenes=course["scenes"]
    tasks=[]
    for i,s in enumerate(scenes[:-1]):
        if s.get("hold_seconds") and scenes[i+1]["role"]=="揭晓":
            tasks.append(dict(start=round(s["start_seconds"]+s["pause_start"],3),
                end=scenes[i+1]["start_seconds"],question=s["voice"],feedback=scenes[i+1]["voice"],
                review=scenes[max(0,i-1)]["start_seconds"]))
    if not tasks:return
    data=dict(title=course["title"],goal=course["learning_goal"],tasks=tasks,
              chapters=[dict(start=s["start_seconds"],title=s["screen"]) for s in scenes if s["role"]!="揭晓"])
    template=(Path(__file__).resolve().parents[1]/"web"/"lesson.html").read_text(encoding="utf8")
    encoded=json.dumps(data,ensure_ascii=False).replace("<", r"\u003c")
    (root/"lesson.html").write_text(template.replace("__LESSON__",encoded),encoding="utf8")


def package(root, include_chapters=False):
    """Only the files intended for a viewer. Leave working documents in the project."""
    temp = root / "delivery.tmp"
    try:
        for position in ("0.65", "0"):
            command(["ffmpeg", "-v", "error", "-y", "-ss", position, "-i", "video.mp4",
                     "-frames:v", "1", "-q:v", "2", "cover.jpg"], root)
            if (root / "cover.jpg").is_file():
                break
        with ZipFile(temp, "w") as archive:
            for name in ("screening.mp4", "cover.jpg", "subtitles.srt"):
                archive.write(root / name, name)
            path=root/"course.json"
            if path.is_file():
                course=json.loads(path.read_text(encoding="utf8"))
                write_lesson(root,course)
                if (root/"lesson.html").is_file():archive.write(root/"lesson.html","lesson.html")
                if course.get("course_mode")=="standard":archive.write(root/"video.mp4","video.mp4")
            if include_chapters:
                archive.write(root / "chapters.json", "chapters.json")
        temp.replace(root / "delivery.zip")
    finally:
        temp.unlink(missing_ok=True)
