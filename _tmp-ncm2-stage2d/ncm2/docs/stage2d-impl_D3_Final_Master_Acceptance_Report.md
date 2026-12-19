# D3 最终总验收报告（Master Acceptance Report）

> 阶段：D3 授权服务核心模型最终总验收汇总（基于已归档证据的材料整理与核对，**非新一轮开发、非新一轮测试、非启动 D4**）。
> 核对基线：归档 HEAD `7c9f5cfd9c05d92494eb6deb117e74c0b38346b7`（父 `aa6689958f3c2553ec746a9c9c934f389d9d080d`），远端 `loriYu/AO3Reader` `main`，归档目录 `_tmp-ncm2-stage2d/ncm2/`。
> 设计基线：`docs/stage2d_批次D设计说明.md`（§4 状态机、§5 持久化模型、§5.6 密钥与重启失效、§7.2 绑定项、§7.4 重启核验、§9 审计边界）。
> 隔离声明：本轮未修改生产源码、未修改测试代码、未修改正式数据库与正式数据；未连接真实云盘；未执行上传/下载/MOVE/DELETE/覆盖；未接入 M5b/M6；未启动 D4–D7；未改变任何危险开关；未删除或弱化既有测试、断言及归档记录。本轮整理人员**未在归档侧重跑 pytest**，测试结果一律以 D3.1d 归档日志为准。

## 状态词口径（本报告统一用词）

- **已通过**：归档源码逐行复核闭环，且归档日志中存在对应真实运行结果（源码复核与日志运行分列）。
- **部分通过**：既定范围内证据成立，但仍有明确保留缺口或边界未覆盖。
- **未通过**：已确认的必须缺陷（本批 A 层无此结论）。
- **未验证**：证据尚未取得，隔离环境内无法安全模拟，或归属独立专题；**不得写成已通过**。
- **不属于本轮验收范围**：设计明确划归后续阶段/专题，本批只确认结构就位或边界声明。

---

## 一、完整整改与证据链（D3 首版 → D3.1f）

远端归档链（`git rev-parse` / `gh api` 核对；测试数字为各轮归档日志记录，**不跨轮次相加**）：

| 轮次 | 归档提交 SHA | 父归档 SHA | 整改内容 | 归档日志测试统计（日志证据） |
| --- | --- | --- | --- | --- |
| D3 首版 | `2909c94e3dea37bf97c840c19be3f2bad5087297` | `c6b44a7f13d75701390157bda997b07e8ebb562d`（D2.1） | 授权持久化模型 + 状态机首版（授权记录/对象明细/预览快照摘要/一次性原子消费/完整性 HMAC/重启失效/并发拒绝；无 EXECUTED 态） | 定向 40 passed；全量 349 passed, 1 skipped |
| D3.1 | `82ef5055b11c732328ab13719dd2e11122d32dae` | `2909c94e3dea37bf97c840c19be3f2bad5087297` | P0-1～P0-4 定向整改：生命周期/次数写入前硬约束、DB 条件更新原子消费、完整性载荷扩展与篡改负向、重启八状态矩阵、Schema 5→6 迁移测试 | 定向 78 passed；全量 387 passed, 1 skipped |
| D3.1b | `52de8915f385da170a9d75ebf36b4501af825d7d` | `82ef5055b11c732328ab13719dd2e11122d32dae` | 双 GrantService 实例 Barrier 真并发补证 + 迁移伪旧库证据边界标注 | 定向 79 passed；全量 388 passed, 1 skipped |
| D3.1c | `54a903daf375713754032cce59dd6c33daa78e61` | `52de8915f385da170a9d75ebf36b4501af825d7d` | P0-4 授权服务启动恢复生产接线（DB 装配后实例化、先 recover 再挂受控槽位、失败关闭、二次装配幂等；授权恢复与 M6 TaskRecovery 职责分离） | 定向 84 passed（7.25s）；全量 393 passed, 1 skipped（22.96s） |
| D3-Final-Audit | `906059e3eba2eaf577aee77bd85dd47694c78a04` | `54a903daf375713754032cce59dd6c33daa78e61` | 最终验收准备五份材料（仅文档，未改生产代码） | 复用 D3.1c 记录 84 / 393；本轮未新增运行 |
| D3.1d | `9065648b5a7096991724160a34ace8282bc9fb82` | `906059e3eba2eaf577aee77bd85dd47694c78a04` | OI-1/2/3/6 最小测试补证（仅测试 + 材料，未改生产源码） | 定向 **97 passed, 0 skipped**（7.26s）；全量 **407 collected / 406 passed, 1 skipped**（22.67s） |
| D3.1e | `aa6689958f3c2553ec746a9c9c934f389d9d080d` | `9065648b5a7096991724160a34ace8282bc9fb82` | D3 最终验收材料合并定稿（四份 md + 本轮 diff，仅文档） | 复用 D3.1d 记录 97 / 406；本轮未新增运行 |
| D3.1f | `7c9f5cfd9c05d92494eb6deb117e74c0b38346b7` | `aa6689958f3c2553ec746a9c9c934f389d9d080d` | 提交追溯补全 + OI-5 两层验收口径统一（仅文档） | 复用 D3.1d 记录 97 / 406；本轮未新增运行、未复跑 pytest |

