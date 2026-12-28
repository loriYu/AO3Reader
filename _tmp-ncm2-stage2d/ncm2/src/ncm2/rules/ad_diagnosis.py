"""广告识别与只读诊断纯函数（迁入自 NCM1 ``modules/adclean.py``）。

本批只做**诊断与建议**：定位疑点、给出规则族、置信度、位置与上下文；不执行删除、
替换落盘、不自动裁决。长句剧情含广告词不整行判删；作话标签行保留；书头识别遇到
正常剧情行停止扩散；低置信度不伪装成确定广告。

与 NCM1 的范围裁剪（依据本批授权边界）：
- 不迁入 ``completion_scan.is_junk_line``（书尾垃圾剥离，属后续 L2）；正文 / 书头
  诊断不叠加书尾垃圾行判定；
- 不迁入 ``clean_body`` / ``clean_head`` / ``clean_summary`` 的清洗落盘动作；
  简介诊断只产出建议文本，不回写；
- 章节标题判定复用 :mod:`rules.engine` 的章节正则（对齐 NCM1 CHAPTER_RE）；
- 额外广告词 / 正则复用 :mod:`rules.adlexicon` 内存注入层。
"""

from __future__ import annotations

import re
from typing import Any, Sequence

from . import adlexicon, engine

# ---------------------------------------------------------------------------
# 规则族正则（逐字对齐 NCM1 adclean.py）
# ---------------------------------------------------------------------------

# 明显的广告句：命中任一强信号（简介 / 书头尾用宽表）。
AD_SENTENCE = re.compile(
    r"(?:QQ|Q群|扣扣|抠抠|裙号|群号|书友群|资源群|加群|进群|交流群|群主|同步追更|追更群)"
    r"|(?:微信公众号|公众号|扫码|关注我们|新浪微博|微博号|微博[:：]|微博搜索|微博种草|微博尽在|种草|影视尽在)"
    r"|(?:加\s*[vV微]\s*[信Xx]|威信|微信|优惠券|淘宝|天猫|更多好看|资源分享|看小说加)"
    r"|(?:https?://|www\.|\.com|\.net|\.cn|\.org|\.cc)"
    r"|(?:请勿搬运|请勿转载|请勿私自|请勿商用|请勿删除|请勿传播|请勿盗版|请勿用于|仅供试阅|仅供试读|请于.{0,6}(?:下载|阅读).{0,8}删除|版权归|如有侵权|不负任何责任|不做任何负责)"
    r"|(?:内容版权|侵犯到您的权益|立即删除|追究法律责任|版权所有)"
    r"|(?:本书由|本文由|本文件由|本书来自|本书整理|本文整理|本文档)"
    r"|(?:下载更多|更多好书|电子书论坛|书吧|论坛地址|访问.{0,8}论坛|首发于|最新网址|手机版阅读|一秒记住)"
    r"|(?:进来一看|欢迎各位|小二等着|等着你们|扫码进|群聊号|进群聊|加入群聊|群聊交流)"
    r"|(?:轻舞飞扬|笔趣阁|顶点小说|69书吧|黄易天地|泡泡TXT|aishu|下载论坛|电子书下载|txt文本格式|最新最全)"
    r"|(?:下载器|DownloadAllContent|扫文组|整理组|校对组|LAT团队)"
    r"|(?:正在手打中|无广告|内容更新后|请重新刷新页面|牢记网址)"
    r"|(?:糯米社区|书友上传|共享平台|此文件由|本文件由|本书由.{0,12}(?:上传|整理))"
    r"|(?:企鹅群|腾讯群|本文取自|本书取自|本文转载|整理本文|本文整理)"
    r"|(?:求文催更|催更尽在|群内日更|日更R纹|群内H文|更多更全|等你来吃肉)"
    r"|(?:戳进来看看|别逼我跪|好运连连|神仙庇佑|不花钱|欢迎小伙伴加入|小伙伴加入)",
    re.I,
)

_AUTHOR_NOTE_WORDS = r"(?:作者有话说|作者有话要说|作者的话|作者留言|作者话|作话)"
# 「作者有话说/作者的话/作话」标签行：保留，不当广告删。
AUTHOR_NOTE_LABEL = re.compile(
    r"^\s*[（(【\[]?\s*[^\u4e00-\u9fffA-Za-z]{0,4}?"
    + _AUTHOR_NOTE_WORDS + r"\s*[，,：:）)】\]]?[^\n]*$",
    re.I,
)

