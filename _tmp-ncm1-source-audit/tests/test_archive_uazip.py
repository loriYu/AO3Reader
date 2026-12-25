"""加固改签名（UA 头）ZIP 受理与解压测试。"""
from __future__ import annotations

import io
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.config import Config  # noqa: E402
from novelcloud.modules.archive import (  # noqa: E402
    ArchiveExtractor,
    _is_uazip,
    is_archive_file,
    list_archive_names,
)

TXT = "书名：测试之书\n作者：测试作者\n\n第一章 开端\n正文内容。\n"


def _make_uazip(dest: Path, files: dict[str, str]) -> Path:
    """写标准 ZIP，再把四处 PK 签名换回 UA，模拟加固改签名包。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    data = buf.getvalue()
    for replaced, hardened in [
        (b"PK\x03\x04", b"UA\x03\x04"),
        (b"PK\x01\x02", b"UA\x01\x02"),
        (b"PK\x05\x06", b"UA\x05\x06"),
        (b"PK\x07\x08", b"UA\x07\x08"),
    ]:
        data = data.replace(replaced, hardened)
    dest.write_bytes(data)
    return dest


def test_uazip_recognized(tmp_path):
    pkg = _make_uazip(tmp_path / "合集.dzip", {"书甲 - 作者.txt": TXT})
    assert is_archive_file(pkg)
    assert _is_uazip(pkg)
    assert zipfile.is_zipfile(pkg) is False  # 原始包严格校验 PK，打不开


def test_uazip_list_names(tmp_path):
    pkg = _make_uazip(tmp_path / "合集.dzip", {"书甲 - 作者.txt": TXT, "目录/书乙.txt": TXT})
    names = list_archive_names(pkg)
    assert "书甲 - 作者.txt" in names
    assert "书乙.txt" in names


def test_uazip_extracts_novel(tmp_path):
    pkg = _make_uazip(tmp_path / "合集.dzip", {"书甲 - 作者.txt": TXT})
    cfg = Config({"data_root": str(tmp_path / "data"), "min_free_gb": 0.2})
    extractor = ArchiveExtractor(cfg)
    outcome = extractor.extract(pkg, tmp_path / "out", [])
    names = [p.name for p in outcome.novels]
    assert "书甲 - 作者.txt" in names
    assert outcome.errors == []
    # 解压出的正文内容完整
    text = next(p for p in outcome.novels if p.name == "书甲 - 作者.txt").read_text(encoding="utf-8")
    assert "测试之书" in text and "第一章" in text
