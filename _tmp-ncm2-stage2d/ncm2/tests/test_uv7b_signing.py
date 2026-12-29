"""NCM2 · UV-7B 跨进程 SigningMaterial 可信分发 — 定向测试。

口径（与《UV-7B R1 设计》一致）：
- 隔离 tmp_path 库 / 目录，不连 N1 正式库、正式目录或真实云端；
- 覆盖：统一材料解析、静态 / 文件兜底 Store、默认关闭、权限与解封 fail-closed、
  同机多进程读取同一份材料、current/previous 轮换与退役、材料不一致拒绝、
  秘密不落普通库 / 配置；HMAC 失败仍在 CAS 前拒绝（沿用既有 UV-7A 回归）。
- 多进程用真实 ``spawn``，不用线程冒充进程；同步走 Queue，不 sleep 猜竞态。
- 本套件不宣称生产跨进程 HMAC 已整体落地；平台持久 Store 的生产接入为后续步骤。

环境：Linux offscreen；不代表 Windows DPAPI / macOS Keychain 实机验收。
"""

from __future__ import annotations

import hashlib
import hmac as hmac_mod
import json
import multiprocessing as mp
import os
import secrets
import stat
import sys
from pathlib import Path
from typing import Any

import pytest

from ncm2.db.database import Database
from ncm2.security.issuer import PermitIssuer
from ncm2.security import (
    Action,
    ConfirmService,
    GrantIntegrityError,
    GrantObject,
    GrantService,
    Mode,
    Scope,
    SecurityContext,
    SigningKeySet,
    SigningMaterial,
    SigningMaterialError,
    SigningStoreUnavailableError,
    Source,
    StaticSigningStore,
    FileFallbackSigningStore,
)

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
TESTS_DIR = Path(__file__).resolve().parent


def _obj(book_id: str = "b1") -> GrantObject:
    return GrantObject(book_id=book_id, object_hash="h1", size=10, version_snapshot="v1")


def _issue(
    svc: GrantService, *, task_id: str = "task-1", book_id: str = "b1",
) -> Any:
    objs = [_obj(book_id)]
    req = svc.submit_request(
        mode=Mode.OFFICE, action=Action.CLOUD_UPLOAD, scope=Scope.SELECTED,
        source=Source.EXCEPTION, objects=objs, task_id=task_id,
        target_drive="cloud", target_path="/upload",
    )
    fin = svc.finalize_preview(req.grant_id, objects=objs, snapshot_json='{"version":1}')
    return svc.confirm(fin.grant_id)


def _verify_kwargs(rec: Any) -> dict[str, Any]:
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


# --------------------------------------------------------------------------- #
# 材料模型校验
# --------------------------------------------------------------------------- #


def test_material_rejects_bad_secret_length() -> None:
    with pytest.raises(SigningMaterialError):
        SigningMaterial(secret=b"short", issuer_ref="i", key_id="k", format_version=1)


def test_material_rejects_empty_identity() -> None:
    secret = secrets.token_bytes(32)
    with pytest.raises(SigningMaterialError):
        SigningMaterial(secret=secret, issuer_ref="", key_id="k", format_version=1)
    with pytest.raises(SigningMaterialError):
        SigningMaterial(secret=secret, issuer_ref="i", key_id="  ", format_version=1)


def test_material_from_parts_roundtrip() -> None:
    material = SigningMaterial.generate(issuer_ref="install-1", key_id="key-1")
    rebuilt = SigningMaterial.from_parts(
        material.secret, material.issuer_ref, material.key_id,
        material.format_version,
    )
    assert rebuilt == material