链校验：D3.1d 父 = D3-Final-Audit `906059e…`；D3.1e 父 = D3.1d `9065648…`；D3.1f 父 = D3.1e `aa66899…`，与任务基线一致。

**当前测试基线（D3.1d 归档日志）**：定向 97 passed, 0 skipped；全量 407 collected，406 passed，1 skipped。唯一 skipped：`tests/test_path_guard.py::test_symlink_outside_rejected`（L81 `pytest.skip`），原因：当前 Windows 环境无创建符号链接特权，WinError 1314；与 D3 授权无关，原状保留，未删除、未弱化。`test_preview_unchanged_marked_skipped` 用例名含 "skipped" 但结果为 PASSED，不计入 skipped。运行环境：Windows-11 win32，Python 3.13.18，pytest 9.2.0（pluggy 1.7.0），`QT_QPA_PLATFORM=offscreen`，隔离 `tmp_path` SQLite。

---

## 二、22 项验收矩阵最终状态

> 源码位置/函数与测试用例名取自归档 `tests/` 与 `src/`；Blob 见 §九。分层：**A** = D3 授权服务核心模型（P0-1～P0-4）；**B** = Schema 5→6 历史数据库兼容性；**后续** = 明确划归 D4/D5/D6/其他专题。

| # | 验收项 | 分层 | 源码证据（归档位置 / 函数） | 测试证据（归档测试文件 / 用例） | 最终状态 | 剩余限制 / 归属 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 授权申请参数合法性（模式/动作/范围/来源枚举、类别与动作一致；OI-1） | A | `security/grant_service.py::submit_request` L215；`_parse_enum` L111；`policy.py::action_category` | `test_request_to_issued_flow_binds_objects_and_digests`、`test_home_default_upload_request_ok`；OI-1 `test_unknown_enum_rejected_before_write[mode/action/scope/source-*]`（4 例，`test_grant_service.py` L855） | **已通过** | 未知枚举在 `session()` 打开前抛 `GrantInvalidStateError` 且不落库；执行层动作复核归 D4/D5（见 #21） |
| 2 | 一次性授权生命周期约束（仅 ONCE，TASK/TTL 拒绝，不留伪支持） | A | `_validate_lifecycle` L543；`SUPPORTED_LIFECYCLES={once}` L53 | `test_exception_non_once_lifecycle_rejected`（task/ttl/TASK/TTL/once-ish/None/"" 7 项）、`test_home_default_channel_rejects_non_once_and_multi_use` | **已通过** | 非 ONCE 写入前拒绝，不落库 |
| 3 | 授权次数限制（max_uses=1；拒 0/负数/多次/非整数/布尔） | A | `_validate_max_uses` L559；布尔先于整数判定；落库固定 `SUPPORTED_MAX_USES=1` L285–286 | `test_exception_invalid_max_uses_rejected`（0/-1/2/3/1.5/True/False 7 项）、`test_home_default_channel_rejects_non_once_and_multi_use`、`test_once_single_use_normal_request_ok` | **已通过** | 非法次数写入前拒绝，不留可放行记录 |
| 4 | 授权对象与对象集合完整性（明细一对多、集合/哈希/版本一致） | A | `_normalize_objects`、`_objects_signature/_objects_digest`、`_load_objects`、`_check_bindings`；ORM `AuthGrantObjectRow`（orm.py） | `test_verify_object_set_mismatch_rejected`、`test_verify_object_hash_mismatch_rejected`、`test_verify_object_version_mismatch_rejected`、`test_object_set_removed_blocked_by_integrity` | **已通过** | 集合/哈希/版本不符即 `GrantMismatchError`；明细删除一项由对象摘要检出 |
| 5 | 授权动作及范围约束（OFFICE 例外禁 ALL、动作白名单、SINGLE=1、SELECTED≤上限） | A | `_validate_scope_hard_constraints` L570；`EXCEPTION_ALLOWED_ACTIONS={CLOUD_UPLOAD}`；`DEFAULT_MAX_EXCEPTION_OBJECTS=20` | `test_office_exception_all_scope_rejected`、`test_office_exception_non_upload_action_rejected`、`test_office_exception_selected_over_limit_rejected`、`test_exception_objects_empty_rejected`、`test_single_scope_requires_exactly_one_object`、`test_single_scope_one_object_ok` | **已通过** | 例外通道服务层签发前校验；执行层（M5b）动作复核归 D4/D5 |
| 6 | 授权预览与参数摘要一致性（预览快照、参数规范化摘要） | A | `_preview_digest`、`_param_digest`；`finalize_preview`；`_check_bindings` | `test_preview_digest_changes_when_objects_change`、`test_verify_param_digest_mismatch_rejected`、`test_verify_preview_digest_mismatch_rejected` | **已通过** | 对象变化刷新预览摘要；执行前比对预览/参数摘要 |
| 7 | 授权确认前完整性校验（数据不一致不得签发 ISSUED；OI-2） | A | `confirm` L341：先 `_check_integrity` L350，再 `_assert_transition` L351；`_check_integrity` L795 | `test_protected_field_tampered_rejected`（verify 路径）；OI-2 `test_confirm_rejects_tampered_pending_before_issue`（`test_grant_service.py` L872，直接调 `confirm()`） | **已通过** | 顺序"完整性 → 状态转换 → 置 ISSUED"；篡改后直接 confirm 拒绝签发，状态保持 PENDING_CONFIRM；未以 verify 代替 |
| 8 | 签发后完整性保护（HMAC 载荷、状态变更重算标签；OI-3） | A | `_integrity_payload` L772、`_write_integrity_tag` L790、`_check_integrity` L795；`compute_tag` 来自 `permit.py` | `test_tampered_record_blocked_by_integrity_tag`、`test_cross_service_integrity_rejected`、`test_protected_field_tampered_rejected`（8 字段参数化）；OI-3 `test_a_class_field_tampered_rejected[mode_snapshot/source/target_path/task_id/max_uses]`（5 例，L908） | **已通过** | A/B 类字段纳入载荷；状态变更后重算标签；跨签发身份拒绝；五字段逐项篡改均被完整性拒绝 |
| 9 | 有效期不得被普通调用方延长 | A | `expires_at` 仅 `submit_request` 写入；纳入载荷；无公开 setter；`_assert_active_issued` 过期只读拒绝 | `test_expires_at_not_extendable_after_issue` | **已通过** | 篡改 `expires_at` 先被完整性拒绝；核验过期不静默回写终态 |
| 10 | 消费次数不得被普通更新恢复 | A | `uses_remaining` 仅经 confirm 重置、consume 条件置 0、recover 置 0；无普通恢复路径 | `test_uses_remaining_not_restorable` | **已通过** | 已消费记录改回次数由完整性拒绝 |
| 11 | 数据库原子消费（条件更新 + 影响行数，不仅依赖进程内锁） | A | `consume` L424：`update().where(status=issued AND uses_remaining>0)`；`result.rowcount != 1` 抛 `GrantConsumedError`；会话异常回滚 `db/database.py::session` | `test_concurrent_consume_at_most_one_success`、`test_two_independent_services_true_concurrent_consume`、`test_consume_final_db_state_unique_and_correct`、`test_bindings_mismatch_does_not_toggle_consumer` | **已通过** | DB 条件更新兜底；rowcount 判定竞争；绑定不符不触发占用、授权保持 ISSUED |
| 12 | 同一 Service 实例并发竞争（至多一个成功） | A | 同 #11；实例内 `self._lock` RLock + DB 条件更新 | `test_concurrent_consume_at_most_one_success`（Barrier(2) 两线程，1 成功 1 `GrantConsumedError`） | **已通过** | 同实例多线程竞争至多一个占用 |
| 13 | 两个独立 Service 实例并发竞争 | A | 双实例独立 RLock、独立内存状态；共享隔离库与完整性身份（secret/issuer_ref）；独立 Session | `test_two_independent_services_compete_at_most_one`（顺序视图唯一性）、`test_two_independent_services_true_concurrent_consume`（Barrier(2) 真并发；success/denied/unexpected 三桶分类；终态唯一） | **部分通过** | 双实例真并发至多一个成功、终态唯一；共享同一 `Database`/Engine。**跨独立 Engine、跨进程未验证（OI-4）** |
| 14 | 重启后未消费一次性授权失效 | A | `recover_after_restart` L496：`lifecycle=once` 且状态 ∈ {requested,pending_confirm,issued} → expired；写失效原因、`uses_remaining=0`、重算标签 | `test_recover_after_restart_expires_unconsumed`、`test_recover_matrix_invalidates_unconsumed_keeps_terminal`、`test_recovered_unconsumed_grants_not_executable` | **已通过** | 未消费三态重启失效；失效后不可 verify/consume/confirm |
| 15 | 已消费/已拒绝/已撤销等终态保持 | A | `TERMINAL_STATUSES` L56；`_assert_transition`；恢复矩阵终态分支 | `test_recover_matrix_invalidates_unconsumed_keeps_terminal`（CONSUMED/REJECTED/REVOKED/EXPIRED/MISMATCH 保持）、`test_terminal_grant_cannot_be_rewritten`、`test_consumed_grant_not_reused_after_restart` | **已通过** | 终态不可被静默改写；重启不回退为可执行状态；CONSUMED 为永久终态，执行失败不可复用 |
| 16 | 启动恢复自动执行（真实装配入口，非直调 recover） | A | `ui/app.py::__init__` L44→L48：`attach_database()` → `attach_grant_service(db)`；`context.py::attach_grant_service` L80–101 实例化 → `recover_after_restart()` → 挂槽位；入口 `main.py::create_application` | `test_full_assembly_expires_unconsumed_and_keeps_terminal`（经 `create_application([])` 完整装配）、`test_second_assembly_is_idempotent` | **已通过** | 恢复在真实应用装配链自动执行；非测试内直调 recover 代替 |
| 17 | 恢复失败时失败关闭 | A | `attach_grant_service`：recover 异常不吞、上抛；未成功前不 `attach`；`Ncm2Application.__init__` 异常穿透，`run` 不进入可用态 | `test_recovery_failure_fails_closed`；OI-6 `test_recovery_failure_preserves_original_error_and_blocks_grant_slot`（`test_grant_startup_resilience.py` L52，完整装配链 + 干净 ctx 复刻，原始异常类型/消息保留、槽位 None） | **已通过** | 恢复失败阻止授权服务开放；不留可用授权服务 |
| 18 | 授权服务开放顺序正确（恢复先于入口开放；恢复前槽位不可取用） | A | `app.py` L48 先于 `attach_protected_entry` L49；槽位受控注册 `_SLOTS` context.py L23–28；`attach/get` 未知槽位抛 KeyError L103–115 | `test_grant_slot_not_published_before_recovery`（恢复前/恢复期间槽位 None，恢复后就位）、`test_grant_slot_is_controlled_registration`（受控槽位 + 未知槽位 KeyError） | **已通过** | 恢复完成前业务取不到授权服务；授权槽位受控注册 |
| 19 | Schema 5→6 迁移及证据边界 | B | `db/database.py::SCHEMA_VERSION="6"`；`create_all`；ORM 三表（orm.py）；迁移测试 `tests/test_schema_migration.py`（6 例） | `test_upgrade_preserves_legacy_tables_and_data`、`test_upgrade_creates_d3_tables_and_indexes`、`test_schema_version_advances_to_6`、`test_repeated_migration_is_idempotent`、`test_fresh_init_table_set_matches_upgraded`、`test_legacy_db_uses_isolated_path` | **部分通过**（仅限伪旧库覆盖行为） | 伪旧库已覆盖：新表/索引、样例旧数据保留、版本推进、重复迁移幂等、新旧初始化表集合一致、隔离路径。**未验证（OI-5）**：真实历史 Schema 5 的列、约束、索引、关联关系一致性；无真实旧库 DDL/快照 |
| 20 | HMAC、进程内 secret 与跨进程安全边界 | A 边界 | secret `secrets.token_bytes(32)`，不落库/不跨进程；`_check_integrity` 同库 `issuer_ref` 身份比对；模块 docstring 边界声明 | `test_cross_service_integrity_rejected`（跨签发身份拒绝） | **部分通过** | 进程内随机 secret 防业务层自造/篡改；**不防御直接改库、不提供跨进程/跨端不可抵赖**；跨重启长期密钥归 08 凭据专题（OI-9） |
| 21 | 授权记录与任务执行结果职责分离（无 EXECUTED；结果归任务侧） | A 授权侧 / 执行侧归后续 | 状态集不含 executed；`CONSUMED` 永久终态；结果 `SUCCESS/FAILED/UNCERTAIN` 记 `task_results`，经 grant_id/task_id 关联，不回写授权表 | `test_grant_state_has_no_executed_status`、`test_consume_once_sets_consumed_terminal`、`test_second_consume_after_consumed_rejected` | **部分通过** | 授权侧不记"执行成功"；占用成功 ≠ 副作用落定。M5b 执行入口对授权记录的重验接线当前未接入，归 D4/D5（OI-7） |
| 22 | 审计事件与 D6 职责边界 | 后续（D6） | `SecurityAuditEventRow`（orm.py）仅建结构；`src/ncm2/security/` 无审计写入路径、无 `audit_service` | 无写入侧测试（本批不提供） | **不属于本轮验收范围** | 审计表结构已建；写入/脱敏/受控视图归 D6（OI-8） |

