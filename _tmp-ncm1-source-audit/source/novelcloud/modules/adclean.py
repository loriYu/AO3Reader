"""广告/站点脏话清洗：书头、书尾、简介共用一套规则。

书尾那套在 completion_scan 里已经跑了一年多，这里只补「书头和简介」需要的东西：
简介里的广告常常和正文黏在同一行（「欢迎加入……资源群：192605260……本书由……整理……」），
按行删没用，得按句子判：一句里出现站点/群号/版权声明这类信号就整句丢掉。
"""
from __future__ import annotations

import re

from .completion_scan import is_junk_line
from .adlexicon import hit_extra_ad
from .parsers.txt import CHAPTER_RE

# 明显的广告句：命中任一强信号，整句丢弃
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

# 「作者有话说/作者的话/作话」标签行：保留，不当广告删。
# 覆盖变体：纯标签【作者有话说】、带 emoji【📢作者有话说】、圆括号（作者有话说，…）、
# 冒号标签行「作者有话说：…」。只要行首是作者话标签，整行放行，后面的内容进复核工作台判。
_AUTHOR_NOTE_WORDS = r"(?:作者有话说|作者有话要说|作者的话|作者留言|作者话|作话)"
AUTHOR_NOTE_LABEL = re.compile(
    r"^\s*[（(【\[]?\s*[^\u4e00-\u9fffA-Za-z]{0,4}?"
    + _AUTHOR_NOTE_WORDS + r"\s*[，,：:）)】\]]?[^\n]*$",
    re.I,
)

# 作者自己的碎碎念（开新文、求收藏、入V、请假、作话）——不是简介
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

# 站点元信息（晋江/起点等文头统计），不是简介内容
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
    """反复剥掉简介开头的站点元信息，直到没有可剥的。"""
    value = (text or "").replace("\r", "").lstrip("\ufeff")
    for _ in range(max(1, rounds)):
        before = value
        for pat in _PREFIX_PATTERNS:
            value = pat.sub("", value, count=1)
        if value == before:
            break
    return value

# 句子里夹着的小广告片段（整句还有正文时只抠这段）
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

# 裸圈号/拆字编号串（没有「群号」前缀也能认）：①3949463① 这类，含「或/和」连接的多段号；以及【作品编号：237255】。
# 圈数字覆盖 Enclosed Alphanumerics 主体 U+2460-249B（①-⑳/⑴-⒇/⒈-⒛）及 U+24D1-24E9。
_CIRC = r"\u2460-\u249b\u24d1-\u24e9"
_CODE_TOKEN = r"[0-9" + _CIRC + r"]{3,}"
# 常见装饰/前缀符号（ღ✿★☆♡❀ 等），群号常裹在这些符号后面。
_DECO = r"ღ✿★☆♡❀🌸🔖✦✧◇◆●○■□▲△※✪"
# 号串内部允许出现的连接字符（圈号/数字/逗号/或/和/斜杠/空格）。
_CODE_JOIN = r"[0-9" + _CIRC + r"，,或和/、\s]"
CODE_SPAN = re.compile(
    r"[" + _DECO + r"]?\s*[" + _CIRC + r"]\s*" + _CODE_TOKEN
    + r"(?:" + _CODE_JOIN + r"*[" + _DECO + r"]?\s*[" + _CIRC + r"]?\s*" + _CODE_TOKEN + r")*"
    # 群/群聊前缀起头的混排号串（群①，1037⑨6821）
    r"|(?:群|群聊|QQ|扣扣|抠抠|球球|秋秋)\s*[:：]?\s*[0-9" + _CIRC + r"，,或和/、\s]{4,}"
    # 作品编号整段（含成对圆/方括号）
    r"|[（(【\[]\s*作品编号\s*[:：]?\s*\d+\s*[）)】\]]"
    r"|作品编号\s*[:：]?\s*\d+",
    re.I,
)

