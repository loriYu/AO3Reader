# D7 批次 F · F5 复核整改 —— 软件回滚脱节 / 审计强制 fail-closed / 程序版本边界（待独立复核）

> 基线 HEAD：`0602587db8a87bed4ecaed08d7dc320f5165b120`（推送前本地与 origin/main 一致）。
> 性质：上一轮方案 2 交付经 ChatGPT 独立复核未通过，本轮**只修复复核指出的三个缺口**，不进入其他批次，不改 F1–F4、D4–D7 已有安全机制，不处理 UI，不解除生产门禁。既有通过测试保留，不删减、不降低断言。
> 状态：停在待 ChatGPT 独立复核。本轮不宣布 D7-F 整体通过，不自行销账 UV-5，不进入下一批，不开始功能整合开发。

## 一、复核指出的三个缺口与本轮整改

### 1. 缺口一：软件回滚造成数据库与正文脱节（已整改）

**复核问题**：上一轮 `backup_software()` 备份整个 DB，`restore_software()` 整库替换 DB 文件却保留 Library 正文；现有测试只检查新增正文文件仍存在，没有检查其数据库关联。整库替换会抹掉发布后新增的 Book / BookFile 元数据，正文文件留在 Library 成为静默孤儿；发布后更新的正文哈希也可能与 DB 记录不符；任务 / 授权 / 审计表是否适合整体回滚未重新界定。

**本轮整改**（`src/ncm2/core/snapshot_backup.py`）：

- 明确数据范围分组（模块常量）：
  - `SOFTWARE_STATE_TABLES`：软件运行状态表，软件回滚可从快照合并覆盖。当前隔离库内仅 `mode_state`（模式 / 授权等级 / 代际单行状态）；规则 / 配置来自代码常量，不落库，不在该列表内。
  - `USER_DATA_TABLES`：用户资料数据表（`books / book_files / book_versions / book_archive_entries / book_distinct_pairs / metadata_op_records / review_tasks / review_items / credential_entries / vault_meta / credential_migration_runs / remote_identity_links / auth_grants / auth_grant_objects / candidates`），软件回滚必须保留当前，不得覆盖、删除或抹除发布后新增的元数据。
  - `OPERATION_LOG_TABLES`：操作 / 审计记录表（`security_audit_events / audit_intents / tasks / task_events / task_logs / task_results / upload_tasks / delete_tasks / clean_tasks`），软件回滚必须保留当前，避免抹掉发布后产生的真实授权、审计事件与任务操作记录。
  - `PRESERVED_ON_SOFTWARE_ROLLBACK = USER_DATA_TABLES + OPERATION_LOG_TABLES`。
- 软件独立回滚**不再整库替换 DB 文件**，改为表级合并（`_merge_software_state` / `_merge_table`）：快照库仍为整库存档，恢复时只读取软件状态表，在当前库单事务内覆盖这些表；资料表与操作 / 审计记录表当前行一律不删除、不覆盖。
- 软件回滚后核对（`_check_software_rollback`）：
  1. 软件状态表内容与快照一致；
  2. 必须保留的用户资料 / 操作记录表数量不得少于切换前（`_check_preserved_counts`）；
  3. 以当前 DB 现算配对清单，双向核对 DB 记录 ↔ 当前 Library 正文（存在性、大小、SHA-256、文件名）；
  4. 反向扫描 Library 实际文件，比对 DB 资料记录，多出的正文判为孤儿正文 fail-closed（`_verify_body_orphans`）。
- 完整灾难恢复（full 批次）保持基线语义：DB + Library 整库回到快照时点，配对清单按快照核对，未改动。

### 2. 缺口二：审计服务 None 绕过（已整改）

**复核问题**：上一轮 `_audit_ready()` 在 `audit=None` 时直接放行；`_begin_audit / _mark_started / _complete_audit / _audit_event` 也在 audit=None 时静默跳过，危险操作可能在没有可靠审计服务的情况下执行。

**本轮整改**：

- 新增 `_require_audit()`：备份 / 恢复 / 软件回滚 / 发布失败标记 / 发布回滚等危险操作入口前置校验；审计入口缺失（`None`）在**任何副作用发生前**抛 `SnapshotError` 阻断。
- `_begin_audit()`：审计登记抛异常收口为 `SnapshotError`；`begin_intent` 返回 `None` 或 `persisted=False`（库与 journal 均不可靠）时阻断，不留伪造的已持久化意图。
- `_mark_started()`：审计入口或意图句柄缺失、`mark_started` 未可靠持久化时阻断。
- `_audit_event()`：结果事件落库未持久化（`persisted=False`）时 fail-closed，不用内存日志冒充持久化审计。
- 既有 `AuditService` 三档可靠来源（DB / journal / 不可用）判定与 D6 补写恢复机制未改动；既有 STARTED 未持久化阻断、失败兜底审计闭环保留。

### 3. 缺口三：明确程序发布回滚边界（已厘清）

**复核问题**：上一轮 `rollback_release()` 只恢复数据快照，不恢复程序文件版本；不得把数据快照回滚描述成程序版本回滚。

**本轮厘清**：