# 作者自己的碎碎念（开新文、求收藏、入V、请假、作话）——不是简介。
AUTHOR_NOTE = re.compile(
    r"(?:新文已开|新文开更|已开新文|新文求|求预收|求收藏|求评论|求营养液|求作收|求个收藏|"
    r"收藏此文章|点击收藏|预收|入\s*[Vv](?![A-Za-z])|上架通知|本文将于|本周.{0,4}入V|"
    r"作者有话|作话|请假条|本文公告|入V公告|上架公告|请假公告|重要公告|"
    r"霸王票|投雷|扔雷|地雷|"
    r"(?:日更|加更|双更|恢复更新|开始更新|断更)(?=[0-9一二三四五六七八九十，,。！!ing ]|$)|"
    r"此作品列为限制级|未满\s*18|未满十八|不得阅读|阅读前必看|排雷)"
    r"|ps\s*[:：]|pss\s*[:：]|psss\s*[:：]|点梗|封面我自己拍|周一周五|周末可以多更|姐妹们想看",
    re.I,
)

# 站点元信息（晋江/起点等文头统计），不是简介内容。
SITE_META = re.compile(
    r"(?:总书评数|当前被收藏数|营养液|文章积分|文章进度|全文字数|是否出版|签约状态|"
    r"本书名称|本书作者|本书简介|作品简评|一句话简介|内容标签|搜索关键字|"
    r"晋江VIP|晋江文学城|原创网|首发地址|文案归属|版权归属|本文首发|"
    r"主角\s*[:：]|配角\s*[:：]|其它\s*[:：]|其它：|立意\s*[:：]|视角\s*[:：]|风格\s*[:：]|标签\s*[:：])"
    r"|作品编号|收藏到书柜|到书柜|加入书柜|投票\s*$|原创\s*/|微H\s*/"
    r"|书城|制作网站|来源网址|来源\s*[:：]|扫描人员|扫描\s*[:：]|录入人员|录入\s*[:：]|原创市集|网站地址|po\s*18|popo站点",
    re.I,
)

# 简介开头常挂一串「分类 + 书名 + 作者 + 完结状态 + 站点统计」，逐段剥掉
# （逐条对齐 NCM1 adclean._PREFIX_PATTERNS，共 15 条；保留原顺序、匹配范围、大小写与空白处理）。
_PREFIX_PATTERNS = [
    re.compile(r"^\s*[\[［【][^\]］】\n]{1,14}[\]］】]\s*"),
    # 《书名》只在后面紧跟「作者」或状态标记时才剥，避免吃掉正文里的引用
    re.compile(r"^\s*《[^》\n]{1,60}》\s*(?=作者\s*[:：]|[\[［【])"),
    re.compile(r"^\s*作者\s*[:：]\s*[^【\n，,。；;]{1,20}\s*"),
    re.compile(r"^\s*(?:晋江|番茄|起点|纵横|掌阅|长佩|海棠)\s*(?:VIP\s*)?\d{4}[-年/]\d{1,2}(?:[-月/]\d{1,2}日?)?\s*(?:完结|连载中|正文完结)?\s*", re.I),
    re.compile(r"^\s*(?:评分|字数|章节|收藏|点击|推荐)\s*[:：]\s*\S{1,20}\s*"),
    re.compile(r"^\s*\d{1,4}[-年/]\d{1,2}(?:[-月/]\d{1,2}日?)?\s*(?=晋江\s*VIP)", re.I),
    re.compile(r"^\s*晋江\s*VIP\s*\S{0,20}\s*", re.I),
    # 起点/晋江文头的「本书名称: xxx 本书作者: xxx」——书名里可能带空格，剥到下一个标签为止
    re.compile(
        r"^\s*(?:本书名称|本书作者)\s*[:：]\s*[^\n]{0,60}?"
        r"(?=\s*(?:本书作者|本书简介|文案|内容简介|简介)\s*[:：]|\n|$)"
    ),
    re.compile(
        r"^\s*(?:总书评数|当前被收藏数|营养液数?|文章积分|文章进度|全文字数|是否出版|签约状态)"
        r"\s*[:：]\s*[^\s，。；]{0,24}\s*"
    ),
    re.compile(r"^\s*(?:本书简介|作品简介|本文文案|文案|內容簡介|内容简介|备注)(?:\s*[-—]{1,2})?\s*[:：]?\s*"),
    re.compile(r"^\s*(?:文案|内容简介|简介)\s*[:：]\s*"),
    re.compile(r"^\s*【[^】\n]{0,60}?(?:新文|完结|全文完|正文完|收藏|入V|预收)[^】\n]{0,40}】\s*"),
    re.compile(r"^\s*【[^】\n]{0,14}】\s*"),
    # 长方括号标签串（【双男主+位高权重+娱乐圈+团宠+主受】这类）：内含题材词才剥，避免吃掉正文方括号
    re.compile(
        r"^\s*【[^】\n]{0,40}?(?:双男主|主受|主攻|1\s*[Vv]1|[Ss][Cc]|HE|BE|OE|甜宠|娱乐圈|团宠|"
        r"穿越|重生|未来|微\s*H|正剧|弱攻强受|美攻强受|虫族|校园|互攻|强强|年下|年上)"
        r"[^】\n]{0,40}】\s*"
    ),
    re.compile(r"^[\s，、。；:：\-—·]+"),
]


