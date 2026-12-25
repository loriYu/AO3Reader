"""整库投递：目录树结构、清单、重名去重。"""
from __future__ import annotations

import csv
from pathlib import Path

from novelcloud.constants import Completion
from novelcloud.modules.bulk_delivery import BulkDelivery, safe_name, unique_target


class _FakeQuery:
    def all(self):
        return []

    def __iter__(self):
        return iter([])


class _FakeSession:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, *args, **kwargs):
        return _FakeQuery()


class _FakeDB:
    def session(self):
        return _FakeSession()


class _FakeUpload:
    """桩上传服务：pending_files 返回可注入的待传清单。"""

    def __init__(self, pending=None):
        self.pending = pending or []

    def pending_files(self, book_id=None):
        return list(self.pending)


class _Ctx:
    def __init__(self):
        self.config = {}
        self.db = _FakeDB()
        self.upload = _FakeUpload()


def _row(tmp: Path, title: str, name: str, completion: str, size: int = 3):
    src = tmp / "src" / name
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text("abc", encoding="utf-8")
    return {
        "book_id": f"b-{name}", "file_id": f"f-{name}", "title": title,
        "author": "某人", "completion": completion, "name": name,
        "format": "txt", "size": size, "path": str(src),
    }


def test_safe_name_strips_reserved_chars():
    assert safe_name('a<b>c:d"e/f\\g|h?i*.txt') == "abcdefghi.txt"
    assert safe_name("   ") == "未命名.txt"


def test_unique_target_dedupes(tmp_path: Path):
    first = unique_target(tmp_path, "同名.txt")
    first.write_text("x", encoding="utf-8")
    second = unique_target(tmp_path, "同名.txt")
    assert second.name == "同名 (1).txt"


def test_build_tree_makes_cloud_layout_and_manifest(tmp_path: Path):
    service = BulkDelivery(_Ctx())
    rows = [
        _row(tmp_path, "安河桥", "安河桥.txt", Completion.FINISHED),
        _row(tmp_path, "把酒问青天", "把酒问青天.txt", Completion.UNFINISHED),
        _row(tmp_path, "未知书", "未知书.txt", Completion.UNKNOWN),
        {"book_id": "b-miss", "file_id": "f-miss", "title": "丢了",
         "author": "", "completion": Completion.FINISHED, "name": "丢了.txt",
         "format": "txt", "size": 0, "path": str(tmp_path / "nope.txt")},
    ]
    result = service.build_tree(tmp_path / "out", rows=rows)

    tree = tmp_path / "out" / "小说书库"
    assert (tree / "已完结" / "A" / "安河桥.txt").is_file()
    assert (tree / "未完结" / "B" / "把酒问青天.txt").is_file()
    assert (tree / "完结未知" / "W").is_dir()
    assert result["count"] == 4
    assert result["missing"] == 1

    with (tmp_path / "out" / "上传清单.csv").open(encoding="utf-8-sig", newline="") as handle:
        rows_out = list(csv.DictReader(handle))
    assert rows_out[0]["云端相对路径"] == "小说书库/已完结/A/安河桥.txt"
    assert rows_out[0]["处理结果"] in ("hardlink", "copy")
    assert rows_out[-1]["处理结果"] == "missing"


def test_rebuild_does_not_create_numbered_duplicates(tmp_path: Path):
    service = BulkDelivery(_Ctx())
    rows = [_row(tmp_path, "安河桥", "安河桥.txt", Completion.FINISHED)]
    out = tmp_path / "out"
    service.build_tree(out, rows=rows)
    service.build_tree(out, rows=rows)  # 第二次生成：先清掉旧分类目录
    files = sorted(p.name for p in (out / "小说书库" / "已完结" / "A").iterdir())
    assert files == ["安河桥.txt"]


def test_plan_counts_by_category():
    service = BulkDelivery(_Ctx())
    # 现行 plan 走 ctx.upload.pending_files() 汇总；这里喂三条待传清单核对统计口径
    service.ctx.upload.pending = [
        {"completion": Completion.FINISHED, "size": 10, "book_id": "x1"},
        {"completion": Completion.FINISHED, "size": 5, "book_id": "x2"},
        {"completion": Completion.UNKNOWN, "size": 1, "book_id": "x3"},
    ]
    plan = service.plan()
    assert plan["count"] == 3
    assert plan["bytes"] == 16
    assert plan["per_category"][Completion.FINISHED] == 2
    assert plan["per_category"][Completion.UNKNOWN] == 1


def test_prune_uploaded_remains_verified_and_drops_empty_dirs(tmp_path: Path):
    service = BulkDelivery(_Ctx())
    root = tmp_path / "out"
    tree = root / "小说书库"
    kept_dir = tree / "未完结" / "B"
    kept_dir.mkdir(parents=True)
    kept = kept_dir / "把酒问青天.txt"
    kept.write_text("y", encoding="utf-8")
    done_dir = tree / "已完结" / "A"
    done_dir.mkdir(parents=True)
    done = done_dir / "安河桥.txt"
    done.write_text("x", encoding="utf-8")
    # 树外正本：绝不能被中转清理碰到
    outside = tmp_path / "Library" / "安河桥.txt"
    outside.parent.mkdir(parents=True)
    outside.write_text("src", encoding="utf-8")

    matched = [
        {"云端相对路径": "小说书库/已完结/A/安河桥.txt", "大小": 3},
        {"云端相对路径": "小说书库/未完结/B/把酒问青天.txt", "大小": 0},  # 空壳：跳过
    ]
    pruned = service.prune_uploaded(root, matched)

    assert pruned == 1
    assert not done.exists()
    assert kept.exists()  # 0 字节空壳对应副本保留，等补传
    assert outside.exists()  # 树外正本未动
    # 已完结/A 空目录被回收；未完结/B 仍有文件，保留
    assert not done_dir.exists()
    assert kept_dir.is_dir()
