# 批次 D 实施 · D3.1 授权模型与持久化定向整改 · 交付说明

> 阶段：批次 D 正式实施 · D3.1（D3 独立验收"暂不通过"后的 P0-1～P0-4 定向补强 + Schema 5→6 迁移验证）。
> 设计基线：`docs/stage2d_批次D设计说明.md`（D5 最终稿）。上一阶段 D3 本地主体 `1d97b09…`、归档 `2909c94…`、回填 `68d066b…`。
> 隔离：隔离库 + `tmp_path` 测试；不连真实云盘，不写正式库与正式资料目录，不改旧版 `app/`、`dev/`，不接 M5b 执行入口 / M6 任务执行，不进入 D4–D7。
> 状态：D3.1 整改完成，**暂停等待 ChatGPT 独立复核**；未自行宣布 D3 通过，未启动 D4，未关闭批次 D。

## 1. 本轮整改问题与修复前后行为

### P0-1：强制约束 OFFICE 例外授权（生命周期 / 次数硬约束）

**修复前**：`submit_request` 直接落库调用方传入的 `lifecycle` / `max_uses`，服务端不校验；TASK / TTL 生命周期、多次授权在本批形成"不完整伪支持"，非法请求在数据库写入前未被拒绝。

**修复后**【源码确认】：
- 服务端新增硬性校验，且全部在 `with self._db.session()` **之前**完成，非法请求不落任何有效授权记录（负向用例断言 `list_grants() == []`）。
- `SUPPORTED_LIFECYCLES = {once}`、`SUPPORTED_MAX_USES = 1`；`_validate_lifecycle()` 仅接受归一化后的 `once`，`task / ttl / TASK / TTL / once-ish / None / ""` 一律拒绝；`_validate_max_uses()` 拒绝布尔、非整数、`<1`、`>1`。
- 落库强制 `max_uses=1`、`uses_remaining=1`；不接受调用方绕过。
- 本批所有通道（含 HOME 常规 DEFAULT）只支持单次；TASK / TTL 与多次授权明确拒绝，不留伪支持。
- 校验在服务端完成，不是 UI 层限制；范围 `SINGLE / SELECTED`、OFFICE 例外禁止 `ALL` 的既有硬约束保持不变（§5.3 / §4.1）。

### P0-2：数据库级原子消费

**修复前**：`consume()` 只依赖进程内 `RLock`，读行 → 校验 → 置 `CONSUMED`；跨 Service 实例 / 跨连接竞争时存在双成功窗口。

**修复后**【源码确认】：
- 核验（完整性 → `ISSUED` 且未过期 → 绑定一致）通过后，改用 SQLAlchemy `update()` 条件更新：
  `WHERE grant_id=? AND status='issued' AND uses_remaining>0`，`values(status='consumed', uses_remaining=0, consumed_at=moment)`。
- 检查更新影响行数：`rowcount != 1` 即判定并发竞争 / 已占用，抛 `GrantConsumedError`，事务回滚，不留半消费状态。
- 进程内 `RLock` 保留为同进程优化；正确性以数据库条件更新 + 影响行数为准，跨实例 / 跨连接由 SQLite 写锁串行化保证至多一个成功。
- 失败方返回明确的授权状态错误（`GrantConsumedError`），不静默成功。

### P0-3：授权完整性字段分类与篡改检查

**修复前**：`_integrity_payload` 仅覆盖部分绑定字段；`expires_at / uses_remaining / snapshot_json / status / issued_at / consumed_at` 等未纳入完整性载荷；`confirm()` 前未前置完整性校验。

**修复后**【源码确认】：
- 文件头明确 A / B / C 三类：
  - **A（必须受完整性保护的安全 / 绑定字段）**：`expires_at`、`uses_remaining`、`snapshot_json`、`object_digest`、`preview_digest`、`param_digest`；
  - **B（只能经受控状态转换修改的业务状态字段）**：`status`、`issued_at`、`consumed_at`、`expires_at`、`uses_remaining`；
  - **C（任务侧可更新的执行结果字段）**：`auth_grants` 表不含 C 类；`SUCCESS / FAILED / UNCERTAIN` 记 `task_results`，经 `grant_id / task_id` 关联，不回写授权表。
