# NCM2-P3-1 命名清理与 byline / titleclean 迁移完成度只读盘点（stage2d）

> 阶段：NCM2 迁移盘点 · P3-1（命名清理 / byline / titleclean / 识别引擎 / 正文头部元数据）。
> 性质：**本轮只做固定 SHA 只读盘点，不改源码、不改测试、不提交施工改动、不连接正式库 / 资料目录 / 云端。**
> 核对口径：仅以当前实际读到的 NCM1 固定快照源码与 NCM2 当前主线源码为证据；纯函数存在 ≠ 服务接通 ≠ UI 可用 ≠ 受控写回已验证，四态分开判定。已通过独立复核的功能不重做。

## 一、基线与环境（本轮实测）

| 项 | 值 | 证据 |
| --- | --- | --- |
| NCM2 主线 HEAD | `9c40690c91e8ed57f4c58f0acd947789e7ef1bd9` | `git rev-parse HEAD`，与 `git ls-remote origin main` 一致 |
| 远端 | `https://github.com/loriYu/AO3Reader.git`，分支 `main` | `git remote -v` |
| NCM1 固定对照 SHA | `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207） | 本地快照 `_tmp-ncm1-source-audit/source/novelcloud/` |
| 执行环境 | vm Linux，Python 3.12.11 / pytest 9.2.0 / PySide6 6.12.1 / SQLAlchemy 2.1.9，`QT_QPA_PLATFORM=offscreen` | 本轮实测；无 Windows 实机，offscreen 结果不冒充 Windows 验收 |
| 工作区状态 | 除 `__pycache__/`、`dev/`、`logs/` 外无未跟踪业务改动 | `git status --short` |

### 1.1 测试基线读数（本轮复跑，只读回归）

| 分组 | 命令 | 读数 |
| --- | --- | --- |
| 定向（识别 / 命名 / 服务 / UI 四套件） | `pytest -q tests/test_b2b_recognition_engine.py tests/test_b2b_identify_engine.py tests/test_b2b2_identify_service.py tests/test_b2b2_identify_ui.py` | **76 passed**（7.57s） |
| 全量回归 | `pytest -q` | **2062 passed，2 skipped**（229.73s，0 failed） |

> 既有 `test_scheduler.py::test_concurrent_limit_one` 时序抖动为已知 flaky；本轮全量未复现。

## 二、四态判定口径

| 状态 | 定义 |
| --- | --- |
| S1 纯函数已迁入 | 对应 N1 模块的常量 / 纯函数在 N2 ingest 层存在，且规则文本 / 输出与 N1 固定快照一致（本轮实测样例或源码逐行核对） |
| S2 服务层已接通 | 纯函数被 N2 服务层（IdentifyService / 导入服务 / 规则诊断服务）真实调用，不是仅有定义 |
| S3 UI 真实可用 | 识别建议 / 候选在 UI 真实展示，控件走真实信号链（`QPushButton.click()` / 勾选 / 人工编辑），服务对象为真实服务而非测试桩 |
| S4 受控写回已验证 | 写回经既有 LibraryWriter / 准入 / 快照 / 乐观并发 / 来源指纹复核 / 审计，并有隔离测试验证库内最终状态与撤销 |

## 三、逐项对照（N1 固定快照 ↔ N2 当前主线）

### 3.1 byline 文内署名提取（`modules/byline.py`）

- **N1 证据**：`byline.py` L11–20 正则（`_AUTHOR_COLON` / `_AUTHOR_ZHU` / `_BY_INLINE` / `_BAD_NAME`），L23–25 `_clean`，L28–56 `extract_author_byline`；扫描序为开头「作者：」行 → 前 80 行行尾「xxx 著」→ 前 800 字 `by xxx`，抓不到返回空串。全仓检索：**N1 中 `extract_author_byline` 无任何调用方**，属 N1 自身遗留未接线模块。
- **N2 证据**：`src/ncm2/library/ingest/recognition.py` L155–198（`_AUTHOR_COLON` L157、`_AUTHOR_ZHU` L158、`_BY_INLINE` L159、`_BAD_NAME` L160、`_clean_byline` L165、`extract_author_byline` L170）。全仓检索：**N2 中同样无调用方**。
- **本轮 parity 实测**：8 组样例（作者：/ 著行尾 / by 内联 / 简介文案 / 空 / 空白 / 著+章标题）N1↔N2 输出全等。

| S1 | S2 | S3 | S4 | 结论 |
| --- | --- | --- | --- | --- |
| 已迁 | 未接通（N1 基线本身未接线，非 N2 回退） | 不适用 | 不适用 | 纯函数就绪；链路未接属对齐 N1 现状，是否接线留待后续批次决策 |

### 3.2 正文首段作者兜底 `author_from_body`（`modules/identify.py` L263）

- **N1 证据**：`identify.py` L263–286 定义（前 800 字 `BODY_AUTHOR_RE` 抓「作者：xxx」，去尾巴 / 去引文 / `_valid_author` 校验）；真实调用方在 `modules/library.py:1810`：入库 / 识别兜底路径中，文件名未认出作者时遍历文件 `f.head_sample` 调 `author_from_body`，命中后 `author_source = "正文首段"`。
- **N2 证据**：`src/ncm2/library/ingest/identify.py` L238（`BODY_AUTHOR_RE`）、L241–262 `author_from_body` 定义存在；全仓检索 **无调用方**。`IdentifyService._suggest_one`（`identify_service.py` L365–371）构造 `FileParse(head_sample="")`，正文样例未传入；`identify.author_from_body` 与 `recognition.extract_author_byline` 均未被服务层调用。
- **本轮 parity 实测**：函数体与 N1 一致；但因服务未喂正文样例，该兜底在 N2 建议链路中不生效。

| S1 | S2 | S3 | S4 | 结论 |
| --- | --- | --- | --- | --- |
| 已迁 | **未接通（缺口 A）** | 未验证 | 未验证 | 纯函数就绪；N1 真实使用的「正文首段作者兜底」在 N2 识别建议链路中未接线 |

### 3.3 规范命名（`modules/naming.py` → `ingest/naming_rules.py`）

- **N1 证据**：`naming.py` L14 `INVALID_CHARS_RE`、L15 `SPACE_RE`、L16 `MAX_BASE_LEN=120`、L19 `VERSION_TAG_RE`；L22 `sanitize`、L33 `authors_to_text`、L38 `strip_version_tags`、L57 `build_name`、L83 `versioned_name`。
- **N2 证据**：`src/ncm2/library/ingest/naming_rules.py` L11 `INVALID_CHARS_RE`、L12 `SPACE_RE`、L13 `MAX_BASE_LEN=120`、L16 `VERSION_TAG_RE`；L19 `sanitize`、L31 `authors_to_text`、L37 `strip_version_tags`、L55 `build_name`、L81 `versioned_name`。
- **本轮 parity 实测**：四个正则 pattern 全等；`sanitize` / `authors_to_text` / `strip_version_tags` / `build_name` / `versioned_name` 在多组样例上 N1↔N2 输出全等。
- **消费者对照**：
  - N1：`version_update.py:572` `build_name`（落盘名）、`version_update.py:617` `sanitize`（目录名）、`version_update.py:665` `strip_version_tags`（远端稳定路径）；`identify.py:835` `build_name`（界面展示改名方案）；`archiver.py:425` `sanitize`（归档目录）。
  - N2：`build_name` 仅被 `identify.py` L764 `build_rename_plan` 调用（界面展示改名方案）；`strip_version_tags` / `versioned_name` 在 N2 源码中**无消费者**。

| S1 | S2 | S3 | S4 | 结论 |
| --- | --- | --- | --- | --- |
| 已迁 | 部分接通（仅展示方案） | 改名方案随识别建议展示 | 展示方案不产生落盘改名 | 物理落盘名 / 远端稳定名属 L2/L3 暂缓闭环（见 §5 缺口 C） |

### 3.4 书名清理建议与风险等级（`modules/titleclean.py` → `ingest/title_clean.py`）

- **N1 证据**：`titleclean.py` L12 `KEEP_TAGS`、L14–25 `TAG_WORDS`（114 词）、L27 `_PREFIX_RE`、L28 `_BY_RE`、L29 `_TAIL_RE`、L30 `_BOOK_MARK`、L33–50 `_is_tag_text`、L53–109 `clean_title`（返回 `(建议书名, 改动说明 list, 风险 low/mid/high)`）。全仓检索：**N1 中 `clean_title` 无调用方**；`identify.py` 内 L214 `_clean_title` 是另一套本地收尾清洗，二者不可混同。
- **N2 证据**：`src/ncm2/library/ingest/title_clean.py` L15 `KEEP_TAGS`、L17 `TAG_WORDS`、L55 `clean_title`；`IdentifyService._suggest_one` `identify_service.py` L378 真实调用 `title_clean.clean_title(proposed_title, proposed_author)`，清洗结果回写 `proposed_title`，`title_notes` 并入 `reasons`，`risk` 进入 `IdentifySuggestion.risk`（L52）。
- **本轮 parity 实测**：`KEEP_TAGS` / `TAG_WORDS`（114 词）/ 四个正则 pattern 全等；12 组样例（未识别前缀 / 书名号 / by 作者残留 / 结尾标签括号 / 正文说明括号 / 竖线高风险 / 空简介 / 番外 / 短书名等）建议书名、说明、风险等级 N1↔N2 全等。

| S1 | S2 | S3 | S4 | 结论 |
| --- | --- | --- | --- | --- |
| 已迁 | 已接通（N2 主动接通，超出 N1 未接线基线） | 风险 / 原因在识别建议表展示 | 写回仅落 title/author；clean_title 只在建议层参与，不直接落盘 | 规则语义与风险等级保持对齐 N1 固定快照 |

### 3.5 文件名身份识别引擎（`modules/identify.py` → `ingest/identify.py`）

- **规模与符号对照**：N1 `identify.py` 900 行；N2 `identify.py` 806 行。AST 符号清单：N1 60 个函数 / 类 / 常量，N2 同名 60 个 + 本地 `FileParse`；**N1 独有符号 0 个**。
- **正则 / 字段对照**：大写常量名 N1↔N2 零差异；`VOLUME_RE` / `PART_RE` / 状态 / 更号 / 番外族等正则 pattern 逐项比对零差异；`Identity` 字段（title/author/summary/kind/version_tags/status_tags/quality_tags/volume_label/volume_index/series/confidence/needs_confirm/reasons/candidates/title_source/author_source/completion_source/update_seq/has_extra/suspect_extra/pure_extra）逐字段一致；本地 `_clean_title` 正文一致。
- **服务接通**：`identify_service.py` L372 `identify(filename, parse)`；引擎覆盖书名 / 作者 / 卷册 / 部件 / 状态 / 更号 / 番外 / 独立番外 / 规则名捕获与校验。
- **UI 与写回**：识别建议经 `IdentifyPage` 勾选、标题 / 作者 `QLineEdit` 人工编辑；`apply` 走 `writer.apply_edit`（乐观并发 / 快照 / 审计）。

| S1 | S2 | S3 | S4 | 结论 |
| --- | --- | --- | --- | --- |
| 已迁 | 已接通 | 已可用 | 已验证 | B2-b 批次已过独立复核，本轮不重做；引擎层未发现规则或字段回退 |

### 3.6 正文头部元数据正则层（`modules/parsers/txt.py` L135–164）

- **N1 证据**：`parsers/txt.py` L135 `TITLE_PATTERNS`（「书名：」/ 书名号独立行）、L139 `AUTHOR_PATTERNS`（「作者：」/「某某著」）、L154 `SUSPECT_AUTHOR_RE`（章标题 / 卷号不入作者）、L159 `NOT_A_NAME_RE`（「简介：」等小标题不入作者）、L164 `EXTRA_RE`；`parse_txt` L271 提取 `meta_title` / `meta_author` / `meta_summary` 供识别引擎兜底。
- **N2 证据**：`src/ncm2/library/ingest/metadata.py` `extract_meta` L82–120 仅做 sidecar JSON 取值 + 文件名拆分 + 正文首行标题候选；未迁入上述正文头部标题 / 作者正则族。`identify.py` L132–134 保留 `meta_title` / `meta_author` / `meta_summary` 字段，引擎对应分支 L720–739 仍在，但服务 `_suggest_one` 构造 `FileParse` 时未填这些字段，分支在建议链路中不触发。
- **已迁的相邻能力**：编码探测 `encoding.py::decode_bytes` 已迁；章节识别 `completion.py::analyze_chapters` 已迁（完结扫描使用）。

| S1 | S2 | S3 | S4 | 结论 |
| --- | --- | --- | --- | --- |
| **未迁入（缺口 B）** | 未接通 | 未验证 | 未验证 | 正文头部「书名：」/「作者：」正则兜底在 N2 导入期与建议链路均未落地 |

### 3.7 服务层链路、UI 与受控写回（既有 B2-b / B2-b/2 已过复核，本轮核对）

- **只读建议**：`IdentifyService.suggest` L106–125（三作用域：选中资料 / 单个资料包 / 全部符合条件）；`suggest_summaries` L127–134。
- **受控预览**：`preview` L140–149（书名 / 作者逐本独立草稿）、`preview_summaries` L151–156（简介）。
- **受控应用**：`apply` L162–177、`apply_summaries` L179–261（四态限制、人工修改值重新跑非空 / 与旧简介不同 / 广告残留复核、旧简介快照 + `updated_at` 乐观并发、来源 SHA256 + size 磁盘复核、白名单；拒绝不产生成功记录、不写库）；`undo` L312–315；`summary_scope` L460–472。
- **UI**：`identify_page.py` 三作用域下拉 L143–145；资料勾选；标题 / 作者 / 简介 `QLineEdit` 人工编辑；预览 / 应用按钮真实 `clicked` 信号链；完结扫描范围下拉 L214–216（全部 / 勾选）。
- **观察项（非缺陷，留待后续评估）**：
  1. 简介候选提取固定全量读取（`identify_page.py` L440 `suggest_summaries(None)`），勾选只作用于预览 / 回填阶段；N1 基线也是先批量出候选再弹窗勾选，口径相近。
  2. UI 无独立撤销按钮；服务层 `undo` 存在且有隔离测试覆盖（`test_b2b2_identify_service.py::test_apply_then_undo_persisted`），N1 基线 UI 同样未放撤销按钮。

## 四、四态汇总表

| 功能项 | S1 纯函数 | S2 服务接通 | S3 UI 可用 | S4 写回验证 | 备注 |
| --- | --- | --- | --- | --- | --- |
| byline 文内署名 `extract_author_byline` | 已迁 | 未接通（N1 自身未接线） | 不适用 | 不适用 | 纯函数就绪，链路状态对齐 N1 现状 |
| 正文首段作者兜底 `author_from_body` | 已迁 | **未接通（缺口 A）** | 未验证 | 未验证 | 服务未喂正文样例；N1 由 `library.py:1810` 调用 |
| 规范命名 `sanitize/authors_to_text/build_name/versioned_name/strip_version_tags` | 已迁 | 部分（展示方案） | 展示方案 | 不落盘改名 | 落盘名 / 远端名归 L2/L3 |
| 书名清理建议 `clean_title` + 风险等级 | 已迁 | 已接通 | 已展示 | 建议层参与写回 | N2 主动接通；规则 / 风险与 N1 全等 |
| 文件名身份引擎（卷册 / 部件 / 状态 / 更号 / 番外 / 规则名） | 已迁 | 已接通 | 已可用 | 已验证 | 既有批次已过复核，无回退 |
| 正文头部元数据正则（标题 / 作者 / 疑似作者 / 小标题 / 番外词） | **未迁入（缺口 B）** | 未接通 | 未验证 | 未验证 | 编码探测、章节识别已另行迁入 |
| 简介重提取 / 四态回填 / 人工编辑复核 | 已迁 | 已接通 | 已可用 | 已验证 | 既有 B2-b/2 已过复核 |
| 完结扫描（全量 / 勾选范围 / 受控回写 / 送入待整理） | 已迁 | 已接通 | 已可用 | 已验证 | 既有 B2-b 已过复核 |

## 五、缺口清单与最小完整功能批次建议（仅建议，本轮不开工）

### 缺口 A：正文首段作者兜底未接通（建议批次 A-1，服务层接线为主）

- **现状**：`author_from_body` 纯函数已就绪（`identify.py` L241）；`_suggest_one` 未取正文样例、未调兜底。
- **N1 对照**：`library.py:1810` 文件名无作者 → 扫 `head_sample` 兜底；`author_source` 标「正文首段」。
- **最小施工范围**：复用既有只读 `PreviewService` 通道（与 `_suggest_summary` 取 head 同一口径），在文件名未认出作者时调用 `author_from_body` 兜底；`byline.extract_author_byline` 是否作为第二扫描序兜底需在方案中明确（对齐 N1 基线时可仅保留纯函数不接线）。
- **必须保留**：预览快照 / 旧值快照 / 来源 SHA256 + size 磁盘复核 / 乐观并发 / LibraryWriter / 准入与审计；只读诊断不改正文、不触发清洗落盘。
- **测试要点**：文件名无作者 → 正文首段作者被采纳；正文无署名 → 留空；引文 / 章标题 / 「简介：」不误判；预览 → 应用 → 库内最终状态一致；撤销可读回；全程只读不改正文。
- **边界**：不接 L2 落盘改名、不接云端；不放宽作者合法性校验。

### 缺口 B：正文头部元数据正则层未迁入（建议批次 B-1，纯函数 + 导入期接线）

- **现状**：`TITLE_PATTERNS` / `AUTHOR_PATTERNS` / `SUSPECT_AUTHOR_RE` / `NOT_A_NAME_RE` / `EXTRA_RE` 未迁；导入期 `extract_meta` 缺正文头部标题 / 作者正则兜底。
- **最小施工范围**：先迁纯正则与提取函数到 ingest 层（不新增 DB / 文件 / 网络依赖），再接导入期 `extract_meta`（sidecar JSON 优先，正文头部正则次之）；引擎 `meta_*` 分支已存在，接通后按既有置信度口径产出建议。
- **测试要点**：N1 固定快照 AST / exec 加载规则逐项对照（pattern / flags / 输出）；标题行 / 作者行 / 章标题误判保护 / 小标题误判保护 / 空值与空白 / 边界文本；只读性验证不改库、不改原始文件。
- **边界**：标签抽取、词库持久化、规则浏览页、人工裁决 UI 不在本批。

### 缺口 C：物理落盘名 / 云端稳定名（暂缓，本轮不排期）

- `strip_version_tags`（远端稳定路径）、`versioned_name`（历史版本让位命名）、落盘目录 `sanitize` 命名，对应 N1 `version_update.py` 落盘 / 远端路径与归档目录逻辑；属 L2 本地写回 / L3 云端闭环整体暂缓范围。当前 N2 试用隔离库不做物理改名。

### 缺口 D（测试加固，非业务功能）：快照级对照测试缺位

- **现状**：`test_b2b_recognition_engine.py` / `test_b2b_identify_engine.py` 对 byline / naming / titleclean / 引擎的用例为手写预期值；未像 P2-R2-R1 那样从 N1 固定快照 AST / exec 加载规则逐项对照。本轮手工小样本 parity 全等，但既有套件不具备快照级回归约束力。
- **建议**：后续纯测试加固批次补快照级对照（规则文本 / flags / 输出三对照），不改业务逻辑。

### 观察项 E（UI 口径，后续评估）

- 简介页范围选择（全量 / 勾选）与识别页对齐；识别 / 简介撤销按钮是否在 UI 透出，可在服务层既有 `undo` 基础上评估。

## 六、明确暂缓项（沿用既有口径，本批不施工）

- 标签抽取；词库持久化与编辑 UI；规则浏览页；正文 / 简介落盘、人工裁决、简介重抽回填闭环（已交付的简介回填闭环除外）。
- L2 本地写回闭环、L3 云端闭环；缤纷 S3 继续暂停；书尾垃圾行的正文删除 / 清洗落盘。
- 不解除授权、审计、PolicyGate、PathGuard、fail-closed；不连接 N1 正式库、正式资料目录或云端。

## 七、本轮未触碰与留证

- 源码、测试、台账业务数据零改动；仅产出本盘点报告及配套记录文档。
- 环境：vm Linux offscreen；未做 Windows 实机测试，相关结论不冒充 Windows 验收。
- 停在待 ChatGPT 独立复核；复核通过前不启动缺口 A / B / D 任一施工批次。
