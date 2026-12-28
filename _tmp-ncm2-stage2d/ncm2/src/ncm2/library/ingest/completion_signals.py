"""NCM1 结尾信号识别口径（只读线索，不写回完结状态）。

语义基线：NCM1 固定 SHA ``eaa36658`` 的 ``modules/completion_scan.py``。三类结尾信号：

1. 收束语（``全文完 / 大结局 / 完结章 …`` 整行或句尾）；
2. 作者收尾语（``完结感言 / 后会有期 / 感谢一路 …``）；
3. 末章 / 目录收尾章标题（``大结局 / 完结章 / 最终章 …``，跳过番外 / 感言类）。

与 NCM1 的口径对齐说明：
- 书尾垃圾行识别 :func:`is_junk_line` 及其直接依赖的常量（``JUNK_STRONG`` /
  ``JUNK_WEAK`` / ``DECOR``）、额外广告词判定（``adlexicon.hit_extra_ad``）、
  谐音拆字群号 / 圈号串 / 行内广告片段（``ad_diagnosis`` 的 ``HOMOPHONE_AD`` /
  ``CODE_SPAN`` / ``INLINE_AD`` / ``normalize_digits``）均按 NCM1 固定快照迁入；
- 本模块只产出**细粒度档位线索**；三值建议（已完结 / 未完结 / 未知）由
  ``completion_scan_service`` 复用 NCM2 ``detect_completion`` 口径收口，不在此冲突。
"""

from __future__ import annotations

import re

from ...rules import ad_diagnosis, adlexicon

# ---- 结尾收束语 ----
WRAP = " \t\u3000【】[]［］「」『』()（）《》〈〉<>*·.。-—=~～!！?？,，:：;；'\"“”‘’"
END_CORE = {
    "完", "终", "完结", "完本", "已完结", "全本完", "全文完", "全书完", "正文完", "本书完",
    "全文终", "全书终", "完结章", "大结局", "结局", "尾声", "终章", "THE END", "END",
}
WEAK_END_CORE = {"结局"}
END_LINE_RE = re.compile(r"^(?:正文|全文|本书|全书)?(?:完结|完本)(?:啦|了|撒花|啦～|啦~)?[。.!！~～…]*$")
END_AUTHOR_RE = re.compile(
    r"完本感言|完结感言|完结撒花|全文完结|正文完结|本书完结|全书完结"
    r"|后会有期|江湖路远|下本书见|下本见|我们下本|感谢一路|感谢陪伴|谢谢一路"
)
END_INLINE_RE = re.compile(r"(?:全文完|全书完|正文完|本书完|全文终|全书终|大结局|连载完结)[。！!～~…]*$")
END_TITLE_WORDS = (
    r"大结局|完结章|正文完|全文完|全书完|全书终|全文终|终章|尾声|最终章|完本"
)
END_TITLE_RE = re.compile(END_TITLE_WORDS)
EXTRA_DIR_RE = re.compile(
    r"番外|外传|后传|前传|特别篇|特典|小剧场|后日谈|番外篇|合集|外篇|续篇"
    r"|完结感言|完本感言|完结纪念|完结撒花|完结祝福|感言|后记"
)
EXTRA_WORD_RE = re.compile(
    r"番外|特典|福利|彩蛋|加更|随笔|后记|作者的话"
    r"|完结感言|完本感言|完结纪念|完结撒花|完结祝福|感言"
)
TRUNC_RE = re.compile(
    r"本章未完|未完待续|点击下一页|请收藏本站|最新章节.{0,8}请|手机版阅读网址|最新网址"
    r"|章节内容不完整|内容加载失败|防盗章节|订阅本章|天才一秒记住|加入书签|求月票|求推荐票"
    r"|https?://|www\.|\.com|\.net|笔趣阁"
)
TERMINAL = "。！？…”』」）~～!?.\"'」』】)〉》"
ONGOING_TAG_RE = re.compile(r"更\s*[0-9０-９]+")

# ---- NCM1 细粒度档位（留痕用，不直接写回 books.completion）----
SUGGEST_DONE = "已完结"
SUGGEST_MAYBE_DONE = "疑似已完结"
SUGGEST_EXTRA = "疑似正文已完（末章是番外）"
SUGGEST_BROKEN = "疑似残缺"
SUGGEST_CUT = "疑似截断"
SUGGEST_SHORT = "疑似短篇完本"
SUGGEST_UNKNOWN = "仍未知"
SUGGEST_UNREADABLE = "读不到结尾"

