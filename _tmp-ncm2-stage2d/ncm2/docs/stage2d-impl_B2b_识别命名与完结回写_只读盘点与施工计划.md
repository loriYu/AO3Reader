# B2-b 识别命名迁移 + 三作用域受控回写 + 完结扫描回写 · 只读盘点与施工计划

> 施工基线（代码/台账）：NCM2 `4548aa690194c01137935c819ab7c87d1f502c74`（= `origin/main`，开工前工作区干净，仅既有未跟踪 `dev/`、`logs/`、`__pycache__`）。
> NCM1 对照固定基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207，快照 `_tmp-ncm1-source-audit/source/novelcloud/`）。
> 状态：本文件为**只读盘点 + 施工计划**，本轮未改源码、未提交代码、未构建、未连正式库/正式资料/云端；缤纷 S3 继续暂停。来源读取放宽批次继续暂停，四项安全问题保留未解决。
> 边界：不返工 B2-a（任务中心动作闭环）与 R1 已通过的多选基础；不重做其他已通过批次。

## 一、盘点方法

逐文件通读 NCM1 真实源码，与 NCM2 现有模块逐一对账；先复用已有等价能力，缺失部分才列入迁移。行为基准以 NCM1 固定 SHA 源码为准，不以 README / 搜索摘要为准；规则不确定时保守落未知，不臆造。

## 二、NCM1 模块 → NCM2 现状对照矩阵

| # | NCM1 模块（固定 SHA） | 职责 | NCM2 现状 | 缺口结论 |
|---|---|---|---|---|
| 1 | `modules/byline.py` `extract_author_byline` | 文内署名提取：开头「作者：」→ 行尾「xxx 著」→ 中文后 `by xxx`，坏名过滤，抓不到返回空串不猜 | `library/ingest/metadata.py` 仅文件名拆分 + 正文首行标题候选；无文内作者正则 | **缺失**，待迁入 |
| 2 | `modules/titleclean.py` `clean_title` | 脏书名清洗：去 `未识别_` 前缀、去书名号、去 `by 作者` 残留、剥结尾/中间标签括号；风险 low/mid/high；清空保持原样 | 无等价标题清洗建议函数 | **缺失**，待迁入 |
| 3 | `modules/naming.py` `sanitize/authors_to_text/strip_version_tags/build_name/versioned_name` | 文件名规范化：非法字符、作者串合并、去纯版本标记、规范命名、历史版本落盘名 | `ingest/normalize.py` 只有展示/匹配归一，无落盘命名与版本标记剥离 | **缺失**，待迁入 |
| 4 | `modules/identify.py` `Identity/parse_filename/identify/extra_hint/pure_extra/validate_name_rule/preview_name_rule` | 文件名识别主体：多类型括号剥离、作者标记、by 切分、更号/卷册/版本/状态/番外线索、本包命名规则（clean/capture）、候选与置信度、状态冲突 | `ingest/metadata.py` 仅基础「《书名》/ 分隔符」拆分；无括号标签分类、作者标记分支、更号/卷册/番外线索、本包正则规则 | **主体缺失**，本批核心工作量 |
| 5 | `modules/intro_clean.py` `IntroCleaner` | 简介重抽：回文件头重新抽简介、剥书头广告、旧/新对照与可否覆盖判定、勾选应用 / 全量清洗 | `library/clean_service.py`、`ad_clean_service.py` 是广告/正文清洗；无简介重抽与旧-新对照 | **缺失**，待迁入 |
| 6 | `modules/mojibake.py` `decode_mojibake/looks_mojibake/decode_inline/fix_path` | CP437→GBK 乱码回逆修复、乱码识别、文件名修复 | `ingest/encoding.py` `decode_bytes` 只做 UTF-8/GBK/UTF-16 编码探测解码，无乱码回逆 | **缺失**，待迁入 |
| 7 | `modules/parsers/` `ParseResult`（meta_title/meta_author/meta_summary/first/last_chapter/chapter_count/chars/has_extra/ok）及 txt/epub/pdf_mobi 解析 | 统一解析结果结构，供 identify 取内部元数据与章节线索 | 无统一 `ParseResult`；`ingest/completion.py` 出章节线索，`metadata.py` 出标题/作者，字段未统一 | **被 identify 依赖，需先定等价输入结构** |
| 8 | `modules/reasons.py` 九类原因归类 | 分号切分、单条归类、多类去重、汇总、简写、扫尾档位、按类删原因 | `library/reasons.py` 已对齐：`split_reasons/category_of/categories_of/summarize/short_note/scan_kind` + 结构化标记映射 | **基本对齐**；仅缺 `drop_category`（按类整条删原因） |
| 9 | `modules/completion_scan.py` 结尾信号三值/档位 | 收束语/作者收尾语/末章标题三类信号，剥站点脏尾巴，出完结/疑似/残缺/截断线索 | `ingest/completion.py` `detect_completion/analyze_chapters`、`ingest/completion_signals.py` `classify`、`library/completion_scan_service.py` 只读扫描已迁入 | **识别逻辑已对齐**；缺批量受控回写与「送入待整理」 |
| 10 | `modules/rules.py` `RuleStore.apply/classify/check_pattern` | 规则替换、括号词分类、正则 ReDoS 校验 | `rules/engine.py` `apply/classify/check_pattern` 已有，签名与口径对齐 | **复用，不重复造** |
| 11 | `core/util.py` `cn_to_int/text_units` | 中文/全角数字 → 整数（含 十/百/千/万）；字数统计 | `ingest/completion.py` 本地 `_cn_to_int` 仅 1–99；无百/千/万与字数统计 | **部分缺失**，需补完整 `cn_to_int` 与字数统计 |
| 12 | 繁简归一 `to_simplified`（`zhconv`） | 繁体转简体用于比较；库未装时退化为原文 | NCM2 当前无繁简归一；环境未装 `zhconv` | 与 NCM1 一致做**可选降级**：导入可选，缺失退化为原文比较，不强制新增依赖 |

