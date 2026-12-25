"""批量导入只弹一次确认窗：同一次提交的任务共用一个批次号，跨任务的书会合并去重。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402


@pytest.fixture()
def ctx(tmp_path):
    watch = tmp_path / "监控目录"
    watch.mkdir()
    cfg = Config(
        {"data_root": str(tmp_path / "data"), "min_free_gb": 0.2,
         "watch_dirs": [str(watch)], "watch_enabled": True, "size_stable_seconds": 0},
        path=tmp_path / "config.json",
    )
    cfg.save()
    context = AppContext(cfg)
    context.vault.initialize("test-master-pass")
    yield context
    context.shutdown()


def _txt(folder: Path, name: str, chapters: int = 3) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    body = "".join(f"\n第{i}章 标题{i}\n" + "正文内容。" * 30 + "\n" for i in range(1, chapters + 1))
    path = folder / name
    path.write_text(body, encoding="utf-8")
    return path


def _payloads(ctx, task_ids):
    out = []
    for task_id in task_ids:
        out.append(ctx.task_center.get_task(task_id)["payload"])
    return out


def test_enqueue_many_shares_one_batch(ctx, tmp_path):
    files = [_txt(tmp_path / "src", f"第{i}本.txt") for i in range(1, 4)]
    ids = ctx.importer.enqueue_many(files, source_kind="manual", force=True)
    assert len(ids) == 3
    batches = {p.get("batch") for p in _payloads(ctx, ids)}
    assert len(batches) == 1 and next(iter(batches))


def test_two_calls_get_different_batches(ctx, tmp_path):
    first = ctx.importer.enqueue_many([_txt(tmp_path / "a", "甲.txt")], force=True)
    second = ctx.importer.enqueue_many([_txt(tmp_path / "b", "乙.txt")], force=True)
    batch_a = _payloads(ctx, first)[0].get("batch")
    batch_b = _payloads(ctx, second)[0].get("batch")
    assert batch_a and batch_b and batch_a != batch_b


def test_scan_once_shares_one_batch(ctx, tmp_path):
    watch = tmp_path / "监控目录"
    for name in ("扫到一.txt", "扫到二.txt", "扫到三.txt"):
        _txt(watch, name)
    ids = ctx.importer.scan_once(force=True)
    assert len(ids) == 3
    batches = {p.get("batch") for p in _payloads(ctx, ids)}
    assert len(batches) == 1 and next(iter(batches))


def test_single_enqueue_has_no_batch(ctx, tmp_path):
    ids = ctx.importer.enqueue(_txt(tmp_path / "one", "单本.txt"), force=True)
    assert ids
    assert not (_payloads(ctx, [ids])[0].get("batch"))


def test_merge_books_dedupes():
    from novelcloud.ui.main_window import MainWindow

    merged = MainWindow._merge_books([
        {"book_id": "a", "title": "甲"},
        {"book_id": "b", "title": "乙"},
        {"book_id": "a", "title": "甲（同一本又出现一次）"},
    ])
    assert [row["book_id"] for row in merged] == ["a", "b"]


# ---------------- 压缩包 vs txt：分组规则 ----------------
def _fake_pkg(folder: Path, name: str) -> Path:
    """只要能进队列就行，不需要真的可解压。"""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(b"7z\xbc\xaf\x27\x1c" + b"\x00" * 64)
    return path


def test_each_archive_gets_its_own_group(ctx, tmp_path):
    pkgs = [_fake_pkg(tmp_path / "包", f"【XIUSE】羞射{i}月更.7z") for i in (1, 2, 3)]
    ids = ctx.importer.enqueue_many(pkgs, source_kind="manual", force=True)
    assert len(ids) == 3
    payloads = _payloads(ctx, ids)
    assert all(not p.get("batch") for p in payloads), "压缩包不该共享批次号（一个包一个弹窗）"
    assert len({p["source"] for p in payloads}) == 3


def test_mixed_txt_and_archive(ctx, tmp_path):
    txt = _txt(tmp_path / "混", "混排.txt")
    pkg = _fake_pkg(tmp_path / "混", "混排.7z")
    ids = ctx.importer.enqueue_many([txt, pkg], force=True)
    payloads = _payloads(ctx, ids)
    suffixes = [Path(p["source"]).suffix.lower() for p in payloads]
    by_suffix = dict(zip(suffixes, payloads))
    assert by_suffix[".txt"].get("batch"), "txt 仍应并入同一批"
    assert not by_suffix[".7z"].get("batch"), "压缩包自己一组"


def test_scan_once_split_txt_and_archive(ctx, tmp_path):
    watch = tmp_path / "监控目录"
    for name in ("扫到甲.txt", "扫到乙.txt"):
        _txt(watch, name)
    _fake_pkg(watch, "扫到丙.7z")
    ids = ctx.importer.scan_once(force=True)
    assert len(ids) == 3
    payloads = _payloads(ctx, ids)
    txt_batches = [p.get("batch") for p in payloads if Path(p["source"]).suffix.lower() == ".txt"]
    pkg_batches = [p.get("batch") for p in payloads if Path(p["source"]).suffix.lower() == ".7z"]
    assert len(set(txt_batches)) == 1 and txt_batches[0]
    assert pkg_batches == [""] or pkg_batches == [None]
