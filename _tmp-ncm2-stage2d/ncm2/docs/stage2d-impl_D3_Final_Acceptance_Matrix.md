# D3 最终验收矩阵（D3.1e 定稿合并版）

> 本文件为 D3.1e 最终验收材料合并定稿，合并 D3.1c、D3-Final-Audit（`906059e`）、D3.1d（`9065648`）三轮材料；底稿为归档目录既有 `D3_Final_Acceptance_Matrix.md`，状态与数字以当前归档 HEAD `9065648b5a7096991724160a34ace8282bc9fb82` 源码与归档日志为准。
> 设计基线：`docs/stage2d_批次D设计说明.md`（§4 状态机、§5 持久化模型、§5.6 密钥与重启失效、§7.2 绑定项、§7.4 重启核验、§9 审计边界）。
> 归档目录：`_tmp-ncm2-stage2d/ncm2/`；远端 `loriYu/AO3Reader` main。

## 状态标签口径（本轮定稿统一用词）

- 源码列：**已通过源码复核**（归档源码逐行核对）／**部分通过**／**未验证**／**不适用**。
- 测试列：**已通过测试补证**（归档日志中存在真实运行结果）／**部分通过**／**未验证**／**不适用**。
- 边界列：**后续阶段处理**（设计明确划归 D4/D5/D6/其他专题）／**设计允许边界**（本批模型范围外，源码与文档一致但证据未取得）。
- 禁止把"未发现问题"写成"已通过"；源码复核、日志核对、实际运行三者分列，不混为一谈。

## 验收范围分层（消除 OI-5 阻塞口径歧义）

本轮 D3 验收证据按两个互不混叠的范围分别判定：

### A 层：D3 授权服务核心模型（P0-1～P0-4）

- 参数校验、生命周期/状态约束、原子消费与条件更新、并发竞争保护、HMAC 完整性、启动恢复与未消费失效、槽位开放时序，按归档源码与归档日志独立判定。
- OI-4（跨独立 Engine / 跨进程竞争）继续**未验证**；OI-6a/6b/6d 保留**观察缺口**；OI-5 不属于 A 层核心模型证据。
- OI-5 **不得被写成已通过**；它不参与 A 层 P0-1～P0-4 是否闭环的判定。

### B 层：Schema 5→6 历史数据库兼容性（独立迁移专题）

- 现有伪旧库测试仅证明已覆盖的建表、旧数据保留、版本推进、幂等与隔离行为；真实历史 Schema 5 的列、约束、索引、关联关系仍**未验证**（OI-5）。
- 阻塞口径：**若** D3 总体验收范围纳入"真实历史数据库兼容性"，OI-5 即为阻塞项；**若**本轮 D3 授权模型验收不包含该兼容性，则 OI-5 作为独立迁移专题登记，不得标记为通过。
- 本轮设计范围：D3 授权服务核心模型；真实历史库兼容性归数据迁移核对专题（OI-5），不在本轮授权模型验收内。

## 一、核心授权模型矩阵（22 项）

