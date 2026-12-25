# NCM 2.0 剩余规则处理能力迁移范围确认报告（P1-B 后续首批）

> 任务编号：NCM2-P2-SCOPE（实施前范围核实，**不是编码授权**）
> 性质：本轮只做 NCM1/NCM2 两侧源码核查、既有迁移矩阵对照与下一批施工范围确认；**不修改业务源码、不修改测试代码、不修改数据库结构、不连接正式资料库/正式资料目录/真实云端，不启动 L2 本地写回或 L3 云端闭环**。
> NCM1 参考源码固定版本：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（脱敏快照目录 `_tmp-ncm1-source-audit/source/novelcloud/`，清单见 `_tmp-ncm1-source-audit/MANIFEST.sha256`）。
> NCM2 基线 HEAD：`43e21c39e642fd72a53f7d5ccc1a8583ce97c722`（与 `origin/main` 一致），源码 `_tmp-ncm2-stage2d/ncm2/src/ncm2/`。
> 已关闭批次：D8-1、D8-2、D8-3 C1、D8-5 R1、D8-4、NCM2-P1-B。本轮不重开已关闭批次，不重复编写总体规划。
> 定级口径：沿用 D8-4 六档——**S1** 已迁入·有证据 / **S2** 已实现·未充分验证 / **S3** 仅 UI·占位 / **S4** 尚未迁入 / **S5** 暂缓 / **S6** 明确不支持。页面/数据/接口存在不等于业务能力已迁入；规划文档、UI 占位、未验证功能不标完成。

---

## 0. 本轮方法与边界

1. 直接读取 NCM1 固定 SHA 快照源码，逐项确认功能的真实实现、入口、调用链、依赖与行为；不以函数名搜索结果代替调用链追踪。
2. 对照 NCM2 当前 HEAD 实际源码，区分已迁入、仅骨架、完全缺失；区分「生产调用链已接线」与「源码存在但未接主链路」。
3. 对照既有蓝图与迁移矩阵（《NCM2.0_第二阶段业务实施顺序》《NCM2.0_新旧功能映射表》《D8-4 全量迁移矩阵核对》《P1-B 规则数据迁移核对表》）确认既定优先顺序，不重新规划整个项目。
4. 评估候选功能之间的依赖、用户价值、安全风险与测试隔离条件；只选定**一个**首批实施范围。
5. 本轮未跑业务回归（纯范围核查）；测试基线数字以 P1-B 台账留证为准（定向 90 passed、全量 1375 passed / 2 skipped，2 skipped 为 Windows 专用用例）。

**本轮明确不做**：规则词库持久化与管理 UI、本地资料写回、云端操作、L2/L3 闭环、规则入库、正式资料清洗落盘、命名落盘生成、byline/titleclean 接线。

---

## 1. 总体结论（先给答案）

### 1.1 下一批唯一首批范围

**首批迁入：简介开头站点元信息前缀剥离（NCM1 `strip_meta_prefix` / `_PREFIX_PATTERNS`），补全到 P1-B 已上线的简介只读诊断链路。**

- 迁入对象：NCM1 `modules/adclean.py` 的 `_PREFIX_PATTERNS`（源码实际 **15 条**前缀正则，见 §2.1）与 `strip_meta_prefix(text, rounds=30)` 纯函数；在 `diagnose_summary` 首步对原始简介做前缀剥离，句级广告诊断与建议文本基于剥离后文本计算；`changed` 短路口径纳入「前缀是否被剥」这一状态，对齐 NCM1 `clean_summary`。
- 形态：**L1 只读诊断/建议层补全**，与 P1-B 同线；只产出诊断与建议，不回写书目、不删除正文、不落地清洗结果。
- 不并入本批：书尾垃圾行识别、命名规范生成、byline/titleclean 接线、词库持久化与管理、规则浏览页、正文/简介清洗落盘、人工裁决重建、简介重抽服务回填、标签分类词抽取（见 §5）。

### 1.2 为什么按现有蓝图先做它

