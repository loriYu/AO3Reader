"""百度分享解析（不发真实网络请求）。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.modules.baidu_pan import (  # noqa: E402
    BaiduPanClient,
    ShareEntry,
    parse_cookie_text,
    parse_share_url,
)


def test_parse_share_url_variants():
    ref = parse_share_url("https://pan.baidu.com/s/1abcDEF?pwd=1234")
    assert ref.token == "abcDEF"
    assert ref.password == "1234"
    assert ref.url == "https://pan.baidu.com/s/1abcDEF"

    ref2 = parse_share_url("https://pan.baidu.com/share/init?surl=xyz789", "abcd")
    assert ref2.token == "xyz789"
    assert ref2.password == "abcd"


def test_parse_cookie_text():
    cookies = parse_cookie_text("BDUSS=abc; STOKEN=def; BAIDUID=ghi")
    assert cookies["BDUSS"] == "abc"
    assert cookies["STOKEN"] == "def"
    assert cookies["BAIDUID"] == "ghi"

    cookies2 = parse_cookie_text("BDUSS=abc\nSTOKEN=def\n")
    assert cookies2 == {"BDUSS": "abc", "STOKEN": "def"}


def test_new_share_page_without_file_list_uses_ids(monkeypatch):
    """新版分享页只有 window.yunData，没有 file_list 时不能直接判失败。"""
    html = (
        "<script>window.yunData={skinName:'white', bdstoken:'', "
        "share_uk:\"3827186186\", shareid:\"40064599552\"};</script>"
    )
    client = BaiduPanClient({"BDUSS": "x", "STOKEN": "y"})
    ref = parse_share_url("https://pan.baidu.com/s/1abc")

    class _Resp:
        url = ref.url
        text = html

        class cookies:
            @staticmethod
            def get_dict():
                return {}

    monkeypatch.setattr(client, "verify_share", lambda ref: None)
    monkeypatch.setattr(client, "_request", lambda *args, **kwargs: _Resp())
    monkeypatch.setattr(client, "_list_share_dir", lambda ref, path, page=1, size=100: [
        ShareEntry("/a.txt", "a.txt", False, 10, 11),
    ])
    assert [e.name for e in client.share_entries(ref)] == ["a.txt"]


def test_new_locals_data_script_with_file_list(monkeypatch):
    """2026 版分享页：数据放在 <script id="locals-data"> 的 JSON 里。"""
    html = (
        '<script id="locals-data" type="application/json">'
        '{"share_uk":"3827186186","shareid":"40064599552","bdstoken":"",'
        '"file_list":[{"server_filename":"a.txt","path":"/a.txt","isdir":0,"size":10,"fs_id":11}]}'
        "</script>"
    )
    client = BaiduPanClient({"BDUSS": "x", "STOKEN": "y"})
    ref = parse_share_url("https://pan.baidu.com/s/1abc")

    class _Resp:
        url = ref.url
        text = html

        class cookies:
            @staticmethod
            def get_dict():
                return {}

    monkeypatch.setattr(client, "verify_share", lambda ref: None)
    monkeypatch.setattr(client, "_request", lambda *args, **kwargs: _Resp())
    assert [e.name for e in client.share_entries(ref)] == ["a.txt"]



def test_share_entries_and_recursive_walk(monkeypatch):
    client = BaiduPanClient({"BDUSS": "x", "STOKEN": "y"})
    monkeypatch.setattr(client, "share_info", lambda ref: {
        "shareid": 1, "uk": 2, "bdstoken": "t",
        "file_list": [
            {"server_filename": "a.txt", "path": "/a.txt", "isdir": 0, "size": 10, "fs_id": 11},
            {"server_filename": "目录", "path": "/目录", "isdir": 1, "size": 0, "fs_id": 12},
        ],
    })
    ref = parse_share_url("https://pan.baidu.com/s/1abc")
    assert [e.name for e in client.share_entries(ref)] == ["a.txt", "目录"]

    def fake_list(ref, path, page=1, size=100):
        if path == "/目录":
            return [
                ShareEntry("/目录/b.txt", "b.txt", False, 20, 21),
                ShareEntry("/目录/子目录", "子目录", True, 0, 22),
            ]
        if path == "/目录/子目录":
            return [ShareEntry("/目录/子目录/c.txt", "c.txt", False, 30, 31)]
        return []

    monkeypatch.setattr(client, "_list_share_dir", fake_list)
    entries = client.all_share_entries(ref)
    assert [e.path for e in entries] == [
        "/a.txt", "/目录", "/目录/b.txt", "/目录/子目录", "/目录/子目录/c.txt",
    ]


def test_transfer_uses_web_share_params(monkeypatch):
    """转存按网页端参数走，且优先用当前 Cookie 的 bdstoken。"""
    import json as _json

    client = BaiduPanClient({"BDUSS": "x", "STOKEN": "y"})
    ref = parse_share_url("https://pan.baidu.com/s/1abc")
    calls = {}

    monkeypatch.setattr(client, "share_meta", lambda ref: (3827186186, 40064599552, "page-token"))
    monkeypatch.setattr(client, "bdstoken", lambda: "fresh-token")

    class Resp:
        def json(self):
            return {"errno": 0, "info": [{"path": "/包/书.txt"}]}

    def fake_request(method, url, **kwargs):
        calls.update(method=method, url=url, **kwargs)
        return Resp()

    monkeypatch.setattr(client, "_request", fake_request)
    result = client.transfer(
        ref, [751991080376684], "/临时",
        file_paths=["/2024完结新文（自组）.zip"],
    )
    assert result["errno"] == 0
    assert calls["method"] == "POST"
    assert calls["params"]["bdstoken"] == "fresh-token"
    assert calls["params"]["ondup"] == "newcopy"
    assert calls["params"]["async"] == "1"
    assert calls["data"]["path"] == "/临时"
    assert _json.loads(calls["data"]["filelist"]) == ["/2024完结新文（自组）.zip"]
    assert "fsidlist" not in calls["data"]


def test_transfer_falls_back_to_client_field(monkeypatch):
    """网页字段报 errno=2 时，换 fsidlist 再试一次，不直接失败。"""
    import json as _json

    client = BaiduPanClient({"BDUSS": "x", "STOKEN": "y"})
    ref = parse_share_url("https://pan.baidu.com/s/1abc")
    monkeypatch.setattr(client, "share_meta", lambda ref: (3827186186, 40064599552, "t"))
    monkeypatch.setattr(client, "bdstoken", lambda: "fresh-token")
    calls = []

    class Resp:
        def __init__(self, data):
            self._data = data

        def json(self):
            return self._data

    def fake_request(method, url, **kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return Resp({"errno": 2, "errmsg": "参数错误"})
        return Resp({"errno": 0, "info": [{"path": "/临时/书.txt"}]})

    monkeypatch.setattr(client, "_request", fake_request)
    result = client.transfer(
        ref, [751991080376684], "/临时",
        file_paths=["/2024完结新文（自组）.zip"],
    )
    assert result["errno"] == 0
    assert len(calls) == 2
    assert _json.loads(calls[0]["data"]["filelist"]) == ["/2024完结新文（自组）.zip"]
    assert _json.loads(calls[1]["data"]["fsidlist"]) == [751991080376684]


def test_transfer_existing_file_is_treated_as_ready(monkeypatch):
    """目标目录已有同名文件时，百度 errno=2 + show_msg=文件已存在 视为已就绪。"""
    client = BaiduPanClient({"BDUSS": "x", "STOKEN": "y"})
    ref = parse_share_url("https://pan.baidu.com/s/1abc")
    monkeypatch.setattr(client, "share_meta", lambda ref: (3827186186, 40064599552, "t"))
    monkeypatch.setattr(client, "bdstoken", lambda: "fresh-token")

    class Resp:
        def json(self):
            return {"errno": 2, "show_msg": "文件已存在"}

    monkeypatch.setattr(client, "_request", lambda *a, **k: Resp())
    monkeypatch.setattr(client, "_list_web", lambda remote: [
        ShareEntry("/临时/2024完结新文（自组）.zip", "2024完结新文（自组）.zip", False, 3636907892, 751991080376684)
    ])
    result = client.transfer(
        ref, [751991080376684], "/临时",
        file_paths=["/2024完结新文（自组）.zip"],
    )
    assert result["errno"] == 0
    assert result["info"][0]["path"] == "/临时/2024完结新文（自组）.zip"


def test_check_keeps_show_msg():
    from novelcloud.modules.baidu_pan import BaiduPanError
    import pytest

    with pytest.raises(BaiduPanError) as caught:
        BaiduPanClient._check({"errno": 2, "show_msg": "文件已存在"})
    assert "文件已存在" in str(caught.value)


def test_download_share_full_flow(monkeypatch, tmp_path):
    client = BaiduPanClient({"BDUSS": "x", "STOKEN": "y"})
    ref = parse_share_url("https://pan.baidu.com/s/1abc")

    monkeypatch.setattr(client, "verify_login", lambda: None)
    monkeypatch.setattr(client, "share_entries", lambda ref: [
        ShareEntry("/包", "包", True, 0, 100),
    ])
    monkeypatch.setattr(client, "all_share_entries", lambda ref: [
        ShareEntry("/包", "包", True, 0, 100),
        ShareEntry("/包/书.txt", "书.txt", False, 10, 101),
    ])
    monkeypatch.setattr(client, "mkdir", lambda path: None)
    monkeypatch.setattr(client, "_list_web", lambda remote: [])
    monkeypatch.setattr(client, "transfer", lambda *a, **k: {"errno": 0})
    monkeypatch.setattr(client, "_all_web_entries", lambda remote: [
        ShareEntry(f"{remote}/包/书.txt", "书.txt", False, 10, 101),
    ])
    monkeypatch.setattr(client, "remove", lambda paths: None)

    def fake_download(remote, local, expected_size=0, progress=None, checkpoint=None):
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_text("1234567890", encoding="utf-8")
        if progress:
            progress(10, 10, local.name)
        return local

    monkeypatch.setattr(client, "download_file", fake_download)
    files = client.download_share("https://pan.baidu.com/s/1abc", "", tmp_path)
    assert [p.relative_to(tmp_path).as_posix() for p in files] == ["包/书.txt"]
    assert files[0].read_text(encoding="utf-8") == "1234567890"
