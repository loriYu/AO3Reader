"""A26-R7 归档 / 历史备份来源 · 只读核验原型隔离测试。

【证据边界 · 务必先读】
本批为**接入准备**，不实施生产接入、不回填、不写正式库、不连正式资料目录或云端。
下列归档层级判定 / 条目指纹比对是**测试文件内自包含的只读原型纯函数**，未调用任何
NCM2 生产归档解析链路；它们只在临时 SQLite / 临时 ZIP 夹具上核对 R7 接入前必须满足的
安全口径：

- 整包损坏 / 不可读：归类为整包失败，不强行读取条目、不把缺失条目标记为存在；
- 索引记录条目在包内缺失：最高停在 L3，不得写成“正文条目已验证存在”（L4）；
- 包内重复条目：显式检出，不静默去重或合并；
- 正文 SHA 与索引不一致：判指纹冲突，最高停在 L4，归 ``unverified``，题名 / 路径 /
  作者不得覆盖该冲突；
- 路径降级：仅当至少一方 SHA 缺失、且双方非空路径完全一致时才允许；规则复用既有
  生产 ``TagRecoveryService._matches``，本测试不另造一套匹配口径；
- 多个来源冲突：分别保留独立来源明细，不互相覆盖、不合并为一条当前版候选。

真实 NCM1 归档 ZIP、备份快照在本环境不可达；本文件只验证隔离夹具上的安全判定逻辑，
**不代表生产归档解析链路已接通、不代表真实归档条目可读或正文完整、不代表恢复率**。
五层口径对齐 R6-R1 调查报告 §10.18.2：L1 外部索引有记录 / L2 ZIP 存在 / L3 ZIP 可
打开 / L4 包内条目存在 / L5 正文 SHA 与索引一致。
"""

from __future__ import annotations

import collections
import hashlib
import json
import zipfile
from types import SimpleNamespace
from pathlib import Path

import pytest

from ncm2.library.tag_recovery_service import TagRecoveryService


# ---------------------------------------------------------------------------
# 测试内只读原型（未来接入归档 / 备份来源时，迁入 src 并走 R3/R4 闸门；本轮不接生产）
# ---------------------------------------------------------------------------

def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def open_archive_readonly(path: Path) -> dict:
    """只读打开临时 ZIP，返回成员 / 重复名 / 错误归类。

    整包损坏（中央目录不可读、非 ZIP）归类为整包失败；不 ``extractall``、不解压到
    正式目录。返回字段：``ok / members / duplicates / error``。
    """
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        return {"ok": False, "members": [], "duplicates": [],
                "error": f"整包不可读: {type(exc).__name__}: {exc}"}
    with zf:
        members = zf.namelist()
        duplicates = [n for n, c in collections.Counter(members).items() if c > 1]
    return {"ok": True, "members": members, "duplicates": duplicates, "error": None}


def classify_level(*, in_ext_index: bool, zip_ok: bool, member_present: bool,
                   body_sha: str, index_sha: str) -> int:
    """按 R6-R1 五层口径给出最高达标层级（原型判定，不放宽）。

    - 外部索引无记录：L0；
    - 有索引记录但包不可读：最高 L1；
    - 包可打开但条目不在成员：最高 L3；
    - 条目在成员但指纹缺失 / 不一致：最高 L4（L5 未达 / 冲突）；
    - 双方指纹齐备且一致：L5。
    """
    if not in_ext_index:
        return 0
    if not zip_ok:
        return 1
    if not member_present:
        return 3
    if not body_sha or not index_sha:
        return 4
    return 5 if body_sha == index_sha else 4


def _make_zip(path: Path, entries: list[tuple[str, bytes]]) -> None:
    """在临时目录写夹具 ZIP；``entries`` 为 (条目名, 正文) 列表，允许重复名。"""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, body in entries:
            zf.writestr(name, body)


# ---------------------------------------------------------------------------
# 1. 损坏 ZIP：整包不可读，不强行读条目、不推定为 L4/L5
# ---------------------------------------------------------------------------

def test_corrupt_zip_not_force_read(tmp_path: Path):
    bad = tmp_path / "broken.zip"
    bad.write_bytes(b"this is not a zip archive at all")

    result = open_archive_readonly(bad)
    assert result["ok"] is False
    assert result["members"] == []
    assert result["duplicates"] == []
    assert result["error"]

    # 损坏包上任何条目都不得越过 L1；缺失指纹 / 成员不得标存在。
    level = classify_level(in_ext_index=True, zip_ok=False, member_present=False,
                           body_sha="", index_sha="")
    assert level == 1


# ---------------------------------------------------------------------------
# 2. 缺失条目：索引列了但包内无成员，最高停 L3，不写成 L4
# ---------------------------------------------------------------------------

