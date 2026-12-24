import asyncio
import json
import os
import uuid
import re
from contextlib import asynccontextmanager
from datetime import datetime
from html import escape

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile, Query
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from PIL import UnidentifiedImageError

from workflow.engine import (
    APP_VERSION,
    BASE,
    ProjectError,
    create_project,
    prepare_project,
    order,
    output_dir,
    preflight,
    workflow_config,
)
from workflow.planning import focus_region, plan
from workflow.jobs import JobQueue
from workflow import providers, studio
from workflow.local_voice import local_ready
from workflow.media_tools import MediaToolError
from workflow.art_direction import ART, valid_art
from workflow.generated import read_json, video_settings

load_dotenv(BASE / ".env", encoding="utf-8-sig")


def check_environment(app):
    try:
        preflight(order(workflow_config()))
    except (ValueError, OSError, KeyError) as exc:
        app.state.setup_error = str(exc)
        app.state.media_error = isinstance(exc, MediaToolError)
    else:
        app.state.setup_error = ""
        app.state.media_error = False
        app.state.queue.recover(output_dir())


@asynccontextmanager
async def lifespan(app):
    app.state.queue = JobQueue()
    check_environment(app)
    try:
        yield
    finally:
        await app.state.queue.stop()


app = FastAPI(title="AI 微课视频工作流", version=APP_VERSION, lifespan=lifespan)
app.include_router(studio.router)
app.mount("/static", StaticFiles(directory=BASE / "web"), name="static")

PUBLIC = {
    "delivery.zip": "打包下载 · 放映版、封面和字幕",
    "cover.jpg": "课程封面",
    "screening.mp4": "放映版 MP4 · 字幕常显",
    "video.mp4": "MP4 视频 · 无固定字幕",
    "chapters.json": "章节时间码",
    "course.json": "分镜脚本",
    "config.json": "本次配置",
    "review.csv": "时间码看片单",
    "subtitles.srt": "SRT 字幕",
    "subtitles.vtt": "网页字幕",
    "qa_report.json": "质检报告",
    "workflow_run.json": "执行记录",
}


def page(title, content, status=200):
    return HTMLResponse(
        f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{title}</title><link rel="stylesheet" href="/static/style.css"></head>'
        f"<body><main><h1>{title}</h1>{content}</main></body></html>",
        status_code=status,
    )


@app.get("/", response_class=HTMLResponse)
async def index():
    if getattr(app.state, "media_error", False):
        check_environment(app)
        if app.state.media_error:
            return page(
                "视频工具暂不可用",
                f"<section><p>{escape(app.state.setup_error)}</p>"
                '<p><a href="/">重新检测</a> · '
                '<a href="https://github.com/kaltist5206/ai-video-workflow-public/releases/latest" '
                'target="_blank" rel="noreferrer">下载 Windows 免安装版</a></p>'
                "<p>更新时请保留旧目录的 .env 和 outputs。免安装版无需修改系统 PATH。</p></section>",
                503,
            )
    error = getattr(app.state, "setup_error", "")
    if error:
        return page("制作环境需要配置", f"<p>{escape(error)}</p><p>更新配置后请重启应用。</p>", 503)
    html = (BASE / "web/index.html").read_text(encoding="utf8")
    voice = "内置普通话" if local_ready() else "静音预览"
    if os.getenv("TTS_PROVIDER") != "local" and os.getenv("TTS_API_URL"):
        voice = "已配置在线配音" if os.getenv("TTS_API_KEY") else "配音密钥待填"
    services = " · ".join(
        [
            voice,
            "已配置生图" if image_configured() else "内置插画",
            "已配置生视频" if all(video_settings()) else "本地动画",
        ]
    )
    checks = providers.service_checks()
    details = "".join(f"<li>{escape(key)} · {escape(value)}</li>" for key, value in checks.items())
    if not image_configured() and not all(video_settings()):
        html = html.replace('value="existing"', 'value="existing" selected')
    demo_button = '<button type="submit" formaction="/demo?narrated=true">试做有声短片</button>' if local_ready() else ""
    html = (html.replace("{{services}}", services)
            .replace("{{demo_button}}", demo_button)
            .replace("{{checks}}", details)
            .replace("{{local_disabled}}", "" if local_ready() else "disabled"))
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


