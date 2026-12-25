"""TXT 解析：编码识别、章节识别、字数统计、书名作者候选提取。"""
from __future__ import annotations

import codecs
import re
from pathlib import Path

from ...core.util import text_units
from .base import ParseResult

HEAD_CHARS = 20000
TAIL_CHARS = 5000

CHAPTER_RE = re.compile(
    r"^[\s\u3000]*(?:"
    # 第X章/回/卷…：带「第」可用任意数字；省略「第」时只认阿拉伯数字，
    # 裸中文数字仅配强后缀（章/节/卷/集/话/部），避免黏普通词被误当章节
    # （「一场…」「一回…」「千篇…」）。章号前后允许空格（「第 1 章 穿越」）。
    # 「场/篇」不进后缀集：叙事句「第一场演练」「第一篇…」易误命中；
    # 「节」排除车厢/节目/假日等非章节词。
    r"(?:第\s*[0-9０-９零一二三四五六七八九十百千万两]{1,12}|[0-9０-９]{1,12})\s*"
    r"(?:章|节(?!课|车厢|日|假|目|奏|礼|约|度|期|录|庆|食)|卷|集(?![合和])|回(?![合来事去])|话|部(?![分赛游]))"
    r"(?:[^\n]{0,50})?"
    r"|[零一二三四五六七八九十百千万两]{1,12}\s*(?:章|节(?!课|车厢|日|假|目|奏|礼|约|度|期|录|庆|食)|卷|集(?![合和])|话|部(?![分赛游]))"
    r"(?:[^\n]{0,50})?"
    r"|(?:Chapter|CHAPTER|Section|SECTION|Part|PART|Episode|EPISODE|No\.|No)\s*[0-9]{1,4}(?:[^\n]{0,50})?"
    r"|(?:序章|楔子|前言|后记|尾声|终章|完结章)[^\n]{0,40}"
    r"|[^\n]{0,16}(?:番外|特别篇|小剧场)[^\n]{0,16}"
    r")[ \t　]*$",
    re.MULTILINE,
)

# 弱规则 1：整行纯数字（01 / 1 / １２），顶格或仅空白缩进。
# 单独容易误判正文里独立成行的金额/年份，需过下方连续性校验才采纳。
PLAIN_NUM_RE = re.compile(r"^[\s\u3000]*[0-9０-９]{1,4}[\s\u3000]*$")
# 弱规则 2：数字 + 分隔符 + 标题文字（1 标题 / 1. 标题 / 1、标题 / 1.标题），标题不能又是纯数字。
# 分隔符必填（点/顿号/冒号/横线/空格），编号不能裸黏正文（排除「120赶到现场…」这种正文句）。
# 候选编号需过下方连续性校验，避免孤立数字开头的正文行被误判。
NUM_TITLE_RE = re.compile(
    r"^[\s\u3000]*([0-9０-９]{1,4})(?:[\.、．:：\-—–]|\s+)[^\s\d：:☆★◆●■▲◇※][^\n]{0,40}[\s\u3000]*$"
)
# 弱规则 3：星号/符号起头的标题（☆、初见 / ★、番外…），常见于晋江式分段标题。
STAR_TITLE_RE = re.compile(
    r"^[\s\u3000]*[☆★◆●■▲◇※]\s*[、.．:：]?\s*[^\s☆★◆●■▲◇※]{1,20}[\s\u3000]*$"
)
_FULLWIDTH = str.maketrans("０１２３４５６７８９", "0123456789")

# 标题行不允许出现句读标点；正文对话/作者话常带。长度上限防长句被整行命中。
# 弱规则（纯数字/数字标题）与星号标题用完整黑名单，防正文对话行误判。
_TITLE_PUNCT = re.compile(r"[。！？!?，,；;：:]")
# 作者感言/更新说明常见开头；这类行即便含「番外」也不是章节标题。
_AUTHOR_NOTE_RE = re.compile(
    r"^\s*(?:我|今天|明天|昨日|昨天|周末|下周|作者|话说|话曰|各位|读者|大家|最近|暂时|停更|休息|请假)"
)
# 星号标题里夹带的作者话/求票求收藏等说明，不算章节标题。
_STAR_BAD_RE = re.compile(r"<更新|作者有话|更新说明|求收藏|收藏|月票|推荐票|求票|评论区|请假|停更|求订阅")


def _plain_num(line: str) -> int | None:
    """整行纯数字时返回整数编号，否则 None。"""
    s = line.strip()
    if PLAIN_NUM_RE.match(line):
        return int(s.translate(_FULLWIDTH))
    return None


def _is_title_line(line: str) -> bool:
    s = line.strip()
    return len(s) <= 30 and not _TITLE_PUNCT.search(s)


def _is_strong_title_line(line: str) -> bool:
    """强规则标题：行首已锚定章节前缀，不拦标点（标题常带逗号/问号/感叹号），
    只留长度上限；叙事句误命中靠后缀集收紧挡掉。"""
    s = line.strip()
    return len(s) <= 30