# 斜杠分隔的题材标签串：原创 / 男男 / 未来 / 微H / 正剧 / 弱攻强受 / 美攻强受 这类连续多段标签。
_LABEL_WORD = (
    r"原创|男男|男女|未来|微\s*H|正剧|弱攻强受|美攻强受|虫族|校园|娱乐圈|团宠|甜宠|"
    r"双男主|主受|主攻|互攻|强强|年下|年上|穿越|重生|玄幻|仙侠|都市|纯爱|百合|"
    r"1\s*[Vv]1|[Ss][Cc]|HE|BE|OE"
)
LABEL_SPAN = re.compile(
    r"(?:" + _LABEL_WORD + r")(?:\s*/\s*(?:" + _LABEL_WORD + r"))+"
)

HEAD_LABEL = re.compile(
    r"^\s*(?:来源|下载|出处|转自|整理|录入|校对|扫描|上传)\s*[:：]", re.I
)

# 书头常见的一整行广告（比书尾那套规则多认识几种说法）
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


def is_ad_line(line: str) -> bool:
    """整行都是广告/站点信息（书尾规则 + 书头专有话术 + 纯符号装饰行 + 手工规则）。"""
    value = (line or "").replace("\r", "").strip()
    if not value:
        return True
    if _symbol_ratio(value) > 0.5:
        return True
    if HEAD_LABEL.match(value) or HEAD_AD.search(value):
        return True
    if hit_extra_ad(value):
        return True
    return is_junk_line(value)


def _symbol_ratio(text: str) -> float:
    """非中英文、非数字的符号占比（★☆⊹⊱ 这类装饰分隔线）。"""
    if not text:
        return 0.0
    symbol = sum(
        1 for ch in text
        if not ("\u4e00" <= ch <= "\u9fff") and not ch.isalnum() and not ch.isspace()
    )
    return symbol / max(1, len(text.strip()))


def strip_ad_spans(text: str) -> str:
    if not text:
        return ""
    cleaned = INLINE_AD.sub(" ", text)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    return cleaned.strip()


# ---- 正文中间夹缝：站点菜单/引流/署名行 ----
# 这类常夹在章节之间，既不在书头也不在书尾，原有头尾规则扫不到。

# 正文专用强广告词：只收无歧义的引流结构/版权说法/网址。
# 刻意不含淘宝/天猫/京东/拼多多/种草/优惠券/公众号/更多好看/裸微信这类会在剧情
# 对话里冒头的口语词——它们在正文里是道具或提及，整行删会误伤；真广告通常和网址、
# 群号、联系方式结构同行，由结构词带走。宽表 AD_SENTENCE / SITE_META 是给简介、
# 书头尾用的，正文不直接套，避免误杀。
BODY_AD_STRONG = re.compile(
    # 联系方式结构：微信号/加微信后跟号，公众号后跟号或名
    r"微信号\s*[:：]\s*\S|加\s*[vV微]\s*信\s*[:：]?\s*[A-Za-z0-9_\-]{5,}|扫码加微信|"
    r"公众号\s*[:：]\s*\S|"
    # 站点/下载/制作方
    r"本书由|本文由|本文件由|本书来自|"
    r"本站(?:提供|网址|首发|收录|整理|上传|版权|所有|声明)|"
    r"论坛地址|首发于|最新网址|电子书下载|笔趣阁|顶点小说|69书吧|"
    r"资源分享|资源群|书友群|交流群|追更群|"
    # 版权免责
    r"版权归作者|如有侵权|侵犯到您|免责声明|不做任何负责|不负任何责任|内容版权|"
    # 网址
    r"www\.|https?://|\.(?:com|net|cn|org|cc|info|xyz|top|me)\b",
    re.I,
)

