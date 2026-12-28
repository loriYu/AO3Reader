"""NCM2-P2 第二批：书尾垃圾行识别纯函数迁入对照测试。

对应 NCM1 固定 SHA ``eaa3665830a91b8944e3c68ff9f96152f7ec4eb4``
``modules/completion_scan.py`` 的 :func:`is_junk_line` 及其直接依赖：

- 常量：``JUNK_STRONG`` / ``JUNK_WEAK`` / ``DECOR``；
- 额外广告词：``adlexicon.hit_extra_ad``；
- 谐音拆字群号 / 圈号串 / 行内广告片段：``ad_diagnosis`` 的
  ``HOMOPHONE_AD`` / ``CODE_SPAN`` / ``INLINE_AD`` / ``normalize_digits``。

边界：本批只做只读识别——不删行、不落库、不写文件、不触发清洗落盘；
对照测试以本地真实 NCM1 快照为准，不仅凭手写预期值宣称对照通过。
"""

from __future__ import annotations

import ast
import pathlib
import re
import sys

import pytest

from ncm2.library.ingest import completion_signals as signals
from ncm2.rules import ad_diagnosis, adlexicon

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_N1_CSS = _ROOT / "_tmp-ncm1-source-audit" / "source" / "novelcloud" / "modules" / "completion_scan.py"
_N1_ADCLEAN = _ROOT / "_tmp-ncm1-source-audit" / "source" / "novelcloud" / "modules" / "adclean.py"


# ---- 快照加载（无快照则跳过对照用例）----

def _load_ncm1_snapshot():
    """从 NCM1 固定快照构造同口径的 ``is_junk_line`` 判定器。

    返回 ``ns`` 命名空间；快照缺失返回 ``None``。N1 ``adlexicon`` 的额外广告词表在
    隔离快照中为空（``_EXTRA`` / ``_EXTRA_PATTERNS`` 均未注入），对应 N2 调用
    ``adlexicon.hit_extra_ad(value)`` 不传额外词 / 正则的默认口径。
    """
    if not (_N1_CSS.exists() and _N1_ADCLEAN.exists()):
        return None

    ns: dict[str, object] = {"re": re}
    tree = ast.parse(_N1_ADCLEAN.read_text(encoding="utf-8"))
    want_consts = {
        "INLINE_AD", "CODE_SPAN", "HOMOPHONE_AD",
        "_DECO", "_CIRC", "_CODE_TOKEN", "_CODE_JOIN", "_HAN_DIGITS",
    }
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        if isinstance(node, ast.FunctionDef) and node.name == "normalize_digits":
            exec(compile(ast.Module(body=[node], type_ignores=[]), "<n1-adclean>", "exec"), ns)
        elif isinstance(node, ast.Assign):
            t = node.targets[0]
            if isinstance(t, ast.Name) and t.id in want_consts:
                exec(compile(ast.Module(body=[node], type_ignores=[]), "<n1-adclean>", "exec"), ns)

    css_lines = _N1_CSS.read_text(encoding="utf-8").splitlines()

    def _extract_compile(name: str) -> None:
        for i, line in enumerate(css_lines):
            if line.startswith(name + " = re.compile("):
                buf = [line]
                j = i
                while not buf[-1].rstrip().endswith(")"):
                    j += 1
                    buf.append(css_lines[j])
                exec(compile("\n".join(buf), "<n1-css>", "exec"), ns)
                return
        raise LookupError(name)

    for const in ("JUNK_STRONG", "JUNK_WEAK", "DECOR"):
        _extract_compile(const)

    def _hit_extra_ad(_text: str) -> bool:
        # N1 隔离快照：额外广告词表为空，等价于 N2 默认空 extras 口径。
        return False

    ns["hit_extra_ad"] = _hit_extra_ad
    fn_src = '''
def is_junk_line(line):
    value = line.strip()
    if not value or DECOR.match(value):
        return True
    if JUNK_STRONG.search(value):
        return True
    if hit_extra_ad(value):
        return True
    if HOMOPHONE_AD.search(normalize_digits(value)):
        return True
    if CODE_SPAN.search(value) or INLINE_AD.search(value):
        return True
    return len(value) <= 40 and bool(JUNK_WEAK.search(value))
'''
    exec(compile(fn_src, "<n1-is_junk_line>", "exec"), ns)
    return ns


# ---- 语料 ----

