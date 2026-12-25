# D7 批次 F · 集成验收 —— F1–F4 补测范围清单与现有能力映射

> 性质：F 批次开工前只读盘点产物。本文件只登记既有实现、既有测试覆盖、本轮隔离补测点与历史挂账四态初判；
> 不构成 F 验收通过结论。F5 备份/恢复/发布回滚在现有代码中为占位实现，本轮不把占位描述为已实现能力。
> 隔离口径：仅隔离 SQLite、隔离临时目录、虚构数据；不连真实小蓝云盘 / 缤纷云 / 小蓝 S4，不持真实凭据，不碰正式资料。

## 0. 基线与门禁事实（读到的源码 / 台账，非推测）

| 项 | 事实 |
|---|---|
| 基线 HEAD | `e688c3ac2dc985e804fe0e8fd23455a99fe2f5b8`（E4-R1.3.1 台账笔，origin/main） |
| 基线全量（Linux offscreen，Python 3.12.11 / pytest 9.2.0） | 1082 passed / 1 warning / 0 failed（178.09s）；警告为既有 zipfile 重复名 UserWarning |
| 门禁前置 | 台账 E4 本体、R1、R1.1、R1.2、R1.3、R1.3.1 六章状态均为"待 ChatGPT 独立复核"，无一章记录复核通过；F 前置所述"E4 最终验收通过"在仓库证据中尚未成立。本轮不据此推定 E4 已验收。 |
| F5 现状 | `src/ncm2/core/backup_storage.py` 仅 `BackupStorage` Protocol + `BackupStoragePlaceholder`，`backup()/restore()` 抛 `NotImplementedError("完整业务归后续专题")`；`tests/test_archive.py` 只测占位类型与抛错边界。全仓无发布前备份编排、备份完整性校验、恢复一致性核对、回滚到上一可用版本、回滚后再启动关键读写检查模块；`vault_migration.rollback()` 仅限凭据迁移演练，不是软件库/数据版本回滚。挂账 UV-5 未验证。 |
| 挂账① | `ui/app.py:104-105` 仍标注"生产可信绑定受挂账①阻断：handler 在 grant_tasks 注入下 fail-closed"；UV-10 未验证。本轮生产可信路径继续 fail-closed，不绕过、不放开生产写入口。 |

> 本轮按用户裁定方案 2 受限推进：仅对现有 F1–F4 能力做隔离环境集成补测；不为通过测试擅自新增业务实现；F5、挂账①、UV 系列如实标阻断 / 未验证 / 仍然阻断发布；任何单项补测通过都不等于 F 批次通过。

## 1. F1 本地完整入库链 —— 范围与能力映射

**既有实现入口（源码事实）**

| 环节 | 源码位置 |
|---|---|
| 受理 / 枚举分类 | `library/ingest/service.py` `IngestService.import_paths` / `_classify` |
| 路径安全边界 | `_safe_resolve` / `_resolve_in_scope` / `PathGuard`；软链一律拒绝，来源根收窄到 Library |
| 编码探测回收 | `ingest/encoding.py`（可信门槛，低可信标 UNRELIABLE 不落正式记录） |
| 元数据 / 查重 / 版本留痕 | `ingest/metadata.py`、`ingest/dedupe.py`、`ingest/versioning.py`；落 `books` / `book_files` / `book_versions` |
| 任务 handler 装配 | `library/ingest/handler.py` `build_import_handler(svc, repo, grant_tasks=None)` |
| 不支持格式 | `service.py` `_RAR_SUFFIX`、`_UNSUPPORTED_ARCHIVE_SUFFIXES={.7z,.tar,.gz,.bz2,.xz}`；RAR 走 `rar_unsupported_reason()` |

**既有隔离测试（沿用，不重复断言）**

