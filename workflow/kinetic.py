"""Animation primitives keyed to the measured anchors of a TeachingShot."""

from math import pi, sin, cos

from .diagrams import centered, icon, arrow
from .motion import ease


class Kinetic:
    def __init__(self, shot):
        self.s = shot
        self.c = shot.c
        self.items = shot.parts
        self.starts = shot.at
        self.show = getattr(
            self,
            shot.kind
            if shot.kind in ("timeline", "tree", "bars", "route", "loop", "dialogue", "outline", "detail")
            else "chain",
        )

    def paint(self, im, d, n, event):
        self.im = im
        self.d = d
        self.n = n
        self.active = max((i for i, f in enumerate(self.starts) if f <= n), default=-1)
        self.show()

    def phase(self, i, frames=None):
        return ease((self.n - self.starts[i] + 1) / (frames or self.c.enter))

    def text(self, value, x, y, sz, w, col, rows=1):
        centered(self.im, self.s.face, value, x, y, sz, w, col, rows)

    def node(self, x, y, r, fill, border=None):
        self.d.ellipse((x - r, y - r, x + r, y + r), fill=fill, outline=border, width=4)

    def tile(self, x, y, w, h, fill):
        self.d.rounded_rectangle((x - w // 2, y - h // 2, x + w // 2, y + h // 2), self.c.radius, fill)

    def rail(self, labels, focus, overview):
        """Positions stay fixed across a cut. Only already spoken headings may reappear."""
        c, d = self.c, self.d
        dx = 1120 / len(labels)
        for i, name in enumerate(labels):
            x = round(80 + (i + 0.5) * dx)
            if i and self.s.plan["ordered"]:
                d.line((round(x - dx) + 34, 205, x - 34, 205), c.edge, width=4)
                if i <= focus:
                    arrow(d, round(x - dx) + 34, 205, x - 40, self.phase(i) if overview else 1, c.mint)
            if overview and i > focus:
                self.node(x, 205, 10, c.panel, c.edge)
                continue
            p = self.phase(i, 10) if overview else 1
            active = i == focus
            self.node(x, 205, round(19 + 11 * p), c.yellow if active else c.panel)
            self.text(f"{i + 1:02}", x, 205, 25, 51, c.ink if active else c.muted)
            self.text(name, x, 287 + round(9 * (1 - p)), 36, int(dx) - 14, c.yellow if active else c.paper, 2)

    def outline(self):
        c = self.c
        labels = [item["value"] for item in self.items]
        self.rail(labels, self.active, True)
        if self.active < 0:
            self.text(self.s.plan["subject"], 640, 422, 58, 1060, c.paper)
            return
        dx = 1120 / len(labels)
        for i in range(self.active + 1):
            x = round(80 + (i + 0.5) * dx)
            p = self.phase(i)
            self.d.line((x, 349, x, 349 + round(51 * p)), c.edge, width=3)
            y = 444 + round(24 * (1 - p))
            self.node(x, y, 58, c.yellow if self.active == i else c.panel)
            icon(self.d, x, y, labels[i], c.ink if self.active == i else c.mint, p)

    def detail(self):
        c, plan = self.c, self.s.plan
        index = plan["current"]
        labels = plan["labels"]
        self.rail(labels, index, False)
        start = 80 + (index + 0.5) * 1120 / len(labels)
        self.d.line((start, 350, start, 389), c.yellow, width=5)
        # Move the same symbol from the rail into its explanation, without repeating the heading.
        progress = ease((self.n + 1) / min(12, max(1, self.starts[0])))
        x = round(start + (182 - start) * progress)
        self.tile(640, 463, 1116, 167, c.panel)
        self.node(x, 463, 55, c.yellow)
        icon(self.d, x, 463, labels[index], c.ink, progress)
        if self.active < 0:
            return
        words = "，".join(it["value"] for it in self.items[: self.active + 1])
        self.text(words, 694, 463 + round(8 * (1 - self.phase(self.active, 8))), 45, 862, c.paper, 2)

    def timeline(self):
        c, d = self.c, self.d
        xs = [round(188 + 904 * i / (len(self.items) - 1)) for i in range(len(self.items))]
        d.line((93, 311, 1187, 311), fill=c.edge, width=5)
        for i, (x, item) in enumerate(zip(xs, self.items)):
            if i > self.active:
                self.node(x, 311, 10, c.ink, c.edge)
                continue
            p = self.phase(i)
            if i:
                prev = xs[i - 1]
                d.line((prev, 311, round(prev + (x - prev) * p), 311), fill=c.mint, width=6)
            active = i == self.active
            self.node(x, 311, round(11 + 9 * p), c.yellow if active else c.mint, c.ink)
            self.node(x, 311, 5, c.ink)
            y = 225 - round(18 * (1 - p))
            self.text(item["label"], x, y, 44, 264, c.yellow if active else c.paper)
            self.tile(x, 433, 264, 128, c.panel)
            self.text(item["value"], x, 433 + round(12 * (1 - p)), 37, 242, c.paper, 2)
        self.text("按发生顺序排列", 637, 548, 24, 770, c.muted)

    def bars(self):
        c, d = self.c, self.d
        h = 372 // len(self.items)
        top = 162
        d.line((344, 145, 344, 540), c.slate, width=3)
        cap = max(float(it["value"]) for it in self.items)
        for i, item in enumerate(self.items):
            y = top + round((i + 0.5) * h)
            d.line((347, y, 975, y), fill="#d8dfdc", width=2)
            if i > self.active:
                continue
            p = self.phase(i)
            self.text(item["label"], 198, y, 35, 245, c.ink, 2)
            w = round(620 * float(item["value"]) / cap * p)
            if float(item["value"]) == 0:
                # Animate a marker at the origin. A minimum bar length would invent a quantity.
                self.node(344, y, 9 + round(17 * (1 - p)), c.paper, c.blue)
            if w:
                d.rounded_rectangle(
                    (347, y - 22, 347 + w, y + 22),
                    min(c.radius, w // 2, 20),
                    fill=c.blue,
                )
                if i == self.active:
                    d.rectangle((max(347, 342 + w), y - 22, 347 + w, y + 22), fill=c.orange)
            self.text(item["value"] + self.s.plan["unit"], 1094, y, 39, 228, c.blue)
        self.text("0", 344, 562, 22, 45, c.slate)

    def tree(self):
        c, d = self.c, self.d
        col = round(1140 / len(self.items))
        self.tile(640, 198, 544, 96, c.ink)
        self.text(self.s.plan["subject"], 640, 198, 40, 497, c.paper)
        d.line((640, 247, 640, 298), c.slate, 4)
        self.node(640, 298, 8, c.orange)
        for i, t in enumerate(self.items):
            x = round(640 + col * (i - (len(self.items) - 1) / 2))
            if i > self.active:
                self.node(x, 379, 7, c.slate)
                continue
            p = self.phase(i)
            d.line((640, 298, round(640 + (x - 640) * min(1, p * 2)), 298), c.blue, width=4)
            if p > 0.45:
                d.line((x, 298, x, round(298 + 65 * (p - 0.45) / 0.55)), c.blue, width=4)
            y = 388 + round(24 * (1 - p))
            self.node(x, y, 48, c.yellow if i == self.active else c.blue)
            icon(d, x, y, t["value"], c.ink if i == self.active else c.paper, p)
            self.text(t["value"], x, 506, 38, col - 18, c.ink, 2)

    def route(self):
        c, d = self.c, self.d
        # Schematic route, never a generated map or distance estimate.
        points = [(176, 393), (630, 263), (1090, 393)]
        self.text("路线示意", 183, 165, 26, 223, c.muted)

        def xy(i, t):
            x, y = points[i - 1]
            u, v = points[i]
            return round(x + (u - x) * t), round(y + (v - y) * t - 56 * sin(pi * t))

        marker = None
        for i, (x, y) in enumerate(points):
            if i > self.active:
                continue
            p = self.phase(i, 16)
            if i:
                points_done = [xy(i, j / 80) for j in range(round(80 * p) + 1)]
                if len(points_done) > 1:
                    d.line(points_done, fill=c.edge, width=22, joint="curve")
                    d.line(points_done, fill=c.mint, width=6, joint="curve")
                marker = xy(i, p)
            else:
                marker = (x, y)
            self.node(x, y, 17, c.mint, c.ink)
            self.text(self.items[i]["label"], x, y + 56, 28, 164, c.muted)
            self.text(self.items[i]["value"], x, y + 119, 39, 303, c.paper, 2)
        if marker:
            x, y = marker
            self.node(x, y - 37, 26, c.yellow)
            d.polygon([(x - 22, y - 23), (x + 22, y - 23), (x, y + 6)], fill=c.yellow)
            self.node(x, y - 37, 9, c.ink)

    def loop(self):
        c, d = self.c, self.d
        cx, cy, r = 644, 355, 158
        box = (cx - r, cy - r, cx + r, cy + r)
        d.ellipse(box, outline=c.edge, width=7)
        positions = [(640, 199), (986, 447), (294, 447)]
        active = self.active % 3
        if self.active >= 0:
            self.text(
                "返回起点" if self.active == 3 else f"0{active + 1}",
                cx,
                cy,
                46,
                215,
                c.yellow,
            )
        for i in range(min(3, self.active) + 1):
            if i:
                start = -90 + 120 * (i - 1)
                angle = start + 120 * self.phase(i, 16)
                d.arc(box, start, angle, c.mint, width=10)
                a = pi * angle / 180
                self.node(round(cx + r * cos(a)), round(cy + r * sin(a)), 11, c.yellow)
        for i, (x, y) in enumerate(positions):
            if i > self.active:
                continue
            self.tile(x, y, 332, 96, c.yellow if active == i else c.panel)
            self.text(
                self.items[i]["value"],
                x,
                y,
                36,
                305,
                c.ink if active == i else c.paper,
                2,
            )

    def chain(self):
        c, d = self.c, self.d
        total = len(self.items)
        for i, item in enumerate(self.items):
            if i > self.active:
                continue
            x = round(640 + (i - (total - 1) * 0.5) * 411)
            y = round(328 + (i - (total - 1) * 0.5) * 75)
            p = self.phase(i)
            if i:
                d.line((x - 255, y - 75, x - 218, y - 75, x - 218, y), c.blue, 5)
                arrow(d, x - 219, y, x - 171, p, c.blue)
            y += round(20 * (1 - p))
            self.tile(x, y, 313, 192, c.ink if self.active != i else c.yellow)
            self.text(
                item["label"] or f"0{i + 1}",
                x,
                y - 56,
                26,
                215,
                c.muted if self.active != i else c.ink,
            )
            self.text(
                item["value"],
                x,
                y + 25,
                35,
                277,
                c.paper if self.active != i else c.ink,
                3,
            )

    def dialogue(self):
        c, d = self.c, self.d
        for i, t in enumerate(self.items):
            if i > self.active + 1 or (i and self.active < 1):
                continue
            x = 184 if not i else 1096
            y = 235 + i * 215
            p = self.phase(i)
            self.node(x, y - 14, 58, c.yellow if i == self.active else c.mint)
            self.node(x, y - 31, 16, c.ink)
            d.pieslice((x - 33, y - 10, x + 33, y + 45), 180, 360, c.ink)
            self.text(t["label"], x, y + 72, 29, 211, c.paper)
            if i > self.active:
                continue
            msg = (698 if not i else 582) + round((1 - p) * (28 if i else -28))
            self.tile(msg, y, 790, 150, c.paper if not i else c.yellow)
            tail = msg + 395 * (1 if i else -1)
            d.polygon(
                [(tail, y - 22), (tail, y + 22), (tail + (28 if i else -28), y)],
                fill=c.paper if not i else c.yellow,
            )
            self.text(t["value"], msg, y, 40, 732, c.ink, 2)
