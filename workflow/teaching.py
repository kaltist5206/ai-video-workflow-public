"""Grounded teaching diagrams. Extract relations, never generate missing facts."""

import re
from decimal import Decimal
from math import ceil

from .media import FPS
from .relations import KINDS, extended
from .timeline import anchor_time

NAMES = {
    **KINDS,
    "formula": "算式推演",
    "change": "数值变化",
    "state": "状态流转",
    "contrast": "前后变化",
    "cause": "因果关系",
    "path": "流程演示",
    "fork": "条件分支",
    "facts": "数据聚焦",
    "hypothesis": "假设反例",
    "verify": "独立验证",
    "steps": "累计清单",
    "outline": "要点总览",
    "detail": "要点展开",
    "explanation": "同页推演",
    "prompt": "提出问题",
    "practice": "原位作答",
    "feedback": "原位揭晓",
    "action": "行动提示",
}
DIGITS = "零一二三四五六七八九"
NUM = r"(?:[-−负]?(?:[0-9]+(?:\.[0-9]+)?|[零〇一二两三四五六七八九十百千万]+))"
UNITS = r"(?:个百分点|美元|欧元|港元|日元|英镑|人民币|工时|张|册|套|页|本|笔|批|单|包|辆|名|枚|条|瓶|袋|分钟|小时|千克|公斤|万元|毫升|公里|秒|天|元|件|个|箱|份|次|人|台|米|克|升|度|分|%|％|℃)"
ENUMERATED = re.compile(r"^([一二三四五六七八1-8])[、．.]\s*([^。，、：；!！?？,;]{2,14})")
UNCERTAIN = re.compile(
    "目标|拟将|计划|传闻|有人说|听说|待核实|未核实|没核实|希望|据说|预计|可能|尚未|未经|争取|有望|假设|假如|如果|若是|并非|并未|并不|还没|未曾|未从|没有从|不从|并没有|不确定"
)
ORDER = re.compile(r"^第([一二三四五六七八1-8])步[、：:，, ]*([^。，、：；!！?？,;]{2,14})")
HYPOTHETICAL = re.compile(r"^(?:假如|假设|假使|设想|反例[：:]|试想)")
OP = re.compile(
    r"相加|加上|加起来|领走|取走|用掉|发出|售出|合计|总共|一共|相减|减去|扣除|相乘|乘以|相除|除以|[+×÷*/]|(?<=\d)[−-](?=\d)|(?<=\d)\s+[−-](?=\s*\d)"
)
SYMBOL = {
    **dict.fromkeys(("领走", "取走", "用掉", "发出", "售出"), "−"),
    "相减": "−",
    "减去": "−",
    "扣除": "−",
    "−": "−",
    "-": "−",
    "乘以": "×",
    "相乘": "×",
    "×": "×",
    "*": "×",
    "相除": "÷",
    "除以": "÷",
    "÷": "÷",
    "/": "÷",
}
STOP = "，,、。？?！!；; ：:“”「」"


def number(s):
    """Convert unambiguous spoken integers. Reject shorthand like 一百二."""
    if not re.fullmatch(NUM, s) or len(s) > 12:
        return None
    sign = -1 if s.startswith(("负", "−", "-")) else 1
    raw = s.lstrip("负−-").replace("两", "二").replace("〇", "零")
    if raw[0].isascii():
        return Decimal(raw) * sign
    if len(raw) == 1 and raw in DIGITS:
        return Decimal(DIGITS.index(raw) * sign)
    if not re.fullmatch(
        r"(?:[一二三四五六七八九]万)?(?:零?[一二三四五六七八九]千)?(?:零?[一二三四五六七八九]百)?(?:零?[一二三四五六七八九]?十)?(?:零?[一二三四五六七八九])?",
        raw,
    ):
        return None
    if re.search("[万千百][一二三四五六七八九]$", raw) or raw.endswith("零"):
        return None
    if re.search("[万千][一二三四五六七八九]十$", raw) or re.search("万[一二三四五六七八九]百$", raw):
        return None
    value = 0
    pending = None
    for c in raw:
        if c in DIGITS:
            pending = DIGITS.index(c)
        elif c in "十百千万":
            if not pending and (c != "十" or value):
                return None
            value += (pending or 1) * 10 ** ("十百千万".index(c) + 1)
            pending = None
    return Decimal((value + (pending or 0)) * sign)


