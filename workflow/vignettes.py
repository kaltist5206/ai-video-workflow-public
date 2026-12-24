"""Small original prop animations for story shots. Used only without a real scene image."""

import re
from math import pi, sin

from PIL import ImageDraw


def choose_prop(scene, context, layout):
    if layout not in ("cover", "story"):
        return
    text = scene["voice"]
    if layout == "cover":
        text += " " + context[:320]
    if (
        layout == "story"
        and re.search("另留|留.{0,6}备用|备用份", text)
        and re.search("打印|讲义|复印", context)
    ):
        return "printer"
    if re.search("打印|印刷|讲义|复印|纸张", text):
        return "printer"
    if re.search("软件|代码|开发者|程序员|编程|接口|部署|上线|数据库|服务器|网页|网络|电脑", text):
        return "computer"


def desk(image, prop, reverse, frame, frames):
    """Local coordinates, no actual UI or fabricated numbers. Animate the mechanism."""
    from .motion import BLUE, INK, ORANGE, PAPER, YELLOW, ease

    x0 = 44 if reverse else 652
    t = frame / max(1, frames - 1)
    d = ImageDraw.Draw(image)

    def box(x, y, r, b, color, radius=0, edge=None):
        d.rounded_rectangle((x + x0, y, r + x0, b), radius, fill=color, outline=edge, width=5)

    def disk(x, y, size, color):
        d.ellipse((x + x0 - size, y - size, x + x0 + size, y + size), fill=color)

    def line(x, y, r, b, col, width):
        d.line((x + x0, y, r + x0, b), fill=col, width=width)

    # Worktop, task lamp reflections and a plant share the same palette as the titles.
    disk(295, 324, 253, "#ffdc87")
    for i in range(4):
        disk(54 + 57 * i, 158 - 17 * (i % 2), 6, ORANGE)
    box(12, 504, 565, 518, INK, 7)
    box(54, 533, 511, 541, ORANGE, 4)
    for i, (dx, dy) in enumerate(((-33, -32), (0, -57), (27, -35))):
        px = 500 + dx + round(4 * sin(pi * (2 * t + i / 3)))
        line(500, 442, px, 439 + dy, INK, 6)
        disk(px, 439 + dy, 19, "#297e6e" if i != 1 else "#40b7a4")
    box(462, 438, 541, 503, ORANGE, 15, INK)
    box(454, 425, 549, 446, PAPER, 7, INK)
    if prop == "computer":
        box(70, 180, 446, 484, INK, 28)
        box(78, 188, 438, 479, "#4e74e0", 21)
        box(96, 206, 420, 442, INK, 12)
        box(44, 470, 468, 504, PAPER, 15, INK)
        box(205, 472, 304, 485, INK, 5)
        for i in range(3):
            disk(121 + 21 * i, 230, 6, (ORANGE, YELLOW, "#69e2c0")[i])
        for i, w in enumerate((144, 185, 112, 160, 90, 171)):
            a = 121 + (i % 3) * 24
            y = 258 + i * 26
            p = ease((t * 1.45 - i * 0.13) * 5)
            if p:
                box(a, y, a + round(w * p), y + 9, (YELLOW, PAPER, "#8bbdff")[i % 3], 4)
        # A lens travels over the abstract lines without inventing an application screen.
        mx = round(178 + 180 * ease(t))
        my = round(270 + 66 * t + 35 * sin(3 * pi * t))
        line(mx + 34, my + 34, mx + 84, my + 84, INK, 26)
        line(mx + 36, my + 36, mx + 83, my + 83, ORANGE, 14)
        for r, col in ((60, INK), (53, YELLOW), (42, BLUE)):
            disk(mx, my, r, col)
        for j in range(3):
            box(mx - 25, my - 19 + 15 * j, mx + 23 - j * 5, my - 13 + 15 * j, PAPER, 3)
    else:
        # Feed in from behind the body, then eject a sheet through the slot.
        feed = round(105 * ease(t / 0.72))
        box(121, 124 + feed, 384, 356 + feed, PAPER, 10, INK)
        for i, w in enumerate((173, 134, 186, 140)):
            box(154, 157 + feed + i * 23, 154 + w, 166 + feed + i * 23, BLUE, 4)
        box(58, 242, 446, 462, INK, 35)
        box(61, 247, 441, 448, BLUE, 29, INK)
        box(81, 270, 420, 349, "#4e74e0", 17)
        disk(391, 296, 12, YELLOW if t < 0.6 else "#69e2c0")
        box(109, 290, 219, 305, PAPER, 7)
        box(89, 372, 414, 427, INK, 15)
        box(87, 457, 424, 500, INK, 10)
        bottom = 388 + round(101 * ease((t - 0.14) / 0.69))
        if bottom > 398:
            box(116, 386, 388, bottom, PAPER, 4, INK)
            for i, reach in enumerate((208, 134, 184, 172)):
                y = bottom - 20 - i * 20
                if y > 392:
                    box(143, y, 143 + reach, y + 8, ORANGE if i == 3 else BLUE, 3)
