"""Whiteboard drawing vocabulary. Geometry is rendered locally at 2x and never sent out."""

import math
import random
import re
from PIL import Image, ImageDraw, ImageFont
from .timeline import anchor_time
from .media import FPS
from .frames import lines

SYMBOLS = [
    ("mail", "邮件|邮箱|短信|回执|消息|通知|收信|发信|信封"),
    (
        "clock",
        "[一二三四五六七八九十0-9]点|截止|小时|分钟|明天|今天|时间|期限|日期|到期|逾期|等待",
    ),
    ("phone", "回电|电话|通话|回复|打给|咨询|拨打|客服"),
    ("check", "确认收到|签收|收妥|无误"),
    ("book", "翻开|阅读|书架|图书|还书|借书|课本|教材|书本|一本|书页|课程"),
    ("box", "包裹|仓|货|箱|入库|库存|包装|物料|件数|分拣|配送"),
    ("plant", "发芽|种子|根系|光合|植物|树苗|养分|叶片|生长|嫩芽|小草"),
    ("sun", "日照|太阳|阳光|光照|温度|高温"),
    ("water", "水|雨|湿度|液体|蒸发|浇灌|溶液"),
    ("shield", "保密|保护|安全|风险|密码|权限|防护|加密|隐私|禁止"),
    ("search", "找出|问题|核对|调查|核查|查询|定位|搜索|检查|判断|确认|查找|检验"),
    (
        "person",
        "人员|同事|负责人|学员|同学|接手|接班|客户|医生|用户|小[李王张陈]|老师|经理|主管",
    ),
    ("db", "数据|存储|保存|写入|缓存|库表|数据库"),
    ("screen", "系统|接口|服务|代码|程序|网站|电脑|登录|软件|模型|屏幕|页面"),
    (
        "list",
        "登记|名单|任务|订单|清单|记录|单据|信息|材料|凭证|表格|进展|证据|方案|待办",
    ),
    ("chart", "计算|增加|增长|减少|上升|对比|降低|成本|金额|比率|百分|销售|营业|预算"),
    ("check", "通过|完成|有效|成功|合格|正确|达标|达成|解决|反馈|结果"),
    ("idea", "原因|理解|方法|思考|应用|建议|知识|目的|原理|创新|思路|决策|学习"),
]


def outline(scene, unit, data):
    text = scene["voice"]
    labels = unit.get("labels") or []
    if labels and (
        any(l not in text for l in labels)
        or [text.index(l) for l in labels] != sorted(text.index(l) for l in labels)
    ):
        if unit.get("strokes"):
            raise ValueError(f"{scene['id']} 改稿后缺少原有落笔词或顺序改变，请同步更新 labels。")
        labels = []
    if not labels:
        parts = [
            s.strip(" ：:")
            for s in re.split("[，。！？；、,;!?]", text)
            if len(s.strip()) > 1
        ]
        labels = parts or [text]
        if len(labels) > 4:
            labels = [labels[round(i * (len(labels) - 1) / 3)] for i in range(4)]
    items = []
    for i, label in enumerate(labels):
        token = (
            re.sub(
                r"^(?:第一步|第二步|第三步|然后|首先|接着|最后|同时|所以|再来|其次|请先|接下来)",
                "",
                label,
            )
            or label
        )
        matches = [
            (m.start(), sym, m.group())
            for sym, pattern in SYMBOLS
            if (m := re.search(pattern, token))
        ]
        found = sorted(matches)
        icon = next(
            (sym for _, sym, k in found if not items or items[-1]["icon"] != sym),
            found[0][1] if found else ("idea", "list", "search", "check")[i % 4],
        )
        if (
            items
            and items[-1]["icon"] == icon
            and icon == "list"
            and re.search("破损|裂开|开裂", label)
        ):
            icon = "book"
        quote = re.search(r"[“「]([^”」]{1,14})[”」]", token)
        short = quote[1] if quote else token
        if len(short) > 16:
            short = next(
                (x for x in re.split("[：:]", short) if 3 <= len(x) <= 16), None
            ) or (found[0][2] if found else "要点 " + str(i + 1))
        items.append(dict(anchor=label, icon=icon, label=short))
    palette = (
        "blue"
        if re.search("蓝|海洋", data["requirements"] + text)
        else "mono"
        if re.search("黑白|单色", data["requirements"])
        else "green"
    )
    return dict(
        objects=items,
        strokes=unit.get("strokes", []) if labels == unit["labels"] else [],
        board=unit.get("board", ""),
        palette=palette,
        heading=unit["title"],
        subject=unit["subject"],
        index=scene["step_id"],
        count=len(data["curriculum"]["units"]),
    )


