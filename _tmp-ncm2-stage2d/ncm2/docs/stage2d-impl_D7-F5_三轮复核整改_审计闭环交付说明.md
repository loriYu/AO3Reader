# D7 批次 F · F5 三轮复核整改 —— 审计闭环状态判定 / 发布登记纳入审计 / 恢复意图关联（待独立复核）

> 基线 HEAD：`a1b6a3410ea3974380d4efa0f42f474ea0087082`（推送前本地与 origin/main 一致）。
> 性质：上一轮交付经 ChatGPT 第三轮独立复核，资料回滚整改已通过，仅剩审计闭环三项缺口。本轮**只修复复核指出的这三项**，不进入其他批次，不改 F1–F4、D4–D7 已有安全机制，不处理 UI，不解除生产门禁。既有通过测试保留，不删减、不降低断言。
> 状态：停在待 ChatGPT 独立复核。本轮不宣布 D7-F / F5 整体通过，不自行销账 UV-5，不进入下一批，不开始功能整合开发。

## 一、复核指出的三项缺口与本轮整改

### 1. 缺口一：`_complete_audit()` 未区分 RECORDED / PENDING_REPAIR（已整改）

**复核问题**：`complete_intent()` 返回审计落库维度（`recorded` / `pending_repair` / `missing`），上一轮 `_complete_audit()` 忽略返回值，把 `PENDING_REPAIR`（结果事件落库失败、意图待补写）也当成闭环成功，静默谎报成功。

**本轮整改**（`src/ncm2/core/snapshot_backup.py`）：

- `_complete_audit()` 读取 `complete_intent()` 的返回状态并返回该维度。
- 成功业务动作：只有 `RECORDED` 才视为审计闭环成功；返回 `PENDING_REPAIR` 或 `MISSING` 时，业务动作虽已落地，也按 fail-closed 抛出 `SnapshotError`，明确"业务动作已完成但审计待补写"，不谎报成功，也**不自动重复执行副作用**；意图保留在持久层，待 D6 受控核对后幂等补写（`replay_repair`）。
- 失败业务动作：闭环本身未可靠落库时不叠加新异常掩盖原始失败原因；失败闭环异常被收口，原始失败原因与保护副本保留供人工处理。
- 审计落库三态字符串与 `ncm2.security.audit_service` 常量同值，局部定义以避免 core → security 包级导入环；取值与 D6 既有三态语义未改动。

### 2. 缺口二：`register_release()` 未纳入可靠审计（已整改）

**复核问题**：发布单元登记是有文件系统副作用的操作（copytree 复制 DB + Library、写清单、落 Releases 目录），上一轮没有 begin 审计意图、没有 STARTED 校验，audit=None / 意图未持久化 / STARTED 未持久化时仍会创建发布目录。

**本轮整改**：

- `register_release()` 仿备份链路纳入审计：先 `_begin_audit()` 登记意图 → `_audit_ready()` 校验持久化 → 只读校验源备份清单 → `_mark_started()` 取得启动资格 → 才执行 `shutil.copytree()` 复制实体文件、写清单并校验。
- audit=None、意图句柄缺失、`persisted=False`、`begin_intent` 抛异常、`mark_started` 返回 False，均在**复制文件、创建发布单元之前** fail-closed 阻断。
- 登记成功后闭环审计意图并关联结果事件；中途失败时清理半成品发布目录（`Releases/<version>`），不留被误认为有效的发布单元；失败闭环不掩盖原始异常。

### 3. 缺口三：恢复链路意图与结果事件脱钩、跨库丢失、孤立 STARTED（已整改）

**复核问题**：`restore` / `restore_software` / `rollback_release` 没有把原始执行意图与最终结果事件关联起来；完整灾难恢复整库替换 DB 后，本次恢复的执行意图随旧库静默丢失；软件回滚成功后意图停留在 STARTED，成为孤立未闭环意图。

**本轮整改**：

- 结果事件挂接意图：`_audit_event()` 接受意图句柄并把 `intent_id` 传给 `record_event()`，事件与意图通过 `audit_intents.event_id` 双向关联。
- 恢复成功路径：在重开库上闭环本次执行意图；完整批次整库替换 DB 后，若原始意图已不在重开库（跨库快照回滚口径），在重开库**补记一条可追溯的闭环意图**（`original_intent_id` 记入 detail，标注是否为补记），不再静默丢失本次恢复执行意图。软件独立回滚未替换 DB，原始意图仍在当前库，直接复用闭环。
- 软件回滚（`restore_software`）与发布回滚（`rollback_release`）成功后，意图闭环为 `recorded / success / recorded`，事件关联存在，不遗留 STARTED 孤立意图。
- 恢复失败 / 切换后回退路径：失败意图闭环为 `failed`，与 `EXEC_FAILURE` 事件关联；兜底闭环口径沿用上一轮。

