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
    write_file: bool = True,
) -> Path | str:
    """播种一本在册候选。

    ``source_path=""`` 表示台账无本地路径；``write_file=False`` 只记台账不落盘。
    """
    lib_dir = paths.library
    if source_path is None:
        target: Path | str = lib_dir / f"{book_id}.txt"
    elif source_path == "":
        target = ""
    else:
        target = Path(source_path)

    body_bytes = raw if raw is not None else body.encode(encoding)
    if target and write_file:
        Path(target).parent.mkdir(parents=True, exist_ok=True)
        Path(target).write_bytes(body_bytes)
    digest = sha256 or hashlib.sha256(body_bytes).hexdigest()
    original_name = Path(str(target)).name if target else ""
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
            parent_version_id="", original_name=original_name, task_id=None,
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


# ---- R1-1-R1 定向修复：单本副本识别 / 头尾采样 / 空与填零区分 / 缺正文分层 ----


def test_scan_one_detects_duplicate_copy_across_library(db, svc, paths):
    """单本扫描必须按全库同 SHA256 聚合识别副本，正本选择规则与批量一致。"""
    same = hashlib.sha256(_LONG.encode("utf-8")).hexdigest()
    _seed(db, paths, book_id="q-a", sha256=same)
    _seed(db, paths, book_id="q-b", sha256=same)

    keep = svc.scan_one("q-a")
    copy = svc.scan_one("q-b")
    assert keep.dup == models.DUP_KEEP
    assert keep.rating == models.RATING_NORMAL
    assert copy.dup == models.DUP_COPY
    assert copy.rating == models.RATING_CANDIDATE
    assert any(x.startswith("重复副本") for x in copy.reasons)


def test_large_file_tail_sample_read_from_real_end(db, svc, paths):
    """超过开头预算的大文件：尾部样本取自真实末尾，不能把前 64KB 当作整份正文。"""
    head_fill = "正文铺陈情节、人物对话与场景描写，推动故事向前发展。" * 3000
    tail_marker = "本书由书友上传分享。"
    raw = (head_fill + tail_marker).encode("utf-8")
    assert len(raw) > 64 * 1024  # 触发头尾分段读取
    _seed(db, paths, book_id="big1", raw=raw, chars=20000, chapter_count=5)

    r = svc.scan_one("big1")
    assert r.readable is True
    assert r.rating == models.RATING_NORMAL
    # 标识只出现在真实末尾：命中即说明 tail 取自文件末尾，而非开头预算段。
    assert "头尾含共享上传标识" in r.risk_signals


def test_zero_byte_file_not_treated_as_zero_filled(db, svc, paths):
    """零字节空文件独立记录原因，不按填零损坏压档，保守进人工复核。"""
    _seed(db, paths, book_id="empty1", raw=b"", chars=3000, chapter_count=4)
    r = svc.scan_one("empty1")
    assert r.readable is False
    assert any(x.startswith("空文件") for x in r.reasons)
    assert not any(x.startswith("正文填零损坏") for x in r.reasons)
    assert r.rating == models.RATING_UNRATED
    assert r.disposition == models.RATING_DISP_SUSPECT
    assert r.tier == models.RATING_TIER_REVIEW


def test_all_zero_file_is_zero_filled_candidate(db, svc, paths):
    """非空但全零正文：保留填零损坏判定，落待删候选。"""
    _seed(db, paths, book_id="zero1", raw=b"\x00" * 4000, chars=3000, chapter_count=4)
    r = svc.scan_one("zero1")
    assert r.rating == models.RATING_CANDIDATE
    assert any(x.startswith("正文填零损坏") for x in r.reasons)
    assert r.disposition == models.RATING_DISP_AUTO_DELETE


def test_missing_local_path_goes_to_review_not_auto(db, svc, paths):
    """无本地正文记录：无正文证据不得标 auto，进人工复核层并记录原因。"""
    _seed(db, paths, book_id="nopath1", source_path="", write_file=False)
    r = svc.scan_one("nopath1")
    assert r.readable is False
    assert r.disposition == models.RATING_DISP_SUSPECT
    assert r.tier == models.RATING_TIER_REVIEW
    assert "无本地当前版本文件记录" in r.evidence_location


def test_nonexistent_local_path_goes_to_review(db, svc, paths):
    """台账路径存在但磁盘文件缺失：保守进人工复核，不标自动洗。"""
    missing = paths.library / "not-exist.txt"
    _seed(db, paths, book_id="lost1", source_path=str(missing), write_file=False)
    r = svc.scan_one("lost1")
    assert r.readable is False
    assert r.disposition == models.RATING_DISP_SUSPECT
    assert r.tier == models.RATING_TIER_REVIEW
    assert "本地文件缺失" in r.evidence_location


class _RejectPolicy:
    """桩策略：路径复核一律拒绝，模拟安全策略拦截。"""

    def resolve_read(self, path):  # noqa: D401
        from ncm2.library.ingest.source_policy import SourcePolicyError
        raise SourcePolicyError("策略拒绝访问")


