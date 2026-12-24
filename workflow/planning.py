"""Plan with the author's material before asking any provider to generate media."""

import hashlib
import math
import re
from pathlib import PurePosixPath


RANGES = {"1-2分钟": (60, 120), "2-4分钟": (120, 240), "5-10分钟": (300, 600)}


def clauses(text):
    # Keep punctuation, decimal points, IDs and original business terms intact.
    return [s.strip() for s in re.findall(r".+?(?:[。！？；，、!?;]+[”’」』）]*|$)", text, re.S) if s.strip()]


def estimate(text):
    seconds = 0
    for clause in clauses(text):
        units = re.findall(r"[A-Za-z]+|\d+(?:\.\d+)?|[^\W_]", clause)
        seconds += max(1.4, len(units) / 4.2 + 0.23)
    return round(seconds, 2)


def asset_names(files):
    names = [PurePosixPath(name.replace("\\", "/")).name for name, _ in files]
    if len(set(names)) != len(names) or any(not n for n in names):
        raise ValueError("请给每张截图使用不同的文件名，再选择素材。")
    return names


def focus_region(value):
    if value is None or value == []:
        return None
    if (
        not isinstance(value, list)
        or len(value) != 4
        or any(type(n) not in (int, float) or not math.isfinite(n) for n in value)
    ):
        raise ValueError("高亮区域需填写左、上、宽、高四个百分比。")
    x, y, w, h = value
    if not (0 <= x < 100 and 0 <= y < 100 and w > 0 and h > 0 and x + w <= 100 and y + h <= 100):
        raise ValueError("高亮区域须完全位于截图内。")
    return value


def split_shots(text, recognize=False, director=False):
    text = re.sub(r"(?<=[，,；;])(?=\s*(?:正确)?答案\s*(?:[是为选：:]|[A-F](?![A-Za-z])))", "。", text)
    # A quiz and its explicit answer may be entered on one line of the normal form.
    if text.startswith(("自测", "请判断", "请你选", "练习", "请先判断")):
        text = re.sub(r"(?<=[，,；;])(?=答案[是：:]|反馈[：:])", "。", text)
    if recognize and director and ("“" in text or "「" in text):
        from .relations import extended

        paired = extended(text)
        if paired and paired["kind"] == "dialogue":
            return [text]
    if recognize and re.search("[；;]", text):
        from .teaching import connected_clauses

        # Hard boundaries and source rows are never crossed. Preserve the original voice.
        sentences = re.findall(r".+?(?:[。！？!?]+[”’」』）]*|$)", text, re.S)
        return [
            shot
            for span in sentences
            for shot in ([span.strip()] if connected_clauses(span.strip(), director) else split_shots(span))
        ]
    return [s.strip() for s in re.findall(r".+?(?:[。！？；!?;]+[”’」』）]*|$)", text, re.S) if s.strip()]


def update_budget(draft):
    estimated = round(sum(s["estimated_seconds"] for s in draft["scenes"]), 2)
    bounds = draft["target_range"]
    issues = list(draft["material_issues"])
    if bounds[0] is not None and estimated < bounds[0]:
        issues.append("请补充一个有判断依据的案例，或说明怎样核对操作结果。")
    if bounds[1] is not None and estimated > bounds[1]:
        issues.append("请精简次要步骤，或拆成两节课程。")
    draft.update(
        estimated_seconds=estimated,
        short_preview=not draft.get("course_mode") and estimated < bounds[0],
        issues=issues,
        next_action=issues[0] if issues else "",
    )


def material_issues(scenes, data):
    demo = data["video_type"] == "操作演示"
    issues = []
    if demo:
        for scene in scenes:
            stage = (
                "定位列表或搜索（A01）"
                if scene["step_id"] == 1
                else "完成后的本人记录（A03）"
                if scene["step_id"] == scenes[-1]["step_id"]
                else "操作入口或提交前状态（A02）"
            )
            if not scene["assets"]:
                issues.append(
                    f"{scene['id']}（步骤 {scene['step_id']}）：请补充{stage}截图，使“{scene['step'][:25]}”可核对。"
                )
        if not any(s["result"] and s["assets"] for s in scenes):
            issues.append("请补充 A03 完成状态的真实截图，并填写能证明成功的字段。")
    goal = data.get("goal", "").strip()
    if not goal:
        issues.append("请写下观众看完能独立完成的一个动作。")
    return issues