## 二、测试与结果

### 2.1 测试文件

- `tests/test_d7_f5_backup_restore_rollback.py`：F5 隔离集成测试。既有 45 例全部保留、未删、未降低断言；本轮新增 11 例。
- 按复核新口径调整的既有断言：`test_restore_success_event_position_after_switch` 原断言"完整恢复后重开库不含 restore intent（跨库快照口径）"，与本轮"不静默丢失执行意图"的口径冲突，改为断言重开库存在补记闭环的 recorded 意图且与成功事件关联；用例主体保留。

### 2.2 环境（Linux offscreen）

- vm Ubuntu 22.04.5；Python 3.12.11（`/opt/python3.12/bin/python3`）；pytest 9.2.0；SQLAlchemy 2.1.9；cryptography 51.0.1；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`。
- 定向命令：`PYTHONPATH=src QT_QPA_PLATFORM=offscreen python -m pytest tests/test_d7_f5_backup_restore_rollback.py -v`。

### 2.3 F5 定向组结果

- **56 passed / 0 failed**（22.31s）。逐用例结果见 `stage2d-impl_D7-批次F5_备份恢复回滚_三轮复核整改_Linux_result.txt`。
- 本轮新增 11 例：
  1. `test_register_release_blocked_without_audit`：缺审计入口登记发布单元阻断，Releases 无半成品。
  2. `test_register_release_blocked_when_intent_unpersisted`：意图未持久化阻断，无发布目录。
  3. `test_register_release_blocked_when_started_unpersisted`：STARTED 未持久化，copytree 前阻断。
  4. `test_register_release_closed_with_intent_event_link`：正常登记闭环 recorded，事件关联。
  5. `test_register_release_failure_cleans_skeleton`：复制中途失败清理半成品，失败意图未误标 success。
  6. `test_register_release_result_event_persist_failure_fails_closed`：登记结果事件落库失败 fail-closed，无半成品。
  7. `test_complete_audit_pending_repair_fails_closed`：闭环返回 PENDING_REPAIR 不谎报成功。
  8. `test_complete_audit_missing_state_fails_closed`：闭环返回 MISSING 按 fail-closed。
  9. `test_software_restore_intent_closed_not_started`：软件回滚成功闭环 recorded，事件关联，无孤立 STARTED。
  10. `test_restore_failure_intent_failed_with_event_link`：切换后回退，失败意图 outcome=failed 并关联 EXEC_FAILURE 事件。
  11. `test_rollback_release_intent_closed_with_event_link`：发布回滚成功闭环 recorded，事件关联。

### 2.4 全量回归

- 命令：`PYTHONPATH=src QT_QPA_PLATFORM=offscreen python -m pytest tests/ -q`。
- 结果：**1192 passed / 2 skipped / 0 failed**（244.09s）。全量结果见 `stage2d-impl_D7-批次F5_备份恢复回滚_三轮复核整改_full_regression.txt`。
- 2 个 skipped 为既有 Windows 专用路径用例（`test_d6_audit_service.py:391/396`），Linux 下按设计跳过，非本轮引入。
- 观察记录：全量首跑曾出现 `test_d5_three_paths_chain.py::test_meta_edit_object_set_drift_denied` 单次失败；单独重跑与整文件重跑均通过，该文件不引用 `snapshot_backup` / `register_release`，与本轮改动无代码路径交集，判定为既有时序 flaky；本轮全量留证跑为 0 failed。

## 三、边界与未决项（如实记录，不伪成功）

- 仅隔离 SQLite、隔离临时目录、虚构资料、模拟发布环境；不连小蓝云盘 / 缤纷云，不使用真实凭据；不碰正式数据库、正式资料目录，不执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 恢复。
- 未改 F1–F4、D4–D7 既有安全机制；未放宽授权、审计、一次性许可或 fail-closed 规则；未动 UI、导航布局、主题方案；未解除生产门禁；未新增演示数据以外的业务对象。
- 未改动上一轮已通过的软件回滚资料表合并逻辑、正文配对核对逻辑；`core/backup_storage.py` 的 Protocol 与 Placeholder 保留不动，既有占位断言不破坏。
- Windows 未运行：本轮全部证据来自 Linux offscreen；Windows 结果不以 Linux 结果替代，既有 Windows 未运行记录继续保留。
- 观察项（非本轮引入，不销账）：SQLAlchemy 2.1 `_ConnectionFairy.connection` SADeprecationWarning；既有 zipfile 重复名 UserWarning；UV-7 跨进程 / 跨机器线性化仍未验证。
- 挂账① / UV-10、UV-5、UV-7、C1–C4、D5 历史挂账继续保留；F5 是否销账由 ChatGPT 独立复核决定，本轮不自行销账。
