"""Draw one stable page across several independently voiced segments."""

from .diagrams import centered, icon
from .motion import ease, lettering


class LessonBoard:
    def __init__(self, shot, title):
        self.s = shot
        self.sheet = shot.plan["sheet"]
        self.c = shot.c
        self.title = self.sheet["heading"] or title
        self.total = self.sheet["total"]
        self.row = self.sheet["row"]
        self.gap = 426 / self.total
        self.labels = [p["value"] for p in shot.parts] if self.row == -1 else shot.plan["labels"]

    def words(self, im, text, x, y, width, size, ink, lines=1):
        layer = lettering(self.s.face, text, size, width, lines, ink)
        im.paste(layer, (x, round(y - layer.height / 2)), layer)

    def paint(self, im, d, n, event):
        c = self.c
        active = max((i for i, f in enumerate(self.s.at) if f <= n), default=-1)
        focus = active if self.row == -1 else self.row
        # Each state is a prefix of the lesson, never a look-ahead to later explanations.
        d.rounded_rectangle((66, 50, 74, 92), 4, c.yellow)
        self.words(im, self.title, 99, 71, 910, 40, c.paper)
        self.words(im, self.sheet["mode"], 1061, 72, 164, 27, c.mint)
        d.line((66, 119, 1214, 119), c.edge, width=2)
        history = self.sheet["history"]
        for i in range(self.total):
            y = round(145 + (i + 0.5) * self.gap)
            shown = i < len(self.labels) and (self.row != -1 or i <= active)
            selected = i == focus
            radius = round(min(22, self.gap / 6))
            top = y - round(self.gap / 2) + 5
            bottom = y + round(self.gap / 2) - 5
            if selected:
                d.rounded_rectangle((66, top, 1214, bottom), radius, c.paper)
            elif i in range(len(history)):
                d.rounded_rectangle((66, top, 1214, bottom), radius, c.panel)
            else:
                d.line((87, bottom, 1190, bottom), c.edge, width=2)
            if not shown:
                d.ellipse((112, y - 7, 126, y + 7), fill=c.edge)
                continue
            heading = self.labels[i]
            ink = c.ink if selected else (c.paper if i < len(history) else c.muted)
            if self.row == -1 and selected:
                p = ease((n - self.s.at[i] + 1) / 8)
            else:
                p = 1
            d.ellipse((87, y - 32, 151, y + 32), fill=c.yellow if selected else c.edge)
            centered(im, self.s.face, f"{i + 1:02}", 119, y, 28, 56, c.ink if selected else c.paper)
            self.words(im, heading, 173, y, 223, 37, ink, 2)
            if self.row == -1:
                if i == active:
                    d.line((446, y, 446 + round(576 * p), y), c.blue, width=4)
                icon(d, 1100, y, heading, c.blue if selected else c.muted, p)
                continue
            if i > focus:
                continue
            d.line((411, y - 28, 411, y + 28), c.edge, width=2)
            if i < self.row:
                value = history[i]
            elif active >= 0:
                value = "，".join(part["value"] for part in self.s.parts[: active + 1])
                y += round(5 * (1 - ease((n - self.s.at[active] + 1) / 8)))
            else:
                icon(d, 484, y, heading, c.blue, ease((n + 1) / 8))
                continue
            self.words(im, value, 445, y, 741, 38 if self.total < 4 else 35, ink, 2)
