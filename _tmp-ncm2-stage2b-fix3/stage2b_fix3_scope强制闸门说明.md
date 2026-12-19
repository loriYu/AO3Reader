# NCM 2.0 批次 B fix3：scope 强制闸门 / 历史参数隔离 / 统一重排接口说明

- 分支：`feat/ncm2-base`
- 上游基线：fix2 归档 `cf1694706e6d8588fdcf50ca088e27225b99771f`（本地 `4eff7d2`，222 passed / 1 skipped）
- 本批结果：**226 passed / 1 skipped**（新增 4 例；1 skipped 为符号链接权限自动跳过，与本批无关）
- 整改性质：按复核意见定向收紧 writer 层批量写回范围闸门、隔离历史任务参数格式、封装统一显式重排接口；未重写 `LibraryWriter` 其余逻辑、`MetadataGateway`、M5b 入口或 M6 调度器；批次 B 既有功能全部保留；不接云端写入 / 上传 / 删除 / 回收站 / 正式数据迁移。

---

## 一、复核问题与整改口径

### P1：批量写回 scope 白名单可被 `scope=None` 兼容路径绕过，历史旧快照不得当新白名单

**复核风险**：
1. `apply_batch(..., scope=None)` 时旧实现把 `snapshot` 置为 `None` 后继续调用 `apply_edit()`；而 `apply_edit` 在 `expected_updated_at=None` 时不做并发核验、并把 None 解释为「使用当前快照」。writer 层未强制要求有效预览白名单，旧调用者可不传 `scope` 绕过范围闸门。
2. handler 曾把旧参数键 `snapshots` 当作新白名单读取；历史任务缺少有效 `scope` 时可能被自动扩大执行范围。

**整改（writer 层独立强制，不依赖 UI）**：

1. **批量写回强制要求 scope**：`scope` 为 `None` 或空 dict 时整批拒绝，逐条返回 `outcome=denied`，原因「批量写回缺少已确认预览范围白名单，拒绝写入」；不退回「无快照即按当前快照」的旧兼容路径，不签发许可、不调用入口。
2. **逐条白名单核验**：`scope` 非空时，逐条核对传入 `book_id` 是否属于白名单；不在白名单内（预览时不存在 / 无效 / 无变化 / 被删）拒绝写回，原因「对象不在已确认预览的有效范围内，拒绝写入」。
3. **快照必须存在且非空**：白名单内条目快照为 `None` 或空串时同样拒绝；绝不允许把 `None` 快照解释为「使用当前快照」。
4. 白名单内、快照非空的条目才透传其预览快照做乐观并发核验；快照过期（记录已被后续修改）单独标记失败，不冒充预览结果。
5. **历史参数格式单独识别**：批量 handler 只认新参数键 `scope`；旧 `snapshots` 键不再被读取为白名单。历史任务（无 `scope` 键、仅有旧 `snapshots` 或完全无范围）整批拒绝、不调用写回入口，不得把旧快照当作新的 CHANGE_OK 白名单自动扩大范围。

### P2：显式重排恢复接口封装

**复核建议**：`TaskRecovery.requeue_for_review()` 只改变任务状态，调用方还需单独 `scheduler.enqueue()`，易遗漏；建议把「显式核验 + 状态转换 + 实际入队」封装为一个完整操作。

**整改**：

- `TaskScheduler.requeue_and_schedule(task_id, recovery)` 作为服务层统一重排入口：先由 `TaskRecovery` 完成合法性核验与状态转换（INTERRUPTED / FAILED / RECOVERING → QUEUED），转换成功后随即把任务装入内存队列；非待核验态由 recovery 拒绝并抛 `InvalidTransitionError`，不入队。
- 调用契约：只有经恢复入口显式核验通过的任务才允许重排；接口不自动重放、不改变 handler 与原始 `params_json`。本批不增加复杂任务管理 UI。