# 正文作者留言：只自动删「推广/预收/求票/入V上架」这类营销。
# 排雷、请假、作话、连载状态（加更/日更/断更）、作者剧情补充、CP答疑等阅读说明一律
# 保留，进复核工作台人工判，不在这里整行删。感谢打赏落款要求感谢/小天使结构，
# 裸「地雷/霸王票」在对话里是道具词，放行。
BODY_AUTHOR_MARKET = re.compile(
    r"新文已开|新文开更|已开新文|新文求|求预收|预收|求收藏|求评论|求营养液|求作收|"
    r"求个收藏|收藏此文章|点击收藏|求票|"
    r"入\s*[Vv](?![A-Za-z])|上架通知|本文将于|本周.{0,4}入V|上架公告|"
    r"感谢.{0,20}(?:霸王票|投雷|扔雷|地雷|营养液)|投出霸王票|霸王票.{0,12}小天使",
    re.I,
)

# 正文夹缝里真正的站点菜单残留；去掉「上一章/下一章」这类会和作者预告撞车的词。
BODY_NAV = re.compile(
    r"返回目录|回到目录|章节目录|加入书签|章节报错|章节错误|章节暂无|"
    r"手机版阅读|APP阅读|客户端阅读|笔趣阁|顶点小说|69书吧|电子书下载|"
    r"www\.|https?://|\.(?:com|net|cn|org|cc|info|xyz|top|me)\b",
    re.I,
)

# 署名/制作组短行：落款词后必须跟冒号 + 短署名，或「本文/本书由…整理」句式；
# 裸「分享/制作/出品」后面接正文句子不算落款（避免切掉 BGM 提示、剧情叙述）。
SIGN_OFF = re.compile(
    r"^\s*(?:整理者|校对者|校订者|排版者|录入者|录书者|扫文组|整理组|手打组|校对组|"
    r"上传者|分享者|制作者|出品者|发布者)\s*[:：]\s*[^\n。！？!？…]{1,16}$"
    r"|^\s*(?:整理|校对|校订|排版|录入|录书|上传|分享|转载|制作|出品|发布)\s*[:：]\s*[^\n。！？!？…]{1,16}$"
    r"|^\s*(?:本文|本书|本文件|小说|全文)\s*由\s*(?:整理|校对|上传|分享|制作|手打)\b[^\n。！？!？…]{0,16}$",
    re.I,
)

# 汉字/大写数字 → 半角数字（群号写成「壹贰叁」「一二三四」时先归一再匹配）。
_HAN_DIGITS = {
    "零": "0", "〇": "0", "一": "1", "壹": "1", "二": "2", "贰": "2", "两": "2",
    "三": "3", "叁": "3", "四": "4", "肆": "4", "五": "5", "伍": "5",
    "六": "6", "陆": "6", "七": "7", "柒": "7", "八": "8", "捌": "8",
    "九": "9", "玖": "9", "０": "0", "１": "1", "２": "2", "３": "3", "４": "4",
    "５": "5", "６": "6", "７": "7", "８": "8", "９": "9",
    "①": "1", "②": "2", "③": "3", "④": "4", "⑤": "5",
    "⑥": "6", "⑦": "7", "⑧": "8", "⑨": "9", "⑩": "10",
}


def normalize_digits(text: str) -> str:
    """把汉字/全角数字归一为半角阿拉伯数字，供结构匹配用。"""
    return "".join(_HAN_DIGITS.get(ch, ch) for ch in (text or ""))


# 常见 QQ/微信谐音 + 串号（数字已归一后匹配；这里直接兼容汉字数字与半角）。
# 微信必须是完整变体（微信/威信/薇信/v信/vx/微x），裸「微」字不算，避免切进
# "略微dirty""微妙"这类正文。
HOMOPHONE_AD = re.compile(
    r"(?:球球|秋秋|扣扣|丘丘|QQ|q\s*q|抠抠)\s*群?\s*[:：号]?\s*[0-9０-９一二三四五六七八九壹贰叁肆伍陆柒捌玖两]{5,}"
    r"|(?:微信|威信|薇信|v\s*信|vx|微x)\s*[:：号]?\s*[A-Za-z0-9_\-]{5,}"
    r"|群\s*(?:号|群)?\s*[:：]?\s*[0-9０-９一二三四五六七八九壹贰叁肆伍陆柒捌玖]{5,}",
    re.I,
)

