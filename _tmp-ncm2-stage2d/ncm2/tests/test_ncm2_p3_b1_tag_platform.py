"""NCM2-P3-B-1：G1 标签体系 + G3 来源平台三级识别纯函数快照对照测试。

对照 NCM1 固定 SHA ``eaa3665830a91b8944e3c68ff9f96152f7ec4eb4``：

- ``modules/tagging.py``：TAXONOMY / ALIAS / TAG_GROUP / GROUP_ORDER / PATTERNS /
  BL_TAGS / 全部正则常量与 ``extract_tags`` / ``summary_of`` / ``ending_ambiguous``
  / ``normalize_manual`` / ``as_json`` / ``parse_json`` 逐项一致；
- ``modules/source_platform.py``：16 个标准平台名、别名表与三级识别顺序一致。

N1 规则对象由固定快照 AST/exec 加载（广告清洗依赖注入 N2 既有纯函数镜像），
不手写复制 N1 预期规则值。快照缺失时对应用例 ``pytest.skip``。
"""

from __future__ import annotations

import ast
import json
import pathlib
import re

import pytest

from ncm2.library.ingest import source_platform, tag_taxonomy
from ncm2.rules import ad_diagnosis

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_N1_TAG = _ROOT / "_tmp-ncm1-source-audit" / "source" / "novelcloud" / "modules" / "tagging.py"
_N1_PLATFORM = _ROOT / "_tmp-ncm1-source-audit" / "source" / "novelcloud" / "modules" / "source_platform.py"


def _load_n1_tag():
    """AST 加载 N1 tagging 规则段，广告清洗依赖注入 N2 既有纯函数镜像。"""
    if not _N1_TAG.exists():
        return None
    tree = ast.parse(_N1_TAG.read_text(encoding="utf-8"))
    ns: dict[str, object] = {
        "re": re,
        "json": json,
        "CODE_SPAN": ad_diagnosis.CODE_SPAN,
        "HOMOPHONE_AD": ad_diagnosis.HOMOPHONE_AD,
        "LABEL_SPAN": ad_diagnosis.LABEL_SPAN,
        "SITE_META": ad_diagnosis.SITE_META,
        "clean_head": tag_taxonomy.clean_head,
        "is_ad_line": tag_taxonomy.is_ad_line,
        "is_body_ad_line": tag_taxonomy.is_body_ad_line,
        "normalize_digits": ad_diagnosis.normalize_digits,
        "strip_ad_spans": tag_taxonomy.strip_ad_spans,
        "strip_meta_prefix": ad_diagnosis.strip_meta_prefix,
    }
    for node in tree.body:
        if isinstance(node, (ast.ImportFrom, ast.Import)):
            continue
        exec(compile(ast.Module(body=[node], type_ignores=[]), "<n1-tag>", "exec"), ns)
    return ns


def _load_n1_platform():
    if not _N1_PLATFORM.exists():
        return None
    tree = ast.parse(_N1_PLATFORM.read_text(encoding="utf-8"))
    ns: dict[str, object] = {"re": re}
    for node in tree.body:
        if isinstance(node, (ast.ImportFrom, ast.Import)):
            continue
        exec(compile(ast.Module(body=[node], type_ignores=[]), "<n1-plat>", "exec"), ns)
    return ns


# ---------------- 常量逐项对照 ----------------


def test_taxonomy_full_parity():
    n1 = _load_n1_tag()
    if n1 is None:
        pytest.skip("N1 tagging.py 快照缺失")
    assert n1["TAXONOMY"] == tag_taxonomy.TAXONOMY
    assert n1["ALIAS"] == tag_taxonomy.ALIAS
    assert n1["TAG_GROUP"] == tag_taxonomy.TAG_GROUP
    assert n1["GROUP_ORDER"] == tag_taxonomy.GROUP_ORDER
    assert n1["BL_TAGS"] == tag_taxonomy.BL_TAGS


def test_patterns_parity():
    n1 = _load_n1_tag()
    if n1 is None:
        pytest.skip("N1 tagging.py 快照缺失")
    assert len(n1["PATTERNS"]) == len(tag_taxonomy.PATTERNS)
    for idx, (p1, tag1) in enumerate(n1["PATTERNS"]):
        p2, tag2 = tag_taxonomy.PATTERNS[idx]
        assert p1.pattern == p2.pattern, idx
        assert p1.flags == p2.flags, idx
        assert tag1 == tag2, idx


_REGEX_CONSTS = (
    "NOISE_RE", "BODY_RE", "BRACKET_RE", "SPLIT", "_DOMAIN_RE", "_NOISE_TOKEN_RE",
    "_HAN_RE", "_ENDING_MEME_RE", "_ENDING_NEG_RE", "_NEG_TAG_RE", "ENDING_AMBIG_RE",
    "SUM_RE", "NOISE_LINE",
)


