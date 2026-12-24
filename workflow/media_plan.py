"""Choose teaching media before contacting a provider. Prompts use a public scene vocabulary."""

import re

from .scene_briefs import plan_briefs

# Each action can be depicted without sending the employee's text or uploads to a model.
ACTIONS = (
    (
        r"交班|换班|交接给|递给|移交|交到",
        "交接",
        "两位同事在办公桌前，一本无字的工作记录夹在左方同事手边",
        "左方同事把记录夹推到接手人面前，接手人接住，动作结束",
    ),
    (
        r"上架|入库|放入|放回|放到",
        "放置",
        "一位工作人员站在置物架旁，手持一个无标签的盒子",
        "工作人员双手将盒子放上置物架，松手后盒子停稳",
    ),
    (
        r"分类|分拣|整理",
        "整理",
        "工作人员面前有两个托盘和几份无字文件",
        "工作人员从左侧拿起一份文件，放入右侧托盘",
    ),
    (
        r"展示给|指向|指给",
        "指示",
        "两位同事面对桌上的无字示意卡",
        "一位同事指向桌上的示意卡，另一位同事顺着手势看过去",
    ),
)
STYLE = "横向16:9，写实企业培训场景，固定中景，主要动作在画面中央，柔和自然光，无字幕、文字、商标或可辨认的系统界面。"


def assign_media(draft, data, config, overrides=None):
    limits = config.get("generated_media")
    if not limits or config.get("timeline", {}).get("version") != 1:
        return
    mode = data.get("media_mode")
    if not mode or mode == "default":
        mode = limits.get("default_mode", "auto")
    actions = list(ACTIONS)
    for item in limits.get("extra_actions", []):
        if not isinstance(item, dict) or not all(
            isinstance(item.get(k), str) and item[k].strip() for k in ("name", "setting", "movement")
        ):
            raise ValueError("自定义动作需要名称、公开场景和动作描述")
        words = item.get("keywords")
        if (
            not isinstance(words, list)
            or not words
            or not all(isinstance(w, str) and w.strip() for w in words)
        ):
            raise ValueError("自定义动作需要至少一个匹配词")
        actions.insert(
            0, ("|".join(re.escape(w) for w in words), item["name"], item["setting"], item["movement"])
        )
    if mode not in ("existing", "auto", "text_video", "smart"):
        raise ValueError("请选择有效的生成素材模式。")
    if mode == "smart":
        limits = {**limits, **limits.get("smart", {})}
    images, videos, seconds = (limits[k] for k in ("max_images", "max_videos", "seconds"))
    if (
        any(type(n) is not int or n < 0 for n in (images, videos))
        or type(seconds) is not int
        or not 2 <= seconds <= 12
    ):
        raise ValueError("请检查每课图像、视频额度和片段秒数。")
    budget = {k: limits[k] for k in ("max_images", "max_videos", "seconds")}
    smart, notes = plan_briefs(draft, data, budget, overrides or {}) if mode == "smart" else ({}, [])
    plans = []
    refs = {}
    for scene in draft["scenes"]:
        role = scene.get("role")
        media = dict(kind="card", reason="以准确的教学文字呈现", fallback="card")
        if scene["assets"]:
            media.update(kind="upload", reason="使用员工绑定的本地证据")
        elif data["video_type"] == "操作演示":
            media["reason"] = "真实界面待补截图"
        elif scene.get("check"):
            media["reason"] = "数值待核对，保留本地画面"
        elif scene.get("direction", {}).get("diagram"):
            media["reason"] = "本地教学动画 · " + scene["direction"]["name"]
        elif mode == "smart":
            media = smart.get(scene["id"], media)
        elif (
            mode != "existing"
            and not draft["short_preview"]
            and role == "观察证据"
            and not (scene.get("fields") or scene["comparison"] or scene["criterion"] or scene["result"])
            and not re.search(r"按钮|状态为|状态是|场次是|截止时间是|负责人的姓名|提交成功", scene["voice"])
        ):
            # Consider the entire authored step for continuity, but require an action in this
            # spoken sentence before assigning a video. Never upload the step itself.
            action = next((a for a in actions if re.search(a[0], scene["voice"])), None)
            context = action or next((a for a in actions if re.search(a[0], scene["step"])), None)
            if context:
                _, subject, setting, movement = context
                ref = refs.get(subject)
                if images and mode == "auto" and not ref:
                    media.update(kind="image", prompt=STYLE + setting + "。", reason="建立动作发生的环境")
                    refs[subject] = scene["id"]
                    images -= 1
                elif videos and action:
                    media.update(
                        kind="image_video" if ref and mode == "auto" else "text_video",
                        reference=ref if mode == "auto" else None,
                        seconds=seconds,
                        prompt=STYLE + setting + "。" + movement + "。",
                        action=movement,
                        reason="展示一个可观察的动作",
                        fallback="reference" if ref else "card",
                    )
                    videos -= 1
        scene["media_plan"] = media
        plans.append(dict(scene=scene["id"], **media))
    draft["media_estimate"] = dict(
        mode=mode,
        images=sum(p["kind"] == "image" or "seed_prompt" in p for p in plans),
        videos=sum(p["kind"].endswith("_video") for p in plans),
        video_seconds=sum(p.get("seconds", 0) for p in plans),
        budget=budget,
        notes=notes,
        scenes=plans,
    )