## 三、已有受控写回通道（直接复用，不另建绕过闸门的路径）

- `library/writer.py`：`preview_batch`（只读差异 + 乐观并发快照）、`apply_batch`（强制 `scope` 白名单：已确认预览为 CHANGE_OK 的条目 + 快照，逐条经统一执行入口签发许可）、`undo`（核验 after 一致后恢复 before 快照）。
- `library/pending_service.py`：`confirm_books` / `confirm_completion` / `resolve_candidate`，审计前置 `begin_intent → mark_started → complete_intent`；审计未装配、意图/STARTED 未持久化时 fail-closed，写库前阻断。
- `library/validation.py`：字段白名单与 `validate_field`（title/author/completion/tags/summary/rating）。
- 安全门禁：`core/path_guard.py`、`security/entry_point.py` `ProtectedOperationEntry`、授权绑定、fail-closed、试用根身份绑定——本批所有写回复用，不解除、不旁路。

## 四、迁移切片（按依赖关系，合并相关功能，不拆零碎小批）

### B2-b/1 纯识别 · 清洗 · 命名引擎（服务层，无 Qt / 无库访问）
- 迁入：`byline`、`titleclean`、`naming`、完整 `cn_to_int` 与字数统计；`mojibake` 乱码回逆（复用现有 `encoding.decode_bytes` 编码探测）。
- 迁入 `identify` 文件名解析：括号标签分类（复用 `rules.classify`）、作者标记/by/分隔切分、更号/卷册/版本/状态/番外线索、本包命名规则 clean/capture 校验与预览；产出只读 `Identity` 等价结构（title/author/version_tags/status_tags/volume/confidence/needs_confirm/reasons/candidates）。
- 输入层：定义等价于 NCM1 `ParseResult` 的只读值对象（内部元数据 + 章节线索 + 字数/章数），由现有 ingest 解析结果适配；不重写 epub/pdf 解析（格式不支持项维持 unsupported）。
- 边界：纯函数，不写库、不改名、不碰文件系统；相同输入确定性结果。

