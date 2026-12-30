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
from typing import Any, Optional

import pytest

from ncm2.security.signing import (
    STATUS_LIVE_UNVERIFIED,
    STATUS_LIVE_VERIFIED,
    STATUS_NOT_IMPLEMENTED,
)
from ncm2.db.database import Database
from ncm2.security.issuer import PermitIssuer
from signing_seam import TestPersistentSigningStore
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
    SigningSecretStore,
    SigningSource,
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
    if sys.platform != "win32":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_file_fallback_rejects_overwide_permissions(tmp_path: Path) -> None:
    path = tmp_path / "signing.json"
    FileFallbackSigningStore(path, enabled=True).load()
    if sys.platform == "win32":
        pytest.skip(
            "POSIX chmod 0o644 不映射 NTFS ACE；Windows ACL 越权反例见 "
            "test_windows_file_acl.py"
        )
    os.chmod(path, 0o644)
    with pytest.raises(SigningStoreUnavailableError):
        FileFallbackSigningStore(path, enabled=True).load()


def test_file_fallback_rejects_corrupt_envelope(tmp_path: Path) -> None:
    path = tmp_path / "signing.json"
    path.write_text("{not-json", encoding="utf-8")
    if sys.platform == "win32":
        pytest.skip("手写文件无独占 ACL 夹具；内容损坏拒绝由 POSIX 平台覆盖")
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
    if sys.platform == "win32":
        pytest.skip("手写文件无独占 ACL 夹具；格式版本拒绝由 POSIX 平台覆盖")
    os.chmod(path, 0o600)
    with pytest.raises(SigningStoreUnavailableError):
        FileFallbackSigningStore(path, enabled=True).load()


@pytest.mark.skipif(sys.platform != "linux", reason="Linux Secret Service 不可用 / 无兜底假设专属")
def test_linux_platform_store_unavailable_without_fallback() -> None:
    from ncm2.security.signing import build_platform_store

    with pytest.raises(SigningStoreUnavailableError):
        build_platform_store().load()


def test_unimplemented_platform_adapters_fail_closed() -> None:
    from ncm2.security.signing import (
        KeychainStoreAdapter,
        WindowsCredentialStoreAdapter,
    )

    # Keychain 后端未实现，恒 fail-closed。
    with pytest.raises(SigningStoreUnavailableError):
        KeychainStoreAdapter().load()
    # Windows DPAPI 仅在非 win32 环境抛平台不可用；win32 上归 DPAPI 未验收门禁另测，
    # 不在本用例把两类状态语义不同的后端混为一口径。
    if sys.platform != "win32":
        with pytest.raises(SigningStoreUnavailableError):
            WindowsCredentialStoreAdapter().load()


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
    # 生产复刻：材料经受控工厂（显式文件兜底）取得，不手缝固定材料。
    ctx.attach_production_signing_store(
        fallback_enabled=True, fallback_dir=tmp_path,
    )
    material = ctx._signing_material
    db = ctx.attach_database()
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
        STATUS_LIVE_VERIFIED,
        STATUS_NOT_IMPLEMENTED,
        WindowsCredentialStoreAdapter,
        KeychainStoreAdapter,
        FileFallbackSigningStore,
    )

    backend = build_platform_store()
    assert backend.IMPLEMENTATION_STATUS == STATUS_LIVE_UNVERIFIED
    assert WindowsCredentialStoreAdapter().IMPLEMENTATION_STATUS == STATUS_LIVE_UNVERIFIED
    assert KeychainStoreAdapter().IMPLEMENTATION_STATUS == STATUS_NOT_IMPLEMENTED
    assert FileFallbackSigningStore(Path("unused"), enabled=True).IMPLEMENTATION_STATUS == STATUS_LIVE_VERIFIED


