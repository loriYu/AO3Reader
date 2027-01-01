"""S3-R1 B-4：ZIP 密码解压导入链路隔离测试。

口径：
- 一层解压回调 / 解压编排全部注入假对象，不依赖本机真实 7-Zip，不生成真实加密 ZIP；
- 覆盖：未接入密码编排时加密 ZIP 保守跳过、成功产物入库、失败分类透传、原包不删；
  逐层口令询问接入递归层（外层继承失败后就本层再次询问）、归集顺序、未勾选不遍历全库、
  保存询问受控、repr 脱敏；
- 不连数据库云端、不连真实凭据；真实 7z 与 GUI 交互留 Windows 实机阶段验证。
"""

from __future__ import annotations

from pathlib import Path

import ncm2.library.ingest.archive.zip_flow as zip_flow_mod
from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from ncm2.library.ingest import (
    STATE_ARCHIVE,
    STATE_FAILED,
    STATE_INGESTED,
    STATE_UNSUPPORTED,
    IngestService,
)
from ncm2.library.ingest import service as ingest_service
from ncm2.library.ingest.archive.nested import (
    NESTED_OK,
    NESTED_WRONG_PASSWORD,
    NestedExtractResult,
)
from ncm2.library.ingest.archive.sevenzip import (
    SEVENZIP_OK,
    SEVENZIP_WRONG_PASSWORD,
    SevenZipResult,
)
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
            saved_password=self.result.saved_password,
            save_note=self.result.save_note,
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


def test_service_archive_reports_save_note(tmp_path: Path, monkeypatch):
    """归档条目回带保存环节脱敏说明，便于任务回看明确未保存状态。"""
    monkeypatch.setattr(ingest_service, "archive_is_encrypted", lambda _p: True)
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    flow = _FakeFlow(
        ZipUnpackResult(
            status=NESTED_OK,
            save_note="密码库未解锁，本次解压口令未保存（不影响本次解压结果）",
        ),
        products={"林晚照-河上月色.txt": _body("全文完").encode("utf-8")},
    )
    svc = _service(db, paths, guard, flow=flow)

    archive = paths.library / "加密合集.zip"
    _encrypted_zip(archive, "占位.txt", b"placeholder")

    report = svc.import_paths([str(paths.library)])
    archive_items = [it for it in report.items if it.state == STATE_ARCHIVE]
    assert archive_items
    assert "未解锁" in archive_items[0].reason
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


# ---------- 编排层：逐层口令归集 / 继承 / 保存 / 脱敏 ----------

class _FakeVault:
    def __init__(self, passwords: dict[str, str], *, unlocked: bool = True, fail_save: bool = False):
        self._passwords = passwords
        self.is_unlocked = unlocked
        self.fail_save = fail_save
        self.queried_ids: list[list[str]] = []
        self.saved: list[str] = []
        self.batch_calls: list[list[str]] = []

    def candidate_passwords(self, chosen_ids: list[str]) -> list[str]:
        self.queried_ids.append(list(chosen_ids))
        return [self._passwords[i] for i in chosen_ids if i in self._passwords]

    def save_success_password(self, password: str, source: str = "") -> bool:
        if self.fail_save:
            raise RuntimeError("simulated save failure")
        self.saved.append(password)
        return True

    def save_success_passwords(self, passwords: list[str], source: str = "") -> dict[str, int]:
        self.batch_calls.append(list(passwords))
        if self.fail_save:
            # 模拟批次失败整体回滚：抛错前不落任何一条，等价真实事务 rollback。
            raise RuntimeError("simulated batch save failure")
        ordered: list[str] = []
        seen: set[str] = set()
        for password in passwords:
            if password and password not in seen:
                seen.add(password)
                ordered.append(password)
        self.saved.extend(ordered)
        return {"added": len(ordered), "existing": 0}


class _FakeAdapter:
    """脚本化 7-Zip 适配器：候选含正确口令即成功并按计划落产物，否则判口令错误。"""

    def __init__(self, plan: dict[str, dict[str, object]]):
        self.plan = plan
        self.calls: list[tuple[str, list[str]]] = []

    def extract_with_candidates(self, archive: Path, dest: Path, candidates: list[str]) -> SevenZipResult:
        entry = self.plan[archive.name]
        self.calls.append((archive.name, list(candidates)))
        correct = entry["correct"]
        if correct in candidates:
            for rel, data in entry["produce"]:
                p = dest / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(data)
            return SevenZipResult(status=SEVENZIP_OK, used_password=str(correct))
        return SevenZipResult(status=SEVENZIP_WRONG_PASSWORD, reason="口令被拒绝")


