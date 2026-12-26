"""A26-R8 外部历史来源接入 · 隔离测试。

装配说明：使用 ``tmp_path`` 隔离 SQLite + 临时 ZIP / CSV / JSON / 虚构备份 SQLite，
调用**真实生产读取器** ``legacy_sources`` 与**真实生产服务** ``TagRecoveryService``。
全程只读：不写回任何 title/author/summary/tags，不连正式库 / 正式资料目录 / 云端，
不新增 ORM 表、不落中间层持久化库。

覆盖：损坏归档、缺失条目、重复条目、SHA 冲突、路径降级、多来源一致、多来源冲突、
历史版 / 当前版隔离、未关联留证、只读无写入。读取器解析错误与冲突 / 未关联候选均
明确标记，不伪装成可靠候选。
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import zipfile
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest

from ncm2.db.database import Database
from ncm2.library import models, orm
from ncm2.library.legacy_sources import (
    ArchiveL5Proof,
    ArchiveL5Verifier,
    LegacySourceRecord,
    read_archive_zip,
    read_ledger_csv,
    read_rename_json,
    read_backup_db,
)
from ncm2.library.orm import BookFileRow, BookRow, BookVersionRow
from ncm2.library.tag_recovery_service import TagRecoveryService


# ---------------------------------------------------------------------------
# 夹具
# ---------------------------------------------------------------------------


def _make_db(tmp_path: Path) -> Database:
    db = Database(tmp_path / "r8.db")
    db.create_all()
    return db


def _add_book(s, *, book_id: str, title: str, author: str = "佚名", summary: str = "") -> None:
    s.add(BookRow(
        book_id=book_id, title=title, author=author, sort_title=title,
        sort_author=author, summary=summary, tags="", series="",
        completion="未知", rating=0, confirmed=True, needs_confirm=False,
        source_platform="测试", body_cleaned=False, title_flagged=False,
        author_pending=False, created_at=datetime.now(), updated_at=datetime.now(),
    ))


def _add_file(s, *, book_id: str, file_id: str, original_name: str,
              sha: str = "a" * 64, source_path: str = "") -> None:
    s.add(BookFileRow(
        file_id=file_id, book_id=book_id,
        source_path=source_path or f"/lib/{file_id}.txt",
        sha256=sha, size=2048, original_name=original_name,
        chars=1200, chapter_count=5, last_chapter="第五章",
        created_at=datetime.now(), updated_at=datetime.now(),
    ))


def _add_version(s, *, book_id: str, version_id: str, sha: str,
                 status: str, relation: str) -> None:
    s.add(BookVersionRow(
        version_id=version_id, book_id=book_id,
        source_path=f"/lib/{version_id}.txt", sha256=sha, size=2048,
        status=status, relation=relation,
        created_at=datetime.now(),
    ))


def _seed(db: Database) -> None:
    with db.session() as s:
        _add_book(s, book_id="b1", title="当前版书名", author="文九", summary="原简介。")
        _add_file(s, book_id="b1", file_id="f1", original_name="【瓶邪】当前版书名 - 文九.txt",
                  sha="a" * 64)
        _add_version(s, book_id="b1", version_id="v1", sha="a" * 64,
                      status=orm.VERSION_STATUS_CURRENT, relation=orm.REL_INITIAL)


def _archive_record(**kw) -> LegacySourceRecord:
    defaults = dict(
        source_type=models.SRC_ARCHIVE_ENTRY, record_id="arch-1",
        raw_name="【瓶邪】归档名.txt", sha256="", path="",
        level=models.LEVEL_L4, is_current=True, title="当前版书名",
        author="文九", locator="X.zip", book_ref="b1", archive_id="X.zip",
    )
    defaults.update(kw)
    return LegacySourceRecord(**defaults)


def _make_zip(tmp_path: Path, *, name: str, entry: str,
              body: bytes) -> tuple[Path, str]:
    """构造隔离 ZIP（真实条目 + 真实正文），返回路径与正文流读 SHA256。"""
    zp = tmp_path / name
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr(entry, body)
    return zp, hashlib.sha256(body).hexdigest()


# ---------------------------------------------------------------------------
# 读取器：归档 ZIP
# ---------------------------------------------------------------------------


def test_corrupt_zip_reports_error_not_force_read(tmp_path: Path):
    bad = tmp_path / "broken.zip"
    bad.write_bytes(b"not a zip at all")
    records, errors = read_archive_zip(bad)
    assert records == []
    assert errors and "不可读" in errors[0]


def test_missing_index_reports_error(tmp_path: Path):
    zp = tmp_path / "noindex.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr("正文.txt", "正文")
    records, errors = read_archive_zip(zp)
    assert records == []
    assert any("缺少包内索引" in e for e in errors)


def test_duplicate_entry_detected_not_silently_dedup(tmp_path: Path):
    index = {"books": [{"book_id": "b1", "title": "书", "author": "作",
                        "files": [{"file_id": "f1", "inner_name": "a.txt",
                                   "sha256": "a" * 64, "is_current": True}]}]}
    zp = tmp_path / "dup.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr("_包内索引.json", json.dumps(index, ensure_ascii=False))
        zf.writestr("same.txt", "一")
        zf.writestr("same.txt", "二")  # 重复条目
    records, errors = read_archive_zip(zp)
    assert any("重复条目" in e for e in errors)
    assert len(records) == 1
    assert records[0].record_id == "f1"


def test_archive_index_records_parsed_with_level(tmp_path: Path):
    index = {"books": [{"book_id": "b1", "title": "归档书名", "author": "作",
                        "files": [{"file_id": "f9", "inner_name": "〈标签〉归档名.txt",
                                   "sha256": "f" * 64, "size": 100, "is_current": False}]}]}
    zp = tmp_path / "one.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr("_包内索引.json", json.dumps(index, ensure_ascii=False))
    records, errors = read_archive_zip(zp)
    assert errors == []
    r = records[0]
    assert r.raw_name == "〈标签〉归档名.txt"
    assert r.sha256 == "f" * 64
    assert r.level == models.LEVEL_L4  # 条目来自索引；L5 需流读正文 SHA 核验
    assert r.is_current is False
    assert r.title == "归档书名"


# ---------------------------------------------------------------------------
# 读取器：台账 CSV / 改名 JSON / 备份 SQLite
# ---------------------------------------------------------------------------


def test_ledger_csv_parsed(tmp_path: Path):
    csv_path = tmp_path / "ledger.csv"
    csv_path.write_text(
        "book_id,书名,作者,历史文件名,历史SHA256,归档ZIP,归档包内名\n"
        "b1,书名,作,【旧名】历史名.txt," + "c" * 64 + ",X.zip,旧名.txt\n",
        encoding="utf-8-sig",
    )
    records, errors = read_ledger_csv(csv_path)
    assert errors == []
    r = records[0]
    assert r.raw_name == "【旧名】历史名.txt"
    assert r.sha256 == "c" * 64
    assert r.source_type == models.SRC_ARCHIVE_LEDGER
    assert r.is_current is False  # 历史台账记录属历史来源，不继承默认当前状态
    assert "行2" in r.locator


def test_rename_user_json_old_new_mapping(tmp_path: Path):
    payload = {"report": {"renamed": [{"book_id": "b1", "old": "【旧】书名", "new": "书名"}]}}
    jp = tmp_path / "titles.json"
    jp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    records, errors = read_rename_json(jp, models.SRC_RENAME_USER)
    assert errors == []
    r = records[0]
    assert r.old_title == "【旧】书名"
    assert r.new_title == "书名"
    assert r.is_current is False  # 旧标题属历史信息，不冒充当前版


def test_backup_db_readonly_parsed(tmp_path: Path):
    db_path = tmp_path / "backup.db"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE books (book_id TEXT, title TEXT, author TEXT)")
    conn.execute("CREATE TABLE book_contents (content_id INTEGER, book_id TEXT)")
    conn.execute("CREATE TABLE book_files (file_id TEXT, original_name TEXT, "
                 "sha256 TEXT, source_path TEXT, content_id INTEGER)")
    conn.execute("INSERT INTO books VALUES ('b1', '备份书名', '作')")
    conn.execute("INSERT INTO book_contents VALUES (1, 'b1')")
    conn.execute("INSERT INTO book_files VALUES ('f1', '【备份】原名.txt', '" + "b" * 64 +
                 "', '/lib/f1.txt', 1)")
    conn.commit()
    conn.close()

    records, errors = read_backup_db(db_path)
    assert errors == []
    r = records[0]
    assert r.raw_name == "【备份】原名.txt"
    assert r.sha256 == "b" * 64
    assert r.path == "/lib/f1.txt"
    assert r.source_type == models.SRC_BACKUP_ORIGINAL


# ---------------------------------------------------------------------------
# 服务接入：关联判定、版本隔离、冲突留证
# ---------------------------------------------------------------------------


def _service_with(tmp_path: Path, records: list[LegacySourceRecord]) -> TagRecoveryService:
    db = _make_db(tmp_path)
    _seed(db)
    return TagRecoveryService(db, legacy_records=records)


def _cand(entry, tag: str) -> LegacySourceRecord | None:
    return next((c for c in entry.candidates if c.tag == tag), None)


def _archive_cand(entry, tag: str) -> LegacySourceRecord | None:
    return next((c for c in entry.candidates
                 if c.tag == tag and c.evidence == models.SRC_ARCHIVE_ENTRY), None)


def test_L4_same_sha_not_entered_into_preview(tmp_path: Path):
    # L4 仅证明索引存在对应条目，不等于正文 SHA 已核验；即使索引 SHA 与库内相同，
    # 也必须标待核实，不进入当前版拟恢复简介。
    rec = _archive_record(sha256="a" * 64, raw_name="〈L4专属〉归档条目.txt")
    svc = _service_with(tmp_path, [rec])
    entry = svc.preview_for_book("b1")
    c = _archive_cand(entry, "L4专属")
    assert c is not None
    assert c.match_basis == models.MATCH_FINGERPRINT
    assert c.version == models.TAG_VERSION_UNVERIFIED
    assert "L4专属" not in entry.preview_tags


def _own_db_service(tmp_path: Path, records: list[LegacySourceRecord],
                    *, file_sha: str, file_name: str) -> TagRecoveryService:
    """自建隔离库：b1 挂一个指纹为 ``file_sha`` 的当前版文件，装配外部记录。"""
    db = _make_db(tmp_path)
    with db.session() as s:
        _add_book(s, book_id="b1", title="当前版书名", author="文九", summary="原简介。")
        _add_file(s, book_id="b1", file_id="f1", original_name=file_name, sha=file_sha)
        _add_version(s, book_id="b1", version_id="v1", sha=file_sha,
                     status=orm.VERSION_STATUS_CURRENT, relation=orm.REL_INITIAL)
    return TagRecoveryService(db, legacy_records=records)


def test_L5_level_field_alone_without_proof_not_entered(tmp_path: Path):
    # 仅手工把 level 填成 L5、无核验凭据，不构成可信 L5；即使指纹一致也待核实。
    rec = _archive_record(sha256="a" * 64, level=models.LEVEL_L5,
                          raw_name="〈L5无凭据〉伪造L5.txt")
    svc = _service_with(tmp_path, [rec])
    entry = svc.preview_for_book("b1")
    c = _archive_cand(entry, "L5无凭据")
    assert c is not None
    assert c.version == models.TAG_VERSION_UNVERIFIED
    assert "L5无凭据" not in entry.preview_tags


def test_manual_proof_verified_true_alone_is_not_trusted(tmp_path: Path):
    # 手工直接构造 ArchiveL5Proof(verified=True)，字段看起来全对，但没有核验器
    # 密封 → 服务层不予采信，不进入当前版预览。
    manual = ArchiveL5Proof(
        archive_id="X.zip", entry_ref="arch-1",
        index_sha256="a" * 64, body_sha256="a" * 64, verified=True,
    )
    rec = _archive_record(
        sha256="a" * 64, level=models.LEVEL_L5, raw_name="〈手工伪造〉凭据.txt",
        l5_proof=manual,
    )
    svc = _service_with(tmp_path, [rec])
    entry = svc.preview_for_book("b1")
    c = _archive_cand(entry, "手工伪造")
    assert c is not None
    assert c.version == models.TAG_VERSION_UNVERIFIED
    assert "手工伪造" not in entry.preview_tags


def test_verified_zip_stream_hash_proof_enters_preview(tmp_path: Path):
    # 正向路径：真实隔离 ZIP → 受控核验器实际打开条目、流式读正文、实时回算 SHA，
    # 与索引 SHA 比对通过生成密封凭据；凭据与当前库文件指纹一致 → 进当前版预览。
    body = "〈L5有效〉核验正文".encode("utf-8")
    zp, body_sha = _make_zip(tmp_path, name="good.zip", entry="〈L5有效〉核验.txt", body=body)
    rec = _archive_record(
        record_id="arch-1", raw_name="〈L5有效〉核验.txt", sha256=body_sha,
        level=models.LEVEL_L5, archive_id="good.zip", locator="good.zip:f1",
    )
    proof = ArchiveL5Verifier(zp).verify(rec)
    assert proof is not None  # 核验器真实流读成功
    rec = replace(rec, l5_proof=proof)
    svc = _own_db_service(tmp_path, [rec], file_sha=body_sha, file_name=rec.raw_name)
    entry = svc.preview_for_book("b1")
    c = _archive_cand(entry, "L5有效")
    assert c is not None
    assert c.match_basis == models.MATCH_FINGERPRINT
    assert c.version == models.TAG_VERSION_CURRENT
    assert c.evidence == models.SRC_ARCHIVE_ENTRY
    assert c.source_record_id == "arch-1"
    assert "L5有效" in entry.preview_tags


def test_tampered_body_not_verified(tmp_path: Path):
    # 正文被替换 / 损坏：核验器流算出的正文 SHA 与索引 SHA 不符 → 不出可信凭据。
    body = "原始正文".encode("utf-8")
    zp, body_sha = _make_zip(tmp_path, name="tampered.zip", entry="x.txt", body=body)
    rec = _archive_record(
        raw_name="x.txt", sha256=body_sha, level=models.LEVEL_L5,
        archive_id="tampered.zip", locator="tampered.zip:f1",
    )
    # 篡改 ZIP：把条目正文改成别的内容（重新打包为另一内容）。
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr("x.txt", "被篡改后的另一套正文".encode("utf-8"))
    assert ArchiveL5Verifier(zp).verify(rec) is None


def test_index_body_sha_mismatch_rejected(tmp_path: Path):
    # 索引 SHA 与正文流读 SHA 不一致：核验器比对失败，不产生凭据。
    entry_name = "〈索引不符〉条目.txt"
    body = "索引不符正文".encode("utf-8")
    zp, body_sha = _make_zip(tmp_path, name="mismatch.zip", entry=entry_name, body=body)
    rec = _archive_record(
        raw_name=entry_name, sha256="0" * 64,  # 索引 SHA 故意写错
        level=models.LEVEL_L5, archive_id="mismatch.zip", locator="mismatch.zip:f1",
    )
    assert ArchiveL5Verifier(zp).verify(rec) is None
    svc = _service_with(tmp_path, [rec])
    entry = svc.preview_for_book("b1")
    c = next(c for c in entry.candidates if c.source_record_id == "arch-1")
    assert c.version != models.TAG_VERSION_CURRENT


def test_zip_duplicate_entry_not_unique_rejected(tmp_path: Path):
    # 重复条目无法唯一定位 → 核验器拒绝出凭据。
    body = "重复条目正文".encode("utf-8")
    zp = tmp_path / "dup.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr("x.txt", body)
        zf.writestr("x.txt", body)
    body_sha = hashlib.sha256(body).hexdigest()
    rec = _archive_record(
        raw_name="x.txt", sha256=body_sha, level=models.LEVEL_L5, archive_id="dup.zip",
    )
    assert ArchiveL5Verifier(zp).verify(rec) is None


def test_verifier_missing_entry_rejected(tmp_path: Path):
    # ZIP 内不存在对应条目 → 核验器拒绝出凭据。
    body = "缺失条目正文".encode("utf-8")
    zp, body_sha = _make_zip(tmp_path, name="missing.zip", entry="present.txt", body=body)
    rec = _archive_record(
        raw_name="absent.txt", sha256=body_sha, level=models.LEVEL_L5,
        archive_id="missing.zip",
    )
    assert ArchiveL5Verifier(zp).verify(rec) is None


def test_proof_from_other_archive_rejected(tmp_path: Path):
    # 跨包移植：同一指纹 / 条目，把包 A 的核验凭据挂到包 B 的记录上 → 包身份不一致，拒绝。
    entry_name = "〈跨包〉条目.txt"
    body = "跨包移植正文".encode("utf-8")
    zp_a, body_sha = _make_zip(tmp_path, name="a.zip", entry=entry_name, body=body)
    rec_a = _archive_record(
        record_id="arch-1", raw_name=entry_name, sha256=body_sha,
        level=models.LEVEL_L5, archive_id="a.zip",
    )
    proof = ArchiveL5Verifier(zp_a).verify(rec_a)
    assert proof is not None
    rec_b = _archive_record(
        record_id="arch-1", raw_name=entry_name, sha256=body_sha,
        level=models.LEVEL_L5, archive_id="b.zip", locator="b.zip:f1",
        l5_proof=proof,
    )
    svc = _service_with(tmp_path, [rec_b])
    entry = svc.preview_for_book("b1")
    c = next(c for c in entry.candidates if c.source_record_id == "arch-1")
    assert c.version != models.TAG_VERSION_CURRENT


def test_proof_entry_identity_mismatch_rejected(tmp_path: Path):
    # 核验器产物绑定的条目身份，挂到 record_id 不同的记录上 → 身份不对应，拒绝。
    entry_name = "〈身份〉条目.txt"
    body = "身份不符正文".encode("utf-8")
    zp, body_sha = _make_zip(tmp_path, name="ident.zip", entry=entry_name, body=body)
    rec = _archive_record(
        record_id="arch-1", raw_name=entry_name, sha256=body_sha,
        level=models.LEVEL_L5, archive_id="ident.zip",
    )
    proof = ArchiveL5Verifier(zp).verify(rec)
    assert proof is not None
    rec_other = _archive_record(
        record_id="other-id", raw_name=entry_name, sha256=body_sha,
        level=models.LEVEL_L5, archive_id="ident.zip", l5_proof=proof,
    )
    svc = _service_with(tmp_path, [rec_other])
    entry = svc.preview_for_book("b1")
    c = next(c for c in entry.candidates if c.source_record_id == "other-id")
    assert c.version != models.TAG_VERSION_CURRENT


def test_manual_proof_verified_flag_false_rejected(tmp_path: Path):
    # 手工构造的失败标记凭据（verified=False）→ 不可信，待核实。
    manual = ArchiveL5Proof(
        archive_id="X.zip", entry_ref="arch-1",
        index_sha256="a" * 64, body_sha256="a" * 64, verified=False,
    )
    rec = _archive_record(
        sha256="a" * 64, level=models.LEVEL_L5, raw_name="〈核验失败〉凭据.txt",
        l5_proof=manual,
    )
    svc = _service_with(tmp_path, [rec])
    entry = svc.preview_for_book("b1")
    c = _archive_cand(entry, "核验失败")
    assert c is not None
    assert c.version == models.TAG_VERSION_UNVERIFIED
    assert "核验失败" not in entry.preview_tags


def test_L4_sha_conflict_kept_as_conflict(tmp_path: Path):
    # 双方 SHA 非空但不一致 → 冲突；路径 / 题名不得覆盖；冲突证据保留在本书明细。
    rec = _archive_record(sha256="y" * 64, path="/lib/f1.txt",
                          raw_name="〈冲突〉归档冲突.txt", title="当前版书名")
    svc = _service_with(tmp_path, [rec])
    entry = svc.preview_for_book("b1")
    c = _archive_cand(entry, "冲突")
    assert c is not None
    assert c.match_basis == models.MATCH_CONFLICT
    assert c.version == models.TAG_VERSION_UNVERIFIED
    assert "冲突" not in entry.preview_tags


def test_archive_path_fallback_stays_unverified(tmp_path: Path):
    # 归档条目即使一方缺 SHA、路径完全一致，归档层级未达 L5 也不升当前版。
    rec = _archive_record(sha256="", path="/lib/f1.txt", raw_name="〈降级〉路径一致.txt")
    svc = _service_with(tmp_path, [rec])
    entry = svc.preview_for_book("b1")
    c = _archive_cand(entry, "降级")
    assert c is not None
    assert c.match_basis == models.MATCH_PATH_FALLBACK
    assert c.version == models.TAG_VERSION_UNVERIFIED
    assert "降级" not in entry.preview_tags


def test_multi_source_conflict_kept_separate(tmp_path: Path):
    r1 = _archive_record(record_id="arch-a", sha256="y" * 64,
                          raw_name="〈甲〉冲突来源一.txt")
    r2 = _archive_record(record_id="arch-b", sha256="z" * 64,
                          raw_name="〈乙〉冲突来源二.txt")
    svc = _service_with(tmp_path, [r1, r2])
    entry = svc.preview_for_book("b1")
    basis = {c.source_record_id: c.match_basis for c in entry.candidates
             if c.evidence == models.SRC_ARCHIVE_ENTRY}
    # 两条冲突来源分别留证，不合并、不择一。
    assert basis == {"arch-a": models.MATCH_CONFLICT, "arch-b": models.MATCH_CONFLICT}
    assert all(c.version == models.TAG_VERSION_UNVERIFIED
               for c in entry.candidates if c.evidence == models.SRC_ARCHIVE_ENTRY)


def test_legacy_historical_not_attached_to_current(tmp_path: Path):
    rec = _archive_record(sha256="a" * 64, is_current=False,
                          raw_name="〈旧版〉历史条目.txt")
    svc = _service_with(tmp_path, [rec])
    entry = svc.preview_for_book("b1")
    c = _archive_cand(entry, "旧版")
    assert c is not None
    assert c.version == models.TAG_VERSION_HISTORICAL
    assert "旧版" not in entry.preview_tags


def test_ledger_same_sha_still_historical(tmp_path: Path):
    # 历史台账记录即使历史 SHA 与当前文件相同，历史文件名标签也不挂当前版。
    rec = LegacySourceRecord(
        source_type=models.SRC_ARCHIVE_LEDGER, record_id="led-1",
        raw_name="〈旧名〉历史台账.txt", sha256="a" * 64,
        is_current=False, title="当前版书名", locator="ledger.csv:行2", book_ref="b1",
    )
    svc = _service_with(tmp_path, [rec])
    entry = svc.preview_for_book("b1")
    c = next(c for c in entry.candidates if c.evidence == models.SRC_ARCHIVE_LEDGER)
    assert c.version == models.TAG_VERSION_HISTORICAL
    assert "旧名" not in entry.preview_tags


def test_unmatched_not_assigned_to_book(tmp_path: Path):
    # 未关联记录不挂到每本书详情；进入独立未关联证据分组，不归属任何单本。
    rec = _archive_record(sha256="", path="/lib/other.txt",
                          title="完全不同的书", raw_name="〈无名〉对不上.txt")
    svc = _service_with(tmp_path, [rec])
    entry = svc.preview_for_book("b1")
    assert all(c.match_basis != models.MATCH_UNMATCHED for c in entry.candidates)

    unmatched = svc.legacy_unmatched()
    u = next(c for c in unmatched if c.tag == "无名")
    assert u.match_basis == models.MATCH_UNMATCHED
    assert u.book_id == ""
    assert u.version == models.TAG_VERSION_UNVERIFIED
    assert "无名" not in entry.preview_tags


def test_legacy_record_keeps_locator_and_evidence(tmp_path: Path):
    rec = _archive_record(sha256="y" * 64, raw_name="〈冲突〉定位证据.txt",
                          locator="X.zip:f1")
    svc = _service_with(tmp_path, [rec])
    entry = svc.preview_for_book("b1")
    c = _archive_cand(entry, "冲突")
    assert c is not None
    assert c.source_record_id == "arch-1"
    assert c.source_sha256 == "y" * 64
    assert c.source_level == models.LEVEL_L4
    assert c.source_locator == "X.zip:f1"


def test_service_read_only_no_writeback(tmp_path: Path):
    rec = _archive_record(sha256="a" * 64, raw_name="〈瓶邪〉只读校验.txt")
    svc = _service_with(tmp_path, [rec])
    entry = svc.preview_for_book("b1")
    assert entry.status == models.TAG_PREVIEW_OK

    db = svc._db  # noqa: SLF001 - 只读核验库内未被改写
    with db.session() as s:
        row = s.get(BookRow, "b1")
        assert row.summary == "原简介。"
        assert row.title == "当前版书名"
        assert row.author == "文九"
        assert row.tags == ""
