"""待确认原因归类：待确认中心靠它做分类筛选和汇总。"""
from __future__ import annotations

from novelcloud.modules.reasons import (
    CATEGORY_AUTHOR,
    CATEGORY_INCOMPLETE,
    CATEGORY_NAME,
    CATEGORY_OTHER,
    CATEGORY_STATUS,
    CATEGORY_TITLE,
    CATEGORY_VERSION,
    categories_of,
    category_of,
    short_note,
    split_reasons,
    summarize,
)


def test_split_reasons_keeps_comma_inside():
    text = "作者缺失（允许留空，不猜测）；版本差异待确认：字符数 12 万，章节 300"
    parts = split_reasons(text)
    assert parts[0] == "作者缺失（允许留空，不猜测）"
    # 逗号是原因正文的一部分，不该被切开
    assert parts[1].startswith("版本差异待确认")


def test_single_reason_categories():
    assert category_of("作者缺失（允许留空，不猜测）") == CATEGORY_AUTHOR
    assert category_of("无法确定书名") == CATEGORY_TITLE
    assert category_of("状态冲突：文件名标着「更12」却又写了完结") == CATEGORY_STATUS
    assert category_of("版本差异待确认：新版多 322 章") == CATEGORY_VERSION
    assert category_of("乱码文件名，已按拼音还原") == CATEGORY_NAME
    assert category_of("结尾残缺，待补全或重传") == CATEGORY_INCOMPLETE
    assert category_of("结尾截断，待补全或重传") == CATEGORY_INCOMPLETE
    assert category_of("从回收站恢复时重命名了") == CATEGORY_OTHER


def test_version_explanation_fragments_stay_in_version_category():
    # 版本差异原因会用「；」追加对比结论，这些片段不能掉进「其他原因」
    for text in (
        "新文件更完整（章节或字数更多）",
        "新文件章节明显少于现有版本，疑似缺失",
        "新文件字数明显少于现有版本",
        "两者差异不大，无法自动判断，建议人工确认",
    ):
        assert category_of(text) == CATEGORY_VERSION
    full = (
        "版本差异待比对：已完结·无更号 → 未完结·更151；"
        "新文件更完整（章节或字数更多）"
    )
    assert categories_of(full) == [CATEGORY_VERSION]


def test_multi_reason_book_belongs_to_several_categories():
    text = "作者缺失；版本差异待确认：字符数差 3 万"
    assert categories_of(text) == [CATEGORY_AUTHOR, CATEGORY_VERSION]


def test_empty_reason_still_lands_in_other():
    # 原因被「重新识别」剪空、书却仍停在待确认时，必须归到某一类，
    # 否则它在按原因筛选的界面上哪儿都点不到，用户会以为书被弄丢了
    assert categories_of("") == [CATEGORY_OTHER]
    assert short_note("").startswith("原因未记录")


def test_summarize_counts_by_category():
    texts = [
        "作者缺失",
        "作者缺失；版本差异待确认：字符数差 3 万",
        "无法确定书名",
    ]
    counts = summarize(texts)
    assert counts[CATEGORY_AUTHOR] == 2
    assert counts[CATEGORY_VERSION] == 1
    assert counts[CATEGORY_TITLE] == 1
    assert CATEGORY_STATUS not in counts