- `_integrity_payload()` 纳入上述 A/B 字段（`expires_at` / `uses_remaining` / `snapshot_json` / `status` / `issued_at` / `consumed_at` 等），时间经 `_iso()` 归一化 naive→UTC ISO。
- `confirm()` 前置 `_check_integrity()`：授权数据已不一致时不签发；`_mark_terminal()`（撤销 / 拒绝 / 漂移 / 过期）与 `recover_after_restart()` 改状态后重算 tag。
- 对象明细与摘要一致性、有效期不可被普通调用方无授权延长、使用次数不可经普通更新恢复，均由负向篡改用例覆盖。
- **诚实边界**：进程内 HMAC 仅防进程内业务层自造 / 篡改，**不防御直接改库**（§5.6.3）；同库字段（含 `issuer_ref`、`integrity_tag` 自身）不作为秘密。准入层结论不替代 M5b 执行层当场核验（执行层复核归 D4）。

### P0-4：重启恢复规则矩阵

**修复前**：重启恢复口径未对全部未消费状态做显式矩阵。

**修复后**【源码确认】：
- `_RESTART_INVALIDATING = {REQUESTED, PENDING_CONFIRM, ISSUED}`，三者重启后一律转 `EXPIRED`；`CONSUMED / REJECTED / REVOKED / EXPIRED / MISMATCH` 终态保持不变。
- 不自动重放关联任务；恢复后未消费记录不可再 `verify()` / `consume()`。
- HMAC secret 进程内随机、不落库、不跨进程；重启后旧 tag 不做跨重启验真（与一次性授权重启失效一致，§5.6.2）。

## 2. 修改文件清单与原因

### 修改源码（tracked）

| 路径 | 改动原因 |
| --- | --- |
| `src/ncm2/security/errors.py` | 新增 `GrantLifecycleNotSupportedError`、`GrantUsesInvalidError`（均继承 `GrantError`），承载生命周期 / 次数非法拒绝语义 |
| `src/ncm2/security/grant_service.py` | P0-1 生命周期 / 次数写入前硬约束；P0-2 条件更新原子消费 + 影响行数判定；P0-3 完整性载荷扩展、`confirm` 前置校验、终态 / 恢复重算 tag；P0-4 八状态重启失效矩阵；新增 `_validate_lifecycle / _validate_max_uses / _iso` 与常量 |
| `src/ncm2/security/__init__.py` | 导出两个新异常类型（`GrantLifecycleNotSupportedError`、`GrantUsesInvalidError`） |

### 新增测试

| 路径 | 改动原因 |
| --- | --- |
| `tests/test_schema_migration.py`（新增） | Schema 5→6 迁移验证：旧库样例升级、旧表旧数据完整、新表 / 索引创建、版本升 6、重复迁移幂等、新旧初始化表集合一致、隔离路径 |
| `tests/test_grant_service.py` | 追加 P0-1 生命周期 / 次数负向与正向用例、P0-2 跨实例唯一性与最终库状态、P0-3 字段篡改负向、P0-4 重启矩阵与恢复后不可执行用例 |

### 未改动（红线核对）【源码确认】

- `library/orm.py`、`db/database.py`、`db/base.py`、`tasks/`、`entry_point.py`、`issuer.py`、`permit.py`、`policy_gate.py`、`context_provider.py`、`sec_context.py`、`ui/`：本轮未改。
- 既有 `SecurityContext.covers()` 契约未改；既有 40 个 D3 定向测试未删除、未降断言。
- 旧版 `app/`、`dev/`；正式库 `library.db`；正式资料目录；真实云端适配器。

### 变更统计

`git diff --stat`：4 个 tracked 文件，+418 / -22；新增 1 个测试文件（未跟踪）。完整逐文件证据见 `docs/stage2d-impl_D3.1_rectify.diff`。

## 3. 测试结果

### 执行命令

```
cd F:\NCM\ncm2
$env:QT_QPA_PLATFORM='offscreen'
F:\NCM\rt\venv\Scripts\python.exe -m pytest tests/test_grant_service.py tests/test_schema_migration.py -q
F:\NCM\rt\venv\Scripts\python.exe -m pytest tests/ -q
```

### 统计【实际测试】

