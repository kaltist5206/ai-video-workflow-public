"""Inspect the encoded delivery, independently of the editable plan and segment cache."""
from array import array
from html import escape
import math
import subprocess
import sys
import tempfile

from PIL import Image, ImageChops

from .media import FPS, stamp
from .media_tools import check_tool, executable

W, H, RATE = 128, 72, 8000


def blocks(root, filename, video):
    # Keep memory bounded even for long lessons. Use one audio window per video frame.
    if video:
        opts = ["-map", "0:v:0", "-vf", f"scale={W}:{H}:flags=area,format=gray",
                *check_tool("ffmpeg")["review_mode"], "-f", "rawvideo"]
        size = W * H
    else:
        opts = ["-map", "0:a:0", "-ac", "1", "-ar", str(RATE), "-f", "s16le"]
        size = 2 * RATE // FPS
    args = [executable("ffmpeg"), "-v", "error", "-nostdin", "-xerror", "-i", filename, *opts, "-"]
    with tempfile.TemporaryFile() as err, subprocess.Popen(
        args, cwd=root, stdout=subprocess.PIPE, stderr=err
    ) as proc:
        try:
            while data := proc.stdout.read(size):
                yield data
        finally:
            proc.stdout.close()
        if proc.wait():
            raise RuntimeError("成片解码失败")


def audio_levels(root, file):
    levels = []
    for data in blocks(root, file, False):
        samples = array("h", data)
        if sys.byteorder != "little":
            samples.byteswap()
        rms = math.sqrt(sum(v*v for v in samples) / len(samples))
        levels.append(round(20 * math.log10(max(.01, rms) / 32768), 1))
    return levels


def subtitle_check(root, scenes, flag):
    expected = [(s, stamp(s["start_seconds"] + c["start"]), stamp(s["start_seconds"] + c["end"]),
                 c["text"], c["start"]) for s in scenes for c in s["cues"]]
    checks = {}
    for ext in ("srt", "vtt"):
        path = root / ("subtitles." + ext)
        raw = path.read_text("utf-8-sig") if path.is_file() else ""
        entries = raw.strip().split("\n\n")
        header = ext == "srt" or entries.pop(0) == "WEBVTT"
        valid = header and len(entries) == len(expected)
        for i, (scene, a, b, text, at) in enumerate(expected):
            line = f"{a} --> {b}"
            value = (f"{i+1}\n{line}\n{text}" if ext == "srt" else
                     line.replace(",", ".") + "\n" + escape(text, quote=False))
            if i >= len(entries) or entries[i] != value:
                flag(scene, at, "字幕", f"{ext.upper()} 第 {i+1} 条与成片时间轴或原句不一致")
                valid = False
                break
        else:
            if not valid:
                flag(scenes[0], 0, "字幕", f"{ext.upper()} 文件头或条数异常")
        checks[ext] = dict(matches=valid, count=len(entries))
    return checks


