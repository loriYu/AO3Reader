"""标签识别 / 简介抽取 / 人工标签归一。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.modules import tagging  # noqa: E402


def test_body_tag_line_and_brackets():
    head = "书名：测试\n内容标签：快穿 甜文 1V1 双性NP\n文案：随便写点\n"
    tags = [t["t"] for t in tagging.extract_tags(head, "测试（ABO 生子）.txt")]
    assert "快穿" in tags and "甜文" in tags and "1V1" in tags
    assert "双性" in tags and "NP" in tags and "ABO" in tags and "生子" in tags


def test_position_tag_infers_bl():
    tags = [t["t"] for t in tagging.extract_tags("内容标签：总攻 高H", "")]
    assert "总攻" in tags and "BL" in tags


def test_fullwidth_bracket_tags_are_recognized():
    tags = [t["t"] for t in tagging.extract_tags(
        "", "《非常态［主攻 BDSM］》作者：齐暖王.txt")]
    assert "主攻" in tags and "BDSM" in tags and "BL" in tags


def test_corner_bracket_tags_are_recognized():
    tags = [t["t"] for t in tagging.extract_tags(
        "", "爹爹『GB女攻 女尊、父女乱伦』 - 橘子树.txt")]
    assert "GB" in tags and "女尊" in tags and "乱伦" in tags


def test_corner_bracket_recommend_marker_is_noise():
    tags = [t["t"] for t in tagging.extract_tags(
        "", "『推』 不言而谕 - 红赝.txt")]
    assert "推" not in tags


def test_fullwidth_bracket_tag_group_mapping():
    tags = [t["t"] for t in tagging.extract_tags(
        "", "《今天加班了吗［西幻基建］》by囚虎.txt")]
    assert "西幻" in tags and "基建" in tags


def test_fullwidth_bracket_leading_tag():
    tags = [t["t"] for t in tagging.extract_tags(
        "", "［伪骨科］绵绵by冬祺.txt")]
    assert "骨科" in tags


def test_short_fullwidth_bracket_tag_shuang():
    tags = [t["t"] for t in tagging.extract_tags(
        "", "《娇软美人的疼爱日常［双］》作者：热水袋.txt")]
    assert "双性" in tags


def test_noise_tokens_are_ignored():
    tags = [t["t"] for t in tagging.extract_tags("内容标签：完结 海棠 作者：某人 甜文", "")]
    assert tags == ["甜文"]


def test_long_bracket_segment_not_dropped():
    tags = [t["t"] for t in tagging.extract_tags(
        "", "《暗恋序曲》作者：雾青S（现代豪门 钓系作精 双向暗恋 先婚后爱 伪替身 久别重逢 番茄VIP HE）.txt")]
    assert "现代" in tags and "先婚后爱" in tags and "HE" in tags


def test_head_saolei_bracket_line_recognized():
    head = "文案：【高亮扫雷：ABO/渣攻/狗血/生子/追妻火葬场】\n正文第一句。\n"
    tags = [t["t"] for t in tagging.extract_tags(head, "")]
    assert "ABO" in tags and "生子" in tags and "追妻火葬场" in tags


def test_latin_token_no_abbr_substring_false_positive():
    # 域名 / 英文单词 / 站点缩写里的 2 字母缩写不得被子串误中为 MB
    tags = [t["t"] for t in tagging.extract_tags("", "mbook.cn Ember jmmb")]
    assert "MB" not in tags


def test_latin_abbrev_whole_word_still_recognized():
    tags = [t["t"] for t in tagging.extract_tags("", "《某文》（ABO 生子）.txt")]
    assert "ABO" in tags and "生子" in tags


def test_summary_prefers_wen_an_and_skips_metadata():
    head = "【作品编号：123】 完结\n文案：这是真正的简介。\n内容标签：甜文\n"
    assert tagging.summary_of(head, 50) == "这是真正的简介。"


def test_summary_fallback_drops_site_noise():
    head = "《书名》\n作者：某人\n原创 / 男男 / 现代 / 高H\n正文第一句。 正文第二句。\n"
    text = tagging.summary_of(head, 60)
    assert "原创" not in text and "作者" not in text
    assert text.startswith("正文第一句")


def test_json_roundtrip_and_manual_unknown():
    tags = tagging.extract_tags("内容标签：甜文", "")
    assert tagging.parse_json(tagging.as_json(tags)) == tags
    manual = tagging.normalize_manual("甜文，自创标签")
    assert {"g": "题材", "t": "甜文"} in manual or {"g": tagging.TAG_GROUP["甜文"], "t": "甜文"} in manual
    assert any(t["t"] == "自创标签" and t["g"] == "其他" for t in manual)


def test_edit_tags_and_summary_visible_in_filter(tmp_path):
    from novelcloud.db.models import Book
    from novelcloud.db.session import Database
    from novelcloud.modules.library import LibraryService

    db = Database(tmp_path / "library.db")
    db.create_all()
    lib = LibraryService(db)
    with db.session() as s:
        book = Book(title="测试书", author="某人", completion="已完结")
        s.add(book)
        s.flush()
        book_id = book.book_id
    lib.update_book_info(
        book_id, title="测试书", author="某人", completion="已完结",
        update_seq="", tags="甜文、自创标签", summary="简介内容",
    )
    row = next(r for r in lib.list_books(filters={"tag": "甜文"}) if r["book_id"] == book_id)
    assert row["tags"] == ["甜文", "自创标签"]
    assert row["summary"] == "简介内容"
    assert any(r["book_id"] == book_id for r in lib.list_books(filters={"tag": "自创标签"}))
    info = lib.book_edit_info(book_id)
    assert info["tags"] == ["甜文", "自创标签"] and info["summary"] == "简介内容"


def test_bare_class_line_ending_tag_recognized():
    # 裸分类行（无「内容标签：」、无括号）也要抽出结局向
    head = "书名：测试\n现代 - BE - 虐文 - 生子\n正文第一句。\n"
    tags = [t["t"] for t in tagging.extract_tags(head, "")]
    assert "BE" in tags and "虐文" in tags and "生子" in tags


def test_ending_tag_from_summary():
    tags = [t["t"] for t in tagging.extract_tags("", "", "BL, 短篇, 完结, BE, 现实主义")]
    assert "BE" in tags


def test_negated_be_not_tagged():
    tags = [t["t"] for t in tagging.extract_tags("", "", "背景架空虚构+非be")]
    assert "BE" not in tags


def test_be_meme_not_ending():
    tags = [t["t"] for t in tagging.extract_tags("", "", "看了翁法罗斯be线后")]
    assert "BE" not in tags


def test_yiyu_tag_recognized():
    tags = [t["t"] for t in tagging.extract_tags("", "", "现代 - 致郁 - 压抑 - 阴郁")]
    assert "致郁" in tags


def test_ending_ambiguous_multi_ending():
    assert tagging.ending_ambiguous("", "双结局 正文BE if线HE番外")
    assert tagging.ending_ambiguous("三种结局：OE BE HE", "")
    assert not tagging.ending_ambiguous("", "现代 校园 甜文")


def test_xihuan_bloodline_tagged():
    tags = [t["t"] for t in tagging.extract_tags("", "", "血族 吸血鬼 骑士 西幻")]
    assert "西幻" in tags


def test_gender_swap_tagged():
    tags = [t["t"] for t in tagging.extract_tags("", "", "女穿男 性转 性别转换")]
    assert "性别转换" in tags


def test_variety_show_entertainment():
    tags = [t["t"] for t in tagging.extract_tags("", "", "娃综 亲子综艺 娱乐圈")]
    assert "娱乐圈" in tags


def test_soul_swap_not_gender_swap():
    # 魂穿/兽化式的灵魂转换不归性别转换
    tags = [t["t"] for t in tagging.extract_tags("", "", "灵魂转换 身体转换 重生到别人身体")]
    assert "性别转换" not in tags


def test_mengwa_not_entertainment():
    # 萌宝/萌娃不等于娃综，不归娱乐圈
    tags = [t["t"] for t in tagging.extract_tags("", "", "萌娃 萌宝 养崽")]
    assert "娱乐圈" not in tags


def test_negation_excludes_new_tags():
    assert "西幻" not in [t["t"] for t in tagging.extract_tags("", "", "非西幻 无西幻元素")]
    assert "性别转换" not in [t["t"] for t in tagging.extract_tags("", "", "不是性转 并非性转 避雷：女穿男")]
    assert "娱乐圈" not in [t["t"] for t in tagging.extract_tags("", "", "非娱乐圈文")]


def test_fullwidth_slash_class_line():
    head = "属性分类：古代／宫廷江湖／强攻弱受／正剧\n"
    tags = [t["t"] for t in tagging.extract_tags(head, "")]
    assert "古代" in tags and "宫廷权谋" in tags and "美攻强受" in tags and "正剧" in tags


def test_question_separator_and_nannan():
    head = "原创??男男??古代??高H??搞笑\n"
    tags = [t["t"] for t in tagging.extract_tags(head, "")]
    assert "BL" in tags and "古代" in tags and "高H" in tags and "沙雕" in tags


def test_tag_list_prefix_recognized():
    head = "Tag列表：Original Novel、BL、狗血、青梅竹马\n"
    tags = [t["t"] for t in tagging.extract_tags(head, "")]
    assert "BL" in tags and "狗血" in tags and "青梅竹马" in tags


def test_info_pheromone_abo_alias():
    tags = [t["t"] for t in tagging.extract_tags("", "", "信息素 ABO 标记")]
    assert "ABO" in tags


def test_ad_lines_dropped_before_class_line():
    head = "欢迎加入轻舞飞扬资源一群：192605260，每日同步追更po18\n原创??男男??古代??高H??搞笑\n正文第一句。\n"
    tags = [t["t"] for t in tagging.extract_tags(head, "")]
    assert "BL" in tags and "古代" in tags and "高H" in tags and "沙雕" in tags


def test_summary_strips_inline_ad_keeps_prose():
    head = "文案：欢迎加群 QQ1234567，本书由扫文组整理发布。\n主角穿成豪门大佬，被全家宠上天。\n"
    s = tagging.summary_of(head, 300)
    assert "1234567" not in s and "扫文组" not in s
    assert "主角穿成豪门大佬" in s
    # 正文汉字数字与句读不被归一/清空
    assert "。" in s