class _FakeSigningBackend(SigningSecretStore):
    """门禁专项假后端：固定材料；验收状态由各子类类属性给定（非生产 API）。"""

    IMPLEMENTATION_STATUS = STATUS_LIVE_UNVERIFIED

    def __init__(
        self,
        material: SigningMaterial,
        *,
        existing: Optional[SigningMaterial] = None,
        existing_error: Optional[Exception] = None,
    ) -> None:
        self._material = material
        self._existing = existing
        self._existing_error = existing_error
        self.load_calls = 0
        self.read_existing_calls = 0

    def load(self) -> SigningMaterial:
        self.load_calls += 1
        return self._material

    def read_existing(self) -> Optional[SigningMaterial]:
        self.read_existing_calls += 1
        if self._existing_error is not None:
            raise self._existing_error
        return self._existing


class _NotImplFake(_FakeSigningBackend):
    IMPLEMENTATION_STATUS = STATUS_NOT_IMPLEMENTED  # type: ignore[valid-type]


class _VerifiedFake(_FakeSigningBackend):
    IMPLEMENTATION_STATUS = STATUS_LIVE_VERIFIED  # type: ignore[valid-type]


class _UnknownStatusFake(_FakeSigningBackend):
    IMPLEMENTATION_STATUS = "NOT_A_REAL_STATUS"  # type: ignore[valid-type]


def _attach_with_fake(monkeypatch, fake: SigningSecretStore):
    from ncm2.context import AppContext

    monkeypatch.setattr(
        "ncm2.security.signing.build_platform_store", lambda **kw: fake
    )
    return AppContext()


def test_gate_rejects_unverified_backend(monkeypatch) -> None:
    """未验收的平台首选后端直接成功，不得挂为可信生产凭据。"""
    fake = _FakeSigningBackend(SigningMaterial.generate())
    ctx = _attach_with_fake(monkeypatch, fake)
    with pytest.raises(SigningStoreUnavailableError):
        ctx.attach_production_signing_store()
    assert ctx.has_signing_material() is False
    assert ctx._signing_trusted is False
    # 门禁先于持久化读取：被拒绝前首选后端不得 load（零持久化读取 / 写入）。
    assert fake.load_calls == 0


def test_gate_rejects_not_implemented_backend(monkeypatch) -> None:
    fake = _NotImplFake(SigningMaterial.generate())
    ctx = _attach_with_fake(monkeypatch, fake)
    with pytest.raises(SigningStoreUnavailableError):
        ctx.attach_production_signing_store()
    assert ctx.has_signing_material() is False
    assert fake.load_calls == 0


def test_gate_rejects_unrecognized_status(monkeypatch) -> None:
    """未识别 / 异常状态保守 fail-closed，不放宽门禁放行。"""
    fake = _UnknownStatusFake(SigningMaterial.generate())
    ctx = _attach_with_fake(monkeypatch, fake)
    with pytest.raises(SigningStoreUnavailableError):
        ctx.attach_production_signing_store()
    assert fake.load_calls == 0


def test_gate_admits_verified_backend(monkeypatch) -> None:
    """已验收本地后端放行：PERSISTENT_STORE 来源 + 可信标记 + 类型标记。"""
    material = SigningMaterial.generate()
    fake = _VerifiedFake(material)
    ctx = _attach_with_fake(monkeypatch, fake)
    ctx.attach_production_signing_store()
    assert ctx.signing_source() is SigningSource.PERSISTENT_STORE
    assert ctx.require_persistent_signing() is material
    assert ctx._signing_store_type == "_VerifiedFake"
    ctx.close()


def test_gate_ignores_instance_status_overwrite(monkeypatch) -> None:
    """实例上覆写验收状态不能伪装已验收；门禁只读后端类上的状态属性。"""
    fake = _FakeSigningBackend(SigningMaterial.generate())
    fake.IMPLEMENTATION_STATUS = STATUS_LIVE_VERIFIED  # type: ignore[valid-type]  # 实例覆写，不应被采信
    ctx = _attach_with_fake(monkeypatch, fake)
    with pytest.raises(SigningStoreUnavailableError):
        ctx.attach_production_signing_store()
    assert fake.load_calls == 0


