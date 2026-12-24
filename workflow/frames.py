import io
import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps


def font_path():
    candidates = [
        os.getenv("FONT_PATH"),
        Path(__file__).resolve().parents[1] / "runtime" / "NotoSansSC-Regular.otf",
        "C:/Windows/Fonts/msyh.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    ]
    for value in candidates:
        if value and Path(value).is_file():
            ImageFont.truetype(str(value), 32)
            return str(value)
    raise ValueError("请设置 FONT_PATH 为可读取的中文字体路径。")


def lines(text, font, width):
    result, line = [], ""
    for char in text:
        if line and font.getlength(line + char) > width:
            result.append(line)
            line = ""
        line += char
    if line:
        result.append(line)
    return result


def load_image(content):
    with Image.open(io.BytesIO(content)) as image:
        if image.format not in ("PNG", "JPEG") or image.width * image.height > 32_000_000:
            raise ValueError("截图需为 PNG/JPEG 且不超过 3200 万像素。")
        return ImageOps.exif_transpose(image).convert("RGB")


def fit(canvas, picture, box):
    x, y, w, h = box
    inset = ImageOps.contain(picture, (w, h), Image.Resampling.LANCZOS)
    pos = x + (w - inset.width) // 2, y + (h - inset.height) // 2
    canvas.paste(inset, pos)
    return *pos, inset.width, inset.height


def compose(scene, pictures, title, face):
    canvas = Image.new("RGB", (1280, 720), "#102b30")
    draw = ImageDraw.Draw(canvas)
    small = ImageFont.truetype(face, 26)
    head = ImageFont.truetype(face, 40)
    opening = (scene["screen"] or title) if pictures else scene["purpose"]
    if not pictures and opening.strip("。！？ ") == scene["voice"].strip("。！？ "):
        opening = scene["purpose"]
    draw.text((54, 25), lines(opening, head, 1172)[0], font=head, fill="#edf6f0")
    if len(pictures) == 2:
        for idx, (picture, caption) in enumerate(zip(pictures, ("操作前", "操作后"))):
            x = 54 + idx * 600
            draw.text((x, 98), caption, font=small, fill="#abe5cc")
            fit(canvas, picture, (x, 148, 572, 432))
    elif pictures:
        picture = pictures[0]
        region = scene["focus"]
        if region:
            x, y, w, h = region
            left, top, width, height = fit(canvas, picture, (54, 110, 664, 450))
            bounds = (
                left + x * width / 100,
                top + y * height / 100,
                left + (x + w) * width / 100,
                top + (y + h) * height / 100,
            )
            draw.rectangle(bounds, outline="#ffb651", width=5)
            # Keep page context beside the reader's close-up. Coordinates refer to the original screenshot.
            pw, ph = picture.size
            crop = (
                max(0, int(x * pw / 100) - 8),
                max(0, int(y * ph / 100) - 8),
                min(pw, int((x + w) * pw / 100) + 9),
                min(ph, int((y + h) * ph / 100) + 9),
            )
            draw.text((750, 102), "局部放大", font=small, fill="#abe5cc")
            fit(canvas, picture.crop(crop), (750, 157, 475, 387))
        else:
            fit(canvas, picture, (48, 92, 1184, 492))
    elif scene.get("comparison"):
        question = scene["screen"] or title
        draw.text((54, 112), lines(question, head, 1172)[0], font=head, fill="#f3eddb")
        font = ImageFont.truetype(face, 40)
        for i, text in enumerate(scene["comparison"]):
            x = 54 + 600 * i
            draw.rounded_rectangle((x, 218, x + 567, 564), radius=18, fill=("#204447", "#264347")[i])
            label, separator, detail = text.partition("｜")
            draw.text(
                (x + 26, 250),
                lines(label if separator else ("材料 A", "材料 B")[i], small, 510)[0],
                font=small,
                fill="#abe5cc",
            )
            body = detail if separator else text
            for j, line in enumerate(lines(body, font, 512)[:4]):
                draw.text((x + 26, 318 + 53 * j), line, font=font, fill="#f3eddb")
    else:
        draw.rounded_rectangle((56, 164, 64, 475), radius=4, fill="#85d4b4")
        body = scene["screen"] or scene["step"]
        if body == opening or body.strip("。！？ ") == scene["voice"].strip("。！？ "):
            body = title if title != opening else scene["purpose"]
        font = ImageFont.truetype(face, 54)
        for i, line in enumerate(lines(body, font, 1050)[:4]):
            draw.text((101, 184 + i * 78), line, font=font, fill="#f3eddb")
    return canvas


MOTION_BOX = (56, 177, 1168, 400)


def event_frame(scene, event, pictures, title, face):
    kind = event["kind"]
    if (
        pictures
        and (scene.get("assets") or not scene.get("role"))
        and kind not in ("field", "reveal", "think")
    ):
        view = scene.copy()
        view["focus"] = scene.get("focus") if kind == "focus" else None
        return compose(view, pictures if kind == "compare" else pictures[:1], title, face)
    paper, ink, teal, faint = "#f2f0e8", "#193631", "#126859", "#cad4c8"
    canvas = Image.new("RGB", (1280, 720), paper)
    draw = ImageDraw.Draw(canvas)

    def write(x, y, text, px, width, rows=1, color=ink):
        font = ImageFont.truetype(face, px)
        for j, line in enumerate(lines(text, font, width)[:rows]):
            draw.text((x, y + j * (px + 10)), line, font=font, fill=color, anchor="lt")

    role = scene["role"]
    draw.rectangle((0, 0, 1280, 83), fill=ink)
    write(54, 25, role, 29, 200, color="#f3f3e8")
    write(300, 26, title, 27, 910, color="#c2e1cd")
    heading = scene.get("screen", "") or {
        "开场问题": title,
        "作答": "请先作出选择",
        "揭晓": "核对答案与理由",
        "对照": "差异在哪里？",
        "带回工作": "下一步行动",
    }.get(role, "从材料中找依据")
    # A single prompt carries the opening; avoid repeating it in the title and body.
    if role == "开场问题":
        write(64, 186, heading, 58, 1160, 2)
        draw.line((64, 367, 470, 367), fill=teal, width=6)
        write(64, 405, "先作出你的判断", 31, 1050, color=teal)
        return canvas
    write(56, 111, heading, 44, 1170)
    fields = scene["fields"]
    # Keep generated footage inside the same rectangle used by the video compositor.
    # Evidence and answer events own the larger text area and a smaller context thumbnail.
    contextual = bool(pictures and (fields or role in ("作答", "揭晓", "对照")))
    if contextual:
        fit(canvas, pictures[0], (876, 210, 347, 275))
    if (pictures or scene.get("motion_asset")) and not contextual and not fields and role == "观察证据":
        if pictures:
            fit(canvas, pictures[0], MOTION_BOX)
        write(56, 604, "教学示例", 23, 400, color=teal)
        return canvas
    active = event.get("active", -1)
    if fields and kind in ("field", "reveal", "think"):
        index = len(fields) - 1 if kind == "think" else active
        # Never reveal a future field. Keep up to three earlier clues in context.
        shown = list(enumerate(fields[: index + 1]))[-4:]
        compare = role in ("对照", "作答") and len(fields) == 2
        for j, (k, field) in enumerate(shown):
            selected = k == index and kind != "think"
            if compare:
                x, y, w, h = (56 + 398 * j, 240, 380, 222) if contextual else (56 + 594 * j, 240, 565, 222)
            else:
                x, y, w, h = 56, 198 + 89 * j, 790 if contextual else 1168, 74
            draw.rounded_rectangle(
                (x, y, x + w, y + h), radius=9, fill="#d0e8d9" if selected else "#e3e7dc"
            )
            if selected:
                draw.rectangle((x, y + 10, x + 6, y + h - 10), fill=teal)
            if compare:
                write(x + 22, y + 24, field["label"] or "教学示例", 24, w - 44, color=teal)
                write(x + 22, y + 90, field["value"], 38, w - 47, 2)
            else:
                label = field["label"] or ("材料" + str(k + 1) if len(fields) > 1 else "示例字段")
                indent = 200 if contextual else 320
                write(x + 18, y + 22, label, 24, indent - 28, color=teal)
                write(
                    x + indent,
                    y + 15,
                    ("缺少 · " if field.get("missing") else "") + field["value"],
                    35,
                    w - indent - 27,
                )
        if kind == "think":
            write(56, 535, "想一想，再看下一镜", 27, 1000, color=teal)
    elif kind == "comparison":
        view = dict(scene, comparison=scene["comparison"][: active + 1])
        return compose(view, [], title, face)
    else:
        if kind == "phrase":
            current = scene["cues"][active]["text"].replace("\n", "").strip(" ，。！？：")
            # A quoted excerpt stays legible on a phone even for a long clause.
            # Prefer a compact reading prompt. Let subtitles carry the full spoken clause.
            body = (current[:10] + "…") if len(current) > 12 else (scene.get("screen") or title)
        elif kind == "think":
            body = "留两秒，想想你的判断依据。"
        else:
            body = {
                "作答": "先看选项，再作决定",
                "揭晓": "查看判断依据",
                "对照": "依次核对两项信息",
                "带回工作": "请对照手头的材料",
            }.get(role, "请留意接下来的信息")
        if body == heading:
            body = "对照手头的材料" if role == "带回工作" else "跟随当前讲解"
        write(69, 248, body, 56, 1130, 3)
    draw.line((56, 590, 1224, 590), fill=faint, width=2)
    write(56, 602, "教学示例", 21, 380, color=teal)
    return canvas
