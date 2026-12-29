# NCM2-P3-B-2 · G2 简介/标签批量重抽编排 + G7 后台完结扫描任务化 · 交付说明

> 开工基线：NCM2 主线 HEAD `e399bf3be97a0d962f6e57bf9492f6fbe8519d6e`（= `origin/main`，开工前 `git fetch` 核对一致，工作区除 `__pycache__/`、`dev/`、`logs/` 外干净）。
> NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207，快照 `_tmp-ncm1-source-audit/source/novelcloud/modules/`）。
> 批次归属：P3-4 只读盘点建议的第二批 G2 + G7；本批为服务层编排闭环，不接新 UI、不接云端。

## 一、结论（证据优先）

### 1. G2 简介 / 标签批量重抽编排已闭环

- 新增独立服务 `library/reextract_service.py`，在 B1 迁入的 `tag_taxonomy.summary_of` / `extract_tags` 纯函数之上对接隔离库真实资料，形成「逐本只读候选 → 受控预览 → 用户确认后受控写回」闭环，未改动既有 `IdentifyService` 简介回填链路，避免回归。
- 范围：支持选中范围（显式 book_ids）与全部符合条件范围（缺省：旧简介非空且仍带广告线索，对齐 N1 `IntroCleaner.candidates`）。
- 候选展示：逐本给出旧简介 / 新简介、旧标签 / 新标签、简介判定状态、标签状态与跳过原因；扫描全程不落库、不动文件。
- 受控写回：
  - 写回统一走 `LibraryWriter.apply_edit`（`METADATA_WRITE`、`ProtectedOperationEntry`、`PolicyGate`、审计、乐观并发复核），不另造平行写入通道；
  - 简介候选四态判定沿用 `intro_clean.judge`：`empty / same / still_ad` 不得覆盖，仅 `changed` 可写；
  - 标签默认保护已有非空 / 人工编辑结果：已有非空标签未显式选择覆盖时，标签字段跳过、只回填简介；`override_tags=True` 才纳入标签候选；
  - 写回前重新从当前来源复核候选状态与来源身份（SHA256 / 字节数 / updated_at / 旧简介 / 旧标签快照）；来源变化、资料并发变化、候选无变化、候选无效一律拒绝或跳过，单本失败不伪装整批成功。
- 标签序列化复用既有 `library.tags`（`parse_tags` / `serialize_tags` / `merge_groups`），未另造标签存储格式。

### 2. G7 后台完结扫描任务化闭环（既有链路补齐核对）

- 后台扫描复用既有 `CompletionScanService` 只读扫描逻辑，经任务中心 `completion-scan` handler 统一入口调度，不另建平行任务系统；扫描只生成完结建议，**不自动修改 `books.completion`**。
- 用户逐本确认后，`CompletionBatchService.apply` 一律委派 `PendingService.confirm_completion` 受控写回；三值白名单校验、人工覆盖 `override` 标记、剩余原因 `reasons_after` 重算、审计前置与事务闭环保持既有口径不变。
- 任务取消、失败、重试（`bump_attempts`）、结果落库与详情回看复用既有任务中心（`TaskRepository` / `TaskScheduler`）能力；扫描结果持久化，重启新会话可回看且与资料状态一致。