def test_missing_member_not_marked_present(tmp_path: Path):
    zp = tmp_path / "one.zip"
    body_b = "另一个成员正文".encode("utf-8")
    _make_zip(zp, [("B.txt", body_b)])

    probe = open_archive_readonly(zp)
    assert probe["ok"] is True
    # 索引记录的 A.txt 在包内缺失
    level = classify_level(in_ext_index=True, zip_ok=probe["ok"],
                           member_present="A.txt" in probe["members"],
                           body_sha="", index_sha="")
    assert level == 3
    assert "A.txt" not in probe["members"]


# ---------------------------------------------------------------------------
# 3. 重复条目：显式检出，不静默去重
# ---------------------------------------------------------------------------

def test_duplicate_member_detected_not_silently_dedup(tmp_path: Path):
    zp = tmp_path / "dup.zip"
    body = "重复条目正文".encode("utf-8")
    _make_zip(zp, [("same.txt", body), ("same.txt", body)])

    probe = open_archive_readonly(zp)
    assert probe["ok"] is True
    assert probe["duplicates"] == ["same.txt"]
    # 原型不静默合并：重复名保留在检出清单，交后续人工 / 规则裁决。
    assert probe["members"].count("same.txt") == 2


# ---------------------------------------------------------------------------
# 4. SHA 不一致：判指纹冲突停 L4，归 unverified，路径 / 题名不得覆盖
# ---------------------------------------------------------------------------

def test_sha_mismatch_is_conflict_not_present(tmp_path: Path):
    zp = tmp_path / "mismatch.zip"
    body = "条目正文 A".encode("utf-8")
    _make_zip(zp, [("A.txt", body)])

    probe = open_archive_readonly(zp)
    body_sha = _sha(body)
    index_sha = "0" * 64  # 索引记录的另一指纹
    level = classify_level(in_ext_index=True, zip_ok=probe["ok"],
                           member_present="A.txt" in probe["members"],
                           body_sha=body_sha, index_sha=index_sha)
    # 条目存在（L4），但正文 SHA 与索引不一致，L5 未达 → 最高停 L4。
    assert level == 4

    # 既有生产匹配口径：双方 SHA 非空且不一致 → 不匹配（冲突），同路径也不能覆盖。
    version = SimpleNamespace(sha256=index_sha, source_path="/lib/x.txt")
    file_row = SimpleNamespace(sha256=body_sha, source_path="/lib/x.txt")
    assert TagRecoveryService._matches(version, file_row) is False


# ---------------------------------------------------------------------------
# 5. 路径降级条件：仅一方缺 SHA + 路径完全一致才允许；双缺 / 路径不同不可降级
# ---------------------------------------------------------------------------

def test_path_fallback_only_when_one_side_sha_missing_and_path_equal():
    # 一方缺 SHA、路径相同 → 允许降级路径匹配。
    version = SimpleNamespace(sha256="", source_path="/lib/equal.txt")
    file_row = SimpleNamespace(sha256="a" * 64, source_path="/lib/equal.txt")
    assert TagRecoveryService._matches(version, file_row) is True

    # 双方 SHA 非空但不一致 → 冲突，路径相同不覆盖（复用生产口径）。
    version2 = SimpleNamespace(sha256="b" * 64, source_path="/lib/equal.txt")
    assert TagRecoveryService._matches(version2, file_row) is False

    # 双方 SHA 均缺失、路径不同 → 无法可靠匹配，不可降级。
    version3 = SimpleNamespace(sha256="", source_path="/lib/v3.txt")
    file3 = SimpleNamespace(sha256="", source_path="/lib/f3.txt")
    assert TagRecoveryService._matches(version3, file3) is False

    # 一方缺 SHA、路径也不同 → 不可降级。
    version4 = SimpleNamespace(sha256="", source_path="/lib/v4.txt")
    assert TagRecoveryService._matches(version4, file_row) is False


# ---------------------------------------------------------------------------
# 6. 多来源冲突：分别保留独立来源明细，不互相覆盖、不合并当前版
# ---------------------------------------------------------------------------

def test_multi_source_conflict_kept_separate():
    # 归档来源与当前库文件各持一份指纹，互相不一致。
    archive_entry = {"book_id": "b-x", "inner": "归档名.txt", "sha": "c" * 64}
    current_file = {"file_id": "f-x", "sha": "d" * 64, "orig": "当前名.txt"}

    # 双方非空不一致 → 归档指纹不得回连到当前文件；两侧来源各自留明细。
    version = SimpleNamespace(sha256=archive_entry["sha"], source_path=archive_entry["inner"])
    file_row = SimpleNamespace(sha256=current_file["sha"], source_path=current_file["orig"])
    assert TagRecoveryService._matches(version, file_row) is False

    sources = [archive_entry, current_file]
    # 冲突时不合并为一条指纹：两条来源记录都保留，交人工核对，不自动择一。
    assert len({s["sha"] for s in sources}) == 2
    assert archive_entry["sha"] != current_file["sha"]
