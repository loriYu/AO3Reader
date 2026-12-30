"""NCM2 · UV-7A 同机跨进程授权线性化 — 多进程定向测试。

前提口径（与《UV-7A 设计与测试方案》一致）：
- 本套件用真实独立 ``spawn`` 子进程竞争隔离 SQLite 上的同一 ONCE 授权；
  不使用线程冒充进程，不依赖 sleep 猜测竞态，同步用 ``Barrier`` / ``Queue``。
- 测试秘密由父进程生成一次性随机 32B，经权限 0o600 临时文件传给两个子进程；
  不进 argv、不进日志、测试结束清理；读取失败 / 权限过宽直接判失败。
- 生产装配仍是每进程随机秘密；本套件只在测试注入相同秘密的前提下，压测持久层
  CAS 原子性。不宣称生产多进程授权已可用，不宣称 UV-7 整体解决。

环境：Linux offscreen（Python 3.12 / pytest / SQLAlchemy + SQLite WAL）；不代表
Windows 实机验收。隔离 tmp_path 库 / 目录，不连 N1 正式库、正式目录或真实云端。
"""

from __future__ import annotations

import json
import os
import secrets
import multiprocessing as mp
import stat
import sys
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import event
from sqlalchemy.exc import OperationalError

from ncm2.db.database import Database
from ncm2.library import orm
from ncm2.security import (
    Action,
    GrantConsumedError,
    GrantIntegrityError,
    GrantObject,
    GrantPersistenceUnavailableError,
    GrantService,
    Mode,
    Scope,
    Source,
)

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
TESTS_DIR = Path(__file__).resolve().parent

# NTFS 不强制 POSIX owner/group/other 位：0o600 模式位在 Windows 不可由 stat
# 表达。本套件的 POSIX 位独占断言仅在非 Windows 平台生效；秘密文件仍必须存在、
# 可读且内容匹配（见 worker 读取与 fixture 载荷校验），Windows ACL 独占判定属
# 后续独立批次的源码适配，本批不删除秘密文件保护断言。
IS_WIN32 = sys.platform == "win32"


# --------------------------------------------------------------------------- #
# 子进程 worker（spawn 按 ``module:qualname`` 重新导入，必须为模块顶层函数）
# --------------------------------------------------------------------------- #


def _read_secret_file(path: str) -> tuple[bytes, str]:
    """读取秘密文件；权限过宽 / 读取失败抛错（由 worker 记为 setup_error）。"""
    p = Path(path)
    if not IS_WIN32:
        mode = p.stat().st_mode
        if mode & 0o077 != 0:
            raise RuntimeError(f"秘密文件权限过宽: {stat.S_IMODE(mode):o}")
    data = json.loads(p.read_text("utf-8"))
    return bytes.fromhex(data["secret"]), data["issuer_ref"]


def _consume_kwargs(payload: dict[str, Any]) -> dict[str, Any]:
    return dict(
        grant_id=payload["grant_id"],
        task_id=payload["task_id"],
        objects=[GrantObject(**o) for o in payload["objects"]],
        action=Action(payload["action"]),
        scope=Scope(payload["scope"]),
        target_drive=payload["target_drive"],
        target_path=payload["target_path"],
        param_digest=payload["param_digest"],
        preview_digest=payload["preview_digest"],
    )


def _compete_worker(
    db_path: str,
    secret_path: str,
    payload_path: str,
    barrier: mp.Barrier | None,
    queue: mp.Queue,
    index: int,
    busy_timeout_ms: int | None = None,
    ready_queue: mp.Queue | None = None,
) -> None:
    """竞争同一授权：Barrier 同步起步（可空），结果经 Queue 回传。"""
    res: dict[str, Any] = {"index": index, "outcome": "pending"}
    db: Database | None = None
    try:
        secret, issuer_ref = _read_secret_file(secret_path)
        payload = json.loads(Path(payload_path).read_text("utf-8"))
        db = Database(db_path)
        if busy_timeout_ms is not None:
            # NullPool 每会话新开连接；在 connect 监听上设短 busy_timeout，保证真正
            # 消费的那条连接用短超时，而不是只设在一次性连接上。
            def _short_timeout(dbapi_conn: Any, _record: Any) -> None:
                cur = dbapi_conn.cursor()
                cur.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)}")
                cur.close()
            event.listen(db.engine, "connect", _short_timeout)
        svc = GrantService(db, secret=secret, issuer_ref=issuer_ref)
        if barrier is not None:
            barrier.wait(timeout=5.0)
        if ready_queue is not None:
            ready_queue.put("ready")
        try:
            rec = svc.consume(**_consume_kwargs(payload))
            res.update(outcome="consumed", status=rec.status,
                       uses_remaining=rec.uses_remaining)
        except GrantConsumedError:
            res["outcome"] = "rejected_consumed"
        except GrantIntegrityError:
            res["outcome"] = "rejected_integrity"
        except GrantPersistenceUnavailableError:
            res["outcome"] = "rejected_persist"
    except Exception as exc:  # noqa: BLE001 - worker 收口为 setup_error，父进程判失败
        res["outcome"] = "setup_error"
        res["error"] = repr(exc)
    finally:
        if db is not None:
            db.close()
    queue.put(res)


