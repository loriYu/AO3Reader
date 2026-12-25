// icon-color: blue; icon-glyph: arrow-up;
// =====================================================
// 小说 S3 上传脚本 v3
// 识别规则与电脑端 NovelCloudManager 的 identify.py / naming.py 完全对齐
//   1. 站点规则清洗 → 「未识别_」前缀剥离
//   2. 先抓「作者/作家/著者/原著：xxx」并整段剔除（含英文短尾噪音）
//   3. 收录并剥掉全部括号（（）()【】[]〈〉），括号内容进标签池
//   4. 处理不闭合左括号（整段尾巴当标签）
//   5. 「书名by作者」→「书名 - 作者」
//   6. 分隔符统一切分（- — – － _ 著），校验作者合法性
//   7. 书名清洗、卷册剥离、连载更号识别、完结状态判定、冲突拦截
//   8. 输出命名 build_name：标题 - 作者（版本标签）.txt（番外标签已整体取消）
// =====================================================

// ==================== S3 配置（由电脑端自动写入，别手改） ====================
const S3_ENDPOINT = "__S3_ENDPOINT__";
const S3_ACCESSKEY = "__S3_ACCESSKEY__";
const S3_SECRETKEY = "__S3_SECRETKEY__";
const S3_BUCKET = "__S3_BUCKET__";
const S3_REGION = "__S3_REGION__";
const RULES_STAMP = "__RULES_STAMP__";
const DIR_ROOT = "/小说书库/设备共享/";
const DIR_QUEUE = "/sync_queue/";
const BOOKMARK_NAME = "ncm_device_share";

// ==================== 词库（对齐 rules.py DEFAULT_LEXICON） ====================
const LEXICON = {
  version: [
    "精校版", "精校", "修订版", "校对版", "典藏版", "珍藏版", "完整版", "全集", "合集",
    "未删减", "完整精校", "精排", "精排版", "番外全", "V2", "V3", "V4"
  ],
  status: ["完结", "已完结", "全本", "完本", "连载中", "连载", "未完结", "太监", "TJ"],
  quality: ["无广告", "去水印", "无弹窗", "纯净版", "无水印", "无乱码"]
};

// 番外/外传不再识别（与电脑端 identify.py 同步取消，2026-11-27）

