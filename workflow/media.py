from html import escape
from array import array
import os
import sys
import re
import json
import math
import subprocess
import wave

from .frames import lines, MOTION_BOX
from .planning import clauses, estimate
from .media_tools import executable


FPS = 25
RATE = 48000


def command(args, cwd):
    try:
        result = subprocess.run([executable(args[0]), *args[1:]], cwd=cwd, capture_output=True, check=True)
    except FileNotFoundError as exc:
        raise RuntimeError(f"请安装 {args[0]} 并加入 PATH") from exc
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f"{args[0]} 处理失败：" + exc.stderr.decode(errors="replace")[-500:]) from exc
    return result.stdout


def stamp(seconds):
    ms = round(seconds * 1000)
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def captions(text, font):
    # At 42 px even two full rows fit within the lower 120 px of a 720p frame.
    result = []
    for clause in clauses(text):
        rows = lines(clause, font, 860)
        result.extend("\n".join(rows[i : i + 2]) for i in range(0, len(rows), 2))
    return result


def balance_caption(text, font):
    """Reflow a two-line subtitle without changing any spoken characters or timestamps."""
    rows = text.split("\n")
    if len(rows) != 2 or not re.search(r"[\u4e00-\u9fff]", text):
        return text
    closing = "，。！？；：、,.!?）”》」"
    phrase = "".join(rows)
    protected = [m.span() for m in re.finditer(r"[“「《][^”」》]+[”」》]", phrase)]
    cuts = [
        i
        for i in range(2, len(phrase) - 1)
        if phrase[i] not in closing
        and phrase[i - 1] not in "“《「（"
        and not re.fullmatch("[a-zA-Z0-9]{2}", phrase[i - 1 : i + 1])
        and font.getlength(phrase[:i]) <= 860
        and font.getlength(phrase[i:]) <= 860
    ]
    if not cuts:
        return text

    def score(i):
        boundary = phrase[i] in "“《「把将" or phrase[i - 1] in "，、："
        split_term = any(start < i < end for start, end in protected)
        return 100 * split_term + abs(len(phrase) / 2 - i) - 6 * boundary

    cut = min(cuts, key=score)
    return phrase[:cut] + "\n" + phrase[cut:]


def aligned_cues(parts, alignment, seconds):
    if not isinstance(alignment, dict):
        return None
    chars = alignment.get("characters")
    starts = alignment.get("character_start_times_seconds")
    ends = alignment.get("character_end_times_seconds")
    if not all(isinstance(a, list) for a in (chars, starts, ends)) or not len(chars) == len(starts) == len(
        ends
    ):
        return None
    timed = []
    previous = 0
    for char, start, end in zip(chars, starts, ends):
        if (
            not isinstance(char, str)
            or not all(type(n) in (int, float) and math.isfinite(n) for n in (start, end))
            or not 0 <= start <= end <= seconds + 0.08
            or start < previous - 0.01
        ):
            return None
        previous = end
        timed.extend((letter, start, min(end, seconds)) for letter in char if not letter.isspace())
    if "".join(t[0] for t in timed) != "".join("".join(parts).split()):
        return None
    cues, pos = [], 0
    for part in parts:
        end = pos + len("".join(part.split()))
        start_sec, end_sec = timed[pos][1], timed[end - 1][2]
        if end_sec <= start_sec:
            return None
        row = dict(text=part, start=start_sec, end=end_sec)
        positions = iter(t[1] for t in timed[pos:end])
        row["character_starts"] = [
            next(positions) if not c.isspace() else None for c in part.replace("\n", "")
        ]
        cues.append(row)
        pos = end
    return cues


def pcm(root, path):
    raw = command(
        ["ffmpeg", "-v", "error", "-i", path.name, "-f", "s16le", "-ac", "1", "-ar", str(RATE), "pipe:1"],
        root,
    )
    if not raw.strip(b"\0"):
        raise ValueError("配音服务返回了空音频或纯静音，请检查音色和文本。")
    return raw