def inspect(root, scenes, voiced, screening):
    file = "screening.mp4" if screening else "video.mp4"
    issues, pauses, shots = [], [], []
    expected = sum(s["frames"] for s in scenes)

    def flag(s, at, node, problem):
        issues.append(dict(scene=s["id"], second=round(s["start_seconds"] + at, 3),
                           node=node, problem=problem))

    report = dict(file=file, expected_frames=expected, decoded_frames=0, audio_seconds=None,
                  complete=False, issues=issues, pauses=pauses, scenes=shots,
                  human_review="待人工全片听看、业务核对与学习试验",
                  scope="放映文件逐帧缩略亮度与动画变化、每40毫秒音频能量、SRT/VTT 全量核对。不能判断发音、语义或画面遮挡。")
    current = scenes[0]
    try:
        report["captions"] = subtitle_check(root, scenes, flag)
        levels = audio_levels(root, file)
        report["audio_seconds"] = len(levels) / FPS
        if abs(len(levels) - expected) > 2:
            flag(scenes[-1], 0, "音频", "解码音频与目标帧数相差超过两个检测窗口")
        frames = blocks(root, file, True)
        total = 0
        for current in scenes:
            s = current
            start = total
            duration = s["frames"]
            pic = None
            events = {e["frame"]: e for e in s.get("events", []) if e.get("draw_frames")}
            changed, targets = [], {}
            blank = 0
            previous_sample = None
            changes = 0
            direction = s.get("direction", {})
            expect_motion = (direction.get("sequence_board") or s.get("motion_asset")
                             or len(direction.get("diagram", {}).get("events", [])) > 1)
            for f in range(duration):
                raw = next(frames, None)
                if raw is None or len(raw) != W*H:
                    raise ValueError("帧数不足")
                total += 1
                report["decoded_frames"] = total
                prior = pic
                pic = Image.frombytes("L", (W, H), raw)
                if f % 5 == 0 or f == duration - 1:
                    body = pic.crop((0, 9, W, 58))
                    if previous_sample is not None:
                        delta = ImageChops.difference(previous_sample, body)
                        if sum(delta.histogram()[16:]) >= 5:
                            changes += 1
                    previous_sample = body
                if pic.getextrema()[1] < 10:
                    blank += 1
                    if blank == 3:
                        flag(s, (f - 2) / FPS, "画面", "连续黑帧，请核对原画与转场")
                else:
                    blank = 0
                if f in events:
                    ev = events[f]
                    end = f + ev["draw_frames"] - 1
                    targets[end] = (prior if prior is not None else pic, ev)
                    if ev["timing_source"] == "estimate":
                        flag(s, f / FPS, "简笔画", "未匹配口播锚点，请核对估计落笔时间")
                if f in targets:
                    before, ev = targets[f]
                    # Exclude changing captions, titles and step labels.
                    diff = ImageChops.difference(before, pic).crop((12, 22, 116, 52))
                    pixels = sum(diff.histogram()[12:])
                    if pixels < 2:
                        flag(s, ev["start"], "简笔画", "落笔区变化过小，请核对重叠、过早出现或冻结")
                    changed.append(dict(anchor=ev["anchor"], start=round(s["start_seconds"] + ev["start"], 3),
                                        end=round(s["start_seconds"] + (f+1)/FPS, 3), changed_pixels=pixels))
            if expect_motion and duration >= FPS and not changes:
                flag(s, 0, "画面", "预期有动作的区域未检测到变化，请核对是否冻结")
            track = levels[start:total]
            if voiced:
                for c in s["cues"]:
                    a, b = round(c["start"] * FPS), round(c["end"] * FPS)
                    if b-a >= 8 and max(track[a:b], default=-120) < -48:
                        flag(s, c["start"], "音频", "字幕区间持续近静音，请核对是否漏读")
            if s.get("hold_seconds") and s.get("pause_start") is not None:
                a = round(s["pause_start"] * FPS)
                # Exclude the codec boundary windows, record the measured interval.
                core = track[a+1:duration-1]
                quiet = bool(core) and max(core) <= -42
                pauses.append(dict(scene=s["id"], start=(start+a+1)/FPS, end=(total-1)/FPS,
                                   max_rms_dbfs=max(core, default=None), quiet=quiet))
                if not quiet:
                    flag(s, a/FPS, "作答", "停顿内检测到声音或缺少足够音频样本")
            shots.append(dict(scene=s["id"], start=start/FPS, frames=duration, strokes=changed,
                              body_change_samples=changes,
                              max_rms_dbfs=max(track, default=None)))
        for _ in frames:
            total += 1
        report["decoded_frames"] = total
        report["complete"] = total == expected and abs(expected - len(levels)) <= 2
        if total != expected:
            flag(current, 0, "解码", "成片实际帧数不符")
    except (OSError, ValueError, RuntimeError):
        flag(current, 0, "整片检查", "文件或解码异常，未完成全部检查")
    report["checks_clear"] = report["complete"] and not issues
    return report
