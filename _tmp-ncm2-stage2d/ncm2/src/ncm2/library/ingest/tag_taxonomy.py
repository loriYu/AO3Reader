"""标签分类词体系与正文标签 / 简介抽取纯函数（迁入自 NCM1 ``modules/tagging.py``）。

只读线索层：只产出 ``[{"g": 分组, "t": 标签}]`` 与简介文本，不写库、不改资料
元数据、不触网络。规则常量、正则、分组顺序、别名映射、否定 / 歧义口径逐项对齐
NCM1 固定 SHA ``eaa3665830a91b8944e3c68ff9f96152f7ec4eb4``。

广告 / 站点噪音规则复用既有 ``rules.ad_diagnosis`` 与
``library.ingest.completion_signals`` 的纯函数，不在本模块复制第二套广告规则。
"""

from __future__ import annotations

import json
import re

from ...rules import adlexicon, ad_diagnosis
from . import completion_signals

# ---- 复用既有广告 / 站点噪音纯函数（对齐 N1 adclean 同名符号） ----
SITE_META = ad_diagnosis.SITE_META
CODE_SPAN = ad_diagnosis.CODE_SPAN
LABEL_SPAN = ad_diagnosis.LABEL_SPAN
HOMOPHONE_AD = ad_diagnosis.HOMOPHONE_AD
INLINE_AD = ad_diagnosis.INLINE_AD
HEAD_LABEL = ad_diagnosis.HEAD_LABEL
HEAD_AD = ad_diagnosis.HEAD_AD
strip_meta_prefix = ad_diagnosis.strip_meta_prefix
normalize_digits = ad_diagnosis.normalize_digits
is_junk_line = completion_signals.is_junk_line


def _symbol_ratio(text: str) -> float:
    return ad_diagnosis._symbol_ratio(text)


def is_ad_line(line: str) -> bool:
    """整行都是广告 / 站点信息（书尾垃圾行 + 书头专有话术 + 纯符号装饰行 + 手工规则）。"""
    value = (line or "").replace("\r", "").strip()
    if not value:
        return True
    if _symbol_ratio(value) > 0.5:
        return True
    if HEAD_LABEL.match(value) or HEAD_AD.search(value):
        return True
    if adlexicon.hit_extra_ad(value):
        return True
    return is_junk_line(value)


def is_body_ad_line(line: str) -> bool:
    """正文中间某一行是不是广告 / 导航 / 署名行（对齐 N1 adclean.is_body_ad_line）。"""
    return ad_diagnosis.match_body_rule(line) is not None


def strip_ad_spans(text: str) -> str:
    """抠除句内引流片段（网址 / 群号 / 署名等），不整句丢弃。"""
    if not text:
        return ""
    cleaned = INLINE_AD.sub(" ", text)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    return cleaned.strip()


def clean_head(head: str, max_lines: int = 10) -> str:
    """去掉书头前几行广告 / 文案块，保留正文（对齐 N1 adclean.clean_head）。"""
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