def image_configured():
    return all(providers.ark_settings("image"))


@app.post("/demo")
async def demo(narrated: bool = False):
    data = dict(
        title="交班时，怎样让同事接得上？",
        audience="客服同事",
        video_type="知识讲解",
        problem="下一班看不出要做什么。",
        goal="把待办和负责人交代清楚。",
        steps="交班时，怎样让同事接得上？\n把客户的反馈交接给下一班。\n待办是“核对邮件”，负责人是“当班客服”。",
        duration="1-2分钟",
        visual_style="illustrated",
        media_mode="existing",
        rewrite=False,
        local_demo=not narrated,
        narrator="local" if narrated else "silent",
    )
    try:
        return enqueue(prepare_project(data, []))
    except (ValueError, OSError, KeyError) as exc:
        return page("无法试做", f"<p>{escape(str(exc))}</p><a href='/'>返回制作台</a>", 422)


@app.get("/library")
def library():
    entries = []
    labels = {"queued": "排队中", "running": "制作中", "failed": "制作中断", "done": "已完成"}
    for path in output_dir().glob("*/request.json"):
        root = path.parent
        if not re.fullmatch(r"[0-9a-f]{32}", root.name) or root.is_symlink():
            continue
        try:
            title = read_json(path)["data"]["title"]
            timestamp = path.stat().st_mtime
            state = root / "job-state.json"
            status = read_json(state)["status"] if state.exists() else "done"
            if status == "draft":
                continue
            label = labels.get(status, "查看")
            if status == "done":
                if not (root / "video.mp4").is_file():
                    continue
                report = root / "qa_report.json"
                if report.exists():
                    info = read_json(report)
                    label = f"{info.get('delivery_label', label)} · {float(info['seconds']):.1f} 秒"
            date = datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M")
            entries.append(
                (
                    timestamp,
                    f'<a class="project" href="/jobs/{root.name}">'
                    f"<strong>{escape(str(title))}</strong><span>{date} · {escape(label)}</span></a>",
                )
            )
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            continue
    rows = "".join(row for _, row in sorted(entries, reverse=True))
    content = rows or "<p>还没有作品。返回制作台，先试做一条本地短片。</p>"
    response = page("我的作品", f'<a href="/">返回制作台</a><section>{content}</section>')
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/example")
async def example(topic: str = "evidence"):
    if topic not in ("evidence", "handoff", "stockroom", "printing", "tickets", "handouts", "supply", "venue", "library"):
        raise HTTPException(404)
    return FileResponse(BASE / "examples" / (topic + ".json"), media_type="application/json")


class EstimateInput(BaseModel):
    title: str = ""
    audience: str
    problem: str
    steps: str
    video_type: str
    duration: str
    goal: str = ""
    shot_details: list[dict] | None = None
    visual_style: str = ""
    design_theme: str = "auto"
    narrator: str = "auto"
    media_mode: str = "default"
    rewrite: bool = False
    filenames: list[str] = Field(default_factory=list)


@app.post("/estimate")
async def estimate_course(data: EstimateInput):
    try:
        draft = plan(data.model_dump(), [(name, b"") for name in data.filenames], workflow_config())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    try:
        draft["narrator"] = providers.select_voice(data.narrator, draft["short_preview"])
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    draft["script_requested"] = bool(data.rewrite and not draft["short_preview"])
    draft["script_configured"] = bool(os.getenv("DEEPSEEK_API_KEY"))
    if "media_estimate" in draft:
        active = draft["media_estimate"]
        active["unconfigured"] = []
        if active["images"] and not image_configured():
            active["unconfigured"].append("图片服务")
        if active["videos"] and not all(video_settings()):
            active["unconfigured"].append("视频服务")
    return draft


