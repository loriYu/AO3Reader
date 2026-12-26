"""资料正文只读预览服务隔离验收测试。

覆盖：本地当前版本 TXT 首尾样例读取、编码识别、缺失 / 越界 / 无记录 / 空文件等
fail-closed 情形，以及版本记录回退到文件记录路径。全程 ``tmp_path`` 隔离库 +
隔离资料目录；不连接真实库 / 正式资料目录 / 云端，不写库、不动文件。
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ncm2.db.database import Database  # noqa: E402
from ncm2.library.orm import BookFileRow, BookRow, BookVersionRow  # noqa: E402
from ncm2.library.preview_service import PreviewService  # noqa: E402


def _make_paths(tmp_path: Path) -> SimpleNamespace:
    return SimpleNamespace(
        library=tmp_path / "Library",
        archive=tmp_path / "Archive",
        temp=tmp_path / "Temp",
    )


def _make_db(tmp_path: Path) -> Database:
    db = Database(tmp_path / "preview.db")
    db.create_all()
    return db


def _seed_book(s, book_id: str, source_path: str, with_version: bool = True) -> None:
    s.add(BookRow(
        book_id=book_id, title="预览样例", author="作者", sort_title="预览样例",
        sort_author="作者", summary="", tags="", series="", completion="未知",
        rating=0, confirmed=False, needs_confirm=False, source_platform="测试",
        body_cleaned=False, title_flagged=False, author_pending=False,
        created_at=datetime.now(), updated_at=datetime.now(),
    ))
    if with_version:
        s.add(BookVersionRow(
            version_id=f"{book_id}-v1", book_id=book_id, source_path=source_path,
            sha256="a" * 64, size=0, status="current", relation="initial",
            basis="测试", parent_version_id="", original_name="sample.txt",
            task_id=None, chars=100, chapter_count=1, last_chapter="",
            created_at=datetime.now(),
        ))
    else:
        s.add(BookFileRow(
            file_id=f"{book_id}-f1", book_id=book_id, source_path=source_path,
            sha256="a" * 64, size=0, original_name="sample.txt",
            chars=100, chapter_count=1, last_chapter="",
            created_at=datetime.now(), updated_at=datetime.now(),
        ))


def _write(path: Path, text: str, encoding: str = "utf-8") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding=encoding)


def test_utf8_small_file_head_readable(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    paths = _make_paths(tmp_path)
    fixture = paths.library / "one.txt"
    _write(fixture, "第一章 开头标题\n正文内容平实展开。\n")
    with db.session() as s:
        _seed_book(s, "p1", str(fixture))

    svc = PreviewService(db, paths)
    result = svc.preview("p1")

    assert result.ok is True
    assert result.reliable is True
    assert result.encoding == "utf-8"
    assert "开头标题" in result.head
    assert "正文内容" in result.head
    assert result.tail == ""
    assert result.size > 0


def test_utf8_large_file_tail_present(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    paths = _make_paths(tmp_path)
    fixture = paths.library / "big.txt"
    body = "第 %d 章 填充内容\n" % 1
    lines = [("第 %d 章 填充内容\n" % i) for i in range(1, 4000)]
    lines.append("最后一章 全书终\n")
    _write(fixture, "".join(lines))

    with db.session() as s:
        _seed_book(s, "p2", str(fixture))

    svc = PreviewService(db, paths)
    result = svc.preview("p2")

    assert result.ok is True
    assert "填充内容" in result.head
    assert "全书终" in result.tail


def test_gbk_content_decoded_readable(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    paths = _make_paths(tmp_path)
    fixture = paths.library / "gbk.txt"
    text = "第一章 山河故人\n山海之间，故人来信。\n"
    fixture.parent.mkdir(parents=True, exist_ok=True)
    fixture.write_bytes(text.encode("gb18030"))

    with db.session() as s:
        _seed_book(s, "p3", str(fixture))

    svc = PreviewService(db, paths)
    result = svc.preview("p3")

    assert result.ok is True
    assert result.encoding == "gb18030"
    assert result.reliable is True
    assert "山河故人" in result.head
    assert "故人来信" in result.head


def test_missing_local_file_not_ok(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    paths = _make_paths(tmp_path)
    fixture = paths.library / "missing.txt"
    with db.session() as s:
        _seed_book(s, "p4", str(fixture))

    svc = PreviewService(db, paths)
    result = svc.preview("p4")

    assert result.ok is False
    assert result.reliable is False
    assert "缺失" in result.note


def test_path_outside_guard_rejected(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    paths = _make_paths(tmp_path)
    outside = "/etc/hostname" if Path("/etc/hostname").exists() else str(tmp_path / "outside.txt")
    if not Path("/etc/hostname").exists():
        Path(outside).write_text("x")
    with db.session() as s:
        _seed_book(s, "p5", outside)

    svc = PreviewService(db, paths)
    result = svc.preview("p5")

    assert result.ok is False
    assert "路径复核拒绝" in result.note


def test_no_record_not_ok(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    paths = _make_paths(tmp_path)
    svc = PreviewService(db, paths)

    result = svc.preview("nope")

    assert result.ok is False
    assert "无本地文件记录" in result.note


def test_empty_file_served_empty(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    paths = _make_paths(tmp_path)
    fixture = paths.library / "empty.txt"
    _write(fixture, "")
    with db.session() as s:
        _seed_book(s, "p6", str(fixture))

    svc = PreviewService(db, paths)
    result = svc.preview("p6")

    assert result.ok is True
    assert result.head == ""
    assert result.tail == ""


def test_fallback_to_file_record_path(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    paths = _make_paths(tmp_path)
    fixture = paths.library / "fallback.txt"
    _write(fixture, "仅文件记录路径的样例文本\n")
    with db.session() as s:
        _seed_book(s, "p7", str(fixture), with_version=False)

    svc = PreviewService(db, paths)
    result = svc.preview("p7")

    assert result.ok is True
    assert "样例文本" in result.head


def test_blank_book_id_not_ok(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    paths = _make_paths(tmp_path)
    svc = PreviewService(db, paths)

    result = svc.preview("")

    assert result.ok is False
    assert "缺少资料标识" in result.note