def strip_meta_prefix(text: str, rounds: int = 30) -> str:
    """反复剥掉简介开头的站点元信息，直到没有可剥的（对齐 NCM1 ``strip_meta_prefix``）。"""
    value = (text or "").replace("\r", "").lstrip("\ufeff")
    for _ in range(max(1, rounds)):
        before = value
        for pat in _PREFIX_PATTERNS:
            value = pat.sub("", value, count=1)
        if value == before:
            break
    return value

# 句子里夹着的小广告片段（整句还有正文时只抠这段，诊断时标注命中片段）。
INLINE_AD = re.compile(
    r"(?:本[书文]由[^。！？\n]{0,40}?(?:上传|整理|制作|下载|提供|分享)[^。！？\n]{0,20}[。！]?)"
    r"|(?:网址\s*[:：]\s*\S+)"
    r"|(?:https?://\S+)"
    r"|(?:www\.[^\s，。！？）)]+)"
    r"|(?:Q{1,2}群?\s*[:：]?\s*[0-9\-、，, ]{5,})"
    r"|(?:群号\s*[:：]?\s*[0-9]{4,})"
    r"|(?:公众号\s*[:：]?\s*\S{1,20})",
    re.I,
)

_CIRC = r"\u2460-\u249b\u24d1-\u24e9"
_CODE_TOKEN = r"[0-9" + _CIRC + r"]{3,}"
_DECO = r"ღ✿★☆♡❀🌸🔖✦✧◇◆●○■□▲△※✪"
_CODE_JOIN = r"[0-9" + _CIRC + r"，,或和/、\s]"
CODE_SPAN = re.compile(
    r"[" + _DECO + r"]?\s*[" + _CIRC + r"]\s*" + _CODE_TOKEN
    + r"(?:" + _CODE_JOIN + r"*[" + _DECO + r"]?\s*[" + _CIRC + r"]?\s*" + _CODE_TOKEN + r")*"
    r"|(?:群|群聊|QQ|扣扣|抠抠|球球|秋秋)\s*[:：]?\s*[0-9" + _CIRC + r"，,或和/、\s]{4,}"
    r"|[（(【\[]\s*作品编号\s*[:：]?\s*\d+\s*[）)】\]]"
    r"|作品编号\s*[:：]?\s*\d+",
    re.I,
)

_LABEL_WORD = (
    r"原创|男男|男女|未来|微\s*H|正剧|弱攻强受|美攻强受|虫族|校园|娱乐圈|团宠|甜宠|"
    r"双男主|主受|主攻|互攻|强强|年下|年上|穿越|重生|玄幻|仙侠|都市|纯爱|百合|"
    r"1\s*[Vv]1|[Ss][Cc]|HE|BE|OE"
)
LABEL_SPAN = re.compile(
    r"(?:" + _LABEL_WORD + r")(?:\s*/\s*(?:" + _LABEL_WORD + r"))+"
)

HEAD_LABEL = re.compile(
    r"^\s*(?:来源|下载|出处|转自|整理|录入|校对|扫描|上传)\s*[:：]", re.I,
)

# 书头常见的一整行广告。
HEAD_AD = re.compile(
    r"此文件由|本文件由|该书由|本书由.{0,12}(?:上传|整理)|书友上传|共享平台"
    r"|本文是使用.{0,20}下载|下载器|DownloadAllContent"
    r"|网址\s*[:：]|www\.|https?://|\.(?:com|net|cn|org|cc|info|xyz|top)\b"
    r"|正在手打中|天才?一秒记住|牢记网址|最新网址|无广告"
    r"|来源\s*[:：]|整理者|扫文组|整理组|独家整理"
    r"|新浪微博|微博关注|更多推文|公众号|扫码|wb\s*[:：]|@[A-Za-z0-9_]"
    r"|移动书城|用户从网络|本品来自|本书内容为"
    r"|无偿分享|请勿搬运|文包|搬运|二传|散布|声明",
    re.I,
)

