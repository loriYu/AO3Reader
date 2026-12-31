# NCM2.0 F 阶段 5c · 适配器拒绝测试 验收对照

> R1 定点补测基线：NCM2 HEAD `c2057136c5d3645f4b95def7dfb28f2cd2a0a737`（= `origin/main`，F-5c 首轮 Raw 留证提交；`git fetch origin main` 核对一致，工作区除 `__pycache__/`、`dev/`、`logs/`、两份 UV-7A/7B 待复核 md 外干净）。
> 环境：vm Linux；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；QT_QPA_PLATFORM=offscreen；无 Windows 实机，未连接真实后端。
> 批次归属：蓝图《NCM2.0_第二阶段业务实施顺序.md》批次 F「集成测试与发布回滚验收」，对应矩阵 10 待开发 5「安全三类测试补齐」中的 **5c 适配器拒绝测试**；机制源头为矩阵 04 待开发 4「模块依赖边界检查」的凭证/闸门收口。本轮只处理 5c，不提前施工 5a（已关闭）、5b（已关闭）、4b（F 收尾验收报告）、4c（程序版本标记/回滚），不重开 F-4a。

## 一、蓝图原始任务定位（不重新规划）

| 出处 | 原始表述 |
| --- | --- |
| 覆盖矩阵 04 补齐项 5（L100） | 三类安全测试补齐：依赖检查、绕过路径、适配器拒绝（无许可 / 要素不符 / 失效 / 并发复用） |
| 覆盖矩阵 04 验收（L102） | 三类测试通过；不存在不经入口触达适配器写/删/替换的路径；授权失效或对象变化即拒绝 |
| 覆盖矩阵 10 待开发 5（L254） | 安全三类测试补齐（与 04 交叉）；基础层测试持续全绿 |
| 专题顺序 L239 | 安全三类测试：依赖检查、绕过路径、适配器拒绝（00·0.3.4 末段） |
| D 批次权限闸门台账（L78） | 适配器拒绝：无许可 / 要素不符 / 失效 / 并发复用 / 伪造参数即拒绝；既有 `test_entry_point.py` 20+ 例 + `test_d4_grant_entry.py`，**已闭环，可复用** |

**前置依赖**：M5b 统一执行入口 / 许可已落地；02 授权模型（已落地）。**风险**：重要（机制层）。**正式数据**：否（隔离环境凭证/闸门负向用例，不读写正式库 / 资料目录 / 云端）。

**5c 边界（三类分工，勿与 5a/5b 混淆）**：
- **5a 依赖检查（已关闭）**：AST 静态扫描业务消费层对受保护适配器的直依赖。
- **5b 绕过路径（已关闭）**：不经入口触达适配器写/删/替换的运行时旁路负向四查。
- **5c 适配器拒绝（本轮）**：在入口/适配器两层，验证无许可、要素不符、失效、复用/并发、伪造或不匹配凭证时 fail-closed 拒绝；适配器未装配 / 无有效执行凭证 / 伪造票据 / 锚点不符即拒绝。沿用 D 批次已定义的适配器拒绝用例与验收标准，不重复造轮子。

## 二、本轮结论（证据优先）

### 1. 现状核对结果

R1 定点补测（ChatGPT 首轮复核后）：生产源码未发现需要修改的缺陷，本轮 **`src/ncm2/` 零改动**（`git diff --stat HEAD src/` 为空）；仅在既有测试文件中补齐归档、元数据两个已装配适配器的"无凭证 / 伪造票据"直调拒绝用例，并为既有本地网关 None 凭证用例补上副作用未发生断言。新增用例全部使用入口实际装配的适配器实例，不用未装配实例代替。