def item(value, anchor=None, label=""):
    return {"value": value, "anchor": anchor or value, "label": label}


def diagram(kind, parts, **extra):
    return dict(kind=kind, name=NAMES[kind], parts=parts, **extra)


def formula(text):
    ops = list(OP.finditer(text))
    if (
        not ops
        or UNCERTAIN.search(text)
        or re.search(r"[$€£¥￥]|[A-Za-z]{2,}|人民币[零一二两三四五六七八九十百千0-9]", text)
        or re.search(
            r"[？?约]|假如|错误|不是|并非|估计|至少|最多|折扣|不等于|[0-9][万千百亿]|[0-9一二三四五六七八九十]点[一二三四五六七八九零]",
            text,
        )
    ):
        return
    matches = [
        m
        for m in re.finditer(NUM, text)
        if not (m[0] == "一" and text[m.end() :].startswith(("条", "种", "共", "起", "次性")))
    ]
    if len(matches) != 3 or not all(matches[0].end() <= o.start() < matches[2].start() for o in ops):
        return
    symbols = {SYMBOL.get(o[0].strip(), "+") for o in ops}
    if len(symbols) != 1:
        return
    op = symbols.pop()
    terms = []
    labels = []
    units = []
    for i, m in enumerate(matches):
        # A tight subtraction like 25-8=17 has a binary minus, not a signed second operand.
        raw = m[0]
        if i == 1 and op == "−" and m.start() == ops[0].end() - 1:
            raw = raw[1:]
        val = number(raw)
        if val is None:
            return
        terms.append(val)
        if re.match("[点亿角块折时年月日]", text[m.end() :]):
            return
        # An unknown suffix is not a dimensionless number. Never silently discard a currency.
        tail = text[m.end() :].lstrip(" ”」")
        unit = re.match(UNITS, tail)
        rest = tail[unit.end() :] if unit else tail
        if (
            rest
            and rest[0] not in STOP + "+-−÷×=*/ "
            and not OP.match(rest)
            and not re.match("等于|得到|剩下|还剩", rest)
        ):
            return
        units.append(unit[0] if unit else "")
        prefix = re.split("[，,。；：]", text[: m.start()])[-1].strip(STOP)
        prefix = re.sub(
            r"^(?:再|先|其中|现在|原来有|原有|现有|有|加上|减去|扣除|领走|取走|用掉|发出|售出|乘以|除以)",
            "",
            prefix,
        )
        prefix = re.sub(r"(?:为|是|共|有|等于)$", "", prefix)
        labels.append(prefix if len(prefix) <= 9 and not re.search(NUM + "|" + OP.pattern, prefix) else "")
    if len(set(units)) > 1 or (op in "×÷" and any(units)):
        return
    a, b, c = terms
    valid = {"+": a + b == c, "−": a - b == c, "×": a * b == c, "÷": b != 0 and a == b * c}
    if not valid[op]:
        return
    parts = [
        item(format(n, "f").replace("-", "−"), m[0], labels[i] if i < 2 else "结果")
        for i, (m, n) in enumerate(zip(matches, terms))
    ]
    return diagram("formula", parts, operator=op, unit=units[-1])


def movement(text):
    m = re.search(
        rf"(?:从|由|原为|原是|原本是)[“「]?({NUM})[”」]?({UNITS})?[，, ]*(?:现已|目前已|已经|现|现为)?(升至|提高到|涨到|增加到|增长到|缩短到|缩短至|延长至|延长到|下降到|降至|降到|减少到|变成|变为|调整为|调到|到)[“「]?({NUM})[”」]?({UNITS})?",
        text,
    )
    if (
        not m
        or UNCERTAIN.search(text)
        or re.search(r"[$€£¥￥]|[A-Za-z]{2,}", text)
        or re.match(r"[一-龥A-Za-z]", text[m.end() :])
        or (m[2] and m[5] and m[2] != m[5])
        or (not m[2] and not m[5] and m[3] == "到")
    ):
        return
    a, b = number(m[1]), number(m[4])
    if a is None or b is None or a == b or re.match(r"[万千百亿年月日点时:：/\d]", text[m.end() :]):
        return
    if (m[3] in ("降至", "降到", "下降到", "减少到", "缩短到", "缩短至") and a < b) or (
        m[3] in ("升至", "提高到", "涨到", "增加到", "增长到", "延长至", "延长到") and a > b
    ):
        return
    topic = re.split("[，,。]", text[: m.start()])[-1].strip(STOP)
    return diagram(
        "change",
        [item(format(a, "f"), m[1], "起点"), item(format(b, "f"), m[4], "终点")],
        unit=m[5] or m[2] or "",
        subject=topic if len(topic) <= 16 else "",
    )


