# NCM2.0 F 阶段 · 4a F5 隔离快照备份 / 发布登记 / 数据回滚 — 独立复核材料（只读核对）

> 本轮性质：**只读核对固定 SHA 的源码与测试，整理独立复核材料；不施工、不改 `src/ncm2`、不改 `tests/`、不新增用例。**
> 复核对象：四态盘点归类为 A 态的「4a 隔离快照备份/校验/受控切换/软件+完整单元回滚/发布单元登记/失败留痕/回滚」。是否销账由 ChatGPT 独立复核决定，本材料不自行宣布 4a 通过、不宣布 F 阶段或 NCM2.0 验收通过。

## 0. 基线与本轮范围

- 开工基线 HEAD = `origin/main` = `6001f710a51914638d7f220ef421f233916beb5d`（四态只读盘点 Raw 留证提交；本地与远端平齐，工作区干净）。
- 已关闭、不可重开：E1–E4、F-1、F-2（含 R1/R1.1）、审计 8.2 收口、四态只读盘点。
- 本轮未触碰：`src/ncm2/**`、`tests/**` 零改动；未启动正式发布 / 生产回滚 / 真实资料恢复；未改生产 `ui/app.py` 装配链；未开放新写入口；未连真实云端 / 真实凭据。
- 取证对象（固定 SHA，随 HEAD `6001f71`）：
  - 源码：`_tmp-ncm2-stage2d/ncm2/src/ncm2/core/snapshot_backup.py`（`LocalSnapshotBackup`，全文 1664 行）。
  - 测试：`_tmp-ncm2-stage2d/ncm2/tests/test_d7_f5_backup_restore_rollback.py`（57 例隔离集成测试，全文 1877 行）。
- 既有被复用、未重写的已通过实现：E1–E4 服务、D6 审计服务（`AuditService`）、HashService、PathGuard、Database 隔离引擎与会话骨架。

## 1. 蓝图条目与原定验收标准

### 1.1 蓝图 / 顺序 / 矩阵依据

| 来源 | 条目原文要点 |
|---|---|
| 《NCM2.0_第二阶段业务实施顺序.md》批次 F（105–111 行） | 批次 F「集成测试与发布回滚验收」：端到端隔离环境测试；云端沙箱连通；并发/幂等/备份损坏可恢复性；九类后台入口行为核查；**发布与回滚流程（备份/可回退/验收报告/版本标记）**。前置依赖 E1–E4；风险重要；正式数据部分（发布回滚涉正式库/云端，按单独批准执行）。验收：未验证项闭环；回滚可退；发布验收报告可追溯；旧版保留正常使用能力。 |
| 《NCM2.0_第二阶段专题覆盖矩阵.md》专题 10（20 行 / 235–256 行） | 「10 测试发布回滚」：端到端测试计划；云端沙箱连通；并发/幂等/损坏恢复；九类后台入口行为核查；**发布与回滚流程**；安全三类测试补齐。验收：未验证项逐项有测试覆盖；**回滚可退**；发布验收报告可追溯。前置：各业务专题落地、05 云端适配、08 备份。 |
| 四态盘点（已关闭，67–80 行） | 4a 隔离快照备份/校验/受控切换/软件+完整单元回滚/发布单元登记/失败留痕/回滚——**A 态：已有隔离实现 + 隔离测试，待独立复核**。边界：**数据快照回滚 ≠ 程序文件版本回滚**；软件单元只回滚受控 DB，不覆盖用户 Library 正文。 |

### 1.2 4a 与相邻子项的切分（不越界）

- **4a（本轮复核范围）**：隔离目录内本地数据快照、清单自哈希与逐文件哈希回读、DB+Library 一致性核对、备份前审计门禁、保护副本与分阶段受控切换、变更后失败回退、发布单元登记、失败留痕、回滚目标身份与完整性校验、软件/完整两类单元回滚。
- **4b（不在本轮）**：F 收尾发布验收报告（可追溯汇总产物）。现状源码无报告自动生成；属 F 收尾后置产物，须等隔离项全部闭环且复核通过后再汇总，**本轮不提前生成**。
- **4c（不在本轮，D 阻断）**：程序版本标记体系 / 程序文件版本回滚。现状仅有 DB `SCHEMA_VERSION`（结构版本）与 `__version__="2.0.0a0"`（代码版本记录），无独立程序发布标记体系、无程序文件回滚实现。被挂账①/UV-10 生产可信权威来源 + 部署专题前置阻断，**本轮不启动、不虚构程序回滚能力**。

