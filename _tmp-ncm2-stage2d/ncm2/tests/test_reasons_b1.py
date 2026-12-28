"""B1 功能 A：待整理原因九类细分归类（只读）隔离验收测试。

覆盖：
- 九类固定枚举与 NCM1 固定排序逐项核对；
- 自由文本切分 / 归类 / 去重 / 顺序 / 空原因 / 异常输入；
- NCM2 五类结构化标记到九类的映射：已知标记归类、未知标记落其他原因并保留原始标记、
  多标记去重、空输入；
- 汇总计数与扫尾档位识别。

不写数据库、不修改原始标记；只校验内存派生结果。
"""

from __future__ import annotations

import pytest

from ncm2.library import models, reasons


def test_nine_categories_and_order_match_ncm1():
    expected = [
        reasons.CATEGORY_AUTHOR, reasons.CATEGORY_VERSION, reasons.CATEGORY_TITLE,
        reasons.CATEGORY_STATUS, reasons.CATEGORY_NAME, reasons.CATEGORY_EXTRA,
        reasons.CATEGORY_INCOMPLETE, reasons.CATEGORY_SAME, reasons.CATEGORY_OTHER,
    ]
    assert reasons.ORDER == expected
    assert set(reasons.ORDER) == {
        reasons.CATEGORY_AUTHOR, reasons.CATEGORY_TITLE, reasons.CATEGORY_VERSION,
        reasons.CATEGORY_STATUS, reasons.CATEGORY_NAME, reasons.CATEGORY_EXTRA,
        reasons.CATEGORY_INCOMPLETE, reasons.CATEGORY_SAME, reasons.CATEGORY_OTHER,
    }


def test_split_reasons_semicolon_only():
    assert reasons.split_reasons("作者缺失；版本差异待确认：章节 300，字数 12 万") == [
        "作者缺失", "版本差异待确认：章节 300，字数 12 万",
    ]
    assert reasons.split_reasons("") == []
    assert reasons.split_reasons("  ") == [""]


def test_category_of_free_text():
    assert reasons.category_of("作者缺失（允许留空，不猜测）") == reasons.CATEGORY_AUTHOR
    assert reasons.category_of("疑似同一本书，待查重") == reasons.CATEGORY_SAME
    assert reasons.category_of("结尾残缺，待补全") == reasons.CATEGORY_INCOMPLETE
    assert reasons.category_of("版本差异：新文件更完整") == reasons.CATEGORY_VERSION
    assert reasons.category_of("无法确定书名") == reasons.CATEGORY_TITLE
    assert reasons.category_of("完结状态冲突") == reasons.CATEGORY_STATUS
    assert reasons.category_of("文件名乱码，编码异常") == reasons.CATEGORY_NAME
    assert reasons.category_of("疑似独立番外") == reasons.CATEGORY_EXTRA
    assert reasons.category_of("其它杂项原因") == reasons.CATEGORY_OTHER


def test_categories_of_dedup_in_fixed_order():
    cats = reasons.categories_of("作者缺失；版本差异：新文件更完整；疑似同一本书")
    # 固定顺序：作者缺失 → 版本差异 → 疑似重复
    assert cats == [
        reasons.CATEGORY_AUTHOR, reasons.CATEGORY_VERSION, reasons.CATEGORY_SAME,
    ]


def test_categories_of_empty_falls_back_to_other():
    assert reasons.categories_of("") == [reasons.CATEGORY_OTHER]
    assert reasons.categories_of("   ") == [reasons.CATEGORY_OTHER]


def test_categories_of_unknown_input_safe():
    # 异常输入（None / 非字符串）不抛错；空口径落其他原因。
    assert reasons.categories_of(None) == [reasons.CATEGORY_OTHER]  # type: ignore[arg-type]
    assert reasons.categories_of("没有任何已知关键词") == [reasons.CATEGORY_OTHER]