async def course_form(
    title: str = Form(""),
    audience: str = Form(...),
    problem: str = Form(...),
    steps: str = Form(...),
    video_type: str = Form(...),
    duration: str = Form(...),
    goal: str = Form(""),
    shot_details: str = Form(""),
    rewrite: bool = Form(False),
    visual_style: str = Form(""),
    design_theme: str = Form("auto"),
    narrator: str = Form("auto"),
    media_mode: str = Form("default"),
    background: bool = Form(False),
    files: list[UploadFile] = File(default=[]),
):
    data = dict(
        title=title.strip() or problem.strip()[:72],
        audience=audience,
        problem=problem,
        steps=steps,
        goal=goal,
        rewrite=rewrite,
        narrator=narrator,
        media_mode=media_mode,
        visual_style=visual_style,
        design_theme=design_theme,
        video_type=video_type,
        duration=duration,
    )
    contents = []
    total = 0
    for upload in files:
        if upload.filename:
            content = await upload.read(16 * 1024 * 1024 + 1)
            total += len(content)
            if len(content) > 16 * 1024 * 1024 or total > 64 * 1024 * 1024:
                raise HTTPException(413, "单张截图上限 16 MB，总计 64 MB")
            contents.append((upload.filename, content))
    try:
        if shot_details:
            data["shot_details"] = json.loads(shot_details)
    except ValueError as exc:
        raise HTTPException(422, "请检查分镜设置格式。") from exc
    return data, contents, background


@app.post("/preview")
async def preview_course(request=Depends(course_form), offset: int = Query(0,ge=0,lt=180)):
    from workflow.preview import preview_page

    data, contents, _ = request
    try:
        result = await asyncio.to_thread(preview_page, data, contents, workflow_config(), offset)
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise HTTPException(422, str(exc) if isinstance(exc,ValueError) else "请检查截图格式和字体。") from exc
    return JSONResponse(result, headers={"Cache-Control":"no-store"})


@app.post("/generate", response_class=HTMLResponse)
async def generate(request=Depends(course_form)):
    data, contents, background = request
    try:
        if background:
            return enqueue(prepare_project(data, contents))
        root = await create_project(data, contents)
    except ProjectError as exc:
        return failed_page(exc)
    except (ValueError, RuntimeError, UnidentifiedImageError) as exc:
        return page("生成中断", f'<p>{escape(str(exc))}</p><a href="/">返回表单</a>', 422)
    except (OSError, KeyError, TypeError):
        return page(
            "无法加载配置或任务文件", '<p>请检查配置、目录权限和截图格式。</p><a href="/">返回表单</a>', 500
        )
    return result_page(root)


def enqueue(root):
    app.state.queue.submit(root)
    return RedirectResponse(f"/jobs/{root.name}", status_code=303)


def failed_page(exc):
    offline = "离线普通话" if local_ready() else "静音预览"
    return page(
        "生成中断",
        f'<a href="/library">我的作品</a><p>{escape(str(exc))}</p><form method="post" action="/jobs/{exc.job}/retry"><input type="hidden" name="background" value="true"><button>复用已有结果并重试</button></form>'
        f'<form method="post" action="/jobs/{exc.job}/retry"><input type="hidden" name="offline" value="true">'
        f'<input type="hidden" name="background" value="true"><button class="secondary">仅用本地素材重做 · {offline}</button></form>'
        '<p>本地重做会保留原始任务，关闭在线润色、配音和图片视频请求。</p>',
        422,
    )


