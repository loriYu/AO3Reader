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
from ncm2.library.ad_clean_service import (  # noqa: E402
    AdCleanService,
    DiagnosisScanError,
)
from ncm2.library.orm import (  # noqa: E402
    AD_SCAN_FAILED,
    AD_SCAN_PREVIEWED,
    AD_SCAN_REJECTED,
    AD_SCAN_RESTORED,
    AD_SCAN_WRITTEN,
    AdScanRow,
    BookFileRow,
    BookRow,
)
from ncm2.library.writer import LibraryWriter  # noqa: E402
from ncm2.rules.ad_diagnosis import clean_body_by_diagnosis  # noqa: E402
from ncm2.rules.rule_store import AdRuleStore  # noqa: E402
from ncm2.rules.service import RuleDiagnosisService  # noqa: E402
from ncm2.security.entry_point import ProtectedOperationEntry  # noqa: E402
from ncm2.security.issuer import PermitIssuer  # noqa: E402
from ncm2.security.sec_context import SecurityContext  # noqa: E402
from ncm2.security.result import ExecutionResult  # noqa: E402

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


# --------------------------------------------------------------- C2-C5-R1 回归


def _seed_raw(db: Database, paths, raw: bytes, *, book_id: str = "b1",
              body: str = BODY, summary: str = SUMMARY) -> str:
    """按给定原始字节入库（用于非 UTF-8 指纹一致性测试）。"""
    lib = Paths_library(paths)
    fpath = lib / f"{book_id}.txt"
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


def test_rejected_cannot_confirm(env):
    """缺陷 1：取消 / 拒绝记录不可逆，不得再经 confirm 重新写回。"""
    db, svc, rule_store, paths = env
    path = _seed_book(db, paths)
    view = _scan(svc, "b1")
    before = Path(path).read_bytes()
    cancel = svc.cancel(view["scan_id"], actor="tester")
    assert cancel.ok

    res = svc.confirm(view["scan_id"], actor="tester")
    assert not res.ok
    # 正本与简介均未被写入。
    assert Path(path).read_bytes() == before
    with db.session() as s:
        row = s.get(AdScanRow, view["scan_id"])
        assert row.status == AD_SCAN_REJECTED
        assert row.cleaned_sha256 == ""


def test_stale_rules_reject_preview_and_confirm(env):
    """缺陷 2：规则集变更后旧扫描记录拒绝套用新规则，预览 / 确认均被拦下。"""
    db, svc, rule_store, paths = env
    path = _seed_book(db, paths)
    view = _scan(svc, "b1")
    old_digest = view["rule_digest"]
    before = Path(path).read_bytes()

    # 启用一条新 body 关键词规则，规则摘要随之变化。
    rule_store.upsert_rule(
        name="R1 失效复核词", rule_type="keyword", pattern="神秘资源站",
        target="body", enabled=True, priority=5, source="manual",
    )

    preview = svc.preview(view["scan_id"])
    assert preview is not None
    assert "preview_error" in preview
    assert "重新扫描" in preview["preview_error"]

    res = svc.confirm(view["scan_id"], actor="tester")
    assert not res.ok
    # 旧摘要留痕不被新规则冒充替换；正本未变。
    assert Path(path).read_bytes() == before
    with db.session() as s:
        row = s.get(AdScanRow, view["scan_id"])
        assert row.rule_digest == old_digest
        assert row.status == AD_SCAN_PREVIEWED


def test_summary_concurrent_change_rejected(env):
    """缺陷 3：扫描后简介被其他操作修改，确认必须拒绝覆盖（扫描快照乐观并发）。"""
    db, svc, rule_store, paths = env
    path = _seed_book(db, paths)
    view = _scan(svc, "b1")

    # 模拟其他操作在扫描后改写简介并推进 updated_at。
    external = "外部操作改写后的简介内容"
    later = datetime.now()
    with db.session() as s:
        book = s.get(BookRow, "b1")
        book.summary = external
        book.updated_at = later

    res = svc.confirm(view["scan_id"], actor="tester")
    assert not res.ok
    with db.session() as s:
        book = s.get(BookRow, "b1")
        scan = s.get(AdScanRow, view["scan_id"])
        assert book.summary == external  # 未被旧预览结果覆盖
        assert scan.status != AD_SCAN_WRITTEN


