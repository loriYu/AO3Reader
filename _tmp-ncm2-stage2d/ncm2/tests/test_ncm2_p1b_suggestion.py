"""NCM2-P1-B 只读候选建议测试（D 组）。

对应验收项：
- D1：文件名书名 / 作者拆分候选；
- D2：归一候选不覆盖原始值；
- D3：旧标签 JSON 结构容错解析。

口径：原始 ``title / author / platform`` 不被覆盖；建议与原值分列；
``detect_completion`` 三值行为不改；不接入 byline / titleclean 遗留模块。
"""

from __future__ import annotations

from ncm2.rules import suggestion


def test_d1_filename_title_author_split():
    result = suggestion.suggest("木更木更《默脉》.txt", "正文内容")
    title = result["title"]
    author = result["author"]
    assert title["original"] == "默脉"
    assert author["original"] == "木更木更"
    # 拆分候选均为待确认线索。
    assert title["needs_confirm"] is True
    assert author["needs_confirm"] is True


def test_d2_normalized_candidate_does_not_overwrite_original():
    result = suggestion.suggest(
        "某作者《某书名》.txt", "正文", existing_platform="番茄小说"
    )
    platform = result["platform"]
    # 原始平台保留，归一值单列候选，不回写原值。
    assert platform["original"] == "番茄小说"
    assert platform["normalized"] == "番茄"

    title = result["title"]
    author = result["author"]
    assert title["candidate"]
    assert author["candidate"]


def test_d3_tags_legacy_json_tolerant():
    result = suggestion.suggest(
        "书名.txt", "正文",
        existing_tags='[{"g": "其他", "t": "快穿"}]',
    )
    tags = result["tags"]
    assert any(t["t"] == "快穿" for t in tags["parsed"])


def test_d3_tags_plain_list_string_tolerant():
    result = suggestion.suggest("书名.txt", "正文", existing_tags='["快穿", "娱乐圈"]')
    assert {t["t"] for t in result["tags"]["parsed"]} == {"快穿", "娱乐圈"}


def test_d3_tags_invalid_json_and_none():
    bad = suggestion.suggest("书名.txt", "正文", existing_tags="not a json {{{")
    assert bad["tags"]["parsed"] == []
    none_result = suggestion.suggest("书名.txt", "正文", existing_tags=None)
    assert none_result["tags"]["parsed"] == []


def test_d3_completion_kept_three_value_semantics():
    result = suggestion.suggest("书名.txt", "正文")
    assert result["completion"]["value"] in {"已完结", "未完结", "未知"}


def test_d3_no_byline_titleclean_branch():
    # 本批不接入 byline / titleclean；建议结果仅由复用模块产出，结构键齐全。
    result = suggestion.suggest("书名.txt", "正文")
    for key in ("filename", "title", "author", "platform", "tags", "summary_diagnosis", "completion", "title_leads"):
        assert key in result