### 1.3 前置条件核对

- 审计门禁复用 D6 `AuditService`（已通过）；备份/回滚编排不另造审计通道。
- 哈希件复用 `HashService`（SHA-256）；路径边界复用 `PathGuard`。
- 隔离形态：独立 SQLite + `tmp_path` 虚构资料 + 内存/隔离审计服务；不接生产上下文。

## 2. 复核点逐项映射（实现位置 · 对应测试 · 已覆盖口径 · 未覆盖边界）

> 行号以 HEAD `6001f71` 的 `snapshot_backup.py` 为准；测试用例名对应 `test_d7_f5_backup_restore_rollback.py`。

### 复核点 ① 备份清单、自哈希、逐文件哈希与回读校验

| 项 | 内容 |
|---|---|
| 实现位置 | 清单模型 `BackupEntry`（L166–184）、`BackupManifest`（L193–248）；`core_dict()`/`to_dict()`/`sign()`（L210–232）；备份编排 `_backup`（L302–371）；条目指纹 `_entry_from_file`（L903–909）；清单校验 `_verify_manifest`（L939–971：自哈希 → 路径安全 → 条目去重 → 缺校验值 → 存在/非 symlink → 大小 → 哈希 → DB 关键表可开）；展开校验 `_expand_and_verify`（L973–989：源/展开均非 symlink、大小、哈希、DB 可开）。 |
| 自哈希口径 | 对清单除 `manifest_sha256` 外字段做规范化 JSON（`ensure_ascii=False, sort_keys=True, indent=2`）后算 SHA-256（L158–159、L229–232）；恢复前重算比对，不符抛 `BackupIncompleteError`（L942–947）。 |
| 逐文件回读口径 | 每条 `BackupEntry` 记录 `rel/size/sha256/kind`；备份后在暂存内先 `_verify_manifest` 全量回读，通过后才 `os.replace` 原子提交（L338–352）。 |
| 对应隔离测试 | `test_backup_creates_manifest_and_hashes`；`test_restore_rejects_corrupted_file`；`test_restore_rejects_missing_file`；`test_restore_rejects_hash_mismatch_in_db`；`test_restore_rejects_path_traversal`；`test_restore_rejects_symlink_escape`；`test_full_restore_pairing_consistency`；`test_restore_rejects_incompatible_schema`。 |
| 已覆盖口径 | 清单存在性、自哈希存在、条目大小>0、SHA-256 长度 64；正文被篡改/文件被删/快照库尾部字节被改/路径穿越 `../`/库外符号链接，均 fail-closed 拒绝且当前数据不破坏；结构版本不符抛 `IncompatibleVersionError`。 |
| 未覆盖边界 | 校验为隔离 tmp_path 内本地文件；未在真实磁盘损坏（扇区/坏道/文件系统错误）场景下验证哈希校验有效性（挂账 OI-6b / UV-5）。符号链接逃逸测试在支持 symlink 的平台分支运行；Windows junction/重解析点实机行为未验收（D-WIN 挂账）。 |

### 复核点 ② DB 与 Library 快照的一致性及边界