SPLIT_RE = re.compile(r"(?<=[。！？!?；;\n])")

#: 装饰 / 分隔符号（简介夹心剥离时的残留前缀）。
DECOR = r"[\s☆⌒★※=＝\-—~～∨↓·.，,、:：;；!！?？]+"

# 正文专用强广告词：只收无歧义引流结构 / 版权说法 / 网址。
BODY_AD_STRONG = re.compile(
    r"微信号\s*[:：]\s*\S|加\s*[vV微]\s*信\s*[:：]?\s*[A-Za-z0-9_\-]{5,}|扫码加微信|"
    r"公众号\s*[:：]\s*\S|"
    r"本书由|本文由|本文件由|本书来自|"
    r"本站(?:提供|网址|首发|收录|整理|上传|版权|所有|声明)|"
    r"论坛地址|首发于|最新网址|电子书下载|笔趣阁|顶点小说|69书吧|"
    r"资源分享|资源群|书友群|交流群|追更群|"
    r"版权归作者|如有侵权|侵犯到您|免责声明|不做任何负责|不负任何责任|内容版权|"
    r"www\.|https?://|\.(?:com|net|cn|org|cc|info|xyz|top|me)\b",
    re.I,
)

# 正文作者留言：只自动判「推广/预收/求票/入V上架」这类营销。
BODY_AUTHOR_MARKET = re.compile(
    r"新文已开|新文开更|已开新文|新文求|求预收|预收|求收藏|求评论|求营养液|求作收|"
    r"求个收藏|收藏此文章|点击收藏|求票|"
    r"入\s*[Vv](?![A-Za-z])|上架通知|本文将于|本周.{0,4}入V|上架公告|"
    r"感谢.{0,20}(?:霸王票|投雷|扔雷|地雷|营养液)|投出霸王票|霸王票.{0,12}小天使",
    re.I,
)

# 正文夹缝里真正的站点菜单残留。
BODY_NAV = re.compile(
    r"返回目录|回到目录|章节目录|加入书签|章节报错|章节错误|章节暂无|"
    r"手机版阅读|APP阅读|客户端阅读|笔趣阁|顶点小说|69书吧|电子书下载|"
    r"www\.|https?://|\.(?:com|net|cn|org|cc|info|xyz|top|me)\b",
    re.I,
)

# 署名 / 制作组短行。
SIGN_OFF = re.compile(
    r"^\s*(?:整理者|校对者|校订者|排版者|录入者|录书者|扫文组|整理组|手打组|校对组|"
    r"上传者|分享者|制作者|出品者|发布者)\s*[:：]\s*[^\n。！？!？…]{1,16}$"
    r"|^\s*(?:整理|校对|校订|排版|录入|录书|上传|分享|转载|制作|出品|发布)\s*[:：]\s*[^\n。！？!？…]{1,16}$"
    r"|^\s*(?:本文|本书|本文件|小说|全文)\s*由\s*(?:整理|校对|上传|分享|制作|手打)\b[^\n。！？!？…]{0,16}$",
    re.I,
)

_HAN_DIGITS = {
    "零": "0", "〇": "0", "一": "1", "壹": "1", "二": "2", "贰": "2", "两": "2",
    "三": "3", "叁": "3", "四": "4", "肆": "4", "五": "5", "伍": "5",
    "六": "6", "陆": "6", "七": "7", "柒": "7", "八": "8", "捌": "8",
    "九": "9", "玖": "9", "０": "0", "１": "1", "２": "2", "３": "3", "４": "4",
    "５": "5", "６": "6", "７": "7", "８": "8", "９": "9",
    "①": "1", "②": "2", "③": "3", "④": "4", "⑤": "5",
    "⑥": "6", "⑦": "7", "⑧": "8", "⑨": "9", "⑩": "10",
}

