# B1 档 1 · 待整理识别整理补强（只读）交付说明

> 基线：NCM2 `d80cd82db29c489c3c7585c8e7dafe4a2bb2109e`（= `origin/main`，开工前工作区干净，仅既有未跟踪 `dev/`、`logs/`）。
> NCM1 固定审计基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207）。
> 性质：迁入 NCM1 待整理识别能力的**只读部分**——(A) 原因九类细分归类；(B) 完结扫描只读建议。**本轮不执行任何自动元数据写回**：不调 Writer、不改 DB Schema、不做分类回填、不做 A17/D9 重识别应用。
> 状态：停在待 ChatGPT 独立复核。未连正式库 / 正式资料目录 / 真实云端，缤纷 S3 继续暂停。
> 边界声明：本批完成只代表只读识别建议能力迁入，**不代表分类回填或完结状态自动写回已经完成**；勾选回写、不确定/残缺截断送待处理（`apply_results` / `send_to_pending`）留档 2。

## 一、开工基线与依据

- 开工前 `HEAD = origin/main = d80cd82`，工作区干净；未回退旧基线，未覆盖 P02-J.1-R1、D8-7-R1 等已合入内容。
- 直接对照 NCM1 固定快照 `_tmp-ncm1-source-audit/source/novelcloud/`：
  - `modules/reasons.py`（九类枚举、`split_reasons` / `category_of` / `categories_of` / `summarize` / `short_note` / `scan_kind`）；
  - `modules/completion_scan.py`（结尾信号识别、细粒度档位、`WRITABLE` / `BROKEN`、本地→归档→云端取尾顺序）。
- 判定口径约束：完结三值建议复用 NCM2 既有 `ingest/completion.py` `detect_completion`，不另造一套互相冲突的完结判断；NCM1 结尾信号只作线索留痕。

## 二、功能 A：待整理原因九类细分归类（只读）

### 2.1 落地位置

- 新增 `src/ncm2/library/reasons.py`：逐字对齐 NCM1 九类枚举取值与固定排序，移植 `split_reasons` / `category_of` / `categories_of` / `summarize` / `short_note` / `scan_kind` 自由文本语义；新增 `categories_for_markers(markers)` 把 NCM2 五类结构化标记映射到九类。
- `library/models.py`：`PendingItem` 增加只读派生字段 `reason_categories`（不落库、不改原始标记）。
- `library/pending_service.py`：`_build_item` 经 `reasons.categories_for_markers` 填充派生归类；原始 `reasons` 标记原样保留。

### 2.2 NCM1 九类 ↔ NCM2 五类结构化标记逐项映射表

NCM1 固定排序（`ORDER`，版本差异在书名待定之前）：作者缺失 → 版本差异 → 书名待定 → 状态冲突 → 文件名/编码 → 疑似番外 → 残缺/截断 → 疑似重复 → 其他原因。

| NCM1 九类（取值） | NCM2 结构化标记（`models.PENDING_REASON_*`） | 映射决策 |
|---|---|---|
| 作者缺失 | `PENDING_REASON_AUTHOR`（作者待补） | 直接映射 |
| 版本差异 | **无直接结构化来源** | `PENDING_REASON_CANDIDATE` 只表示资料处于候选待决议状态，不单独证明版本差异；**B1-R1 修正**：不再凭候选状态归入本类 |
| 书名待定 | `PENDING_REASON_TITLE`（书名待定） | 直接映射 |
| 状态冲突 | `PENDING_REASON_COMPLETION`（完结状态待核） | 直接映射 |
| 疑似重复 | **无直接结构化来源** | 同上，候选标记不证明疑似重复；**B1-R1 修正**：不再凭候选状态归入本类 |
| 其他原因 | `PENDING_REASON_OTHER`（其他）；**通用 `PENDING_REASON_CANDIDATE` 候选标记**；以及**未知/无法识别标记** | 候选标记无具体原因证据，无其他可靠证据时随空口径落其他原因；未知标记不猜类别，落其他原因；原始标记由调用方保留供检查 |
| 文件名/编码 | **无直接结构化来源** | 列入 `CATEGORIES_WITHOUT_MARKER`，本批不从书名/简介/正文关键词反推 |
| 疑似番外 | **无直接结构化来源** | 同上，不据关键词反推 |
| 残缺/截断 | **无直接结构化来源** | 同上，不据关键词反推 |

映射口径：
- 一条资料可命中多个类别；相同类别去重；输出顺序严格按 NCM1 `ORDER`。
- 空输入（无标记）归「其他原因」，与 NCM1 空原因口径一致。
- 不把自由文本或猜测关键词当成真实结构化标记；不扩展九类枚举，不新增同义类别。
- 上表「无结构化来源」各类在 NCM2 五类标记中无对应事实，**不伪造等价关系**；待后续有结构化来源再接入。
- **B1-R1 修正说明**：核对候选链路后确认，当前标记层没有能区分版本差异 / 疑似重复的独立字段（候选摘要 `match_basis`、版本 `relation/basis` 不在本函数标记输入范围内）；故通用候选统一落其他原因，不新增数据库字段、不解析自由文本、不改原始标记。

