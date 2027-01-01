"""S3-R1 B-2：ZIP 解压密码库服务隔离测试（真实隔离 SQLite + 假口令）。

口径：
- 密码经 Vault 会话密钥加密后落 ``zip_password_entries``；明文不落库、不在视图内缓存；
- 覆盖新增 / 列表 / 排序 / 停用 / 删除 / 按序取用 / 成功保存 / 尝试计数；
- 未显式选择时 fail-closed 不自动遍历全库；Vault 锁定后全部访问拒绝；
- 全部为假口令，不连真实云端、不使用真实凭据；不接解压进程、不弹 UI。
"""

from __future__ import annotations

import secrets
from pathlib import Path

import pytest

os_environ = __import__("os").environ
os_environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ncm2.db.database import Database  # noqa: E402
from ncm2.library.orm import ZipPasswordEntryRow  # noqa: E402
from ncm2.security.vault import VaultLockedError, VaultService  # noqa: E402
from ncm2.security.zip_passwords import ZipPasswordService, ZipPasswordView  # noqa: E402

_TEST_ITERATIONS = 1_000


def _fake(label: str) -> str:
    return f"fake-{label}-{secrets.token_urlsafe(12)}"


def _make_svc(tmp_path: Path) -> tuple[Database, VaultService, ZipPasswordService]:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    vault.initialize("vault-pw")
    return db, vault, ZipPasswordService(db, vault)


def _rows(db: Database) -> list[ZipPasswordEntryRow]:
    with db.session() as s:
        return list(s.query(ZipPasswordEntryRow).all())


def _one(db: Database, entry_id: str) -> ZipPasswordEntryRow:
    with db.session() as s:
        return s.get(ZipPasswordEntryRow, entry_id)


# ------------------------------------------------------------ 新增与视图


def test_add_and_list_view_exposes_no_plaintext(tmp_path: Path) -> None:
    db, vault, svc = _make_svc(tmp_path)
    p1, p2 = _fake("1"), _fake("2")
    svc.add(p1, note="备注一", source="test")
    svc.add(p2, note="备注二")

    views = svc.list_entries()
    assert len(views) == 2
    for view in views:
        assert isinstance(view, ZipPasswordView)
        assert not hasattr(view, "password")
        assert not hasattr(view, "plaintext")
        assert p1 not in repr(view) and p2 not in repr(view)

    # 落库载荷为密文，不等于明文；且可用会话密钥解回明文。
    rows = _rows(db)
    for row, plain in zip(rows, (p1, p2)):
        assert row.encrypted_payload
        assert row.encrypted_payload != plain
        assert vault.decrypt_secret(row.encrypted_payload) == plain


def test_add_duplicate_plaintext_merges_note_and_keeps_one_row(tmp_path: Path) -> None:
    db, _, svc = _make_svc(tmp_path)
    secret = _fake("dup")
    first = svc.add(secret, note="备注甲")
    second = svc.add(secret, note="备注乙")
    assert first == second
    assert len(_rows(db)) == 1
    note = svc.list_entries()[0].note
    assert "备注甲" in note and "备注乙" in note


def test_add_blank_password_rejected(tmp_path: Path) -> None:
    _, _, svc = _make_svc(tmp_path)
    with pytest.raises(ValueError):
        svc.add("   ")


# ------------------------------------------------------------ 启停 / 删除


def test_disabled_entry_excluded_from_candidates_and_filter(tmp_path: Path) -> None:
    db, _, svc = _make_svc(tmp_path)
    a, b = _fake("a"), _fake("b")
    a_id, b_id = svc.add(a), svc.add(b)

    svc.set_enabled(a_id, enabled=False)
    views = svc.list_entries(include_disabled=False)
    assert [v.entry_id for v in views] == [b_id]

    # 停用条目即使被点名也不进入候选。
    assert svc.candidate_passwords([a_id, b_id]) == [b]


def test_remove_deletes_entry(tmp_path: Path) -> None:
    db, _, svc = _make_svc(tmp_path)
    p = _fake("x")
    eid = svc.add(p)
    svc.remove(eid)
    assert _one(db, eid) is None
    # 删除不存在条目静默忽略。
    svc.remove("no-such-id")


# ------------------------------------------------------------ 排序 / 按序取用


def test_reorder_and_candidate_follow_chosen_order(tmp_path: Path) -> None:
    db, _, svc = _make_svc(tmp_path)
    a, b, c = _fake("a"), _fake("b"), _fake("c")
    a_id, b_id, c_id = svc.add(a), svc.add(b), svc.add(c)

    svc.reorder([b_id, a_id, c_id])
    order = [v.entry_id for v in svc.list_entries()]
    assert order == [b_id, a_id, c_id]

    # 候选严格按传入 id 顺序，与库内 sort_order 无关。
    assert svc.candidate_passwords([c_id, a_id, b_id]) == [c, a, b]