# 常见 QQ / 微信谐音 + 串号（数字归一后匹配）。
HOMOPHONE_AD = re.compile(
    r"(?:球球|秋秋|扣扣|丘丘|QQ|q\s*q|抠抠)\s*群?\s*[:：号]?\s*[0-9０-９一二三四五六七八九壹贰叁肆伍陆柒捌玖两]{5,}"
    r"|(?:微信|威信|薇信|v\s*信|vx|微x)\s*[:：号]?\s*[A-Za-z0-9_\-]{5,}"
    r"|群\s*(?:号|群)?\s*[:：]?\s*[0-9０-９一二三四五六七八九壹贰叁肆伍陆柒捌玖]{5,}",
    re.I,
)

# 剧情句读：长句里出现这些，说明是正文而不是广告，不整行删。
_PLOT_PUNCT = "。！？!？…"

#: 规则 → 复核置信度：high 机器可直删候选，low 必须人工判。
_RULE_CONFIDENCE = {
    "strong": "high",
    "homophone": "high",
    "signoff": "high",
    "nav": "low",
    "market": "low",
    "extra": "low",
    "head_label": "high",
    "head_ad": "high",
    "symbol_deco": "high",
    "author_note": "low",
    "site_meta": "low",
    "sentence": "high",
}


def _symbol_ratio(text: str) -> float:
    """非中英文、非数字的符号占比（对齐 NCM1 ``adclean._symbol_ratio``）。

    符号 = 既不在中文区间、也非字母数字、也非空白的字符；空串返回 0.0。
    """
    if not text:
        return 0.0
    symbol = sum(
        1 for ch in text
        if not ("\u4e00" <= ch <= "\u9fff") and not ch.isalnum() and not ch.isspace()
    )
    return symbol / max(1, len(text.strip()))

#: 复核弹窗默认裁决族（只读标注；本批不执行删除）。
#: 与 NCM1 ``DEFAULT_DROP_RULES`` 对齐：strong/homophone/signoff/market。
DEFAULT_DROP_RULES = {"strong", "homophone", "signoff", "market"}


def normalize_digits(text: str) -> str:
    """把汉字 / 全角 / 圈号数字归一为半角阿拉伯数字，供结构匹配用。"""
    return "".join(_HAN_DIGITS.get(ch, ch) for ch in (text or ""))


def _is_plot_sentence(value: str) -> bool:
    return len(value) > 30 and any(ch in _PLOT_PUNCT for ch in value)


def match_body_rule(
    line: str,
    keywords: Sequence[object] = (),
    patterns: Sequence[re.Pattern[str]] = (),
) -> str | None:
    """返回命中的正文规则名；未命中返回 ``None``。判定顺序对齐 NCM1。

    额外广告词 / 正则由调用方显式传入，模块内不保存会话状态。
    """
    value = (line or "").replace("\r", "").strip()
    if not value:
        return None
    if engine.is_chapter_line(value):
        return None
    if AUTHOR_NOTE_LABEL.match(value):
        return None
    if _is_plot_sentence(value):
        return None
    # 中等长度、且含剧情句读的复合句：不整行删，只抠其中引流片段。
    if len(value) >= 20 and any(ch in _PLOT_PUNCT for ch in value):
        return None
    if BODY_NAV.search(value):
        return "nav"
    if SIGN_OFF.match(value):
        return "signoff"
    if HOMOPHONE_AD.search(normalize_digits(value)):
        return "homophone"
    if BODY_AD_STRONG.search(value):
        return "strong"
    if BODY_AUTHOR_MARKET.search(value):
        return "market"
    if adlexicon.hit_extra_ad(value, keywords, patterns):
        return "extra"
    return None


def diagnose_body(
    text: str,
    context_lines: int = 1,
    extra_ad_keywords: Sequence[object] = (),
    extra_ad_patterns: Sequence[object] = (),
) -> list[dict]:
    """逐行定位正文疑点，返回 ``[{line_no, rule, confidence, line, context}]``。

    只读诊断，不改动原文；``context`` 给命中行前后各 ``context_lines`` 行。
    额外广告词 / 正则经显式上下文传入，不污染其他诊断会话。
    """
    keywords = adlexicon.clean_extra_keywords(extra_ad_keywords)
    patterns = adlexicon.compile_extra_patterns(extra_ad_patterns)
    lines = (text or "").replace("\r", "").split("\n")
    issues: list[dict] = []
    for idx, raw in enumerate(lines, start=1):
        line = raw.strip()
        if not line:
            continue
        rule = match_body_rule(line, keywords, patterns)
        if rule is None:
            continue
        lo = max(0, idx - 1 - context_lines)
        hi = min(len(lines), idx + context_lines)
        context = " / ".join(x.strip() for x in lines[lo:hi] if x.strip())
        issues.append({
            "line_no": idx,
            "rule": rule,
            "confidence": _RULE_CONFIDENCE.get(rule, "low"),
            "line": line,
            "context": context,
        })
    return issues