| 项 | 内容 |
|---|---|
| 实现位置 | DB 一致性快照 `_snapshot_database`（L783–801：SQLite `backup` API 合并 WAL，`wal_checkpoint(TRUNCATE)`，不直接复制运行时主库文件）；正文收集 `_collect_library_files`（L803–822：跳过 symlink、`guard.resolve` 校根边界、`copy2`）；身份摘要 `_collect_summary`（L824–858：书籍身份清单 + 关键表计数 + `data_scope` 口径说明）；配对清单 `_collect_pairing`（L872–901：book_files ↔ 正文 rel/sha256/size/original_name）；配对核对 `_verify_pairing`（L1165–1206：双向集合差集 + 存在性/大小/哈希/文件名逐项核对）；孤儿正文扫描 `_verify_body_orphans`（L1087–1108：Library 实际文件反向比对 DB 记录，多出 fail-closed）。 |
| 一致性口径 | 完整批次（`restore_body=True`）恢复后核对：书籍身份摘要一致、关键表计数一致、配对清单与实际文件指纹逐项一致；软件回滚路径另以当前 DB 现算配对并双向核对，不留静默孤儿。 |
| 对应隔离测试 | `test_backup_summary_records_counts_and_scope`；`test_restore_matches_record_counts`；`test_rollback_matches_record_counts`；`test_pairing_mismatch_fails_closed`；`test_full_restore_pairing_consistency`；`test_software_rollback_body_hash_mismatch_fails_closed`；`test_software_rollback_orphan_body_fails_closed`；`test_software_rollback_keeps_new_book_metadata`；`test_software_rollback_keeps_updated_body_and_hash`。 |
| 已覆盖口径 | 摘要计数（books/book_files/book_versions/auth_grants/mode_state）与活库一致；`data_scope` 明确区分 DB 软件运行数据与 `library/` 正文；配对哈希被改、多出 DB 不存在记录、正文被改而 DB 哈希未同步、删 DB 记录留孤儿正文，均 fail-closed。 |
| 未覆盖边界 | 一致性核对基于隔离 SQLite + 虚构少量资料；未在百万级 / 大库性能下验证扫描与配对开销（UV-8）；跨进程 / 跨机器同时写库的一致性未验证（OI-4 / UV-7）；真实历史 Schema 列/约束/索引一致性未验证（UV-1 / OI-5）。 |

### 复核点 ③ 备份前审计门禁与失败处理

| 项 | 内容 |
|---|---|
| 实现位置 | 入口前置 `_require_audit`（L1505–1513：审计入口为 `None` 在任何副作用前阻断）；`_audit_ready`（L1515–1521：句柄缺失 / `persisted=False` 拒绝）；`_begin_audit`（L1523–1538：登记异常或未持久化 fail-closed，不留伪造意图）；`_mark_started`（L1540–1546：STARTED 未持久化拒绝推进副作用）；`_complete_audit`（L1548–1572：成功路径仅 `recorded` 视为闭环成功，`pending_repair`/`missing` 不谎报成功）；结果事件 `_audit_event`（L1634–1647：事件未持久化 fail-closed）；失败兜底闭环 `_close_failed_audit_loop`（L1600–1632：临时独立入口闭环，不可用则保留 STARTED，不伪造成功；用完恢复审计入口）；`_backup` 异常分支（L361–371：清理暂存 + 失败闭环，闭环异常不掩盖原始原因）。 |
| 门禁时序 | 审计 begin → ready → 快照/收集 → 清单签名 → 暂存校验 → **才** mark_started → 原子提交；STARTED 未持久化不得先替换正式目录。 |
| 对应隔离测试 | `test_dangerous_ops_blocked_without_audit`（备份/恢复/软件回滚/失败标记/回滚全门禁）；`test_backup_blocked_when_intent_unpersisted`；`test_backup_blocked_when_begin_intent_raises`；`test_started_not_persisted_blocks_backup`；`test_started_not_persisted_blocks_switch`；`test_result_event_persist_failure_fails_closed`；`test_complete_audit_pending_repair_fails_closed`；`test_complete_audit_missing_state_fails_closed`；`test_backup_intent_lifecycle_persisted_in_db`；`test_audit_records_backup_restore_failure_rollback`；`test_restore_failure_intent_failed_with_event_link`。 |
| 已覆盖口径 | 审计缺失/意图未持久化/登记抛异常/STARTED 未持久化/结果事件未持久化/闭环 pending_repair/闭环 missing，均在副作用前或闭环处 fail-closed；成功路径意图 recorded + outcome=success + 关联 EXEC_SUCCESS；失败路径意图 failed + 关联 EXEC_FAILURE；直查 `audit_intents` / 事件表断言最终态，不只看返回值。 |
| 未覆盖边界 | 审计对象为隔离 `AuditService`（`isolated_test=True`）；生产可信上下文（真实 HOME/OFFICE 模式来源）未接通（挂账①/UV-10）；审计 journal 在真实磁盘持久化、跨进程 journal 可靠性属 G1/部署专题，本轮不验证。 |