### 矩阵统计（按最终状态）

- **已通过（A 层）**：#1、#2、#3、#4、#5、#6、#7、#8、#9、#10、#11、#12、#14、#15、#16、#17、#18（17 项）。
- **部分通过**：#13（A 层，跨 Engine/跨进程缺口 OI-4）、#19（B 层，真实历史库缺口 OI-5）、#20（A 层边界，跨进程/跨端不属本轮）、#21（授权侧闭环，执行层重验归 D4/D5）。
- **不属于本轮验收范围**：#22（D6 审计）。
- **未通过**：无。

---

## 三、A 层验收结论（D3 授权服务核心模型，P0-1～P0-4）

- **P0-1 参数校验、授权生命周期与状态约束**：校验全部在数据库 Session 创建之前完成；拒绝类型覆盖布尔（`isinstance(bool)` 先判）、浮点（非 int）、非法枚举、超范围值（0/负/>1）；强制一次性、单次使用；非法申请不产生可用记录（负向用例断言 `list_grants() == []`）。#1、#2、#3、#5 已通过源码复核 + 测试补证。
- **P0-2 原子消费、条件更新、并发竞争保护**：DB 条件更新 `WHERE status='issued' AND uses_remaining>0`，`rowcount != 1` 判竞争/已占用；同实例 RLock + DB 条件更新双兜底；双实例 Barrier(2) 真并发，success/denied/unexpected 分类，非预期异常（含 SQLite OperationalError）不被吞作拒绝。#11、#12 已通过；#13 双实例部分通过，跨独立 Engine、跨进程竞争未验证（OI-4）。
- **P0-3 HMAC 完整性保护及受保护字段**：载荷覆盖 grant_id、mode、category、action、scope、source、lifecycle、target_drive、target_path、task_id、max_uses、expires_at、uses_remaining、snapshot_json、preview_digest、param_digest、status、issued_at、consumed_at、对象集合摘要；字段分 A/B/C 三类；状态变更后在同一 Session 事务内重算标签；OI-1/2/3 负向用例补齐未知枚举、confirm 直调篡改、A 类五字段逐项篡改。#4、#6、#7、#8、#9、#10 已通过源码复核 + 测试补证。
- **P0-4 启动恢复、未消费授权失效、授权槽位开放时序**：真实入口 `create_application → Ncm2Application.__init__`，DB 装配后先 `attach_grant_service`，再装配 protected entry 与任务恢复；恢复成功才挂槽位；恢复前槽位不可取；recover 异常上抛、不挂槽位、装配中断；`src/` 内 `GrantService` 实例化仅 `context.py:91` 一处，无生产绕过路径；授权恢复与 M6 TaskRecovery 互不替代。#14、#15、#16、#17、#18 已通过。

