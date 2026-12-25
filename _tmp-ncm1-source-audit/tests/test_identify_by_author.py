"""「书名by作者」各种写法都要认出作者；同时不能把英文书名里的 by 拆坏。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.modules.identify import parse_filename  # noqa: E402
from novelcloud.modules.library import prune_confirm_reason  # noqa: E402
from novelcloud.modules.rules import RuleStore  # noqa: E402


@pytest.fixture()
def rules(tmp_path):
    return RuleStore(tmp_path / "rules.json")


@pytest.mark.parametrize(
    ("filename", "title", "author"),
    [
        # 实测这四个都是"明显看得出作者却识别失败"的
        ("《天降大任》bydnax.txt", "天降大任", "dnax"),
        ("《你个骗子》by 白芥子（重生 双重生 古穿今 校园）.txt", "你个骗子", "白芥子"),
        ("《远古入侵[末世]》by痴嗔本真（强强 情有独钟 末世 爽文）.txt", "远古入侵", "痴嗔本真"),
        ("《直A癌的正确治疗方案》by寒菽（ABO 生子 年下）.txt", "直A癌的正确治疗方案", "寒菽"),
        # 超长标签（>40 字）以前会导致括号切不掉、作者带括号被判非法
        (
            "《你个骗子》by 白芥子（重生 双重生 古穿今 校园 需要情话宝典的冷面闷骚摄政王x"
            "表面张牙舞爪内里怂的一逼的怂包小皇帝）.txt",
            "你个骗子",
            "白芥子",
        ),
    ],
)
def test_by_author_variants(rules, filename, title, author):
    ident = parse_filename(filename, rules)
    assert ident.title == title
    assert ident.author == author


def test_english_title_with_by_is_not_split(rules):
    """英文书名里的 by（空格 + 英文单词）不能被当成作者分隔。"""
    ident = parse_filename("Stand by Me.txt", rules)
    assert "Stand by Me" in ident.title
    assert ident.author == ""


def test_prune_confirm_reason_drops_resolved_parts():
    # 规则：文件名为主、元数据补充，所以「书名/作者冲突」不再是拦人的理由
    reason = "作者缺失（允许留空，不猜测）；书名冲突：文件名「甲」/ 元数据「乙」"
    assert prune_confirm_reason(reason, "甲", "某作者") == ""
    assert prune_confirm_reason("作者缺失（允许留空，不猜测）", "甲", "某作者") == ""
    # 作者还是空的时候，理由要留着
    assert prune_confirm_reason("作者缺失（允许留空，不猜测）", "甲", "") == "作者缺失（允许留空，不猜测）"
    # 完结状态冲突这类真冲突仍然保留
    assert prune_confirm_reason("完结状态冲突：文件名「已完结」/ 元数据「未完结」", "甲", "某作者") \
        == "完结状态冲突：文件名「已完结」/ 元数据「未完结」"
