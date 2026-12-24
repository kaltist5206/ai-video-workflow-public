"""Deterministic repairs on untrusted designs. Never invent a fact or transmit a page."""
import re
import unicodedata
from collections import defaultdict

# Treat an identifier, time, decimal or quantity as a whole. A suffix of another
# identifier is not evidence. Retain the original text for on-screen display.
UNITS = r"%|℃|°C|分钟|小时|个月|毫升|公斤|千克|千米|万元|年|月|日|点|秒|天|元|件|份|台|人|箱|册"
FACT = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    r"[A-Za-z][A-Za-z0-9_/-]*?[0-9][A-Za-z0-9_-]*"
    r"|[+-]?\d+(?:[:./-]\d+)*(?:[a-zA-Z]+|" + UNITS + r")?"
    r")(?![A-Za-z0-9])"
)
COLORS = {"橙": "orange", "蓝": "blue", "红": "red", "绿": "green", "紫": "purple"}


def facts(text):
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"(?<=\d)[ \t]+(?=" + UNITS + r"|(?:kg|km|cm|mm|ml|mg|kW|Hz|MB|GB)\b)", "", text)
    return set(FACT.findall(text))


def compact(text):
    return re.sub(r"\s+", "", text)


def source_index(pages):
    index = defaultdict(list)
    for ref, passage in pages.items():
        for value in sorted(facts(passage)):
            index[value].append(ref)
    return dict(index)


def trace(unit, index, text, number):
    """Report page-level matches separately from verbatim quotations."""
    refs = [unit["ref"], *(c["ref"] for c in unit.get("citations", []))]
    rows, warnings = [], []
    for value in sorted(facts(text)):
        available = index.get(value, [])
        cited = [ref for ref in refs if ref in available]
        if cited:
            state = "引用页匹配"
        elif unit.get("example"):
            state = "示例假设"
        elif len(available) == 1:
            state = "补充定位"
        else:
            state = "多页待确认" if available else "原文未见"
            target = "、".join(available) or "无匹配页"
            warnings.append(f"U{number:02} 的 {value} 未在所引页找到（{target}），请核对依据、推导或示例。")
        rows.append(dict(value=value, status=state, pages=cited or available))
    return rows, warnings


def rule_conflicts(unit, pages, number):
    """Only flag explicit reversals with the same object, never rewrite policy."""
    if unit.get("example") or unit["kind"] in ("hook", "contrast", "practice"):
        return []
    problems = []
    for cite in [unit, *unit["citations"]]:
        ref = cite["ref"]
        # Keep qualifiers and exceptions for a human to check. A negative
        # followed by an affirmative in a question is not a factual claim.
        for m in re.finditer(r"(?:不得|禁止|不允许|严禁)(\w{2,18})(?=[，。；！!?、\s]|$)", pages[ref]):
            action = m[1]
            if re.search(r"(?<!不)(?:可以|允许|应当|必须)" + re.escape(action) + r"(?![？?])",unit["voice"]):
                problems.append(f"U{number:02} 与 {ref} 的限制「{m[0]}」可能相反，请核对条件和结论。")
    return list(dict.fromkeys(problems))


def supports(quote, text):
    # Prevent partial matches such as a short quote "T17" in "T170".
    if compact(quote) not in compact(text):
        return False
    # An excerpt may end before a unit. Block partial identifiers even
    # when an identical number occurs outside the excerpt.
    for token in facts(quote):
        if re.search("[a-zA-Z]", token) and token not in facts(text):
            return False
    return True


def evidence(u, number, pages, index, changes):
    cited = [u, *u["citations"]]
    for item in cited:
        ref = item["ref"]
        quote = compact(item["quote"])
        if ref not in pages or len(quote) < 2:
            raise ValueError(f"单元 {number} 引用页 {ref} 无效或短引过短。")
        if not supports(item["quote"], pages[ref]):
            hits = [k for k, text in pages.items() if supports(item["quote"], text)]
            if len(hits) != 1:
                raise ValueError(f"单元 {number} 无法在 {ref} 找到唯一短引。请核对原页或补录图中事实。")
            item["ref"] = hits[0]
            changes.append(f"U{number:02} 短引唯一匹配，页码 {ref} → {hits[0]}。")
    u["evidence"], warnings = trace(u, index, u["title"] + "\n" + u["voice"], number)
    warnings.extend(rule_conflicts(u, pages, number))
    for row in u["evidence"]:
        if row["status"] == "补充定位":
            changes.append(f"U{number:02} {row['value']} 在 {row['pages'][0]} 唯一出现，已补充定位，原短引保留。")
    return warnings