def result_page(root):
    base = "/download/" + root.name + "/"
    files_html = "".join(
        f'<a href="{base}{name}" download>{label}</a>'
        for name, label in PUBLIC.items()
        if (root / name).is_file()
    )
    content = '<nav class="actions"><a href="/">继续制作</a><a href="/library">我的作品</a></nav>'
    if (root / "qa_report.json").is_file():
        report = json.loads((root / "qa_report.json").read_text(encoding="utf-8"))
        low, high = report["target_range"]
        label = report.get("delivery_label", "")
        checks = report.get("mastering", {})
        fields = ""
        if checks:
            fields = (f"<p>综合响度 {checks['integrated_lufs']:.1f} LUFS · 真峰值 {checks['true_peak_dbtp']:.1f} dBTP"
                      + (" · 音量合格" if checks.get("passes") else " · 请复核音量") + "</p>")
        if lesson := (report.get("director_plan") or {}).get("lesson"):
            fields += f'<details><summary>按教学页回看 · 共 {lesson["page_count"]} 页</summary>'
            for item in lesson["pages"]:
                if "start" in item:
                    start = float(item["start"])
                    fields += (f'<p><button class="jump secondary" data-start="{start}">{escape(item["id"])}'
                               f' · {start:.2f} 秒</button> {escape(item["title"])}'
                               f'　{escape("、".join(item["scenes"]))}</p>')
            for hint in lesson["suggestions"]:
                fields += f"<p>编排建议　{escape(hint)}</p>"
            fields += "</details>"
        if final := report.get("final_audit"):
            state = "扫描完成" if final["complete"] else "扫描不完整"
            fields += (f'<details><summary>成片复核 · {state} · {final["decoded_frames"]} 帧'
                       f' · {len(final["issues"])} 处提示</summary><p>{escape(final["scope"])}</p>')
            for item in final["issues"]:
                t = float(item["second"])
                fields += (f'<p><button class="jump secondary" data-start="{t}">{escape(item["scene"])}'
                           f' · {t:.2f} 秒</button> {escape(item["problem"])}</p>')
            for shot in final["scenes"]:
                for mark in shot["strokes"]:
                    t = float(mark["start"])
                    fields += (f'<p><button class="jump secondary" data-start="{t}">{escape(shot["scene"])}'
                               f' · {t:.2f} 秒</button> 落笔 · {escape(mark["anchor"])}</p>')
            fields += f'<p>{escape(final["human_review"])}</p></details>'
        if audit := report.get("auto_review"):
            name = report["director_plan"]["name"]
            changes = audit["repairs"]
            fields += (f'<details><summary>{escape(name)} · 已检查 {audit["checked_scenes"]} 镜'
                       f' · 自动调整 {len(changes)} 处</summary><p>{escape(audit["scope"])}</p>')
            for r in changes:
                fields += (f'<p><button class="jump secondary" data-start="{float(r["seconds"])}">'
                           f'{escape(r["timecode"])} · {escape(r["scene"])}</button> '
                           f'{escape(r["problem"])}，{escape(r["action"])}。'
                           f'{escape(r["before"])} → {escape(r["after"])}</p>')
            fields += "</details>"
        for quiz in report.get("exercise_timeline", []):
            start, end = float(quiz["pause_start"]), float(quiz["pause_end"])
            fields += (f'<p><button class="jump secondary" data-start="{start}">{escape(quiz["scene_id"])}'
                       f' · 作答 {start:.2f}–{end:.2f} 秒</button> ')
            if quiz.get("reveal_start") is not None:
                when = float(quiz["reveal_start"])
                fields += f'<button class="jump secondary" data-start="{when}">揭晓 {when:.2f} 秒</button>'
            fields += "</p>"
        if report.get("pronunciation_checks"):
            fields += "<details><summary>术语试听 · 点击跳到原句</summary>"
            for item in report["pronunciation_checks"]:
                when = float(item["cue_start"])
                words = escape(item["term"])
                if item.get("reading"):
                    words += " → " + escape(item["reading"])
                fields += (f'<p><button class="jump secondary" data-start="{when}">{escape(item["scene_id"])}'
                           f' · {when:.2f} 秒</button> {words}</p>')
            fields += "</details>"
        if report.get("screening_candidate"):
            fields += "<p>放映版已完整解码。正式使用前请核对内容与发音。</p>"
        elif report.get("teaching_issues"):
            fields += "<ul>" + "".join(f"<li>{escape(msg)}</li>" for msg in report["teaching_issues"][1:]) + "</ul>"
        target="按讲稿时长" if report.get("course_mode")=="standard" else f"目标 {low}–{high} 秒"
        content += (
            f"<section><h2>{escape(label)} · {escape(report['publication_status'])}</h2>"
            f"<p>实际 {report['seconds']:.1f} 秒 · 预计 {report['estimated_seconds']:.1f} 秒 · {target}</p>"
            f"<p>{escape(report['next_action'])}</p>{fields}</section>"
        )
    if (root / "video.mp4").is_file():
        default_track = "" if (root / "qa_report.json").is_file() and report.get("course_mode")=="standard" else "default"
        content += (
            f'<video id="film" controls playsinline preload="metadata" src="{base}video.mp4">'
            f'<track {default_track} kind="subtitles" srclang="zh" label="中文" src="{base}subtitles.vtt"></video>'
        )
    if (root / "request.json").is_file() and (root / "course.json").is_file():
        scenes = json.loads((root / "course.json").read_text(encoding="utf8"))["scenes"]
        illustrated = [s for s in scenes if s.get("direction")]
        if not illustrated and (root/"video.mp4").is_file():
            content += '<script defer src="/static/storyboard.js"></script>'
        if (root/"lesson.html").is_file():
            content += '<p>交付包内有独立练习。完整解压后打开 lesson.html，可等学员作答、对照讲解和保存记录。</p>'
        if scenes and scenes[0].get("course_mode")=="standard":
            content += "<p>原页讲授请下载无字幕轨的 video.mp4，需要字幕时可加载独立 SRT 文件。放映版含固定字幕，需检查是否压住页底。</p>"
        if illustrated and (root / "video.mp4").is_file():
            images = {a["key"] for s in illustrated for a in s["direction"]["art"]}
            frames = "".join(
                f'<article><button type="button" class="jump" data-start="{s.get("start_seconds", 0)}">'
                f'<img loading="lazy" src="/jobs/{root.name}/poster/{s["id"]}" alt="{s["id"]} 分镜">'
                f"{s.get('start_seconds', 0):.1f} 秒 · {s['direction']['name']}</button>"
                f'<a href="/jobs/{root.name}/edit/{s["id"]}">微调 {s["id"]}</a></article>'
                for s in illustrated
            )
            content += (
                f'<details class="storyboard"><summary>图解分镜 · {len(illustrated)} 镜动画，'
                f"{len(images)} 幅插画</summary><div>{frames}</div></details>"
                '<script defer src="/static/storyboard.js"></script>'
            )
        media_rows = []
        for scene in scenes:
            media = scene.get("generated_media")
            if not media:
                continue
            sid = scene["id"]
            prefix = f"/jobs/{root.name}/assets/"
            start = scene.get("start_seconds", 0)
            end = start + scene["seconds"]
            kind = {"image": "场景图", "image_video": "图生视频", "text_video": "文生视频"}[media["kind"]]
            details = escape(media.get("reason") or media["status"])
            source = "离线夹具" if media["mode"] == "fixture" else escape(media["provider"])
            asset = media.get("file")
            preview = ""
            if asset:
                if media["kind"] == "image":
                    preview = f'<img loading="lazy" width="320" alt="生成的场景原图" src="{prefix}{asset}">'
                else:
                    preview = f'<video controls preload="none" src="{prefix}{asset}"></video>'
                preview += f'<a href="{prefix}{asset}" download>下载原始素材</a>'
            if media.get("reference"):
                preview += f"<p>参考首帧来自 {escape(media['reference'])}</p>"
            media_rows.append(
                f"<li>{sid} · {start:.2f}–{end:.2f} 秒 · {kind} · {source} · {details}{preview}"
                f' <a href="/jobs/{root.name}/edit/{sid}">微调本镜</a></li>'
            )
        if media_rows:
            acceptance = report.get("media_acceptance", {}) if (root / "qa_report.json").is_file() else {}
            for key, label in (("fallback_scenes", "已采用替代画面"), ("offline_assets", "离线素材联调")):
                if acceptance.get(key):
                    content += "<p>" + label + " · " + escape("、".join(acceptance[key])) + "</p>"
            run = read_json(root / "workflow_run.json") if (root / "workflow_run.json").exists() else {}
            counts = run.get("provider_requests", {})
            reuse = run.get("reuse", {})
            content += (
                f"<section><h2>逐镜生成素材</h2><p>生图请求 {counts.get('image', 0)} 次 · "
                f"视频创建 {counts.get('video_create', 0)} 次 · 复用图片 {reuse.get('image_reused', 0)} 张"
                f" · 复用视频 {reuse.get('video_reused', 0)} 段</p><ul>{''.join(media_rows)}</ul>"
                f'<form method="post" action="/jobs/{root.name}/retry">'
                '<input type="hidden" name="background" value="true"><button>复用已有结果并重试</button></form></section>'
            )
        edit_links = "".join(
            f'<li><a href="/jobs/{root.name}/edit/{v["id"]}">{v["id"]} · {escape(v["voice"][:35])}</a></li>'
            for v in scenes
        )
        content += f"<details><summary>微调这一镜</summary><ol>{edit_links}</ol></details>"
    return page(
        "微课生成结果",
        content + f'<section class="downloads">{files_html}</section><a href="/">继续制作</a>',
    )