静态链路复核（当前 HEAD）：
- 三个受保护适配器 `LocalFileGateway` / `ArchiveStorage` / `MetadataGateway` 仅在 `security/entry_point.py` 装配层构造（L110、L111、L119），业务层不直接实例化适配器。
- 适配器破坏性方法前均有双闸门：`_require_assembled`（锚点装配）+ `_require_ticket`（执行凭证：存在性 / `verify_ticket` 锚点核验 / 操作一致 / 目标一致 / 单次消费）。
- 入口层在签发票据、分发到适配器之前，先完成模式快照、持久化授权核验、许可要素核验与单次消费；适配器 ticket 闸门是最后防线。

### 2. 既有实现落点（沿用 D 批次闭环用例，未重做）

| 文件 | 角色 | 实测行数 / 用例数 |
| --- | --- | --- |
| `tests/test_entry_point.py` | 入口/凭证拒绝：无许可、伪造/篡改/复用/跨签发器、主体/操作不符、过期/撤销、对象变化、直装网关/归档、自装配、锚点不符、外部自造适配器、伪造装配凭证/票据、上下文不可用/异常、并发竞争；R1 新增归档已装配 None 凭证 / 伪造票据直调拒绝 | 1057 行 / 53 例 |
| `tests/test_gateway.py` | 本地网关：读写/复制/改名/越界拒绝；未装配删除/替换拒绝；装配后无凭证拒绝 | 100 行 / 9 例 |
| `tests/test_permit.py` | 许可核验：通过基线；过期/对象/操作/目标/模式/授权/哈希不符、撤销、单次复用、多用途耗尽 | 144 行 / 13 例 |
| `tests/test_d4_grant_entry.py` | 授权核验拒绝：未知授权、已消费、过期、对象漂移、动作不符、目标漂移、跨任务、摘要漂移、并发至多成功一次、撤销拒绝 | 490 行 / 24 例 |
| `tests/test_writer_metadata.py` | 元数据写回：无许可拒绝、冲突快照拒绝、适配器未装配拒绝、正常写入回读；R1 新增元数据已装配 None 凭证 / 伪造票据直调拒绝（原值不变、无成功记录） | 306 行 / 19 例 |
| `tests/test_d5_grant_task_chain.py` | 授权任务链路拒绝与放行 | 570 行 / 14 例 |
| `tests/test_d5_r2_batch_grant.py` | 批量授权核验 | 581 行 / 9 例 |
| `tests/test_grant_service.py` | 授权服务：核验/消费/撤销/要素比对 | 915 行 / 53 例 |
| `tests/test_grant_startup_resilience.py` | 授权装配启动韧性：迁移/恢复失败阻断授权槽位 | 114 行 / 3 例 |
| `tests/test_entry_contract.py` | 入口/适配器 Protocol 满足性与边界常量 | 44 行 / 3 例 |
| `tests/test_task_entry_integration.py` | 任务-入口集成：无许可删除拒绝、已消费不可复用、归档替换成功、任务中心不依赖适配器 | 172 行 / 5 例 |
| `tests/test_d6_entry_audit_gate.py` | 生产缺审计服务阻断写、只读豁免 | 71 行 / 3 例 |
| `src/ncm2/core/metadata_gateway.py` | 元数据适配器：锚点 + ticket 双闸门 | 232 行 |
| `src/ncm2/core/local_gateway.py` | 本地文件网关：越界拒绝 + 破坏性操作闸门 | 241 行 |
| `src/ncm2/core/archive_storage.py` | 归档适配器：暂存 / 回读 / 校验 / 安全替换闸门 | 137 行 |

## 三、5c 原验收标准逐条对照（拒绝场景 × 证据映射）

