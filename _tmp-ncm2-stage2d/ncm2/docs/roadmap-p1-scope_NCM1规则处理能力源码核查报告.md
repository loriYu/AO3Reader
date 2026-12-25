# NCM 1.0 规则处理能力源码核查报告

> 任务编号：NCM2-ROADMAP-P1-SCOPE（实施前范围核实，**不是编码授权**）
> 核查性质：只做源码取证与范围核定，不修改业务源码、不改数据库结构、不执行真实资料处理、不连正式库/正式资料目录/真实云盘。
> NCM1 参考源码固定版本：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`；本仓库脱敏快照目录：`_tmp-ncm1-source-audit/source/novelcloud/`（快照文件经 `MANIFEST.sha256` 留痕）。
> NCM2 基线：`58942f85e4ac0b1db1dc8b52f4fe7525f1e8b6cd`，源码 `_tmp-ncm2-stage2d/ncm2/src/ncm2/`。
> 取证口径：每条结论定位到具体文件、类/函数/常量与行号；区分「生产调用链已接线」与「源码存在但未接主链路」；不以函数名搜索结果代替调用链追踪。

## 0. 范围与方法

### 0.1 核查覆盖的规则处理方向

1. 内置规则词库及规则内容；
2. 规则分类、顺序、匹配与执行逻辑；
3. 广告识别与广告清理；
4. 文件内容清理及清理前后处理流程；
5. 命名清理与规则之间的关系；
6. 规则配置、启用状态、例外处理、用户自定义规则；
7. 规则处理结果的预览、确认、应用与撤销保护；
8. 规则处理与元数据提取、完结识别、版本判断的调用关系；
9. 规则处理产生的文件变化、数据库记录变化与历史记录；
10. 批量处理、异常处理、重复执行与幂等性。

> 以上为核查方向；NCM1 未必每项都具备，凡未在源码中定位到实现的方向，在 §10 明确标注「不适用 / 未发现」。

### 0.2 规则相关源码清单（NCM1 快照）

| 模块 | 文件（`source/novelcloud/modules/`） | 职责归属 |
| --- | --- | --- |
| 规则引擎 / 词库持久化 | `rules.py` | 内置规则、词典、广告词、RuleStore、规则应用、ReDoS 检查、持久化 |
| 广告词库注入 | `adlexicon.py` | 外部广告词/正则注入与命中判定 |
| 广告识别与清理 | `adclean.py` | 书头/正文/简介/书尾广告规则族、置信度、诊断、清理 |
| 正文清理编排 | `body_clean.py` | 批量正文清洗、备份护栏、预览、人工裁决、云端闭环 |
| 简介重抽 | `intro_clean.py` | 简介候选识别、重抽、四态判定、勾选回填 |
| 命名规范 | `naming.py` | 文件名规范化、版本标签剥离、规范文件名生成 |
| 书名建议（脚本入口） | `titleclean.py` | 书名清洗建议与风险分级（主程序未接线，见 §6.2） |
| 文内署名提取 | `byline.py` | 作者署名行识别（主程序未接线，见 §7） |
| 标签体系 | `tagging.py` | 标签分类词体系、归一、抽取、序列化 |
| 广告规则生成 | `ad_gen.py` | 从广告句提炼候选正则/关键词 |
| 完结扫描（消费广告口径） | `completion_scan.py` | 书尾垃圾行识别，复用广告规则口径 |
| 识别/入库（消费规则） | `identify.py`、`pipeline.py`、`library.py` | 文件名解析、规则应用、标签/简介回填调用点 |

---

## 1. 规则引擎 / 词库持久化（`rules.py`）

### 1.1 内置规则与词典常量

- **文件**：`_tmp-ncm1-source-audit/source/novelcloud/modules/rules.py`
- **关键常量**：
  - `DEFAULT_LEXICON`（L12–L20）：三类固定词典——`version`（版本/完结标签词）、`status`（状态词）、`quality`（质量/弃用词）。
  - `DEFAULT_RULES`（L21–L114）：内置正则规则列表，每条含 `id / name / target / pattern / replacement / enabled / priority`。`target` 取值 `filename`（文件名规则）或 `chapter`（章节标题规则）。
  - `DEFAULTS_REVISION = 4`（L115）：默认规则集版本号，用于用户规则库升级迁移。
- **规则顺序**：规则不按字典序排列；`enabled_rules(target)`（L271–L275）按 `(priority, id)` 排序后返回；`apply()`（L277–L290）按该顺序逐条 `re.sub`。

### 1.2 规则校验（ReDoS / 合法性）

- **函数**：`check_pattern(pattern: str) -> tuple[bool, str]`（L118–L131）。
- **校验项**：空串拒绝；长度上限 300；`re.compile` 语法校验；嵌套量词、分支量词、`.*.*` 类贪婪叠加、字符集量词重复等高危形态拒绝。
- **用途**：规则保存（`upsert_rule` L291）与广告规则生成（`ad_gen.py`）保存前复用同一校验。

### 1.3 RuleStore（规则库服务）

- **类**：`RuleStore`（L133）。
- **持久化**：
  - 数据目录下 `rules.json`，JSON 结构 `{lexicon, rules, ad_keywords, defaults_revision}`。
  - `load()`（L144–L164）读盘；`save()`（L183–L195）写临时文件后原子 `replace`，避免写半截。
  - `_migrate_defaults()`（L165–L182）：按 `DEFAULTS_REVISION` 增量补齐缺失的默认规则/词典；**不回补用户主动删除的条目**。
- **词典 / 广告词管理**：
  - `all_tags()`（L207）、`add_tag(category, tag)`（L213）、`remove_tag(category, tag)`（L224）；
  - `add_ad_keyword(word)`（L233）、`remove_ad_keyword(word)`（L243）；
  - `classify(token)`（L251–L260）按词典归类；`chapter_title_patterns()`（L261–L270）取启用的章节标题正则。
- **规则 CRUD**：
  - `upsert_rule(rule)`（L291–L308）：先 `check_pattern` 校验，再新增或更新；`delete_rule(rule_id)`（L309–L316）。
  - `export(path)`（L317–L327）、`import_from(path)`（L328–L345）：后端提供导入导出；**主界面未接导入导出按钮**（见 §1.6）。
- **规则应用**：`apply(text, target="filename", max_len=20000)`（L277–L290）：按启用规则顺序逐条替换；文本超 `max_len` 截断保护，不进入规则替换。
- **变更回调**：`on_changed`（构造注入，L134）；`_notify()`（L196–L206）规则/词典/广告词变更后回调，由上层重新注入 `adlexicon` 并通知手机脚本同步；回调失败有兜底（见 `test_mobile_rule_prompt.py`）。

### 1.4 配置与数据库依赖

- **配置**：`rules.json` 文件路径来自 `config` 数据目录；不依赖数据库表存规则。
- **数据库**：规则本身不入库；规则应用结果体现在文件名/章节标题解析，元数据写回由 `library.py` 完成。

### 1.5 异常处理

- `rules.json` 缺失/损坏时 `load()` 回落到内置默认集；解析异常被捕获并记日志，不使主程序崩溃。
- 规则保存前正则非法即拒绝，不写入规则库。
- 写盘采用临时文件 + 原子替换；写盘异常向上抛出，由调用方事务/界面兜底。

### 1.6 与 UI 的接线现状

- 规则管理界面：`ui/pages.py` `RulesPage`（L7359 起），含词典增删、规则增删/启停/删除、正则测试实验室、广告词增删；规则对话框 `RuleDialog`、广告规则预览 `AdRulePreviewDialog`（同文件 L7571 起）。
- **后端 `export/import_from` 未接界面按钮**；优先级字段在界面上不提供拖拽/编辑，`priority` 由 `upsert_rule` 默认值与既有值决定。

### 1.7 测试证据（NCM1 自带）

- `tests/test_genre_rule.py`：括号题材标签剥离、未知括号/版本标签保留、收藏前缀与题材共存、默认规则长度上限。
- `tests/test_chapter_rules.py`：章节标题正则识别（中文数字/阿拉伯数字/编号/英文前缀等）、自定义章节正则生效、坏自定义正则被跳过。
- `tests/test_name_rule.py`、`tests/test_name_no_tags.py`、`tests/test_letter_rule.py`、`tests/test_mobile_rule_prompt.py`：文件名规则应用、版本标签不出现在文件名、规则变更回调与兜底。
- `tests/test_regex_edit.py`：规则编辑入库链路。

---

## 2. 广告词库注入（`adlexicon.py`）

- **文件**：`_tmp-ncm1-source-audit/source/novelcloud/modules/adlexicon.py`（L1–L61）。
- **职责**：持有运行期注入的额外广告词子串与额外正则，供 `adclean` / `completion_scan` 复用。
- **关键接口**：`set_extra_ad_keywords(words)`、`set_extra_ad_patterns(patterns)`、`hit_extra_ad(line)`；命中为子串匹配或正则匹配任一即命中。
- **输入/输出**：输入单行文本；输出布尔命中。
- **配置依赖**：注入来源是 `RuleStore.ad_keywords` 与用户正则；`RuleStore._notify` 触发重新注入。
- **副作用**：纯内存；持久化由 `rules.json` 负责。
- **测试证据**：`tests/test_ad_lexicon.py`（注入词/正则命中、与 `clean_summary`/`is_junk_line` 协同）。

---

## 3. 广告识别与清理（`adclean.py`）

### 3.1 规则族与作用域

- **文件**：`_tmp-ncm1-source-audit/source/novelcloud/modules/adclean.py`。
- **规则族（按作用域分组，行号见下）**：
  - 书头：`HEAD_AD`（L159）、`HEAD_LABEL`（L154）、`clean_head(head, max_lines=10)`（L419）；
  - 正文：`BODY_AD_STRONG`（L215）、`BODY_AUTHOR_MARKET`（L235）、`BODY_NAV`（L244）、`HOMOPHONE_AD`（L281）、`INLINE_AD`（L114）、`CODE_SPAN`（L133）、`LABEL_SPAN`（L150）；
  - 简介：`clean_summary(summary)`（L485）；
  - 共用：`AD_SENTENCE`（L16）、`AUTHOR_NOTE_LABEL`（L40）、`AUTHOR_NOTE`（L47，作话保留）、`SITE_META`（L59）、`PREFIX_PATTERNS`（前缀剥离）、`normalize_digits(text)`（L273，谐音/拆字数字归一）。
- **置信度与默认裁决**：`_RULE_CONFIDENCE`（L329）把规则分为 `high` / `low`；`DEFAULT_DROP_RULES = {"strong", "homophone", "signoff", "market"}`（L340）为默认删除族，其余默认保留待人工判定。

### 3.2 诊断（只读，不落库）

- **函数**：`diagnose_body(text, context_lines=1) -> list[dict]`（L343–L381）。
- **输出**：每条命中含 `line_no / rule / confidence / line / context`，供复核工作台定位片段；不做删除、不写库。

### 3.3 清理函数

- **`clean_body(text) -> tuple[str, int, int, list[str]]`**（L382–L418）：
  - 输出 `(清理后正文, 删除行数, 抠片段数, 被删原文列表)`；
  - 长句剧情行不整行删除，只抠句内广告片段（夹心广告片段级处理）；
  - 作话（`AUTHOR_NOTE`）默认保留。
- **`clean_head(head, max_lines=10)`**（L419–L484）：只剥开头广告行；遇长句正文即停手，不向下扩散。
- **`clean_summary(summary) -> tuple[str, bool]`**（L485 起）：按句判广告；夹心剥正文；不足 6 字退回；输出截断（400 字级）；返回是否判定为广告。

### 3.4 调用链与依赖

- 上游：`body_clean.py`（正文批量）、`intro_clean.py`（简介/书头重抽）、`completion_scan.py`（书尾垃圾行 `is_junk_line`，L126–L142，延迟导入避免成环）。
- 下游：无直接数据库写入；清理结果由编排层决定是否落库/回写。
- **配置/词典依赖**：复用 `adlexicon` 注入词与 `normalize_digits` 数字归一。

### 3.5 异常处理

- 单行/单规则匹配异常被隔离，不使整批清洗中断；规则不命中即保留原文。
- 编码不可读时由上层 `_read_text_anywhere` 兜底，不在本模块解码。

### 3.6 测试证据

- `tests/test_adclean.py`：书头广告识别、微信/微博块识别、只剥开头广告、长剧情行含广告词不删、句内网址片段剥离。
- `tests/test_ad_lexicon.py`：广告词/正则注入与 `clean_summary`/`is_junk_line` 协同。

---

## 4. 正文清理编排与护栏（`body_clean.py`）

### 4.1 服务与流程

- **文件**：`_tmp-ncm1-source-audit/source/novelcloud/modules/body_clean.py`。
- **类**：`BodyCleanService`（L32）。
- **关键方法**：
  - `run(progress=None, dry_run=True, limit=None)`（L226）：批量正文清洗编排，**默认 `dry_run`**。
  - `_iter_local_files(session)`（L38）：遍历本地当前文件；`_backup_dir()`（L70）：备份目录 `body_clean-<时间戳>`。
  - `_clean_one(entry, dry_run, backup_dir, …)`（L74–L209）：单文件清洗与护栏判定。
  - `review_preview(book_ids=None)`（L289）：只读对照预览，不写文件。
  - `apply_review(text, decisions) -> str`（L373）：按人工裁决（保留/删除/编辑）重建文本。
  - `clean_and_sync(book_id, …)`（L439）：单本闭环（取回 → 清洗 → 重传云端 → 替换归档 → 删旧云）。
  - `clean_and_sync_many(book_ids, …)`（L591）：批量隔离执行。

### 4.2 撤销保护 / 护栏（清理前处理）

- **备份**：清洗前把原文件复制到备份目录，记录备份大小与 SHA-256；备份校验失败即中止改写。
- **留存护栏**：清理后字数低于原文 60%、或原文不足 2000 字时中止；UTF-16 等不可稳定解码的文件跳过。
- **原子替换**：写临时文件 → 校验 → 原子替换正本；台账哈希/大小刷新失败则回滚正本。
- **幂等**：同身份同规则重复执行不产生多余版本（身份 = 来源路径 + 原始哈希 + 原始大小 + 规则版本口径，见 NCM2 侧对照）。

### 4.3 预览 → 确认 → 应用

- `review_preview` 产出只读对照（清理前/后、删除行数、片段数、状态）；
- 人工在复核界面逐项裁决（保留/删除/编辑）；`apply_review` 据裁决重建；
- 闭环写回经安全入口与审计留痕；失败保留现场、可回退备份。

### 4.4 副作用与数据库依赖

- **文件副作用**：本地正本替换（经备份 + 护栏 + 原子替换）；闭环流程含云端重传、归档替换、旧云删除。
- **数据库副作用**：`file_id` 不变；刷新哈希/大小（`_refresh_hash` L210）；清洗标记、版本留痕由编排层写库。
- **配置依赖**：本地资料目录、归档目录、挂载盘根路径；云端适配器在闭环流程注入。

### 4.5 异常与批量处理

- 单本失败隔离，不拖垮整批；`clean_and_sync_many` 逐本隔离；
- 备份失败、留存护栏未过、校验不一致即中止改写并保留原文件；
- 审计事件记录清洗动作、操作者与结果。

### 4.6 测试证据

- `tests/test_body_clean.py`：备份护栏、留存比例、原子替换、预览与裁决重建、隔离失败。

---

## 5. 简介重抽（`intro_clean.py`）

- **文件**：`_tmp-ncm1-source-audit/source/novelcloud/modules/intro_clean.py`。
- **类**：`IntroCleaner`（L40）。
- **关键方法**：
  - `candidates()`（L44）：识别待重抽候选；`_source(book_id)`（L56）：优先本地正文、回退归档 ZIP 取书头。
  - `re_extract(book_id)`（L75）：读书头 → `clean_head` → `summary_of` 重抽简介。
  - `_judge(old, new)`（L89）：四态判定 `empty / same / changed / still_ad`。
  - `preview(limit=None)`（L101）：只读预览；`apply_selected(book_ids, …)`（L117）：勾选回填；`clean_all(apply=False, …)`（L147）：全量，默认不落地。
- **输入/输出**：输入书目；输出候选清单与重抽简介；回填仅在勾选/确认后写 `books.summary`。
- **副作用**：预览不落库；回填写简介；已有简介默认不被空结果覆盖。
- **测试证据**：`tests/test_intro_clean.py`。

---

## 6. 命名清理（`naming.py` / `titleclean.py`）

### 6.1 文件名规范化（`naming.py`，生产链路已接线）

- **文件**：`_tmp-ncm1-source-audit/source/novelcloud/modules/naming.py`。
- **关键函数**：`sanitize`（非法字符/长度规整）、`authors_to_text`、`strip_version_tags`（剥离版本标签以得云端稳定名）、`build_name(title, author, version_tags, kind, ext, extra_suffix=…)`（规范文件名「书名 - 作者.ext」）、`versioned_name`（历史版本副本命名）。
- **调用链**：`identify.build_rename_plan`（`identify.py` L833）→ `naming.build_name`；导入管线 `pipeline.py` 入库命名。
- **与规则关系**：版本标签/题材词来自 `DEFAULT_LEXICON.version` 与 `DEFAULT_RULES`；文件名规则经 `RuleStore.apply(target="filename")` 先剥后再规范。
- **测试证据**：`tests/test_name_no_tags.py`、`tests/test_extra_hint.py`、`tests/test_extra_kind.py`。

### 6.2 书名清洗建议（`titleclean.py`，主程序未接线）

- **文件**：`_tmp-ncm1-source-audit/source/novelcloud/modules/titleclean.py`。
- **关键函数**：`clean_title(title) -> dict`，返回建议书名、改动说明、风险级别 `low / mid / high`；`KEEP_TAGS` / `TAG_WORDS` 保留词表。
- **接线现状**：主程序 `app/modules` 链路未 `import titleclean`；仅脚本入口 `scripts/title_clean_batch.py` 调用。属「源码存在、主链路未接入」。
- **测试证据**：无独立 `test_titleclean.py`；相关书名剥离口径由 `test_extra_identify.py`、`test_reidentify_title_tag.py` 部分覆盖。

---

## 7. 文内署名提取（`byline.py`，主程序未接线）

- **文件**：`_tmp-ncm1-source-audit/source/novelcloud/modules/byline.py`。
- **关键函数**：`extract_author_byline(text)`：识别「作者：」「著」「by」三种署名行模式；`_BAD_NAME` 排除明显非作者名。
- **接线现状**：主程序 `source/` 内除模块自身外无引用；仅 `tests/test_byline.py` 覆盖。属「源码存在、主链路未接入」。
- **测试证据**：`tests/test_byline.py`（作者冒号、著尾缀、行内 by、垃圾词不作作者名）。

---

## 8. 标签体系（`tagging.py`）

- **文件**：`_tmp-ncm1-source-audit/source/novelcloud/modules/tagging.py`。
- **结构**：
  - `TAXONOMY`：分组词体系（性向 / 世界观 / 题材 / 文风氛围 / 亲密戏份 / 感情关系 / 体位视角 / 同人二次元 / 结局向等多组）；
  - `ALIAS` / `PATTERNS`：标签别名归一与正则命中；
  - `extract_tags(head, original, summary=…)`：正文首段 + 文件名 + 简介抽取标签；
  - `summary_of(head, limit_summary=…)`：由书头生成简介候选；
  - `as_json / parse_json / normalize_manual / ending_ambiguous`：序列化、反序列化、人工标签归一、结局向存疑判定。
- **调用链**：`library.py` `apply_tags`（L2993 附近）与批量标签简介回填（L3146 附近）调用 `extract_tags` / `summary_of`；入库后或重整理阶段执行。
- **副作用**：写 `books.tags`（JSON）与空简介回填；手改简介不被空结果覆盖。
- **测试证据**：`tests/test_tagging.py`（正文标签行与括号、位置标签推断、全角/角括号识别）。

---

## 9. 广告规则生成（`ad_gen.py`）

- **文件**：`_tmp-ncm1-source-audit/source/novelcloud/modules/ad_gen.py`。
- **关键函数**：`generate_ad_rule(ad_text) -> dict`：变量通配化、要求至少 2 个中文锚点、在原文自测命中、`check_pattern` 语法校验；不满足锚点条件则退化为关键词候选。
- **调用链**：`RulesPage` 广告规则预览弹窗 `AdRulePreviewDialog` → 人工确认后存为正则规则或广告词。
- **副作用**：仅在人工确认后写入规则库；生成过程不落库。
- **测试证据**：`tests/test_ad_lexicon.py`（保留中文锚点且命中原文）。

---

## 10. 调用关系、副作用、批量与幂等（跨模块）

### 10.1 与元数据提取 / 完结识别 / 版本判断的关系

- **导入管线**（`pipeline.py`）：`parse_novel`（章节标题正则用 `chapter_title_patterns`）→ `identify`（文件名经 `rules.apply(target="filename")`）→ `build_name` 规范命名。
- **入库后/重整理**：`library.apply_tags` 与批量回填调用 `tagging.extract_tags` / `summary_of` 生成标签与简介候选。
- **完结识别**：`completion_scan.is_junk_line` 复用广告口径（`hit_extra_ad` + `adclean` 规则族 + `normalize_digits`）剥离书尾垃圾行后再判定完结；入库期 `identify`/`completion` 只做保守探测。
- **版本判断**：规则/词典不直接判版本；版本标签剥离走 `naming.strip_version_tags`，版本身份由归档/版本模块独立判定。

### 10.2 文件与数据库副作用清单

| 层级 | 文件副作用 | 数据库副作用 | 历史/留痕 |
| --- | --- | --- | --- |
| 规则引擎 | `rules.json` 落盘（原子替换） | 规则不入库 | 规则版本号 `defaults_revision` |
| 广告识别 | 纯内存诊断，不落盘 | 无 | 诊断结果供复核 |
| 正文清洗 | 备份目录留原文件；本地正本经护栏+原子替换；闭环含云端重传/归档替换/旧云删除 | 刷新哈希/大小、清洗标记、版本留痕 | 审计事件（动作/操作者/结果） |
| 简介重抽 | 无本地文件改动 | 回填 `books.summary`（勾选后） | 审计/复核记录 |
| 标签回填 | 无文件改动 | 写 `books.tags`、空简介回填 | 审计/复核记录 |

### 10.3 批量、异常与幂等

- **批量**：正文清洗 `clean_and_sync_many` 逐本隔离；简介重抽 `clean_all`；标签批量回填。
- **异常隔离**：单规则/单文件/单本失败隔离，不中断整批；护栏未过即中止改写并保留原件。
- **幂等**：同身份（路径 + 原始哈希 + 原始大小 + 规则版本）重复执行不产生多余版本；规则版本变化不得沿用旧预览直接执行。
- **撤销保护**：清洗前备份 + 大小/SHA 校验 + 留存比例护栏；复核裁决可回退；备份目录可回滚正本。

### 10.4 未发现 / 不适用项（按核查方向）

- **规则在线热更新生效回调**：存在 `on_changed` 通知，但联动手机脚本导出为既有兜底；NCM2 侧设备同步未迁入（独立专题）。
- **规则生效的服务端校验后台**：未发现独立规则编译/灰度服务；规则在应用时即时 `re.compile`。
- **夹心广告片段级整段保护**：已实现（长句不整行删、只抠片段），见 §3.3。

---

## 11. 遗留与未接线模块汇总

| 模块 | 源码存在 | 主链路接线 | 说明 |
| --- | --- | --- | --- |
| `byline.py` 文内署名提取 | 是 | 否（仅测试覆盖） | 主程序未 import；迁入前需先决定是否接入识别链路 |
| `titleclean.py` 书名建议 | 是 | 否（仅脚本入口） | 主程序未 import；风险分级建议未进界面 |
| `rules.export / import_from` | 是（后端） | 否（界面未接） | 规则库导入导出按钮缺失 |
| `ad_gen.py` 规则生成 | 是 | 是（经 RulesPage 预览弹窗） | 人工确认后入库 |

> 结论：NCM1 规则处理是「规则引擎 + 广告规则族 + 清洗编排护栏 + 标签/简介/命名建议 + 人工复核闭环」的成套体系；其中引擎、广告识别、正文/简介编排、标签、命名已接入主链路；署名提取、书名建议、规则导入导出为未接线或半接线状态。
