"""S3-R1 B-4：ZIP 密码解压导入链路隔离测试。

口径：
- 一层解压回调 / 解压编排全部注入假对象，不依赖本机真实 7-Zip，不生成真实加密 ZIP；
- 覆盖：未接入密码编排时加密 ZIP 保守跳过、成功产物入库、失败分类透传、原包不删；
  编排层手动口令优先、选定条目按序取用、未勾选不遍历全库、保存询问受控、repr 脱敏；
- 不连数据库云端、不连真实凭据；真实 7z 与 GUI 交互留 Windows 实机阶段验证。
"""

from __future__ import annotations

from pathlib import Path

from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library.ingest import (
    STATE_FAILED,
    STATE_INGESTED,
    STATE_UNSUPPORTED,
    IngestService,
)
from ncm2.library.ingest import service as ingest_service
from ncm2.library.ingest.archive.nested import NESTED_OK, NESTED_WRONG_PASSWORD, NestedExtractResult
from ncm2.library.ingest.archive.zip_flow import (
    PasswordChoice,
    ZipImportFlow,
    ZipUnpackResult,
)
from ncm2.library.orm import BookRow, BookFileRow
from sqlalchemy import select


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


def _body(tail: str = "") -> str:
    return "正文段落内容，铺陈情节与人物对话。" * 30 + tail


def _encrypted_zip(archive: Path, name: str, data: bytes) -> None:
    import zipfile
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        info = zipfile.ZipInfo(name)
        info.flag_bits |= 0x1  # 中央目录加密标记；标准库不解密，仅用于分流识别
        zf.writestr(info, data)


def _count(db: Database, model: type) -> int:
    with db.session() as s:
        return len(s.scalars(select(model)).all())


def _service(db: Database, paths: Ncm2Paths, guard: PathGuard, flow=None) -> IngestService:
    return IngestService(db, guard, paths, hash_service=HashService(), zip_flow=flow)


class _FakeFlow:
    """脚本化解压编排器：在暂存目录落产物，返回预定脱敏结果。"""

    def __init__(self, result: ZipUnpackResult, products: dict[str, bytes] | None = None):
        self.result = result
        self.products = products or {}
        self.calls: list[tuple[str, str | None]] = []

    def unpack(self, archive: Path, dest_root: Path, inherited: str | None = None) -> ZipUnpackResult:
        self.calls.append((str(archive), inherited))
        written: list[Path] = []
        for rel, data in self.products.items():
            p = Path(dest_root) / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
            written.append(p)
        return ZipUnpackResult(
            status=self.result.status,
            novels=tuple(written),
            others=self.result.others,
            skipped=self.result.skipped,
            reason=self.result.reason,
            used_password=self.result.used_password,
        )


# ---------- service 分流 ----------