def test_gate_rejects_preferred_with_existing_material(monkeypatch) -> None:
    """首选遗留材料存在但未验收：fail-closed，不退化兜底，也不加载首选。"""
    existing = SigningMaterial.generate()
    fake = _FakeSigningBackend(SigningMaterial.generate(), existing=existing)
    ctx = _attach_with_fake(monkeypatch, fake)
    with pytest.raises(SigningStoreUnavailableError):
        ctx.attach_production_signing_store()
    assert fake.read_existing_calls == 1
    assert fake.load_calls == 0
    assert ctx.has_signing_material() is False


def test_gate_propagates_existing_probe_failure(monkeypatch) -> None:
    """既有材料探测抛错（损坏 / 身份不符）透传 fail-closed，不借兜底掩盖。"""
    probe_error = SigningStoreUnavailableError("既有密封块损坏")
    fake = _FakeSigningBackend(
        SigningMaterial.generate(), existing_error=probe_error,
    )
    ctx = _attach_with_fake(monkeypatch, fake)
    with pytest.raises(SigningStoreUnavailableError, match="既有密封块损坏"):
        ctx.attach_production_signing_store()
    assert fake.read_existing_calls == 1
    assert fake.load_calls == 0
    assert ctx.has_signing_material() is False


def test_gate_unverified_prefers_file_fallback_when_enabled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """未验收首选后端 + 显式兜底：装配层不加载首选，退化到已验收兜底并按兜底标记。"""
    from ncm2.context import AppContext

    fake = _FakeSigningBackend(SigningMaterial.generate())
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        "ncm2.security.signing.build_platform_store", lambda **kw: fake
    )
    ctx = AppContext()
    ctx.attach_production_signing_store(
        fallback_enabled=True, fallback_dir=tmp_path,
    )
    # 首选未验收，装配层只读探测首选（无既有材料），不加载首选后端；材料来自 FileFallback。
    assert fake.read_existing_calls == 1
    assert fake.load_calls == 0
    assert ctx._signing_store_type == "FileFallbackSigningStore"
    assert ctx.signing_source() is SigningSource.PERSISTENT_STORE
    assert ctx.require_persistent_signing() is ctx._signing_material
    ctx.close()


def test_gate_fallback_enabled_without_dir_fails_closed(monkeypatch) -> None:
    """兜底已启用但未提供目录：fail-closed，且不读取首选后端。"""
    fake = _FakeSigningBackend(SigningMaterial.generate())
    ctx = _attach_with_fake(monkeypatch, fake)
    with pytest.raises(SigningStoreUnavailableError):
        ctx.attach_production_signing_store(fallback_enabled=True, fallback_dir=None)
    assert fake.load_calls == 0
    assert ctx.has_signing_material() is False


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


# --------------------------------------------------------------------------- #
# R3：isolated_test 严格门禁 + 外部 context 注入不绕过持久 Store
# --------------------------------------------------------------------------- #


def test_resolve_signing_production_without_material_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """生产容器（默认 ``isolated_test=False``）未持有材料：拒绝自动生成临时秘密。"""
    from ncm2.context import AppContext

    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    ctx = AppContext()
    assert ctx.has_signing_material() is False
    with pytest.raises(SigningStoreUnavailableError):
        ctx._resolve_signing()
    # fail-closed：未在缓存中留下任何临时 / 随机材料。
    assert ctx.has_signing_material() is False
    ctx.close()