def steps_in_sentence(text):
    # Demand explicit order, so independent lists are never treated as processes.
    match = re.search(
        r"(?:^|[，,:：])(?:首先|先)(.{2,22}?)[，,](?:然后再|然后|接着|再)(.{2,22}?)(?:[，,](?:最后再|最后|再|接着|然后)(.{2,22}?))?[。！!]?$",
        text,
    )
    if not match:
        return
    values = [s.strip(STOP) for s in match.groups() if s]
    if all(v and not re.search(r"[，,]", v) for v in values):
        return diagram("path", [item(v) for v in values])


def connected_clauses(text, director=False):
    """Test the complete relation before treating semicolons as shot boundaries."""
    if not re.search("[；;]", text) or re.search(
        r"答案|选择|反馈|自测|考考|练习|选项|[A-F][、:：.]|第.步|[？?]|[“”「」]|(?:^|[；;])\s*[一二三四五六七八1-8][、.．]",
        text,
    ):
        return False
    relation = (director and extended(re.sub("[；;]", "，", text))) or relations(text)
    if not relation or relation["kind"] not in (
        *KINDS,
        "fork",
        "path",
        "contrast",
        "cause",
        "formula",
        "facts",
        "change",
    ):
        return False
    # Do not absorb unrelated neighbouring sentences into a diagram.
    return all(
        any(p["anchor"] in part for p in relation["parts"])
        for part in re.split("[；;]", text)
        if part.strip()
    )


def natural_relation(text):
    """Only extract literal source spans. No guessing missing alternatives or units."""
    line = text.rstrip(STOP)
    pair = re.fullmatch(
        r"(有([^，,]{1,10}))时[，,]?([^，,]{2,24})[，,](?:没有|没|无)\2时[，,]?([^，,]{2,24})", line
    )
    if pair:
        return diagram("fork", [item(pair[i]) for i in (1, 3, 4)])
    # A repeated noun connects the two groups. A bare comma is never enough.
    groups = re.fullmatch(r"([^，]{2,12}的)([^，]{2,6}?)([^，]{2,18})，(?:其他|其余)\2([^，]{2,18})", line)
    if groups:
        return diagram("fork", [item(groups[1] + groups[2]), item(groups[3]), item(groups[4])])
    if line.count("导致") == 1 and not re.search(
        "不|没|未|防止|避免|会|易|将|是否|能否|也许|猜|疑似|若|假", line
    ):
        pair = re.fullmatch(r"([^，]{2,20})导致([^，]{2,20})", line)
        if pair:
            return diagram("cause", [item(pair[1], label="原因"), item(pair[2], label="结果")])
    steps = re.fullmatch(r"([^，]{2,14})后，?先([^，]{2,18})，(?:随后|接着|最后|然后|再)([^，]{2,18})", line)
    if steps:
        return diagram("path", [item(s) for s in steps.groups()])
    pair = re.fullmatch(r"([^，,]{2,20})[，,]([^，,]{0,8})(?:因此|因而|所以)([^，,]{2,20})", line)
    if pair:
        return diagram("cause", [item(pair[1], label="原因"), item(pair[2] + pair[3], pair[3], "结果")])
    pair = re.fullmatch(r"([^，,]{0,12})(?:由|从)([^，,]{2,22})(?:改为|改成|更换为|换成)([^，,]{2,22})", line)
    if pair and not any(re.search(NUM, part) for part in (pair[2], pair[3])):
        return diagram(
            "contrast", [item(pair[2], label="调整前"), item(pair[3], label="调整后")], subject=pair[1]
        )
    steps = re.fullmatch(
        r"([^，,]{2,16})后[，,]?([^，,]{2,18})[，,](?:确认完|完成后|随后|接着|最后)?再([^，,]{2,18})", line
    )
    if steps:
        return diagram("path", [item(s) for s in steps.groups()])


