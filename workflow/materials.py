"""Local document import. Only raster pages enter the existing asset store."""

import base64
import hashlib
import io
import os
import posixpath
import re
import shutil
import subprocess
import tempfile
import threading
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from PIL import ImageOps

LIMIT = 64 * 1024**2
PAGES = 60
PDF_LOCK = threading.Lock()  # PDFium cannot be called by two threads at once
SUFFIXES = (".pptx", ".ppt", ".pdf", ".docx", ".txt", ".md")


def inbox(name, base):
    folder = base / "mcp-inbox"
    p = folder / name
    if (
        not re.fullmatch(r"[\w .（）()【】《》，、，·—+-]{1,170}", name)
        or name.startswith(".")
        or p.suffix.lower() not in SUFFIXES
        or folder.is_symlink()
        or p.is_symlink()
        or not p.is_file()
        or p.resolve().parent != folder
        or p.stat().st_size > LIMIT
    ):
        raise ValueError(
            "请将脱敏资料放在 mcp-inbox 内，只传文件名。支持 PPT、PPTX、PDF、DOCX、TXT、MD，上限 64 MB。"
        )
    return name, p.read_bytes()


def office():
    for exe in [
        "soffice",
        "libreoffice",
        *[
            str(
                Path(os.environ.get(k, "C:/Program Files"))
                / "LibreOffice/program/soffice.exe"
            )
            for k in ("ProgramFiles", "ProgramFiles(x86)")
        ],
    ]:
        if resolved := shutil.which(exe):
            return resolved
    return ""


def converters():
    return {
        "libreoffice": bool(office()),
        "powerpoint_possible": os.name == "nt" and bool(shutil.which("powershell")),
        "fallback": "可用 PowerPoint 另存 PDF，配合分页讲稿直接制作。",
    }


def convert(content, ext):
    # Only convert presentations supplied by the operator, in a fresh local profile.
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        deck = folder / ("slides" + ext)
        deck.write_bytes(content)
        pdf = deck.with_suffix(".pdf")
        env = os.environ.copy()
        binary = office()
        if binary:
            profile = (folder / "profile").as_uri()
            cmd = [
                binary,
                "-env:UserInstallation=" + profile,
                "--headless",
                "--norestore",
                "--nodefault",
                "--convert-to",
                "pdf:impress_pdf_Export",
                "--outdir",
                str(folder),
                str(deck),
            ]
        elif converters()["powerpoint_possible"]:
            # PowerPoint exports a static PDF. Paths are data, never interpolated into code.
            script = """
$ErrorActionPreference = 'Stop'
$app = New-Object -ComObject PowerPoint.Application
$old = $app.AutomationSecurity
try {
  $app.AutomationSecurity = 3
  $deck = $app.Presentations.Open($env:COURSE_DECK,-1,0,0)
  try { $deck.SaveAs($env:COURSE_PDF,32) }
  finally { $deck.Close() }
} finally {
  $app.AutomationSecurity = $old
  [void][Runtime.InteropServices.Marshal]::ReleaseComObject($app)
}
"""
            env.update(COURSE_DECK=str(deck), COURSE_PDF=str(pdf))
            cmd = [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-EncodedCommand",
                base64.b64encode(script.encode("utf-16-le")).decode(),
            ]
        else:
            raise ValueError(
                "请安装 LibreOffice 或 Windows 桌面版 PowerPoint，或将 PPT 另存为 PDF 后上传并提供讲稿。"
            )
        try:
            subprocess.run(
                cmd, cwd=folder, env=env, capture_output=True, timeout=100, check=True
            )
            if pdf.stat().st_size <= LIMIT * 3:
                return pdf.read_bytes()
        except (OSError, subprocess.SubprocessError):
            pass
        raise ValueError(
            "幻灯片转页失败，请检查本机 Office 和文件，或另存 PDF 后提交逐页讲稿。"
        )


def xml(z, path):
    raw = z.read(path)
    if len(raw) > 12_000_000 or b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
        raise ValueError("文档结构过大或含外部实体，请另存 PDF。")
    return ET.fromstring(raw)


def parts(z, path):
    directory, name = posixpath.split(path)
    rels = f"{directory}/_rels/{name}.rels"
    if rels not in z.namelist():
        return {}
    return {
        r.attrib["Id"]: posixpath.normpath(
            posixpath.join(directory, r.attrib["Target"])
        ).lstrip("/")
        for r in xml(z, rels)
        if r.get("TargetMode") != "External"
    }


def paragraphs(node):
    return "\n".join(
        "".join(t.text or "" for t in p.findall(".//{*}t")).strip()
        for p in node.findall(".//{*}p")
    ).strip()


def open_xml(content, word=False):
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            if (
                len(z.filelist) > 6000
                or sum(f.file_size for f in z.filelist) > LIMIT * 4
            ):
                raise ValueError("Office 文件解压后过大，请拆分。")
            if word:
                return paragraphs(xml(z, "word/document.xml"))
            main = "ppt/presentation.xml"
            links = parts(z, main)
            rows = []
            for slide in xml(z, main).findall("./{*}sldIdLst/{*}sldId"):
                key = next(v for k, v in slide.items() if k.endswith("}id"))
                path = links[key]
                sheet = xml(z, path)
                if sheet.get("show") in ("0", "false"):
                    raise ValueError(
                        "PPTX 含隐藏页，请先删除隐藏页或另存为 PDF，避免错页。"
                    )
                note = next(
                    (
                        v
                        for v in parts(z, path).values()
                        if v.startswith("ppt/notesSlides/notesSlide")
                    ),
                    None,
                )
                notes = []
                if note:
                    for shape in xml(z, note).findall(".//{*}sp"):
                        ph = shape.find(".//{*}ph")
                        if ph is None or ph.get("type") == "body":
                            notes.append(paragraphs(shape))
                rows.append(
                    dict(
                        text=paragraphs(sheet),
                        notes="\n".join(filter(None, notes)),
                        images=len(sheet.findall(".//{*}pic")),
                    )
                )
            return rows
    except (
        ET.ParseError,
        KeyError,
        zipfile.BadZipFile,
        StopIteration,
        RuntimeError,
        OSError,
    ) as exc:
        raise ValueError("请用 Office 另存为未加密的 PPTX 或 DOCX。") from exc


