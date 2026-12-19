# NCM 2.0 第二阶段 · 批次 B 交付说明（本地资料整理与安全写回）

- 分支：`feat/ncm2-base`
- 上游基线：批次 A 本地只读浏览版本；M0–M6 基础层
- 本批结果：**196 passed / 1 skipped**（本批新增 24 个用例：`test_writer_metadata.py` 17、`test_writer_batch_task.py` 2、`test_ui_b5.py` 5；1 skipped 为符号链接权限自动跳过，与本批无关）
- 范围：整理操作预览（不落库）、单条资料本地编辑、有限范围批量整理、操作记录与受控撤销、UI 集成与全量验证
- 安全边界：所有隔离库写回经 M5b 统一执行入口；批量任务经 M6 任务中心；未接入云端写入/上传/删除/回收站/归档替换/正式数据迁移

## 1. 开工前事实核对（B0，依据旧版 v0.4.207 真实源码）

字段与规则均取自旧版源码，未凭界面文字臆造；新旧字段含义不一致处先记录差异，未擅自映射。

| 项 | 旧版依据 | 本批口径 |
|---|---|---|
| 可编辑字段 | `modules/library.py` `update_book_info`：`title` strip 后 `[:255]`、`author` 经 `clean_author` 后 `[:255]`；`summary` `[:2000]` | 白名单 `title / author / completion / tags / summary / rating` |
| 完结状态 | `modules/library.py` `set_completion`；`constants.py` 三枚举 | `已完结 / 未完结 / 未知`，取值非法即拒绝 |
| 人工分级 | `modules/library.py` `set_rating`：`rating not in (0,2,3) → 0`；注释明确「1=待删是程序判定的处置标记，人工不改这个档」 | 人工仅 `0=未评 / 2=普通 / 3=重点`；`1=待删候选` 不开放给人工 |
| 标签结构 | `db/models.py` Book.tags、`modules/tagging.py`：JSON `[{"g": 分组, "t": 标签}]` | 保留同一 JSON 结构，不改逗号字符串；解析容错缺 `g` / 纯字符串 |
| 不开放字段 | `series`、`source_platform` 旧版无人工入口（导入/识别阶段写入）；`update_seq/update_source` 连载专题；`confirmed/needs_confirm/title_flagged/author_pending/body_cleaned` 确认/清洗专题；`book_id` 主键、`created_at` 身份时间戳 | 本批不开放；适配器侧二次白名单兜底，越权字段一律剔除 |

## 2. 修改 / 新增文件清单

### 新增源码

| 文件 | 职责 |
|---|---|
| `src/ncm2/library/validation.py` | 可编辑字段白名单、纯函数校验/归一化：标题非空 ≤255、作者清洗、完结枚举、简介 ≤2000、人工分级三档；`filter_editable` 剔除非白名单字段。不访问数据库、不依赖 Qt |
| `src/ncm2/library/tags.py` | 标签解析 / 容错 / 归一化 / 序列化 / 文本回填 / 集合相等；保留旧版 JSON 结构；新标签分组记「其他」 |
| `src/ncm2/library/writer.py` | `LibraryWriter` 业务编排：预览（只读不落库）、单条/批量写回、受控撤销、记录查询。数据访问与 UI 分离，不导入任何 Qt 组件 |
| `src/ncm2/core/metadata_gateway.py` | `MetadataGateway` 受保护元数据写适配器：事务内存在性 + 乐观并发核验 + 白名单兜底 + 落库 + 写操作记录；受控撤销比对 after 快照。与本地文件适配器同一套装配锚点/装配凭证/单次执行凭证闭环；ORM 与白名单方法内局部导入以解循环依赖 |
| `src/ncm2/ui/dialogs.py` | `EditBookDialog`（表单 → 预览差异 → 保存前再预览核验 → 经 writer 写回，失败弹原因不显假成功）、`BatchEditDialog`（选操作类型/取值 → 预览选中差异 → 确认才提交任务） |
| `src/ncm2/ui/pages/records_page.py` | 操作记录页：只读留痕表格 + 受控撤销入口（仅成功且未撤销记录可撤销） |

### 修改源码