def state_change(text):
    context, _, change = text.rpartition("，")
    if len(context) > 22 or re.search(r"不|未|没|若|待核|需要|假|应当|是否|另一个|另一", context):
        return
    match = re.fullmatch(
        r"([^，,。；;]{1,12}状态)(?:从|由)[“「]?([^，,。；;”」“「]{1,10})[”」]?(?:变为|变成|改为|转为|更新为|切换为)[“「]?([^，,。；;”」“「]{1,10})[”」]?",
        change.rstrip(STOP),
    )
    if (
        match
        and not re.search("切换到另一|^其他|^另|^新案例", match[1])
        and match[2] != match[3]
        and not any(re.search(NUM, v) for v in match.groups()[1:])
    ):
        return diagram("state", [item(match[2]), item(match[3])], subject=match[1], trigger=context)


def relations(text):
    if len(text) > 240 or text.endswith(("？", "?")):
        return
    text = re.sub(r"\s*[；;，,]\s*", "，", text)
    # Following branches are alternatives, not instructions to carry out both actions.
    fork = re.fullmatch(
        r"(?:如果|若|当|假如)([^，,]{2,24})[，,](?:那么|就|则)?([^，,]{2,28})[，,](?:否则|不然)[，,]?([^，,]{2,28})[。！!]?",
        text,
    )
    if fork:
        return diagram(
            "fork", [item(v.strip(STOP)) for v in fork.groups()], hypothetical=text.startswith("假如")
        )
    if HYPOTHETICAL.match(text):
        clauses = [s.strip(STOP) for s in re.split("[，,]", text)]
        if 1 <= len(clauses) <= 4 and all(0 < len(s) <= 32 for s in clauses):
            return diagram("hypothesis", [item(s) for s in clauses], hypothetical=True)
        return
    if re.search(
        r"如果|可能|预计|假设|没有从|并未|并非|并不|是否|不要|不能|不应|未从|不从|不得|禁止|避免|尚未|不能把",
        text,
    ):
        return
    if UNCERTAIN.search(text) or ("待确认" in text and "状态" not in text):
        return
    # Explicit cause markers take precedence over a bare “因此” or “所以”.
    if text.startswith(("因为", "由于")):
        pair = re.fullmatch(
            r"(?:因为|由于)([^，]{2,24})，(?:所以|因此|导致|结果)([^，]{2,24})", text.rstrip(STOP)
        )
        if pair:
            return diagram("cause", [item(pair[1], label="原因"), item(pair[2], label="结果")])
    result = (
        state_change(text)
        or formula(text)
        or movement(text)
        or steps_in_sentence(text)
        or natural_relation(text)
    )
    if result:
        return result
    pair = re.fullmatch(
        r"^(以前|过去|原先|原来|之前|调整前|改进前|修改前)，?([^，]{2,24})，(现在|如今|后来|之后|调整后|改进后|修改后)，?([^，]{2,24})$",
        text.rstrip(STOP),
    )
    if pair:
        return diagram("contrast", [item(pair[2], label=pair[1]), item(pair[4], label=pair[3])])
    # A pair of explicit measurements. Keep approximations and units with each value.
    facts = []
    for phrase in re.split("[，,。、]", text):
        tail = re.fullmatch(
            rf"([^，。]{{1,9}}?)(?:准备|共有|共计|有|共|为|各有)((?:约|大约|近)?{NUM}{UNITS})", phrase
        )
        if tail and not re.search(NUM + "|未|不|没|少|多|至少|最多|目标|预计", tail[1]):
            facts.append(item(tail[2], tail[2], tail[1]))
            continue
        m = re.fullmatch(
            rf"((?:约|共|大约|近)?\s*{NUM}\s*(?:(?:万|千)?行|{UNITS}))\s*([^，。]{{1,10}})", phrase
        )
        if m and not re.search("，|是|为|可以|还|需要|没有|比|不能|必须|如果|超过|就", m[2]):
            facts.append(item(m[1], m[1], m[2]))
    if 2 <= len(facts) <= 3:
        intro = re.sub("^(?:这是|这里是|我们来看)", "", re.split("[，,]", text)[0])
        return diagram(
            "facts",
            facts,
            subject=intro if len(intro) <= 21 and not any(part["value"] in intro for part in facts) else "",
        )


