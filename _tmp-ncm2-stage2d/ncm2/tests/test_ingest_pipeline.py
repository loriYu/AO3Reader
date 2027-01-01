"""D7-IN-1 本地入库流水线端到端隔离测试。

覆盖链路：文件 / 文件夹受理 → 路径守卫校验 → 编码探测回收 → 元数据提取（文件名 +
同名 JSON 配对）→ 正文 / 简介规整 → 完结识别 → 哈希 / 题名作者查重 → 幂等落库
（books + book_files），以及 M6 任务中心 handler 全流程。

隔离临时目录 + 隔离 SQLite；不触正式库、正式资料目录与真实云盘。
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from sqlalchemy import select

from ncm2.config import Ncm2Paths
from ncm2.core.hash_service import HashService
from ncm2.core.path_guard import PathGuard
from ncm2.db.database import Database
from symlink_seam import create_symlink_or_skip  # noqa: E402
from ncm2.library.ingest import (
    STATE_CANDIDATE,
    STATE_DUPLICATE,
    STATE_FAILED,
    STATE_INGESTED,
    STATE_SKIPPED,
    STATE_UNSUPPORTED,
    STATE_UNRELIABLE,
    IngestService,
    build_import_handler,
)
from ncm2.library.orm import BookFileRow, BookRow
from ncm2.library.reader import BookQuery, LibraryReader
from ncm2.security.entry_point import ProtectedOperationEntry
from ncm2.security.issuer import PermitIssuer
from ncm2.security.sec_context import SecurityContext
from ncm2.tasks import TaskRepository, TaskScheduler, TaskStatus
from ncm2.tasks.grant_task_service import GrantTaskError


def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


def _write(paths: Ncm2Paths, rel: str, text: str | bytes, encoding: str = "utf-8") -> Path:
    p = paths.library / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    data = text.encode(encoding) if isinstance(text, str) else text
    p.write_bytes(data)
    return p


def _body(tail: str = "") -> str:
    return "正文段落内容，铺陈情节与人物对话。" * 30 + tail


def _wait(repo: TaskRepository, task_id: str, status: TaskStatus, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if repo.get(task_id).status == status.value:
            return
        time.sleep(0.01)
    raise AssertionError(f"任务 {task_id} 未进入 {status.value}")


@pytest.fixture()
def env(tmp_path: Path):
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    hs = HashService()
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    entry = ProtectedOperationEntry(guard, hs, issuer, ctx, paths.temp, database=db, isolated_test=True)
    svc = IngestService(db, guard, paths, hash_service=hs)
    repo = TaskRepository(db)
    scheduler = TaskScheduler(repo, entry=entry)
    scheduler.register("import-books", build_import_handler(svc, repo))
    yield db, svc, repo, scheduler, paths
    scheduler.stop()
    db.close()


def _count(db: Database, model: type) -> int:
    with db.session() as s:
        return len(s.scalars(select(model)).all())


# ---- 新资料入库 ----

def test_ingest_new_txt_file(env):
    db, svc, _, _, paths = env
    _write(paths, "林晚照-河上月色.txt", _body("全文完"))

    report = svc.import_paths([str(paths.library)])
    assert report.total == 1
    it = report.items[0]
    assert it.state == STATE_INGESTED
    assert it.title == "河上月色"
    assert it.author == "林晚照"
    assert it.completion == "已完结"
    assert it.sha256 and it.size > 0
    assert _count(db, BookRow) == 1
    assert _count(db, BookFileRow) == 1

    hits = LibraryReader(db).search(BookQuery(keyword="河上月色"))
    assert len(hits) == 1
    assert hits[0].author == "林晚照"


def test_ingest_directory_recursive(env):
    db, svc, _, _, paths = env
    _write(paths, "子目录/深层/甲-山中来信.txt", _body("山中来信情节展开。"))
    _write(paths, "乙-北岸笔记.txt", _body("北岸笔记情节展开。"))

    report = svc.import_paths([str(paths.library)])
    assert report.ingested == 2
    assert _count(db, BookRow) == 2


# ---- 编码探测回收 ----

def test_ingest_gbk_encoding_recovered(env):
    db, svc, _, _, paths = env
    _write(paths, "林晚照-河上月色.txt", _body("全文完"), encoding="gb18030")

    report = svc.import_paths([str(paths.library)])
    it = report.items[0]
    assert it.state == STATE_INGESTED
    assert it.encoding == "gb18030"
    assert it.encoding_resolved is True
    assert it.title == "河上月色"
    assert it.author == "林晚照"
    assert _count(db, BookRow) == 1


# ---- 同名 JSON 配对覆盖 ----

def test_ingest_sidecar_json_pairing(env):
    db, svc, _, _, paths = env
    rel_txt = "林晚照-河上月色.txt"
    _write(paths, rel_txt, _body())
    sidecar = {
        "title": "河上月色（修订版）",
        "author": "林晚照",
        "summary": "一段月色下的往事",
        "tags": "古风 言情",
        "series": "山居集",
        "source_platform": "长佩",
        "completion": "已完结",
    }
    (paths.library / "林晚照-河上月色.json").write_text(
        json.dumps(sidecar, ensure_ascii=False), encoding="utf-8"
    )

    report = svc.import_paths([str(paths.library)])
    it = report.items[0]
    assert it.state == STATE_INGESTED
    assert it.title == "河上月色（修订版）"
    assert it.completion == "已完结"

    with db.session() as s:
        row = s.scalars(select(BookRow)).first()
    assert row.summary == "一段月色下的往事"
    assert row.tags == "古风 言情"
    assert row.series == "山居集"
    assert row.source_platform == "长佩"


# ---- 内容哈希重复：幂等跳过，不重复建书 ----

def test_duplicate_same_hash_marked(env):
    db, svc, _, _, paths = env
    content = _body("全文完")
    _write(paths, "甲-第一本.txt", content)
    _write(paths, "副本-另一名.txt", content)

    report = svc.import_paths([str(paths.library)])
    assert report.ingested == 1
    assert report.duplicate == 1
    assert _count(db, BookRow) == 1


# ---- 同名同作者不同内容：候选待确认 ----

def test_candidate_same_title_author_diff_hash(env):
    db, svc, _, _, paths = env
    _write(paths, "沈既明-北岸来信.txt", _body("第一章内容不同甲。" * 30))
    report_a = svc.import_paths([str(paths.library)])
    book_a = report_a.items[0].book_id

    _write(paths, "二稿/沈既明-北岸来信.txt", _body("第二章内容不同乙。" * 30))
    report_b = svc.import_paths([str(paths.library)])
    cand = report_b.items[0]
    assert cand.state == STATE_CANDIDATE
    assert cand.candidate_of == book_a
    assert _count(db, BookRow) == 2

    with db.session() as s:
        row_b = s.get(BookRow, cand.book_id)
    assert row_b.needs_confirm is True
    assert row_b.title_flagged is True


# ---- 路径级幂等：重复导入同一文件 ----

def test_path_level_idempotent_reimport(env):
    db, svc, _, _, paths = env
    p = _write(paths, "顾清让-青峦旧闻.txt", _body("全文完"))

    first = svc.import_paths([str(p)])
    assert first.ingested == 1
    second = svc.import_paths([str(p)])
    assert second.skipped == 1
    assert _count(db, BookRow) == 1


# ---- 单条失败不阻断其余条目 ----

def test_failure_does_not_block_others(env):
    db, svc, _, _, paths = env
    (paths.library / "空文件.txt").write_bytes(b"")
    _write(paths, "正常-一本.txt", _body())

    report = svc.import_paths([str(paths.library)])
    assert report.failed == 1
    assert report.ingested == 1
    failed = report.by_state(STATE_FAILED)[0]
    assert "空" in failed.reason or "解码" in failed.reason
    assert _count(db, BookRow) == 1


# ---- 压缩包 / 不支持类型：留痕 unsupported，不受理 ----

def test_unsupported_archive_and_other(env):
    db, svc, _, _, paths = env
    # 伪 ZIP：非有效归档，IN-2 受理后按损坏失败留痕，不落库。
    (paths.library / "打包.zip").write_bytes(b"PK\x03\x04-fake")
    (paths.library / "读物.epub").write_bytes(b"fake-epub")
    _write(paths, "正常-一本.txt", _body())

    report = svc.import_paths([str(paths.library)])
    assert report.unsupported == 1  # epub 暂不受理
    assert report.failed == 1       # 损坏 ZIP 失败留痕
    assert report.ingested == 1
    assert _count(db, BookRow) == 1


# ---- 路径越界拒绝：根外路径不入库 ----

def test_path_guard_rejects_outside_root(env, tmp_path: Path):
    db, svc, _, _, paths = env
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "外来.txt").write_bytes(_body().encode("utf-8"))

    report = svc.import_paths([str(outside)])
    assert report.ingested == 0
    assert _count(db, BookRow) == 0
    assert all(it.state in (STATE_UNSUPPORTED, STATE_FAILED) for it in report.items)


# ---- M6 任务中心 handler 端到端 ----

def test_import_handler_end_to_end(env):
    db, svc, repo, scheduler, paths = env
    p1 = _write(paths, "陆则安-霜下松声.txt", _body("全文完"))
    p2 = _write(paths, "谢知秋-云栖小集.txt", _body())

    task = scheduler.submit(
        task_type="import-books", name="批量本地入库",
        params={"paths": [str(p1), str(p2)]},
    )
    scheduler.start()
    _wait(repo, task.task_id, TaskStatus.SUCCEEDED)

    result = repo.result(task.task_id)
    assert result.outcome == "success"
    assert "入库 2" in result.summary
    detail = json.loads(result.detail_json)
    assert detail["counts"]["ingested"] == 2
    assert len(detail["results"]) == 2
    assert _count(db, BookRow) == 2


# =====================================================================
# D7-IN-1 定向整改：R1 路径安全（软链逃逸 / 来源根收窄）
# =====================================================================

# 低可读 / 含控制字符的不可信字节（latin-1 兜底可读性不达门槛）。
_LOW_READABLE_BYTES = bytes(range(1, 32)) + bytes([0x80, 0x90, 0xA5, 0xB7, 0xC8, 0xD9])


def test_normal_txt_inside_root_imported(env):
    """根内普通 TXT 正常导入（R1 基线对照）。"""
    db, svc, _, _, paths = env
    _write(paths, "林晚照-河上月色.txt", _body("全文完"))
    report = svc.import_paths([str(paths.library)])
    assert report.ingested == 1
    assert _count(db, BookRow) == 1
    assert _count(db, BookFileRow) == 1


def test_symlink_file_to_outside_root_rejected(env, tmp_path: Path):
    """根内软链文件指向根外 TXT：拒绝读取，不留任何记录。"""
    db, svc, _, _, paths = env
    outside = tmp_path / "outside"
    outside.mkdir(exist_ok=True)
    (outside / "外来.txt").write_bytes(_body().encode("utf-8"))

    link = paths.library / "指向外部.txt"
    create_symlink_or_skip(link, outside / "外来.txt")

    report = svc.import_paths([str(paths.library)])
    assert report.ingested == 0
    assert _count(db, BookRow) == 0
    assert _count(db, BookFileRow) == 0
    rejected = [it for it in report.items if "符号链接" in it.reason]
    assert rejected, "软链文件应被拒绝并留痕"


def test_symlink_dir_to_outside_not_recursed(env, tmp_path: Path):
    """根内软链目录指向根外目录：不得递归读取外部文件。"""
    db, svc, _, _, paths = env
    outside = tmp_path / "outside"
    outside.mkdir(exist_ok=True)
    (outside / "外部章节.txt").write_bytes(_body().encode("utf-8"))

    linkdir = paths.library / "外链目录"
    create_symlink_or_skip(linkdir, outside, target_is_directory=True)

    report = svc.import_paths([str(paths.library)])
    assert report.ingested == 0
    assert _count(db, BookRow) == 0
    # 外部目录内文件未被枚举进入受理清单。
    assert all("外部章节" not in it.source_path for it in report.items)


def test_nested_legal_files_still_imported(env):
    """多层目录中的合法文件仍能正常导入。"""
    db, svc, _, _, paths = env
    _write(paths, "一层/二层/三层/甲-深山来信.txt", _body("全文完"))
    _write(paths, "一层/乙-北岸笔记.txt", _body())
    report = svc.import_paths([str(paths.library)])
    assert report.ingested == 2
    assert _count(db, BookRow) == 2


def test_archive_and_temp_dirs_not_accepted_as_source(env):
    """守卫根虽含 archive/temp，但入库来源根收窄到 Library。"""
    db, svc, _, _, paths = env
    (paths.archive / "归档外来.txt").write_bytes(_body().encode("utf-8"))
    (paths.temp / "临时外来.txt").write_bytes(_body().encode("utf-8"))
    report = svc.import_paths([str(paths.archive), str(paths.temp)])
    assert report.ingested == 0
    assert _count(db, BookRow) == 0


# =====================================================================
# R2 编码可信度：低可信不得正常入库
# =====================================================================

def test_utf8_text_reliable(env):
    db, svc, _, _, paths = env
    _write(paths, "甲-utf8.txt", _body("全文完"), encoding="utf-8")
    report = svc.import_paths([str(paths.library)])
    it = report.items[0]
    assert it.state == STATE_INGESTED
    assert it.encoding_reliable is True


def test_gb18030_text_reliable(env):
    db, svc, _, _, paths = env
    _write(paths, "甲-gb.txt", _body("全文完"), encoding="gb18030")
    report = svc.import_paths([str(paths.library)])
    it = report.items[0]
    assert it.state == STATE_INGESTED
    assert it.encoding == "gb18030"
    assert it.encoding_reliable is True


def test_utf16_bom_reliable(env):
    db, svc, _, _, paths = env
    (paths.library / "甲-utf16.txt").write_bytes(_body("全文完").encode("utf-16"))
    report = svc.import_paths([str(paths.library)])
    it = report.items[0]
    assert it.state == STATE_INGESTED
    assert it.encoding == "utf-16"
    assert it.encoding_reliable is True


def test_low_readable_bytes_marked_unreliable(env):
    """低可读 / latin-1 兜底不达门槛：记待复核，不落正常入库记录。"""
    db, svc, _, _, paths = env
    _write(paths, "乱码-样本.txt", _LOW_READABLE_BYTES)
    report = svc.import_paths([str(paths.library)])
    it = report.items[0]
    assert it.state == STATE_UNRELIABLE
    assert it.encoding_reliable is False
    assert it.needs_confirm is True
    assert it.sha256 and it.size > 0 and it.reason
    # 低可信不得生成 books / book_files 记录。
    assert _count(db, BookRow) == 0
    assert _count(db, BookFileRow) == 0


# ---- R2 补修：UTF-8 快捷分支同样过可信度门槛 ----

def test_utf8_bom_normal_reliable(env):
    """正常带 BOM 的 UTF-8 正文仍可信入库。"""
    db, svc, _, _, paths = env
    data = b"\xef\xbb\xbf" + _body("全文完").encode("utf-8")
    (paths.library / "甲-bom正常.txt").write_bytes(data)
    report = svc.import_paths([str(paths.library)])
    it = report.items[0]
    assert it.state == STATE_INGESTED
    assert it.encoding == "utf-8-sig"
    assert it.encoding_reliable is True
    assert _count(db, BookRow) == 1


def test_utf8_with_nul_marked_unreliable(env):
    """合法 UTF-8（严格解码成功）含大量 NUL：不得绕过可信度判断正常入库。"""
    db, svc, _, _, paths = env
    # NUL 是合法 ASCII UTF-8 字节，严格解码成功；样本非 UTF-8 解码失败乱码。
    data = _body().encode("utf-8") + b"\x00" * 200
    (paths.library / "甲-含NUL.txt").write_bytes(data)
    report = svc.import_paths([str(paths.library)])
    it = report.items[0]
    assert it.state == STATE_UNRELIABLE
    assert it.encoding == "utf-8"
    assert it.encoding_reliable is False
    assert it.needs_confirm is True
    # 保留身份指纹与原因；不生成 books / book_files。
    assert it.sha256 and it.size > 0 and it.reason
    assert _count(db, BookRow) == 0
    assert _count(db, BookFileRow) == 0


def test_utf8_bom_with_control_chars_marked_unreliable(env):
    """带 BOM 但含异常控制字符的合法 UTF-8：不得绕过可信度判断。"""
    db, svc, _, _, paths = env
    data = b"\xef\xbb\xbf" + bytes(range(1, 32)) * 6
    (paths.library / "乙-bom控制字符.txt").write_bytes(data)
    report = svc.import_paths([str(paths.library)])
    it = report.items[0]
    assert it.state == STATE_UNRELIABLE
    assert it.encoding == "utf-8-sig"
    assert it.encoding_reliable is False
    assert it.needs_confirm is True
    assert it.sha256 and it.size > 0
    assert _count(db, BookRow) == 0
    assert _count(db, BookFileRow) == 0


# ---- S3-R1 A：编码双门槛收口（源自带替换符不误杀）----

def test_utf8_with_few_own_fffd_still_reliable(env):
    """正常中文 + 极少量源文件自带 U+FFFD（占比 ≤0.5%）：不得一票否决，应入库。"""
    db, svc, _, _, paths = env
    body = _body("全文完") + "�"
    (paths.library / "甲-自带少量丢字.txt").write_bytes(body.encode("utf-8"))
    report = svc.import_paths([str(paths.library)])
    it = report.items[0]
    assert it.state == STATE_INGESTED
    assert it.encoding_reliable is True
    assert _count(db, BookRow) == 1
    assert _count(db, BookFileRow) == 1


def test_utf16_with_few_fffd_still_reliable(env):
    """UTF-16 文件自带少量 U+FFFD：仍通过可信度判断并入库。"""
    db, svc, _, _, paths = env
    (paths.library / "甲-utf16自带丢字.txt").write_bytes((_body("全文完") + "�").encode("utf-16"))
    report = svc.import_paths([str(paths.library)])
    it = report.items[0]
    assert it.state == STATE_INGESTED
    assert it.encoding == "utf-16"
    assert it.encoding_reliable is True
    assert _count(db, BookRow) == 1


def test_gb18030_with_few_fffd_still_reliable(env):
    """GB18030 文件自带少量 U+FFFD：仍通过可信度判断并入库。"""
    db, svc, _, _, paths = env
    (paths.library / "甲-gb自带丢字.txt").write_bytes((_body("全文完") + "�").encode("gb18030"))
    report = svc.import_paths([str(paths.library)])
    it = report.items[0]
    assert it.state == STATE_INGESTED
    assert it.encoding == "gb18030"
    assert it.encoding_reliable is True
    assert _count(db, BookRow) == 1


def test_utf8_dense_fffd_marked_unreliable(env):
    """替换符密集（占比超阈值，可读率达标）：仍判不可信，待人工复核，不得自动入库。"""
    db, svc, _, _, paths = env
    body = "正文段落内容，铺陈情节与人物对话。" * 20 + "�" * 40
    (paths.library / "乙-替换符密集.txt").write_bytes(body.encode("utf-8"))
    report = svc.import_paths([str(paths.library)])
    it = report.items[0]
    assert it.state == STATE_UNRELIABLE
    assert it.encoding_reliable is False
    assert it.needs_confirm is True
    assert "替换符" in it.reason
    assert _count(db, BookRow) == 0
    assert _count(db, BookFileRow) == 0


def test_decode_bytes_fffd_counted_from_decoded_text():
    """替换数以解码文本为准：UTF-16 / GB18030 少量自带 � 仍可信；密集则待复核。"""
    from ncm2.library.ingest.encoding import decode_bytes

    body = "正文段落内容，铺陈情节与人物对话。" * 20

    # UTF-16：源文件自带少量 U+FFFD，往返后仍可信，不得误判为解码产生。
    u16 = decode_bytes((body + "�").encode("utf-16"))
    assert u16.encoding == "utf-16"
    assert u16.text.count("�") == 1
    assert u16.reliable is True
    assert u16.unreliable_reason == ""

    # GB18030：源文件自带少量 U+FFFD，往返后仍可信。
    gb = decode_bytes((body + "�").encode("gb18030"))
    assert gb.encoding == "gb18030"
    assert gb.text.count("�") == 1
    assert gb.reliable is True
    assert gb.unreliable_reason == ""

    # UTF-8 密集替换符：占比超阈值，待复核。
    dense = decode_bytes((body + "�" * 40).encode("utf-8"))
    assert dense.reliable is False
    assert "替换符" in dense.unreliable_reason

    # GB18030 密集替换符：同样待复核。
    dense_gb = decode_bytes((body + "�" * 40).encode("gb18030"))
    assert dense_gb.reliable is False
    assert "替换符" in dense_gb.unreliable_reason


def test_decode_bytes_byte_sequence_without_fffd_not_misjudged():
    """原始字节含相似序列、但解码文本没有 U+FFFD：不得据字节序列误判。"""
    from ncm2.library.ingest.encoding import decode_bytes

    # UTF-8 严格解码失败后落 latin-1 兜底：EF BF BD 解为普通拉丁字符，文本不含 �。
    data = b"abc\xff\xef\xbf\xbd"
    res = decode_bytes(data)
    assert res.encoding == "latin-1"
    assert res.text.count("�") == 0
    # 不因为字节里出现相似序列就计入替换符或抛替换符相关原因。
    assert "替换符" not in res.unreliable_reason


# =====================================================================
# R3 _persist 中途异常：事务回滚不留半成品
# =====================================================================

def test_persist_midway_failure_rolls_back(env, monkeypatch):
    from ncm2.library.ingest import service as ingest_service

    db, svc, _, _, paths = env
    # 基线：一个文件先正常入库。
    _write(paths, "甲-先成.txt", _body("全文完"))
    svc.import_paths([str(paths.library)])
    base_books = _count(db, BookRow)
    base_files = _count(db, BookFileRow)

    # 注入：BookRow 已 add、BookFileRow 构造时抛错，模拟同一事务中途失败。
    _write(paths, "乙-中途失败.txt", _body())
    orig_file_row = ingest_service.BookFileRow

    def _boom(**kwargs):
        raise RuntimeError("注入：file 行写入中途失败")

    monkeypatch.setattr(ingest_service, "BookFileRow", _boom)
    r1 = svc.import_paths([str(paths.library)])

    # 回滚后两表均无半成品。
    assert _count(db, BookRow) == base_books
    assert _count(db, BookFileRow) == base_files
    assert any(it.state == STATE_FAILED for it in r1.items)

    # 恢复注入后，同批后续文件仍可正常处理。
    monkeypatch.undo()
    _write(paths, "丙-恢复后.txt", _body())
    r2 = svc.import_paths([str(paths.library)])
    assert r2.ingested >= 1
    assert _count(db, BookRow) == base_books + 1


# =====================================================================
# R4 跨路径重复文件：补登新来源，不重复建书
# =====================================================================

def test_duplicate_registers_new_source_path(env):
    db, svc, _, _, paths = env
    content = _body("全文完")
    _write(paths, "甲-正本.txt", content)
    _write(paths, "副本目录/乙-副本.txt", content)

    report = svc.import_paths([str(paths.library)])
    assert report.ingested == 1
    assert report.duplicate == 1
    # 不重复建书，但两条来源路径都登记到 book_files。
    assert _count(db, BookRow) == 1
    assert _count(db, BookFileRow) == 2
    with db.session() as s:
        rows = s.scalars(select(BookFileRow)).all()
        source_paths = {r.source_path for r in rows}
    assert len(source_paths) == 2


# =====================================================================
# R5 完结 / 清洗状态口径防误导
# =====================================================================

def test_keyword_completion_inferred_and_needs_confirm(env):
    """关键词推断的完结状态须待人工复核；规整不标记为完整精洗。"""
    db, svc, _, _, paths = env
    _write(paths, "甲-推断完结.txt", _body("全文完"))
    report = svc.import_paths([str(paths.library)])
    it = report.items[0]
    assert it.completion == "已完结"
    assert it.completion_inferred is True
    assert it.needs_confirm is True
    with db.session() as s:
        row = s.scalars(select(BookRow)).first()
    assert row.needs_confirm is True
    # 本轮仅排版规整，未做广告 / 水印精洗，不得标记 body_cleaned 完成。
    assert row.body_cleaned is False


def test_sidecar_completion_not_inferred(env):
    """sidecar 显式给定完结，不属于关键词推断。"""
    db, svc, _, _, paths = env
    _write(paths, "甲-带JSON.txt", _body())
    (paths.library / "甲-带JSON.json").write_text(
        json.dumps({"title": "甲-带JSON", "author": "林晚照", "completion": "已完结"},
                   ensure_ascii=False),
        encoding="utf-8",
    )
    report = svc.import_paths([str(paths.library)])
    it = report.items[0]
    assert it.completion == "已完结"
    assert it.completion_inferred is False


# =====================================================================
# R6 生产可信链：grant_tasks 注入下 fail-closed，不回退无授权直跑
# =====================================================================

def test_handler_failclosed_when_grant_tasks_present(env):
    """生产形态注入 grant_tasks：缺可信绑定即拒绝执行，不落库。"""
    db, svc, repo, _, paths = env
    _write(paths, "甲-一本.txt", _body())
    handler = build_import_handler(svc, repo, grant_tasks=object())

    task = repo.create(
        task_type="import-books", name="批量本地入库",
        params={"paths": [str(paths.library / "甲-一本.txt")]},
    )
    with pytest.raises(GrantTaskError):
        handler(task, None)
    # 拒绝执行后不得产生入库记录。
    assert _count(db, BookRow) == 0
    assert _count(db, BookFileRow) == 0