def _head_rule(
    value: str,
    keywords: Sequence[object] = (),
    patterns: Sequence[re.Pattern[str]] = (),
) -> str | None:
    """书头单行命中规则名（对齐 NCM1 ``is_ad_line``，不含书尾垃圾行判定）。

    判定顺序：纯符号装饰行 → 来源标签 → 书头广告整行 → 额外词。
    """
    if _symbol_ratio(value) > 0.5:
        return "symbol_deco"
    if HEAD_LABEL.match(value):
        return "head_label"
    if HEAD_AD.search(value):
        return "head_ad"
    if adlexicon.hit_extra_ad(value, keywords, patterns):
        return "extra"
    return None


def diagnose_head(
    head: str,
    max_lines: int = 10,
    extra_ad_keywords: Sequence[object] = (),
    extra_ad_patterns: Sequence[object] = (),
) -> list[dict]:
    """定位书头广告疑点，遵守停止边界：

    - 遇到「长句剧情行」（>30 字且以句末标点结尾）停止向下扩散；
    - 遇到非广告行即停；
    - 最多扫描前 ``max_lines`` 行空行之后的内容。

    返回结构与 :func:`diagnose_body` 一致；只读，不删除。
    """
    keywords = adlexicon.clean_extra_keywords(extra_ad_keywords)
    patterns = adlexicon.compile_extra_patterns(extra_ad_patterns)
    lines = (head or "").replace("\r", "").split("\n")
    issues: list[dict] = []
    scanned = 0
    idx = 0
    while idx < len(lines) and scanned < max_lines:
        current = lines[idx].strip()
        if not current:
            idx += 1
            continue
        scanned += 1
        if len(current) > 30 and current.endswith(("。", "！", "？", "…”")):
            break
        rule = _head_rule(current, keywords, patterns)
        if rule is None:
            break
        lo = max(0, idx - 1)
        hi = min(len(lines), idx + 2)
        context = " / ".join(x.strip() for x in lines[lo:hi] if x.strip())
        issues.append({
            "line_no": idx + 1,
            "rule": rule,
            "confidence": _RULE_CONFIDENCE.get(rule, "low"),
            "line": current,
            "context": context,
        })
        idx += 1
    return issues


def _trim_ad_clause(text: str) -> tuple[str, bool]:
    """从一句里剥掉广告 / 站点统计，尽量留下夹在后面的正文（纯计算建议，不落地）。"""
    value = text or ""
    changed = False
    for _ in range(20):
        m = AD_SENTENCE.search(value) or SITE_META.search(value)
        if not m:
            hm = HOMOPHONE_AD.search(normalize_digits(value))
            if hm:
                m = hm
        if not m:
            break
        head = value[: m.start()]
        head_clean = not (
            AD_SENTENCE.search(head)
            or SITE_META.search(head)
            or HOMOPHONE_AD.search(normalize_digits(head))
        )
        if len(re.sub(r"[\W\d_]", "", head)) >= 12 and head_clean:
            value = head + value[m.end():]
            changed = True
            break
        value = re.sub(r"^" + DECOR, "", value[m.end():])
        changed = True
    value = re.sub(r"^" + DECOR, "", value).strip()
    if CODE_SPAN.search(value):
        value = CODE_SPAN.sub(" ", value)
        value = re.sub(r"[ \t]{2,}", " ", value).strip()
    if LABEL_SPAN.search(value):
        value = LABEL_SPAN.sub(" ", value)
        value = re.sub(r"[ \t]{2,}", " ", value).strip()
    return value, changed