def _persist_failure_worker(
    db_path: str,
    secret_path: str,
    payload_path: str,
    queue: mp.Queue,
    index: int,
) -> None:
    """C. 消费事务中途持久层异常：不得留下半完成消费，不得伪造成功。"""
    res: dict[str, Any] = {"index": index, "outcome": "pending"}
    db: Database | None = None
    try:
        secret, issuer_ref = _read_secret_file(secret_path)
        payload = json.loads(Path(payload_path).read_text("utf-8"))
        db = Database(db_path)
        svc = GrantService(db, secret=secret, issuer_ref=issuer_ref)

        class _BrokenDB:
            def session(self):
                raise OperationalError(
                    "injected statement", {}, "injected lock / connection failure"
                )

        svc._db = _BrokenDB()  # noqa: SLF001 - 测试夹具内注入持久层故障
        try:
            svc.consume(**_consume_kwargs(payload))
            res["outcome"] = "consumed"  # 不应到达
        except GrantPersistenceUnavailableError:
            res["outcome"] = "rejected_persist"
        except GrantConsumedError:
            res["outcome"] = "rejected_consumed"
    except Exception as exc:  # noqa: BLE001
        res["outcome"] = "setup_error"
        res["error"] = repr(exc)
    finally:
        if db is not None:
            db.close()
    queue.put(res)


def _crash_before_commit_worker(
    db_path: str,
    secret_path: str,
    payload_path: str,
    sig_queue: mp.Queue,
    queue: mp.Queue,
) -> None:
    """E-A. 走真实 ``consume()``（HMAC/绑定/CAS 主路径），在提交前硬崩溃。

    ``before_commit`` 会话事件在 CAS 更新已落、事务尚未 commit 时触发；钩子内发
    同步信号后立即 ``os._exit(1)``，不提交、不关闭。SQLite 下次打开按日志回滚，
    不得留下半完成消费。本用例不绕过 HMAC、绑定检查和 CAS 条件更新主路径。
    """
    db: Database | None = None
    try:
        secret, issuer_ref = _read_secret_file(secret_path)
        payload = json.loads(Path(payload_path).read_text("utf-8"))
        db = Database(db_path)

        def _before_commit(_session: Any) -> None:
            # CAS 已更新、提交前：信号落管后硬退出；os._exit 前先关闭并 join feeder，
            # 避免杀掉 Queue 后台线程导致信号丢失。
            sig_queue.put("ready")
            sig_queue.close()
            sig_queue.join_thread()
            os._exit(1)  # 不 commit、不 close：模拟进程异常退出

        event.listen(db._session_factory, "before_commit", _before_commit)
        svc = GrantService(db, secret=secret, issuer_ref=issuer_ref)
        svc.consume(**_consume_kwargs(payload))
        # 不应到达：钩子应在提交前终止进程。
        queue.put({"outcome": "consumed"})
    except Exception as exc:  # noqa: BLE001
        queue.put({"outcome": "setup_error", "error": repr(exc)})
    finally:
        if db is not None:
            db.close()


