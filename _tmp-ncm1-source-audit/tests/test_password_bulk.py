"""密码库批量粘贴：文本解析、入库去重、候选顺序（任务中心「用密码库全部试」依赖它）。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.config import Config  # noqa: E402
from novelcloud.core.crypto import Vault  # noqa: E402
from novelcloud.db.session import Database  # noqa: E402
from novelcloud.modules.passwords import PasswordManager, parse_bulk_lines  # noqa: E402


@pytest.fixture()
def pw(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    cfg = Config({"data_root": str(data)}, path=tmp_path / "config.json")
    cfg.save()
    cfg.ensure_dirs()
    db = Database(cfg.db_path)
    db.create_all()
    vault = Vault(db)
    vault.initialize("master-demo")
    manager = PasswordManager(db, vault)
    yield manager
    db.close()


def test_plain_lines():
    rows = parse_bulk_lines("XIUSE\nxiuse\n羞射\n")
    assert rows == [("XIUSE", ""), ("xiuse", ""), ("羞射", "")]


def test_note_with_pipe():
    rows = parse_bulk_lines("羞射 | XIUSE 组名\nfollowland|12月1更")
    assert rows == [("羞射", "XIUSE 组名"), ("followland", "12月1更")]


def test_fullwidth_pipe_and_tab():
    rows = parse_bulk_lines("羞射｜中文竖线\n密码\t制表符")
    assert rows == [("羞射", "中文竖线"), ("密码", "制表符")]


def test_skip_blank_and_comment():
    rows = parse_bulk_lines("\n  \n# 这是注释\n#\nXIUSE\n\n")
    assert rows == [("XIUSE", "")]


def test_dedup_in_text():
    rows = parse_bulk_lines("XIUSE\nXIUSE\n羞射\nXIUSE | 第二次")
    assert [r[0] for r in rows] == ["XIUSE", "羞射"]


def test_case_is_not_merged():
    """XIUSE 和 xiuse 是两个候选，都得留着（大小写不一定等价）。"""
    rows = parse_bulk_lines("XIUSE\nxiuse")
    assert [r[0] for r in rows] == ["XIUSE", "xiuse"]


def test_trim_spaces():
    rows = parse_bulk_lines("   羞射   \n  密码 | 备注  ")
    assert rows == [("羞射", ""), ("密码", "备注")]


def test_empty_password_after_split():
    rows = parse_bulk_lines("| 只有备注\n正常")
    assert rows == [("正常", "")]


def test_add_and_candidates_order(pw):
    for line in ["XIUSE", "羞射 | 备注"]:
        for password, note in parse_bulk_lines(line):
            pw.add(password, note=note, source="批量粘贴")
    assert pw.candidates() == ["XIUSE", "羞射"]


def test_candidates_skip_disabled_and_placeholder(pw):
    first = pw.add("XIUSE")
    pw.add("羞射", note="备注")
    pw.update(first, enabled=False)
    assert pw.candidates() == ["羞射"]


def test_find_by_password_detects_duplicate(pw):
    pw.add("羞射")
    assert pw.find_by_password("羞射") is not None
    assert pw.find_by_password("XIUSE") is None


def test_record_attempt_counts_by_plaintext(pw):
    """Fernet 每次加密结果都不同，统计必须按明文匹配，否则永远是 0。"""
    pw.add("羞射", note="XIUSE 组名")
    pw.add("XIUSE")
    pw.record_attempt("羞射", ok=False, archive="某个包.7z")
    pw.record_attempt("羞射", ok=True, archive="羞射12月3更.7z")
    pw.record_attempt("XIUSE", ok=False, archive="别的包.7z")
    pw.record_attempt("完全不在库里", ok=False, archive="x.zip")
    rows = {row["password"]: row for row in pw.list_entries()}
    assert rows["羞射"]["try_count"] == 2
    assert rows["羞射"]["success_count"] == 1
    assert rows["羞射"]["source"] == "羞射12月3更.7z"
    assert rows["XIUSE"]["try_count"] == 1
    assert rows["XIUSE"]["success_count"] == 0


def test_add_duplicate_merges_and_keeps_order(pw):
    first = pw.add("XIUSE", note="旧备注", source="旧来源")
    second, merged = pw.add_or_merge("XIUSE", note="新备注", source="新来源")
    assert merged is True
    assert second == first
    rows = pw.list_entries()
    assert len(rows) == 1
    assert "旧备注" in rows[0]["note"] and "新备注" in rows[0]["note"]
    assert "旧来源" in rows[0]["source"] and "新来源" in rows[0]["source"]


def test_merge_existing_duplicates_on_list(pw):
    from novelcloud.db.models import PasswordEntry

    first = pw.add("羞射")
    with pw.db.session() as s:
        dup = PasswordEntry(
            cipher=pw.vault.encrypt("羞射"), note="历史重复", source="旧库",
            sort_order=99,
        )
        s.add(dup)
        s.flush()
        second = dup.id
    rows = pw.list_entries()
    assert len(rows) == 1
    assert rows[0]["id"] == first
    assert second != first
    assert "历史重复" in rows[0]["note"]


def test_reorder_persists_arbitrary_order(pw):
    ids = [pw.add(text) for text in ("A", "B", "C", "D")]
    pw.reorder([ids[2], ids[0], ids[3], ids[1]])
    assert pw.candidates() == ["C", "A", "D", "B"]
