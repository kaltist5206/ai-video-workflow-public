import asyncio
import csv
import hashlib
import math
import json
import os
import re
import shutil
import time
import uuid
from graphlib import TopologicalSorter, CycleError
from pathlib import Path

import httpx
from PIL import ImageFont

from . import providers, delivery
from .generated import scene_asset, write_json, read_json, fingerprint
from .media_plan import assign_media
from .scene_briefs import smart_enabled
from .media_tools import check_tool
from .art_direction import direct
from . import review, final_audit
from .reuse import record_track, render_segment, voice_profile
from .local_voice import hash_file, local_readings
from .timeline import plan_events
from .teaching import resolve_diagram, visual_review
from .media import balance_caption, measure_loudness, finish_beat, extend_reading
from .frames import compose, font_path, load_image
from .media import inspect_video, render_media, stamp as stamp
from .planning import asset_names, estimate, plan, update_budget, material_issues

APP_VERSION = "1.16.0"
BASE = Path(__file__).resolve().parents[1]


def output_dir():
    return BASE / os.getenv("OUTPUT_DIR", "outputs")


def save(path, data):
    write_json(path, data)


def workflow_config():
    return json.loads(
        (BASE / os.getenv("WORKFLOW_CONFIG", "microcourse_workflow_v1.json")).read_text(
            encoding="utf-8-sig"
        )
    )


def order(config):
    nodes = {node["id"]: node for node in config["nodes"]}
    if len(nodes) != len(config["nodes"]) or not nodes:
        raise ValueError("节点 ID 须唯一且至少有一个节点")
    graph = {key: set() for key in nodes}
    for parent, child in config["edges"]:
        if parent not in nodes or child not in nodes:
            raise ValueError("连线引用未知节点")
        graph[child].add(parent)
    try:
        sequence = list(TopologicalSorter(graph).static_order())
    except CycleError as exc:
        raise ValueError("工作流存在循环") from exc
    seen = {}
    for key in sequence:
        kind = nodes[key]["type"]
        ancestors = set().union(*(seen[p] for p in graph[key]))
        if kind not in HANDLERS or not NEEDS[kind] <= ancestors:
            raise ValueError(f"节点类型或依赖错误：{key}")
        seen[key] = ancestors | {kind}
    if len({n["type"] for n in nodes.values()}) != len(nodes):
        raise ValueError("同一处理阶段只能出现一次")
    return [nodes[key] for key in sequence]


def preflight(sequence):
    types = {node["type"] for node in sequence}
    for tool, needed in [("ffmpeg", {"render", "narration"}), ("ffprobe", {"quality"})]:
        if needed & types:
            check_tool(tool)
    if types & {"visuals", "narration"}:
        return font_path()
    return None


def save_course(ctx):
    course = {**ctx["data"], **ctx["plan"], "scenes": ctx["scenes"]}
    # Keep the full page index private to the editable request. Exports contain
    # only the evidence used by the lesson, not identifiers from unused pages.
    if "curriculum" in course:
        course["curriculum"] = {k: v for k, v in course["curriculum"].items() if k != "fact_index"}
    save(ctx["root"] / "course.json", course)


def preserves_evidence(original, proposed):
    if not isinstance(proposed, str) or not 0 < len(proposed.strip()) <= 1500:
        return False
    pattern = r"[“「《][^”」》]+[”」》]|[A-Za-z0-9][A-Za-z0-9._-]*|[本上下]周[一二三四五六日天]|[零一二三四五六七八九十]+[点时分天次月日]|未成功|不成功|失败|成功|禁止|不能|不要"
    return re.findall(pattern, original) == re.findall(pattern, proposed)


