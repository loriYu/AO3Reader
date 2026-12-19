# D3 测试覆盖与真实性核对（D3-Final-Test-Coverage）

> 核对对象：归档 HEAD `54a903d` 的 `tests/` 目录与归档日志。
> 运行环境：隔离 `tmp_path` SQLite；`QT_QPA_PLATFORM=offscreen`；解释器 `rt/venv`（Python 3.13 / pytest 9.2）。未连接真实云盘，未写正式库。

## 一、D3 相关测试文件（归档 HEAD）【源码确认】

| 测试文件 | 职责 | Blob SHA（HEAD） |
| --- | --- | --- |
| `tests/test_grant_service.py` | 授权状态机、绑定要素、生命周期/次数约束、快照一致性、一次性原子消费、并发竞争、完整性篡改、重启矩阵、终态保持 | `d84320e0fc44eafe63bc90b7ec3180af90145213` |
| `tests/test_schema_migration.py` | Schema 5→6 伪旧库升级、旧表旧数据保留、新表/索引、版本推进、重复迁移幂等、新旧初始化表集合一致、隔离路径 | `94c2969e55644e5e20bf35ccb5f78f00843be805` |
| `tests/test_zzz_grant_startup_wiring.py` | 完整装配路径：启动恢复失效、终态保持、恢复前槽位不开放、失败关闭、二次装配幂等、受控槽位注册 | `bdeb8f87cc2c2966d59de94f62b3456ee845ffd8` |

## 二、各轮测试结果（按轮次分列，不叠加）【归档日志核对】

| 轮次 | 定向（授权/迁移/装配） | 全量回归 | 日志文件 |
| --- | --- | --- | --- |
| D3 首版 | 40 passed（3.39s） | 349 passed, 1 skipped（18.21s） | `stage2d-impl_D3_grant_service_pytest.txt` / `stage2d-impl_D3_full_pytest.txt` |
| D3.1 | 78 passed（5.64s） | 387 passed, 1 skipped（21.26s） | `stage2d-impl_D3.1_grant_service_pytest.txt` / `stage2d-impl_D3.1_full_pytest.txt` |
| D3.1b | 79 passed（6.16s） | 388 passed, 1 skipped（21.45s） | `stage2d-impl_D3.1b_grant_service_pytest.txt` / `stage2d-impl_D3.1b_full_pytest.txt` |
| D3.1c | 84 passed（7.25s） | 393 passed, 1 skipped（22.96s） | `stage2d-impl_D3.1c_grant_service_pytest.txt` / `stage2d-impl_D3.1c_full_pytest.txt` |

### 本轮（D3-Final-Audit）隔离复现【实际测试】

| 范围 | 结果 | 耗时 | 命令口径 |
| --- | --- | --- | --- |
| 定向：`test_grant_service.py` + `test_schema_migration.py` + `test_zzz_grant_startup_wiring.py` | **84 passed** | 7.05s | `pytest tests/test_grant_service.py tests/test_schema_migration.py tests/test_zzz_grant_startup_wiring.py -q` |
| 全量：`tests/` 目录 | **393 passed, 1 skipped** | 21.81s（另次 22.26s） | `pytest tests/ -q` |

定向 84 构成：grant 73 + migration 6 + startup 5（参数化展开后以日志计数为准）。

> 注：仓库根存在历史打包残留 `_upload_r7…r12/` 等目录，其内同名测试模块会导致 pytest 收集时 basename 冲突；全量必须显式指定 `tests/` 目录收集，残留目录不参与本批回归（非 D3 测试，未纳入统计）。

## 三、测试真实性核查【源码确认】

### 3.1 数据层真实性
- fixture `service`（test_grant_service.py L47–53）：真实 `Database(tmp_path/"ncm2.db")` → `create_all()` → 真实 `GrantService(db)`；无内存桩替换数据库层。
- 装配测试 `_seed_grants`（test_zzz L55–66）：前置实例落一条 ISSUED、一条 CONSUMED 后关闭连接，再经 `create_application` 重新装配。