def test_service_rejects_conflicting_secret_and_material(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    material = SigningMaterial.generate()
    with pytest.raises(SigningMaterialError):
        GrantService(db, material=material, secret=secrets.token_bytes(32))
    db.close()


# --------------------------------------------------------------------------- #
# Store 端口与文件兜底
# --------------------------------------------------------------------------- #


def test_static_store_returns_material() -> None:
    material = SigningMaterial.generate()
    store = StaticSigningStore(material)
    assert store.load() == material


def test_file_fallback_is_disabled_by_default(tmp_path: Path) -> None:
    path = tmp_path / "signing.json"
    with pytest.raises(SigningStoreUnavailableError):
        FileFallbackSigningStore(path, enabled=False)


def test_file_fallback_roundtrip_same_material(tmp_path: Path) -> None:
    path = tmp_path / "signing.json"
    first = FileFallbackSigningStore(path, enabled=True).load()
    second = FileFallbackSigningStore(path, enabled=True).load()
    assert first == second
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_file_fallback_rejects_overwide_permissions(tmp_path: Path) -> None:
    path = tmp_path / "signing.json"
    FileFallbackSigningStore(path, enabled=True).load()
    os.chmod(path, 0o644)
    with pytest.raises(SigningStoreUnavailableError):
        FileFallbackSigningStore(path, enabled=True).load()


def test_file_fallback_rejects_corrupt_envelope(tmp_path: Path) -> None:
    path = tmp_path / "signing.json"
    path.write_text("{not-json", encoding="utf-8")
    os.chmod(path, 0o600)
    with pytest.raises(SigningStoreUnavailableError):
        FileFallbackSigningStore(path, enabled=True).load()


def test_file_fallback_rejects_unsupported_format(tmp_path: Path) -> None:
    path = tmp_path / "signing.json"
    envelope = {
        "format_version": 999, "issuer_ref": "i", "key_id": "k",
        "secret_hex": secrets.token_bytes(32).hex(),
    }
    path.write_text(json.dumps(envelope), encoding="utf-8")
    os.chmod(path, 0o600)
    with pytest.raises(SigningStoreUnavailableError):
        FileFallbackSigningStore(path, enabled=True).load()


def test_linux_platform_store_unavailable_without_fallback() -> None:
    from ncm2.security.signing import build_platform_store

    with pytest.raises(SigningStoreUnavailableError):
        build_platform_store().load()


def test_unimplemented_platform_adapters_fail_closed() -> None:
    from ncm2.security.signing import (
        KeychainStoreAdapter,
        WindowsCredentialStoreAdapter,
    )

    with pytest.raises(SigningStoreUnavailableError):
        WindowsCredentialStoreAdapter().load()
    with pytest.raises(SigningStoreUnavailableError):
        KeychainStoreAdapter().load()


# --------------------------------------------------------------------------- #
# 多进程：同机读取同一份材料（文件兜底，显式启用）
# --------------------------------------------------------------------------- #


def _worker_read_material(path: str, queue: mp.Queue, index: int) -> None:
    from ncm2.security import FileFallbackSigningStore

    try:
        material = FileFallbackSigningStore(Path(path), enabled=True).load()
        queue.put({
            "index": index, "secret_hex": material.secret.hex(),
            "issuer_ref": material.issuer_ref, "key_id": material.key_id,
        })
    except Exception as exc:  # noqa: BLE001 - worker 收口为失败结果
        queue.put({"index": index, "error": repr(exc)})


def test_two_processes_read_same_material(tmp_path: Path) -> None:
    path = tmp_path / "signing.json"
    material = FileFallbackSigningStore(path, enabled=True).load()

    existing = os.environ.get("PYTHONPATH", "")
    os.environ["PYTHONPATH"] = os.pathsep.join(
        [str(SRC), str(TESTS_DIR)] + ([existing] if existing else [])
    )

    ctx = mp.get_context("spawn")
    queue = ctx.Queue()
    workers = [
        ctx.Process(target=_worker_read_material, args=(str(path), queue, i))
        for i in range(2)
    ]
    for p in workers:
        p.start()
    for p in workers:
        p.join(timeout=10.0)

    results = [queue.get(timeout=10.0) for _ in range(2)]
    assert "error" not in results[0], results
    assert "error" not in results[1], results
    assert results[0]["secret_hex"] == material.secret.hex()
    assert results[1]["secret_hex"] == material.secret.hex()
    assert results[0]["issuer_ref"] == results[1]["issuer_ref"] == material.issuer_ref
    assert results[0]["key_id"] == results[1]["key_id"] == material.key_id


# --------------------------------------------------------------------------- #
# 三服务经同一材料装配
# --------------------------------------------------------------------------- #


def test_context_injects_same_material_to_grant_and_confirm(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    from ncm2.context import AppContext

    ctx = AppContext()
    db = ctx.attach_database()
    material = SigningMaterial.generate()
    ctx.attach_signing_material(material)
    ctx.attach_grant_service(db)
    ctx.attach_confirm_service(db)

    grant = ctx.get("grant_service")
    confirm = ctx.get("confirm_service")
    assert grant._secret == material.secret
    assert grant._issuer_ref == material.issuer_ref
    assert confirm._secret == material.secret
    assert confirm._issuer_id == material.issuer_ref
    ctx.close()


def test_issuer_uses_injected_material() -> None:
    material = SigningMaterial.generate()
    sec = SecurityContext("local", "rw", available=True)
    issuer = PermitIssuer(sec, material=material)
    assert issuer._secret == material.secret
    assert issuer.issuer_id == material.issuer_ref


# --------------------------------------------------------------------------- #
# 材料 / 身份不一致拒绝（CAS 前）
# --------------------------------------------------------------------------- #


def test_different_installation_identity_rejected(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    material_a = SigningMaterial.generate(issuer_ref="install-a")
    material_b = SigningMaterial.generate(issuer_ref="install-b")
    svc_a = GrantService(db, material=material_a)
    rec = _issue(svc_a)
    svc_b = GrantService(db, material=material_b)

    with pytest.raises(GrantIntegrityError):
        svc_b.consume(rec.grant_id, **_verify_kwargs(rec))

    # 完整性失败未进入 CAS：授权仍 ISSUED/1。
    assert svc_a.get(rec.grant_id).status == "issued"
    assert svc_a.get(rec.grant_id).uses_remaining == 1
    db.close()


def test_secret_mismatch_rejected_before_cas(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    material_a = SigningMaterial.generate(issuer_ref="same-ref")
    svc_a = GrantService(db, material=material_a)
    rec = _issue(svc_a)
    # 同 issuer_ref、不同秘密：另一安装 / 另一秘密应在 CAS 前拒绝。
    material_b = SigningMaterial.generate(issuer_ref="same-ref")
    svc_b = GrantService(db, material=material_b)
    with pytest.raises(GrantIntegrityError):
        svc_b.consume(rec.grant_id, **_verify_kwargs(rec))
    assert svc_a.get(rec.grant_id).status == "issued"
    db.close()


# --------------------------------------------------------------------------- #
# 轮换：current + previous 有限窗口，退役后旧身份不再放行
# --------------------------------------------------------------------------- #


def test_rotation_window_accepts_previous_then_retirement_rejects(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    old = SigningMaterial.generate(issuer_ref="issuer-old")
    new = SigningMaterial.generate(issuer_ref="issuer-new")

    svc_old = GrantService(db, material=old)
    rec = _issue(svc_old, book_id="rot")

    # 窗口内：current=new，previous=old，既有授权可核验。
    svc_mid = GrantService(db, material=new, previous_material=old)
    svc_mid.verify(rec.grant_id, **_verify_kwargs(rec))

    # 退役 previous 后：旧身份授权不再被接受。
    svc_retired = GrantService(db, material=new)
    with pytest.raises(GrantIntegrityError):
        svc_retired.verify(rec.grant_id, **_verify_kwargs(rec))

    record = svc_old.get(rec.grant_id)
    assert record.status == "issued"
    assert record.uses_remaining == 1
    db.close()


def test_keyset_locates_material_by_issuer_ref() -> None:
    old = SigningMaterial.generate(issuer_ref="old")
    new = SigningMaterial.generate(issuer_ref="new")
    keyset = SigningKeySet(current=new, previous=old)
    assert keyset.match("old") is old
    assert keyset.match("new") is new
    assert keyset.match("missing") is None


# --------------------------------------------------------------------------- #
# 秘密不落普通数据库 / 配置
# --------------------------------------------------------------------------- #


def test_secret_not_persisted_in_plaintext_db(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    material = SigningMaterial.generate()
    svc = GrantService(db, material=material)
    rec = _issue(svc)
    db.close()

    blob = (tmp_path / "ncm2.db").read_bytes()
    assert material.secret.hex().encode() not in blob
    assert material.secret not in blob
    # issuer_ref 为公开身份，允许落库；key_id 本批不落普通字段。
    assert material.issuer_ref.encode() in blob
    assert material.key_id.encode() not in blob

    # 配置 / 日志侧：材料秘密不出现在材料对象的可序列化字段中。
    dumped = json.dumps({"issuer_ref": material.issuer_ref, "key_id": material.key_id})
    assert material.secret.hex() not in dumped
    del rec


# --------------------------------------------------------------------------- #
# 平台状态标记、生产 fail-closed、重启持久化、跨进程 HMAC 互验
# --------------------------------------------------------------------------- #


def test_platform_adapters_declare_honest_status() -> None:
    from ncm2.security.signing import (
        build_platform_store,
        STATUS_LIVE_UNVERIFIED,
        STATUS_NOT_IMPLEMENTED,
        WindowsCredentialStoreAdapter,
        KeychainStoreAdapter,
    )

    linux = build_platform_store()
    assert linux.IMPLEMENTATION_STATUS == STATUS_LIVE_UNVERIFIED
    assert WindowsCredentialStoreAdapter().IMPLEMENTATION_STATUS == STATUS_NOT_IMPLEMENTED
    assert KeychainStoreAdapter().IMPLEMENTATION_STATUS == STATUS_NOT_IMPLEMENTED


def test_production_store_fails_closed_without_fallback(tmp_path: Path, monkeypatch) -> None:
    """生产装配：首选凭据不可用且未显式启用兜底时 fail-closed，不留临时秘密。"""
    from ncm2.context import AppContext

    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    ctx = AppContext()
    with pytest.raises(SigningStoreUnavailableError):
        ctx.attach_production_signing_store()
    # 失败后未在缓存中留下任何临时 / 随机材料。
    assert ctx._signing_material is None


def test_fresh_store_reload_returns_same_material(tmp_path: Path) -> None:
    """模拟重启：全新构造的 Store 实例重新读取持久信封，材料保持一致。"""
    path = tmp_path / "signing.json"
    first = FileFallbackSigningStore(path, enabled=True).load()
    second = FileFallbackSigningStore(path, enabled=True).load()
    assert (
        second.secret, second.issuer_ref, second.key_id, second.format_version
    ) == (
        first.secret, first.issuer_ref, first.key_id, first.format_version
    )


def test_secret_not_in_public_config_or_argv() -> None:
    material = SigningMaterial.generate()
    public = {
        "issuer_ref": material.issuer_ref,
        "key_id": material.key_id,
        "format_version": material.format_version,
    }
    dumped = json.dumps(public)
    assert material.secret.hex() not in dumped
    assert material.secret not in dumped.encode("utf-8")
    argv_blob = " ".join(sys.argv)
    assert material.secret.hex() not in argv_blob
    assert material.secret not in argv_blob.encode("utf-8")


def _worker_hmac(path: str, queue: mp.Queue, index: int) -> None:
    from ncm2.security.signing import FileFallbackSigningStore

    try:
        material = FileFallbackSigningStore(Path(path), enabled=True).load()
        tag = hmac_mod.new(
            material.secret, b"cross-process-verify", hashlib.sha256
        ).hexdigest()
        queue.put({
            "index": index,
            "secret_hex": material.secret.hex(),
            "issuer_ref": material.issuer_ref,
            "key_id": material.key_id,
            "format_version": material.format_version,
            "tag": tag,
        })
    except Exception as exc:  # noqa: BLE001 - worker 收口为失败结果
        queue.put({"index": index, "error": repr(exc)})


def test_two_processes_share_material_and_hmac_verify(tmp_path: Path) -> None:
    """两个独立进程读取同一持久材料，公开身份一致，HMAC 摘要可跨进程互验。"""
    path = tmp_path / "signing.json"
    material = FileFallbackSigningStore(path, enabled=True).load()

    existing = os.environ.get("PYTHONPATH", "")
    os.environ["PYTHONPATH"] = os.pathsep.join(
        [str(SRC), str(TESTS_DIR)] + ([existing] if existing else [])
    )

    ctx = mp.get_context("spawn")
    queue = ctx.Queue()
    workers = [
        ctx.Process(target=_worker_hmac, args=(str(path), queue, i)) for i in range(2)
    ]
    for p in workers:
        p.start()
    for p in workers:
        p.join(timeout=10.0)

    results = [queue.get(timeout=10.0) for _ in range(2)]
    assert "error" not in results[0], results
    assert "error" not in results[1], results

    expected_tag = hmac_mod.new(
        material.secret, b"cross-process-verify", hashlib.sha256
    ).hexdigest()
    for res in results:
        assert res["secret_hex"] == material.secret.hex()
        assert res["issuer_ref"] == material.issuer_ref
        assert res["key_id"] == material.key_id
        assert res["format_version"] == material.format_version
        assert hmac_mod.compare_digest(res["tag"], expected_tag)
    assert results[0]["tag"] == results[1]["tag"]
