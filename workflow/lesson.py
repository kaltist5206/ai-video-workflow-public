"""Group related narration into persistent pages without changing source or audio IDs."""

import re

from .teaching import diagram, item

# Only group consecutive, explicitly related statements. A shared topic word is not enough.
PAIRS = {
    "过去": {"现在", "如今"},
    "原先": {"现在", "如今"},
    "以前": {"现在", "如今"},
    "原来": {"现在", "如今"},
    "修改前": {"修改后"},
    "调整前": {"调整后"},
    "误区": {"后果", "原因", "正解", "做法"},
    "误判": {"后果", "原因", "依据", "纠正"},
    "问题": {"原因", "影响", "风险", "做法"},
    "现象": {"原因", "风险", "判断", "依据"},
    "案例": {"问题", "风险", "误判", "做法", "判断"},
    "情境": {"问题", "误判", "风险", "做法"},
    "风险": {"原因", "做法", "对策", "依据"},
    "原因": {"做法", "对策", "依据", "解决办法"},
    "后果": {"做法", "对策", "原因"},
    "依据": {"做法", "判断", "结论", "验证"},
    "判断": {"依据", "理由", "验证"},
    "做法": {"理由", "验证", "结果", "检查"},
    "错误示例": {"正确示例", "改进示例"},
    "预期": {"实际", "实测"},
    "示例规则": {"输入", "条件", "示例输入"},
    "示例输入": {"计算", "推算", "判断"},
    "推算": {"结论", "判断", "结果", "预期"},
    "计算": {"结论", "判断", "结果", "预期"},
    "实际": {"差异", "结论"},
    "差异": {"原因", "处理", "验证"},
    "条件": {"动作", "处理", "结果"},
    "动作": {"结果", "验证"},
}
HEADING = re.compile(r"([^，,：:、。！？\s]{1,8})[，,：:]\s*(.{2,36})[。！!]?")
END = "。！! "
LIMIT = 34


def drawing(s):
    return s.get("direction", {}).get("diagram", {})


def eligible(s, details, overrides):
    d = s.get("direction", {})
    row = details[s["step_id"] - 1] if details else {}
    edit = overrides.get(s["id"], {})
    return (
        d.get("selection") == "auto"
        and not any(
            s.get(k) for k in ("assets", "comparison", "criterion", "result", "fields", "check", "focus")
        )
        and s["role"] not in ("作答", "揭晓")
        and not any(row.get(k) or edit.get(k) for k in ("visual", "motion", "media_disabled"))
        and not s["voice"].endswith(("？", "?"))
    )


CONNECTORS = (
    ("原因", r"^(?:因为|这是因为|原因是|之所以)"),
    ("后果", r"^(?:否则|这会|这就会|这样会|结果却)"),
    ("判断", r"^(?:因此|所以|由此|这意味着|可见)"),
    ("举例", r"^(?:例如|比如|举个例子)"),
    ("补充", r"^(?:此外|同时还|也就是说|进一步说|换句话说)"),
    ("下一步", r"^(?:接下来|接着|然后|随后|最后)"),
)


def connected_entries(shots, free):
    """Within a source paragraph require a connector, across paragraphs require the same explicit heading."""
    first = shots[0]
    entries = []
    duration = 0
    for s in shots:
        text = s["voice"].rstrip(END)
        d = s.get("direction", {})
        if (
            not free(s)
            or d.get("layout") not in ("story", "close", "cover")
            or d.get("prop")
            or not 2 <= len(text) <= LIMIT
            or not text.strip("，, ")
            or s["screen"] != first["screen"]
            or duration + s["estimated_seconds"] > 36
        ):
            break
        if entries and first["step_id"] != s["step_id"] and not first["screen"]:
            break
        label = next((label for label, pattern in CONNECTORS if re.search(pattern, text)), None)
        if not entries:
            label = "要点"
        elif not label and not first["screen"]:
            break
        elif not label:
            label = "要点" + str(len(entries) + 1)
        if any(label == a for a, b in entries):
            break
        entries.append((label, text))
        duration += s["estimated_seconds"]
    return entries