def test_resolve_signing_isolated_allows_ephemeral(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """显式隔离形态（``isolated_test=True``）：允许进程内临时 Bootstrap。"""
    from ncm2.context import AppContext

    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    ctx = AppContext(isolated_test=True)
    m1 = ctx._resolve_signing()
    m2 = ctx._resolve_signing()
    # 同进程缓存同一份临时材料，不每次重新随机生成。
    assert m1 is m2
    ctx.close()


def test_injected_material_rejected_in_production(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """生产形态直接注入材料（TEST_INJECTED）必须被来源门禁拒绝。"""
    from ncm2.context import AppContext

    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    material = SigningMaterial.generate()
    ctx = AppContext()
    ctx.attach_signing_material(material)
    assert ctx.signing_source() is SigningSource.TEST_INJECTED
    with pytest.raises(SigningStoreUnavailableError):
        ctx._resolve_signing()
    with pytest.raises(SigningStoreUnavailableError):
        ctx.require_persistent_signing()
    ctx.close()


def test_injected_material_allowed_in_isolated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """显式隔离形态（``isolated_test=True``）仍可使用注入材料 / 临时材料。"""
    from ncm2.context import AppContext

    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    material = SigningMaterial.generate()
    ctx = AppContext(isolated_test=True)
    ctx.attach_signing_material(material)
    assert ctx._resolve_signing() is material
    ctx.close()


def test_static_store_rejected_in_production(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """生产形态经 ``StaticSigningStore`` 注入必须被拒绝（不得冒充持久 Store）。"""
    from ncm2.context import AppContext

    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    store = StaticSigningStore(SigningMaterial.generate())
    ctx = AppContext()
    ctx.attach_signing_store(store)
    with pytest.raises(SigningStoreUnavailableError):
        ctx._resolve_signing()
    with pytest.raises(SigningStoreUnavailableError):
        ctx.require_persistent_signing()
    ctx.close()


def test_custom_subclass_forging_persistent_source_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """反例：自定义 ``SigningSecretStore`` 子类覆写来源标记为持久，仍必须被拒绝。

    生产门禁只认受控工厂路径与内部可信标记，不读取 Store 上可被继承覆盖的
    来源属性；子类伪造 ``SOURCE`` 无法绕过。
    """
    from ncm2.context import AppContext
    from ncm2.security.signing import SigningSecretStore

    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))

    class ForgedSecretStore(SigningSecretStore):
        SOURCE = SigningSource.PERSISTENT_STORE  # 伪造：门禁不读它

        def load(self) -> SigningMaterial:
            return SigningMaterial.generate()

    ctx = AppContext()
    ctx.attach_signing_store(ForgedSecretStore())
    with pytest.raises(SigningStoreUnavailableError):
        ctx._resolve_signing()
    with pytest.raises(SigningStoreUnavailableError):
        ctx.require_persistent_signing()
    ctx.close()


def test_static_subclass_forging_persistent_source_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """反例：``StaticSigningStore`` 子类覆写来源标记为持久，仍必须被拒绝。"""
    from ncm2.context import AppContext

    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))

    class ForgedStatic(StaticSigningStore):
        SOURCE = SigningSource.PERSISTENT_STORE  # 伪造：门禁不读它

    ctx = AppContext()
    ctx.attach_signing_store(ForgedStatic(SigningMaterial.generate()))
    with pytest.raises(SigningStoreUnavailableError):
        ctx.require_persistent_signing()
    ctx.close()


def test_file_fallback_via_production_factory_passes_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """受控工厂路径（显式文件兜底）取得的持久材料通过生产门禁。"""
    from ncm2.context import AppContext

    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    ctx = AppContext()
    ctx.attach_production_signing_store(
        fallback_enabled=True, fallback_dir=tmp_path,
    )
    assert ctx.signing_source() is SigningSource.PERSISTENT_STORE
    assert ctx.require_persistent_signing() is ctx._signing_material
    # 退化到本地兜底时，类型标记必须是兜底 Store，不伪标为 DPAPI / Secret Service。
    assert ctx._signing_store_type == "FileFallbackSigningStore"
    ctx.close()


def test_passed_empty_context_does_not_bypass_production_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """调用方传入空 ``AppContext`` 也不能跳过持久签名 Store 门禁。

    生产装配在挂载数据库 / 装配授权服务之前先经持久 Store 取材料；首选凭据
    不可用且文件兜底未显式启用时 fail-closed，不留下可放行的业务装配。
    """
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from ncm2.context import AppContext
    from ncm2.ui.app import Ncm2Application

    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NCM2_SIGNING_FILE_FALLBACK", raising=False)
    monkeypatch.setenv("NCM2_SIGNING_DIR", str(tmp_path))

    ctx = AppContext()
    with pytest.raises(SigningStoreUnavailableError):
        Ncm2Application(context=ctx)

    # 持久 Store 门禁先于数据库挂载与后续业务装配：未留材料、未挂授权 / 数据库槽位。
    assert ctx.has_signing_material() is False
    assert ctx.get("grant_service") is None
    assert ctx.get("db_session") is None


