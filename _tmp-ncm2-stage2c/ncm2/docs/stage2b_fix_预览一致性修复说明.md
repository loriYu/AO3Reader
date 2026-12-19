# NCM 2.0 批次 B 定向修复：预览确认一致性说明

- 分支：`feat/ncm2-base`
- 上游基线：批次 B 本地整理与安全写回（提交 `26eaef9`，196 passed / 1 skipped）
- 本批结果：**211 passed / 1 skipped**（新增 15 个用例：writer 层 4、UI 层 11；1 skipped 为符号链接权限自动跳过，与本批无关）
- 修复性质：定向加固既有预览 / 确认链路，未重写 `LibraryWriter`、`MetadataGateway`、M5b 入口或 M6 调度器；批次 B 既有功能全部保留。

---

## 一、发现的问题

批次 B 主体实现中，预览与写回之间存在以下一致性缺口：

1. **单条**：保存时重新读取当前表单另组一份 draft 写回，未绑定上次预览确认过的草稿；预览时的 `expected_updated_at` 并发快照未透传到写回；未预览即可触发保存。
2. **批量**：预览未绑定完整的 `book_ids / 操作类型 / 取值草稿 / 并发快照`；确认时只判断是否有可变更条目，未核对当前操作、取值、选中对象是否与预览一致；`result_values` 返回表单当前值而非已确认预览内容。

## 二、修复口径

### 2.1 单条编辑（`ui/dialogs.py` · `EditBookDialog`）

1. 必须先主动点击「预览」；未预览时保存按钮禁用，保存闸门直接拒绝。
2. 仅有效预览（可变更 / 无变更）固化为「已确认预览」；校验失败、记录不存在不构成可保存预览。
3. 表单任一取值（标题 / 作者 / 完结 / 标签 / 分级 / 简介）改动即作废上一次预览：清空差异列表、提示「表单已改动，请重新预览」、保存按钮禁用。
4. 保存时重读当前表单，与上次预览草稿做归一化比对（标题 / 作者 strip、标签按标签名集合、分级取整）；不一致则清除旧预览并要求重新预览，不写库。
5. 写回只使用已确认预览的草稿副本，不替换为另一份 draft；同时把预览时的 `expected_updated_at` 并发快照透传到写回。
6. 预览后记录已被后续修改（快照过期）：编排层先比对拒绝，提示「记录已被其他操作修改，请重新预览」，不覆盖后续修改；失败后清除旧预览，必须重新预览并再次确认才能写入。

### 2.2 批量整理（`ui/dialogs.py` · `BatchEditDialog`）

1. 预览完整绑定：操作类型 `op_type`、取值草稿 `draft`、选中对象 `book_ids`、各条目并发快照 `snapshots`。
2. 切换操作类型、修改取值（完结 / 分级 / 标签）或选中对象变化，旧预览立即失效；确认按钮禁用。
3. 确认执行时核对当前操作 / 取值 / 选中对象与预览完全一致；任一不符即禁止提交任务，清除旧预览并要求重新预览。
4. `result_values` 只返回已确认预览绑定的快照；任务参数（含快照）持久化进 M6 任务记录，handler 自包含执行，不得使用表单当前值另组 draft。
5. 每条资料写回前仍执行存在性核验与乐观并发核验；快照过期的条目单独标记失败并记录原因，不用旧预览结果冒充实际成功。

### 2.3 编排层（`library/writer.py`）

- `apply_edit` 新增可选参数 `expected_updated_at`：传入时先在编排层比对当前库快照，过期即拒绝；不传时维持既有行为（内部取当前快照），兼容批量逐条与撤销等内部调用。
- `apply_batch` 新增可选参数 `expected_snapshots: dict[book_id, expected_updated_at]`，逐条透传并发快照；失败条目逐条返回 `ok / outcome / reason / changed`，不隐瞒部分失败。