### B2-b/2 识别建议只读服务 + 三作用域受控写回
- 服务层：对**选中 / 全部符合条件 / 单资料包**三个范围，逐本产出只读建议（书名/作者/简介/完结/标签）与修改前后差异；先展示，不落库。
- 写回：用户勾选确认后，复用 `writer.preview_batch → apply_batch → undo`；`scope` 白名单与乐观并发快照沿用既有闸门；单包范围限定包内成员，不外溢。
- 简介重抽（intro_clean）作为建议来源之一：旧/新对照 + 可否覆盖判定（changed/same/empty/still_ad），不符合条件自动跳过。

### B2-b/3 完结扫描批量回写 + 原因细分接线
- 在既有只读 `CompletionScanService` 之上补受控批量回写：勾选确认后经 `pending_service` 链路更新完结状态；可「送入待整理」（置 `needs_confirm`）；保留原始扫描结果、逐本成功/失败/跳过结果与失败原因。
- 补 `reasons.drop_category` 接线；复核九类枚举与 NCM2 结构化标记映射，不改变既有状态语义，不丢失旧原因。

### B2-b/4 三作用域 UI + 重启重读与失败回退
- 页面：选中/全部/单包选择；识别前后差异对照；勾选应用、撤销；任务/逐本结果与失败原因展示。
- 真实持久化、重启重读、失败回退（快照过期、资料缺失、授权拒绝）测试；不出现空页面 / 假按钮。

## 五、测试要求（交付前必须满足）

- 纯引擎：以 NCM1 固定 SHA 样本为对照，覆盖 byline/titleclean/naming/identify 典型文件名、作者标记、by 残留、更号、卷册、番外、状态冲突、乱码回逆；繁简可选降级路径。
- 三作用域：选中 / 全部 / 单包边界；未勾选不写；预览差异不落库；应用后重读一致；撤销恢复 before；`scope` 白名单缺失/快照过期/资料缺失均拒绝且不产生写入。
- 完结回写：批量逐本成功/失败/跳过保留；送入待整理置位；原始扫描结果不被覆盖；审计 fail-closed（审计缺失/意图未持久化阻断）。
- 回归：B2-a 取消/重试/审计 fail-closed/清理/attempts；B2-b 多选与批量写回链路；既有全量套件不回退。
- 如实记录全量结果；既有 flake `test_scheduler.py::test_concurrent_limit_one` 单独标注复现情况，不记为稳定通过。

## 六、禁止事项 / 安全边界

- 不访问、不修改 NCM1 正式数据库、正式资料目录；不执行正式云端操作；缤纷 S3 继续暂停。
- 不解除生产授权挂账①、PolicyGate、ProtectedOperationEntry、审计、fail-closed、试用根身份绑定。
- 不删除或覆盖现有试用数据；不把识别建议自动改写进旧资料；所有实际写入必须经既有 writer/准入/审计链路。
- 不改动已通过批次；来源读取放宽批次保持暂停，其四项安全问题不得在本批顺带放开。
- Windows 真实打包版实机端到端验收不在本 Linux offscreen 环境替代；交付时如实标注「Linux 已验证 / Windows 待实测」。

## 七、未决与依赖

- `ParseResult` 等价输入结构与现有 ingest 字段的适配映射，在 B2-b/1 落地时定稿；epub/pdf/mobi 解析维持 unsupported，不扩大范围。
- 单包范围的包内成员界定与既有归档只读探测对齐；归档包内条目无可核验凭据时维持跳过并记差异。
- 本批不启动下一项功能；待 B2-b 切片完成并通过独立复核后，再按迁移矩阵继续 NCM1 剩余功能。
