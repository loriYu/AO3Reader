"""B2-b/1 识别 · 清洗 · 命名纯引擎隔离测试（对齐 NCM1 固定 SHA eaa36658）。

覆盖：中文数字 / 字数统计、文内署名提取、文件名规范化、书名清洗建议。
纯函数：不访问数据库、文件系统、Qt、网络；不写库、不改名。
"""

from __future__ import annotations

from ncm2.library.ingest import naming_rules, recognition, title_clean


# ---- cn_to_int / text_units ----

def test_cn_to_int_digits_and_chinese():
    assert recognition.cn_to_int("3") == 3
    assert recognition.cn_to_int("一") == 1
    assert recognition.cn_to_int("十二") == 12
    assert recognition.cn_to_int("一百零五") == 105
    assert recognition.cn_to_int("二十三") == 23
    assert recognition.cn_to_int("１０") == 10  # 全角
    assert recognition.cn_to_int("") is None
    assert recognition.cn_to_int("abc") is None


def test_text_units_counts():
    chars, no_space, chinese, effective = recognition.text_units("Hello 你好世界")
    assert chars == 10
    assert no_space == 9
    assert chinese == 4
    assert effective == 5  # 4 汉字 + 1 英文词


# ---- byline ----

def test_byline_author_colon():
    body = "作者：指尖的咏叹调\n第一章 正文"
    assert recognition.extract_author_byline(body) == "指尖的咏叹调"


def test_byline_zhu_line_tail():
    body = "第一章 正文\n\n余华 著"
    assert recognition.extract_author_byline(body) == "余华"


def test_byline_by_inline_after_chinese():
    body = "荔枝柿隐 by 北唐羽惜"
    assert recognition.extract_author_byline(body) == "北唐羽惜"


def test_byline_rejects_bad_name_and_empty():
    assert recognition.extract_author_byline("") == ""
    assert recognition.extract_author_byline("简介：这是一段文案\n标签") == ""
    assert recognition.extract_author_byline("www.example.com 作者：") == ""


# ---- naming ----

def test_sanitize_strips_invalid_chars():
    assert naming_rules.sanitize('a/b\\c:d*e?f"g<h>i|j') == "a b c d e f g h i j"
    assert naming_rules.sanitize("  三体  ") == "三体"


def test_authors_to_text_merges_and_limits():
    assert naming_rules.authors_to_text("甲、乙，丙/丁") == "甲、乙、丙"


def test_strip_version_tags_keeps_extra():
    assert naming_rules.strip_version_tags("三体 - 刘慈欣（完结）.txt") == "三体 - 刘慈欣.txt"
    assert naming_rules.strip_version_tags("某书（更12）.txt") == "某书.txt"
    # 番外 / 精校版标签保留，不被当纯版本标记剥掉
    kept = naming_rules.strip_version_tags("某书（番外）.txt")
    assert "番外" in kept


def test_build_name_and_versioned():
    assert naming_rules.build_name("三体", "刘慈欣") == "三体 - 刘慈欣.txt"
    assert naming_rules.build_name("无名") == "无名.txt"
    v = naming_rules.versioned_name("三体", "刘慈欣", ["精校版"])
    assert v.endswith(".txt") and "精校版" in v


# ---- title_clean ----

def test_clean_title_strips_prefix_and_tail_tags():
    title, notes, risk = title_clean.clean_title("未识别_三体 [穿越] （完结）")
    assert title == "三体"
    assert risk == "low"
    assert any("前缀" in n for n in notes)


def test_clean_title_keeps_extra_tag():
    title, _, _ = title_clean.clean_title("折枝（番外）")
    assert title == "折枝（番外）"


def test_clean_title_keeps_book_mark_content():
    title, _, _ = title_clean.clean_title("《九万字》")
    assert title == "九万字"


def test_clean_title_high_risk_on_pipe_and_keeps_empty():
    _, _, risk = title_clean.clean_title("上册｜下册 对照")
    assert risk == "high"
    title, notes, risk = title_clean.clean_title("")
    assert title == "" and risk == "high" and notes == []


def test_clean_title_by_author_residue_only_when_author_matches():
    # 作者名对得上才切 by 残留
    title, notes, _ = title_clean.clean_title("荔枝柿隐 by 北唐羽惜", "北唐羽惜")
    assert title == "荔枝柿隐"
    assert any("by" in n for n in notes)


# ---- mojibake passthrough ----

def test_looks_mojibake_false_for_plain_text():
    assert recognition.looks_mojibake("") is False
    assert recognition.looks_mojibake("普通中文书名") is False
    assert recognition.looks_mojibake("plain ascii title") is False
    assert recognition.decode_inline("「普通片段」") == "「普通片段」"
