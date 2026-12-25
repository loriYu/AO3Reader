"""百度分享：整段文案解析 + 自有分享网盘内定位（不发真实请求）。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.modules.baidu_pan import (  # noqa: E402
    BaiduPanClient,
    BaiduPanError,
    ShareEntry,
    parse_share_url,
)

TEXT = (
    "通过网盘分享的文件：\n"
    "链接: https://pan.baidu.com/s/177MjUUn2GO-ByX_FnSbwRw?pwd=ac5v 提取码: ac5v "
    "复制这段内容后打开百度网盘手机App，操作更方便哦"
)


def test_parse_full_share_text():
    ref = parse_share_url(TEXT)
    assert ref.token == "77MjUUn2GO-ByX_FnSbwRw"
    assert ref.password == "ac5v"
    assert ref.url == "https://pan.baidu.com/s/177MjUUn2GO-ByX_FnSbwRw"


def test_parse_text_pwd_variants():
    ref = parse_share_url("链接: https://pan.baidu.com/s/1abcd 提取码：W8x9 复制这段内容")
    assert ref.password == "W8x9"
    ref2 = parse_share_url("https://pan.baidu.com/s/1abcd 密码: 7788")
    assert ref2.password == "7788"
    ref3 = parse_share_url("https://pan.baidu.com/s/1abcd?pwd=qq11")
    assert ref3.password == "qq11"


def test_parse_text_without_pwd():
    ref = parse_share_url("看这个 https://pan.baidu.com/s/1abcd 谢谢")
    assert ref.token == "abcd"
    assert ref.password == ""


def test_parse_text_extra_lines_ignored():
    ref = parse_share_url(
        "分享链接：\nhttps://pan.baidu.com/s/1zzz999\n"
        "提取码: ab12\n"
        "以上，打开App即可"
    )
    assert ref.token == "zzz999"
    assert ref.password == "ab12"


def _client(monkeypatch, dirs, real_files):
    client = BaiduPanClient({"BDUSS": "x", "STOKEN": "y"})

    def fake_search(key):
        return dirs

    def fake_all(path):
        return real_files

    monkeypatch.setattr(client, "_search_web", fake_search)
    monkeypatch.setattr(client, "_all_web_entries", fake_all)
    return client


def test_locate_share_in_disk_dir(monkeypatch):
    root = ShareEntry("/sharelink123-55/文包", "文包", True, 0, 55)
    entries = [
        root,
        ShareEntry("/sharelink0-55/文包/a.txt", "a.txt", False, 100, 1),
        ShareEntry("/sharelink0-55/文包/b.zip", "b.zip", False, 500, 2),
    ]
    real = [
        ShareEntry("/文包", "文包", True, 0, 55),
        ShareEntry("/文包/a.txt", "a.txt", False, 100, 1),
        ShareEntry("/文包/b.zip", "b.zip", False, 500, 2),
    ]
    client = _client(monkeypatch, [ShareEntry("/文包", "文包", True, 0, 55)], real)
    plan = client._locate_share_in_disk([root], entries)
    assert plan[0][0] == "文包"
    rels = [rel for rel, _ in plan[0][1]]
    assert sorted(rels) == ["a.txt", "b.zip"]
    assert all(e.path.startswith("/文包/") for _, e in plan[0][1])


def test_locate_share_in_disk_rejects_size_mismatch(monkeypatch):
    root = ShareEntry("/sharelink123-55/文包", "文包", True, 0, 55)
    entries = [
        root,
        ShareEntry("/sharelink0-55/文包/a.txt", "a.txt", False, 100, 1),
    ]
    real = [
        ShareEntry("/文包", "文包", True, 0, 55),
        ShareEntry("/文包/a.txt", "a.txt", False, 999, 1),
    ]
    client = _client(monkeypatch, [ShareEntry("/文包", "文包", True, 0, 55)], real)
    with pytest.raises(BaiduPanError):
        client._locate_share_in_disk([root], entries)


def test_download_plan_paths(monkeypatch, tmp_path):
    client = BaiduPanClient({"BDUSS": "x", "STOKEN": "y"})
    called = []

    def fake_download(remote_path, local_path, expected_size=0, progress=None, checkpoint=None):
        local_path.parent.mkdir(parents=True, exist_ok=True)
        local_path.write_bytes(b"x")
        called.append((remote_path, expected_size, str(local_path)))
        return local_path

    monkeypatch.setattr(client, "download_file", fake_download)
    plan = [
        ("文包", [("a.txt", ShareEntry("/文包/a.txt", "a.txt", False, 100, 1))]),
        ("", [("单本.txt", ShareEntry("/单本.txt", "单本.txt", False, 5, 2))]),
    ]
    out = client._download_plan(plan, tmp_path)
    assert out[0] == tmp_path / "文包" / "a.txt"
    assert out[1] == tmp_path / "单本.txt"
    assert called[0][1] == 100
