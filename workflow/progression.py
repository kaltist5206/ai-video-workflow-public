"""Turn consecutive typography shots into a persistent, spoken evidence board."""
import re
from PIL import Image, ImageDraw
from .authoring import FACT
from .media import FPS
from .sketch import SYMBOLS, icon

INK, TEAL, MINT, ORANGE = "#113B42", "#076860", "#D3EFE3", "#FFBA6D"


def eligible(s):
    d = s.get("direction", {})
    return (d.get("layout") == "story" and d.get("framing") == "重点提取"
            and d.get("selection") == "auto" and not d.get("prop") and not d.get("diagram")
            and not s.get("directing", {}).get("locked")
            and s.get("unit_kind") in ("demo", "explain", "contrast")
            and not any(s.get(k) for k in ("assets", "fields", "comparison", "check", "motion_asset", "generated_asset"))
            and s.get("media_plan", {}).get("kind") == "card")


def arrange(draft, units):
    scenes = draft["scenes"]
    director = draft["director_plan"]
    lesson = director.get("lesson", {})
    # Respect existing multi-shot pages, manual choices, paid plans and assessment boundaries.
    locked = {sid for p in lesson.get("pages", []) if len(p["scenes"]) > 1 for sid in p["scenes"]}
    boards = []
    start = 0
    while start < len(scenes):
        first = scenes[start]
        if not eligible(first) or first["id"] in locked:
            start += 1
            continue
        subject = units[first["step_id"] - 1]["subject"]
        end = start + 1
        while end < len(scenes):
            nxt = scenes[end]
            if (not eligible(nxt) or nxt["id"] in locked
                    or units[nxt["step_id"] - 1]["subject"] != subject):
                break
            end += 1
        if end - start >= 3:
            group = scenes[start:end]
            history = []
            for i, s in enumerate(group):
                u = units[s["step_id"] - 1]
                history.append(dict(title=u["title"], ref=s["ref"]))
                d = s["direction"]
                d.update(layout="progression", name="逐步核对", framing="同页推进", art=[],
                         sequence_board=dict(index=i, count=len(group), subject=subject or "逐步核对",
                                             history=history[-4:]))
                s["directing"].update(framing=d["framing"], reason="同页保留已讲内容，按当前口播呈现证据")
                s["media_plan"]["reason"] = "本地逐步核对图"
            boards.append(dict(scenes=[s["id"] for s in group], title=subject or "逐步核对"))
        start = end
    director["recomposed"] = boards
    if not boards:
        return
    by_id = {s["id"]: s for s in scenes}
    grouped = {sid: b for b in boards for sid in b["scenes"]}
    pages = []
    for page in lesson.get("pages", []):
        sid = page["scenes"][0]
        group = grouped.get(sid)
        if group and group["scenes"][0] != sid:
            continue
        entry = dict(page, **(group or {}))
        pages.append(entry)
        for k in entry["scenes"]:
            by_id[k]["directing"]["page"] = entry["id"]
    if pages:
        lesson.update(pages=pages, page_count=len(pages),
                      grouped_pages=sum(len(p["scenes"]) > 1 for p in pages))
    for row in draft.get("visual_plan", {}).get("scenes", []):
        if row.get("scene") in grouped:
            row.update(layout="逐步核对", art=[])


def phrases(cues):
    """Keep nearby source phrases on screen without repeating the subtitle verbatim."""
    entries = []
    for cue in cues:
        text = cue["text"].replace("\n", "").strip("。，、,；：？！?！ ")
        if not text:
            continue
        tokens = [m[0] for m in FACT.finditer(text)]
        quotes = re.findall("[“「]([^”」]{1,16})[”」]", text)
        focus = "   /   ".join(tokens or quotes)
        caption = re.sub("^(?:接着|然后|现在|最后|再|先|请)?(?:核对|对照|检查|看|查找|找到|找出)", "", text)
        caption = re.split("是不是|是否与|是否为", caption)[0] or text
        if focus:
            caption = text.split((tokens or quotes)[0])[0].strip("“「")
            caption = re.sub("(?:却是|标为|写着|应为|是|为|有|显示)$", "", caption) or "本项"
        sym = next((name for name, pattern in SYMBOLS if re.search(pattern, text)), "search")
        entries.append((round(cue["start"] * FPS), caption, focus, sym))
    return entries