def write_wave(root, scene, audio, seconds):
    frames = max(1, math.ceil(seconds * FPS - 1e-8))
    samples = frames * (RATE // FPS)
    with wave.open(str(root / (scene["id"] + ".wav")), "wb") as out:
        out.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        out.writeframes(audio.ljust(samples * 2, b"\0"))
    scene.update(frames=frames, seconds=frames / FPS)


def audible_bounds(raw):
    # 10 ms peak windows, keeping the untrimmed recording and its exact duration.
    samples = array("h")
    samples.frombytes(raw)
    if sys.byteorder != "little":
        samples.byteswap()
    window = RATE // 100
    audible = [
        i for i in range(0, len(samples), window) if max(map(abs, samples[i : i + window]), default=0) > 115
    ]
    return (
        (audible[0] / RATE, min(len(samples), audible[-1] + window) / RATE)
        if audible
        else (0, len(samples) / RATE)
    )


def approximate_cues(parts, duration):
    weights = [estimate(part) for part in parts]
    total = sum(weights)
    cues, cursor = [], 0.0
    for part, weight in zip(parts, weights):
        start = cursor
        cursor += weight
        cues.append(dict(text=part, start=start * duration / total, end=cursor * duration / total))
    return cues


def spoken_text(original, aliases):
    names = sorted((key for key in aliases if key), key=len, reverse=True)
    if not names:
        return original
    return re.sub("|".join(map(re.escape, names)), lambda match: aliases[match.group()], original)


def silent_cues(parts):
    cues = []
    elapsed = 0.0
    for part in parts:
        seconds = estimate(part.replace("\n", ""))
        cues.append(dict(text=part,start=elapsed,end=elapsed+seconds))
        elapsed += seconds
    return cues, elapsed


async def soundtrack(root, scene, font, use_voice, speech, aligned_speech, elevenlabs):
    parts = captions(scene["voice"], font)
    if not parts:
        raise ValueError("旁白不能为空。")
    audio = bytearray()
    cues = []
    aliases = scene.get("pronunciations", {})
    if not use_voice:
        cues, elapsed = silent_cues(parts)
        scene.update(cues=cues, timing="silent_estimate")
        write_wave(root,scene,b"",elapsed)
        return
    if elevenlabs and not aliases:
        path = root / (scene["id"] + ".mp3")
        alignment = await aligned_speech(scene["voice"], path)
        if path.exists():
            raw = pcm(root, path)
            duration = len(raw) / (RATE * 2)
            cues = aligned_cues(parts, alignment, duration)
            timing = "elevenlabs_alignment" if cues else ("measured_phrase" if len(parts) == 1 else "estimated_alignment")
            scene.update(cues=cues or approximate_cues(parts, duration), timing=timing)
            write_wave(root, scene, raw, duration)
            return
        cues = []
    elapsed = 0.0
    for i, part in enumerate(parts):
        original = part.replace("\n", "")
        out = root / f"{scene['id']}-{i}.mp3"
        spoken = spoken_text(original, aliases)
        await speech(spoken, out)
        raw = pcm(root, out)
        audio.extend(raw)
        seconds = len(raw) / (RATE * 2)
        cue = dict(text=part, start=elapsed, end=elapsed + seconds)
        if scene.get("role"):
            onset, offset = audible_bounds(raw)
            cue.update(start=elapsed + onset, end=elapsed + offset)
            if os.getenv("LOCAL_ALIGNMENT_DIR"):
                from .alignment import recognize, locate

                transcript, tokens, times = recognize(raw, os.environ["LOCAL_ALIGNMENT_DIR"])
                cue["observed_text"] = transcript
                cue["character_starts"] = [
                    elapsed + t if t is not None else None for t in locate(original, tokens, times)
                ]
        cues.append(cue)
        elapsed += seconds
    scene.update(cues=cues, timing="measured_phrase")
    write_wave(root, scene, audio, elapsed)


def encode_scene(root, scene, output):
    sid = scene["id"]
    events = scene.get("events")
    if events:
        manifest = root / (sid + "-frames.txt")
        paths = [f"{sid}-{e['frame']}.png" for e in events]
        rows = []
        for path, event in zip(paths, events):
            rows.extend([f"file '{path}'", f"duration {event['frames'] / FPS:.8f}"])
        rows.append(f"file '{paths[-1]}'")
        manifest.write_text("\n".join(rows), encoding="ascii")
        inputs = ["-f", "concat", "-safe", "1", "-i", manifest.name]
    else:
        inputs = ["-loop", "1", "-framerate", str(FPS), "-i", sid + ".png"]
    filters = ["-vf", f"fps={FPS}"]
    if scene.get("motion_asset"):
        x, y, width, height = MOTION_BOX
        inputs += ["-i", scene["motion_asset"]]
        # Normalize the moving input before overlay, then hold its final frame to narration length.
        graph = (
            f"[1:v]fps={FPS},scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=0xf2f0e8,setsar=1,"
            f"trim=start_frame={scene['motion_source_frame']}:end_frame={scene['motion_source_frame'] + scene['motion_frames']},setpts=PTS-STARTPTS[clip];"
            f"[0:v]fps={FPS}[base];[base][clip]overlay={x}:{y}:eof_action=repeat:repeatlast=1:shortest=0[out]"
        )
        filters = ["-filter_complex_threads", "1", "-filter_complex", graph, "-map", "[out]"]
    command(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            *inputs,
            *filters,
            "-frames:v",
            str(scene["frames"]),
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-tune",
            "stillimage",
            "-pix_fmt",
            "yuv420p",
            str(output),
        ],
        root,
    )