def png(page):
    out = io.BytesIO()
    ImageOps.pad(page.convert("RGB"), (1280, 720), color="#ffffff").save(out, "PNG")
    return out.getvalue()


def pdf_rows(content, raster=False, only=None):
    try:
        import pypdfium2 as pdf
    except ImportError as exc:
        raise ValueError("缺少 pypdfium2，请更新依赖或使用完整免安装版。") from exc
    rows, files = [], []
    with PDF_LOCK:
        try:
            with pdf.PdfDocument(content) as doc:
                if not 1 <= len(doc) <= PAGES:
                    raise ValueError("请分成每份 1 至 60 页。")
                for i, page in enumerate(doc, 1):
                    if only and i != only:
                        page.close()
                        continue
                    text = (
                        page.get_textpage().get_text_bounded().replace("\r", "").strip()
                    )
                    count = sum(
                        1 for _ in page.get_objects(filter=[pdf.raw.FPDF_PAGEOBJ_IMAGE])
                    )
                    rows.append(dict(text=text, images=count, notes=""))
                    if raster:
                        w, h = page.get_size()
                        if min(w, h) < 1 or max(w, h) > 1e5:
                            raise ValueError("页面尺寸异常")
                        bitmap = page.render(scale=min(1920 / w, 1080 / h))
                        files.append((f"page-{i:03}.png", png(bitmap.to_pil())))
                        bitmap.close()
                    page.close()
        except (pdf.PdfiumError, OverflowError, RuntimeError) as exc:
            raise ValueError("无法读取 PDF，请检查是否损坏或加密。") from exc
    return rows, files


def text_file(file):
    name, content = file
    if name.lower().endswith(".docx"):
        return open_xml(content, True)
    if not name.lower().endswith((".txt", ".md")):
        raise ValueError("讲稿请使用 TXT、MD 或 DOCX。")
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("文本请保存为 UTF-8。") from exc


def inspect(file=None, text="", *, raster=False, only=None):
    files = []
    if file:
        name, content = file
        if not content or len(content) > LIMIT:
            raise ValueError("材料为空或超过 64 MB。")
        ext = Path(name).suffix.lower()
        if ext not in SUFFIXES:
            raise ValueError("支持 PPT、PPTX、PDF、DOCX、TXT 或 MD。")
    else:
        name, content, ext = "粘贴材料", text.strip().encode(), ".txt"
    if ext in (".pptx", ".ppt", ".pdf"):
        rows = open_xml(content) if ext == ".pptx" else []
        if raster or ext != ".pptx":
            pdf = content if ext == ".pdf" else convert(content, ext)
            rendered, files = pdf_rows(pdf, raster, only)
            if not rows:
                rows = rendered
            elif not only and len(rendered) != len(rows):
                raise ValueError("转换页数与原稿不一致，请导出 PDF 后重试。")
            elif not only:
                for row, img in zip(rows, rendered):
                    row["images"] = max(row["images"], img["images"])
    else:
        if raster:
            raise ValueError("标准模式需要 PPT、PPTX 或从幻灯片导出的 PDF。")
        source = text_file(file) if file else text
        rows = [
            dict(text=r.strip(), images=0, notes="")
            for r in source.splitlines()
            if r.strip()
        ]
    if (
        not 1 <= len(rows) <= PAGES
        or sum(len(r["text"]) + len(r["notes"]) for r in rows) > 60000
    ):
        raise ValueError("请提供 1 至 60 页或段、总计不超过 6 万字的材料。长文请拆课。")
    for i, row in enumerate(rows, 1):
        row["id"] = f"P{i:02}"
    return dict(
        name=name, sha256=hashlib.sha256(content).hexdigest(), pages=rows
    ), files


def scripts(source, text):
    rows = source["pages"]
    if not text.strip():
        result = [p["notes"] for p in rows]
    else:
        pages = list(
            re.finditer(
                r"(?m)^[ \t]*(?:#{1,4}\s*)?(?:第\s*(\d+)\s*页|[Pp](\d+))\s*[:：]?[ \t]*",
                text,
            )
        )
        if pages:
            if text[: pages[0].start()].strip():
                raise ValueError("讲稿请从第 1 页开始标记。")
            idx = {}
            for i, m in enumerate(pages):
                n = int(m[1] or m[2])
                if n in idx or not 1 <= n <= len(rows):
                    raise ValueError(f"讲稿第 {n} 页重复或越界。")
                idx[n] = text[
                    m.end() : pages[i + 1].start() if i + 1 < len(pages) else None
                ]
            result = [idx.get(i, "") for i in range(1, len(rows) + 1)]
        elif len(rows) == 1:
            result = [text]
        else:
            result = [s for s in text.splitlines() if s.strip()]
            if len(result) != len(rows):
                raise ValueError(
                    f"幻灯片 {len(rows)} 页，讲稿 {len(result)} 行。请用“第1页：…”逐页标注。"
                )
    result = [" ".join(s.split()) for s in result]
    for i, s in enumerate(result, 1):
        if not s:
            raise ValueError(f"第 {i} 页缺讲稿，请补充 PPTX 备注或逐页讲稿。")
        if len(s) > 1500:
            raise ValueError(f"第 {i} 页讲稿超过 1500 字，请拆页。")
    return result