| # | 蓝图拒绝场景 | 源码闸门 | 既有证据落点（当前 HEAD 复跑通过） | 状态 |
| --- | --- | --- | --- | --- |
| 1 | 未装配适配器直调拒绝 | `_require_assembled` → `AdapterNotAssembledError` | `test_direct_instantiated_gateway_rejects_delete`、`test_direct_instantiated_archive_rejects_replace`、`test_self_assemble_gateway_rejects_delete`、`test_self_assemble_archive_rejects_replace`、`test_metadata_adapter_not_assembled_denied`、`test_g0_d5_10` 路径5 两例 | **通过（Linux 隔离）** |
| 2 | 无有效许可 / 凭证拒绝 | entry 许可核验 + `_require_ticket` None → `NoPermitError` | `test_no_permit_rejected`、`test_apply_edit_no_permit_rejected`、`test_no_permit_delete_rejected_file_unchanged`、`test_bypass_entry_adapter_call_rejected`（网关无凭证直调 `NoPermitError` + 文件仍在）、R1 `test_assembled_archive_none_ticket_rejected`（归档旧副本不变）、R1 `test_assembled_metadata_none_ticket_rejected`（元数据原值不变、无成功记录） | **通过（Linux 隔离）** |
| 3 | 伪造凭证拒绝 | `verify_ticket` / `verify` 锚点与签名核验 | `test_forged_permit_rejected`、`test_forged_trusted_marker_rejected`、`test_forged_ticket_rejected`、`test_forged_assembly_credential_rejected`、`test_external_self_built_adapter_cannot_enter_entry`、R1 `test_assembled_archive_forged_ticket_rejected`、R1 `test_assembled_metadata_forged_ticket_rejected`（伪造票据要素正确、仅入口身份/签名无效，拒绝后目标不变） | **通过（Linux 隔离）** |
| 4 | 凭证被篡改 / 跨签发器复用 | 许可不可变字段 + HMAC 完整性 + 签发器核验 | `test_tampered_permit_field_rejected`、`test_copied_permit_reuse_rejected`、`test_foreign_issuer_permit_rejected`、`test_full_attack_chain_self_built_gateway/archive_rejected`、`test_real_type_handle_gateway/archive_attack_chain_rejected` | **通过（Linux 隔离）** |
| 5 | 要素不符拒绝（主体/操作/对象/目标/模式/授权/哈希） | 绑定项逐项核验 + 许可要素比对 | `test_subject_mismatch_rejected`、`test_operation_mismatch_rejected`、`test_object_changed_after_grant_rejected`、`test_permit.py` 对象/操作/目标/模式/授权/哈希不符 6 例、`test_d4` 动作/目标/跨任务/摘要漂移用例 | **通过（Linux 隔离）** |
| 6 | 凭证失效拒绝（过期 / 撤销） | 有效期 + 撤销终态核验 | `test_expired_permit_rejected`、`test_revoked_permit_rejected`、`test_expired_rejected`、`test_revoked_rejected`、`test_d4` 已消费/过期/撤销拒绝用例 | **通过（Linux 隔离）** |
| 7 | 复用 / 并发重复消费拒绝 | 单次消费 + 原子占用 + 并发至多成功一次 | `test_single_permit_reuse_rejected`、`test_copied_permit_reuse_rejected`、`test_multi_use_exhausted_after_limit`、`test_concurrent_consume_at_most_one_success`、`test_cross_entry_concurrent_same_permit`、`test_consumed_permit_not_reused`、`test_d4` 并发至多成功一次 | **通过（Linux 隔离）** |
| 8 | 锚点 / 装配凭证不符拒绝 | 入口私有锚点 `object()` 配对，外部自造锚点无法配对 | `test_credential_anchor_mismatch_branch_rejected`、`test_self_supplied_same_anchor_gateway/archive_attack_rejected`、`test_entry_does_not_expose_adapter_instances`、`test_entry_public_api_exposes_no_assembly_capability`、`test_no_public_ticket_signature_interface`、`test_no_importable_factory_token_constant` | **通过（Linux 隔离）** |
| 9 | 上下文不可用 / 提供者异常保守拒绝 | 上下文快照不可用/异常 fail-closed，不当放行 | `test_context_unavailable_rejected`、`test_context_provider_exception_rejected`、`test_context_provider_dynamic_not_cached`、`test_d6` 生产缺审计阻断写 | **通过（Linux 隔离）** |
| 10 | 授权失效 / 对象变化即拒绝（端到端） | 许可消费 + 对象身份复核 + 乐观并发 | `test_object_changed_after_grant_rejected`、`test_apply_edit_conflict_rejected_by_gateway`、`test_g0_d5_6_delete_identity_recheck.py`、`test_d7_e3_delete_service.py` 身份/大小漂移中止 | **通过（Linux 隔离，Mock 传输）** |

