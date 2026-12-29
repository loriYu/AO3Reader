"""P3-B-2：G2 简介/标签批量重抽 + G7 后台完结扫描任务化隔离验收测试。

装配隔离 SQLite + 虚构夹具，调用真实生产链路：
- :class:`ReextractService`（只读候选 → 受控预览/应用，复用 Writer/准入/审计/乐观并发）；
- :class:`CompletionBatchService`（只读扫描 + 委派 ``PendingService.confirm_completion``）；
- :class:`CompletionScanService` 经任务中心 handler 落定结果并可重启回看。

全程不连正式库、正式资料目录或云端；不触碰缤纷 S3；RAR/7z/EPUB 等保持 unsupported。
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from ncm2.core.hash_service import HashService  # noqa: E402
from ncm2.core.path_guard import PathGuard  # noqa: E402
from ncm2.db.database import Database  # noqa: E402
from ncm2.library import models, tags as tags_mod  # noqa: E402
from ncm2.library.ingest import intro_clean  # noqa: E402
from ncm2.library.completion_batch_service import CompletionBatchService  # noqa: E402
from ncm2.library.completion_scan_handler import build_completion_scan_handler  # noqa: E402
from ncm2.library.completion_scan_service import CompletionScanService  # noqa: E402
from ncm2.library.orm import BookFileRow, BookRow  # noqa: E402
from ncm2.library.pending_service import PendingService  # noqa: E402
from ncm2.library.preview_service import PreviewService  # noqa: E402
from ncm2.library.reextract_service import (  # noqa: E402
    ReextractService, TAG_PROTECTED,
)
from ncm2.library.writer import LibraryWriter  # noqa: E402
from ncm2.security.audit_service import AuditService  # noqa: E402
from ncm2.security.entry_point import ProtectedOperationEntry  # noqa: E402
from ncm2.security.issuer import PermitIssuer  # noqa: E402
from ncm2.security.sec_context import SecurityContext  # noqa: E402
from ncm2.tasks import TaskRepository, TaskScheduler, TaskStatus  # noqa: E402

B1 = "a10000000000000000000000000001"
B2 = "a10000000000000000000000000002"
B3 = "a10000000000000000000000000003"

CLEAN_BODY = (
    "第一章 开场\n"
    "现代都市 治愈救赎 破镜重圆\n"
    "这是一段足够长的剧情梗概，描写人物命运与故事走向，不含任何引流线索。"
)
LONG_BODY = "这是正文段落，铺陈情节、人物对话与场景描写，推动故事向前发展。" * 8
AD_BODY = "加微信 vx: abcdefgh 加群领资源\nQQ群：123456789 扫码进群拿资源"
EMPTY_TAG_BODY = "这是一段普通的剧情梗概，讲述人物在日常中的经历与选择，没有可识别的题材标签。"


class _Paths:
    def __init__(self, root: Path):
        self.root = root
        self.library = root / "library"
        self.archive = root / "archive"
        self.temp = root / "temp"
        for p in (self.library, self.archive, self.temp):
            p.mkdir(parents=True, exist_ok=True)


def _make_entry(tmp: Path, db: Database) -> ProtectedOperationEntry:
    guard = PathGuard([tmp / "library", tmp / "archive", tmp / "temp"])
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    return ProtectedOperationEntry(
        guard, HashService(), issuer, ctx, tmp / "archive",
        database=db, isolated_test=True,
    )


def _seed_book(db: Database, paths: _Paths, *, book_id: str, original_name: str,
               title: str, author: str, summary: str = "", tags: str = "",
               completion: str = models.COMPLETION_UNKNOWN, body: str = CLEAN_BODY) -> None:
    fpath = paths.library / f"{book_id}.txt"
    raw = body.encode("utf-8")
    fpath.write_bytes(raw)
    sha = HashService.hash_bytes(raw)
    now = datetime.now()
    with db.session() as s:
        s.add(BookRow(
            book_id=book_id, title=title, author=author, sort_title=title,
            sort_author=author, summary=summary, tags=tags, series="",
            completion=completion, rating=0, confirmed=True, needs_confirm=False,
            source_platform="测试", body_cleaned=False, title_flagged=False,
            author_pending=False, created_at=now, updated_at=now,
        ))
        s.add(BookFileRow(
            file_id=f"{book_id}-f1", book_id=book_id,
            source_path=str(fpath), sha256=sha, size=len(raw),
            original_name=original_name, chars=len(body), chapter_count=1,
            last_chapter="第一章", created_at=now, updated_at=now,
        ))


@pytest.fixture()
def env(tmp_path: Path):
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    paths = _Paths(tmp_path)
    entry = _make_entry(tmp_path, db)
    writer = LibraryWriter(db, entry)
    preview = PreviewService(db, paths)
    reextract = ReextractService(db, writer, preview_service=preview)
    pending = PendingService(db, audit=AuditService(db))
    scan_svc = CompletionScanService(db, paths)
    batch = CompletionBatchService(db, pending, scan_service=scan_svc)
    yield db, paths, reextract, pending, batch, writer, scan_svc
    db.close()


def _row(db: Database, book_id: str) -> BookRow:
    with db.session() as s:
        return s.get(BookRow, book_id)


# ==================================================================
# G2 只读候选
# ==================================================================

def test_reextract_scan_summary_and_tags_readonly(env):
    db, paths, reextract, *_ = env
    _seed_book(db, paths, book_id=B1, original_name="现代 治愈 救赎 书.txt",
               title="书一", author="甲")
    before = _row(db, B1)
    candidates = reextract.scan([B1])
    assert len(candidates) == 1
    cand = candidates[0]
    assert cand.readable is True
    assert cand.summary_status == intro_clean.JUDGE_CHANGED
    assert cand.new_summary.strip()
    assert cand.new_tags  # 抽到标签候选
    # 只读：扫描不写库
    row = _row(db, B1)
    assert row.summary == before.summary and row.tags == before.tags


def test_reextract_scan_ad_only_default_scope(env):
    """缺省全部范围只收旧简介仍带广告线索的书；干净简介不进候选。"""
    db, paths, reextract, *_ = env
    _seed_book(db, paths, book_id=B1, original_name="a.txt", title="甲", author="甲",
               summary="旧简介干净", tags="")
    _seed_book(db, paths, book_id=B2, original_name="b.txt", title="乙", author="乙",
               summary="加微信 vx: abcdefgh 进群", tags="")
    by_id = {c.book_id for c in reextract.scan([B1, B2])}
    assert by_id == {B1, B2}  # 显式选中范围不过滤
    all_scope = {c.book_id for c in reextract.scan()}
    assert all_scope == {B2}


# ==================================================================
# G2 受控写回：简介 + 标签
# ==================================================================

def test_reextract_apply_summary_and_tags_written(env):
    db, paths, reextract, *_ = env
    _seed_book(db, paths, book_id=B1, original_name="现代 治愈 救赎 书.txt",
               title="书一", author="甲")
    cand = reextract.scan([B1])[0]
    choices = {B1: {"summary": cand.new_summary, "tags": cand.new_tags}}
    scope = reextract.scope([cand])
    results = reextract.apply(choices, scope=scope)
    assert results[0]["ok"] is True
    row = _row(db, B1)
    assert row.summary == cand.new_summary
    assert row.tags  # 标签候选已落库


def test_reextract_existing_tags_protected_by_default(env):
    """已有非空标签默认保护，未显式覆盖时标签不写、只回填简介。"""
    db, paths, reextract, *_ = env
    manual = '[{"g":"其他","t":"手动标签"}]'
    _seed_book(db, paths, book_id=B1, original_name="现代 治愈 救赎 书.txt",
               title="书一", author="甲", tags=manual)
    cand = reextract.scan([B1])[0]
    assert cand.tag_status == TAG_PROTECTED
    choices = {B1: {"summary": cand.new_summary, "tags": cand.new_tags}}
    scope = reextract.scope([cand])
    results = reextract.apply(choices, scope=scope)
    assert results[0]["ok"] is True
    assert results[0]["protected_tags"] is True
    row = _row(db, B1)
    assert row.summary == cand.new_summary
    assert "手动标签" in row.tags  # 人工标签未被冲掉


def test_reextract_override_tags_writes(env):
    """显式选择覆盖标签时，标签候选纳入写回。"""
    db, paths, reextract, *_ = env
    manual = '[{"g":"其他","t":"手动标签"}]'
    _seed_book(db, paths, book_id=B1, original_name="现代 治愈 救赎 书.txt",
               title="书一", author="甲", tags=manual)
    cand = reextract.scan([B1])[0]
    choices = {B1: {"summary": cand.new_summary, "tags": cand.new_tags}}
    scope = reextract.scope([cand])
    results = reextract.apply(choices, scope=scope, override_tags=True)
    assert results[0]["ok"] is True
    row = _row(db, B1)
    assert row.tags  # 覆盖路径下标签候选落库


def test_reextract_same_summary_rejected(env):
    """新简介与旧简介相同 → same，不得覆盖。"""
    db, paths, reextract, *_ = env
    _seed_book(db, paths, book_id=B1, original_name="现代 治愈 救赎 书.txt",
               title="书一", author="甲", summary="占位")
    cand = reextract.scan([B1])[0]
    # 把旧简介改成与候选一致
    with db.session() as s:
        row = s.get(BookRow, B1)
        row.summary = cand.new_summary
    cand = reextract.scan([B1])[0]
    assert cand.summary_status == "same"
    choices = {B1: {"summary": cand.new_summary}}
    scope = reextract.scope([cand])
    results = reextract.apply(choices, scope=scope)
    assert results[0]["ok"] is False
    assert _row(db, B1).summary == cand.new_summary


def test_reextract_still_ad_rejected(env):
    """候选简介仍带广告或抽不到有效简介 → 拒绝覆盖。"""
    db, paths, reextract, *_ = env
    _seed_book(db, paths, book_id=B1, original_name="a.txt", title="书一", author="甲",
               summary="旧简介", body=AD_BODY)
    cand = reextract.scan([B1])[0]
    assert cand.summary_status in ("still_ad", "empty")
    choices = {B1: {"summary": cand.new_summary}}
    scope = reextract.scope([cand])
    results = reextract.apply(choices, scope=scope)
    assert results[0]["ok"] is False
    assert _row(db, B1).summary == "旧简介"


def test_reextract_scope_missing_rejected(env):
    db, paths, reextract, *_ = env
    _seed_book(db, paths, book_id=B1, original_name="现代 治愈 救赎 书.txt",
               title="书一", author="甲")
    cand = reextract.scan([B1])[0]
    choices = {B1: {"summary": cand.new_summary}}
    results = reextract.apply(choices, scope=None)
    assert results[0]["ok"] is False
    assert "白名单" in results[0]["reason"]
    assert _row(db, B1).summary == ""


def test_reextract_out_of_scope_rejected(env):
    db, paths, reextract, *_ = env
    _seed_book(db, paths, book_id=B1, original_name="现代 治愈 救赎 书.txt",
               title="书一", author="甲")
    cand = reextract.scan([B1])[0]
    choices = {B2: {"summary": cand.new_summary}}
    scope = reextract.scope([cand])
    results = reextract.apply(choices, scope=scope)
    assert results[0]["ok"] is False
    assert "不在已确认预览范围" in results[0]["reason"]


def test_reextract_stale_old_summary_rejected(env):
    """预览后旧简介被并发修改 → 拒绝，要求重新预览。"""
    db, paths, reextract, *_ = env
    _seed_book(db, paths, book_id=B1, original_name="现代 治愈 救赎 书.txt",
               title="书一", author="甲")
    cand = reextract.scan([B1])[0]
    with db.session() as s:
        s.get(BookRow, B1).summary = "被其他操作改过的简介"
    choices = {B1: {"summary": cand.new_summary}}
    scope = reextract.scope([cand])
    results = reextract.apply(choices, scope=scope)
    assert results[0]["ok"] is False
    assert _row(db, B1).summary == "被其他操作改过的简介"


def test_reextract_source_changed_rejected(env):
    """预览后磁盘正文替换、指纹变化 → 拒绝使用旧候选。"""
    db, paths, reextract, *_ = env
    _seed_book(db, paths, book_id=B1, original_name="现代 治愈 救赎 书.txt",
               title="书一", author="甲")
    cand = reextract.scan([B1])[0]
    new_body = "第二章 别的开场\n另一段完全不同的剧情梗概，换了人物与场景走向。"
    (paths.library / f"{B1}.txt").write_bytes(new_body.encode("utf-8"))
    choices = {B1: {"summary": cand.new_summary}}
    scope = reextract.scope([cand])
    results = reextract.apply(choices, scope=scope)
    assert results[0]["ok"] is False
    assert "来源已变化" in results[0]["reason"] or "身份" in results[0]["reason"]


def test_reextract_partial_success(env):
    """部分成功：一本 changed 落库，一本 still_ad 拒绝，单本失败不伪装整批成功。"""
    db, paths, reextract, *_ = env
    _seed_book(db, paths, book_id=B1, original_name="现代 治愈 救赎 书.txt",
               title="书一", author="甲")
    _seed_book(db, paths, book_id=B2, original_name="b.txt", title="书二", author="乙",
               summary="旧简介", body=AD_BODY)
    cands = {c.book_id: c for c in reextract.scan([B1, B2])}
    scope = reextract.scope(list(cands.values()))
    choices = {
        B1: {"summary": cands[B1].new_summary},
        B2: {"summary": cands[B2].new_summary},
    }
    results = {r["book_id"]: r for r in reextract.apply(choices, scope=scope)}
    assert results[B1]["ok"] is True
    assert results[B2]["ok"] is False
    assert _row(db, B1).summary == cands[B1].new_summary
    assert _row(db, B2).summary == "旧简介"


def test_reextract_human_edited_ad_candidate_rejected(env):
    """人工把候选改成仍含广告 → 复核拒绝，不产生成功记录。"""
    db, paths, reextract, *_ = env
    _seed_book(db, paths, book_id=B1, original_name="现代 治愈 救赎 书.txt",
               title="书一", author="甲", summary="旧简介")
    cand = reextract.scan([B1])[0]
    choices = {B1: {"summary": "加微信 vx: abcdefgh 进群领资源 简介正文"}}
    scope = reextract.scope([cand])
    results = reextract.apply(choices, scope=scope)
    assert results[0]["ok"] is False
    assert _row(db, B1).summary == "旧简介"


def test_reextract_apply_then_reopen_consistent(env):
    """写回后新会话重启重读一致。"""
    db, paths, reextract, *_ = env
    _seed_book(db, paths, book_id=B1, original_name="现代 治愈 救赎 书.txt",
               title="书一", author="甲")
    cand = reextract.scan([B1])[0]
    reextract.apply({B1: {"summary": cand.new_summary}}, scope=reextract.scope([cand]))
    with db.session() as s:
        r = s.get(BookRow, B1)
        assert r.summary == cand.new_summary


def test_reextract_entry_not_assembled_fail_closed(env):
    """安全执行入口 / 门禁未装配时，写回必须 fail-closed，不产生任何落库。"""
    db, paths, _, _, _, _, _ = env
    _seed_book(db, paths, book_id=B1, original_name="现代 治愈 救赎 书.txt",
               title="书一", author="甲")
    preview = PreviewService(db, paths)
    bare_writer = LibraryWriter(db, entry=None)
    bare_reextract = ReextractService(db, bare_writer, preview_service=preview)
    cand = bare_reextract.scan([B1])[0]
    choices = {B1: {"summary": cand.new_summary}}
    results = bare_reextract.apply(choices, scope=bare_reextract.scope([cand]))
    assert results[0]["ok"] is False
    assert _row(db, B1).summary == ""


# ==================================================================
# P3-B-2-R1：标签覆盖白名单缺口定点修复
# ==================================================================

def _set_row(db: Database, book_id: str, *, summary: str | None = None,
             tags: str | None = None) -> None:
    with db.session() as s:
        row = s.get(BookRow, book_id)
        if summary is not None:
            row.summary = summary
        if tags is not None:
            row.tags = tags


def _tag_tokens(text: str) -> set[str]:
    return {t["t"] for t in tags_mod.parse_tags(text)}


def test_r1_scope_includes_protected_tag_on_same_summary(env):
    """A. 简介 same、旧标签非空、新标签不同：scope 纳入；不覆盖授权时标签不动，
    明确 override_tags=True 后标签才更新；简介 same 不阻断标签覆盖。"""
    db, paths, reextract, *_ = env
    _seed_book(db, paths, book_id=B1, original_name="现代 治愈 救赎 书.txt",
               title="书一", author="甲")
    base = reextract.scan([B1])[0]
    manual = '[{"g":"其他","t":"手动标签"}]'
    _set_row(db, B1, summary=base.new_summary, tags=manual)

    cand = reextract.scan([B1])[0]
    assert cand.summary_status == "same"
    assert cand.tag_status == "protected"
    scope = reextract.scope([cand])
    assert B1 in scope  # 待显式覆盖的标签候选必须进白名单

    # override_tags=False：已有非空标签严格保护，标签不写、不落成功记录
    res = reextract.apply({B1: {"tags": cand.new_tags}}, scope=scope, override_tags=False)
    assert res[0]["ok"] is True and res[0]["outcome"] == "skipped"
    assert res[0]["protected_tags"] is True
    assert _row(db, B1).tags == manual

    # override_tags=True：明确授权后标签候选纳入写回
    res2 = reextract.apply(
        {B1: {"tags": cand.new_tags}},
        scope=reextract.scope([cand]), override_tags=True,
    )
    assert res2[0]["ok"] is True
    row_tags = _tag_tokens(_row(db, B1).tags)
    assert _tag_tokens(cand.new_tags) <= row_tags


def test_r1_scope_excludes_same_tags_on_same_summary(env):
    """B. 简介 same、标签 TAG_SAME：不产生标签写回，且不进白名单。"""
    db, paths, reextract, *_ = env
    _seed_book(db, paths, book_id=B1, original_name="现代 治愈 救赎 书.txt",
               title="书一", author="甲")
    base = reextract.scan([B1])[0]
    _set_row(db, B1, summary=base.new_summary, tags=base.new_tags)
    cand = reextract.scan([B1])[0]
    assert cand.summary_status == "same"
    assert cand.tag_status == "same"
    assert B1 not in reextract.scope([cand])


def test_r1_scope_excludes_empty_tags_on_same_summary(env):
    """C. 简介 same、标签 TAG_EMPTY：不得覆盖，不进白名单。"""
    db, paths, reextract, *_ = env
    _seed_book(db, paths, book_id=B1, original_name="普通.txt", title="书一", author="甲",
               body=EMPTY_TAG_BODY)
    base = reextract.scan([B1])[0]
    assert base.new_tags == ""
    _set_row(db, B1, summary=base.new_summary)
    cand = reextract.scan([B1])[0]
    assert cand.tag_status == "empty"
    assert B1 not in reextract.scope([cand])


def test_r1_changed_summary_protects_tags_by_default(env):
    """D. 简介 changed、旧标签非空：默认保护标签，简介仍可正常写回。"""
    db, paths, reextract, *_ = env
    manual = '[{"g":"其他","t":"手动标签"}]'
    _seed_book(db, paths, book_id=B1, original_name="现代 治愈 救赎 书.txt",
               title="书一", author="甲", tags=manual)
    cand = reextract.scan([B1])[0]
    assert cand.summary_status == "changed"
    res = reextract.apply({B1: {"summary": cand.new_summary}},
                          scope=reextract.scope([cand]))
    assert res[0]["ok"] is True
    row = _row(db, B1)
    assert row.summary == cand.new_summary
    assert row.tags == manual  # 标签默认保护，未被简介写回顺带覆盖


def test_r1_out_of_scope_rejected_even_with_override(env):
    """E. scope 外资料即使传 override_tags=True 仍拒绝。"""
    db, paths, reextract, *_ = env
    _seed_book(db, paths, book_id=B1, original_name="现代 治愈 救赎 书.txt",
               title="书一", author="甲")
    cand = reextract.scan([B1])[0]
    scope = reextract.scope([cand])
    res = reextract.apply({B2: {"tags": cand.new_tags}}, scope=scope, override_tags=True)
    assert res[0]["ok"] is False
    assert "不在已确认预览范围" in res[0]["reason"]


def test_r1_stale_old_tags_rejected(env):
    """F. 预览后旧标签并发变化 → 标签覆盖被拒绝，要求重新预览。"""
    db, paths, reextract, *_ = env
    manual = '[{"g":"其他","t":"手动标签"}]'
    _seed_book(db, paths, book_id=B1, original_name="现代 治愈 救赎 书.txt",
               title="书一", author="甲", tags=manual)
    cand = reextract.scan([B1])[0]
    _set_row(db, B1, tags='[{"g":"其他","t":"另一套标签"}]')
    res = reextract.apply(
        {B1: {"tags": cand.new_tags}},
        scope=reextract.scope([cand]), override_tags=True,
    )
    assert res[0]["ok"] is False
    assert "旧标签已变更" in res[0]["reason"]


# ==================================================================
# P3-B-2-R2：标签写回绑定已确认预览候选
# ==================================================================

BODY_B = (
    "第一章 启程\n"
    "古风仙侠 权谋争斗 杀伐果断\n"
    "这是一段足够长的剧情梗概，描写人物命运与故事走向，不含任何引流线索。"
)


def _tag_pairs(text: str) -> set[tuple[str, str]]:
    return {(t["g"], t["t"]) for t in tags_mod.parse_tags(text)}


def _rewrite_source(db: Database, paths: _Paths, book_id: str, body: str) -> None:
    """替换正文来源并同步文件行指纹（模拟当前来源被重新扫描）。"""
    fpath = paths.library / f"{book_id}.txt"
    raw = body.encode("utf-8")
    fpath.write_bytes(raw)
    sha = HashService.hash_bytes(raw)
    with db.session() as s:
        fr = s.get(BookFileRow, f"{book_id}-f1")
        fr.sha256 = sha
        fr.size = len(raw)
        fr.chars = len(body)


def test_r2_tag_writeback_binds_confirmed_candidate(env):
    """A. 正常流程：预览候选 A，显式 override_tags=True，写回 A 成功，库内标签与快照一致。"""
    db, paths, reextract, *_ = env
    _seed_book(db, paths, book_id=B1, original_name="现代 治愈 救赎 书.txt",
               title="书一", author="甲", body=CLEAN_BODY)
    cand = reextract.scan([B1])[0]
    snap = reextract.scope([cand])
    res = reextract.apply({B1: {"tags": cand.new_tags}}, scope=snap, override_tags=True)
    assert res[0]["ok"] is True
    assert _tag_pairs(_row(db, B1).tags) == _tag_pairs(cand.new_tags)


def test_r2_rejects_tags_not_matching_snapshot(env):
    """B. 预览候选 A，传入不同的 B → 拒绝，库内标签不变（绑定快照候选，不认任意标签）。"""
    db, paths, reextract, *_ = env
    manual = '[{"g":"其他","t":"手动标签"}]'
    _seed_book(db, paths, book_id=B1, original_name="现代 治愈 救赎 书.txt",
               title="书一", author="甲", tags=manual)
    cand = reextract.scan([B1])[0]
    snap = reextract.scope([cand])
    other = tags_mod.serialize_tags([
        {"g": "其他", "t": "古代"}, {"g": "其他", "t": "玄幻仙侠"},
    ])
    res = reextract.apply({B1: {"tags": other}}, scope=snap, override_tags=True)
    assert res[0]["ok"] is False
    assert "不一致" in res[0]["reason"]
    assert _row(db, B1).tags == manual


def test_r2_rejects_snapshot_candidate_drift_from_fresh(env):
    """C. 快照候选被篡改：快照记录 A，apply 时快照 new_tags 与实时重扫不一致 → 拒绝。"""
    db, paths, reextract, *_ = env
    manual = '[{"g":"其他","t":"手动标签"}]'
    _seed_book(db, paths, book_id=B1, original_name="现代 治愈 救赎 书.txt",
               title="书一", author="甲", tags=manual)
    cand = reextract.scan([B1])[0]
    snap = reextract.scope([cand])
    tampered = tags_mod.serialize_tags([
        {"g": "其他", "t": "古代"}, {"g": "其他", "t": "玄幻仙侠"},
    ])
    snap[B1]["new_tags"] = tampered
    res = reextract.apply({B1: {"tags": tampered}}, scope=snap, override_tags=True)
    assert res[0]["ok"] is False
    assert "候选已变化" in res[0]["reason"]
    assert _row(db, B1).tags == manual


def test_r2_rejects_when_rescan_tags_drift(env):
    """D. 来源重新扫描结果变化：预览时 A，写回前 fresh.new_tags 已变成 B → 拒绝并要求重新预览。"""
    db, paths, reextract, *_ = env
    _seed_book(db, paths, book_id=B1, original_name="现代 治愈 救赎 书.txt",
               title="书一", author="甲", body=CLEAN_BODY)
    cand = reextract.scan([B1])[0]
    snap = reextract.scope([cand])
    _rewrite_source(db, paths, B1, BODY_B)
    res = reextract.apply({B1: {"tags": cand.new_tags}}, scope=snap, override_tags=True)
    assert res[0]["ok"] is False
    assert "候选已变化" in res[0]["reason"]
    assert _tag_tokens(_row(db, B1).tags) == set()


def test_r2_default_protects_nonempty_tags_even_when_candidate_matches(env):
    """E. 旧标签非空、override_tags=False，即使候选一致也不得覆盖。"""
    db, paths, reextract, *_ = env
    manual = '[{"g":"其他","t":"手动标签"}]'
    _seed_book(db, paths, book_id=B1, original_name="现代 治愈 救赎 书.txt",
               title="书一", author="甲", tags=manual)
    cand = reextract.scan([B1])[0]
    snap = reextract.scope([cand])
    res = reextract.apply({B1: {"tags": cand.new_tags}}, scope=snap, override_tags=False)
    assert res[0]["ok"] is True
    assert res[0]["outcome"] == "skipped"
    assert res[0]["protected_tags"] is True
    assert _row(db, B1).tags == manual


def test_r2_out_of_scope_book_id_still_rejected(env):
    """F. scope 外 book_id 即使 override_tags=True 仍拒绝。"""
    db, paths, reextract, *_ = env
    _seed_book(db, paths, book_id=B1, original_name="现代 治愈 救赎 书.txt",
               title="书一", author="甲")
    cand = reextract.scan([B1])[0]
    snap = reextract.scope([cand])
    res = reextract.apply({B2: {"tags": cand.new_tags}}, scope=snap, override_tags=True)
    assert res[0]["ok"] is False
    assert "不在已确认预览范围" in res[0]["reason"]


# ==================================================================
# G7 后台完结扫描任务化
# ==================================================================

def test_completion_scan_readonly_three_values(env):
    db, paths, _re, pending, batch, _w, scan_svc = env
    _seed_book(db, paths, book_id=B1, original_name="d.txt", title="完结书", author="甲",
               body=LONG_BODY + "\n全文完")
    _seed_book(db, paths, book_id=B2, original_name="u.txt", title="连载书", author="乙",
               body=LONG_BODY + "\n未完待续")
    _seed_book(db, paths, book_id=B3, original_name="x.txt", title="无标记", author="丙",
               body=LONG_BODY + "\n故事还在铺垫之中。")
    before = {r.book_id: r.completion for r in [_row(db, b) for b in (B1, B2, B3)]}
    results = batch.scan([B1, B2, B3])
    by = {r.book_id: r.suggestion for r in results}
    assert by[B1] == models.SCAN_SUGGEST_FINISHED
    assert by[B2] == models.SCAN_SUGGEST_UNFINISHED
    assert by[B3] == models.SCAN_SUGGEST_UNKNOWN
    # 只读：扫描前后完结字段不变
    after = {r.book_id: r.completion for r in [_row(db, b) for b in (B1, B2, B3)]}
    assert after == before


def test_completion_confirm_writeback_via_pending(env):
    db, paths, _re, pending, batch, _w, scan_svc = env
    _seed_book(db, paths, book_id=B1, original_name="x.txt", title="无标记", author="甲",
               body=LONG_BODY + "\n故事还在铺垫之中。")
    results = batch.apply({B1: models.COMPLETION_FINISHED}, actor="ui-local")
    assert results[0]["ok"] is True
    row = _row(db, B1)
    assert row.completion == models.COMPLETION_FINISHED
    assert row.confirmed is True


def test_completion_override_flag_when_target_differs(env):
    db, paths, _re, pending, batch, _w, scan_svc = env
    # 扫描建议未完结，人工目标已完结 → 记 override，不做自动覆盖
    _seed_book(db, paths, book_id=B1, original_name="u.txt", title="连载书", author="甲",
               body=LONG_BODY + "\n未完待续")
    results = batch.apply({B1: models.COMPLETION_FINISHED}, actor="ui-local")
    assert results[0]["ok"] is True
    assert results[0]["override"] is True
    assert _row(db, B1).completion == models.COMPLETION_FINISHED


def test_completion_send_to_pending_delegates(env):
    db, paths, _re, pending, batch, _w, scan_svc = env
    _seed_book(db, paths, book_id=B1, original_name="x.txt", title="待整理", author="甲")
    results = batch.send_to_pending([B1], actor="ui-local", note="扫描后入待整理")
    assert results[0]["ok"] is True
    assert _row(db, B1).needs_confirm is True


def test_completion_unknown_book_not_crash(env):
    db, paths, _re, pending, batch, _w, scan_svc = env
    results = batch.apply({"missing-id": models.COMPLETION_FINISHED}, actor="ui-local")
    assert results[0]["ok"] is False


def test_completion_task_result_persisted_after_restart(env):
    """任务中心扫描结果落库，重启后可回看（结果与资料状态一致）。"""
    db, paths, _, _, _, _, scan_svc = env
    _seed_book(db, paths, book_id=B1, original_name="d.txt", title="完结书", author="甲",
               body=LONG_BODY + "\n全文完")
    repo = TaskRepository(db)
    sched = TaskScheduler(repo)
    sched.register("completion-scan", build_completion_scan_handler(scan_svc, repo))
    sched.start()
    try:
        task = sched.submit(task_type="completion-scan", name="完结扫描",
                            params={"book_ids": [B1]})
        waited = 0.0
        while waited < 3.0:
            waited += 0.05
            rec = repo.get(task.task_id)
            if rec.status == TaskStatus.SUCCEEDED.value:
                break
            threading.Event().wait(0.05)
        assert repo.get(task.task_id).status == TaskStatus.SUCCEEDED.value
        result = repo.result(task.task_id)
        assert result is not None and result.outcome == "success"
        detail = json.loads(result.detail_json)
        assert detail["counts"]["total"] == 1
    finally:
        sched.stop()

    # 新会话（重启）回看任务结果
    db.close()
    db2 = Database(paths.root / "ncm2.db")
    repo2 = TaskRepository(db2)
    result2 = repo2.result(task.task_id)
    assert result2 is not None and result2.outcome == "success"
    detail2 = json.loads(result2.detail_json)
    assert detail2["results"][0]["book_id"] == B1
    db2.close()


def test_completion_scan_handler_stops_on_cancel_request(env):
    """G7 handler 级取消：请求取消后扫描中断、不产出候选结果。

    取消 / 失败 / 重试的通用调度能力复用既有 TaskScheduler；本用例只核验 handler
    接入的取消检查随任务状态中断，不另造平行任务系统。
    """
    db, paths, _, _, _, _, scan_svc = env
    _seed_book(db, paths, book_id=B1, original_name="d.txt", title="完结书", author="甲",
               body=LONG_BODY + "\n全文完")
    _seed_book(db, paths, book_id=B2, original_name="u.txt", title="连载书", author="乙",
               body=LONG_BODY + "\n未完待续")
    repo = TaskRepository(db)
    task = repo.create(
        task_type="completion-scan", name="取消扫描", params={"book_ids": [B1, B2]},
    )
    repo.transition(task.task_id, TaskStatus.CANCEL_REQUESTED, message="取消请求")
    handler = build_completion_scan_handler(scan_svc, repo)
    out = handler(task, None)
    # 循环首步即识别到取消请求，中断后续受理，结果为空。
    assert out["counts"]["total"] == 0
    assert out["results"] == []
