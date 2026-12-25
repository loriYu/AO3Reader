"""D6-A · 审计落库 / 三档可靠来源 / 两维分离 / 补写恢复定向测试（隔离环境）。

口径（R4 §3 / §8.2）：
- 执行前审计三档：库可用→意图落库；库故障但 journal 落盘并取得提交确认→等效执行前
  审计；库与 journal 均不可用→阻断，不伪造已持久化记录；
- 业务结果 × 审计状态两维分离：审计写入失败不把已确认业务成功降为 UNCERTAIN；
- 补写幂等去重、不重执行业务副作用；UNCERTAIN 不自动重跑；
- 脱敏：凭据 / 令牌 / 邮箱 / 站点标识命中项占位；受控查询不暴露凭据原文。

全程 ``tmp_path`` 隔离 SQLite 与本地 journal 目录，不连接真实云盘、不写正式库、
不触碰缤纷云。
"""

from __future__ import annotations

import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from ncm2.db.database import Database
from ncm2.library.seed import seed_sample
from ncm2.security import AuditService, Outcome


class _BrokenDB:
    """模拟审计库不可用：任何会话取用都抛 OSError。"""

    @contextmanager
    def session(self):
        raise OSError("simulated audit database unavailable")
        yield  # pragma: no cover


def _fresh_db(tmp_path: Path) -> Database:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    seed_sample(db)
    return db


def test_intent_persisted_to_db_and_success_recorded(tmp_path: Path):
    """库可用：意图落库后执行；业务成功 → 审计 RECORDED，落 EXEC_SUCCESS。"""
    db = _fresh_db(tmp_path)
    audit = AuditService(db)

    handle = audit.begin_intent(
        task_id="t-1", grant_id="g-1", source="default", action="metadata_write",
        category="local", mode_snapshot="home", object_summary=["b1"],
    )
    assert handle.persisted is True
    assert handle.medium == "db"
    assert handle.intent_id

    audit.mark_started(handle.intent_id, mode_version="1")
    state = audit.complete_intent(handle.intent_id, Outcome.SUCCESS)
    assert state == "recorded"

    events = audit.list_events(task_id="t-1")
    assert len(events) == 1
    assert events[0]["event_type"] == "EXEC_SUCCESS"
    assert events[0]["result"] == "success"
    db.close()


def test_db_failure_journal_ok_is_equivalent_pre_audit(tmp_path: Path):
    """库故障、journal 落盘成功：等效执行前审计，意图可从 journal 恢复。"""
    journal = tmp_path / "journal"
    audit = AuditService(_BrokenDB(), journal_dir=journal)

    handle = audit.begin_intent(
        task_id="t-2", grant_id="g-2", action="metadata_write",
        object_summary=["b2"],
    )
    assert handle.persisted is True
    assert handle.medium == "journal"
    assert (journal / "audit_intents.jsonl").exists()

    # 重启：新服务实例扫描同一 journal，未闭环条目可被识别。
    reopened = AuditService(_BrokenDB(), journal_dir=journal)
    pending = reopened.list_pending_repair()
    assert any(p["intent_id"] == handle.intent_id for p in pending)


def test_db_and_journal_both_unavailable_blocks_without_forged_record(tmp_path: Path):
    """库与 journal 均不可用：阻断，不伪造已持久化意图记录。"""
    audit = AuditService(_BrokenDB(), journal_dir=None)
    handle = audit.begin_intent(task_id="t-3", action="metadata_write")

    assert handle.persisted is False
    assert handle.medium == "unavailable"
    assert handle.intent_id == ""
    # 不得留下任何意图文件 / 记录。
    assert not (tmp_path / "journal").exists()


def test_two_dimensions_separated_success_not_downgraded_on_audit_failure(tmp_path: Path):
    """审计写入失败：业务 SUCCESS 不被降为 UNCERTAIN，审计状态 PENDING_REPAIR。"""
    audit = AuditService(None, journal_dir=tmp_path / "journal")  # 无库 → 执行后审计不可用
    handle = audit.begin_intent(task_id="t-4", grant_id="g-4", action="metadata_write")
    assert handle.persisted is True  # 意图经 journal 可靠持久化

    state = audit.complete_intent(handle.intent_id, Outcome.SUCCESS)
    assert state == "pending_repair"

    intent = audit._get_intent(handle.intent_id)  # noqa: SLF001 - 内部取值断言
    assert intent["outcome"] == "success"
    assert intent["audit_state"] == "pending_repair"
    # 业务结果未被改成 uncertain；审计维度独立留痕。
    assert intent["outcome"] != "uncertain"
    # 审计库不可用，无结果事件落库。
    assert audit.list_events() == []


