"""待确认详情窗要能看见所有版本：两版都列原名、逐版可预览、能选一版留用。"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from novelcloud.modules.preview import readable_files  # noqa: E402

BODY = "第一章 开始\n正文。\n"


def _detail(tmp: Path, two: bool = True) -> dict:
    old = tmp / "旧版书名 - 作者.txt"
    old.write_text(BODY, encoding="utf-8")
    new = tmp / "《新版书名》BY作者.txt"
    new.write_text(BODY * 2, encoding="utf-8")
    files = [{
        "file_id": "f_old", "format": "txt", "size": old.stat().st_size, "chars": 120,
        "chapter_count": 3, "first_chapter": "第一章 开始", "last_chapter": "第三章 结束",
        "current_name": old.name, "original_name": old.name, "parse_state": "ok",
        "is_current": True, "compare_note": "", "created_at": "2026-11-20",
        "locations": [{"kind": "local", "path": str(old), "state": "pending"}],
    }]
    if two:
        files.append({
            "file_id": "f_new", "format": "txt", "size": new.stat().st_size, "chars": 240,
            "chapter_count": 5, "first_chapter": "第一章 开始", "last_chapter": "第五章 结束",
            "current_name": new.name, "original_name": new.name, "parse_state": "ok",
            "is_current": False, "compare_note": "字数和章节都多，建议留这版",
            "created_at": "2026-11-25",
            "locations": [{"kind": "local", "path": str(new), "state": "pending"}],
        })
    return {"book_id": "b1", "title": "书名", "author": "作者", "confirm_reason": "版本差异待确认",
            "contents": [{"content_id": "c1", "kind": "main", "title": "", "files": files}],
            "candidates": []}


def test_two_versions_both_listed(tmp_path):
    detail = _detail(tmp_path)
    items = readable_files(detail)
    assert len(items) == 2
    assert items[0]["is_current"] is True
    assert items[0]["label"].startswith("【当前版】")
    assert items[1]["label"].startswith("【另一版】")
    assert items[1]["file_id"] == "f_new"
    assert "建议留这版" in items[1]["compare_note"]
    assert items[0]["size"] > 0


def test_single_version_has_no_another_label(tmp_path):
    items = readable_files(_detail(tmp_path, two=False))
    assert len(items) == 1
    assert "另一版" not in items[0]["label"]


def test_missing_local_file_is_skipped(tmp_path):
    detail = _detail(tmp_path)
    for content in detail["contents"]:
        for f in content["files"]:
            f["locations"][0]["path"] = str(tmp_path / "已经不存在.txt")
    assert readable_files(detail) == []