class _ScriptedProbe:
    """按脚本依次返回口令选择；记录每次询问的归档名 / 层级 / 是否存在继承口令。"""

    def __init__(self, choices: list[PasswordChoice]):
        self.choices = choices
        self.calls: list[tuple[str, int, bool]] = []
        self._i = 0

    def __call__(self, name: str, level: int, inherited: bool) -> PasswordChoice:
        self.calls.append((name, level, inherited))
        choice = self.choices[min(self._i, len(self.choices) - 1)]
        self._i += 1
        return choice


def _force_encrypted(monkeypatch) -> None:
    monkeypatch.setattr(zip_flow_mod, "archive_is_encrypted", lambda _p: True)


def test_two_layer_inherit_fail_then_reprobe_per_layer(tmp_path: Path, monkeypatch):
    """外层成功后内层继承失败，就在内层再次询问；回调收到正确层级与归档名。"""
    _force_encrypted(monkeypatch)
    outer = tmp_path / "outer.zip"
    outer.write_bytes(b"placeholder")

    plan = {
        "outer.zip": {"correct": "outer-pw", "produce": [("inner.zip", b"inner placeholder")]},
        "inner.zip": {"correct": "inner-pw", "produce": [("林晚照-正文.txt", ("正文" * 40).encode("utf-8"))]},
    }
    adapter = _FakeAdapter(plan)
    vault = _FakeVault({})
    probe = _ScriptedProbe([
        PasswordChoice(manual_password="outer-pw"),
        PasswordChoice(manual_password="inner-pw"),
    ])
    flow = ZipImportFlow(
        adapter=adapter, password_service=vault, probe=probe,
        save_probe=lambda _p: False,
    )

    res = flow.unpack(outer, tmp_path / "out")

    assert res.status == NESTED_OK
    assert len(res.novels) == 1
    assert vault.saved == []  # 拒绝保存：各层口令一个都不落库
    # 逐层询问：外层 level 0 无继承；内层 level 1 携带上一层成功口令（继承失败后再问）。
    assert probe.calls == [("outer.zip", 0, False), ("inner.zip", 1, True)]

    outer_calls = [c for c in adapter.calls if c[0] == "outer.zip"]
    inner_calls = [c for c in adapter.calls if c[0] == "inner.zip"]
    assert outer_calls[0][1] == []               # 外层首轮无候选
    assert outer_calls[1][1] == ["outer-pw"]      # 外层询问后重试
    assert inner_calls[0][1] == ["outer-pw"]      # 内层首轮继承上一层口令
    assert inner_calls[1][1] == ["outer-pw", "inner-pw"]  # 继承口令保留，追加新口令重试
    assert "outer-pw" not in repr(res) and "inner-pw" not in repr(res)
    assert res.used_passwords == ("outer-pw", "inner-pw")


def test_two_layer_consent_saves_both_passwords_in_order(tmp_path: Path, monkeypatch):
    """外层 A、内层 B：同意保存后各层口令按层级顺序全部落库，去重后无重复。"""
    _force_encrypted(monkeypatch)
    outer = tmp_path / "outer.zip"
    outer.write_bytes(b"placeholder")
    plan = {
        "outer.zip": {"correct": "pw-A", "produce": [("inner.zip", b"inner placeholder")]},
        "inner.zip": {"correct": "pw-B", "produce": [("林晚照-正文.txt", ("正文" * 40).encode("utf-8"))]},
    }
    adapter = _FakeAdapter(plan)
    vault = _FakeVault({})
    probed: list[list[str]] = []

    def save_probe(passwords: list[str]) -> bool:
        probed.append(list(passwords))
        return True

    probe = _ScriptedProbe([
        PasswordChoice(manual_password="pw-A"),
        PasswordChoice(manual_password="pw-B"),
    ])
    flow = ZipImportFlow(
        adapter=adapter, password_service=vault, probe=probe, save_probe=save_probe,
    )

    res = flow.unpack(outer, tmp_path / "out")

    assert res.status == NESTED_OK
    assert res.saved_password is True
    # 确认流程一次性拿到各层口令，按层级顺序，不带库内其他条目。
    assert probed == [["pw-A", "pw-B"]]
    assert vault.saved == ["pw-A", "pw-B"]
    # 整批一次性提交到密码库，而非逐条多次保存。
    assert vault.batch_calls == [["pw-A", "pw-B"]]
    assert res.used_passwords == ("pw-A", "pw-B")
    assert "pw-A" not in repr(res) and "pw-B" not in repr(res)


