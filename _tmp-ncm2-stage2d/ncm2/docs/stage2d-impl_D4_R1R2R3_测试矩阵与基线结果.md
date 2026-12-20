# 批次 D · D4 测试矩阵与现有测试基线结果（R-1 / R-2 / R-3）

- 版本：D4 第一步·测试盘点稿（待独立复核通过后再实施编码与补测）
- 日期：2026-12-20
- 配套：`stage2d-impl_D4_R1R2R3_执行入口复核审计报告.md`、`stage2d-impl_D4_R1R2R3_GrantService接线方案.md`
- 边界：本稿不修改测试、不新增测试代码；现有测试结果为本轮全量运行实测

---

## 1. 基线运行结果

| 项 | 记录 |
| --- | --- |
| 命令 | `Set-Location <ncm2_root> && python -m pytest tests/ -q`（隔离临时库 / `tmp_path`，`QT_QPA_PLATFORM=offscreen`） |
| 结果 | **406 passed, 1 skipped**，22.98s，无失败 |
| 原始日志 | `docs/stage2d_D4_pytest_result_baseline.txt` |
| 唯一 skipped | `tests/test_path_guard.py` L81：当前环境不允许创建符号链接时 `pytest.skip`（既有基线，非本轮新增；与 L7 symlink 权限跳过同口径） |

> 口径：本批测试全部使用隔离 SQLite 临时库与临时目录；不访问正式库、正式资料目录或真实云盘。

---

## 2. 现有测试覆盖盘点（实测）

| 测试文件 | 覆盖范围 | 关键用例 / 断言 | D4 缺口相关性 |
| --- | --- | --- | --- |
| `test_grant_service.py`（53 用例） | 授权状态机；`verify` / `consume` 全绑定项负向；并发占用；重启失效；完整性篡改 | `test_verify_object_set_mismatch_rejected`、`test_verify_object_hash_mismatch_rejected`、`test_verify_object_version_mismatch_rejected`、`test_verify_action_mismatch_rejected`、`test_verify_scope_mismatch_rejected`、`test_verify_target_drive_mismatch_rejected`、`test_verify_target_path_mismatch_rejected`、`test_verify_param_digest_mismatch_rejected`、`test_verify_preview_digest_mismatch_rejected`、`test_verify_task_id_mismatch_rejected`、`test_concurrent_consume_at_most_one_success`、`test_recover_after_restart_expires_unconsumed` | 服务层核验已覆盖；**入口层未接该服务**，缺应用级接线断言 |
| `test_zzz_grant_startup_wiring.py`（5 用例） | 完整装配重启失效；槽位受控注册；恢复失败失败关闭；二次装配幂等 | `test_full_assembly_expires_unconsumed_and_keeps_terminal`、`test_grant_slot_not_published_before_recovery`、`test_recovery_failure_fails_closed`、`test_second_assembly_is_idempotent`、`test_grant_slot_is_controlled_registration` | 启动恢复已覆盖；**执行层挂钩未覆盖** |
| `test_entry_point.py`（40+ 用例） | 内存 `Permit` 链：无许可 / 伪造 / 篡改 / 跨签发器 / 复用 / 对象变化 / 并发 / 上下文不可用 / 模式切换失效 | `test_no_permit_rejected`、`test_forged_permit_rejected`、`test_tampered_permit_field_rejected`、`test_copied_permit_reuse_rejected`、`test_foreign_issuer_permit_rejected`、`test_subject_mismatch_rejected`、`test_object_changed_after_grant_rejected`、`test_concurrent_consume_at_most_one_success`、`test_context_unavailable_rejected` | 内存许可安全已覆盖；**无持久化授权记录核验、无 grant_id 断言** |
| `test_policy_gate.py`（39 用例） | 准入矩阵；未知枚举拒绝；例外通道硬约束；上下文不可用；ro 门槛 | `test_unknown_action_denied`、`test_unknown_scope_denied`、`test_unknown_source_denied`、`test_unknown_mode_denied`、`test_category_action_mismatch_denied`、`test_office_exception_selected_over_limit_denied`、`test_decide_has_no_mode_or_authorization_override_params` | 准入侧 `Action` 判定已覆盖；**Action→OperationKind 映射未覆盖** |
| `test_task_entry_integration.py`（4 用例） | 任务→入口集成；适配器不直连约束 | `test_delete_via_entry_success`、`test_no_permit_delete_rejected_file_unchanged`、`test_consumed_permit_not_reused`、`test_task_center_does_not_depend_on_adapters` | 集成仍走内存许可；**无 grant_id / context_json 接线断言** |
| `test_permit.py` | 许可字段、完整性凭证、状态机 | `compute_tag`、`PermitStatus` 流转 | `Permit` 自身；持久化绑定项缺失见审计报告 §4.2 |
| 其余（archive / writer / hash / pathguard / task / recovery / ui 等） | 既有 M5b / M6 行为回归 | — | 与 D4 接线无直接关系；接线后须全绿回归 |