# 剧情句读：长句里出现这些，说明是正文而不是广告，不整行删。
_PLOT_PUNCT = "。！？!？…"


def _is_plot_sentence(value: str) -> bool:
    return len(value) > 30 and any(ch in _PLOT_PUNCT for ch in value)


def match_body_rule(line: str) -> str | None:
    """返回命中的正文规则名（供诊断定位/复核界面展示）；未命中返回 None。

    判定顺序与 :func:`is_body_ad_line` 保持一致，只是把命中是哪一条拆出来。
    """
    value = (line or "").replace("\r", "").strip()
    if not value:
        return None
    if CHAPTER_RE.match(value):
        return None
    if AUTHOR_NOTE_LABEL.match(value):
        return None
    if _is_plot_sentence(value):
        return None
    # 中等长度、且含剧情句读的复合句：不整行删，只抠其中的引流片段。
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
    if hit_extra_ad(value):
        return "extra"
    return None


# 规则 → 复核置信度：high 机器可直删候选，low 必须人工判。
_RULE_CONFIDENCE = {
    "strong": "high",
    "homophone": "high",
    "signoff": "high",
    "nav": "low",
    "market": "low",
    "extra": "low",
}

# 复核弹窗默认裁决：这些规则命中的疑点默认「删除」；其余（nav/extra）默认保留由人工判。
# market 为作者营销/预收/入V/感谢打赏反馈类，按口径默认删；排雷/请假/连载状态不会落到这条。
DEFAULT_DROP_RULES = {"strong", "homophone", "signoff", "market"}


def diagnose_body(text: str, context_lines: int = 1) -> list[dict]:
    """逐行定位正文疑点，返回 [{line_no, rule, confidence, line, context}]。

    只读诊断，不改动原文；供复核工作台逐条裁决。``context`` 给命中行前后各
    ``context_lines`` 行，便于人工不读全书也能判断是不是误伤。
    """
    lines = (text or "").replace("\r", "").split("\n")
    issues: list[dict] = []
    for idx, raw in enumerate(lines, start=1):
        line = raw.strip()
        if not line:
            continue
        rule = match_body_rule(line)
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


def is_body_ad_line(line: str) -> bool:
    """正文中间某一行是不是广告/导航/署名行。

    正文清洗口径比书头尾窄得多：只认**强广告信号**（网址、群号、导航菜单、
    署名制作组、明确引流/版权广告词、手工词库）。刻意不接书头尾那套
    「符号占比高就删」「弱词短行就删」——那会把正文里的短对话、拟声、
    单字应答一起误杀掉。带剧情句读的复合句也不整行删，只抠片段。
    """
    return match_body_rule(line) is not None


def clean_body(text: str) -> tuple[str, int, int, list[str]]:
    """逐行清洗正文：删广告/导航/署名行，抠行内引流片段，压扁连续空行。

    返回 ``(清洗后文本, 删除行数, 抠除片段数, 被删行原文列表)``。长句剧情正文一律不整行删，
    只对其中的引流片段做抠除；删到不足时由调用方决定是否回退。
    """
    original = text or ""
    if not original.strip():
        return original, 0, 0, []
    kept: list[str] = []
    dropped: list[str] = []
    spans = 0
    blank_run = 0
    for raw in original.replace("\r", "").split("\n"):
        line = raw.strip()
        if not line:
            blank_run += 1
            if blank_run == 1:
                kept.append("")
            continue
        blank_run = 0
        if is_body_ad_line(line):
            dropped.append(line)
            continue
        cleaned = strip_ad_spans(line)
        if HOMOPHONE_AD.search(normalize_digits(cleaned)):
            cleaned = HOMOPHONE_AD.sub(" ", cleaned)
            cleaned = re.sub(r"[ \t]{2,}", " ", cleaned).strip()
        if cleaned != line:
            spans += 1
        if cleaned:
            kept.append(cleaned)
    body = "\n".join(kept)
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    return body, len(dropped), spans, dropped