def continue_board(scenes):
    """Only compatible adjacent, authored drawings may share the same coordinate space."""
    prior = []
    last = None
    for scene in scenes:
        board = scene["sketch"]
        key = board["board"] or ((board["subject"], scene["ref"]) if board["subject"] else None)
        if not board["strokes"] or scene["unit_kind"] in ("practice", "feedback"):
            key = None
        if not key or key != last or len(prior) + len(board["strokes"]) > 120:
            prior = []
        board["underlay"] = prior
        prior = prior + board["strokes"]
        last = key


def moments(scene):
    board = scene["sketch"]
    objects = board["objects"]
    marks = {}
    start = offset = 0
    for i, obj in enumerate(objects):
        found = anchor_time(scene["cues"], obj["anchor"], start, offset)
        if found:
            start, at, offset, basis = found
        else:
            at, basis = scene["seconds"] * i / len(objects), "estimate"
        frame = max(max(marks, default=-1) + 1, round(at * FPS))
        if not i and not board["strokes"]:
            frame = 0
        frame = min(scene["frames"] - 1, frame)
        if not i and frame > 0:
            marks[0] = dict(frame=0, kind="sketch", active=-1, anchor="", start=0, timing_source="context")
        if frame in marks:
            raise ValueError(f"{scene['id']} 没有足够帧分开展示落笔，请调整旁白。")
        marks[frame] = dict(frame=frame, kind="sketch", active=i, anchor=obj["anchor"],
                            start=frame / FPS, timing_source=basis)
    result = [marks[k] for k in sorted(marks)]
    for i, e in enumerate(result):
        e["frames"] = (
            result[i + 1]["frame"] if i + 1 < len(result) else scene["frames"]
        ) - e["frame"]
        if board["strokes"] and e["active"] >= 0:
            count = sum(p["group"] == e["active"] + 1 for p in board["strokes"])
            e["draw_frames"] = min(max(1, e["frames"] - 2), 11 + 6 * count, 42)
    return result


def partial_line(points, progress):
    length = sum(math.dist(a, b) for a, b in zip(points, points[1:]))
    left = length * progress
    out = [points[0]]
    for a, b in zip(points, points[1:]):
        dist = math.dist(a, b)
        if left < dist:
            out.append(tuple(round(x + (y-x) * left / dist) for x, y in zip(a, b)))
            break
        left -= dist
        out.append(b)
    return out


class Whiteboard:
    def __init__(self, scene, face):
        self.scene, self.face = scene, face
        self.key = None

    def render(self, n, event):
        span = event.get("draw_frames", 1)
        age = min(n - event["frame"] + 1, span)
        key = event["frame"], age
        if key != self.key:
            self.picture = draw(self.scene, dict(event, progress=age / span), self.face)
            self.key = key
        return self.picture