def diagnose_summary(
    summary: str,
    extra_ad_keywords: Sequence[object] = (),
    extra_ad_patterns: Sequence[object] = (),
) -> dict:
    """简介广告诊断（只读建议，不回写）。

    返回：
    - ``original``：原始简介；
    - ``length``：去空白长度；
    - ``insufficient_length``：不足 6 字边界（对齐 NCM1 退回口径）；
    - ``suspected_ad``：是否存在广告 / 站点统计 / 作者碎碎念句；
    - ``ad_sentences``：逐句疑点 ``[{line, rule, confidence, remain_suggestion}]``；
    - ``cleaned_suggestion``：可保留的建议文本（仅建议，不落地）；
    - ``changed``：建议文本相对原文是否有差异（短路口径对齐 NCM1 ``clean_summary``）。
    """
    original = summary or ""
    stripped = original.strip()
    if not stripped:
        return {
            "original": original,
            "length": 0,
            "insufficient_length": False,
            "suspected_ad": False,
            "ad_sentences": [],
            "cleaned_suggestion": "",
            "changed": False,
        }

    # 先剥开头那串「分类 + 书名 + 作者 + 完结状态 + 站点统计」前缀（对齐 NCM1 clean_summary）。
    prefix_stripped = strip_meta_prefix(stripped)
    keywords = adlexicon.clean_extra_keywords(extra_ad_keywords)
    patterns = adlexicon.compile_extra_patterns(extra_ad_patterns)
    sentences = [s for s in SPLIT_RE.split(prefix_stripped.replace("\r", "")) if s.strip()]
    kept: list[str] = []
    ad_sentences: list[dict] = []
    dropped = 0
    trimmed = 0
    for sentence in sentences:
        line = sentence.strip()
        if not line:
            continue
        if AUTHOR_NOTE.search(line):
            dropped += 1
            ad_sentences.append({
                "line": line, "rule": "author_note",
                "confidence": _RULE_CONFIDENCE["author_note"], "remain_suggestion": "",
            })
            continue
        hit = None
        if AD_SENTENCE.search(line):
            hit = "sentence"
        elif SITE_META.search(line):
            hit = "site_meta"
        elif adlexicon.hit_extra_ad(line, keywords, patterns):
            hit = "extra"
        elif HOMOPHONE_AD.search(normalize_digits(line)):
            hit = "homophone"
        if hit is not None:
            remain, changed_line = _trim_ad_clause(line)
            # 残留作品编号 / 标签串二次抠除（对齐 NCM1 clean_summary）。
            if CODE_SPAN.search(remain):
                remain = CODE_SPAN.sub(" ", remain)
                remain = re.sub(r"[ \t]{2,}", " ", remain).strip()
            if LABEL_SPAN.search(remain):
                remain = LABEL_SPAN.sub(" ", remain)
                remain = re.sub(r"[ \t]{2,}", " ", remain).strip()
            keep_remain = changed_line and len(re.sub(r"\W", "", remain)) >= 6
            ad_sentences.append({
                "line": line, "rule": hit,
                "confidence": _RULE_CONFIDENCE.get(hit, "low"),
                "remain_suggestion": remain if keep_remain else "",
            })
            if keep_remain:
                kept.append(remain)
                trimmed += 1
            else:
                dropped += 1
            continue
        cleaned = INLINE_AD.sub(" ", line)
        cleaned = re.sub(r"[ \t]{2,}", " ", cleaned).strip()
        if HOMOPHONE_AD.search(normalize_digits(cleaned)):
            cleaned = HOMOPHONE_AD.sub(" ", cleaned)
            cleaned = re.sub(r"[ \t]{2,}", " ", cleaned).strip()
        if CODE_SPAN.search(cleaned):
            cleaned = CODE_SPAN.sub(" ", cleaned)
            cleaned = re.sub(r"[ \t]{2,}", " ", cleaned).strip()
        if LABEL_SPAN.search(cleaned):
            cleaned = LABEL_SPAN.sub(" ", cleaned)
            cleaned = re.sub(r"[ \t]{2,}", " ", cleaned).strip()
        if cleaned != line:
            trimmed += 1
        if cleaned:
            kept.append(cleaned)

    body = re.sub(r"\s{2,}", " ", "".join(kept)).strip()
    body = re.sub(r"[（(【\[]\s*[:：]?\s*\d+\s*[）)】\]]", " ", body)
    body = re.sub(r"[（(【\[]\s*[）)】\]]", " ", body)
    body = re.sub(r"^[\s，、。；:：\-—]+", "", body)

    insufficient = len(body) < 6
    if insufficient:
        cleaned_suggestion = ""
        changed = True
    else:
        cleaned_suggestion = body[:400].rstrip(" ，。…") + ("…" if len(body) > 400 else "")
        # 对齐 NCM1 短路：既无整句删除、也无片段裁剪、且前缀未被剥时，简介视为未改动；
        # 有删除 / 裁剪 / 前缀剥离时，按 NCM1 口径用 body 与 stripped 原文比较是否有差异。
        changed = (
            False
            if (not dropped and not trimmed and prefix_stripped == stripped)
            else body != stripped
        )

    return {
        "original": original,
        "length": len(stripped),
        "insufficient_length": insufficient,
        "suspected_ad": bool(ad_sentences),
        "ad_sentences": ad_sentences,
        "cleaned_suggestion": cleaned_suggestion,
        "changed": changed,
    }