| 覆盖点 | 既有测试文件 |
|---|---|
| 新文件 / 目录递归 / 编码回收 / sidecar 配对 | `test_ingest_pipeline.py` |
| 哈希查重 / 路径幂等 / 单条失败不阻断 / 候选待确认 | `test_ingest_pipeline.py` |
| 软链逃逸拒绝 / 来源根收窄 / archive·temp 不作来源 | `test_ingest_pipeline.py`（R1 路径安全） |
| 低可信编码 / NUL / 控制字符不落正式记录 | `test_ingest_pipeline.py`（R2 可信度） |
| 事务中途失败回滚不留半成品 | `test_ingest_pipeline.py`（R3 `test_persist_midway_failure_rolls_back`） |
| 归档 / 入库任务集成 | `test_archive_service.py`、`test_archive_task.py`、`test_task_entry_integration.py`、`test_ingest_innext_a.py` |

**本轮 F1 补测点（跨模块串联，断言 DB 最终态）**

- 经 `GrantedTaskService` 授权链提交入库任务（而非仅隔离 entry 直调），断言：任务终态成功、`books` / `book_files` 正式记录落库、入库文件指纹与 `book_file` 指纹一致、`book_versions` current 唯一。
- 同一批资料重复提交：不产生第二条正式记录（查重 / 幂等跳过），DB 书数不变。
- RAR / 7z / tar / gz 等未支持格式：沿用既有 unsupported 留痕断言，不落正式记录；不在本轮写成已通过格式。

**结果列（Linux 隔离补测，2026-12-23）**：F1 本轮补测通过（5 例，`test_d7_f1_local_ingest_chain.py`，DB 最终态断言）；Windows 环境未接入未运行；既有单测沿用。F5/挂账项另见 §5、§6。

## 2. F2 跨模块权限与任务集成 —— 范围与能力映射

**既有实现入口（源码事实）**

| 环节 | 源码位置 |
|---|---|
| 授权服务 / 一次性凭证 | `security/grant_service.py` `GrantService` |
| 任务可信入口 | `tasks/grant_task_service.py` `GrantedTaskService.register_request / confirm_and_enqueue / resolve_binding` |
| 模式 / 代际可信来源 | `security/mode_registry.py`、`mode_state_store.py`、`sec_context.py` |
| 策略闸门 | `security/policy_gate.py` `PolicyGate`（Provider=注册表） |
| 审计落库 | `security/audit_service.py` `AuditService` |
| 高风险一次性确认 | `security/confirm_service.py` `ConfirmService` |
| 任务恢复重检 | `tasks/recovery_recheck.py`、`tasks/recovery.py` |

**既有隔离测试（沿用）**

| 覆盖点 | 既有测试文件 |
|---|---|
| 授权登记 / 确认入队 / 绑定重建 / 消费原子性 | `test_d5_grant_task_chain.py`、`test_d5_task_chain_concurrency.py`、`test_grant_service.py`、`test_d5_r2_batch_grant.py` |
| 模式切换 / 失效 / 重放拒绝 / 审计失败 fail-closed | `test_d6_mode_switch.py`、`test_d6_mode_version.py`、`test_d6_audit_chain.py`、`test_d6_permission_denied_audit.py`、`test_d6_entry_audit_gate.py` |
| 生产形态闸门 / 不可用上下文保守拒绝 | `test_d7_batch_d_production_gate.py`、`test_policy_gate.py`、`test_permit.py`、`test_context.py` |

**本轮 F2 补测点（跨模块串联，断言 DB 最终态）**

- 办公模式默认拒绝云端 / 写操作；HOME 授权例外按对象、操作、范围受限。
- 授权失效 / 过期 / 重放句柄：`resolve_binding` 拒绝，不重建绑定、不产生副作用。
- 任务恢复路径重新检查权限；审计写入被注入抛错时 fail-closed，不留下"无审计却放行"的任务。
- 不确定（未确认 / 上下文不可用）任务不自动重放。

**结果列（Linux 隔离补测，2026-12-23）**：F2 本轮补测通过（9 例，`test_d7_f2_permission_task_chain.py`，DB 授权/任务状态断言）；Windows 环境未接入未运行。

## 3. F3 云端隔离集成（仅 Mock） —— 范围与能力映射

**既有实现入口（源码事实）**

