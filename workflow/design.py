"""Immutable art directions, in 1280 x 720 coordinates. No global colour swapping."""

from dataclasses import dataclass
from math import sin, pi
import re

from PIL import Image, ImageDraw, ImageOps


@dataclass(frozen=True)
class Palette:
    ink: str
    paper: str
    blue: str
    yellow: str
    orange: str
    panel: str
    edge: str
    muted: str
    mint: str
    slate: str
    radius: int
    enter: int


PALETTES = {
    "original": Palette(
        "#101e45",
        "#fff5df",
        "#1941b8",
        "#ffcb52",
        "#f66a2a",
        "#1e3466",
        "#3e5484",
        "#acbfe9",
        "#69e2c0",
        "#495a77",
        18,
        12,
    ),
    "business": Palette(
        "#102e32",
        "#f4f7f1",
        "#066457",
        "#f6ca65",
        "#ec774b",
        "#17444a",
        "#39676a",
        "#b2d1cb",
        "#6de0b9",
        "#3d595e",
        6,
        11,
    ),
    "tech": Palette(
        "#071c32",
        "#eaf6ff",
        "#104995",
        "#65e9ff",
        "#ff9266",
        "#102f50",
        "#235787",
        "#94c5e5",
        "#62f1bf",
        "#385778",
        3,
        10,
    ),
    "illustration": Palette(
        "#24204c",
        "#fff3df",
        "#5236af",
        "#ffcd55",
        "#ec5247",
        "#383365",
        "#605384",
        "#c1b8ef",
        "#6ce1cd",
        "#5b5175",
        34,
        14,
    ),
    "board": Palette(
        "#263730",
        "#fffaf0",
        "#225d48",
        "#fbd064",
        "#df543a",
        "#394e43",
        "#597262",
        "#c0d2c4",
        "#9be3ae",
        "#445c50",
        12,
        15,
    ),
    "cinema": Palette(
        "#241d25",
        "#fff7e8",
        "#853533",
        "#ffc789",
        "#cb5633",
        "#42303b",
        "#765964",
        "#dfbdad",
        "#9ae3ce",
        "#61494c",
        18,
        15,
    ),
    "night": Palette(
        "#121427",
        "#f2efff",
        "#4f38a0",
        "#cff568",
        "#e476ab",
        "#272844",
        "#55527b",
        "#c4bee9",
        "#7fe4dc",
        "#4c4564",
        24,
        12,
    ),
}


def palette(direction):
    return PALETTES[direction.get("theme", "original")]


def background(im, theme, dark):
    """Structure the field without touching the subtitle reserve."""
    c = PALETTES[theme]
    d = ImageDraw.Draw(im)
    ink = (
        c.edge
        if dark
        else {
            "tech": "#cfe5f7",
            "business": "#ceddd6",
            "night": "#dcd5f1",
            "cinema": "#eedccd",
            "illustration": "#f1d5ae",
            "board": "#e4e6d8",
        }[theme]
    )
    if theme == "tech":
        for x in range(70, 1230, 46):
            for y in range(145, 570, 46):
                d.line((x - 3, y, x + 3, y), ink)
                d.line((x, y - 3, x, y + 3), ink)
        for x, v in ((32, 1), (1248, -1)):
            d.line(
                [(x + v * 35, 34), (x, 34), (x, 70)],
                fill=c.yellow if dark else c.blue,
                width=3,
            )
    elif theme == "board":
        if not dark:
            for y in range(150, 570, 45):
                d.line((44, y, 1236, y), ink)
            d.line((47, 120, 47, 567), "#f4c6b3", 2)
        d.line([(84, 99), (154, 96), (240, 98), (283, 95)], c.orange, width=4)
    elif theme == "business":
        d.rectangle((0, 0, 14, 719), fill=c.yellow if dark else c.blue)
        d.rectangle((0, 0, 14, 114), fill=c.orange)
    elif theme == "illustration":
        for i in range(3):
            d.arc(
                (-148 - i * 32, 420 - i * 32, 114 + i * 32, 681 + i * 32),
                270,
                355,
                ink,
                width=5,
            )
        d.ellipse((1190, -103, 1378, 30), fill=c.orange)
    elif theme == "cinema":
        d.rectangle((0, 0, 1279, 14), c.orange)
        d.line((60, 109, 1210, 109), ink, 1)
    elif theme == "night":
        for i in range(12):
            x = 17 + i * 7
            d.line((x, 8, x + 31, 39), fill=ink, width=2)
        for i in range(3):
            d.arc(
                (1040 + i * 18, 265 + i * 18, 1410 - i * 18, 635 - i * 18),
                220,
                286,
                ink,
                2,
            )


