# 批次 D 实施 · D3.1b 第二轮定向补证 · 交付说明

> 阶段：批次 D 正式实施 · D3.1b（D3.1 第一轮归档 `82ef505…` 后，ChatGPT 第二轮复核要求的定向补证）。
> 设计基线：`docs/stage2d_批次D设计说明.md`（D5 最终稿）。
> 隔离：隔离库 + `tmp_path` 测试；不连真实云盘，不写正式库与正式资料目录，不改旧版 `app/`、`dev/`，不接 M5b 执行入口 / M6 任务执行，不进入 D4–D7。
> 状态：D3.1b 补证完成，**暂停等待 ChatGPT 独立复核**；未自行宣布 D3 通过，未启动 D4，未关闭批次 D。

> 结论标注口径：【源码确认】= 直接读取源码 / 调用链确认；【实际测试】= 本轮 pytest 真实执行结果；【未验证】= 当前环境 / 阶段未覆盖或受阻；【设计边界】= 既定威胁模型与不防御范围。

## 1. 本轮补证范围与结论概览

| 复核项 | 本轮处理 | 结论标注 |
| --- | --- | --- |
| P0-2 独立实例真并发竞争 | 新增双 GrantService 实例、Barrier 同步真正并发 `consume` 用例 | 【实际测试】+【源码确认】 |
| P0-4 启动恢复调用链核查 | 追踪真实启动入口，确认授权恢复**尚未接线**；仅出最小修订方案，未擅自改生产装配 | 【源码确认】【未验证·缺口】 |
| Schema 5→6 迁移证据边界 | 保留 6 例，明确标注伪旧库验证范围与未覆盖边界 | 【源码确认】【设计边界】【未验证】 |
| 全量 / 定向回归 | 定向 79 passed；全量 388 passed, 1 skipped | 【实际测试】 |

本轮**未修改**生产源码 `src/`；变更仅落在测试文件与本轮 docs（见 §6 文件清单）。

## 2. P0-2：独立实例真并发竞争测试

### 2.1 新增用例

`tests/test_grant_service.py :: test_two_independent_services_true_concurrent_consume`

- 同一隔离 SQLite 文件、同一隔离 `Database` 入口；
- 两个独立 `GrantService` 实例 `svc_a / svc_b`，**共享同一 `secret` 与 `issuer_ref`**（完整性身份一致，可互相核验同一授权），各自持有**独立进程内 `RLock`** 与独立内存状态；
- 每次 `consume` 取用独立 `Session`；原子性由数据库条件更新 + 影响行数保证（`consume()` 内 `update ... WHERE status='issued' AND uses_remaining>0`，`rowcount != 1` 抛 `GrantConsumedError`）【源码确认】；
- `threading.Barrier(2)` 同步两线程，同时对同一 `grant_id` 执行 `consume`；
- 断言：恰好 **1 个成功**、**1 个明确拒绝**；拒绝方为 `GrantConsumedError`；非预期异常（含 SQLite `OperationalError`、屏障异常）单独归入 `unexpected` 列表，**不被捕获后统一算作授权消费失败**，断言 `unexpected` 为空；
- 终态：库内仅 **1 条**授权记录，状态 `CONSUMED`、`uses_remaining=0`、`consumed_at` 非空。

既有对照用例（保留未改）：
- `test_concurrent_consume_at_most_one_success`：同实例 Barrier 双线程并发；
- `test_two_independent_services_compete_at_most_one`：双实例**顺序**跨实例视图拒绝；
- `test_cross_service_integrity_rejected`：不同 secret / issuer 跨签发器拒绝。

### 2.2 并发稳定性与二分记录【实际测试】

- 基线（第一轮归档 `82ef505…` 测试集）全量连跑 3 次：`387 passed, 1 skipped`，稳定。
- 纳入"双 Database 独立 engine 同路径"形态时，全量叠加既有 B5 调度线程后出现概率性 `Fatal Python error: Aborted`；崩溃堆栈位于**既有 B5 线程**：
  - 工作线程：`tasks/repository.py:332 update_progress` → `ui/main_window.py:171 on_progress` → `library/writer.py:263 apply_batch` → `tasks/scheduler.py:249 _execute`；
  - 主线程：`tasks/repository.py:76 list` ← `tests/test_ui_b5.py:57 _wait` / `:126 test_batch_dialog_preview_and_submit_task`。
- 二分结果：单 Service 双线程全量稳定；双 Service 双线程为触发因子。该 abort 根因属既有 `Database` NullPool + WAL 的底层连接线程归属脆弱点（`db/database.py`、`tasks/scheduler.py`、`library/writer.py`、`tasks/repository.py`、`ui/main_window.py`），**在本轮 D3 范围外，未做修改**（红线：不改无关模块）。
- 本轮处置：双实例并发用例在两线程 `join()` 后显式 `gc.collect()` 回收并发线程可能残留的底层 DBAPI 连接对象，避免延迟到后续 B5 调度线程踩踏。加入该回收后全量连跑 8 次：均 `388 passed, 1 skipped`，未再出现 abort。

