"""Pick reusable illustrations and motion by instructional purpose, without sending course text out."""

import re
from pathlib import Path

from .local_voice import hash_file
from .teaching import teaching_plans
from .continuity import link_transitions, numeric_warning
from .vignettes import choose_prop

ART_ROOT = Path(__file__).resolve().parents[1] / "web" / "art"
# Names are stable for saved edits. The four cells of each original contact sheet
# are read in row-major order. Only the video compositor selects the crop.
ART = {
    "service": ("同事交接", "客服接听", "邮件", "接手核对"),
    "learning": ("同事讨论", "课程通知", "个人凭证", "日历"),
    "warehouse": ("仓库交班", "物料上架", "周转箱", "清点核对"),
    "general": ("纸飞机", "查找依据", "时钟", "协作"),
}
TOPICS = {
    "warehouse": r"仓库|货位|周转箱|入库|上架|物料|库存|分拣",
    "learning": r"报名|学员|开课|课程|参会|培训|场次",
    "service": r"客服|客户|换班|交班|交接|工单|来电|接线",
}
MOTIFS = (
    (r"拨打|打电话|接听|来电|通话|接线|回电", "service:1"),
    (r"邮件|邮箱|收件|发件|发送|电子信箱", "service:2"),
    (r"日期|周[一二三四五六日天]|日历|场次", "learning:3"),
    (r"下午|上午|开会前|截止|到期|几点|点前|超时|期限|时间", "general:2"),
    (r"讨论|协商|商议|开会|同事一起", "general:3"),
    (r"查找|核实|复查|比对|检查|核对|确认到场", "general:1"),
    (r"负责人确认|协同确认|共同确认", "general:3"),
)
LAYOUTS = {
    "cover": "插画开场",
    "story": "情境讲解",
    "evidence": "逐项核对",
    "compare": "并排对照",
    "quiz": "选择与倒计时",
    "answer": "答案揭晓",
    "transfer": "交接路径",
    "shelve": "上架演示",
    "sequence": "步骤推进",
    "solution": "原题回看",
    "close": "行动清单",
}


def valid_art(key):
    group, _, cell = key.partition(":")
    return group in ART and cell in ("0", "1", "2", "3")


def art_info(key):
    group, cell = key.split(":")
    path = ART_ROOT / (group + ".png")
    stat = path.stat()
    return {
        "key": key,
        "label": ART[group][int(cell)],
        "sha256": hash_file(str(path), stat.st_size, stat.st_mtime_ns),
    }


def select_layout(scene):
    role = scene["role"]
    if scene.get("answer_choices"):
        return "solution"
    if role == "开场问题" and not scene["fields"]:
        return "cover"
    if role == "作答":
        return "quiz"
    if role == "揭晓":
        return "answer"
    if role == "对照" and len(scene["fields"]) == 2:
        return "compare"
    if role == "带回工作":
        return "close"
    if scene["fields"]:
        return "evidence"
    if re.search(r"交班|换班|交接给|递给|移交|交到", scene["voice"]):
        return "transfer"
    if re.search(r"上架|放.{0,6}货架|放上置物架", scene["voice"]):
        return "shelve"
    return "story"


def illustration(scene, topic, layout):
    text = scene["voice"]
    if layout == "cover":
        return topic + ":0"
    if layout == "transfer":
        return "service:0"
    if layout == "shelve":
        return "warehouse:1"
    if layout == "quiz":
        return "general:2"
    if topic == "learning":
        if re.search("本人|姓名|状态|个人|学员|自己的记录", text) and not re.search("开课通知", text[:10]):
            return "learning:2"
        if "通知" in text and layout != "compare":
            return "learning:1"
    if topic == "warehouse":
        if layout in ("answer", "close") or "现场记录" in text:
            return "warehouse:3"
        return "warehouse:2" if re.search("货架|箱|物料", text) else "warehouse:3"
    if layout in ("answer", "close"):
        return topic + ":3"
    if topic == "service" and re.search("接手人|负责人|待办", text):
        return "service:3"
    for pattern, key in MOTIFS:
        if re.search(pattern, text):
            return key
    return topic + ":1"


def cue_art(voice):
    return next((key for pattern, key in MOTIFS if re.search(pattern, voice)), None)


def resolve_art(scene):
    """Resolve a visual cut using the same measured phrase clock as the subtitles."""
    direction = scene.get("direction")
    if (
        not direction
        or direction.get("prop")
        or not direction.get("art")
        or direction["layout"] != "story"
        or direction["selection"] != "auto"
    ):
        return
    from .media import FPS

    direction.pop("cut_frame", None)
    del direction["art"][1:]
    first = direction["art"][0]["key"]
    for cue in scene["cues"][1:]:
        when = round(cue["start"] * FPS)
        key = cue_art(cue["text"])
        if key and key != first and FPS * 1.2 <= when <= scene["frames"] - FPS * 1.2:
            direction["art"].append(art_info(key))
            direction["cut_frame"] = when
            return


def sequence_steps(scenes):
    """Only use labels the author supplied. Reset at a new sequence or a quiz."""
    result = {}
    group = []
    for scene in scenes:
        match = re.search(
            r"第([一二三四五六七八1-8])步[、：:，, ]*([^。，、：；!！?？,;]{2,14})", scene["voice"]
        )
        if scene["role"] in ("作答", "揭晓", "带回工作"):
            group = []
        if not match:
            continue
        number = match[1]
        n = int(number) if number.isdigit() else "一二三四五六七八".index(number) + 1
        if n == 1:
            group = []
        if n == len(group) + 1:
            group.append(match[2].strip())
            result[scene["id"]] = (group, n)
    return {key: value for key, value in result.items() if len(value[0]) > 1}