## 二、修改文件清单

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/library/writer.py` | `apply_batch` 关闭 `scope=None` 旧兼容路径：缺失/空整体 denied；逐条白名单核验；`None`/空串快照拒绝；仅有效快照透传 `apply_edit` |
| `src/ncm2/ui/main_window.py` | 批量 handler 只认新键 `scope`；旧 `snapshots` 不再当白名单；历史参数整批拒绝、不调写回入口 |
| `src/ncm2/tasks/scheduler.py` | 新增 `requeue_and_schedule(task_id, recovery)`：核验 + 状态转换 + 入队一步完成 |
| `tests/test_writer_batch_task.py` | 既有批量任务用例改为先 `preview_batch` 取 `CHANGE_OK` 条目构造 `scope` 再执行；不再走无 scope 调用 |
| `tests/test_writer_batch_scope.py` | 新增 2 例：`scope=None` 整体拒绝且不回退旧路径；白名单内 `None`/空串快照拒绝 |
| `tests/test_task_recovery_runtime.py` | 既有显式重排用例改用统一接口；新增非待核验态拒绝契约用例 |
| `tests/test_ui_preview_consistency.py` | 新增历史参数（仅旧 `snapshots`）handler 整批拒绝、不写库用例 |
| `docs/stage2b_fix3_pytest_result.txt` | 本批全量 pytest 原始日志 |

## 三、新增 / 适配测试清单

| 复核条目 | 用例 | 文件 |
| --- | --- | --- |
| 不传 scope（None）整批拒绝，不退回旧路径、不写库、无操作记录 | `test_missing_scope_none_is_rejected_without_fallback` | `test_writer_batch_scope.py` |
| 白名单内快照为 None / 空串不得被解释为当前快照，拒绝写入 | `test_none_or_empty_snapshot_in_scope_is_rejected` | `test_writer_batch_scope.py` |
| 统一重排接口对非待核验态任务拒绝，且不入队、状态不改写 | `test_unified_requeue_rejects_non_review_state` | `test_task_recovery_runtime.py` |
| 历史参数仅旧 `snapshots` 键、无 `scope`：handler 整批拒绝，旧快照未被采纳为白名单，库内未改、无记录 | `test_batch_handler_rejects_legacy_params_without_scope` | `test_ui_preview_consistency.py` |
| 既有批量任务部分失败用例携带有效 scope 白名单 | `test_batch_task_runs_selected_books_with_partial_failure` | `test_writer_batch_task.py` |
| 既有显式重排用例经统一接口执行并入队运行 | `test_explicit_requeue_after_review_enters_queue_and_runs` | `test_task_recovery_runtime.py` |

既有覆盖保持有效：后出现记录不写、被删记录不写、越界对象不扩大范围、空白名单不写、快照过期标记失败而其余成功、新鲜快照全部成功；重启回填执行用原始参数、中断不自动重放、PENDING 归位入队。

## 四、调用点核对（无残留无 scope 路径）

- 源码：`ui/main_window.py` 批量 handler 只从新键 `scope` 取白名单；writer 层对空 / 缺失 scope 兜底拒绝。
- 测试：`test_writer_preview_consistency.py`、`test_writer_batch_scope.py`、`test_writer_batch_task.py`、`test_ui_b5.py` 均显式携带有效 `scope`；仅新增回归用例按设计分别传入 `None` / `None`+空串 / 历史旧键以验证拒绝。

## 五、隔离边界复核

| 库 | 整改前 | 整改后 |
| --- | --- | --- |
| 正式库 `F:\NCM\data\Database\library.db` | 919,183,360 字节 / 2026-12-18 15:54:33 | 同左，未写入 |
| 隔离库 `F:\NCM\data_ncm2\Database\ncm2.db` | 12,288 字节 / 2026-12-18 23:41:15 | 同左，未写入 |

- 正式资料目录、旧版 `app/`、`dev/` 未触碰；测试与截图均使用隔离临时目录与隔离 SQLite。
- 所有元数据写回仍经 M5b 统一执行入口；批量任务仍走 M6 任务中心；UI 不直连数据库会话、不自行签发许可。
- 本批未新增 GUI 流程变更（writer 闸门收紧与接口封装，UI 预览 / 确认流程沿用 fix2 截图）。

## 六、未完成项与归属（沿用批次 B 口径，本批不补）

- `rating_reason` 字段未纳入子集映射；待字段补齐专题。
- 批量标签为整体替换；批量加标签 / 批量移除标签归后续标签整理专题。
- 标签完整分类词库归组未移植；编辑框暂不展示 / 编辑分组归属。
- 正式库迁移方案须等 02 专题批准；`SCHEMA_VERSION` 维持 4。