# 勾选后可人工确认写入「已完结」的档位（完结类；残缺/截断/未知/读不到结尾不在内）。
WRITABLE = {SUGGEST_DONE, SUGGEST_MAYBE_DONE, SUGGEST_SHORT, SUGGEST_EXTRA}
BROKEN = {SUGGEST_BROKEN, SUGGEST_CUT}

# ---- 站点脏尾巴（正则口径对齐 NCM1 completion_scan.JUNK_STRONG）----
JUNK_STRONG = re.compile(
    r"轻舞飞扬|版权归作者|请购买正版|本书来自|小说网|笔趣阁|顶点小说|69书吧|一秒记住"
    r"|www\.|https?://|\.com|\.net|\.cn|\.org|\.cc|\.info|\.xyz|\.top|\.me"
    r"|追更|QQ群|qq群|qq_群|公众号|举报|txt下载|免费阅读"
    r"|更多精彩|更多好看|资源分享|小说资源|影视尽在|种草|微博|新浪微博"
    r"|加\s*[vV微]\s*信|v信|微信|进群|加群|群号|资源群|书友群|交流群"
    r"|优惠券|淘宝|天猫|京东|拼多多|小伙伴|进来一看|欢迎各位|小二等着"
    r"|本作品来自互联网|不做任何负责|不负任何责任|内容版权归作者|免责声明"
    r"|作者有话说|作者的话|有话说|作者留言|作者闲话|作者碎碎念"
    r"|明天写番外|番外预告|下章预告|后续预告|番外见|追更到这里|谢谢大家追更|感谢大家追更|每天更新|喜欢的去看看|去看看"
    r"|更多精彩|仅供试读|请于24小时|阅读网|首发|最新章节|手机版|整理【|来自.{0,6}整理"
    r"|内容版权|如有侵权|本站|书友群|下载后请|扣扣|资源群|群号|加入群|同步追更|☆·|★·",
    re.I,
)
JUNK_WEAK = re.compile(r"整理|校对|排版|录入|转载|无删减|全本", re.I)
DECOR = re.compile(r"^[\s　\-—=*·.。☆★※~～+_﹀╮╲╱⌒∨↓]+$")
COPY_LABEL = re.compile(
    r"^\s*(?:高潮|转折|萌点|虐点|看点|爽点|排雷|雷点|食用指南|阅读指南|内容标签|标签"
    r"|主角|配角|一句话简介|立意|文案|简介|作品简评|搜索关键字|关键字"
    r"|收藏|推荐|作者专栏|公告)"
    r"(?:\s*[/、和与]\s*\S{1,8})?\s*[:：]\s*$"
)


def strip_wrap(line: str) -> str:
    return line.strip(WRAP)


def end_core(line: str) -> str:
    core = strip_wrap(line).upper().replace("　", "").replace(" ", "")
    if not core or len(core) > 12:
        return ""
    if core in END_CORE:
        return core
    if END_LINE_RE.match(core):
        return core
    return ""


def is_junk_line(line: str) -> bool:
    """判定一行是否为书尾站点广告 / 整理署名 / 文案块（只读识别，不删行）。

    判定顺序与 NCM1 ``completion_scan.is_junk_line`` 一致：
    空 / 纯装饰 → 强特征正则 → 额外广告词 → 谐音拆字群号（数字归一后）
    → 圈号串 / 行内广告片段 → 弱特征（行内不超过 40 字）。
    """
    value = line.strip()
    if not value or DECOR.match(value):
        return True
    if JUNK_STRONG.search(value):
        return True
    if adlexicon.hit_extra_ad(value):
        return True
    if ad_diagnosis.HOMOPHONE_AD.search(ad_diagnosis.normalize_digits(value)):
        return True
    if ad_diagnosis.CODE_SPAN.search(value) or ad_diagnosis.INLINE_AD.search(value):
        return True
    return len(value) <= 40 and bool(JUNK_WEAK.search(value))


