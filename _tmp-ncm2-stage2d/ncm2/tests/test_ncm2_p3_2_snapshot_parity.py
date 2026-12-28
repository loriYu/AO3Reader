"""NCM2-P3-2：byline / naming / titleclean / 识别引擎 N1 固定快照级对照测试。

对照 NCM1 固定 SHA ``eaa3665830a91b8944e3c68ff9f96152f7ec4eb4``：

- ``modules/byline.py``：文内署名正则与 ``extract_author_byline`` 输出；
- ``modules/naming.py``：命名常量 / 正则与 ``sanitize`` / ``authors_to_text`` /
  ``strip_version_tags`` / ``build_name`` / ``versioned_name`` 输出；
- ``modules/titleclean.py``：``KEEP_TAGS`` / ``TAG_WORDS`` / 正则与 ``clean_title`` 输出；
- ``modules/identify.py``：60 个符号、``Identity`` 字段与大写规则常量清单（AST 对照；
  函数行为由既有引擎隔离测试覆盖，本批不改动已通过业务实现）。

快照缺失时对应用例 ``pytest.skip`` 并注明；不手写复制 N1 预期规则值。
"""

from __future__ import annotations

import ast
import pathlib
import re

import pytest

from ncm2.library.ingest import naming_rules, recognition, title_clean
from ncm2.library.ingest import identify as engine

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_N1 = _ROOT / "_tmp-ncm1-source-audit" / "source" / "novelcloud" / "modules"


def _load_module(path: pathlib.Path):
    """执行 N1 纯函数模块（仅注入 ``re``）；快照缺失返回 ``None``。"""
    if not path.exists():
        return None
    lines = [
        line for line in path.read_text(encoding="utf-8").splitlines()
        if not line.startswith("from __future__")
    ]
    ns: dict[str, object] = {"re": re}
    exec("\n".join(lines), ns)
    return ns


def _re_pattern(node: ast.AST) -> str | None:
    """提取 ``re.compile(r"…")`` 的首参字面量；非正则常量记 ``None``。"""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
            and node.func.attr == "compile" and node.args:
        first = node.args[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            return first.value
    return None


def _engine_ast(path: pathlib.Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    consts: dict[str, str | None] = {}
    funcs: set[str] = set()
    fields: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            funcs.add(node.name)
        elif isinstance(node, ast.ClassDef) and node.name == "Identity":
            fields = [
                t.target.id for t in node.body
                if isinstance(t, ast.AnnAssign) and isinstance(t.target, ast.Name)
            ]
        elif isinstance(node, ast.Assign):
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id.isupper():
                consts[target.id] = _re_pattern(node.value)
    return consts, funcs, fields


# ---- byline 快照对照 ----

_BYLINE_CORPUS = [
    "作者：刘慈欣",
    "刘慈欣 著",
    "by Arthur Conan Doyle",
    "简介：这是一段文案",
    "作者: 某某\n正文内容",
    "",
    "   ",
    "沈青梧 著\n第二章",
    "第4章 与金漪合作",
    "作者：第4章 与金漪合作",
]


def test_byline_snapshot_parity():
    n1 = _load_module(_N1 / "byline.py")
    if n1 is None:
        pytest.skip("NCM1 byline 快照缺失")
    for name in ("_AUTHOR_COLON", "_AUTHOR_ZHU", "_BY_INLINE", "_BAD_NAME"):
        n1_re = n1[name]
        n2_re = getattr(recognition, name)
        assert n1_re.pattern == n2_re.pattern, name
        assert n1_re.flags == n2_re.flags, name
    for text in _BYLINE_CORPUS:
        assert n1["extract_author_byline"](text) == recognition.extract_author_byline(text), repr(text)


# ---- naming 快照对照 ----

_SANITIZE_CASES = ["三体", "A/B 书", "   书名  ", "a:b*c", ""]
_AUTHORS_CASES = ["甲、乙/丙&丁", "", "单人作者"]
_STRIP_CASES = [
    "三体（更20）.txt", "三体（完结）.txt", "（番外）.txt",
    "某书（连载中）.epub", "",
]
_BUILD_CASES = [("三体", "刘慈欣"), ("某书", ""), ("  书名  ", "作者/甲")]
_VERSIONED_CASES = [
    ("三体", "刘慈欣", ["番外"]),
    ("某书", "", ["更21", "番外"]),
    ("无字", "无人", []),
]


def test_naming_snapshot_parity():
    n1 = _load_module(_N1 / "naming.py")
    if n1 is None:
        pytest.skip("NCM1 naming 快照缺失")
    assert n1["MAX_BASE_LEN"] == naming_rules.MAX_BASE_LEN
    for name in ("INVALID_CHARS_RE", "SPACE_RE", "VERSION_TAG_RE"):
        assert n1[name].pattern == getattr(naming_rules, name).pattern, name
        assert n1[name].flags == getattr(naming_rules, name).flags, name

    for text in _SANITIZE_CASES:
        assert n1["sanitize"](text) == naming_rules.sanitize(text), repr(text)
    for text in _AUTHORS_CASES:
        assert n1["authors_to_text"](text) == naming_rules.authors_to_text(text), repr(text)
    for text in _STRIP_CASES:
        assert n1["strip_version_tags"](text) == naming_rules.strip_version_tags(text), repr(text)
    for title, author in _BUILD_CASES:
        assert n1["build_name"](title, author) == naming_rules.build_name(title, author), (title, author)
    for title, author, tags in _VERSIONED_CASES:
        assert n1["versioned_name"](title, author, tags) == naming_rules.versioned_name(
            title, author, tags), (title, author, tags)


# ---- titleclean 快照对照 ----

_TITLE_CASES = [
    ("未识别_三体", ""),
    ("《三体》", ""),
    ("三体 by 刘慈欣", "刘慈欣"),
    ("三体[娱乐圈]", ""),
    ("三体（甜文 穿书 快穿）", ""),
    ("三体（正文带句子的说明）", ""),
    ("某书|另一版", ""),
    ("", ""),
    ("番外篇", ""),
    ("囚", ""),
    ("三体（番外）", ""),
    ("佚名_白夜行 by 东野圭吾", "东野圭吾"),
]


def test_titleclean_snapshot_parity():
    n1 = _load_module(_N1 / "titleclean.py")
    if n1 is None:
        pytest.skip("NCM1 titleclean 快照缺失")
    assert n1["KEEP_TAGS"] == title_clean.KEEP_TAGS
    assert n1["TAG_WORDS"] == title_clean.TAG_WORDS
    for name in ("_PREFIX_RE", "_BY_RE", "_TAIL_RE", "_BOOK_MARK"):
        assert n1[name].pattern == getattr(title_clean, name).pattern, name
        assert n1[name].flags == getattr(title_clean, name).flags, name
    for title, author in _TITLE_CASES:
        assert n1["clean_title"](title, author) == title_clean.clean_title(title, author), (title, author)


# ---- 识别引擎符号 / 字段 / 规则常量清单对照 ----

def test_identify_engine_ast_parity():
    n1_path = _N1 / "identify.py"
    if not n1_path.exists():
        pytest.skip("NCM1 identify 快照缺失")
    n1_consts, n1_funcs, n1_fields = _engine_ast(n1_path)
    n2_consts, n2_funcs, n2_fields = _engine_ast(pathlib.Path(engine.__file__))

    assert n1_funcs == n2_funcs
    assert n1_fields == n2_fields
    assert set(n1_consts) == set(n2_consts)
    for name in n1_consts:
        assert n1_consts[name] == n2_consts[name], name
