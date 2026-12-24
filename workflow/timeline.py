"""Cuts are expressed in cue/field anchors first, then resolved against measured speech."""

import re
from .media import FPS
from .quiz import QUESTION, SOLUTION, link_answer, options

QUOTES = re.compile(r"[“「《]([^”」》]{1,52})[”」》]")


def visual_fields(text):
    fields = []
    for match in QUOTES.finditer(text):
        prefix = re.split(r"[，。！？；：、,!?;：“”「」]", text[: match.start()])[-1].strip()
        prefix = re.sub(r"^(?:再看|先看|查看|请核对|核对|记录里|这里的|这里|但是|如果|而|且)", "", prefix)
        label = re.sub(r"(?:写的是|显示为|写着|显示|分别是|改为|写成|为|是)$", "", prefix)
        if re.search(r"(?:有|只写了|还写了|手上有|面前有)$", label):
            label = ""
        if label in ("首先要", "下一步要", "需要完成", "待办事项"):
            label = "待办"
        missing = bool(re.search(r"(?:没有|少了|缺少|缺了)$", prefix))
        fields.append(
            {
                "value": match[1],
                "label": "待核对" if missing else label if len(label) <= 9 else "",
                "anchor": match[1],
                "missing": missing,
            }
        )
    return fields


def plan_events(scenes, pause):
    for index, scene in enumerate(scenes):
        text = scene["voice"]
        first = scene["step"].lstrip()
        choices = options(text) if not scene.get("assets") else []
        if (
            SOLUTION.match(text)
            or text.startswith(("答案", "反馈", "正确的", "应选"))
            or (
                index > 0
                and first != text
                and text.startswith(("应该选", "选择", "应当选"))
                and scenes[index - 1].get("role") == "作答"
            )
        ):
            role = "揭晓"
        elif (
            choices
            or QUESTION.fullmatch(text)
            or text.startswith(("自测", "练习", "考考你", "小测验"))
            or first.startswith(("自测", "请判断", "请你选", "练习", "请先判断", "考考你", "小测验"))
        ):
            role = "作答"
        elif first.startswith(("答案", "反馈", "正确的", "应选")):
            role = "揭晓"
        elif index == 0:
            role = "开场问题"
        elif first.startswith(("对照", "比较", "反例", "如果", "换一个", "换个")):
            role = "对照"
        elif index == len(scenes) - 1:
            role = "带回工作"
        else:
            role = "观察证据"
        scene.pop("answer_option", None)
        scene.pop("answer_choices", None)
        scene["role"] = role
        scene["fields"] = choices or visual_fields(text)
        if choices:
            for i, field in enumerate(choices):
                if field["anchor"] == "ABCDEF"[i] + "：":
                    scene.setdefault("pronunciations", {}).setdefault(
                        field["anchor"], "第" + "一二三四五六"[i] + "项，"
                    )
        scene["hold_seconds"] = 0
        if scene["fields"] and role == "作答":
            scene["fields"] = [dict(f, label="选择" + str(i + 1)) for i, f in enumerate(scene["fields"])]
    for previous, following in zip(scenes, scenes[1:]):
        if previous["role"] == "作答" and following["role"] != "作答":
            previous["hold_seconds"] = pause
            if following["role"] == "揭晓":
                link_answer(previous, following)
    if scenes and scenes[-1]["role"] == "作答":
        scenes[-1]["hold_seconds"] = pause


def field_start(cues, anchor, start_at, offset=0):
    # ElevenLabs yields character times; other voices measure individual phrase starts.
    for i in range(start_at, len(cues)):
        cue = cues[i]
        line = cue["text"].replace("\n", "")
        pos = line.find(anchor, offset if i == start_at else 0)
        if pos >= 0:
            word_times = cue.get("character_starts")
            if word_times and pos < len(word_times) and word_times[pos] is not None:
                return i, word_times[pos], pos + len(anchor), "character"
            return (
                i,
                cue["start"] + (cue["end"] - cue["start"]) * pos / max(1, len(line)),
                pos + len(anchor),
                "phrase_estimate",
            )
    return None


def anchor_time(cues, anchor, start, offset):
    match = field_start(cues, anchor, start, offset)
    if match:
        return match
    # A line break, subtitle split or punctuation must not shift a later
    # stroke to an arbitrary fraction of the entire lesson.
    positions, letters = [], []
    for i, cue in enumerate(cues[start:], start):
        for j, c in enumerate(cue["text"].replace("\n", "")):
            if (i > start or j >= offset) and c.isalnum():
                positions.append((i, j))
                letters.append(c)
    needle = "".join(c for c in anchor if c.isalnum())
    at = "".join(letters).find(needle)
    if not needle or at < 0:
        return None
    i, j = positions[at]
    last, end = positions[at + len(needle) - 1]
    _, t, _, basis = field_start(cues, letters[at], i, j)
    return last, t, end + 1, basis


def resolve(scene):
    cues = scene["cues"]
    last = scene["frames"]
    events = {}

    def put(seconds, kind, **attrs):
        frame = min(last - 1, max(0, round(seconds * FPS)))
        events[frame] = dict(frame=frame, kind=kind, **attrs)

    fields = scene["fields"]
    put(0, "context")
    if scene["assets"]:
        if len(scene["assets"]) == 2 or scene.get("focus"):
            anchor = scene.get("screen") or ""
            found = field_start(cues, anchor, 0) if anchor else None
            start = found[1] if found else cues[min(1, len(cues) - 1)]["start"]
            put(start, "compare" if len(scene["assets"]) == 2 else "focus")
    elif fields:
        start_at = offset = 0
        for index, field in enumerate(fields):
            found = field_start(cues, field["anchor"], start_at, offset)
            if found:
                start_at, when, offset, basis = found
                put(
                    when,
                    "reveal" if scene["role"] == "揭晓" else "field",
                    active=index,
                    cue_number=start_at + 1,
                    anchor=field["anchor"],
                    timing_source=basis,
                )
    elif scene.get("comparison"):
        put(cues[0]["start"], "comparison", active=0)
        if len(cues) > 1:
            put(cues[len(cues) // 2]["start"], "comparison", active=1)
    else:
        for i, cue in enumerate(cues):
            put(cue["start"], "phrase", active=i)
    if scene["hold_seconds"]:
        put(scene["pause_start"], "think")
    keys = sorted(events)
    result = []
    for i, key in enumerate(keys):
        event = events[key]
        event.update(frames=(keys[i + 1] if i + 1 < len(keys) else last) - key, start=key / FPS)
        if "cue_number" not in event:
            event["cue_number"] = next(
                (j + 1 for j, c in enumerate(cues) if c["start"] - 0.021 <= event["start"] < c["end"]), None
            )
        event["asset_ids"] = scene.get("asset_ids", [])
        result.append(event)
    return result