**A 层判定**：在既定单进程（含双实例共享隔离库 + 独立 Session）授权模型范围内，P0-1～P0-4 源码闭环，D3.1d 归档日志提供定向 97 passed / 全量 406 passed 的运行证据；未发现普通调用方可延长有效期、恢复次数、绕过完整性校验、绕过装配直接取授权服务、或终态被静默改写的生产路径。保留缺口：OI-4（跨 Engine/跨进程）、OI-6a/6b/6d（启动健壮性与资源回收观察缺口），不构成单进程授权模型判定的阻塞项，但在取得对应证据前保持"未验证 / 观察缺口"标注。

## 四、B 层：真实历史 Schema 5 兼容性未验证说明（OI-5）

- 现有迁移测试为**伪旧库**：现行 ORM 建表 → DROP D3 三表 → 注样例 → 版本回写 5，再执行升级。它只能覆盖：新表/索引创建、样例旧数据保留、版本推进到 6、重复迁移幂等、新旧初始化表集合一致、隔离路径（#19 已覆盖部分）。
- 伪旧库**不能证明**真实历史 Schema 5 的列、约束、索引、关联关系一致性；隔离环境未取得真实历史旧库的 DDL 或结构快照。
- **阻塞口径**：OI-5 对 **A 层（D3 授权服务核心模型）不阻塞**；对 **B 层（真实历史数据库兼容性）为阻塞项**。本轮 D3 授权模型验收不包含 B 层；若后续总体验收纳入历史数据库迁移兼容性，OI-5 即为阻塞项，须先取得真实旧库 DDL/快照，再补真实旧结构验证。
- **不得**把 A 层范围内的验收结论扩大解释为 B 层已通过；#19 在 B 层口径下保持**部分通过 / 真实结构未验证**。

