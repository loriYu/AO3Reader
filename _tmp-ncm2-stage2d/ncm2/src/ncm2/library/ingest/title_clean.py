"""书名清洗规则（只算不改，对齐 NCM1 ``modules/titleclean.py``）。

给「已有书库里的脏书名」一个可核对的修正建议：
1. 只删「肯定是标签 / 作者残留」的尾巴，不猜书名；
2. 括号在中间、含 ``|``、带句子的一律标高风险交人看；
3. （番外）这类规范 tag 保留不动。

返回 ``(建议书名, 改动说明列表, 风险级别 low/mid/high)``；不写库、不改名。
"""

from __future__ import annotations

import re

KEEP_TAGS = {"番外", "番外篇", "外传", "第一部", "第二部", "第三部", "终章"}

TAG_WORDS = {
    "甜文", "爽文", "穿书", "穿越", "穿越时空", "重生", "快穿", "慢穿", "系统", "无限流", "灵异神怪",
    "都市情缘", "都市", "豪门世家", "豪门", "言情", "纯爱", "耽美", "百合", "GL", "BL", "BG", "无CP",
    "情有独钟", "天作之合", "欢喜冤家", "破镜重圆", "相爱相杀", "强强", "强攻强受", "虐恋", "甜宠",
    "娱乐圈", "星际", "机甲", "西幻", "东方玄幻", "玄幻", "仙侠", "修真", "武侠", "宫廷侯爵", "宫廷",
    "种田文", "种田", "年代文", "民国", "军阀", "现代都市", "现代", "校园", "青春", "业界精英", "天之骄子",
    "游戏网游", "网游", "直播", "综艺", "基建", "经商", "医术", "刑侦", "悬疑", "恐怖", "惊悚", "末世",
    "abo", "ABO", "1v1", "1V1", "双处", "双洁", "HE", "BE", "he", "be", "主攻", "主受", "攻", "受",
    "女配", "男配", "炮灰", "反派", "替身", "追妻火葬场", "火葬场", "小甜饼", "沙雕", "轻松", "治愈",
    "群像", "单元剧", "故事集", "短篇", "长篇", "中篇", "完结", "全本", "精选", "合集", "综", "同人",
    "生子", "双性", "年下", "年上", "师生", "青梅竹马", "竹马", "破镜", "隐婚", "契约", "契约婚姻",
}

_PREFIX_RE = re.compile(r"^\s*(未识别|待整理|unknown)[_\-－]\s*", re.I)
_BY_RE = re.compile(r"\s*[Bb][Yy]\s*")
_TAIL_RE = re.compile(r"\s*([（(]([^（）()]*)[）)]|\[([^\[\]]*)\]|【([^【】]*)】)\s*$")
_BOOK_MARK = re.compile(r"^\s*《([^《》]+)》\s*$")


def _is_tag_text(text: str) -> bool:
    """括号里的内容是不是「一堆题材标签」。"""
    inner = (text or "").strip()
    if not inner:
        return True
    if inner in KEEP_TAGS:
        return False
    if re.search(r"[。！？!?]", inner):  # 带句子的不是标签，是文案
        return False
    pieces = [p for p in re.split(r"[\s　,，、/·+|]+", inner) if p]
    if not pieces:
        return True
    # 攻受描述：xx攻 x xx受
    if re.search(r"[Xx×]", inner) and any(p.endswith(("攻", "受")) for p in pieces):
        return True
    unknown = [p for p in pieces if p not in TAG_WORDS and not re.fullmatch(r"[\d.]+\s*[vV万]?", p)]
    return len(unknown) == 0 or (len(pieces) >= 3 and len(unknown) / len(pieces) <= 0.3)


def clean_title(title: str, author: str = "") -> tuple[str, list[str], str]:
    """返回 (建议书名, 改动说明列表, 风险级别 low/mid/high)。"""
    notes: list[str] = []
    risk = "low"
    text = (title or "").strip().replace("　", " ")
    if not text:
        return text, notes, "high"

    m = _PREFIX_RE.match(text)
    if m:
        text = text[m.end():].strip()
        notes.append(f"去掉「{m.group(1)}_」前缀")

    bm = _BOOK_MARK.match(text)
    if bm:
        text = bm.group(1).strip()
        notes.append("去掉书名号《》")

    # by 作者残留：只有 by 后面确实是作者名才切，避免切掉英文书名里的 by
    for by in _BY_RE.finditer(text):
        tail = text[by.end():].strip()
        tail_head = re.split(r"[（(\[【\s]", tail)[0]
        if not tail_head:
            continue
        if author and (tail_head[:6].lower() == (author or "")[:6].lower()
                       or (author or "").lower().startswith(tail_head[:6].lower())):
            text = text[:by.start()].strip()
            notes.append(f"去掉「by {tail_head}」作者残留")
            break

    # 反复剥结尾的标签括号 / 方括号
    guards = 0
    while guards < 4:
        guards += 1
        tm = _TAIL_RE.search(text)
        if not tm:
            break
        inner = tm.group(2) or tm.group(3) or tm.group(4) or ""
        if not _is_tag_text(inner):
            if inner.strip() not in KEEP_TAGS:
                risk = "high"
            break
        text = text[:tm.start()].strip()
        notes.append(f"去掉结尾标签「{tm.group(1).strip()}」")

    # 中间还有方括号标签（[娱乐圈] 夹在名字里）
    for tm in list(re.finditer(r"\[([^\[\]]{1,20})\]", text)):
        if _is_tag_text(tm.group(1)):
            notes.append(f"去掉中间标签「{tm.group(0)}」")
            text = text.replace(tm.group(0), "").strip()

    if re.search(r"[|｜]", text) or len(text) > 40:
        risk = "high"
    text = re.sub(r"\s{2,}", " ", text).strip(" -_—·")
    if not text:  # 只有真的清空才算高风险（单字书名是正常的）
        return (title or "").strip(), ["清洗后为空，保持原样"], "high"
    return text, notes, risk