def _holder_worker(
    db_path: str,
    grant_id: str,
    held_queue: mp.Queue,
    write_queue: mp.Queue,
    comp_done_queue: mp.Queue,
    out_queue: mp.Queue,
) -> None:
    """D. 持有真实未提交写事务 / SQLite 写锁，直到竞争者写操作超时拒绝。

    序列：flush 后持锁 → 报 held → 等竞争者在写 SQL 前信号（write_queue）→
    继续持锁不释放 → 等竞争者经专用 comp_done_queue 回传结束 → 再回滚释放。
    父子与兄弟握手走独立队列，holder 不取走父进程的结果队列。
    """
    db: Database | None = None
    session = None
    try:
        db = Database(db_path)
        session = db._session_factory()  # noqa: SLF001 - 测试夹具内持事务
        row = session.get(orm.AuthGrantRow, grant_id)
        row.reject_reason = "holder txn"
        session.flush()
        held_queue.put("held")
        # 等竞争者真正进入 CAS 写 SQL（before_cursor_execute 信号），不按 sleep 猜竞态。
        write_queue.get(timeout=5.0)
        # 收到信号后继续持锁，不得立即释放；等竞争者超时拒绝结束后再回滚。
        comp_done_queue.get(timeout=5.0)
        session.rollback()
        out_queue.put({"outcome": "released"})
    except Exception as exc:  # noqa: BLE001
        out_queue.put({"outcome": "setup_error", "error": repr(exc)})
    finally:
        if session is not None:
            session.close()
        if db is not None:
            db.close()


def _locked_competitor_worker(
    db_path: str,
    secret_path: str,
    payload_path: str,
    write_queue: mp.Queue,
    comp_done_queue: mp.Queue,
    out_queue: mp.Queue,
    busy_timeout_ms: int,
) -> None:
    """D. 独立 Database / GrantService，短 busy_timeout，在持锁期竞争同一授权。

    在 ``before_cursor_execute`` 事件里，CAS UPDATE 真正下发到 DBAPI 前向 holder 发
    信号；随后 UPDATE 在持锁期阻塞，busy_timeout 到期抛 ``database is locked``，
    由服务层映射为 ``GrantPersistenceUnavailableError``（fail-closed 拒绝）。结果回传
    父进程 out_queue；结束信号走专用 comp_done_queue 通知 holder 释放。
    """
    res: dict[str, Any] = {"outcome": "pending"}
    db: Database | None = None
    try:
        secret, issuer_ref = _read_secret_file(secret_path)
        payload = json.loads(Path(payload_path).read_text("utf-8"))
        db = Database(db_path)

        def _short_timeout(conn: Any, _record: Any) -> None:
            cur = conn.cursor()
            cur.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)}")
            cur.close()

        event.listen(db.engine, "connect", _short_timeout)

        signaled = {"done": False}

        def _before_cursor_execute(
            _conn: Any, _cursor: Any, statement: str, _params: Any,
            _context: Any, _executemany: Any,
        ) -> None:
            upper = statement.lstrip().upper()
            if (
                not signaled["done"]
                and upper.startswith("UPDATE")
                and "auth_grants" in statement
            ):
                signaled["done"] = True
                write_queue.put("about_to_write")

        event.listen(db.engine, "before_cursor_execute", _before_cursor_execute)
        svc = GrantService(db, secret=secret, issuer_ref=issuer_ref)
        try:
            rec = svc.consume(**_consume_kwargs(payload))
            res.update(outcome="consumed", status=rec.status,
                       uses_remaining=rec.uses_remaining)
        except GrantConsumedError:
            res["outcome"] = "rejected_consumed"
        except GrantIntegrityError:
            res["outcome"] = "rejected_integrity"
        except GrantPersistenceUnavailableError:
            res["outcome"] = "rejected_persist"
    except Exception as exc:  # noqa: BLE001
        res["outcome"] = "setup_error"
        res["error"] = repr(exc)
    finally:
        if db is not None:
            db.close()
    out_queue.put(res)
    comp_done_queue.put("done")


def _post_commit_crash_worker(
    db_path: str,
    secret_path: str,
    payload_path: str,
    out_queue: mp.Queue,
) -> None:
    """E-B. 真实 ``consume()`` 提交后、向父进程回传成功前硬崩溃。

    consume() 返回即代表其会话事务已 commit；随后不向父进程回传任何成功结果，
    直接 ``os._exit(1)``。不写日志、不打印秘密。
    """
    db: Database | None = None
    try:
        secret, issuer_ref = _read_secret_file(secret_path)
        payload = json.loads(Path(payload_path).read_text("utf-8"))
        db = Database(db_path)
        svc = GrantService(db, secret=secret, issuer_ref=issuer_ref)
        svc.consume(**_consume_kwargs(payload))
        # 事务已提交；不回传成功，直接硬退出。
        os._exit(1)
    except Exception as exc:  # noqa: BLE001
        out_queue.put({"outcome": "setup_error", "error": repr(exc)})
    finally:
        if db is not None:
            db.close()