| 环节 | 源码位置 / 编排链 |
|---|---|
| E1 只读对账 | `cloud/reconcile.py` `ReconcileEngine(adapter, isolated_test=True).reconcile(collect_local_inventory(db))` |
| E2 上传核验补缺 | `cloud/upload_service.py` `build_plan → enqueue → prepare → request_authorization → confirm_task → execute` |
| E3 删除工作流 | `cloud/delete_service.py` `enqueue → preview → request_authorization → confirm_task → execute`（预览 / 授权 / 二次确认 / 执行前复核 / 失败保护） |
| E4 Vault / 清洗 / 复核 / 身份快照 | `security/vault.py`、`library/clean_service.py`（A06）、`library/review_service.py`（A07）、`library/identity.py`、`library/clean_service.py::reverify_remote_link` |

**既有隔离测试（沿用，全 Mock）**

| 覆盖点 | 既有测试文件 |
|---|---|
| E1 对账 / 清单采集 / 只读边界 | `test_d7_e1_cloud_reconcile.py`、`test_d7_e1_r1_cloud_read_assembly.py` |
| E2 计划 / 入队 / 核验 / 补缺 / 幂等 / 恢复 | `test_d7_e2_upload_service.py` |
| E3 预览 / 授权 / 确认 / 执行前复核 / 失败保护 | `test_d7_e3_delete_service.py` |
| E4 Vault / 迁移 / 脱敏 / 五级身份 / 清洗闭环 / 复核 / 远端快照 | `test_d7_e4_crypto_vault.py`、`test_d7_e4_vault_migration.py`、`test_d7_e4_redact_ext.py`、`test_d7_e4_identity.py`、`test_d7_e4_clean_service.py`、`test_d7_e4_review_service.py`、`test_d7_e4r1_*`、`test_d7_e4r1_1_*`、`test_d7_e4r1_2_*`、`test_d7_e4r1_3_*` |

**本轮 F3 补测点（同一隔离库内串联，断言 DB 最终态）**

- 对账 → 上传核验 → 删除工作流 → 清洗 / 复核 / 远端身份快照在同一隔离库内的串联场景；断言任务状态、对象身份、关联快照状态与审计记录一致。
- 断网 / 超时 / 部分成功 / 重复请求 / 远端状态漂移：拒绝或 fail-closed 路径，复用既有反例编排；不产生虚假成功关联。
- 边界：以上均为隔离 Mock 演练，不代表真实云端链路已验证；不接真实远端、不持真实凭据。

**结果列（Linux 隔离补测，2026-12-23）**：F3 本轮补测通过（3 例，`test_d7_f3_cloud_isolation_chain.py`，同隔离库上传→删除闭环 + 拒绝路径零远端调用 + 读取异常 fail-closed）；Windows 未运行；均为 Mock 演练，不代表真实云端验证。

## 4. F4 并发与幂等 —— 范围与能力映射

**既有实现 / 测试（沿用）**

| 覆盖点 | 既有测试文件 |
|---|---|
| 同一授权双任务并发竞争原子消费 | `test_d5_task_chain_concurrency.py::test_concurrent_same_grant_two_tasks_atomic_consume` |
| 重复调度 / 重复执行无第二次副作用 | `test_d5_task_chain_concurrency.py::test_duplicate_enqueue_and_reexecute_no_second_side_effect` |
| 两独立授权并发写不同对象无串扰 | `test_d5_task_chain_concurrency.py::test_concurrent_independent_grants_no_cross_talk` |
| 任务恢复 / 续跑 / 幂等 | `test_task_recovery_runtime.py`、`test_tasks.py`、`test_recovery.py`、`test_scheduler.py` |

**本轮 F4 补测点（断言 DB 最终状态 / 审计 / 任务状态 / 对象身份）**

- 同一对象并发入库：不产生重复正式记录。
- 同一任务重复提交：终态不被二次启动，无第二次副作用。
- 并发授权占用：至多一个成功消费，另一拒绝且无部分副作用。
- 模式切换与任务执行竞争；上传 / 删除执行前远端状态变化；版本切换与远端身份重核验竞争。
- 判据以数据库最终状态、审计记录、任务状态、对象身份为准，不只看函数返回值。