### 复核点 ④ 恢复前校验、保护副本、分阶段切换

| 项 | 内容 |
|---|---|
| 实现位置 | 恢复核心链路 `_restore_snapshot`（L435–556：存在性 → 清单解析 → schema 兼容 → 展开校验 → 保护副本 + 切换前摘要 → STARTED → 分阶段切换 → reopen 核对 → 重绑 DB/audit → 闭环意图；except 按 phase=none / 已变更分流回退；finally 仅清暂存）；分阶段切换 `_switch_in_phase`（L558–598：关活动引擎 → DB 替换/合并 → Library 仅 `restore_body=True` 时 copytree）；保护副本 `_make_protect_copy`（L995–1023：DB backup API 快照 + 完整批次 copytree Library + 可读校验，中途失败清理半成品）；重开核对 `_reopen_and_check`（L1025–1070：关键表 → 身份摘要/计数/配对 → IO 探针自检）；DB 替换前失败重开 `_reopen_untouched_current`（L1267–1313：原库未变时重开并核对身份 + Library 逐文件清单）。 |
| 分阶段口径 | 阶段 `none`（受控位置未变更）/ `db_replaced` / `lib_replaced`；进入变更后失败才从保护副本回退；未变更阶段重开当前库并核对切换前身份。 |
| 对应隔离测试 | `test_restore_reopens_db_and_data_consistent`；`test_switch_failure_after_db_replaced_rolls_back`；`test_switch_failure_mid_library_copy_rolls_back`；`test_switch_failure_before_db_replace_reopens_service`；`test_reopen_failure_before_db_replace_retains_protect`；`test_reopen_key_table_preconnect_failure_wraps_snapshot_error`；`test_reopen_sqlalchemy_query_failure_wraps_and_closes_entry`；`test_reopen_failure_audit_persist_failure_fails_closed`；`test_restore_rebinds_service_and_audit_to_reopened_db`；`test_restore_success_event_position_after_switch`；`test_io_probe_write_failure_fails_closed`。 |
| 已覆盖口径 | DB 替换后 Library 复制失败 → 完整回退到切换前两本状态且 Library 逐文件恢复；Library 删后部分复制中断 → 回退逐文件核对 rel/size/SHA；DB 替换前失败 → 服务自身重开、重绑同一入口、身份与 Library 清单不变；重开关键表预检失败/SQLAlchemy 查询失败/审计持久化失败均包成 SnapshotError fail-closed；恢复成功后服务与审计重绑到重开库；成功事件落在切换后库；IO 探针写→读→删不留残留。 |
| 未覆盖边界 | 故障为 monkeypatch 注入的 copytree/replace/会话异常；未验证真实磁盘损坏、库文件被锁、断电/进程强杀导致的中断端到端可恢复性（OI-6b / UV-5）；重开核对在隔离库上进行，未验证真实库大文件 reopen 性能。 |

### 复核点 ⑤ 中断或回滚失败时保护副本是否保留