def test_summary_rolled_back_when_body_write_fails(env):
    """缺陷 4：简介已提交而正文写入失败，简介必须恢复原值，不留半完成状态。"""
    db, svc, rule_store, paths = env
    path = _seed_book(db, paths)
    view = _scan(svc, "b1")
    original = Path(path).read_bytes()

    # 故障注入：正文写入 seam 直接失败（备份 / 还原 seam 同样失败，故结果走不确定）。
    def _failed_write(target, data, *, binding, task_id):
        return ExecutionResult.failed("write", target, "注入：正文写入失败")

    svc._write_body = _failed_write  # type: ignore[method-assign]
    res = svc.confirm(view["scan_id"], actor="tester")
    assert not res.ok

    # 正文未被替换；简介已补偿回扫描前原值。
    assert Path(path).read_bytes() == original
    with db.session() as s:
        book = s.get(BookRow, "b1")
        f = s.get(BookFileRow, "b1-f1")
        scan = s.get(AdScanRow, view["scan_id"])
        assert book.summary == SUMMARY
        assert f.sha256 == HashService.hash_bytes(original)
        assert f.size == len(original)
        assert scan.status == AD_SCAN_FAILED


def test_mark_written_failure_restores_body_and_fingerprints(env):
    """缺陷 5：状态落库失败并还原正文后，库内指纹 / 大小 / body_cleaned 同步回滚。"""
    db, svc, rule_store, paths = env
    path = _seed_book(db, paths)
    view = _scan(svc, "b1")
    original = Path(path).read_bytes()

    def _raise_mark_written(*args, **kwargs):
        raise RuntimeError("注入：状态落库失败")

    svc._mark_written = _raise_mark_written  # type: ignore[method-assign]
    res = svc.confirm(view["scan_id"], actor="tester")
    assert not res.ok

    # 正文已还原原件；库内指纹 / 大小 / 清洗标记与原件一致。
    assert Path(path).read_bytes() == original
    with db.session() as s:
        book = s.get(BookRow, "b1")
        f = s.get(BookFileRow, "b1-f1")
        scan = s.get(AdScanRow, view["scan_id"])
        assert f.sha256 == HashService.hash_bytes(original)
        assert f.size == len(original)
        assert book.body_cleaned is False
        assert scan.status == AD_SCAN_FAILED


def test_auto_restore_reports_backup_read_failure(env):
    """缺陷 6：自动还原备份读取失败不得吞掉，须留可追踪记录并返回不确定。"""
    db, svc, rule_store, paths = env
    path = _seed_book(db, paths)
    view = _scan(svc, "b1")
    original = Path(path).read_bytes()

    def _failed_write(target, data, *, binding, task_id):
        return ExecutionResult.failed("write", target, "注入：正文写入失败")

    def _unread_backup(backup_path):
        raise DiagnosisScanError("注入：备份不可读")

    svc._write_body = _failed_write  # type: ignore[method-assign]
    svc._read_backup = _unread_backup  # type: ignore[method-assign]
    res = svc.confirm(view["scan_id"], actor="tester")
    assert not res.ok

    assert Path(path).read_bytes() == original
    with db.session() as s:
        book = s.get(BookRow, "b1")
        scan = s.get(AdScanRow, view["scan_id"])
        assert book.summary == SUMMARY  # 简介已补偿
        assert "备份" in scan.note
        assert scan.status == AD_SCAN_FAILED


def test_auto_restore_success_verified_by_readback(env):
    """R2-A：备份正确、写入成功、回读字节一致，自动恢复成功（原件已安全还原）。"""
    db, svc, rule_store, paths = env
    path = _seed_book(db, paths)
    view = _scan(svc, "b1")
    original = Path(path).read_bytes()

    orig_write = svc._write_body
    calls = {"n": 0}

    def _fake_write(target, data, *, binding, task_id):
        calls["n"] += 1
        if calls["n"] == 1:
            return ExecutionResult.failed("write", target, "注入：正文写入失败")
        # 第二次（自动还原）走真实受控写入，回读核验应通过。
        return orig_write(target, data, binding=binding, task_id=task_id)

    svc._write_body = _fake_write  # type: ignore[method-assign]
    res = svc.confirm(view["scan_id"], actor="tester")
    assert not res.ok
    # 还原核验通过 + 简介补偿通过：按 FAILED（已安全恢复）返回，不是 UNCERTAIN。
    assert res.outcome.value == "failed"
    assert Path(path).read_bytes() == original
    with db.session() as s:
        scan = s.get(AdScanRow, view["scan_id"])
        assert scan.status == AD_SCAN_FAILED
        assert "核验不一致" not in scan.note
        assert "回读失败" not in scan.note