# ---------------- 标签体系 ----------------
TAXONOMY: list[tuple[str, str, str]] = [
    # 性向
    ("性向", "无CP", "无cp 无CP 无西皮 清水向 清水"),
    ("性向", "BL", "BL bl 耽美 纯爱 古耽 男男"),
    ("性向", "BG", "BG bg 言情向"),
    ("性向", "GL", "GL gl 百合"),
    ("性向", "GB", "GB gb 女攻"),
    ("性向", "双性", "双性 双x 双X 双 intersex 双性人"),
    ("性向", "混合性向", "混合性向"),
    # 世界观背景
    ("世界观背景", "现代", "现代 都市 现代都市 现代架空 都会"),
    ("世界观背景", "古代", "古代 古言 古风 古代架空 古典"),
    ("世界观背景", "未来", "未来 未来架空 科幻"),
    ("世界观背景", "星际", "星际 太空"),
    ("世界观背景", "末世", "末世 末日 丧尸"),
    ("世界观背景", "民国", "民国 民国旧影"),
    ("世界观背景", "玄幻仙侠", "玄幻 仙侠 仙侠修真 修真 修仙 东方玄幻"),
    ("世界观背景", "西幻", "西幻 西方奇幻 奇幻 奇幻魔幻 魔法幻情 异世大陆 异世 血族 吸血鬼 骑士与剑 魔法世界 魔法师 圣骑士 堕天使 天使族 恶魔领主"),
    ("世界观背景", "性别转换", "性别转换 女穿男 男穿女 性转"),
    ("世界观背景", "武侠", "武侠 江湖恩怨"),
    ("世界观背景", "无限流", "无限流 无限恐怖 无限"),
    ("世界观背景", "穿书", "穿书"),
    ("世界观背景", "穿越", "穿越 穿越时空 古穿今 清穿"),
    ("世界观背景", "重生", "重生 双重生"),
    ("世界观背景", "快穿", "快穿"),
    ("世界观背景", "系统", "系统 系统流"),
    ("世界观背景", "玄学", "玄学 玄学风"),
    ("世界观背景", "灵异神怪", "灵异 灵异神怪 神怪"),
    ("世界观背景", "兽人", "兽人 人鱼 鲛人"),
    ("世界观背景", "女尊", "女尊"),
    ("世界观背景", "哨向", "哨向"),
    ("世界观背景", "ABO", "ABO abo 信息素"),
    ("世界观背景", "全息", "全息"),
    ("世界观背景", "机甲", "机甲"),
    ("世界观背景", "虫族", "虫族"),
    ("世界观背景", "位面", "位面"),
    ("世界观背景", "随身空间", "随身空间"),
    ("世界观背景", "异能", "异能 金手指"),
    # 题材
    ("题材", "豪门世家", "豪门世家 豪门 高干"),
    ("题材", "种田文", "种田文 种田 布衣生活 市井生活"),
    ("题材", "宫廷权谋", "宫廷权谋 宫廷 宫斗 朝堂之上 宫廷侯爵"),
    ("题材", "娱乐圈", "娱乐圈 恋综 娃综 亲子综艺 带娃综艺"),
    ("题材", "校园", "校园 花季雨季"),
    ("题材", "电竞", "电竞"),
    ("题材", "直播", "直播"),
    ("题材", "美食", "美食"),
    ("题材", "萌宠", "萌宠"),
    ("题材", "经营", "经营 赚钱"),
    ("题材", "心声", "心声"),
    ("题材", "黑道", "黑道 黑帮"),
    ("题材", "基建", "基建"),
    ("题材", "年代文", "年代文 年代 七零 六零 八零 九零"),
    ("题材", "网游", "网游 游戏网游"),
    ("题材", "竞技", "竞技 足球"),
    ("题材", "职场", "职场"),
    ("题材", "医生", "医生"),
    ("题材", "科举", "科举"),
    ("题材", "女配", "女配"),
    ("题材", "女强", "女强"),
    ("题材", "打脸", "打脸"),
    ("题材", "逆袭", "逆袭"),
    ("题材", "复仇虐渣", "复仇虐渣 复仇"),
    ("题材", "升级流", "升级流"),
    ("题材", "团宠", "团宠"),
    ("题材", "马甲文", "马甲文"),
    ("题材", "短篇", "短篇 短篇集 短篇合集 故事集"),
    # 文风氛围
    ("文风氛围", "甜文", "甜文 甜宠 小甜饼"),
    ("文风氛围", "爽文", "爽文 苏爽"),
    ("文风氛围", "轻松", "轻松 温馨"),
    ("文风氛围", "治愈", "治愈"),
    ("文风氛围", "正剧", "正剧"),
    ("文风氛围", "狗血", "狗血"),
    ("文风氛围", "虐文", "虐文 虐恋情深 虐心 虐身 虐恋"),
    ("文风氛围", "致郁", "致郁 致郁系 郁文 压抑 阴郁 丧文 丧系 悲凉 玻璃渣 刀文 刀子 意难平"),
    ("文风氛围", "悬疑", "悬疑 悬疑推理"),
    ("文风氛围", "惊悚", "惊悚 恐怖"),
    ("文风氛围", "刑侦", "刑侦"),
    ("文风氛围", "暗黑", "暗黑 重口"),
    ("文风氛围", "三观不正", "三观不正"),
    ("文风氛围", "沙雕", "沙雕 搞笑 爆笑"),
    ("文风氛围", "热血", "热血"),
    ("文风氛围", "慢热", "慢热"),
    # 亲密戏份
    ("亲密戏份", "1V1", "1v1 1V1 一对一 结局1v1 结局一对一"),
    ("亲密戏份", "NP", "NP np 3p 3P 一受多攻 过程np"),
    ("亲密戏份", "NPH", "NPH nph"),
    ("亲密戏份", "H", "H文 H h文"),
    ("亲密戏份", "高H", "高H 高h"),
    ("亲密戏份", "肉文", "肉文 有肉 肉多 纯肉 多肉 fw肉 cp肉 fw 现代肉文"),
    ("亲密戏份", "肉渣", "肉渣"),
    ("亲密戏份", "荤素均衡", "荤素均衡"),
    ("亲密戏份", "产乳", "产乳 双产"),
    ("亲密戏份", "生子", "生子 双性生子"),
    ("亲密戏份", "BDSM", "BDSM bdsm SM sm sp"),
    ("亲密戏份", "调教", "调教"),
    ("亲密戏份", "人兽", "人兽"),
    ("亲密戏份", "人外", "人外"),
    ("亲密戏份", "催眠", "催眠"),
    # 感情关系
    ("感情关系", "万人迷", "万人迷"),
    ("感情关系", "直掰弯", "直掰弯"),
    ("感情关系", "MB", "MB mb"),
    ("感情关系", "上下级", "上下级"),
    ("感情关系", "师生", "师生"),
    ("感情关系", "开放关系", "开放关系"),
    ("感情关系", "室友", "室友"),
    ("感情关系", "养成", "养成"),
    ("感情关系", "NTR", "NTR ntr"),
    ("感情关系", "青梅竹马", "青梅竹马 竹马 竹马竹马"),
    ("感情关系", "病娇", "病娇"),
    ("感情关系", "父子", "父子"),
    ("感情关系", "破镜重圆", "破镜重圆"),
    ("感情关系", "水仙", "水仙"),
    ("感情关系", "先婚后爱", "先婚后爱"),
    ("感情关系", "暧昧", "暧昧"),
    ("感情关系", "骨科", "骨科 伪骨科 兄妹 兄弟"),
    ("感情关系", "暗恋", "暗恋 双向暗恋"),
    ("感情关系", "强制爱", "强制爱 强制 强取豪夺 囚禁"),
    ("感情关系", "忠犬", "忠犬"),
    ("感情关系", "相爱相杀", "相爱相杀"),
    ("感情关系", "年下", "年下"),
    ("感情关系", "年上", "年上"),
    ("感情关系", "姐弟恋", "姐弟恋 年龄差"),
    ("感情关系", "天作之合", "天作之合"),
    ("感情关系", "情有独钟", "情有独钟"),
    ("感情关系", "欢喜冤家", "欢喜冤家"),
    ("感情关系", "追妻火葬场", "追妻火葬场 火葬场"),
    ("感情关系", "久别重逢", "久别重逢"),
    ("感情关系", "双向救赎", "双向救赎"),
    ("感情关系", "出轨", "出轨"),
    ("感情关系", "乱伦", "乱伦 父女"),
    ("感情关系", "互宠", "互宠"),
    ("感情关系", "强强", "强强 强攻强受"),
    # 体位视角
    ("体位视角", "主攻", "主攻"),
    ("体位视角", "主受", "主受"),
    ("体位视角", "互攻", "互攻"),
    ("体位视角", "总攻", "总攻"),
    ("体位视角", "总受", "总受"),
    ("体位视角", "美攻强受", "美攻强受 弱攻强受 强攻弱受 美强"),
    # 同人二次元
    ("同人二次元", "综漫", "综漫 综漫同人"),
    ("同人二次元", "文野", "文野"),
    ("同人二次元", "咒回", "咒回 咒术回战"),
    ("同人二次元", "柯南", "柯南"),
    ("同人二次元", "火影", "火影"),
    ("同人二次元", "家教", "家教"),
    ("同人二次元", "网王", "网王"),
    ("同人二次元", "黑篮", "黑篮"),
    ("同人二次元", "少年漫", "少年漫"),
    ("同人二次元", "少女漫", "少女漫"),
    ("同人二次元", "综英美", "综英美 英美衍生 超级英雄 DC"),
    ("同人二次元", "美娱", "美娱"),
    ("同人二次元", "HP同人", "HP同人 哈利波特"),
    ("同人二次元", "红楼", "红楼 红楼梦"),
    ("同人二次元", "名著", "名著 古典名著 西方名著"),
    ("同人二次元", "聊斋", "聊斋"),
    ("同人二次元", "黑塔利亚", "黑塔利亚"),
    ("同人二次元", "综武侠", "综武侠"),
    ("同人二次元", "同人", "同人 衍生 原著衍生 西游"),
    # 结局向
    ("结局向", "HE", "he 好结局 圆满结局 甜结局 结局he"),
    ("结局向", "BE", "be 悲剧结局 悲惨结局 结局be"),
    ("结局向", "OE", "oe 开放式结局 开放结局 开放式"),
]