- 定向（授权服务 + 迁移）：**78 passed**，0 failed，0 skipped。
  - `tests/test_grant_service.py`：72 passed；`tests/test_schema_migration.py`：6 passed。
- 全量回归：**387 passed, 1 skipped**（D3 首版 349 passed / 1 skipped + 净增 38；既有 1 skipped 为符号链接权限自动跳过，保持原状）。

### 原始日志

- `docs/stage2d-impl_D3.1_grant_service_pytest.txt`（定向 78 passed）
- `docs/stage2d-impl_D3.1_full_pytest.txt`（全量 387 passed / 1 skipped）

## 4. 新增测试清单

### P0-1 生命周期 / 次数（`test_grant_service.py`）

1. `test_exception_non_once_lifecycle_rejected`（参数化 7：`task / ttl / TASK / TTL / once-ish / None / ""`）→ `GrantLifecycleNotSupportedError`，库中无记录。
2. `test_exception_invalid_max_uses_rejected`（参数化 7：`0 / -1 / 2 / 3 / 1.5 / True / False`）→ `GrantUsesInvalidError`，库中无记录。
3. `test_home_default_channel_rejects_non_once_and_multi_use`：HOME 通道非 ONCE / 多次同样拒绝，库中无记录。
4. `test_once_single_use_normal_request_ok`：正向 `once + 1` 正常登记，`max_uses=1 / uses_remaining=1`。

### P0-2 数据库级原子消费

1. `test_two_independent_services_compete_at_most_one`：两个独立 GrantService 实例（独立 RLock / 独立内存状态，共享服务身份），第一个占用成功，第二个再次消费必须 `GrantConsumedError`；最终库状态唯一为 `CONSUMED / uses_remaining=0 / consumed_at 非空`。
2. `test_consume_final_db_state_unique_and_correct`：竞争结束后数据库最终状态唯一且正确。
3. `test_bindings_mismatch_does_not_toggle_consumer`：绑定核验不通过不触发占用，授权保持 `ISSUED`。
4. 既有 `test_concurrent_consume_at_most_one_success`：同 Service 多线程 Barrier 竞争，至多一个成功（保留）。

### P0-3 完整性字段篡改负向

1. `test_protected_field_tampered_rejected`（参数化 8 字段）：`expires_at` 延长 / `uses_remaining=2` / `snapshot_json` / `preview_digest` / `param_digest` / `status=revoked` / `issued_at` / `consumed_at`，直接改库后 `verify` 抛 `GrantIntegrityError`。
2. `test_object_set_removed_blocked_by_integrity`：对象明细删一项，对象摘要不符 → 完整性拒绝。
3. `test_expires_at_not_extendable_after_issue`：签发后有效期不可延长。
4. `test_uses_remaining_not_restorable`：已消费记录次数不可经普通更新恢复。

### P0-4 重启恢复矩阵

1. `test_recover_matrix_invalidates_unconsumed_keeps_terminal`：八状态 `REQUESTED / PENDING_CONFIRM / ISSUED / CONSUMED / REJECTED / REVOKED / EXPIRED / MISMATCH`，前三类转 `EXPIRED`，五类终态保持；返回转失效条数 3。
2. `test_recovered_unconsumed_grants_not_executable`：重启失效后旧授权不可再 `verify` / `consume`，旧请求 / 预览不可再 `confirm`。

### Schema 5→6 迁移（`test_schema_migration.py`）

1. `test_upgrade_preserves_legacy_tables_and_data`：旧表 `books / metadata_op_records / book_files / book_archive_entries / tasks / task_events / task_logs / task_results` 样例数据升级后完整、字段值不丢、行数核验。
2. `test_upgrade_creates_d3_tables_and_indexes`：`auth_grants / auth_grant_objects / security_audit_events` 三表与关键索引创建。
3. `test_schema_version_advances_to_6`：版本号升到当前 `SCHEMA_VERSION`。
4. `test_repeated_migration_is_idempotent`：重复 `create_all` 不报错、不丢数据、版本仍 6。
5. `test_fresh_init_table_set_matches_upgraded`：空库初始化与旧库升级表集合一致。
6. `test_legacy_db_uses_isolated_path`：迁移库位于隔离 `tmp_path`。

## 5. 专项报告

