# D5 三路径收口 · 测试矩阵与实际副作用核验结果

> 装配：真实 `GrantService` + 真实任务仓储 / 调度器 + 生产形态执行入口
> （`isolated_test=False`），真实 `MainWindow` 接线三类 handler；`tmp_path` 隔离
> 库与隔离目录，不写正式库、不接真实云盘。断言落到隔离库记录 / 操作留痕等真实
> 副作用，不只检查返回值或 Mock 调用次数。

## 一、正向用例（3 条）

| 用例 | 路径 | 链路阶段核验 | 真实副作用断言 | 授权终态 |
| --- | --- | --- | --- | --- |
| `test_meta_edit_via_window_chain_success` | 单条编辑 | 编排登记 → 确认 → 句柄落 `context_json` → 入队 → handler 重建绑定 → 核验占用 | 库内标题写为定稿；操作记录 1 条、`status=ok`、`task_id` 绑定任务 | `consumed`，对象 = 目标 book_id |
| `test_undo_via_window_chain_success` | 记录撤销 | 先经编辑链留痕；撤销登记 → 确认入队 → 重建绑定 → 核验占用 | 标题恢复修改前；原记录 `undone_at` 非空；新增 1 条 undo 记录 | `consumed`，对象 = 记录 book_id |
| `test_batch_via_window_chain_success` | 批量整理 | 预览白名单 → 编排登记 → 确认入队 → 重建绑定 → 逐条经绑定写回 | 白名单条目完结状态写回；结果明细 `ok=true` | `consumed`，对象 = 白名单 ids |

## 二、负向用例（16 条）

### 2.1 单条编辑（8 条）

| 用例 | 拒绝类别 | 核验点 | 副作用断言 |
| --- | --- | --- | --- |
| `test_meta_edit_missing_grant_ref_denied` | 缺 `grant_id` | `resolve_binding` 拒绝，任务 FAILED，`error_code=GrantTaskError`，提示授权句柄 | 标题保持原值 |
| `test_meta_edit_forged_grant_ref_denied` | 伪造 / 替换句柄 | 回库不存在，`error_code=GrantNotFoundError` | 标题保持原值 |
| `test_meta_edit_consumed_grant_denied` | 授权已消费 | 记录非 `issued` 不可执行，`error_code=GrantTaskError` | 标题保持原值 |
| `test_meta_edit_revoked_grant_denied` | 授权已撤销 | 重建绑定拒绝，`error_code=GrantTaskError` | 标题保持原值 |
| `test_meta_edit_cross_task_binding_rejected` | 跨任务复用 | 句柄挪到任务 B，`error_code=GrantMismatchError` | 标题保持原值 |
| `test_meta_edit_object_set_drift_denied` | 对象集合漂移 | params 对象替换为另一本，入口核验拒绝 | 两本书标题均未被改为漂移值 |
| `test_meta_edit_param_digest_drift_denied` | 参数摘要漂移 | params 被篡改，摘要不符拒绝 | 标题保持原值 |
| `test_meta_edit_repeated_execution_no_second_write` | 重复执行 | 第一次占用后复用已消费句柄第二次入队被拒 | 仍为第一次写入值；仅 1 条留痕，无第二次写 |

### 2.2 记录撤销（4 条）

| 用例 | 拒绝类别 | 核验点 | 副作用断言 |
| --- | --- | --- | --- |
| `test_undo_missing_grant_ref_denied` | 缺 `grant_id` | 重建绑定拒绝，任务 FAILED | 原记录未撤销；标题保持修改后值 |
| `test_undo_consumed_grant_denied` | 授权已消费 | 重建绑定拒绝 | 原记录未撤销 |
| `test_undo_object_set_drift_denied` | 对象集合漂移 | 撤销任务参数改为另一本书，核验拒绝 | 原记录未撤销；目标书未被回退 |
| `test_undo_repeated_second_undo_rejected` | 重复二次撤销 | 首次撤销成功后第二次撤销被 writer 闸门拒绝 | 不产生第二条撤销留痕；标题保持原值 |

### 2.3 批量整理（4 条）

| 用例 | 拒绝类别 | 核验点 | 副作用断言 |
| --- | --- | --- | --- |
| `test_batch_missing_grant_ref_denied` | 缺 `grant_id` | 重建绑定拒绝，任务 FAILED | 白名单条目未被写回 |
| `test_batch_object_set_drift_denied` | 对象集合漂移 | ids / scope 替换为另一本，核验逐条拒绝 | 受保护目标与漂移目标均未写回 |
| `test_batch_param_drift_denied` | 参数摘要漂移 | 备注键篡改致摘要不符，逐条拒绝 | 受保护目标未写回 |
| `test_batch_legacy_missing_scope_rejected` | 历史缺白名单 | 无 `scope` 键整批拒绝，不调写回入口 | 条目保持原值，结果明细全 `denied` |

## 三、回归结果

| 分组 | 用例数 | 结果 |
| --- | --- | --- |
| 新三路径任务链（整文件，复跑两次） | 19 | 19 passed，EXIT=0 |
| 相关定向（D5 链 + 并发 + D4 入口） | 41 | 41 passed |
| 既有 UI（b5 / app / preview） | 25 | 25 passed，EXIT=0 |
| 非 UI 全量 | 422 + 1 skipped | 422 passed, 1 skipped |

## 四、测试口径说明

- 漂移用例的目标对象选取会产生真实变更的条目（未完结 → 已完结），避免命中 writer
  空变更早退分支（见整改报告挂账项 B1）；空变更早退未走持久化核验的行为本轮未改。
- 重建绑定阶段拒绝（缺句柄 / 伪造 / 已消费 / 撤销 / 跨任务）任务落 FAILED；入口核验
  阶段拒绝（对象 / 摘要漂移 / 历史缺白名单）任务可落 SUCCEEDED，但结果明细全
  `denied`、库内无副作用，两类口径在矩阵中分别标注。
- 既有四份 `EXIT=3` Qt 混跑 abort 原始记录保留不删；本轮 UI 与非 UI 分进程执行，
  新测试整文件同进程两次复跑均 EXIT=0，偶发混跑崩溃精确根因仍未查明（挂账项 7）。
