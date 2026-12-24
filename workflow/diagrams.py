"""Local, time-driven teaching visuals, using the illustrated course's fonts and palette."""

import re
from math import ceil, pi, sin

from PIL import Image, ImageDraw

from .media import FPS
from .quiz import SOLUTION
from .design import palette, background
from .relations import KINDS
from .motion import (
    BLUE,
    SIZE,
    check,
    ease,
    label,
    lettering,
)
from .teaching import NUM, number

MUTED = "#acbfe9"
PANEL = "#1e3466"
EDGE = "#3e5484"
MINT = "#69e2c0"
SLATE = "#495a77"


def centered(im, face, text, x, y, sz, w, col, rows=1):
    glyphs = lettering(face, text, sz, w, rows, col)
    im.paste(glyphs, (round(x - glyphs.width / 2), round(y - glyphs.height / 2)), glyphs)


def arrow(d, x, y, dest, progress, ink=BLUE):
    if progress <= 0:
        return
    tip = x + (dest - x) * progress
    d.line((x, y, tip, y), ink, 6)
    direction = 1 if dest > x else -1
    d.polygon([(tip + direction * 5, y), (tip - direction * 11, y - 11), (tip - direction * 11, y + 11)], ink)


def icon(d, x, y, phrase, col, p=1):
    """Line illustrations for recognizable operations. Unmatched nodes get a document."""

    def line(*coords):
        d.line([(x + i, y + j) for i, j in coords], fill=col, width=6, joint="curve")

    if re.search("建模|结构|框架|模块|分类", phrase):
        for i, j in ((0, -21), (-24, 21), (24, 21)):
            if j > 0:
                line((0, -12), (0, 0), (round(i * p), 0), (round(i * p), 13))
            d.rounded_rectangle((x + i - 13, y + j - 10, x + i + 13, y + j + 10), 4, outline=col, width=5)
    elif re.search("迭代|更新|循环|复盘", phrase):
        d.arc((x - 28, y - 28, x + 28, y + 28), 0, 310, col, width=6)
        line((6, -20), (24, -20), (21, -36))
    elif re.search("目的|目标|定位|重点", phrase):
        for r in (30, 17, 5):
            d.ellipse((x - r, y - r, x + r, y + r), outline=col, width=5)
    elif re.search("表达|协商|交谈|讨论|沟通|反馈", phrase):
        d.rounded_rectangle((x - 33, y - 28, x + 33, y + 19), 10, outline=col, width=5)
        line((-17, 17), (-17, 31), (-1, 17))
        for dx in (-16, 0, 16):
            d.ellipse((x + dx - 3, y - 8, x + dx + 3, y - 2), fill=col)
    elif re.search("接手人|负责人|责任人|成员|人员|联系人", phrase):
        d.ellipse((x - 14, y - 31, x + 14, y - 3), outline=col, width=5)
        d.arc((x - 31, y + 2, x + 31, y + 55), 180, 360, col, width=6)
    elif re.search("转交|移交|交接|传递|转移|交付", phrase):
        line((-33, -13), (29, -13), (14, -28))
        line((33, 13), (-29, 13), (-14, 28))
    elif re.search("问题|疑问|异常|故障|缺陷", phrase):
        d.ellipse((x - 33, y - 33, x + 33, y + 33), outline=col, width=5)
        line((0, -20), (0, 5))
        d.ellipse((x - 4, y + 13, x + 4, y + 21), fill=col)
    elif re.search("查|核对|确认|复核|验证|检查|观察|搜索|比对", phrase):
        d.ellipse((x - 30, y - 30, x + 12, y + 12), outline=col, width=6)
        line((6, 6), (24, 24))
        check(d, x - 9, y - 9, p, col, 0.7)
    elif re.search("发送|发给|邮件|邮箱|通知|发电子|发出", phrase):
        d.rounded_rectangle((x - 32, y - 22, x + 32, y + 22), 6, outline=col, width=5)
        line((-30, -17), (0, 4), (30, -17))
    elif re.search("数据|统计|计算|合计|总数|数量|汇总|汇算", phrase):
        for j, h in enumerate((24, 41, 60)):
            left = x - 30 + 23 * j
            d.rounded_rectangle((left, y + 27 - h * (0.4 + 0.6 * p), left + 14, y + 27), 4, fill=col)
    elif re.search("时间|到期|等待|留意|期限|分钟|计时", phrase):
        d.ellipse((x - 30, y - 30, x + 30, y + 30), outline=col, width=5)
        line((0, -20), (0, 0), (14, 9))
    elif re.search("接口|网络|系统|连接|关联|同步|分发", phrase):
        for i, j in ((-24, 0), (20, -23), (20, 23)):
            line((-24, 0), (i, j))
            d.ellipse((x + i - 9, y + j - 9, x + i + 9, y + j + 9), fill=col)
    elif re.search("货|物料|箱|包裹|打包|入库|库存", phrase):
        line((0, -31), (30, -16), (30, 15), (0, 30), (-30, 15), (-30, -16), (0, -31))
        line((-30, -16), (0, 0), (30, -16))
        line((0, 0), (0, 28))
    elif re.search("代码|编程|脚本", phrase):
        line((-15, -16), (-32, 0), (-15, 16))
        line((15, -16), (32, 0), (15, 16))
        line((7, -27), (-7, 27))
    elif re.search("安全|隐私|保护|风险|权限|保密", phrase):
        line((0, -32), (26, -20), (24, 9), (17, 20), (0, 32), (-17, 20), (-24, 9), (-26, -20), (0, -32))
        check(d, x, y, p, col, 0.9)
    else:
        d.rounded_rectangle((x - 23, y - 30, x + 23, y + 30), 6, outline=col, width=5)
        for i in range(3):
            line((-13, i * 14 - 14), (round(-12 + 24 * p) - (5 if i == 2 else 0), i * 14 - 14))