1. **蓝图顺序一致**：《第二阶段业务实施顺序》批次 B「本地整理与元数据写回」之前，规则识别引擎的 L1 只读诊断能力先完善；本项是 P1-B 规则诊断链路的直接缺口，不触碰批次 B 之后的写回与 E4 清洗闭环。
2. **依赖已满足**：P1-B 已迁入规则族（`AD_SENTENCE`/`SITE_META`/`HOMOPHONE_AD`/`CODE_SPAN`/`INLINE_AD`/`_trim_ad_clause`/`SPLIT_RE`）、不可变诊断快照上下文（`adlexicon.build_context`）与诊断编排（`service.diagnose_text`）；前缀剥离是 `diagnose_summary` 内部纯函数，不新增 DB 表、文件读取或网络依赖。
3. **风险普通、隔离可测**：纯函数、只读建议，不触达正式库/正式资料/云端；正反样例可在 Linux offscreen 隔离夹具内覆盖。
4. **缺口直接影响现有诊断质量**：当前简介诊断对开头一串「分类 + 书名 + 作者 + 站点 VIP/收藏积分统计 + 本书简介标签」不剥前缀，站点元信息会混入建议文本，且 `changed` 短路漏掉「仅剥前缀即有差异」这一状态（P1-B 核对表 #1、实施报告 §40/§43/§161 已登记该裁剪）。
5. **对比其他候选**：书尾垃圾行判定与完结扫描耦合、NCM2 完结探测尚未开放书尾扫描入口，误杀口径需更多对照，排后续第二批；命名生成、简介重抽服务、词库持久化属写回/持久化链路，边界不允许本轮启动。

### 1.3 本批交付后用户能实际使用什么

在现有「规则诊断」预览页粘贴简介（或选择本地文件只读读取）时，简介诊断建议会先剥掉开头的站点元信息前缀（站点统计、书名/作者标签、平台 VIP/日期状态、收藏/积分计数、题材标签串等），再给出可保留的建议文本与是否有差异（`changed`）判断；建议口径与 NCM1 `clean_summary` 对齐。全程只读，不回写书目。

---

## 2. 六类核对项逐项核查

> 下表 NCM1 路径相对 `_tmp-ncm1-source-audit/source/novelcloud/`；NCM2 路径相对 `_tmp-ncm2-stage2d/ncm2/src/ncm2/`。

### 2.1 简介前缀站点元信息剥离 —— **S4（纯函数诊断缺口，首批迁入）**

| 维度 | 核查结论 |
| --- | --- |
| NCM1 实现 | `modules/adclean.py`：`_PREFIX_PATTERNS`（L70–L99，**15 条** `re.compile`：方括号标签、《书名》后接作者/括号、`作者：`、平台名+日期+完结状态、评分/字数/章节计数、日期后接晋江 VIP、晋江 VIP、本书名称/本书作者、总书评数等统计、本书简介/文案标签、题材方括号串、开头装饰符号）；`strip_meta_prefix(text, rounds=30)`（L102–L111）循环剥前缀直到无变化；`clean_summary`（L485–L553）首步 `prefix_stripped = strip_meta_prefix(original)`（L496），句级诊断基于剥离后文本（L497），短路 `if not dropped and not trimmed and prefix_stripped == original: return original, False`（L541）。 |
| NCM1 调用链 | `clean_summary` 被 `modules/intro_clean.py`（L108/L126/L154）在简介重抽预览/回填时复用；`intro_clean.py` 由 `app.py` L25 import、L80 装配为 `ctx.intro_clean`，`ui/pages.py` L1015 预览、L1078 勾选回填。**注意：简介重抽服务整体是带 DB 读 + 本地写回（`UPDATE books.summary`）的链路，本批只迁其中的前缀剥离纯函数，不迁重抽服务。** |
| NCM2 现状 | `rules/ad_diagnosis.py` `diagnose_summary`（L409–L525）：直接 `SPLIT_RE.split(stripped...)`（L440），**未迁入 `strip_meta_prefix` / `_PREFIX_PATTERNS`**；`changed` 短路（L515）为 `False if (not dropped and not trimmed) else body != stripped`，因无前缀剥离，`prefix_stripped == original` 恒成立，漏掉「仅剥前缀」差异。`rules/suggestion.py` L58、`rules/service.py` L117 复用该诊断，缺口沿链路一致。 |
| 缺口 | ① 15 条前缀正则与循环剥离函数未迁；② 简介诊断未先剥前缀；③ `changed` 短路缺前缀剥离状态；④ 无对应正反样例测试。 |
| 依赖 | P1-B 已迁诊断规则族、快照上下文、`_trim_ad_clause`；无新增 DB/文件/网络依赖。 |
| 风险 | 普通（纯函数只读建议）。 |
| 归属 | L1 规则诊断补全，首批。 |