**结果列（Linux 隔离补测，2026-12-23）**：F4 本轮补测通过（3 例，`test_d7_f4_concurrency_idempotency.py`，DB 单行幂等 + 授权并发原子消费 + 终态不重放）；Windows 未运行；跨进程/跨机器线性化（UV-7）未验证，沿用挂账。

## 5. F5 备份 / 恢复 / 发布回滚 —— 本轮不实现，占位事实保留

| 任务书要求项 | 现有代码事实 | 本轮标记 |
|---|---|---|
| 发布前备份 | 无编排；`BackupStorage.backup` 抛 `NotImplementedError` | 仍然阻断发布 / 未验证（UV-5） |
| 备份完整性校验 | 无实现 | 仍然阻断发布 / 未验证 |
| 恢复到隔离环境 / 一致性核对 | 无实现（`vault_migration.rollback` 仅限凭据迁移） | 仍然阻断发布 / 未验证 |
| 模拟发布失败 → 回滚到上一可用版本 | 无实现 | 仍然阻断发布 / 未验证 |
| 回滚后再启动与关键业务读写检查 | 无实现 | 仍然阻断发布 / 未验证 |
| 不完整 / 损坏 / 恢复中断 fail-closed | 无对应业务路径 | 仍然阻断发布 / 未验证 |

> 说明：BackupStorage 为后续专题占位，本轮不新造完整备份 / 回滚业务（避免新增开发阶段 / D8）。F5 任何项在现有代码上都不具备可演练的真实链路；不得把占位 Protocol 描述成已实现的备份、恢复或回滚。

### 5.1 现状回填（方案 2，基线 `bd4dea28`，待 ChatGPT 独立复核）

> 上方 §5 表格为 F1–F4 开工前只读盘点快照，保留历史；F5 主体随后已在基线六笔提交落地，本轮按用户裁定方案 2 完成软件 / 正文拆分调整。以本节与 `stage2d-impl_D7-F5_软件正文拆分备份交付说明.md` 为准。

| 任务书要求项 | 现状（Linux 隔离实测） | 本轮标记 |
|---|---|---|
| 发布前备份 | `core/snapshot_backup.py` 真实编排：DB 一致性快照（SQLite backup API 合并 WAL）+ 版本 / 结构标识；`backup_software()` 软件单元不含 Library 正文 | 隔离证据已有；待独立复核；UV-5 不自行销账 |
| 备份完整性校验 | 清单自哈希 + 条目相对路径 / 大小 / SHA-256 回读；损坏 / 缺文件 / 哈希不符 / 穿越 / 符号链接拒绝 | 隔离证据已有；待独立复核 |
| 恢复到隔离环境 / 一致性核对 | 隔离暂存展开校验 → 保护副本 → 受控切换 → 重开核对关键表 / 身份摘要 / 记录数量；完整批次核对正文 ↔ DB 配对清单 | 隔离证据已有；待独立复核 |
| 模拟发布失败 → 回滚到上一可用版本 | 发布单元登记 + 失败留痕 + 受控回滚；软件单元只回滚 DB、不覆盖用户正文；完整批次连同正文恢复 | 隔离证据已有；待独立复核 |
| 回滚后再启动与关键业务读写检查 | 回退后重开库，关键表可读、身份 / 数量一致，探针行写-读回-删除不留残留 | 隔离证据已有；待独立复核 |
| 不完整 / 损坏 / 恢复中断 fail-closed | 备份中断不留有效备份；恢复中断从保护副本回退；回退失败保留唯一保护副本；审计不可用 fail-closed；目标版本不兼容拒绝 | 隔离证据已有；待独立复核 |