| 项 | 内容 |
|---|---|
| 实现位置 | 从保护副本回退 `_rollback_from_protect`（L1390–1454：**复制而非移动**——保护目录内 DB/Library 在回退全程保留；先清当前已替换库及 WAL/SHM，再 copy2 回退；完整批次 copytree Library；回退后重开核对身份摘要 + 计数 + IO 自检 + Library 逐文件清单）；保护摘要 `_summary_from_protect`（L1355–1380：切换前身份/计数/保留表计数/Library 清单）；保护副本仅在 success / rollback_ok / recovered 且校验通过后才清理，`protect_retained` 时保留（`_restore_snapshot` finally 分流）。 |
| 保留口径 | 回退采用复制，不消耗保护文件；任一回退步骤失败，保护目录仍含完整 DB + Library 供人工处理；保护副本 DB 可独立打开、关键表可读。 |
| 对应隔离测试 | `test_protect_rollback_lib_failure_retains_full_copy`；`test_protect_copy_failure_leaves_no_skeleton`；`test_reopen_failure_before_db_replace_retains_protect`；`test_reopen_failure_audit_persist_failure_fails_closed`；`test_backup_interrupt_leaves_no_valid_backup`；`test_io_probe_write_failure_fails_closed`。 |
| 已覆盖口径 | 回退阶段 Library 复制中途中断：保护目录保留 1 份，DB 可独立打开、关键表可读、Books 数=切换前，Library 逐文件 rel/size/SHA 与基线一致；保护副本创建中途失败不留半成品目录；备份中途崩溃不产生有效备份、暂存被清理；回退失败不删唯一副本。 |
| 未覆盖边界 | 未验证保护副本自身在真实磁盘损坏/跨卷故障下的可用性；保护副本位于 `paths.temp` 隔离临时目录，未做跨盘 / 异地保护副本（真实异地备份属部署/恢复专题，UV-5）。 |

### 复核点 ⑥ 发布单元登记、失败留痕、回滚目标身份与完整性验证

| 项 | 内容 |
|---|---|
| 实现位置 | 发布登记 `register_release`（L662–729：审计门禁前置、STARTED 前不复制文件、copytree 后重签 manifest、失败清理半成品骨架、闭环容错不掩盖原始原因）；失败标记 `mark_release_failed`（L731–739：仅留痕不回滚）；发布回滚 `rollback_release`（L741–772：目标存在性/清单损坏/哈希不符/schema 不兼容 fail-closed；`restore_body` 按单元类型判断；非程序文件回滚）；清单解析与校验复用 `_parse_manifest_raw`/`_load_manifest`/`_verify_manifest`。 |
| 身份与完整性口径 | 登记发布单元绑定既有备份单元的 backup_id；回滚前重新加载目标清单并跑完整性校验（自哈希/大小/哈希/路径安全/DB 可开）；目标缺失抛 `BackupNotFoundError`，清单损坏/哈希不符抛 `RestoreVerificationError`。 |
| 对应隔离测试 | `test_register_release_blocked_without_audit`；`test_register_release_blocked_when_intent_unpersisted`；`test_register_release_blocked_when_started_unpersisted`；`test_register_release_closed_with_intent_event_link`；`test_register_release_failure_cleans_skeleton`；`test_register_release_result_event_persist_failure_fails_closed`；`test_register_release_failure_audit_loop_error_keeps_original`；`test_release_failure_then_rollback_to_previous`；`test_rollback_target_missing_or_corrupted_fail_closed`；`test_rollback_release_intent_closed_with_event_link`；`test_release_rollback_software_unit_keeps_body`。 |
| 已覆盖口径 | 登记缺审计/意图未持久化/STARTED 未持久化/结果事件未持久化，均在复制文件前阻断、不留发布目录；正常登记意图 recorded + 关联 EXEC_SUCCESS；登记中途失败清理半成品、失败闭环不误标 success；原始复制异常 + 闭环异常叠加时保留原始业务异常；v2 发布失败留痕后回滚 v1 数据快照，DB 与 Library 确实回到 v1；回滚目标缺失/坏 JSON/哈希不符 fail-closed 且当前数据不破坏；回滚意图 recorded 并关联结果事件。 |
| 未覆盖边界 | 发布单元位于隔离 `Releases/` 目录；未验证真实发布介质（安装包/版本仓库/CDN）的登记与回滚；版本号 `__version__`/`SCHEMA_VERSION` 仅记录进清单，不构成程序发布标记体系（见 4c）。 |

### 复核点 ⑦ 软件单元回滚不得覆盖用户 Library 正文