| # | 验收项 | 源码位置 / 函数 | 测试文件与用例（归档 tests/） | 源码状态 | 测试状态 | 剩余限制 / 归属 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 授权申请参数合法性（模式/动作/范围/来源枚举、类别与动作一致） | `security/grant_service.py::submit_request` L215；枚举解析 `_parse_enum` L111；类别映射 `policy.py::action_category` | `test_request_to_issued_flow_binds_objects_and_digests`、`test_home_default_upload_request_ok`；OI-1 负向 `test_unknown_enum_rejected_before_write[mode/action/scope/source-*]`（4 例，`test_grant_service.py` L855） | 已通过源码复核 | 已通过测试补证 | 未知枚举在 `session()` 打开前抛 `GrantInvalidStateError` 且不落库；执行层动作复核归 D4/D5（见 #21） |
| 2 | 一次性授权生命周期约束（仅 ONCE，TASK/TTL 拒绝，不留伪支持） | `_validate_lifecycle` L543；`SUPPORTED_LIFECYCLES={once}` L53 | `test_exception_non_once_lifecycle_rejected`（task/ttl/TASK/TTL/once-ish/None/"" 7 项）、`test_home_default_channel_rejects_non_once_and_multi_use` | 已通过源码复核 | 已通过测试补证 | 非 ONCE 写入前拒绝，不落库 |
| 3 | 授权次数限制（max_uses=1；拒 0/负数/多次/非整数/布尔） | `_validate_max_uses` L559；布尔先于整数判定；落库固定 `SUPPORTED_MAX_USES=1` L285–286 | `test_exception_invalid_max_uses_rejected`（0/-1/2/3/1.5/True/False 7 项）、`test_home_default_channel_rejects_non_once_and_multi_use`、`test_once_single_use_normal_request_ok` | 已通过源码复核 | 已通过测试补证 | 非法次数写入前拒绝，不留可放行记录 |
| 4 | 授权对象与对象集合完整性（明细一对多、集合/哈希/版本一致） | `_normalize_objects`、`_objects_signature/_objects_digest`、`_load_objects`、`_check_bindings`；ORM `AuthGrantObjectRow`（orm.py） | `test_verify_object_set_mismatch_rejected`、`test_verify_object_hash_mismatch_rejected`、`test_verify_object_version_mismatch_rejected`、`test_object_set_removed_blocked_by_integrity` | 已通过源码复核 | 已通过测试补证 | 集合/哈希/版本不符即 `GrantMismatchError`；明细删除一项由对象摘要检出 |
| 5 | 授权动作及范围约束（OFFICE 例外禁 ALL、动作白名单、SINGLE=1、SELECTED≤上限） | `_validate_scope_hard_constraints` L570；白名单 `policy.py::EXCEPTION_ALLOWED_ACTIONS={CLOUD_UPLOAD}`；上限 `DEFAULT_MAX_EXCEPTION_OBJECTS=20` | `test_office_exception_all_scope_rejected`、`test_office_exception_non_upload_action_rejected`（参数化动作）、`test_office_exception_selected_over_limit_rejected`、`test_exception_objects_empty_rejected`、`test_single_scope_requires_exactly_one_object`、`test_single_scope_one_object_ok` | 已通过源码复核 | 已通过测试补证 | 例外通道服务层签发前校验；执行层（M5b）动作复核归 D4/D5（见 #21） |
| 6 | 授权预览与参数摘要一致性（预览快照、参数规范化摘要） | `_preview_digest`、`_param_digest`；`finalize_preview`；`_check_bindings` | `test_preview_digest_changes_when_objects_change`、`test_verify_param_digest_mismatch_rejected`、`test_verify_preview_digest_mismatch_rejected` | 已通过源码复核 | 已通过测试补证 | 对象变化刷新预览摘要；执行前比对预览/参数摘要 |
| 7 | 授权确认前完整性校验（数据不一致不得签发 ISSUED） | `confirm` L341：先 `_check_integrity` L350，再 `_assert_transition` L351；`_check_integrity` L795 | `test_protected_field_tampered_rejected`（verify 路径）；OI-2 负向 `test_confirm_rejects_tampered_pending_before_issue`（`test_grant_service.py` L872，直接调 `confirm()`，不经 verify 代替） | 已通过源码复核 | 已通过测试补证 | 顺序为"完整性 → 状态转换 → 置 ISSUED"；篡改后直接 confirm 拒绝签发，状态保持 PENDING_CONFIRM |
| 8 | 签发后完整性保护（HMAC 载荷、状态变更重算标签） | `_integrity_payload` L772、`_write_integrity_tag` L790、`_check_integrity` L795；`compute_tag` 来自 `permit.py` | `test_tampered_record_blocked_by_integrity_tag`、`test_cross_service_integrity_rejected`、`test_protected_field_tampered_rejected`（8 字段参数化）；OI-3 `test_a_class_field_tampered_rejected[mode_snapshot/source/target_path/task_id/max_uses]`（5 例，L908） | 已通过源码复核 | 已通过测试补证 | A/B 类字段纳入载荷；状态变更后重算标签；跨签发身份拒绝；五字段逐项篡改均被完整性拒绝 |
| 9 | 有效期不得被普通调用方延长 | `expires_at` 仅 `submit_request` 写入；纳入载荷；无公开 setter；`_assert_active_issued` 过期只读拒绝 | `test_expires_at_not_extendable_after_issue` | 已通过源码复核 | 已通过测试补证 | 篡改 `expires_at` 先被完整性拒绝；核验过期不静默回写终态 |
| 10 | 消费次数不得被普通更新恢复 | `uses_remaining` 仅经 confirm 重置、consume 条件置 0、recover 置 0；无普通恢复路径 | `test_uses_remaining_not_restorable` | 已通过源码复核 | 已通过测试补证 | 已消费记录改回次数由完整性拒绝 |
| 11 | 数据库原子消费（条件更新 + 影响行数，不仅依赖进程内锁） | `consume` L424：`update().where(status=issued AND uses_remaining>0)`；`result.rowcount != 1` 抛 `GrantConsumedError`；会话异常回滚 `db/database.py::session` | `test_concurrent_consume_at_most_one_success`、`test_two_independent_services_true_concurrent_consume`、`test_consume_final_db_state_unique_and_correct`、`test_bindings_mismatch_does_not_toggle_consumer` | 已通过源码复核 | 已通过测试补证 | DB 条件更新兜底；rowcount 判定竞争；绑定不符不触发占用、授权保持 ISSUED |
| 12 | 同一 Service 实例并发竞争（至多一个成功） | 同 #11；实例内 `self._lock` RLock + DB 条件更新 | `test_concurrent_consume_at_most_one_success`（Barrier(2) 两线程，1 成功 1 `GrantConsumedError`） | 已通过源码复核 | 已通过测试补证 | 同实例多线程竞争至多一个占用 |
| 13 | 两个独立 Service 实例并发竞争 | 双实例独立 RLock、独立内存状态；共享隔离库与完整性身份（secret/issuer_ref）；独立 Session | `test_two_independent_services_compete_at_most_one`（顺序视图唯一性）、`test_two_independent_services_true_concurrent_consume`（Barrier(2) 真并发；success/denied/unexpected 三桶分类，OperationalError 归 unexpected 不算拒绝；终态唯一） | 已通过源码复核 | 已通过测试补证 | 双实例真并发至多一个成功，终态唯一；共享同一 `Database`/Engine；跨独立 Engine、跨进程未验证（OI-4） |
| 14 | 重启后未消费一次性授权失效 | `recover_after_restart` L496：`lifecycle=once` 且状态 ∈ {requested,pending_confirm,issued} → expired；写失效原因、`uses_remaining=0`、重算标签 | `test_recover_after_restart_expires_unconsumed`、`test_recover_matrix_invalidates_unconsumed_keeps_terminal`、`test_recovered_unconsumed_grants_not_executable` | 已通过源码复核 | 已通过测试补证 | 未消费三态重启失效；失效后不可 verify/consume/confirm |
| 15 | 已消费/已拒绝/已撤销等终态保持 | `TERMINAL_STATUSES` L56；`_assert_transition`；恢复矩阵终态分支 | `test_recover_matrix_invalidates_unconsumed_keeps_terminal`（CONSUMED/REJECTED/REVOKED/EXPIRED/MISMATCH 保持）、`test_terminal_grant_cannot_be_rewritten`、`test_consumed_grant_not_reused_after_restart` | 已通过源码复核 | 已通过测试补证 | 终态不可被静默改写；重启不回退为可执行状态 |
| 16 | 启动恢复自动执行（真实装配入口，非直调 recover） | `ui/app.py::__init__` L44→L48：`attach_database()` → `attach_grant_service(db)`；`context.py::attach_grant_service` L80–101 实例化 → `recover_after_restart()` → 挂槽位；入口 `main.py::create_application` | `test_full_assembly_expires_unconsumed_and_keeps_terminal`（经 `create_application([])` 完整装配）、`test_second_assembly_is_idempotent` | 已通过源码复核 | 已通过测试补证 | 恢复在真实应用装配链自动执行；非测试内直调 recover 代替 |
| 17 | 恢复失败时失败关闭 | `attach_grant_service`：recover 异常不吞、上抛；未成功前不 `attach`；`Ncm2Application.__init__` 异常穿透，`run` 不进入可用态 | `test_recovery_failure_fails_closed`；OI-6 `test_recovery_failure_preserves_original_error_and_blocks_grant_slot`（`test_grant_startup_resilience.py` L52，完整装配链 + 干净 ctx 复刻，原始异常类型/消息保留、槽位 None） | 已通过源码复核 | 已通过测试补证 | 恢复失败阻止授权服务开放；不留可用授权服务 |
| 18 | 授权服务开放顺序正确（恢复先于入口开放；恢复前槽位不可取用） | `app.py` L48 先于 `attach_protected_entry` L49；槽位受控注册 `_SLOTS` context.py L23–28；`attach/get` 未知槽位抛 KeyError L103–115 | `test_grant_slot_not_published_before_recovery`（恢复前/恢复期间槽位 None，恢复后就位）、`test_grant_slot_is_controlled_registration`（受控槽位 + 未知槽位 KeyError） | 已通过源码复核 | 已通过测试补证 | 恢复完成前业务取不到授权服务；授权槽位受控注册 |
| 19 | Schema 5→6 迁移及证据边界（B 层：历史库兼容性，独立迁移专题） | `db/database.py::SCHEMA_VERSION="6"`；`create_all`；ORM 三表（orm.py）；迁移测试 `tests/test_schema_migration.py`（6 例） | `test_upgrade_preserves_legacy_tables_and_data`、`test_upgrade_creates_d3_tables_and_indexes`、`test_schema_version_advances_to_6`、`test_repeated_migration_is_idempotent`、`test_fresh_init_table_set_matches_upgraded`、`test_legacy_db_uses_isolated_path` | 已通过源码复核 | 部分通过（仅限伪旧库覆盖行为） | **伪旧库已覆盖**：新表/索引、样例旧数据保留、版本推进、重复迁移幂等、新旧初始化表集合一致、隔离路径。**未验证（OI-5）**：真实历史 Schema 5 的列、约束、索引、关联关系一致性；无真实旧库 DDL/快照。分层阻塞口径见下"验收范围分层"与 `stage2d-impl_D3_Final_Open_Issues.md` OI-5 |
| 20 | HMAC、进程内 secret 与跨进程安全边界 | secret `secrets.token_bytes(32)`，不落库/不跨进程；`_check_integrity` 同库 `issuer_ref` 身份比对；模块 docstring 边界声明 | `test_cross_service_integrity_rejected`（跨签发身份拒绝） | 已通过源码复核 | 部分通过 | 进程内随机 secret 防业务层自造/篡改；**不防御直接改库、不提供跨进程/跨端不可抵赖**；跨重启长期密钥归 08 凭据专题（OI-9） |
| 21 | 授权记录与任务执行结果职责分离（无 EXECUTED；结果归任务侧） | 状态集不含 executed；`CONSUMED` 永久终态；结果 `SUCCESS/FAILED/UNCERTAIN` 记 `task_results`，经 grant_id/task_id 关联，不回写授权表 | `test_grant_state_has_no_executed_status`、`test_consume_once_sets_consumed_terminal`、`test_second_consume_after_consumed_rejected` | 已通过源码复核 | 部分通过 | 授权侧不记"执行成功"；占用成功 ≠ 副作用落定；M5b 执行入口对授权记录的重验接线当前未接入，归 D4/D5（OI-7） |
| 22 | 审计事件与 D6 职责边界 | `SecurityAuditEventRow`（orm.py）仅建结构；`src/ncm2/security/` 无审计写入路径、无 `audit_service` | 无写入侧测试（本批不提供） | 已通过源码复核 | 不适用 | 审计表结构已建；写入/脱敏/受控视图归 D6（OI-8） |