def direct(draft, data, config, overrides=None):
    draft.pop("director_plan", None)
    for scene in draft["scenes"]:
        scene.pop("directing", None)
    style = data.get("visual_style") or config.get("presentation", {}).get("style", "classic")
    if style not in ("classic", "illustrated"):
        raise ValueError("请选择图解动画或简洁静帧。")
    if not config.get("presentation") or config.get("timeline", {}).get("version") != 1:
        return
    context = " ".join(data.get(k, "") for k in ("title", "problem", "steps"))
    topic = next((name for name, pattern in TOPICS.items() if re.search(pattern, context)), "general")
    used = set()
    auto_keys = set()
    choices = []
    sequence = sequence_steps(draft["scenes"]) if config["presentation"].get("dynamic_lessons") else {}
    plans = (
        teaching_plans(draft["scenes"], config["presentation"].get("director", False), overrides)
        if (
            config["presentation"].get("teaching_diagrams")
            and style == "illustrated"
            and data["video_type"] != "操作演示"
        )
        else {}
    )
    previous = None
    for i, scene in enumerate(draft["scenes"]):
        scene.pop("direction", None)
        edit = (overrides or {}).get(scene["id"], {})
        preferred = edit.get("art", "auto")
        if preferred != "auto" and not valid_art(preferred):
            raise ValueError("请选择图库中的插画。")
        # An uploaded interface or an authored comparison must keep its entire original composition.
        if style == "classic" or data["video_type"] == "操作演示" or scene["comparison"]:
            continue
        layout = select_layout(scene)
        step = sequence.get(scene["id"])
        if step and layout in ("story", "cover", "close") and not scene["fields"]:
            layout = "sequence"
        diagram = plans.get(scene["id"])
        if data.get("course_mode")=="advanced" and data["shot_details"][scene["step_id"]-1].get("visual") and scene["role"] not in ("作答","揭晓"):
            diagram=None
        if diagram and preferred == "auto" and not edit.get("media_disabled"):
            kind = diagram["kind"]
            # Keep the saved quiz and step names for older storyboard clients.
            layout = {"practice": "quiz", "feedback": "solution", "steps": "sequence"}.get(kind, kind)
            scene["direction"] = dict(
                layout=layout, name=diagram["name"], diagram=diagram, art=[], reverse=False, selection="auto"
            )
            choices.append(dict(scene=scene["id"], layout=diagram["name"], art=[], diagram=kind))
            continue
        key = illustration(scene, topic, layout)
        if layout == "story" and topic != "warehouse":
            first = re.split("[，,；。]", scene["voice"])[0]
            key = cue_art(first) or key
        if layout == "story" and key == previous:
            # Keep the picture on topic when two adjacent sentences share a subject.
            candidates = [topic + ":" + str(j) for j in (3, 0, 1, 2)]
            key = next(
                (k for k in candidates if k != previous and k not in auto_keys),
                next(k for k in candidates if k != previous),
            )
        # Keep neighbouring cuts stable during single-shot edits.
        previous = "service:1" if layout == "transfer" else key
        auto_keys.add(previous)
        if scene["assets"] or edit.get("media_disabled"):
            continue
        if preferred != "auto":
            key = preferred
            if layout in ("transfer", "shelve"):
                layout = "story"
        keys = ["service:1", "service:3"] if layout == "transfer" else [key]
        if layout == "sequence" and preferred == "auto":
            keys = []
        prop = None
        if preferred == "auto" and config["presentation"].get("teaching_diagrams"):
            prop = choose_prop(scene, context, layout)
            if i and prop and draft["scenes"][i - 1].get("direction", {}).get("prop") == prop:
                prop = None
                if "线上" in scene["voice"] or "电子版" in scene["voice"]:
                    keys = ["service:2"]
                elif topic == "general":
                    keys = ["general:3"]
            if prop:
                keys = []
            elif layout == "cover" and topic == "general":
                keys = ["general:3"]
        assets = [art_info(k) for k in keys]
        scene["direction"] = {
            "layout": layout,
            "name": LAYOUTS[layout],
            "art": assets,
            "reverse": bool(i % 2),
            "selection": preferred,
        }
        if layout == "sequence":
            scene["direction"].update(steps=step[0], current=step[1])
        if prop:
            scene["direction"].update(prop=prop, name={"printer": "打印演示", "computer": "电脑工作台"}[prop])
        choices.append(
            {"scene": scene["id"], "layout": scene["direction"]["name"], "art": [a["label"] for a in assets]}
        )
        used.update(keys)
    links = []
    checks = []
    if config["presentation"].get("relation_planning"):
        links = link_transitions(draft["scenes"])
        for scene in draft["scenes"]:
            diagram = scene.get("direction", {}).get("diagram", {})
            if diagram.get("kind") == "detail":
                links.append(
                    dict(
                        source=diagram["origin"],
                        target=scene["id"],
                        kind="detail",
                        subject=diagram["subject"],
                        value=diagram["labels"][diagram["current"]],
                        unit="",
                    )
                )
        for scene in draft["scenes"]:
            scene.pop("check", None)
            warning = numeric_warning(scene)
            if warning:
                scene["check"] = warning
                checks.append(scene["id"] + " " + warning)
    draft["visual_plan"] = {
        "links": links,
        "checks": checks,
        "style": style,
        "scenes": choices,
        "illustrations": len(used),
        "diagrams": sum("diagram" in c for c in choices),
    }
    if config["presentation"].get("director") and style == "illustrated" and data["video_type"] != "操作演示":
        from .director import direct_course

        if config["presentation"].get("lesson_pages"):
            from .lesson import arrange, summarize

            groups = arrange(draft, data, overrides)
            direct_course(draft, data)
            summarize(draft, groups)
        else:
            direct_course(draft, data)
