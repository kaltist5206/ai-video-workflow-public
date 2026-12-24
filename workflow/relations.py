"""Bounded Chinese relation grammar. Return only text spans found in the input."""

import re
from decimal import Decimal

KINDS = {
    "timeline": "事件时间轴",
    "tree": "分类展开",
    "bars": "同量纲比较",
    "route": "路径演示",
    "loop": "循环过程",
    "chain": "因果链",
    "dialogue": "对话演示",
}


def extended(text):
    # Lazy import keeps the numerical grammar shared with formulas and changes.
    from .teaching import NUM, STOP, UNCERTAIN, UNITS, diagram, item, number

    if len(text) > 200 or text.endswith(("？", "?")):
        return
    line = text.rstrip("。！! ").strip()
    dialogue = re.fullmatch(
        r"([^，。：“”]{1,7}?)(?:问|说)[：:]?[“「]([^”」]{2,23})[”」][，,]?([^，。：“”]{1,7}?)(?:回答|答|说|回复)[：:]?[“「]([^”」]{2,23})[”」]",
        line,
    )
    if dialogue and dialogue[1] != dialogue[3] and not re.search("答案|应选|正确选项|自测|考考", line):
        return diagram(
            "dialogue",
            [
                item(dialogue[2], label=dialogue[1]),
                item(dialogue[4], label=dialogue[3]),
            ],
        )
    if (
        re.search("[。？！!?]", line)
        or UNCERTAIN.search(line)
        or re.search(
            r"不(?:会|能|是|应|从|得|包括|包含|导致|引发|再)|否认|没有|禁止|避免|务必不要|未能|尚未|不一定|待核|防止|能否|是否|如有|若|除非|假定|答案|并无",
            line,
        )
    ):
        return
    transfer = re.fullmatch(
        r"(?:(?:看|来看|以)[^，]{1,12}(?:迁移|切换|为例)，)?"
        r"([^，]{1,12}?)(?:从|由)\s*([^，]{1,16}?)\s*(迁移|切换)(?:到|至|为)\s*([^，]{1,16})",
        line,
    )
    if transfer and not re.search(r"未|不|没|将|要|需|能|准备|打算|拟|欲|建议|待|或|吗|再", line):
        subject, before, action, after = (v.strip() for v in transfer.groups())
        if all((subject, before, after)) and before != after:
            return diagram(
                "contrast",
                [item(before, label=action + "前"), item(after, label=action + "后")],
                subject=subject,
                transition=action,
            )
    path = re.fullmatch(
        r"(?:[^，。]{1,8}，)?从([^，]{1,10})出发，(?:沿途)?(?:经过|途经|经由)([^，]{1,10})，(?:最后|再|最终)?(?:到达|抵达|到)([^，]{1,10})",
        line,
    )
    if path:
        return diagram(
            "route",
            [item(v, label=k) for v, k in zip(path.groups(), ("起点", "途经", "终点"))],
        )
    loop = re.fullmatch(
        r"(?:先|首先)([^，]{2,10})，(?:接着|再|然后)([^，]{2,10})，(?:随后|最后|再|接着)([^，]{2,10})，(?:再|然后|接着|最后)?(?:回到|返回|重新)([^，]{2,10})",
        line,
    )
    if loop and loop[1] == loop[4] and len(set(loop.groups()[:3])) == 3:
        return diagram("loop", [item(v) for v in loop.groups()])
    chain = re.fullmatch(
        r"([^，]{2,13})(?:导致|引发)([^，]{2,13})，?(?:进而|继而|从而)(?:导致|引发|造成)([^，]{2,13})",
        line,
    )
    if chain and not re.search("可能|将会|容易|也许|或许|会导致", line):
        return diagram(
            "chain",
            [item(s, label=k) for s, k in zip(chain.groups(), ("原因", "影响", "后果"))],
        )
    tree = re.fullmatch(
        r"([^，：]{2,13}?)(?:可以|可)?(?:分为|包括|包含|由以下部分组成)[：:]?([^。]{3,60})",
        line,
    )
    if tree and not INVENTORY.fullmatch(line):
        values = [v.strip() for v in re.split(r"、|，", tree[2])]
        # Only split a final conjunction, never an internal character in an earlier name.
        match = re.fullmatch(r"(.{2,10}?)(?:以及|和|与|及)(.{2,10})", values[-1])
        if match:
            values[-1:] = match.groups()
        if (
            2 <= len(values) <= 4
            and len(set(values)) == len(values)
            and all(
                1 <= len(v) <= 10
                and not re.search(r"还要|因此|[：；]|等$|分别|其中|需要|然后|例如|只有|但是|应当", v)
                for v in values
            )
        ):
            return diagram("tree", [item(v) for v in values], subject=tree[1])
    # Spoken clock labels are ordinal, not a quantitative time scale.
    values = line.split("，")
    if not 2 <= len(values) <= 4:
        return
    stamps = []
    last = -1
    for v in values:
        m = re.fullmatch(rf"((早上|上午|下午|晚上|中午)?({NUM})点(半|{NUM}分)?)([^，]{{2,12}})", v)
        if not m:
            break
        hour = number(m[3])
        minutes = number(m[4][:-1]) if m[4] and m[4] != "半" else (30 if m[4] else 0)
        if (
            hour is None
            or minutes is None
            or int(hour) != hour
            or int(minutes) != minutes
            or not 0 <= hour <= 23
            or not 0 <= minutes < 60
        ):
            return
        if m[2] and not 1 <= hour <= 12:
            return
        if m[2] in ("下午", "晚上") and hour < 12:
            hour += 12
        if m[2] == "中午" and hour != 12:
            return
        when = hour * 60 + minutes
        if when <= last:
            return
        last = when
        stamps.append(item(m[5], m[1], m[1]))
    if len(stamps) == len(values):
        return diagram("timeline", stamps)
    # Explicit independent categories only. A common unit + no arithmetic or ranges.
    measures = []
    unit = ""
    for phrase in values:
        m = re.fullmatch(rf"([^，、：]{{1,9}}?)(?:有|为|是|共|计|[：:])?({NUM})({UNITS})", phrase)
        if not m or re.search(
            NUM
            + r"|不|没|未|仅|超|不足|余|少|约|增|下降|低|加|减|共|总|合计|还剩|约|近|超过|低于|至少|最多|至多|少于|多于|领走|取走|用掉|售出|发出|原有|剩下|每|差|超过|高于|限|各|[+\-*/$￥]",
            m[1],
        ):
            return
        value = number(m[2])
        if (
            value is None
            or value < 0
            or value > Decimal(999999)
            or len(format(value, "f") + m[3]) > 9
            or m[3] in ("度", "℃", "个百分点")
            or (unit and unit != m[3])
            or (m[3] in ("%", "％") and value > 100)
        ):
            return
        unit = m[3]
        measures.append(item(format(value, "f"), m[2], m[1].strip(STOP)))
    if (
        3 <= len(measures) <= 4
        and len({p["label"] for p in measures}) == len(measures)
        and all(p["label"] for p in measures)
        and max(Decimal(p["value"]) for p in measures) > 0
    ):
        return diagram("bars", measures, unit=unit)