def test_encrypted_zip_without_flow_is_skipped_and_keeps_archive(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(ingest_service, "archive_is_encrypted", lambda _p: True)
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    svc = _service(db, paths, guard, flow=None)

    archive = paths.library / "加密合集.zip"
    _encrypted_zip(archive, "正文.txt", _body("全文完").encode("utf-8"))

    report = svc.import_paths([str(paths.library)])
    skipped = [it for it in report.items if it.state == STATE_UNSUPPORTED]
    assert skipped and "未接入密码" in skipped[0].reason
    assert archive.exists()  # 原包保留
    db.close()


def test_encrypted_zip_with_flow_success_products_imported(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(ingest_service, "archive_is_encrypted", lambda _p: True)
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    flow = _FakeFlow(
        ZipUnpackResult(status=NESTED_OK),
        products={"林晚照-河上月色.txt": _body("全文完").encode("utf-8")},
    )
    svc = _service(db, paths, guard, flow=flow)

    archive = paths.library / "加密合集.zip"
    _encrypted_zip(archive, "占位.txt", b"placeholder")

    report = svc.import_paths([str(paths.library)])
    assert report.ingested == 1
    assert _count(db, BookRow) == 1
    assert _count(db, BookFileRow) == 1
    assert archive.exists()
    db.close()


def test_encrypted_zip_wrong_password_failed_not_leaking(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(ingest_service, "archive_is_encrypted", lambda _p: True)
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    flow = _FakeFlow(ZipUnpackResult(status=NESTED_WRONG_PASSWORD, reason="口令被拒绝"))
    svc = _service(db, paths, guard, flow=flow)

    archive = paths.library / "加密合集.zip"
    _encrypted_zip(archive, "占位.txt", b"placeholder")

    report = svc.import_paths([str(paths.library)])
    failed = [it for it in report.items if it.state == STATE_FAILED]
    assert failed and "密码不正确" in failed[0].reason
    assert "secret" not in failed[0].reason
    assert archive.exists()
    db.close()


# ---------- 编排层：口令归集 / 保存 / 脱敏 ----------

class _FakeVault:
    def __init__(self, passwords: dict[str, str]):
        self._passwords = passwords
        self.queried_ids: list[list[str]] = []
        self.saved: list[str] = []

    def candidate_passwords(self, chosen_ids: list[str]) -> list[str]:
        self.queried_ids.append(list(chosen_ids))
        return [self._passwords[i] for i in chosen_ids if i in self._passwords]

    def save_success_password(self, password: str, source: str = "") -> bool:
        self.saved.append(password)
        return True


class _FakeExtractor:
    def __init__(self, result: NestedExtractResult):
        self.result = result
        self.calls: list[tuple[list[str], str | None]] = []

    def extract(self, archive: Path, dest_root: Path, chosen_passwords: list[str], inherited=None):
        self.calls.append((list(chosen_passwords), inherited))
        return self.result


def test_flow_manual_first_then_chosen_ids_order(tmp_path: Path):
    vault = _FakeVault({"id-1": "库内口令一", "id-2": "库内口令二"})
    extractor = _FakeExtractor(NestedExtractResult(status=NESTED_OK, used_password="手动口令"))
    probe = lambda _name, _level, _inherited: PasswordChoice(
        manual_password="手动口令", chosen_ids=("id-1", "id-2"),
    )
    flow = ZipImportFlow(password_service=vault, extractor=extractor, probe=probe, save_probe=lambda _p: True)

    res = flow.unpack(tmp_path / "a.zip", tmp_path / "out")

    assert res.status == NESTED_OK
    passwords, inherited = extractor.calls[0]
    assert passwords == ["手动口令", "库内口令一", "库内口令二"]
    assert inherited is None
    assert vault.queried_ids == [["id-1", "id-2"]]
    assert vault.saved == ["手动口令"]
    assert "手动口令" not in repr(res)


def test_flow_no_chosen_does_not_enumerate_vault(tmp_path: Path):
    vault = _FakeVault({"id-1": "库内口令"})
    extractor = _FakeExtractor(NestedExtractResult(status=NESTED_OK, used_password="单独口令"))
    probe = lambda _n, _l, _i: PasswordChoice(manual_password="单独口令", chosen_ids=())
    flow = ZipImportFlow(password_service=vault, extractor=extractor, probe=probe, save_probe=lambda _p: True)

    res = flow.unpack(tmp_path / "a.zip", tmp_path / "out")

    assert vault.queried_ids == []  # 未勾选不遍历全库
    assert extractor.calls[0][0] == ["单独口令"]
    assert res.saved_password is True


def test_flow_save_probe_rejected_does_not_save(tmp_path: Path):
    vault = _FakeVault({"id-1": "库内口令"})
    extractor = _FakeExtractor(NestedExtractResult(status=NESTED_OK, used_password="试后口令"))
    probe = lambda _n, _l, _i: PasswordChoice(manual_password="试后口令")
    flow = ZipImportFlow(password_service=vault, extractor=extractor, probe=probe, save_probe=lambda _p: False)

    res = flow.unpack(tmp_path / "a.zip", tmp_path / "out")

    assert res.saved_password is False
    assert vault.saved == []
