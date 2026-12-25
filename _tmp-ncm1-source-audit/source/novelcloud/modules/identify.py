"""小说识别：文件名解析 + 正文/元数据辅助 + 冲突进入待确认。"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

try:  # 繁简归一：查重/同书判定要能认出「風流美人」和「风流美人」是同一本
    from zhconv import convert as _zh_convert
except ImportError:  # pragma: no cover - 没装就退化成原文比较
    _zh_convert = None

from ..core.util import cn_to_int
from .mojibake import decode_mojibake
from .parsers import ParseResult
from .rules import RuleStore, check_pattern

BRACKETS = [
    re.compile(r"（([^（）]{0,120})）"),
    re.compile(r"\(([^()]{0,120})\)"),
    re.compile(r"【([^【】]{0,120})】"),
    re.compile(r"\[([^\[\]]{0,120})\]"),
    # 全角方括号 `［穿书］`：从网盘/老论坛抓下来的文件名里非常常见，
    # 以前只认半角 `[ ]`，结果书名里一直挂着 `［主攻 BDSM］` 这类标签。
    re.compile(r"［([^［］]{0,120})］"),
    re.compile(r"〈([^〈〉]{0,120})〉"),
    # `『穿书』` / `『推』` 这种网盘推荐标记，以前不被当成标签，直接留在书名最前面。
    re.compile(r"『([^『』]{0,120})』"),
    # `「咒回」我才是最强` / `〔万人迷〕我是剑宗唯一的小师妹`：日式/竖排风的方括号，
    # 同样是题材标签，以前不在表里，书名一直挂着 `「总攻」`。2026-12-07 补。
    re.compile(r"「([^「」]{0,120})」"),
    re.compile(r"〔([^〔〕]{0,120})〕"),
]
SEPARATORS = re.compile(r"\s*[\-—–－_]\s*|\s+著\s+")
# 网盘/论坛导出常用全角竖线/反斜杠把「系列名＼书名」拼在一起：
# `撩人不倦＼我有一颗心,装着喜欢你 - 扁平竹`、`逐玉＼侯夫人与杀猪刀 - 团子来袭`。
# 以前整串进书名，同一本书被拆成两条记录，整库投递时撞路径。这里取第一段当书名，
# 但必须保留末尾 ` - 作者`，否则会把「侯夫人与杀猪刀」误当作者。
FULLWIDTH_JOIN_RE = re.compile(r"[＼／｜﹨]")
# 文件名里的「作者：」标记：末尾空标记剥掉，后接名字的按 `- 作者` 处理。
AUTHOR_MARK = r"(?:作\s*者|著\s*者|作\s*家)"
# `金冠蓝尾鸫 作者： - 原创小说 - BL - 短篇 - 完结`：空作者后面跟一串分类标签，
# 整个尾巴都不是书名，直接砍到行尾。
AUTHOR_MARK_JUNK_RE = re.compile(
    AUTHOR_MARK + r"\s*[：:∶﹕꞉︰;；]\s*[-—–－_\s]*"
    r"(?:原创小说|原创|BL|GL|BG|短篇|中篇|长篇|完结|连载)[\s\S]*$")
# 冒号后面没名字（空、直接跟分隔符，或跟「原创/短篇/BL/完结」这类标签）：
# 整个标记连同后面的标签一起丢掉，否则标签会被当成作者。
AUTHOR_MARK_EMPTY_RE = re.compile(
    AUTHOR_MARK + r"\s*[：:∶﹕꞉︰;；]\s*(?=$|[-\s]|原创|短篇|长篇|完结|连载|BL|GL)")
AUTHOR_MARK_TAIL_RE = re.compile(AUTHOR_MARK + r"\s*[：:∶﹕꞉︰;；]\s*$")
AUTHOR_MARK_INLINE_RE = re.compile(AUTHOR_MARK + r"\s*[：:∶﹕꞉︰;；]\s*")
# 跟在末尾的分类标签串（`- 原创小说 - BL - 短篇 - 完结`）：不是书名，整段砍掉。
# 至少两段才算，避免误伤「某某 - 上」这种真副标题。
TAG_CHAIN_TAIL_RE = re.compile(
    r"(?:(?:\s+|\s*[-—–－_]\s*)(?:原创小说|原创|BL|GL|BG|短篇|中篇|长篇|完结|连载|HE|BE)){2,}[\s\S]*$")
# 书名号里的内容只要不带这些词，就当成真书名整段保留（`《【彩虹六号乙女向】》`）
BOOK_TITLE_RE = re.compile(r"《([^《》]{1,80})》")
TITLE_TAG_HINT_RE = re.compile(r"甜文|爽文|穿书|快穿|1v1|HE|BE|更\s*[0-9０-９]+|完结|番外|标签")
# 「书名by作者」这种写法：`by 白芥子` / `by白芥子` / `bydnax` / `BY 77888` / `BY w山周` 都算。
# by 前面不能是英文字母（`Stand by Me` 这种 by 前是「字母+空格」的不认，免得把英文书名拆坏），
# by 后面允许是中文、英文、数字（笔名常常就是纯数字），所以直接捕获作者片段。
BY_INLINE = re.compile(
    r"(?<![A-Za-z]\s)(?<![A-Za-z])\s*[bB][yY]\s*[：:]?\s*[)）\-—]?\s*"
    r"([^\s_,，。（()）【】\[\]［］『』《》〈〉]{1,25})"
)
# 作者候选后面常直接跟一串标签（`白芥子（重生 双重生 古穿今…`），取括号前的部分
LEAD_NAME_CUT = re.compile(r"[（(【\[［〈『]")
VOLUME_RE = re.compile(r"第\s*([0-9０-９零一二三四五六七八九十百两]{1,6})\s*[卷部册]|卷\s*([0-9０-９零一二三四五六七八九十百两]{1,6})")
PART_RE = re.compile(r"[\s_\-]*(上|中|下|上部|中部|下部)$")
BAD_AUTHOR_HINTS = re.compile(r"完结|全集|全本|下载|网址|小说网|简介|内容简介|整理|校对|www|http|\.com|原创小说|短篇|中篇|长篇|男男|男女|女女|(?<![A-Za-z])(?:BL|GL|BG)(?![A-Za-z])")
# 冒号不止是全角/半角：从网盘/老论坛抓下来的文件名里常见 `作者∶xx`（U+2236 比例号）、
# `作者﹕xx`（U+FE55 小型冒号）、`作者꞉xx`（U+A789 修饰字母冒号）、`作者︰xx`（U+FE30 竖排冒号），
# 还有用半角/全角分号代替冒号的 `作者;xx`。
# 只认 `[：:]` 会让整批「作者∶xx」的作者全部空着，所以统一收进 AUTHOR_COLON。
AUTHOR_COLON = r"[：:∶﹕꞉︰;；]"
# 「作者：xx」这一类的写法，实见的有：作者 / 作 者 / 作家 / 著者 / 原著 / 原作 / 著：
# 还有一大批是「作者 待你长发及腰」「作者 绾绾」这种**空格代替冒号**的
# （截图里那两本就是这么漏的），所以冒号改成可选、另收一个「标签+空白」分支。
AUTHOR_LABEL_RE = re.compile(
    rf"(?:原作者|原著|原作|作\s*者|作家|著者)\s*{AUTHOR_COLON}\s*"
    r"(?P<a>[^\s_,，。（()）【】\[\]［］『』《》〈〉]{1,25})"
    r"|(?:原作者|原著|原作|作\s*者|作家|著者)[ \u3000]+"
    r"(?P<b>[^\s_,，。（()）【】\[\]［］『』《》〈〉]{1,25})"
    rf"|著\s*{AUTHOR_COLON}\s*(?P<c>[^\s_,，。（()）【】\[\]［］『』《》〈〉]{{1,25}})"
)


def author_from_label(match: "re.Match[str] | None") -> str:
    """从 AUTHOR_LABEL_RE 的匹配里取作者名（三个分支各一个组）。"""
    if match is None:
        return ""
    for key in ("a", "b", "c"):
        value = (match.groupdict().get(key) or "").strip()
        if value:
            return value
    return ""
# 作者名后面常跟一截没意义的英文短尾（`作者：一枝 HD` 里的 HD、TXT、PDF…），
# 只在「剩下整段就是这个英文短词」时才丢掉，免得把书名一起吃掉。
AUTHOR_TAIL_NOISE = re.compile(r"\s*([A-Za-z0-9]{1,6})\s*$")
TITLE_CLEAN_RE = re.compile(r"[《》〈〉『』]+")


def clean_author(name: str) -> str:
    """作者名去掉首尾的连字符/标点。

    文件名里的作者常写成 `作者：某作者--`（后面本来还有标签，被切掉后剩一排横线），
    这一串不是笔名的一部分，入库前要清掉。
    """
    name = (name or "").strip()
    name = re.sub(r"[\s_\-—–－·.,，。]+$", "", name)
    return name.strip(" _-—–－·.,，。")[:64]
# 元数据（正文头部 / EPUB OPF）里也常写成「书名by作者」：中文后面紧跟 by + 作者名一直到结尾。
# 只认「中文…by…到结尾」这种写法，`Stand by Me` 这类英文书名不动（by 前面是空格，不满足前置断言）。
INLINE_BY_AUTHOR_TAIL = re.compile(
    r"(?<=[\u4e00-\u9fff）)】\]])[bB][yY]\s*[：:]?\s*[^\s_，,。()（）【】\[\]［］『』《》〈〉]{2,25}$"
)
STATUS_ONGOING_RE = re.compile(r"未完结|连载中|连载|更新中|太监|TJ|暂停更新")
STATUS_COMPLETE_RE = re.compile(r"已完结|完结文|完结|完本|全本|大结局|全本完结")
# 末章标题里的正文收尾词：文件名没写「完结」时兜底（「第270章 正文完」「尾声」「大结局」）。
# 必须出现在章标题开头/编号后，不能是正文里一句「课已接近尾声」——那种不是完结。
COMPLETE_END_RE = re.compile(
    r"^\s*(?:第[^\n]{0,20}?[章回][^\n]{0,25})?(?:正文完|全文完|大结局|完结章|终章|尾声)"
)
# 「更新到第几更」：`[1v1 更10]` / `更9` / `更新到12` / `第11更` / `更 10` 都认。
# 必须带「更」字，避免把「第1章」「第一卷」误当成更号。
UPDATE_SEQ_RE = re.compile(
    r"第\s*([0-9０-９零一二三四五六七八九十百两]{1,5})\s*更"
    r"|(?:更新|更)\s*(?:至|到)?\s*([0-9０-９零一二三四五六七八九十百两]{1,5})"
)

# ---- 「疑似独立番外」提示用（只提示，不自动判定 kind，也不影响书名）----
EXTRA_WORD_RE = re.compile(r"番外|外传|后传|前传|特别篇|特典|小剧场")
# 番外合集/全集是「整本正文」，不该被当成单独番外
EXTRA_COLLECTION_RE = re.compile(r"番外\s*(?:合集|全集|全)|合集|全集|番外全")
# 番外类词要出现在「像独立番外」的位置：整段就是番外词（可带编号）、开头是番外词、或紧跟编号
EXTRA_ONLY_SEGMENT_RE = re.compile(
    r"(?:番外|外传|后传|前传|特别篇|特典|小剧场)(?:篇)?\s*"
    r"(?:[0-9０-９]{1,3}|[一二三四五六七八九十]{1,3})?"
)
EXTRA_NUMBERED_RE = re.compile(
    r"(?:番外|外传|后传|前传|特别篇|特典|小剧场)\s*(?:[0-9０-９]{1,3}|[一二三四五六七八九十]{1,3})"
)
EXTRA_HEAD_RE = re.compile(r"^(?:番外|外传|后传|前传|特别篇|特典|小剧场)")
EXTRA_TAIL_RE = re.compile(EXTRA_ONLY_SEGMENT_RE.pattern + r"\s*$")
SEGMENT_SPLIT_RE = re.compile(r"\s*[-—–－_]\s*|\s+著\s+")
EXTRA_HINT_MAX_CHARS = 60000      # 超过 6 万字基本是整本，不当番外
EXTRA_HINT_MAX_CHAPTERS = 30      # 超过 30 章基本是整本


@dataclass
class Identity:
    title: str = ""
    author: str = ""
    summary: str = ""
    kind: str = "main"
    version_tags: list[str] = field(default_factory=list)
    status_tags: list[str] = field(default_factory=list)
    quality_tags: list[str] = field(default_factory=list)
    volume_label: str = ""
    volume_index: int = 0
    series: str = ""
    confidence: float = 0.0
    needs_confirm: bool = False
    reasons: list[str] = field(default_factory=list)
    candidates: list[dict] = field(default_factory=list)
    title_source: str = ""
    author_source: str = ""
    completion_source: str = ""
    update_seq: int = 0          # 连载书「更到第几更」，0 表示文件名里没写
    has_extra: bool = False     # 正文里带番外章节（只作备注，不代表这份文件本身是番外）
    suspect_extra: bool = False  # 疑似「独立番外」文件：文件名带番外类词，且正文短得不像整本
    pure_extra: bool = False     # 纯番外（整份只有番外、没有正文）：只有这种才加（番外）后缀

    @property
    def completion(self) -> str:
        if any("连载" in tag or "未完结" in tag or tag in ("TJ", "太监") for tag in self.status_tags):
            return "未完结"
        if self.status_tags:
            return "已完结"
        return "未知"


@lru_cache(maxsize=65536)
def to_simplified(text: str) -> str:
    """繁体转简体，只用于比较，不改库里的书名。"""
    if not text or _zh_convert is None:
        return text
    try:
        return _zh_convert(text, "zh-cn")
    except Exception:  # noqa: BLE001 - 生僻字转不了就按原文
        return text


def normalize(text: str) -> str:
    text = to_simplified(text or "").lower()
    text = re.sub(r"[《》〈〉『』\-—–_－·、,，。.：:；;！!？?\"'“”‘’()（）\[\]［］【】\s]", "", text)
    return text


def similar(a: str, b: str) -> bool:
    na, nb = normalize(a), normalize(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    shorter, longer = sorted((na, nb), key=len)
    if len(shorter) >= 3 and shorter in longer and len(shorter) / len(longer) >= 0.5:
        return True
    return False


def _clean_title(title: str) -> str:
    title = TITLE_CLEAN_RE.sub("", title or "")
    # 「完结+番外」「更19+番外」「完结+7番外」这类尾巴要整段去掉，
    # 以前只剥「完结/番外」两个字，会留下「重轩 完结+」这种半截书名。
    title = re.sub(
        r"(?:已完结|未完结|连载中|连载|完结|全本|完本|更\s*[0-9０-９]+)\s*\+?\s*"
        r"(?:(?:全|[0-9０-９]+)?\s*番外\s*[0-9０-９]*)?\s*$",
        "", title,
    )
    title = re.sub(r"\+?\s*(?:全)?\s*番外\s*[0-9０-９]*\s*$", "", title)
    # 「更45+6番外」剥掉更号后还剩「+6」：这是番外篇数，不是书名。
    title = re.sub(r"\s*\+\s*[0-9０-９]+\s*(?:番外)?\s*$", "", title)
    title = re.sub(r"\+\s*$", "", title)
    title = re.sub(r"(?:已完结|未完结|连载中|连载|完结|全本|完本|番外)$", "", title)
    title = re.sub(r"\s{2,}", " ", title).strip(" -_—–·.,，。")
    # 文件名写了「书名BY」却没写作者的（`逍遥田间BY》作者：xxx`），BY 只是标点
    title = re.sub(r"(?<=[\u4e00-\u9fff])\s*[Bb][Yy]$", "", title)
    # 「书名by作者」：by 之后那段是作者，不是书名的一部分（`荔枝柿隐by北唐羽惜`）
    title = INLINE_BY_AUTHOR_TAIL.sub("", title)
    # 正文头部的元数据常写成 `书名：《九年之痒》by大漠澜歌（现代 1V1 HE）`：
    # by 后面先跟作者、再跟一整个括号标签，旧规则只认「by…到结尾」，
    # 于是整串被当成书名。这里把「by + 作者 + 尾部括号」一并剥掉。
    title = re.sub(
        r"(?<=[》〉\u4e00-\u9fff）)】\]］])\s*[bB][yY]\s*[：:]?\s*"
        r"[^\s_，,。()（）【】\[\]［］『』《》〈〉]{2,25}"
        r"(?:\s*[（(【\[［〈『][^）)】\]］〉』]{0,200}[）)】\]］〉』])?\s*$",
        "", title,
    )
    return title.strip(" -_—–·.,，。")[:120]


def _valid_author(author: str) -> bool:
    author = (author or "").strip()
    if not author or len(author) > 25:
        return False
    if BAD_AUTHOR_HINTS.search(author):
        return False
    if re.fullmatch(r"[0-9０-９]+", author):
        return False
    if re.search(r"[（）()【】\[\]［］『』〈〉《》]", author):
        return False
    return True


# 正文首段里的平台字段（`书名：一剑封仙` / `作者：指尖的咏叹调`）。
# 待确认里作者空着的 306 本，其中 218 本文件名压根没写作者、正文头部却明写着。
BODY_AUTHOR_RE = re.compile(rf"作\s*者\s*{AUTHOR_COLON}\s*([^\r\n]{{1,40}})")


def author_from_body(head_sample: str) -> str:
    """从正文首段抓「作者：xxx」。

    只在前 800 字里找：正文里也会出现「作者：」，但那多半是引文，越往后越不值钱。
    """
    if not head_sample:
        return ""
    match = BODY_AUTHOR_RE.search(head_sample[:800])
    if not match:
        return ""
    name = re.split(r"[【\[［（(《]", match.group(1))[0]      # 去掉【完结】、《xxx》这类尾巴
    name = name.strip(" 　:：∶﹕꞉︰;；-_—–·.,，。")
    name = re.sub(r"\s{2,}", " ", name)
    # `作者：seeter 3P` 后面跟着标签，取第一个词就够（中文笔名一般不带空格）
    parts = [p for p in name.split(" ") if p]
    if len(parts) > 1 and len(parts[0]) >= 2:
        name = parts[0]
    if not _valid_author(name):
        return ""
    return clean_author(name)


NAME_RULE_MODES = ("clean", "capture")
NAME_RULE_GROUPS = {"title", "author", "status", "update_seq", "version"}


def normalize_name_rule(rule: dict | None) -> dict:
    """把「本包专用文件名规则」整理成统一结构。

    clean   ：pattern + replacement，先清洗文件名，再走原来的识别逻辑
    capture ：pattern 里用 (?P<title>...)、(?P<author>...)、(?P<status>...)、
              (?P<update_seq>...)、(?P<version>...) 直接取字段
    """
    if not isinstance(rule, dict):
        return {}
    pattern = str(rule.get("pattern") or "").strip()
    if not pattern:
        return {}
    mode = str(rule.get("mode") or "")
    if mode not in NAME_RULE_MODES:
        mode = "capture" if "(?P<title>" in pattern else "clean"
    return {
        "mode": mode,
        "pattern": pattern,
        "replacement": str(rule.get("replacement") or ""),
    }


def validate_name_rule(rule: dict | None) -> tuple[bool, str]:
    """校验本包规则。capture 模式必须至少提供 title 命名分组。"""
    normalized = normalize_name_rule(rule)
    if not normalized:
        return False, "没有填写本包专用规则"
    ok, message = check_pattern(normalized["pattern"])
    if not ok:
        return False, message
    try:
        compiled = re.compile(normalized["pattern"])
    except re.error as exc:
        return False, f"正则语法错误：{exc}"
    if normalized["mode"] == "capture":
        groups = set(compiled.groupindex)
        if "title" not in groups:
            return False, "直接解析模式必须至少有一个 (?P<title>...) 分组"
        unknown = groups - NAME_RULE_GROUPS
        if unknown:
            return False, "不认识的分组名：" + "、".join(sorted(unknown)) + "（可用 title/author/status/update_seq/version）"
    else:
        try:
            re.sub(normalized["pattern"], normalized["replacement"], "测试书名 - 某人.txt")
        except re.error as exc:
            return False, f"替换模板有误：{exc}"
    return True, ""


def _name_rule_match(filename: str, pattern: str) -> tuple["re.Match[str] | None", str]:
    """对去掉扩展名的 stem 匹配；正则里显式写了 .txt 时，再对完整文件名兜一次。"""
    name = Path(filename).name
    stem = Path(filename).stem
    compiled = re.compile(pattern)
    for sample in (stem, name):
        match = compiled.search(sample)
        if match:
            return match, sample
    return None, ""


def _identity_from_name_match(filename: str, rule: dict, match: "re.Match[str]") -> Identity:
    ident = Identity()
    groups = {key: (value or "").strip() for key, value in match.groupdict().items()}
    title = _clean_title(groups.get("title") or "")
    author = clean_author(groups.get("author") or "")
    if title:
        ident.title = title
        ident.title_source = "本包正则"
    if author:
        ident.author = author
        ident.author_source = "本包正则"
    version = groups.get("version") or ""
    if version:
        for token in re.split(r"[,，、/|]+", version):
            token = token.strip()
            if token and token not in ident.version_tags:
                ident.version_tags.append(token[:40])
    status = groups.get("status") or ""
    if status:
        if STATUS_ONGOING_RE.search(status):
            ident.status_tags.append(status[:40])
        elif STATUS_COMPLETE_RE.search(status):
            ident.status_tags.append(status[:40])
        ident.completion_source = "本包正则"
    seq_token = groups.get("update_seq") or ""
    seq = cn_to_int(seq_token) if seq_token else 0
    if not seq:
        found = UPDATE_SEQ_RE.search(filename)
        if found:
            seq = cn_to_int(found.group(1) or found.group(2) or "")
    if seq:
        ident.update_seq = int(seq)
        if not ident.status_tags:
            ident.status_tags.append("连载中")
            ident.completion_source = "本包正则（更号）"
        elif any(STATUS_COMPLETE_RE.search(tag) for tag in ident.status_tags):
            ident.needs_confirm = True
            ident.reasons.append(f"状态冲突：本包正则同时给出了「{ident.status_tags[0]}」和更{seq}")
    if not ident.status_tags:
        found_ongoing = STATUS_ONGOING_RE.search(filename)
        found_complete = STATUS_COMPLETE_RE.search(filename)
        if found_ongoing:
            ident.status_tags.append(found_ongoing.group(0))
            ident.completion_source = "本包正则"
        elif found_complete:
            ident.status_tags.append(found_complete.group(0))
            ident.completion_source = "本包正则"
    ident.confidence = 0.92 if ident.author else 0.86
    if not ident.title:
        ident.needs_confirm = True
        ident.reasons.append("本包正则没有取到书名")
    if not ident.author:
        ident.reasons.append("作者缺失（允许留空，不猜测）")
    return ident


def preview_name_rule(filename: str, rules: RuleStore, rule: dict | None) -> dict:
    """界面「测试」用：返回这条规则在这个文件名上会得到的书名/作者/状态。"""
    ok, message = validate_name_rule(rule)
    if not ok:
        return {"ok": False, "message": message, "title": "", "author": "", "completion": ""}
    try:
        ident = parse_filename(filename, rules, name_rule=rule)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": f"解析失败：{exc}", "title": "", "author": "", "completion": ""}
    return {
        "ok": True,
        "message": "匹配成功" if ident.title else "没有取到书名",
        "title": ident.title,
        "author": ident.author,
        "completion": ident.completion,
        "source": ident.title_source,
    }


def parse_filename(filename: str, rules: RuleStore, name_rule: dict | None = None) -> Identity:
    ident = Identity()
    stem = Path(filename).stem
    stem = decode_mojibake(stem)
    raw_name = Path(filename).name
    rule = normalize_name_rule(name_rule)
    rule_note = ""
    if rule:
        ok, message = validate_name_rule(rule)
        if not ok:
            rule_note = f"本包正则无效：{message}"
            rule = {}
        elif rule["mode"] == "capture":
            match, _sample = _name_rule_match(raw_name, rule["pattern"])
            if match:
                return _identity_from_name_match(raw_name, rule, match)
            rule_note = "本包正则没有匹配到这个文件名"
            rule = {}
        else:
            try:
                stem, hits = re.subn(rule["pattern"], rule["replacement"], stem)
            except re.error as exc:
                rule_note = f"本包正则替换失败：{exc}"
                rule = {}
            else:
                if not hits:
                    rule_note = "本包正则没有匹配到这个文件名（已按原规则识别）"
                    rule = {}
    stem = rules.apply(stem, target="filename")
    # 旧版导入失败时会加「未识别_」前缀把原文件名顶上来，这是标记、不是书名。
    # 不剥的话下划线会被当分隔符切开，书名就只剩「未识别」三个字（实测踩过）。
    if re.match(r"^未识别[\s_\-—–－]*\S", stem):
        stem = re.sub(r"^未识别[\s_\-—–－]*", "", stem)
    stem = re.sub(r"\s{2,}", " ", stem).strip()
    # 留一份没被书名/作者切过的原始 stem：完结状态可能写在开头方括号里
    # （`[废文 完结+番外全]Daze（1v1）.txt`），后面的 stem 可能已经把那段剥成标签。
    raw_stem = stem

    # 「作者：xxx / 作家：xxx / 著者：xxx」先抓：下面遇到括号不闭合的文件名
    # （`《【狼犬》（np、女攻GB…》作者：蔺弋`）会把整段尾巴当标签切走，作者就丢了。
    author_inline = ""
    match = AUTHOR_LABEL_RE.search(stem)
    if match:
        author_inline = author_from_label(match)
        tail = stem[match.end():]
        noise = AUTHOR_TAIL_NOISE.match(tail) if tail.strip() else None
        if noise and not re.search(r"[\u4e00-\u9fff]", noise.group(1)):
            stem = stem[: match.start()] + " " + tail[noise.end():]
        else:
            stem = stem[: match.start()] + " " + tail

    groups: list[str] = []
    # 书名号里就是书名，但只有当下面按括号剥标签会把书名整段剥空时才用它兜底
    # （`《【彩虹六号乙女向】【LionX你】》` 剥完什么都不剩，`《远古入侵[末世]》` 剥完还剩「远古入侵」）。
    book_hint = ""
    mark = BOOK_TITLE_RE.search(stem)
    if mark:
        inner = mark.group(1).strip()
        if inner and not TITLE_TAG_HINT_RE.search(inner):
            # 只清掉全角方括号标签，保留 `【彩虹六号乙女向】【LionX你】`
            # 这类“书名本来就全由方括号组成”的兜底，别把书名剥空。
            hint = re.sub(r"[［『][^［］『』]{0,120}[］』]", " ", inner)
            book_hint = re.sub(r"\s{2,}", " ", hint).strip(" _-—–－·.,，。")
    stem_before_brackets = stem
    for pattern in BRACKETS:
        for match in pattern.finditer(stem):
            content = match.group(1).strip()
            if content:
                groups.append(content)
        stem = pattern.sub(" ", stem)
    stem = re.sub(r"\s{2,}", " ", stem).strip()
    if not stem and stem_before_brackets.strip():
        # 整个文件名就是 `「书名」` 这种：剥完什么都不剩，退回原样，别把书名丢了
        stem = re.sub(r"\s{2,}", " ", stem_before_brackets).strip()

    # 括号不闭合的情况（实测很常见，如 `《傻了吧，爷会飞！》作者：打僵尸（异能 打脸 无脑爽文…`）：
    # 从最早那个没有配对右括号的左括号起，整段尾巴当标签收走，别让它污染书名和作者。
    unclosed = []
    for open_ch, close_ch in (("（", "）"), ("(", ")"), ("【", "】"), ("[", "]"), ("［", "］"), ("〈", "〉"), ("『", "』"), ("「", "」"), ("〔", "〕")):
        if open_ch in stem and close_ch not in stem:
            unclosed.append(stem.index(open_ch))
    if unclosed:
        cut = min(unclosed)
        close_book = stem.find("》", cut)
        open_book = stem.rfind("《", 0, cut)
        inside_probe = stem[open_book + 1: close_book].strip() if (close_book > cut and open_book >= 0) else ""
        lead = (
            re.match(r"^[【\[［（(〈『]\s*([^\]］】）)〉』（(\[［【〈『》\s]{1,40})", inside_probe)
            if inside_probe[:1] in "【[［（(〈『" else None
        )
        if lead and lead.group(1).strip():
            # 书名号把没闭合的括号包在里面（`《【狼犬》（np、女攻GB，男产乳，男生子》`）：
            # 书名其实是号内第一段，后面的括号是标签，别把书名号一起吃空。
            inside = lead.group(1).strip().strip(" _-—–－·.,，。")
            rest = stem[close_book + 1:].strip().strip(" _-—–－·.,，。")
            if rest:
                groups.append(rest)
            stem = stem[:open_book] + " " + inside
            stem = re.sub(r"\s{2,}", " ", stem).strip()
        else:
            tail = stem[cut + 1:].strip().strip(" _-—–－·.,，。")
            if tail:
                groups.append(tail)
            stem = stem[:cut].rstrip(" _-—–－·.,，。")
            stem = re.sub(r"\s{2,}", " ", stem).strip()

    # 作者：xxx / 作家：xxx / 著者：xxx 形式（已在开头抓过；这里保留兜底，
    # 应对括号剥离后才露出来的写法）
    if not author_inline:
        match = AUTHOR_LABEL_RE.search(stem)
        if match:
            author_inline = author_from_label(match)
            tail = stem[match.end():]
            noise = AUTHOR_TAIL_NOISE.match(tail) if tail.strip() else None
            if noise and not re.search(r"[\u4e00-\u9fff]", noise.group(1)):
                stem = stem[: match.start()] + " " + tail[noise.end():]
            else:
                stem = stem[: match.start()] + " " + tail

    # 连载更号：`[1v1 更10]` / `更新到12` / `第11更` → 先记下「更到第几更」，
    # 再从书名里摘掉（更号只入库，不进书名）。括号已被剥掉，所以 stem 和 groups 都要看。
    for text in [stem, *groups]:
        seq_match = UPDATE_SEQ_RE.search(text or "")
        if not seq_match:
            continue
        token = seq_match.group(1) or seq_match.group(2) or ""
        seq = cn_to_int(token)
        if seq:
            ident.update_seq = int(seq)
            break
    stem = UPDATE_SEQ_RE.sub(" ", stem)
    stem = re.sub(r"\s{2,}", " ", stem).strip()

    # 「作者：」写在文件名里：`八号风球 作者：.txt` 以前整段进书名，作者却空着。
    # 尾部的空标记直接剥掉；后面带名字的转成标准的 `书名 - 作者`，交给后面统一切分。
    stem = AUTHOR_MARK_JUNK_RE.sub("", stem).strip(" _-—–－·.,，。")
    stem = AUTHOR_MARK_EMPTY_RE.sub("", stem).strip(" _-—–－·.,，。")
    stem = AUTHOR_MARK_TAIL_RE.sub("", stem).strip(" _-—–－·.,，。")
    stem = AUTHOR_MARK_INLINE_RE.sub(" - ", stem)
    stem = TAG_CHAIN_TAIL_RE.sub("", stem)
    stem = re.sub(r"\s{2,}", " ", stem).strip()

    # 「书名by作者」→「书名 - 作者」，交给 SEPARATORS 统一切分
    by_author = ""
    by_title = ""
    by_match = BY_INLINE.search(stem)
    if by_match:
        by_author = by_match.group(1)
        by_author = LEAD_NAME_CUT.split(by_author)[0].strip(" _-—–－·.,，。")
        # by 之前那整段就是书名：不能再拿它去按 `-` 切。
        # `星际-长兄如父养崽崽[穿书]bySJ姣儿` 以前被切成书名「星际」，后半截丢了。
        head = stem[: by_match.start()].strip(" _-—–－·.,，。")
        if len(head) >= 2:
            by_title = head
        stem = stem[: by_match.start()] + " - " + stem[by_match.end():]

    if by_title and FULLWIDTH_JOIN_RE.search(by_title):
        by_title = FULLWIDTH_JOIN_RE.split(by_title)[0].strip()
    if FULLWIDTH_JOIN_RE.search(stem):
        head, sep, tail = stem.rpartition(" - ")
        if sep:
            stem = FULLWIDTH_JOIN_RE.split(head)[0].strip() + " - " + tail
        else:
            stem = FULLWIDTH_JOIN_RE.split(stem)[0].strip()
    # 《书名》主角A主角B：资源包（晋江独家/轻舞飞扬）常见写法，书名号后面紧跟的
    # 那串是两个角色名，不是作者。以前整串并进书名（风曾听见他声音虞卿欢裴屿）。
    book_tail = BOOK_TAIL_NAMES.match(stem)
    if book_tail and not author_inline:
        stem = book_tail.group(1).strip()
    parts = [p.strip() for p in SEPARATORS.split(stem) if p.strip()]
    title = by_title or (parts[0] if parts else stem)
    author = author_inline or by_author
    if not author and len(parts) >= 2:
        candidate = LEAD_NAME_CUT.split(parts[1])[0].strip(" _-—–－·.,，。")
        if _valid_author(candidate):
            author = candidate
    if not author:
        for part in parts[2:]:
            candidate = LEAD_NAME_CUT.split(part)[0].strip(" _-—–－·.,，。")
            if _valid_author(candidate):
                author = candidate
                break

    ident.title = _clean_title(title)
    if not ident.title.strip() and book_hint:
        # 书名号里那一段是唯一没被当标签剥掉的东西，别让书名落空
        ident.title = _clean_title(book_hint)
    ident.author = clean_author(author)
    ident.title_source = "文件名"
    ident.author_source = "文件名" if ident.author else ""

    # 括号内容分类
    for content in groups:
        category = rules.classify(content)
        if category == "version":
            ident.version_tags.append(content)
        elif category == "status":
            ident.status_tags.append(content)
        elif category == "quality":
            ident.quality_tags.append(content)
        else:
            volume = VOLUME_RE.search(content)
            if volume:
                token = volume.group(1) or volume.group(2) or ""
                ident.volume_label = content[:40]
                ident.volume_index = cn_to_int(token) or 0
            elif PART_RE.search(content):
                ident.volume_label = content[:40]
                ident.volume_index = {"上": 1, "上部": 1, "中": 2, "中部": 2, "下": 3, "下部": 3}.get(
                    content.strip(), 0
                )
            # 番外/外传不再单独识别，括号里的「番外」按普通标签丢掉

    # 未进括号的版本词
    for word in ("精校版", "精校", "修订版", "完整版", "未删减"):
        if word in stem and word not in ident.version_tags:
            ident.version_tags.append(word)
            stem = stem.replace(word, "")
    # 番外已整体取消：不再据文件名判定 extra

    volume = VOLUME_RE.search(filename)
    if volume:
        token = volume.group(1) or volume.group(2) or ""
        if not ident.volume_label:
            ident.volume_label = volume.group(0)[:40]
            ident.volume_index = cn_to_int(token) or 0
        ident.title = _clean_title(ident.title.replace(volume.group(0), ""))

    ident.confidence = 0.55 if ident.title else 0.2
    if ident.author:
        ident.confidence += 0.1
    if ident.version_tags or ident.status_tags:
        ident.confidence += 0.05

    # 书名/作者之外的完结状态：文件名里直接写的“完结 / 全本 / 连载中”都要算数。
    # 先在原始 stem 上找：`[完结]书名` / `[废文 完结+番外全]书名` 这种状态写在开头方括号里，
    # 括号已被剥成 groups，后面的 stem 里可能一点不剩。
    if not ident.status_tags:
        ongoing = STATUS_ONGOING_RE.search(raw_stem)
        if ongoing:
            ident.status_tags.append(ongoing.group(0))
            ident.completion_source = "文件名"
        else:
            complete = STATUS_COMPLETE_RE.search(raw_stem)
            if complete:
                ident.status_tags.append(complete.group(0))
                ident.completion_source = "文件名"

    # 标题里写了「更到哪」的一律算未完结；只有同时写着「完结/全本」才算真冲突，拦一下让人确认
    if ident.update_seq:
        if any(STATUS_COMPLETE_RE.search(tag) for tag in ident.status_tags):
            ident.needs_confirm = True
            ident.reasons.append(f"状态冲突：文件名标着「更{ident.update_seq}」却又写了完结")
        else:
            if not any("连载" in tag or "未完结" in tag for tag in ident.status_tags):
                ident.status_tags.append("连载中")
            ident.completion_source = f"文件名（更{ident.update_seq}）"
    # 「《书名》作者 完结 番外2」：作者没标「作者：」，紧跟在书名号后面，
    # 以前会被并进书名（先生涌西 / 无限可能毒毒sama）。
    if not ident.author:
        match = AUTHOR_AFTER_BOOK_RE.match(Path(filename).stem)
        if match:
            candidate = clean_author(match.group(1))
            if _valid_author(candidate) and ident.title.endswith(candidate):
                ident.author = candidate
                ident.author_source = "文件名"
                ident.title = ident.title[: -len(candidate)].strip(" -_—–·.,，。")
                ident.confidence += 0.1
    if rule:
        if ident.title:
            ident.title_source = "本包正则"
        if ident.author:
            ident.author_source = "本包正则"
    if rule_note:
        ident.needs_confirm = True
        ident.reasons.append(rule_note)
    return ident


def context_completion(context: dict | None) -> tuple[str, str]:
    """从压缩包名/上级目录名推断完结状态，返回 (已完结|未完结|空, 证据名)。

    实测场景：`【某某扫文组】1-9月完结投票TOP（密码：xxx）.zip` 这种包名，
    里面的单本文件名通常不带状态词，只能靠包名判断。
    """
    if not context:
        return "", ""
    names = [*(context.get("archives") or []), *(context.get("folders") or [])]
    for name in names:
        if not name:
            continue
        if STATUS_ONGOING_RE.search(name):
            return "未完结", name
        if STATUS_COMPLETE_RE.search(name):
            return "已完结", name
    return "", ""


# 「《书名》作者 完结 番外2」这种写法：作者没标「作者：」，紧跟在书名号后面。
AUTHOR_AFTER_BOOK_RE = re.compile(
    r"^《[^》]{1,80}》\s*([^\s（）()【】\[\]《》]{1,25})\s*"
    r"(?=(?:已完结|未完结|完结|连载中|连载|全本|完本|更\s*[0-9０-９]+|番外))"
)

# 《书名》主角A主角B → 书名号后面紧跟的纯中文串是角色名/主角名，既不是书名也不是作者
BOOK_TAIL_NAMES = re.compile(r"^《([^》]{1,80})》[ \u3000]*([\u4e00-\u9fa5·]{2,12})$")


def identify(filename: str, parse: ParseResult, rules: RuleStore, fmt: str = "",
             context: dict | None = None, name_rule: dict | None = None) -> Identity:
    ident = parse_filename(filename, rules, name_rule=name_rule)
    if not ident.author:
        match = AUTHOR_AFTER_BOOK_RE.match(Path(filename).stem)
        if match:
            candidate = clean_author(match.group(1))
            if _valid_author(candidate) and ident.title.endswith(candidate):
                ident.author = candidate
                ident.author_source = "文件名"
                ident.title = ident.title[: -len(candidate)].strip(" -_—–·.,，。")
    ident.candidates.append(
        {"field": "title", "value": ident.title, "source_kind": "文件名", "confidence": ident.confidence}
    )
    if ident.author:
        ident.candidates.append(
            {"field": "author", "value": ident.author, "source_kind": "文件名", "confidence": ident.confidence}
        )

    # 压缩包名 / 上级目录名里的完结状态（单本文件名常常不带）
    ctx_status, ctx_evidence = context_completion(context)
    if ctx_status:
        evidence_label = f"压缩包名「{Path(ctx_evidence).name[:60]}」"
        if not ident.status_tags:
            ident.status_tags.append(ctx_status)
            ident.completion_source = evidence_label
        elif ident.completion != ctx_status:
            ident.needs_confirm = True
            ident.reasons.append(f"完结状态冲突：文件名「{ident.completion}」/ {evidence_label}「{ctx_status}」")
        ident.candidates.append(
            {"field": "completion", "value": ctx_status, "source_kind": evidence_label, "confidence": 0.7}
        )
    if ident.completion != "未知":
        ident.candidates.append(
            {"field": "completion", "value": ident.completion,
             "source_kind": ident.completion_source or "文件名", "confidence": 0.8}
        )
    elif parse.last_chapter and not EXTRA_WORD_RE.search(parse.last_chapter) and COMPLETE_END_RE.search(
        parse.last_chapter
    ):
        # 文件名没写完结，但末章就是「正文完 / 大结局 / 尾声」：这是正文自己的收尾。
        # 末章是番外时不能这么判——番外完结不等于正文完结。
        ident.status_tags.append("正文完（末章）")
        ident.completion_source = "末章"
        ident.candidates.append(
            {"field": "completion", "value": ident.completion,
             "source_kind": "末章", "confidence": 0.7}
        )

    # 内部元数据（EPUB OPF / TXT 头）：文件名永远优先，元数据只补文件名没认出来的字段。
    # 以前文件名解析置信度低（比如没带标签，只有 0.65）就被元数据覆盖，
    # 结果 TXT 开头误抓的章节名/广告语把正确书名顶掉；「按文件名识别」没有这一步，
    # 所以两边结果对不上。现在只在书名为空时才用元数据。
    if parse.meta_title:
        source = "内部元数据"
        if not ident.title:
            ident.title = _clean_title(parse.meta_title)
            ident.title_source = source
        ident.candidates.append(
            {"field": "title", "value": _clean_title(parse.meta_title), "source_kind": source, "confidence": 0.85}
        )

    if parse.meta_author:
        source = "内部元数据" if parse.meta_title else "正文"
        if not ident.author:
            ident.author = clean_author(parse.meta_author)
            ident.author_source = source
        ident.candidates.append(
            {"field": "author", "value": clean_author(parse.meta_author), "source_kind": source, "confidence": 0.85}
        )

    if parse.meta_summary:
        ident.summary = parse.meta_summary[:2000]
        ident.candidates.append(
            {"field": "summary", "value": ident.summary, "source_kind": "内部元数据", "confidence": 0.8}
        )

    # 正文末尾出现「番外/外传」只说明这本书里带番外章节，不代表这份文件是番外。
    # 以前这里直接把 kind 改成 extra，结果 2882 本整本被打成「番外」，命名时还追加
    # （番外）后缀、一路传到网盘，文件名和内容对不上。现在只留备注，kind 只看文件名。
    ident.has_extra = bool(parse.has_extra)

    hint = extra_hint(filename, parse)
    if hint:
        ident.suspect_extra = True
        ident.pure_extra = pure_extra(parse)
        # 用户口径：番外完不完结都不管，正文完结才重要。
        # 文件名带「番外」不再拦确认；纯番外也照常入库（命名时保留（番外）后缀）。
        ident.has_extra = True

    if not ident.title:
        ident.needs_confirm = True
        ident.reasons.append("无法确定书名")
    if not ident.author:
        ident.reasons.append("作者缺失（允许留空，不猜测）")

    ident.confidence = min(0.95, ident.confidence + (0.3 if parse.ok else 0))
    return ident


def build_rename_plan(ident: Identity, filename: str) -> str:
    """用于界面展示的“原文件名 → 新文件名”，真正生成走 naming.build_name。"""
    from .naming import build_name

    return build_name(
        ident.title, ident.author, ident.version_tags, ident.kind,
        Path(filename).suffix.lower().lstrip("."),
        extra_suffix="番外" if getattr(ident, "pure_extra", False) else "",
    )


def _extra_standalone(stem: str) -> bool:
    """番外类词是否处在「像独立番外」的位置。

    整段只有番外词（`折枝 番外` / `折枝 番外1`）算；
    开头就是番外词（`番外 春宵一刻`）算；
    番外词带编号（`番外1` / `外传 3`）算；
    夹在标题中间当修饰（`番外阅读笔记`）不算。
    """
    for part in SEGMENT_SPLIT_RE.split(stem):
        cleaned = part.strip(" 　[]()（）【】《》")
        if cleaned and (EXTRA_TAIL_RE.search(cleaned) or EXTRA_HEAD_RE.match(cleaned)):
            return True
    return bool(EXTRA_NUMBERED_RE.search(stem))


def pure_extra(parse: ParseResult) -> bool:
    """这份文件是不是「纯番外」——只有番外章节，没有主线正文。

    判据：首章和末章都是番外类标题（如「番外1」「番外 春宵」）；
    只有 1 章时，首章是番外类标题也算。
    只要头一章是正文，就说明这份文件带正文，不加（番外）后缀。
    """
    first = getattr(parse, "first_chapter", "") or ""
    last = getattr(parse, "last_chapter", "") or ""
    chapters = int(getattr(parse, "chapter_count", 0) or 0)
    head_extra = bool(EXTRA_WORD_RE.search(first))
    tail_extra = bool(EXTRA_WORD_RE.search(last))
    if chapters <= 1:
        return head_extra
    return head_extra and tail_extra


def extra_hint(filename: str, parse: ParseResult) -> str:
    """判断这份文件是不是「疑似独立番外」，返回提示文案（不是番外就返回空串）。

    只在三个条件同时满足时才提示，避免又出现「整本被打成番外」的老问题：
    1. 文件名里有番外类词，而且不是「番外合集/全」；
    2. 番外类词的位置像独立番外（在结尾、开头，或紧跟编号，如 番外1 / 外传 3）；
    3. 正文明显短于整本（6 万字以内，或 30 章以内）。

    命中只写进 needs_confirm 的理由里等你确认，kind 仍然是 main，
    文件名会多一个「（番外）」后缀来区分（见 naming.build_name 的 extra_suffix），
    免得和主书同名互相顶掉。
    """
    stem = Path(filename).stem
    if not EXTRA_WORD_RE.search(stem) or EXTRA_COLLECTION_RE.search(stem):
        return ""
    if not _extra_standalone(stem):
        return ""
    chars = int(getattr(parse, "chars", 0) or 0)
    chapters = int(getattr(parse, "chapter_count", 0) or 0)
    short_chars = 0 < chars <= EXTRA_HINT_MAX_CHARS
    short_chapters = 0 < chapters <= EXTRA_HINT_MAX_CHAPTERS
    if not (short_chars or short_chapters):
        return ""
    size_note = f"{chars} 字" + (f" / {chapters} 章" if chapters else "")
    return f"疑似独立番外：文件名带番外类词，正文只有 {size_note}，明显短于整本"