## 二、P0 整改闭环复查（对照 D3.1 / D3.1b / D3.1c / D3.1d 复核意见）

### P0-1 参数与生命周期约束【已通过源码复核 / 已通过测试补证】
- 校验全部在数据库 Session 创建之前：`submit_request` 完成枚举/生命周期/次数/范围/对象校验，之后才 `with self._db.session()`。
- 拒绝类型：布尔（`isinstance(bool)` 先判）、浮点（非 int）、非法枚举（`_parse_enum` 返回 None）、超范围值（0/负/>1）。
- 强制一次性、单次使用：`SUPPORTED_LIFECYCLES={once}`、`SUPPORTED_MAX_USES=1`；落库固定 `max_uses/uses_remaining=1`。
- 非法申请不产生可用记录：负向用例均断言 `service.list_grants() == []`；OI-1 未知枚举四例写入前拒绝、不落库。

### P0-2 原子消费【已通过源码复核 / 已通过测试补证；跨引擎与跨进程未验证】
- 条件更新：`WHERE status='issued' AND uses_remaining>0`；`rowcount != 1` 判竞争/已占用，回滚抛 `GrantConsumedError`。
- 独立实例真并发：双实例 Barrier(2)，success/denied/unexpected 分类；非预期异常（含 SQLite OperationalError）不被吞作拒绝。
- 异常分类：预期拒绝走 `GrantConsumedError`；其余异常进 `unexpected` 桶断言为空。
- 验证范围：同进程、共享隔离库、双 Service 实例 + 独立 Session；**跨独立 Database Engine、跨进程竞争未验证**（OI-4）。

