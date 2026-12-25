"""待确认预览：本地文件挑选、开头读取、确认对话框带出原文档。"""
from __future__ import annotations

import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.modules.preview import read_head, readable_files  # noqa: E402


def make_epub(path: Path, title: str = "EPUB书名", author: str = "EPUB作者") -> None:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?><container version="1.0" '
            'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
            '<rootfile full-path="OEBPS/content.opf" '
            'media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        zf.writestr(
            "OEBPS/content.opf",
            '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f"<dc:title>{title}</dc:title><dc:creator>{author}</dc:creator></metadata>"
            '<manifest><item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/></manifest>'
            '<spine><itemref idref="c1"/></spine></package>',
        )
        zf.writestr(
            "OEBPS/c1.xhtml",
            "<html><body><h1>第一章 起点</h1><p>" + "正文内容。" * 40 + "</p></body></html>",
        )


def _detail(files: list[dict], kind: str = "main") -> dict:
    return {
        "book_id": "b1",
        "title": "识别出来的书名",
        "author": "",
        "completion": "未知",
        "needs_confirm": True,
        "confirm_reason": "作者缺失",
        "contents": [{"content_id": "c1", "kind": kind, "title": "", "files": files}],
        "candidates": [{"field": "title", "value": "候选书名", "source_kind": "文件名", "confidence": 0.5}],
    }


def _file(path: Path, current: bool, name: str | None = None) -> dict:
    return {
        "file_id": "f1",
        "format": path.suffix.lstrip("."),
        "size": path.stat().st_size,
        "chars": 0,
        "chapter_count": 1,
        "first_chapter": "",
        "last_chapter": "",
        "current_name": name or path.name,
        "original_name": path.name,
        "parse_state": "ok",
        "is_current": current,
        "locations": [{"kind": "local", "path": str(path), "state": "verified"}],
    }


def test_readable_files_prefers_current(tmp_path):
    old = tmp_path / "old.txt"
    old.write_text("旧版本", encoding="utf-8")
    new = tmp_path / "new.txt"
    new.write_text("新版本", encoding="utf-8")
    items = readable_files(_detail([_file(old, False), _file(new, True)]))
    assert len(items) == 2
    assert items[0]["is_current"] is True
    assert items[0]["path"].endswith("new.txt")


def test_readable_files_skips_missing_local(tmp_path):
    ghost = tmp_path / "gone.txt"
    detail = _detail([
        {
            "file_id": "f9",
            "format": "txt",
            "current_name": "gone.txt",
            "original_name": "gone.txt",
            "is_current": True,
            "locations": [{"kind": "local", "path": str(ghost), "state": "verified"}],
        }
    ])
    assert readable_files(detail) == []


def test_readable_files_ignores_cloud_only(tmp_path):
    detail = _detail([
        {
            "file_id": "f2",
            "format": "txt",
            "current_name": "cloud.txt",
            "is_current": True,
            "locations": [{"kind": "cloud", "path": "/remote/cloud.txt", "state": "verified"}],
        }
    ])
    assert readable_files(detail) == []


def test_read_head_txt_gb18030(tmp_path):
    path = tmp_path / "gbk.txt"
    path.write_bytes("书名：测试之书\n作者：某人\n第一章 开端\n正文第一段。".encode("gb18030"))
    result = read_head(str(path), "txt")
    assert result["ok"] is True
    assert "书名：测试之书" in result["text"]
    assert "gb" in result["note"].lower()


def test_read_head_txt_big_file_is_limited(tmp_path):
    path = tmp_path / "big.txt"
    path.write_bytes(("第一章 开端\n" + "正文内容，" * 200000).encode("gb18030"))
    assert path.stat().st_size > 512 * 1024
    result = read_head(str(path), "txt")
    assert result["ok"] is True
    assert 0 < len(result["text"]) <= 6000
    assert "第一章 开端" in result["text"]


def test_read_head_manual_encoding_overrides_detection(tmp_path):
    path = tmp_path / "utf16.txt"
    path.write_bytes("第一章 手动编码\n正文第一段。".encode("utf-16-le"))
    auto = read_head(str(path), "txt")
    assert auto["ok"] is True
    manual = read_head(str(path), "txt", encoding="utf-16-le")
    assert manual["ok"] is True
    assert "第一章 手动编码" in manual["text"]
    assert "手动编码 utf-16-le" in manual["note"]


def test_read_head_archive_manual_encoding(tmp_path):
    path = tmp_path / "a.zip"
    inner = "书/utf16.txt"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(inner, "第一章 归档编码\n正文。".encode("utf-16-le"))
    result = read_head(str(path), "txt", archive_inner=inner, encoding="utf-16-le")
    assert result["ok"] is True
    assert "第一章 归档编码" in result["text"]
    assert "手动编码 utf-16-le" in result["note"]


def test_read_head_epub_returns_meta_and_text(tmp_path):
    path = tmp_path / "demo.epub"
    make_epub(path)
    result = read_head(str(path), "epub")
    assert result["ok"] is True
    assert result["meta_title"] == "EPUB书名"
    assert result["meta_author"] == "EPUB作者"
    assert "第一章 起点" in result["text"]


def test_read_head_pdf_is_unsupported(tmp_path):
    path = tmp_path / "scan.pdf"
    path.write_bytes(b"%PDF-1.4 fake")
    result = read_head(str(path), "pdf")
    assert result["ok"] is False
    assert "不支持" in result["note"]


def test_confirm_dialog_carries_document(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from novelcloud.ui.dialogs import ConfirmBookDialog

    app = QApplication.instance() or QApplication([])
    assert app is not None

    path = tmp_path / "长夜行舟.txt"
    path.write_text("书名：长夜行舟\n作者：沈砚\n\n第一章 夜航\n" + "风从舷边过。" * 50, encoding="utf-8")
    detail = _detail([_file(path, True)])

    dialog = ConfirmBookDialog(detail)
    assert "长夜行舟" in dialog.preview.toPlainText()
    assert "第一章 夜航" in dialog.preview.toPlainText()
    assert "长夜行舟.txt" in dialog.meta_label.text()
    assert dialog.values()["title"] == "识别出来的书名"
    assert dialog.encoding_box.isEnabled() is True
    assert dialog.encoding_box.count() >= 5
    from PySide6.QtCore import Qt
    assert dialog.meta_label.textInteractionFlags() & Qt.TextSelectableByMouse
    assert dialog.original_label.textInteractionFlags() & Qt.TextSelectableByMouse
    dialog.copy_original_btn.click()
    assert QApplication.clipboard().text() == "长夜行舟.txt"
    dialog.deleteLater()

    empty = ConfirmBookDialog(_detail([]))
    assert "无法预览" in empty.preview.toPlainText()
    assert empty.open_file_btn.isEnabled() is False
    empty.deleteLater()