### 5.1 Schema 5→6 迁移验证报告【实际测试】

- 构造方式：先 `Database.create_all()` 全量建表 → DROP 批次 D 三表 → 旧九表插样例数据 → `schema_meta` 写 `"5"`，模拟真实结构 schema5 旧库；再新建 `Database` 走当前 `create_all()` 升级路径。未用全新空库初始化成功代替旧库迁移验收。
- 结论：旧表旧数据完整；三新表 + 索引创建；版本 6；重复迁移幂等；新旧初始化表集合一致。6 例通过。
- 边界：当前 `create_all()` 为 `checkfirst` 建表 + 写版本号，尚无独立 ALTER 迁移框架；旧库列结构变更迁移框架归 02 专题（§5.1）。本批仅隔离库建表，不迁移正式库。

### 5.2 重启恢复测试报告【实际测试】

- 八状态矩阵：`REQUESTED / PENDING_CONFIRM / ISSUED` → `EXPIRED`；`CONSUMED / REJECTED / REVOKED / EXPIRED / MISMATCH` 保持。
- 恢复后未消费记录不可再核验 / 占用；已 CONSUMED 保持终态；不自动重放任务。
- 同进程未重启的事务回滚场景（仍 `ISSUED` 可重新核验占用）与进程重启失效场景按 §4.3.3 / §5.6.1 区分。

### 5.3 并发 / 跨实例测试报告

- **同实例多线程竞争**【实际测试】：`test_concurrent_consume_at_most_one_success`，Barrier 双线程，至多一个成功，失败方 `GrantConsumedError`。
- **跨 Service 实例唯一性**【实际测试】：`test_two_independent_services_compete_at_most_one`，独立实例再次消费被拒，最终库状态唯一正确。
- **跨进程竞争**【未验证 / 边界】：HMAC secret 进程内随机、不落库，第二进程无法共享同一授权身份，完整性层先拒绝跨进程身份；跨进程长期授权与跨进程竞争归 08 凭据专题，本轮不造跨进程 mock。
- 条件更新 + `rowcount` 是跨实例 / 跨连接原子性的正确性依据；进程内 RLock 仅为同进程优化。

### 5.4 设计稿逐项对照表

| 设计条款 | 源码文件 / 函数 | 当前实现 | 测试用例 | 验收结果 | 偏差 / 结论 |
| --- | --- | --- | --- | --- | --- |
| §4.3 状态枚举无 EXECUTED；CONSUMED 永久终态 | `grant_service.py` 状态常量；`test_grant_state_has_no_executed_status` | 授权侧八状态，无 `executed`；执行结果记 `task_results` | 既有 `test_grant_state_has_no_executed_status`、`test_consume_once_sets_consumed_terminal` | 【源码确认】通过 | 无偏差 |
| §4.3.1 单次占用、并发拒绝、状态分离 | `consume()` 条件更新 | `uses_remaining 1→0`，`CONSUMED` 终态；占用≠成功 | `test_second_consume_after_consumed_rejected`、427、563、595 | 【实际测试】通过 | 无偏差 |
| §4.4 失效条件（对象 / 哈希 / 目标 / 有效期 / 模式） | `verify()` / `_check_bindings` | 逐项绑定核验，任一不符拒绝 | 既有 12 项 mismatch 用例 | 【实际测试】通过 | 无偏差 |
| §4.5 一次性 ONCE / max_uses=1 | `submit_request` + `_validate_lifecycle / _validate_max_uses` | 本批仅 ONCE / 1；写入前拒绝非法 | P0-1 四组用例 | 【实际测试】通过 | 无偏差 |
| §5.1 schema 5→6，隔离库建表不迁正式库 | `db/database.py` `SCHEMA_VERSION="6"`；`orm.py` 三表 | 三新表 + 版本号 | 迁移 6 例 | 【实际测试】通过 | 无偏差；独立 ALTER 迁移框架归 02 专题 |
| §5.2 auth_grants 字段 | `orm.AuthGrantRow` | 字段与 §5.2 一致；C 类执行结果字段不入本表 | 定向全量 | 【源码确认】通过 | 无偏差 |
| §5.3 auth_grant_objects 明细；SINGLE/SELECTED 非空；OFFICE 例外禁 ALL | `orm.AuthGrantObjectRow`；`_validate_scope_hard_constraints` | 明细一对多；空对象 / ALL 拒绝 | 既有 scope / object 用例 | 【实际测试】通过 | 无偏差 |
| §5.4 security_audit_events 仅结构 | `orm.SecurityAuditEventRow` | 本轮仅建空表结构；写入 / 脱敏 / 受控视图归 D6 | — | 【源码确认】通过 | 偏差：审计未落库，按阶段边界留待 D6 |
| §5.6.1 重启未消费一次性授权失效 | `recover_after_restart` + `_RESTART_INVALIDATING` | 三态转 EXPIRED，终态保持 | 722、754 + 既有 386/406/413 | 【实际测试】通过 | 无偏差 |
| §5.6.2 密钥进程内生命周期 | `GrantService.__init__` secret / issuer_ref | 随机 32B，不落库、不跨进程 | 既有 `test_cross_service_integrity_rejected` | 【源码确认】通过 | 长期授权密钥方案待拍板 |
| §5.6.3 HMAC 诚实边界 | `_check_integrity` / `compute_tag` | 仅防进程内自造 / 篡改；不防直接改库 | P0-3 篡改负向 | 【源码确认】通过 | 文档未夸大防篡改能力 |
| §7.2 完整绑定项（grant_id / task_id / 对象 / 动作 / 目标 / 参数摘要 / 预览摘要 / 哈希版本） | `verify()` / `_check_bindings` | 八项逐项核验 | 既有 mismatch 用例 | 【实际测试】通过 | 无偏差 |
| §13 D3 范围（三表 / 状态机 / 完整性 / 一次性消费 / 崩溃并发） | 授权服务 + 三表 | 本轮未接 M5b 入口、未接 M6 执行 | 定向 + 全量 | 【源码确认】通过 | D4/D5 边界保持 |