def strip_tail_junk(tail: str, max_lines: int = 15) -> tuple[str, list[str]]:
    """剥掉文末站点广告 / 整理署名 / 文案块，返回 (清洗后文本, 被剥掉的行)。"""
    lines = tail.split("\n")
    removed: list[str] = []
    while lines and len(removed) < max_lines:
        idx = len(lines) - 1
        while idx >= 0 and not lines[idx].strip():
            idx -= 1
        if idx < 0:
            break
        if not is_junk_line(lines[idx]):
            break
        removed.append(lines[idx].strip())
        del lines[idx]
    for idx in range(len(lines) - 1, max(-1, len(lines) - 61), -1):
        if COPY_LABEL.match(lines[idx]):
            removed.extend(x.strip() for x in lines[idx:] if x.strip())
            del lines[idx:]
            break
    return "\n".join(lines), removed


def classify(
    tail: str,
    last_chapter: str,
    chapters: int,
    chars: int,
    chapter_titles: list[str] | None = None,
) -> tuple[str, float, str]:
    """返回 (NCM1 细粒度档位, 置信度, 命中信号)。

    置信度沿用 NCM1 既有取值；本模块不新增 NCM1 证据不支持的阈值或百分比。
    """
    if not tail:
        return SUGGEST_UNREADABLE, 0.0, "文件读不到"
    cleaned, junk = strip_tail_junk(tail)
    junk_note = f"（末尾剥掉 {len(junk)} 行站点尾巴）" if junk else ""
    lines = [ln.strip() for ln in cleaned.split("\n") if ln.strip()]

    for line in reversed(lines[-4:]):
        core = end_core(line)
        if not core:
            continue
        if core in WEAK_END_CORE:
            return SUGGEST_MAYBE_DONE, 0.6, f"结尾整行只有「{core}」{junk_note}"
        return SUGGEST_DONE, 0.95, f"结尾整行写着「{core[:14]}」{junk_note}"
    match = END_INLINE_RE.search(cleaned[-600:])
    if match:
        return SUGGEST_DONE, 0.9, f"结尾一句以「{match.group(0)[:14]}」收住{junk_note}"
    match = END_AUTHOR_RE.search(cleaned[-1500:])
    if match:
        return SUGGEST_DONE, 0.85, f"末尾有作者收尾语「{match.group(0)}」{junk_note}"
    if last_chapter and END_TITLE_RE.search(last_chapter) and not EXTRA_WORD_RE.search(last_chapter):
        return SUGGEST_DONE, 0.85, f"末章标题「{last_chapter[:20]}」{junk_note}"

    core_titles = [t for t in (chapter_titles or []) if not EXTRA_DIR_RE.search(t)]
    core_chapter = core_titles[-1] if core_titles else ""
    if core_chapter and END_TITLE_RE.search(core_chapter) and not EXTRA_WORD_RE.search(core_chapter):
        return SUGGEST_DONE, 0.8, f"目录正文收尾章「{core_chapter[:20]}」{junk_note}"
    if len(core_titles) >= 2:
        prev_chapter = core_titles[-2]
        if END_TITLE_RE.search(prev_chapter) and not EXTRA_WORD_RE.search(prev_chapter):
            return SUGGEST_MAYBE_DONE, 0.7, f"目录前一章「{prev_chapter[:20]}」疑似完结{junk_note}"

    match = TRUNC_RE.search(cleaned[-800:])
    if match:
        return SUGGEST_BROKEN, 0.8, f"结尾有站点尾巴「{match.group(0)[:12]}」"
    if junk and not lines:
        return SUGGEST_BROKEN, 0.75, f"正文后面只剩 {len(junk)} 行站点广告，结尾被吃掉"
    if last_chapter and EXTRA_WORD_RE.search(last_chapter):
        return SUGGEST_EXTRA, 0.6, f"末章是「{last_chapter[:18]}」{junk_note}"

    stripped = cleaned.rstrip()
    if stripped and stripped[-1] not in TERMINAL:
        if chars and chars < 60000:
            return SUGGEST_CUT, 0.65, f"结尾停在「{stripped[-1]}」，且只有 {chars // 10000} 万字{junk_note}"
        return SUGGEST_UNKNOWN, 0.3, f"结尾停在「{stripped[-1]}」{junk_note}"
    if 0 < chapters <= 3 and 10000 <= chars <= 150000:
        return SUGGEST_SHORT, 0.5, f"{chapters} 章 {chars // 10000} 万字，像单篇"
    return SUGGEST_UNKNOWN, 0.0, f"结尾是正常句号，但没有任何完结标志{junk_note}"
