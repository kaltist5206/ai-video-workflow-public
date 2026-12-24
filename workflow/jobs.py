"""The queue lives with each prepared project. A file lock elects one local worker."""

import asyncio

from filelock import FileLock, Timeout

from .engine import ProjectError, execute_project
from .generated import read_json, write_json


class JobQueue:
    def __init__(self):
        self.tasks = {}
        self.slots = asyncio.Semaphore(2)

    def start(self, root):
        if root not in self.tasks:
            task = asyncio.create_task(self.run(root))
            self.tasks[root] = task
            task.add_done_callback(lambda _: self.tasks.pop(root, None))

    def submit(self, root):
        write_json(root / "job-state.json", dict(status="queued", stage="等待制作"))
        self.start(root)

    def recover(self, directory):
        for path in directory.glob("*/job-state.json"):
            try:
                status = read_json(path)["status"]
            except (ValueError, KeyError, TypeError, OSError):
                continue
            if status in ("running", "queued"):
                self.start(path.parent)

    async def run(self, root):
        async with self.slots:
            lock = FileLock(str(root / "worker.lock"), thread_local=False)
            try:
                lock.acquire(timeout=0)
            except (Timeout, OSError) as exc:
                if not isinstance(exc, Timeout) and exc.errno != 0:
                    raise
                return
            state = root / "job-state.json"
            try:
                if read_json(state)["status"] in ("queued", "running"):
                    await execute_project(root)
                    write_json(state, dict(status="done", stage="已完成"))
            except Exception as exc:
                reason = str(exc) if isinstance(exc, ProjectError) else type(exc).__name__
                write_json(state, dict(status="failed", stage=reason))
            finally:
                lock.release()

    async def stop(self):
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
