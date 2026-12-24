"""Immutable content-addressed entries shared by jobs on this local installation."""

import asyncio
import hashlib
import json
import os
import shutil
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from filelock import FileLock


def digest(value):
    data = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


@asynccontextmanager
async def entry(base, kind, key):
    folder = base / kind
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / key
    lock = FileLock(str(target) + ".lock", thread_local=False)
    while True:
        try:
            lock.acquire(timeout=0)
            break
        except OSError as exc:
            if not isinstance(exc, TimeoutError) and exc.errno != 0:
                raise
            await asyncio.sleep(0.1)
    try:
        if target.is_dir():
            yield target, True
        else:
            with tempfile.TemporaryDirectory(dir=folder) as staging:
                prepared = Path(staging) / "entry"
                prepared.mkdir()
                yield prepared, False
                prepared.rename(target)
    finally:
        lock.release()


def copy_file(src, dst):
    if dst.exists() and os.path.samefile(src, dst):
        return
    # An interrupted project may already point at another immutable cache entry.
    # Publish a new link instead of writing through the previous one.
    with tempfile.TemporaryDirectory(dir=dst.parent) as folder:
        temp = Path(folder) / "copy"
        try:
            os.link(src, temp)
        except OSError:
            shutil.copyfile(src, temp)
        os.replace(temp, dst)