ALIAS: dict[str, str] = {}
TAG_GROUP: dict[str, str] = {}
GROUP_ORDER: list[str] = []
for _group, _tag, _aliases in TAXONOMY:
    TAG_GROUP[_tag] = _group
    if _group not in GROUP_ORDER:
        GROUP_ORDER.append(_group)
    ALIAS[_tag.lower()] = _tag
    for _a in _aliases.split():
        ALIAS[_a.lower()] = _tag

# HE/BE/OE 只走词边界正则，不进 ALIAS 子串匹配，免得 the/she/her/heart/hell 这类被误判成 HE。
for _k in ("he", "be", "oe"):
    ALIAS.pop(_k, None)

PATTERNS = [
    (re.compile(r"(?<![A-Za-z])1V1(?![A-Za-z])", re.I), "1V1"),
    (re.compile(r"(?<![A-Za-z])NPH(?![A-Za-z])", re.I), "NPH"),
    (re.compile(r"(?<![A-Za-z])NP(?![A-Za-z])", re.I), "NP"),
    (re.compile(r"(?<![A-Za-z])3P(?![A-Za-z])", re.I), "NP"),
    (re.compile(r"(?<![A-Za-z])H(?![A-Za-z])"), "H"),
    (re.compile(r"(?<![A-Za-z])BDSM(?![A-Za-z])", re.I), "BDSM"),
    (re.compile(r"(?<![A-Za-z])SM(?![A-Za-z])", re.I), "BDSM"),
    (re.compile(r"(?<![A-Za-z])SP(?![A-Za-z])", re.I), "BDSM"),
    (re.compile(r"(?<![A-Za-z])MB(?![A-Za-z])", re.I), "MB"),
    (re.compile(r"(?<![A-Za-z])NTR(?![A-Za-z])", re.I), "NTR"),
    (re.compile(r"(?<![A-Za-z])ABO(?![A-Za-z])", re.I), "ABO"),
    (re.compile(r"(?<![A-Za-z])(BL|GL|GB|BG)(?![A-Za-z])"), None),
    (re.compile(r"(?<![A-Za-z])(HE|BE|OE)(?![A-Za-z])", re.I), None),
    (re.compile(r"双性|双x|双X"), "双性"),
]
BL_TAGS = {"主攻", "主受", "互攻", "总攻", "总受", "美攻强受"}