def match_label(voice, label, number):
    label = label.strip(" \t，。！？、：,.:“”「」")
    if label and label in voice:
        return label[:16]
    # Only normalize whitespace or punctuation. Do not guess similar nouns.
    tokens = list(re.finditer(r"[\w\u4e00-\u9fff]", voice))
    needle = "".join(re.findall(r"[\w\u4e00-\u9fff]", label))
    stream = "".join(t[0] for t in tokens)
    if len(needle) >= 2 and stream.count(needle) == 1:
        i = stream.index(needle)
        return voice[tokens[i].start():tokens[i + len(needle) - 1].end()][:16]
    raise ValueError(f"U{number:02} 的简笔画标签「{label[:16]}」无法定位。请直接摘录旁白中的短语。")


def normalize_sketch(u, number, changes):
    voice, strokes = u["voice"], u["strokes"]
    original = u["labels"]
    labels = [match_label(voice, t, number) for t in original]
    if original != labels:
        changes.append(f"U{number:02} 已按口播清理标签标点或缩短到 16 字。")
    if not strokes:
        if len(labels) > 4:
            raise ValueError(f"U{number:02} 图标单页最多 4 项，更多时请拆页或提供自绘笔画。")
        u["labels"] = sorted(dict.fromkeys(labels), key=voice.index)
        if labels != u["labels"]:
            changes.append(f"U{number:02} 图标标签已按旁白顺序排列并去重。")
        return
    groups = sorted({s["group"] for s in strokes})
    if len(groups) == len(labels):
        mapping = dict(zip(groups, labels))
    else:
        mapping = {i + 1: t for i, t in enumerate(labels)}
    # Explicit anchors take precedence. Split a combined colour group only
    # when the narration gives independent, unambiguous colour cues.
    split = {}
    for g in groups:
        colors = {s["color"] for s in strokes if s["group"] == g}
        for color in colors:
            key = {"accent": "blue", "highlight": "orange"}.get(color, color)
            for word, name in COLORS.items():
                if key != name:
                    continue
                parts = list(re.finditer(word + r"色[\w]{0,4}", voice))
                if len(parts) == 1:
                    spoken = next((v for v in labels if word + "色" in v), parts[0][0])
                    # Preserve a generic label unless a clearly named colour can replace it.
                    if (len(colors - {"ink"}) > 1 and mapping.get(g)
                            and any(m + "色" in mapping[g] for m in COLORS)
                            and len({m for m in COLORS if m + "色" in voice}) > 1):
                        split[g, color] = spoken
    anchors = []
    for s in strokes:
        explicit = s.pop("anchor", "")
        anchor = match_label(voice, explicit, number) if explicit else split.get(
            (s["group"], s["color"]), mapping.get(s["group"])
        )
        if not anchor:
            raise ValueError(f"U{number:02} 第 {s['group']} 组缺口播锚点。请补 labels 或为该组每笔提供 anchor。")
        anchors.append(anchor)
    ordered = sorted(dict.fromkeys(anchors), key=voice.index)
    if len(ordered) > 8:
        raise ValueError(f"U{number:02} 超过 8 个落笔时点，请拆成相邻同一画板的单元。")
    if set(labels) - set(ordered):
        raise ValueError(f"U{number:02} 有标签没有对应笔画，请核对组号和 anchor。")
    ids = [ordered.index(a) + 1 for a in anchors]
    if labels != ordered or ids != [s["group"] for s in strokes]:
        changes.append(f"U{number:02} 已按口播锚点重新编排为 {len(ordered)} 组，保留笔画和坐标。")
    for s, g in zip(strokes, ids):
        s["group"] = g
    u["labels"] = ordered