## 6. 隔离与未变更证据

- 测试全部 `tmp_path` 隔离 SQLite；隔离库 `F:\NCM\data_ncm2\Database\ncm2.db` 未被本轮写脏：**184,320 B / 2026-12-19 13:15:32** 未变【源码确认 + 实测文件属性】。
- 正式库 `F:\NCM\data\Database\library.db`：**919,183,360 B / 2026-12-18 15:54:33** 未变【实测文件属性】。
- 未连接真实云盘；未上传 / 下载真实资料；未执行 MOVE / DELETE / 覆盖；未接入 M5b 执行入口、M6 任务执行；所有危险开关保持 False。
- `git add` 限定本批 `ncm2/src/ncm2/security/`、`ncm2/tests/test_grant_service.py`、`ncm2/tests/test_schema_migration.py` 与本批 docs；旧版 `app/`、`dev/` 与历史遗留未跟踪件不纳入。

## 7. 安全边界与诚实口径

- 准入 ALLOWED 不等于执行许可；M5b 执行入口重新核验真实授权 / 对象 / 动作 / 范围 / 当前模式 / ro-rw 等级归 D4。
- `Source.EXCEPTION` 仍是调用方传入的准入意向，不是真实授权凭证；真实授权记录、对象明细、状态机、有效期、一次性消费由本轮授权服务承载。
- 本批未实现授权跨进程同步、多端一致性、审计落库与字段级脱敏；例外对象数量上限、审计留存周期、脱敏清单、模式配置防篡改、长期授权密钥方案仍为待拍板项，按保守默认拒绝处理。
- T01–T38 仍为实施阶段待落地测试；本轮新增用例为 D3.1 授权服务 / 迁移单元与集成测试，**不代表 T01–T38 全部已执行通过**，也不代表真实云端功能已验收。

## 8. 提交与归档（待回填）

- 本地主体提交：`〈待回填〉`（父提交 `68d066b4d30d10f8884d0ca7990f5a70565e1446`）。
- GitHub 归档提交：`〈待回填〉`（父归档 D3 `2909c94e3dea37bf97c840c19be3f2bad5087297`）。
- 提交文件清单：见 §2 修改源码 / 新增测试表 + 本批 docs（2 份日志 + 1 份 diff + 本说明）。
- 归档时点远端 blob SHA：归档后由 `gh api` 核对回填。