| 项 | 内容 |
|---|---|
| 实现位置 | 表分组白名单：`SOFTWARE_STATE_TABLES`（仅 `mode_state`，L66–68）；`USER_DATA_TABLES`（L72–88）；`OPERATION_LOG_TABLES`（L92–102）；`PRESERVED_ON_SOFTWARE_ROLLBACK`（L105）；软件状态合并 `_merge_software_state`/`_merge_table`（L600–643：单事务覆盖白名单内软件状态表，表结构以当前库为准、表名固定白名单非外部输入）；软件回滚核对 `_check_software_rollback`（L1072–1085：软件状态对齐快照 + 保留表未减少 + 当前配对双向核对 + 孤儿扫描）；保留表计数 `_check_preserved_counts`（L1140–1150：回滚后保留表记录数不得少于切换前）；软件状态对齐核对 `_check_software_state_against_snapshot`（L1110–1118）。 |
| 保护口径 | 软件独立回滚（`restore_body=False`）：不复制、不核对、不回退 Library；仅合并 `mode_state`；用户资料元数据、授权、审计/任务记录、正文文件全部保留当前；孤儿正文 fail-closed。 |
| 对应隔离测试 | `test_software_backup_excludes_body_and_pairing`；`test_software_restore_keeps_user_body`；`test_release_rollback_software_unit_keeps_body`；`test_software_rollback_keeps_new_book_metadata`；`test_software_rollback_keeps_updated_body_and_hash`；`test_software_rollback_keeps_deleted_body_removed`；`test_software_rollback_body_hash_mismatch_fails_closed`；`test_software_rollback_orphan_body_fails_closed`；`test_software_restore_intent_closed_not_started`。 |
| 已覆盖口径 | 软件单元备份不含正文条目、不含配对清单、不落 Library 实体；软件回滚后新增 Book/BookFile 元数据保留、更新后正文与 DB 哈希保留、已删正文不被恢复回来；发布后正文被改/孤儿正文均 fail-closed；软件回滚意图在当前库闭环 recorded、不留孤立 STARTED。 |
| 未覆盖边界 | 白名单基于当前隔离库表结构；若未来新增软件运行状态表，需显式加入 `SOFTWARE_STATE_TABLES`，否则不会被软件回滚覆盖（现状设计如此，非缺陷，但属后续维护点）；未验证跨大库合并事务耗时与锁竞争。 |

### 复核点 ⑧ 明确数据快照回滚 ≠ 程序文件回滚

| 项 | 内容 |
|---|---|
| 实现位置 | 模块 docstring 边界声明（L1–28：可安全回滚的是**数据快照**；程序文件版本由版本控制系统/发布管理承担，不在本模块安全回滚范围；清单与回滚记录不宣称已恢复程序文件版本；仓库当前无独立隔离程序发布/版本管理实现，程序回滚不在 F5 范围）；单元类型常量 `UNIT_FULL/UNIT_SOFTWARE/UNIT_BODY`（L187–190）；`restore_body` 按单元类型区分；`app_version` 取 `__version__` 仅作为清单记录字段（L327、L198）。 |
| 口径结论 | 本模块所有回滚路径只作用于本地 DB 数据与 Library 正文；**不存在**程序文件（源码/可执行/资源包）替换、降级或恢复动作；4c 程序版本标记/程序文件回滚为独立 D 阻断子项，不在 4a 内。 |
| 对应隔离测试 | 边界由模块结构与用例划分体现：`test_software_restore_keeps_deleted_body_removed`、`test_software_rollback_keeps_new_book_metadata` 等确认软件回滚不触碰正文；**无**程序文件回滚用例（本模块不含该能力，符合边界）。 |
| 未覆盖边界 | 程序版本标记体系、程序文件回滚、旧版 v0.4.207 共存可用能力，属部署/兼容层事项，隔离内不可验证（挂账①/UV-10 + 部署专题）；本轮不虚构该能力。 |

## 3. 测试结果（分环境列明）

### 3.1 Linux 隔离测试（本轮实际复跑）

| 范围 | 命令口径 | 结果 |
|---|---|---|
| 4a 定向 | `tests/test_d7_f5_backup_restore_rollback.py` | **57 passed**（16.30s） |
| 相关回归（F 段 f1/f2/f2 权限/f3/f4/f_batch/f_trial + D6 审计链/服务/入口门禁） | 10 个测试文件 | **68 passed, 2 skipped**（12.58s） |
| 全量 | `pytest -q` 全仓 | **2442 passed, 17 skipped, 0 failed**（411.41s） |

