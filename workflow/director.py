"""Course-level local direction. Never alter narration, answers, source evidence or fees."""

from collections import Counter

from .relations import KINDS

THEMES = {
    "business": "企业商务",
    "tech": "科技蓝图",
    "illustration": "明快插画",
    "board": "手绘讲义",
    "cinema": "情境特写",
    "night": "深色演示",
}
PHASES = {
    "prompt": "提出练习",
    "practice": "独立作答",
    "feedback": "揭晓理由",
    "hypothesis": "检验假设",
    "verify": "验证依据",
    "action": "带回工作",
    "steps": "行动清单",
    "outline": "建立全貌",
    "detail": "逐项讲解",
    "explanation": "同页推演",
    "formula": "推演结论",
    "change": "比较变化",
    "state": "状态流转",
    "fork": "判断条件",
    "path": "示范步骤",
    "contrast": "对比差异",
    "cause": "解释原因",
    "facts": "定位数据",
    **KINDS,
}
REASONS = {
    "tree": "保留上位概念，按口播展开各项",
    "timeline": "逐个标出时间与事件，节点表示次序",
    "bars": "共用零起点和量纲，依次比较大小",
    "loop": "按讲稿回到起点，展示完整循环",
    "chain": "逐段连接原文中的原因和后果",
    "route": "沿示意路径移动，保留已到达的地点",
    "dialogue": "按说话人分侧，回应在第二句出现",
    "practice": "保持选项位置，作答停顿内不显示答案",
    "feedback": "沿用题面位置，指出选项和理由",
    "steps": "同一页依次累积，后续步骤暂不出现",
    "outline": "按讲稿明确列出的数量和顺序逐项呈现",
    "detail": "保留上文已经讲过的项目，随口播聚焦当前一项及其说明",
    "prompt": "先给条件，隐藏选项和答案",
}


def choose_theme(data, scenes):
    requested = data.get("design_theme") or "auto"
    if requested != "auto":
        if requested not in THEMES:
            raise ValueError("请选择有效的视觉主题。")
        return requested, "按作者选择"
    kinds = Counter(s.get("direction", {}).get("diagram", {}).get("kind") for s in scenes)
    if kinds["bars"]:
        return "business", "同量纲数据需要清晰的尺度"
    if kinds["verify"] or kinds["chain"]:
        return "tech", "逐段展示验证依据或因果链"
    if kinds["state"] or kinds["dialogue"]:
        return "cinema", "衔接情境和状态变化"
    if kinds["tree"] or kinds["loop"]:
        return "board", "适合分层展开或循环示意"
    if kinds["change"] + kinds["formula"] >= 2:
        return "night", "连续变化的数据需要突出读数"
    return "illustration", "用明快插画引出案例"


def direct_course(draft, data):
    scenes = draft["scenes"]
    theme, why = choose_theme(data, scenes)
    rhythm = []
    previous = None
    streak = 0
    variants = Counter()
    for i, s in enumerate(scenes):
        d = s.get("direction", {})
        diagram = d.get("diagram", {})
        kind = diagram.get("kind")
        layout = d.get("layout")
        locked = not d or bool(
            s["assets"] or s["comparison"] or s["criterion"] or s["result"] or d.get("selection") != "auto"
        )
        s.pop("directing", None)
        if locked:
            phase = "保留原稿"
            framing = "原始构图"
            reason = "保留指定素材、证据或作者的排版"
        elif kind:
            phase = PHASES[kind]
            framing = "连续图解" if diagram.get("continuity") else diagram["name"]
            reason = REASONS.get(kind, "按旁白依次定位关键内容")
            if diagram.get("continuity", {}).get("previous"):
                reason = "沿用上镜的对象和位置，衔接下一次变化"
        elif s["role"] in ("作答", "揭晓") or s["fields"] or layout not in ("story", "cover", "close"):
            phase = s["role"]
            framing = d["name"]
            reason = "保留证据及练习节奏"
        else:
            opening = i == 0
            ending = i == len(scenes) - 1
            phase = "引出问题" if opening else ("带回工作" if ending else "交代情境")
            framing = "主画面" if opening else ("行动提示" if ending else "情境近景")
            reason = "用首句建立任务" if opening else ("把结尾落在行动上" if ending else "用插画定位当前情境")
            if d.get("prop"):
                framing = d["name"]
                reason = "用本地道具演示动作"
            elif layout == "story":
                # Keep long voiced runs readable. Alternate the focus, not the facts.
                if (previous == "story" and streak % 3 == 2) or s["estimated_seconds"] >= 10:
                    framing = "重点提取"
                    reason = "长句或连续情境改用分句强调，保留原声"
                elif variants["story"] % 2:
                    framing = "插画特写"
                    reason = "变化景别，避免连续相同构图"
        if layout == "story" and not d.get("prop") and not s["fields"]:
            variants["story"] += 1
        # One continuous graphic must not change its background on a cut.
        family = kind or layout
        streak = streak + 1 if family == previous else 1
        previous = family
        record = dict(phase=phase, framing=framing, reason=reason, locked=locked)
        if d and not locked:
            d["theme"] = theme
            d["framing"] = framing
            if (
                kind in ("path", "cause", "contrast")
                and len(diagram["parts"]) <= 3
                and all(len(p["value"]) <= 20 for p in diagram["parts"])
            ):
                d["variant"] = variants[kind] % 2
                variants[kind] += 1
        s["directing"] = record
        if rhythm and rhythm[-1]["phase"] == phase:
            rhythm[-1]["to"] = s["id"]
        else:
            rhythm.append({"phase": phase, "from": s["id"], "to": s["id"]})
    # Compare primary illustrations in a short window. Secondary cuts are known only after narration.
    primary = []
    recent = []
    for i, s in enumerate(scenes):
        d = s.get("direction", {})
        note = s["directing"]
        key = None
        if (
            d.get("layout") in ("cover", "story")
            and not note["locked"]
            and d.get("art")
            and note["framing"] != "重点提取"
        ):
            key = d["art"][0]["key"]
            if d["layout"] == "story" and not note["locked"]:
                note["nearby"] = recent[-4:]
                if key in note["nearby"]:
                    key = None
        if key:
            recent.append(key)
        primary.append(key)
    for i, s in enumerate(scenes):
        note = s["directing"]
        if "nearby" in note:
            note["nearby"].extend(k for k in primary[i + 1 : i + 4] if k and k != primary[i])
    draft["director_plan"] = dict(
        theme=theme,
        name=THEMES[theme],
        reason=why,
        sequence=rhythm,
        exercises=sum(s.get("hold_seconds", 0) > 0 for s in scenes),
        protected=sum(s["directing"]["locked"] for s in scenes),
    )