NOISE_RE = re.compile(
    r"作者|密码|关键字|搜索|完结|连载|未完结|更新|补番|补老|番外|推荐|扫文|整理|"
    r"投票|合集|打包|精校|出书|出版|txt|TXT|TOP|海棠|废文|长佩|晋江|米国度|"
    r"^\W*$|【|】"
)

BODY_RE = re.compile(r"(?:内容标签|Tag列表|标签列表|属性分类|分类)[：:]\s*([^\r\n]{2,200})")
# 文件名/正文里的标签段：半角/全角方括号、圆括号、方头括号、直角引号都算。
# 段长上限放到 200，长括号描述（站点整理文常见 60–90 字）不再被整条丢弃。
BRACKET_RE = re.compile(r"[（(【\[［『「]([^）)】\]］』」]{1,200})[）)】\]］』」]")
SPLIT = re.compile(r"[\s、，,；;/|｜+·\-?？／]+")
# 站点域名/编号/价格/群号这类噪音 token，不参与标签映射。
_DOMAIN_RE = re.compile(r"\.(cn|com|net|org|cc|me|top|vip|info|xyz)\b", re.I)
_NOISE_TOKEN_RE = re.compile(r"编号|价格|作品編號|作品编号|群号|^\d{2,}|^\d+\.\d+")
_HAN_RE = re.compile(r"[一-鿿]")
# 结局向梗词：be 后接这些是「BE 美学/be 线/be 系统」等说法，不是结局标签。
_ENDING_MEME_RE = re.compile(r"be\s*(美学|线|系统|文学|话题|文|梗|向)", re.I)
# 否定说法：「非be / 不是be」不是结局 BE。
_ENDING_NEG_RE = re.compile(r"非\s*be|不是\s*be", re.I)
# 明确否定/排雷：「非西幻 / 不是性转 / 无西幻元素 / 避雷女穿男」不是该标签。
_NEG_TAG_RE = re.compile(
    r"(?:非|不是|并非|无)\s*(?:西幻|性转|性别转换|娱乐圈|吸血鬼|血族|骑士|天使|恶魔)"
    r"|避雷[:：]?\s*(?:女穿男|男穿女|性转)", re.I)
