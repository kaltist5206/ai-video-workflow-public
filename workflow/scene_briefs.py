"""Budgeted, subject-independent illustration and motion planning. No network I/O."""

import os
import re

from . import providers

LOOK = (
    "横屏16:9，连贯的现代职场故事插画，原创成年角色，深靛蓝与暖橙配色，"
    "自然光、细腻纸张质感，主体清楚，背景简洁，下方五分之一留作字幕安全区。"
    "画面只演绎可见动作，不绘制文字、标识、水印、票据内容、软件界面或操作按钮。"
)
LENSES = (
    "广角交代环境与人物关系",
    "侧面中景突出人物反应",
    "近景突出关键物件与手部动作",
    "过肩镜头展示动作结果",
)
PRIVATE = re.compile(
    r"https?://|www\.|[\w.-]+@[\w.-]+|(?:\d[ -]?){7}|(?:api[_ -]?key|bearer|token|sk-)\b",
    re.IGNORECASE,
)
EVIDENCE = re.compile(
    r"按钮|点击|状态为|状态是|场次是|截止时间是|提交成功|凭证|验证码|账号|订单号|工号|身份证|密钥|口令"
)
ACTION = re.compile(
    r"取出|接起|递|拿起|放下|放入|转向|按下|拉开|打开|举起|接过|翻开|示范|移到|推|摆放|倾听|点头|查看|核查|记录|分类|走到"
)


def smart_enabled():
    return os.getenv("MCP_AUTO_MEDIA", "").strip().lower() in {"1", "true", "yes", "on"}


def available_services():
    checks = providers.service_checks()
    return {name: checks[name] for name in ("Seedream", "Seedance")}


def visual_text(value):
    if not isinstance(value, str) or len(value) > 360:
        raise ValueError("每行画面描述和动作请分别控制在 360 字以内。")
    return " ".join(value.split())


def protected(scene, data):
    return (
        data["video_type"] == "操作演示"
        or scene.get("check")
        or scene.get("direction", {}).get("diagram")
        or scene["assets"]
        or scene["role"] in ("作答", "揭晓")
        or scene["fields"]
        or scene["comparison"]
        or scene["criterion"]
        or scene["result"]
        or EVIDENCE.search(scene["voice"])
    )


def plan_briefs(draft, data, budget, overrides):
    """Pick representative moments across the course, not the first N sentences.

    A public brief supplied by the host LLM completely replaces the script excerpt.
    Only a generated still, never an uploaded file, may be used as a first frame.
    """
    checks = available_services()
    images = budget["max_images"] if checks["Seedream"] == "配置齐全" else 0
    videos = budget["max_videos"] if checks["Seedance"] == "配置齐全" else 0
    notes = [f"{k} {v}" for k, v in checks.items() if v != "配置齐全"]
    if draft["short_preview"] or data["video_type"] == "操作演示":
        return {}, ["短预览或操作演示保留本地画面，不请求生成素材。"]
    rows = data.get("shot_details") or []
    candidates = []
    seen = set()
    for index, scene in enumerate(draft["scenes"]):
        edit = overrides.get(scene["id"], {})
        if protected(scene, data) or edit.get("media_disabled") or edit.get("art", "auto") != "auto":
            continue
        row = rows[scene["step_id"] - 1] if rows else {}
        brief = visual_text(edit.get("visual", row.get("visual", "")))
        move = visual_text(edit.get("motion", row.get("motion", "")))
        if data.get("course_mode")=="advanced" and not brief:
            continue
        voice = scene["voice"].strip()
        if not brief and (len(voice) < 6 or re.match(r"^第.{1,2}步.{0,12}$", voice)):
            continue
        # Smart mode is explicitly for content cleared for external processing.
        # Reject obvious private identifiers instead of trying to anonymize arbitrary text.
        setting = (
            brief
            or f"主题为《{data['title'][:72]}》。本镜意图为「{voice[:180]}」。将其转化为具体场景和行为，勿呈现原文"
        )
        if PRIVATE.search(setting + " " + move) or EVIDENCE.search(brief + move):
            notes.append(scene["id"] + " 画面描述可能含敏感信息或界面要素，已跳过")
            continue
        if setting in seen:
            continue
        seen.add(setting)
        action = bool(move or ACTION.search(voice))
        candidates.append((index, scene, setting, move, bool(brief), action))

    seconds = budget["seconds"]
    chosen = {}
    pool = candidates.copy()
    # Video first. Give the clearest movement an image of its own for visual continuity.
    for video, count in ((True, videos), (False, images)):
        for _ in range(count):
            if not video and not images:
                break
            eligible = [c for c in pool if not video or (c[5] and c[1]["estimated_seconds"] >= 2.4)]
            if not eligible:
                break

            def score(candidate, video=video):
                idx, s, _, move, brief, _ = candidate
                distance = min((abs(idx - k) for k in chosen), default=0)
                return (
                    bool(video and move),
                    brief,
                    s["step_id"] not in {draft["scenes"][k]["step_id"] for k in chosen},
                    min(distance, 8),
                    min(s["estimated_seconds"], seconds),
                    -idx,
                )

            picked = max(eligible, key=score)
            pool.remove(picked)
            idx, scene, setting, move, _, _ = picked
            # A different take in another scene must not invalidate this prompt's cache key.
            lens = (
                ""
                if re.search("近景|中景|全景|特写|广角|过肩", setting)
                else LENSES[idx % len(LENSES)] + "。"
            )
            style=LOOK
            if data.get("course_mode")=="advanced":
                style="横屏16:9，延续同一课程的美术设定。主体清楚，下方五分之一留作字幕安全区。禁止可辨文字、水印、品牌与伪造界面。"
            still = f"{style}{lens}{setting}。"
            if video:
                movement = (
                    move or "只演示本镜描述中的一个关键动作，从准备到完成，自然停稳，保持人物和场景一致"
                )
                plan = dict(
                    kind="image_video" if images else "text_video",
                    prompt=f"{still}动作要求为{movement}。单个连续镜头，无切换，无配音。",
                    action=movement,
                    seconds=seconds,
                    reason="演示关键动作",
                    fallback="card",
                )
                if images:
                    plan.update(
                        seed_prompt=still + "画出动作即将开始的时刻。",
                        reference=scene["id"],
                        fallback="reference",
                        reason="本镜生成首帧再演示动作",
                    )
                    images -= 1
            else:
                plan = dict(
                    kind="image",
                    prompt=still,
                    reason="按本镜内容绘制情境插画",
                    fallback="card",
                )
                images -= 1
            chosen[idx] = plan
    if not chosen:
        notes.append("未安排远端生成，请检查配置、额度和可用的情境镜。")
    return {draft["scenes"][idx]["id"]: plan for idx, plan in chosen.items()}, notes