> 口径备注：P1-B 既有报告/核对表两处写「17 条前缀正则」，与源码实际 15 条不符；本批以源码 `adclean.py` L70–L99 实际条数为准（实施时逐条对照，不自行增删合并）。

### 2.2 书尾垃圾行识别 —— **S4（耦合完结扫描，后续第二批）**

| 维度 | 核查结论 |
| --- | --- |
| NCM1 实现 | `modules/completion_scan.py`：`JUNK_STRONG`（L51）、`JUNK_WEAK`（L65）、`DECOR`（L66）、`COPY_LABEL`（L67）；`is_junk_line(line)`（L126–L141）：空行/纯装饰命中 → `JUNK_STRONG` → `hit_extra_ad` → 延迟导入 `adclean` 的 `HOMOPHONE_AD/CODE_SPAN/INLINE_AD/normalize_digits` → 末条 `len(value) <= 40 and JUNK_WEAK`；`strip_tail_junk(tail, max_lines=15)`（L144–L160）从文末向上剥垃圾行与 `COPY_LABEL` 标签块。`adclean.is_ad_line`（L174–L185）末尾叠加 `is_junk_line`。 |
| NCM1 调用链 | `completion_scan.py` 被 `ui/dialogs.py`（完结扫描弹窗）调用；书尾垃圾判定服务于完结状态识别与文末文案剥离。 |
| NCM2 现状 | `rules/ad_diagnosis.py` L8 模块注释明示「不迁入 `completion_scan.is_junk_line`（书尾垃圾剥离，属后续 L2）」；`library/ingest/completion.py` 仅保守结尾关键词三值与章节结构线索，未复用广告规则族剥书尾垃圾行。 |
| 缺口 | `is_junk_line` 判定族（强信号/弱信号/纯装饰/谐音群号/编号串/行内网址）与书尾诊断建议未迁；NCM2 完结探测入口尚未开放书尾扫描上下文。 |
| 依赖 | 已迁广告规则族与快照上下文可复用；但作用域需先明确「书尾诊断建议」与「完结判定」的边界，弱信号 `JUNK_WEAK` 误杀口径需对照样例。 |
| 风险 | 普通（诊断建议层），但误杀保护样例要求高于 §2.1。 |
| 归属 | 后续第二批；随完结识别/书尾诊断专题准入，不并入本批。 |

### 2.3 命名清理（文件命名规范与版本标签剥离） —— **S4（落盘/云端路径生成，后置）**

| 维度 | 核查结论 |
| --- | --- |
| NCM1 实现 | `modules/naming.py`：`sanitize`（非法字符/空白/长度截断）、`authors_to_text`（作者拆分取前三）、`strip_version_tags`（剥「（更N）/（完结）/（连载中）」纯版本标记，保留番外/精校版标签）、`build_name`（`书名 - 作者.扩展名` 规范名）、`versioned_name`（历史版本裸名+版本标签）。 |
| NCM1 调用链 | `modules/identify.py`（识别归一时生成文件名）、`modules/mobile_script.py`（手机端脚本命名）调用；属入库落盘/云端路径生成链路。 |
| NCM2 现状 | `library/ingest/metadata.py` L33 `_parse_filename` 仅拆分书名/作者；`library/ingest/normalize.py` 做标题/作者/平台归一候选线索；`rules/engine.py` L75 `apply` 已可对 filename 目标跑 7 条内建规则替换，但**未接规范文件名生成、未接版本标签剥离**；`suggestion.py` L47 仅把规则替换结果作为书名清洗候选建议。 |
| 缺口 | 规范文件名生成、作者文本规整、版本标签剥离、历史版本命名未迁；且落盘命名/云端路径写入属写回链路。 |
| 依赖 | 本地文件写入网关、元数据写回链路（批次 B）；规则持久化口径未定前，自定义 filename 规则也无法落地。 |
| 风险 | 重要（本地写回/路径生成），需授权 + 审计 + 回退保护。 |
| 归属 | 批次 B 本地整理/写回专题或后续命名专题，后置；本批不启动。 |

### 2.4 byline / titleclean（署名提取 / 书名清洗建议） —— **不适用（NCM1 自身未接线，迁入前须先决策）**