### 覆盖一致性说明（不擅自扩大）

- R1 已对齐三适配器直调兜底：本地网关（`test_bypass_entry_adapter_call_rejected`、`test_forged_ticket_rejected`）之外，归档（`test_assembled_archive_none_ticket_rejected`、`test_assembled_archive_forged_ticket_rejected`）与元数据（`test_assembled_metadata_none_ticket_rejected`、`test_assembled_metadata_forged_ticket_rejected`）均在入口实际装配的实例上直调，覆盖 None 凭证 → `NoPermitError`、伪造票据 → `TicketInvalidError`，并断言目标状态未改变（归档旧副本字节不变；元数据标题原值不变、无新增成功操作记录）。伪造票据要素（操作类型、目标）与本次调用一致，仅入口身份 / 签名无效，不依赖操作或目标不符提前拒绝。
- 清洗（`clean_service`）、人工复核（`review_service`）属服务内状态机路径，不在本适配器拒绝口径内。

## 四、测试结果（Linux 隔离实测）

复现命令（工作目录 `_tmp-ncm2-stage2d/ncm2`）：

```
QT_QPA_PLATFORM=offscreen PYTHONPATH=src:tests python3 -m pytest <targets> -q
```

| 套件 | 范围 | 结果 |
| --- | --- | --- |
| 5c 定向（entry/gateway/permit） | `test_entry_point.py` + `test_gateway.py` + `test_permit.py` | **75 passed**, 0 failed（0.68s） |
| 5c 相关回归（授权核验 + 元数据写回 + 绕过/旁路） | 前述 + `test_d4_grant_entry.py`、`test_writer_metadata.py`、`test_g0_d5_10`、`test_d7_e2/e3`、`test_g0_d5_6`、`test_g0_d5_9`（11 文件） | **210 passed**, 0 failed（35.60s） |
| 5c 补充回归（授权任务/批量/服务/契约/集成/审计闸门） | `test_d5_grant_task_chain.py`、`test_d5_r2_batch_grant.py`、`test_grant_service.py`、`test_grant_startup_resilience.py`、`test_entry_contract.py`、`test_task_entry_integration.py`、`test_d6_entry_audit_gate.py`、`test_zzz_grant_startup_wiring.py` | **125 passed**, 0 failed（31.90s） |
| 全量 | `tests/` 全部 | **2540 passed, 17 skipped, 0 failed**（577.38s，195 warnings 为既有 SQLAlchemy 弃用与 zip 重名提示，非失败） |

- 17 skipped 为既有 Windows-only / Linux-only 平台分支，数量恒定，Linux 按设计跳过，不计失败。

## 五、环境区分（不混报）

| 环境 | 本轮结果 | 说明 |
| --- | --- | --- |
| Linux 隔离 | 定向 75 / 相关 210 / 补充 125 / 全量 2540·17·0 全绿 | 隔离 SQLite + tmp_path + 内存 Mock；凭证/闸门负向用例使用测试专用上下文夹具，仅用于路径行为验证 |
| Windows 实机 | **未运行，继续挂账** | 无 Windows 机器；Linux offscreen 结果不替代 Windows 实机回归；junction / reparse point 实机覆盖沿用 D-WIN 挂账 |
| 真实后端 | **未连接，无真实远端验收** | 未连 Cloudreve / WebDAV / S3；未使用真实凭据；云端旁路用例为 Mock 传输，无真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理 |

## 六、边界与安全约束（沿用既有，不放宽）