def test_repair_replay_is_idempotent_no_duplicate_event(tmp_path: Path):
    """同一意图补写多次只落一条结果事件；不重复产生业务副作用（本方法只记账）。"""
    db = _fresh_db(tmp_path)
    audit = AuditService(db)
    handle = audit.begin_intent(task_id="t-5", action="metadata_write")

    # 首轮回写失败（无库场景在另一例覆盖；这里先制造待补写：直接标记待补写）。
    audit._update_intent(  # noqa: SLF001
        handle.intent_id, status="repair_pending", outcome="success",
        audit_state="pending_repair",
    )

    first = audit.replay_repair(handle.intent_id, verified_outcome=Outcome.SUCCESS)
    second = audit.replay_repair(handle.intent_id, verified_outcome=Outcome.SUCCESS)
    assert first is True
    assert second is True  # 幂等返回，不重复落事件

    events = audit.list_events(task_id="t-5")
    assert len(events) == 1
    assert events[0]["event_type"] == "EXEC_SUCCESS"
    db.close()


def test_uncertain_not_auto_retried(tmp_path: Path):
    """无法确认副作用结果：记 UNCERTAIN，不自动重跑，不新增成功事件。"""
    db = _fresh_db(tmp_path)
    audit = AuditService(db)
    handle = audit.begin_intent(task_id="t-6", action="metadata_write")
    audit._update_intent(  # noqa: SLF001
        handle.intent_id, status="repair_pending", outcome="uncertain",
        audit_state="pending_repair",
    )

    result = audit.replay_repair(handle.intent_id, verified_outcome=Outcome.UNCERTAIN)
    assert result is False
    intent = audit._get_intent(handle.intent_id)  # noqa: SLF001
    assert intent["status"] == "uncertain"
    assert audit.list_events(task_id="t-6") == []
    db.close()


def test_sensitive_fields_redacted_in_audit_view(tmp_path: Path):
    """凭据 / 令牌 / 邮箱 / 站点标识在审计视图中以 <redacted> 占位。"""
    db = _fresh_db(tmp_path)
    audit = AuditService(db)
    audit.record_event(
        "PERMISSION_DENIED", task_id="t-7", action="metadata_write",
        target="secret.txt",
        reason="password=hunter2 登录失败，联系 user@example.invalid 复核",
        detail={"token": "abcdef123", "site": "example.invalid"},
    )
    events = audit.list_events(task_id="t-7")
    assert len(events) == 1
    view = events[0]
    blob = view["reason"] + view["target"] + view["detail_json"]
    # 凭据键值对与邮箱被占位；裸站点名本轮不在脱敏清单（保守限定，待拍板）。
    assert "hunter2" not in blob
    assert "user@" not in blob
    assert "abcdef123" not in blob
    assert "<redacted>" in blob
    db.close()


def test_controlled_query_filters_by_task_and_grant(tmp_path: Path):
    """受控查询按 task_id / grant_id 过滤；不返回无关事件。"""
    db = _fresh_db(tmp_path)
    audit = AuditService(db)
    audit.record_event("EXEC_SUCCESS", task_id="t-8", grant_id="g-8", action="metadata_write")
    audit.record_event("EXEC_FAILURE", task_id="t-9", grant_id="g-9", action="metadata_write")

    by_task = audit.list_events(task_id="t-8")
    assert [e["task_id"] for e in by_task] == ["t-8"]
    by_grant = audit.list_events(grant_id="g-9")
    assert [e["grant_id"] for e in by_grant] == ["g-9"]
    db.close()