| 维度 | 核查结论 |
| --- | --- |
| NCM1 实现 | `modules/byline.py`：`extract_author_byline`（`作者：xxx` / `xxx 著` / `by xxx` 三模式，`_BAD_NAME` 排除章节名/广告位）；`modules/titleclean.py`：`clean_title` 书名标签尾巴清洗建议与 low/mid/high 风险分级。 |
| NCM1 调用链（取证） | 全仓检索 `byline`：除 `modules/byline.py` 自身外**无任何 import/调用点**；`titleclean`：`identify.py` 内为模块私有 `_clean_title`（L214/L353/L608/L611/L651/L789/L792），**未 import `titleclean`**；两者仅在 `tests/test_byline.py`、`tests/test_identify_by.py` 等脚本/测试层使用。即 NCM1 主链路本就未接线。 |
| NCM2 现状 | 无对应实现；`rules/__init__.py` L14、`rules/suggestion.py` L8 注释明示不接入这两个未接线遗留模块。 |
| 结论 | 沿用 P1-B 对照表 #21/#22「不适用」口径：**是否接线属产品决策**，不在规则识别引擎只读层擅自迁入；本批不选。 |

### 2.5 广告词库持久化与管理能力 —— **S4（持久化口径待拍板，后置）**

| 维度 | 核查结论 |
| --- | --- |
| NCM1 实现 | `modules/rules.py` `RuleStore`（L133–L346）：`load/save`（`rules.json` 临时文件原子 `replace`）、`_migrate_defaults`（按 `DEFAULTS_REVISION=4` 增量补默认、不回补用户删除）、lexicon 增删（`add_tag/remove_tag`）、广告词增删（`add_ad_keyword/remove_ad_keyword`）、规则 `upsert_rule/delete_rule`、`enabled_rules` 排序、`apply`、`check_pattern`（ReDoS/语法/长度）、`export/import_from`、`on_changed` 回调；`modules/adlexicon.py` 为模块级 `_EXTRA/_EXTRA_PATTERNS` 注入层（L12–L43）。 |
| NCM1 调用链 | `ui/pages.py` RulesPage 三分区 + 正则测试实验室；规则变更 `on_changed` 回调联动手机脚本重新生成。 |
| NCM2 现状 | `rules/adlexicon.py` 已迁纯函数上下文（`clean_extra_keywords/compile_extra_patterns/build_context/DiagnosisContext/hit_extra_ad`），无模块级可变状态；`rules/engine.py` L38 `check_pattern`、L75 `apply` 已迁。**无规则表/rules.json、无 lexicon/广告词增删、无规则 CRUD/启停/优先级/导入导出、无管理 UI**；额外词/正则仅经诊断上下文临时传入，不持久化。 |
| 缺口 | 规则持久化存储（本地 rules.json vs 入库全局）口径尚未拍板；编辑/启停/优先级/导入导出/变更回调/规则生成候选/ReDoS 实验室均未迁。 |
| 依赖 | 持久化口径决策、规则浏览先行（D8-5 R2 候选）；本批任务书明确不做词库持久化与管理 UI。 |
| 风险 | 重要（写库/写文件 + 规则生效面），后置。 |
| 归属 | L2/规则持久化专题，待口径拍板；本批不启动。 |

### 2.6 其他矩阵列明、尚未完成的规则处理功能

| 功能 | NCM1 依据 | NCM2 现状 | 档位 | 归属/后置理由 |
| --- | --- | --- | --- | --- |
| 正文片段级清洗（删行/抠片段计数/作话保留） | `adclean.py` `clean_body`（L382–L416）、`strip_ad_spans`、`match_body_rule` | 诊断纯函数 `diagnose_body/match_body_rule` 已迁；清洗落盘 `clean_body` 未迁，`library/ingest/clean.py` 仅排版骨架 | S2（诊断）/ S4（落盘清洗） | E4 清洗闭环，待闸门生产接入 + 07 完整身份；高风险后置 |
| 人工裁决重建（保留/删除/段内编辑） | `body_clean.py` `apply_review`（L373）按 1-based 行号 `drop/keep/edit` 重建 | `library/review_service.py` 勾选/结论/写回/快照脱敏骨架在；段内划选编辑、按行裁决重建未迁 | S2 / S4 | E4 配套，后置 |
| 简介重抽服务（候选/取源/四态/勾选回填） | `intro_clean.py` `IntroCleaner`（L40–L173） | 无服务；`diagnose_summary` 仅单文本诊断 | S4 | 带 DB 读 + 本地写回，批次 B 识别整理专题 |
| 标签分类词体系与正文抽取 | `modules/tagging.py` TAXONOMY/ALIAS/PATTERNS/`extract_tags` | `library/tags.py` 仅 JSON 结构解析/容错/去重/序列化/上限；整套 taxonomy 与抽取未迁 | S2 / S4 | 识别整理专题，后置 |
| 规则/词库只读浏览页 | `ui/pages.py` RulesPage；`rules.py` RuleStore | 仅 `ui/pages/rules_diagnosis_page.py` 诊断预览；无规则词库浏览页 | S3 / S4 | D8-5 R2 候选（纯常量只读视图，独立 UI 批次）；规则主体待 2.5 口径 |
| 广告规则生成候选 / ReDoS 实验室 | `modules/ad_gen.py`；`rules.check_pattern` | 无规则生成；`check_pattern` 校验纯函数已迁 | S4 | 依赖规则持久化口径，后置 |
| 规则变更回调 / 设备脚本联动 | `rules.py` `on_changed`/`_notify` | 无；设备同步属独立专题 | S4 | 后置 |

