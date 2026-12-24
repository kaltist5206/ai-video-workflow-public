"""Link explicit transitions only. Never infer identity from a shared number alone."""

import re

from .teaching import NUM, OP, UNCERTAIN, UNITS


def numeric_warning(scene):
    text = scene["voice"]
    if (
        scene.get("assets")
        or scene.get("comparison")
        or scene.get("role") in ("作答", "揭晓")
        or text.endswith(("?", "？"))
    ):
        return ""
    if scene.get("direction", {}).get("diagram", {}).get("kind") in ("formula", "change"):
        return ""
    values = re.findall(NUM, text)
    change = re.search(r"从|原为|由", text) and re.search("降|升|增|涨|缩短|减少|变为|调整为", text)
    if len(values) < 2 or not (change or (len(values) >= 3 and OP.search(text))):
        return ""
    if UNCERTAIN.search(text):
        return "有条件、目标或未核实的数字，请确认原句的限定条件。"
    units = set(re.findall(rf"{NUM}[”」 ]*({UNITS})", text))
    if len(units) > 1:
        return "原文单位不一致，请核对 " + "、".join(sorted(units)) + "。未生成计算图。"
    return "无法验证数值、单位或变化方向，请核对原文。未生成计算图。"


def transition(scene):
    d = scene.get("direction", {}).get("diagram", {})
    kind = d.get("kind")
    if kind not in ("state", "formula", "change") or scene.get("screen"):
        return
    parts = d["parts"]
    subject = d.get("subject") if kind != "formula" else parts[0]["label"]
    if not subject or re.fullmatch(r"原有|原来|现在|原本|现有|共有|当天|总数|一共|共|当前|原|数量", subject):
        return
    if kind == "state":
        return ("state", subject, "")
    # Discrete counts only. Do not convert people to copies, or units of measurement to counters.
    if d["unit"] not in (
        "件",
        "个",
        "箱",
        "份",
        "人",
        "台",
        "张",
        "册",
        "套",
        "页",
        "笔",
        "批",
        "单",
        "包",
        "辆",
        "名",
        "枚",
        "条",
        "瓶",
        "袋",
        "本",
    ):
        return
    if kind == "formula" and d["operator"] not in ("+", "−"):
        return
    if not all(p["value"].isdigit() and 0 <= int(p["value"]) <= 60 for p in parts):
        return
    return ("count", subject, d["unit"])


def link_transitions(scenes):
    """Attach backward-only state after overrides. A break or mismatch always ends a run."""
    previous = None
    key = None
    links = []
    for scene in scenes:
        current = transition(scene)
        if current and current == key:
            old = previous["direction"]["diagram"]
            new = scene["direction"]["diagram"]
            shared = old["parts"][-1]["value"]
            if shared == new["parts"][0]["value"]:
                origin = old.setdefault(
                    "continuity",
                    {"id": previous["id"], "kind": key[0], "subject": key[1], "unit": key[2], "history": []},
                )
                # Keep two preceding items at most. The renderer never sees future values.
                new["continuity"] = dict(
                    origin,
                    previous=previous["id"],
                    history=[*origin["history"], old["parts"][0]["value"]][-2:],
                    equation=(
                        f"{old['parts'][0]['value']}  {old['operator']}  {old['parts'][1]['value']}  =  {shared}"
                        if old["kind"] == "formula"
                        else ""
                    ),
                )
                links.append(
                    {
                        "source": previous["id"],
                        "target": scene["id"],
                        "subject": key[1],
                        "value": shared,
                        "unit": key[2],
                        "kind": key[0],
                    }
                )
        key, previous = current, scene
    return links