- 17 skipped 均为平台分支 Windows-only / Linux-only 用例；本轮 Linux VM 复跑，无失败、无错误。
- 隔离形态：独立 SQLite + `tmp_path` 虚构资料 + 隔离审计服务；断言以数据库与文件系统最终状态为准，不只检查返回值。

### 3.2 Windows 实机测试

- **本轮未运行**：当前为 Linux VM，无 Windows 实机环境。
- Windows junction / 重解析点实机验收、D-WIN 1C-R1 装配门禁时序与 Linux SS 兜底一致性，继续独立挂账；不得把 Linux 隔离结果表述为 Windows 实机验收。

### 3.3 真实后端 / 真实环境验收

- **未执行**：未连接真实 Cloudreve / WebDAV / S3；未使用真实凭据；未执行真实上传/下载/删除/覆盖/迁移/对账修复/清理；缤纷 S3 既有对象未触碰；小蓝 Cloudreve/WebDAV 维持隔离。
- 4a 现有全部为隔离 Mock / tmp_path 结果，**不构成**真实云端备份恢复、真实磁盘事故恢复或生产回滚验收。

## 4. 未完成事项与阻塞原因

| 编号 | 事项 | 状态 / 阻塞原因 |
|---|---|---|
| UV-5 / OI-6b | 真实备份损坏可恢复性、真实磁盘损坏/库锁定中断端到端演练 | 隔离内仅故障注入验证失败关闭路径；真实介质场景待部署/恢复专题批准入 |
| UV-2 / UV-3 / UV-4 | 真实云端连通只读对账、真实删除远端演练、Vault 真实凭据演练 | 真实后端未接入，隔离内不可验证 |
| UV-1 / OI-5 | 真实历史 Schema 列/约束/索引一致性、真实历史库迁移 | 待取得真实旧库 DDL/快照 |
| OI-4 / UV-7 | 跨进程/跨机器线性化、并发竞争 | 隔离内进程内队列验证；跨进程可信分发挂账 |
| UV-8 | 百万级 / 大库性能（FTS、扫描、配对、合并事务） | 未压测 |
| 4c | 程序版本标记体系 / 程序文件版本回滚 / 旧版共存 | D 阻断：挂账①/UV-10 生产可信权威来源 + 部署专题前置未解除 |
| 4b | F 收尾发布验收报告（可追溯汇总） | C 后置：须等隔离项全部闭环且复核通过后汇总，本轮不提前生成 |
| D-WIN | Windows 实机、junction/重解析点、旧版 crypto 密文兼容 | 独立挂账，Linux VM 不可验收 |
| 格式安全 | RAR/7z/EPUB/MOBI/PDF/AZW | 未通过安全验证前继续 unsupported |

## 5. 安全边界遵守声明（本轮）

- 未连真实 Cloudreve / WebDAV / S3；未使用真实凭据；未执行真实云端写删、迁移、清理。
- 缤纷 S3 继续暂停，既有对象未触碰；小蓝 Cloudreve/WebDAV 继续隔离。
- UV-10 未解除前生产写操作继续 fail-closed；保留 ONCE/max_uses=1、执行前复核、锁定、审计失败阻断。
- 未修改生产 `ui/app.py` 装配链；未开放新的 UI 写入口；未建立平行执行通道；未重写已通过的 E1–E4、F-1、F-2 功能。
- 未启动 F5 正式发布与程序回滚；未进入 G 类最终销账；未提前生成 4b 收尾验收报告。

## 6. 待复核结论

- 4a 隔离实现与隔离测试已按上述 8 个复核点逐项定位到源码方法/行段与对应用例；隔离 Linux 定向 57、相关回归 68 passed/2 skipped、全量 2442 passed/17 skipped/0 failed。
- 本材料为只读核对证据索引，**不替代 ChatGPT 独立源码复核**；复核通过前不宣布 4a 销账、不宣布 F 阶段或 NCM2.0 验收通过，后续按矩阵顺序处理 5a（依赖边界静态检查）、5b（写入绕过路径四查）。
