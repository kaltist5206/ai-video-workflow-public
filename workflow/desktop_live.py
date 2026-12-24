"""Coordinate portable MCP sessions with the desktop updater without signalling other apps."""

import os
from contextlib import contextmanager

from filelock import FileLock, Timeout


def switch_lock(root):
    return FileLock(root / ".launcher.switch.lock", timeout=0, thread_local=False)


@contextmanager
def mcp_session(root):
    path = root / f".launcher.mcp-{os.getpid()}.lock"
    lock = FileLock(path, timeout=0)
    try:
        with switch_lock(root):
            lock.acquire()
    except (Timeout, OSError):
        raise SystemExit("制作台正在更新，请稍后重新连接 MCP。") from None
    try:
        yield
    finally:
        lock.release()
        path.unlink(missing_ok=True)


def mcp_active(root):
    for path in root.glob(".launcher.mcp-*.lock"):
        try:
            with FileLock(path, timeout=0):
                pass
        except (Timeout, OSError):
            return True
    return False