def job_root(task):
    if not re.fullmatch(r"[0-9a-f]{32}", task):
        raise HTTPException(404)
    root = output_dir() / task
    if not (root / "request.json").is_file():
        raise HTTPException(404)
    state = root / "job-state.json"
    if state.is_file() and read_json(state)["status"] == "draft":
        raise HTTPException(404)
    return root


def scene_data(root, sid):
    if not (root / "course.json").is_file():
        raise HTTPException(404)
    scenes = json.loads((root / "course.json").read_text(encoding="utf8"))["scenes"]
    item = next((s for s in scenes if s["id"] == sid), None)
    if item is None:
        raise HTTPException(404)
    return item


@app.get("/jobs/{task}", response_class=HTMLResponse)
async def show_job(task: str):
    root = job_root(task)
    state_path = root / "job-state.json"
    if state_path.is_file():
        state = read_json(state_path)
        if state["status"] == "failed":
            return failed_page(ProjectError(state["stage"], task))
        if state["status"] != "done":
            app.state.queue.start(root)
            media_path = root / "media-progress.json"
            media = read_json(media_path) if media_path.exists() else {}
            if media.get("scene") != state.get("scene") or state.get("stage") != "准备画面":
                media = {}
            detail = escape(media.get("status", ""))
            if state.get("total"):
                detail = (f'第 {int(state["current"])} / {int(state["total"])} 镜 {detail}'
                          f'<progress value="{int(state["current"])}" max="{int(state["total"])}"></progress>')
            return page(
                "正在制作微课",
                f'<meta http-equiv="refresh" content="3"><p>{escape(state["stage"])} · {detail}</p>'
                f'<p>可在 <a href="/library">我的作品</a> 查看进度。</p><form method="post" action="/jobs/{task}/stop-media">'
                + ("<button>停止等待生成素材，继续合成</button>" if media else "")
                + "</form>",
            )
    return result_page(root)