class TeachingShot:
    def __init__(self, scene, face, title):
        self.scene = scene
        direction = scene["direction"]
        self.c = palette(direction)
        self.face = face
        self.plan = scene["direction"]["diagram"]
        self.parts = self.plan["parts"]
        self.kind = kind = self.plan["kind"]
        self.track = self.plan.get("continuity")
        if self.plan.get("sheet"):
            from .lesson_board import LessonBoard

            self.at = [ev["frame"] for ev in self.plan["events"]]
            self.base = Image.new("RGB", SIZE, self.c.ink)
            self.active = LessonBoard(self, title).paint
            return
        self.dark = (
            bool(self.track)
            or kind in ("state", "loop", "timeline", "route", "dialogue", "outline", "detail")
            or kind in ("prompt", "practice", "feedback", "hypothesis", "verify", "steps", "change")
        )
        self.fg = self.c.paper if self.dark else self.c.ink
        self.accent = self.c.yellow if self.dark else self.c.blue
        self.base = Image.new("RGB", SIZE, self.c.ink if self.dark else self.c.paper)
        d = ImageDraw.Draw(self.base)
        # A shared typographic grid leaves the lower 150 px untouched for two subtitle lines.
        if direction.get("theme"):
            background(self.base, direction["theme"], self.dark)
        elif not self.track and kind in ("formula", "change", "path", "fork"):
            for y in range(144, 570, 34):
                for x in range(66, 1230, 34):
                    d.ellipse((x, y, x + 2, y + 2), fill="#293b68" if self.dark else "#e3d9c1")
        d.rounded_rectangle((68, 55, 78, 87), 4, fill=self.c.orange)
        tag = {
            "practice": "随堂练习",
            "prompt": "随堂练习",
            "feedback": "答案与理由",
            "action": "带回工作",
            "steps": "行动清单",
            "facts": "案例背景",
            "path": "操作顺序",
            "fork": "条件判断",
        }.get(kind, self.plan["name"])
        if kind in ("outline", "detail"):
            tag = "步骤演示" if self.plan["ordered"] else "要点拆解"
        if self.track:
            tag = "数量追踪" if self.track["kind"] == "count" else "状态流转"
        if self.plan.get("hypothetical"):
            tag = "假设反例" if self.plan.get("observed") else "假设情境"
        label(self.base, face, tag, 96, 55, 30, 310, self.accent)
        ctx = scene.get("screen") or self.plan.get("subject") or title
        if self.track:
            ctx = self.track["subject"]
        if (kind in ("tree", "outline", "detail") or self.plan.get("transition")) and not scene.get("screen"):
            ctx = title
        if kind in ("prompt", "practice"):
            ctx = ""  # Even a supplied course title may contain the answer.
        if kind == "facts" and self.plan.get("subject") and not scene.get("screen"):
            ctx = title
        if self.plan.get("context") and kind == "verify":
            ctx = self.plan["context"]
        if ctx and ctx != self.plan.get("stem"):
            layer = lettering(face, ctx, 26, 807, 1, self.c.muted if self.dark else self.c.slate)
            self.base.paste(layer, (1210 - layer.width, 57), layer)
        d.line((68, 115, 1212, 115), fill=self.c.edge if self.dark else "#d9cfb6", width=2)
        self.at = [ev["frame"] for ev in self.plan.get("events", [])]
        if self.track:
            self.active = self.count_track if self.track["kind"] == "count" else self.state
            return
        if kind in KINDS or kind in ("outline", "detail") or direction.get("variant"):
            from .kinetic import Kinetic

            self.active = Kinetic(self).paint
            return
        self.active = getattr(
            self,
            {
                "practice": "exercise",
                "feedback": "exercise",
                "prompt": "exercise",
                "verify": "hypothesis",
                "facts": "flow",
                "path": "flow",
                "contrast": "flow",
                "cause": "flow",
            }.get(kind, kind),
        )

    def render(self, n, event):
        im = self.base.copy()
        self.active(im, ImageDraw.Draw(im), n, event)
        return im

    def phase(self, i, n, duration=10):
        return ease((n - self.at[i] + 1) / duration)

    def count_track(self, im, d, n, event):
        """One cell is one item. Keep the same coordinates at every cut."""
        first = int(self.parts[0]["value"])
        last = int(self.parts[-1]["value"])
        unit = self.track["unit"]
        history = self.track["history"]
        intro = 1 if history else self.phase(0, n, 10)
        t = self.phase(-1, n, 16)
        d.rounded_rectangle((72, 159, 738, 556), 24, fill=self.c.panel)
        for i in range(60):
            x = 99 + 62 * (i % 10)
            y = 181 + 60 * (i // 10)
            d.rounded_rectangle((x, y, x + 49, y + 49), 9, outline=self.c.edge, width=2)
            size = intro if i < first else 0
            color = self.c.mint
            if not t and history and int(history[-1]) <= i < first:
                color = self.c.yellow
            if first <= i < last and t:
                size = min(1, max(0, t * 1.6 - 0.6 * (i - first) / max(1, last - first)))
                color = self.c.yellow
            elif last <= i < first and t:
                size = max(0, min(1, 1 - t * 1.6 + 0.6 * (first - 1 - i) / max(1, first - last)))
                color = self.c.orange
            if size:
                pad = round(23 * (1 - size))
                dy = round((1 - size) * 14)
                d.rounded_rectangle((x + pad, y + pad - dy, x + 49 - pad, y + 49 - pad - dy), 8, fill=color)
        center = 980
        centered(im, self.face, "每格 1 " + unit, center, 209, 28, 383, self.c.muted)
        shown = last if t else first
        centered(im, self.face, str(shown) if intro or t else "…", center, 331, 128, 370, self.c.paper)
        d.line((815, 423, 1145, 423), width=2, fill=self.c.edge)
        # The operation is audible before its answer. Never show the target during that beat.
        if self.kind == "formula" and self.at[1] <= n:
            op = self.plan["operator"]
            expr = f"{first}  {op}  {self.parts[1]['value']}  =  " + (str(last) if t else "?")
        elif not t and self.track.get("equation"):
            expr = self.track["equation"]
        else:
            prior = str(first) if t else (history[-1] if history else "")
            expr = f"{prior}  →  {shown} {unit}" if prior else self.track["subject"]
        centered(im, self.face, expr, center, 485, 40, 410, self.c.yellow, 2)

    def state(self, im, d, n, event):
        """A moving rail of known states. The centre is always the current state."""
        history = self.track["history"] if self.track else []
        values = [*history, self.parts[0]["value"]]
        p = self.phase(1, n, 16 if self.track else 13)
        if p:
            values.append(self.parts[1]["value"])
        active = len(history)
        centered(im, self.face, "当前状态", 640, 185, 31, 370, self.c.muted)
        d.polygon(((624, 225), (656, 225), (640, 240)), fill=self.c.yellow)
        if not history and n < self.at[0]:
            d.rounded_rectangle((482, 266, 798, 434), 22, outline=self.c.edge, width=4)
            centered(im, self.face, "…", 640, 350, 58, 200, self.c.muted)
        for i, value in enumerate(values):
            x = round(640 + 410 * (i - active - p))
            if x < -165 or x > 1445 or (i == active and not history and n < self.at[0]):
                continue
            selected = i == active + round(p)
            if i and x >= 300:
                arrow(d, x - 240, 350, x - 174, 1, self.c.muted)
            y = 350 if history or i != active else 350 + round(24 * (1 - self.phase(0, n)))
            d.rounded_rectangle(
                (x - 158, y - 84, x + 158, y + 84), 22, fill=self.c.yellow if selected else self.c.panel
            )
            centered(im, self.face, value, x, y, 43, 278, self.c.ink if selected else self.c.paper, 2)
            if not selected and i < active + round(p):
                check(d, x, 482, 1, self.c.mint)
        if self.plan.get("trigger") and 0 < n < self.at[1]:
            centered(im, self.face, self.plan["trigger"], 640, 485, 30, 488, self.c.yellow, 2)
        d.line((224, 540, 1056, 540), fill=self.c.edge, width=3)
        d.ellipse((629, 529, 651, 551), fill=self.c.yellow)

    def formula(self, im, d, n, event):
        f = self.face
        a, b, c = self.parts
        op = self.plan["operator"]
        for i, part in enumerate(self.parts):
            cx = 236 + 404 * i
            if n < self.at[i]:
                if i < 2:
                    centered(im, f, part["label"] or ("起始值", "运算量")[i], cx, 207, 29, 283, self.c.slate)
                d.rounded_rectangle((cx - 89, 293, cx + 89, 300), 4, fill="#dbceb0")
                continue
            p = self.phase(i, n)
            top = 263 + round((1 - p) * 20)
            if i:
                centered(im, f, op if i == 1 else "=", cx - 203, 266, 70, 90, self.c.ink)
            if i == 2:
                d.rounded_rectangle((cx - 155, 166, cx + 155, 372), 30, fill=self.c.yellow)
            value = part["value"]
            if i == 1 and value.startswith("−"):
                value = "(" + value + ")"
            centered(im, f, part["label"] or ("起始值", "运算量", "结果")[i], cx, 207, 29, 283, self.c.slate)
            centered(
                im,
                f,
                value + (self.plan["unit"] if i == 2 else ""),
                cx,
                top + 32,
                86,
                278,
                self.c.blue if i != 2 else self.c.ink,
            )
        # On addition/subtraction show travel on a number line. No intermediate
        # quantities are asserted, and the destination appears only with the result.
        if op not in "+−":
            width = round(918 * ease((n - self.at[0] + 1) / max(1, self.at[2] - self.at[0])))
            d.line((173, 466, 1107, 466), fill="#dacdad", width=6)
            arrow(d, 173, 466, 1107, width / 918)
            return
        left, right = (float(t["value"].replace("−", "-")) for t in (a, c))
        lo, hi = min(left, right, 0), max(left, right, 0)

        def pos(num):
            return round(146 + 985 * (num - lo) / (hi - lo or 1))

        y = 479
        d.line((114, y, 1166, y), fill=self.c.slate, width=4)
        for k in range(21):
            x = round(146 + 985 * k / 20)
            half = 10 if k % 5 == 0 else 5
            d.line((x, y - half, x, y + half), fill=self.c.slate, width=3)
        if n < self.at[0]:
            return
        x0, x1 = pos(left), pos(right)
        if min(abs(pos(0) - x0), abs(pos(0) - x1)) > 90:
            centered(im, f, "0", pos(0), 526, 27, 140, self.c.slate)
        d.ellipse((x0 - 10, y - 10, x0 + 10, y + 10), fill=self.c.blue)
        if n < self.at[2] or abs(x1 - x0) > 166:
            centered(im, f, a["value"], x0, 526, 32, 190, self.c.blue)
        p = ease((n - self.at[1]) / max(1, self.at[2] - self.at[1]))
        x = round(x0 + (x1 - x0) * p)
        if x != x0:
            d.line((x0, y, x, y), fill=self.c.orange, width=8)
        d.ellipse((x - 16, y - 16, x + 16, y + 16), fill=self.c.orange, outline=self.c.ink, width=3)
        if n >= self.at[2]:
            centered(im, f, c["value"], x1, 526, 35, 188, self.c.ink)

    def change(self, im, d, n, event):
        f = self.face
        # Same scale and explicit zero baseline for rising, falling and signed values.
        a, b = [float(x["value"]) for x in self.parts]
        left, right = min(a, b, 0), max(a, b, 0)
        scale = 680 / (right - left)
        zero = round(475 - left * scale)
        d.line((zero, 192, zero, 519), fill=self.c.muted, width=3)
        centered(im, f, "0", zero, 544, 24, 66, self.c.muted)
        for i, q in enumerate(self.parts):
            y = 263 + 174 * i
            d.rounded_rectangle((475, y - 35, 1155, y + 35), 10, fill=self.c.panel)
            d.line((zero, y - 50, zero, y + 50), fill=self.c.muted, width=3)
            label(im, f, q["label"], 80, y - 59, 27, 300, self.c.muted)
            if n < self.at[i]:
                d.rounded_rectangle((79, y - 6, 327, y + 6), 6, fill=self.c.edge)
                continue
            p = self.phase(i, n, 13)
            v = float(q["value"])
            x = round(zero + scale * v * p)
            col = self.c.muted if not i else self.c.yellow
            d.rounded_rectangle((min(x, zero), y - 35, max(x, zero) + 1, y + 35), 10, fill=col)
            label(im, f, q["value"].replace("-", "−") + self.plan["unit"], 78, y - 16, 60, 336, col)
            d.ellipse((x - 7, y - 7, x + 7, y + 7), fill=self.c.ink)

    def flow(self, im, d, n, event):
        f = self.face
        facts = self.kind == "facts"
        count = len(self.parts)
        span = 1140 / count
        if self.plan.get("transition"):
            if n < self.at[0]:
                centered(im, f, self.plan["subject"], 640, 294, 62, 1020, self.c.ink)
                arrow(d, 446, 387, 834, ease((n + 1) / self.at[0]), self.c.blue)
                return
            centered(im, f, self.plan["subject"], 640, 187, 32, 370, self.c.ink)
        if facts and self.at[0] > FPS and n < self.at[0]:
            # Animate a report in the lead-in before the first spoken measurement.
            p = ease((n + 1) / 14)
            y = 342 + round(24 * (1 - p))
            d.rounded_rectangle((117, y - 145, 383, y + 153), 20, fill=self.c.ink)
            d.rounded_rectangle((105, y - 158, 373, y + 141), 20, fill="white", outline=self.c.ink, width=4)
            d.rounded_rectangle((145, y - 112, 270, y - 91), 6, fill=self.c.blue)
            for j, width in enumerate((181, 135, 169, 89)):
                sy = y - 53 + j * 41
                d.rounded_rectangle(
                    (145, sy, 145 + round(width * ease((n - 3 * j) / 12)), sy + 11),
                    5,
                    fill=self.c.orange if j == 3 else self.c.ink,
                )
            disk_x = round(260 + 60 * ease(n / self.at[0]))
            d.ellipse(
                (disk_x - 55, y - 46, disk_x + 55, y + 64), fill=self.c.yellow, outline=self.c.ink, width=4
            )
            icon(d, disk_x, y + 10, "核对", self.c.ink, p)
            centered(im, f, self.plan.get("subject") or "核对数据", 802, 329, 57, 715, self.c.ink, 3)
            return
        for i, q in enumerate(self.parts):
            x = round(70 + span * (i + 0.5))
            w = int(span * 0.41)
            if n < self.at[i]:
                d.ellipse((x - 12, 242, x + 12, 266), outline="#cabc9f", width=3)
                continue
            p = self.phase(i, n, 13)
            y = 251 + round((1 - p) * 25)
            if i and not facts:
                arrow(d, x - span + 85, 251, x - 90, p)
            d.ellipse((x - 75, y - 66, x + 75, y + 84), fill=self.c.ink)
            d.ellipse((x - 75, y - 75, x + 75, y + 75), fill=self.c.yellow if i == count - 1 else self.c.blue)
            icon(
                d,
                x,
                y,
                q["label"] if facts else q["value"],
                self.c.ink if i == count - 1 else self.c.paper,
                p,
            )
            if facts:

                def display(match):
                    num = number(match[0])
                    return f"{num:,}" if num is not None else match[0]

                value = re.sub(NUM, display, q["value"])
                centered(im, f, value, x, 413, 62, 2 * w, self.c.ink)
                centered(im, f, q["label"], x, 504, 34, 2 * w, self.c.slate)
            else:
                centered(im, f, q["label"] or "0" + str(i + 1), x, 381, 28, 150, self.c.blue)
                centered(im, f, q["value"], x, 474, 42, 2 * w, self.c.ink, 3)

    def fork(self, im, d, n, event):
        f = self.face
        d.polygon([(86, 348), (293, 164), (500, 348), (293, 532)], fill=self.c.blue)
        if n >= self.at[0]:
            centered(im, f, self.parts[0]["value"], 293, 345, 36, 237, self.c.paper, 3)
        for i, y in enumerate((232, 460), 1):
            if n < self.at[i]:
                continue
            p = self.phase(i, n)
            d.line([(497, 348), (566, 348), (566, y)], fill=self.c.ink, width=5)
            arrow(d, 566, y, 737, p, self.c.ink)
            centered(im, f, "满足" if i == 1 else "否则", 648, y - 32, 27, 123, self.c.blue)
            d.rounded_rectangle((755, y - 83, 1209, y + 83), 19, fill=self.c.yellow if i == 1 else self.c.ink)
            centered(
                im, f, self.parts[i]["value"], 982, y, 38, 398, self.c.ink if i == 1 else self.c.paper, 3
            )

    def exercise(self, im, d, n, event):
        f = self.face
        stem = self.plan["stem"]
        if self.kind == "prompt":
            # Set up one question. Don't repeat the same sentence in the title.
            d.ellipse((83, 218, 323, 458), fill=self.c.yellow)
            centered(im, f, "?", 203, 333 + round(9 * sin(pi * min(1, n / 20))), 162, 201, self.c.ink)
            if not self.parts:
                centered(im, f, stem, 790, 339, 54, 799, self.c.paper, 4)
            else:
                # Show each complete condition at its own spoken onset. An option is
                # never carried back into the question.
                top = 335 - 45 * (len(self.parts) - 1)
                for i, part in enumerate(self.parts):
                    if i and n < self.at[i]:
                        break
                    y = top + i * 90
                    dx = round(22 * (1 - self.phase(i, n)))
                    last = i == len(self.parts) - 1
                    if last:
                        d.line((421, y - 44, 1182, y - 44), fill=self.c.edge, width=2)
                    centered(
                        im,
                        f,
                        part["value"],
                        805 + dx,
                        y,
                        54 if last else 44,
                        768,
                        self.c.yellow if last else self.c.paper,
                    )
            return
        answer = self.kind == "feedback"
        centered(im, f, stem, 640, 187, 38, 1118, self.c.paper, 2)
        flags = self.parts
        rows = 1 if len(flags) <= 3 and max(len(v["value"]) for v in flags) <= 14 else ceil(len(flags) / 2)
        cols = len(flags) if rows == 1 else 2
        step = round(1152 / cols)
        height = round(211 / rows)
        for i, part in enumerate(flags):
            x = 73 + step * (i % cols)
            y = 256 + (i // cols) * height
            w = step - 18
            h = height - 12
            shown = answer or event["kind"] == "think" or (event["kind"] == "field" and event["active"] >= i)
            hit = answer and self.scene["answer_option"] == "ABCDEF"[i]
            fill = self.c.yellow if hit else (self.c.paper if shown else self.c.panel)
            d.rounded_rectangle((x, y, x + w, y + h), 19, fill=fill)
            if not shown:
                centered(im, f, "?", x + w // 2, y + h // 2, 38, 90, self.c.muted)
                continue
            tag = "ABCDEF"[i] + "  " + f"第{'一二三四五六'[i]}项"
            if rows == 1:
                centered(im, f, tag, x + w // 2, y + 43, 26, 148, self.c.ink if hit else self.c.blue)
                centered(im, f, part["value"], x + w // 2, y + 122, 41, w - 24, self.c.ink, 2)
            else:
                centered(im, f, tag, x + 61, y + h // 2, 24, 106, self.c.blue)
                centered(im, f, part["value"], x + w // 2 + 52, y + h // 2, 30, w - 123, self.c.ink, 2)
            if hit:
                check(d, x + w - 32, y + 24, ease((n + 2) / 10), self.c.ink, 0.87)
        if answer:
            # Keep the first part of the rationale even when it shares a cue with the letter.
            reason = ""
            for cue in self.scene["cues"]:
                if round(cue["start"] * FPS) > n:
                    break
                words = SOLUTION.sub("", cue["text"].replace("\n", "")).lstrip(" ，、：:。")
                if words:
                    reason = reason + words if len(reason + words) <= 38 else words
            reason = reason.strip(" ，。！？；、") or "选 " + self.scene["answer_option"]
            centered(im, f, reason, 640, 523, 36, 1110, self.c.yellow, 2)
        elif event["kind"] == "think":
            frames = event["frames"]
            left = frames - (n - event["frame"])
            label(im, f, f"思考  {ceil(left / FPS)} 秒", 72, 512, 31, 236, self.c.paper)
            d.rounded_rectangle((290, 525, 1203, 537), 6, fill=self.c.edge)
            d.rounded_rectangle((290, 525, 290 + round(913 * left / frames), 537), 6, fill=self.c.yellow)

    def steps(self, im, d, n, event):
        total = self.plan["total"]
        k = len(self.parts)
        f = self.face
        # A compact page of four. The current page contains no unspoken step labels.
        page = ((k - 1) // 4) * 4
        cx = 211
        d.arc((102, 217, 320, 435), -90, 270, fill=self.c.edge, width=15)
        d.arc(
            (102, 217, 320, 435),
            -90,
            -90 + 360 * (k - 1 + ease((n + 1) / 16)) / total,
            fill=self.c.yellow,
            width=15,
        )
        centered(im, f, str(k), cx, 304, 84, 173, self.c.paper)
        centered(im, f, f"共 {total} 步", cx, 383, 25, 169, self.c.muted)
        for i in range(page, min(page + 4, total)):
            y = 191 + (i - page) * 107
            if i >= k:
                d.line((405, y, 1200, y), fill=self.c.edge, width=2)
                continue
            t = self.parts[i]
            active = i == k - 1
            p = ease((n + 1) / 11) if active else 1
            x = round(400 + 28 * (1 - p))
            d.rounded_rectangle(
                (x, y - 44, x + 810, y + 44), 15, fill=self.c.yellow if active else self.c.panel
            )
            if active:
                centered(im, f, str(i + 1), x + 39, y, 30, 59, self.c.ink)
            else:
                check(d, x + 39, y, 1, self.c.mint)
            no_detail = not t["label"]
            centered(
                im,
                f,
                t["value"],
                x + (434 if no_detail else 175),
                y,
                36,
                709 if no_detail else 202,
                self.c.ink if active else self.c.paper,
                2,
            )
            if not no_detail:
                d.line(
                    (x + 292, y - 21, x + 292, y + 21), fill=self.c.ink if active else self.c.edge, width=2
                )
                centered(im, f, t["label"], x + 551, y, 29, 481, self.c.ink if active else self.c.muted, 2)

    def hypothesis(self, im, d, n, event):
        f = self.face
        obs = self.plan.get("observed")
        verify = self.kind == "verify"
        if not obs:
            # Keep the conditional visible even when there is no grounded second case.
            for i, part in enumerate(self.parts):
                if n < self.at[i]:
                    continue
                y = 195 + i * 105
                if i:
                    d.line((116, y - 73, 116, y - 25), fill=self.c.muted, width=4)
                d.ellipse((91, y - 25, 141, y + 25), fill=self.c.yellow)
                centered(im, f, str(i + 1), 116, y, 29, 43, self.c.ink)
                label(
                    im,
                    f,
                    part["value"],
                    175 + round(24 * (1 - self.phase(i, n))),
                    y - 19,
                    38,
                    1004,
                    self.c.paper,
                    2,
                )
            return
        if not verify and n < self.at[-1]:
            centered(im, f, self.parts[0]["value"], 640, 232, 50, 1140, self.c.paper, 2)
            if len(self.parts) > 1 and n >= self.at[1]:
                arrow(d, 231, 371, 480, self.phase(1, n), self.c.yellow)
                label(im, f, self.parts[1]["value"], 526, 346, 47, 637, self.c.yellow, 2)
            return
        columns = [273, 620, 857, 1082]
        for x, name in zip(columns, ("依据", "预期", "假设输出", "判断")):
            centered(im, f, name, x, 189, 29, 260, self.c.muted)
        for j, (source, value) in enumerate([("照抄实现", obs), ("业务规则", self.plan.get("expected"))]):
            if j and not verify:
                break
            y = 295 + 151 * j
            d.rounded_rectangle((75, y - 58, 1205, y + 58), 19, fill=self.c.panel)
            centered(im, f, source, columns[0], y, 39, 345, self.c.paper)
            centered(im, f, obs, columns[2], y, 55, 195, self.c.paper)
            if j and n < self.at[0]:
                continue
            p = self.phase(0, n) if j else 1
            x = columns[1]
            d.rounded_rectangle(
                (x - 80, y - 43, x + 80, y + 43), 17, fill=self.c.yellow if j else self.c.edge
            )
            centered(im, f, value, x, y, 54, 142, self.c.ink if j else self.c.paper)
            if p >= 0.95:
                centered(
                    im,
                    f,
                    "发现不符" if j else "误通过",
                    columns[3],
                    y,
                    37,
                    220,
                    self.c.mint if j else self.c.yellow,
                )
        if verify:
            p = self.phase(0, n)
            if p:
                d.line((620, 343, 620, 343 + round(52 * p)), fill=self.c.yellow, width=6)

    def action(self, im, d, n, event):
        f = self.face
        # A hand-drawn pen traces the two blanks in the order the viewer needs them.
        d.rounded_rectangle((152, 170, 1143, 561), 25, fill=self.c.ink)
        d.rounded_rectangle((143, 160, 1134, 550), 25, fill="#fffcf3", outline=self.c.ink, width=4)
        d.line((227, 164, 227, 546), fill="#e8a77b", width=3)
        for j in range(5):
            y = 214 + 70 * j
            d.ellipse((172, y - 8, 190, y + 10), fill=self.c.ink)
        for j, part in enumerate(self.parts):
            y = 295 + j * 144
            label(im, f, part["value"], 278, y - 58, 45, 300, self.c.ink, 2)
            d.line((596, y, 1007, y), fill="#cbc8bb", width=5)
            p = self.phase(j, n, 16)
            x = 596 + round(411 * p)
            d.line((596, y, x, y), fill=self.c.blue, width=6)
            if (j == 0 and n < self.at[1]) or (j == 1 and n >= self.at[1]):
                d.polygon(
                    [(x, y), (x + 12, y - 39), (x + 90, y - 118), (x + 114, y - 95), (x + 35, y - 13)],
                    fill=self.c.yellow,
                    outline=self.c.ink,
                    width=4,
                )
                d.polygon([(x, y), (x + 13, y - 39), (x + 35, y - 13)], fill=self.c.ink)
