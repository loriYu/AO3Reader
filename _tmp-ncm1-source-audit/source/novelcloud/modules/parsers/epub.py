"""EPUB 解析：直接读 zip + XML，不依赖第三方库。"""
from __future__ import annotations

import html
import posixpath
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from ...core.util import text_units
from .base import ParseResult

NS = {
    "opf": "http://www.idpf.org/2007/opf",
    "dc": "http://purl.org/dc/elements/1.1/",
    "container": "urn:oasis:names:tc:opendocument:xmlns:container",
}
TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"[ \t\u3000]+")


def _strip_html(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<br\s*/?>", "\n", raw)
    raw = re.sub(r"(?i)</(p|div|h[1-6]|li|tr)>", "\n", raw)
    text = TAG_RE.sub("", raw)
    text = html.unescape(text)
    text = WS_RE.sub(" ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


def _find_rootfile(zf: zipfile.ZipFile) -> str | None:
    try:
        raw = zf.read("META-INF/container.xml").decode("utf-8", "ignore")
        root = ET.fromstring(raw)
        for node in root.iter():
            if node.tag.endswith("rootfile"):
                path = node.attrib.get("full-path")
                if path:
                    return path
    except (KeyError, ET.ParseError):
        pass
    for name in zf.namelist():
        if name.lower().endswith(".opf"):
            return name
    return None


def parse_epub(path: str | Path) -> ParseResult:
    path = Path(path)
    result = ParseResult(fmt="epub")
    try:
        with zipfile.ZipFile(path) as zf:
            opf_name = _find_rootfile(zf)
            if not opf_name:
                result.error = "未找到 OPF 描述文件，可能不是标准 EPUB"
                return result
            opf = ET.fromstring(zf.read(opf_name).decode("utf-8", "ignore"))
            base = posixpath.dirname(opf_name)

            for node in opf.iter():
                tag = node.tag.split("}")[-1]
                if tag == "title" and not result.meta_title:
                    result.meta_title = (node.text or "").strip()
                elif tag == "creator" and not result.meta_author:
                    result.meta_author = (node.text or "").strip()
                elif tag == "description" and not result.meta_summary:
                    result.meta_summary = _strip_html(node.text or "")[:2000]

            manifest = {}
            for node in opf.iter():
                if node.tag.split("}")[-1] == "item":
                    href = node.attrib.get("href", "")
                    manifest[node.attrib.get("id", "")] = posixpath.join(base, href)

            spine = [node.attrib.get("idref", "") for node in opf.iter() if node.tag.split("}")[-1] == "itemref"]

            pieces, titles = [], []
            for idref in spine:
                href = manifest.get(idref)
                if not href:
                    continue
                try:
                    raw = zf.read(href).decode("utf-8", "ignore")
                except KeyError:
                    continue
                text = _strip_html(raw)
                if len(text) < 30:
                    continue
                pieces.append(text)
                heading = re.search(r"(?is)<h[1-3][^>]*>(.*?)</h[1-3]>", raw)
                title = _strip_html(heading.group(1)) if heading else ""
                if not title:
                    first_line = text.splitlines()[0][:60] if text else ""
                    title = first_line
                titles.append(title[:120])

            text = "\n\n".join(pieces)
            if not text.strip():
                result.error = "未能提取正文（可能全是图片或加密）"
                return result

            result.ok = True
            result.text = text
            result.chars, result.chars_no_space, result.chinese_chars, result.effective_chars = text_units(text)
            result.head_sample = text[:20000]
            result.tail_sample = text[-5000:]
            result.chapter_titles = titles
            result.chapter_count = len(titles)
            if titles:
                result.first_chapter = titles[0]
                result.last_chapter = titles[-1]
            result.has_extra = bool(re.search(r"番外|外传|后传|前传", " ".join(titles[-10:])))
    except zipfile.BadZipFile:
        result.error = "EPUB 文件损坏或不是标准 zip 结构"
    except Exception as exc:  # noqa: BLE001
        result.error = f"解析失败：{exc}"
    return result