### 2.3 并发证据边界【设计边界】【未验证】

- 本用例以**共享隔离库 + 双 Service 实例 + 独立会话**实现；"独立 Database engine / 独立连接池"形态在当前既有线程模型下会在全量叠加触发上述 abort，本轮未保留该形态。
- **跨进程竞争**：当前 HMAC secret 进程内随机、不落库，第二进程无法共享同一授权身份；跨进程 / 跨长期授权密钥归 08 凭据专题，本轮【未验证】，未伪造跨进程测试。
- 底层连接线程归属脆弱点的根治（连接严格绑定线程 / 改用进程内单写者队列等）属后续数据库层专题；本轮仅以测试层回收规避叠加扰动。

## 3. P0-4：启动恢复调用链核查

### 3.1 真实启动调用链【源码确认】

| 层 | 文件 / 函数 | 行号 | 职责 |
| --- | --- | --- | --- |
| 顶层入口 | `main.py :: main()` | 33–43 | 解析参数 → `create_application()` → `exec()` |
| 装配工厂 | `main.py :: create_application()` | 26–30 | 返回 `Ncm2Application` |
| 应用装配 | `ui/app.py :: Ncm2Application.__init__` | 32–76 | 装配 db / 入口 / 读者 / 写回 / 归档 / 仓储 / 调度器 |
| 数据层 | `context.py :: AppContext.attach_database()` | 42–49 | 装配隔离 `Database`，挂 `db_session` 槽 |
| 安全入口 | `context.py :: AppContext.attach_protected_entry()` | 51–76 | 仅装配 `PathGuard / HashService / SecurityContext / PermitIssuer / ProtectedOperationEntry`；**未装配 `GrantService`** |
| 既有启动恢复 | `ui/app.py:71–72` `TaskRecovery.reconcile_on_start()` | — | M6 任务侧恢复（未完成任务归位 / 待核验），**与授权服务无关** |
| 既有启动恢复 | `ui/app.py:73` `scheduler.restore_pending()` | — | M6 待处理任务重新入内存队列 |

全 `src/` 检索 `GrantService(`：仅 `security/grant_service.py:189` 类定义与 `security/__init__.py:43` 导出；**无任何生产装配点**。检索 `recover_after_restart`：仅 `grant_service.py:496` 定义与 `tests/test_grant_service.py` 内直接调用；**启动链未调用**。

### 3.2 核查结论【未验证·缺口】

- 启动路径**尚未实例化 `GrantService`，也未调用 `recover_after_restart()`**；授权服务对外开放前的启动恢复目前**未接线**。
- 现有恢复测试（`test_grant_service.py` 中 `test_recover_after_restart_expires_unconsumed`、`test_restart_expired_grant_cannot_be_consumed`、`test_consumed_grant_not_reused_after_restart`、`test_recover_matrix_invalidates_unconsumed_keeps_terminal`、`test_recovered_unconsumed_grants_not_executable`）均为**直接调用** `recover_after_restart()`，**未覆盖启动装配路径**。
- 因此本轮**不声称**"启动恢复已完成"；启动装配路径确实执行恢复的测试证据当前缺失【未验证】。

### 3.3 最小修订方案（待独立确认，本轮未实施）

> 按复核要求：未接线项先提最小方案，等待独立确认后再实施；本轮不擅自扩展生产范围。

1. 在 `attach_database()` 之后、授权服务对外开放与 `scheduler.start()` 之前，实例化 `GrantService(db)`，挂到 `AppContext`（新增授权服务槽位，或经 `entry` 内部持有，不向外暴露适配器）；
2. 紧接调用 `grant_service.recover_after_restart()`，完成未消费一次性授权失效；
3. **失败关闭**：恢复过程抛异常时不继续启动、不继续暴露旧授权（拒绝进入可用授权状态）；
4. 补装配路径测试：走完整 `create_application()` / `Ncm2Application` 装配链（而非直接调方法），装配前预置一条 `ISSUED` 授权 → 启动装配后断言该授权已被恢复转 `EXPIRED`、启动链确实执行了恢复；
5. 恢复顺序必须先于任何授权取用 / 调度器启动；恢复动作与 M6 `TaskRecovery` 职责分离，互不替代。

## 4. Schema 5 → 6 迁移证据边界

### 4.1 保留的现有用例【实际测试】