# 多结局/番外 HE 等存疑说明：出现这些，结局向不自动定，交人工确认。
ENDING_AMBIG_RE = re.compile(
    r"三种结局|两种结局|双结局|多结局|if\s*线|番外\s*he|he\s*番外|番外可能\s*he|番外.*he", re.I)
# 裸分类行：分隔符切成 ≥3 个短段，整行才当分类标签行，避免把正文长句切碎误抽。
_CLASS_LINE_MIN = 3


def _class_line_segments(text: str) -> list[str]:
    out: list[str] = []
    for line in (text or "").split("\n"):
        line = line.strip()
        if not line:
            continue
        segs = [t for t in SPLIT.split(line) if t]
        if len(segs) >= _CLASS_LINE_MIN and all(len(_norm(x)) <= 8 for x in segs):
            out += segs
    return out


SUM_RE = re.compile(
    r"(?:^|\n)\s*(?:文案|内容简介|简介|本书简介)[：:]?\s*(.*?)"
    r"(?=内容标签|搜索关键字|一句话简介|作品简评|主角[:：]|配角[:：]|\Z)", re.S)


def _norm(tok: str) -> str:
    return re.sub(r"\s+", "", tok).strip("：:·.,，。()（）[]［］【】『』")


def _drop_ad_lines(text: str) -> str:
    """逐行剥掉书头/简介里的站点广告、引流群号、署名制作组行，再留后面的文案/分类行。"""
    kept: list[str] = []
    for line in (text or "").replace("\r", "").split("\n"):
        v = line.strip()
        if not v:
            kept.append("")
            continue
        if is_ad_line(v) or is_body_ad_line(v):
            continue
        kept.append(line)
    return "\n".join(kept)