def test_journal_append_only_keeps_prior_snapshot_after_update(tmp_path: Path):
    """A-1：状态更新追加为事件行，不截断重写；此前 snapshot 行完整保留。"""
    import json

    journal = tmp_path / "journal"
    audit = AuditService(None, journal_dir=journal)
    handle = audit.begin_intent(task_id="j-1", action="metadata_write")
    assert handle.persisted

    ok = audit.mark_started(handle.intent_id, mode_version="1")
    assert ok is True

    raw = (journal / "audit_intents.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(raw) == 2  # snapshot 基线 + update 增量，未被重写成一行
    first, second = json.loads(raw[0]), json.loads(raw[1])
    assert first["rec"] == "snapshot" and first["intent_id"] == handle.intent_id
    assert second["rec"] == "update" and second["status"] == "started"

    # 重启归并：最新状态为 started，原始要素不丢。
    reopened = AuditService(None, journal_dir=journal)
    intent = reopened._get_intent(handle.intent_id)  # noqa: SLF001
    assert intent["status"] == "started"
    assert intent["task_id"] == "j-1"


def test_journal_dir_fsync_on_create_and_append(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A-1：首次创建与追加都逐级同步目录链；新建目录及其上级目录项可靠落名。"""
    journal = tmp_path / "journal"
    audit = AuditService(None, journal_dir=journal)

    if sys.platform == "win32":
        win_calls: list[str] = []

        def spy_windows(path: Path) -> None:
            win_calls.append(str(path))

        monkeypatch.setattr(AuditService, "_fsync_dir_windows", staticmethod(spy_windows))

        handle = audit.begin_intent(task_id="j-3", action="metadata_write")
        assert handle.persisted
        # 首次创建：journal 目录与其父目录（新建目录项落名进父目录）都进入同步链。
        assert str(journal) in win_calls
        assert str(tmp_path) in win_calls

        before = len(win_calls)
        assert audit.mark_started(handle.intent_id, mode_version="1") is True
        # 追加：再次走目录持久化路径。
        assert len(win_calls) > before
        return

    import os as _os
    import ncm2.security.audit_service as svc

    opened_dirs: list[str] = []
    fsync_count: list[int] = [0]
    real_open = _os.open
    real_fsync = _os.fsync

    def spy_open(path, flags, *args, **kwargs):
        # 文件写入走内建 open()，不经 os.open；这里 os.open 只可能是目录 fd。
        opened_dirs.append(str(path))
        return real_open(path, flags, *args, **kwargs)

    def spy_fsync(fd):
        fsync_count[0] += 1
        return real_fsync(fd)

    monkeypatch.setattr(svc.os, "open", spy_open)
    monkeypatch.setattr(svc.os, "fsync", spy_fsync)

    handle = audit.begin_intent(task_id="j-3", action="metadata_write")
    assert handle.persisted
    # 首次创建：journal 目录与其父目录（新建目录项落名进父目录）都被打开并同步。
    assert str(journal) in opened_dirs
    assert str(tmp_path) in opened_dirs
    assert fsync_count[0] >= 2

    before_open = len(opened_dirs)
    before_fsync = fsync_count[0]
    assert audit.mark_started(handle.intent_id, mode_version="1") is True
    # 追加：再次走目录持久化路径，文件内容再次 fsync。
    assert len(opened_dirs) > before_open
    assert fsync_count[0] > before_fsync


def test_journal_dir_fsync_failure_marks_intent_unavailable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A-1：目录同步失败必须上抛，begin_intent 判持久化不可用，不得报告成功。"""
    audit = AuditService(None, journal_dir=tmp_path / "journal")

    def _raise_dir_fsync(path: Path) -> None:
        raise OSError("simulated directory fsync failure")

    monkeypatch.setattr(AuditService, "_fsync_dir", staticmethod(_raise_dir_fsync))

    handle = audit.begin_intent(task_id="j-fail", action="metadata_write")
    assert handle.persisted is False
    assert handle.medium == "unavailable"
    assert handle.intent_id == ""


def test_journal_multi_level_new_dir_syncs_parent_entries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A-1：多层新建 journal 目录时逐级同步每一级目录项，不只同步最末级。"""
    deep = tmp_path / "a" / "b" / "c"
    audit = AuditService(None, journal_dir=deep)

    expect = (
        str(tmp_path),
        str(tmp_path / "a"),
        str(tmp_path / "a" / "b"),
        str(deep),
    )

    if sys.platform == "win32":
        win_calls: list[str] = []

        def spy_windows(path: Path) -> None:
            win_calls.append(str(path))

        monkeypatch.setattr(AuditService, "_fsync_dir_windows", staticmethod(spy_windows))
        handle = audit.begin_intent(task_id="j-deep", action="metadata_write")
        assert handle.persisted
        # 新建链 a/b/c 每一级 + 已存在祖先 tmp_path 都进入同步链。
        for item in expect:
            assert item in win_calls, item
        return

    import os as _os
    import ncm2.security.audit_service as svc

    opened_dirs: list[str] = []
    real_open = _os.open

    def spy_open(path, flags, *args, **kwargs):
        opened_dirs.append(str(path))
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(svc.os, "open", spy_open)

    handle = audit.begin_intent(task_id="j-deep", action="metadata_write")
    assert handle.persisted
    # 新建链 a/b/c 每一级 + 已存在祖先 tmp_path 都进入同步链。
    for item in expect:
        assert item in opened_dirs, item


def test_journal_recovers_prior_intent_after_corrupted_tail(tmp_path: Path):
    """A-1：模拟崩溃尾行损坏，此前已提交意图仍可恢复，坏行逐行跳过。"""
    journal = tmp_path / "journal"
    audit = AuditService(None, journal_dir=journal)
    handle = audit.begin_intent(task_id="j-2", action="metadata_write")

    # 模拟崩溃时半写的损坏尾行（JSON 未闭合）。
    with open(journal / "audit_intents.jsonl", "a", encoding="utf-8") as f:
        f.write('{"rec": "update", "intent_id": "broken-tail"\n')

    reopened = AuditService(None, journal_dir=journal)
    pending = reopened.list_pending_repair()
    assert any(
        p["intent_id"] == handle.intent_id and p["task_id"] == "j-2" for p in pending
    )


def test_mark_started_false_when_neither_medium_persists(tmp_path: Path):
    """A-2：库与 journal 都无法可靠登记 STARTED 时返回 False，不冒充已登记。"""
    db = _fresh_db(tmp_path)
    audit = AuditService(db)
    handle = audit.begin_intent(task_id="s-1", action="metadata_write")
    assert handle.persisted
    db.close()

    # 新实例：库不可用、journal 未配置 → 两载体都无法回写 STARTED。
    reopened = AuditService(_BrokenDB(), journal_dir=None)
    started = reopened.mark_started(handle.intent_id)
    assert started is False


def test_mark_started_falls_back_to_journal_when_db_unavailable(tmp_path: Path):
    """A-2：库临时不可用时 STARTED 降级 journal 落盘成功，视为可靠登记。"""
    journal = tmp_path / "journal"
    audit = AuditService(_BrokenDB(), journal_dir=journal)
    handle = audit.begin_intent(task_id="s-2", action="metadata_write")
    assert handle.persisted and handle.medium == "journal"

    assert audit.mark_started(handle.intent_id, mode_version="1") is True

    reopened = AuditService(_BrokenDB(), journal_dir=journal)
    intent = reopened._get_intent(handle.intent_id)  # noqa: SLF001
    assert intent["status"] == "started"
    assert intent["task_id"] == "s-2"


def test_reboot_records_pending_repair_from_db(tmp_path: Path):
    """重启后从库表扫描识别待补写意图（任务 / 对象 / 后续实际痕迹受控核对依据）。"""
    db = _fresh_db(tmp_path)
    audit = AuditService(db)
    handle = audit.begin_intent(task_id="t-10", grant_id="g-10", action="metadata_write")
    audit.complete_intent(handle.intent_id, Outcome.FAILED)
    # 模拟结果回写失败：置待补写。
    audit._update_intent(  # noqa: SLF001
        handle.intent_id, status="repair_pending", audit_state="pending_repair",
    )
    db.close()

    reopened = AuditService(_fresh_db(tmp_path))
    pending = reopened.list_pending_repair()
    assert any(p["intent_id"] == handle.intent_id and p["task_id"] == "t-10" for p in pending)
    reopened._db.close()


class _FakeFunc:
    """替身 ctypes 函数：可挂 restype/argtypes（对齐 ``_CFuncPtr`` 接口），按注入值返回。"""

    def __init__(self, return_value: Any, on_call: Any = None) -> None:
        self._return_value = return_value
        self._on_call = on_call
        self.restype: Any = None
        self.argtypes: list[Any] = []

    def __call__(self, *args: Any) -> Any:
        if self._on_call is not None:
            self._on_call(*args)
        return self._return_value


class _FakeKernel32:
    """替身 kernel32：记录句柄关闭，按注入结果模拟打开 / flush 成败。"""

    def __init__(self, open_ret: Any, flush_ret: int) -> None:
        self.closed: list[Any] = []
        self.CreateFileW = _FakeFunc(open_ret)
        self.FlushFileBuffers = _FakeFunc(flush_ret)
        self.CloseHandle = _FakeFunc(0, on_call=lambda h: self.closed.append(h))


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 目录句柄 FlushFileBuffers 专用路径")
class TestWindowsDirSync:
    """Windows 专用目录项持久化：真实句柄路径与失败 fail-closed 注入。"""

    def test_real_existing_directory_flushes(self, tmp_path: Path) -> None:
        """自建目录经读写句柄 FlushFileBuffers 成功，不抛异常。"""
        AuditService._fsync_dir_windows(tmp_path)

    def test_missing_directory_fails_closed(self, tmp_path: Path) -> None:
        """目录不存在：打开失败抛 OSError，不伪装持久化成功。"""
        missing = tmp_path / "nope-not-exist"
        with pytest.raises(OSError):
            AuditService._fsync_dir_windows(missing)

    def test_open_failure_fails_closed(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """句柄打开失败：抛 OSError，begin_intent 判 journal 不可用、零伪造记录。"""
        import ctypes

        invalid = ctypes.wintypes.HANDLE(-1).value
        fake = _FakeKernel32(open_ret=invalid, flush_ret=0)
        monkeypatch.setattr(ctypes, "WinDLL", lambda name, use_last_error=False: fake)

        with pytest.raises(OSError):
            AuditService._fsync_dir_windows(tmp_path)

        audit = AuditService(None, journal_dir=tmp_path / "journal")
        handle = audit.begin_intent(task_id="w-open", action="metadata_write")
        assert handle.persisted is False
        assert handle.medium == "unavailable"
        assert handle.intent_id == ""

    def test_flush_failure_fails_closed_and_closes_handle(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """flush 失败：抛 OSError，句柄在 finally 关闭；begin_intent 判不可用。"""
        import ctypes

        fake = _FakeKernel32(open_ret=1, flush_ret=0)
        monkeypatch.setattr(ctypes, "WinDLL", lambda name, use_last_error=False: fake)

        with pytest.raises(OSError):
            AuditService._fsync_dir_windows(tmp_path)
        assert fake.closed == [1]

        audit = AuditService(None, journal_dir=tmp_path / "journal")
        handle = audit.begin_intent(task_id="w-flush", action="metadata_write")
        assert handle.persisted is False
        assert handle.medium == "unavailable"
        assert handle.intent_id == ""


def test_fsync_dir_dispatches_to_windows_impl_on_win32(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """win32 分派到 Windows 专用实现，不走 POSIX 目录 fd 路径。"""
    win_calls: list[Path] = []
    monkeypatch.setattr(AuditService, "_fsync_dir_windows", staticmethod(lambda p: win_calls.append(p)))
    monkeypatch.setattr(sys, "platform", "win32")

    AuditService._fsync_dir(tmp_path)
    assert len(win_calls) == 1


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX 目录 fd 路径仅非 Windows 可用")
def test_fsync_dir_keeps_posix_path_on_non_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """非 Windows 保持原 POSIX 目录 fd 路径，不进入 Windows 实现。"""
    import os as _os

    win_calls: list[Path] = []
    monkeypatch.setattr(AuditService, "_fsync_dir_windows", staticmethod(lambda p: win_calls.append(p)))
    monkeypatch.setattr(sys, "platform", "linux")

    opened: list[str] = []
    real_open = _os.open
    monkeypatch.setattr(
        _os, "open",
        lambda p, f, *a, **k: opened.append(str(p)) or real_open(p, f, *a, **k),
    )

    AuditService._fsync_dir(tmp_path)
    assert win_calls == []
    assert str(tmp_path) in opened