class SequenceBoard:
    def __init__(self, scene, face):
        self.b = scene["direction"]["sequence_board"]
        self.face = face
        self.beats = phrases(scene["cues"])
        self.last = None
        self.base = Image.new("RGB", (1280, 720), "#F5F4EC")
        self.setup()

    def setup(self):
        from .motion import label
        b, base = self.b, self.base
        d = ImageDraw.Draw(base)
        label(base, self.face, b["subject"], 66, 46, 45, 940, INK)
        label(base, self.face, f"{b['index'] + 1:02}  /  {b['count']:02}", 1065, 58, 28, 156, TEAL)
        d.line((63, 121, 1212, 121), fill="#BCD0C8", width=2)
        d.rounded_rectangle((538, 157, 1212, 573), radius=28, fill="white")
        for j, item in enumerate(b["history"]):
            i = b["index"] + 1 - len(b["history"]) + j
            y = 160 + j * 103
            active = i == b["index"]
            if active:
                d.rounded_rectangle((58, y, 510, y + 92), 18, fill=TEAL)
            if j:
                d.line((106, y - 39, 106, y + 22), fill="#97BBAA", width=3)
            d.ellipse((82, y + 22, 130, y + 70), fill=ORANGE if active else MINT)
            label(base, self.face, str(i + 1), 106, y + 29, 24, 42, INK, center=True)
            label(base, self.face, item["title"], 152, y + 20, 28, 334,
                  "white" if active else INK, rows=2)
        label(base, self.face, "材料  /  " + b["history"][-1]["ref"], 575, 185, 23, 300, TEAL)

    def render(self, n):
        from .motion import label, ease
        count = sum(t <= n for t, *_ in self.beats)
        if not count:
            return self.base
        at, text, focus, symbol = self.beats[count - 1]
        key = count, min(n - at, 10)
        if key == self.last:
            return self.canvas
        p = ease((key[1] + 1) / 11)
        canvas = self.base.copy()
        d = ImageDraw.Draw(canvas)
        # Animate the evidence, keeping the left-hand context stable across cuts.
        values = [(v, phrase) for _, phrase, v, _ in self.beats[:count] if v][-2:]
        # A single number should not stay up through an unrelated explanation.
        if not focus and len(values) == 1 and count > 1 and not self.beats[count-2][2]:
            values = []
        if values:
            for i, (value, caption) in enumerate(values):
                x = 876 if len(values) == 1 else 731 + i * 293
                newest = i == len(values)-1
                y = 286 + (round(14*(1-p)) if newest and focus else 0)
                d.rounded_rectangle((x - 132, y, x + 132, y+110), 17,
                                    fill=ORANGE if newest else MINT)
                label(canvas, self.face, value, x, y+13, 52, 244, INK, rows=2, center=True)
                label(canvas, self.face, caption, x, 409, 27, 260, INK, rows=2, center=True)
        else:
            # The icon paths are defined on a 2x canvas.
            icon(d, symbol, 438, 159, .39 + p * .08, INK, "white", TEAL, MINT, ORANGE)
            recent = [t for _,t,_,_ in self.beats[:count] if len(t) <= 10][-3:]
            if len(text) <= 10 and len(recent) >= 2:
                for j, phrase in enumerate(recent):
                    x = 875 + (j - (len(recent)-1)/2) * 195
                    active = j == len(recent)-1
                    d.rounded_rectangle((x-92,423,x+92,514),12,fill=MINT if active else "#F1F4F2")
                    label(canvas,self.face,phrase,x,433,28,168,TEAL if active else INK,rows=2,center=True)
            else:
                label(canvas, self.face, text, 875, 427 + round((1 - p) * 14), 38, 580, INK, rows=2, center=True)
        d.rounded_rectangle((576, 540, 1171, 546), 3, fill=MINT)
        d.rounded_rectangle((576, 540, 576 + 595 * (count - 1 + p) / len(self.beats), 546), 3, fill=TEAL)
        self.canvas, self.last = canvas, key
        return canvas
