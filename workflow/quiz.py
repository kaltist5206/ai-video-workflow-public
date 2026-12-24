"""Group explicit A–F options without changing screenshot or evidence bindings."""

import re

MARKER = re.compile(
    r"(?:^|(?<=[。！？，、；：?!;,\s]))(?:选项)?([A-F])(?:\s*[.、．:：)）．，,]\s*|\s+|(?=[\u4e00-\u9fff]))"
)
QUESTION = re.compile(r"(?:你会|你|应该|该|请|到底)?选(?:择)?哪(?:一个|个|项|一项|种|句).{0,12}[?？]?$")
SOLUTION = re.compile(
    r"^(?:正确)?答案\s*(?:是|为|选)?\s*[：:]?\s*([A-F])"
    r"(?=$|[\s，。！？：:；;,.!]|因为|理由)(?!\s*[,，、]?\s*(?:或|和|及|与)?\s*[A-F](?![A-Za-z]))"
)


def options(text):
    markers = list(MARKER.finditer(text))
    if any(m[0] == m[1] for m in markers) and not re.search("选哪|练习|考考你|自测|小测验", text):
        return []
    if not 2 <= len(markers) <= 6 or "".join(m[1] for m in markers) != "ABCDEF"[: len(markers)]:
        return []
    items = []
    for i, match in enumerate(markers):
        end = markers[i + 1].start() if i + 1 < len(markers) else len(text)
        value = QUESTION.sub("", text[match.end() : end]).strip("。；，,、; \n！？?“”")
        if not value:
            return []
        items.append(
            dict(
                label="选择" + str(i + 1),
                value=value,
                anchor=match[0].strip(),
                missing=False,
            )
        )
    return items


def group_options(scenes, estimate):
    """One measured soundtrack and neutral reading hold per question, including multiline input."""

    def free(s):
        return not (s["assets"] or s["comparison"] or s["criterion"] or s["result"])

    i = 0
    while i < len(scenes):
        first = scenes[i]
        markers = list(MARKER.finditer(first["voice"]))
        i += 1
        if not free(first) or not markers or markers[0][1] != "A":
            continue
        end = i
        while end < len(scenes) and free(scenes[end]):
            line = scenes[end]["voice"]
            if QUESTION.fullmatch(line):
                end += 1
                break
            if not re.match(r"^(?:选项)?[B-F]", line):
                break
            end += 1
        joined = "；".join(s["voice"] for s in scenes[i - 1 : end])
        joined = re.sub(r"(?<=[。！？；?!])；", "", joined)
        if not options(joined) or len(joined) > 1500 or SOLUTION.search(joined):
            continue
        # Keep a label with its sentence in the subtitle/TTS splitter.
        joined = MARKER.sub(lambda m: m[1] + "：", joined)
        first.update(voice=joined, seconds=estimate(joined), estimated_seconds=estimate(joined))
        del scenes[i:end]
    for n, scene in enumerate(scenes, 1):
        scene["id"] = f"S{n:02}"


def link_answer(previous, following):
    values = [f["value"] for f in previous["fields"]]
    match = SOLUTION.match(following["voice"])
    if match and 0 <= ord(match[1]) - 65 < len(values):
        index = ord(match[1]) - 65
        following.update(answer_option=match[1], answer_choices=values)
        following.setdefault("pronunciations", {}).setdefault(
            match[0], "答案是第" + "一二三四五六"[index] + "项"
        )
    elif following["fields"] and len(values) in range(2, 7):
        answer = following["fields"][0]["value"]
        if values.count(answer) == 1:
            following["answer_option"] = "ABCDEF"[values.index(answer)]
