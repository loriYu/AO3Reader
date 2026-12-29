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


# --------------------------------------------------------------------------- #
# 子进程 worker（spawn 按 ``module:qualname`` 重新导入，必须为模块顶层函数）
# --------------------------------------------------------------------------- #


def _read_secret_file(path: str) -> tuple[bytes, str]:
    """读取 0o600 秘密文件；权限过宽 / 读取失败抛错（由 worker 记为 setup_error）。"""
    p = Path(path)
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
    """E-A. 提交前硬崩溃：写事务不提交即退出，SQLite 回滚，不得留半完成消费。"""
    try:
        _read_secret_file(secret_path)
        payload = json.loads(Path(payload_path).read_text("utf-8"))
        db = Database(db_path)
        with db.session() as s:
            row = s.get(orm.AuthGrantRow, payload["grant_id"])
            row.status = "consumed"
            row.uses_remaining = 0
            s.flush()
            sig_queue.put("ready")
            # os._exit 不经过解释器清理：先关闭并 join feeder，保证信号落管，再硬退出。
            sig_queue.close()
            sig_queue.join_thread()
            os._exit(1)  # 不 commit、不 close：模拟进程异常退出
    except Exception as exc:  # noqa: BLE001
        queue.put({"outcome": "setup_error", "error": repr(exc)})


def _holder_worker(
    db_path: str,
    grant_id: str,
    ready_queue: mp.Queue,
    sig_queue: mp.Queue,
    queue: mp.Queue,
) -> None:
    """D. 持有未提交写事务，直到竞争者就绪；用于观测竞争者的锁等待 / 超时拒绝。

    握手全部走子进程间出站队列，不依赖父→子反向队列，规避 spawn 队列重建差异。
    """
    db: Database | None = None
    session = None
    try:
        db = Database(db_path)
        session = db._session_factory()  # noqa: SLF001 - 测试夹具内持事务
        row = session.get(orm.AuthGrantRow, grant_id)
        row.reject_reason = "holder txn"
        session.flush()
        sig_queue.put("held")
        # 持事务直到竞争者进入消费路径；锁覆盖其起步窗口后回滚。
        ready_queue.get(timeout=5.0)
        session.rollback()
        queue.put({"outcome": "held_released"})
    except Exception as exc:  # noqa: BLE001
        queue.put({"outcome": "setup_error", "error": repr(exc)})
    finally:
        if session is not None:
            session.close()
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
    """D. 一方持未提交写事务，另一方竞争：不出现旧快照放行，终态自洽。

    说明：本用例在 Linux offscreen 下验证兄弟进程并发起步与 CAS 终态一致性；
    持事务期间的写锁等待 / busy_timeout 超时拒绝行为，未在本环境确定性复现，
    列入 D-WIN C2 Windows 实机验收观察项，不在此宣称已验证。
    """
    ctx = mp.get_context("spawn")
    queue = ctx.Queue()
    sig = ctx.Queue()
    ready_q = ctx.Queue()

    holder = _spawn(ctx, _holder_worker, (
        shared_grant["db_path"], shared_grant["grant_id"], ready_q, sig, queue,
    ))
    assert sig.get(timeout=5.0) == "held"

    competitor = _spawn(ctx, _compete_worker, (
        shared_grant["db_path"], shared_grant["secret_path"],
        shared_grant["payload_path"], None, queue, 0, 200, ready_q,
    ))
    competitor.join(timeout=10.0)
    holder.join(timeout=10.0)

    results = _drain(queue, 2)
    outcomes = [r["outcome"] for r in results]
    assert "setup_error" not in outcomes, results
    competitor_result = next(r for r in results if r["outcome"] != "held_released")

    record = shared_grant["svc"].get(shared_grant["grant_id"])
    # 终态自洽：要么未占用（ISSUED/1），要么唯一占用（CONSUMED/0），不得出现半态。
    if record.status == "consumed":
        assert record.uses_remaining == 0
    else:
        assert record.status == "issued"
        assert record.uses_remaining == 1


# --------------------------------------------------------------------------- #
# E. 进程崩溃两阶段语义
# --------------------------------------------------------------------------- #


def test_crash_before_commit_rolls_back_no_consume(shared_grant: dict[str, Any]) -> None:
    """E-A. 提交前崩溃：事务回滚，授权不得被记为已消费。"""
    ctx = mp.get_context("spawn")
    sig = ctx.Queue()
    queue = ctx.Queue()
    p = _spawn(ctx, _crash_before_commit_worker, (
        shared_grant["db_path"], shared_grant["secret_path"],
        shared_grant["payload_path"], sig, queue,
    ))
    assert sig.get(timeout=5.0) == "ready"
    p.join(timeout=5.0)
    # 进程已硬退出；若 worker 内异常会经 queue 回传 setup_error。
    leftover = []
    while not queue.empty():
        leftover.append(queue.get_nowait())
    assert leftover == [], leftover

    record = shared_grant["svc"].get(shared_grant["grant_id"])
    assert record.status == "issued"
    assert record.uses_remaining == 1


def test_post_commit_consumed_retry_must_reject(shared_grant: dict[str, Any]) -> None:
    """E-B. 提交后崩溃：授权可能已消费；重试必须拒绝，不得重复副作用。

    注意：本场景不得被误判为"事务未提交"。已提交的 CONSUMED 是终态，重试走 CAS
    拒绝，不重新放出消费资格。
    """
    svc = shared_grant["svc"]
    rec = svc.get(shared_grant["grant_id"])
    svc.consume(rec.grant_id, **_kwargs(rec))

    # 独立新服务实例（同进程、同秘密）重试同一授权，必须被 CAS 拒绝。
    secret_b, issuer_b = _read_secret_file(shared_grant["secret_path"])
    db2 = Database(shared_grant["db_path"])
    other = GrantService(db2, secret=secret_b, issuer_ref=issuer_b)
    with pytest.raises(GrantConsumedError):
        other.consume(rec.grant_id, **_kwargs(rec))
    db2.close()

    record = svc.get(shared_grant["grant_id"])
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