def verdict(previous, example, check):
    """Use a value only if the preceding answer and the hypothetical explicitly name it."""
    if not (previous.get("answer_choices") and previous.get("answer_option")):
        return
    if not re.search(r"(?:规则|标准|要求|依据).{0,12}(?:预期|应得|应有|期望)", check["voice"]):
        return
    if not re.search("照着|照抄|复制|照搬|照用", example["voice"]) or not re.search(
        "测试|检验|验证|检查", example["voice"]
    ):
        return
    wrong = re.search(
        rf"(?:错答|错误返回|误报|错填|错误地返回|误算为)[“「]?({NUM})[”」]?(?:也|仍然|仍)(?:能|会|然)?通过",
        example["voice"],
    )
    options = previous["answer_choices"]
    selected = options[ord(previous["answer_option"]) - 65]
    correct = re.fullmatch(rf"(?:显示|返回|输出|应为|得到)?({NUM})", selected)
    if not wrong or not correct:
        return
    a, b = number(correct[1]), number(wrong[1])
    if (
        a is None
        or b is None
        or a == b
        or not any(re.fullmatch(r"(?:显示|返回|输出|应为|得到)?" + re.escape(wrong[1]), v) for v in options)
    ):
        return
    if not re.search(
        r"(?:显示|返回|输出|应为|得到)" + re.escape(correct[1]) + r"(?=[，。；！、,;.！ ]|$)",
        previous["voice"],
    ):
        return
    return dict(expected=str(a), observed=str(b), evidence=[previous["id"], example["id"]])


def teaching_plans(scenes, extended_enabled=False, overrides=None):
    """Return local diagrams for eligible scenes. No file or network access."""
    result = {}
    group = []
    for i, s in enumerate(scenes):
        text = s["voice"]
        key = s["id"]
        prev = scenes[i - 1] if i else {}
        before = scenes[i - 2] if i >= 2 else {}
        if s["assets"] or s["comparison"] or s["criterion"] or s["result"]:
            group = []
            continue
        if s["role"] == "作答" or s.get("answer_choices"):
            group = []
            question = prev if s.get("answer_choices") else s
            fields = question.get("fields", [])
            if len(fields) < 2 or len(fields) > 6 or not re.fullmatch("A：", fields[0]["anchor"]):
                continue
            if s.get("answer_choices") and result.get(prev["id"], {}).get("kind") != "practice":
                continue
            prior = before if question is prev else prev
            stem = question["voice"].split("A：", 1)[0].strip(STOP)
            if not stem and prior.get("role") == "作答" and not prior["fields"] and not prior["assets"]:
                stem = prior["voice"]
            stem = re.sub("^(?:考考你|自测一下|自测|练习)[，,：: ]*", "", stem)
            if len(stem) > 54 or any(len(f["value"]) > 27 for f in fields):
                continue
            if (
                question is s
                and not question["voice"].split("A：", 1)[0].strip(STOP)
                and stem
                and not prior.get("comparison")
            ):
                conditions = [item(c.strip()) for c in re.split("[，,]", stem) if c.strip()]
                if not 2 <= len(conditions) <= 4 or any(len(c["value"]) > 20 for c in conditions):
                    conditions = []
                result[prior["id"]] = diagram("prompt", conditions, stem=stem)
            result[key] = diagram(
                "feedback" if question is prev else "practice",
                [item(f["value"], f["anchor"]) for f in fields],
                stem=stem or question["screen"] or "你会怎么选？",
            )
            continue
        if s["role"] == "揭晓":
            group = []
            continue
        step = ORDER.match(text) or ENUMERATED.match(text)
        if step:
            n = int(step[1]) if step[1].isdigit() else DIGITS.index(step[1])
            if n == 1:
                group = []
            if n == len(group) + 1 and len(text[step.end() :]) <= 34:
                group.append(item(step[2], step[2], text[step.end() :].strip(" ，,。：:")))
                if len(group) > 1:
                    for j in range(n):
                        result[scenes[i - j]["id"]] = diagram("steps", group[: n - j], total=n)
                continue
        group = []
        if result.get(prev.get("id"), {}).get("kind") == "hypothesis":
            pair = verdict(before, prev, s)
            if pair:
                result[key] = diagram(
                    "verify",
                    [item(pair["expected"], "预期" if "预期" in text else text[:2])],
                    **pair,
                    hypothetical=True,
                )
                context = result[prev["id"]]["parts"][0]["value"]
                result[prev["id"]].update(observed=pair["observed"], context=context)
                result[key]["context"] = context
                continue
        # A qualifier after a semicolon still applies to the preceding quantity.
        partial = re.search(r"[；;]", s["step"]) and text != s["step"]
        advanced = None
        if extended_enabled:
            source = text if "“" in text or "「" in text else re.sub(r"\s*[；;，,]\s*", "，", text)
            advanced = extended(source)
        auto = advanced or relations(text)
        if (
            auto
            and partial
            and auto["kind"] in ("formula", "change", "state", "bars")
            and UNCERTAIN.search(s["step"])
        ):
            auto = None
        if (
            s["fields"]
            and auto
            and auto["kind"] not in ("formula", "change", "hypothesis", "fork", "state", "dialogue")
        ):
            auto = None
        if auto:
            result[key] = auto
            continue
        if s["role"] == "带回工作" and not s["fields"]:
            m = re.search(
                r"(?:写下|记下|列出|填入|核对)([^，,、。和与及]{1,10})(?:和|与|及)([^，,、。]{1,10})。?$",
                text,
            )
            if m:
                result[key] = diagram("action", [item(m[1]), item(m[2])])
    if extended_enabled:
        from .relations import link_outlines

        link_outlines(scenes, result, overrides)
    return result


