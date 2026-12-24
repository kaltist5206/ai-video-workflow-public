"""Render spoken cues as illustrated shots. Only composed frames are sent to the encoder."""

import re
import subprocess
import tempfile
from functools import lru_cache
from itertools import pairwise
from math import ceil, cos, pi, sin
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from .art_direction import ART_ROOT
from .design import Editorial, palette
from .frames import lines
from .media import FPS, command
from .media_tools import executable

SIZE = (1280, 720)
PAPER = "#fff5df"
INK = "#101e45"
BLUE = "#1941b8"
ORANGE = "#f66a2a"
YELLOW = "#ffcb52"
PALE = "#ebe5d7"


def ease(value):
    p = max(0.0, min(1.0, value))
    return p * p * (3 - 2 * p)


@lru_cache(maxsize=12)
def artwork(key, version):
    sheet, index = key.split(":")
    with Image.open(ART_ROOT / (sheet + ".png")) as source:
        w, h = source.width // 2, source.height // 2
        x, y = (int(index) % 2) * w, (int(index) // 2) * h
        return source.crop((x + 5, y + 5, x + w - 5, y + h - 5)).convert("RGB")


def bold_face(face):
    candidate = Path(str(face).replace("-Regular.", "-Bold."))
    return str(candidate) if candidate.is_file() else str(face)


@lru_cache(maxsize=64)
def font(face, size):
    return ImageFont.truetype(face, size)


@lru_cache(maxsize=384)
def lettering(face, text, size, width, rows, ink):
    """Pre-rasterize the text once, including balanced lines for short Chinese titles."""
    phrase = text.strip()
    # Avoid a punctuation-only last line. Prefer a break at a grammatical boundary.
    minimum = min(size, 24)
    for px in range(size, minimum - 1, -2):
        f = font(face, px)
        parts = lines(phrase, f, width)
        if len(parts) <= rows and (len(parts) == 1 or len(parts[-1]) > 1):
            break
    if len(parts) > rows:
        parts = parts[:rows]
        parts[-1] = parts[-1][:-1] + "…"
    elif len(parts) >= 2:
        tail = phrase
        balanced = []
        for remaining in range(len(parts), 1, -1):
            target = len(tail) / remaining
            candidates = [
                i
                for i in range(1, len(tail))
                if tail[i] not in "。，、？！；：,.!?）”"
                and f.getlength(tail[:i]) <= width
                and len(lines(tail[i:], f, width)) <= remaining - 1
            ]
            if not candidates:
                break

            def score(i, tail=tail, target=target):
                boundary = (
                    tail[i:].startswith(
                        (
                            "怎样",
                            "如何",
                            "下一",
                            "放回",
                            "交接",
                            "该",
                            "需要",
                            "核对",
                            "还要",
                            "已经",
                            "可以",
                            "在",
                            "的",
                            "给",
                            "哪",
                            "确认",
                            "之前",
                            "得到",
                            "有",
                            "还得",
                        )
                    )
                    or tail[i - 1] in "，、的了给"
                )
                # Prefer punctuation. Keep numbers, units and identifiers together.
                number = tail[i - 1] in "负零一二两三四五六七八九十百千万0123456789"
                split_number = (
                    number
                    and tail[i] in "零一二两三四五六七八九十百千万0123456789人个条份项台秒米克元件%点度"
                )
                latin = tail[i - 1 : i + 1].isascii() and tail[i - 1 : i + 1].isalnum()
                return (
                    abs(target - i)
                    - 2.2 * boundary
                    - 6 * (tail[i - 1] in "，。！？、")
                    + 8 * (split_number or latin)
                )

            cut = min(candidates, key=score)
            balanced.append(tail[:cut])
            tail = tail[cut:]
        if len(balanced) == len(parts) - 1:
            parts = [*balanced, tail]
    height = round(px * 1.24)
    layer = Image.new("RGBA", (width + 8, height * len(parts) + 8))
    draw = ImageDraw.Draw(layer)
    for i, line in enumerate(parts):
        draw.text((3, i * height + 3), line, fill=ink, font=f, anchor="lt")
    return layer.crop(layer.getbbox()) if layer.getbbox() else Image.new("RGBA", (1, 1))


def label(canvas, face, text, x, y, size, width, ink=INK, rows=1, center=False):
    glyphs = lettering(face, text, size, width, rows, ink)
    left = x - glyphs.width // 2 if center else x
    canvas.paste(glyphs, (round(left), round(y)), glyphs)
    return glyphs.width, glyphs.height


def circle(image, size):
    mask = Image.new("L", (size * 2, size * 2))
    ImageDraw.Draw(mask).ellipse((0, 0, size * 2 - 1, size * 2 - 1), fill=255)
    art = ImageOps.fit(image, (size, size), method=Image.Resampling.LANCZOS)
    art.putalpha(mask.resize((size, size), Image.Resampling.LANCZOS))
    return art


def check(draw, x, y, progress, color, scale=1):
    points = [(x - 12 * scale, y), (x - 4 * scale, y + 9 * scale), (x + 14 * scale, y - 10 * scale)]
    for i, (a, b) in enumerate(pairwise(points)):
        step = min(1, max(0, 2 * progress - i))
        if step:
            end = tuple(a[k] + (b[k] - a[k]) * step for k in (0, 1))
            draw.line((a, end), fill=color, width=round(5 * scale))


def headline(scene, title, layout):
    screen = scene["screen"]
    if layout == "cover":
        line = scene["voice"].strip()
        return line if line.endswith(("?", "？")) and len(line) <= 22 else title
    if layout == "quiz":
        if screen:
            return screen
        question = re.split("[，,。；]", scene["voice"])[-1]
        return question if question.endswith(("?", "？")) else "你会怎么选？"
    if layout == "answer":
        return "答案揭晓" if scene["fields"] else "为什么？"
    return screen or {"compare": "两份记录有何差别？", "close": "轮到你了", "evidence": "逐项核对"}.get(
        layout, ""
    )


def visible_fields(scene, event):
    if event["kind"] == "think":
        return scene["fields"]
    if event["kind"] in ("field", "reveal"):
        return scene["fields"][: event["active"] + 1]
    return []


def short_phrase(text):
    return re.sub(r"^(现场|案例|情境|完整例|遗漏例|反例)[：:]", "", text.replace("\n", "")).strip(
        "，、。；,; "
    )


def key_phrase(text):
    # Pull a complete action or question out of a long spoken clause.
    phrase = short_phrase(text)
    phrase = re.sub(r"^(?:如果再|下一班可以|接手人知道|现在|但是|这个动作只是演示)", "", phrase)
    phrase = re.sub(r"^(?:也看不出|却不知道|他怎样知道)(?=谁|哪|什么时候|现在该)", "", phrase)
    if re.match(r"^(谁|哪|什么时候|现在该)", phrase):
        return phrase.rstrip("？") + "？"
    return phrase or short_phrase(text)


def story_beats(scene):
    """Select a few independent phrases, retaining the original wording and spoken onset."""
    text = scene.get("voice", "").strip()
    # A short quotation is a unit of meaning. Don't leave a dangling quotation
    # mark or a negation in a different beat. Never pre-show a practice answer.
    if (
        scene.get("role") in ("观察证据", "带回工作", "对照")
        and len(text) <= 38
        and re.search(r'["“「][^"”」]{1,34}[，、,][^"”」]{1,34}["”」]', text)
    ):
        return [(0, text.rstrip("。"))]
    beats = []
    for cue in scene["cues"]:
        phrase = key_phrase(cue["text"])
        if not phrase:
            continue
        start = round(cue["start"] * FPS)
        if beats:
            elapsed = start - beats[-1][0]
            # Don't leave a brief lead-in frozen while its substantive clause is spoken.
            brief = scene.get("direction", {}).get("theme") and len(beats[-1][1]) <= 3
            if (len(phrase) < 4 and not brief) or elapsed < (round(0.6 * FPS) if brief else FPS):
                continue
        beats.append((start, phrase))
    return beats or [(0, scene["voice"])]


def route_point(p):
    return round(351 + 578 * p), round(400 - 144 * sin(pi * p))


class IllustratedShot:
    def __init__(self, scene, title, face, pictures=()):
        self.scene = scene
        direction = scene["direction"]
        if direction.get("sequence_board"):
            from .progression import SequenceBoard
            self.editorial = SequenceBoard(scene, bold_face(face))
            return
        self.c = palette(direction)
        self.editorial = None
        self.layout = direction["layout"]
        self.face = bold_face(face)
        self.heading = headline(scene, title, self.layout)
        self.duration = scene["frames"]
        self.beats = story_beats(scene)
        self.cut = direction.get("cut_frame")
        self.ink = self.c.paper
        self.reverse = direction["reverse"] and self.layout == "story"
        arts = list(pictures) or [artwork(a["key"], a["sha256"]) for a in direction["art"]]
        self.base = Image.new("RGB", SIZE, self.c.paper)
        self.picture = None
        self.text_x = 702 if self.reverse else 68
        self.text_width = 515 if self.reverse else 558
        role = scene["role"]
        if direction.get("diagram"):
            from .diagrams import TeachingShot

            self.teaching = TeachingShot(scene, self.face, title)
            return
        if (
            direction.get("theme")
            and self.layout in ("story", "cover", "close")
            and not scene["fields"]
            and not direction.get("prop")
            and direction["selection"] == "auto"
        ):
            self.editorial = Editorial(scene, self.face, arts, self.beats, self.heading)
            return
        if self.layout == "sequence":
            self.base.paste(self.c.ink, (0, 0, *SIZE))
            if arts:
                icon = circle(arts[0], 220)
                self.base.paste(icon, (910, 145), icon)
        elif self.layout == "solution":
            self.base.paste(self.c.ink, (0, 0, *SIZE))
            label(self.base, self.face, "回看选择", 78, 53, 28, 500, self.c.yellow)
        elif self.layout == "transfer":
            self.prepare_transfer(arts)
        elif self.layout in ("quiz", "compare"):
            self.prepare_choices(arts[0])
        elif self.layout == "shelve":
            self.prepare_shelf(arts[0])
        else:
            dark = self.layout in ("cover", "answer")
            self.base.paste(self.c.blue if dark else self.c.paper, (0, 0, *SIZE))
            self.ink = self.c.paper if dark else self.c.ink
            self.accent = self.c.yellow if dark else self.c.blue
            if not direction.get("prop"):
                self.prepare_picture(arts[0])
            if self.cut:
                self.next_picture = ImageOps.fit(arts[1], self.picture.size, method=Image.Resampling.LANCZOS)
            draw = ImageDraw.Draw(self.base)
            tag = {
                "cover": "工作现场",
                "close": "带回工作",
                "answer": "答案与理由",
                "story": scene["screen"] or "情境回放",
                "evidence": "教学示例",
            }[self.layout]
            if role == "对照":
                tag = "对照观察"
            draw.rectangle((self.text_x, 65, self.text_x + 9, 95), fill=self.c.orange)
            label(self.base, self.face, tag, self.text_x + 23, 65, 26, self.text_width - 34, self.accent)
            if self.layout in ("evidence", "close", "answer") and scene["fields"]:
                label(self.base, self.face, self.heading, 68, 135, 47, 576, self.ink, 2)
            if self.layout == "cover":
                self.heading = self.heading.rstrip("。")

    def prepare_picture(self, source):
        # Camera translation is a crop of the original still. Geometry and faces stay intact.
        self.picture = ImageOps.fit(source, (704, 756), method=Image.Resampling.LANCZOS)
        self.picture_x = 0 if self.reverse else 650
        self.mask = Image.new("L", (630, 720), 255)
        if self.layout in ("cover", "answer"):
            mask = ImageDraw.Draw(self.mask)
            mask.polygon([(0, 0), (64, 0), (0, 720)], fill=0)
        if self.layout == "story":
            self.picture = ImageOps.fit(source, (625, 625), method=Image.Resampling.LANCZOS)
            self.mask = Image.new("L", (570, 560))
            ImageDraw.Draw(self.mask).rounded_rectangle((0, 0, 569, 559), radius=36, fill=255)
            self.picture_x = 65 if self.reverse else 655
            ImageDraw.Draw(self.base).rounded_rectangle(
                (self.picture_x + 10, 61, self.picture_x + 579, 620), radius=36, fill=self.c.blue
            )

    def camera(self, frame, n):
        p = n / max(self.duration - 1, 1)
        w, h = self.mask.size
        x = round((self.picture.width - w) * (0.15 + 0.7 * p))
        y = round((self.picture.height - h) * (0.25 + 0.5 * p))
        view = self.picture.crop((x, y, x + w, y + h))
        if self.cut and n >= self.cut:
            second = self.next_picture.crop((x, y, x + w, y + h))
            edge = round(w * ease((n - self.cut + 1) / 10))
            view.paste(second.crop((0, 0, edge, h)), (0, 0))
            if edge < w:
                ImageDraw.Draw(view).line((edge, 0, edge, h), width=7, fill=self.c.yellow)
        frame.paste(view, (self.picture_x, 51 if self.layout == "story" else 0), self.mask)

    def story(self, frame, n):
        is_cover = self.layout == "cover"
        if is_cover:
            start, phrase = 0, self.heading
        else:
            start, phrase = next((beat for beat in reversed(self.beats) if beat[0] <= n), self.beats[0])
        p = ease((n - start + 2) / 10)
        x = self.text_x
        width = self.text_width
        size = (66 if len(phrase) > 14 else 74) if is_cover else 57
        glyphs = lettering(self.face, phrase, size, width, 3, self.ink)
        top = 325 - glyphs.height // 2 + round(23 * (1 - p))
        frame.paste(glyphs, (x, top), glyphs)
        draw = ImageDraw.Draw(frame)
        y = top + glyphs.height + 31
        sweep = ease((n - start + 1) / 15)
        span = round(min(258, glyphs.width) * sweep)
        draw.line((x, y, x + span, y), fill=self.c.yellow if is_cover else self.c.orange, width=10)
        if is_cover:
            # A short drawn arrow leads from the question to its illustrated setting.
            total = ease((n - 4) / 14)
            if total:
                curve = [
                    (x + 287 + round(175 * t / 50), 540 - round(44 * sin(t / 50 * pi * 0.78)))
                    for t in range(round(50 * total) + 1)
                ]
                draw.line(curve, fill=self.c.yellow, width=6, joint="curve")
                if total == 1:
                    tip_x, tip_y = curve[-1]
                    draw.line(
                        [(tip_x - 27, tip_y + 5), (tip_x, tip_y), (tip_x - 9, tip_y - 25)],
                        fill=self.c.yellow,
                        width=6,
                    )
        if not is_cover and len(self.beats) > 1:
            for i, (at, _) in enumerate(self.beats):
                r = x + 34 * i
                if r > x + width - 27:
                    break
                draw.rounded_rectangle((r, 563, r + 24, 570), 3, fill=self.c.blue if at <= n else "#d8d4c9")

    def evidence(self, frame, event, age):
        fields = visible_fields(self.scene, event)
        dark = self.layout == "answer"
        count = len(self.scene["fields"])
        draw = ImageDraw.Draw(frame)
        start = max(0, len(fields) - 4)
        for j in range(min(4, count)):
            k = j + start
            y = 245 + j * 88
            if k >= len(fields):
                # Basic structure appears first. No future label or value is painted.
                color = "#5071cb" if dark else "#e2ddce"
                draw.ellipse((70, y + 15, 100, y + 45), outline=color, width=3)
                draw.rounded_rectangle((122, y + 24, 352 + j % 2 * 75, y + 35), radius=5, fill=color)
                continue
            field = fields[k]
            selected = k == len(fields) - 1 and event["kind"] != "think"
            p = ease((age + 2) / 9) if selected else 1
            dx = round(16 * (1 - p))
            if selected:
                right = 601 if dark else 55 + round(546 * p)
                draw.rounded_rectangle(
                    (55, y - 5, right, y + 68), 14, fill=self.c.yellow if dark else "#ffdc87"
                )
            color = self.c.ink if selected and dark else self.ink
            mark = (
                self.c.orange if field.get("missing") else (self.c.ink if selected and dark else self.accent)
            )
            draw.ellipse((67, y + 11, 105, y + 49), fill=mark)
            if field.get("missing"):
                draw.line((77, y + 30, 95, y + 30), fill=self.c.paper, width=4)
            elif self.layout in ("answer", "close"):
                check(draw, 86, y + 30, p, self.c.paper if mark != self.c.yellow else self.c.ink, 0.78)
            else:
                label(frame, self.face, str(k + 1), 86, y + 19, 22, 32, self.c.paper, center=True)
            caption = field["label"]
            if len(caption) > 5 or re.search("只说|又写|记录|还写|后面|因为|写清|答案", caption):
                caption = ""
            if field.get("missing"):
                caption = "缺少"
            if self.layout == "answer" and k == 0:
                caption = "选 " + self.scene["answer_option"] if self.scene.get("answer_option") else "选择"
            if len(field["value"]) > 8 and not field.get("missing") and not caption.startswith("选 "):
                caption = ""
            if caption:
                label(frame, self.face, caption, 120, y + 17, 25, 138, color)
            left = 266 if caption else 122
            value = field["value"]
            text = lettering(
                self.face,
                value,
                28 if len(value) > 18 else 36,
                578 - left,
                2 if len(value) > 18 else 1,
                color,
            )
            frame.paste(text, (left + dx, y + 30 - text.height // 2), text)
        if len(fields) == 1 and count == 1 and self.layout == "answer":
            # Keep the answer visible while its spoken explanation advances below it.
            beats = [b for b in self.beats[1:] if b[0] <= age + event["frame"]]
            if beats:
                label(frame, self.face, beats[-1][1], 68, 383, 37, 520, self.c.paper, 3)
        if not fields:
            # Progress along the blank rule until the first spoken field arrives.
            first = next((e["frame"] for e in self.scene["events"] if e["kind"] in ("field", "reveal")), 0)
            width = round(316 * min(1, (age + 1) / max(1, first)))
            draw.line((122, 275, 122 + width, 275), fill=self.accent, width=4)

    def prepare_choices(self, art):
        self.base.paste(self.c.ink, (0, 0, *SIZE))
        badge = circle(art, 132)
        self.base.paste(badge, (1072, 51), badge)
        tag = "随堂练习" if self.layout == "quiz" else "对照观察"
        label(self.base, self.face, tag, 76, 66, 29, 340, self.c.yellow)
        label(self.base, self.face, self.heading, 73, 118, 48, 960, self.c.paper, 2)

    def choices(self, frame, event, age):
        fields = visible_fields(self.scene, event)
        draw = ImageDraw.Draw(frame)
        count = len(self.scene["fields"])
        slots = min(count, 6)
        rows = (slots + 1) // 2
        height = (275 // rows) - 16
        pair = list(enumerate(fields))[-slots:]
        for j in range(slots):
            x = 72 + 581 * (j % 2)
            top = 254 + (height + 16) * (j // 2)
            draw.rounded_rectangle((x, top, x + 552, top + height), 24, outline="#4a5c86", width=3)
            if j >= len(pair):
                label(
                    frame,
                    self.face,
                    "?",
                    x + 276,
                    top + height // 2 - (38 if rows == 1 else 20),
                    66 if rows == 1 else 36,
                    130,
                    "#7e8eb0",
                    center=True,
                )
                continue
            k, field = pair[j]
            p = ease((age + 2) / 10) if k == event.get("active") else 1
            y = top + round((33 if rows == 1 else 12) * (1 - p))
            fill = self.c.paper
            draw.rounded_rectangle((x, y, x + 552, y + height), 24, fill=fill)
            if rows > 1:
                label(
                    frame,
                    self.face,
                    chr(65 + k) if k < 26 else str(k + 1),
                    x + 40,
                    y + height // 2 - 17,
                    35,
                    65,
                    self.c.blue,
                    center=True,
                )
                text = lettering(self.face, field["value"], 35 if rows == 2 else 28, 444, 2, self.c.ink)
                frame.paste(text, (x + 80, y + (height - text.height) // 2), text)
                continue
            draw.rounded_rectangle((x + 28, y + 27, x + 94, y + 88), 12, fill=self.c.blue)
            label(
                frame,
                self.face,
                chr(65 + k) if k < 26 else str(k + 1),
                x + 61,
                y + 39,
                35,
                61,
                self.c.paper,
                center=True,
            )
            if self.layout == "compare" and field["label"] and len(field["label"]) <= 4:
                label(frame, self.face, field["label"], x + 117, y + 44, 29, 384, self.c.blue)
            label(frame, self.face, field["value"], x + 31, y + 115, 42, 486, self.c.ink, 2)
            for row in (x, x + 552):
                draw.ellipse((row - 11, y + 88, row + 11, y + 110), fill=self.c.ink)
        if self.layout == "compare" and len(pair) == 2:
            # Draw attention to exactly the characters that differ between the two values.
            first, second = [field["value"] for _, field in pair]
            if len(first) == len(second) and len(first) <= 10:
                pen = font(self.face, 42)
                for idx, (left, right) in enumerate(zip(first, second)):
                    if left == right:
                        continue
                    for j, value in enumerate((first, second)):
                        x = 103 + 581 * j + round(pen.getlength(value[:idx]))
                        length = round(pen.getlength(value[idx]) * ease((age - 7) / 10))
                        if length:
                            draw.line((x, 429, x + length, 429), fill=self.c.orange, width=7)
        if self.layout == "quiz":
            fraction = 1 - age / event["frames"] if event["kind"] == "think" else 1
            draw.arc((1066, 45, 1210, 189), -90, -90 + round(360 * fraction), fill=self.c.yellow, width=7)
        if event["kind"] == "think":
            remaining = (event["frames"] - age) / FPS
            label(frame, self.face, f"思考  {ceil(remaining)} 秒", 72, 554, 29, 250, self.c.paper)
            draw.rounded_rectangle((285, 564, 1206, 575), 5, fill="#53617e")
            right = 285 + round(921 * remaining * FPS / event["frames"])
            draw.rounded_rectangle((285, 564, right, 575), 5, fill=self.c.yellow)

    def prepare_transfer(self, arts):
        label(self.base, self.face, "交接", 640, 65, 55, 950, self.c.blue, center=True)
        draw = ImageDraw.Draw(self.base)
        for i, x in enumerate((235, 1045)):
            portrait = circle(arts[i], 306)
            draw.ellipse((x - 145, 201, x + 161, 507), fill=self.c.ink)
            self.base.paste(portrait, (x - 153, 191), portrait)
            label(self.base, self.face, ("交出", "接手")[i], x, 539, 36, 270, self.c.ink, center=True)
        for i in range(0, 40, 2):
            draw.line((route_point(i / 40), route_point((i + 1) / 40)), fill="#8d9bbe", width=5)
        file = Image.new("RGBA", (176, 144))
        d = ImageDraw.Draw(file)
        d.rounded_rectangle((6, 18, 165, 133), 10, fill=self.c.ink)
        d.rounded_rectangle((4, 11, 78, 59), 8, fill=self.c.orange, outline=self.c.ink, width=4)
        d.rounded_rectangle((4, 23, 163, 121), 9, fill=self.c.orange, outline=self.c.ink, width=4)
        d.rectangle((18, 6, 148, 108), fill="white", outline=self.c.ink, width=3)
        for i in (21, 31, 41):
            d.line((31, i, 123, i), fill="#7e94c7", width=3)
        d.rounded_rectangle((1, 46, 166, 127), 10, fill=self.c.orange, outline=self.c.ink, width=4)
        d.rectangle((24, 65, 88, 88), fill=self.c.paper)
        self.file = file

    def transfer(self, frame, n):
        cues = self.scene["cues"]
        start = min(cues[0]["end"], self.scene["seconds"] * 0.3) * FPS
        end = min(cues[-1]["start"] * FPS, self.duration * 0.81) if len(cues) > 2 else self.duration * 0.77
        p = ease((n - start) / max(10, end - start))
        x, y = route_point(p)
        draw = ImageDraw.Draw(frame)
        if p > 0:
            draw.line([route_point(p * i / 50) for i in range(51)], fill=self.c.blue, width=6)
        icon = self.file.rotate(12 * cos(pi * p), resample=Image.Resampling.BICUBIC, expand=True)
        frame.paste(icon, (x - icon.width // 2, y - icon.height // 2), icon)
        if len(self.beats) > 1:
            phrase = next((beat[1] for beat in reversed(self.beats) if beat[0] <= n), self.beats[0][1])
            label(frame, self.face, phrase, 640, 498, 33, 473, self.c.ink, 2, center=True)
        if p >= 1:
            draw.ellipse((874, 320, 950, 396), fill=self.c.blue)
            check(draw, 912, 358, ease((n - end) / 10), self.c.paper, 1.5)

    def prepare_shelf(self, art):
        self.base.paste(ImageOps.fit(art, (552, 720), method=Image.Resampling.LANCZOS), (728, 0))
        label(self.base, self.face, "物料上架", 70, 77, 55, 525)
        draw = ImageDraw.Draw(self.base)
        for x in (402, 653):
            draw.rectangle((x, 190, x + 14, 551), fill=self.c.ink)
        for y in (221, 373, 530):
            draw.rectangle((395, y, 673, y + 16), fill=self.c.ink)
        draw.rounded_rectangle((72, 525, 326, 549), 8, fill=self.c.ink)
        for x in (422, 538):
            draw.rectangle((x, 428, x + 103, 529), fill=self.c.orange)
            draw.rectangle((x + 40, 428, x + 60, 461), fill=self.c.yellow)

    def shelve(self, frame, n):
        cue = next((c for c in self.scene["cues"] if re.search("放|上架", c["text"])), None)
        start = min(self.duration * 0.55, cue["start"] * FPS) if cue else 0
        p = (n - start) / max(1, (self.duration - start) * 0.8)
        x = 100 + round(340 * ease((p - 0.3) / 0.6))
        y = 409 - round(178 * ease(p / 0.38)) + round(26 * ease((p - 0.88) / 0.12))
        draw = ImageDraw.Draw(frame)
        for a in range(12):
            cx = 230 + a * 24
            cy = 466 - round(146 * ease(a / 9))
            draw.ellipse((cx - 4, cy - 4, cx + 4, cy + 4), fill="#92a7d2")
        draw.rounded_rectangle((x, y, x + 190, y + 115), 6, fill=self.c.blue, outline=self.c.ink, width=4)
        draw.rectangle((x - 5, y, x + 195, y + 18), fill="#4477f6", outline=self.c.ink, width=3)
        draw.rounded_rectangle((x + 64, y + 30, x + 126, y + 48), 7, fill=self.c.ink)
        if n < start:
            label(frame, self.face, "核对", 197, 345, 30, 180, self.c.blue, center=True)
        if p >= 1:
            check(draw, x + 95, y + 80, ease((p - 1) * 8), self.c.paper, 1.15)

    def sequence(self, frame, n):
        plan = self.scene["direction"]
        steps, k = plan["steps"], plan["current"]
        d = ImageDraw.Draw(frame)
        phase = ease((n + 1) / min(16, self.duration))
        label(frame, self.face, f"第 {k} 步  /  共 {len(steps)} 步", 80, 63, 32, 740, self.c.yellow)
        width = 760 if plan["art"] else 1110
        label(frame, self.face, steps[k - 1], 74, 159 + round(25 * (1 - phase)), 84, width, self.c.paper, 2)
        line = next((v for start, v in reversed(self.beats) if start <= n), "")
        if line and steps[k - 1] not in line and not re.match(r"^第.{1,2}步", line):
            label(frame, self.face, line, 81, 363, 38, width, "#a4c8ff")
        span = 1030 / (len(steps) - 1)
        y = 485
        d.line((120, y, 1150, y), fill="#52608a", width=6)
        d.line((120, y, 120 + span * max(0, k - 2 + phase), y), fill=self.c.yellow, width=7)
        for j, name in enumerate(steps):
            x = round(120 + span * j)
            active = j == k - 1
            r = 24 + round(12 * phase) if active else 24
            color = self.c.yellow if j < k else "#52608a"
            d.ellipse((x - r, y - r, x + r, y + r), fill=color)
            if j < k - 1:
                check(d, x, y, 1, self.c.ink)
            else:
                label(
                    frame,
                    self.face,
                    str(j + 1),
                    x,
                    y - 13,
                    32,
                    60,
                    self.c.ink if active else self.c.paper,
                    center=True,
                )
            # Unspoken step names stay hidden.
            if j < k - 1 and len(name) <= 6:
                label(frame, self.face, name, x, 548, 29, min(209, int(span) - 12), color, center=True)

    def solution(self, frame, n):
        letter = self.scene["answer_option"]
        options = self.scene["answer_choices"]
        d = ImageDraw.Draw(frame)
        start, line = next((b for b in reversed(self.beats) if b[0] <= n), self.beats[0])
        label(frame, self.face, "选 " + letter, 74, 152, 72, 470, self.c.paper)
        if not line.startswith(("答案", "正确答案")):
            label(
                frame,
                self.face,
                line,
                78,
                289 + round(15 * (1 - ease((n - start) / 8))),
                43,
                412,
                self.c.yellow,
                3,
            )
        height = min(143, 503 // len(options))
        for i, value in enumerate(options):
            y = 64 + i * height
            selected = chr(65 + i) == letter
            fill = self.c.yellow if selected else "#263766"
            d.rounded_rectangle((514, y, 1210, y + height - 12), 20, fill=fill)
            mid = y + (height - 12) // 2
            color = self.c.ink if selected else self.c.paper
            if selected:
                check(d, 555, mid, ease((n + 2) / 11), self.c.ink, 1.2)
            else:
                label(frame, self.face, chr(65 + i), 555, mid - 13, 31, 55, self.c.paper, center=True)
            img = lettering(self.face, value, 36, 587, 2 if height >= 85 else 1, color)
            frame.paste(img, (595, mid - img.height // 2), img)

    def render(self, n, event):
        if self.editorial:
            return self.editorial.render(n)
        if self.scene["direction"].get("diagram"):
            return self.teaching.render(n, event)
        frame = self.base.copy()
        age = n - event["frame"]
        if self.scene["direction"].get("prop"):
            from .vignettes import desk

            desk(frame, self.scene["direction"]["prop"], self.reverse, n, self.duration)
        elif self.picture is not None:
            self.camera(frame, n)
        if self.layout == "sequence":
            self.sequence(frame, n)
        elif self.layout == "solution":
            self.solution(frame, n)
        elif self.layout == "transfer":
            self.transfer(frame, n)
        elif self.layout == "shelve":
            self.shelve(frame, n)
        elif self.layout in ("quiz", "compare"):
            if self.scene["fields"]:
                self.choices(frame, event, age)
            else:
                label(
                    frame,
                    self.face,
                    self.scene["voice"],
                    75,
                    289,
                    44,
                    1110,
                    self.c.paper,
                    3,
                )
                if event["kind"] == "think":
                    width = round(1080 * (1 - age / event["frames"]))
                    ImageDraw.Draw(frame).line((75, 551, 75 + width, 551), fill=self.c.yellow, width=10)
        elif self.layout in ("evidence", "close", "answer") and self.scene["fields"]:
            self.evidence(frame, event, age)
        else:
            self.story(frame, n)
        return frame


def full_frame(root, scene, face, pictures, target, poster):
    """Keep the entire model output visible, with a small, persistent disclosure."""
    opening = scene.get("role") == "开场问题"
    tag = Image.new("RGBA", (900, 190) if opening else (173, 56))
    draw = ImageDraw.Draw(tag)
    draw.rounded_rectangle((0, 0, 172, 55), 12, fill=INK)
    draw.ellipse((16, 22, 28, 34), fill=YELLOW)
    label(tag, bold_face(face), "情境示意", 43, 12, 27, 120, PAPER)
    if opening:
        line = lettering(bold_face(face), scene["voice"], 42, 840, 2, PAPER)
        draw.rounded_rectangle((0, 64, line.width + 40, 92 + line.height), 12, fill=INK)
        tag.paste(line, (20, 78), line)
    badge = scene["id"] + "-badge.png"
    tag.save(root / badge)
    count = scene["frames"]
    if pictures:
        # Slow reveal from a slight crop to the full frame. Pad any unexpected aspect ratio.
        image = ImageOps.pad(pictures[0].convert("RGB"), (2560, 1440), color=INK)
        file = scene["id"] + "-wide.png"
        image.save(root / file)
        source = ["-i", file]
        effect = (
            f"zoompan=z='1+0.05*pow(1-on/{max(count - 1, 1)},2)':"
            f"x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d={count}:s=1280x720:fps={FPS}"
        )
    else:
        source = ["-i", scene["motion_asset"]]
        start = scene["motion_source_frame"]
        effect = (
            f"fps={FPS},trim=start_frame={start}:end_frame={start + scene['motion_frames']},"
            "setpts=PTS-STARTPTS,scale=1280:720:force_original_aspect_ratio=decrease,"
            f"pad=1280:720:(ow-iw)/2:(oh-ih)/2:color={INK},setsar=1"
        )
    # The base clock outlives the source clip. Repeat its last frame to the measured speech boundary.
    finish = ""
    if (
        not pictures
        and scene.get("media_plan", {}).get("seed_prompt")
        and count > scene["motion_frames"] + FPS
    ):
        # Keep the motion itself at its recorded rate. Look more closely at the result
        # during a long explanation, without repeating the demonstrated action.
        end = scene["motion_frames"]
        finish = (
            f",scale=2560:1440,zoompan=z='1+0.06*max(0,on-{end})/{count - end}'"
            f":x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=1:s=1280x720:fps={FPS}"
        )
    graph = (
        f"color=c={INK}:s=1280x720:r={FPS}[base];[0:v]{effect}[wide];"
        f"[base][wide]overlay=0:0:repeatlast=1{finish}[held];[held][1:v]overlay=36:32:repeatlast=1[shot]"
    )
    command(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            *source,
            "-i",
            badge,
            "-filter_complex_threads",
            "1",
            "-filter_complex",
            graph,
            "-map",
            "[shot]",
            "-frames:v",
            str(count),
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            str(target),
        ],
        root,
    )
    command(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-ss",
            str((count // 2) / FPS),
            "-i",
            str(target),
            "-frames:v",
            "1",
            "-vf",
            "scale=480:270,format=yuvj420p",
            "-q:v",
            "2",
            str(poster),
        ],
        root,
    )


def animate(root, scene, title, face, pictures, target, poster):
    if scene.get("course_mode") == "simple":
        from .sketch import Whiteboard
        return encode_animation(root, scene, target, poster, Whiteboard(scene, face), scene["frames"] - 1)
    if scene["direction"]["layout"] in ("clip", "establish"):
        return full_frame(root, scene, face, pictures, target, poster)
    shot = IllustratedShot(scene, title, face, pictures)
    # Capture a useful state even on a cache hit, without allocating a full shot buffer.
    preview_at = min(scene["frames"] - 1, round(scene["frames"] * 0.56))
    if scene["fields"]:
        preview_at = min(scene["frames"] - 1, scene["events"][-1]["frame"] + 10)
    if scene["direction"].get("diagram"):
        preview_at = max(0, scene["frames"] - 5)
    return encode_animation(root, scene, target, poster, shot, preview_at)


def encode_animation(root, scene, target, poster, shot, preview_at):
    args = [
        executable("ffmpeg"),
        "-v",
        "error",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        "1280x720",
        "-framerate",
        str(FPS),
        "-i",
        "pipe:0",
        "-an",
        "-c:v",
        "libx264",
        "-threads",
        "3",
        "-preset",
        "veryfast",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        str(target),
    ]
    with (
        tempfile.TemporaryFile() as errors,
        subprocess.Popen(args, stdin=subprocess.PIPE, stderr=errors, cwd=root) as proc,
    ):
        try:
            for event in scene["events"]:
                for n in range(event["frame"], event["frame"] + event["frames"]):
                    frame = shot.render(n, event)
                    if n == preview_at:
                        frame.resize((480, 270), Image.Resampling.LANCZOS).save(poster, quality=90)
                    proc.stdin.write(frame.tobytes())
        except BrokenPipeError:
            pass
        finally:
            proc.stdin.close()
        if proc.wait():
            errors.seek(0)
            raise RuntimeError("动画编码失败 " + errors.read().decode(errors="replace")[-300:])