---

## 3. 候选评估与排序

评估维度：蓝图既定顺序、依赖成熟度、用户价值、安全风险、测试隔离成本、是否触碰本轮边界。

| 候选 | 依赖满足度 | 用户价值 | 风险 | 隔离测试 | 边界符合性 | 排序 |
| --- | --- | --- | --- | --- | --- | --- |
| **简介前缀站点元信息剥离（§2.1）** | 高（P1-B 诊断上下文/规则族已备） | 直接补齐现有简介诊断预览质量 | 普通 | 易（纯文本正反样例） | 只读诊断，不触写回/持久化/云端 | **首批** |
| 书尾垃圾行识别（§2.2） | 中（作用域/误杀口径待对照） | 中（完结扫描配套） | 普通 | 中（弱信号误杀样例） | 只读诊断可行 | 第二批 |
| 命名规范生成（§2.3） | 低（依赖写回链路/持久化口径） | 中 | 重要 | 中 | 触本地写回，本轮边界不允许 | 后置 |
| 词库持久化与管理（§2.5） | 低（存储口径待拍板） | 中（长期可扩充性） | 重要 | 中 | 本轮明确不做 | 后置 |
| 清洗闭环/裁决重建/重抽回填（§2.6） | 低（闸门 + 07 身份 + 写回授权） | 高但属闭环 | 高风险 | 重 | L2/L3，边界不允许 | E4/批次 B 后置 |
| byline/titleclean 接线（§2.4） | 决策未定 | 低（NCM1 自身未接线） | 普通 | — | 须先产品决策 | 不适用 |

---

## 4. 首批施工范围（待 ChatGPT 复核 + 项目负责人授权后实施，本轮不落地）

### 4.1 迁入内容

1. **前缀正则与剥离函数**：逐字对齐 NCM1 `adclean.py` L70–L99 的 15 条 `_PREFIX_PATTERNS` 与 L102–L111 `strip_meta_prefix(text, rounds=30)`（去 `\r`、去 BOM、循环剥前缀直到无变化、rounds 上限口径一致）；归入 `rules` 包纯函数层（`ad_diagnosis.py` 或与规则常量配套的新模块，实施时定），不访问 DB/文件/网络/Qt。
2. **简介诊断首步剥前缀**：`diagnose_summary` 先对 `original` 做 `strip_meta_prefix` 得 `prefix_stripped`，后续句级拆分、广告句判定、夹心剥离、建议文本均基于剥离后文本；保留 NCM1 不足 6 字退回、孤立编号括号/空括号/孤冒号残留清理、400 字截断等既有口径。
3. **`changed` 短路对齐**：恢复 NCM1 `clean_summary` 短路——既无整句删除（`dropped`）、也无片段裁剪（`trimmed`）、且 `prefix_stripped == original` 时判未改动；有删除/裁剪或前缀被剥时，按 NCM1 口径比较差异。
4. **摘要口径复核**：前缀剥离正则属诊断规则族；实施时按 P1-B 既定摘要口径评估是否纳入 `compute_rule_digest`（保证规则集可复现留痕），不通过手改 `RULE_SET_VERSION` 掩盖摘要不完整。

### 4.2 明确的只读边界