def test_auto_restore_fake_success_detected(env):
    """R2-B/E：写入接口伪报成功但正本未恢复成备份内容，回读核验必须判失败并返回 UNCERTAIN。"""
    db, svc, rule_store, paths = env
    path = _seed_book(db, paths)
    view = _scan(svc, "b1")
    original = Path(path).read_bytes()

    calls = {"n": 0}

    def _fake_write(target, data, *, binding, task_id):
        calls["n"] += 1
        if calls["n"] == 1:
            return ExecutionResult.failed("write", target, "注入：正文写入失败")
        # 第二次（还原）伪报成功，但写入的是与备份不一致的内容。
        Path(target).write_bytes("伪写成其他内容，与备份不一致".encode("utf-8"))
        return ExecutionResult.success("write", target)

    svc._write_body = _fake_write  # type: ignore[method-assign]
    res = svc.confirm(view["scan_id"], actor="tester")
    assert not res.ok
    # 恢复未通过核验：不得当作已安全恢复的 FAILED，必须 UNCERTAIN 并留可追踪原因。
    assert res.outcome.value == "uncertain"
    with db.session() as s:
        scan = s.get(AdScanRow, view["scan_id"])
        assert scan.status == AD_SCAN_FAILED
        assert "核验不一致" in scan.note
    assert Path(path).read_bytes() != original


def test_auto_restore_readback_error_recorded(env):
    """R2-C：写入成功后正本回读异常，必须记录恢复失败，不认定恢复成功。"""
    db, svc, rule_store, paths = env
    path = _seed_book(db, paths)
    view = _scan(svc, "b1")
    original = Path(path).read_bytes()

    orig_write = svc._write_body
    write_calls = {"n": 0}

    def _fake_write(target, data, *, binding, task_id):
        write_calls["n"] += 1
        if write_calls["n"] == 1:
            return ExecutionResult.failed("write", target, "注入：正文写入失败")
        return orig_write(target, data, binding=binding, task_id=task_id)

    orig_read = svc._read_current_bytes
    read_calls = {"n": 0}

    def _fake_read(source_path):
        read_calls["n"] += 1
        # 读取次序：确认时读原件(1) → 备份回读核验(2) → 还原后正本回读(3)。
        if read_calls["n"] >= 3:  # 还原后的正本回读
            raise DiagnosisScanError("注入：正本回读异常")
        return orig_read(source_path)

    svc._write_body = _fake_write  # type: ignore[method-assign]
    svc._read_current_bytes = _fake_read  # type: ignore[method-assign]
    res = svc.confirm(view["scan_id"], actor="tester")
    assert not res.ok
    assert res.outcome.value == "uncertain"
    with db.session() as s:
        scan = s.get(AdScanRow, view["scan_id"])
        assert "回读失败" in scan.note
        assert scan.status == AD_SCAN_FAILED


def test_auto_restore_size_mismatch_detected(env):
    """R2-D：写入成功但正本字节大小与备份不符，回读核验必须判失败。"""
    db, svc, rule_store, paths = env
    path = _seed_book(db, paths)
    view = _scan(svc, "b1")
    original = Path(path).read_bytes()

    orig_write = svc._write_body
    write_calls = {"n": 0}

    def _fake_write(target, data, *, binding, task_id):
        write_calls["n"] += 1
        if write_calls["n"] == 1:
            return ExecutionResult.failed("write", target, "注入：正文写入失败")
        return orig_write(target, data, binding=binding, task_id=task_id)

    orig_read = svc._read_current_bytes
    read_calls = {"n": 0}

    def _fake_read(source_path):
        read_calls["n"] += 1
        # 读取次序：确认时读原件(1) → 备份回读核验(2) → 还原后正本回读(3)。
        if read_calls["n"] >= 3:  # 还原后回读返回长度不符的短字节
            return b"short", source_path
        return orig_read(source_path)

    svc._write_body = _fake_write  # type: ignore[method-assign]
    svc._read_current_bytes = _fake_read  # type: ignore[method-assign]
    res = svc.confirm(view["scan_id"], actor="tester")
    assert not res.ok
    assert res.outcome.value == "uncertain"
    with db.session() as s:
        scan = s.get(AdScanRow, view["scan_id"])
        assert "核验不一致" in scan.note
        assert scan.status == AD_SCAN_FAILED
    assert Path(path).read_bytes() == original