async def storyboard(ctx):
    data = ctx["data"]
    draft = plan(data, ctx["base_files"], ctx["config"])
    scenes = draft["scenes"]
    ctx.update(plan=draft, scenes=scenes)
    # Preserve original wording by default. A short submission never triggers a provider.
    if (
        not ctx.get("frozen")
        and data.get("rewrite")
        and not draft["short_preview"]
        and os.getenv("DEEPSEEK_API_KEY")
    ):
        original = [s["voice"] for s in scenes]
        try:
            result = await providers.deepseek_generate(
                "逐镜润色中文旁白。保留原意、数字、术语和引号内原文，不补写界面事实。"
                + json.dumps(original, ensure_ascii=False),
                '{"narration":["逐镜旁白"]}',
            )
            revised = result.get("narration")
            if not isinstance(revised, list) or len(revised) != len(original):
                raise ValueError("脚本服务返回的镜头数有误。")
        except (ValueError, httpx.HTTPError) as exc:
            revised = original
            ctx["warnings"].append(providers.explain(exc, "脚本服务") + "，已保留原稿")
        for scene, line in zip(scenes, revised):
            if preserves_evidence(scene["voice"], line) and scene.get("role") not in ("作答", "揭晓"):
                scene.update(voice=line.strip(), estimated_seconds=estimate(line), seconds=estimate(line))
            elif line != scene["voice"]:
                ctx["warnings"].append(scene["id"] + " 润色涉及判断或关键字段，已保留原稿")
        update_budget(draft)
    if data.get("rewrite") and not draft["short_preview"] and not os.getenv("DEEPSEEK_API_KEY") and not ctx["frozen"]:
        ctx["warnings"].append("DeepSeek 未配置，已保留原稿")
    catalog = draft["asset_catalog"]
    for scene in scenes:
        item = ctx["overrides"].get(scene["id"], {})
        voice = item.get("voice") or ctx["frozen"].get(scene["id"]) or scene["voice"]
        scene.update(voice=voice, estimated_seconds=estimate(voice), seconds=estimate(voice))
        if "focus" in item:
            scene["focus"] = item["focus"]
        if item.get("asset"):
            name = item["asset"]
            scene["assets"] = [name, *scene["assets"][1:]]
            catalog[name] = hashlib.sha256(ctx["images"][name]).hexdigest()
            scene.update(source="upload", asset_ids=[catalog[n] for n in scene["assets"]])
        scene["pronunciations"] = {
            k: v for k, v in data.get("pronunciations", {}).items() if k in voice
        }
        scene["pronunciations"].update(item.get("pronunciations", {}))
    draft["material_issues"] = material_issues(scenes, dict(data, goal=draft["learning_goal"]))
    update_budget(draft)
    mode = "silent" if data.get("local_demo") else data.get("narrator", "auto")
    ctx["voice_service"] = providers.select_voice(mode, draft["short_preview"])
    ctx["use_voice"] = bool(ctx["voice_service"])
    if ctx["voice_service"] == "local":
        for scene in scenes:
            for term, spoken in local_readings(scene["voice"]).items():
                scene["pronunciations"].setdefault(term, spoken)
    settings = ctx["config"].get("timeline", {})
    if data.get("course_mode"):
        from .curriculum import direct_units, validation_notes
        direct_units(draft,data,ctx["config"],ctx["overrides"])
        draft["material_issues"]=validation_notes(data,draft,ctx["overrides"])
        update_budget(draft)
        ctx["warnings"].extend(draft.get("visual_plan",{}).get("checks",[]))
        save_course(ctx)
        return
    if settings.get("version") == 1:
        pause = float(settings.get("answer_pause_seconds", 2))
        if not math.isfinite(pause) or not 0 <= pause <= 10:
            raise ValueError("作答停顿应在 0 至 10 秒之间。")
        plan_events(scenes, pause)
    direct(draft, data, ctx["config"], ctx["overrides"])
    assign_media(draft, data, ctx["config"], ctx["overrides"])
    ctx["warnings"].extend(draft.get("visual_plan", {}).get("checks", []))
    save_course(ctx)


def progress(ctx, stage, index, scene):
    state = ctx["root"] / "job-state.json"
    if state.is_file():
        save(state, dict(status="running", stage=stage, current=index,
                         total=len(ctx["scenes"]), scene=scene["id"]))