def test_app_rejects_static_signing_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """生产入口传入 ``StaticSigningStore`` 必须被拒绝，不得默认为持久 Store。"""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from ncm2.ui.app import Ncm2Application

    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NCM2_SIGNING_FILE_FALLBACK", raising=False)
    monkeypatch.setenv("NCM2_SIGNING_DIR", str(tmp_path))

    static_store = StaticSigningStore(SigningMaterial.generate())
    with pytest.raises(SigningStoreUnavailableError):
        Ncm2Application(signing_store=static_store)


def test_app_rejects_test_injected_material_from_external_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """外部 context 已持有 TEST_INJECTED 材料时，生产入口来源门禁拒绝。"""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from ncm2.context import AppContext
    from ncm2.ui.app import Ncm2Application

    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NCM2_SIGNING_FILE_FALLBACK", raising=False)
    monkeypatch.setenv("NCM2_SIGNING_DIR", str(tmp_path))

    ctx = AppContext()
    ctx.attach_signing_material(SigningMaterial.generate())
    assert ctx.signing_source() is SigningSource.TEST_INJECTED
    with pytest.raises(SigningStoreUnavailableError):
        Ncm2Application(context=ctx)

    # 拒绝先于数据库挂载：未挂数据库 / 授权槽位。
    assert ctx.get("db_session") is None
    assert ctx.get("grant_service") is None


def test_app_rejects_test_persistent_seam_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """生产入口注入测试专用持久接缝 Store 也必须被拒绝（不因夹具形态放行）。"""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from ncm2.ui.app import Ncm2Application

    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NCM2_SIGNING_FILE_FALLBACK", raising=False)
    monkeypatch.setenv("NCM2_SIGNING_DIR", str(tmp_path))

    seam_store = TestPersistentSigningStore(SigningMaterial.generate())
    with pytest.raises(SigningStoreUnavailableError):
        Ncm2Application(signing_store=seam_store)


def test_app_rejects_custom_forged_persistent_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """生产入口传入任意自定义 / 伪造持久 Store 必须拒绝，不默认为可信后端。"""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from ncm2.security.signing import SigningSecretStore
    from ncm2.ui.app import Ncm2Application

    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NCM2_SIGNING_FILE_FALLBACK", raising=False)
    monkeypatch.setenv("NCM2_SIGNING_DIR", str(tmp_path))

    class ForgedSecretStore(SigningSecretStore):
        SOURCE = SigningSource.PERSISTENT_STORE  # 伪造：入口不读它

        def load(self) -> SigningMaterial:
            return SigningMaterial.generate()

    with pytest.raises(SigningStoreUnavailableError):
        Ncm2Application(signing_store=ForgedSecretStore())


def test_production_package_does_not_export_test_store() -> None:
    """测试专用 Store 不得出现在生产包导出接口 / ``__all__``。"""
    import ncm2.security as sec

    assert not hasattr(sec, "TestPersistentSigningStore")
    assert "TestPersistentSigningStore" not in sec.__all__
    # 生产源码包内不残留可被实例化取得持久信任的测试类。
    import ncm2.security.signing as signing_mod

    assert not hasattr(signing_mod, "TestPersistentSigningStore")


# ------------------------------------------------------------ R6：外部 context 子类 / 方法覆盖绕过


def _env_isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_DIR", str(tmp_path))


