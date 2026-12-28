"""NCM2-P3-3：NCM1 ``parsers/txt.py`` 五组头部规则快照级对照测试。

对照 NCM1 固定 SHA ``eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`` 的
``modules/parsers/txt.py``：

- ``TITLE_PATTERNS`` / ``AUTHOR_PATTERNS`` / ``SUSPECT_AUTHOR_RE`` /
  ``NOT_A_NAME_RE`` / ``EXTRA_RE`` 的 pattern、flags、顺序逐项一致；
- ``extract_title_author`` / ``detect_extra`` 在固定语料上与 N1 规则对象输出一致；
- 作者核验（章标题 / 书名号 / 超长 / 小标题排除）口径与 N1 ``parse_txt`` 一致。

快照缺失时对应用例 ``pytest.skip`` 并注明；不手写复制 N1 预期规则值。
"""

from __future__ import annotations

import ast
import pathlib
import re

import pytest

from ncm2.library.ingest import txt_meta

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_N1 = _ROOT / "_tmp-ncm1-source-audit" / "source" / "novelcloud" / "modules" / "parsers" / "txt.py"


def _load_n1_txt():
    """执行 N1 txt.py 规则段；剥离文件 / 模块依赖，注入 ``re`` 与桩对象。快照缺失返回 None。"""
    if not _N1.exists():
        return None
    drop_prefixes = (
        "from __future__", "import codecs", "from pathlib",
        "from ...core", "from .base",
    )
    lines = [
        line for line in _N1.read_text(encoding="utf-8").splitlines()
        if not line.startswith(drop_prefixes)
    ]
    ns: dict[str, object] = {"re": re, "codecs": __import__("codecs"),
                             "Path": pathlib.Path, "text_units": object(),
                             "ParseResult": object()}
    exec("\n".join(lines), ns)
    return ns


# ---- 规则常量逐项对照 ----


def _patterns(ns: dict[str, object], name: str) -> list[re.Pattern[str]]:
    return list(ns[name])  # type: ignore[arg-type]


def test_rule_snapshot_parity():
    n1 = _load_n1_txt()
    if n1 is None:
        pytest.skip("NCM1 parsers/txt.py 快照缺失")

    assert n1["HEAD_CHARS"] == txt_meta.HEAD_CHARS
    assert n1["TAIL_CHARS"] == txt_meta.TAIL_CHARS

    for name in ("TITLE_PATTERNS", "AUTHOR_PATTERNS"):
        n1_rules = _patterns(n1, name)
        n2_rules = list(getattr(txt_meta, name))
        assert len(n1_rules) == len(n2_rules), name
        for n1_re, n2_re in zip(n1_rules, n2_rules):
            assert n1_re.pattern == n2_re.pattern, name
            assert n1_re.flags == n2_re.flags, name

    for name in ("SUSPECT_AUTHOR_RE", "NOT_A_NAME_RE", "EXTRA_RE"):
        n1_re = n1[name]
        n2_re = getattr(txt_meta, name)
        assert n1_re.pattern == n2_re.pattern, name
        assert n1_re.flags == n2_re.flags, name


# ---- 固定语料输出对照（N1 规则对象驱动，非手写预期值）----

_TITLE_AUTHOR_CORPUS = [
    "书名：河上月色\n作者：林晚照\n正文段落。",
    "《三体》\n刘慈欣 著\n正文段落。",
    "作者：简介：这是一段文案\n第一章 开场\n正文。",
    "作者：第4章 与金漪合作\n第一章 开场\n正文。",
    "作者：《三体》\n正文。",
    "作者：12345\n正文。",
    "作者：" + "超长作者名" * 6 + "\n正文。",
    "第一章 开场\n正文段落，没有作者。",
    "作品名：白夜行\n著者：东野圭吾\n正文。",
    "某某 著\n正文。",
    "   \n  \n",
    "",
]


def _n1_extract(n1: dict[str, object], text: str) -> tuple[str, str]:
    """按 N1 ``parse_txt`` L301-312 口径，用 N1 自身规则对象提取标题 / 作者。"""
    head = text[: n1["HEAD_CHARS"]]  # type: ignore[index]
    title = n1["_first_match"](n1["TITLE_PATTERNS"], head)  # type: ignore[index]
    author = n1["_first_match"](n1["AUTHOR_PATTERNS"], head)  # type: ignore[index]
    if author:
        author = re.sub(r"\s*(?:著|作)$", "", author).strip()
    if author and (
        n1["SUSPECT_AUTHOR_RE"].search(author)  # type: ignore[union-attr]
        or re.search(r"[《》〈〉]", author)
        or len(author) > 24
        or n1["NOT_A_NAME_RE"].search(author)  # type: ignore[union-attr]
    ):
        author = ""
    return title, author  # type: ignore[return-value]


def test_extract_title_author_parity():
    n1 = _load_n1_txt()
    if n1 is None:
        pytest.skip("NCM1 parsers/txt.py 快照缺失")
    for text in _TITLE_AUTHOR_CORPUS:
        n1_title, n1_author = _n1_extract(n1, text)
        n2_title, n2_author = txt_meta.extract_title_author(text)
        assert n1_title == n2_title, repr(text)
        assert n1_author == n2_author, repr(text)


_EXTRA_CASES = [
    (["番外 一"], "结尾正文。", True),
    (["第一章 开端"], "这是结尾，外传桥段。", True),
    (["第一章 开端"], "这是结尾，正文完结。", False),
    (["后传：续篇"], "正文。", True),
    ([], "小剧场一则。", True),
    (["第一章 开端"], "", False),
]


def test_detect_extra_parity():
    n1 = _load_n1_txt()
    if n1 is None:
        pytest.skip("NCM1 parsers/txt.py 快照缺失")
    for chapters, tail, _ in _EXTRA_CASES:
        n1_hit = bool(
            n1["EXTRA_RE"].search(" ".join(chapters[-20:]))  # type: ignore[union-attr]
            or n1["EXTRA_RE"].search(tail[-2000:])  # type: ignore[union-attr]
        )
        n2_hit = txt_meta.detect_extra(chapters, tail)
        assert n1_hit == n2_hit, (chapters, tail)


# ---- 边界 / 异常输入纯函数行为 ----

def test_extract_empty_and_whitespace():
    assert txt_meta.extract_title_author("") == ("", "")
    assert txt_meta.extract_title_author("   \n  \n") == ("", "")


def test_detect_extra_empty_inputs():
    assert txt_meta.detect_extra([], "") is False
    assert txt_meta.detect_extra([], "普通正文结尾。") is False