## 五、剩余问题清单（OI-4、OI-5、OI-6 分项）

| 编号 | 事项 | 现状与证据 | 状态 | 阻塞属性 | 归属 |
| --- | --- | --- | --- | --- | --- |
| OI-1 | 未知枚举（mode/action/scope/source）独立负向用例 | D3.1d 已补证：`test_unknown_enum_rejected_before_write` 4 例参数化通过，抛 `GrantInvalidStateError` 且 `list_grants() == []`；归档日志定向 97 passed | **已通过**（已关闭） | 否 | 已通过测试补证 |
| OI-2 | `confirm()` 路径直接篡改后的完整性负向用例 | D3.1d 已补证：`test_confirm_rejects_tampered_pending_before_issue` 通过，直接调 `confirm()`，抛 `GrantIntegrityError`，状态保持 PENDING_CONFIRM、未置 ISSUED；未以 verify 代替 | **已通过**（已关闭） | 否 | 已通过测试补证 |
| OI-3 | A 类载荷字段逐项篡改负向用例 | D3.1d 已补证：`test_a_class_field_tampered_rejected` 5 例（mode_snapshot/source/target_path/task_id/max_uses）通过；五字段均在 `_integrity_payload` 内，无漏保护/绕过路径 | **已通过**（已关闭） | 否 | 已通过测试补证 |
| OI-4 | 跨独立 Database Engine 并发、跨进程竞争 | 已验证：同实例多线程、双 Service 实例共享隔离库 + 独立 Session 真并发（Barrier(2) 三桶分类）。未验证：两个独立 Engine/独立连接池、两个进程同时竞争同一 grant_id | **未验证** | 否（单进程授权模型范围内）；多进程部署形态需在并发/部署专题补证 | 当前设计允许边界；其他专题（并发/部署） |
| OI-5 | 真实历史 Schema 5 结构一致性 | 伪旧库不能证明历史真实列、约束、索引、关联关系；无真实旧库 DDL/快照 | **未验证** | A 层不阻塞；**B 层阻塞**；本轮 D3 授权模型范围不含 B 层 | 数据迁移核对专题（独立迁移专题） |
| OI-6a | 装配中途异常时 QApplication 单例与 DB engine 的确定性自动回收 | 观察缺口：`Ncm2Application.__init__` 在授权恢复阶段异常穿透，未触发 `context.close()` / `engine.dispose()`；D3.1d 未断言"异常后资源已回收" | **未验证**（观察缺口） | 否（D3 授权判定逻辑不受影响）；启动健壮性资源清理列入后续观察 | D4 启动健壮性专题 |
| OI-6b | 真实磁盘损坏 / 库锁定导致迁移或恢复中断的端到端场景 | 未在隔离环境安全模拟；D3.1d 仅以故障注入（`OperationalError` / `RuntimeError`）验证失败关闭路径 | **未验证** | 否（非 D3 授权判定逻辑） | 后续专题 |
| OI-6c | 会话级事务异常回滚 | 既有覆盖：`tests/test_database.py::test_session_rollback_on_error`（`session()` 上下文 `except → rollback`）；与进程重启为不同场景，不混为一谈 | **已通过**（既有覆盖） | 否 | 既有覆盖 |
| OI-6d | 清理阶段 closer 抛错后其余服务继续关闭的直接断言 | 观察缺口：`test_close_swallows_closer_failure_and_completes` 断言 closer 异常不外抛、`is_closed=True`；未逐项断言其余 closer 仍被调用、后续服务继续关闭 | **未验证**（观察缺口） | 否（不影响授权失败关闭判定） | D3 测试补强（后续） |
| OI-7 | M5b/M6 执行层是否重新验证授权，尚未接线 | `security/` 内 entry_point/issuer/permit/policy 未引用 GrantService；执行层在签发后是否重验 grant 状态/绑定/完整性，归执行层职责 | **不属于本轮验收范围** | 否（授权模型内部已闭环） | D4/D5 后续 |
| OI-8 | 审计事件写入、脱敏、受控查看未实现 | `SecurityAuditEventRow` 仅建表结构；无写入路径、无审计服务、无脱敏/查看接口 | **不属于本轮验收范围** | 否（设计明确归 D6） | D6 后续 |
| OI-9 | 进程内随机 secret 的重启 / 跨进程边界 | secret 为进程内 `secrets.token_bytes(32)`，不落库、不跨进程；本批生命周期 ONCE，重启未消费即失效，不依赖长期密钥；跨重启长期授权密钥、跨端不可抵赖不在本批防御范围 | **部分通过**（单进程 once 模型边界内） | 否（once 模型下不构成阻塞） | 08 凭据专题 |
| OI-10 | 对象摘要由明细行派生，未落独立 `object_digest` 列 | `object_digest` 存于授权行；明细集合哈希由明细行 `_objects_signature` 派生，明细增删可被摘要检出；现有测试验证明细删除/哈希/版本不一致 | **不属于本轮验收范围**（结构观察，无缺陷） | 否 | 设计边界记录 |
| OI-11 | 迁移工具链无版本化 ALTER/回滚脚本 | 现行为 `create_all` 补建缺失表；无历史版本递进的列级 ALTER 与 down 脚本 | **不属于本轮验收范围**（本批范围外） | 否 | 迁移工具链专题 |