def _tokens(head: str, original: str, summary: str = "") -> list[str]:
    head = _drop_ad_lines(head or "")
    summary = _drop_ad_lines(summary or "")
    out: list[str] = []
    m = BODY_RE.search(head)
    if m:
        out += [t for t in SPLIT.split(m.group(1)) if t]
    for seg in BRACKET_RE.findall(original or ""):
        out += [t for t in SPLIT.split(seg) if t]
    # 正文开头的【分类/扫雷】行（如【先婚后爱｜双向暗恋】【ABO/生子/追妻火葬场】）也纳入。
    for seg in BRACKET_RE.findall(head):
        out += [t for t in SPLIT.split(seg) if t]
    # 简介/正文头里的裸分类行（破折号/逗号/加号分隔、无「内容标签：」前缀、无括号）。
    for text in (head, summary):
        out += _class_line_segments(text)
    return out


def _map_token(raw: str) -> list[str]:
    tok = _norm(raw)
    if not tok or len(tok) > 12 or NOISE_RE.search(tok):
        return []
    if _NEG_TAG_RE.search(tok):
        return []
    if _DOMAIN_RE.search(tok) or _NOISE_TOKEN_RE.search(tok):
        return []
    hits: list[str] = []
    low = tok.lower()
    if low in ALIAS:
        hits.append(ALIAS[low])
    for pat, tag in PATTERNS:
        mm = pat.search(tok)
        if not mm:
            continue
        cand = mm.group(1).upper() if tag is None else tag
        # 结局向梗词不算结局：be 美学/be 线/be 系统等；否定说法「非be」也不算。
        if cand in {"BE", "OE", "HE"} and (_ENDING_MEME_RE.search(tok) or _ENDING_NEG_RE.search(tok)):
            continue
        hits.append(cand)
    # 子串包含只对含中文的 token 开放；纯拉丁/数字 token 跳过，避免站点域名
    # (mbook.cn)、英文单词(Ember)、站点缩写(jmmb)里的 2 字母缩写被误中。
    if _HAN_RE.search(tok):
        for alias, tag in ALIAS.items():
            if len(alias) >= 2 and alias in low and tag not in hits:
                hits.append(tag)
    return hits


def ending_ambiguous(head: str, summary: str = "") -> bool:
    """多结局/番外 HE/双 CP 等结局向存疑说明，出现则结局向标签交人工确认。"""
    return bool(ENDING_AMBIG_RE.search((head or "") + " " + (summary or "")))


def extract_tags(head: str, original: str = "", summary: str = "") -> list[dict]:
    """从正文首段、原始文件名与已有简介里认出标签，返回 [{"g":组,"t":标签}]。"""
    tags: list[str] = []
    for raw in _tokens(head or "", original or "", summary or ""):
        tags += _map_token(raw)
    if not any(TAG_GROUP[t] == "性向" for t in tags) and any(t in BL_TAGS for t in tags):
        tags.append("BL")
    seen: set[str] = set()
    out: list[dict] = []
    for tag in tags:
        if tag in seen:
            continue
        seen.add(tag)
        out.append({"g": TAG_GROUP[tag], "t": tag})
    return out


NOISE_LINE = re.compile(
    r"^(《|书名|作者|内容标签|搜索关键字|一句话简介|作品简评|作品编号|作家[：:]|原创|Original|"
    r"限|完结$|连载中$|投票|收藏|发表于|修改于|\d+\s*$)"
)


