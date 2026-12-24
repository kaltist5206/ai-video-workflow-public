"""Remove only unmodified files of this portable Windows distribution, offline."""

import hashlib
import os
import stat
import sys
from pathlib import Path

# The Windows builder embeds hashes here. Never learn file ownership from a live install.
MANIFEST = {}
RECOVERY = {}
ENTRY = "Uninstall.cmd"
BOOT = (
    "runtime/python.exe", "runtime/python312.dll", "runtime/python3.dll",
    "runtime/python312.zip", "runtime/vcruntime140.dll", "runtime/vcruntime140_1.dll",
    "runtime/_ctypes.pyd", "runtime/libffi-8.dll", "runtime/_hashlib.pyd",
    "runtime/libcrypto-3.dll",
)
MARKERS = ("Start.cmd", "launch.py", "mcp_server.py", "workflow/engine.py")
PROTECTED = {".env", "mcp-config.json", "mcp-inbox", "outputs", "uploads", "upload", ".git", ".venv"}


def file_info(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"发现链接或目录联接，已停止，请检查 {path}")
    return info


def checked_path(root, name, scanned=None):
    parts = name.split("/")
    if (any(p in ("", ".", "..") or p.endswith((" ", ".")) for p in parts)
            or any(c in name for c in "\\:\0") or parts[0].casefold() in PROTECTED):
        raise ValueError("安装清单包含无效路径。")
    path = root
    for part in parts[:-1]:
        path = path / part
        if scanned is not None and path in scanned:
            continue
        info = file_info(path)
        if info and not stat.S_ISDIR(info.st_mode):
            raise ValueError(f"安装目录结构已更改，请检查 {path}")
        if scanned is not None and info:
            scanned.add(path)
    return path / parts[-1]


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fingerprint(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def check_root(root):
    if (not root.is_absolute() or root.parent == root or root == Path.home()
            or ".." in root.parts or os.path.lexists(root / ".git")):
        raise ValueError("只支持 Windows 免安装版，无法确认此目录归属。")
    for folder in [*reversed(root.parents), root]:
        file_info(folder)


def recovery_target(value, releases):
    """Only inspect a known version. Never import or run anything from the target."""
    root = Path(value.strip().strip('"'))
    if root.name.casefold() == "start.cmd":
        root = root.parent
    if os.name == "nt" and (len(root.drive) != 2 or root.drive[1:] != ":"):
        raise ValueError("请提供本机磁盘上的完整安装路径。")
    check_root(root)
    engine = checked_path(root, "workflow/engine.py")
    info = file_info(engine)
    if not info or not stat.S_ISREG(info.st_mode):
        raise ValueError("没有找到制作台。请拖入含 Start.cmd 的文件夹。")
    release = releases.get(digest(engine))
    if not release:
        raise ValueError("未识别此版本或程序已修改，不会执行删除。")
    return root, release


def plan(root, manifest, *, external=False):
    check_root(root)
    if not manifest:
        raise ValueError("缺少发行清单。请使用随包的卸载工具。")
    selected = {}
    changed = []
    scanned = set()
    for index, (name, expected) in enumerate(manifest.items(), 1):
        if index % 1000 == 0:
            print(f"已核对 {index - 1} / {len(manifest)}", flush=True)
        path = checked_path(root, name, scanned)
        info = file_info(path)
        if info is None:
            continue
        if stat.S_ISREG(info.st_mode) and digest(path) == expected:
            selected[name] = fingerprint(info)
        else:
            changed.append(name)
    # An interrupted batch launcher may have deleted itself. Verify independent
    # application and runtime markers for the standalone version instead.
    required = ("launch.py", "runtime/python312.dll") if external else (ENTRY, *BOOT)
    if not all(name in selected for name in (*required, "workflow/engine.py")):
        raise ValueError("程序版本或内置 Python 不匹配。请使用对应版本的卸载工具。")
    return selected, changed


def windows_preflight(root, paths, *, external=False):
    """Do not kill other processes. Check the exact image paths, then delete access."""
    if os.name != "nt":
        return
    import ctypes as c
    from ctypes import wintypes as w

    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = w.HANDLE
    kernel.CloseHandle.argtypes = [w.HANDLE]
    query = kernel.QueryFullProcessImageNameW
    query.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD)]
    pids = (w.DWORD * 16384)()
    size = w.DWORD()
    if not c.windll.psapi.EnumProcesses(pids, c.sizeof(pids), c.byref(size)) or size.value == c.sizeof(pids):
        raise ValueError("无法确认程序是否正在运行，请关闭制作台和 MCP 后重试。")
    buf = c.create_unicode_buffer(32768)
    for pid in pids[:size.value // c.sizeof(w.DWORD)]:
        handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            continue
        try:
            length = w.DWORD(len(buf))
            if query(handle, 0, buf, c.byref(length)) and Path(buf.value).is_relative_to(root / "runtime"):
                raise ValueError("本目录的程序仍在运行，请退出制作台、AiWork 和 MCP 服务后重试。")
        finally:
            kernel.CloseHandle(handle)

    create = kernel.CreateFileW
    create.restype = w.HANDLE
    create.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    for path in paths:
        if not external and path.name == ENTRY:
            # cmd.exe may still have the batch file open until its final command block.
            continue
        handle = create(str(path), 0x10000, 0, None, 3, 0x00200000, None)  # DELETE, OPEN_EXISTING, OPEN_REPARSE_POINT
        if handle == w.HANDLE(-1).value:
            raise OSError(c.get_last_error(), "文件被占用或权限不足", str(path))
        kernel.CloseHandle(handle)


def remove(root, selected, *, external=False):
    # Re-check the entire set after confirmation. Never recursively remove a directory.
    scanned = set()
    for name, snapshot in selected.items():
        path = checked_path(root, name, scanned)
        info = file_info(path)
        if not info or fingerprint(info) != snapshot or info.st_mode & stat.S_IWRITE == 0:
            raise ValueError(f"文件已变化或只读，请检查 {name}")
    paths = [root / name for name in selected]
    if not external:
        script = checked_path(root, "uninstall.py")
        file_info(script)
        paths.append(script)
    windows_preflight(root, paths, external=external)
    folders = set()
    # Keep the bootstrap and identity markers until last, so a failed cleanup can be retried.
    for index, name in enumerate(sorted(selected, key=lambda n: (n in BOOT, n in MARKERS))):
        if index % 500 == 0:
            print(f"正在移除程序文件 {index} / {len(selected)}", flush=True)
        if not external and name == ENTRY:
            continue
        path = checked_path(root, name)
        info = file_info(path)
        if not info or fingerprint(info) != selected[name]:
            raise ValueError(f"删除期间文件发生变化，已停止，请检查 {name}")
        path.unlink()
        folder = path.parent
        while folder != root:
            folders.add(folder)
            folder = folder.parent
    for folder in sorted(folders, key=lambda p: -len(p.parts)):
        checked_path(root, folder.relative_to(root).as_posix() + "/_")
        try:
            folder.rmdir()
        except OSError:
            pass  # Modified files, extra assets and folder contents stay in place.
    if not external:
        script.unlink()


def run(root, manifest, *, external=False):
    print("AI 微课制作台  |  卸载 Windows 免安装版\n")
    print("安装位置  ", root)
    print("请先退出制作台、AiWork 和本目录的 MCP 服务。正在核对文件…", flush=True)
    windows_preflight(root, [])
    selected, changed = plan(root, manifest, external=external)
    size = sum(v[2] for v in selected.values()) / 1024 ** 2
    print(f"\n将移除程序、内置 Python、语音和视频工具，合计约 {size:.1f} MB。")
    print("保留作品和缓存 outputs、素材 mcp-inbox、密钥 .env、MCP-config.json 和自行添加的文件。")
    if changed:
        print(f"还会保留 {len(changed)} 个已改动的文件，含 " + "、".join(changed[:4]))
    print("删除的程序文件不会进入回收站。")
    try:
        answer = input("确认卸载请输入 UNINSTALL 并按回车，其他输入取消  ")
    except (EOFError, KeyboardInterrupt):
        answer = ""
    if answer.strip() != "UNINSTALL":
        print("\n已取消，未删除程序文件。")
        return 2
    print("正在确认文件未被占用，请勿关闭窗口…", flush=True)
    remove(root, selected, external=external)
    print("\n程序已卸载。保留的文件仍在原目录，请妥善保管 .env。")
    print("如果接入过 AiWork，请在客户端 MCP 设置中移除指向本目录的 ai-video-workflow。")
    return 0


def main():
    if not RECOVERY:
        return run(Path(__file__).absolute().parent, MANIFEST)
    print("AI 微课制作台  |  独立卸载工具")
    value = input("请粘贴原安装目录，或将原 Start.cmd 拖入此窗口，再按回车。直接回车取消。\n")
    if not value.strip():
        print("已取消。")
        return 2
    root, release = recovery_target(value, RECOVERY)
    print("识别到版本  ", release["version"])
    return run(root, release["files"], external=True)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError) as exc:
        print(f"\n未完成卸载。{exc}\n请关闭占用文件的程序，核对安装目录后重试。")
        sys.exit(1)
    except (EOFError, KeyboardInterrupt):
        sys.exit("卸载已中断。请检查安装目录后重新打开此工具。")