- 边界：仅隔离库 / 临时目录 / 虚构数据 / 模拟发布环境；不连真实云盘、不用真实凭据、不碰正式库与资料目录；`core/backup_storage.py` 的 Protocol 与 Placeholder 保留不动。
- Windows 未运行，本轮证据均为 Linux offscreen，不以 Linux 结果替代 Windows 结果。
- F5 隔离证据已有不等于 D7-F 整体通过；挂账① / UV-10 / UV-5 / UV-7 等继续保留。

### 5.2 复核整改回填（基线 `0602587`，待 ChatGPT 独立复核）

> §5.1 为方案 2 上一轮交付现状；本轮按独立复核意见修复三个缺口：软件回滚脱节、审计 None 绕过、程序版本边界。以本节与 `stage2d-impl_D7-F5_复核整改_软件回滚脱节与强制审计交付说明.md` 为准。

| 复核缺口 | 本轮整改（Linux 隔离实测） | 标记 |
|---|---|---|
| 软件回滚抹除新增资料元数据、正文成孤儿 | 软件独立回滚改为表级合并：只覆盖软件状态表（`mode_state`）；用户资料表、授权 / 审计 / 任务操作记录表保留当前，不删除不覆盖；回滚后核对保留表数量未减少、DB ↔ 正文双向配对、孤儿正文扫描 | 隔离证据已有；待独立复核 |
| 审计服务 None 静默绕过 | 危险操作入口前置审计强制校验；audit=None / 意图未持久化 / 登记异常 / 结果事件落库失败均在副作用前 fail-closed | 隔离证据已有；待独立复核 |
| 数据回滚被描述成程序版本回滚 | 明确数据快照回滚 ≠ 程序版本回滚；程序文件版本由 Git / 发布管理承担；仓库当前无独立隔离程序发布 / 版本管理实现，不虚构程序回滚能力 | 边界已厘清；待独立复核 |

- 定向组 45 passed（既有 36 + 本轮新增 9）；全量 1181 passed / 2 skipped / 0 failed；2 skipped 为既有 Windows 专用用例。
- 边界：仅隔离库 / 临时目录 / 虚构数据；不连真实云盘、不用真实凭据、不碰正式库与资料目录；未放宽授权 / 审计 / 一次性许可 / fail-closed；Windows 未运行，不以 Linux 结果替代。
- F5 整改证据已有不等于 D7-F 整体通过；挂账① / UV-10 / UV-5 / UV-7 等继续保留，不自行销账。

### 5.3 三轮复核整改回填（基线 `a1b6a341`，待 ChatGPT 独立复核）

> §5.1 / §5.2 为前两轮交付现状；第三轮复核确认资料回滚整改已通过，本轮只修复审计闭环三项缺口。以本节与 `stage2d-impl_D7-F5_三轮复核整改_审计闭环交付说明.md` 为准。

| 复核缺口 | 本轮整改（Linux 隔离实测） | 标记 |
|---|---|---|
| 闭环返回 PENDING_REPAIR / MISSING 被当成成功 | `_complete_audit` 判定 `complete_intent` 返回维度：仅 `RECORDED` 算闭环成功；`PENDING_REPAIR` / `MISSING` 成功路径 fail-closed，业务已落地但审计待补写，不谎报成功、不自动重放副作用；失败闭环不掩盖原始原因 | 隔离证据已有；待独立复核 |
| `register_release` 登记未纳入可靠审计 | 发布登记补 begin 意图 / 持久化校验 / STARTED 校验，均在 copytree 与创建发布单元前阻断；失败清理半成品目录，成功闭环并关联事件 | 隔离证据已有；待独立复核 |
| 恢复意图与结果事件脱钩、跨库丢失、孤立 STARTED | 结果事件带 `intent_id` 关联；完整恢复整库替换后在重开库补记可追溯闭环意图；软件回滚 / 发布回滚成功闭环 recorded，不遗留 STARTED；失败回退意图关联 EXEC_FAILURE | 隔离证据已有；待独立复核 |