`tests/test_schema_migration.py` 6 例全部保留：
1. `test_upgrade_preserves_legacy_tables_and_data`：旧表与样例数据完整保留；
2. `test_upgrade_creates_d3_tables_and_indexes`：批次 D 三张新表与关键索引创建；
3. `test_schema_version_advances_to_6`：版本号推进到 6；
4. `test_repeated_migration_is_idempotent`：重复迁移幂等、不丢数据；
5. `test_fresh_init_table_set_matches_upgraded`：空库初始化与升级库表集合一致；
6. `test_legacy_db_uses_isolated_path`：测试库位于隔离 `tmp_path`。

### 4.2 证据边界标注【源码确认】【设计边界】【未验证】

- 旧库由**现行 ORM 建表后 `DROP` 批次 D 三表、再把 `schema_meta` 版本号改回 5** 构造，属**伪旧库**，不是真实历史 Schema 5 结构快照。
- 上述 6 例**可证明**：新表 / 索引创建、注入样例旧数据保留、版本推进、幂等、新旧表集合一致、隔离路径。
- **不能证明**：历史 Schema 5 的全部列、约束、索引与现行测试库逐列一致。仓库内未取得真实旧库 DDL 或结构快照；真实历史结构一致性属【未验证 / 设计边界】，待取得真实旧库 DDL / 结构快照后另行补验。
- 全程使用 `tmp_path` 隔离 SQLite；**未连接、未修改**正式 `library.db`，未写正式资料目录。

## 5. 测试统计【实际测试】

| 套件 | 结果 | 说明 |
| --- | --- | --- |
| 定向（grant + migration） | **79 passed**（grant 73 + migration 6），0 failed / 0 skipped | 日志：`stage2d-impl_D3.1b_grant_service_pytest.txt` |
| 全量 `tests/` | **388 passed, 1 skipped** | 基线 387 + 新并发用例 1；`1 skipped` 为符号链接权限自动跳过，原状保留 |

- 既有测试未删除、未降低断言；关键安全逻辑未 mock；新增用例真实调用 `GrantService` 与数据库层。
- T01–T38 仍按实际落地记录，**未提前标记通过**；本轮新增测试不代表 T 系列通过。

## 6. 修改文件清单

| 文件 | 变更 | 原因 |
| --- | --- | --- |
| `tests/test_grant_service.py` | 新增 `test_two_independent_services_true_concurrent_consume`（双实例 Barrier 真并发 + 终态断言 + 非预期异常隔离 + 收尾 gc 回收） | P0-2 独立实例真并发竞争补证 |
| `tests/test_schema_migration.py` | 模块 docstring 与 `_build_schema5_legacy_db` 注释补证据边界标注 | 迁移伪旧库验证范围 / 未覆盖边界明确化 |
| `docs/stage2d-impl_D3.1b_grant_service_pytest.txt` | 新增 | 定向 79 passed 原始日志 |
| `docs/stage2d-impl_D3.1b_full_pytest.txt` | 新增 | 全量 388 passed 1 skipped 原始日志 |
| `docs/stage2d-impl_D3.1b_rectify.diff` | 新增 | 本轮测试文件逐文件变更证据 |
| `docs/stage2d-impl_D3.1b_补证说明.md` | 新增（本文件） | 本轮补证报告 |

生产源码 `src/` 本轮零改动；`app/`、`dev/` 历史遗留未跟踪 / 既有改动一律未纳入提交。

## 7. 隔离与未变更证据

- 未连接真实云盘；未上传 / 下载 / MOVE / DELETE / 覆盖任何真实资料；未执行云端写操作。
- 未接入 M5b 执行链、M6 任务执行链；未启动 D4 / D5 / D6 / D7。
- 未修改正式数据库、正式资料目录、旧版 `app/`、`dev/`；危险开关保持 `False`。
- 隔离库 `data_ncm2/Database/ncm2.db`：184,320 B / 2026-12-19 13:15:32，未变【源码确认】。
- 正式库 `data/Database/library.db`：919,183,360 B / 2026-12-18 15:54:33，未变，只读未写【源码确认】。

## 8. 提交与归档（待回填）

- 本地主体提交：`〈待回填〉`（父提交 `〈待回填，D3.1 回填提交 262f441…〉`）。
- GitHub 归档提交：`〈待回填〉`（父归档 `82ef5055b11c732328ab13719dd2e11122d32dae`）。
- 归档时点远端 blob SHA：归档后由 `gh api` 核对回填。

## 9. 未决与边界

- 授权服务启动恢复接线：待独立确认 §3.3 最小方案后实施，并补装配路径测试。
- 跨独立引擎 / 跨进程竞争：受既有线程模型与进程内 secret 限制，本轮【未验证】，归数据库层 / 08 凭据专题。
- 真实历史 Schema 5 结构一致性：待取得旧库 DDL / 结构快照后补验。
- `security_audit_events` 维持仅建结构；写入 / 脱敏 / 受控视图归 D6。