def clean_head(head: str, max_lines: int = 10) -> str:
    """去掉书头前几行广告/文案块，保留正文。

    见到「长句正文」（超过 30 字且带句号）就停手：哪怕它里面恰好有「整理」这类词，
    也不能当广告删——删了就是把文案开头吃掉了。
    """
    lines = (head or "").replace("\r", "").split("\n")
    removed = 0
    while lines and removed < max_lines:
        idx = 0
        while idx < len(lines) and not lines[idx].strip():
            idx += 1
        if idx >= len(lines):
            break
        current = lines[idx].strip()
        if len(current) > 30 and current.endswith(("。", "！", "？", "…”")):
            break
        if not is_ad_line(current):
            break
        del lines[idx]
        removed += 1
    return "\n".join(lines)


DECOR = r"[\s☆⌒★※=＝\-—~～∨↓·.，,、:：;；!！?？]+"


def _trim_ad_clause(text: str) -> tuple[str, bool]:
    """从一句里剥掉广告/站点统计，尽量留下夹在后面的正文。

    逐个命中处理：命中点前面若已有足够长、且自己不带广告信号的文字，
    那前面的就是正文，只抠命中段；否则从开头一路算广告删掉。
    谐音/拆字群号在归一化数字后匹配，归一化逐字符替换、长度不变，位置可直接复用。
    """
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


def clean_summary(summary: str) -> tuple[str, bool]:
    """清洗已存的简介：按句子判广告，命中整句丢；残留片段再抠一遍。

    返回 (清洗后文本, 是否有改动)。清洗后不足 6 个字就退回原文，
    宁可留脏字也不能把简介删空。
    """
    original = summary or ""
    if not original.strip():
        return original, False

    # 先剥开头那串「分类 + 书名 + 作者 + 晋江VIP + 收藏/积分统计 + 本书简介：」
    prefix_stripped = strip_meta_prefix(original)
    sentences = [s for s in SPLIT_RE.split(prefix_stripped.replace("\r", "")) if s.strip()]
    kept: list[str] = []
    dropped = 0
    trimmed = 0
    for sentence in sentences:
        line = sentence.strip()
        if not line:
            continue
        # 作者碎碎念（开新文、求收藏、入V、请假）整句丢
        if AUTHOR_NOTE.search(line):
            dropped += 1
            continue
        # 站点统计句（总书评数/营养液/文章积分/晋江VIP…）不是简介；
        # 谐音/拆字群号（球球/秋秋/群⑥⑧…）归一化后一并识别。
        if (
            AD_SENTENCE.search(line)
            or SITE_META.search(line)
            or hit_extra_ad(line)
            or HOMOPHONE_AD.search(normalize_digits(line))
        ):
            # 广告常和正文黏在一句里（「……优惠券都有 沈青梧穿成女配……」），
            # 能剥出正文就留正文，剥不干净才整句丢。
            remain, changed_line = _trim_ad_clause(line)
            if changed_line and len(re.sub(r"\W", "", remain)) >= 6:
                trimmed += 1
                kept.append(remain)
            else:
                dropped += 1
            continue
        cleaned = strip_ad_spans(line)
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

    if not dropped and not trimmed and prefix_stripped == original:
        return original, False

    body = re.sub(r"\s{2,}", " ", "".join(kept)).strip()
    # 作品编号剥离后可能残留的孤立编号括号/空括号/孤冒号
    body = re.sub(r"[（(【\[]\s*[:：]?\s*\d+\s*[）)】\]]", " ", body)
    body = re.sub(r"[（(【\[]\s*[）)】\]]", " ", body)
    body = re.sub(r"^[\s，、。；:：\-—]+", "", body)
    if len(body) < 6:
        # 整段都是广告：交给调用方去读原文重取，这里先给空串
        return "", True
    body = body[:400].rstrip(" ，。…") + ("…" if len(body) > 400 else "")
    return body, body != original.strip()