# --------------------------------------------------------------------------- #
# 夹具与本地 helper
# --------------------------------------------------------------------------- #


def _issue_local(svc: GrantService) -> Any:
    objs = [GrantObject(book_id="uv7a-book")]
    req = svc.submit_request(
        mode=Mode.OFFICE, action=Action.CLOUD_UPLOAD, scope=Scope.SELECTED,
        source=Source.EXCEPTION, objects=objs, task_id="uv7a-task",
        target_drive="cloud", target_path="/upload",
    )
    fin = svc.finalize_preview(req.grant_id, objects=objs, snapshot_json='{"version":1}')
    return svc.confirm(fin.grant_id)


def _kwargs(rec: Any) -> dict[str, Any]:
    return dict(
        task_id=rec.task_id,
        objects=list(rec.objects),
        action=rec.action,
        scope=rec.scope,
        target_drive=rec.target_drive,
        target_path=rec.target_path,
        param_digest=rec.param_digest,
        preview_digest=rec.preview_digest,
    )


@pytest.fixture()
def shared_grant(tmp_path: Path):
    """父进程签发一条共享秘密授权，写出 0o600 秘密文件与绑定载荷文件。"""
    db_path = tmp_path / "ncm2.db"
    secret = secrets.token_bytes(32)
    issuer_ref = "uv7a-test-issuer"
    db = Database(db_path)
    db.create_all()
    svc = GrantService(db, secret=secret, issuer_ref=issuer_ref)
    rec = _issue_local(svc)

    secret_path = tmp_path / "secret.json"
    fd = os.open(str(secret_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"secret": secret.hex(), "issuer_ref": issuer_ref}, f)
    if not IS_WIN32:
        assert stat.S_IMODE(secret_path.stat().st_mode) == 0o600

    payload = {
        "grant_id": rec.grant_id,
        "task_id": rec.task_id,
        "objects": [
            {"book_id": o.book_id, "file_id": o.file_id, "object_hash": o.object_hash,
             "size": o.size, "version_snapshot": o.version_snapshot}
            for o in rec.objects
        ],
        "action": rec.action,
        "scope": rec.scope,
        "target_drive": rec.target_drive,
        "target_path": rec.target_path,
        "param_digest": rec.param_digest,
        "preview_digest": rec.preview_digest,
    }
    payload_path = tmp_path / "payload.json"
    payload_path.write_text(json.dumps(payload), encoding="utf-8")

    # 子进程需要能导入 ncm2 / 本测试模块；spawn 子进程按 PYTHONPATH 启动。
    existing = os.environ.get("PYTHONPATH", "")
    os.environ["PYTHONPATH"] = os.pathsep.join(
        [str(SRC), str(TESTS_DIR)] + ([existing] if existing else [])
    )

    yield {
        "db_path": str(db_path), "secret_path": str(secret_path),
        "payload_path": str(payload_path), "grant_id": rec.grant_id,
        "svc": svc, "db": db,
    }
    db.close()


def _spawn(ctx: mp.context.BaseContext, target: Any, args: tuple[Any, ...]) -> mp.Process:
    p = ctx.Process(target=target, args=args)
    p.start()
    return p


def _drain(queue: mp.Queue, count: int, timeout: float = 10.0) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    deadline = __import__("time").monotonic() + timeout
    while len(out) < count:
        if __import__("time").monotonic() > deadline:
            raise AssertionError(f"等待子进程结果超时，已收 {len(out)}/{count}")
        out.append(queue.get(timeout=timeout))
    return out


# --------------------------------------------------------------------------- #
# A. 两个独立进程竞争同一 ONCE 授权：恰一成功，另一明确拒绝，终态一致
# --------------------------------------------------------------------------- #


def test_two_processes_compete_one_wins(shared_grant: dict[str, Any]) -> None:
    ctx = mp.get_context("spawn")
    queue = ctx.Queue()
    barrier = ctx.Barrier(2)

    workers = [
        _spawn(ctx, _compete_worker, (
            shared_grant["db_path"], shared_grant["secret_path"],
            shared_grant["payload_path"], barrier, queue, i,
        ))
        for i in range(2)
    ]
    for p in workers:
        p.join(timeout=10.0)
    results = _drain(queue, 2)

    outcomes = [r["outcome"] for r in results]
    assert outcomes.count("consumed") == 1, results
    assert outcomes.count("rejected_consumed") == 1, results
    assert "rejected_integrity" not in outcomes
    assert "setup_error" not in outcomes

    record = shared_grant["svc"].get(shared_grant["grant_id"])
    assert record.status == "consumed"
    assert record.uses_remaining == 0
    assert record.consumed_at is not None


