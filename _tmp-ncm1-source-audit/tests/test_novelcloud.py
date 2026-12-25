"""自动化测试：安全层、解析、命名、解压、密码等待与恢复、端到端流水线。"""
from __future__ import annotations

import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.core.safety import Safety, SafetyError  # noqa: E402
from novelcloud.core.util import sha256_file  # noqa: E402
from novelcloud.modules import naming  # noqa: E402
from novelcloud.modules.parsers import parse_novel  # noqa: E402
from novelcloud.modules.rules import RuleStore, check_pattern  # noqa: E402

TXT_HEAD = """书名：测试之书
作者：测试作者

第一章 开端
正文第一段内容，用来测试章节识别。

第二章 发展
正文第二段内容。

第三章 结束
正文第三段内容。
"""


@pytest.fixture()
def ctx(tmp_path):
    cfg = Config(
        {"data_root": str(tmp_path / "data"), "min_free_gb": 0.2, "size_stable_seconds": 1,
         "confirm_before_library": False},
        path=tmp_path / "config.json",
    )
    cfg.save()
    context = AppContext(cfg)
    context.vault.initialize("test-master-pass")
    context.start_services()
    yield context
    context.shutdown()


def wait_for(ctx: AppContext, task_id: str, statuses: set[str], timeout: float = 90) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        info = ctx.task_center.get_task(task_id)
        if info and info["status"] in statuses:
            return info
        time.sleep(0.3)
    info = ctx.task_center.get_task(task_id)
    raise AssertionError(f"任务未在 {timeout}s 内到达 {statuses}，实际：{info}")


def make_epub(path: Path, title: str = "电子书测试", author: str = "著者甲") -> Path:
    container = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""
    opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="2.0">
 <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
   <dc:title>{title}</dc:title><dc:creator>{author}</dc:creator><dc:description>简介内容</dc:description>
 </metadata>
 <manifest>
   <item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/>
   <item id="c2" href="c2.xhtml" media-type="application/xhtml+xml"/>
 </manifest>
 <spine><itemref idref="c1"/><itemref idref="c2"/></spine>