def resolve_diagram(scene):
    """Recompute before mixing. Cue positions are local to a shot, even after revision."""
    plan = scene.get("direction", {}).get("diagram")
    if not plan or not plan["parts"] or plan["kind"] in ("practice", "feedback", "steps"):
        return 0
    cue_no = offset = 0
    events = []
    for i, part in enumerate(plan["parts"]):
        found = anchor_time(scene["cues"], part["anchor"], cue_no, offset)
        if found:
            cue_no, seconds, offset, source = found
        else:
            # A phrase may cross a subtitle line or cue boundary. Locate its first character.
            start = scene["voice"].find(part["anchor"])
            at = 0
            for j, cue in enumerate(scene["cues"]):
                limit = at + len(cue["text"].replace("\n", ""))
                if start < limit:
                    break
                at = limit
            seconds = scene["cues"][j]["start"]
            source = "cue_fallback"
        frame = max(events[-1]["frame"] if events else 0, min(scene["frames"] - 1, round(seconds * FPS)))
        events.append(dict(frame=frame, anchor=part["anchor"], timing=source))
    plan["events"] = events
    # The full stem remains in the next shot. No extra silence before reading the options.
    if plan["kind"] == "prompt":
        return 0
    settle = {"formula": 9, "change": 12, "verify": 9, "state": 12}.get(plan["kind"], 0)
    if plan.get("continuity") or plan["kind"] in (*KINDS, "outline"):
        settle = 15
    if plan["kind"] in ("detail", "explanation"):
        settle = 8
    if plan.get("sheet") and plan["kind"] == "outline":
        # All headings stay on screen for the following explanations.
        plan["settle_frames"] = 8
        return 0
    dwell = ceil(FPS * (1.5 if settle else 1.0)) + settle
    plan["settle_frames"] = settle
    return max(0, events[-1]["frame"] + dwell - scene["frames"]) if not scene.get("hold_seconds") else 0


def visual_review(scenes):
    """Production QA only. A passing measurement is not editorial approval."""
    diagrams = []
    seen = {}
    review = []
    for scene in scenes:
        d = scene.get("direction", {})
        sid = scene["id"]
        for pic in d.get("art", []):
            if d["layout"] == "story" and d["selection"] == "auto":
                seen.setdefault(pic["key"], []).append(sid)
        plan = d.get("diagram")
        if not plan:
            continue
        events = plan.get("events", [])
        last = events[-1]["frame"] if events else None
        remaining = (
            round((scene["frames"] - last - plan.get("settle_frames", 0)) / FPS, 2)
            if last is not None
            else None
        )
        if any(ev["timing"] == "cue_fallback" for ev in events):
            review.append(sid + " 请核对跨句动画时间。")
        if (
            remaining is not None
            and remaining < 1.5
            and plan["kind"] in ("formula", "change", "verify", *KINDS)
        ):
            review.append(sid + " 请复核结论阅读时长。")
        diagrams.append(
            dict(
                scene=sid,
                kind=plan["kind"],
                name=plan["name"],
                start=scene["start_seconds"],
                continuity=plan.get("continuity"),
                final_state_seconds=remaining,
            )
        )
    for ids in seen.values():
        if len(ids) > 1:
            review.append("、".join(ids) + " 重用了同一幅情境插画，请核对关联性。")
    return dict(diagram_count=len(diagrams), diagrams=diagrams, review=review, requires_human_review=True)