- 模块 docstring 与回滚方法注释明确：**数据快照回滚不等同于程序版本回滚**；程序文件版本由版本控制系统（Git）/ 发布管理承担，不在 F5 安全回滚范围内。F5 只负责发布前数据保护与数据恢复。
- 全仓核查：当前没有独立的隔离程序发布 / 版本管理实现；`vault_migration.rollback()` 仅限凭据迁移演练，不是软件库 / 数据版本回滚。此事实如实记录，不虚构程序回滚能力。
- 回滚记录标注 `restore_body` 与单元类型，不宣称已恢复程序文件版本。

## 二、测试与结果

### 2.1 测试文件

- `tests/test_d7_f5_backup_restore_rollback.py`：F5 隔离集成测试。既有 36 例保留未删；本轮新增 9 例。其中上一轮 `test_release_rollback_software_unit_keeps_body` 内"DB 回到 v1 一本"的断言与复核新口径（软件回滚不抹除新增资料元数据）冲突，按复核裁定改为断言两本 DB 记录都保留并双向配对通过；用例本身与其余断言保留。

### 2.2 环境（Linux offscreen）

- vm Ubuntu 22.04.5；Python 3.12.11（`/opt/python3.12/bin/python3`）；pytest 9.2.0；SQLAlchemy 2.1.9；cryptography 51.0.1；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`。
- 运行方式：`PYTHONPATH=src QT_QPA_PLATFORM=offscreen python -m pytest tests/test_d7_f5_backup_restore_rollback.py -v`。

### 2.3 F5 定向组结果

- 45 passed / 0 failed（14.28s）。逐用例结果见 `stage2d-impl_D7-批次F5_备份恢复回滚_复核整改_Linux_result.txt`。
- 本轮新增 9 例：
  - 缺口一（5 例）：
    1. `test_software_rollback_keeps_new_book_metadata`：发布后新增资料，软件回滚保留新增 Book / BookFile 元数据与正文，配对通过。
    2. `test_software_rollback_keeps_updated_body_and_hash`：发布后更新原正文并同步哈希，软件回滚保留更新后正文，DB 哈希与正文仍匹配。
    3. `test_software_rollback_keeps_deleted_body_removed`：发布后删除资料，软件回滚不把已删资料恢复回来。
    4. `test_software_rollback_body_hash_mismatch_fails_closed`：正文被改、DB 哈希未同步，配对核对 fail-closed；失败回退后切换前数据未被破坏。
    5. `test_software_rollback_orphan_body_fails_closed`：删 DB 记录留孤儿正文，孤儿扫描 fail-closed。
  - 缺口二（4 例）：
    6. `test_dangerous_ops_blocked_without_audit`：审计入口缺失时备份 / 恢复 / 软件回滚 / 发布失败标记 / 回滚全部 fail-closed，无副作用。
    7. `test_backup_blocked_when_intent_unpersisted`：`begin_intent` 返回 `persisted=False`，执行前审计不可用，阻断备份。
    8. `test_backup_blocked_when_begin_intent_raises`：审计登记抛异常，视为审计不可用，阻断备份。
    9. `test_result_event_persist_failure_fails_closed`：结果事件落库未持久化，成功路径补记审计时 fail-closed。

### 2.4 全量回归

- 命令：`PYTHONPATH=src QT_QPA_PLATFORM=offscreen python -m pytest tests/ -q`。
- 结果：1181 passed / 2 skipped / 0 failed（214.94s）。全量结果见 `stage2d-impl_D7-批次F5_备份恢复回滚_复核整改_full_regression.txt`。
- 2 个 skipped 为既有 Windows 专用路径用例（`test_d6_audit_service.py:391/396`，Windows 目录同步机制缺口 fail-closed 专用），Linux 下按设计跳过，非本轮引入。
- 观察记录：全量首跑曾出现 `test_scheduler.py::test_same_type_mutex` 单次失败；单独重跑与整文件重跑均通过，判定为既有调度时序 flaky，与本轮改动无代码路径交集；本轮全量留证跑为 0 failed。

## 三、边界与未决项（如实记录，不伪成功）

- 仅隔离 SQLite、隔离临时目录、虚构资料、模拟发布环境；不连小蓝云盘 / 缤纷云，不使用真实凭据；不碰正式数据库、正式资料目录，不执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 恢复。
- 未改 F1–F4、D4–D7 既有安全机制；未放宽授权、审计、一次性许可或 fail-closed 规则；未动 UI、导航布局、主题方案；未解除生产门禁；未新增演示数据以外的业务对象。
- `core/backup_storage.py` 的 `BackupStorage` Protocol 与 `BackupStoragePlaceholder` 保留不动；既有占位断言不破坏。
- Windows 未运行：本轮全部证据来自 Linux offscreen；Windows 结果不以 Linux 结果替代。既有 Windows 未运行记录继续保留。
- 观察项（非本轮引入，不销账）：SQLAlchemy 2.1 `_ConnectionFairy.connection` SADeprecationWarning；既有 zipfile 重复名 UserWarning；UV-7 跨进程 / 跨机器线性化仍未验证。
- 挂账① / UV-10、UV-5、UV-7、C1–C4、D5 历史挂账继续保留；F5 是否销账由 ChatGPT 独立复核决定，本轮不自行销账。
