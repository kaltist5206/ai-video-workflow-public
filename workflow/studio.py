"""Three-mode local web studio. Freeze input and media intent once per preview."""

import asyncio
import re
import httpx

from fastapi import APIRouter, Form, File, UploadFile, Query, HTTPException, Request
from filelock import FileLock
from . import materials, providers, engine
from .curriculum import compile_course, read_source, generate_design
from .generated import read_json, write_json
from .preview import preview_page

router = APIRouter(prefix="/studio")


async def upload(f):
    if f and f.filename:
        raw = await f.read(materials.LIMIT + 1)
        if len(raw) > materials.LIMIT:
            raise HTTPException(413, "单份材料不得超过 64 MB。")
        return f.filename.replace("\\", "/").rsplit("/", 1)[-1], raw


def folder(task):
    if not re.fullmatch("[0-9a-f]{32}", task):
        raise HTTPException(404)
    root = engine.output_dir() / task
    if root.is_symlink() or not (root / "studio.json").is_file():
        raise HTTPException(404)
    return root


def preview(root, offset):
    req = read_json(root / "request.json")
    data = req["data"]
    files = [
        (a["name"], (root / "assets" / a["sha256"]).read_bytes()) for a in req["assets"]
    ]
    detail = preview_page(data, files, req["config"], offset)
    plan = engine.plan(data, files, req["config"])
    for row, s in zip(detail["scenes"], plan["scenes"][offset:]):
        u = data["curriculum"]["units"][s["step_id"] - 1]
        row.update(
            ref=u["ref"],
            quote=u.get("quote", ""),
            evidence=s.get("evidence", []),
            citations=u.get("citations", []),
            title=u["title"],
            purpose=u["kind"],
            prompt=s["media_plan"].get("prompt", ""),
            seed_prompt=s["media_plan"].get("seed_prompt", ""),
        )
    d = data["curriculum"]
    detail.update(
        task=root.name,
        goal=d["goal"],
        criteria=d["criteria"],
        author=d["author"],
        unused=d["unused"],
        mode=data["course_mode"],
        narrator=data["narrator"],
        notes=d.get("corrections", []) + plan["media_estimate"]["notes"],
        corrections=d.get("corrections", []),
        actual_script_calls=data.get("planning_calls", {}),
        approved_media=data["media_mode"] == "smart",
    )
    return detail


@router.post("/prepare")
async def prepare(
    mode: str = Form(...),
    title: str = Form("", max_length=100),
    audience: str = Form("员工", max_length=150),
    duration: str = Form("1-2分钟"),
    brief: str = Form("", max_length=2500),
    text: str = Form("", max_length=60000),
    material: UploadFile | None = File(None),
    script_file: UploadFile | None = File(None),
    script: str = Form("", max_length=90000),
    observations: str = Form("", max_length=30000),
    smart: bool = Form(False),
    author_ai: bool = Form(False),
    narrator: str = Form("local"),
):
    try:
        source, script_input = await upload(material), await upload(script_file)
        if script_input:
            if script.strip():
                raise ValueError("粘贴讲稿与上传讲稿请二选一。")
            script = materials.text_file(script_input)
        notes = {}
        for row in observations.splitlines():
            if not row.strip():
                continue
            m = re.fullmatch(r"\s*[Pp](\d{1,2})\s*[：:]\s*(.+)", row)
            if not m:
                raise ValueError("补录示例　P08：首次访问返回零。每页一行。")
            key = f"P{int(m[1]):02}"
            if key in notes:
                raise ValueError(key + " 重复，请合并该页的补录。")
            notes[key] = m[2]
        if (author_ai and mode == "standard") or (smart and mode != "advanced"):
            raise ValueError("标准模式不改稿。只有进阶模式可以生成图片和视频。")
        src, files = await asyncio.to_thread(read_source, source, text, mode, notes)
        opts = dict(title=title, brief=brief, audience=audience, duration=duration)
        design = None
        counts = {}
        if author_ai:
            token = providers.provider_counts.set(counts)
            try:
                design = await generate_design(src, dict(mode=mode, **opts))
            finally:
                providers.provider_counts.reset(token)
        data = compile_course(
            src,
            files,
            mode,
            script=script,
            design=design,
            narrator=narrator,
            smart=smart,
            author="DeepSeek 编剧" if author_ai else "",
            **opts,
        )
        data["planning_calls"] = counts
        root = await asyncio.to_thread(engine.prepare_project, data, files)
        write_json(root / "job-state.json", dict(status="draft", stage="预览"))
        write_json(root / "studio.json", {"mode": mode})
        return await asyncio.to_thread(preview, root, 0)
    except httpx.HTTPError as exc:
        raise HTTPException(422, providers.explain(exc, "智能编课")) from exc
    except (ValueError, OSError, RuntimeError) as exc:
        raise HTTPException(
            422,
            str(exc)
            if isinstance(exc, ValueError)
            else "无法处理此材料，请核对文档格式、字体和制作环境。",
        ) from exc


@router.get("/{task}")
async def more(task: str, offset: int = Query(0, ge=0, lt=60)):
    try:
        return await asyncio.to_thread(preview, folder(task), offset)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/{task}/render")
async def submit(request: Request, task: str):
    root = folder(task)
    with FileLock(str(root / "submit.lock"), timeout=2):
        if read_json(root / "job-state.json")["status"] == "draft":
            data = read_json(root / "request.json")["data"]
            try:
                if (
                    not providers.select_voice(data["narrator"])
                    and data["narrator"] != "silent"
                ):
                    raise ValueError("缺少语音服务，请使用有声免安装版或选择静音。")
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            request.app.state.queue.submit(root)
    return {"url": "/jobs/" + task}