def test_drop_category_keeps_other_reasons_and_their_tail():
    text = "作者缺失；版本差异：新文件更完整（章节或字数更多）；书名待定"
    # 按分类整条删版本差异，对比结论半句一并随版本条目移除，不留僵尸原因。
    kept = reasons.drop_category(text, reasons.CATEGORY_VERSION)
    assert "版本差异" not in kept
    assert "新文件更完整" not in kept
    assert "作者缺失" in kept and "书名待定" in kept
    # 删空返回空串；空输入安全。
    assert reasons.drop_category("作者缺失", reasons.CATEGORY_AUTHOR) == ""
    assert reasons.drop_category("", reasons.CATEGORY_AUTHOR) == ""


@pytest.mark.parametrize(
    "marker, expected",
    [
        (models.PENDING_REASON_AUTHOR, (reasons.CATEGORY_AUTHOR,)),
        (models.PENDING_REASON_TITLE, (reasons.CATEGORY_TITLE,)),
        (models.PENDING_REASON_COMPLETION, (reasons.CATEGORY_STATUS,)),
        (models.PENDING_REASON_OTHER, (reasons.CATEGORY_OTHER,)),
    ],
)
def test_marker_mapping_single(marker: str, expected: tuple[str, ...]):
    assert reasons.categories_for_markers([marker]) == expected


def test_candidate_alone_falls_to_other():
    # 通用候选标记只说明处于候选待决议状态，不单独证明版本差异或疑似重复；
    # 单独出现时只能归入「其他原因」，不得额外增加版本差异 / 疑似重复。
    assert reasons.categories_for_markers([models.PENDING_REASON_CANDIDATE]) == (
        reasons.CATEGORY_OTHER,
    )


def test_candidate_with_known_markers_does_not_add_version_or_same():
    # 候选标记与其他已知标记同时出现时，只按其他可靠证据归类；
    # 候选本身不凭状态额外推出版本差异 / 疑似重复。
    cats = reasons.categories_for_markers([
        models.PENDING_REASON_AUTHOR,
        models.PENDING_REASON_CANDIDATE,
        models.PENDING_REASON_TITLE,
        models.PENDING_REASON_CANDIDATE,
    ])
    assert cats == (reasons.CATEGORY_AUTHOR, reasons.CATEGORY_TITLE)
    assert reasons.CATEGORY_VERSION not in cats
    assert reasons.CATEGORY_SAME not in cats


def test_version_and_same_have_no_marker_source():
    # 当前五类结构化标记中没有能区分版本差异 / 疑似重复的独立字段；
    # 这两类归入无标记来源集合，不得由候选状态反推。
    assert reasons.CATEGORY_VERSION in reasons.CATEGORIES_WITHOUT_MARKER
    assert reasons.CATEGORY_SAME in reasons.CATEGORIES_WITHOUT_MARKER


def test_unknown_marker_falls_back_to_other_keeps_marker():
    cats = reasons.categories_for_markers(["未知标记 X"])
    assert cats == (reasons.CATEGORY_OTHER,)


def test_empty_markers_fallback_other():
    assert reasons.categories_for_markers([]) == (reasons.CATEGORY_OTHER,)
    assert reasons.categories_for_markers(()) == (reasons.CATEGORY_OTHER,)


def test_summarize_marker_groups():
    groups = [
        [models.PENDING_REASON_AUTHOR],
        [models.PENDING_REASON_CANDIDATE, models.PENDING_REASON_AUTHOR],
        [models.PENDING_REASON_TITLE],
    ]
    counts = reasons.summarize_marker_groups(groups)
    assert counts[reasons.CATEGORY_AUTHOR] == 2
    assert counts.get(reasons.CATEGORY_VERSION, 0) == 0
    assert counts.get(reasons.CATEGORY_SAME, 0) == 0
    assert counts[reasons.CATEGORY_TITLE] == 1


def test_scan_kind():
    assert reasons.scan_kind("结尾残缺，待补全") == reasons.SCAN_BROKEN
    assert reasons.scan_kind("结尾截断，待重传") == reasons.SCAN_CUT
    assert reasons.scan_kind("完结状态待定：疑似已完结") == reasons.SCAN_MAYBE
    assert reasons.scan_kind("作者待补") is None