> OI-6 不得整体标记为通过：OI-6c 既有覆盖；OI-6a/6b/6d 为未验证 / 观察缺口；OI-6 中隔离环境可模拟的迁移异常、恢复异常、closer 异常三例已由 D3.1d 补证。

## 六、D3 是否达到原定验收标准的明确判断

**分层结论：**

1. **A 层 · D3 授权服务核心模型（P0-1～P0-4，原定单进程 once 授权模型范围）**：在既定范围内**达到原定验收标准的源码与测试证据要求**——17 项已通过源码复核 + 归档日志测试补证；#13/#20/#21 在授权模型边界内部分通过，其未覆盖部分分别归属并发/部署专题、08 凭据专题、D4/D5 执行层接线；未发现 D3 必须 P0 缺陷。
2. **B 层 · 真实历史 Schema 5 数据库兼容性**：**未通过 / 未验证**（OI-5），不属于本轮 A 层授权模型验收范围；若纳入总体验收须先补真实旧库结构证据。
3. **整体放行**：本报告为最终验收汇总意见。A 层单进程授权模型证据已收口，但 OI-4、OI-5、OI-6a/6b/6d 保持未验证 / 观察缺口；**本报告不自行宣布 D3 通过，不关闭批次 D**，最终是否放行由 ChatGPT 独立复核拍板。T01–T38 属批次 D 完整测试设计范围，D3 授权服务测试通过**不代表** T01–T38 全部通过，未整体标记为通过。