#: 强特征 / 广告分支命中（N1、N2 均应判 True）。
_POSITIVE_CASES = [
    # 空 / 纯装饰
    "", "   ", "　　", "---", "☆·", "★·", "·.。", "~~~",
    # JUNK_STRONG 站点词
    "小说网", "笔趣阁", "顶点小说", "69书吧", "一秒记住",
    "www.xxx.com", "https://abc.net", "访问 xxx.cn", "看点.org", "资源.xyz",
    "QQ群", "qq群", "qq_群", "公众号", "举报", "txt下载", "免费阅读",
    "更多精彩", "资源分享", "种草", "微博", "新浪微博",
    "加v信", "v信", "微信", "进群", "加群", "群号", "资源群", "书友群", "交流群",
    "优惠券", "淘宝", "天猫", "京东", "拼多多", "小伙伴", "进来一看", "欢迎各位", "小二等着",
    "本作品来自互联网", "不做任何负责", "不负任何责任", "内容版权归作者", "免责声明",
    "作者有话说", "作者的话", "有话说", "作者留言", "作者闲话", "作者碎碎念",
    "明天写番外", "番外预告", "下章预告", "后续预告", "番外见", "追更到这里",
    "谢谢大家追更", "感谢大家追更", "每天更新", "喜欢的去看看", "去看看",
    "仅供试读", "请于24小时", "阅读网", "首发", "最新章节", "手机版", "整理【",
    "来自本站整理",
    "内容版权", "如有侵权", "本站", "下载后请", "扣扣", "加入群", "同步追更",
    # 谐音 / 圈号 / 行内广告片段
    "QQ群：123456789", "微信：abc12345", "群①3949463", "①3949463①",
    "作品编号：237255", "网址：www.example.com", "公众号：某某号",
    # 弱特征（行内不超过 40 字）
    "整理", "校对", "排版", "录入", "转载", "无删减", "全本",
]

#: 反向保护：章节标题 / 正常正文 / 作者作话 / 长句内嵌弱词，均不得判 True。
_NEGATIVE_CASES = [
    "第一章 风起云涌",
    "第三章 重逢与告别",
    "沈青梧穿成了配角，她看着镜子里陌生的脸，心里叹了一口气，决定先好好活下去，不再纠结过去。",
    "排雷：本文有误会，介意慎入，故事走向偏平淡，不适合喜欢快节奏的读者。",
    "整理记录：这一段长正文里虽然出现整理两个字但整句超过四十个字，不应当被弱特征判成垃圾行。",
    "她想起昨天在茶馆里遇到的那个人，桌上放着一壶温热的茶，窗外下着小雨，街灯昏黄。",
]

#: 连续垃圾行 / 文件末尾 / 中间位置：首尾为广告，中间夹一段正常正文。
_MIXED_LINES = [
    "第一章 风起云涌",
    "这一段是正常正文，叙述主角清晨出门后的遭遇，没有任何广告或署名信号。",
    "笔趣阁",
    "QQ群：123456789",
]


# ---- 快照对照（真实 N1 快照）----

def test_junk_constants_match_ncm1_snapshot_when_present():
    ns = _load_ncm1_snapshot()
    if ns is None:
        pytest.skip("NCM1 固定 SHA 快照未随包分发")

    for name in ("JUNK_STRONG", "JUNK_WEAK", "DECOR"):
        a, b = ns[name], getattr(signals, name)
        assert a.pattern == b.pattern, name
        assert a.flags == b.flags, name

    # 规则字符锁定：「整理」后必须是全角左方括号 【(U+3010)，不得被白色方括号 〖(U+3016) 替代。
    assert "【" in signals.JUNK_STRONG.pattern
    assert "〖" not in signals.JUNK_STRONG.pattern
    assert "【" in ns["JUNK_STRONG"].pattern
    assert "〖" not in ns["JUNK_STRONG"].pattern

    # adclean 复用件与 N1 快照逐项一致。
    n1_adclean = {
        "INLINE_AD": ns["INLINE_AD"],
        "CODE_SPAN": ns["CODE_SPAN"],
        "HOMOPHONE_AD": ns["HOMOPHONE_AD"],
    }
    for name, a in n1_adclean.items():
        b = getattr(ad_diagnosis, name)
        assert a.pattern == b.pattern, name
        assert a.flags == b.flags, name

    for sample in ["壹二三四", "123abc", "v＊x", "微信 12345", "群①3949463"]:
        assert ns["normalize_digits"](sample) == ad_diagnosis.normalize_digits(sample)