| 文件 | 改动 |
|---|---|
| `src/ncm2/security/permit.py` | 追加独立许可枚举 `METADATA_WRITE`（不改动既有 `READ_ONLY_QUERY / REMOTE_DOWNLOAD / WRITE / DESTRUCTIVE`） |
| `src/ncm2/security/entry_point.py` | 入口构造增加可选 `database`；`METADATA_WRITE` 分流（不走文件路径守卫，目标即 book_id，存在性/并发由适配器事务内核验）；`_dispatch` 追加 `update / undo` 动作；`MetadataGatewayError` 归入 failed |
| `src/ncm2/library/orm.py` | 追加 `metadata_op_records` 操作记录表映射与状态常量 |
| `src/ncm2/library/models.py` | 追加 `BookChange / FieldChange / PreviewResult / OpRecordView` 与操作类型/状态常量 |
| `src/ncm2/library/__init__.py` | 导出 writer / validation / 新数据模型 |
| `src/ncm2/context.py` | `attach_protected_entry(database=None)` 把隔离库传入入口装配元数据适配器 |
| `src/ncm2/db/database.py` | 会话层进程内重入锁串行化（调度工作线程与主线程并发会话时避免 pysqlite 连接被多线程并发取用）；`SCHEMA_VERSION` 3 → 4（新表 `metadata_op_records`） |
| `src/ncm2/ui/app.py` | 装配 writer / 任务仓储 / 调度器并传入主窗口 |
| `src/ncm2/ui/main_window.py` | 可选 writer/repo/scheduler 接线、操作记录页、详情编辑信号、批量整理提交；批量任务参数（含待改取值 draft）持久化进任务记录，handler 自包含执行 |
| `src/ncm2/ui/pages/library_page.py` | 行内复选框、「编辑选中」「批量整理」入口、`batch_requested` 信号 |
| `src/ncm2/ui/pages/detail_page.py` | `edit_requested` 信号 + 「编辑信息」按钮；标签回填为文本而非裸 JSON |
| `src/ncm2/ui/pages/__init__.py` | 导出 `RecordsPage` |
| `main.py` | 入口注释口径更新为批次 A 只读 + 批次 B 本地整理写回 |

### 新增测试

| 文件 | 用例数 | 覆盖 |
|---|---|---|
| `tests/test_writer_metadata.py` | 17 | 预览描述差异不落库、非法标题拒绝、不存在、未变更标记 skipped、批量预览计数、非白名单字段剔除、写回经入口且读者读到真实值、待删候选档拒绝、不存在拒绝、乐观并发冲突拒绝、无许可拒绝、适配器未装配拒绝、记录与实际变更一致、撤销恢复 before 快照、后续修改后撤销被阻止、重复撤销拒绝、空库兜底 |
| `tests/test_writer_batch_task.py` | 2 | 批量任务逐条经入口、部分失败（不存在对象被标记且无记录）不牵连其余、进度/结果落仓储；预览后取消不落库 |
| `tests/test_ui_b5.py` | 5 | 导航含记录页、编辑对话框保存后库与记录一致、记录页撤销恢复、批量对话框提交任务并成功（进度 2/2）、只读刷新不写库 |

### 证据

- `docs/stage2b_pytest_result.txt`：全量 pytest 原始日志（196 passed / 1 skipped）
- `docs/stage2b_shots/`：真实 windows 平台启动截图 6 张（见第 5 节）

## 3. 核心接口与调用关系

### 业务编排 `LibraryWriter(db: Database, entry: ProtectedOperationEntry | None)`

- `preview_edit(book_id, draft) -> BookChange`：只读核验 + 字段差异 + 存在性/并发快照，不落库
- `preview_batch(book_ids, op_type, draft) -> PreviewResult`：逐本只读预览，只核对传入 book_id，不默认全库
- `apply_edit(book_id, draft, *, op_type, task_id) -> ExecutionResult`：重新取快照 → 签发 `METADATA_WRITE` 许可 → 入口分发；适配器事务内再核验
- `apply_batch(book_ids, draft, op_type, *, task_id, on_progress) -> list[dict]`：逐条经入口写回，单条失败不影响其余；返回每条 `ok / outcome / reason / changed`
- `undo(op_id, *, task_id) -> ExecutionResult`：核验记录与现状后恢复 before 快照；后续已修改则阻止覆盖
- `list_records(book_id=None) -> list[OpRecordView]`、`get_record(op_id)`、`editable_fields() -> frozenset`

### 数据模型（纯结构，不依赖 Qt）

