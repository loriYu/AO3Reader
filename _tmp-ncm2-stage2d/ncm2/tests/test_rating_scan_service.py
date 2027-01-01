"""分级打星只读扫描（dry-run）隔离验收测试。

覆盖（对齐 NCM1 ``rating_scan`` 口径与五态总表 §10.2）：
- 普通铺底：充足正文 + 有作者有标签 → 两星普通，auto 分层；
- 书名存疑：空书名 → 未评 / 存疑批，暂不定级；
- 过短残篇：字数低于阈值 → 待删候选；
- 重复副本：同哈希聚合，正本留 keep，副本标 copy 进待删候选；
- 编码可救回：GB18030 中文换码成功 → 普通铺底，不压档；
- 乱码不可救：低可靠二进制 → 待删候选；
- 填零损坏：正文全零 → 待删候选；
- 作者标签双缺：两星普通但 review 分层；
- 只读保证：扫描前后 rating / author_pending / title_flagged / source_platform 不变，
  文件字节与数量不变；不产生三星重点档；
- summarize 计数口径；scan_one 资料不存在保守存疑。

全程 tmp_path 隔离 SQLite + 隔离资料目录；不接正式库 / 正式资料目录 / 云端，
不调用 Writer，不触发归档、清洗、覆盖或删除。
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import select

from ncm2.config import Ncm2Paths
from ncm2.db.database import Database
from ncm2.library import models
from ncm2.library.orm import BookRow, BookVersionRow, VERSION_STATUS_CURRENT
from ncm2.library.rating_scan_service import RatingScanService, SHORT_CHARS


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


def _env(tmp_path: Path):
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    svc = RatingScanService(db, paths)
    return db, svc, paths


@pytest.fixture()
def env(tmp_path: Path):
    return _env(tmp_path)


@pytest.fixture()
def db(env):
    return env[0]


@pytest.fixture()
def svc(env):
    return env[1]


@pytest.fixture()
def paths(env):
    return env[2]


_LONG = "这是正文段落，铺陈情节、人物对话与场景描写，推动故事向前发展。" * 60


def _seed(
    db: Database,
    paths: Ncm2Paths,
    *,
    book_id: str,
    title: str = "测试书名",
    author: str = "测试作者",
    tags: str = '[{"g": "题材", "t": "玄幻"}]',
    body: str = _LONG,
    raw: bytes | None = None,
    chars: int | None = None,
    chapter_count: int = 5,
    sha256: str | None = None,
    encoding: str = "utf-8",
    source_path: str | None = None,
) -> Path:
    lib_dir = paths.library
    target = Path(source_path) if source_path else lib_dir / f"{book_id}.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    if raw is not None:
        target.write_bytes(raw)
        body_bytes = raw
    else:
        body_bytes = body.encode(encoding)
        target.write_bytes(body_bytes)
    digest = sha256 or hashlib.sha256(body_bytes).hexdigest()
    with db.session() as s:
        s.add(BookRow(
            book_id=book_id, title=title, author=author, sort_title=title,
            sort_author=author, summary="", tags=tags, series="", completion="未知",
            rating=0, confirmed=False, needs_confirm=False, source_platform="",
            body_cleaned=False, title_flagged=False, author_pending=False,
            created_at=datetime.now(), updated_at=datetime.now(),
        ))
        s.add(BookVersionRow(
            version_id=f"{book_id}-v1", book_id=book_id, source_path=str(target),
            sha256=digest, size=len(body_bytes),
            chars=chars if chars is not None else len(body),
            chapter_count=chapter_count, last_chapter="第五章 末章",
            status=VERSION_STATUS_CURRENT, relation="initial", basis="测试留痕",
            parent_version_id="", original_name=target.name, task_id=None,
            created_at=datetime.now(),
        ))
    return target


def _row_snapshot(db: Database) -> dict[str, tuple[int, int, bool, bool, str]]:
    snap: dict[str, tuple[int, int, bool, bool, str]] = {}
    with db.session() as s:
        for r in s.scalars(select(BookRow)).all():
            snap[r.book_id] = (
                int(r.rating or 0), int(r.author_pending),
                bool(r.title_flagged), bool(r.author_pending), r.source_platform or "",
            )
    return snap


def _file_snapshot(paths: Ncm2Paths) -> dict[str, tuple[int, str]]:
    snap: dict[str, tuple[int, str]] = {}
    for p in paths.library.rglob("*"):
        if p.is_file():
            data = p.read_bytes()
            snap[str(p.relative_to(paths.library))] = (
                len(data), hashlib.sha256(data).hexdigest(),
            )
    return snap


def test_normal_plain_book_is_rating_normal_auto(db, svc, paths):
    _seed(db, paths, book_id="b1")
    before = _row_snapshot(db)
    files_before = _file_snapshot(paths)

    results = svc.scan()
    assert len(results) == 1
    r = results[0]
    assert r.rating == models.RATING_NORMAL
    assert r.disposition == models.RATING_DISP_NORMAL
    assert r.tier == models.RATING_TIER_AUTO
    assert r.dup == ""
    assert r.readable is True
    assert "普通铺底" in r.reasons

    assert _row_snapshot(db) == before
    assert _file_snapshot(paths) == files_before


def test_blank_title_is_pending_suspect(db, svc, paths):
    _seed(db, paths, book_id="b2", title="   ")
    results = svc.scan()
    assert len(results) == 1
    r = results[0]
    assert r.rating == models.RATING_UNRATED
    assert r.disposition == models.RATING_DISP_SUSPECT
    assert r.title_flagged is True
    assert "书名存疑待核" in r.reasons


def test_short_book_is_candidate(db, svc, paths):
    short = "很短的几段话。" * 3
    _seed(db, paths, book_id="b3", body=short, chars=len(short), chapter_count=1)
    results = svc.scan()
    r = results[0]
    assert r.chars < SHORT_CHARS
    assert r.rating == models.RATING_CANDIDATE
    assert r.disposition == models.RATING_DISP_AUTO_DELETE
    assert any(x.startswith("过短残篇") for x in r.reasons)


def test_duplicate_copy_flagged_candidate_keep_kept(db, svc, paths):
    same = hashlib.sha256(_LONG.encode("utf-8")).hexdigest()
    _seed(db, paths, book_id="b-a", sha256=same)
    _seed(db, paths, book_id="b-b", sha256=same)

    results = svc.scan()
    by = {r.book_id: r for r in results}
    assert by["b-a"].dup == models.DUP_KEEP
    assert by["b-b"].dup == models.DUP_COPY
    assert by["b-b"].rating == models.RATING_CANDIDATE
    assert any(x.startswith("重复副本") for x in by["b-b"].reasons)
    # 正本不因副本存在而压档。
    assert by["b-a"].rating == models.RATING_NORMAL


def test_gb18030_recovered_not_penalized(db, svc, paths):
    raw = _LONG.encode("gb18030")
    _seed(db, paths, book_id="b4", raw=raw, encoding="gb18030")
    results = svc.scan()
    r = results[0]
    assert r.rating == models.RATING_NORMAL
    assert r.encoding_recovered is True
    assert any("编码可重探" in x for x in r.reasons)
    assert not any(x.startswith("乱码不可救") for x in r.reasons)


def test_garbled_binary_is_candidate(db, svc, paths):
    raw = bytes(range(128, 256)) * 24
    _seed(db, paths, book_id="b5", raw=raw, chars=3000, chapter_count=4)
    results = svc.scan()
    r = results[0]
    assert r.rating == models.RATING_CANDIDATE
    assert any(x.startswith("乱码不可救") for x in r.reasons)


def test_zero_filled_body_is_candidate(db, svc, paths):
    _seed(db, paths, book_id="b6", raw=b"\x00" * 4000, chars=3000, chapter_count=4)
    results = svc.scan()
    r = results[0]
    assert r.rating == models.RATING_CANDIDATE
    assert any(x.startswith("正文填零损坏") for x in r.reasons)


def test_author_tags_both_missing_is_review_tier(db, svc, paths):
    _seed(db, paths, book_id="b7", author="", tags="[]")
    results = svc.scan()
    r = results[0]
    assert r.rating == models.RATING_NORMAL
    assert r.tier == models.RATING_TIER_REVIEW
    assert "作者标签双缺" in r.risk_signals
    assert r.author_pending is True


def test_scan_does_not_produce_focus_rating(db, svc, paths):
    _seed(db, paths, book_id="b8")
    results = svc.scan()
    assert all(r.rating != models.RATING_FOCUS for r in results)


def test_summarize_counts_mixed(db, svc, paths):
    _seed(db, paths, book_id="n1")
    short = "短。" * 2
    _seed(db, paths, book_id="n2", body=short, chars=len(short), chapter_count=1)
    _seed(db, paths, book_id="n3", title="")
    results = svc.scan()
    summary = svc.summarize(results)
    assert summary["total"] == 3
    assert summary["by_rating"][models.RATING_NORMAL] == 1
    assert summary["by_rating"][models.RATING_CANDIDATE] == 1
    assert summary["by_rating"][models.RATING_UNRATED] == 1
    assert summary["title_flagged"] == 1


def test_scan_one_missing_book_suspect(db, svc):
    r = svc.scan_one("missing")
    assert r.rating == models.RATING_UNRATED
    assert r.disposition == models.RATING_DISP_SUSPECT


def test_pending_books_excluded_from_candidates(db, svc, paths):
    _seed(db, paths, book_id="p1")
    with db.session() as s:
        row = s.get(BookRow, "p1")
        row.needs_confirm = True
    results = svc.scan()
    assert results == []
