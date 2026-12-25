"""上传并发：同一云端目录只建一次，6 个并发任务不该各建一遍。"""
from __future__ import annotations

import sys
import threading
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.modules.upload import UploadPipeline  # noqa: E402


class FakeTask:
    def __init__(self):
        self.messages = []

    def progress(self, pct, message=""):
        self.messages.append(message)


class FakeClient:
    def __init__(self, delay=0.0):
        self.calls = []
        self.delay = delay
        self._lock = threading.Lock()

    def mkdirs(self, path):
        if self.delay:
            import time

            time.sleep(self.delay)
        with self._lock:
            self.calls.append(path)


def make_pipeline():
    return UploadPipeline(SimpleNamespace())


def test_same_directory_is_created_only_once():
    pipeline = make_pipeline()
    client = FakeClient()
    task = FakeTask()
    assert pipeline._ensure_dir(1, client, "小说书库/已完结/P", task) is True
    assert pipeline._ensure_dir(1, client, "小说书库/已完结/P", task) is False
    assert client.calls == ["小说书库/已完结/P"], "同一目录只该发一次建目录请求"
    assert any("复用已有目录" in m for m in task.messages), "复用时说明要说清楚，别让用户以为又在建目录"


def test_different_account_or_directory_still_creates():
    pipeline = make_pipeline()
    client = FakeClient()
    task = FakeTask()
    pipeline._ensure_dir(1, client, "小说书库/已完结/P", task)
    pipeline._ensure_dir(1, client, "小说书库/已完结/Q", task)
    pipeline._ensure_dir(2, client, "小说书库/已完结/P", task)
    assert len(client.calls) == 3


def test_concurrent_tasks_do_not_race_to_create_same_dir():
    """6 条上传线程同时开跑：同一目录也只能真正建一次。"""
    pipeline = make_pipeline()
    client = FakeClient(delay=0.05)

    def run():
        pipeline._ensure_dir(1, client, "小说书库/已完结/P", FakeTask())

    threads = [threading.Thread(target=run) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert client.calls == ["小说书库/已完结/P"]