def test_candidate_ignores_unknown_and_disabled_ids(tmp_path: Path) -> None:
    _, _, svc = _make_svc(tmp_path)
    a = _fake("a")
    a_id = svc.add(a)
    svc.set_enabled(a_id, enabled=False)
    # 不存在 id + 停用 id 均忽略，不抛错。
    assert svc.candidate_passwords(["ghost", a_id]) == []
    assert svc.candidate_passwords(["ghost"]) == []


def test_no_selection_does_not_traverse_whole_vault(tmp_path: Path) -> None:
    _, _, svc = _make_svc(tmp_path)
    svc.add(_fake("1"))
    svc.add(_fake("2"))
    svc.add(_fake("3"))
    # 未显式选择（None / 空）一律 fail-closed 返回空，不自动遍历全库。
    assert svc.candidate_passwords(None) == []
    assert svc.candidate_passwords([]) == []


# ------------------------------------------------------------ 成功保存 / 计数


def test_save_success_password_new_then_duplicate(tmp_path: Path) -> None:
    db, _, svc = _make_svc(tmp_path)
    fresh = _fake("fresh")
    assert svc.save_success_password(fresh, source="test") is True
    assert len(_rows(db)) == 1
    assert svc.save_success_password(fresh, source="test") is False
    assert len(_rows(db)) == 1
    assert svc.save_success_password("   ") is False


def test_save_success_passwords_batch_adds_and_deduplicates(tmp_path: Path) -> None:
    db, _, svc = _make_svc(tmp_path)
    existing = _fake("existing")
    svc.add(existing)
    new_a, new_b = _fake("new-a"), _fake("new-b")

    result = svc.save_success_passwords(
        [new_a, existing, new_b, new_a, "   "], source="batch"
    )

    # 两个新增、一个已存在；批次内 new_a 重复只算一条；空口令跳过。
    assert result == {"added": 2, "existing": 1}
    assert len(_rows(db)) == 3
    ids = [v.entry_id for v in svc.list_entries()]
    picked = svc.candidate_passwords(ids)
    assert picked.count(new_a) == 1
    assert new_b in picked
    assert existing in picked


def test_save_success_passwords_batch_rolls_back_on_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db, vault, svc = _make_svc(tmp_path)
    first, second = _fake("first"), _fake("second")
    real_encrypt = vault.encrypt_secret
    calls = {"n": 0}

    def flaky_encrypt(plaintext: str) -> str:
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("simulated second encrypt failure")
        return real_encrypt(plaintext)

    monkeypatch.setattr(vault, "encrypt_secret", flaky_encrypt)

    with pytest.raises(RuntimeError):
        svc.save_success_passwords([first, second], source="batch")

    # 第二条失败必须整体回滚：第一条也不得残留在库中。
    assert _rows(db) == []


def test_record_attempt_updates_counts(tmp_path: Path) -> None:
    db, _, svc = _make_svc(tmp_path)
    secret = _fake("count")
    eid = svc.add(secret)

    svc.record_attempt(secret, ok=False, source="zip")
    svc.record_attempt(secret, ok=True, source="zip")
    row = _one(db, eid)
    assert row.try_count == 2
    assert row.success_count == 1

    # 匹配不到的口令不登记任何条目。
    svc.record_attempt(_fake("absent"), ok=True)
    assert _one(db, eid).try_count == 2


# ------------------------------------------------------------ 锁定 fail-closed


def test_locked_vault_rejects_all_access(tmp_path: Path) -> None:
    db, vault, svc = _make_svc(tmp_path)
    svc.add(_fake("seed"))
    vault.lock()

    for op in (
        lambda: svc.list_entries(),
        lambda: svc.add(_fake("late")),
        lambda: svc.set_enabled("x", True),
        lambda: svc.reorder(["x"]),
        lambda: svc.remove("x"),
        lambda: svc.candidate_passwords(["x"]),
        lambda: svc.record_attempt(_fake("late"), ok=True),
        lambda: svc.save_success_password(_fake("late")),
        lambda: svc.save_success_passwords([_fake("late")]),
    ):
        with pytest.raises(VaultLockedError):
            op()


def test_fresh_uninitialized_vault_is_locked(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    vault = VaultService(db, iterations=_TEST_ITERATIONS)
    svc = ZipPasswordService(db, vault)
    with pytest.raises(VaultLockedError):
        svc.list_entries()
