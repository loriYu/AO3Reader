# NCM 2.0 批次 B 复核整改（fix2）说明

- 分支：`feat/ncm2-base`
- 上游基线：预览确认一致性定向修复（本地提交 `04b2bed`，归档提交 `3783754`，211 passed / 1 skipped）
- 本批结果：**222 passed / 1 skipped**（新增 11 个用例：范围闸门 4、重启恢复 4、标签分组 3；1 skipped 为符号链接权限自动跳过，与本批无关）
- 整改性质：按复核意见定向修复四项问题；未重写 `LibraryWriter`、`MetadataGateway`、M5b 入口或 M6 调度器，批次 B 既有功能全部保留；不接云端写入 / 上传 / 删除 / 回收站 / 正式数据迁移。

## Git 提交记录

| 位置 | 提交 SHA | 父提交 SHA | 说明 |
| --- | --- | --- | --- |
| 本地 `feat/ncm2-base` | `4eff7d26dafcf7b0a4280500752d193512446107` | `04b2bed11f142045c48a411122f104b06b33636d` | fix2 源码 + 测试 + 文档（文档 SHA 追加提交 `7feea40`） |
| 归档借用仓库 `main` | `cf1694706e6d8588fdcf50ca088e27225b99771f` | `3783754ac2c51d95804bbfcf550d77c52fd2e97e` | 归档快照，历史 `3783754` 未覆盖 |

---

## 一、复核问题与整改口径

### P1-1 批量写回范围独立闸门（`library/writer.py` · `ui/dialogs.py` · `ui/main_window.py`）

**复核风险**：批量预览把全部选中 ID 存入范围，不存在对象快照为 None；`apply_batch` 用 `snapshots.get(book_id)`，`apply_edit` 对 `expected_updated_at=None` 不做快照核验。预览时不存在、执行前重新出现的记录可能未经有效预览就被修改。

**整改**：

1. 批量确认预览只把状态为 `CHANGE_OK`（有效可变更）的条目纳入写回范围白名单 `scope`；不存在 / 无效 / 无变化（skipped）对象不进入范围。
2. writer 层设独立安全闸门，**不依赖 UI 保证**：`apply_batch(..., scope=...)` 逐条核验——不在白名单或快照缺失的对象，不签发许可、不调用入口，直接标记拒绝（`outcome=denied`，原因「对象不在已确认预览的有效范围内，拒绝写入」）。
3. 白名单内条目透传各自预览快照做乐观并发核验；快照过期（记录已被后续修改）单独标记失败，不冒充预览结果。
4. 批量任务参数持久化 `scope`（有效范围 + 快照）；恢复 / 执行时读原始 `params_json`，不重新生成预览或快照。
5. 范围闸门与 UI 一致性核对分离：对话框同时保留「原始选中集 `_preview_all_ids`」用于确认时比对，「有效范围 `_preview_ids` / `_preview_scope`」用于实际写回。

### P1-2 M6 重启恢复运行时接线（`tasks/scheduler.py` · `tasks/recovery.py` · `ui/app.py` · `ui/main_window.py`）

**复核缺口**：应用启动未调 `reconcile_on_start()`；调度器不从 DB 回填 QUEUED 到内存队列；`requeue_for_review()` 只改 DB 状态不入队；handler 注册晚于调度器启动。

**整改**：

1. 调度器新增 `enqueue(task_id)`：把已处于 QUEUED 的任务放入内存队列，已在队列 / 在跑则去重跳过；新增 `restore_pending()`：从仓储读取状态为 QUEUED 的活跃任务，逐个重新装入内存队列，返回装入条数。
2. 装配顺序调整：**先创建主窗口并注册各类任务 handler，再做启动恢复**；`TaskRecovery.reconcile_on_start()` 归位未完成任务后，`scheduler.restore_pending()` 回填 QUEUED，最后才 `scheduler.start()`。
3. 状态规则不变：PENDING → QUEUED 重新入队；RUNNING / CANCEL_REQUESTED → INTERRUPTED 待核验，**禁止自动重放**，不进入回填队列；INTERRUPTED / FAILED / RECOVERING 保持待核验，需显式核验后 `requeue_for_review` 转 QUEUED，再由 `scheduler.enqueue()` 实际入队执行。
4. 恢复链路读取原始 `params_json`（ids / op / draft / scope / 快照），handler 自包含执行，不重新生成预览或快照。