## 三、功能 B：完结扫描只读建议

### 3.1 落地位置

- 新增 `src/ncm2/library/ingest/completion_signals.py`：移植 NCM1 信号常量与 `classify()`（收束语 / 作者收尾语 / 末章标题 / 番外跳过 / 截断 / 连载更号正则；细粒度档位 `已完结 / 疑似已完结 / 疑似正文已完(末章番外) / 疑似残缺 / 疑似截断 / 疑似短篇完本 / 仍未知 / 读不到结尾`；`WRITABLE` / `BROKEN` 集合）。保守裁剪：站点广告/署名剥除只保留本模块正则口径，**不接** NCM1 adlexicon / adclean 谐音拆字群号表。
- 新增 `src/ncm2/library/completion_scan_service.py`：`CompletionScanService(db, paths)`，候选范围为当前版本、`completion ∈ {未完结, 未知}`，一本一行；路径先经 `PathGuard` 复核；仅扫描本地可安全读取的 TXT；读取有界（>2MB 取尾 400KB）；`decode_bytes` 解码；`detect_completion` 出三值、`analyze_chapters` 出章节证据。
- 新增 `src/ncm2/library/completion_scan_handler.py`：注册任务类型 `completion-scan`；参数 `{"book_ids": [...]}`（可选，缺省扫全部候选）；进度经 `repo.update_progress`，取消轮询 `CANCEL_REQUESTED`；返回 summary / results / counts。只读，不经受保护副作用授权绑定（与入库/归档 handler 不同）。
- `library/models.py`：`SCAN_SUGGEST_FINISHED / UNFINISHED / UNKNOWN` 常量与冻结 `CompletionScanResult` dataclass。
- 装配：`ui/app.py` 实例化扫描服务并注册 handler；`main_window.py` 透传 `scan_service`；`pending_page.py` 待整理列表行追加「归类：…」展示，新增「完结扫描建议（只读）」按钮与只读结果列表（建议 / 信号 / 证据位置 / 未知原因）。

### 3.2 NCM1 结尾信号 ↔ 三值建议对照证据

三值收口：**先**以 NCM2 `detect_completion` 三值为基准，NCM1 细粒度档位只在「已完结」一侧作为充分性佐证。

| `detect_completion` 三值 | NCM1 `classify` 档位 | 扫描建议 | 说明 |
|---|---|---|---|
| 已完结 | ∈ `WRITABLE`（已完结 / 疑似已完结 / 疑似短篇完本 / 疑似正文已完(末章番外)） | **已完结** | 三值确认 + NCM1 信号充分 |
| 未完结 | 任意 | **未完结** | 明确未完结证据 |
| 已完结 | ∈ `BROKEN`（疑似残缺 / 疑似截断）或不在 `WRITABLE` | **未知** | 三值与信号不一致 / 证据冲突或不充分，待人工核对 |
| 未知 | 任意 | **未知** | 无可靠证据 |
| —（读不到 / 路径失效 / 守卫拒绝 / 目录 / 格式不支持 / 编码失败 / OSError） | — | **未知**，`readable=False` | 记录具体未知原因，不猜测 |

判定原则落实：
- 不自行创造置信度百分比或未经 NCM1 证据支持的阈值；`classify` 返回的置信度只留痕、不进入三值判定。
- 不自动修改 `books.completion`，不改标题/标签/简介/其他元数据；不触发清洗、归档、覆盖、删除。
- 扫描范围差异：NCM1 `read_tail` 按 本地 → 归档 → 云端挂载盘 取尾；NCM2 当前 ORM 下归档包内条目、云端位置无可核验凭据，本批**安全跳过**并在结果 `reason` / `tail_source` 记差异；RAR / 7z / EPUB / PDF 等继续维持 unsupported，不进入扫描。

### 3.3 任务调度与 UI

- 扫描经既有 `TaskScheduler.register("completion-scan", ...)` 接入，未新建绕过任务中心的后台线程或隐蔽定时任务。
- 任务状态、进度、成功 / 失败 / 取消来自真实执行结果；未用 Mock 任务或伪造进度。
- 结果先在只读列表展示，不触发任何 Writer 写回；用户可查看建议、证据位置与未知原因。
- 既有待整理列表与决议流程未被破坏。

## 四、本批实际改动清单

### 4.1 新增源码

- `src/ncm2/library/reasons.py`
- `src/ncm2/library/ingest/completion_signals.py`
- `src/ncm2/library/completion_scan_service.py`
- `src/ncm2/library/completion_scan_handler.py`

### 4.2 修改源码（只读接线）

- `src/ncm2/library/models.py`：`PendingItem.reason_categories`；`SCAN_SUGGEST_*` 常量；`CompletionScanResult`。
- `src/ncm2/library/pending_service.py`：填充派生归类。
- `src/ncm2/ui/app.py`：服务实例化 + handler 注册 + 主窗口透传（保留原 CRLF 混合行尾，仅 +11 行）。
- `src/ncm2/ui/main_window.py`：`scan_service` 入参与透传。
- `src/ncm2/ui/pages/pending_page.py`：归类展示行、扫描按钮、只读结果列表。