def _detect_chapters(text: str, extra_patterns: list[str] | None = None) -> list[str]:
    """识别章节标题行。

    强规则：第X章/回/卷、Chapter N、序章/楔子/番外等，整行即标题。
    弱规则：纯数字行（01/02…）、数字+标题；纯数字需编号单调递增且步长基本为 1，
    避免把正文里独立成行的金额/年份误判成章节。
    extra_patterns：用户自定义的整行章节正则（MULTILINE），编译失败的跳过。
    """
    compiled: list[re.Pattern] = []
    for raw_pat in extra_patterns or []:
        if not str(raw_pat).strip():
            continue
        try:
            compiled.append(re.compile(raw_pat, re.MULTILINE))
        except re.error:
            continue

    rows: list[tuple[int, str]] = []
    plain: list[tuple[int, int, str]] = []
    for idx, line in enumerate(text.splitlines()):
        stripped = line.strip()
        if not stripped:
            continue
        if CHAPTER_RE.match(line):
            if _is_strong_title_line(line) and not _AUTHOR_NOTE_RE.match(line):
                rows.append((idx, stripped))
            continue
        if any(p.match(line) for p in compiled):
            rows.append((idx, stripped))
            continue
        num = _plain_num(line)
        if num is not None:
            plain.append((idx, num, stripped))
            continue
        mt = NUM_TITLE_RE.match(line)
        if mt:
            # 编号后分隔符必填 + 下方连续性校验已防误判；标题里的逗号/问号不单独剔除，
            # 否则带标点的标题会把编号序列打断、连锁丢整本。
            num = int(mt.group(1).translate(_FULLWIDTH))
            plain.append((idx, num, stripped))
            continue
        if STAR_TITLE_RE.match(line) and _is_title_line(line) and not _STAR_BAD_RE.search(stripped):
            rows.append((idx, stripped))

    # 数字编号候选（纯数字行 / 数字+标题）：≥3 个且相邻编号步长 1 占比 ≥80%，
    # 才认定为章节号序列；孤立金额/年份/数字开头正文行不连续，丢弃。
    if len(plain) >= 3:
        nums = [n for _, n, _ in plain]
        steps = [b - a for a, b in zip(nums, nums[1:])]
        continuous = sum(1 for d in steps if d == 1)
        if steps and continuous / len(steps) >= 0.8:
            rows.extend((idx, title) for idx, _, title in plain)

    rows.sort(key=lambda r: r[0])
    return [title for _, title in rows]

TITLE_PATTERNS = [
    re.compile(r"^\s*(?:书名|作品名|小说名|书籍名称)\s*[：:]\s*([^\n]{1,60})$", re.MULTILINE),
    re.compile(r"^\s*《([^》\n]{1,60})》\s*$", re.MULTILINE),
]
AUTHOR_PATTERNS = [
    # 冒号后只允许空格/制表符/全角空格，不能用 \s —— \s 含换行，会把下一行抓进来。
    # 以前「作者：」后面空着、下一行是「简介：」，整本被记成作者「简介：」。
    re.compile(
        r"^\s*(?:作\s*者|作者|著\s*者)[ \t\u3000]*[：:∶﹕꞉][ \t\u3000]*(\S[^\n]{0,39}?)(?:\s*著)?$",
        re.MULTILINE,
    ),
    # 「某某著」只认「著」结尾，且作者名不含空白/数字/标点，避免把「第4章 与金漪合作」当作者
    re.compile(
        r"^[\s\u3000]*([^\s\d０-９，。、：:；;！？!?,.'\"《》〈〉（）()\[\]【】]{1,12})\s*著\s*$",
        re.MULTILINE,
    ),
]

# 章标题/卷号出现在「作者」里就丢弃，宁可没有元数据作者，也不要误报作者冲突
SUSPECT_AUTHOR_RE = re.compile(r"第[\d０-９零一二三四五六七八九十百千万两]{1,12}[章节回卷部集篇]")

# 「简介：」「文案」「正文」这类正文小标题被当成作者名的一律丢掉。
# 只认「整串就是小标题」或必不可能是人名的词；像「作者不是神」「蠢作者魚魚」
# 这种带字样的真笔名不能被误伤。
NOT_A_NAME_RE = re.compile(
    r"^(?:简介|内容简介|文案|正文|状态|标签|字数|分类|更新|作者|书名|作品名)[:：]?$"
    r"|简介|正文"
)

EXTRA_RE = re.compile(r"番外|外传|后传|前传|特别篇|番外篇|小剧场")


CANDIDATE_ENCODINGS = ("utf-8", "gb18030", "big5", "utf-16")
PROBE_BYTES = 64 * 1024


def _decode_ok(data: bytes, enc: str) -> bool:
    """能否用该编码严格解码；允许样本末尾被截断的 1~4 个字节。"""
    for cut in range(0, 5):
        chunk = data[: len(data) - cut] if cut else data
        if not chunk:
            return False
        try:
            chunk.decode(enc)
            return True
        except (UnicodeDecodeError, LookupError):
            continue
    return False


def _replacement_ratio(data: bytes, enc: str) -> float:
    try:
        text = data[:PROBE_BYTES].decode(enc, errors="replace")
    except (UnicodeDecodeError, LookupError):
        return 1.0
    if not text:
        return 1.0
    return text.count("\ufffd") / len(text)


