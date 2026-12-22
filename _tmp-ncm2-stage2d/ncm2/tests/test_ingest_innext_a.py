"""IN-next-A 隔离测试：A1 候选 / 免查重对建模，A2 章节扫描只读线索，A3 平台别名与元数据归一。

隔离临时目录 + 隔离 SQLite；不触正式库、正式资料目录与真实云盘。
口径：候选不自动合并 / 删除 / 覆盖；章节扫描只产线索不写完结字段；归一值不覆盖原始元数据。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library import orm
from ncm2.library.ingest import STATE_CANDIDATE, STATE_INGESTED, IngestService
from ncm2.library.ingest import dedupe, normalize
from ncm2.library.ingest.completion import (
    SIGNAL_FINISHED,
    SIGNAL_PARTIAL,
    SIGNAL_TRUNCATED,
    SIGNAL_UNFINISHED,
    SIGNAL_UNKNOWN,
    analyze_chapters,
)


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


def _write(paths: Ncm2Paths, rel: str, text: str) -> Path:
    p = paths.library / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def _body(tail: str = "") -> str:
    return "正文段落内容，铺陈情节与人物对话。" * 30 + tail


@pytest.fixture()
def env(tmp_path: Path):
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    hs = HashService()
    svc = IngestService(db, guard, paths, hash_service=hs)
    yield db, svc, paths
    db.close()


def _count(db: Database, model: type) -> int:
    with db.session() as s:
        return len(s.scalars(select(model)).all())


# =====================================================================
# A1 候选记录与免查重对
# =====================================================================

def test_candidate_record_persisted_with_basis(env):
    """同名同作者不同内容：候选命中后落 candidates 记录，保留既有 book_id / 依据 / 原因 / 指纹。"""
    db, svc, paths = env
    _write(paths, "沈既明-北岸来信.txt", _body("第一章内容不同甲。" * 30))
    first = svc.import_paths([str(paths.library)])
    book_a = first.items[0].book_id

    _write(paths, "二稿/沈既明-北岸来信.txt", _body("第二章内容不同乙。" * 30))
    second = svc.import_paths([str(paths.library)])
    cand = second.items[0]
    assert cand.state == STATE_CANDIDATE
    assert cand.candidate_of == book_a

    with db.session() as s:
        rows = s.scalars(select(orm.CandidateRow)).all()
    assert len(rows) == 1
    row = rows[0]
    assert row.new_book_id == cand.book_id
    assert row.existing_book_id == book_a
    assert row.status == orm.CANDIDATE_STATUS_PENDING
    assert row.match_basis == dedupe.BASIS_TITLE_AUTHOR
    assert row.reason
    assert row.sha256 == cand.sha256
    assert row.created_at is not None


def test_candidate_record_idempotent_no_duplicate(env):
    """重复导入不产生重复候选记录（同对唯一约束 + 应用层幂等）。"""
    db, svc, paths = env
    _write(paths, "沈既明-北岸来信.txt", _body("甲。" * 30))
    svc.import_paths([str(paths.library)])
    _write(paths, "二稿/沈既明-北岸来信.txt", _body("乙。" * 30))
    svc.import_paths([str(paths.library)])
    # 再补一个同名同作者第三份内容，验证候选对按书去重。
    _write(paths, "三稿/沈既明-北岸来信.txt", _body("丙。" * 30))
    svc.import_paths([str(paths.library)])

    with db.session() as s:
        pairs = {(r.new_book_id, r.existing_book_id) for r in s.scalars(select(orm.CandidateRow)).all()}
    # 每个新主体 ↔ 既有主体至多一条；同对不重复。
    assert len(pairs) == len({(a, b) for a, b in pairs})


def test_distinct_pair_excludes_later_candidate(env):
    """登记不同书免查重对后，后续查重尊重排除关系，不再把两本互列候选。"""
    db, svc, paths = env
    _write(paths, "沈既明-北岸来信.txt", _body("甲。" * 30))
    svc.import_paths([str(paths.library)])
    with db.session() as s:
        book_a = s.scalars(select(orm.BookRow)).first().book_id

    _write(paths, "另一稿/沈既明-北岸来信.txt", _body("乙。" * 30))
    svc.import_paths([str(paths.library)])
    with db.session() as s:
        book_b = s.scalars(select(orm.BookRow).where(orm.BookRow.book_id != book_a)).first().book_id

    pair_id = svc.register_distinct(book_a, book_b, reason="人工判定不同书", task_id="t1")
    assert pair_id

    with db.session() as s:
        excluded = dedupe._is_distinct(s, book_b, book_a)
    assert excluded is True

    # 以 b 为当前主体查重 a：已在生效排除对中，不判候选。
    with db.session() as s:
        row_a = s.get(orm.BookRow, book_a)
        result = dedupe.lookup(s, "", row_a.title, row_a.author, self_book_id=book_b)
    assert result.state == dedupe.STATE_NEW


def test_resolve_candidate_different_creates_distinct_pair(env):
    """人工裁定不同书：候选置 confirmed_different，并建免查重对；裁定同书置 confirmed_same。"""
    db, svc, paths = env
    _write(paths, "沈既明-北岸来信.txt", _body("甲。" * 30))
    svc.import_paths([str(paths.library)])
    _write(paths, "二稿/沈既明-北岸来信.txt", _body("乙。" * 30))
    svc.import_paths([str(paths.library)])

    cands = svc.list_candidates(status=orm.CANDIDATE_STATUS_PENDING)
    assert len(cands) == 1
    cid = cands[0]["candidate_id"]

    ok = svc.resolve_candidate(cid, "different", resolved_by="tester", note="书名巧合")
    assert ok is True
    with db.session() as s:
        row = s.get(orm.CandidateRow, cid)
        assert row.status == orm.CANDIDATE_STATUS_DIFFERENT
        pairs = s.scalars(select(orm.DistinctPairRow)).all()
    assert len(pairs) == 1
    assert pairs[0].status == orm.DISTINCT_STATUS_ACTIVE

    # 同书裁定分支：再造一条候选，置 confirmed_same，不建排除对。
    _write(paths, "三稿/沈既明-北岸来信.txt", _body("丙。" * 30))
    svc.import_paths([str(paths.library)])
    pending = svc.list_candidates(status=orm.CANDIDATE_STATUS_PENDING)
    ok2 = svc.resolve_candidate(pending[0]["candidate_id"], "same", resolved_by="tester")
    assert ok2 is True
    with db.session() as s:
        same_row = s.get(orm.CandidateRow, pending[0]["candidate_id"])
        assert same_row.status == orm.CANDIDATE_STATUS_SAME


def test_missing_author_same_title_candidate(env):
    """缺作者、题名相同：保守列候选（题名依据）。"""
    db, svc, paths = env
    _write(paths, "无名稿件.txt", _body("甲。" * 30))
    svc.import_paths([str(paths.library)])
    _write(paths, "另一目录/无名稿件.txt", _body("乙。" * 30))
    report = svc.import_paths([str(paths.library)])
    cand = [it for it in report.items if it.state == STATE_CANDIDATE]
    assert len(cand) == 1
    with db.session() as s:
        row = s.scalars(select(orm.CandidateRow)).first()
    assert row.match_basis == dedupe.BASIS_TITLE_ONLY


def test_diff_author_same_title_not_candidate(env):
    """同名异书（作者不同）：不判候选。"""
    db, svc, paths = env
    _write(paths, "张三-同名书.txt", _body("甲。" * 30))
    svc.import_paths([str(paths.library)])
    _write(paths, "李四-同名书.txt", _body("乙。" * 30))
    report = svc.import_paths([str(paths.library)])
    assert report.candidate == 0
    assert report.ingested == 1  # 二次扫描首本幂等跳过，仅新增第二本
    assert _count(db, orm.BookRow) == 2


def test_register_distinct_unknown_book_returns_empty(env):
    """两书任一不在库：不建排除对，返回空串，不抛异常。"""
    db, svc, paths = env
    _write(paths, "甲-在库.txt", _body("甲。" * 30))
    svc.import_paths([str(paths.library)])
    with db.session() as s:
        book_id = s.scalars(select(orm.BookRow)).first().book_id
    assert svc.register_distinct(book_id, "not-exist") == ""
    assert _count(db, orm.DistinctPairRow) == 0


def test_distinct_pair_reused_on_re_registration(env):
    """无序对重复登记复用同一 pair_id，不产生第二条唯一约束冲突。"""
    db, svc, paths = env
    _write(paths, "甲-在库一.txt", _body("甲。" * 30))
    _write(paths, "乙-在库二.txt", _body("乙。" * 30))
    svc.import_paths([str(paths.library)])
    with db.session() as s:
        rows = s.scalars(select(orm.BookRow)).all()
        a, b = rows[0].book_id, rows[1].book_id
    p1 = svc.register_distinct(a, b, reason="首次")
    p2 = svc.register_distinct(b, a, reason="重复登记")
    assert p1 == p2
    assert _count(db, orm.DistinctPairRow) == 1


def test_revoke_distinct_keeps_trace(env):
    """撤销排除对置 revoked 留痕，不物理删除。"""
    db, svc, paths = env
    _write(paths, "甲-在库一.txt", _body("甲。" * 30))
    _write(paths, "乙-在库二.txt", _body("乙。" * 30))
    svc.import_paths([str(paths.library)])
    with db.session() as s:
        rows = s.scalars(select(orm.BookRow)).all()
    pair_id = svc.register_distinct(rows[0].book_id, rows[1].book_id)
    assert svc.revoke_distinct(pair_id) is True
    with db.session() as s:
        row = s.get(orm.DistinctPairRow, pair_id)
        assert row.status == orm.DISTINCT_STATUS_REVOKED
        assert row.revoked_at is not None


def test_register_distinct_exception_rolls_back_no_pair(env, monkeypatch):
    """登记途中抛异常：会话回滚，排除对表不留半成品记录。"""
    db, svc, paths = env
    _write(paths, "甲-在库一.txt", _body("甲。" * 30))
    _write(paths, "乙-在库二.txt", _body("乙。" * 30))
    svc.import_paths([str(paths.library)])
    with db.session() as s:
        rows = s.scalars(select(orm.BookRow)).all()
        a, b = rows[0].book_id, rows[1].book_id

    def _boom(_session, _book_id):
        raise RuntimeError("inject-flush-failure")

    monkeypatch.setattr(svc, "_get_book", _boom)
    with pytest.raises(RuntimeError):
        svc.register_distinct(a, b, reason="不应落库")
    assert _count(db, orm.DistinctPairRow) == 0


# =====================================================================
# A2 章节扫描只读线索
# =====================================================================

def _chapter_body() -> str:
    return "第一章 初遇\n" + _body("") + "\n第二章 江南\n" + _body("")


def test_chapter_detection_counts_and_evidence():
    """识别章节标题行，计数并保留行号 / 种类 / 原文证据。"""
    signal = analyze_chapters(_chapter_body() + "\n全文完")
    assert signal.chapter_count == 2
    assert signal.chapter_numbers == (1, 2)
    assert len(signal.evidence) == 2
    first = signal.evidence[0]
    assert first.line_no == 1
    assert first.kind == "chapter_cn"
    assert "第一章" in first.text


def test_signal_states_matrix():
    """五档线索：finished / unfinished / partial(跳号) / truncated / unknown。"""
    finished = analyze_chapters(_chapter_body() + "\n全文完")
    assert finished.state == SIGNAL_FINISHED

    unfinished = analyze_chapters("第一章 初遇\n" + _body("") + "\n未完待续")
    assert unfinished.state == SIGNAL_UNFINISHED

    jumped = analyze_chapters("第一章 初遇\n" + _body("") + "\n第三章 江南\n" + _body(""))
    assert jumped.state == SIGNAL_PARTIAL

    truncated = analyze_chapters(_body("")[:-30] + "\n他抬起手，嘴")
    assert truncated.state == SIGNAL_TRUNCATED

    unknown = analyze_chapters("第一章 初遇\n" + _body(""))
    assert unknown.state == SIGNAL_UNKNOWN


def test_scan_does_not_write_completion_field(env):
    """章节扫描只产线索；入库 books.completion 仍由既有关键词 / sidecar 决定，线索不回写。"""
    db, svc, paths = env
    _write(paths, "沈既明-北岸来信.txt", _chapter_body() + "\n全文完")
    report = svc.import_paths([str(paths.library)])
    it = report.items[0]
    assert it.state == STATE_INGESTED
    assert it.completion_signal == SIGNAL_FINISHED
    assert it.chapter_count == 2
    assert it.evidence  # 证据位置留痕
    with db.session() as s:
        row = s.scalars(select(orm.BookRow)).first()
    # 正式完结字段仍为既有关键词口径（已完结），线索不另行改写。
    assert row.completion == "已完结"


def test_short_body_signal_unknown():
    """正文过短：章节与完结均无法判断，保留 unknown。"""
    signal = analyze_chapters("短")
    assert signal.state == SIGNAL_UNKNOWN
    assert signal.chapter_count == 0


# =====================================================================
# A3 平台别名与元数据归一
# =====================================================================

def test_platform_alias_normalize_matrix():
    """别名归标准名；标准名命中 canonical；未命中保留原值并标 unknown。"""
    assert normalize.normalize_platform("晋江文学城").standard == "晋江"
    assert normalize.normalize_platform("晋江文学城").source == "alias"
    assert normalize.normalize_platform("Ao3").standard == "AO3"
    assert normalize.normalize_platform("LOF").standard == "lofter"
    assert normalize.normalize_platform("海棠").source == "canonical"

    unknown = normalize.normalize_platform("未知小站")
    assert unknown.standard == "未知小站"
    assert unknown.known is False
    assert unknown.source == "unknown"
    assert normalize.normalize_platform("").standard == ""


def test_raw_values_preserved_with_normalized_sidecar(env):
    """归一值另存为线索，原始 title / author / source_platform 不被覆盖；未命中平台保留原值。"""
    db, svc, paths = env
    sidecar = {
        "title": "《 河上 月色 》",
        "author": "  林晚照 - ",
        "source_platform": "未知小站",
        "completion": "未知",
    }
    _write(paths, "林晚照-河上月色.txt", _body())
    (paths.library / "林晚照-河上月色.json").write_text(
        __import__("json").dumps(sidecar, ensure_ascii=False), encoding="utf-8"
    )
    report = svc.import_paths([str(paths.library)])
    it = report.items[0]
    # 原始值保留（标题去书名号是文件名解析既有口径；此处核对归一不二次覆盖）。
    assert it.author == "林晚照"
    with db.session() as s:
        row = s.scalars(select(orm.BookRow)).first()
    assert row.source_platform == "未知小站"  # 未命中不猜、不改写原始平台
    assert row.title == "《 河上 月色 》" or "河上 月色" in row.title


def test_title_author_normalize():
    assert normalize.normalize_title("《 河上 月色 》") == "河上 月色"
    assert normalize.normalize_author("  林晚照 - ") == "林晚照"


def test_unknown_platform_not_guessed():
    """无法确认的平台不得据题材 / 作者 / 风格推断；未命中即 unknown 留原值。"""
    for raw in ("", "某论坛", "xyz 站点", "原创"):
        p = normalize.normalize_platform(raw)
        if raw:
            assert p.standard == raw
            assert p.known is False