### 4.3 新增测试

- `tests/test_reasons_b1.py`（16 例，参数化展开）
- `tests/test_completion_scan_b1.py`（11 例）
- `tests/test_ui_pending_scan_b1.py`（1 例，offscreen）

### 4.4 明确未改

- 不改 Writer、ORM、Gateway、DB Schema、Cloud；不执行分类回填、A17/D9 重识别应用；不启动广告 C2/C3/C4/C5、A26 后续回填、D11、E1–E4、FTS、watcher、定时任务。
- 未削弱授权、审计、锁、路径守卫、fail-closed；RAR/7z/EPUB/PDF 继续 unsupported。

## 五、测试与证据

### 5.1 覆盖对照任务书第六节

| 要求覆盖项 | 对应用例 | 结果 |
|---|---|---|
| 九类枚举逐项核对；固定顺序 | `test_reasons_b1.py` | 通过 |
| 一条原因命中多类；重复类别去重；顺序对齐 NCM1 | `test_reasons_b1.py` | 通过 |
| 空原因及异常输入（None / 空串） | `test_reasons_b1.py` | 通过 |
| NCM2 五类标记实际映射；未知标记不伪造类别 | `test_reasons_b1.py` | 通过 |
| 三值判断所有分支（完结/未完结/未知） | `test_completion_scan_b1.py` | 通过 |
| 多种结尾信号；信号冲突 | `test_completion_scan_b1.py` | 通过 |
| 空文件 / 读取失败 / 路径失效 / 不支持格式 / 路径守卫拒绝 | `test_completion_scan_b1.py` | 通过 |
| 任务取消与真实失败状态；调度器真实跑通到 SUCCEEDED 并核验 counts | `test_completion_scan_b1.py` | 通过 |
| 扫描前后 DB 完结字段、文件字节与数量不变 | `test_completion_scan_b1.py` | 通过 |
| 真实隔离资料经扫描服务与任务调度链路（非独立函数） | `test_completion_scan_b1.py` | 通过 |
| UI 归类展示 + 只读扫描 + 扫描后 completion 仍未知 | `test_ui_pending_scan_b1.py` | 通过 |

### 5.2 测试结果（Linux）

- **Linux 定向**：55 passed（本批 28 例 + 既有 pending / ui_pending 回归 27 例）。见 `stage2d-impl_B1_待整理识别只读_Linux定向_result.txt`。
- **Linux 全量**：1686 passed, 2 skipped, 0 failed（基线 1658 + 本批 28）。见 `stage2d-impl_B1_待整理识别只读_full_regression.txt`。
- **Windows / NTFS**：**未运行**，见 `stage2d-impl_B1_待整理识别只读_windows_未运行记录.txt`；Linux 结果不替代 Windows 验证。

### 5.3 扫描前后不变性证据

- `test_completion_scan_b1.py` 用例在扫描前快照候选书 `completion`、文件字节与文件数量，扫描后逐项复核完全一致；扫描服务不持有 Writer / 归档 / 清洗 / 云端入口。

## 六、交付链记录

- 基线 HEAD：`d80cd82db29c489c3c7585c8e7dafe4a2bb2109e`（= `origin/main`）。
- 源码 / 测试 / 台账提交：`2d944e93519287449c479108bb86cf8d0717bbb2`（父 = 基线 `d80cd82`）。
- Raw 指纹核验记录提交：`5819a03ba11d3adc2010f1e0938504227c71c516`（父 = 台账提交 `2d944e9`）。
- 收口笔：本说明回填交付链 SHA，无业务改动；最终 HEAD 以 `git rev-parse HEAD` / `git rev-parse origin/main` 为准。
- Raw 核验见 `stage2d-impl_B1_待整理识别只读_Raw指纹核验记录.md`。
- 父子关系：`d80cd82（基线）→ 2d944e9（源码/测试/台账）→ 5819a03（Raw 记录）→ 收口笔（本说明回填）`。

### 6.1 B1-R1 候选标记归类修正（后续收口）

- R1 基线：`a59f850d1dd7a879135c1563a4792643e207ccbe`（= `origin/main`，B1 收口笔）。
- R1 修正：通用候选标记不再映射版本差异 / 疑似重复，无其他可靠证据时落其他原因；详见 §2.2 映射表与 `stage2d-impl_B1-R1_候选标记归类修正_*` 台账。
- R1 提交：`581c44c2d522b00ae953c375c30fbf846b51440b`（父 = `a59f850`）；最终 HEAD 以 `git rev-parse HEAD` / `git rev-parse origin/main` 为准。
- R1 测试：Linux 定向 56 passed；全量 1687 passed / 2 skipped / 0 failed；Windows / NTFS 未运行。

## 七、未迁入 / 留档 2 项（如实挂账）

- 勾选后把建议写入 `books.completion`、不确定 / 残缺截断送待处理（`apply_results` / `send_to_pending`）。
- A08 分类回填、A17/D9 重识别对照；归档包内条目与云端位置的扫描取证。
- 文件名/编码、疑似番外、残缺/截断三类在结构化标记来源齐备前，不由关键词反推归类。