def draw(scene, event, face):
    board = scene["sketch"]
    items = board["objects"]
    ink = "#203342"
    paper = "#FFFEF9"
    accent, fill, warm = {
        "green": ("#007B70", "#C5EEE1", "#F99D51"),
        "blue": ("#205EAE", "#D9E9FF", "#FFA456"),
        "mono": ("#242427", "#E7E7E4", "#777777"),
    }[board["palette"]]
    img = Image.new("RGB", (2560, 1440), paper)
    d = ImageDraw.Draw(img)

    def label(x, y, t, size, color=ink, anchor="mm", width=1200):
        while True:
            font = ImageFont.truetype(face, size * 2)
            if font.getlength(t) < width * 2 or size <= 16:
                break
            size -= 2
        d.text(
            (x * 2, y * 2),
            t,
            font=font,
            anchor=anchor,
            fill=color,
            stroke_width=1 if size > 32 else 0,
        )

    active = event["active"]
    heading = board["heading"]
    local = heading == items[0]["label"]
    label(
        70,
        58,
        ("简笔画讲解" if local else board["subject"][:26]),
        24,
        accent,
        "lm",
        920,
    )
    label(1206, 58, f"{board['index']:02}   /   {board['count']:02}", 25, ink, "rm")
    d.line((140, 185, 2420, 185), fill="#DDE5DC", width=3)
    title = board["heading"]
    if title == items[0]["label"]:
        title = board["subject"] if board["subject"] != title else "一起看这一页"
    label(640, 168, title, 50, width=1090)
    if board["strokes"]:
        colors = {"ink": ink, "accent": accent, "highlight": warm, "blue": "#175FC4",
                  "orange": "#E57824", "green": "#007B60", "red": "#CC3F38", "purple": "#7650BF"}
        previous = board.get("underlay", []) + [p for p in board["strokes"] if p["group"] < active + 1]
        current = [p for p in board["strokes"] if p["group"] == active + 1]
        progress = event.get("progress", 1) * len(current)
        for i, stroke in enumerate(previous + current):
            part = min(1, len(previous) + progress - i)
            if part > 0:
                pts = [
                    (round(2 * (140 + 10 * x)), round(2 * (228 + 2.76 * y)))
                    for x, y in stroke["points"]
                ]
                pts = partial_line(pts, part) if part < 1 else pts
                d.line(pts, fill=colors[stroke["color"]], width=10, joint="curve")
                for x, y in (pts[0], pts[-1]):
                    d.ellipse(
                        (x - 5, y - 5, x + 5, y + 5), fill=colors[stroke["color"]]
                    )
        if active >= 0:
            label(640, 552, items[active]["label"], 34, accent)
        return img.resize((1280, 720), Image.Resampling.LANCZOS)
    n = len(items)
    span = 1140 / n
    size = min(1.36, span / 280)
    for i, it in enumerate(items[: active + 1]):
        x = 70 + span * (i + 0.5)
        if i:
            a = x - span + 103 * size
            b = x - 103 * size
            d.line((a * 2, 703, b * 2, 696), fill=accent, width=6)
            d.line(
                ((b - 15) * 2, 680, b * 2, 696, (b - 15) * 2, 715),
                fill=accent,
                width=6,
                joint="curve",
            )
        icon(d, it["icon"], x, 346, size, ink, paper, accent, fill, warm)
        if it["icon"] == "book" and re.search("开裂|破损|裂开|缺页", it["anchor"]):
            d.line(
                [
                    (int(2 * (x + u * size)), int(2 * (346 + v * size)))
                    for u, v in ((90, 6), (55, -10), (66, 8), (43, 2))
                ],
                fill=warm,
                width=12,
                joint="curve",
            )
        txt = it["label"]
        font_size = 34 if n < 4 else 30
        wrapped = lines(txt, ImageFont.truetype(face, font_size), span - 22)
        for j, row in enumerate(wrapped[:2]):
            label(
                x,
                504 + j * 43,
                row,
                font_size,
                accent if i == active else ink,
                width=span - 16,
            )
        if i == active:
            d.line((int(2 * x - 86), 1165, int(2 * x + 86), 1159), fill=warm, width=8)
    return img.resize((1280, 720), Image.Resampling.LANCZOS)