- `BookChange`：`book_id / title / changes(FieldChange...) / status(ok·invalid·not_found·conflict·skipped) / reason / expected_updated_at`
- `FieldChange`：`field / before / after`
- `PreviewResult`：`op_type / entries / total / ok_count / invalid_count / conflict_count / not_found_count`
- `OpRecordView`：`op_id / op_type / book_id / title / status / reason / field_changes / task_id / created_at / undone_at`，`can_undo = status==ok 且未撤销`

### 安全与任务接线

- `MetadataGateway.update_book(ticket, payload)`：事务内更新 + 落 `metadata_op_records`；`apply_undo(ticket, payload)`：after 比对通过后恢复 before 快照并写新 undo 记录
- 入口 `execute(permit, OperationKind.METADATA_WRITE, target, payload, subject=...)`；`payload.action` ∈ `update / undo`
- 批量任务：主窗口 `_submit_batch` 把 `{ids, op, draft}` 提交 M6 调度器（任务类型 `batch-metadata`）；handler 从任务记录参数读取 `draft`，调 `apply_batch` 并经仓储落进度；不依赖进程内闭包保存取值

## 4. 数据库字段 / 表变更说明

- 新表 `metadata_op_records`（仅隔离库建表，不触碰正式库）：

| 列 | 类型 | 说明 |
|---|---|---|
| `op_id` | String(64) PK | 操作 ID（撤销记录另生成 `undo_op_id`） |
| `op_type` | String(32) 索引 | `edit_single / batch_completion / batch_rating / batch_tags / undo` |
| `book_id` | String(32) 索引 | 关联资料 ID |
| `title` | String(255) | 留痕时资料标题 |
| `field_changes` | Text | 字段级 before/after JSON |
| `before_json` | Text | 可编辑字段整行快照（撤销比对用） |
| `after_json` | Text | 写回后快照 |
| `status` | String(16) 索引 | `ok / failed / skipped` |
| `reason` | Text | 失败/跳过原因 |
| `task_id` | String(64) 可空索引 | 关联 M6 任务 |
| `expected_updated_at` | DateTime 可空 | 乐观并发快照 |
| `undone_at` | DateTime 可空 | 撤销时间，非空即已撤销 |
| `created_at` | DateTime | 操作时间 |

- `books` 表本批**未新增列**；批次 A 子集映射沿用既有列。写入标题/作者时，`sort_title / sort_author` 回退填充原始列；真实拼音排序键归后续索引专题。
- `SCHEMA_VERSION` 由 `3` 升至 `4`。隔离库为全新/空库，`create_all` 自动补建新表，无需迁移脚本；正式库未读未写。
- 事务一致性：单条写回与操作记录在同一适配器事务内落库；单条失败回滚，不留半成品。

## 5. 测试与验收对照

| 验收场景 | 覆盖用例 |
|---|---|
| 单条正常编辑 | `test_apply_edit_writes_through_entry_and_reader_reflects` |
| 编辑后库内实际值正确 | 同上（读者读到真实值） |
| 编辑后列表/详情同步刷新 | `test_edit_dialog_preview_then_save_updates_library` |
| 非法字段值被拒绝 | `test_preview_invalid_title_rejected`、`test_apply_edit_rating_candidate_rejected` |
| 不存在资料 ID 正确处理 | `test_preview_not_found`、`test_apply_edit_not_found` |
| 编辑期间记录冲突 | `test_apply_edit_conflict_rejected_by_gateway` |
| 取消预览不写入 | `test_preview_batch_counts_statuses`（预览不落库）、`test_batch_preview_then_cancel_writes_nothing` |
| 确认后才写入 | `test_apply_edit_writes_through_entry_and_reader_reflects`、`test_edit_dialog_preview_then_save_updates_library` |
| 批量修改多个不同资料 | `test_batch_task_runs_selected_books_with_partial_failure` |
| 批量部分失败不隐瞒结果 | 同上（不存在对象 `ok=False / outcome=denied`，其余照常） |
| 标签结构兼容 | `test_apply_edit_writes_through_entry_and_reader_reflects`（tags JSON 序列化） |
| 操作记录与实际修改一致 | `test_record_matches_actual_change` |
| 单条失败不留半成品 | 事务回滚；`test_metadata_adapter_not_assembled_denied` 适配器未装配拒绝 |
| 撤销成功 | `test_undo_restores_before_snapshot` |
| 撤销遇后续修改被阻止覆盖 | `test_undo_blocked_after_later_change` |
| M5b 入口拦截/权限边界 | `test_apply_edit_no_permit_rejected`、`test_metadata_adapter_not_assembled_denied`、非白名单字段剔除 `test_non_whitelisted_fields_are_stripped` |
| M6 任务记录/进度/结果正常 | `test_batch_task_runs_selected_books_with_partial_failure`、`test_batch_dialog_preview_and_submit_task` |
| UI 不直连数据库 | 对话框/记录页只经 writer 编排；数据层无 Qt 依赖 |
| 库不可用/空资料兜底 | `test_empty_library_handled`、记录页/列表页读取异常界面兜底 |
| 界面操作不改库（只读路径） | `test_ui_reading_does_not_write_without_edit` |
| 正式库与旧版工作区不变 | 见第 7 节隔离核对 |

