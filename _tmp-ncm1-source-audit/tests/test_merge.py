"""多卷 / 番外合并的自动化测试。"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.constants import ContentKind, LocationKind, TaskStatus  # noqa: E402
from novelcloud.core.util import sha256_file  # noqa: E402
from novelcloud.db.models import BookContent, BookFile, FileLocation  # noqa: E402
from novelcloud.modules.identify import Identity  # noqa: E402
from novelcloud.modules.merge import volume_number  # noqa: E402
from novelcloud.modules.merger import merge_parts  # noqa: E402
from novelcloud.modules.parsers.txt import parse_txt  # noqa: E402

CH1 = "第一章 开端\n\nAAA1 第一卷的正文内容，用来确认顺序不会被写反。\n"
CH2 = "第一章 承接\n\nAAA2 第二卷的正文内容，比第一卷稍长一些，用于校验合并完整性。\n第二章 继续\n\nAAA2 第二卷还有第二段。\n"
CH3 = "第一章 收束\n\nAAA3 第三卷的正文内容，也就是全书最后一部分。\n"


@pytest.fixture()
def ctx(tmp_path):
    cfg = Config(
        {"data_root": str(tmp_path / "data"), "min_free_gb": 0.1, "size_stable_seconds": 1},
        path=tmp_path / "config.json",
    )
    cfg.save()
    context = AppContext(cfg)
    context.vault.initialize("test-master-pass")
    context.start_services()
    yield context
    context.shutdown()


def wait_for(ctx: AppContext, task_id: str, statuses: set[str], timeout: float = 60) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        info = ctx.task_center.get_task(task_id)
        if info and info["status"] in statuses:
            return info
        time.sleep(0.2)
    raise AssertionError(f"任务未在 {timeout}s 内到达 {statuses}，实际：{ctx.task_center.get_task(task_id)}")


def add_volume(ctx: AppContext, book_id: str, label: str, text: str, seq: int,
               kind: str = ContentKind.MAIN, suffix: str = ".txt") -> str:
    path = ctx.config.dir("library") / f"{label}{suffix}"
    path.write_text(text, encoding="utf-8")
    content_id = ctx.library.ensure_content(book_id, kind=kind, title=label, seq=seq)
    parse = parse_txt(path)
    ident = Identity(kind=kind, volume_label=label, volume_index=seq + 1)
    file_id = ctx.library.add_file(content_id, parse, ident, path, current_name=path.name,
                                   original_name=path.name)
    size = path.stat().st_size
    digest = sha256_file(path)
    ctx.library.set_file_sha(file_id, digest, size)
    ctx.library.add_location(file_id, LocationKind.LOCAL, str(path), state="verified",
                             size=size, sha256=digest)
    return content_id


def add_unreadable(ctx: AppContext, book_id: str, label: str, suffix: str, seq: int) -> str:
    """登记一个“有记录但读不出正文”的格式（如 PDF）。"""
    path = ctx.config.dir("library") / f"{label}{suffix}"
    path.write_bytes(b"%PDF-1.4 fake")
    with ctx.db.session() as s:
        content = BookContent(book_id=book_id, kind=ContentKind.MAIN, seq=seq, title=label)
        s.add(content)
        s.flush()
        row = BookFile(content_id=content.content_id, format=suffix.lstrip("."), is_current=True,
                       current_name=path.name, original_name=path.name)
        s.add(row)
        s.flush()
        s.add(FileLocation(file_id=row.file_id, kind=LocationKind.LOCAL, path=str(path), state="verified"))
        return content.content_id


# ---------- 排序 ----------
def test_volume_number():
    assert volume_number("第1卷 开端") == 1
    assert volume_number("第三部 收束") == 3
    assert volume_number("卷 12 终章") == 12
    assert volume_number("正文") == 0


def test_merge_parts_keeps_order_and_separator():
    parts = [{"title": "第2卷", "text": "B", "order": 2}, {"title": "第1卷", "text": "A", "order": 1}]
    text = merge_parts(parts)
    assert text.index("第1卷") < text.index("第2卷")
    assert "=" * 30 in text


# ---------- 候选与端到端 ----------
def test_candidates_mark_unreadable_format(ctx):
    book_id = ctx.library.create_book("测试候选", "作者甲")
    add_volume(ctx, book_id, "第1卷", CH1, 0)
    add_unreadable(ctx, book_id, "扫描版", ".pdf", 3)
    rows = ctx.merge.candidates(book_id)
    assert len(rows) == 2
    pdf_row = next(r for r in rows if r["format"] == "pdf")
    assert pdf_row["available"] is False
    assert "PDF" in pdf_row["reason"]


def test_merge_volumes_end_to_end(ctx):
    book_id = ctx.library.create_book("多卷之书", "作者乙", completion="已完结")
    # 故意让 seq 与卷号不一致，验证按卷号排序
    add_volume(ctx, book_id, "第2卷 发展", CH2, 1)
    add_volume(ctx, book_id, "第1卷 开端", CH1, 2)
    add_volume(ctx, book_id, "第3卷 终章", CH3, 0)

    candidates = ctx.merge.candidates(book_id)
    ids = [row["content_id"] for row in candidates if row["available"]]
    out = ctx.config.dir("library") / "多卷之书 - 作者乙（合集）.txt"
    task_id = ctx.merge.enqueue(book_id, ids, out, ContentKind.MAIN, True, False)
    info = wait_for(ctx, task_id, {TaskStatus.SUCCESS, TaskStatus.FAILED})
    assert info["status"] == TaskStatus.SUCCESS, info
    assert out.is_file()

    raw = out.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert raw.replace(b"\r\n", b"").count(b"\n") == 0
    text = raw.decode("utf-8")
    assert text.index("AAA1") < text.index("AAA2") < text.index("AAA3")
    assert text.count("=" * 30) == 2

    detail = ctx.library.book_detail(book_id)
    collection = next(c for c in detail["contents"] if c["title"] == "合集")
    assert len(collection["files"]) == 1
    assert collection["files"][0]["chars"] >= len(CH1) + len(CH2) + len(CH3) - 10
    assert collection["files"][0]["locations"][0]["state"] == "verified"


def test_merge_never_overwrites_and_reruns(ctx):
    book_id = ctx.library.create_book("重跑之书", "作者丙")
    add_volume(ctx, book_id, "第1卷", CH1, 0)
    add_volume(ctx, book_id, "第2卷", CH2, 1)
    ids = [row["content_id"] for row in ctx.merge.candidates(book_id) if row["available"]]
    out = ctx.config.dir("library") / "重跑（合集）.txt"

    first = wait_for(ctx, ctx.merge.enqueue(book_id, ids, out, ContentKind.MAIN, True, False),
                     {TaskStatus.SUCCESS, TaskStatus.FAILED})
    assert first["status"] == TaskStatus.SUCCESS
    digest_before = sha256_file(out)

    second = wait_for(ctx, ctx.merge.enqueue(book_id, ids, out, ContentKind.MAIN, True, False),
                      {TaskStatus.SUCCESS, TaskStatus.FAILED})
    assert second["status"] == TaskStatus.SUCCESS
    assert sha256_file(out) == digest_before  # 原文件没被覆盖
    assert second["payload"]["out_path"] != str(out)
    assert Path(second["payload"]["out_path"]).is_file()

    collection = next(c for c in ctx.library.book_detail(book_id)["contents"] if c["title"] == "合集")
    current = [f for f in collection["files"] if f["is_current"]]
    assert len(current) == 1  # 只有最新的合集是当前版本
    assert current[0]["current_name"] == Path(second["payload"]["out_path"]).name


def test_merge_extras_by_number(ctx):
    book_id = ctx.library.create_book("番外之书", "作者丁")
    add_volume(ctx, book_id, "番外10 - 后记", "第十章 十年后\n\nZZZ10\n", 0, ContentKind.EXTRA)
    add_volume(ctx, book_id, "番外2 - 少年", "第二章 少年\n\nZZZ2\n", 1, ContentKind.EXTRA)
    add_volume(ctx, book_id, "番外1 - 初见", "第一章 初见\n\nZZZ1\n", 2, ContentKind.EXTRA)
    ids = [row["content_id"] for row in ctx.merge.candidates(book_id) if row["available"]]
    out = ctx.config.dir("library") / "番外之书（番外合集）.txt"
    info = wait_for(ctx, ctx.merge.enqueue(book_id, ids, out, ContentKind.EXTRA, True, False),
                    {TaskStatus.SUCCESS, TaskStatus.FAILED})
    assert info["status"] == TaskStatus.SUCCESS, info
    text = out.read_text(encoding="utf-8")
    assert text.index("ZZZ1") < text.index("ZZZ2") < text.index("ZZZ10")
    detail = ctx.library.book_detail(book_id)
    assert any(c["title"] == "番外合集" for c in detail["contents"])


def test_merge_skips_pdf_but_succeeds(ctx):
    book_id = ctx.library.create_book("混合之书", "作者戊")
    add_volume(ctx, book_id, "第1卷", CH1, 0)
    add_volume(ctx, book_id, "第2卷", CH2, 1)
    add_unreadable(ctx, book_id, "扫描版", ".pdf", 5)
    ids = [row["content_id"] for row in ctx.merge.candidates(book_id)]
    out = ctx.config.dir("library") / "混合（合集）.txt"
    info = wait_for(ctx, ctx.merge.enqueue(book_id, ids, out, ContentKind.MAIN, True, False),
                    {TaskStatus.SUCCESS, TaskStatus.FAILED})
    assert info["status"] == TaskStatus.SUCCESS, info
    assert info["payload"]["merged_parts"] == 2
    assert any("PDF" in note for note in info["payload"]["skipped"])


def test_merge_all_unreadable_fails_without_output(ctx):
    book_id = ctx.library.create_book("只有扫描版", "作者己")
    ids = [add_unreadable(ctx, book_id, "上册", ".pdf", 0),
           add_unreadable(ctx, book_id, "下册", ".pdf", 1)]
    out = ctx.config.dir("library") / "只有扫描版（合集）.txt"
    info = wait_for(ctx, ctx.merge.enqueue(book_id, ids, out, ContentKind.MAIN, True, False),
                    {TaskStatus.SUCCESS, TaskStatus.FAILED})
    assert info["status"] == TaskStatus.FAILED
    assert "没有可读取" in info["error"]
    assert not out.exists()