def test_regex_constants_parity():
    n1 = _load_n1_tag()
    if n1 is None:
        pytest.skip("N1 tagging.py 快照缺失")
    for name in _REGEX_CONSTS:
        p1, p2 = n1[name], getattr(tag_taxonomy, name)
        assert p1.pattern == p2.pattern, name
        assert p1.flags == p2.flags, name
    assert n1["_CLASS_LINE_MIN"] == tag_taxonomy._CLASS_LINE_MIN


# ---------------- G1 函数输出对照 ----------------


_PARITY_CORPUS = [
    ("", "", ""),
    ("内容标签：1V1 / 甜文 / 生子", "【ABO 娱乐圈】", ""),
    ("内容标签：校园 暗恋 双向救赎 强强", "《书名》作者 张三", ""),
    ("【先婚后爱｜双向暗恋】【ABO/生子/追妻火葬场】", "", ""),
    ("欢迎来到晋江文学城\n群号 123456789\n加v：abc123", "", ""),
    ("he 美学", "【be 线】", ""),
    ("非be 不是be", "", ""),
    ("非西幻 不是性转 无吸血鬼", "", ""),
    ("三种结局 双 CP 番外可能 he", "", ""),
    ("the heart of her", "", ""),
    ("beer  hell  sheet", "", ""),
    ("文案：\n\n" + "这是一段很长的正文文案，用来测试简介截取长度与广告行剥离行为，" * 8,
     "【长佩】", ""),
    ("", "", "吐槽：非西幻 避雷女穿男"),
    ("内容标签：无CP 末世 异能 团宠", "", "番外 he 开放结局"),
]


def test_extract_tags_parity():
    n1 = _load_n1_tag()
    if n1 is None:
        pytest.skip("N1 tagging.py 快照缺失")
    for head, original, summary in _PARITY_CORPUS:
        assert n1["extract_tags"](head, original, summary) == \
            tag_taxonomy.extract_tags(head, original, summary), (head, original)


def test_summary_of_parity():
    n1 = _load_n1_tag()
    if n1 is None:
        pytest.skip("N1 tagging.py 快照缺失")
    for head, _, _ in _PARITY_CORPUS:
        assert n1["summary_of"](head) == tag_taxonomy.summary_of(head), repr(head)


def test_ending_ambiguous_parity():
    n1 = _load_n1_tag()
    if n1 is None:
        pytest.skip("N1 tagging.py 快照缺失")
    for head, _, summary in _PARITY_CORPUS:
        assert n1["ending_ambiguous"](head, summary) == \
            tag_taxonomy.ending_ambiguous(head, summary)


_MANUAL_CORPUS = ["1V1、甜文 生子", "不认识的标签", "HE", "", "ABO 娱乐圈 未知词"]


def test_normalize_manual_parity():
    n1 = _load_n1_tag()
    if n1 is None:
        pytest.skip("N1 tagging.py 快照缺失")
    for raw in _MANUAL_CORPUS:
        assert n1["normalize_manual"](raw) == tag_taxonomy.normalize_manual(raw), raw


def test_json_roundtrip_parity():
    n1 = _load_n1_tag()
    if n1 is None:
        pytest.skip("N1 tagging.py 快照缺失")
    samples = [
        [],
        [{"g": "结局向", "t": "HE"}],
        [{"g": "亲密戏份", "t": "1V1"}, {"g": "文风氛围", "t": "甜文"}],
    ]
    for tags in samples:
        assert n1["as_json"](tags) == tag_taxonomy.as_json(tags)
        raw = n1["as_json"](tags)
        assert n1["parse_json"](raw) == tag_taxonomy.parse_json(raw)
    # 容错：空 / 非法 / 字符串列表
    for raw in ("", None, "not json", json.dumps([{"t": "HE"}]), json.dumps(["BE"])):
        assert n1["parse_json"](raw) == tag_taxonomy.parse_json(raw), repr(raw)


# ---------------- G1 行为专项 ----------------


def test_he_be_oe_substring_false_positive():
    """he/be/oe 只走词边界正则；普通英文单词不得被误判成结局向。"""
    for word in ("the", "she", "her", "heart", "hell", "beer", "sheet", "roe", "foe"):
        tags = tag_taxonomy.extract_tags(word, "", "")
        assert not [t for t in tags if t["t"] in {"HE", "BE", "OE"}], word


