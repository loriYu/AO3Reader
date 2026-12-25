"""番外与 by 剥离的回归测试。

两个老 bug：
1. 正文末尾带番外章节，整本被当成「番外」（kind=extra），命名时追加（番外）后缀，
   一路传到网盘，文件名和内容对不上 —— 库里 2882 本中招。
2. `《书名》by 作者` / `《书名》BY)作者` 这类写法，by 后跟右括号时剥不掉，书名里残留 by。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.modules.identify import parse_filename  # noqa: E402
from novelcloud.modules.naming import build_name  # noqa: E402
from novelcloud.modules.rules import RuleStore  # noqa: E402


@pytest.fixture(scope="module")
def rules(tmp_path_factory):
    return RuleStore(tmp_path_factory.mktemp("rules") / "rules.json")


@pytest.mark.parametrize("name,title,author", [
    ("《男朋友总想辞职怎么办》by荀和（娱乐圈 血缘 甜文 年下）.txt", "男朋友总想辞职怎么办", "荀和"),
    ("《男友成了偏执狂》by绿皮呱呱（情有独钟 欢喜冤家 乡村爱情 种田文）.txt", "男友成了偏执狂", "绿皮呱呱"),
    ("《临时同居》BY)归荼(现代HE 口嫌体直编剧大魔王攻X超速惯犯漫画家害羞美人受).txt", "临时同居", "归荼"),
    ("《闻尸不动》BY domoto1987／林翊枫 (现代 末日丧尸 年下).txt", "闻尸不动", "domoto1987／林翊枫"),
    ("《松风楼遗事》BY-阮白卿-(古代BE 平和太子攻X本分太监受).txt", "松风楼遗事", "阮白卿"),
])
def test_by_without_space_is_stripped(rules, name, title, author):
    ident = parse_filename(name, rules)
    assert "by" not in ident.title.lower(), ident.title
    assert ident.title == title
    assert ident.author == author


def test_extra_suffix_not_duplicated_when_title_has_fanwai():
    """番外已整体取消：无论 kind 传什么，都不再追加（番外）后缀。"""
    assert build_name("犹记多情 番外 春宵一刻值千金", "醉明月", kind="extra") == \
        "犹记多情 番外 春宵一刻值千金 - 醉明月.txt"
    assert build_name("番外待填", "湫凰", kind="extra") == "番外待填 - 湫凰.txt"
    assert build_name("某书", "某人", kind="extra") == "某书 - 某人.txt"


@pytest.mark.parametrize("name", [
    "某书（番外） - 某人.txt",
    "某书 番外 - 某人.txt",
    "某书 - 某人（番外篇）.txt",
    "某书 - 某人（外传）.txt",
])
def test_fanwai_no_longer_marks_extra(rules, name):
    """文件名里的番外/外传不再判定成 kind=extra，也不会进文件名标签。"""
    ident = parse_filename(name, rules)
    assert ident.kind == "main", (name, ident.kind)
    assert "番外" not in ident.version_tags
    assert "番外" not in ident.status_tags
    assert "番外" not in ident.quality_tags
    assert "（番外）" not in build_name(
        ident.title, ident.author, ident.version_tags, ident.kind, "txt"
    )