def _utf16_plausible(data: bytes) -> bool:
    """UTF-16 只认 BOM 或明显 NUL 字节；否则任意字节都能“无替换”解成乱码。"""
    if data.startswith(codecs.BOM_UTF16_LE) or data.startswith(codecs.BOM_UTF16_BE):
        return True
    sample = data[:4096]
    return sample.count(0) >= max(2, len(sample) // 20)


def detect_encoding(data: bytes) -> str:
    if data.startswith(codecs.BOM_UTF8):
        return "utf-8-sig"
    if data.startswith(codecs.BOM_UTF16_LE) or data.startswith(codecs.BOM_UTF16_BE):
        return "utf-16"
    sample = data[: 2 * 1024 * 1024]
    for enc in CANDIDATE_ENCODINGS:
        if enc == "utf-16" and not _utf16_plausible(sample):
            continue
        if _decode_ok(sample, enc):
            return enc
    # 全部严格解码失败：挑替换字符最少的，避免直接按 utf-8 硬替成整屏方块
    candidates = [e for e in CANDIDATE_ENCODINGS if e != "utf-16" or _utf16_plausible(sample)]
    return min(candidates, key=lambda enc: _replacement_ratio(sample, enc))


def decode_lenient(raw: bytes, encoding: str) -> tuple[str, str, float]:
    """按探测到的编码解码，乱码比例过高时改用更合适的编码。返回 (text, encoding, bad_ratio)。"""
    try:
        text = raw.decode(encoding)
        return text, encoding, 0.0
    except (UnicodeDecodeError, LookupError):
        pass
    # 原编码只有少量坏字节时，不要整篇切到另一种编码：UTF-8 里一个坏字节
    # 会让 UTF-16 的“无替换”解码胜出，结果整屏都是韩文/私用区乱码。
    try:
        probe = raw.decode(encoding, errors="replace")
    except LookupError:
        probe = ""
    if probe:
        ratio = probe.count("\ufffd") / max(1, len(probe))
        if ratio <= 0.02:
            return probe, encoding, ratio
    best_text, best_enc, best_ratio = "", encoding, 1.0
    for enc in CANDIDATE_ENCODINGS:
        if enc == "utf-16" and not _utf16_plausible(raw):
            continue
        try:
            probe = raw.decode(enc, errors="replace")
        except LookupError:
            continue
        ratio = probe.count("\ufffd") / max(1, len(probe))
        if ratio < best_ratio:
            best_text, best_enc, best_ratio = probe, enc, ratio
    if not best_text:
        best_text = raw.decode("utf-8", errors="replace")
    return best_text, best_enc, best_ratio


def read_text(path: str | Path) -> tuple[str, str]:
    raw = Path(path).read_bytes()
    encoding = detect_encoding(raw)
    text, encoding, ratio = decode_lenient(raw, encoding)
    if ratio > 0:
        return text, f"{encoding}(replace {ratio:.0%})"
    return text, encoding


def _first_match(patterns, text: str) -> str:
    for pattern in patterns:
        match = pattern.search(text)
        if match:
            value = match.group(1).strip()
            if value:
                return value
    return ""


def parse_txt(path: str | Path, chapter_patterns: list[str] | None = None) -> ParseResult:
    path = Path(path)
    result = ParseResult(fmt="txt")
    try:
        text, encoding = read_text(path)
    except Exception as exc:  # noqa: BLE001
        result.error = f"读取失败：{exc}"
        return result

    size = path.stat().st_size
    if not text.strip():
        result.error = "文件为空或全是空白字符"
        result.encoding = encoding
        return result

    result.ok = True
    result.encoding = encoding
    result.text = text
    result.chars, result.chars_no_space, result.chinese_chars, result.effective_chars = text_units(text)
    result.head_sample = text[:HEAD_CHARS]
    result.tail_sample = text[-TAIL_CHARS:]

    chapters = _detect_chapters(text, chapter_patterns)
    result.chapter_titles = chapters
    result.chapter_count = len(chapters)
    if chapters:
        result.first_chapter = chapters[0][:120]
        result.last_chapter = chapters[-1][:120]
    result.has_extra = bool(EXTRA_RE.search(" ".join(chapters[-20:])) or EXTRA_RE.search(text[-2000:]))

    result.meta_title = _first_match(TITLE_PATTERNS, text[:HEAD_CHARS])
    author = _first_match(AUTHOR_PATTERNS, text[:HEAD_CHARS])
    if author:
        author = re.sub(r"\s*(?:著|作)$", "", author).strip()
    if author and (
        SUSPECT_AUTHOR_RE.search(author)
        or re.search(r"[《》〈〉]", author)
        or len(author) > 24
        or NOT_A_NAME_RE.search(author)
    ):
        author = ""  # 宁可没有元数据作者，也不要拿章标题/正文小标题当作者去报「作者冲突」
    result.meta_author = author

    if size < 200:
        result.error = "文件过小，可能不完整"
    if not chapters:
        result.note = "未识别到章节结构，已按整篇导入"
    return result
