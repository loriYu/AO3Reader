"""编码探测的尾部截断容错 + 章标题不被误当作者。"""
from __future__ import annotations

from pathlib import Path

import pytest

from novelcloud.modules.parsers.txt import decode_lenient, detect_encoding, parse_txt
from novelcloud.modules.preview import HEAD_BYTES, read_head


def _gbk_text(chars: int = 4000) -> str:
    line = "　　第%d章 与金漪合作，夜色渐深，风声穿过长廊。\r\n"
    return "".join(line % i for i in range(1, chars))


def test_truncated_gbk_sample_still_detects_gb18030():
    raw = _gbk_text().encode("gb18030")
    assert detect_encoding(raw) == "gb18030"
    # 模拟按字节截断，末尾正好切在多字节字符中间
    for offset in (1, 2, 3):
        cut = raw[: len(raw) // 2 + offset]
        assert detect_encoding(cut) == "gb18030", f"offset={offset}"


def test_read_head_has_no_replacement_chars(tmp_path: Path):
    raw = _gbk_text(20000).encode("gb18030")
    assert len(raw) > HEAD_BYTES
    path = tmp_path / "书.txt"
    path.write_bytes(raw)
    result = read_head(str(path), "txt")
    assert result["ok"]
    text = result["text"]
    assert "\ufffd" not in text
    assert "第1章" in text
    assert "gb18030" in result["note"]


def test_utf8_bom_with_bad_byte_stays_utf8(tmp_path: Path):
    body = "浮浪真心\r\n作者：绿柠檬不酸\r\n第一章 开端\r\n正文开始。\r\n" * 100
    raw = b"\xef\xbb\xbf" + body.encode("utf-8") + b"\xff" + body.encode("utf-8")
    path = tmp_path / "bom.txt"
    path.write_bytes(raw)
    result = read_head(str(path), "txt")
    assert result["ok"]
    assert detect_encoding(raw) == "utf-8-sig"
    text, used, ratio = decode_lenient(raw, "utf-8-sig")
    assert used in ("utf-8", "utf-8-sig")
    assert ratio <= 0.02
    assert "浮浪真心" in result["text"]
    assert "浮浪真心" in text
    assert "utf-8" in result["note"]


def test_ascii_head_is_not_flagged(tmp_path: Path):
    path = tmp_path / "ascii.txt"
    path.write_bytes(b"hello world\n" * 100)
    result = read_head(str(path), "txt")
    assert result["ok"]
    assert "\ufffd" not in result["text"]


def test_chapter_line_is_not_taken_as_author(tmp_path: Path):
    body = "　　晋江文学城\r\n\r\n第4章 与金漪合作\r\n\r\n　　正文开始。\r\n" * 200
    path = tmp_path / "无作者.txt"
    path.write_bytes(body.encode("gb18030"))
    result = parse_txt(path)
    assert result.ok
    assert result.meta_author == ""


@pytest.mark.parametrize(
    ("head", "expect"),
    [
        ("曹雪芹著", "曹雪芹"),
        ("作者：白芥子", "白芥子"),
        ("作者∶木更木更", "木更木更"),
        ("作者﹕冰块儿", "冰块儿"),
        ("  作者: 静舟小妖  ", "静舟小妖"),
        ("第4章 与金漪合作", ""),
        ("第12章 归来", ""),
    ],
)
def test_author_extraction(tmp_path: Path, head: str, expect: str):
    path = tmp_path / "a.txt"
    path.write_bytes((head + "\r\n\r\n　　正文。\r\n" * 300).encode("utf-8"))
    result = parse_txt(path)
    assert result.meta_author == expect