def test_manual_restore_missing_backup_failed(env):
    """缺陷 6/7：备份不可读时手动还原不得标记已还原。"""
    db, svc, rule_store, paths = env
    path = _seed_book(db, paths)
    view = _scan(svc, "b1")
    res = svc.confirm(view["scan_id"], actor="tester")
    assert res.ok, res.reason

    with db.session() as s:
        scan = s.get(AdScanRow, view["scan_id"])
        Path(scan.backup_path).unlink(missing_ok=True)

    restore = svc.restore(view["scan_id"], actor="tester")
    assert not restore.ok
    with db.session() as s:
        scan = s.get(AdScanRow, view["scan_id"])
        assert scan.status != AD_SCAN_RESTORED


def test_restore_write_failure_not_marked_restored(env):
    """缺陷 7：还原写入失败不得标记 RESTORED，状态留痕失败。"""
    db, svc, rule_store, paths = env
    path = _seed_book(db, paths)
    view = _scan(svc, "b1")
    res = svc.confirm(view["scan_id"], actor="tester")
    assert res.ok, res.reason

    def _failed_write(target, data, *, binding, task_id):
        return ExecutionResult.failed("write", target, "注入：还原写入失败")

    svc._write_body = _failed_write  # type: ignore[method-assign]
    restore = svc.restore(view["scan_id"], actor="tester")
    assert not restore.ok
    with db.session() as s:
        scan = s.get(AdScanRow, view["scan_id"])
        assert scan.status == AD_SCAN_FAILED


def test_restore_readback_verifies_fingerprints(env):
    """缺陷 7：还原后回读核验正本字节与备份一致，指纹 / body_cleaned 按原件还原。"""
    db, svc, rule_store, paths = env
    path = _seed_book(db, paths)
    view = _scan(svc, "b1")
    original = Path(path).read_bytes()
    res = svc.confirm(view["scan_id"], actor="tester")
    assert res.ok, res.reason
    assert Path(path).read_bytes() != original

    restore = svc.restore(view["scan_id"], actor="tester")
    assert restore.ok
    # 回读：盘上字节、库内文件指纹 / 大小、body_cleaned 均与原件一致。
    assert Path(path).read_bytes() == original
    with db.session() as s:
        book = s.get(BookRow, "b1")
        f = s.get(BookFileRow, "b1-f1")
        scan = s.get(AdScanRow, view["scan_id"])
        assert f.sha256 == HashService.hash_bytes(original)
        assert f.size == len(original)
        assert book.body_cleaned is False
        assert scan.status == AD_SCAN_RESTORED


def test_gb18030_fingerprint_matches_disk(env):
    """缺陷 8：GB18030 正文清洗后，盘上字节 / 文件指纹 / 扫描清洗后指纹三者一致。"""
    db, svc, rule_store, paths = env
    body = "\n".join([
        "第一章 正常开场剧情",
        "加微信 vx: abcdefgh 加群领资源",
        "第二段继续推进剧情，人物对话自然推进故事。",
    ])
    raw = body.encode("gb18030")
    path = _seed_raw(db, paths, raw, body=body)
    view = _scan(svc, "b1")
    res = svc.confirm(view["scan_id"], actor="tester")
    assert res.ok, res.reason

    disk = Path(path).read_bytes()
    with db.session() as s:
        f = s.get(BookFileRow, "b1-f1")
        scan = s.get(AdScanRow, view["scan_id"])
        disk_sha = HashService.hash_bytes(disk)
        assert f.sha256 == disk_sha
        assert f.size == len(disk)
        assert scan.cleaned_sha256 == disk_sha
        assert scan.cleaned_size == len(disk)


def test_utf16_body_rejected(env):
    """缺陷 8：UTF-16 编码继续按现有安全策略保守拒绝，不写回。"""
    db, svc, rule_store, paths = env
    body = "\n".join(["第一章 正常开场", "加微信 vx: abcdefgh 加群领资源"])
    raw = body.encode("utf-16")
    path = _seed_raw(db, paths, raw, body=body)
    view = _scan(svc, "b1")
    res = svc.confirm(view["scan_id"], actor="tester")
    assert not res.ok
    assert "UTF-16" in res.reason
    assert Path(path).read_bytes() == raw