## 6. 真实 GUI 启动验证（非 offscreen）

真实 windows 平台启动，隔离临时目录播种样例，逐操作截图（`docs/stage2b_shots/`）：

1. `01_列表_多选与整理入口.png`：导航三项（资料/任务中心/操作记录），6 条真实隔离资料，行内复选框 + 编辑选中/批量整理按钮，筛选/排序/模式下拉齐全
2. `02_列表_搜索月色.png`：关键字「月色」命中 1 条（河上月色 · 林晚照），统计「共 1 条（库内 6 条）」
3. `03_详情_编辑入口.png`：基础信息汇总（作者/系列/完结/分级/来源平台/标记/标签/简介/时间），右上「编辑信息」入口
4. `04_编辑对话框_预览.png`：表单回填当前值（标题/作者/完结/标签/分级/简介），预览/保存/取消按钮；保存前再次预览核验
5. `05_操作记录页.png`：1 条单条编辑留痕，类型/资料/变更摘要（title: 旧值→新值）/状态 ok / 可撤销
6. `06_任务中心.png`：10 列表头空态（本批截图流程未提交批量任务）；批量任务有数据场景由 `test_batch_dialog_preview_and_submit_task` 断言（任务成功、进度 2/2、结果落仓储）

## 7. 隔离与安全核对

- 正式库 `F:\NCM\data\Database\library.db`：919183360 字节，mtime 2026-12-18 15:54:33，本轮前后一致，未写入。
- 开发隔离库 `F:\NCM\data_ncm2\Database\ncm2.db`：12288 字节，未被本批测试/截图写入；所有用例与截图均使用 `tmp_path` / 临时隔离目录。
- 代码自查：写回只经 M5b 入口签发 `METADATA_WRITE` 许可并分发 `MetadataGateway`；业务层/UI 不直连数据库会话做写操作；未接入云端写入、上传、删除/回收站、归档替换；未修改旧版 `app/`、`dev/`；未绕过 M5b；未重写 M6 调度器；未为测试关闭安全校验。
- 并发：`Database.session()` 以进程内重入锁串行化，避免调度工作线程与主线程并发取用同一 pysqlite 连接导致 abort。

## 8. 未完成项、已知问题与后续归属

- **批量标签为整体替换**：本批批量标签按现有标签集合整体替换；「批量添加标签 / 批量移除标签」未实现，归后续标签整理专题。
- **标签分组词库未移植**：完整分类归组（性向/题材/世界观背景…）归标签识别专题；本批人工新标签分组记「其他」。
- **`rating_reason` 未映射**：旧版 `set_rating` 同时清空 `rating_reason`；该字段未纳入批次 A 子集映射，本批不处理，待后续字段补齐。
- **排序键**：`sort_title/sort_author` 写入时回退填原始列；真实拼音键归索引专题。
- **回收站 / 删除 / 云端 / 归档替换**：本批未接入，按指令留待安全设计完成后的后续批次。
- **任务中断恢复重跑**：批量任务取值已持久化进任务参数；进程中断后由 M6 恢复机制重新执行 handler 的完整闭环，归 08/恢复专题验证。
- **隐私脱敏 / 暗色主题**：仅预留钩子与配色位置，未实现完整体系。
- **跨进程/多窗口并发**：当前为进程内会话锁；多进程或多窗口并发写同一隔离库的并发控制，待后续数据层专题评估。
- **待确认**：`metadata_op_records` 加入后 `SCHEMA_VERSION` 已升至 4；隔离库无既有数据、无需迁移脚本，正式库迁移方案须等 02 专题批准。