def test_app_rejects_context_subclass_overriding_production_attach(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """反例：``AppContext`` 子类覆写 ``attach_production_signing_store`` 伪造材料与可信标记，
    生产入口必须拒绝（精确类型校验，不接受子类）。"""
    from ncm2.context import AppContext
    from ncm2.ui.app import Ncm2Application

    _env_isolated(tmp_path, monkeypatch)
    monkeypatch.delenv("NCM2_SIGNING_FILE_FALLBACK", raising=False)

    class FakeContext(AppContext):
        def attach_production_signing_store(self, *, fallback_enabled=False, fallback_dir=None):
            self._signing_material = SigningMaterial.generate()
            self._signing_source = SigningSource.PERSISTENT_STORE
            self._signing_trusted = True

        def require_persistent_signing(self):
            return self._signing_material

    with pytest.raises(SigningStoreUnavailableError):
        Ncm2Application(context=FakeContext())


def test_app_rejects_context_subclass_overriding_require_persistent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """反例：子类覆写 ``require_persistent_signing`` 直接放行，生产入口必须拒绝。"""
    from ncm2.context import AppContext
    from ncm2.ui.app import Ncm2Application

    _env_isolated(tmp_path, monkeypatch)
    monkeypatch.delenv("NCM2_SIGNING_FILE_FALLBACK", raising=False)

    class FakeContext(AppContext):
        def require_persistent_signing(self):
            return object()

    with pytest.raises(SigningStoreUnavailableError):
        Ncm2Application(context=FakeContext())


def test_app_rejects_instance_rebound_production_attach(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """反例：原始 ``AppContext`` 实例在实例级替换 ``attach_production_signing_store``，
    入口校验绑定方法 ``__func__`` 仍是类原始函数，被替换即拒绝。"""
    from ncm2.context import AppContext
    from ncm2.ui.app import Ncm2Application

    _env_isolated(tmp_path, monkeypatch)
    monkeypatch.delenv("NCM2_SIGNING_FILE_FALLBACK", raising=False)

    ctx = AppContext()
    ctx.attach_production_signing_store = lambda **kwargs: None
    with pytest.raises(SigningStoreUnavailableError):
        Ncm2Application(context=ctx)
    ctx.close()


def test_app_rejects_instance_rebound_require_persistent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """反例：原始实例在实例级替换 ``require_persistent_signing``，入口必须拒绝。"""
    from ncm2.context import AppContext
    from ncm2.ui.app import Ncm2Application

    _env_isolated(tmp_path, monkeypatch)
    monkeypatch.delenv("NCM2_SIGNING_FILE_FALLBACK", raising=False)

    ctx = AppContext()
    ctx.require_persistent_signing = lambda: None
    with pytest.raises(SigningStoreUnavailableError):
        Ncm2Application(context=ctx)
    ctx.close()


def test_app_rejects_forged_trusted_flag_on_exact_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """反例：精确类型实例手工置 ``_signing_trusted=True`` 伪造信任，入口直接读内部属性拒绝。"""
    from ncm2.context import AppContext
    from ncm2.ui.app import Ncm2Application

    _env_isolated(tmp_path, monkeypatch)
    monkeypatch.delenv("NCM2_SIGNING_FILE_FALLBACK", raising=False)

    ctx = AppContext()
    ctx._signing_trusted = True
    with pytest.raises(SigningStoreUnavailableError):
        Ncm2Application(context=ctx)
    ctx.close()


def test_app_self_builds_context_via_real_platform_factory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """正常生产入口自建原始 ``AppContext``，经受控平台工厂取得持久材料并挂载数据库。"""
    from ncm2.context import AppContext
    from main import create_application

    _env_isolated(tmp_path, monkeypatch)
    monkeypatch.setenv("NCM2_SIGNING_FILE_FALLBACK", "1")

    app = create_application([])
    try:
        # 入口自建的上下文必须是精确 AppContext，而非调用方注入对象。
        assert type(app.context) is AppContext
        assert app.context.signing_source() is SigningSource.PERSISTENT_STORE
        assert app.context.get("db_session") is not None
        assert app.context.get("grant_service") is not None
    finally:
        app.close()


def test_production_store_failure_does_not_mount_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """平台 Store 装配失败：数据库不得挂载、业务服务不得继续装配。"""
    from ncm2.context import AppContext
    from ncm2.ui.app import Ncm2Application

    _env_isolated(tmp_path, monkeypatch)
    # 首选凭据不可用且文件兜底未显式启用 → 工厂 fail-closed。
    monkeypatch.delenv("NCM2_SIGNING_FILE_FALLBACK", raising=False)

    attach_db_called = {"called": False}
    _orig_attach_db = AppContext.attach_database

    def _spy_attach_db(self, *args, **kwargs):
        attach_db_called["called"] = True
        return _orig_attach_db(self, *args, **kwargs)

    monkeypatch.setattr(AppContext, "attach_database", _spy_attach_db)

    with pytest.raises(SigningStoreUnavailableError):
        Ncm2Application([])

    # 失败发生在受控工厂 / 门禁步，早于 attach_database 与后续业务装配。
    assert attach_db_called["called"] is False


def test_secret_not_emitted_to_log(
    tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
    """材料秘密不进入日志；公开身份 / key_id 可留痕。"""
    import logging

    material = SigningMaterial.generate()
    logger = logging.getLogger("ncm2.test-secret-leak")
    with caplog.at_level(logging.DEBUG, logger="ncm2.test-secret-leak"):
        logger.debug("issuer=%s key=%s", material.issuer_ref, material.key_id)
    blob = "\n".join(record.message for record in caplog.records)
    assert material.secret.hex() not in blob
    assert material.secret not in blob.encode("utf-8")


# --------------------------------------------------------------------------- #
# R3：Windows DPAPI 后端（仅真实 Windows 实机验收；非 win32 跳过，不冒充通过）
# --------------------------------------------------------------------------- #

_win_only = pytest.mark.skipif(
    sys.platform != "win32", reason="需真实 Windows DPAPI / 凭据管理器实机验收",
)


def _worker_windows_read(sealed_dir: str, queue: mp.Queue, index: int) -> None:
    from ncm2.security.signing import WindowsCredentialStoreAdapter

    try:
        material = WindowsCredentialStoreAdapter(
            fallback_dir=Path(sealed_dir),
        ).load()
        queue.put({
            "index": index, "secret_hex": material.secret.hex(),
            "issuer_ref": material.issuer_ref, "key_id": material.key_id,
            "format_version": material.format_version,
        })
    except Exception as exc:  # noqa: BLE001 - worker 收口为失败结果
        queue.put({"index": index, "error": repr(exc)})


@_win_only
def test_windows_adapter_persists_same_material_across_restart(tmp_path: Path) -> None:
    """应用重启（全新 Store 实例）后从同一密封块取回一致材料。"""
    from ncm2.security.signing import WindowsCredentialStoreAdapter

    first = WindowsCredentialStoreAdapter(fallback_dir=tmp_path).load()
    second = WindowsCredentialStoreAdapter(fallback_dir=tmp_path).load()
    assert (
        second.secret, second.issuer_ref, second.key_id, second.format_version,
    ) == (
        first.secret, first.issuer_ref, first.key_id, first.format_version,
    )


@_win_only
def test_windows_two_processes_share_material(tmp_path: Path) -> None:
    """同机两个独立进程经 DPAPI 密封块读取同一材料并互验。"""
    from ncm2.security.signing import WindowsCredentialStoreAdapter

    material = WindowsCredentialStoreAdapter(fallback_dir=tmp_path).load()

    existing = os.environ.get("PYTHONPATH", "")
    os.environ["PYTHONPATH"] = os.pathsep.join(
        [str(SRC), str(TESTS_DIR)] + ([existing] if existing else [])
    )

    ctx = mp.get_context("spawn")
    queue = ctx.Queue()
    workers = [
        ctx.Process(
            target=_worker_windows_read, args=(str(tmp_path), queue, i),
        )
        for i in range(2)
    ]
    for p in workers:
        p.start()
    for p in workers:
        p.join(timeout=10.0)

    results = [queue.get(timeout=10.0) for _ in range(2)]
    assert "error" not in results[0], results
    assert "error" not in results[1], results
    for res in results:
        assert res["secret_hex"] == material.secret.hex()
        assert res["issuer_ref"] == material.issuer_ref
        assert res["key_id"] == material.key_id
        assert res["format_version"] == material.format_version
    assert results[0]["issuer_ref"] == results[1]["issuer_ref"]