def test_two_layer_rejected_saves_nothing(tmp_path: Path, monkeypatch):
    """拒绝保存：各层口令一个都不落库，但内存结果仍保留本次成功口令用于继承。"""
    _force_encrypted(monkeypatch)
    outer = tmp_path / "outer.zip"
    outer.write_bytes(b"placeholder")
    plan = {
        "outer.zip": {"correct": "pw-A", "produce": [("inner.zip", b"inner placeholder")]},
        "inner.zip": {"correct": "pw-B", "produce": [("林晚照-正文.txt", ("正文" * 40).encode("utf-8"))]},
    }
    adapter = _FakeAdapter(plan)
    vault = _FakeVault({})
    probe = _ScriptedProbe([
        PasswordChoice(manual_password="pw-A"),
        PasswordChoice(manual_password="pw-B"),
    ])
    flow = ZipImportFlow(
        adapter=adapter, password_service=vault, probe=probe, save_probe=lambda _p: False,
    )

    res = flow.unpack(outer, tmp_path / "out")

    assert res.status == NESTED_OK
    assert res.saved_password is False
    assert vault.saved == []
    assert res.used_passwords == ("pw-A", "pw-B")


def test_two_layer_same_password_deduplicated(tmp_path: Path, monkeypatch):
    """外层内层同一口令：保存只写一条，不重复入库。"""
    _force_encrypted(monkeypatch)
    outer = tmp_path / "outer.zip"
    outer.write_bytes(b"placeholder")
    plan = {
        "outer.zip": {"correct": "pw-A", "produce": [("inner.zip", b"inner placeholder")]},
        "inner.zip": {"correct": "pw-A", "produce": [("林晚照-正文.txt", ("正文" * 40).encode("utf-8"))]},
    }
    adapter = _FakeAdapter(plan)
    vault = _FakeVault({})
    probe = _ScriptedProbe([
        PasswordChoice(manual_password="pw-A"),
        PasswordChoice(manual_password="pw-A"),
    ])
    flow = ZipImportFlow(
        adapter=adapter, password_service=vault, probe=probe, save_probe=lambda _p: True,
    )

    res = flow.unpack(outer, tmp_path / "out")

    assert res.status == NESTED_OK
    assert vault.saved == ["pw-A"]
    assert res.used_passwords == ("pw-A",)


def test_layer_choice_manual_first_then_chosen_order(tmp_path: Path, monkeypatch):
    """单层重试候选：手动口令优先，其次勾选库内条目按序取用。"""
    _force_encrypted(monkeypatch)
    plan = {"a.zip": {"correct": "库内口令二", "produce": [("x.txt", "正文".encode("utf-8"))]}}
    adapter = _FakeAdapter(plan)
    vault = _FakeVault({"id-1": "库内口令一", "id-2": "库内口令二"})
    probe = lambda _n, _l, _i: PasswordChoice(
        manual_password="手动口令", chosen_ids=("id-1", "id-2"),
    )
    flow = ZipImportFlow(
        adapter=adapter, password_service=vault, probe=probe, save_probe=lambda _p: True,
    )

    res = flow.unpack(tmp_path / "a.zip", tmp_path / "out")

    assert res.status == NESTED_OK
    assert adapter.calls[0][1] == []
    assert adapter.calls[1][1] == ["手动口令", "库内口令一", "库内口令二"]
    assert vault.queried_ids == [["id-1", "id-2"]]
    assert vault.saved == ["库内口令二"]  # 保存的是实际成功所用口令
    assert "手动口令" not in repr(res)


def test_no_chosen_does_not_enumerate_vault(tmp_path: Path, monkeypatch):
    """未勾选库内条目：只尝试手动口令，不自动遍历整个密码库。"""
    _force_encrypted(monkeypatch)
    plan = {"a.zip": {"correct": "单独口令", "produce": [("x.txt", "正文".encode("utf-8"))]}}
    adapter = _FakeAdapter(plan)
    vault = _FakeVault({"id-1": "库内口令"})
    probe = lambda _n, _l, _i: PasswordChoice(manual_password="单独口令", chosen_ids=())
    flow = ZipImportFlow(
        adapter=adapter, password_service=vault, probe=probe, save_probe=lambda _p: True,
    )

    res = flow.unpack(tmp_path / "a.zip", tmp_path / "out")

    assert vault.queried_ids == []  # 未勾选不遍历全库
    assert adapter.calls[1][1] == ["单独口令"]
    assert res.saved_password is True