def finish_beat(root, scene, last):
    """Add a short reading hold only after the recording, never inside the answer pause."""
    if scene.get("hold_seconds") or not scene.get("role"):
        return
    seconds = 0.96 if last else (0.56 if scene["role"] in ("开场问题", "对照", "揭晓") else 0.24)
    with wave.open(str(root / (scene["id"] + ".wav")), "rb") as audio:
        raw = audio.readframes(audio.getnframes())
    write_wave(root, scene, raw, scene["seconds"] + seconds)
    scene["reading_hold"] = seconds


def extend_reading(root, scene, frames):
    """Pad only the working audio, never the shared speech cache or a subtitle."""
    with wave.open(str(root / (scene["id"] + ".wav")), "rb") as audio:
        raw = audio.readframes(audio.getnframes())
    write_wave(root, scene, raw, (scene["frames"] + frames) / FPS)
    scene["reading_hold"] = round(scene.get("reading_hold", 0) + frames / FPS, 3)


def append_pause(root, scene):
    pause = scene.get("hold_seconds", 0)
    if not pause:
        return
    file = root / (scene["id"] + ".wav")
    with wave.open(str(file), "rb") as audio:
        raw = audio.readframes(audio.getnframes())
    scene["pause_start"] = scene["seconds"]
    write_wave(root, scene, raw, scene["seconds"] + pause)


def measure_loudness(root, filename):
    proc = subprocess.run(
        [
            executable("ffmpeg"),
            "-nostats",
            "-hide_banner",
            "-i",
            str(filename),
            "-vn",
            "-af",
            "loudnorm=I=-16:TP=-3:LRA=11:print_format=json",
            "-f",
            "null",
            "-",
        ],
        cwd=root,
        capture_output=True,
        check=True,
    )
    match = re.search(rb'\{[^{}]*"input_i"[^{}]*\}', proc.stderr)
    if not match:
        raise ValueError("无法测量音频响度")
    return json.loads(match[0])


