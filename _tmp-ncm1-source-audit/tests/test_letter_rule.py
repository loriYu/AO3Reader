# -*- coding: utf-8 -*-
"""归档字母分组规则：多音字按整名分词判读音，装饰字符不参与。"""
import pytest

from novelcloud.modules.archiver import letter_for_title


@pytest.mark.parametrize(
    "title,expect",
    [
        ("重生后我成了团宠", "C"),      # 重 = chong，不是 zhong
        ("长夜将尽", "C"),              # 长 = chang，不是 zhang
        ("调教一只小狗", "T"),          # 调教 = tiao jiao
        ("朝暮", "Z"),                  # 朝 = zhao
        ("刹那万春", "C"),              # 刹 = cha
        ("藏獒情", "Z"),                # 藏 = zang
        ("傀儡壮汉", "K"),              # 傀 = kui
        ("便宜太太", "P"),              # 便宜 = pian yi
        ("占为己有", "Z"),
        ("“玄武”禁忌", "X"),            # 前导引号跳过
        ("“清纯少女”自慰指南", "Q"),
        ("\u200b\u200c被干得合不拢腿", "B"),  # 零宽/方向符跳过
        ("\u200e\u200d种田文", "Z"),
        ("Beta她无所适从", "B"),
        ("‘Til Death Do Us Part", "T"),
        ("123木头人", "#"),
        ("", "#"),
        ("   ", "#"),
    ],
)
def test_letter_for_title(title, expect):
    assert letter_for_title(title) == expect
