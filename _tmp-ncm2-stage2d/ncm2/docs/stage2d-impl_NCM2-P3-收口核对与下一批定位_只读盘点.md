# NCM2-P3 收口核对与下一批任务定位 · 只读盘点（stage2d）

> 阶段：P3-B-2（含 R1/R2）整体关闭后，对 P3 阶段真实完成状态做收口核对，并定位下一批唯一推荐施工项。
> 性质：**本轮只做固定 SHA 只读盘点、对照与规划，不改业务源码、不改测试、不改数据库/配置，不连接正式库/正式资料目录/真实云端，不启动任何实现批次。**
> 顺序依据：《NCM2.0_第二阶段业务实施顺序.md》《NCM2.0_第二阶段专题覆盖矩阵.md》《NCM2.0_第二阶段核对证据索引.md》及 D8-4《全量迁移矩阵核对·缺口与下一批规划》；对照 N1 固定快照源码逐模块取证。纯函数存在 ≠ 服务接通 ≠ UI 可用 ≠ 受控写回已验证，四态分开判定；已通过独立复核的功能不重做。

## 一、基线与环境（本轮实测）

| 项 | 值 | 证据 |
| --- | --- | --- |
| NCM2 主线 HEAD | `7ea59aae81f2ee87b8e11bdaf707f1cdd7da5997`（P3-B-2-R2 Raw 留证提交） | `git rev-parse HEAD` |
| 远端 main | `7ea59aae81f2ee87b8e11bdaf707f1cdd7da5997` | `git fetch origin main` 后 `git rev-parse origin/main`，与本地一致 |
| 上一功能提交 | `c1c69aa5024b67ca9472058f33147361a8e01a37`（R2 标签写回绑定预览候选） | `git merge-base --is-ancestor` 已确认在主线 |
| 远端 | `https://github.com/loriYu/AO3Reader.git`，分支 `main` | `git remote -v` |
| N1 固定对照 SHA | `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207） | 本地快照 `_tmp-ncm1-source-audit/source/novelcloud/` |
| 工作区状态 | 除 `__pycache__/`、`dev/`、`logs/` 外无未跟踪业务改动 | `git status --short`（已过滤缓存/日志目录） |
| 执行环境 | vm Linux，Python 3.12.11 / pytest 9.2.0 / PySide6 6.12.1 / SQLAlchemy 2.1.9，`QT_QPA_PLATFORM=offscreen` | 本轮实测；无 Windows 实机，offscreen 结果不冒充 Windows 验收 |

### 1.1 本轮测试读数（只读回归，未改源码/测试）

- 定向：`tests/test_ncm2_p3_b2_reextract_completion.py` + `tests/test_tags_group_preservation.py` → **38 passed in 11.95s**（0 failed）。
- 全量回归：**2172 passed, 2 skipped, 0 failed in 435.15s**；2 skipped 为既有 Windows 专用用例，Linux 按设计跳过；与 R2 全量留证基线（2172 passed / 2 skipped / 0 failed / 445.71s）一致。回归仅作基线核验，未产生新的测试结论。

## 二、核对口径与 P3 范围界定

- P3 = 识别/命名/元数据规则层迁移：规则纯函数迁入 + 导入期/待整理链路接线；对应蓝图「批次 B：本地整理与元数据写回」。
- 档位沿用 P3-4 口径：S1 纯函数已迁入 / S2 服务层已接通 / S3 UI 真实可用 / S4 受控写回已验证 / S5 暂缓 / S6 明确不支持。
- 蓝图批次主线（业务实施顺序 §2、§3）：A 本地只读浏览 → B 本地整理写回 → C 归档与版本留痕 → D 闸门生产接入 → E1–E4 云端/删除/凭据/清洗闭环 → F 集成发布。本轮不调整该顺序，不把 D11/云端/删除/清洗后置项提前。

## 三、P3 当前真实完成状态

### 3.1 蓝图批次 B 验收逐条核对

蓝图 §2 批次 B 验收：「隔离库可完成本地元数据编辑、识别对照应用、打星/完结标记；改动落隔离库任务记录与审计；不触发云端上传/MOVE；失败可回退。」

| 验收项 | N2 现状 | 档位 | 证据 |
| --- | --- | --- | --- |
| 本地元数据编辑（标题/作者/完结/标签/简介/星级） | Writer 通用受控写回闭环，六字段逐字段回读、多字段同改、非法越界拒绝、连续与并发、非白名单剥离 | S4 | `library/writer.py`；`test_writer_metadata.py`、`test_writer_metadata_edit_loop.py`、`test_ui_meta_edit_loop.py`、`test_ui_import_meta_edit_loop.py` |
| 识别对照应用（重识别/书名/作者/简介候选） | 识别引擎 + 三作用域只读预览 + 受控写回；标题/作者/简介候选逐条对照，逐本成功/失败/跳过留痕 | S2–S4 | `library/identify_service.py`、`library/ingest/identify.py`、`ingest/title_clean.py`；B2-b 台账 |
| 完结标记 | `PendingService.confirm_completion` 受控写回，三值白名单、人工覆盖标记、剩余原因重算、审计前置与事务闭环 | S4 | `library/pending_service.py`；`test_pending_service.py`、`test_pending_completion_grouping_b1.py` |
| 打星 | 人工改星 Writer 已备；自动定级扫描未迁（见 §4 后置 G6） | 人工 S4 / 自动 S4 | `library/models.py` rating 字段；Writer 通用编辑 |
| 改动落任务记录与审计 | 写回统一经 METADATA_WRITE / ProtectedOperationEntry / PolicyGate / 审计 / Writer / 乐观并发复核；任务中心统一入口 | S4 | `security/`、`tasks/`、`library/writer.py`；D4–D6 安全套件 |
| 不触发云端上传/MOVE | 云端写/删除/上传均为内存 Mock，CLOUD_* 未开放；挂账①生产授权绑定未接通，维持 fail-closed | 边界保持 | `cloud/`；D8-4 §3.1 |
| 失败可回退 | 预览先行、白名单快照、乐观并发、撤销留痕；部分成功不显整批成功 | S4 | `library/writer.py`、`library/metadata_gateway.py` |

### 3.2 P3-4 盘点 G1–G9 当前复核结论（以主线源码为准）

| 项 | N1 来源（固定快照） | N2 当前落点 | 复核结论 | 归属 |
| --- | --- | --- | --- | --- |
| G1 标签分类词体系与抽取 | `modules/tagging.py`（454 行：TAXONOMY/ALIAS/TAG_GROUP/GROUP_ORDER/PATTERNS/BL_TAGS，extract_tags/summary_of/ending_ambiguous/normalize_manual/as_json/parse_json） | `library/ingest/tag_taxonomy.py`；结构序列化另见 `library/tags.py` | **已闭环**（B-1）：词表/别名/分组/正则族/抽取与规整纯函数迁入，N1 输出逐字对照；消费者仅 `library/reextract_service.py` | P3 关闭 |
| G2 简介/标签批量重抽编排 | `modules/intro_clean.py`（173 行：candidates/_source/re_extract/_judge/preview/apply_selected/clean_all） | `library/reextract_service.py`；简介四态纯函数 `ingest/intro_clean.py` | **已闭环**（B-2，R1/R2 复核）：逐本只读预览 → 用户确认 → 受控写回；来源 SHA256/size、旧值、updated_at 复核；标签写回绑定快照候选 + 实时重扫双一致；空/相同/广告残留/人工编辑保护 | P3 关闭 |
| G3 来源平台三级识别 | `modules/source_platform.py`（82 行：16 站别名表；文件名括号段 → 整名 → 包名/目录名 → 正文首尾水印三级序） | `library/ingest/source_platform.py`（`detect_source`）；既有 `ingest/normalize.py::normalize_platform` 9 站子集保留兼容 | **纯函数已闭环**（B-1）；`detect_source` 当前**无消费者**，导入元数据仍走 9 站 `normalize_platform` 子集（见 §4.2 R-B1） | 纯函数关闭；接线余项见 §4.2 |
| G4 版本比较报告 | `modules/dedupe.py`（105 行：CompareReport/compare_files/guard_cleanup） | `library/ingest/dedupe.py` 仅 `lookup` 四态（duplicate/candidate/new），无 CompareReport/compare_files/guard_cleanup | **未迁**；N2 仅有哈希命中 + 题名作者归一候选 | **后置 D11**（§4.1） |
| G5 相似度指纹扫描 | `modules/dup_scan.py`（238 行：shingles/Jaccard/containment/DupScanner） | 无 shingles/Jaccard/containment/相似度扫描器 | **未迁** | **后置 D11**（§4.1） |
| G6 分级打星扫描 | `modules/rating_scan.py`（410 行：四档星级/阈值/乱码与过短等风险信号/三档处置） | `library/models.py` 有人工星级字段；无自动定级扫描 | **未迁**；人工改星已备，自动定级无 | **后续整理专题后置**（§4.3） |
| G7 后台完结扫描任务化 | `modules/completion_scan.py`（468 行：classify 多维判定/read_tail/read_chapter_titles/target_books/scan/apply_results/send_to_pending） | `library/completion_scan_handler.py`、`completion_batch_service.py`、`completion_scan_service.py`、`pending_service.py`；纯函数 `ingest/completion.py`、`ingest/completion_signals.py` | **已闭环**（B-2）：后台扫描经任务中心 `completion-scan` handler 统一入口，只出三值建议不自动改 `books.completion`；逐本确认委派 `PendingService.confirm_completion`；取消/失败/重试/结果持久化/重启回看复用既有任务中心 | P3 关闭；归档包内条目/云端副本本批安全跳过并记差异 |
| G8 byline 文内署名接线 | `modules/byline.py`（`extract_author_byline`；**N1 全仓无调用方**，N1 自身遗留未接线） | `library/ingest/recognition.py` L170 纯函数就绪；N2 同样无调用方 | **纯函数就位，未接线**；是否作为作者兜底第二扫描序接入，**无产品决策** | **待产品决策**（§4.4） |
| G9 规范命名落盘名/云端稳定名 | `modules/naming.py`（103 行：sanitize/authors_to_text/strip_version_tags/build_name/versioned_name） | `library/ingest/naming_rules.py`；`build_name` 仅被 `ingest/identify.py` L766 用作界面展示方案；`strip_version_tags`/`versioned_name` 无消费者 | **纯函数就位**；物理落盘目录名、远端稳定路径、历史版本让位命名未做 | **L2/L3 暂缓**（§4.5） |

### 3.3 既有批次已闭环、本轮不重做（P3-4 §4 复核确认）

待整理原因细分 9 类枚举（`library/reasons.py`）、导入忽略目录/文件名清单（`ingest/ignore.py`）、编码探测宽松解码（`ingest/encoding.py`）、章节识别与证据（`ingest/completion.py`）、五组正文头部规则族（`ingest/txt_meta.py`）、正文首段作者兜底（`ingest/identify.py` + IdentifyService 接线）、书名清理建议（`ingest/title_clean.py`）、文件名身份识别引擎（`ingest/identify.py`）、乱码识别解码（`ingest/recognition.py`）、书尾垃圾行识别（`ingest/completion_signals.py`）、历史括号标签恢复（`tag_recovery_service.py`/`tag_recovery_writer.py`）、简介四态判定（`ingest/intro_clean.py`）、完结入库期探测（`ingest/completion.py`）、标签 JSON 结构解析/合并分组（`library/tags.py`）、规则词库只读浏览与用户规则持久化（`rules/` + `ui/pages/rules_*`）。

## 四、尚未迁移的 N1 实际功能清单（按蓝图归属分簇）

> 只列 N1 已有、N2 尚未迁回或未接通的能力；已闭环项见 §3.3，不再重复。每条标注蓝图/矩阵归属、依赖与边界。

### 4.1 后置簇：D11 查重分组对照独立专题（G4/G5，必须等待 D11，不得提前）

| 缺口 | N1 依据 | N2 现状 | 依赖/边界 |
| --- | --- | --- | --- |
| 版本比较报告（same_book/exact_duplicate/verdict/summary/diffs/reasons/as_text） | `dedupe.py` CompareReport、`compare_files`（哈希相同→格式→字数/章节/末章差异→缺章≥5→字数<90%→新更完整→人工检查逐级判定） | 仅入库期候选标记 `lookup` 四态 | 07 版本身份留痕；归 D11 分组对照与免查重对界面；不并入待整理或导入 |
| 清理前云端校验守卫 `guard_cleanup(locations)` | `dedupe.py` | 无 | 属云端/清理前置，随 E3/D11 后置 |
| 文本指纹与跨书相似度扫描 | `dup_scan.py` `_shingles`/`jaccard`/`containment`/`fingerprint_text`/`DupScanner` | 无；查重仅精确哈希 + 题名作者归一 | D11 独立专题，依赖跨书判定与免查重对界面 |
| 四项高级版本动作：一键定版、整组拆书、跨书撞名判定、偏好旧版记忆 | `version_update.py`、`library.py`、`identify.py` | 三列统计量仅落库供比较展示；无批量选留/拆书/冲突标记/偏好建议 | 前置：跨书判定先于一键定版；本地破坏性写，需授权+审计+回滚保护；单列准入 |
| 判重强键中间档（借鉴增量 A5） | 哈希 + 题名作者两档 | 两档，无强键档 | 强键=书名+作者+完结+章节数+字节数；保留人工翻案通道；随 D11/检索专题 |

**核实结论：G4/G5 必须等待 D11。** D8-4 §2.5/§2.8 及后置清单明文：查重分组对照为独立专题，不并入待整理或导入；07 完整身份与跨书判定前置未满足前，不排本地批次。

### 4.2 批次 B 本地接线余项（不依赖后置项目；建议作为 B 收尾批，见 §5）

| 缺口 | N1 依据 | N2 现状 | 性质 |
| --- | --- | --- | --- |
| 识别/待整理层标签候选链路 | `library.py:1830` 重识别时文件名括号段 `extract_tags("", name)` 并入标签列（已有标签不覆盖、不重复）；`library.py:2993-2994` `apply_tags` 用 `extract_tags(head, original)` + `summary_of(head)`；`library.py:3146-3147` 批量标签/简介候选（only_empty 保护已有）；`library.py:2966` 人工标签 `normalize_manual` | G1 纯函数已就位；`IdentifyService` 候选结构仅含 title/author/summary，**不产出标签候选**；标签抽取当前仅 `reextract_service` 批量重抽一条链路使用；`normalize_manual` 无接线 | 规则纯函数已闭环，缺识别/建议层接线；受控回填仍须走既有 Writer 门禁 |
| 平台三级识别接入元数据提取 | `source_platform.detect_source` 在 N1 由 `rating_scan.py:286` 调用（随定级扫描） | `detect_source` 无消费者；导入 `metadata.py` L118 仅调 9 站 `normalize_platform`；平台线索为普通画像标签，不参与打星定级、不作清洗优先级判据 | 纯函数已闭环，缺接线；可独立于 G6 定级扫描评估接入 |
| 待整理原因细分档 2 | `reasons.py` 9 类；版本差异/疑似重复/文件名编码/疑似番外/残缺截断 | 档 1 只读归类已迁（`reasons.py`），五类结构化标记可映射；上述四类在 N2 五类标记中无直接结构化来源 | 部分联动 D11（疑似重复/版本差异）与编码识别；可独立部分先做，无证据不反推归类 |

### 4.3 后置簇：后续整理专题（G6 分级打星扫描）

- **蓝图原定位置**：蓝图 §2 批次 B 范围列「H01 打星」，但指人工改星动作（Writer `rating` 字段，已 S4）；D8-4 §2.9 将**自动定级扫描**（`rating_scan.py` 四档星级、短/乱码/填零/重复副本风险信号、三档处置）归「后续整理专题」，处置标记须与人工星级分开；待删队列/待删区随 E3 后置。
- **N2 现状**：人工改星 Writer 已备；自动定级扫描无。
- **边界**：星级不授云端/删除/覆盖/迁移/清理/自动同步权限；风险信号口径不得反推为清洗优先级。

### 4.4 待产品决策项（G8 byline 接线）

- N1 `extract_author_byline` 全仓无调用方，属 N1 自身遗留未接线模块；N2 纯函数就绪、同样无调用方。
- **是否接入**：是否作为作者兜底的第二扫描序（开头「作者：」行 → 行尾「xxx 著」→ 前 800 字 `by xxx`）接入识别链路，现有台账（P3-1 盘点、p2-scope 对照表、B2b1 引擎说明）均记为「留待后续批次决策」，**本轮未见到产品决策结论**。
- 接线后仍受作者合法性校验与「已有作者不覆盖」口径约束；不替用户拍板。

### 4.5 暂缓簇：L2 本地写回闭环 / L3 云端闭环（G9 落盘名/稳定名）

- `sanitize`/`authors_to_text`/`strip_version_tags`/`build_name`/`versioned_name` 纯函数已迁；`build_name` 仅作界面展示方案。
- 物理落盘目录名、远端稳定路径、历史版本让位命名整体暂缓：当前试用隔离库不做物理改名；L2 本地写回闭环 / L3 云端闭环整体未准入。

### 4.6 其他后置专题（沿用 D8-4 §2 清单，本轮不排期）

- **C 阶段余项**：完整五级身份与不可变版本标识闭环、成品库打包编排/归档回刷清理、多卷/番外合并。
- **D 闸门生产接入**：上下文提供者/授权持久化/临时授权模型/三类边界测试（挂账①未销账，是 05 云端写、06 删除及其他受保护副作用的准入前置）。
- **E1–E4**：云端适配与只读对账、上传核验补缺、回收站/待删区/队列与云端删除、Vault 与凭据迁移、清洗闭环实写。
- **导入/清洗/规则**：按包正则导入；完整广告规则与夹心片段判定；词典增删/导入导出/`ad_gen`/ReDoS 测试实验室；导入期广告诊断自动识别。
- **体验/产物**：FTS 全文检索（后续检索专题）；CSV/JSON 导出；设置页；索引/OPDS/一键发布/手机脚本；设备共享同步；软件数据备份完整业务；开机自启；监控目录 watcher（先核实是否夹带云端触发）。
- **明确不支持（S6）**：百度分享导入/百度账号；RAR/7z/iso/tar/gz/bz2/xz 解压；EPUB/MOBI/PDF/AZW/AZW3 解析；安全校验通过前维持 unsupported。

## 五、下一批唯一推荐施工项

### 5.1 推荐结论

**推荐批次 B 收尾接线块（暂定名 P3-B-3）：识别/导入层标签与平台线索接线。** 把已在 B-1 验证闭环的 G1 标签抽取/规整纯函数与 G3 三级平台识别纯函数，接入既有识别建议层与导入元数据产出，形成只读线索候选；受控回填复用既有 Writer/门禁链路，不另建写回通道。

### 5.2 选择依据

1. **纯函数已就位、复用度最高**：`tag_taxonomy.extract_tags/summary_of/normalize_manual`、`source_platform.detect_source` 已迁入并有 N1 固定快照对照测试；本批只做接线，不重复施工纯函数。
2. **符合蓝图顺序**：属批次 B「识别归组动作（A08 分类回填）」主线字段补齐；B 未收口前不进入 C 归档/版本留痕。
3. **不依赖后置项目**：不依赖 D11 跨书判定、05 真实传输、06 删除工作流、07 完整五级身份或云端。
4. **风险受控**：本地隔离库只读线索产出 + 既有门禁写回；不触云端、不自动覆盖人工编辑。
5. **闭环后批次 B 字段齐整**：标题/作者/简介/标签/平台候选链路贯通，再按蓝图顺序进入 C 阶段。

### 5.3 完整施工范围（草案，须项目负责人授权后生效）

**纳入**
- 识别建议层接入标签候选：在既有识别服务（`IdentifyService` 链路）补齐标签只读候选产出——文件名括号段 + 正文头部标签经 `extract_tags` 归并；候选与 N1 `library.py:1830/2993/3146` 口径对照。
- 人工标签规整接线：编辑/回填标签经 `normalize_manual` 规整，结构化 JSON 与原分组保留（沿用 `library/tags.py` 合并分组，不退逐字符拆分）。
- 平台线索接入：`detect_source` 三级序（文件名括号段 → 整名 → 包名/目录名 → 正文首尾水印）产出平台线索；与既有 `normalize_platform` 归一兼容并存，未命中保守返回未知，不靠题材/作者名硬猜。
- 导入元数据补空口径：导入期仅在对应字段为空时补入线索候选；已有非空标签/平台/简介不覆盖。
- 受控回填复用既有链路：预览先行 → 白名单快照 → 用户确认 → Writer（METADATA_WRITE/ProtectedOperationEntry/PolicyGate/审计/乐观并发/来源指纹复核）。

**不纳入**
- 不接云端/上传/MOVE/删除/清理；不自动批量改写；不新增平行任务系统或写回通道。
- 不做 G6 自动定级扫描、G4/G5 查重对照、G9 物理落盘/远端稳定名、G8 byline 接线（待决策）。
- 不解除 PathGuard/read_policy/审计/授权门禁；不连接正式库/正式资料目录/真实云端；缤纷 S3 继续暂停；RAR/7z/EPUB 等继续 unsupported。

### 5.4 验收标准（草案）

- 标签/平台候选输出与 N1 固定快照同口径对照一致；空候选、相同候选不产生无意义写回。
- 已有非空标签/平台/简介（含人工编辑）默认保护；显式授权覆盖才纳入候选，且写回候选须与快照 + 实时重扫双一致（沿用 R2 绑定口径）。
- 写回前复核来源 SHA256/字节数、旧值、`updated_at`；来源变化、并发变化、候选无效一律拒绝或跳过，单本失败不伪装整批成功。
- 真实链路验证：走真实 Writer/准入/审计/任务中心，不只调私有函数；检查数据库最终值，不只看返回状态；重启后候选与资料状态一致。
- 测试覆盖：空候选/相同候选/广告残留/人工编辑保护/来源变化/并发变化/部分成功/取消/审计失败/fail-closed；保留 N1 固定 SHA 对照套件与既有全量回归。
- Windows 未测项如实标注「Linux 已验证 / Windows 待实测」，Linux offscreen 结果不替代 Windows 验收。

### 5.5 依赖、风险与安全边界

- **前置依赖**：B-1 G1/G3 纯函数（已闭环）；`IdentifyService`/`PreviewService` 只读通道；Writer/准入/审计/快照乐观并发；任务中心本地 handler。
- **风险**：重要（本地元数据线索）；正式数据：否（隔离库）。
- **安全门禁**：审计不可用、授权不成立、来源指纹无法确认即 fail-closed；预览与写回使用同一批明确确认范围，不得以当前列表/查询结果冒充用户确认集合；不绕过 PathGuard/read_policy，不扩大正式环境权限。
- **待确认口径（开工前逐项拍板）**：① 接线落点（识别建议层候选 vs 导入期补空，或两者）；② 标签回填是否复用 `reextract_service` 白名单快照与 R2 双绑定口径；③ 平台线索与 `normalize_platform` 归一的合并/覆盖顺序；④ 原因细分档 2 中可独立部分是否随本批并入。

### 5.6 备选与排序（均非本批推荐，仅记录）

- **C 阶段归档/版本留痕余项**：待 B 收口后按蓝图顺序进入；当前归档只读视图与最小身份已落地，完整五级身份/打包编排/多卷合并后置。
- **原因细分档 2 可独立部分**：不依赖 D11 的编码/番外类线索可随 B 收尾评估；疑似重复/版本差异须等 D11。
- **A 体验余项**：区间筛选控件、统计概览条与穿透已落地（`reader.BookQuery` 区间字段、`library_page` 统计条）；FTS 检索归后续检索专题。

## 六、专项核实结论（对应任务书点名项）

| 点名项 | 结论 | 证据路径 |
| --- | --- | --- |
| G4/G5 是否必须等待 D11 | **是**。版本比较报告、相似度指纹扫描、高级版本动作均归 D11 独立专题；依赖跨书判定与免查重对界面，前置未满足前不排本地批次 | D8-4 §2.5/§2.8、后置清单；N1 `modules/dedupe.py`、`modules/dup_scan.py`；N2 `library/ingest/dedupe.py` |
| G6 分级打星扫描在蓝图中的原定位置 | 蓝图 B 列「H01 打星」指人工改星（已 S4）；**自动定级扫描**归后续整理专题，处置标记与人工星级分开，待删队列随 E3 后置 | 业务实施顺序 §2 批次 B；D8-4 §2.9；N1 `modules/rating_scan.py` |
| G8 byline 是否已有产品决策 | **无决策结论**。N1 自身未接线，N2 纯函数就位未接线；是否接入作者兜底扫描序留待后续批次决策，本轮不代决 | P3-1 盘点 §；`roadmap-p2-scope_剩余规则处理能力迁移范围确认报告.md` §2.4；N1 `modules/byline.py`；N2 `library/ingest/recognition.py` L170 |
| G9 落盘名/云端稳定名是否仍暂缓 | **是，仍暂缓**。纯函数就位、`build_name` 仅展示方案；物理落盘/远端稳定名/版本让位命名随 L2/L3 闭环后置 | P3-4 §5-G9；N1 `modules/naming.py`；N2 `library/ingest/naming_rules.py`、`ingest/identify.py` L766 |
| P3 是否还有蓝图规定必须完成、且不依赖后置项目的功能 | 规则纯函数层无遗留；唯一不依赖后置项目的余项是 §4.2 标签/平台线索接线（B 收尾）与原因细分档 2 可独立部分；其余均属 D11/后续整理/L2-L3/待决策/云端删除等后置或暂缓簇 | 本报告 §3、§4 |

## 七、明确不做与禁止事项

- 不调整蓝图总体顺序；不把 D11 后置项目提前；不重复施工已迁入纯函数；不为凑进度拆出无独立价值的小批次；不只按现有 UI 判断功能是否迁移。
- 不改业务源码、测试、数据库或配置；不连 N1 正式库、正式资料目录或真实云端；缤纷 S3 继续暂停；生产授权挂账状态不变、不解除生产门禁。
- 不新增未经批准的自动清洗、自动查重、自动批量修改；不增加云端上传/删除/覆盖/迁移/MOVE。
- 本轮未将 NCM2 标记为整体完成。

## 八、Windows 未测项（如实保留）

现有隔离测试均为 Linux offscreen；原子替换 rename 覆盖语义、路径大小写不敏感、长路径、文件锁/占用、NTFS 重解析点/软链/ACL 等 Windows 行为未在 Windows 实测。后续涉及文件替换/落盘命名的批次验收须标注「Linux 已验证 / Windows 待实测」，Linux 结果不能替代 Windows 验证。

## 九、证据索引

### 9.1 规划文档（`docs/`）

- 蓝图顺序：`NCM2.0_第二阶段业务实施顺序.md`（§2 批次 A–F、§3 顺序总表、§5 后置与禁止）
- 专题覆盖矩阵：`NCM2.0_第二阶段专题覆盖矩阵.md`
- 核对证据索引：`NCM2.0_第二阶段核对证据索引.md`
- D8-4 全量矩阵：`stage2d-impl_D8-4_全量迁移矩阵核对_缺口与下一批规划.md`（§2.1–2.10、§3.1 前置未满足项、§4 候选范围、后置清单）
- P3-4 盘点：`stage2d-impl_NCM2-P3-4_P3阶段剩余未迁功能_只读盘点.md`（G1–G9 逐项 N1 行号/N2 落点/依赖/边界）
- B-1/B-2/R1/R2 台账：`stage2d-impl_NCM2-P3-B-1_*`、`stage2d-impl_NCM2-P3-B-2_*`、`stage2d-impl_NCM2-P3-B-2-R1_*`、`stage2d-impl_NCM2-P3-B-2-R2_*`

### 9.2 N2 源码（`src/ncm2/`）

| 域 | 落点 |
| --- | --- |
| 标签体系/结构 | `library/ingest/tag_taxonomy.py`、`library/tags.py`、`library/tag_recovery_service.py` |
| 简介重抽编排 | `library/reextract_service.py`、`library/ingest/intro_clean.py` |
| 平台识别/归一 | `library/ingest/source_platform.py`、`library/ingest/normalize.py` |
| 完结扫描 | `library/completion_scan_handler.py`、`library/completion_batch_service.py`、`library/completion_scan_service.py`、`library/pending_service.py`、`library/ingest/completion.py`、`library/ingest/completion_signals.py` |
| 识别/命名/纯函数 | `library/identify_service.py`、`library/ingest/identify.py`、`library/ingest/title_clean.py`、`library/ingest/recognition.py`、`library/ingest/naming_rules.py`、`library/ingest/txt_meta.py` |
| 查重候选 | `library/ingest/dedupe.py` |
| 原因/忽略/编码 | `library/reasons.py`、`library/ingest/ignore.py`、`library/ingest/encoding.py` |
| 写回/门禁/任务 | `library/writer.py`、`library/metadata_gateway.py`、`security/`、`tasks/` |

### 9.3 N1 固定快照（`_tmp-ncm1-source-audit/source/novelcloud/modules/`）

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
| 原因/识别/书名 | `reasons.py`、`identify.py`、`titleclean.py` |

> 状态：停在待 ChatGPT 独立复核；复核通过前不启动 P3-B-3 或其他实现批次。