def _clean_lines(text: str) -> list[str]:
    """去掉版本号/站点元信息那种一行行的噪音，以及站点广告行。"""
    out = []
    for raw in text.split("\n"):
        line = raw.strip()
        line = re.sub(r"^【作品编号：[^】]*】\s*", "", line)
        line = re.sub(r"^(完结|连载中|投票|收藏|\d+[.、]?)\s*", "", line)
        line = re.sub(r"https?://\S+", "", line).strip()
        if not line or NOISE_LINE.match(line):
            continue
        # 站点广告/整理署名/群号这类整行（含开头「来源：」标签行）不进简介
        if is_ad_line(line):
            continue
        # 「总书评数：… 文章积分：…」这类站点统计行不进简介
        if SITE_META.search(line):
            continue
        # 「原创 / 男男 / 现代 / 高H / 正剧」这类分类行，斜杠分隔且每段都很短
        parts = [p.strip() for p in line.split("/") if p.strip()]
        if len(parts) >= 3 and sum(1 for p in parts if len(p) <= 6) >= 3:
            continue
        out.append(line)
    return out


def _strip_inline_ad(text: str) -> str:
    """抠除句内引流片段（群号/网址/圈号/斜杠标签串/署名），不整句丢弃、不动句读。"""
    value = strip_ad_spans(text)
    # 谐音群号在归一化副本上判定，替换仍用原文，避免把正文汉字数字改成阿拉伯数字。
    if HOMOPHONE_AD.search(normalize_digits(value)):
        value = HOMOPHONE_AD.sub(" ", value)
    value = CODE_SPAN.sub(" ", value)
    value = LABEL_SPAN.sub(" ", value)
    return re.sub(r"[ \t]{2,}", " ", value).strip()


def summary_of(head: str, limit: int = 300) -> str:
    """从正文开头抽「文案 / 简介」段；抽不到就取开头几行做摘要。

    先剥书头站点广告/署名行；整行站点噪音由 _clean_lines 过滤；句内群号/网址/
    圈号/标签串再做片段抠除。不整句丢弃，保留正文句读。
    """
    text = (head or "").replace("\u3000", " ").replace("\r", "")
    text = clean_head(text)
    text = strip_meta_prefix(text)
    text = re.sub(r"[ \t]+", " ", text)
    m = SUM_RE.search(text)
    body = ""
    if m:
        body = "\n".join(_clean_lines(m.group(1)))
        body = strip_meta_prefix(body)
    if not body.strip():
        body = " ".join(_clean_lines(text)[:4])
        body = strip_meta_prefix(body)
    body = _strip_inline_ad(body)
    body = re.sub(r"\s+", " ", body).strip()
    if len(body) > limit:
        body = body[:limit].rstrip(" ，。…") + "…"
    return body


def as_json(tags: list[dict]) -> str:
    return json.dumps(tags, ensure_ascii=False) if tags else ""


def parse_json(raw: str | None) -> list[dict]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except Exception:  # noqa: BLE001
        return []
    if not isinstance(data, list):
        return []
    out = []
    for item in data:
        if isinstance(item, dict) and item.get("t"):
            out.append({"g": str(item.get("g") or TAG_GROUP.get(item["t"], "")),
                        "t": str(item["t"])})
        elif isinstance(item, str) and item:
            out.append({"g": TAG_GROUP.get(item, ""), "t": item})
    return out


def normalize_manual(text: str) -> list[dict]:
    """人工输入的标签：逗号/空格/顿号分隔，认识的归到体系，不认识的放「其他」。"""
    parts = [p.strip() for p in re.split(r"[\s、，,；;/|]+", text or "") if p.strip()]
    seen, out = set(), []
    for part in parts:
        tag = ALIAS.get(part.lower())
        group = TAG_GROUP.get(tag or "", "")
        if tag is None:
            tag, group = part[:20], "其他"
        if tag in seen:
            continue
        seen.add(tag)
        out.append({"g": group, "t": tag})
    return out