## 三、修改文件清单

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/ui/dialogs.py` | 单条 / 批量预览固化、表单变更失效、保存前一致性闸门；批量 `result_values` 四元组返回固化快照；新增草稿归一化比较helper |
| `src/ncm2/library/writer.py` | `apply_edit` 透传并校验 `expected_updated_at`；`apply_batch` 透传 `expected_snapshots` |
| `src/ncm2/ui/main_window.py` | 批量任务提交参数持久化 `snapshots`；handler 取回快照传入 `apply_batch` |
| `src/ncm2/db/database.py` | SQLite 引擎改用 `NullPool`（见第五节并发稳定性说明） |
| `tests/test_ui_b5.py` | 既有批量测试适配四元组 `result_values` |
| `tests/test_writer_preview_consistency.py` | 新增：writer 层快照过期 / 重新预览 / 批量部分失败隔离 |
| `tests/test_ui_preview_consistency.py` | 新增：单条 / 批量预览闸门、失效、一致性核对、任务参数与预览一致 |

## 四、测试对照（任务书条目 → 用例）

### writer 层（`test_writer_preview_consistency.py`，4 passed）

| 任务书条目 | 用例 |
| --- | --- |
| 单条预览后数据库记录变化，写回拒绝 | `test_single_stale_snapshot_rejected_without_overwrite` |
| 单条重新预览后正常保存 | `test_single_repreview_then_save_succeeds` |
| 批量快照过期条目失败、其余成功，失败原因明确 | `test_batch_stale_entry_marked_failed_others_succeed` |
| 批量新鲜快照逐条写回成功 | `test_batch_fresh_snapshots_all_succeed` |

### UI 层（`test_ui_preview_consistency.py`，11 passed）

| 任务书条目 | 用例 |
| --- | --- |
| 单条未预览直接保存，必须拒绝 | `test_single_save_blocked_without_preview` |
| 单条预览后修改标题，旧预览失效 | `test_single_form_change_invalidates_preview` |
| 单条预览后表单不一致，保存被拒 | `test_single_save_rejected_after_form_change` |
| 单条预览后数据库变化，写回拒绝 | `test_single_save_rejected_after_db_change` |
| 单条重新预览后正常保存 | `test_single_repreview_then_save_accepted` |
| 批量未预览直接确认，必须拒绝 | `test_batch_confirm_blocked_without_preview` |
| 批量预览后修改操作类型，旧预览失效 | `test_batch_op_change_invalidates_preview` |
| 批量预览后修改取值，旧预览失效 | `test_batch_value_change_invalidates_preview` |
| 批量预览后修改选中对象，旧预览失效 | `test_batch_selection_change_blocks_confirm` |
| 批量预览与最终任务参数完全一致 | `test_batch_result_values_match_confirmed_preview`、`test_batch_submit_params_match_confirmed_preview` |

## 五、并发稳定性

全量回归过程中复现调度工作线程与主线程并发取用同一 pysqlite 底层连接导致的进程 abort（退出码 `0xC0000409`）。会话层 `session()` 已有进程内重入锁串行化，但连接池复用的底层 DBAPI 连接仍存在跨线程复用窗口。

处理：SQLite 引擎改用 `NullPool`——每个会话使用独立 DBAPI 连接、用完即关闭，从根上杜绝底层连接跨线程复用；会话仍由 `session()` 重入锁串行化。改后：调度族（scheduler / tasks / recovery / entry_integration / progress）3 连稳，全量 4 连稳，未复现调度取消竞态。

## 六、真实 GUI 截图

本地源目录 `docs/stage2b_fix_shots/`；归档平铺结构内统一为 `shots/` 目录（文件名不变）。

1. `01_单条_预览成功.png`：单条预览差异列表，保存按钮可用。
2. `02_单条_预览失效.png`：表单改动后旧预览失效，提示重新预览，保存按钮置灰。
3. `03_批量_预览成功.png`：批量按条目列出可变更 / 无变更 / 无效，确认执行可用。
4. `04_批量_预览失效.png`：切换操作类型后旧批量预览失效，确认按钮置灰。

## 七、隔离边界复核

- 正式数据库 `F:\NCM\data\Database\library.db`：本批只读，未写入。
- 正式资料目录：未触碰。
- 旧版 `app/`、`dev/`：未修改。
- 所有写回仍经 M5b 统一执行入口；批量任务仍走 M6 任务中心；未接入云端写入 / 上传 / 删除 / 回收站 / 归档替换 / 正式数据迁移。
- 测试与截图均使用隔离临时目录与隔离 SQLite。

## 八、未完成项与归属（沿用批次 B 口径，本批不补）

- `rating_reason` 字段未纳入子集映射；待字段补齐专题。
- 批量标签为整体替换；批量加标签 / 批量移除标签归后续标签整理专题。
- 标签完整分类词库归组未移植，新标签归「其他」。
- 正式库迁移方案须等 02 专题批准；本批 `SCHEMA_VERSION` 维持 4。