@app.get("/jobs/{task}/status")
async def job_status(task: str):
    root = job_root(task)
    state = root / "job-state.json"
    progress = root / "media-progress.json"
    return dict(
        job=read_json(state)
        if state.exists()
        else {"status": "done" if (root / "video.mp4").exists() else "unknown"},
        media=read_json(progress) if progress.exists() else None,
    )


@app.post("/jobs/{task}/stop-media")
async def stop_media(task: str):
    root = job_root(task)
    (root / "cancel-media").touch()
    return RedirectResponse(f"/jobs/{task}", status_code=303)


@app.get("/jobs/{task}/poster/{sid}")
async def poster(task: str, sid: str):
    root = job_root(task)
    scene = scene_data(root, sid)
    if not scene.get("direction") or not (root / (sid + "-poster.jpg")).is_file():
        raise HTTPException(404)
    return FileResponse(root / (sid + "-poster.jpg"))


@app.get("/jobs/{task}/assets/{filename}")
async def asset_preview(task: str, filename: str):
    root = job_root(task)
    if not re.fullmatch(r"S[0-9]{2,3}-(illustration\.(png|jpg)|reference\.png|motion\.mp4)", filename):
        raise HTTPException(404)
    if not (root / filename).is_file():
        raise HTTPException(404)
    return FileResponse(root / filename)