# --------------------------------------------------------------------------- #
# B. 多个独立进程同时竞争：不重复消费，不突破 max_uses=1
# --------------------------------------------------------------------------- #


def test_many_processes_compete_no_double_consume(shared_grant: dict[str, Any]) -> None:
    n = 3
    ctx = mp.get_context("spawn")
    queue = ctx.Queue()
    barrier = ctx.Barrier(n)

    workers = [
        _spawn(ctx, _compete_worker, (
            shared_grant["db_path"], shared_grant["secret_path"],
            shared_grant["payload_path"], barrier, queue, i,
        ))
        for i in range(n)
    ]
    for p in workers:
        p.join(timeout=10.0)
    results = _drain(queue, n)

    outcomes = [r["outcome"] for r in results]
    assert outcomes.count("consumed") == 1, results
    assert outcomes.count("rejected_consumed") == n - 1, results
    assert "setup_error" not in outcomes

    record = shared_grant["svc"].get(shared_grant["grant_id"])
    assert record.status == "consumed"
    assert record.uses_remaining == 0


# --------------------------------------------------------------------------- #
# C. 消费事务中途持久层异常：无半完成状态，不伪造成功
# --------------------------------------------------------------------------- #


def test_mid_transaction_persistence_failure_no_half_state(shared_grant: dict[str, Any]) -> None:
    ctx = mp.get_context("spawn")
    queue = ctx.Queue()
    p = _spawn(ctx, _persist_failure_worker, (
        shared_grant["db_path"], shared_grant["secret_path"],
        shared_grant["payload_path"], queue, 0,
    ))
    p.join(timeout=10.0)
    results = _drain(queue, 1)
    assert results[0]["outcome"] == "rejected_persist", results

    # 未留下半完成消费：授权仍为 ISSUED，可被后续正常流程取用。
    record = shared_grant["svc"].get(shared_grant["grant_id"])
    assert record.status == "issued"
    assert record.uses_remaining == 1


# --------------------------------------------------------------------------- #
# D. 一方持写事务时另一方竞争：锁等待 / 超时拒绝，不得旧快照放行
# --------------------------------------------------------------------------- #


def test_competitor_blocked_by_holder_no_stale_release(shared_grant: dict[str, Any]) -> None:
    """D. 一方持未提交写事务 / 写锁，另一方竞争：锁等待超时被 fail-closed 拒绝。

    确定性序列（不依赖 sleep 猜竞态）：
    1. holder 子进程 flush 后持真实写事务与 SQLite 写锁；
    2. competitor 子进程在 CAS UPDATE 下发 DBAPI 前，经 ``before_cursor_execute`` 信号；
    3. holder 收到信号后继续持锁不释放；competitor 短 busy_timeout（200ms）；
    4. 竞争者 UPDATE 在持锁期阻塞，超时抛 ``database is locked`` → 持久层拒绝；
    5. 授权仍 ISSUED/1，无半消费状态；释放 holder 后数据库恢复可写。
    """
    ctx = mp.get_context("spawn")
    held_q = ctx.Queue()
    write_q = ctx.Queue()
    comp_done_q = ctx.Queue()
    out_q = ctx.Queue()

    holder = _spawn(ctx, _holder_worker, (
        shared_grant["db_path"], shared_grant["grant_id"], held_q, write_q,
        comp_done_q, out_q,
    ))
    assert held_q.get(timeout=5.0) == "held"

    competitor = _spawn(ctx, _locked_competitor_worker, (
        shared_grant["db_path"], shared_grant["secret_path"],
        shared_grant["payload_path"], write_q, comp_done_q, out_q, 200,
    ))
    competitor.join(timeout=10.0)
    holder.join(timeout=10.0)

    results = _drain(out_q, 2)
    outcomes = [r["outcome"] for r in results]
    assert "setup_error" not in outcomes, results
    assert "rejected_persist" in outcomes, results
    assert "released" in outcomes, results

    record = shared_grant["svc"].get(shared_grant["grant_id"])
    # 持锁期竞争者被持久层拒绝：授权未被占用，仍 ISSUED/1，无半态。
    assert record.status == "issued"
    assert record.uses_remaining == 1

    # 释放 holder 后数据库恢复：再起一个独立子进程正常消费成功，证明写锁已释放、库正常。
    recover = _spawn(ctx, _compete_worker, (
        shared_grant["db_path"], shared_grant["secret_path"],
        shared_grant["payload_path"], None, out_q, 0,
    ))
    recover.join(timeout=10.0)
    recovered = _drain(out_q, 1)
    assert recovered[0]["outcome"] == "consumed", recovered
    record = shared_grant["svc"].get(shared_grant["grant_id"])
    assert record.status == "consumed"
    assert record.uses_remaining == 0