- 只产出诊断与建议（`suspected_ad` / `ad_sentences` / `cleaned_suggestion` / `changed`），**不回写书目、不自动删除正文/简介、不落地清洗结果**。
- 不新增数据库表、不写 `rules.json`、不实现规则持久化编辑；额外广告词/正则仍经诊断快照上下文传入，不产生跨调用共享可变状态。
- 不接资料库选书读正本的新链路（既有 P1-B 边界，见实施报告 §163）；本批仍走粘贴文本 + 文件选择只读读取。

### 4.3 交付后可使用的能力

规则诊断预览对简介开头的站点元信息前缀给出剥离后的建议文本；`changed` 能识别「仅剥前缀即有差异」的情形；正反样例证明正常书名、剧情正文开头、短标题、装饰符号不被误剥。

---

## 5. 明确不属于本批（不擅自扩大范围）

1. 书尾垃圾行识别（`is_junk_line` / `strip_tail_junk`）与完结扫描书尾剥离。
2. 命名规范生成、版本标签剥离、作者文本规整的落盘/云端路径生成。
3. byline 署名提取、titleclean 书名清洗建议的接线（须先决策是否进主链路）。
4. 广告词库持久化（rules.json / 入库表）、规则 CRUD/启停/优先级/导入导出、管理 UI、规则变更回调/手机脚本联动、广告规则生成候选与 ReDoS 实验室。
5. 正文/简介清洗落盘、文件覆盖/删除/重命名、本地正本备份与回滚落地、人工裁决重建界面。
6. 简介重抽服务（候选/取源/四态/勾选回填）与入库后简介批量回填。
7. 标签分类词体系与正文标签抽取；查重分组对照；分级打星扫描。
8. 规则词库只读浏览页（D8-5 R2 独立 UI 候选）。
9. 任何云端取回/上传/对账/删除/覆盖/MOVE；缤纷 S3 继续暂停；不连正式库/正式资料目录/真实云盘。

---

## 6. 依赖、测试与安全边界

### 6.1 依赖

- 前置已就绪：P1-B 内建规则/词典常量、`engine` 匹配/校验、`adlexicon` 不可变快照上下文、`ad_diagnosis` 诊断规则族、`suggestion`/`service` 编排、诊断预览 UI。
- 本批**不新增**存储依赖、服务依赖或云端依赖；前缀剥离函数为纯函数，可被 `diagnose_summary` 直接调用。

### 6.2 测试隔离条件

- 环境：vm Linux，`QT_QPA_PLATFORM=offscreen`，临时隔离目录/夹具；不连正式库、正式资料目录或真实云盘。
- 建议用例（实施时落到 `tests/test_ncm2_p1b_ad_diagnosis.py` 或新增配套测试）：
  - 正向：站点统计句、书名/作者标签、平台 VIP/日期状态、收藏/积分计数、题材方括号串开头被剥，建议文本不含该前缀；
  - 反向误判保护：正常书名、剧情正文开头、短章节标题、纯装饰符号不被误剥；
  - 状态对照：无广告、仅剥前缀、广告删除、夹心清理、短简介（<6 字）、空简介分别与 NCM1 `clean_summary` 预期一致；
  - 上下文隔离：传入额外词/正则时，前缀剥离与后续句级诊断共用同一份快照，并发诊断互不污染；重复诊断结果稳定。
- 回归：P1-B 定向六个测试文件保持全绿；全量 pytest 回归保持通过；Linux 结果不替代 Windows 实测，Windows/NTFS 相关行为继续标「待实测」。

### 6.3 安全边界

- 只读诊断：不触发写库、写文件、删除、覆盖、云端请求；诊断预览页不绑定可触发副作用的 handler。
- 隐私：额外词/正则明文不写入结果/日志/普通审计记录；展示层脱敏沿用既有 `PresentationController`。
- 闸门：本批不接通生产可信上下文、不解除 fail-closed；任何受保护副作用维持既有阻断口径。

### 6.4 完成标准（验收）

1. 15 条前缀正则与 `strip_meta_prefix` 循环剥离/rounds 口径与 NCM1 `adclean.py` 逐字一致；
2. 相同简介输入下，`diagnose_summary` 的建议文本与 `changed` 与 NCM1 `clean_summary` 口径一致（含仅剥前缀、夹心、短简介、空简介）；
3. 正反样例测试通过，不把正常书名/剧情/短标题/装饰符号误判为前缀元信息；
4. 定向测试与全量回归保持全绿，测试环境如实标注 Linux offscreen；
5. 不产生写库/写文件/云端副作用；规则摘要口径可复现，额外词/正则隔离不回归；
6. 报告/台账如实记录迁入条目、源码定位、测试结果与未销账边界，未实现项不标完成。

