"""连接测试（真实上传探针）：进度可回传、失败要说清原因、服务端不回要提前收尾。"""
from __future__ import annotations

import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.modules.webdav import WebDAVClient  # noqa: E402


class _Resp:
    def __init__(self, status=200, headers=None, content=b"", text=""):
        self.status_code = status
        self.headers = headers or {}
        self.content = content
        self.text = text


def _client(monkeypatch, *, put_status=201, stat_size=128 * 1024):
    client = WebDAVClient("https://x.test/dav", "u", "p")
    monkeypatch.setattr(client, "propfind", lambda *a, **k: ["root"])
    monkeypatch.setattr(client, "quota", lambda: (1024, 1))
    monkeypatch.setattr(client, "mkdir", lambda *a, **k: None)
    monkeypatch.setattr(client, "stat", lambda *a, **k: SimpleNamespace(size=stat_size))
    monkeypatch.setattr(client, "move", lambda *a, **k: None)
    monkeypatch.setattr(client, "delete", lambda *a, **k: True)
    monkeypatch.setattr(client.requests, "options", lambda *a, **k: _Resp(200, {"Allow": "OPTIONS, PUT"}))

    def fake_put(*_a, **_k):
        return _Resp(put_status)

    def fake_get(_url, headers=None, **_k):
        if headers and "Range" in headers:
            return _Resp(206, content=b"N" * 100)
        return _Resp(200, content=b"N" * (128 * 1024))

    monkeypatch.setattr(client.requests, "put", fake_put)
    monkeypatch.setattr(client.requests, "get", fake_get)
    return client


def test_probe_reports_each_step(monkeypatch):
    client = _client(monkeypatch)
    steps: list[str] = []
    report = client.probe(progress=steps.append)
    assert report["auth"] and report["list"]
    assert report["mkdir"] and report["upload"] and report["verify_size"]
    assert report["download"] and report["range"] and report["move"] and report["delete"]
    assert steps and any("PROPFIND" in s for s in steps), steps
    assert any("上传 128KB" in s for s in steps), steps
    assert steps[-1] == "完成"


def test_probe_explains_rejected_upload(monkeypatch):
    client = _client(monkeypatch, put_status=507)
    report = client.probe()
    assert report["upload"] is False
    assert any("507" in note for note in report["notes"]), report["notes"]


def test_probe_stops_when_deadline_passed(monkeypatch):
    client = _client(monkeypatch)
    report = client._probe_impl("_ncm_probe", time.time() - 1, None)
    assert any("探测超时" in note for note in report["notes"]), report["notes"]
    assert report["auth"] is True      # 第一步已经成功
    assert report["upload"] is False   # 超时后不再往下跑
    assert report["delete"] is True    # 仍然尝试清理