def check_cues(scene):
    previous = 0
    cues = scene["cues"]
    for i, cue in enumerate(cues):
        start, end = cue["start"], cue["end"]
        if not (math.isfinite(start) and math.isfinite(end) and 0 <= start < end <= scene["seconds"] + 0.001):
            raise ValueError(f"{scene['id']} 字幕时间超出画面范围")
        if start < previous - 0.011 or not cue["text"].strip():
            raise ValueError(f"{scene['id']} 字幕为空或与上一句重叠")
        limit = cues[i+1]["start"] if i+1 < len(cues) else scene.get("pause_start", scene["seconds"])
        if limit <= start or end > limit + 0.011:
            raise ValueError(f"{scene['id']} 字幕重叠或跨越作答停顿")
        # Let the subtitle survive brief gaps without moving its measured onset.
        cue["end"] = min(limit, end + 0.25) if scene.get("role") else min(limit, end)
        previous = cue["end"]


def render_media(ctx):
    # MP4 muxers may mark a lone mov_text track as default despite -disposition 0.
    # Keep original slides clean in every player and ship SRT/VTT alongside them.
    slides = ctx.get("data", {}).get("course_mode") == "standard"
    root = ctx["root"]
    timeline, segments, elapsed = [], [], 0.0
    with wave.open(str(root / "narration.wav"), "wb") as audio:
        audio.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        for scene in ctx["scenes"]:
            sid = scene["id"]
            name = sid + ".mp4"
            if not (root / name).is_file():
                encode_scene(root, scene, root / name)
            segments.append(f"file '{name}'")
            with wave.open(str(root / (sid + ".wav")), "rb") as chunk:
                audio.writeframes(chunk.readframes(chunk.getnframes()))
            scene["start_seconds"] = round(elapsed, 3)
            check_cues(scene)
            for cue in scene["cues"]:
                timeline.append((stamp(scene["start_seconds"] + cue["start"]), stamp(scene["start_seconds"] + cue["end"]), cue["text"]))
            elapsed += scene["seconds"]
    srt = "".join(f"{i}\n{start} --> {end}\n{text}\n\n" for i, (start, end, text) in enumerate(timeline, 1))
    vtt = "WEBVTT\n\n" + "".join(
        f"{a.replace(',', '.')} --> {b.replace(',', '.')}\n{escape(text, quote=False)}\n\n"
        for a, b, text in timeline
    )
    (root / "subtitles.srt").write_text(srt, encoding="utf-8")
    (root / "subtitles.vtt").write_text(vtt, encoding="utf-8")
    (root / "parts.txt").write_text("\n".join(segments), encoding="ascii")
    filters = []
    if ctx["use_voice"]:
        measured = measure_loudness(root, "narration.wav")
        params = "loudnorm=I=-16:LRA=11:TP=-3"
        if all(
            math.isfinite(float(measured[k]))
            for k in ("input_i", "input_lra", "input_tp", "input_thresh", "target_offset")
        ):
            params += f":measured_I={measured['input_i']}:measured_LRA={measured['input_lra']}:measured_TP={measured['input_tp']}:measured_thresh={measured['input_thresh']}:offset={measured['target_offset']}:linear=true"
        filters = ["-af", params + f",aresample={RATE},apad,atrim=end_sample={round(elapsed * RATE)},asetpts=N/SR/TB"]
    command(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "concat",
            "-safe",
            "1",
            "-i",
            "parts.txt",
            "-i",
            "narration.wav",
            *([] if slides else ["-i", "subtitles.srt"]),
            "-map",
            "0:v",
            "-map",
            "1:a",
            *([] if slides else ["-map", "2:s"]),
            "-c:v",
            "copy",
            *filters,
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-ar",
            str(RATE),
            "-ac",
            "1",
            *([] if slides else [
                "-c:s", "mov_text", "-metadata:s:s:0", "language=zho",
                "-disposition:s:0", "default",
            ]),
            "-movflags",
            "+faststart",
            "video.mp4",
        ],
        root,
    )


def inspect_video(root):
    return json.loads(
        command(
            ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", "video.mp4"], root
        )
    )