def test_save_probe_rejected_does_not_save(tmp_path: Path, monkeypatch):
    """保存询问被拒绝：不落库密码，结果仍成功。"""
    _force_encrypted(monkeypatch)
    plan = {"a.zip": {"correct": "试后口令", "produce": [("x.txt", "正文".encode("utf-8"))]}}
    adapter = _FakeAdapter(plan)
    vault = _FakeVault({"id-1": "库内口令"})
    probe = lambda _n, _l, _i: PasswordChoice(manual_password="试后口令")
    flow = ZipImportFlow(
        adapter=adapter, password_service=vault, probe=probe, save_probe=lambda _p: False,
    )

    res = flow.unpack(tmp_path / "a.zip", tmp_path / "out")

    assert res.saved_password is False
    assert vault.saved == []
    assert res.status == NESTED_OK


def test_save_skipped_when_vault_locked(tmp_path: Path, monkeypatch):
    """Vault 未解锁：不弹保存确认、不落库，给出明确未解锁说明，解压仍成功。"""
    _force_encrypted(monkeypatch)
    plan = {"a.zip": {"correct": "试后口令", "produce": [("x.txt", "正文".encode("utf-8"))]}}
    adapter = _FakeAdapter(plan)
    vault = _FakeVault({"id-1": "库内口令"}, unlocked=False)
    save_called: list[list[str]] = []

    def save_probe(passwords: list[str]) -> bool:
        save_called.append(list(passwords))
        return True

    probe = lambda _n, _l, _i: PasswordChoice(manual_password="试后口令")  # noqa: E731
    flow = ZipImportFlow(
        adapter=adapter, password_service=vault, probe=probe, save_probe=save_probe,
    )

    res = flow.unpack(tmp_path / "a.zip", tmp_path / "out")

    assert res.status == NESTED_OK
    assert res.saved_password is False
    assert vault.saved == []
    assert save_called == []
    assert "未解锁" in res.save_note


def test_save_failure_reported_not_success(tmp_path: Path, monkeypatch):
    """保存抛错：明确标记未保存成功，不冒充已保存，说明不含口令明文。"""
    _force_encrypted(monkeypatch)
    plan = {"a.zip": {"correct": "试后口令", "produce": [("x.txt", "正文".encode("utf-8"))]}}
    adapter = _FakeAdapter(plan)
    vault = _FakeVault({}, fail_save=True)
    probe = lambda _n, _l, _i: PasswordChoice(manual_password="试后口令")  # noqa: E731
    flow = ZipImportFlow(
        adapter=adapter, password_service=vault, probe=probe,
        save_probe=lambda _p: True,
    )

    res = flow.unpack(tmp_path / "a.zip", tmp_path / "out")

    assert res.status == NESTED_OK
    assert res.saved_password is False
    assert "失败" in res.save_note
    assert res.save_note != "解压口令已保存到密码库"
    assert "试后口令" not in res.save_note
    assert vault.saved == []  # 批次失败整体回滚，无任何残留


def test_extractor_injected_bypasses_layer_callback(tmp_path: Path, monkeypatch):
    """外部注入 extractor 时由其接管编排；入口不再预先统一归集候选口令。"""
    _force_encrypted(monkeypatch)
    extractor = _FakeExtractorProbe(NestedExtractResult(status=NESTED_OK, used_password="旁路口令"))
    flow = ZipImportFlow(extractor=extractor, probe=lambda _n, _l, _i: PasswordChoice(manual_password="旁路口令"))

    res = flow.unpack(tmp_path / "a.zip", tmp_path / "out")

    assert res.status == NESTED_OK
    chosen, inherited = extractor.calls[0]
    assert chosen == []
    assert inherited is None


class _FakeExtractorProbe:
    def __init__(self, result: NestedExtractResult):
        self.result = result
        self.calls: list[tuple[list[str], str | None]] = []

    def extract(self, archive: Path, dest_root: Path, chosen_passwords: list[str], inherited=None):
        self.calls.append((list(chosen_passwords), inherited))
        return self.result