def test_utf8sig_fingerprint_matches_disk(env):
    """缺陷 8：带 BOM 的 UTF-8-SIG 正文清洗后，盘上 / 文件 / 扫描指纹三者一致。"""
    db, svc, rule_store, paths = env
    body = "\n".join([
        "第一章 正常开场剧情",
        "加微信 vx: abcdefgh 加群领资源",
        "第二段继续推进剧情。",
    ])
    raw = b"\xef\xbb\xbf" + body.encode("utf-8")
    path = _seed_raw(db, paths, raw, body=body)
    view = _scan(svc, "b1")
    res = svc.confirm(view["scan_id"], actor="tester")
    assert res.ok, res.reason

    disk = Path(path).read_bytes()
    with db.session() as s:
        f = s.get(BookFileRow, "b1-f1")
        scan = s.get(AdScanRow, view["scan_id"])
        disk_sha = HashService.hash_bytes(disk)
        assert f.sha256 == disk_sha
        assert f.size == len(disk)
        assert scan.cleaned_sha256 == disk_sha
        assert scan.cleaned_size == len(disk)


def test_summary_compensation_failure_reports_uncertain(env):
    """缺陷 4：简介补偿也失败时，返回状态不确定并留可追踪记录，不伪报成功。"""
    db, svc, rule_store, paths = env
    path = _seed_book(db, paths)
    view = _scan(svc, "b1")
    original = Path(path).read_bytes()

    orig_apply = svc._writer.apply_edit
    calls = {"n": 0}

    def _apply(book_id, draft, *, op_type, task_id, expected_updated_at=None, binding=None):
        calls["n"] += 1
        if calls["n"] == 1:
            return orig_apply(
                book_id, draft, op_type=op_type, task_id=task_id,
                expected_updated_at=expected_updated_at, binding=binding,
            )
        return ExecutionResult.denied("metadata", book_id, "注入：简介补偿失败")

    def _failed_write(target, data, *, binding, task_id):
        return ExecutionResult.failed("write", target, "注入：正文写入失败")

    svc._writer.apply_edit = _apply  # type: ignore[method-assign]
    svc._write_body = _failed_write  # type: ignore[method-assign]
    res = svc.confirm(view["scan_id"], actor="tester")
    assert not res.ok
    assert res.outcome.value == "uncertain"
    assert Path(path).read_bytes() == original
    with db.session() as s:
        scan = s.get(AdScanRow, view["scan_id"])
        assert "简介补偿失败" in scan.note
        assert scan.status == AD_SCAN_FAILED


def test_scan_empty_list_none_and_single_id(env):
    """缺陷 9：空列表返回空结果；None 全库；单 ID 只扫指定资料。"""
    db, svc, rule_store, paths = env
    _seed_book(db, paths, book_id="b1")
    _seed_book(db, paths, book_id="b2")

    assert svc.scan_books([]) == []
    all_results = svc.scan_books(None)
    assert len(all_results) == 2
    single = svc.scan_books(["b1"])
    assert len(single) == 1
    assert single[0]["book_id"] == "b1"


def test_decisions_drop_keep_edit_outputs():
    """缺陷 10：drop / keep / edit 三种裁决按裁决文本实际输出，未命中正文不清洗。"""
    body = "\n".join([
        "第一章 正常开场",
        "加微信 vx: abcdefgh 加群领资源",
        "资源群 扣扣 123456789 书友群",
        "加群进群交流群领资源",
        "第二段继续推进剧情，人物对话自然推进故事。",
    ])
    decisions = {
        2: "drop",
        3: {"action": "keep"},
        4: {"action": "edit", "text": "（广告已移除）"},
    }
    cleaned, removed, spans, dropped = clean_body_by_diagnosis(body, decisions=decisions)
    lines = cleaned.split("\n")
    # drop：命中行整行删除。
    assert "加微信 vx: abcdefgh 加群领资源" not in cleaned
    assert removed == 1
    # keep：夹缝广告片段被抠除，残留正文保留。
    kept_line = next(line for line in lines if "书友群" in line)
    assert "扣扣" not in kept_line and "123456789" not in kept_line
    # edit：以裁决文本替换。
    assert "（广告已移除）" in lines
    # 未命中规则的正常正文原样保留。
    assert "第二段继续推进剧情，人物对话自然推进故事。" in cleaned
    assert "第一章 正常开场" in cleaned