- 未改 `ProtectedOperationEntry` / `ProtectedAdapter` / `PolicyGate` / PathGuard / 审计前置 / 副作用前目标串行锁 + 模式锁 / 单次消费 / 完整性 HMAC / 装配锚点；未放宽 fail-closed；保留 ONCE / max_uses=1、执行前复核与锁定语义。
- 未改授权、许可、执行入口、适配器实现与既有攻击链 / 绕过 / 适配器拒绝用例；未新增第三方库；RAR / 7z / EPUB / MOBI / PDF / AZW 继续 unsupported。
- 缤纷 S3 继续暂停：不上传、不迁移、不拆分、不删除既有对象；小蓝 Cloudreve / WebDAV 维持冻结边界，不擅自启用真实操作。
- 不连正式库、不做正式数据写删迁移；不把本批隔离核验表述为生产验收或真实事故恢复结论。
- 不提前启动 5b 之后的 5c 之外批次（4b / 4c）；不重开 F-5a、F-5b、F-4a。
- 单人本地使用定位：未为假想多人企业场景增加额外架构（角色、权限层级、跨租户隔离等）。

## 七、挂账与未完成事项

- **UV-9 待独立复核**：5c（适配器拒绝）最终销账以 ChatGPT 独立源码复核结论为准；本轮不自行宣布 5c 通过。
- **归档 / 元数据适配器直调兜底对齐（R1 已解除）**：三适配器 ticket 闸门同构；R1 已为归档、元数据各补 None 凭证 / 伪造票据直调拒绝用例，并断言目标不变、无成功记录，三适配器直兜底证据已对齐。
- **路径 2b 归档副本取源**：归档写副本闸门随 binding 收口，只读取源残留归 D5-2 外部依赖，本批不宣称归档取源收口。
- **D-WIN 1C-R1**：Windows junction / reparse point 实机验证继续挂账，Linux 结果不替代。
- **UV-10 / 挂账①**：生产可信链端到端未解除；生产写操作继续 fail-closed。
- 其余挂账（UV-1/2/3/4/5/6/7/8、OI-4/5/6b、跨进程线性化、真实损坏恢复、程序版本标记与回滚）沿用 F-4a R7 矩阵，不在 5c 内解除或扩大。

## 八、证据索引

- 入口/凭证拒绝：`tests/test_entry_point.py`（无许可 L107；伪造许可 L116/L130；篡改 L150；复用 L162/L233；跨签发器 L175；主体不符 L191；操作不符 L202；过期 L212；撤销 L222；对象变化 L244；直装网关/归档 L265/L274；绕过入口 L285；伪造票据 L294；归档 R1 直调 L309/L320；外部自造 L307；自装配 L321/L345；伪造装配凭证 L369；锚点不符 L581/L600/L634）。
- 网关闸门：`tests/test_gateway.py`（未装配删除 L67；未装配替换 L76；装配后无凭证 L85）。
- 许可核验：`tests/test_permit.py`（过期 L62；对象 L68；操作 L75；目标 L82；模式 L89；授权 L96；哈希 L103；撤销 L117；单次复用 L126；多用途耗尽 L135）。
- 授权核验：`tests/test_d4_grant_entry.py`；授权服务：`tests/test_grant_service.py`；元数据写回拒绝：`tests/test_writer_metadata.py`（无许可 L168；未装配 L178；冲突 L151；R1 直调 L204/L217）。
- 适配器闸门源码：`src/ncm2/security/entry_point.py`（装配 L110–121；分发 L1179–1221）；`src/ncm2/core/local_gateway.py`（`_require_assembled` L210；`_require_ticket` L216）；`src/ncm2/core/metadata_gateway.py`（`_require_assembled` L215；`_require_ticket` L219）；`src/ncm2/core/archive_storage.py`（装配 L54；safe_replace 闸门 L91）。
- 上游台账：`stage2d-impl_NCM2-D批次-权限闸门现状缺口矩阵_只读盘点.md` §适配器拒绝 L78；`stage2d-impl_NCM2-F-5a_依赖边界静态检查_验收对照.md`（三类分工）；`stage2d-impl_NCM2-F-5b_绕过路径测试_验收对照.md`（绕过路径）。