def _strip_inline_ad(line: str) -> tuple[str, int]:
    """抠掉一行里夹着的广告片段，保留其余正文；返回 ``(残留文本, 抠除片段数)``。"""
    value = line
    spans = 0
    for pattern in (INLINE_AD, HOMOPHONE_AD, CODE_SPAN, LABEL_SPAN):
        new_value, count = pattern.subn(" ", value)
        if count:
            spans += count
            value = new_value
    value = re.sub(r"[ \t]{2,}", " ", value).strip()
    return value, spans


def _normalize_decisions(
    decisions: dict[int, Any] | None,
) -> dict[int, dict[str, str]]:
    """归一化裁决记录：兼容 ``{line_no: "动作"}`` 旧字符串形状与 ``{line_no: {"action": ..., "text": ...}}`` 新形状。"""
    normalized: dict[int, dict[str, str]] = {}
    for line_no, decision in (decisions or {}).items():
        if isinstance(decision, dict):
            normalized[int(line_no)] = {
                "action": str(decision.get("action") or ""),
                "text": str(decision.get("text") or ""),
            }
        else:
            normalized[int(line_no)] = {"action": str(decision or ""), "text": ""}
    return normalized


def clean_body_by_diagnosis(
    text: str,
    decisions: dict[int, Any] | None = None,
    extra_ad_keywords: Sequence[object] = (),
    extra_ad_patterns: Sequence[object] = (),
    max_dropped: int = 200,
) -> tuple[str, int, int, list[str]]:
    """按诊断裁决重建正文（纯计算，不落地、不落库）。

    对齐 NCM1 ``adclean.clean_body`` 的清洗口径：

    - 命中正文规则的行，按人工裁决处理；未给裁决时，``DEFAULT_DROP_RULES`` 内的
      高置信族整行删除，其余低置信族只抠夹缝广告片段、保留残留正文；
    - 未命中规则的行原样保留，不做片段抠除；
    - ``decisions`` 形状：
      - ``{line_no: "drop" | "keep" | "edit"}``（旧字符串形状，兼容）；
      - ``{line_no: {"action": "drop" | "keep" | "edit", "text": "裁决文本"}}``；
      ``drop`` 整行删除、``keep`` 抠夹缝片段后保留残留、``edit`` 以裁决文本替换；
      ``edit`` 裁决文本为空时保留原行，不擅自删除；``line_no`` 与
      :func:`diagnose_body` 一致（1 基）。

    返回 ``(清洗后正文, 整行删除数, 抠除片段数, 被删行文本样本)``。
    """
    keywords = adlexicon.clean_extra_keywords(extra_ad_keywords)
    patterns = adlexicon.compile_extra_patterns(extra_ad_patterns)
    decisions = _normalize_decisions(decisions)
    lines = (text or "").replace("\r", "").split("\n")
    kept: list[str] = []
    removed = 0
    spans = 0
    dropped: list[str] = []
    for idx, raw in enumerate(lines, start=1):
        value = raw.strip()
        if not value:
            kept.append(raw)
            continue
        rule = match_body_rule(raw, keywords, patterns)
        entry = decisions.get(idx)
        action = entry["action"] if entry else None
        edit_text = entry["text"] if entry else ""
        if rule is None:
            # 未命中规则的正常正文原样保留，不做片段抠除。
            kept.append(raw)
            continue
        if action == "drop":
            removed += 1
            if len(dropped) < max_dropped:
                dropped.append(value)
            continue
        if action == "keep":
            residual, span = _strip_inline_ad(raw)
            spans += span
            if residual:
                kept.append(residual)
            continue
        if action == "edit":
            # 以用户裁决文本替换；裁决文本为空时保留原行，不擅自清洗。
            replacement = edit_text.strip()
            kept.append(replacement if replacement else raw)
            continue
        # 无裁决：默认高置信族整行删，低置信族抠片段保留。
        if rule in DEFAULT_DROP_RULES:
            removed += 1
            if len(dropped) < max_dropped:
                dropped.append(value)
            continue
        residual, span = _strip_inline_ad(raw)
        spans += span
        if residual:
            kept.append(residual)

    cleaned = "\n".join(kept)
    # 压扁连续空行（对齐 NCM1 空白压缩），不删除正文换行结构。
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned, removed, spans, dropped