## 七、进入 D4 之前必须满足的条件

1. **独立复核确认**：ChatGPT 独立复核归档 HEAD `7c9f5cf…` 源码、测试与归档日志，确认 A 层 P0-1～P0-4 闭环，且未验证项标注与本报告一致。
2. **执行层授权重验（OI-7）**：M5b/M6 执行入口在 D4/D5 实施对真实授权、对象、动作、范围、模式及 ro/rw 约束的重新核验，并取得对应测试证据；D3 不代做执行层接线。
3. **跨进程/跨 Engine 并发（OI-4）**：若目标部署形态为多进程 / 多连接池，须在并发/部署专题补真实竞争证据；若明确为单进程部署，可作为设计边界登记，但矩阵中保留未验证标注直至边界确认。
4. **真实历史库兼容性（OI-5）**：若总体验收纳入历史数据库迁移兼容性，须先取得真实旧库 DDL/快照并补真实旧结构验证；否则保持独立迁移专题，不得在 A 层结论中并入通过项。
5. **启动健壮性观察缺口（OI-6a/6b/6d）**：在 D4 启动健壮性专题及后续测试补强中覆盖资源确定性回收、真实故障端到端、closer 逆序关闭链断言；不阻断 A 层授权判定。
6. **审计与凭据边界（OI-8/OI-9）**：审计写入/脱敏/受控视图归 D6；跨重启长期密钥与跨端不可抵赖归 08 凭据专题，不在 D4 授权模型内代做。
7. **批次 D 其余测试（T01–T38）**：在后续阶段逐项设计、执行与验收，不得以 D3 授权服务测试结果整体替代。