## 二、本批实际改动

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/library/reextract_service.py` | 新增 G2 批量重抽服务：只读候选扫描、受控预览、白名单快照、受控写回（简介 + 标签，默认保护已有标签）、来源指纹 / 旧值 / updated_at 复核、逐本结果记录 |
| `tests/test_ncm2_p3_b2_reextract_completion.py` | 新增 21 例：G2 只读候选 / 简介+标签写回 / 标签保护与覆盖 / 相同·空·广告残留拒绝 / 白名单缺失·越界拒绝 / 旧简介并发变化 / 来源变化 / 部分成功 / 人工编辑广告拒绝 / 重启一致 / 门禁未装配 fail-closed；G7 只读三值建议 / 确认写回 / 人工覆盖标记 / 入待整理 / 未知资料不崩溃 / 任务结果重启持久化 |

> 本批未改动 `IdentifyService`、`CompletionBatchService`、`CompletionScanService`、`PendingService`、`writer.py`、`tags.py` 既有业务逻辑；G7 仅在既有链路上补齐隔离验收测试。

## 三、N1 → N2 功能映射

### G2 `modules/intro_clean.py`（N1 IntroCleaner）→ `library/reextract_service.py`

| N1 行为 | N2 落点 | 状态 |
| --- | --- | --- |
| `candidates()`：非删除、简介非空且 `_has_ad` 的书 | `ReextractService.scan()` 缺省范围过滤 | 口径对齐；显式选中范围不过滤 |
| `_source(book_id)`：本地路径优先 → 归档 ZIP 成员 | 复用 `PreviewService` 只读回读；归档 / 云端本批不提供重抽 | 本地闭环对齐；归档跳过记差异 |
| `re_extract`：`read_head` → `summary_of(clean_head(text), 300)` | `tag_taxonomy.summary_of(head)` | 对齐；截取上限 300 不变 |
| 标签候选：`as_json(extract_tags)`（N1 `library.py:2565-2570/2993-2994`） | `tag_taxonomy.extract_tags(head, original_name)` + `tags.serialize_tags` | 纯函数 B1 已迁入，本批接入编排 |
| `_judge(old, new)` 四态 `changed/same/empty/still_ad` | `intro_clean.judge`（既有纯函数） | 对齐；非 changed 不得覆盖 |
| `preview(limit)`：候选对照不回填 | `ReextractService.preview()` / `ReextractCandidate` | 只读对照，不落库 |
| `apply_selected(book_ids, progress)`：后端重判非 changed 跳过 | `ReextractService.apply()` 写回前重新复核状态 / 指纹 / 旧值 / updated_at | 对齐；逐本成功 / 跳过 / 失败记因 |
| 人工编辑保护、已有非空字段不覆盖 | 标签默认保护，显式覆盖才写；简介人工修改候选重判 | 对齐 N1 保守口径 |

### G7 `modules/completion_scan.py`（N1 scan / apply_results / send_to_pending）→ 既有 N2 链路

| N1 行为 | N2 落点 | 状态 |
| --- | --- | --- |
| `target_books` / `scan` 只读建议 | `CompletionScanService.scan` / `scan_one` | 既有；三值建议 + 证据行 |
| `apply_results` 逐本确认落库 | `CompletionBatchService.apply` → `PendingService.confirm_completion` | 既有；委派受控链路 |
| `send_to_pending` 入待整理 | `CompletionBatchService.send_to_pending` → `PendingService.mark_pending` | 既有 |
| 建议集 `SUGGEST_DONE/MAYBE_DONE/...` 与可写白名单 | `completion_signals.WRITABLE` / `BROKEN` 既有口径 | 本批不改三值语义 |
| 人工覆盖、原因重算、审计闭环 | `confirm_completion` 内既有实现 | 既有，未改动 |

### 未迁入（本批边界外）

| N1 调用链 | 现状 |
| --- | --- |
| G2 结果接入新 UI 批量勾选页 | 服务层已就位；UI 接线属后续批次，本批未新增或改动 UI |
| 导入期入库时自动 `extract_tags` / `summary_of` | 纯函数就位；导入链路后续批次接 |
| 归档包内条目 / 云端副本重抽 | 本批仅本地当前版本；无可核验凭据记跳过 |

## 四、资源口径台账

| 项 | 口径 |
| --- | --- |
| 单本资料文件打开次数 | G2 每本候选由 `PreviewService.preview` 单次只读回读（头 + 尾样例）；既有 `IdentifyService.suggest` 整体文件打开次数仍为 1，本批未改动 |
| 简介截取上限 | 300 字符（`summary_of(limit=300)`，N1 原值未改） |
| 章节标题 / 尾部 / 头部边界 | 沿用 P3-3 既有口径：末 20 章标题、尾部 2000 字符、头部 800 字符，本批未改 |
| 标签存储 | 复用既有 `tags` JSON 结构；写回走并集合并语义，未新增标签上限 |
| 编码兼容 | 不引入新编码探测；解码沿用既有 `decode_bytes`，候选顺序不变 |

## 五、安全边界与 fail-closed 门禁

- 写回统一经 `METADATA_WRITE`、`ProtectedOperationEntry`、`PolicyGate`、审计、Writer 与乐观并发复核；审计不可用、授权不成立、来源指纹无法确认时 fail-closed，不产生落库副作用。
- 预览与实际写回使用同一批用户明确确认的范围（白名单快照）；不以当前列表 / 查询结果冒充已确认集合。
- 不绕过 PathGuard / read_policy；未扩大正式环境权限；未连 N1 正式库、正式资料目录或真实云端；缤纷 S3 继续暂停；RAR / 7z / EPUB / PDF / MOBI / AZW 等格式保持 unsupported。
- 未自动覆盖已有标签 / 来源平台；未新增批量回填、清洗、重抽任务；未新增或改动 UI；未解除任何生产安全门禁，不改变生产授权挂账状态。
- 新服务依赖：`sqlalchemy`（只读查询）、既有 `models / tags / intro_clean / tag_taxonomy / orm / writer` 与既有安全类型；无网络 / 子进程 / 写文件调用。

## 六、测试要点（隔离夹具）

- G2：空候选、相同候选、广告残留、人工编辑保护、来源文件变化、数据库并发变化、部分成功、取消（扫描 cancel_check 沿用既有）、门禁未装配 fail-closed；标签默认保护与显式覆盖两条路径；重启重读一致。
- G7：扫描只读不改库；三值建议；人工覆盖标记；确认写回经 `confirm_completion`；入待整理委派；未知资料不崩溃；任务结果持久化、重启回看一致。
- 真实链路：调用真实 Writer / 准入 / 审计 / 任务中心，不只调私有函数；既有 N1 固定 SHA 对照套件（B1）与全量回归继续保留。

## 七、Windows 未测项

- 本批在 vm Linux（Python 3.12.11，`QT_QPA_PLATFORM=offscreen`）执行；无 Windows 实机，未在 Windows 跑 pytest。2 skipped 为既有 Windows 专用用例，Linux 按设计跳过。服务层无平台相关 API，Windows 行为差异留待后续实机回归覆盖。
