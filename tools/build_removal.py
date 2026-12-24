"""Build an offline recovery tool from trusted, already released Windows manifests."""

import argparse
import ast
import hashlib
import json
import shutil
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
LAUNCH = (
    b"@echo off\r\n"
    b"setlocal EnableExtensions DisableDelayedExpansion\r\n"
    b'"%~dp0runtime\\python.exe" -I -B -S -X utf8 "%~dp0remove.py"\r\n'
    b'set "RC=%ERRORLEVEL%"\r\n'
    b"pause\r\n"
    b"exit /b %RC%\r\n"
)
HELP = """AI 微课制作台 · 独立卸载工具

请完整解压到独立文件夹，例如桌面上的“微课卸载工具”。不要覆盖原安装目录。
先退出制作台、AiWork 和本目录的 MCP 服务。双击 Remove.cmd。
粘贴原来包含 Start.cmd 的安装目录，或将原 Start.cmd 拖入窗口并按回车。
核对识别的版本、安装位置和文件大小。输入大写 UNINSTALL 并回车确认。直接回车取消。
文件不进回收站。工具只移除发行清单中内容未变的程序和运行时。保留作品、素材、密钥及个人配置。
若旧的 Uninstall.cmd 已被修改，工具会保留这个文件，请勿再运行旧入口。
如果接入了 AiWork，请在客户端单独移除指向原目录的 ai-video-workflow。
完成后可删除这个独立工具文件夹。

若批处理受限，在本工具解压目录打开 PowerShell，执行以下命令，无需更改执行策略。
.\\runtime\\python.exe -I -B -S -X utf8 .\\remove.py

支持版本
"""


def released_manifest(script):
    # Read literals only. Do not execute a previous release or inspect a live installation.
    tree = ast.parse(script)
    value = next(n.value for n in tree.body if isinstance(n, ast.Assign)
                 and isinstance(n.targets[0], ast.Name) and n.targets[0].id == "MANIFEST")
    files = ast.literal_eval(value)
    if not files or not files.get("workflow/engine.py") or not files.get("Uninstall.cmd"):
        raise ValueError("Expected a packaged uninstall.py with its release manifest")
    files["uninstall.py"] = hashlib.sha256(script).hexdigest()
    return files


def build(dest, runtime, manifests):
    releases = {}
    for version, path in manifests.items():
        files = released_manifest(path.read_bytes())
        key = files["workflow/engine.py"]
        if key in releases:
            raise ValueError("Duplicate engine identity")
        releases[key] = {"version": version, "files": files}
    if not releases:
        raise ValueError("Missing releases")
    source = (ROOT / "uninstall.py").read_text(encoding="utf8")
    if source.count("RECOVERY = {}") != 1:
        raise ValueError("Unexpected recovery template")
    with tempfile.TemporaryDirectory() as temp:
        stage = Path(temp)
        (stage / "runtime").mkdir()
        for name in (
            "python.exe", "python3.dll", "python312.dll", "python312.zip", "libcrypto-3.dll",
            "vcruntime140.dll", "vcruntime140_1.dll", "_ctypes.pyd", "libffi-8.dll", "_hashlib.pyd",
            "LICENSE.txt",
        ):
            p = runtime / name
            digest = hashlib.sha256(p.read_bytes()).hexdigest()
            if not any(r["files"].get("runtime/" + name) == digest for r in releases.values()):
                raise ValueError(f"Unverified runtime file {name}")
            shutil.copyfile(p, stage / "runtime" / name)
        (stage / "runtime/python312._pth").write_bytes(b"python312.zip\r\n.\r\n")
        (stage / "Remove.cmd").write_bytes(LAUNCH)
        (stage / "remove.py").write_text(
            source.replace("RECOVERY = {}", "RECOVERY = " + json.dumps(releases, sort_keys=True)),
            encoding="utf8", newline="\n",
        )
        (stage / "使用说明.txt").write_text(HELP + "、".join(manifests) + "\n",
                                             encoding="utf-8-sig", newline="\r\n")
        with ZipFile(dest, "w", ZIP_DEFLATED) as z:
            for path in sorted(stage.rglob("*")):
                if path.is_file():
                    z.write(path, path.relative_to(stage))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--release", action="append", nargs=2, required=True,
                        metavar=("VERSION", "PACKAGED_UNINSTALL_PY"))
    args = parser.parse_args()
    build(args.out, args.runtime, {v: Path(p) for v, p in args.release})