@app.get("/jobs/{task}/edit/{sid}", response_class=HTMLResponse)
async def edit_job(task: str, sid: str):
    scene = scene_data(job_root(task), sid)
    aliases = "\n".join(k + "=" + v for k, v in scene.get("pronunciations", {}).items())
    focus = ",".join(str(n) for n in scene.get("focus") or [])
    media_controls = ""
    if scene.get("direction"):
        selected = scene["direction"]["selection"]
        items = [("auto", "自动选图")] + [
            (f"{group}:{index}", label)
            for group, labels in ART.items()
            for index, label in enumerate(labels)
        ]
        options = ""
        for value, label in items:
            checked = "checked" if selected == value else ""
            preview = ""
            if value != "auto":
                sheet, cell = value.split(":")
                pos = f"{int(cell) % 2 * 100}% {int(cell) // 2 * 100}%"
                preview = f'<span style="background-image:url(/static/art/{sheet}.png);background-position:{pos}"></span>'
            options += (
                f'<label><input type="radio" name="art" value="{value}" {checked}>{preview}{label}</label>'
            )
        media_controls += (
            f'<img class="shot-preview" src="/jobs/{task}/poster/{sid}" alt="当前分镜">'
            f'<details><summary>替换本镜插画</summary><div class="art-grid">{options}</div></details>'
        )
    if scene.get("media_plan", {}).get("kind") in ("image", "text_video", "image_video"):
        media_controls += (
            '<label>本镜生成素材<select name="media_edit"><option value="keep">沿用当前设置</option>'
            '<option value="regenerate">只重生成这份素材</option><option value="card">改用教学卡</option>'
            '</select></label><input type="hidden" name="variant" value="' + uuid.uuid4().hex + '">'
        )
    extra_controls="" if scene.get("course_mode") in ("simple","standard") else (
        '<label>替换本镜定位截图<input type="file" name="replacement" accept="image/png,image/jpeg"></label>'
        f'<label>高亮区域（左、上、宽、高，百分比）<input name="focus" value="{escape(focus)}"></label>'
    )
    return page(
        "微调 " + sid,
        f'''<form method="post" enctype="multipart/form-data"><section>
        <label>旁白<textarea name="voice" required rows="4">{escape(scene["voice"])}</textarea></label>
        <label>朗读写法（每行 原词=读法，屏幕保留原词）<textarea name="pronunciations">{escape(aliases)}</textarea></label>
        {extra_controls}
        {media_controls}<input type="hidden" name="background" value="true"><button>生成修订版</button></section></form><a href="/jobs/{task}">查看原片</a>''',
    )