def test_he_be_oe_boundary_words_match():
    assert tag_taxonomy.extract_tags("内容标签：HE", "", "") == [{"g": "结局向", "t": "HE"}]
    assert tag_taxonomy.extract_tags("内容标签：BE", "", "") == [{"g": "结局向", "t": "BE"}]
    assert tag_taxonomy.extract_tags("内容标签：OE", "", "") == [{"g": "结局向", "t": "OE"}]


def test_summary_limit_and_ad_strip():
    # 纯函数层不带手工关键词库：站点群号行 / 垃圾行按既有规则剥离，
    # 句内群号/圈号串由 _strip_inline_ad 片段抠除；行为与 N1 固定快照一致。
    head = "广告群号 123456789\n" + "正文文案。" * 200
    summary = tag_taxonomy.summary_of(head, limit=300)
    assert len(summary) <= 300
    assert "123456789" not in summary


# ---------------- G3 平台对照 ----------------


def test_platform_aliases_parity():
    n1 = _load_n1_platform()
    if n1 is None:
        pytest.skip("N1 source_platform.py 快照缺失")
    assert list(n1["PLATFORM_ALIASES"].keys()) == list(source_platform.PLATFORM_ALIASES.keys())
    for std, aliases in n1["PLATFORM_ALIASES"].items():
        assert source_platform.PLATFORM_ALIASES[std] == aliases
    assert len(source_platform.PLATFORM_ALIASES) == 16


def test_all_platform_aliases_hit():
    for std, aliases in source_platform.PLATFORM_ALIASES.items():
        for alias in aliases:
            assert source_platform.detect_source(filename=f"【{alias}】书.txt") == std, alias


def test_platform_priority_filename_first():
    # 文件名命中压过包名/目录名/正文水印
    assert source_platform.detect_source("【海棠】书.txt", "长佩打包.zip", "晋江水印", "17K") == "海棠"
    # 包名/目录名压过正文
    assert source_platform.detect_source("书.txt", "长佩打包.zip", "晋江水印", "17K") == "长佩"
    # 正文 tail 压过 head
    assert source_platform.detect_source("书.txt", "", "晋江水印", "AO3 镜像") == "AO3"
    assert source_platform.detect_source("书.txt", "", "Lofter 乐乎", "") == "Lofter"


def test_platform_unknown_not_guess():
    # 题材/作者/文风线索不得被猜成平台；无线索返回空串
    assert source_platform.detect_source("娱乐圈甜文.txt", "", "现代 校园 甜宠", "") == ""
    assert source_platform.detect_source("", "", "", "") == ""
    assert source_platform.detect_source("未知站点 小说", "无关目录", "无水印", "无水印") == ""


def test_platform_parity_corpus():
    n1 = _load_n1_platform()
    if n1 is None:
        pytest.skip("N1 source_platform.py 快照缺失")
    corpus = [
        ("【海棠】书.txt", "", "", ""),
        ("书.txt", "长佩打包.zip", "", ""),
        ("书.txt", "", "欢迎来到晋江文学城", ""),
        ("书.txt", "", "", "17K 网"),
        ("Popo 啵啵", "", "", ""),
        ("书.txt", "", "archive of our own", ""),
        ("未知.txt", "无关", "现代甜宠", "校园"),
    ]
    for row in corpus:
        assert n1["detect_source"](*row) == source_platform.detect_source(*row), row


# ---------------- 副作用静态核验 ----------------


def test_new_modules_no_side_effect_imports():
    """新模块不得引入 DB / 文件写入 / 网络 / 子进程依赖。"""
    forbidden = {"os", "sys", "socket", "http", "urllib", "sqlalchemy", "orm", "subprocess"}
    for rel in ("tag_taxonomy.py", "source_platform.py"):
        path = pathlib.Path(__file__).resolve().parents[1] / "src" / "ncm2" / \
            "library" / "ingest" / rel
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    assert root not in forbidden, (rel, alias.name)
            elif isinstance(node, ast.ImportFrom):
                root = (node.module or "").split(".")[0]
                assert root not in forbidden, (rel, node.module)
        # 不得直接 open() 写文件
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id != "open", rel


# ---------------- 既有结构解析回归（tags.py / normalize.py 调用方不受影响） ----------------


def test_existing_tags_api_intact():
    from ncm2.library import tags
    assert tags.DEFAULT_GROUP == "其他"
    parsed = tags.parse_tags('[{"g": "结局向", "t": "HE"}]')
    assert tags.serialize_tags(parsed)
    assert tags.tags_equal(parsed, tags.parse_tags(tags.serialize_tags(parsed)))


def test_existing_normalize_platform_intact():
    from ncm2.library.ingest import normalize
    known = normalize.normalize_platform("晋江")
    assert known.standard == "晋江"
    unknown = normalize.normalize_platform("不存在的站点")
    assert not unknown.known