class Editorial:
    """A focal image and a short timed thought. Use the untouched artwork under a crop mask."""

    def __init__(self, scene, face, arts, beats, heading):
        from .motion import label

        d = scene["direction"]
        self.theme = theme = d["theme"]
        self.c = c = PALETTES[theme]
        self.face = face
        self.cover = d["layout"] == "cover"
        self.key = d["framing"] == "重点提取"
        self.close = d["framing"] == "插画特写"
        self.beats = [(0, heading.rstrip("。"))] if self.cover else beats
        self.measurements = {}
        if self.key:
            from .teaching import NUM, UNITS, UNCERTAIN

            for index, (_, words) in enumerate(beats):
                m = re.fullmatch(rf"(.{{2,15}}?(?:是|为|有|共|剩下))({NUM}{UNITS})", words)
                if (
                    m
                    and not UNCERTAIN.search(words)
                    and not re.search("不|没|仅|至多|至少|最多|约|近|[？?]", words)
                ):
                    self.measurements[index] = m.groups()
        self.duration = scene["frames"]
        self.cut = d.get("cut_frame")
        dark = theme in ("tech", "night", "cinema") or (self.cover and theme != "board")
        self.fg = c.paper if dark else c.ink
        self.accent = c.yellow if dark else c.blue
        self.base = Image.new("RGB", (1280, 720), c.ink if dark else c.paper)
        background(self.base, theme, dark)
        canvas = ImageDraw.Draw(self.base)
        self.right = bool(d.get("reverse") and not self.cover)
        self.x = 681 if self.right else 77
        self.width = 520
        self.size = 64 if self.cover else 52
        self.xpic = 55 if self.right else 665
        self.ypic = 76
        w, h = 552, 492
        if self.key:
            self.x, self.width = 102, 1076
            tag = "看清重点"
            self.size = 61
            self.arts = []
        else:
            tag = scene.get("screen") or scene["directing"]["phase"]
            if theme == "cinema" or self.close:
                w, h = 632, 720
                self.xpic = 0 if self.right else 648
                self.ypic = 0
            elif theme == "illustration":
                w, h = 536, 536
                self.ypic = 46
            self.arts = [ImageOps.fit(pic, (w + 50, h + 42), method=Image.Resampling.LANCZOS) for pic in arts]
            self.mask = Image.new("L", (w, h))
            m = ImageDraw.Draw(self.mask)
            if theme == "illustration" and not self.close:
                canvas.ellipse(
                    (
                        self.xpic - 15,
                        self.ypic + 8,
                        self.xpic + w - 1,
                        self.ypic + h + 21,
                    ),
                    c.orange,
                )
                m.ellipse((0, 0, w - 1, h - 1), fill=255)
            elif theme == "cinema" or self.close:
                m.polygon(
                    [(0, 0), (w, 0), (w, h), (56, h)]
                    if not self.right
                    else [(0, 0), (w - 56, 0), (w, h), (0, h)],
                    fill=255,
                )
                edge = self.xpic if not self.right else self.xpic + w - 56
                canvas.line((edge - 6, 0, edge + 50, 720), self.accent, width=5)
            else:
                x, y = self.xpic, self.ypic
                canvas.rounded_rectangle(
                    (x + 10, y + 13, x + w + 10, y + h + 13),
                    radius=c.radius,
                    fill=c.orange if theme == "board" else self.accent,
                )
                m.rounded_rectangle((0, 0, w - 1, h - 1), radius=c.radius, fill=255)
                if theme == "board":
                    canvas.rectangle((x - 8, y - 8, x + w + 8, y + h + 8), outline=c.ink, width=3)
        x = self.x
        canvas.rounded_rectangle((x, 81, x + 10, 112), 4, fill=c.orange)
        label(self.base, face, tag, x + 25, 80, 28, self.width - 32, self.accent)
        if self.key:
            canvas.line((x, 153, x + 1055, 153), c.edge if dark else c.blue, 2)
        self.center = 330

    def render(self, n):
        from .motion import ease, lettering

        im = self.base.copy()
        c = self.c
        if self.arts:
            w, h = self.mask.size
            p = ease(n / max(1, self.duration - 1))
            x = round(8 + 34 * p)
            y = round(6 + 30 * p)
            img = self.arts[0].crop((x, y, x + w, y + h))
            if self.cut and len(self.arts) > 1 and n >= self.cut:
                amt = round(w * ease((n - self.cut + 1) / c.enter))
                img.paste(self.arts[1].crop((x, y, x + amt, y + h)), (0, 0))
            im.paste(img, (self.xpic, self.ypic), self.mask)
        active = max((i for i, (start, _) in enumerate(self.beats) if start <= n), default=0)
        start, words = self.beats[active]
        p = ease((n - start + 2) / c.enter)
        if active in self.measurements:
            label, value = self.measurements[active]
            sub = lettering(self.face, label, 48, self.width, 1, self.fg)
            im.paste(sub, (self.x, 200), sub)
            glyphs = lettering(self.face, value, 116, self.width, 1, self.accent)
            im.paste(glyphs, (self.x, 310 + round(24 * (1 - p))), glyphs)
            return im
        glyphs = lettering(self.face, words, self.size, self.width, 3, self.fg)
        x = self.x
        y = self.center - glyphs.height // 2
        if self.theme == "tech":
            x += round((1 - p) * 26)
        else:
            y += round((1 - p) * 22)
        im.paste(glyphs, (x, y), glyphs)
        d = ImageDraw.Draw(im)
        if self.theme == "board":
            d.line(
                [(x + i, 502 + round(3 * sin(pi * i / 90))) for i in range(round(240 * p) + 1)],
                fill=c.orange,
                width=6,
            )
        else:
            d.rounded_rectangle(
                (x, 508, x + round(min(192, glyphs.width) * p), 515),
                radius=3,
                fill=self.accent,
            )
        if len(self.beats) > 1:
            for j in range(min(10, len(self.beats))):
                left = self.x + 34 * j
                d.rounded_rectangle(
                    (left, 554, left + 24, 560),
                    3,
                    fill=self.accent if j <= active else c.muted,
                )
        return im