def icon(d, name, cx, cy, scale, ink, paper, accent, fill, warm):
    rng = random.Random(name)

    def xy(x, y):
        return (round(2 * (cx + x * scale)), round(2 * (cy + y * scale)))

    def path(*pts, c=ink, w=5):
        line = []
        for a, b in zip(pts, pts[1:]):
            n = max(1, round(math.dist(a, b) / 27))
            for j in range(n):
                t = j / n
                line.append(
                    xy(
                        *(
                            a[k] * (1 - t) + b[k] * t + rng.uniform(-1.25, 1.25)
                            for k in range(2)
                        )
                    )
                )
        line.append(xy(*pts[-1]))
        d.line(line, fill=c, width=max(2, round(w * 2 * scale)), joint="curve")

    def arc(x, y, a, b, start=0, end=360, c=ink, w=5):
        path(
            *[
                (
                    x + a * math.cos(math.radians(t)),
                    y + b * math.sin(math.radians(t)),
                )
                for t in range(start, end + 1, 6)
            ],
            c=c,
            w=w,
        )

    def oval(x, y, a, b, color=fill):
        d.ellipse([xy(x - a, y - b), xy(x + a, y + b)], fill=color)

    def poly(*p, color=fill):
        d.polygon([xy(*q) for q in p], fill=color)

    def box(l, t, r, b, c=ink):
        path((l, t), (r, t), (r, b), (l, b), (l, t), c=c)

    def tick(x=0, y=0):
        path((x - 29, y - 1), (x - 7, y + 21), (x + 35, y - 30), w=8, c=accent)

    oval(4, 83, 84, 6, "#E9E8DF")
    if name == "mail":
        poly((-84, -35), (0, 23), (85, -36), (84, 58), (-84, 58))
        box(-86, -44, 86, 56)
        path((-86, -44), (0, 19), (86, -44))
        path((-84, 55), (-29, 3))
        path((85, 54), (29, 2))
        oval(68, -44, 26, 26, warm)
        arc(68, -44, 26, 26)
    elif name == "clock":
        oval(4, 5, 78, 78, fill)
        arc(0, 0, 76, 76)
        for h in range(12):
            angle = h * math.pi / 6
            path(
                *[(r * math.cos(angle), r * math.sin(angle)) for r in (60, 66)], w=3
            )
        path((0, -47), (0, 0), (35, 18), w=7)
        oval(0, 0, 6, 6, warm)
    elif name == "phone":
        poly((-49, -73), (40, -73), (40, 73), (-49, 73))
        box(-53, -78, 43, 75)
        path((-48, -53), (37, -53))
        path((-48, 48), (38, 48))
        arc(-5, 61, 4, 4)
        arc(8, 0, 69, 54, -36, 36, c=accent)
        arc(8, 0, 87, 71, -36, 36, c=accent)
        tick(-5)
    elif name == "book":
        poly((-90, -58), (-20, -51), (0, -40), (0, 69), (-28, 58), (-91, 56))
        path(
            (-90, -58),
            (-25, -54),
            (0, -42),
            (25, -55),
            (91, -57),
            (91, 56),
            (28, 58),
            (0, 69),
            (-25, 56),
            (-90, 56),
            (-90, -58),
        )
        path((0, -42), (0, 64))
        for i in range(4):
            for x in (-72, 22):
                path((x, -28 + i * 19), (x + 49, -26 + i * 19), w=3)
        poly((46, -62), (66, -62), (66, -8), (55, -18), (46, -8), color=warm)
    elif name == "box":
        poly((0, -8), (80, -39), (80, 44), (0, 79))
        path(
            (-80, -39),
            (0, -74),
            (81, -39),
            (81, 43),
            (0, 80),
            (-80, 43),
            (-80, -39),
            (0, -8),
            (81, -39),
        )
        path((0, -8), (0, 78))
        path((-42, -56), (41, -24), (41, 9), c=warm, w=14)
    elif name == "plant":
        poly((-47, 26), (44, 26), (32, 76), (-30, 76), color=warm)
        path((-47, 26), (44, 26), (32, 76), (-30, 76), (-47, 26))
        path((-54, 25), (52, 25))
        path((0, 24), (-2, -19), (11, -55), c=accent)
        for sign, h in [(1, -23), (-1, 0)]:
            a = [
                (0, h),
                (8 * sign, h - 35),
                (41 * sign, h - 55),
                (74 * sign, h - 56),
                (61 * sign, h - 19),
                (34 * sign, h - 2),
                (0, h),
            ]
            poly(*a)
            path(*a)
            path((0, h), (47 * sign, h - 34), c=accent, w=4)
    elif name == "sun":
        oval(2, -2, 48, 48, warm)
        arc(0, 0, 48, 48)
        for i in range(12):
            a = i * math.pi / 6
            path(*[(r * math.cos(a), r * math.sin(a)) for r in (62, 80)])
    elif name == "water":
        oval(0, 23, 53, 53)
        poly((0, -81), (-52, 16), (52, 16))
        path((-52, 17), (-42, -13), (0, -82), (42, -13), (52, 17))
        arc(0, 23, 53, 53, -6, 186)
        arc(0, 23, 33, 32, 108, 168, c=accent)
    elif name == "shield":
        a = [
            (0, -81),
            (-69, -54),
            (-61, 15),
            (-40, 54),
            (0, 80),
            (40, 54),
            (61, 15),
            (69, -54),
            (0, -81),
        ]
        poly(*a)
        path(*a)
        tick()
    elif name == "search":
        path((14, 15), (76, 75), w=17)
        path((28, 28), (74, 74), c=warm, w=10)
        oval(-18, -19, 58, 58)
        arc(-18, -19, 58, 58)
        arc(-18, -19, 40, 39, 192, 258, c=accent)
    elif name == "person":
        poly((-70, 76), (-58, 30), (-22, 6), (18, 6), (61, 32), (70, 76))
        path((-69, 76), (-60, 33), (-33, 12), (0, 7), (34, 13), (60, 34), (68, 76))
        oval(0, -33, 40, 44, paper)
        arc(0, -33, 40, 44)
        arc(0, -33, 40, 44, 192, 330, w=10)
        for x in (-14, 14):
            oval(x, -33, 3, 4, ink)
        arc(0, -22, 12, 10, 12, 168, w=3)
        path((-18, 12), (0, 36), (19, 12), c=accent)
    elif name == "db":
        for y in (42, 0, -42):
            oval(0, y + 13, 67, 21)
            arc(0, y + 13, 67, 21, 0, 180)
            for x in (-67, 67):
                path((x, y - 26), (x, y + 13))
        oval(0, -68, 67, 19)
        arc(0, -68, 67, 19)
        oval(43, 3, 6, 6, warm)
    elif name == "screen":
        poly((-80, -64), (80, -64), (80, 30), (-80, 30))
        box(-84, -66, 84, 45)
        path((-84, 24), (84, 24))
        path((0, 44), (0, 72))
        path((-41, 72), (41, 72))
        path((-28, -38), (-48, -20), (-28, -4))
        path((28, -38), (48, -20), (28, -4))
        path((9, -46), (-9, 0), c=accent)
    elif name == "list":
        poly((-53, -65), (61, -65), (61, 76), (-53, 76))
        box(-58, -68, 56, 72)
        box(-23, -82, 22, -57)
        for y in (-28, 6, 40):
            path((-44, y), (-36, y + 7), (-23, y - 8), c=accent)
            path((-10, y), (34, y), w=4)
    elif name == "chart":
        path((-80, -63), (-80, 70), (84, 70))
        for x, y in [(-56, 29), (-9, 0), (38, -32)]:
            poly((x, y), (x + 27, y), (x + 27, 68), (x, 68))
            box(x, y, x + 27, 68)
        path((-65, -4), (-14, -34), (11, -32), (65, -78), c=accent)
        path((38, -76), (65, -78), (64, -52), c=accent)
    elif name == "check":
        oval(5, 5, 67, 67)
        arc(0, 0, 68, 68)
        tick()
    else:
        oval(0, -22, 56, 54, warm)
        arc(0, -22, 56, 54, 132, 408)
        path((-37, 19), (-22, 44), (22, 44), (38, 20))
        path((0, 41), (0, -3), (-16, -18))
        path((0, -3), (17, -18))
        for y in (56, 69):
            path((-16, y), (16, y))
        for x in (-1, 1):
            path((x * 70, -48), (x * 88, -57))
            path((x * 68, 6), (x * 86, 16))