# --------------------------------------------------------------------------- #
# E. 进程崩溃两阶段语义
# --------------------------------------------------------------------------- #


def test_crash_before_commit_rolls_back_no_consume(shared_grant: dict[str, Any]) -> None:
    """E-A. 走真实 ``consume()`` 提交前崩溃：事务回滚，授权不得被记为已消费。"""
    ctx = mp.get_context("spawn")
    sig = ctx.Queue()
    queue = ctx.Queue()
    p = _spawn(ctx, _crash_before_commit_worker, (
        shared_grant["db_path"], shared_grant["secret_path"],
        shared_grant["payload_path"], sig, queue,
    ))
    assert sig.get(timeout=5.0) == "ready"
    p.join(timeout=5.0)
    # 进程已硬退出（非正常 0）；若 worker 内异常会经 queue 回传 setup_error。
    assert p.exitcode != 0, f"子进程未异常退出: exitcode={p.exitcode}"
    leftover = []
    while not queue.empty():
        leftover.append(queue.get_nowait())
    assert leftover == [], leftover

    record = shared_grant["svc"].get(shared_grant["grant_id"])
    assert record.status == "issued"
    assert record.uses_remaining == 1


def test_post_commit_consumed_retry_must_reject(shared_grant: dict[str, Any]) -> None:
    """E-B. 提交后、返回前崩溃：授权可能已消费；独立子进程重试必须拒绝，不重复副作用。

    阶段语义：本场景不得被误判为"事务未提交"。首个子进程 consume() 已提交、
    但在回传成功前硬崩溃；库内已落 CONSUMED/0 证明提交已发生。第二个独立子进程
    用同秘密重建 Database / GrantService 重试同一授权，必须被 CAS 拒绝。
    """
    ctx = mp.get_context("spawn")
    out_q = ctx.Queue()

    # 阶段一：独立子进程真实 consume()，提交后、回传成功前硬退出。
    p1 = _spawn(ctx, _post_commit_crash_worker, (
        shared_grant["db_path"], shared_grant["secret_path"],
        shared_grant["payload_path"], out_q,
    ))
    p1.join(timeout=10.0)
    assert p1.exitcode != 0, f"首个子进程未异常退出: exitcode={p1.exitcode}"
    # 未收到成功响应。
    assert out_q.empty(), [out_q.get_nowait()]

    # 从库内已落库状态确认提交确实发生（CONSUMED/0），而非未提交。
    record = shared_grant["svc"].get(shared_grant["grant_id"])
    assert record.status == "consumed"
    assert record.uses_remaining == 0

    # 阶段二：第二个独立子进程同秘密重建服务，重试同一授权必须被 CAS 拒绝。
    p2 = _spawn(ctx, _compete_worker, (
        shared_grant["db_path"], shared_grant["secret_path"],
        shared_grant["payload_path"], None, out_q, 1,
    ))
    p2.join(timeout=10.0)
    results = _drain(out_q, 1)
    assert results[0]["outcome"] == "rejected_consumed", results

    record = shared_grant["svc"].get(shared_grant["grant_id"])
    assert record.status == "consumed"
    assert record.uses_remaining == 0


# --------------------------------------------------------------------------- #
# HMAC 失败绝不进入 CAS 消费成功路径（进程内确定性断言）
# --------------------------------------------------------------------------- #


def test_hmac_mismatch_rejected_before_cas(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc_a = GrantService(db, secret=secrets.token_bytes(32), issuer_ref="issuer-a")
    rec = _issue_local(svc_a)
    svc_b = GrantService(db, secret=secrets.token_bytes(32), issuer_ref="issuer-b")

    with pytest.raises(GrantIntegrityError):
        svc_b.consume(rec.grant_id, **_kwargs(rec))

    # 完整性失败未进入 CAS：授权仍是 ISSUED，未被占用。
    assert svc_a.get(rec.grant_id).status == "issued"
    db.close()