- 定向组 56 passed（既有 45 + 本轮新增 11）；全量 1192 passed / 2 skipped / 0 failed；2 skipped 为既有 Windows 专用用例。
- 边界：仅隔离库 / 临时目录 / 虚构数据；不连真实云盘、不用真实凭据、不碰正式库与资料目录；未放宽授权 / 审计 / 一次性许可 / fail-closed；Windows 未运行，不以 Linux 结果替代。
- F5 三轮整改证据已有不等于 D7-F 整体通过；挂账① / UV-10 / UV-5 / UV-7 等继续保留，不自行销账。

## 6. 历史挂账四态初判（本轮不自动销账）

四态口径：已有证据支持 / 本轮补测通过 / 环境阻断未测 / 仍然阻断发布。初判依据台账 `audit-history/05_挂账与未决事项登记.md` 与既有测试；终态以本轮实测回填为准。

### 6.1 C1 / C2 / C3 / C4

| 编号 | 事项（原文要点） | 初判 | 依据 |
|---|---|---|---|
| C1 | Windows 缺 PySide6，UI / 真实启动装配例 collection 即阻断 | 环境阻断未测 | 既有台账记录；本轮客户端环境未接入 |
| C2 | Windows 缺 cryptography / 依赖，真实装配例阻断 | 环境阻断未测 | 同上 |
| C3 | audit journal 目录句柄 Errno 13（`os.open(目录, O_RDONLY)` PermissionError），落盘成功路径未在 Windows 验证 | 环境阻断未测；fail-closed 语义已被既有测试遵守 | `test_d6_audit_service.py` 既有隔离证据 |
| C4 | 软链创建 WinError 1314（特权限制） | 环境阻断未测 | 既有 R-A3 / R-MIG 基线 |

### 6.2 D5 十项历史挂账（逐条沿用，不销账）

| # | 挂账要点 | 初判 |
|---|---|---|
| 1 | 生产统一上下文提供者未开放；组件齐备，生产链未接线（挂账①阻断） | 仍然阻断发布（UV-10） |
| 2 | 归档取源字节只读凭证业务层直签；只读性质可确认，直签路径待收口 | 仍然阻断发布（受限成立） |
| 3 | 多对象批量授权受 `max_uses=1` 限制；不得扩大授权次数绕过一次性语义 | 仍然阻断发布（设计边界沿用） |
| 4 | 跨进程 / 跨机器分布式调度并发；进程内定序不覆盖跨进程 / 跨机器线性化 | 仍然阻断发布（设计边界） |
| 5 | 悬挂 `issued` 授权跨进程 / 重启后主动回收未实现 | 仍然阻断发布 |
| 6 | `preview_digest` 未按本次重建对象重新计算；对象漂移由集合比对兜底 | 仍然阻断发布（受限成立） |
| 7 | Qt/PySide6 与非 UI 同进程混跑 abort 根因未查明；现行分进程执行 | 技术债务保留 |
| 8 | 缺 D4→D5 逐行 diff；待基线补齐 | 文档缺口 |
| 9 | writer 空变更早退；空变更授权语义边界待专题收口 | 仍然阻断发布（生产缺绑定 fail-closed 已收口） |
| 10 | batch-metadata 等创建路径绕过入口待确认；隔离形态回退直提交可达 | 仍然阻断发布（受限成立） |
| 另 | 远端适配器未开放；云端真实远端副作用端到端用例待适配器开放后补 | 仍然阻断发布 |

### 6.3 D3 遗留边界（OI-1～OI-11）

