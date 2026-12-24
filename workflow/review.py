"""Local editing safeguards. Re-encode only from assets already available in the job."""

import re
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from .cache import copy_file
from .media import FPS, command, stamp
from .media_tools import REVIEW_FILTER, MediaToolError, check_tool
from .relations import KINDS


def correction(s, code, problem, action, before, after, at=0):
    return dict(
        scene=s["id"],
        code=code,
        problem=problem,
        action=action,
        before=before,
        after=after,
        frame=at,
    )


def reading(s, before):
    plan = s["direction"]["diagram"]
    frozen = plan["events"][-1]["frame"] + plan["settle_frames"]
    return correction(
        s,
        "reading",
        "结论停留不足",
        "只延长尾帧及静音，字幕和原声不延长",
        f"{max(0, before - frozen) / FPS:.2f} 秒",
        f"{(s['frames'] - frozen) / FPS:.2f} 秒",
        plan["events"][-1]["frame"],
    )


def refine(s):
    """Don't cut to a redundant insert when an adjacent shot already covers it."""
    d = s.get("direction", {})
    note = s.get("directing", {})
    if (
        not note
        or note["locked"]
        or d.get("layout") != "story"
        or d.get("prop")
        or s.get("fields")
        or s.get("generated_asset")
        or s.get("motion_asset")
    ):
        return
    if d["framing"] == "重点提取":
        d["art"] = []
        d.pop("cut_frame", None)
        return
    if not d["art"]:
        return
    nearby = note.get("nearby", [])
    before = "、".join(a["label"] for a in d["art"])
    keep = [a for a in d["art"] if a["key"] not in nearby]
    if len(keep) == len(d["art"]):
        return
    at = d.get("cut_frame", 0) if keep and keep[0] == d["art"][0] else 0
    d["art"] = keep
    d.pop("cut_frame", None)
    if not keep:
        note["framing"] = d["framing"] = "重点提取"
        note["reason"] = "邻近镜头已经使用相同插画，改为按旁白分句强调"
    return correction(
        s,
        "repeat",
        "相邻段落重复插画",
        "保留不同的插画" if keep else "改用分句强调",
        before,
        keep[0]["label"] if keep else "重点提取",
        at,
    )


def inspect_segment(path, poster, s):
    """Decode, including cache hits. Bound stdout even if a corrupt entry is overlong."""
    mode = check_tool("ffmpeg")["review_mode"]
    if s.get("direction"):
        try:
            with Image.open(poster) as image:
                image.verify()
        except (OSError, ValueError, SyntaxError):
            return "预览图损坏或缺失"
    try:
        pixels = command(
            [
                "ffmpeg",
                "-v",
                "error",
                "-xerror",
                "-i",
                path.name,
                "-an",
                "-vf",
                REVIEW_FILTER,
                *mode,
                "-frames:v",
                str(s["frames"] + 1),
                "-f",
                "rawvideo",
                "-",
            ],
            path.parent,
        )
    except MediaToolError:
        raise
    except (RuntimeError, OSError) as exc:
        if any(k in str(exc) for k in ("Unrecognized option", "Option not found", "No such filter")):
            raise MediaToolError("FFmpeg 缺少单镜检查所需参数或滤镜，请更新完整包并重启 MCP。") from exc
        return "视频片段无法解码"
    size = 32 * 18
    if len(pixels) != s["frames"] * size:
        return f"应有 {s['frames']} 帧，解码得到 {len(pixels) // size} 帧"
    if s.get("direction") and not (s.get("motion_asset") or s.get("generated_asset") or s["assets"]):
        if any(max(pixels[i : i + size]) < 8 for i in range(0, len(pixels), size)):
            return "本地图解出现全黑帧"
        plan = s["direction"].get("diagram", {})
        marks = [e["frame"] for e in plan.get("events", [])]
        # A frozen but decodable cache hit is just as unhelpful. Test the drawing area
        # only for animations which must accumulate visibly different states.
        if (
            plan.get("kind") in (*KINDS, "outline", "detail")
            and len(marks) > 1
            and marks[-1] - marks[0] >= FPS // 2
        ):

            def body(n):
                start = n * size
                return pixels[start + 32 * 3 : start + 32 * 15]

            first = body(marks[0])
            if not any(abs(a - b) > 8 for n in (marks[-1], s["frames"] - 1) for a, b in zip(first, body(n))):
                return "多阶段图解未检测到画面变化"


def verify(ctx, s, path, poster, build):
    """One bounded, local retry under the segment lock. Never write through old hard links."""
    if not ctx.get("plan", {}).get("director_plan"):
        return False
    issue = inspect_segment(path, poster, s)
    if issue:
        with TemporaryDirectory(dir=path.parent) as temp:
            clip, still = Path(temp) / "segment.mp4", Path(temp) / "poster.jpg"
            build(clip, still)
            remaining = inspect_segment(clip, still, s)
            if remaining:
                raise ValueError(f"{s['id']} 单镜重制后仍未通过检查，{remaining}。")
            if s.get("direction"):
                copy_file(still, poster)
            copy_file(clip, path)
        ctx.setdefault("repairs", []).append(
            correction(
                s,
                "decode",
                issue,
                "单镜本地重制并重新解码",
                issue,
                f"{s['frames']} 帧通过",
            )
        )
    ctx.setdefault("decoded", {})[s["id"]] = s["frames"]
    return bool(issue)