### P2-1 编辑标签保留原分组（`library/tags.py` · `library/writer.py` · `ui/dialogs.py`）

**复核问题**：编辑框只回填标签名，保存时整组被归到「其他」，可能丢失原有标签分类。

**整改（最小修复，不含完整分类词库编辑）**：

1. `tags.merge_groups(old_tags, new_text)`：以新文本标签名为准，同名标签沿用原分组；新增标签才归 `其他`；被移除的旧标签不保留。
2. writer 标签写回分支改用 `merge_groups`，不再把全部标签归 `其他`；标签未改动时原分类原样保留。
3. 完整分类词库归组仍归标签识别专题，本批不实现；编辑框暂不展示 / 编辑分组归属，但写回不再无声破坏原有分类数据。

### P2-2 截图目录文档路径统一（`docs/`）

上一轮修复说明中截图路径写为 `docs/stage2b_fix_shots/`，与归档平铺结构内的 `shots/` 不一致。已统一表述：本地源目录 `docs/stage2b_fix_shots/`，归档内 `shots/`，文件名不变。

## 二、修改文件清单

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/library/writer.py` | `apply_batch` 新增 `scope` 独立范围闸门；标签分支改用 `merge_groups` 保留原分组 |
| `src/ncm2/library/tags.py` | 新增 `merge_groups`：同名沿用原分组、新增归其他、移除旧标签 |
| `src/ncm2/tasks/scheduler.py` | 新增 `enqueue` / `restore_pending`；`_queued` 集合队列去重；回填 QUEUED 入内存队列 |
| `src/ncm2/ui/app.py` | 先注册 handler 再恢复 / 回填 / 启动调度器；启动调 `reconcile_on_start()` 与 `restore_pending()` |
| `src/ncm2/ui/dialogs.py` | 批量写回范围仅收 `CHANGE_OK`；原始选中集与有效范围分离；`result_values` 返回 `scope` |
| `src/ncm2/ui/main_window.py` | 批量任务参数持久化 `scope`；handler 取回 `scope` 传入 `apply_batch`（兼容旧 `snapshots` 键） |
| `tests/test_writer_batch_scope.py` | 新增：范围闸门回归（4 例） |
| `tests/test_task_recovery_runtime.py` | 新增：重启恢复运行时集成（4 例） |
| `tests/test_tags_group_preservation.py` | 新增：标签分组保留（3 例） |
| `tests/test_writer_preview_consistency.py` | 既有批量用例适配 `scope` 口径（rating 双有效条目） |
| `tests/test_ui_preview_consistency.py` | 适配范围断言：写回集合仅含有效条目；任务参数 `scope` |
| `tests/test_ui_b5.py` | 既有批量用例适配新范围计数（按实际有效范围计进度） |
| `docs/stage2b_fix_预览一致性修复说明.md` | P2-2：截图本地源目录 / 归档 `shots/` 路径表述统一 |
| `docs/stage2b_fix2_pytest_result.txt` | 本批全量 pytest 原始日志 |
| `docs/stage2b_fix2_shots/` | 本批真实 Windows GUI 截图 4 张 |

## 三、新增测试清单（复核条目 → 用例）

### 范围闸门 `test_writer_batch_scope.py`（4 passed）

| 复核条目 | 用例 |
| --- | --- |
| 预览时不存在、执行前出现，不得被写入 | `test_missing_then_reappearing_is_not_written` |
| 预览对象被删除，执行时不得写入 | `test_previewed_then_deleted_is_not_written` |
| 无效 / 无变化 / 越界对象不得扩大写回范围 | `test_out_of_scope_ids_rejected_regardless_of_existence` |
| 确认批量必须带有效范围白名单，空范围不写任何对象 | `test_scope_required_for_confirmed_batch` |

### 重启恢复 `test_task_recovery_runtime.py`（4 passed）

| 复核条目 | 用例 |
| --- | --- |
| 持久化 → 恢复 → 重新入队 → handler 执行完整链路；使用原始确认参数与快照 | `test_queued_task_reloaded_after_restart_and_executed` |
| 中断任务不自动重放、不重新入队 | `test_interrupted_tasks_not_replayed_after_restart` |
| 显式核验后重排任务进入调度队列并执行 | `test_explicit_requeue_after_review_enters_queue_and_runs` |
| PENDING 重启归位 QUEUED 后随回填入队执行 | `test_pending_normalized_to_queued_then_loaded` |

### 标签分组 `test_tags_group_preservation.py`（3 passed）

| 复核条目 | 用例 |
| --- | --- |
| 同名沿用原分组、新增归其他、移除旧标签 | `test_merge_groups_keeps_original_group` |
| 写回后原分组不被降级 | `test_writeback_preserves_existing_group` |
| 标签未改动时原分类原样保留 | `test_untouched_tags_keep_original_classification` |

### 重启恢复集成记录

集成测试以「同一隔离库文件、重建 Database / 仓储 / 调度器」模拟应用重启：第一实例登记任务后关闭连接，第二实例重建连接 → 注册 handler → `reconcile_on_start()` → `restore_pending()` → `start()`。验证 QUEUED 任务重新入队并被 handler 执行；handler 收到的 `params` 与原始确认参数（含 `scope` / 快照）深等；RUNNING / CANCEL_REQUESTED 转 INTERRUPTED 后不被调度；显式 `requeue_for_review` + `enqueue` 后可执行。

## 四、真实 GUI 截图（`docs/stage2b_fix2_shots/`，归档内 `shots/`）

1. `01_单条_预览成功.png`：单条预览差异列表，保存按钮可用。
2. `02_单条_预览失效.png`：预览后表单再改动，旧预览失效，提示「表单已改动，请重新预览」，保存置灰。
3. `03_批量_预览成功.png`：已选 2 本，仅 1 条可变更；`skipped` 无变化对象排除在写回范围外，`ok` 条目进入范围，确认执行可用。
4. `04_批量_预览失效.png`：切换操作类型后旧批量预览失效，提示「内容已改动，请重新预览」，列表清空，确认执行置灰。

## 五、隔离边界复核

| 项 | 整改前 | 整改后 |
| --- | --- | --- |
| 正式库 `F:\NCM\data\Database\library.db` | 919,183,360 字节 / 2026-12-18 15:54:33 | 919,183,360 字节 / 2026-12-18 15:54:33（未写入） |
| 隔离库 `F:\NCM\data_ncm2\Database\ncm2.db` | 12,288 字节 / 2026-12-18 23:41:15 | 12,288 字节 / 2026-12-18 23:41:15（未写入） |

- 正式资料目录：未触碰；旧版 `app/`、`dev/`：未修改。
- 所有元数据写回仍经 M5b 统一执行入口；批量任务仍走 M6 任务中心；UI 不直连数据库会话、不自行签发许可。
- 测试与截图均使用隔离临时目录与隔离 SQLite；未接入云端写入 / 上传 / 删除 / 回收站 / 归档替换 / 正式数据迁移。

## 六、未完成项与归属（沿用批次 B 口径，本批不补）

- `rating_reason` 字段未纳入子集映射；待字段补齐专题。
- 批量标签为整体替换；批量加标签 / 批量移除标签归后续标签整理专题。
- 标签完整分类词库归组未移植；编辑框暂不展示 / 编辑分组归属。
- 正式库迁移方案须等 02 专题批准；本批 `SCHEMA_VERSION` 维持 4。