---

## 7. 证据索引

### 7.1 NCM1 固定 SHA `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/eaa3665830a91b8944e3c68ff9f96152f7ec4eb4/_tmp-ncm1-source-audit/source/novelcloud/modules/`

| 模块 | 文件 | 关键定位 |
| --- | --- | --- |
| 简介前缀剥离/广告规则族 | `adclean.py` | `_PREFIX_PATTERNS` L70–L99；`strip_meta_prefix` L102–L111；`is_ad_line` L174–L185；`clean_summary` L485–L553（前缀剥离 L496、短路 L541） |
| 书尾垃圾行 | `completion_scan.py` | `JUNK_STRONG` L51；`JUNK_WEAK` L65；`DECOR` L66；`COPY_LABEL` L67；`is_junk_line` L126–L141；`strip_tail_junk` L144–L160 |
| 规则引擎/词库持久化 | `rules.py` | `DEFAULT_LEXICON` L12–L19；`DEFAULT_RULES` L21–L114；`check_pattern` L118–L131；`RuleStore` L133–L346 |
| 广告词注入层 | `adlexicon.py` | 模块级 `_EXTRA/_EXTRA_PATTERNS` L12–L43；`hit_extra_ad` L50–L61 |
| 命名规范 | `naming.py` | `sanitize` L22–L30；`authors_to_text` L33–L35；`strip_version_tags` L38–L54；`build_name` L57–L80；`versioned_name` L83–L103 |
| 署名提取（未接线） | `byline.py` | `extract_author_byline` 全文 |
| 书名建议（未接线） | `titleclean.py` | `clean_title` 全文 |
| 简介重抽服务 | `intro_clean.py` | `IntroCleaner` L40–L173；装配 `app.py` L25/L80；回填 `ui/pages.py` L1078 |
| 正文清洗/裁决 | `body_clean.py` | `BodyCleanService` L32；`apply_review` L373 |
| 标签体系 | `tagging.py` | TAXONOMY/ALIAS/PATTERNS/`extract_tags` |

### 7.2 NCM2 基线 HEAD `43e21c39e642fd72a53f7d5ccc1a8583ce97c722`

| 模块 | 文件 | 现状定位 |
| --- | --- | --- |
| 规则/词典/摘要 | `rules/constants.py` | `DEFAULT_RULES` 7 条；`DEFAULT_LEXICON` 三类；`compute_rule_digest` 含额外词/正则快照 |
| 规则引擎/校验 | `rules/engine.py` | `check_pattern` L38；`enabled_rules` L57；`apply` L75；`classify` L103；`is_chapter_line` L119 |
| 诊断纯函数 | `rules/ad_diagnosis.py` | `diagnose_body` L275；`diagnose_head` L330；`diagnose_summary` L409–L525（无前缀剥离，缺口在 L440/L515） |
| 上下文隔离 | `rules/adlexicon.py` | `DiagnosisContext`/`build_context`/`hit_extra_ad` |
| 候选建议 | `rules/suggestion.py` | 简介诊断复用 L58；书名规则候选 L47 |
| 诊断编排 | `rules/service.py` | `diagnose_text` L88；快照 L105；简介诊断 L117 |
| 入库清洗骨架 | `library/ingest/clean.py` | `clean_body`/`clean_summary` 排版骨架 |
| 完结探测 | `library/ingest/completion.py` | 保守结尾关键词三值，未复用广告规则族 |
| 命名/归一候选 | `library/ingest/metadata.py` L33；`library/ingest/normalize.py` | 拆分/归一候选线索，无规范命名生成 |
| 诊断预览页 | `ui/pages/rules_diagnosis_page.py` | 文本/文件只读诊断预览，无词库浏览/编辑 |

### 7.3 既有矩阵与 P1-B 留证

- 《NCM2.0_第二阶段业务实施顺序》批次 B（本地整理与元数据写回）、E4（凭据与清洗闭环）。
- 《NCM2.0_新旧功能映射表》P12（规则与词库）、A07（body_review 精洗复核）、A09（intro_preview 重刷简介预览）。
- 《D8-4 全量迁移矩阵核对》§2.4 规则词库与清洗、§4 候选排序。
- 《NCM2第一阶段B规则数据迁移核对表》#1 简介前缀剥离、#3 书尾垃圾行、#6 规则持久化、#7 自定义章节标题正则。
- 《NCM2第一阶段B规则识别引擎实施报告》§40/§41/§43/§161/§162（P1-B 裁剪遗留登记）。