# These are explicit inventories, not a guess based on arbitrary adjacent nouns.
INVENTORY = re.compile(
    r"(?P<title>[^，,。；;：:、]{0,20}?)(?P<count>[两二三四五六2-6])\s*"
    r"(?P<unit>个?步骤|步|个?部分|个?要素|个?方面|个?要点|项|点|类)"
    r"(?:[，,]?\s*(?:分别是|分别为|依次是|依次为|如下|包括|包含|是|为)\s*[：:]?|[：:，,])\s*"
    r"(?P<items>[^。！？!?；;：:]{3,70})[。！!]?"
)


def inventory(text):
    """Require an explicit count. Preserve compound labels if the count already fits."""
    from .teaching import diagram, item

    match = INVENTORY.fullmatch(text)
    if not match or re.search(
        "假设|假如|可能|如果|没有|不|未|是否|答案|例如|至少|至多|最多|大约|预计", match["title"]
    ):
        return
    raw = match["count"].replace("两", "二")
    count = int(raw) if raw.isdigit() else "零一二三四五六".index(raw)
    title = match["title"]
    if title and not re.search(
        r"(?:包含|包括|可分为|分为|分|共有|有|这|以下|共|的|按|用|看|为|是|走)$", title
    ):
        return
    names = [v.strip() for v in re.split("[、，,]", match["items"])]
    if len(names) == count - 1:
        pair = re.split("以及|和|与|及", names[-1])
        if len(pair) == 2:
            names[-1:] = [v.strip() for v in pair]
    if (
        len(names) != count
        or len(set(names)) != count
        or any(
            not 1 <= len(v) <= 10 or re.search("然后|还要|因此|其中|例如|等$|分别|最后|[“”]", v)
            for v in names
        )
    ):
        return
    return diagram(
        "outline",
        [item(name) for name in names],
        ordered="步" in match["unit"],
        subject=text[: match.end("unit")].strip(),
    )


def link_outlines(scenes, plans, overrides=None):
    """One consecutive run, in declared order. A missing or edited heading breaks the link."""
    from .teaching import diagram, item

    def free(s):
        edit = (overrides or {}).get(s["id"], {})
        return not (
            s["role"] in ("作答", "揭晓")
            or s["fields"]
            or s["assets"]
            or s["comparison"]
            or s["criterion"]
            or s["result"]
            or edit.get("art", "auto") != "auto"
            or edit.get("media_disabled")
        )

    for i, scene in enumerate(scenes):
        if not free(scene) or not (outline := inventory(scene["voice"])):
            continue
        plans[scene["id"]] = outline
        names = [p["value"] for p in outline["parts"]]
        for pos, (name, following) in enumerate(zip(names, scenes[i + 1 :])):
            if not free(following) or following["id"] in plans:
                break
            ordinal = "一二三四五六"[pos]
            heading = re.fullmatch(
                rf"(?:第[{ordinal}{pos + 1}](?:步|项|点)[，,、：: ]*)?{re.escape(name)}[，,：:、]\s*(.{{2,48}})",
                following["voice"],
            )
            if not heading:
                break
            body = [s.strip() for s in re.split("[，,]", heading[1].rstrip("。！!"))]
            if not 1 <= len(body) <= 3 or any(not 1 <= len(v) <= 24 for v in body):
                break
            plans[following["id"]] = diagram(
                "detail",
                [item(v) for v in body],
                subject=outline["subject"],
                labels=names,
                current=pos,
                ordered=outline["ordered"],
                origin=scene["id"],
            )