def test_policy_rejected_path_goes_to_review(tmp_path, db, paths):
    """读取被安全策略拒绝：记录拒绝原因，进人工复核，不标 auto。"""
    from ncm2.library.rating_scan_service import RatingScanService
    reject_svc = RatingScanService(db, paths, read_policy=_RejectPolicy())
    _seed(db, paths, book_id="deny1")
    r = reject_svc.scan_one("deny1")
    assert r.readable is False
    assert r.disposition == models.RATING_DISP_SUSPECT
    assert r.tier == models.RATING_TIER_REVIEW
    assert "策略拒绝" in r.evidence_location


# ---- R1-1-R2 定向修复：整份全零判定 / 待确认识别 / 零字节不过短 ----


def test_large_head_zero_then_body_not_zero_filled(db, svc, paths):
    """开头 64KB 全零、后续存在正常正文：不能仅凭开头样本判全书填零损坏。"""
    head_zero = b"\x00" * (64 * 1024)
    body = "后续正常正文段落，人物对话与情节描写，推动故事向前发展。" * 40
    raw = head_zero + body.encode("utf-8")
    assert len(raw) > 64 * 1024  # 触发头尾分段读取
    _seed(db, paths, book_id="hz1", raw=raw, chars=8000, chapter_count=5)

    r = svc.scan_one("hz1")
    assert not any(x.startswith("正文填零损坏") for x in r.reasons)


def test_large_all_zero_file_is_zero_filled_candidate(db, svc, paths):
    """真正全零的大文件（超过开头预算）：保留填零损坏判定，落待删候选。"""
    raw = b"\x00" * (64 * 1024 + 2000)
    assert len(raw) > 64 * 1024
    _seed(db, paths, book_id="zbig", raw=raw, chars=3000, chapter_count=4)

    r = svc.scan_one("zbig")
    assert r.rating == models.RATING_CANDIDATE
    assert any(x.startswith("正文填零损坏") for x in r.reasons)
    assert r.disposition == models.RATING_DISP_AUTO_DELETE


def test_scan_one_distinguish_missing_pending_normal(db, svc, paths):
    """scan_one 区分真实不存在 / 待确认 / 正常可扫描；批量仍排除待确认。"""
    # 1) 真实不存在。
    miss = svc.scan_one("nope-xxx")
    assert miss.rating == models.RATING_UNRATED
    assert miss.disposition == models.RATING_DISP_SUSPECT
    assert miss.readable is False
    assert any(x.startswith("资料不存在") for x in miss.reasons)

    # 2) 存在但待确认：不参与定级扫描，返回明确待确认状态。
    _seed(db, paths, book_id="pend1")
    with db.session() as s:
        s.get(BookRow, "pend1").needs_confirm = True
    pend = svc.scan_one("pend1")
    assert pend.rating == models.RATING_UNRATED
    assert pend.disposition == models.RATING_DISP_SUSPECT
    assert pend.tier == models.RATING_TIER_REVIEW
    assert pend.readable is False
    assert any(x.startswith("待确认资料") for x in pend.reasons)

    # 批量扫描仍按既有规则排除待确认资料。
    assert [r.book_id for r in svc.scan()] == []

    # 3) 正常可扫描。
    _seed(db, paths, book_id="ok1")
    ok = svc.scan_one("ok1")
    assert ok.rating == models.RATING_NORMAL
    assert ok.readable is True
    # 批量只纳入正常候选，不纳入待确认。
    assert [r.book_id for r in svc.scan()] == ["ok1"]


def test_zero_byte_file_chars_zero_not_short_auto(db, svc, paths):
    """零字节空文件（chars=0）：不凭 chars 进过短自动待删档，保留空文件原因并进复核。"""
    _seed(db, paths, book_id="empty0", raw=b"", chars=0, chapter_count=0)
    r = svc.scan_one("empty0")
    assert r.readable is False
    assert any(x.startswith("空文件") for x in r.reasons)
    assert not any(x.startswith("正文填零损坏") for x in r.reasons)
    assert not any(x.startswith("过短残篇") for x in r.reasons)
    assert r.rating == models.RATING_UNRATED
    assert r.disposition == models.RATING_DISP_SUSPECT
    assert r.tier == models.RATING_TIER_REVIEW


def test_integrity_check_failure_not_auto_delete(db, svc, paths, monkeypatch):
    """头读取成功但全零完整性检查中途失败：证据未知，不凭 chars 判过短 / 自动待删。

    chars 设为小于 1500；`_is_all_zero` 模拟 OSError。最终不得进 AUTO_DELETE，
    必须进人工复核层，并记录完整性检查失败原因。
    """
    _seed(db, paths, book_id="integ1", chars=100, chapter_count=1)

    def _boom(p):  # noqa: D401 - 模拟整份完整性读取中途失败
        raise OSError("模拟完整性检查中途读取失败")

    monkeypatch.setattr(svc, "_is_all_zero", _boom)
    r = svc.scan_one("integ1")

    assert r.readable is False
    assert r.disposition != models.RATING_DISP_AUTO_DELETE
    assert r.disposition == models.RATING_DISP_SUSPECT
    assert r.tier == models.RATING_TIER_REVIEW
    assert not any(x.startswith("过短残篇") for x in r.reasons)
    assert not any(x.startswith("正文填零损坏") for x in r.reasons)
    assert "完整性检查失败" in r.evidence_location
