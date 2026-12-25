"""入库前确认门：压缩包名的完结线索、新书先进待确认、确认后归档进书库。"""
from __future__ import annotations

import sys
import time
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.modules.identify import context_completion, identify  # noqa: E402
from novelcloud.modules.parsers import parse_novel  # noqa: E402
from novelcloud.modules.rules import RuleStore  # noqa: E402

NOVEL = """书名：长夜行舟
作者：沈砚

第一章 夜航
风从舷边掠过，灯火在水面上拉出一条细线。

第二章 渡口
江面上没有一盏灯，只有水声。

第三章 暗流
他把灯罩按了回去。
"""

PLAIN = """第一章 夜航
风从舷边掠过，灯火在水面上拉出一条细线。

第二章 渡口
江面上没有一盏灯，只有水声。

第三章 暗流
他把灯罩按了回去。
"""


@pytest.fixture()
def ctx(tmp_path):
    cfg = Config(
        {"data_root": str(tmp_path / "data"), "min_free_gb": 0.2, "size_stable_seconds": 1,
         "confirm_before_library": True},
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
    raise AssertionError(f"任务未在 {timeout}s 内到达 {statuses}，实际：{ctx.task_center.get_task(task_id)}")


def test_context_completion_reads_archive_name():
    status, evidence = context_completion(
        {"archives": ["【社畜们扫文组】1-9月完结投票TOP（有Tag）(密码：DQ的冰淇淋名称三个字).zip"]}
    )
    assert status == "已完结"
    assert "完结投票TOP" in evidence


def test_context_completion_ongoing_and_empty():
    assert context_completion({"archives": ["某某连载中合集.zip"]})[0] == "未完结"
    assert context_completion({"archives": ["普通合集.zip"]})[0] == ""
    assert context_completion(None)[0] == ""


def test_identify_uses_archive_context_for_completion(tmp_path):
    path = tmp_path / "长夜行舟 - 沈砚.txt"
    path.write_text(NOVEL, encoding="utf-8")
    parse = parse_novel(path)
    rules = RuleStore(tmp_path / "rules.json")
    ident = identify(path.name, parse, rules, "txt",
                     {"archives": ["【扫文组】1-9月完结投票TOP.zip"]})
    assert ident.completion == "已完结"
    assert "压缩包名" in ident.completion_source
    assert any(c["field"] == "completion" and c["value"] == "已完结" for c in ident.candidates)


def test_identify_status_conflict_needs_confirm(tmp_path):
    path = tmp_path / "长夜行舟（连载中） - 沈砚.txt"
    path.write_text(NOVEL, encoding="utf-8")
    parse = parse_novel(path)
    rules = RuleStore(tmp_path / "rules.json")
    ident = identify(path.name, parse, rules, "txt", {"archives": ["完结文包.zip"]})
    assert ident.needs_confirm is True
    assert any("完结状态冲突" in reason for reason in ident.reasons)


def test_clean_book_goes_straight_into_library(ctx, tmp_path):
    """识别得干净的书不再堆进待确认：直接进书库，只在任务载荷里留一条「待签收」。"""
    novel = tmp_path / "长夜行舟 - 沈砚.txt"
    novel.write_text(NOVEL, encoding="utf-8")
    archive = tmp_path / "【社畜们扫文组】1-9月完结投票TOP（有Tag）(密码：DQ).zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.write(novel, arcname=novel.name)

    task_id = ctx.importer.enqueue(archive, source_kind="archive")
    info = wait_for(ctx, task_id, {"success", "waiting_confirm", "failed"})
    assert info["status"] == "success", info

    payload = info["payload"]
    assert not payload.get("confirm_book_ids"), "识别正常的书不该进待确认"
    review = payload.get("review_books") or []
    assert len(review) == 1 and review[0]["ok"] is True
    assert review[0]["title"] == "长夜行舟" and review[0]["author"] == "沈砚"

    books = ctx.library.list_books()
    target = next(b for b in books if b["title"] == "长夜行舟")
    assert target["needs_confirm"] is False
    assert target["completion"] == "已完结"
    assert target["created_at"], "书库列表要有导入日期"

    detail = ctx.library.book_detail(target["book_id"])
    local_path = Path(detail["contents"][0]["files"][0]["locations"][0]["path"])
    assert local_path.exists()
    assert local_path.parent.parent.name != "_待确认"
    assert local_path.name == "长夜行舟 - 沈砚.txt"


def test_mixed_package_separates_clean_and_unclear(ctx, tmp_path):
    """同一批里，认得准的直接进库，认不出的才落到待确认——这正是用户要的区分。"""
    good = tmp_path / "长夜行舟 - 沈砚.txt"
    good.write_text(NOVEL, encoding="utf-8")
    unclear = tmp_path / "未命名.txt"
    unclear.write_text(PLAIN, encoding="utf-8")
    archive = tmp_path / "合集.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.write(good, arcname=good.name)
        zf.write(unclear, arcname=unclear.name)

    task_id = ctx.importer.enqueue(archive, source_kind="archive")
    info = wait_for(ctx, task_id, {"success", "waiting_confirm", "failed"})
    assert info["status"] == "success", info

    review = info["payload"].get("review_books") or []
    ok_rows = [r for r in review if r["ok"]]
    bad_rows = [r for r in review if not r["ok"]]
    assert len(ok_rows) == 1 and ok_rows[0]["title"] == "长夜行舟"
    assert len(bad_rows) == 1 and bad_rows[0]["reason"], "认不出的书必须带原因给用户看"

    lib = ctx.library
    booked = [b for b in lib.list_books() if b["title"] == "长夜行舟"]
    assert booked and booked[0]["needs_confirm"] is False
    pending = lib.pending_books()
    assert any(b["book_id"] == bad_rows[0]["book_id"] for b in pending)
    # 待确认那本的文件确实躺在 _待确认 下
    detail = lib.book_detail(bad_rows[0]["book_id"])
    pending_path = Path(detail["contents"][0]["files"][0]["locations"][0]["path"])
    assert pending_path.exists()
    assert pending_path.parent.parent.name == "_待确认"


def test_confirm_after_prompt_moves_book_into_shelf(ctx, tmp_path):
    """用户在待确认里点确认：文件从「_待确认」搬进书库；导入任务解析完就已经收尾，不再被待确认堵住。"""
    novel = tmp_path / "未命名.txt"
    novel.write_text(PLAIN, encoding="utf-8")
    task_id = ctx.importer.enqueue(novel)
    info = wait_for(ctx, task_id, {"waiting_confirm", "success", "failed"})
    assert info["status"] == "success", info

    pending = ctx.library.pending_books()
    assert pending, "认不出的书应该留在待确认"
    book_id = pending[0]["book_id"]

    ctx.confirm_book(book_id, "夜航手记", "沈砚", "已完结")

    after = ctx.library.book_detail(book_id)
    final_path = Path(after["contents"][0]["files"][0]["locations"][0]["path"])
    assert final_path.exists()
    assert final_path.parent.parent == ctx.config.dir("library")
    assert final_path.name == "夜航手记 - 沈砚.txt"
    assert after["needs_confirm"] is False

    resumed = wait_for(ctx, task_id, {"success", "failed"}, timeout=60)
    assert resumed["status"] == "success", resumed
