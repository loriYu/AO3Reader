"""分级打星扫描单测：铺底档位、损坏压一星、存疑/待补标记不压档。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.modules import rating_scan as rs


def _row(**over):
    row = {
        "book_id": "x", "title": "正常书名", "author": "某作者", "completion": "已完结",
        "file_id": "f", "size": 100000, "chars": 50000, "chapter_count": 20,
        "encoding": "utf-8", "sha256": "", "parse_state": "ok",
        "head_sample": "", "tail_sample": "", "original_name": "",
        "current_name": "", "archive_name": "", "locations": [],
    }
    row.update(over)
    return row


def test_normal_book_defaults_two_star():
    verdict = rs.assess(_row())
    assert verdict["rating"] == rs.RATING_NORMAL
    assert verdict["author_pending"] is False
    assert verdict["title_flagged"] is False
    assert verdict["disposition"] == rs.DISP_NORMAL


def test_too_short_pushed_one_star():
    verdict = rs.assess(_row(chars=800))
    assert verdict["rating"] == rs.RATING_BAD
    assert any("过短残篇" in r for r in verdict["reasons"])
    assert verdict["disposition"] == rs.DISP_AUTO_DELETE


def test_parse_failed_pushed_one_star():
    verdict = rs.assess(_row(parse_state="failed"))
    assert verdict["rating"] == rs.RATING_BAD
    assert any("解析失败" in r for r in verdict["reasons"])
    assert verdict["disposition"] == rs.DISP_AUTO_DELETE


def test_empty_title_flagged_pending():
    verdict = rs.assess(_row(title=""))
    assert verdict["rating"] == rs.RATING_PENDING
    assert verdict["title_flagged"] is True
    assert verdict["disposition"] == rs.DISP_SUSPECT


def test_missing_author_not_downrated():
    verdict = rs.assess(_row(author=""))
    # 作者空只挂待补标记，不压档
    assert verdict["rating"] == rs.RATING_NORMAL
    assert verdict["author_pending"] is True


def test_mojibake_recovered_not_bad():
    # 台账标 replace，重解后中文占比够高 -> 不压一星
    raw = "作者：某某\n正文内容".encode("gb18030")
    verdict = rs.assess(_row(encoding="utf-8(replace)"), raw=raw)
    assert verdict["rating"] != rs.RATING_BAD
    assert verdict["recovered_encoding"]


def test_duplicate_keep_one_copy_rest():
    books = [_row(book_id="b1", sha256="aa"), _row(book_id="b2", sha256="aa")]
    rs._pick_duplicate_keeps(books)
    keeps = [b["dup_sha"] for b in books]
    assert keeps.count("keep") == 1 and keeps.count("copy") == 1
    copy = next(b for b in books if b["dup_sha"] == "copy")
    v = rs.assess(copy)
    assert v["disposition"] == rs.DISP_AUTO_DELETE
    assert any("重复副本" in r for r in v["reasons"])
    keep = next(b for b in books if b["dup_sha"] == "keep")
    assert "重复" not in "".join(rs.assess(keep)["reasons"])


def test_short_single_char_title_not_flagged():
    verdict = rs.assess(_row(title="蛋"))
    assert verdict["title_flagged"] is False
    assert verdict["rating"] == rs.RATING_NORMAL


def test_clean_book_auto_tier():
    verdict = rs.assess(_row())
    assert verdict["tier"] == "auto"
    assert verdict["risk_signals"] == []


def test_watermark_head_goes_review_tier():
    row = _row(head_sample="【小说下载尽在书包CC http://www.bookbao.cc 】")
    verdict = rs.assess(row)
    assert verdict["tier"] == "review"
    assert verdict["risk_signals"]


def test_bad_book_carries_no_risk_tier():
    verdict = rs.assess(_row(chars=800))
    assert verdict["rating"] == rs.RATING_BAD
    assert verdict["risk_signals"] == []
    assert verdict["tier"] == "auto"


def test_zero_padded_file_pushed_one_star():
    # 纯 utf-8 标注、开头乱码样、正文整段填零 -> 识别为填零损坏，压一星
    row = _row(encoding="utf-8", head_sample="���˼�������")
    verdict = rs.assess(row, raw=b"\x00" * 300)
    assert verdict["rating"] == rs.RATING_BAD
    assert any("填零" in r for r in verdict["reasons"])


def test_plain_utf8_mojibake_head_recovered():
    # 编码没标 replace，但开头样本中文占比过低：仍应读正文重解，救回不压档
    raw = "作者：某某\n正文内容正常".encode("gb18030")
    row = _row(encoding="utf-8", head_sample="���˼�������")
    verdict = rs.assess(row, raw=raw)
    assert verdict["rating"] != rs.RATING_BAD
    assert verdict["recovered_encoding"]


def test_no_chapter_normal_head_review_tier():
    # 0 章但开头中文正常：只进复核批提醒，不压档
    row = _row(chapter_count=0, chars=300000,
               head_sample="《我们妖怪不许单身》作者：绣生 晋江VIP2020")
    verdict = rs.assess(row)
    assert verdict["rating"] == rs.RATING_NORMAL
    assert "目录未切出(正文正常)" in verdict["risk_signals"]