## 八、必须维持的安全边界（本轮整理未放宽）

1. `Source.EXCEPTION` 只是来源意向标签，**不是执行许可**。
2. `ALLOWED` 不等于实际执行许可。
3. M5b/M6 执行入口必须重新核验真实授权、对象、动作、范围、模式及 ro/rw 等约束。
4. 实际副作用执行前必须再次验证，**不得只依赖任务创建时的检查**。
5. `CONSUMED` 是永久终态，不能因为执行失败而复用授权。
6. 事务回滚与进程重启是不同场景，不能混为一谈。
7. 重启后所有未消费的一次性授权必须 `EXPIRED`。
8. 跨进程密钥、跨端不可抵赖不属于当前单进程授权模型已经实现的能力。
9. 不得将授权服务测试结果扩大解释为真实云端执行安全已经验收。

## 九、证据材料与 Blob 索引（归档 HEAD `7c9f5cf…`）

### 生产源码 Blob（本轮零改动）

| 文件 | Blob SHA |
| --- | --- |
| `src/ncm2/security/grant_service.py` | `54e4569c0dc10bb5267ad63bc280f62538ff195f` |
| `src/ncm2/context.py` | `2dbb93781acf4f76bc5500cd4686fc9b4dd9fb88` |
| `src/ncm2/ui/app.py` | `ba7a8a6c995671b22e2f9220422e342334b41699` |
| `src/ncm2/library/orm.py` | `28b4dde5bbc125e20e407f97e44b940f82843446` |
| `src/ncm2/security/errors.py` | `f8f5d136897b8285984ee75cacf4252afcca9401` |
| `src/ncm2/security/policy.py` | `92f0149f01fb2c55cf58b098121415350e9a48fc` |

### 测试文件 Blob

| 文件 | Blob SHA |
| --- | --- |
| `tests/test_grant_service.py` | `2e90e15021f8bd2f13d1f4785446c0586734320d` |
| `tests/test_grant_startup_resilience.py` | `8a47410f4b173cf3f44ff7e22a4c279d1294fd55` |
| `tests/test_schema_migration.py` | `94c2969e55644e5e20bf35ccb5f78f00843be805` |
| `tests/test_zzz_grant_startup_wiring.py` | `bdeb8f87cc2c2966d59de94f62b3456ee845ffd8` |
| `tests/test_database.py` | `189e95c0e042f8871c771d49e296ce63a8f4a46b` |

### 归档测试日志

| 文件 | Blob SHA | 统计 |
| --- | --- | --- |
| `docs/stage2d-impl_D3.1d_grant_service_pytest.txt` | `64e264424be88caabc3bfcce44384e2ffa80a4e5` | 9469 B，定向 97 passed, 0 skipped（7.26s） |
| `docs/stage2d-impl_D3.1d_full_pytest.txt` | `dfde5f1340b9783ed42fb674f4d38e4168b5a8e5` | 36847 B，407 collected / 406 passed, 1 skipped（22.67s） |

### 配套验收材料

- 验收矩阵：`stage2d-impl_D3_Final_Acceptance_Matrix.md`
- 证据索引：`stage2d-impl_D3_Final_Evidence_Index.md`
- 遗留边界与未验证事项：`stage2d-impl_D3_Final_Open_Issues.md`
- D3.1e 最终报告：`stage2d-impl_D3_Final_Acceptance_Report.md`
- 归档/本地链收尾记录：`stage2d-impl_D3_Final_Archive_Closeout.md`
- 各轮归档日志 / diff / 交付说明：`docs/stage2d-impl_D3*`（详见 Evidence Index §三、§四）。

## 十、停等声明

本报告仅为基于既有归档证据的验收汇总，不构成 D3 通过结论，不关闭批次 D，不启动 D4–D7。最终放行由 ChatGPT 独立复核拍板；复核意见若要求补 OI-4 / OI-5 / OI-6 观察缺口，在隔离环境或对应专题环境补证，不触生产代码与红线。本轮在此暂停，等待独立复核。
