"""TXT 章节识别规则：内置多形态 + 自定义正则 + 纯数字连续性校验。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from novelcloud.modules.parsers.txt import parse_txt  # noqa: E402


def _write(tmp_path: Path, body: str) -> Path:
    p = tmp_path / "book.txt"
    p.write_text(body, encoding="utf-8")
    return p


def test_plain_zero_padded_number_lines(tmp_path: Path):
    body = "《书名》作者:某人\n内容简介: 简介一段。\n\n" + "\n\n".join(
        f"{i:02d}\n\n正文段落内容，重复很多遍。" for i in range(1, 6)
    )
    result = parse_txt(_write(tmp_path, body))
    assert result.chapter_count == 5
    assert result.first_chapter == "01"
    assert result.last_chapter == "05"


def test_plain_number_lines_no_padding(tmp_path: Path):
    body = "\n\n".join(f"{i}\n正文内容。" for i in range(1, 6))
    result = parse_txt(_write(tmp_path, body))
    assert result.chapter_count == 5


def test_isolated_numbers_in_body_not_treated_as_chapters(tmp_path: Path):
    # 独立成行的年份/金额不构成连续编号序列，不能误判成章节。
    body = (
        "第一章 开端\n"
        "他想起那一年 2024。\n\n"
        "一共花了 3800 块。\n\n"
        "第二章 发展\n"
        "正文继续。\n"
    )
    result = parse_txt(_write(tmp_path, body))
    # 只认两个「第X章」，2024 / 3800 这种孤立数字不计入。
    assert result.chapter_count == 2
    assert [t for t in result.chapter_titles if t in ("2024", "3800")] == []


def test_number_plus_title_line(tmp_path: Path):
    body = "\n\n".join(f"{i} 标题{i}\n正文段落。" for i in range(1, 5))
    result = parse_txt(_write(tmp_path, body))
    assert result.chapter_count == 4
    assert result.first_chapter == "1 标题1"


def test_chinese_chapter_still_recognized(tmp_path: Path):
    body = "第一章 开端\n正文。\n第二章 渡口\n正文。\n第三章 归途\n正文。\n"
    result = parse_txt(_write(tmp_path, body))
    assert result.chapter_count == 3
    assert result.first_chapter.startswith("第一章")


def test_custom_chapter_pattern_applied(tmp_path: Path):
    body = "【卷一 启程】\n正文。\n【卷二 跋涉】\n正文。\n"
    patterns = [r"^【[^】]{1,30}】$"]
    result = parse_txt(_write(tmp_path, body), chapter_patterns=patterns)
    assert result.chapter_count == 2
    assert result.first_chapter == "【卷一 启程】"


def test_bad_custom_pattern_is_skipped(tmp_path: Path):
    body = "第一章 开端\n正文。\n"
    result = parse_txt(_write(tmp_path, body), chapter_patterns=["([0-9", ""])
    assert result.chapter_count == 1


def test_chapter_number_without_di_recognized(tmp_path: Path):
    # 后半段标题省略「第」：十一章 / 十二章… 不能漏。
    body = "\n".join(
        ["第一章 开端", "正文。", "十一章", "正文。", "十二章", "正文。", "十三章", "正文。"]
    )
    result = parse_txt(_write(tmp_path, body))
    titles = result.chapter_titles
    assert "十一章" in titles and "十二章" in titles and "十三章" in titles
    assert result.chapter_count == 4


def test_extra_story_title_with_middle_fanwai(tmp_path: Path):
    body = "\n".join(
        [
            "第一章 正文",
            "正文。",
            "端午节5P番外",
            "正文。",
            "端午节5P番外 第二回",
            "正文。",
            "端午5P番外 最终章",
            "正文。",
        ]
    )
    result = parse_txt(_write(tmp_path, body))
    assert result.chapter_count == 4


def test_body_line_with_waichuan_not_misjudged(tmp_path: Path):
    # 「门外传来」不能撞上「外传」分支；带句号的对话句也不算标题。
    body = "第一章 开端\n“是我。”门外传来子霄淡漠的声音。\n第二章 渡口\n正文。\n"
    result = parse_txt(_write(tmp_path, body))
    assert result.chapter_count == 2
    assert not any("门外传来" in t for t in result.chapter_titles)


def test_author_note_with_fanwai_not_misjudged(tmp_path: Path):
    # 作者更新感言「今天更一章…番外」不算章节，真正的「番外1」才算。
    body = "第一章 开端\n正文。\n今天更一章将军和师兄的番外\n番外1\n正文。\n"
    result = parse_txt(_write(tmp_path, body))
    titles = result.chapter_titles
    assert "番外1" in titles
    assert not any(t.startswith("今天") for t in titles)


def test_number_dot_title_no_space(tmp_path: Path):
    # 数字+点号+标题，点号后无空格（1.压碎…）。
    body = "\n\n".join(f"{i}.标题{i}\n正文段落。" for i in range(1, 6))
    result = parse_txt(_write(tmp_path, body))
    assert result.chapter_count == 5
    assert result.first_chapter == "1.标题1"


def test_number_dunhao_title(tmp_path: Path):
    # 数字+顿号+标题（30、下雪），顿号后无空格。
    body = "\n\n".join(f"{i}、标题{i}\n正文段落。" for i in range(1, 6))
    result = parse_txt(_write(tmp_path, body))
    assert result.chapter_count == 5
    assert result.first_chapter == "1、标题1"


def test_star_symbol_title(tmp_path: Path):
    # 星号起头标题（☆、初见）。
    body = "\n".join(
        ["☆、初见", "正文。", "☆、重逢", "正文。", "☆、番外", "正文。"]
    )
    result = parse_txt(_write(tmp_path, body))
    assert result.chapter_count == 3
    assert result.first_chapter == "☆、初见"


def test_body_sentence_starting_digit_not_treated(tmp_path: Path):    # 数字开头但无分隔符、直接黏正文的整行句子，不算章节标题。
    body = (
        "第一章 开端\n"
        "120赶到现场时，她已经失去了生命体征。\n\n"
        "239国道确实并不远，他们很快到达。\n\n"
        "第二章 发展\n正文继续。\n"
    )
    result = parse_txt(_write(tmp_path, body))
    assert result.chapter_count == 2
    assert not any("赶到现场" in t for t in result.chapter_titles)
    assert not any("国道" in t for t in result.chapter_titles)


def test_spaced_chapter_number_recognized(tmp_path: Path):
    # 「第 1 章」章号前后有空格，不能漏。
    body = "\n".join(
        ["第 1 章 穿越", "正文。", "第 2 章 窗子", "正文。", "第 3 章 来历", "正文。"]
    )
    result = parse_txt(_write(tmp_path, body))
    assert result.chapter_count == 3
    assert result.first_chapter == "第 1 章 穿越"


def test_punctuation_title_not_dropped(tmp_path: Path):
    # 强规则标题带问号/逗号/感叹号/冒号/句号，不误杀。
    body = "\n".join(
        [
            "第1章 老师，我是弱智", "正文。",
            "第2章 自创指令？", "正文。",
            "第3章 稳了！", "正文。",
            "第4章 孔淼：命中率为0", "正文。",
            "第5章 野蛮，太野蛮了。", "正文。",
        ]
    )
    result = parse_txt(_write(tmp_path, body))
    assert result.chapter_count == 5
    titles = result.chapter_titles
    assert "第1章 老师，我是弱智" in titles
    assert "第2章 自创指令？" in titles
    assert "第3章 稳了！" in titles
    assert "第4章 孔淼：命中率为0" in titles
    assert "第5章 野蛮，太野蛮了。" in titles


def test_suffix_negative_lookahead(tmp_path: Path):
    # 节课 / 集合 / 篇章 这类后缀不能被当章节后缀误判。
    body = "\n".join(
        [
            "第一章 开端", "这节课讲完就下课。",
            "第二章 发展", "集合地点就在校门口。",
            "第三章 归途", "这篇章写完就完结。",
        ]
    )
    result = parse_txt(_write(tmp_path, body))
    assert result.chapter_count == 3
    assert not any("节课" in t for t in result.chapter_titles)
    assert not any("集合" in t for t in result.chapter_titles)
    assert not any("篇章" in t for t in result.chapter_titles)


def test_chinese_number_must_have_di(tmp_path: Path):
    # 裸中文数字黏普通词（一场/一回/千篇）不能被当章节；带「第」的中文数字可以。
    body = "\n".join(
        [
            "第一章 开端", "一场闹剧缓和了气氛。", "正文。",
            "第二章 发展", "一回头就看见了他。", "正文。",
            "第三章 归途", "千篇一律的内容。", "正文。",
        ]
    )
    result = parse_txt(_write(tmp_path, body))
    titles = result.chapter_titles
    assert result.chapter_count == 3
    assert "一场闹剧缓和了气氛。" not in titles
    assert "一回头就看见了他。" not in titles
    assert "千篇一律的内容。" not in titles
    assert titles[0] == "第一章 开端"


def test_english_prefix_recognized(tmp_path: Path):
    # Chapter / Section / Part / Episode / No. 前缀都应识别。
    body = "\n".join(
        [
            "Chapter 1 开端", "正文。",
            "Section 2 发展", "正文。",
            "Part 3 归途", "正文。",
            "Episode 4 尾声", "正文。",
            "No.5 番外", "正文。",
        ]
    )
    result = parse_txt(_write(tmp_path, body))
    assert result.chapter_count == 5
    titles = result.chapter_titles
    assert "Chapter 1 开端" in titles
    assert "Section 2 发展" in titles
    assert "Part 3 归途" in titles
    assert "Episode 4 尾声" in titles
    assert "No.5 番外" in titles


def test_body_changjie_not_misjudged(tmp_path: Path):
    # 叙事句「第一场/第二场PK」「第一节车厢」不能撞上「场/节」后缀被误判成章节。
    body = "\n".join(
        [
            "第一章 开端", "第一场演练结束得比预期快。", "正文。",
            "第二章 发展", "第二场PK很快开始。", "第一节车厢的标记已经结束。",
            "第三章 归途", "第五场打完，她的积分又回到了两千三。", "正文。",
        ]
    )
    result = parse_txt(_write(tmp_path, body))
    titles = result.chapter_titles
    assert result.chapter_count == 3
    assert not any("场" in t for t in titles if "第" in t and "章" not in t)
    assert not any("车厢" in t for t in titles)
    assert not any("第五场" in t for t in titles)