def collect(scenes, pos, free):
    """Return the shots on a page and a semantic page name. Never merge encoded clips."""
    s = scenes[pos]
    plan = drawing(s)
    kind = plan.get("kind")
    group = [s]
    if kind in ("prompt", "practice"):
        # These already share a question and anchored answer choices.
        if kind == "prompt":
            if pos + 1 == len(scenes) or drawing(scenes[pos + 1]).get("kind") != "practice":
                return group, plan["name"]
            group.append(scenes[pos + 1])
        n = pos + len(group)
        if n < len(scenes) and drawing(scenes[n]).get("kind") == "feedback":
            group.append(scenes[n])
        return group, "练习与反馈" if drawing(group[-1])["kind"] == "feedback" else "随堂练习"
    name = s.get("screen") or s.get("direction", {}).get("name") or s["purpose"]
    if not free(s):
        return group, name
    if kind == "outline" and len(plan["parts"]) <= 4:
        labels = [p["value"] for p in plan["parts"]]
        for j, other in enumerate(scenes[pos + 1 : pos + 1 + len(labels)]):
            d = drawing(other)
            if not (
                free(other)
                and d.get("kind") == "detail"
                and d["origin"] == s["id"]
                and d["current"] == j
                and other["screen"] in ("", s["screen"])
                and len("，".join(p["value"] for p in d["parts"])) <= LIMIT
            ):
                break
            group.append(other)
        # Avoid switching layout midway through an incomplete list.
        if len(group) != len(labels) + 1:
            return [s], name
        heading = s["screen"] or plan["subject"]
        mode = "分步示范" if plan["ordered"] else "要点讲解"
        plan["sheet"] = dict(mode=mode, heading=heading, total=len(labels), history=[], row=-1)
        history = []
        for j, other in enumerate(group[1:]):
            d = drawing(other)
            d["sheet"] = dict(mode=mode, heading=heading, total=len(labels), history=history.copy(), row=j)
            history.append("，".join(p["value"] for p in d["parts"]))
        return group, heading
    if kind or s.get("direction", {}).get("layout") not in ("story", "cover"):
        return group, name
    # A short chain of explicit rhetorical labels can form a page without a formal outline.
    entries = []
    for other in scenes[pos : pos + 4]:
        direction = other.get("direction", {})
        if (
            not free(other)
            or drawing(other).get("kind") not in (None, "path")
            or direction.get("layout") not in ("story", "cover", "close", "path")
            or other["screen"] != s["screen"]
        ):
            break
        m = HEADING.fullmatch(other["voice"].rstrip(END))
        if not m or not m[2].strip("，, ") or len(m[2]) > LIMIT or any(m[1] == a for a, _ in entries):
            break
        if entries and m[1] not in PAIRS.get(entries[-1][0], set()):
            break
        if entries and sum(v["estimated_seconds"] for v in group) + other["estimated_seconds"] > 36:
            break
        if entries:
            group.append(other)
        entries.append((m[1], m[2]))
    if len(entries) < 2:
        entries = connected_entries(scenes[pos : pos + 4], free)
        if len(entries) < 2:
            return [s], name
        group = scenes[pos : pos + len(entries)]
    heading = s["screen"] or " · ".join(k for k, _ in entries)
    for j, (other, (_, body)) in enumerate(zip(group, entries)):
        pieces = [v.strip() for v in re.split("[，,]", body) if v.strip()]
        sheet = dict(
            mode="对照讲解" if len(group) == 2 else "案例推演",
            heading=s["screen"],
            total=len(entries),
            row=j,
            history=["，".join(v.strip() for v in re.split("[，,]", b) if v.strip()) for _, b in entries[:j]],
        )
        d = diagram(
            "explanation", [item(v) for v in pieces], labels=[k for k, v in entries[: j + 1]], sheet=sheet
        )
        other["direction"] = dict(
            layout="explanation", name=d["name"], diagram=d, reverse=False, selection="auto", art=[]
        )
    return group, heading


