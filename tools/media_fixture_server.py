"""Local Ark-shaped fixture service. Its videos are deterministic diagrams for integration tests."""

import argparse
import base64
import hashlib
import io
import json
import re
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

SIZE = (768, 432)


def diagram(frame, handoff, first=None):
    paper, ink, teal = "#f3f0e4", "#183b39", "#137466"
    canvas = Image.new("RGB", SIZE, paper)
    draw = ImageDraw.Draw(canvas)
    face = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
    small = ImageFont.truetype(face, 20)
    big = ImageFont.truetype(face, 30)
    draw.text((28, 17), "离线动作示意", font=small, fill=teal)
    labels = ("上一班", "接手人", "工作记录") if handoff else ("待入库", "已上架", "物料")
    for x, label in zip((55, 474), labels[:2]):
        draw.rounded_rectangle((x, 110, x + 235, 352), radius=16, fill="#d5dfd5")
        draw.text((x + 72, 132), label, font=big, fill=ink)
    progress = min(1, max(0, (frame - 16) / 62))
    progress = progress * progress * (3 - 2 * progress)
    x = round(98 + 418 * progress)
    draw.line((240, 283, 539, 283), fill=teal, width=4)
    draw.polygon([(540, 283), (526, 275), (526, 291)], fill=teal)
    draw.rounded_rectangle((x, 214, x + 148, 312), radius=8, fill="#e6af65", outline=ink, width=3)
    draw.text((x + 22, 239), labels[2], font=small, fill=ink)
    if first is not None and frame < 12:
        return Image.blend(first, canvas, frame / 12)
    return canvas


def make_clip(path, first, handoff):
    args = [
        "ffmpeg",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        "768x432",
        "-r",
        "25",
        "-i",
        "-",
        "-an",
        "-c:v",
        "libx264",
        "-threads",
        "2",
        "-pix_fmt",
        "yuv420p",
        str(path),
    ]
    proc = subprocess.Popen(args, stdin=subprocess.PIPE)
    try:
        for index in range(100):
            proc.stdin.write(diagram(index, handoff, first).tobytes())
    finally:
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError("制作测试片段失败")


class Service(BaseHTTPRequestHandler):
    def json(self, value, status=200):
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/images":
            return self.json({"data": [{"url": self.server.base + "/original.png"}]})
        if self.path != "/tasks":
            return self.json({}, 404)
        content = body["content"]
        token = hashlib.sha256(json.dumps(content).encode()).hexdigest()[:16]
        dest = self.server.directory / (token + ".mp4")
        first = None
        if len(content) > 1:
            raw = base64.b64decode(content[1]["image_url"]["url"].partition(",")[2], validate=True)
            with Image.open(io.BytesIO(raw)) as img:
                first = ImageOps.fit(img.convert("RGB"), SIZE)
        if not dest.exists():
            make_clip(dest, first, "记录夹" in content[0]["text"])
        self.json({"id": token})

    def do_GET(self):
        if self.path.startswith("/tasks/"):
            token = self.path.rsplit("/", 1)[-1]
            if re.fullmatch(r"[0-9a-f]{16}", token) and (self.server.directory / (token + ".mp4")).exists():
                return self.json(
                    {
                        "status": "succeeded",
                        "content": {"video_url": self.server.base + "/" + token + ".mp4"},
                    }
                )
        if self.path == "/original.png" or re.fullmatch(r"/[0-9a-f]{16}\.mp4", self.path):
            file = self.server.directory / self.path[1:]
            if file.exists():
                data = file.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/png" if file.suffix == ".png" else "video/mp4")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                return self.wfile.write(data)
        self.json({}, 404)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18651)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument(
        "--image", type=Path, help="Optional approved synthetic still; used as an offline fixture"
    )
    args = parser.parse_args()
    args.directory.mkdir(parents=True, exist_ok=True)
    if args.image:
        with Image.open(args.image) as img:
            img.convert("RGB").save(args.directory / "original.png")
    else:
        diagram(0, True).save(args.directory / "original.png")
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Service)
    server.base = f"http://127.0.0.1:{args.port}"
    server.directory = args.directory
    server.serve_forever()
