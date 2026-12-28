"""B2-b/2 文件名身份解析引擎隔离测试（对齐 NCM1 固定 SHA eaa36658 identify.py）。

纯函数：不访问数据库、文件系统（除 Path 处理）、Qt、网络；不写库、不改名。
"""

from __future__ import annotations

from ncm2.library.ingest import identify as idm


def test_parse_title_author_separator():
    ident = idm.parse_filename("三体 - 刘慈欣.txt")
    assert ident.title == "三体"
    assert ident.author == "刘慈欣"
    assert ident.completion == "未知"
    assert ident.title_source == "文件名"


def test_parse_by_inline_author():
    ident = idm.parse_filename("荔枝柿隐by北唐羽惜.txt")
    assert ident.title == "荔枝柿隐"
    assert ident.author == "北唐羽惜"


def test_parse_status_complete_from_bracket():
    ident = idm.parse_filename("某书 [穿越] （完结）.txt")
    assert ident.title == "某书"
    assert ident.completion == "已完结"
    assert "完结" in ident.status_tags


def test_parse_update_seq_marks_ongoing():
    ident = idm.parse_filename("某书 更12.txt")
    assert ident.update_seq == 12
    assert ident.completion == "未完结"
    assert "连载中" in ident.status_tags


def test_parse_volume_label():
    ident = idm.parse_filename("第八卷 第一章.txt")
    assert ident.volume_label
    assert ident.volume_index == 8
    assert "第八卷" not in ident.title


def test_parse_strips_unrecognized_prefix():
    ident = idm.parse_filename("未识别_某书 [穿越] （完结）.txt")
    assert ident.title == "某书"


def test_meta_fills_missing_fields():
    # 文件名剥完标签后书名落空，才用内部元数据补（NCM1：文件名优先）。
    parse = idm.FileParse(ok=True, meta_title="内书名", meta_author="内作者")
    ident = idm.identify("《》.txt", parse)
    assert ident.title == "内书名"
    assert ident.author == "内作者"
    assert ident.title_source == "内部元数据"


def test_context_completion_conflict_needs_confirm():
    parse = idm.FileParse(ok=True)
    ident = idm.identify("某书.txt", parse, context={"archives": ["某书合集 完结.zip"]})
    assert ident.completion == "已完结"
    assert not ident.needs_confirm  # 文件名无状态，包名一致，不冲突


def test_context_completion_conflict_flagged():
    ident = idm.identify("某书 连载中.txt", idm.FileParse(ok=True),
                         context={"archives": ["某书 完结.zip"]})
    assert ident.needs_confirm
    assert any("冲突" in r for r in ident.reasons)


def test_name_rule_capture_match():
    rule = {"pattern": r"(?P<title>.+) - (?P<author>.+)\.txt"}
    ident = idm.parse_filename("三体 - 刘慈欣.txt", name_rule=rule)
    assert ident.title == "三体"
    assert ident.author == "刘慈欣"
    assert ident.title_source == "本包正则"


def test_validate_name_rule_requires_title_group():
    ok, msg = idm.validate_name_rule({"mode": "capture", "pattern": r"(?P<author>.+)"})
    assert ok is False
    assert "title" in msg


def test_validate_name_rule_bad_regex():
    ok, msg = idm.validate_name_rule({"pattern": r"([0-9"})
    assert ok is False
    assert "正则" in msg


def test_preview_name_rule():
    rule = {"pattern": r"(?P<title>.+) - (?P<author>.+)\.txt"}
    res = idm.preview_name_rule("三体 - 刘慈欣.txt", rule)
    assert res["ok"] is True
    assert res["title"] == "三体"
    assert res["author"] == "刘慈欣"


def test_extra_hint_short_file_flagged():
    parse = idm.FileParse(ok=True, chars=1200, chapter_count=2)
    hint = idm.extra_hint("某书 番外1.txt", parse)
    assert "疑似独立番外" in hint


def test_extra_collection_not_flagged():
    parse = idm.FileParse(ok=True, chars=90000, chapter_count=40)
    assert idm.extra_hint("某书 番外合集.txt", parse) == ""


def test_pure_extra_when_both_chapters_extra():
    parse = idm.FileParse(chapter_count=2, first_chapter="番外1", last_chapter="番外2")
    assert idm.pure_extra(parse) is True
    parse2 = idm.FileParse(chapter_count=2, first_chapter="第一章", last_chapter="番外2")
    assert idm.pure_extra(parse2) is False


def test_normalize_and_similar():
    assert idm.normalize("《三体》") == idm.normalize("三体")
    assert idm.similar("三体", "三体") is True
    assert idm.similar("", "三体") is False


def test_unclosed_bracket_tail_not_in_title():
    ident = idm.parse_filename("傻了吧，爷会飞！作者：打僵尸（异能 打脸 无脑爽文.txt")
    # 不闭合括号尾巴被收走，书名保留号内 / 开头部分
    assert ident.title
    assert "异能" not in ident.title