### 3.2 mock / monkeypatch 使用情况
- 未发现对授权服务核心安全逻辑（状态机、条件更新、完整性计算、恢复矩阵）打桩或 mock。
- `test_zzz_grant_startup_wiring.py` 仅两处 monkeypatch：
  - `test_recovery_failure_fails_closed`：替换 `recover_after_restart` 抛 `RuntimeError`，属**故障注入**，用于验证失败关闭路径；真实恢复逻辑由 `test_full_assembly_*` / `test_second_assembly_is_idempotent` 经完整装配路径验证。
  - `test_grant_slot_not_published_before_recovery`：spy 包裹 recover，仅观测槽位时机，不改判定结果。
- 无"只验证函数被调用、不核对数据库最终状态"的安全用例；占用/失效/终态断言均回读 `service.get(grant_id)` / `list_grants()` 核对库内状态。

### 3.3 并发测试真实性
- 同实例竞争：`test_concurrent_consume_at_most_one_success`，Barrier(2) 两线程同实例 `consume`；断言 1 成功、1 `GrantConsumedError`、终态 CONSUMED。
- 跨实例顺序视图：`test_two_independent_services_compete_at_most_one`，双实例独立 RLock，先 a 成功后 b 拒绝（顺序调用，用于视图唯一性，非并发）。
- 跨实例真并发：`test_two_independent_services_true_concurrent_consume`，双实例 Barrier(2) 同时 `consume`；三桶分类 `success/denied/unexpected`；`OperationalError` 等非预期异常归 `unexpected`，**不被捕获后统一算作授权拒绝**；断言 1 成功、1 `GrantConsumedError`、终态 CONSUMED / `uses_remaining=0` / `consumed_at` 非空 / 记录唯一。
- 边界：双实例共享同一隔离 `Database` 入口（同一 Engine，NullPool 每会话独立连接）；跨独立 Engine、跨进程竞争未覆盖（见 OpenIssues OI-4）。

### 3.4 启动恢复测试路径
- 完整应用装配路径（`main.create_application → Ncm2Application`）：`test_full_assembly_expires_unconsumed_and_keeps_terminal`、`test_recovery_failure_fails_closed`、`test_second_assembly_is_idempotent`。
- 局部上下文路径：`test_grant_slot_not_published_before_recovery`、`test_grant_slot_is_controlled_registration`（直接构造 `AppContext`，用于槽位时机与受控注册断言）。
- 不存在"测试内直接调 `recover_after_restart()` 代替装配路径"来冒充启动接线的用例；装配路径用例均经 `create_application`。

### 3.5 迁移测试构造
- `_build_schema5_legacy_db`（test_schema_migration.py L79–95）：现行 ORM 全量 `create_all` → `DROP TABLE IF EXISTS` 批次 D 三表 → 注入样例旧数据 → `schema_meta` 版本回写 5。
- 属**伪旧库**，非真实历史 Schema 5 导出快照；可证明范围与不可证明范围见 `D3_Final_Acceptance_Matrix.md` #19 与 OpenIssues OI-5、OI-6。

## 四、跳过测试说明【实际测试：`pytest tests/ -q -rs`】

| 用例 | 原因 | 与 D3 关系 |
| --- | --- | --- |
| `tests/test_path_guard.py::test_symlink_outside_rejected`（L81 `pytest.skip`） | 当前环境无创建符号链接特权：WinError 1314（`pytest-of-Lori/.../escape.lnk`） | 无关 D3 授权；路径守卫既有用例，环境性自动跳过，原状保留，未删除、未弱化 |

除该 1 例 skipped 外，D3 授权 / 迁移 / 装配用例无 skip、无 xfail。

## 五、未覆盖场景（详见 OpenIssues）

- OI-1：未知枚举（mode/action/scope/source 逐个非法值）独立负向用例。
- OI-2：`confirm()` 路径直接打桩篡改后的完整性负向用例。
- OI-3：部分 A 类载荷字段（mode/action/scope/source/target_drive/target_path/task_id/max_uses）缺独立篡改负向用例。
- OI-4：跨独立 Database Engine、跨进程竞争未验证。
- OI-5：真实历史 Schema 5 列/约束/索引/关联一致性未验证。
- OI-6：迁移中断 / 异常回滚行为无专门用例；启动装配中途异常的资源清理无测试覆盖。
- OI-7：M5b/M6 执行层授权重验接线（归 D4/D5）。
- OI-8：审计事件写入 / 脱敏 / 受控视图（归 D6）。
- OI-9：跨重启长期授权密钥方案（归 08 凭据专题）。