### P0-3 授权完整性【已通过源码复核 / 已通过测试补证】
- 载荷字段（`_integrity_payload` L772–788）：grant_id、mode、category、action、scope、source、lifecycle、target_drive、target_path、task_id、max_uses、expires_at、uses_remaining、snapshot_json、preview_digest、param_digest、status、issued_at、consumed_at、对象集合摘要。
- 字段分类（文件头表）：A 类安全/绑定字段；B 类受控状态字段；C 类执行结果字段（本批授权表不含，归任务侧）。
- 状态变更后重算标签：confirm/finalize_preview/_mark_terminal/consume/recover 均调 `_write_integrity_tag`。
- 事务边界：标签重算与状态更新在同一 Session 事务内；会话异常 rollback（database.py）。
- 延长有效期/恢复次数：无公开 setter；普通调用方不可延长 `expires_at`、不可恢复 `uses_remaining`。
- OI-3 复核：mode/source/target_path/task_id/max_uses 五字段逐项篡改经 `verify()` 触发完整性拒绝，无漏保护、无绕过路径。
- 边界：进程内 HMAC 不防直接改库（#20）。

### P0-4 启动恢复【已通过源码复核 / 已通过测试补证】
- 真实启动入口：`main.create_application → Ncm2Application.__init__`，DB 装配后先 `attach_grant_service`，再装配 protected entry 与任务恢复。
- 开放顺序：恢复成功才挂 `grant_service` 槽位；恢复前槽位不可取。
- 失败关闭：recover 异常上抛，不挂槽位，装配中断；OI-6 用例保留原始异常类型/消息。
- 绕过路径：`src/` 内 `GrantService` 实例化仅 `context.py:91` 一处；无生产代码绕过装配直接 `GrantService(db)`。
- 职责分离：授权恢复（`recover_after_restart`）与 M6 `TaskRecovery.reconcile_on_start/restore_pending` 互不替代；任务侧恢复在 `app.py` L77–78。