async def narration(ctx):
    font = ImageFont.truetype(ctx["font"], 42)
    profile = voice_profile(ctx["voice_service"]) if ctx["use_voice"] else {}
    for index, scene in enumerate(ctx["scenes"], 1):
        progress(ctx, "配音与字幕", index, scene)
        await record_track(ctx, scene, font, profile)
        if ctx.get("voice_service") == "local":
            finish_beat(ctx["root"], scene, scene is ctx["scenes"][-1])
        extra = resolve_diagram(scene)
        if extra:
            before = scene["frames"]
            extend_reading(ctx["root"], scene, extra)
            if ctx["plan"].get("director_plan"):
                ctx.setdefault("repairs", []).append(review.reading(scene, before))
        if scene["timing"] == "estimated_alignment":
            ctx["warnings"].append(scene["id"] + " 缺少可靠字级对齐，已按实测音频总长估算，请复核字幕")
        for cue in scene["cues"]:
            cue["text"] = balance_caption(cue["text"], font)
    save_course(ctx)


async def visuals(ctx):
    library = {}
    historical = {}
    if ctx["parent"] and not ctx["config"].get("generated_media"):
        prior = ctx["root"].parent / ctx["parent"]
        if (prior / "course.json").exists():
            historical = {s["id"]: s for s in read_json(prior / "course.json")["scenes"]}
    for index, scene in enumerate(ctx["scenes"], 1):
        progress(ctx, "准备画面", index, scene)
        if scene.get("course_mode")=="standard":
            load_image(ctx["images"][scene["assets"][0]]).save(ctx["root"]/(scene["id"]+".png"))
            continue
        if scene.get("course_mode")=="simple": continue
        old = historical.get(scene["id"], {})
        old_file = old.get("generated_asset")
        if old_file and not scene["assets"] and re.fullmatch(r"S[0-9]{2,3}-illustration\.png", old_file):
            shutil.copyfile(prior / old_file, ctx["root"] / old_file)
            scene.update(generated_asset=old_file, source=old["source"])
        direction = scene.get("direction")
        if not direction or direction["selection"] == "auto":
            plan = scene.get("media_plan", {})
            if plan.get("seed_prompt"):
                # Isolate the still's provider receipt from the subsequent video task.
                first = {"id": scene["id"], "media_plan": {"kind": "image", "prompt": plan["seed_prompt"]}}
                await scene_asset(ctx, first, library)
                scene["first_frame_media"] = first["generated_media"]
            await scene_asset(ctx, scene, library)
        if direction:
            if direction.get("diagram"):
                scene["source"] = "diagram"
                continue
            if scene.get("motion_asset"):
                direction.pop("prop", None)
                direction.update(layout="clip", name="场景短片", art=[])
            elif scene.get("generated_asset") and not (
                scene["source"] == "reference" and (direction["layout"] in ("transfer", "shelve") or direction.get("prop"))
            ):
                direction.pop("prop", None)
                sha = fingerprint(ctx["root"] / scene["generated_asset"])
                art = dict(key="generated:" + sha, label="生成场景图", sha256=sha)
                if direction["layout"] == "sequence":
                    direction.update(name="步骤与生成插画", art=[art])
                else:
                    direction.update(layout="establish", name="场景全景", art=[art])
            else:
                # Prefer a local action over freezing the reference when a motion job fails.
                scene.pop("generated_asset", None)
                if scene.get("generated_media"):
                    scene["generated_media"]["fallback"] = "illustration"
                scene["source"] = "illustration"
            continue
        pictures = [load_image(ctx["images"][name]) for name in scene["assets"]]
        if scene.get("generated_asset"):
            pictures.append(load_image((ctx["root"] / scene["generated_asset"]).read_bytes()))
        frame = compose(scene, pictures, ctx["data"]["title"], ctx["font"])
        frame.save(ctx["root"] / (scene["id"] + ".png"))
    save_course(ctx)