def plan(data, files, config):
    steps = [s.strip() for s in data["steps"].splitlines() if s.strip()]
    if not 1 <= len(steps) <= 60 or any(len(s) > 1500 for s in steps):
        raise ValueError("请填写 1 至 60 个步骤，每行最多 1500 字。")
    target = config["targets"].get(data["duration"])
    if type(target) is not int or not 1 <= target <= 600:
        raise ValueError("工作流未定义有效的目标时长")
    bounds = RANGES.get(data["duration"], (target, target))
    names = asset_names(files)
    catalog = {
        name: hashlib.sha256(content).hexdigest() for name, (_, content) in zip(names, files) if content
    }
    details = data.get("shot_details")
    if details is not None and (not isinstance(details, list) or len(details) != len(steps)):
        raise ValueError("素材绑定行数与步骤不符，请重新核对。")
    if details is None and len(names) > len(steps):
        raise ValueError("截图多于步骤，请在分镜设置里选择每张图的用途。")
    demo = data["video_type"] == "操作演示"
    scenes = []

    def add(step_id, purpose, voice, label, assets, region, evidence="", result="", comparison=()):
        scenes.append(
            dict(
                id=f"S{len(scenes) + 1:02}",
                step_id=step_id,
                step=steps[step_id - 1],
                purpose=purpose,
                action=steps[step_id - 1],
                comparison=list(comparison),
                criterion=evidence,
                result=result,
                screen=label.strip()[:36],
                voice=voice,
                assets=assets,
                focus=region,
                source="upload" if assets else "text",
                asset_ids=[catalog[n] for n in assets if n in catalog],
                seconds=estimate(voice),
                estimated_seconds=estimate(voice),
            )
        )

    for idx, step in enumerate(steps):
        row = details[idx] if details is not None else {"asset": names[idx] if idx < len(names) else ""}
        if not isinstance(row, dict):
            raise ValueError("分镜设置格式有误。")
        fields = ("asset", "after", "criterion", "result", "screen")
        if any(not isinstance(row.get(k, ""), str) or len(row.get(k, "")) > 1500 for k in fields):
            raise ValueError("请检查分镜文字和文件名。")
        asset, after, evidence, result, label = (row.get(k, "").strip() for k in fields)
        if any(n not in names for n in (asset, after) if n):
            raise ValueError(f"步骤 {idx + 1} 引用的截图未上传。")
        region = focus_region(row.get("focus"))
        if (region or after) and not asset:
            raise ValueError(f"步骤 {idx + 1} 需要先选择定位截图。")
        if after and after == asset:
            raise ValueError(f"步骤 {idx + 1} 的前后对照需要两张不同截图。")
        comparison = [row.get("left", ""), row.get("right", "")]
        if not all(isinstance(text, str) and len(text) <= 60 for text in comparison):
            raise ValueError("每条对照材料最多 60 字。")
        if demo or not all(comparison):
            comparison = []
        assets = [asset] if asset else []
        step_id = idx + 1
        purpose = {"经验分享": "经验要点", "知识讲解": "知识要点"}.get(data["video_type"], "定位")
        prefs = config.get("presentation", {})
        recognize = (
            prefs.get("relation_planning")
            and prefs.get("teaching_diagrams")
            and (data.get("visual_style") or prefs.get("style")) == "illustrated"
            and not (
                demo
                or assets
                or comparison
                or evidence
                or result
                or after
                or row.get("visual")
                or row.get("motion")
            )
        )
        for part in ([step] if data.get("course_mode") else split_shots(step, recognize, prefs.get("director", False)) or [step]):
            add(step_id, purpose, part, label, assets, region, comparison=comparison)
        if evidence:
            add(step_id, "判断依据", evidence, label, assets, region, evidence=evidence)
        if result or after:
            add(
                step_id,
                "结果对照" if after else "结果核对",
                result or "请对照前后两张截图，核实操作结果。",
                label,
                assets + [after] if after else assets,
                None if after else region,
                evidence,
                result,
            )
    # A writer may supply just one situation and two labelled examples. Keep their
    # original step IDs so positional uploads and future revisions stay attached.
    practice_goal = ""
    if (
        config.get("timeline", {}).get("version") == 1
        and data["video_type"] == "经验分享"
        and len(steps) == 3
        and sum(estimate(x) for x in steps) >= bounds[0]
    ):
        negative = next(
            (i for i, s in enumerate(steps) if s.startswith(("遗漏例", "反例", "不完整例"))), None
        )
        positive = next((i for i, s in enumerate(steps) if s.startswith(("完整例", "正例"))), None)
        if negative is not None and positive is not None:
            order = sorted((positive, negative))
            answer = "记录一" if positive == order[0] else "记录二"
            record_labels = {
                step_id + 1: "记录" + ("一" if rank == 0 else "二") for rank, step_id in enumerate(order)
            }
            for item in scenes:
                if item["step_id"] in record_labels and not item["screen"]:
                    item["screen"] = record_labels[item["step_id"]]
            values = re.findall(r"[“「]([^”」]{1,24})[”」]", steps[positive])[:3]
            reason = (
                (
                    "因为它写清了"
                    + "、".join("“" + v + "”" for v in values)
                    + "，这份记录让人一看就知道该做什么。"
                )
                if values
                else "因为它交代了完整例中的处理依据，这份记录让人一看就知道该做什么。"
            )
            add(
                1,
                "开场问题",
                (data.get("title") or data["problem"][:72]).rstrip("。？") + "？",
                "这次要解决的问题",
                [],
                None,
            )
            opening = scenes.pop()
            scenes.insert(0, opening)
            practice_goal = "从两份记录中选出能让同事接手的一份，并指出依据。"
            add(
                negative + 1,
                "作答",
                "自测一下，换一位同事来处理，面对“记录一”和“记录二”，你会交出哪份记录，让对方直接行动？",
                "你会把哪份记录交给同事？",
                [],
                None,
            )
            add(positive + 1, "揭晓", f"答案是“{answer}”，{reason}", "核对判断依据", [], None)
            for i, scene in enumerate(scenes, 1):
                scene["id"] = f"S{i:02}"
    if not data.get("course_mode") and not demo and config.get("presentation", {}).get("dynamic_lessons"):
        from .quiz import group_options

        group_options(scenes, estimate)
    if len(scenes) > 180:
        raise ValueError("分镜超过 180 个，请减少步骤或分成多课。")
    goal = data.get("goal", "").strip()
    goal = goal or practice_goal
    issues = material_issues(scenes, dict(data, goal=goal))
    draft = dict(
        learning_goal=goal,
        asset_catalog=catalog,
        target_seconds=target,
        target_range=list(bounds),
        material_issues=issues,
        scenes=scenes,
    )
    if data.get("course_mode"):
        from .curriculum import direct_units, validation_notes
        draft["course_mode"]=data["course_mode"]
        if data["course_mode"]=="standard":
            draft.update(target_range=[None, None],target_seconds=round(sum(s["estimated_seconds"] for s in scenes)))
        update_budget(draft)
        direct_units(draft,data,config)
        draft["material_issues"]=validation_notes(data,draft,{})
        update_budget(draft)
        return draft
    update_budget(draft)
    if (config.get("generated_media") or config.get("presentation")) and config.get("timeline", {}).get(
        "version"
    ) == 1:
        from .art_direction import direct
        from .timeline import plan_events
        from .media_plan import assign_media

        plan_events(scenes, float(config["timeline"].get("answer_pause_seconds", 2)))
        direct(draft, data, config)
        assign_media(draft, data, config)
    return draft