## 三、D3.1d 补证项状态（相对 D3-Final-Audit 底稿的更新）

| 补证编号 | 底稿状态 | D3.1d 结果 | 定稿状态 |
| --- | --- | --- | --- |
| OI-1 未知枚举写入前拒绝 | 测试盲点（待补用例） | 4 例参数化负向通过，断言抛错 + 不落库 | 已通过测试补证 |
| OI-2 篡改 PENDING_CONFIRM 后直接 confirm() | 测试盲点（待补用例） | 1 例通过，抛 `GrantIntegrityError`，状态不置 ISSUED；未以 verify 代替 | 已通过测试补证 |
| OI-3 A 类载荷字段逐项篡改 | 测试盲点（待补用例） | 5 例参数化通过（mode/source/target_path/task_id/max_uses） | 已通过测试补证 |
| OI-6 迁移异常 / 恢复异常 / 清理异常 | 测试盲点（部分无覆盖） | 3 例通过：建表迁移异常失败关闭、恢复异常保留原始错误并封锁槽位、closer 异常不外抛 | 部分通过（OI-6a/6b 仍缺口，见 Open Issues） |

## 四、矩阵结论摘要

- 授权服务自身范围内的 P0-1～P0-4：源码闭环；归档日志内定向 97 passed、全量 406 passed / 1 skipped（数字见 `stage2d-impl_D3_Final_Evidence_Index.md` 与归档日志）。
- 未闭环项均为设计明确划归后续阶段/专题的边界，或隔离环境内尚无法安全模拟的观察缺口，详见 `stage2d-impl_D3_Final_Open_Issues.md`。
- 分层判定：A 层核心模型证据独立于 B 层历史库兼容性；OI-5（真实历史 Schema 5 结构）属 B 层独立迁移专题，对 A 层核心模型不阻塞，对 B 层历史库兼容性为阻塞项，状态保持**未验证**。
- 本矩阵不构成 D3 通过结论；最终放行由独立复核拍板。
