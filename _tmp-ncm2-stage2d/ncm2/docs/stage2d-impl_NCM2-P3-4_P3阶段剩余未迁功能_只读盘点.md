# NCM2-P3-4 P3 阶段剩余未迁功能只读盘点（stage2d）

> 阶段：NCM2 迁移盘点 · P3-4（P3-3 R1–R4 整体关闭后，P3 阶段剩余 N1 功能盘点）。
> 性质：**本轮只做固定 SHA 只读盘点，不改源码、不改测试、不启动施工、不连接正式库 / 正式资料目录 / 云端。**
> 依据：以《NCM2.0_第二阶段业务实施顺序.md》《NCM2.0_第二阶段专题覆盖矩阵.md》《NCM2.0_第二阶段核对证据索引.md》及 D8-4《全量迁移矩阵核对·缺口与下一批规划》为唯一顺序与归属依据；对照 N1 固定快照源码逐模块取证。纯函数存在 ≠ 服务接通 ≠ UI 可用 ≠ 受控写回已验证，四态分开判定。已通过独立复核的功能不重做。

## 一、基线与环境（本轮实测）

| 项 | 值 | 证据 |
| --- | --- | --- |
| NCM2 主线 HEAD | `d5312b42e303a5c36baa5bd2e961c6600bbab0e1`（P3-3-R4 Raw 指纹核验记录） | `git rev-parse HEAD`，与 `git ls-remote origin main` 一致 |
| 远端 | `https://github.com/loriYu/AO3Reader.git`，分支 `main` | `git remote -v` |
| NCM1 固定对照 SHA | `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207） | 本地快照 `_tmp-ncm1-source-audit/source/novelcloud/` |
| 最近关闭批次 | P3-3-R4 功能提交 `3f80f29` / Raw 记录 `d5312b4`；全量基线 **2118 passed / 2 skipped / 0 failed** | 既有 R4 台账留证 |
| 执行环境 | vm Linux，Python 3.12.11 / pytest 9.2.0 / PySide6 6.12.1 / SQLAlchemy 2.1.9，`QT_QPA_PLATFORM=offscreen` | 本轮实测；无 Windows 实机，offscreen 结果不冒充 Windows 验收 |
| 工作区状态 | 除 `__pycache__/`、`dev/`、`logs/` 外无未跟踪业务改动 | `git status --short` |

### 1.1 本轮测试口径

本轮为纯只读盘点，**未改业务源码与测试**；但按只读回归口径执行了既有测试套件：定向 76 passed（10.10s）、全量 2118 passed / 2 skipped / 0 failed（380.86s，与 R4 全量留证基线一致；既有 `test_scheduler.py::test_concurrent_limit_one` 时序 flaky 为已知项，本轮未复现；2 skipped 为既有 Windows 专用用例，Linux 按设计跳过）。回归仅作基线核验，未产生新的测试结论，也未修改任何测试结果。

> 留证更正（P3-B-1 台账补记）：本节早期草稿曾写「未跑业务回归 / 本盘点不产生新的测试结论」，与随附《记录.txt》实际执行的 76 项定向 + 2118 项全量回归不一致；现统一为「只读回归，未修改源码 / 测试」，原始测试数字与结果不改动、不虚报。

## 二、口径与 P3 范围界定

### 2.1 档位口径（沿用既有台账）

| 状态 | 定义 |
| --- | --- |
| S1 纯函数已迁入 | 对应 N1 模块的常量 / 纯函数在 N2 ingest / library 层存在，规则文本与输出与 N1 固定快照一致 |
| S2 服务层已接通 | 纯函数被 N2 服务层真实调用，不是仅有定义 |
| S3 UI 真实可用 | 建议 / 候选在 UI 真实展示，走真实信号链，服务对象为真实服务而非测试桩 |
| S4 受控写回已验证 | 写回经既有 Writer / 准入 / 快照 / 乐观并发 / 来源指纹复核 / 审计，并有隔离测试验证库内最终状态与撤销 |
| S5 / S6 | 暂缓项 / 明确不支持（沿用 D8-4 六档口径） |

### 2.2 P3 工作线范围

P3 = 识别 / 命名 / 元数据规则层迁移：规则纯函数迁入 + 导入期 / 待整理链路接线。不包含云端副本、删除工作流、清洗实写、归档编排、产物发布等后置专题；这些在 D8-4 矩阵中另有批次归属，本盘点只标注归属，不重新排期。

## 三、P3-1 缺口 A–E 关闭状态复核

| P3-1 缺口 | 原状态 | 当前复核结论 | 证据 |
| --- | --- | --- | --- |
| A 正文首段作者兜底 `author_from_body` 接线 | 纯函数已迁、服务未接通 | **已关闭**（P3-2）：服务已喂正文样例并调用兜底，作者保护已有值不覆盖（R1 复核） | `identify_service.py`；P3-2 / P3-2-R1 台账 |
| B 五组正文头部正则（标题 / 作者 / 疑似作者 / 小标题 / 番外词） | 未迁入 | **已关闭**（P3-3 R1–R4）：`ingest/txt_meta.py` 五组规则迁入并接导入期与待整理链路；R2 单次流式扫描、R3 资源收口、R4 超长行跨块丢弃状态已复核 | `ingest/txt_meta.py`、`preview_service.py`；P3-3 系列台账 |
| C 物理落盘名 / 远端稳定名 | 暂缓 L2/L3 | **未关闭，仍暂缓**：`strip_version_tags` / `versioned_name` / 落盘目录命名在 N2 无消费者；属 L2 本地写回 / L3 云端闭环整体暂缓范围 | 见 §5-G9 |
| D 快照级对照测试 | 缺位 | **已关闭**（P3-2）：从固定 SHA 真实 N1 快照加载规则逐项对照 | P3-2 台账与对应测试套件 |
| E UI 口径观察项 | 观察 | 仍为观察项：简介候选提取范围、撤销按钮是否透出；非缺陷，留后续评估 | P3-1 §3.7 |

## 四、已迁 / 已闭环项核对（本盘点不重做）

下列能力在既有批次已迁入并通过复核，本轮仅登记归属，避免重复建设：

| 能力 | N1 来源 | N2 落点 | 档位 |
| --- | --- | --- | --- |
| 待整理原因细分 9 类枚举 | `modules/reasons.py` | `library/reasons.py`（含 `categories_for_markers` / `summarize_marker_groups` 增量） | S1 / S2 |
| 导入忽略目录 / 文件名清单 | `modules/constants.py` `importer._ignored()` | `library/ingest/ignore.py` | S1 / S2 |
| 编码探测与宽松解码 | `modules/parsers/encoding.py` | `library/ingest/encoding.py::decode_bytes` | S1 / S2 |
| 章节识别（章标题行匹配 / 章节证据） | `modules/completion_scan.py` 章节部分 | `library/ingest/completion.py`（`match_chapter_line` / `analyze_chapters` / `ChapterEvidence`） | S1 / S2 |
| 五组正文头部规则族 | `modules/parsers/txt.py` | `library/ingest/txt_meta.py` | S1 / S2 |
| 正文首段作者兜底 | `modules/identify.py::author_from_body` | `library/ingest/identify.py`，`IdentifyService` 已接线 | S1 / S2 |
| 书名清理建议与风险等级 | `modules/titleclean.py` | `library/ingest/title_clean.py`，服务已接通 | S1 / S2 / S3 |
| 文件名身份识别引擎（卷册 / 部件 / 状态 / 更号 / 番外 / 规则名） | `modules/identify.py` | `library/ingest/identify.py`，服务 / UI / 受控写回已验证 | S1–S4 |
| 乱码识别与解码纯函数 | `modules/mojibake.py` | `library/ingest/recognition.py`（`looks_mojibake` / `decode_mojibake` / `decode_inline` / `_to_gbk_bytes`） | S1（`fix_path` 落盘改名后置） |
| byline 文内署名提取纯函数 | `modules/byline.py` | `library/ingest/recognition.py`（`extract_author_byline`） | S1（未接线，见 §5-G8） |
| 书尾垃圾行识别 | `modules/completion_scan.py` `is_junk_line` / `strip_tail_junk` | `library/ingest/completion_signals.py`（`JUNK_STRONG` / `JUNK_WEAK` / `is_junk_line` / `strip_tail_junk`） | S1 / S2 |
| 历史括号标签恢复（A26） | — | `library/tag_recovery_service.py` / `tag_recovery_writer.py` | S1 / S2（与本批 G1 标签体系不同体系，不可混同） |
| 简介四态判定纯函数 | `modules/intro_clean.py::_has_ad` / `_judge` | `library/ingest/intro_clean.py::has_ad` / `judge`（`JUDGE_CHANGED/SAME/EMPTY/STILL_AD`），`IdentifyService` 人工编辑复核已接通 | S1 / S2 |
| 完结入库期保守探测 | `modules/completion_scan.py` 探测部分 | `library/ingest/completion.py`（`detect_completion` / `CompletionSignal`，finished/unfinished/partial/truncated/unknown） | S1 / S2 |
| 标签 JSON 结构解析 / 序列化 / 去重 / 合并分组 | `modules/tagging.py` `as_json` / `parse_json` 结构部分 | `library/tags.py`（`parse_tags` / `normalize_tags_text` / `serialize_tags` / `tags_to_text` / `tags_equal` / `merge_groups`） | S1 / S2 |
| 规则 / 词库本地只读浏览页 | `modules/rules.py` / `RulesPage` | `ui/pages/rules_catalog_page.py` / `rules_library_page.py` / `rules_diagnosis_page.py`，已在主窗口装配 | S2 / S3（C2-C5 批次） |

## 五、剩余缺口逐项（G1–G9）

> 每项：N1 实际功能 → N2 当前源码位置 → 已迁入程度 → 剩余缺口 → 依赖 → 安全边界。行号以 N1 固定快照为准。

### G1 标签分类词体系与正文标签 / 简介抽取（`modules/tagging.py`，454 行）—— **S4，未迁**

- **N1 实际功能**
  - 词库常量：`TAXONOMY`（13 组：性向 / 世界观背景 / 题材 / 文风氛围 / 亲密戏份 / 感情关系 / 体位视角 / 同人二次元 / 结局向，120+ 标签条目，L18–184）；`ALIAS` / `TAG_GROUP` / `GROUP_ORDER`（L186–198，含 HE/BE/OE 不进子串匹配特例）；`PATTERNS`（1V1 / NPH / NP / 3P / H / BDSM / MB / NTR / ABO / BL-GL-GB-BG / HE-BE-OE / 双性，L200–215）；`BL_TAGS`（L216）。
  - 正则族：`NOISE_RE` / `BODY_RE` / `BRACKET_RE` / `SPLIT` / `_DOMAIN_RE` / `_NOISE_TOKEN_RE` / `_HAN_RE` / `_ENDING_MEME_RE` / `_ENDING_NEG_RE` / `_NEG_TAG_RE` / `ENDING_AMBIG_RE` / `_CLASS_LINE_MIN=3`。
  - 纯函数：`_class_line_segments` / `SUM_RE` / `_norm` / `_drop_ad_lines` / `_tokens` / `_map_token` / `ending_ambiguous` / `extract_tags(head, original, summary)` / `NOISE_LINE` / `_clean_lines` / `_strip_inline_ad` / `summary_of(head, limit=300)` / `as_json` / `parse_json` / `normalize_manual`。
  - N1 调用链：`library.py:1830/1849` 入库从文件名括号段抽标签；`library.py:2565–2570` 清洗 / 重抽对照；`library.py:2966` 人工标签 `normalize_manual`；`library.py:2993–2994` 入库 `extract_tags` + `summary_of`。
- **N2 当前位置**：`library/tags.py` 仅 JSON 结构解析 / 容错 / 去重 / 序列化 / 上限；`library/tag_recovery_service.py` 为历史括号标签恢复（不同体系）；`library/ingest/identify.py` 仅有 `version_tags` / `status_tags` / `quality_tags` 本地收尾清洗；导入期 `metadata.py` 的 `tags` 只取 sidecar 值。**无 TAXONOMY 词库、无 `extract_tags` / `summary_of` / `ending_ambiguous` / `normalize_manual`。**
- **已迁入程度**：S4（结构序列化已在 §4 闭环；词库与抽取逻辑未迁）。
- **剩余缺口**：① 整套分类词表与别名索引；② 正文 / 文件名括号段标签抽取与分组归并；③ 简介截取 `summary_of`；④ 结局向歧义判定 `ending_ambiguous`；⑤ 人工标签规整 `normalize_manual`；⑥ 导入期 / 建议层接线（是否接线、覆盖口径另案准入）。
- **依赖**：已迁广告规则族（`is_ad_line` / `is_body_ad_line` / `clean_head` / `strip_ad_spans` / `strip_meta_prefix` / `normalize_digits` / `CODE_SPAN` / `HOMOPHONE_AD` / `LABEL_SPAN` / `SITE_META`，C2-C5 已备）；只读读头通道（`PreviewService`）。
- **安全边界**：纯函数只读建议层可先迁；标签回填属元数据写回，须走既有 Writer / 准入 / 审计 / 快照乐观并发，不自动覆盖已有标签；不接云端、不解除门禁。

### G2 简介批量重抽服务编排（`modules/intro_clean.py::IntroCleaner`，173 行）—— **judge 纯函数 S1，服务编排 S4**

- **N1 实际功能**：`IntroCleaner` 方法 `candidates()`（DB 读已存简介且带广告的书）、`_source(book_id)`（当前版本本地路径优先，其次归档 ZIP 内成员定位）、`re_extract(book_id)`（`preview.read_head` 读头 → `tagging.summary_of(clean_head(text), limit=300)`）、`_judge(old, new)`（四态 changed/same/empty/still_ad）、`preview(limit)`（候选总数 + 每本旧 / 新 / 状态，不回填）、`apply_selected(book_ids, progress)`（勾选回填，后端重判非 changed 跳过）、`clean_all(apply, progress)`（全量扫描 + 可选 apply）。
- **N2 当前位置**：`library/ingest/intro_clean.py` 仅 `has_ad` / `judge` 纯函数与四态常量，复用 `rules/ad_diagnosis`；`IdentifyService` 用 `judge` 做人工编辑回填复核。**无 DB 候选扫描、无源文件 / 归档 ZIP 读头、无 preview / apply 批量编排。**
- **已迁入程度**：S1（判定纯函数）/ S4（服务编排）。既有 B2-b/2 交付的是简介人工编辑回填闭环，不是批量重抽服务。
- **剩余缺口**：① 候选清单 DB 读取；② 本地 / 归档源重读定位；③ 批量预览与勾选回填；④ 全量扫描 + 可选应用。
- **依赖**：G1 `tagging.summary_of`；归档只读通道；Writer / 准入 / 审计 / 快照乐观并发；任务中心本地 handler（若任务化）。
- **安全边界**：本地写回，须经 `METADATA_WRITE` 许可；四态保守（empty/same/still_ad 不覆盖）；不触云端；不自动触发清洗落盘。

### G3 来源平台三级识别（`modules/source_platform.py`，82 行）—— **最小归一 S2，三级匹配 S4**

- **N1 实际功能**：`PLATFORM_ALIASES` 16 个标准名（废文 / 海棠 / Popo / 长佩 / 晋江 / 起点 / 番茄 / AO3 / Lofter / 刺猬猫 / 寒武纪年 / 书耽 / 白熊阅读 / 书旗 / 17K / 飞卢，L16–33）；`detect_source(filename, archive_name, head, tail)` 三级顺序：文件名方括号段（`_BRACKET_RE`）→ 整文件名 → 压缩包名 / 上级目录名 → 正文首尾水印 / 网址 / 专栏名；认不出返回 `""`，不靠题材 / 作者名硬猜；别名归一到标准名。
- **N2 当前位置**：`library/ingest/normalize.py` `_PLATFORM_ALIASES` 为 9 站最小子集（废文 / 海棠 / popo / 长佩 / 晋江 / 起点 / 番茄 / AO3 / lofter，L22–32），`normalize_platform(raw)` 单点归一（未命中保留原值标 unknown）；`metadata.py` L118 调用。**无文件名括号段解析、无包名 / 目录名层、无正文首尾水印层；别名表缺刺猬猫 / 寒武纪年 / 书耽 / 白熊 / 书旗 / 17K / 飞卢等条目。**
- **已迁入程度**：S2（单值归一接通）/ S4（三级匹配与完整别名表未迁）。源码注释已注明"完整词库对齐归后续专题，不臆造旧版规则"。
- **剩余缺口**：① 完整 16 站别名表；② 文件名括号段 → 整名 → 包名 / 目录名 → 正文首尾的三级匹配序；③ 未命中保守返回未知。
- **依赖**：纯函数，无 DB / 网络；可只读迁入；平台标签为普通画像标签，不参与打星定级、不作清洗优先级判据（沿用 N1 口径）。
- **安全边界**：纯线索归一，不覆盖原始 `source_platform`；不据题材 / 作者名 / 文风推断。

### G4 版本比较报告（`modules/dedupe.py`，105 行）—— **S4，D11 / 版本对比后置**

- **N1 实际功能**：`CompareReport`（same_book / exact_duplicate / verdict / summary / diffs / reasons / `as_text()`）；`compare_files(new, old)` 按哈希相同 → 格式不同 → 字数 / 章节数 / 末章差异 → 章节缺 5 章以上 → 字数 <90% → 新更完整 → 人工检查逐级判定；`guard_cleanup(locations)` 清理前确认至少一个已校验云端位置。
- **N2 当前位置**：`library/ingest/dedupe.py` 仅 `lookup(session, sha256, title, author, self_book_id)` 四态（duplicate / candidate / new）：SHA256 命中 → 免查重对 `_is_distinct` → 题名 + 作者归一候选。**无版本差异报告（字数 / 章节 / 末章 diffs 与建议 verdict）、无 `guard_cleanup`。**
- **已迁入程度**：S2（哈希 + 题名作者候选）/ S4（版本对比报告）。
- **剩余缺口**：版本比较纯函数与报告结构；清理前置守卫（云端校验确认）。
- **依赖**：07 版本身份留痕；`guard_cleanup` 属云端 / 清理前置，后置。
- **归属**：D11 查重分组对照独立专题 + 四项高级版本动作后置（D8-4 §2.5 / §2.8 及后置清单）。

### G5 相似度指纹扫描（`modules/dup_scan.py`，238 行）—— **S4，D11 后置**

- **N1 实际功能**：`_norm` / `_shingles(size=3)` / `jaccard` / `containment(size=4)` / `_is_meta_line` / `_looks_like_nav` / `fingerprint_text` / `DupScanner`；被 `version_update.py:25` `containment` 调用。
- **N2 当前位置**：无 shingles / Jaccard / containment 相似度扫描；查重仅精确哈希 + 题名作者归一。
- **已迁入程度**：S4。
- **剩余缺口**：文本指纹与相似度比对纯函数、跨书相似扫描器。
- **归属**：D11 查重分组对照独立专题，不并入待整理或导入；依赖跨书判定与免查重对界面（D8-4 后置清单）。

### G6 分级打星扫描（`modules/rating_scan.py`，410 行）—— **S4，后续整理专题**

- **N1 实际功能**：四档 `RATING_PENDING=0 / RATING_BAD=1 / RATING_NORMAL=2 / RATING_KEY=3`；阈值 `SHORT_CHARS=1500`、`RECOVER_ZH_RATIO=0.30`、`RECOVER_REPL_RATIO=0.02`；`select_targets` / `_encoding_bad` / `_head_zh_ratio` / `_looks_mojibake_head` 等信号；三档处置 `DISP_AUTO_DELETE / SUSPECT / NORMAL`。
- **N2 当前位置**：`library/models.py` 有人工星级字段；无自动定级扫描。
- **已迁入程度**：S4（人工改星 Writer 已备，自动定级无）。
- **剩余缺口**：风险信号 / 乱码 / 填零 / 过短 / 重复副本识别与处置标记；处置标记与人工星级分开。
- **归属**：后续整理专题（D8-4 §2.9）；待删队列 / 待删区随 E3 后置。

### G7 后台完结扫描（`modules/completion_scan.py`，468 行）—— **入库探测 S2，整库扫描 S4，路线 B 后续**

- **N1 实际功能**：`strip_wrap` / `end_core` / `is_junk_line`（纯函数部分已迁，见 §4）/ `strip_tail_junk` / `classify(tail, last_chapter, chapters, chars, …)` 多维度判定 / `decode` / `read_tail` / `_read_full_text` / `read_chapter_titles` / `directory_core_chapter` / `target_books` / `scan` / `apply_results` / `send_to_pending`；建议集合 `SUGGEST_DONE / MAYBE_DONE / EXTRA / BROKEN / CUT / SHORT / UNKNOWN / UNREADABLE`；`WRITABLE / MAYBE_DONE / BROKEN / PENDING` 集合；`is_ongoing_book`。
- **N2 当前位置**：`library/ingest/completion.py` 仅入库期保守探测（`detect_completion` / `analyze_chapters` / `CompletionSignal`，finished/unfinished/partial/truncated/unknown）；**无整库扫描、无 `classify` 多维度判定、无 `read_tail` / `read_chapter_titles`、无 `target_books` / `scan` / `apply_results` / `send_to_pending`。**
- **已迁入程度**：S2（入库探测）/ S4（后台服务）。既有 B1/B2 交付的待整理确认完结回写，不是后台扫描任务。
- **剩余缺口**：整库目标书选取、尾章 / 章节标题对照回写、不确定项送待整理、任务化编排。
- **依赖**：03 任务中心本地 handler 与状态机；Writer 受控回写；预览快照 / 乐观并发 / 来源指纹复核。
- **归属**：路线 B 后续（D8-4 §2.2：完结扫描后台任务与对照回写 S2→S4，依赖任务中心本地 handler）。

### G8 byline 文内署名接线（决策项）—— **纯函数 S1，未接线**

- **N1 实际功能**：`extract_author_byline` 扫描序（开头「作者：」行 → 前 80 行行尾「xxx 著」→ 前 800 字 `by xxx`）；**N1 全仓无调用方**，属 N1 自身遗留未接线模块。
- **N2 当前位置**：`library/ingest/recognition.py` L155–198 纯函数就绪；N2 同样无调用方。
- **已迁入程度**：S1；链路未接通属对齐 N1 现状，非 N2 回退。
- **剩余缺口**：是否作为作者兜底的第二扫描序接入识别链路，属产品决策；不强行加入扫描序列。
- **安全边界**：接线后仍受作者合法性校验与"已有作者不覆盖"口径约束。

### G9 规范命名落盘名 / 云端稳定名（`modules/naming.py`，103 行）—— **S2 展示方案，落盘 L2/L3 暂缓**

- **N1 实际功能**：`sanitize`（落盘目录 / 归档目录名）、`authors_to_text`、`strip_version_tags`（远端稳定路径）、`build_name`、`versioned_name`（历史版本让位命名）。
- **N2 当前位置**：`library/ingest/naming_rules.py` 已迁 `sanitize` / `authors_to_text` / `strip_version_tags` / `build_name` / `versioned_name`；`build_name` 仅被识别引擎 `build_rename_plan` 用作界面展示方案；`strip_version_tags` / `versioned_name` 在 N2 无消费者。
- **已迁入程度**：S1（纯函数）/ S2（展示方案）。
- **剩余缺口**：物理落盘目录名、远端稳定路径、历史版本让位命名。
- **归属**：L2 本地写回闭环 / L3 云端闭环整体暂缓（P3-1 缺口 C）；当前试用隔离库不做物理改名。

## 六、下一批建议（严格遵循蓝图顺序，完整功能闭环优先）

### 6.1 顺序依据

- 蓝图批次 A（本地只读浏览体验）：列表 / 详情 / 任务中心 / 归档只读 / 规则只读浏览均已落地（见 §4、D8-4 §1.1）。
- 蓝图批次 B（本地整理与元数据写回）：本地元数据更新（标题 / 作者 / 完结 / 分类 / 标签 / 星级 / 简介 / 来源平台）、识别归组动作、规则词库只读浏览先行；旧资料重扫 / 清洗实写归 07 身份与 E4 闭环。
- D8-4 候选排序：候选 1 规则词库内置规则只读浏览（已由 C2-C5 落地）→ 候选 2 识别归组 / 原因细分 / 完结后台化（本地写回，需门禁）→ 候选 3 浏览与预览补齐 → 候选 4 闸门生产接入（高风险前置，未授权）。
- 本批建议不改变上述顺序；G4/G5/G6 等后置专题不提前。

### 6.2 建议候选块（均为【建议】，须项目负责人授权后生效）

**候选 B-1（首选，纯函数闭环 · 只读建议层，与 P3-1/P3-2/P3-3 同型）：G1 标签分类词体系 + 抽取纯函数迁入；G3 平台三级识别纯函数同批评估**

- **内容**：将 `tagging.py` 词库常量（TAXONOMY / ALIAS / TAG_GROUP / GROUP_ORDER / PATTERNS / BL_TAGS）、正则族与纯函数（`extract_tags` / `summary_of` / `ending_ambiguous` / `normalize_manual` / `as_json` / `parse_json` 结构对齐）整体迁入 ingest 层；`source_platform.py` 完整别名表与三级匹配序作为识别线索纯函数一并迁入。
- **完整闭环理由**：词表、抽取、简介截取、歧义判定、人工标签规整属同一不可拆分的规则层，一次迁入，不把纯函数拆成多轮；接入侧只做只读线索产出，不混服务编排。
- **排序理由**：① 风险最低——纯代码规则 + 纯函数，无 DB 写、无文件写、无网络副作用，沿用既有快照对照测试口径；② 被依赖——G2 `IntroCleaner.re_extract` 依赖 `summary_of`；③ 属批次 B 本地元数据（标签 / 来源平台）规则完善，符合"规则 / 词库先行"；④ 复用既有广告规则族与只读读头通道。
- **前置待确认**：标签 / 平台线索在导入期与待整理建议层的接线口径；纯函数迁入后是否在本批接通只读建议，还是先落纯函数 + 对照测试；接线后标签回填仍走既有 Writer 门禁。
- **安全门禁**：只读；不自动覆盖已有标签；不接云端；不解除 PathGuard / read_policy / 来源路径约束；不新增读取权限。

**候选 B-2（本地写回 · 需门禁，待 B-1 纯函数就绪后评估）：G2 简介批量重抽编排 + G7 完结后台扫描任务化**

- **内容**：批量候选扫描、源重读、勾选回填编排；整库完结扫描与对照回写、不确定送待整理。
- **排序理由**：属批次 B 识别归组主线，日常价值高，但本地写回动作须经统一入口 + `METADATA_WRITE` 许可 + 审计 + 快照 / 乐观并发 / 来源指纹复核；依赖 G1 纯函数、03 任务中心本地 handler。
- **边界**：预览先行、可回退、失败不回写；不触发云端上传 / MOVE；不确定项不标已确认。

**后置（本规划不纳入下一批）**：

- G4 / G5：D11 查重分组对照与版本比较报告，独立专题；四项高级版本动作待跨书判定前置保护满足后单列准入。
- G6：分级打星扫描，后续整理专题；处置标记与人工星级分开。
- G9：落盘名 / 云端稳定名，L2/L3 暂缓。
- 云端 E1–E4、删除工作流、清洗实写、RAR/7z/EPUB 解析、百度通道、产物发布 / 设备同步 / 软件备份 / 设置页 / 导出：沿用 D8-4 后置清单。

## 七、明确暂缓与禁止事项

- 不改五组 N1 正则及其 N1 快照；不改标题候选保留与优先级；不改末 20 章 / 尾部 2000 字符番外判定语义；不改章节识别算法与编码探测候选顺序。
- 不接云端、不解除授权 / 审计 / PolicyGate / PathGuard / fail-closed；不接触 N1 正式库、正式资料目录或真实云端；缤纷 S3 继续暂停。
- 不做物理落盘改名 / 远端稳定名 / L2–L3 云端闭环；不新增未经批准的自动清洗、自动查重、自动批量修改。
- 本轮未修改业务源码、测试与既有交付证据；未将 NCM2 标记为整体完成。

## 八、Windows 未测项（如实保留）

- 现有隔离测试均为 Linux offscreen；原子替换 rename 覆盖语义、路径大小写不敏感、长路径、文件锁 / 占用、NTFS 重解析点 / 软链 / ACL 等 Windows 行为未在 Windows 实测。本轮盘点不产生新的 Windows 结论；后续涉及文件替换 / 落盘命名的批次验收须标注"Linux 已验证 / Windows 待实测"，Linux 结果不替代 Windows 验证。

## 九、证据索引

### 9.1 N1 固定快照（`_tmp-ncm1-source-audit/source/novelcloud/modules/`）

| 缺口 | 文件 |
| --- | --- |
| G1 | `tagging.py` |
| G2 | `intro_clean.py` |
| G3 | `source_platform.py` |
| G4 | `dedupe.py` |
| G5 | `dup_scan.py` |
| G6 | `rating_scan.py` |
| G7 | `completion_scan.py` |
| G8 | `byline.py` |
| G9 | `naming.py` |

### 9.2 N2 当前源码（`_tmp-ncm2-stage2d/ncm2/src/ncm2/`）

| 能力域 | 落点 |
| --- | --- |
| 标签结构 / 历史恢复 | `library/tags.py`、`library/tag_recovery_service.py`、`library/tag_recovery_writer.py` |
| 简介判定 | `library/ingest/intro_clean.py` |
| 平台 / 标题 / 作者归一 | `library/ingest/normalize.py` |
| 查重候选 | `library/ingest/dedupe.py` |
| 完结探测 / 章节证据 / 书尾垃圾行 | `library/ingest/completion.py`、`library/ingest/completion_signals.py` |
| 识别引擎 / 纯函数 | `library/ingest/identify.py`、`library/ingest/recognition.py`、`library/ingest/title_clean.py`、`library/ingest/naming_rules.py`、`library/ingest/txt_meta.py` |
| 原因细分 / 忽略清单 / 编码 | `library/reasons.py`、`library/ingest/ignore.py`、`library/ingest/encoding.py` |
| 规则浏览页 | `ui/pages/rules_catalog_page.py`、`ui/pages/rules_library_page.py`、`ui/pages/rules_diagnosis_page.py` |

### 9.3 既有台账（`docs/`）

- P3-1 盘点：`stage2d-impl_NCM2-P3-1_命名清理与byline-titleclean迁移完成度只读盘点.md`
- P3-2 / P3-3 交付说明与测试记录：`stage2d-impl_NCM2-P3-2_*`、`stage2d-impl_NCM2-P3-3-*`
- 全量矩阵：`stage2d-impl_D8-4_全量迁移矩阵核对_缺口与下一批规划.md`
- 蓝图顺序与矩阵：`NCM2.0_第二阶段业务实施顺序.md`、`NCM2.0_第二阶段专题覆盖矩阵.md`、`NCM2.0_第二阶段核对证据索引.md`

> 状态：停在待 ChatGPT 独立复核；复核通过前不启动 B-1 / B-2 任一施工批次。