</package>"""
    c1 = "<html><body><h1>第一章</h1><p>" + "正文内容。" * 30 + "</p></body></html>"
    c2 = "<html><body><h1>第二章</h1><p>" + "更多内容。" * 30 + "</p></body></html>"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr("META-INF/container.xml", container)
        zf.writestr("OEBPS/content.opf", opf)
        zf.writestr("OEBPS/c1.xhtml", c1)
        zf.writestr("OEBPS/c2.xhtml", c2)
    return path


# ---------- 解析 ----------
def test_txt_gbk_and_chapters(tmp_path):
    path = tmp_path / "gbk小说.txt"
    path.write_bytes(TXT_HEAD.encode("gb18030"))
    result = parse_novel(path)
    assert result.ok
    assert result.encoding in ("gb18030", "gbk")
    assert result.chapter_count == 3
    assert result.first_chapter.startswith("第一章")
    assert result.last_chapter.startswith("第三章")
    assert result.meta_title == "测试之书"
    assert result.meta_author == "测试作者"


def test_epub_metadata(tmp_path):
    path = make_epub(tmp_path / "book.epub")
    result = parse_novel(path)
    assert result.ok
    assert result.meta_title == "电子书测试"
    assert result.meta_author == "著者甲"
    assert result.chapter_count == 2
    assert "正文内容" in result.text


# ---------- 命名 ----------
def test_naming_rules():
    assert naming.build_name("三体", "刘慈欣", [], "main", "txt") == "三体 - 刘慈欣.txt"
    assert naming.build_name("三体", "刘慈欣", ["精校版"], "main", "txt") == "三体 - 刘慈欣.txt"  # 版本/形态标注不进文件名
    assert naming.build_name("三体", "", [], "main", "txt") == "三体.txt"
    assert naming.build_name("三体", "刘慈欣", [], "extra", "txt") == "三体 - 刘慈欣.txt"  # 番外不再加后缀
    assert "/" not in naming.build_name("A/B", "C", [], "main", "txt")


# ---------- 正则 ----------
def test_regex_guard():
    ok, _ = check_pattern(r"(a+)+$")
    assert not ok
    ok, _ = check_pattern(r"第一章")
    assert ok
    store = RuleStore(Path("rules-test.json"))
    assert store.apply("abc www.test.com", "filename").strip() != "abc www.test.com"


# ---------- 安全层 ----------
def test_safety_no_overwrite_and_pending_delete(tmp_path):
    cfg = Config({"data_root": str(tmp_path / "data"), "min_free_gb": 0.2})
    cfg.ensure_dirs()
    safety = Safety(cfg)
    src = tmp_path / "a.txt"
    src.write_text("hello", encoding="utf-8")
    dst_dir = cfg.dir("processed")
    dst = safety.move(src, dst_dir / "a.txt", reason="测试")
    src2 = tmp_path / "b.txt"
    src2.write_text("world", encoding="utf-8")
    dst2 = safety.move(src2, dst_dir / "a.txt", reason="测试不覆盖")
    assert dst2.name != "a.txt"

    pending = safety.to_pending_delete(dst, reason="测试待删除")
    # 登记哈希后可以删除
    assert safety.delete_pending(pending, reason="用户确认") is True
    # 未登记的文件拒绝删除
    fake = cfg.dir("pending_delete") / "fake.txt"
    fake.write_text("x", encoding="utf-8")
    with pytest.raises(SafetyError):
        safety.delete_pending(fake, reason="试图删除未登记文件")


# ---------- 解压 ----------
def test_nested_zip_extract(tmp_path):
    inner = tmp_path / "inner.zip"
    with zipfile.ZipFile(inner, "w") as zf:
        zf.writestr("深层小说 - 作者甲.txt", TXT_HEAD)
    outer = tmp_path / "outer.zip"
    with zipfile.ZipFile(outer, "w") as zf:
        zf.write(inner, arcname="lvl1/inner.zip")
    dest = tmp_path / "out"
    cfg = Config({"data_root": str(tmp_path / "data"), "min_free_gb": 0.2})
    from novelcloud.modules.archive import ArchiveExtractor

    extractor = ArchiveExtractor(cfg)
    outcome = extractor.extract(outer, dest, [])
    names = [p.name for p in outcome.novels]
    assert "深层小说 - 作者甲.txt" in names
    assert outcome.max_level >= 1


# ---------- 端到端 ----------
def test_pipeline_import_novel(ctx, tmp_path):
    src = tmp_path / "测试之书 - 测试作者.txt"
    src.write_text(TXT_HEAD, encoding="utf-8")
    task_id = ctx.importer.enqueue(src)
    assert task_id
    info = wait_for(ctx, task_id, {"success", "failed"})
    assert info["status"] == "success", info

    books = ctx.library.list_books()
    assert any(b["title"] == "测试之书" and b["author"] == "测试作者" for b in books)
    # 原件已进入已处理目录
    assert not src.exists()
    assert (ctx.config.dir("processed") / src.name).exists()
    # 本地文件与数据库关联正确
    detail = ctx.library.book_detail(next(b["book_id"] for b in books if b["title"] == "测试之书"))
    assert detail["contents"][0]["files"][0]["locations"][0]["kind"] == "local"


def test_pipeline_archive_with_name_rule(ctx, tmp_path):
    """本包专用正则需要覆盖通用文件名解析，而且只影响这个任务。"""
    novel = tmp_path / "[完结]测试作者@正则书名.txt"
    novel.write_text(TXT_HEAD, encoding="utf-8")
    archive = tmp_path / "怪名字合集.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.write(novel, arcname=novel.name)

    rule = {
        "mode": "capture",
        "pattern": r"^\[(?P<status>完结)\](?P<author>[^@]+)@(?P<title>.+)$",
    }
    task_id = ctx.importer.enqueue(archive, source_kind="archive", name_rule=rule)
    info = wait_for(ctx, task_id, {"success", "failed"})
    assert info["status"] == "success", info
    books = ctx.library.list_books()
    assert any(b["title"] == "正则书名" and b["author"] == "测试作者" for b in books)
    assert not any(b["title"] == "测试之书" for b in books)


def test_reidentify_with_package_rule_and_source_ref(ctx, tmp_path):
    """导入后待确认的书，能按 source_ref 找到同一个包，再用本包正则重识别。"""
    novel = tmp_path / "[完结]测试作者@正则书名.txt"
    novel.write_text(TXT_HEAD, encoding="utf-8")
    archive = tmp_path / "怪名字合集.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.write(novel, arcname=novel.name)
    task_id = ctx.importer.enqueue(archive, source_kind="archive")
    wait_for(ctx, task_id, {"success", "failed"})
    book = next(b for b in ctx.library.list_books() if b["title"] == "测试作者@正则书名")
    ctx.library.flag_confirm(book["book_id"], "测试本包正则")
    pending = next(b for b in ctx.library.pending_books() if b["book_id"] == book["book_id"])
    assert pending["source_ref"].endswith("怪名字合集.zip")
    assert pending["original_names"]

    rule = {
        "mode": "capture",
        "pattern": r"^\[(?P<status>完结)\](?P<author>[^@]+)@(?P<title>.+)$",
    }
    row = ctx.library.reidentify(book["book_id"], name_rule=rule)
    assert row and row["title_new"] == "正则书名" and row["author_new"] == "测试作者"
    ctx.library.reidentify(book["book_id"], apply=True, name_rule=rule)
    assert ctx.library.book_detail(book["book_id"])["title"] == "正则书名"


def test_pipeline_archive_to_pending_delete(ctx, tmp_path):
    novel = tmp_path / "测试之书 - 测试作者.txt"
    novel.write_text(TXT_HEAD, encoding="utf-8")
    archive = tmp_path / "合集.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.write(novel, arcname=novel.name)

    task_id = ctx.importer.enqueue(archive, source_kind="archive")
    info = wait_for(ctx, task_id, {"success", "failed"})
    assert info["status"] == "success", info
    assert info["payload"]["summary"]["archive_pending_delete"]

    items = ctx.safety.pending_delete_items()
    assert any(item["rel"].endswith("合集.zip") for item in items)
    # 手动确认后才能真正删除
    target = next(item["path"] for item in items if item["rel"].endswith("合集.zip"))
    assert ctx.safety.delete_pending(target, reason="测试确认删除") is True


@pytest.mark.skipif(not shutil.which("7z"), reason="需要 7-Zip 生成并解压加密压缩包")
def test_password_waiting_and_resume(ctx, tmp_path):
    novel = tmp_path / "测试之书 - 测试作者.txt"
    novel.write_text(TXT_HEAD, encoding="utf-8")
    archive = tmp_path / "加密.zip"
    seven = shutil.which("7z")
    subprocess.run([seven, "a", "-tzip", "-psecret-xyz", "-mem=AES256", str(archive), str(novel)],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    task_id = ctx.importer.enqueue(archive, source_kind="archive")
    info = wait_for(ctx, task_id, {"waiting_password", "failed", "success"}, timeout=60)
    assert info["status"] == "waiting_password", info

    assert ctx.task_center.resume(task_id, {"temp_passwords": ["secret-xyz"]})
    info = wait_for(ctx, task_id, {"success", "failed"}, timeout=90)
    assert info["status"] == "success", info
    assert any(b["title"] == "测试之书" for b in ctx.library.list_books())


def test_recover_running_tasks(ctx):
    from novelcloud.constants import TaskStatus
    from novelcloud.db.models import TaskRecord

    with ctx.db.session() as s:
        row = TaskRecord(type="import", status=TaskStatus.RUNNING, payload="{}")
        s.add(row)
        s.flush()
        task_id = row.task_id
    count = ctx.task_center.recover_interrupted()
    assert count >= 1
    info = ctx.task_center.get_task(task_id)
    assert info["status"] == TaskStatus.PENDING


def test_export_list(ctx, tmp_path):
    out = tmp_path / "清单.csv"
    ok, message = ctx.library.export_list(out, "csv")
    assert ok, message
    assert out.exists()