async def rebuild(root, overrides, new_file=None, background=False, offline=False):
    req = json.loads((root / "request.json").read_text(encoding="utf8"))
    if offline:
        req["data"].update(rewrite=False, narrator="local" if local_ready() else "silent",
                           media_mode="existing", local_demo=False)
    files = [(a["name"], (root / "assets" / a["sha256"]).read_bytes()) for a in req["assets"]]
    n = req["base_count"]
    frozen = req.get("frozen", {})
    if (root / "course.json").is_file():
        frozen = {
            s["id"]: s["voice"]
            for s in json.loads((root / "course.json").read_text(encoding="utf8"))["scenes"]
        }
    try:
        options = dict(
            parent=root.name,
            overrides=overrides,
            extra_files=files[n:] + ([new_file] if new_file else []),
            frozen=frozen,
            config=req["config"],
        )
        if background:
            return enqueue(prepare_project(req["data"], files[:n], **options))
        child = await create_project(req["data"], files[:n], **options)
    except ProjectError as exc:
        return failed_page(exc)
    except (ValueError, UnidentifiedImageError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return result_page(child)


@app.post("/jobs/{task}/retry", response_class=HTMLResponse)
async def retry_job(task: str, background: bool = Form(False), offline: bool = Form(False)):
    root = job_root(task)
    req = json.loads((root / "request.json").read_text(encoding="utf8"))
    return await rebuild(root, req["overrides"], background=background, offline=offline)


@app.post("/jobs/{task}/edit/{sid}", response_class=HTMLResponse)
async def revise_job(
    task: str,
    sid: str,
    voice: str = Form(...),
    focus: str = Form(""),
    pronunciations: str = Form(""),
    replacement: UploadFile | None = File(None),
    media_edit: str = Form("keep"),
    art: str = Form(""),
    variant: str = Form(""),
    background: bool = Form(False),
):
    root = job_root(task)
    scene = scene_data(root, sid)
    overrides = json.loads((root / "request.json").read_text(encoding="utf8"))["overrides"]
    item = overrides.setdefault(sid, {})
    if not voice.strip() or len(voice) > 1500:
        raise HTTPException(422, "请填写 1 至 1500 字旁白。")
    try:
        region = focus_region(
            [float(n) for n in re.split("[,， ]+", focus.strip())] if focus.strip() else None
        )
    except ValueError as exc:
        raise HTTPException(422, "请检查高亮区域的四个百分比。") from exc
    new_file = None
    if replacement and replacement.filename:
        b = await replacement.read(16 * 1024 * 1024 + 1)
        if len(b) > 16 * 1024 * 1024:
            raise HTTPException(413, "单张截图上限 16 MB。")
        name = uuid.uuid4().hex[:8] + "-" + replacement.filename.replace("\\", "/").rsplit("/", 1)[-1]
        new_file = (name, b)
        item["asset"] = name
    if region and not (new_file or scene["assets"]):
        raise HTTPException(422, "设置高亮前需要选择截图。")
    aliases = {}
    for line in pronunciations.splitlines():
        if not line.strip():
            continue
        term, sep, spoken = line.partition("=")
        if not (sep and term.strip() and spoken.strip()) or len(line) > 200:
            raise HTTPException(422, "朗读写法每行填写 原词=读法。")
        aliases[term.strip()] = spoken.strip()
    if art:
        if art != "auto" and not valid_art(art):
            raise HTTPException(422, "无效的插画")
        item["art"] = art
    if media_edit not in ("keep", "regenerate", "card"):
        raise HTTPException(422, "无效的素材选项")
    if media_edit == "regenerate":
        if (scene.get("generated_media") or {}).get("reason", "").startswith("提交结果待核对"):
            raise HTTPException(409, "请先核对上次提交结果，再申请新版本")
        if variant and not re.fullmatch("[a-f0-9]{32}", variant):
            raise HTTPException(422, "素材版本无效")
        item.update(media_variant=variant or uuid.uuid4().hex, media_disabled=False, art="auto")
    elif media_edit == "card":
        item["media_disabled"] = True
    item.update(voice=voice.strip(), focus=region, pronunciations=aliases)
    if scene.get("course_mode") in ("simple","standard") and not region:
        item.pop("focus",None)
    return await rebuild(root, overrides, new_file, background)


@app.get("/download/{task}/{filename}")
async def download(task: str, filename: str):
    path = output_dir() / task / filename
    if not re.fullmatch(r"[0-9a-f]{10,32}", task) or filename not in PUBLIC or not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, media_type="text/vtt" if filename.endswith(".vtt") else None)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