| 编号 | 事项 | 初判 |
|---|---|---|
| OI-1 | 未知枚举独立负向用例 | 已有证据支持（D3.1d 补证关闭） |
| OI-2 | `confirm()` 路径篡改完整性负向用例 | 已有证据支持（关闭） |
| OI-3 | A 类载荷字段逐项篡改负向用例 | 已有证据支持（关闭） |
| OI-4 | 跨独立 Engine / 跨进程竞争未验证 | 仍然阻断发布（未验证） |
| OI-5 | 真实历史 Schema 5 结构一致性未验证 | 仍然阻断发布（未验证） |
| OI-6a | 装配中途异常时 QApplication 单例 / engine 确定性回收 | 观察缺口 |
| OI-6b | 真实磁盘损坏 / 库锁定导致迁移或恢复中断端到端 | 仍然阻断发布（未验证） |
| OI-6c | 会话级事务异常回滚 | 已有证据支持（`test_database.py::test_session_rollback_on_error`） |
| OI-6d | closer 抛错后其余服务继续关闭的直接断言 | 观察缺口 |
| OI-7 | M5b/M6 执行层是否重新验证授权（挂账①阻断） | 仍然阻断发布（未接线） |
| OI-8 | 审计事件写入 / 脱敏 / 受控查看 | 已有证据支持（D6-A 已落地） |
| OI-9 | 进程内随机 secret 重启 / 跨进程边界 | 设计边界（沿用） |
| OI-10 | 对象摘要由明细行派生，未落独立 `object_digest` 列 | 设计边界（沿用） |
| OI-11 | 迁移工具链无版本化 ALTER / 回滚脚本 | 范围外（沿用） |

### 6.4 UV-1～UV-10（证据未取得，保持未验证）

| 编号 | 未验证内容 | 初判 |
|---|---|---|
| UV-1 | 真实历史 Schema 列 / 约束 / 索引与现行逐列一致；正式库只读读取与迁移 | 仍然阻断发布（未验证） |
| UV-2 | 云端连通、上传-回读-核验-补缺真实远端沙箱 | 仍然阻断发布；隔离 Mock 已有对应 E2 演练，真实远端未验证 |
| UV-3 | 删除工作流隔离演练（移入→恢复→彻底删除、补偿、留痕）真实远端 | 仍然阻断发布；隔离 Mock 已有 E3 演练 |
| UV-4 | 凭据 Vault 加密存取 / 锁定解锁 / 迁移真实演练 | 仍然阻断发布；隔离 Mock 已有 E4 演练 |
| UV-5 | 备份损坏可恢复性演练；备份 / 恢复占位 Protocol | 仍然阻断发布（F5 占位，未验证） |
| UV-6 | 后台九类入口行为（定时检查 / 失败重试 / 续跑 / 监控目录 / 拆分子任务 / 手动重跑等） | 仍然阻断发布（未验证） |
| UV-7 | 跨进程 / 跨机器分布式调度并发与线性化 | 仍然阻断发布（未验证） |
| UV-8 | FTS 搜索、百万级数据分页 / 排序 / 统计性能 | 仍然阻断发布（未验证） |
| UV-9 | 依赖边界静态检查与绕过路径自动化专项 | 仍然阻断发布（未验证） |
| UV-10 | 生产可信链端到端（真实 HOME/OFFICE 模式来源）验收 | 仍然阻断发布（挂账①未解决） |

### 6.5 并发 flaky 与观察项

| 项 | 现状 | 初判 |
|---|---|---|
| `test_d5_three_paths_chain.py::test_meta_edit_object_set_drift_denied` | 全量并发偶发 flaky；单独重跑通过，非本轮引入 | 观察项保留，不销账 |
| `test_ingest_archive.py::test_duplicate_exact_name_rejected` zipfile 重复名 UserWarning | 既有观察警告，非本轮引入 | 观察项保留 |

## 7. 隔离边界与停止条件

- 仅使用 Mock Adapter、隔离数据库、临时目录与虚构数据；禁止连接真实小蓝云盘 / 缤纷云 / 小蓝 S4，禁止使用真实凭据，禁止对正式资料执行上传 / 下载 / 删除 / 覆盖 / 移动 / 迁移。
- 不修改 E1 / E2 / E3 / E4 / D5 / D6 已验收机制；不借本轮销 C1–C4 / D5 / UV 挂账。
- 挂账①继续阻断生产可信路径，保持 fail-closed，不绕过。
- 本轮只做隔离环境补测；不做正式环境部署，不开放真实云端写入口。
- F5 未完成、阻断挂账未解决前，不宣布 F 整体验收通过；单项补测通过不等于 F 通过。
- 交付后停在待 ChatGPT 独立复核状态；不进入 F 之外的新开发阶段，不新增 D8。