---

## 3. D4 待实施测试矩阵（编码阶段落地，当前未实施）

> 约定：仅使用隔离临时目录 + 隔离 SQLite；执行副作用经模拟 / 内存适配器或既有受控本地适配器在隔离目录内；不触正式库、不连真实云盘。夹具复用既有 `Database(tmp_path)`、`PathGuard`、`HashService`、`SecurityContext` 口径；新增授权记录经 `GrantService.submit_request → finalize_preview → confirm` 正常链路产出。
> 结果分级：`SUCCESS / DENIED / FAILED / UNCERTAIN`；每条须断言副作用未发生（文件 / 库记录不变）与授权终态。

| 编号 | 场景 | 前置 / 操作 | 预期结果 | 覆盖绑定项 / 归属 |
| --- | --- | --- | --- | --- |
| T-D4-01 | 无授权记录拒绝 | 不提供 grant_id，或记录不存在，直接经入口发起写 / 副作用 | `DENIED`；副作用未发生；不产生占用 | 授权存在性；执行层 |
| T-D4-02 | 非法 / 伪造授权拒绝 | 伪造 grant_id、篡改字段、跨签发器记录、完整性标签不符 | `DENIED`；完整性校验失败拒绝；副作用未发生 | 完整性 / 签发身份；执行层 |
| T-D4-03 | 已消费授权拒绝 | 持 `CONSUMED` 记录再次执行 | `DENIED`；占用不重复；副作用未发生 | 状态 / 剩余次数；执行层 |
| T-D4-04 | 已过期授权拒绝 | 记录 `expires_at` 已过，或状态 `EXPIRED` | `DENIED`；副作用未发生 | 有效期；执行层 |
| T-D4-05 | 对象集合漂移拒绝 | 本次对象 book_id / file_id 与授权明细不符 | `DENIED`；授权转 `MISMATCH`；副作用未发生 | 对象集合；执行层 |
| T-D4-06 | 哈希 / 版本 / 大小变化拒绝 | 授权后对象内容被替换，object_hash / version_snapshot / size 与快照不符 | `DENIED`；`MISMATCH`；副作用未发生 | 对象哈希 / 版本 / 大小；执行层 |
| T-D4-07 | 动作不一致拒绝 | 持上传 / 写授权尝试删除 / MOVE / 同步等其他动作 | `DENIED`；副作用未发生 | action；执行层 |
| T-D4-08 | 范围不一致拒绝 | 持 SINGLE 授权作用于未选对象，或持选定集合授权扩大到全库 | `DENIED`；范围不被补全 | scope；执行层 |
| T-D4-09 | 模式 / 授权等级不一致拒绝 | 记录绑定模式 / 等级与当前上下文不符（含 ro 发起写动作、切模式） | `DENIED`；副作用未发生 | mode / authorization；执行层 |
| T-D4-10 | 目标云盘 / 路径变化拒绝 | 本次 target_drive / target_path 与授权绑定不符 | `DENIED`；副作用未发生 | target_drive / target_path；执行层 |
| T-D4-11 | 任务绑定变化拒绝 | 授权绑定 task_id 与当前执行任务不符 | `DENIED`；授权不跨任务复用 | task_id；执行层 + 任务链 |
| T-D4-12 | 参数 / 预览摘要漂移拒绝 | 本次 param_digest / preview_digest 与授权快照不符（参数顺序 / 空值 / 大小写归一化后比对） | `DENIED`；`MISMATCH`；副作用未发生 | param_digest / preview_digest；执行层 |
| T-D4-13 | 执行前二次核验失效拒绝 | 首次核验通过后、副作用前，记录被撤销 / 过期 / 漂移或对象被替换；二次核验失败 | `DENIED`；适配器未被调用；副作用未发生 | 二次核验；执行层 |
| T-D4-14 | 执行失败后授权不可复用 | 占用成功后适配器返回 FAILED / UNCERTAIN；持同一记录再次执行 | 首次 `FAILED/UNCERTAIN`；二次 `DENIED`；授权保持 `CONSUMED` 不复用 | 消费终态；执行层 + 结果分离 |
| T-D4-15 | 正常授权仅能执行一次 | 合法记录两次并发 / 顺序执行 | 仅一次占用成功；第二次 `DENIED`；并发至多一次成功 | 原子占用 / 并发；执行层 |
| T-D4-16 | 准入 allowed ≠ 执行许可 | `PolicyGate` 判定 `ALLOWED`，但无授权记录或记录不符 | 执行层 `DENIED`；证明准入结论不能放行副作用 | 两层闸门；准入 + 执行层 |
| T-D4-17 | 上下文不可用 fail-closed | 上下文 `available=False` 或提供者抛异常 | `DENIED`；副作用未发生 | 上下文；执行层 |
| T-D4-18 | 授权服务未装配 fail-closed | 入口未注入 `GrantService`，发起写 / 副作用 | `DENIED`；不默认放行；只读按只读分层界定 | 装配边界；执行层 |
| T-D4-19 | 动作未映射拒绝 | 传入无法映射到 `OperationKind` 的 Action / 未知枚举 | `DENIED`；不回退宽松默认 | 动作映射；执行层 |
| T-D4-20 | 只读动作分层 | 本地浏览 / 只读哈希 / 台账只读；不占写授权即可完成 | 只读结果返回；不要求写授权记录；不产生写副作用 | 只读边界；执行层 |
| T-D4-21 | 消费成功 ≠ 执行成功 | 占用提交后副作用失败 / 不确定 | 结果记 `FAILED/UNCERTAIN`；授权保持 `CONSUMED`；不回写成功态 | 占用 / 结果分离；执行层 + 任务结果 |
| T-D4-22 | 任务恢复不自动重放失效授权（D5 预留观察） | 已消费 / 撤销 / 过期 / 漂移授权关联任务进入恢复链路 | 保持待核验，不自动重排；本批先记观察项，D5 落地 | 恢复挂钩；D5 |
| T-D4-23 | 任务 context 承载授权引用 | handler 从 `context_json` 取 `grant_id`，`params_json` 承载对象 / 参数；篡改 context 中 grant_id 或参数 | 核验按记录与当前快照比对；被篡改即 `DENIED`；grant_id 仅定位不作可信结论 | 任务绑定；任务链 + 执行层 |
| T-D4-24 | 适配器装配信任边界回归 | 业务 / tasks 层不引用适配器类型；未装配适配器、自造票据 | 拒绝执行；既有静态约束测试继续通过 | 装配边界；既有回归 |