def exercise_timeline(scenes):
    """Absolute, half-open intervals. Scene starts and suggested samples aren't pause starts."""
    rows = []
    for index, s in enumerate(scenes):
        if not s.get("hold_seconds") or s.get("pause_start") is None or "start_seconds" not in s:
            continue
        start = s["start_seconds"]
        pause = round(start + s["pause_start"], 3)
        end = round(start + s["seconds"], 3)
        following = scenes[index + 1] if index + 1 < len(scenes) else {}
        answer = following if following.get("role") == "揭晓" else {}
        reveal = answer.get("start_seconds")
        before = scenes[index - 1] if index else {}
        stem = before if before.get("direction", {}).get("diagram", {}).get("kind") == "prompt" else s
        options = any(f.get("anchor") == "A：" for f in s.get("fields", []))
        cues = answer.get("cues", [])
        rows.append(
            dict(
                scene_id=s["id"],
                question_start=stem.get("start_seconds", start),
                options_start=start if options else None,
                pause_start=pause,
                pause_end=end,
                pause_seconds=round(end - pause, 3),
                reveal_scene_id=answer.get("id"),
                reveal_start=reveal,
                reveal_subtitle_start=round(reveal + cues[0]["start"], 3)
                if cues and reveal is not None
                else None,
                subtitles_clear=all(round(start + c["end"], 3) <= pause for c in s.get("cues", []))
                and (reveal is None or reveal >= end),
                answer_linked=bool(answer.get("answer_option")) if options else None,
            )
        )
    return rows


def pronunciation_checks(scenes):
    """Return cue-level listening targets, never a claim about the audio's pronunciation."""
    rows = []
    for scene in scenes:
        aliases = scene.get("pronunciations", {})
        seen = set()
        for cue in scene.get("cues", []):
            text = cue["text"].replace("\n", "")
            words = re.findall(r"(?<![A-Za-z0-9_])[A-Za-z]{2,20}(?![A-Za-z0-9_])|C\+\+", text)
            words += re.findall(r"(?<![A-Za-z0-9])[A-Za-z]+[-_]?\d+[A-Za-z0-9_-]*", text)
            for term in dict.fromkeys([*words, *aliases]):
                if term in seen or term not in text or re.fullmatch(r"[A-F]：|(?:正确)?答案.*", term):
                    continue
                seen.add(term)
                rows.append(
                    dict(
                        scene_id=scene["id"],
                        term=term,
                        reading=aliases.get(term),
                        cue_start=round(scene["start_seconds"] + cue["start"], 3),
                    )
                )
    return rows


def text_runs(scenes):
    """Flag repeated local typography after artwork changes, including on older exports."""
    rows = []
    run = []
    for s in [*scenes, {}]:
        d = s.get("direction", {})
        if (
            d.get("framing") == "重点提取"
            and d.get("layout") == "story"
            and not any(s.get(k) for k in ("motion_asset", "generated_asset", "assets", "fields"))
            and "start_seconds" in s
            and "seconds" in s
        ):
            run.append(s)
            continue
        if len(run) >= 3:
            rows.append(
                dict(
                    first=run[0]["id"],
                    last=run[-1]["id"],
                    count=len(run),
                    start=run[0]["start_seconds"],
                    end=round(run[-1]["start_seconds"] + run[-1]["seconds"], 3),
                )
            )
        run.clear()
    return rows


def report(ctx, visual):
    if not ctx["plan"].get("director_plan"):
        return None
    scenes = {s["id"]: s for s in ctx["scenes"]}
    repairs = []
    for r in ctx.get("repairs", []):
        start = scenes[r["scene"]]["start_seconds"] + r["frame"] / FPS
        repairs.append(dict(r, timecode=stamp(start), seconds=round(start, 3)))
    checks = ctx.get("decoded", {})
    runs = text_runs(ctx["scenes"])
    alerts = [
        f"{r['first']}–{r['last']}（{r['start']:.2f}–{r['end']:.2f} 秒）连续 {r['count']} 镜为文字强调，请核对是否适合改为总览和分步讲解，或补充相关插画。"
        for r in runs
    ]
    return dict(
        checked_scenes=len(checks),
        checked_frames=sum(checks.values()),
        repairs=sorted(repairs, key=lambda r: r["seconds"]),
        text_runs=runs,
        review=visual["review"] + alerts,
        requires_human_review=True,
        scope="本地单镜解码、图解停留、邻近插画及多阶段动画的画面变化。业务事实、发音和试映须人工确认。",
    )