// ==================== 正则（逐条对齐 identify.py） ====================
const BRACKET_PATTERNS = [
  /（([^（）]{0,120})）/g,
  /\(([^()]{0,120})\)/g,
  /【([^【】]{0,120})】/g,
  /\[([^\[\]]{0,120})\]/g,
  /［([^［］]{0,120})］/g,
  /〈([^〈〉]{0,120})〉/g,
  /『([^『』]{0,120})』/g,
  /「([^「」]{0,120})」/g,
  /〔([^〔〕]{0,120})〕/g
];
const BRACKET_PAIRS = [
  ["（", "）"], ["(", ")"], ["【", "】"], ["[", "]"], ["［", "］"],
  ["〈", "〉"], ["『", "』"], ["「", "」"], ["〔", "〕"]
];
// 分隔符：- — – － _（两侧空白可有可无），以及「著」
const SEPARATORS = /\s*[-—–－_]\s*|\s+著\s+/;
const BOOK_TITLE_RE = /《([^《》]{1,80})》/;
const TITLE_TAG_HINT_RE = /甜文|爽文|穿书|快穿|1v1|HE|BE|更\s*[0-9０-９]+|完结|番外|标签/;
const AUTHOR_LABEL_RE = new RegExp(
  "(?:原作者|原著|原作|作\\s*者|作家|著者)\\s*[：:∶﹕꞉︰;；]\\s*([^\\s_,，。（()）【】\\[\\]《》〈〉]{1,25})" +
  "|(?:原作者|原著|原作|作\\s*者|作家|著者)[ \\u3000]+([^\\s_,，。（()）【】\\[\\]《》〈〉]{1,25})" +
  "|著\\s*[：:∶﹕꞉︰;；]\\s*([^\\s_,，。（()）【】\\[\\]《》〈〉]{1,25})"
);
// 「书名by作者」：by 前面不能是英文字母（避开 Stand by Me 这类英文）
const BY_INLINE = /[bB][yY]\s*[：:]?\s*([^\s_,，。（()）【】\[\]《》〈〉]{1,25})/g;
const LEAD_NAME_CUT = /[（(【\[〈]/;
const VOLUME_RE = /第\s*([0-9０-９零一二三四五六七八九十百两]{1,6})\s*[卷部册]|卷\s*([0-9０-９零一二三四五六七八九十百两]{1,6})/;
const PART_RE = /[\s_\-]*(上|中|下|上部|中部|下部)$/;
const BAD_AUTHOR_HINTS = /完结|全集|全本|下载|网址|小说网|简介|内容简介|整理|校对|www|http|\.com/i;
const STATUS_ONGOING_RE = /未完结|连载中|连载|更新中|太监|TJ|暂停更新/;
const STATUS_COMPLETE_RE = /已完结|完结文|完结|完本|全本|大结局|全本完结/;
const UPDATE_SEQ_RE = /第\s*([0-9０-９零一二三四五六七八九十百两]{1,5})\s*更|(?:更新|更)\s*(?:至|到)?\s*([0-9０-９零一二三四五六七八九十百两]{1,5})/;

// ==================== 通用工具 ====================
function trimStr(s) {
  if (s === null || s === undefined) return "";
  return String(s).trim();
}

function charLen(s) {
  return Array.from(s || "").length;
}

async function showAlert(title, message) {
  const a = new Alert();
  a.title = title;
  a.message = message;
  a.addAction("确定");
  return await a.present();
}

// 生成不覆盖现有文件的本地文件路径
function uniqueLocalPath(fm, folder, filename) {
  let path = fm.joinPath(folder, filename);
  if (!fm.fileExists(path)) return path;
  const dot = filename.lastIndexOf(".");
  const base = dot > 0 ? filename.substring(0, dot) : filename;
  const ext = dot > 0 ? filename.substring(dot) : "";
  let index = 1;
  while (true) {
    const candidate = fm.joinPath(folder, `${base} (${index})${ext}`);
    if (!fm.fileExists(candidate)) return candidate;
    index++;
  }
}

// ==================== 延迟工具 ====================
function waitSeconds(seconds) {
  return new Promise(resolve => {
    Timer.schedule(seconds, false, () => { resolve(); });
  });
}

// ==================== 中文数字 → 整数（对齐 cn_to_int） ====================
const CN_NUM = { 零: 0, 一: 1, 二: 2, "兩": 2, 两: 2, 三: 3, 四: 4, 五: 5, 六: 6, 七: 7, 八: 8, 九: 9 };
function cnToInt(token) {
  let t = trimStr(token);
  t = t.replace(/[０-９]/g, ch => String.fromCharCode(ch.charCodeAt(0) - 0xFEE0));
  if (!t) return null;
  if (/^[0-9]+$/.test(t)) return parseInt(t, 10);
  if (t.length === 1 && CN_NUM[t] !== undefined) return CN_NUM[t];
  let total = 0, section = 0, number = 0;
  for (const ch of t) {
    if (CN_NUM[ch] !== undefined) {
      number = CN_NUM[ch];
    } else if (ch === "十" || ch === "拾") {
      section += (number || 1) * 10; number = 0;
    } else if (ch === "百" || ch === "佰") {
      section += (number || 1) * 100; number = 0;
    } else if (ch === "千" || ch === "仟") {
      section += (number || 1) * 1000; number = 0;
    } else if (ch === "万" || ch === "萬") {
      total += (section + number) * 10000; section = 0; number = 0;
    } else {
      return null;
    }
  }
  return total + section + number;
}

// ==================== 章节识别（对齐桌面 parsers/txt.py） ====================
const CN_NUM_CHARS = "0-9０-９零一二三四五六七八九十百千万两";
const AR_NUM_CHARS = "0-9０-９";
const CN_ONLY_CHARS = "零一二三四五六七八九十百千万两";
const SUFFIX_ALL = "(?:章|节(?!课|车厢|日|假|目|奏|礼|约|度|期|录|庆|食)|卷|集(?![合和])|回(?![合来事去])|话|部(?![分赛游]))";
const SUFFIX_STRONG = "(?:章|节(?!课|车厢|日|假|目|奏|礼|约|度|期|录|庆|食)|卷|集(?![合和])|话|部(?![分赛游]))";
const CHAPTER_NUM_RE = new RegExp(
  `^[\\s　]*(?:(?:第\\s*[${CN_NUM_CHARS}]{1,12}|[${AR_NUM_CHARS}]{1,12})\\s*${SUFFIX_ALL}(?:[^\\n]{0,50})?` +
  `|[${CN_ONLY_CHARS}]{1,12}\\s*${SUFFIX_STRONG}(?:[^\\n]{0,50})?)[ \\t　]*$`
);
const CHAPTER_EN_RE = /^[\s　]*(?:(?:Chapter|CHAPTER|Section|SECTION|Part|PART|Episode|EPISODE|No\.|No)\s*[0-9]{1,4}(?:[^\n]{0,50})?)[ \t　]*$/;
const CHAPTER_END_RE = /^[\s　]*(?:序章|楔子|前言|后记|尾声|终章|完结章)[^\n]{0,40}[ \t　]*$/;
const CHAPTER_FW_RE = /^[\s　]*[^\n]{0,16}(?:番外|特别篇|小剧场)[^\n]{0,16}[ \t　]*$/;
const PLAIN_NUM_RE = /^[\s　]*[0-9０-９]{1,4}[\s　]*$/;
// 数字+分隔符+标题；分隔符必填（点/顿号/冒号/横线/空格），编号不裸黏正文；编号并入连续性校验
const NUM_TITLE_RE = /^[\s　]*([0-9０-９]{1,4})(?:[.、．:：\-—–]|\s+)[^\s\d：:☆★◆●■▲◇※][^\n]{0,40}[ \t　]*$/;
// 星号/符号起头标题（☆、初见）
const STAR_TITLE_RE = /^[\s　]*[☆★◆●■▲◇※]\s*[、.．:：]?\s*[^\s☆★◆●■▲◇※]{1,20}[ \t　]*$/;
// 星号标题里夹带的作者话/求票求收藏，不算章节
const STAR_BAD_RE = /<更新|作者有话|更新说明|求收藏|收藏|月票|推荐票|求票|评论区|请假|停更|求订阅/;
// 弱规则（纯数字/数字标题）与星号标题用完整黑名单，防正文对话行误判
const TITLE_PUNCT_RE = /[。！？!?，,；;：:]/;
// 作者感言/更新说明常见开头，即便含「番外」也不是章节标题
const AUTHOR_NOTE_RE = /^\s*(我|今天|明天|昨日|昨天|周末|下周|作者|话说|话曰|各位|读者|大家|最近|暂时|停更|休息)/;

function _fullwidthToHalf(s) {
  return String(s).replace(/[０-９]/g, ch => String.fromCharCode(ch.charCodeAt(0) - 0xFEE0));
}

function plainNum(line) {
  if (!PLAIN_NUM_RE.test(line)) return null;
  const half = _fullwidthToHalf(line.trim());
  const v = parseInt(half, 10);
  return Number.isNaN(v) ? null : v;
}

function isTitleLine(line) {
  const s = line.trim();
  return s.length <= 30 && !TITLE_PUNCT_RE.test(s);
}

// 强规则标题：行首已锚定章节前缀，不拦标点（标题常带逗号/问号/感叹号），只留长度上限
function isStrongTitleLine(line) {
  return line.trim().length <= 30;
}

function detectChapters(text) {
  const lines = String(text || "").split(/\r?\n/);
  const rows = [];
  const plain = [];
  for (let idx = 0; idx < lines.length; idx++) {
    const line = lines[idx];
    const stripped = line.trim();
    if (!stripped) continue;
    if (CHAPTER_NUM_RE.test(line) || CHAPTER_EN_RE.test(line) ||
        CHAPTER_END_RE.test(line) || CHAPTER_FW_RE.test(line)) {
      if (isStrongTitleLine(line) && !AUTHOR_NOTE_RE.test(line)) rows.push({ i: idx, t: stripped });
      continue;
    }
    const num = plainNum(line);
    if (num !== null) { plain.push({ i: idx, n: num, t: stripped }); continue; }
    const mt = NUM_TITLE_RE.exec(line);
    if (mt) {
      // 编号后分隔符必填 + 下方连续性校验防误判；标题里的逗号/问号不单独剔除
      const tn = parseInt(_fullwidthToHalf(mt[1]), 10);
      plain.push({ i: idx, n: Number.isNaN(tn) ? 0 : tn, t: stripped });
      continue;
    }
    if (STAR_TITLE_RE.test(line) && isTitleLine(line) && !STAR_BAD_RE.test(stripped)) {
      rows.push({ i: idx, t: stripped });
    }
  }
  // 数字编号候选（纯数字行 / 数字+标题）：≥3 个且相邻编号步长为 1 占比 ≥80%，才认定为章节号序列
  if (plain.length >= 3) {
    const nums = plain.map(p => p.n);
    const steps = [];
    for (let k = 0; k < nums.length - 1; k++) steps.push(nums[k + 1] - nums[k]);
    const continuous = steps.filter(d => d === 1).length;
    if (steps.length && continuous / steps.length >= 0.8) {
      for (const p of plain) rows.push({ i: p.i, t: p.t });
    }
  }
  rows.sort((a, b) => a.i - b.i);
  const titles = rows.map(r => r.t);
  return {
    count: titles.length,
    first: titles[0] || "",
    last: titles[titles.length - 1] || "",
    titles
  };
}

// 字数统计（对齐桌面 core.util.text_units）
function textUnits(text) {
  const t = String(text || "");
  const chars = Array.from(t).length;
  const noSpace = Array.from(t.replace(/\s/g, "")).length;
  const chinese = (t.match(/[\u3400-\u4dbf\u4e00-\u9fff]/g) || []).length;
  return { chars: chars, chars_no_space: noSpace, chinese_chars: chinese };
}

// ==================== 疑似乱码检测（电脑端有 decode_mojibake，手机端只提示不自动改） ====================
function looksMojibake(s) {
  return /锟斤拷|烫烫|\uFFFD|Ã[\x80-\xBF]|Â[\x80-\xBF]|鈥|銆|鎴|鍙|涔|鐨|锛/.test(s || "");
}

// ==================== 作者合法性校验（对齐 _valid_author） ====================
function validAuthor(author) {
  const a = trimStr(author);
  if (!a || charLen(a) > 25) return false;
  if (BAD_AUTHOR_HINTS.test(a)) return false;
  if (/^[0-9０-９]+$/.test(a)) return false;
  if (/[（）()【】\[\]〈〉《》]/.test(a)) return false;
  return true;
}

// ==================== 书名清洗（对齐 _clean_title） ====================
function cleanTitle(title) {
  let t = (title || "").replace(/[《》〈〉]+/g, "");
  t = t.replace(/(?:完结|全本|完本|连载中|番外)$/, "");
  t = t.replace(/\s{2,}/g, " ").trim();
  t = t.replace(/^[ \-_—–·.,，。]+/, "").replace(/[ \-_—–·.,，。]+$/, "");
  // 文件名写了「书名BY」却没写作者的，BY 只是标点
  if (/[\u4e00-\u9fff]\s*[Bb][Yy]$/.test(t)) {
    t = t.replace(/\s*[Bb][Yy]$/, "");
  }
  t = t.replace(/^[ \-_—–·.,，。]+/, "").replace(/[ \-_—–·.,，。]+$/, "");
  return Array.from(t).slice(0, 120).join("");
}

// ==================== 括号内容归类（对齐 RuleStore.classify） ====================
function classifyToken(token) {
  const t = trimStr(token);
  if (!t) return null;
  const lower = t.toLowerCase();
  for (const cat of ["version", "status", "quality"]) {
    for (const value of LEXICON[cat]) {
      if (value && lower.includes(value.toLowerCase())) return cat;
    }
  }
  return null;
}

// ==================== 抓作者标签并整段剔除（对齐 AUTHOR_LABEL_RE 逻辑） ====================
function stripAuthorLabel(stem) {
  const m = stem.match(AUTHOR_LABEL_RE);
  if (!m) return { stem: stem, author: "" };
  let author = trimStr(m[1] || m[2] || m[3] || "");
  const tail = stem.slice(m.index + m[0].length);
  // 作者名后面常跟一截没意义的英文短尾（作者：一枝 HD），只在剩下整段就是这个短词时才丢
  const noise = tail.trim() ? tail.match(/^\s*([A-Za-z0-9]{1,6})\s*$/) : null;
  let newStem;
  if (noise && !/[\u4e00-\u9fff]/.test(noise[1])) {
    newStem = stem.slice(0, m.index) + " " + tail.slice(noise[0].length);
  } else {
    newStem = stem.slice(0, m.index) + " " + tail;
  }
  return { stem: newStem, author: author };
}

// ==================== 找「书名by作者」（手写前视检查，避开 lookbehind 兼容问题） ====================
function findByInline(s) {
  BY_INLINE.lastIndex = 0;
  let m;
  while ((m = BY_INLINE.exec(s)) !== null) {
    // by 前一个非空白字符不能是英文字母
    let i = m.index - 1;
    while (i >= 0 && /\s/.test(s[i])) i--;
    const prev = i >= 0 ? s[i] : "";
    if (/[A-Za-z]/.test(prev)) continue;
    return m;
  }
  return null;
}

// ==================== 文件名解析主函数（对齐 parse_filename） ====================
function parseFromFilename(rawName) {
  const result = {
    title: "",
    author: "",
    completion: "已完结",
    isFinished: true,
    updateSeq: 0,
    versionTags: [],
    statusTags: [],
    qualityTags: [],
    kind: "main",
    volumeLabel: "",
    volumeIndex: 0,
    needsConfirm: false,
    reasons: [],
    confidence: 0,
    mojibake: false
  };

  let stem = String(rawName || "").replace(/\.txt$/i, "").trim();
  result.mojibake = looksMojibake(stem);

  // 1) 站点规则（rules.py 默认两条）
  stem = stem.replace(/(?:www\.)?[A-Za-z0-9\-]+\.(?:com|net|org|cn|cc|xyz|top|info|me|la)/gi, "");
  stem = stem.replace(/【[^】]{0,12}(?:网|书屋|书城|论坛|社区|首发|下载)】/g, "");

  // 2) 「未识别_」前缀（旧版导入失败标记，不是书名）
  if (/^未识别[\s_\-—–－]*\S/.test(stem)) {
    stem = stem.replace(/^未识别[\s_\-—–－]*/, "");
  }
  stem = stem.replace(/\s{2,}/g, " ").trim();

  // 3) 先抓作者标签（括号不闭合的文件名也能抓到）
  let first = stripAuthorLabel(stem);
  let authorInline = first.author;
  stem = first.stem;

  // 4) 书名号兜底：只有当剥标签会把书名整段剥空时才用它
  let bookHint = "";
  const mark = stem.match(BOOK_TITLE_RE);
  if (mark) {
    const inner = trimStr(mark[1]);
    if (inner && !TITLE_TAG_HINT_RE.test(inner)) {
      bookHint = inner.replace(/[ _\-—–－·.,，。]+$/g, "").replace(/^[ _\-—–－·.,，。]+/g, "");
    }
  }

  // 5) 收录并剥掉所有括号
  const groups = [];
  for (const pattern of BRACKET_PATTERNS) {
    pattern.lastIndex = 0;
    let bm;
    while ((bm = pattern.exec(stem)) !== null) {
      const content = trimStr(bm[1]);
      if (content) groups.push(content);
      if (bm[0] === "") break; // 防御空匹配死循环
    }
    stem = stem.replace(pattern, " ");
  }
  stem = stem.replace(/\s{2,}/g, " ").trim();

  // 6) 不闭合左括号：从最早那个没配对右括号的左括号起，整段尾巴当标签
  const unclosed = [];
  for (const pair of BRACKET_PAIRS) {
    const [openCh, closeCh] = pair;
    if (stem.includes(openCh) && !stem.includes(closeCh)) {
      unclosed.push(stem.indexOf(openCh));
    }
  }
  if (unclosed.length) {
    const cut = Math.min.apply(null, unclosed);
    const closeBook = stem.indexOf("》", cut);
    const openBook = stem.lastIndexOf("《", cut);
    const insideProbe = (closeBook > cut && openBook >= 0) ? trimStr(stem.slice(openBook + 1, closeBook)) : "";
    let lead = null;
    if (insideProbe && "【[（(〈".includes(insideProbe.charAt(0))) {
      const lm = insideProbe.match(/^[【\[（(〈]\s*([^\]】）)〉（(\[【〈》\s]{1,40})/);
      if (lm) lead = lm;
    }
    if (lead && trimStr(lead[1])) {
      const inside = trimStr(lead[1]).replace(/^[ _\-—–－·.,，。]+/, "").replace(/[ _\-—–－·.,，。]+$/, "");
      const rest = trimStr(stem.slice(closeBook + 1)).replace(/^[ _\-—–－·.,，。]+/, "").replace(/[ _\-—–－·.,，。]+$/, "");
      if (rest) groups.push(rest);
      stem = stem.slice(0, openBook) + " " + inside;
      stem = stem.replace(/\s{2,}/g, " ").trim();
    } else {
      const tail = trimStr(stem.slice(cut + 1)).replace(/^[ _\-—–－·.,，。]+/, "").replace(/[ _\-—–－·.,，。]+$/, "");
      if (tail) groups.push(tail);
      stem = stem.slice(0, cut).replace(/[ _\-—–－·.,，。]+$/, "");
      stem = stem.replace(/\s{2,}/g, " ").trim();
    }
  }

  // 7) 作者标签兜底（应对括号剥离后才露出来的写法）
  if (!authorInline) {
    const second = stripAuthorLabel(stem);
    if (second.author) {
      authorInline = second.author;
      stem = second.stem;
    }
  }

  // 8) 「书名by作者」→「书名 - 作者」
  let byAuthor = "";
  const byMatch = findByInline(stem);
  if (byMatch) {
    byAuthor = trimStr(byMatch[1]);
    byAuthor = byAuthor.split(LEAD_NAME_CUT)[0].trim();
    byAuthor = byAuthor.replace(/^[ _\-—–－·.,，。]+/, "").replace(/[ _\-—–－·.,，。]+$/, "");
    stem = stem.slice(0, byMatch.index) + " - " + stem.slice(byMatch.index + byMatch[0].length);
  }

  // 9) 分隔符切分 + 作者选取
  const parts = stem.split(SEPARATORS).map(p => trimStr(p)).filter(p => p);
  let title = parts.length ? parts[0] : stem;
  let author = authorInline || byAuthor;

  if (!author && parts.length >= 2) {
    let candidate = parts[1].split(LEAD_NAME_CUT)[0].trim();
    candidate = candidate.replace(/^[ _\-—–－·.,，。]+/, "").replace(/[ _\-—–－·.,，。]+$/, "");
    if (validAuthor(candidate)) author = candidate;
  }
  if (!author) {
    for (const part of parts.slice(2)) {
      let candidate = part.split(LEAD_NAME_CUT)[0].trim();
      candidate = candidate.replace(/^[ _\-—–－·.,，。]+/, "").replace(/[ _\-—–－·.,，。]+$/, "");
      if (validAuthor(candidate)) { author = candidate; break; }
    }
  }

  result.title = cleanTitle(title);
  if (!result.title && bookHint) result.title = cleanTitle(bookHint);
  // 电脑端只校验「从分隔段猜出来的作者」，作者标签 / by 直接采用，这里保持一致
  result.author = author;

  // 10) 括号内容归类 → 版本/状态/质量/卷册（番外不再单独识别）
  for (const content of groups) {
    const category = classifyToken(content);
    if (category === "version") {
      result.versionTags.push(content);
    } else if (category === "status") {
      result.statusTags.push(content);
    } else if (category === "quality") {
      result.qualityTags.push(content);
    } else {
      const volume = content.match(VOLUME_RE);
      if (volume) {
        const token = volume[1] || volume[2] || "";
        result.volumeLabel = content.slice(0, 40);
        result.volumeIndex = cnToInt(token) || 0;
      } else if (PART_RE.test(content)) {
        result.volumeLabel = content.slice(0, 40);
        const key = trimStr(content);
        result.volumeIndex = ({ 上: 1, 上部: 1, 中: 2, 中部: 2, 下: 3, 下部: 3 })[key] || 0;
      }
    }
  }

  // 11) 未进括号的版本词
  for (const word of ["精校版", "精校", "修订版", "完整版", "未删减"]) {
    if (stem.includes(word) && !result.versionTags.includes(word)) {
      result.versionTags.push(word);
      stem = stem.split(word).join("");
    }
  }
  // 番外已整体取消：不再据文件名判定 kind=extra

  // 12) 连载更号：stem 和括号内容都要看一遍
  const seqSources = [stem].concat(groups);
  for (const text of seqSources) {
    const m = (text || "").match(UPDATE_SEQ_RE);
    if (!m) continue;
    const token = m[1] || m[2] || "";
    const seq = cnToInt(token);
    if (seq) { result.updateSeq = seq; break; }
  }

  // 13) 卷册从原始文件名再抓一次，并从书名里剔除
  const volumeInFile = String(rawName || "").match(VOLUME_RE);
  if (volumeInFile) {
    const token = volumeInFile[1] || volumeInFile[2] || "";
    if (!result.volumeLabel) {
      result.volumeLabel = volumeInFile[0].slice(0, 40);
      result.volumeIndex = cnToInt(token) || 0;
    }
    result.title = cleanTitle(result.title.split(volumeInFile[0]).join(""));
  }

  // 14) 置信度（对齐电脑端算法，仅用于元数据记录）
  result.confidence = result.title ? 0.55 : 0.2;
  if (result.author) result.confidence += 0.1;
  if (result.versionTags.length || result.statusTags.length) result.confidence += 0.05;

  // 15) 完结状态判定
  if (!result.statusTags.length) {
    const ongoing = stem.match(STATUS_ONGOING_RE);
    if (ongoing) {
      result.statusTags.push(ongoing[0]);
    } else {
      const complete = stem.match(STATUS_COMPLETE_RE);
      if (complete) result.statusTags.push(complete[0]);
    }
  }

  const hasOngoing = result.statusTags.some(t => /连载|未完结/.test(t) || t === "TJ" || t === "太监");
  const hasComplete = result.statusTags.some(t => STATUS_COMPLETE_RE.test(t));

  if (hasOngoing) {
    result.completion = "未完结";
  } else if (hasComplete) {
    result.completion = "已完结";
  } else {
    // 手机端传的默认都是已完结：无状态标签、也无连载迹象时按已完结，不再落「未知」
    result.completion = "已完结";
  }

  // 16) 更号与完结冲突：拦一下让人确认
  if (result.updateSeq) {
    if (hasComplete) {
      result.needsConfirm = true;
      result.reasons.push(`状态冲突：文件名标着「更${result.updateSeq}」却又写了完结`);
    } else {
      if (!hasOngoing) result.completion = "未完结";
      result.statusTags.push("连载中");
    }
  }

  // 17) is_finished 兼容旧字段：未完结才记 false，其余（已完结/默认）按已完结
  result.isFinished = result.completion !== "未完结";

  return result;
}

// ==================== 命名（对齐 naming.build_name） ====================
const INVALID_CHARS_RE = /[\\/:*?"<>|\x00-\x1f]/g;

function sanitize(text, maxLen) {
  const limit = maxLen || 120;
  let t = (text || "").replace(INVALID_CHARS_RE, " ");
  t = t.replace(/\u3000/g, " ").trim();
  t = t.replace(/\s+/g, " ");
  t = t.replace(/^[ .]+/, "").replace(/[ .]+$/, "");
  const chars = Array.from(t);
  if (chars.length > limit) t = chars.slice(0, limit).join("").replace(/[ .]+$/, "");
  return t;
}

function authorsToText(author) {
  const parts = (author || "").split(/[,，、/&;；]+/).map(p => trimStr(p)).filter(p => p);
  return parts.slice(0, 3).join("、");
}

function tagsSuffixOf(info) {
  const tags = [];
  for (const tag of info.versionTags || []) {
    const s = sanitize(tag, 20);
    if (s && !tags.includes(s)) tags.push(s);
  }
  // kind 不再影响命名：番外标记整体取消
  return tags.map(t => `（${t}）`).join("");
}

function buildName(info, ext) {
  const title = sanitize(info.title) || "未命名";
  const author = sanitize(authorsToText(info.author));
  let base = author ? `${title} - ${author}` : title;
  base += tagsSuffixOf(info);
  const suffix = (ext || "txt").replace(/^\./, "").toLowerCase();
  let name = `${base}.${suffix}`;
  const chars = Array.from(name);
  if (chars.length > 140) {
    const keep = Math.max(10, 140 - suffix.length - 1);
    name = Array.from(base).slice(0, keep).join("").replace(/[ .]+$/, "") + "." + suffix;
  }
  return name;
}

// ==================== S3 V4 签名（纯 JS，自包含，对齐桌面 s3.py 口径） ====================
function _utf8Bytes(str) {
  const out = [];
  for (let i = 0; i < str.length; i++) {
    let c = str.charCodeAt(i);
    if (c < 0x80) {
      out.push(c);
    } else if (c < 0x800) {
      out.push(0xc0 | (c >> 6), 0x80 | (c & 0x3f));
    } else if (c >= 0xd800 && c <= 0xdbff) {
      const hi = c, lo = str.charCodeAt(++i);
      c = 0x10000 + ((hi & 0x3ff) << 10) + (lo & 0x3ff);
      out.push(0xf0 | (c >> 18), 0x80 | ((c >> 12) & 0x3f),
        0x80 | ((c >> 6) & 0x3f), 0x80 | (c & 0x3f));
    } else {
      out.push(0xe0 | (c >> 12), 0x80 | ((c >> 6) & 0x3f), 0x80 | (c & 0x3f));
    }
  }
  return new Uint8Array(out);
}

function _utf8Decode(bytes) {
  let out = "";
  let i = 0;
  while (i < bytes.length) {
    const b = bytes[i];
    let cp, len;
    if (b < 0x80) { cp = b; len = 1; }
    else if ((b & 0xe0) === 0xc0) { cp = b & 0x1f; len = 2; }
    else if ((b & 0xf0) === 0xe0) { cp = b & 0x0f; len = 3; }
    else if ((b & 0xf8) === 0xf0) { cp = b & 0x07; len = 4; }
    else { out += "\uFFFD"; i++; continue; }
    if (i + len > bytes.length) { out += "\uFFFD"; break; }
    let ok = true;
    for (let j = 1; j < len; j++) {
      const c = bytes[i + j];
      if ((c & 0xc0) !== 0x80) { ok = false; break; }
      cp = (cp << 6) | (c & 0x3f);
    }
    if (!ok) { out += "\uFFFD"; i++; continue; }
    if (cp > 0xffff) {
      cp -= 0x10000;
      out += String.fromCharCode(0xd800 + (cp >> 10), 0xdc00 + (cp & 0x3ff));
    } else {
      out += String.fromCharCode(cp);
    }
    i += len;
  }
  return out;
}

const _SHA_K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1,
  0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
  0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786,
  0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147,
  0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
  0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
  0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a,
  0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
  0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
]);

function _rotr(x, n) { return (x >>> n) | (x << (32 - n)); }

function _sha256Bytes(bytes) {
  const msg = bytes instanceof Uint8Array ? bytes : _utf8Bytes(String(bytes));
  const bitLen = msg.length * 8;
  let padLen = (56 - (msg.length + 1) % 64 + 64) % 64;
  const total = msg.length + 1 + padLen + 8;
  const buf = new Uint8Array(total);
  buf.set(msg, 0);
  buf[msg.length] = 0x80;
  const dv = new DataView(buf.buffer);
  dv.setUint32(total - 8, Math.floor(bitLen / 0x100000000), false);
  dv.setUint32(total - 4, bitLen >>> 0, false);

  let H = [0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
    0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19];
  const W = new Uint32Array(64);
  for (let chunk = 0; chunk < total; chunk += 64) {
    for (let t = 0; t < 16; t++) W[t] = dv.getUint32(chunk + t * 4, false);
    for (let t = 16; t < 64; t++) {
      const s0 = _rotr(W[t - 15], 7) ^ _rotr(W[t - 15], 18) ^ (W[t - 15] >>> 3);
      const s1 = _rotr(W[t - 2], 17) ^ _rotr(W[t - 2], 19) ^ (W[t - 2] >>> 10);
      W[t] = (W[t - 16] + s0 + W[t - 7] + s1) >>> 0;
    }
    let [a, b, c, d, e, f, g, h] = H;
    for (let t = 0; t < 64; t++) {
      const S1 = _rotr(e, 6) ^ _rotr(e, 11) ^ _rotr(e, 25);
      const ch = (e & f) ^ (~e & g);
      const t1 = (h + S1 + ch + _SHA_K[t] + W[t]) >>> 0;
      const S0 = _rotr(a, 2) ^ _rotr(a, 13) ^ _rotr(a, 22);
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const t2 = (S0 + maj) >>> 0;
      h = g; g = f; f = e; e = (d + t1) >>> 0;
      d = c; c = b; b = a; a = (t1 + t2) >>> 0;
    }
    H[0] = (H[0] + a) >>> 0; H[1] = (H[1] + b) >>> 0;
    H[2] = (H[2] + c) >>> 0; H[3] = (H[3] + d) >>> 0;
    H[4] = (H[4] + e) >>> 0; H[5] = (H[5] + f) >>> 0;
    H[6] = (H[6] + g) >>> 0; H[7] = (H[7] + h) >>> 0;
  }
  const out = new Uint8Array(32);
  const odv = new DataView(out.buffer);
  for (let i = 0; i < 8; i++) odv.setUint32(i * 4, H[i], false);
  return out;
}

function _toHex(bytes) {
  let s = "";
  for (let i = 0; i < bytes.length; i++) s += bytes[i].toString(16).padStart(2, "0");
  return s;
}

function _hmacSha256(key, message) {
  let k = key instanceof Uint8Array ? key : _utf8Bytes(String(key));
  const block = 64;
  if (k.length > block) k = _sha256Bytes(k);
  const kPad = new Uint8Array(block);
  kPad.set(k, 0);
  const msg = message instanceof Uint8Array ? message : _utf8Bytes(String(message));
  const inner = new Uint8Array(block + msg.length);
  const outer = new Uint8Array(block + 32);
  for (let i = 0; i < block; i++) {
    inner[i] = kPad[i] ^ 0x36;
    outer[i] = kPad[i] ^ 0x5c;
  }
  inner.set(msg, block);
  outer.set(_sha256Bytes(inner), block);
  return _sha256Bytes(outer);
}

function _signingKey(secret, dateStamp, region) {
  const kDate = _hmacSha256(_utf8Bytes("AWS4" + secret), dateStamp);
  const kRegion = _hmacSha256(kDate, region);
  const kService = _hmacSha256(kRegion, "s3");
  return _hmacSha256(kService, "aws4_request");
}

function _encodeS3Key(remote) {
  const allowed = /[A-Za-z0-9\-_.~]/;
  return remote.split("/").filter(seg => seg.length > 0).map(seg => {
    let out = "";
    for (const ch of seg) {
      if (allowed.test(ch)) out += ch;
      else for (const b of _utf8Bytes(ch)) out += "%" + b.toString(16).padStart(2, "0").toUpperCase();
    }
    return out;
  }).join("/");
}

function _base64ToBytes(b64) {
  const clean = String(b64).replace(/[^A-Za-z0-9+/=]/g, "");
  const chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
  const bytes = [];
  let i = 0;
  while (i < clean.length) {
    const a = chars.indexOf(clean[i++]), b = chars.indexOf(clean[i++]),
      c = chars.indexOf(clean[i++]), d = chars.indexOf(clean[i++]);
    bytes.push((a << 2) | (b >> 4));
    if (c !== 64) bytes.push(((b & 15) << 4) | (c >> 2));
    if (d !== 64) bytes.push(((c & 3) << 6) | d);
  }
  return new Uint8Array(bytes);
}

function _bytesToBase64(bytes) {
  const chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
  let out = "";
  for (let i = 0; i < bytes.length; i += 3) {
    const b0 = bytes[i];
    const b1 = i + 1 < bytes.length ? bytes[i + 1] : 0;
    const b2 = i + 2 < bytes.length ? bytes[i + 2] : 0;
    const n = (b0 << 16) | (b1 << 8) | b2;
    out += chars[(n >> 18) & 63] + chars[(n >> 12) & 63] +
      (i + 1 < bytes.length ? chars[(n >> 6) & 63] : "=") +
      (i + 2 < bytes.length ? chars[n & 63] : "=");
  }
  return out;
}

function _bodyBytes(data) {
  if (typeof data === "string") return _utf8Bytes(data);
  if (typeof data.toBase64String === "function") return _base64ToBytes(data.toBase64String());
  return new Uint8Array(data);
}

// ==================== S3 上传（自动重试） ====================
async function s3Put(remoteKey, data, contentType = "application/octet-stream") {
  const key = remoteKey.replace(/^\//, "");
  const bodyBytes = _bodyBytes(data);
  const payloadHash = _toHex(_sha256Bytes(bodyBytes));
  // body 用显式字节发出：发送字节必须与 payloadHash 计算的 UTF-8 字节严格一致，
  // 避免字符串 body 在脚本环境里被二次编码/截断导致 digest 不符（400 BadDigest）。
  let bodyPayload = data;
  try {
    bodyPayload = Data.fromBase64String(_bytesToBase64(bodyBytes));
  } catch (_) {
    bodyPayload = data;
  }

  const now = new Date();
  const pad = n => String(n).padStart(2, "0");
  const amzDate =
    `${now.getUTCFullYear()}${pad(now.getUTCMonth() + 1)}${pad(now.getUTCDate())}` +
    `T${pad(now.getUTCHours())}${pad(now.getUTCMinutes())}${pad(now.getUTCSeconds())}Z`;
  const shortDate = amzDate.slice(0, 8);

  const endpoint = S3_ENDPOINT.replace(/\/+$/, "");
  const host = endpoint.replace(/^https?:\/\//, "").split("/")[0];
  const canonicalURI = `/${S3_BUCKET}/${_encodeS3Key(key)}`;
  const signHeaders = {
    host: host,
    "x-amz-date": amzDate,
    "x-amz-content-sha256": payloadHash
  };
  const signedNames = Object.keys(signHeaders).sort();
  const canonicalHeaders = signedNames.map(n => `${n}:${String(signHeaders[n]).trim()}\n`).join("");
  const signedHeaders = signedNames.join(";");
  const canonicalRequest = ["PUT", canonicalURI, "", canonicalHeaders, signedHeaders, payloadHash].join("\n");
  const scope = `${shortDate}/${S3_REGION}/s3/aws4_request`;
  const stringToSign = [
    "AWS4-HMAC-SHA256", amzDate, scope,
    _toHex(_sha256Bytes(_utf8Bytes(canonicalRequest)))
  ].join("\n");
  const kSigning = _signingKey(S3_SECRETKEY, shortDate, S3_REGION);
  const signature = _toHex(_hmacSha256(kSigning, stringToSign));
  const authorization =
    `AWS4-HMAC-SHA256 Credential=${S3_ACCESSKEY}/${scope}, ` +
    `SignedHeaders=${signedHeaders}, Signature=${signature}`;
  const url = `${endpoint}/${S3_BUCKET}/${_encodeS3Key(key)}`;

  const maxAttempts = 3;
  const retryDelays = [3, 8];
  let lastResult = null;

  for (let attempt = 1; attempt <= maxAttempts; attempt++) {
    const startTime = Date.now();
    const req = new Request(url);
    req.method = "PUT";
    req.timeoutInterval = 300;
    req.headers = Object.assign(
      { "Authorization": authorization, "Content-Type": contentType },
      signHeaders
    );
    req.body = bodyPayload;
    try {
      let respText = "";
      try { respText = await req.loadString(); } catch (_) { respText = ""; }
      const code = req.response ? req.response.statusCode : undefined;
      const elapsed = Math.round((Date.now() - startTime) / 1000);
      if (code >= 200 && code < 300) {
        return { ok: true, code, attempt, elapsed };
      }
      const s3Code = (respText.match(/<Code>([^<]*)<\/Code>/) || [])[1] || "";
      const s3Msg = (respText.match(/<Message>([^<]*)<\/Message>/) || [])[1] || "";
      let err = `HTTP ${code}`;
      if (s3Code) err += ` · ${s3Code}`;
      if (s3Msg) err += ` · ${s3Msg}`;
      lastResult = { ok: false, code, attempt, elapsed, err: err };
      const shouldRetry =
        code === 408 || code === 425 || code === 429 ||
        code === 500 || code === 502 || code === 503 || code === 504 ||
        code === 524 || code >= 520;
      if (!shouldRetry) return lastResult;
    } catch (e) {
      const elapsed = Math.round((Date.now() - startTime) / 1000);
      lastResult = {
        ok: false,
        code: req.response ? req.response.statusCode : undefined,
        attempt,
        elapsed,
        err: String((e && e.message) || e)
      };
    }
    if (attempt < maxAttempts) await waitSeconds(retryDelays[attempt - 1]);
  }
  return lastResult || { ok: false, err: "上传失败，未获得有效响应" };
}

// ==================== HTML 转义 ====================
function escapeHTML(s) {
  return String(s === null || s === undefined ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

// ==================== 元数据编辑窗口 ====================
async function editMetadata(originalName, info, index, total) {
  const web = new WebView();
  const suffix = tagsSuffixOf(info);
  const statusText = info.completion + (info.updateSeq ? `（更${info.updateSeq}）` : "");
  const warnText = info.needsConfirm
    ? "⚠️ " + info.reasons.join("；")
    : (info.mojibake ? "⚠️ 文件名疑似乱码，请手动核对标题和作者" : "");

  const html = `
<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<style>
* { box-sizing: border-box; }
body { margin:0; padding:25px 20px; background:#f5f5f7; color:#222;
  font-family:-apple-system, BlinkMacSystemFont, sans-serif; }
.container { max-width:560px; margin:0 auto; }
.progress { color:#888; font-size:13px; margin-bottom:12px; }
h2 { font-size:23px; margin:0 0 20px; }
.original { padding:14px; border-radius:10px; background:white; color:#777;
  font-size:13px; line-height:1.6; word-break:break-all; margin-bottom:16px; }
.meta { display:flex; gap:10px; flex-wrap:wrap; margin-bottom:16px; }
.chip { padding:6px 11px; border-radius:20px; background:#e9edf5;
  color:#4a5a78; font-size:12px; }
.warn { padding:12px 14px; border-radius:10px; background:#fff3e0;
  color:#b25c00; font-size:13px; line-height:1.6; margin-bottom:16px; }
label { display:block; font-size:14px; font-weight:600; margin:19px 0 9px; }
input { width:100%; height:49px; padding:0 13px; border:1px solid #ddd;
  border-radius:10px; background:white; font-size:16px; outline:none; color:#222; }
input:focus { border-color:#3478f6; }
.hint { font-size:12px; color:#999; margin-top:8px; }
.preview { margin-top:24px; padding:15px; border-radius:10px; background:#e9edf5; }
.preview-title { font-size:12px; color:#777; margin-bottom:8px; }
.preview-name { font-size:14px; font-weight:600; word-break:break-all; line-height:1.6; }
.buttons { display:flex; gap:12px; margin-top:28px; }
button { height:49px; border:0; border-radius:11px; font-size:16px; font-weight:600; }
.cancel { flex:1; background:#e5e5e5; color:#333; }
.confirm { flex:2; background:#3478f6; color:white; }
.status { display:none; margin-top:20px; padding:15px; border-radius:10px;
  background:#e1f3e7; color:#18743a; font-size:14px; line-height:1.7; }
</style>
</head>
<body>
<div class="container">
  <div class="progress">第 ${index} / ${total} 本</div>
  <h2>编辑小说元数据</h2>
  <div class="original">
    原始文件名：<br>
    ${escapeHTML(originalName)}
  </div>
  <div class="meta">
    <span class="chip">状态：${escapeHTML(statusText)}</span>
    <span class="chip">类型：正文</span>
  </div>
  ${warnText ? `<div class="warn">${escapeHTML(warnText)}</div>` : ""}
  <label>小说标题</label>
  <input id="title" type="text" value="${escapeHTML(info.title)}" placeholder="请输入小说标题">
  <label>作者</label>
  <input id="author" type="text" value="${escapeHTML(info.author)}" placeholder="作者可以留空">
  <div class="hint">作者为空时，文件名不添加连字符。</div>
  <div class="preview">
    <div class="preview-title">最终云端文件名</div>
    <div class="preview-name" id="preview"></div>
  </div>
  <div class="buttons" id="buttons">
    <button class="cancel" onclick="cancelEdit()">取消任务</button>
    <button class="confirm" onclick="confirmEdit()">确认</button>
  </div>
  <div class="status" id="status"></div>
</div>
<script>
const titleInput = document.getElementById("title");
const authorInput = document.getElementById("author");
const preview = document.getElementById("preview");
const statusBox = document.getElementById("status");
const tagsSuffix = "${escapeHTML(suffix)}";
let editResult = { action: "cancel", title: "", author: "" };
function updatePreview() {
  const title = titleInput.value.trim();
  const author = authorInput.value.trim();
  preview.textContent = title
    ? (author ? title + " - " + author : title) + tagsSuffix + ".txt"
    : "请填写标题";
}
titleInput.addEventListener("input", updatePreview);
authorInput.addEventListener("input", updatePreview);
function confirmEdit() {
  const title = titleInput.value.trim();
  const author = authorInput.value.trim();
  if (!title) { alert("标题不能为空"); titleInput.focus(); return; }
  editResult = { action: "confirm", title: title, author: author };
  titleInput.disabled = true; authorInput.disabled = true;
  document.getElementById("buttons").style.display = "none";
  statusBox.style.display = "block";
  statusBox.innerHTML = "✓ 元数据已确认并保存。<br>请点击页面顶部的关闭按钮返回脚本。";
}
function cancelEdit() {
  editResult = { action: "cancel", title: "", author: "" };
  titleInput.disabled = true; authorInput.disabled = true;
  document.getElementById("buttons").style.display = "none";
  statusBox.style.display = "block";
  statusBox.innerHTML = "已取消本次编辑。<br>请点击页面顶部的关闭按钮返回脚本。";
}
function getEditResult() { return JSON.stringify(editResult); }
updatePreview();
</script>
</body>
</html>
`;
  await web.loadHTML(html);
  await web.present(true);
  const rawResult = await web.evaluateJavaScript("getEditResult()", false);
  if (typeof rawResult !== "string") {
    throw new Error("WebView没有返回有效数据：" + String(rawResult));
  }
  let parsed;
  try {
    parsed = JSON.parse(rawResult);
  } catch (e) {
    throw new Error("元数据解析失败：" + rawResult);
  }
  if (parsed.action !== "confirm") return null;
  const title = trimStr(parsed.title);
  const author = trimStr(parsed.author);
  if (!title) throw new Error("标题为空，已停止上传。");
  return Object.assign({}, info, { title: title, author: author });
}

// ==================== 主程序 ====================
async function main() {
  const fm = FileManager.local();

  // 只认“__S3_”开头的未替换占位符；不能拿真实账号去比较，
  // 否则导出后账号本身会被写进条件里，永远判定为“没填”。
  const cfgPlaceholder =
    /^__S3_/.test(S3_ENDPOINT) ||
    /^__S3_/.test(S3_ACCESSKEY) ||
    /^__S3_/.test(S3_SECRETKEY) ||
    /^__S3_/.test(S3_BUCKET) ||
    /^__S3_/.test(S3_REGION);
  if (cfgPlaceholder || !S3_ACCESSKEY || !S3_SECRETKEY || !S3_BUCKET) {
    await showAlert("请先填写 S3 配置", "脚本开头的 S3 凭证没写进文件：请用电脑端「书库 → 导出手机脚本」重新生成一份导入。");
    return;
  }

  if (!fm.bookmarkExists(BOOKMARK_NAME)) {
    await showAlert(
      "书签不存在",
      "请在 Scriptable 设置 → File Bookmarks 中添加文件夹书签：\nncm_device_share\n\n选择【设备共享】文件夹。"
    );
    return;
  }

  const rootPath = fm.bookmarkedPath(BOOKMARK_NAME);
  const waitDir = fm.joinPath(rootPath, "待上传");
  const doneDir = fm.joinPath(rootPath, "已上传");
  const manualDir = fm.joinPath(waitDir, "手动上传");

  if (!fm.isDirectory(waitDir)) fm.createDirectory(waitDir);
  if (!fm.isDirectory(doneDir)) fm.createDirectory(doneDir);
  if (!fm.isDirectory(manualDir)) fm.createDirectory(manualDir);

  const txtList = fm.listContents(waitDir)
    .filter(n => /\.txt$/i.test(n))
    .sort((a, b) => a.localeCompare(b, "zh-CN"));

  if (txtList.length === 0) {
    await showAlert("提示", "待上传文件夹里没有 TXT 文件。\n\n手动上传文件夹中的文件不会自动上传。");
    Script.setShortcutOutput("待上传文件夹里没有 TXT 文件。");
    return;
  }

  // ==================== 逐本编辑 ====================
  const taskList = [];
  for (let i = 0; i < txtList.length; i++) {
    const fname = txtList[i];
    const info = parseFromFilename(fname);
    let editedInfo;
    try {
      editedInfo = await editMetadata(fname, info, i + 1, txtList.length);
    } catch (e) {
      await showAlert("编辑窗口读取失败", `${fname}\n\n${e.message}`);
      return;
    }
    if (!editedInfo) {
      await showAlert("已取消", "上传任务已取消，没有上传文件。");
      return;
    }
    const outName = buildName(editedInfo, "txt");
    taskList.push({ original: fname, outName: outName, info: editedInfo });
  }

  // ==================== 上传确认 ====================
  let previewText = "";
  for (const item of taskList) {
    previewText +=
      `原始文件：${item.original}\n` +
      `标题：${item.info.title}\n` +
      `作者：${item.info.author || "（空）"}\n` +
      `状态：${item.info.completion}${item.info.updateSeq ? "（更" + item.info.updateSeq + "）" : ""}\n` +
      `上传文件：${item.outName}\n\n`;
  }

  const confirmAlert = new Alert();
  confirmAlert.title = "确认上传";
  confirmAlert.message = previewText;
  confirmAlert.addCancelAction("取消");
  confirmAlert.addAction("确认上传");
  if (await confirmAlert.present() !== 0) return;

  // ==================== 开始上传 ====================
  let successCount = 0;
  let manualCount = 0;
  let failCount = 0;
  const successFiles = [];
  const manualFiles = [];
  const failedFiles = [];

  for (const item of taskList) {
    const fp = fm.joinPath(waitDir, item.original);
    try {
      if (!fm.fileExists(fp)) throw new Error("本地文件不存在");
      if (!fm.fileExists(fp)) throw new Error("本地文件不存在");

      // 读取正文：fm.read() 在非 UTF-8 文件上可能返回 Data 对象（被 String() 化成
      // "[object Data]"，正文字节全丢、空体上传）。统一取原始字节，文本解码降级；
      // 空体直接判失败，不上传空对象。
      let content, bodyBytes;
      const raw = fm.read(fp);
      if (typeof raw === "string") {
        content = raw;
        bodyBytes = _utf8Bytes(content);
      } else {
        let rawData = raw;
        if (typeof rawData.toBase64String !== "function" && typeof fm.readData === "function") {
          rawData = fm.readData(fp);
        }
        bodyBytes = typeof rawData.toBase64String === "function"
          ? _base64ToBytes(rawData.toBase64String())
          : new Uint8Array(rawData);
        content = _utf8Decode(bodyBytes);
      }
      if (!bodyBytes || bodyBytes.length === 0) {
        throw new Error("文件为空或读取失败，未上传空对象");
      }

      // 本地解析章节/字数/哈希/开头样本，写进元数据，电脑端优先读 JSON，不必再下载正文
      const chapters = detectChapters(content);
      const units = textUnits(content);
      const fileSha = _toHex(_sha256Bytes(bodyBytes));
      const headSample = Array.from(content).slice(0, 2000).join("");

      const davTxtPath = DIR_ROOT + item.outName;
      const uid = UUID.string();
      const davJsonPath = DIR_QUEUE + uid + ".json";

      // JSON 元数据：保留原有字段，新增与电脑端对齐的字段
      const meta = JSON.stringify({
        uuid: uid,
        title: item.info.title,
        author: item.info.author,
        update_chapter: item.info.updateSeq ? String(item.info.updateSeq) : "",
        update_seq: item.info.updateSeq,
        is_finished: item.info.isFinished,
        completion: item.info.completion,
        kind: item.info.kind,
        version_tags: item.info.versionTags,
        status_tags: item.info.statusTags,
        needs_confirm: item.info.needsConfirm,
        confidence: Number(item.info.confidence.toFixed(2)),
        parsed_on_device: true,
        chapter_count: chapters.count,
        first_chapter: chapters.first,
        last_chapter: chapters.last,
        chars: units.chars,
        chars_no_space: units.chars_no_space,
        chinese_chars: units.chinese_chars,
        sha256: fileSha,
        size: bodyBytes.length,
        head_sample: headSample,
        webdav_path: davTxtPath,
        upload_time: new Date().toISOString(),
        origin_name: item.original
      }, null, 2);

      // 先落元数据：json 只有几 KB，必然能传成功；正文再大失败也不会丢书名/作者/完结。
      const jsonRet = await s3Put(davJsonPath, meta, "application/json; charset=utf-8");
      if (!jsonRet.ok) {
        throw new Error(
          "JSON元数据上传失败，原文件保留在待上传目录。\n\n" +
          `JSON错误：HTTP ${jsonRet.code === undefined ? "未知" : jsonRet.code}\n` +
          `尝试次数：${jsonRet.attempt === undefined ? "未知" : jsonRet.attempt}\n` +
          `耗时：${jsonRet.elapsed === undefined ? "未知" : jsonRet.elapsed} 秒\n` +
          `错误：${jsonRet.err === undefined ? "未知" : jsonRet.err}`
        );
      }

      const txtRet = await s3Put(davTxtPath, bodyBytes, "text/plain; charset=utf-8");

      if (txtRet.ok) {
        const targetPath = uniqueLocalPath(fm, doneDir, item.original);
        fm.move(fp, targetPath);
        successCount++;
        successFiles.push(`${item.outName}\nTXT和JSON均上传成功`);
        continue;
      }

      // JSON 成功、TXT 失败 → 转手动上传
      const manualPath = fm.joinPath(manualDir, item.outName);
      if (fm.fileExists(manualPath)) {
        throw new Error(
          "JSON已上传成功，但手动上传目录中已经存在同名文件：\n" +
          `${item.outName}\n\n为防止覆盖，原文件仍保留在待上传目录。`
        );
      }
      fm.move(fp, manualPath);
      manualCount++;
      manualFiles.push(
        `${item.outName}\n` +
        `JSON元数据：已上传\n` +
        `TXT自动上传：失败\n` +
        `尝试次数：${txtRet.attempt === undefined ? "未知" : txtRet.attempt}\n` +
        `错误：${txtRet.err === undefined ? "未知" : txtRet.err}\n` +
        `耗时：${txtRet.elapsed === undefined ? "未知" : txtRet.elapsed} 秒\n` +
        `本地位置：待上传/手动上传/`
      );
    } catch (e) {
      failCount++;
      failedFiles.push(`${item.original}\n${e.message}`);
    }
  }

  // ==================== 最终结果 ====================
  let message =
    `完整上传成功：${successCount} 本\n` +
    `待手动上传：${manualCount} 本\n` +
    `处理失败：${failCount} 本`;

  if (successFiles.length > 0) {
    message += "\n\n【完整上传成功】\n" + successFiles.join("\n\n");
  }
  if (manualFiles.length > 0) {
    message += "\n\n【待手动上传】\n" + manualFiles.join("\n\n") +
      "\n\n请稍后将这些文件从【待上传/手动上传】上传到云端对应目录。";
  }
  if (failedFiles.length > 0) {
    message += "\n\n【处理失败】\n" + failedFiles.join("\n\n") +
      "\n\n失败文件仍保留在【待上传】目录，请检查后再处理。";
  }

  const finish = new Alert();
  finish.title = failCount === 0 ? "上传任务完成" : "上传任务完成（部分失败）";
  finish.message = message;
  finish.addAction("确定");
  await finish.present();

  Script.setShortcutOutput(message);
}

await main();