async def render(ctx):
    for index, scene in enumerate(ctx["scenes"], 1):
        progress(ctx, "合成镜头", index, scene)
        await render_segment(ctx, scene)
    if (ctx["root"] / "job-state.json").exists():
        save(ctx["root"] / "job-state.json", dict(status="running", stage="合成整片并校验字幕"))
    await asyncio.to_thread(render_media, ctx)
    from .lesson import locate_pages

    locate_pages(ctx["plan"])
    save_course(ctx)
    if ctx["data"].get("course_mode") or (ctx["data"]["duration"] == "5-10分钟" and not ctx["plan"]["short_preview"]):
        ctx["chapters"] = delivery.chapters(ctx["root"], ctx["scenes"])
        if not ctx["chapters"] and not ctx["data"].get("course_mode"):
            ctx["warnings"].append("长课缺少章节标记，可在步骤行首写“案例”“练习”“反馈”等标题")
    if ctx["use_voice"] or ctx["data"].get("export_screening"):
        try:
            ctx["screening"] = await asyncio.to_thread(delivery.screening, ctx)
        except (OSError, RuntimeError, ValueError):
            ctx["warnings"].append("放映版导出失败，请检查 FFmpeg 的 libass 和字体。可下载可选字幕版与 SRT")


def spreadsheet_text(value):
    # Excel can evaluate user-authored text as a formula when opening a CSV.
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value