def test_is_junk_line_matches_ncm1_corpus_when_present():
    ns = _load_ncm1_snapshot()
    if ns is None:
        pytest.skip("NCM1 固定 SHA 快照未随包分发")
    n1_is = ns["is_junk_line"]

    for line in _POSITIVE_CASES + _NEGATIVE_CASES + _MIXED_LINES:
        assert n1_is(line) == signals.is_junk_line(line), repr(line)


def test_junk_bracket_character_boundary_n1_parity():
    """「整理【」强特征命中；白色方括号「整理〖」不得被当成同一强特征。

    直接断言 JUNK_STRONG.search 以隔离强特征分支（弱特征「整理」可能仍单独命中，
    不在本边界内）。N1 快照判定器与 N2 输出逐字一致。
    """
    ns = _load_ncm1_snapshot()
    strong_ok, strong_wrong = "整理【正文", "整理〖正文"

    assert signals.JUNK_STRONG.search(strong_ok) is not None
    assert signals.JUNK_STRONG.search(strong_wrong) is None

    if ns is None:
        pytest.skip("NCM1 固定 SHA 快照未随包分发")
    assert ns["JUNK_STRONG"].search(strong_ok) is not None
    assert ns["JUNK_STRONG"].search(strong_wrong) is None
    assert ns["is_junk_line"](strong_ok) == signals.is_junk_line(strong_ok)
    assert ns["is_junk_line"](strong_wrong) == signals.is_junk_line(strong_wrong)


# ---- N2 独立判定（不依赖快照）----

@pytest.mark.parametrize("line", _POSITIVE_CASES)
def test_positive_junk_lines_detected(line):
    assert signals.is_junk_line(line) is True


@pytest.mark.parametrize("line", _NEGATIVE_CASES)
def test_protection_keeps_normal_lines(line):
    assert signals.is_junk_line(line) is False


def test_consecutive_tail_and_middle_junk_lines():
    results = [signals.is_junk_line(line) for line in _MIXED_LINES]
    assert results == [False, False, True, True]


def test_blank_and_decor_lines():
    assert signals.is_junk_line("") is True
    assert signals.is_junk_line("   \t　") is True
    assert signals.is_junk_line("☆★※~～") is True


def test_non_string_input_raises_like_ncm1():
    # N1 类型标注为 str，None / 非 str 同样在 .strip() 处抛 AttributeError；
    # 两侧口径一致，不额外加 None 兜底掩盖异常。
    with pytest.raises(AttributeError):
        signals.is_junk_line(None)  # type: ignore[arg-type]


def test_weak_word_long_line_not_junk():
    long_line = "全本故事的主角在这条街上住了很多年，每日清晨都去巷口那家茶馆坐一会儿，听听说书人讲古。"
    assert len(long_line) > 40
    assert signals.is_junk_line(long_line) is False


def test_junk_bracket_strong_branch_boundary():
    # 强特征分支只认全角左方括号 【，白色方括号 〖 不构成该强特征。
    assert signals.JUNK_STRONG.search("整理【") is not None
    assert signals.JUNK_STRONG.search("整理〖") is None


# ---- 只读性 ----

def test_recognition_does_not_mutate_input():
    for line in _POSITIVE_CASES + _NEGATIVE_CASES:
        before = line
        signals.is_junk_line(line)
        assert line == before


def test_module_pure_layer_has_no_db_file_network_dependency():
    source = pathlib.Path(signals.__file__).read_text(encoding="utf-8")
    forbidden = ("sqlalchemy", "Database", "open(", "requests", "urllib", "socket", "QSqlDatabase")
    for token in forbidden:
        assert token not in source, token


def test_strip_tail_junk_reads_only_keeps_middle_and_keeps_original_tail():
    # 既有编排：只剥文末垃圾行，正文中间的广告行原样保留；调用不改动入参字符串。
    mixed = [
        "第一章 风起云涌",
        "笔趣阁",
        "这一段是正常正文结尾，叙述主角回到家中，故事在这一章收束，没有广告信号。",
    ]
    tail = "\n".join(mixed)
    cleaned, removed = signals.strip_tail_junk(tail)
    assert "笔趣阁" in cleaned  # 中间广告行不被尾部剥除
    assert removed == []
    assert tail == "\n".join(mixed)  # 入参未被原地修改

    trailing = "\n".join([
        "第一章 风起云涌",
        "笔趣阁",
        "这一段是正常正文结尾，叙述主角回到家中，故事在这一章收束。",
        "QQ群：123456789",
    ])
    cleaned2, removed2 = signals.strip_tail_junk(trailing)
    assert any("QQ群：123456789" in x for x in removed2)
    assert "笔趣阁" in cleaned2  # 尾部剥除不越过中间正常正文