def diagnose(scenes):
    """Evidence for editing, not a grade. Terms alone do not establish mastery."""
    hints = []
    previous = {}
    found = {"case": [], "reason": [], "practice": [], "feedback": []}
    for i, s in enumerate(scenes):
        d = drawing(s)
        voice = s["voice"]
        sid = s["id"]
        if s["role"] == "作答":
            if s.get("hold_seconds"):
                found["practice"].append(sid)
            continue
        if s["role"] == "揭晓":
            found["feedback"].append(sid)
            reason = re.sub(r"^(?:正确)?答案\s*(?:是|为|选)?\s*[：:]?\s*[A-F][，,。:： ]*", "", voice).strip(
                END
            )
            choices = s.get("answer_choices", [])
            if len(reason) < 6 or reason in choices:
                hints.append(f"{sid} 揭晓只给了结论，补一句决定答案的依据，说明另一个选择为什么会出错。")
            continue
        text = voice.strip(END)
        if len(text) >= 8 and not s.get("assets") and not text.endswith(("？", "?")):
            if text in previous:
                hints.append(
                    f"{sid} 与 {previous[text]} 旁白重复。若没有新证据，改用一个不同条件的实例或合并讲解。"
                )
            else:
                previous[text] = sid
        if (
            any(s.get(k) for k in ("assets", "criterion", "comparison"))
            or d.get("kind") in ("contrast", "formula", "change", "facts", "dialogue", "verify", "state")
            or re.search("案例|举例|例如|比如|示例|假如|假设|实际|现象|误判|误区", voice)
        ):
            found["case"].append(sid)
        if d.get("kind") in ("cause", "chain", "fork", "verify", "formula") or re.search(
            "因为|所以|否则|一旦|才算|只要|只有|导致|意味着|原因|误判|风险是|才能|依据是|如果|就会|凭什么|以免|证据是|因此|以.+为准",
            voice,
        ):
            if not voice.endswith(("？", "?")):
                found["reason"].append(sid)
        if d.get("kind") == "outline":
            count = 0
            for other in scenes[i + 1 :]:
                if drawing(other).get("origin") != sid:
                    break
                count += 1
            missing = [p["value"] for p in d["parts"][count:]]
            if missing:
                hints.append(
                    f"{sid} 的“{'、'.join(missing)}”没有逐项展开，可用同一案例示范怎么判断，或删减次要名词。"
                )
    if not found["case"]:
        hints.append("未识别出具体案例。补一个真实情境或标明示例，写明当时能看到的两条信息。")
    if not found["reason"]:
        hints.append("没有识别到判断依据。用一个容易犯的错误，讲清哪条证据能改变决定及其原因。")
    if not found["practice"]:
        hints.append("换一个条件，让学员独立做一次选择，停顿后解释对错。")
    elif not found["feedback"]:
        hints.append("补上练习答案、理由和容易选错的原因。")
    return dict(signals=found, suggestions=hints)


def arrange(draft, data, overrides):
    scenes = draft["scenes"]

    def free(s):
        return eligible(s, data.get("shot_details"), overrides or {})

    groups = []
    pos = 0
    while pos < len(scenes):
        group, title = collect(scenes, pos, free)
        groups.append((group, title))
        pos += len(group)
    visual = draft["visual_plan"]
    by_id = {s["id"]: s for s in scenes}
    for row in visual["scenes"]:
        if drawing(by_id[row["scene"]]).get("kind") == "explanation":
            row.update(layout="同页推演", diagram="explanation", art=[])
    visual.update(
        illustrations=len({pic["key"] for s in scenes for pic in s.get("direction", {}).get("art", [])}),
        diagrams=sum("diagram" in c for c in visual["scenes"]),
    )
    return groups


def summarize(draft, groups):
    pages = []
    for group, title in groups:
        pid = f"P{len(pages) + 1:02}"
        ids = [s["id"] for s in group]
        first = group[0]
        if len(group) == 1 and not first.get("screen") and first["role"] not in ("作答", "揭晓"):
            text = first["voice"].strip(END)
            if text:
                title = text if len(text) <= 22 else text[:21] + "…"
        pages.append(dict(id=pid, title=title, scenes=ids))
        for s in group:
            s["directing"]["page"] = pid
            if drawing(s).get("sheet"):
                s["directing"]["reason"] = "在同一页保留已讲的依据，按本句旁白逐项补全"
    draft["director_plan"]["lesson"] = dict(
        pages=pages,
        page_count=len(pages),
        grouped_pages=sum(len(p["scenes"]) > 1 for p in pages),
        **diagnose(draft["scenes"]),
    )


def locate_pages(draft):
    lesson = draft.get("director_plan", {}).get("lesson")
    if not lesson:
        return
    scenes = {s["id"]: s for s in draft["scenes"]}
    for page in lesson["pages"]:
        first, last = (scenes[page["scenes"][i]] for i in (0, -1))
        page.update(start=first["start_seconds"], end=round(last["start_seconds"] + last["seconds"], 3))