### 3.1 R-1 / R-2 / R-3 对应补测要点

| 复核项 | 待补测试 | 关联矩阵编号 |
| --- | --- | --- |
| R-1 映射完整性 | 11 类 `Action` 到映射结果的正向断言；未知枚举 / 不可映射 `DENIED`；云端动作定位拒绝 | T-D4-19、T-D4-07、T-D4-24 |
| R-2 Permit 字段 / 重启恢复 | 核验对 `GrantRecord` 逐项比对；重启后不回填内存许可；占用与结果分离 | T-D4-03、T-D4-04、T-D4-14、T-D4-15、T-D4-21 |
| R-3 grant_id / context_json | grant_id 仅定位不作结论；context_json 篡改拒绝；跨任务拒绝；任务恢复不重放 | T-D4-01、T-D4-11、T-D4-22、T-D4-23 |

---

## 4. 测试口径约束

- 不新增对正式库、正式资料目录、真实云盘的访问；远端动作不接真实适配器。
- 编码阶段落地上述矩阵；既有测试须全绿回归（基线 406 passed / 1 skipped 为准入参照，既有 1 skipped 保持，不冒充新增通过）。
- T-D4-22 为 D5 预留观察项，不在本轮 D4 判通过。
- OI-4 跨进程 / 跨端授权、OI-5 真实历史库兼容性不在本矩阵覆盖；HMAC secret 为进程内凭证，跨实例不可抵赖归后续并发 / 凭据专题。

---

## 5. 未覆盖项登记

1. 真实云盘 / 远端适配器行为：未接入，本批不判通过。
2. 审计事件落库写入与脱敏视图：归 D6，本批仅建表。
3. 任务恢复挂钩重验：归 D5（T-D4-22 观察项）。
4. 符号链接权限环境限制：既有 skipped，非 D4 缺陷；在支持 symlink 的环境补跑。
