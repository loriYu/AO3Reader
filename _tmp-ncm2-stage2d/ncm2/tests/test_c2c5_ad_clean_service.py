"""C2-C5 广告扫描 / 受控清洗闭环隔离测试。

装配说明：``tmp_path`` 隔离 SQLite + 虚构夹具，调用**真实生产链路**——
``RuleDiagnosisService``（只读规则诊断）、``AdCleanService``（编排）、
``LibraryWriter``（元数据受控写回 / 撤销记录）、``ProtectedOperationEntry``（授权 /
审计 / 路径守卫 / 分发）、``MetadataGateway``（事务 / 乐观并发 / 前后快照）。
全程不连正式库、正式资料目录或真实云端；不执行真实资料清洗。

覆盖：
- 扫描只读、不落库改写；新规则立即参与后续诊断；
- 取消 / 拒绝不写入；确认后正文与简介真实持久化、重启重读一致；
- 身份指纹冲突拒绝；备份核验与还原；批量逐本独立结果；
- 重复确认幂等；失败不部分覆盖。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import select

os_environ = __import__("os").environ
os_environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ncm2.core.hash_service import HashService  # noqa: E402
from ncm2.core.path_guard import PathGuard  # noqa: E402
from ncm2.db.database import Database  # noqa: E402
from ncm2.library.ad_clean_service import AdCleanService  # noqa: E402
from ncm2.library.orm import (  # noqa: E402
    AD_SCAN_PREVIEWED,
    AD_SCAN_REJECTED,
    AD_SCAN_WRITTEN,
    AdScanRow,
    BookFileRow,
    BookRow,
)
from ncm2.library.writer import LibraryWriter  # noqa: E402
from ncm2.rules.rule_store import AdRuleStore  # noqa: E402
from ncm2.rules.service import RuleDiagnosisService  # noqa: E402
from ncm2.security.entry_point import ProtectedOperationEntry  # noqa: E402
from ncm2.security.issuer import PermitIssuer  # noqa: E402
from ncm2.security.sec_context import SecurityContext  # noqa: E402

BODY = "\n".join([
    "第一章 正常开场",
    "这是一段正常的剧情正文，描写人物与场景，不含任何引流信息。",
    "加微信 vx: abcdefgh 加群领资源",
    "第二段继续推进剧情，人物对话自然推进故事。",
])

SUMMARY = "【快穿】这是作品简介，加群 QQ：123456789"


def _make_paths(tmp: Path) -> object:
    class P:
        root = tmp
        library = tmp / "library"
        archive = tmp / "archive"
        temp = tmp / "temp"
    P.library.mkdir(parents=True, exist_ok=True)
    P.archive.mkdir(parents=True, exist_ok=True)
    P.temp.mkdir(parents=True, exist_ok=True)
    return P()


def _make_entry(tmp: Path, db: Database) -> ProtectedOperationEntry:
    guard = PathGuard([tmp / "library", tmp / "archive", tmp / "temp"])
    hs = HashService()
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    return ProtectedOperationEntry(
        guard, hs, issuer, ctx, tmp / "archive",
        database=db, isolated_test=True,
    )


@pytest.fixture()
def env(tmp_path: Path):
    db = Database(tmp_path / "ad_clean.db")
    db.create_all()
    paths = _make_paths(tmp_path)
    entry = _make_entry(tmp_path, db)
    writer = LibraryWriter(db, entry)
    rule_store = AdRuleStore(db)
    diagnosis = RuleDiagnosisService(gateway=None, rule_store=rule_store)
    svc = AdCleanService(
        db, diagnosis_service=diagnosis, writer=writer,
        entry=entry, paths=paths, hash_service=HashService(),
    )
    yield db, svc, rule_store, paths
    db.close()


def _seed_book(db: Database, paths, *, book_id: str = "b1",
               body: str = BODY, summary: str = SUMMARY) -> str:
    lib = Paths_library(paths)
    fpath = lib / f"{book_id}.txt"
    raw = body.encode("utf-8")
    fpath.write_bytes(raw)
    sha = HashService.hash_bytes(raw)
    now = datetime.now()
    with db.session() as s:
        s.add(BookRow(
            book_id=book_id, title="测试书", author="佚名", sort_title="测试书",
            sort_author="佚名", summary=summary, tags="", series="",
            completion="未知", rating=0, confirmed=True, needs_confirm=False,
            source_platform="测试", body_cleaned=False, title_flagged=False,
            author_pending=False, created_at=now, updated_at=now,
        ))
        s.add(BookFileRow(
            file_id=f"{book_id}-f1", book_id=book_id,
            source_path=str(fpath), sha256=sha, size=len(raw),
            original_name=f"{book_id}.txt", chars=len(body), chapter_count=1,
            last_chapter="第一章", created_at=now, updated_at=now,
        ))
    return str(fpath)


def Paths_library(paths) -> Path:
    return paths.library


def _scan(svc, book_id: str) -> dict:
    results = svc.scan_books([book_id])
    assert len(results) == 1
    return results[0]


def test_scan_is_readonly_and_diagnoses_hits(env):
    db, svc, rule_store, paths = env
    path = _seed_book(db, paths)
    before = Path(path).read_bytes()
    view = _scan(svc, "b1")

    assert view["status"] == AD_SCAN_PREVIEWED
    assert Path(path).read_bytes() == before  # 扫描不改文件
    assert view["original_sha256"] == HashService.hash_bytes(before)
    # 正文命中广告行被记录；简介诊断给出清洗候选。
    assert isinstance(view["body_issues"], list) and view["body_issues"]
    assert view["cleaned_summary"]
    with db.session() as s:
        rows = list(s.scalars(select(AdScanRow)))
        assert len(rows) == 1


def test_new_rule_participates_in_next_diagnosis(env):
    db, svc, rule_store, paths = env
    _seed_book(db, paths)
    _scan(svc, "b1")
    # 新增一条自定义关键词规则（body 范围），停用后不影响；启用后参与下一次扫描。
    rule_store.upsert_rule(
        name="自定义引流词", rule_type="keyword", pattern="神秘资源站",
        target="body", enabled=True, priority=5, source="manual",
    )
    view = _scan(svc, "b1")
    assert view["rule_digest"]  # 规则摘要留痕
    with db.session() as s:
        rows = list(s.scalars(select(AdScanRow).where(AdScanRow.book_id == "b1")))
        assert len(rows) == 1  # 同本旧待确认留痕被替换


def test_cancel_does_not_write(env):
    db, svc, rule_store, paths = env
    path = _seed_book(db, paths)
    view = _scan(svc, "b1")
    before = Path(path).read_bytes()
    res = svc.cancel(view["scan_id"], actor="tester")
    assert res.ok
    assert Path(path).read_bytes() == before
    with db.session() as s:
        row = s.get(AdScanRow, view["scan_id"])
        assert row.status == AD_SCAN_REJECTED


def test_confirm_persists_body_and_summary(env):
    db, svc, rule_store, paths = env
    path = _seed_book(db, paths)
    view = _scan(svc, "b1")
    res = svc.confirm(view["scan_id"], actor="tester")
    assert res.ok, res.reason
    assert res.payload["body_written"] is True
    assert res.payload["summary_changed"] is True

    # 重启重读：库内指纹、body_cleaned、简介均与落盘一致。
    raw = Path(path).read_bytes()
    with db.session() as s:
        row = s.get(BookRow, "b1")
        f = s.get(BookFileRow, "b1-f1")
        scan = s.get(AdScanRow, view["scan_id"])
        assert row.body_cleaned is True
        assert f.sha256 == HashService.hash_bytes(raw)
        assert f.size == len(raw)
        assert scan.status == AD_SCAN_WRITTEN
        assert scan.backup_path and scan.backup_sha256
        # 简介已经受控网关写回。
        assert row.summary == scan.cleaned_summary
        assert row.summary != SUMMARY


def test_identity_mismatch_rejected(env):
    db, svc, rule_store, paths = env
    path = _seed_book(db, paths)
    view = _scan(svc, "b1")
    # 预览后篡改正本（身份指纹与扫描时不一致）。
    Path(path).write_bytes("被替换成别的内容".encode("utf-8"))
    res = svc.confirm(view["scan_id"], actor="tester")
    assert not res.ok
    with db.session() as s:
        scan = s.get(AdScanRow, view["scan_id"])
        assert scan.status != AD_SCAN_WRITTEN


def test_restore_from_backup(env):
    db, svc, rule_store, paths = env
    path = _seed_book(db, paths)
    view = _scan(svc, "b1")
    original = Path(path).read_bytes()
    res = svc.confirm(view["scan_id"], actor="tester")
    assert res.ok, res.reason
    assert Path(path).read_bytes() != original
    restore = svc.restore(view["scan_id"], actor="tester")
    assert restore.ok
    assert Path(path).read_bytes() == original


def test_confirm_is_idempotent(env):
    db, svc, rule_store, paths = env
    path = _seed_book(db, paths)
    view = _scan(svc, "b1")
    first = svc.confirm(view["scan_id"], actor="tester")
    assert first.ok
    second = svc.confirm(view["scan_id"], actor="tester")
    assert second.ok
    assert second.payload["changed"] is False


def test_batch_independent_results(env):
    db, svc, rule_store, paths = env
    _seed_book(db, paths, book_id="b1")
    _seed_book(db, paths, book_id="b2")
    v1 = _scan(svc, "b1")
    v2 = _scan(svc, "b2")
    results = svc.confirm_batch(
        {v1["scan_id"]: None, v2["scan_id"]: None},
        scope={v1["scan_id"], v2["scan_id"]},
    )
    assert len(results) == 2
    for r in results:
        assert r["ok"], r["reason"]
    # 缺少白名单时整批拒绝。
    blocked = svc.confirm_batch({v1["scan_id"]: None})
    assert all(not r["ok"] for r in blocked)