async def quality(ctx):
    info = await asyncio.to_thread(inspect_video, ctx["root"])
    streams = {s["codec_type"] for s in info["streams"]}
    expected = sum(s["seconds"] for s in ctx["scenes"])
    actual = float(info["format"]["duration"])
    video = next((s for s in info["streams"] if s["codec_type"] == "video"), {})
    max_lines = max(len(cue["text"].splitlines()) for scene in ctx["scenes"] for cue in scene["cues"])
    expected_frames = sum(scene["frames"] for scene in ctx["scenes"])
    video_frames = int(video.get("nb_frames") or 0)
    captions_ok = "subtitle" in streams
    if ctx["data"].get("course_mode") == "standard":
        captions_ok = "subtitle" not in streams and all(
            (ctx["root"] / name).is_file() and (ctx["root"] / name).stat().st_size > 0
            for name in ("subtitles.srt", "subtitles.vtt")
        )
    passed = (
        {"video", "audio"} <= streams and captions_ok
        and abs(expected - actual) < 0.3
        and video_frames == expected_frames
        and max_lines <= 2
    )
    draft = ctx["plan"]
    low, high = draft["target_range"]
    issues = list(draft["material_issues"]) + ctx.get("warnings", [])
    gap = 0 if low is None else round(actual - low if actual < low else actual - high if actual > high else 0, 2)
    if gap:
        advice = "请增加一个判断案例或核对结果。" if gap < 0 else "请精简次要步骤或分成两课。"
        issues.append(f"成片 {actual:.1f} 秒，所选时长为 {low} 至 {high} 秒。{advice}")
    if ctx.get("chapters") and not ctx["data"].get("course_mode") and not any(
        first.get("hold_seconds") and second.get("role") == "揭晓"
        for first, second in zip(ctx["scenes"], ctx["scenes"][1:])
    ):
        issues.append("长课尚无作答停顿，请分别填写练习和反馈")
    if not passed:
        status = "技术检查失败"
    elif (low is not None and actual < low) or draft["short_preview"]:
        status = "短预览"
    elif not ctx["use_voice"]:
        status = "静音预览"
    elif draft["material_issues"]:
        status = "待补材料"
    elif issues:
        status = "待复核"
    else:
        status = "待业务试映"
    if issues:
        next_action = issues[0]
    elif ctx["use_voice"]:
        next_action = "请业务同事核对素材、字幕和发音，再进行员工试映。"
    else:
        next_action = "请先静音试看片中的重点和字幕是否读得清。"
    mastering = {}
    if ctx["use_voice"]:
        level = await asyncio.to_thread(measure_loudness, ctx["root"], "video.mp4")
        loudness, peak = float(level["input_i"]), float(level["input_tp"])
        mastering = dict(
            integrated_lufs=loudness,
            true_peak_dbtp=peak,
            passes=math.isfinite(loudness) and abs(loudness + 16) <= 2 and peak <= -1.5,
        )
        if not mastering["passes"]:
            status = "待音量复核"
    media_records = [
        dict(s[key], start=s["start_seconds"], duration=s["seconds"])
        for s in ctx["scenes"]
        for key in ("first_frame_media", "generated_media")
        if key in s
    ]
    fallback = list(dict.fromkeys(m["scene"] for m in media_records if m["status"] == "已降级"))
    fixture = [m["scene"] for m in media_records if m["mode"] == "fixture" and m.get("file")]
    live = [m["scene"] for m in media_records if m["mode"] == "live" and m.get("file")]
    visual = visual_review(ctx["scenes"])
    audit = review.report(ctx, visual)
    if audit:
        issues.extend(audit["review"])
    if fallback:
        issues.append("这些镜头采用了备用画面，请核对 " + "、".join(fallback))
    if fixture:
        issues.append("包含模拟素材，仅限联调使用")
    exercises = review.exercise_timeline(ctx["scenes"])
    for exercise in exercises:
        if exercise["reveal_start"] is None:
            issues.append(exercise["scene_id"] + " 停顿后缺少明确的揭晓镜头，请补充答案和理由。")
        elif exercise["answer_linked"] is False:
            issues.append(exercise["scene_id"] + " 未能将答案对应到选项，请核对选项字母和理由。")
        if not exercise["subtitles_clear"]:
            issues.append(exercise["scene_id"] + " 字幕进入作答区间，请检查。")
    final = await asyncio.to_thread(
        final_audit.inspect, ctx["root"], ctx["scenes"], ctx["use_voice"], bool(ctx.get("screening"))
    )
    for finding in final["issues"]:
        issues.append(f"{finding['scene']}（{finding['second']:.2f} 秒）{finding['problem']}")
    if not passed:
        next_action = "请检查画面、声音与字幕轨道后重新合成。"
    elif mastering and not mastering["passes"]:
        next_action = "请检查本片响度和真峰值，修正后重新导出。"
    elif issues:
        next_action = issues[0]
        if status == "待业务试映":
            status = "待复核"
    candidate = bool(passed and ctx.get("screening") and mastering.get("passes") and not issues
                     and not draft["short_preview"] and not gap)
    save(
        ctx["root"] / "qa_report.json",
        dict(
            course_mode=ctx["data"].get("course_mode"),
            passed=passed,
            screening_candidate=candidate,
            human_approved=False,
            screening=ctx.get("screening"),
            chapters=ctx.get("chapters", []),
            mastering=mastering,
            generated_media=media_records,
            visual_review=visual,
            director_plan=draft.get("director_plan"),
            auto_review=audit,
            final_audit=final,
            illustrations=[
                dict(scene=s["id"], start=s["start_seconds"], duration=s["seconds"], **s["direction"])
                for s in ctx["scenes"]
                if s.get("direction")
            ],
            media_acceptance=dict(
                live_assets=live,
                offline_assets=fixture,
                fallback_scenes=fallback,
                human_review="待编导看片" if media_records else "无生成素材",
            ),
            media_estimate=draft.get("media_estimate"),
            voice_provider=ctx.get("voice_service"),
            timecoded_events=[
                dict(scene=s["id"], start_seconds=s["start_seconds"], events=s.get("events", []))
                for s in ctx["scenes"]
            ],
            delivery_label="有声候选" if ctx["use_voice"] else "静音预览",
            playable=passed,
            seconds=actual,
            streams=sorted(streams),
            voice_mode="tts" if ctx["use_voice"] else "silent_preview",
            publication_status=status,
            material_issues=draft["material_issues"],
            exercise_timeline=exercises,
            pronunciation_checks=review.pronunciation_checks(ctx["scenes"]) if ctx["use_voice"] else [],
            learning_goal=draft["learning_goal"],
            estimated_seconds=draft["estimated_seconds"],
            target_range=[low, high],
            target_seconds=draft["target_seconds"],
            delta_from_target=round(actual - draft["target_seconds"], 2),
            delta_from_range=gap,
            teaching_issues=issues,
            next_action=next_action,
            technical=dict(
                width=video.get("width"),
                height=video.get("height"),
                frame_rate=video.get("avg_frame_rate"),
                expected_frames=expected_frames,
                video_frames=video_frames,
                max_subtitle_lines=max_lines,
                timeline_error_seconds=round(actual - expected, 3),
            ),
            manual_checks=[
                "手机横屏检查定位、按钮和状态字",
                "试听五句并核对部门名、数字和缩写",
                "五人试映并记录独立完成和指出证据的人数",
            ],
            evidence=[
                {
                    k: s[k]
                    for k in (
                        "id",
                        "ref",
                        "unit_id",
                        "step_id",
                        "purpose",
                        "assets",
                        "asset_ids",
                        "source",
                        "focus",
                        "timing",
                    ) if k in s
                }
                for s in ctx["scenes"]
            ],
        ),
    )
    with (ctx["root"] / "review.csv").open("w", encoding="utf-8-sig", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(
            [
                "应用版本",
                "片名",
                "镜头",
                "绝对时码",
                "当前画面",
                "预期理解",
                "问题",
                "归属节点",
                "修改",
                "复验结果",
            ]
        )
        for r in final["issues"]:
            writer.writerow([
                APP_VERSION, spreadsheet_text(ctx["data"]["title"]), r["scene"], stamp(r["second"]),
                "", "", r["problem"], r["node"], "", "待复核",
            ])
        for r in (audit or {}).get("repairs", []):
            writer.writerow([
                APP_VERSION, spreadsheet_text(ctx["data"]["title"]), r["scene"], r["timecode"],
                r["before"], r["after"], r["problem"], "自动审片", r["action"], "机器复验完成，待人工看片",
            ])
        for scene in ctx["scenes"]:
            for ev in scene.get("events") or [dict(kind="static", start=0)]:
                target = ev.get("anchor") or scene["screen"] or scene["step"]
                writer.writerow(
                    [
                        APP_VERSION,
                        spreadsheet_text(ctx["data"]["title"]),
                        scene["id"],
                        stamp(scene["start_seconds"] + ev["start"]),
                        spreadsheet_text(target),
                        scene.get("role", scene["purpose"]),
                        "",
                        "画面与时间轴",
                        "",
                        "待人工看片",
                    ]
                )
    if passed and ctx.get("screening"):
        try:
            await asyncio.to_thread(delivery.package, ctx["root"], bool(ctx.get("chapters")))
        except (OSError, RuntimeError, ValueError):
            message = "封面或打包失败，请直接下载放映版和独立字幕"
            ctx["warnings"].append(message)
            report = read_json(ctx["root"] / "qa_report.json")
            report["teaching_issues"].append(message)
            report["next_action"] = message
            save(ctx["root"] / "qa_report.json", report)
    if not passed:
        raise ValueError("成片轨道或时长校验失败。")


HANDLERS = dict(storyboard=storyboard, narration=narration, visuals=visuals, render=render, quality=quality)
NEEDS = dict(
    storyboard=set(),
    narration={"storyboard"},
    visuals={"storyboard"},
    render={"visuals", "narration"},
    quality={"render"},
)


class ProjectError(RuntimeError):
    def __init__(self, message, job):
        super().__init__(message)
        self.job = job


def prepare_project(data, files, *, parent=None, overrides=None, extra_files=(), frozen=None, config=None):
    config = config or workflow_config()
    sequence = order(config)
    preflight(sequence)
    if data.get("course_mode") in ("simple","standard"):
        if data.get("media_mode")!="existing" or data.get("rewrite") or any(set(change)-{"voice","pronunciations"} for change in (overrides or {}).values()):
            raise ValueError("标准与精简模式仅支持修改旁白和读音。换页或改图请更新源材料。")
    plan(data, files, config)
    all_files = [*files, *extra_files]
    names = asset_names(all_files)
    for _, content in all_files:
        load_image(content)
    root = output_dir() / uuid.uuid4().hex
    root.mkdir(parents=True)
    save(root / "config.json", config)
    assets = root / "assets"
    assets.mkdir()
    manifest = []
    for name, (_, content) in zip(names, all_files):
        key = hashlib.sha256(content).hexdigest()
        (assets / key).write_bytes(content)
        manifest.append(dict(name=name, sha256=key))
    save(
        root / "request.json",
        dict(
            data=data,
            assets=manifest,
            base_count=len(files),
            parent=parent,
            overrides=overrides or {},
            frozen=frozen or {},
            config=config,
        ),
    )
    return root


async def create_project(data, files, **options):
    root = prepare_project(data, files, **options)
    await execute_project(root)
    return root


async def execute_project(root):
    started = time.monotonic()
    req = read_json(root / "request.json")
    config, data, parent = req["config"], req["data"], req["parent"]
    if (root / "mcp.json").exists() and data.get("media_mode") == "smart" and not smart_enabled():
        raise ValueError("本机已关闭 MCP 自动生成素材，未连接外部服务。")
    sequence = order(config)
    face = preflight(sequence)
    all_files = [(a["name"], (root / "assets" / a["sha256"]).read_bytes()) for a in req["assets"]]
    names = [name for name, _ in all_files]
    files = all_files[: req["base_count"]]
    overrides, frozen = req["overrides"], req["frozen"]
    if (root / "course.json").is_file():
        frozen = {s["id"]: s["voice"] for s in read_json(root / "course.json")["scenes"]}
    ctx = dict(
        config=config,
        root=root,
        data=data,
        base_files=files,
        images=dict(zip(names, (b for _, b in all_files))),
        font=face,
        parent=parent,
        overrides=overrides or {},
        frozen=frozen or {},
        cache=output_dir() / ".cache",
        version=APP_VERSION,
        reuse={},
        warnings=[],
    )
    if face:
        p = Path(face)
        ctx["font_digest"] = hash_file(str(p), p.stat().st_size, p.stat().st_mtime_ns)
    count_path = root / "request-counts.json"

    class RequestCounts(dict):
        def __setitem__(self, key, value):
            super().__setitem__(key, value)
            save(count_path, self)

    events = []
    counts = RequestCounts(read_json(count_path) if count_path.exists() else ({} if parent else data.get("planning_calls",{})))
    token = providers.provider_counts.set(counts)
    stages = dict(
        storyboard="脚本生成", narration="配音", visuals="画面处理", render="视频合成", quality="成片检查"
    )
    try:
        for node in sequence:
            tick = time.monotonic()
            if (root / "job-state.json").exists():
                save(root / "job-state.json", dict(status="running", stage=stages[node["type"]]))
            event = dict(node=node["id"], type=node["type"], status="running")
            events.append(event)
            try:
                await HANDLERS[node["type"]](ctx)
            except Exception as exc:
                event.update(status="failed", error=type(exc).__name__)
                if isinstance(exc, httpx.HTTPError):
                    reason = providers.explain(exc)
                elif isinstance(exc, (ValueError, RuntimeError)):
                    reason = str(exc)
                else:
                    reason = f"处理失败（{type(exc).__name__}）"
                raise ProjectError(
                    f"{stages[node['type']]}：{reason}。任务编号 {root.name}", root.name
                ) from exc
            else:
                event["status"] = "completed"
            finally:
                event["elapsed_seconds"] = round(time.monotonic() - tick, 3)
                save(
                    root / "workflow_run.json",
                    dict(
                        version=config.get("version"),
                        app_version=APP_VERSION,
                        config_version=config.get("version"),
                        events=events,
                        provider_requests=counts,
                        reuse=ctx["reuse"],
                        warnings=ctx["warnings"],
                        parent=parent,
                        elapsed_seconds=round(time.monotonic() - started, 3),
                    ),
                )
    finally:
        providers.provider_counts.reset(token)
    return root