---

## 8. 未销账事项与状态

- **挂账①生产授权绑定未接通**：生产形态继续 fail-closed；本批不接通、不销账。云端写、删除及其他受保护副作用在闸门独立验收前不获得开发/执行许可。
- **Windows 尚未运行**：现有隔离证据均为 Linux offscreen；本批涉及的纯函数无 NTFS 路径依赖，但后续落盘/命名相关能力验收时仍须标注「Linux 已验证 / Windows 待实测」。
- **规则持久化口径未定**：本地 `rules.json` vs 入库全局、规则变更与手机脚本联动归属，留待 L2 专题决策，本批不代决。
- **本轮未修改业务源码、测试与既有交付证据**；未连正式库/正式资料/真实云盘；未启动 L2/L3 或其他实现批次；未将 NCM 2.0 标记为整体完成。
- 状态：本范围确认报告待 ChatGPT 独立复核及项目负责人授权；**本轮不实施任何功能，不宣布 P1-B 或 NCM 2.0 整体通过。**

---

## 9. 提交记录与固定 SHA 留证

### 9.1 基线与提交链

| 项 | 值 |
| --- | --- |
| 上游基线（P1-B 最终 HEAD） | `43e21c39e642fd72a53f7d5ccc1a8583ce97c722` |
| 本批首笔（报告正文固定版） | `bbd58e5ac9c57d2eb47c21a51547f895690be8fb` |
| 首笔父提交 | `43e21c39e642fd72a53f7d5ccc1a8583ce97c722` |
| 收口笔 | 本报告自指小节回填笔（见 §9.3），其 blob 为自指对象，不录入指纹表 |
| NCM1 参考固定 SHA | `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4` |

### 9.2 固定 SHA 页面与 Raw 链接（首笔 `bbd58e5`）

- 页面：https://github.com/loriYu/AO3Reader/blob/bbd58e5ac9c57d2eb47c21a51547f895690be8fb/_tmp-ncm2-stage2d/ncm2/docs/roadmap-p2-scope_%E5%89%A9%E4%BD%99%E8%A7%84%E5%88%99%E5%A4%84%E7%90%86%E8%83%BD%E5%8A%9B%E8%BF%81%E7%A7%BB%E8%8C%83%E5%9B%B4%E7%A1%AE%E8%AE%A4%E6%8A%A5%E5%91%8A.md
- Raw：https://raw.githubusercontent.com/loriYu/AO3Reader/bbd58e5ac9c57d2eb47c21a51547f895690be8fb/_tmp-ncm2-stage2d/ncm2/docs/roadmap-p2-scope_%E5%89%A9%E4%BD%99%E8%A7%84%E5%88%99%E5%A4%84%E7%90%86%E8%83%BD%E5%8A%9B%E8%BF%81%E7%A7%BB%E8%8C%83%E5%9B%B4%E7%A1%AE%E8%AE%A4%E6%8A%A5%E5%91%8A.md

### 9.3 指纹与 Raw 逐字节比对

| 文件 | 固定 SHA | blob SHA1 | 字节 | SHA-256 | Raw 核验 |
| --- | --- | --- | --- | --- | --- |
| `roadmap-p2-scope_剩余规则处理能力迁移范围确认报告.md`（固定版） | `bbd58e5…0be8fb` | `b026809150c1167822c05b14f6d03363de4a9944` | 27876 | `e11672e8f2f2296d5eb5ae506d3d80ffbfb36c9b9181032a0accd97552e1dada` | HTTP 200；Content-Length = 下载字节 = 本地 git blob 字节；SHA-256 一致；逐字节相同（PASS） |

> 自指口径：收口笔在本小节回填提交链/链接/指纹后，其 blob 哈希会随正文变化；按既有惯例，指纹表只记录首笔固定版（`bbd58e5`），收口笔自身 blob 不列入上表。
> 本轮未跑业务回归（纯范围核查）；P1-B 既有测试基线（定向 90 passed、全量 1375 passed / 2 skipped）以 P1-B 台账留证为准，未被本轮改动影响。
