# NCM2.0 F 阶段 5b · 绕过路径测试 验收对照

> 开工基线：5b 首轮 HEAD `87d059697a520293df94aceb0b0051fd59a2800f` / 留证 `ce6840189f9bd521f50031bfb1fe08780b87311d`；本批 R1 定点补修基线 `ef6874ab670e4d317e35ef1d27287975863697ff`（F-5a R1.2 留证提交）。
> 环境：vm Linux；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；QT_QPA_PLATFORM=offscreen；无 Windows 实机，未连接真实后端。
> 批次归属：蓝图《NCM2.0_第二阶段业务实施顺序.md》批次 F「集成测试与发布回滚验收」，对应矩阵 10 待开发 5「安全三类测试补齐」中的 **5b 绕过路径测试**；机制源头为矩阵 04 待开发 4「模块依赖边界检查」的运行时旁路收口。本轮只处理 5b，不提前施工 5c（适配器拒绝）、4b（F 收尾验收报告）、4c（程序版本标记/回滚），不重开已通过的 F-5a、F-4a。
>
> **R1 定点补修（本轮）**：ChatGPT 独立复核发现 `test_path1_forged_binding_four_check` 用 `all(...)` 对空列表为 True，存在"无拒绝审计事件也能通过"的断言漏洞，且未核对原始真实授权是否被占用/改变。本轮仅强化该测试断言（源码零改动）：拒绝事件必须非空并逐条核对 action / target / grant_id / task_id / subject / reason；明确伪造 grant_id 无 `EXEC_SUCCESS`；回库核对原始真实授权仍为未消费状态（status 未翻转、consumed_at 为空、uses_remaining 未扣减、task_id/grant_id 不变）。

## 一、蓝图原始任务定位（不重新规划）

| 出处 | 原始表述 |
| --- | --- |
| 实施顺序 批次 D §范围（顺序文档 L79） | 04：模块依赖边界检查 + 依赖检查 / 绕过路径 / 适配器拒绝三类自动化测试补齐 |
| 实施顺序 批次 D §验收（顺序文档 L83） | 上下文提供者异常/不可用保守拒绝；授权失效/对象变化即拒绝；依赖检查与绕过路径测试通过；模式三态与脱敏在隔离环境生效 |
| 覆盖矩阵 10 待开发 5（矩阵 L254） | 安全三类测试补齐（与 04 交叉）：依赖检查、绕过路径、适配器拒绝；基础层测试持续全绿 |
| 覆盖矩阵 04 验收（矩阵 L102） | 三类测试通过；不存在不经入口触达适配器写 / 删 / 替换的路径；授权失效或对象变化即拒绝 |

**前置依赖**：M5b 统一执行入口 / 许可已落地（已满足）；02 授权模型（已落地）。**风险**：重要（机制层）。**正式数据**：否（隔离环境运行时负向用例，不读写正式库 / 资料目录 / 云端）。

**5b 边界（三类分工）**：
- **5a 依赖检查（已关闭）**：AST 静态扫描业务消费层对受保护副作用适配器的直依赖。
- **5b 绕过路径（本轮）**：不经入口触达适配器写 / 删 / 替换的运行时路径负向四查；授权失效 / 对象变化即拒绝。
- **5c 适配器拒绝**：无许可 / 要素不符 / 失效 / 复用 / 伪造即拒绝（沿用 D 批次 `test_entry_point.py` / `test_gateway.py` / `test_permit.py` 等，不重复造轮子）。

## 二、本轮结论（证据优先）

### 1. 现状核对结果

5b 隔离实现已在 G0（D5-10 / UV-9 关键旁路）第二笔、第三轮收口并入主线；5b 首轮回到蓝图原定义复核，源码 / 测试零改动并入台账。R1 轮按复核发现强化伪造绑定用例的断言（仅测试，源码零改动；`git diff --stat src/` 为空）。

静态链路复核（当前 HEAD grep 核实）：
- 三个受保护适配器 `LocalFileGateway` / `ArchiveStorage` / `MetadataGateway` 仅在 `security/entry_point.py` 装配层构造（L110、L111、L119），业务层（library / cloud / tasks / rules / ui）不直接实例化适配器。
- `LibraryWriter` 只经入口（`verify_grant_only` / `begin_batch` / `execute_in_batch` / `execute` / `issue_permit`）触发副作用，不直连适配器。
- 适配器全部副作用分发点集中在 `entry_point.py` 执行链路（L1187–1220），持执行凭证；破坏性方法（`delete` / `overwrite_replace` / `safe_replace` / `update_book` / `apply_undo`）在适配器层另有 `_require_assembled` + `_require_ticket` 双兜底。

### 2. 既有实现落点（沿用，未重做）

| 文件 | 角色 | 实测行数 |
| --- | --- | --- |
| `tests/test_g0_d5_10_write_bypass_four_check.py` | 5b 定向：元数据写回 / 适配器旁路生产形态负向四查，5 例（R1 强化伪造绑定断言） | 319 行 |
| `tests/test_entry_point.py` | 入口侧：未装配直构造拒绝、绕过入口直调拒绝、伪造执行凭证、对象/操作不符拒绝，49 例 | 1025 行 |
| `tests/test_gateway.py` | 本地网关：未装配删除/替换拒绝、装配后无凭证直调拒绝，9 例 | 100 行 |
| `tests/test_permit.py` | 许可：无许可/伪造/篡改/复用/对象不符拒绝，13 例 | 144 行 |
| `src/ncm2/core/metadata_gateway.py` | 元数据适配器：锚点 + ticket 双兜底 | 232 行 |
| `src/ncm2/core/local_gateway.py` | 本地文件网关：越界拒绝 + 破坏性操作闸门 | 241 行 |
| `src/ncm2/core/archive_storage.py` | 归档适配器：暂存 / 回读 / 校验 / 安全替换闸门 | 137 行 |
| `src/ncm2/library/writer.py` | 业务写回层：仅经 entry 触发副作用 | 471 行 |

## 三、5b 原验收标准逐条对照（旁路枚举 × 证据映射）

| # | 蓝图旁路路径 | 源码位置 | 负向证据落点（当前 HEAD 复跑通过） | 状态 |
| --- | --- | --- | --- | --- |
| 1 | 元数据写回（单条）缺绑定直提交 | `library/writer.py::apply_edit` → entry `METADATA_WRITE` | `test_path1_single_write_missing_binding_four_check`：拒绝；资料字段不变、操作记录空、未新增授权、无 `EXEC_SUCCESS`，落 `PERMISSION_DENIED`（grant_id 空，保留 operation/target/reason） | **通过（Linux 隔离）** |
| 2 | 元数据写回（批量）缺绑定整批拒绝 | `library/writer.py::apply_batch` → entry 批量上下文 | `test_path2_batch_write_missing_binding_four_check`：整批拒绝；资料不变、记录空、未新增授权、无成功事件，逐目标拒绝审计 | **通过（Linux 隔离）** |
| 1b | 伪造持久化绑定直提交 | `library/writer.py` 经 `verify_grant_only` | `test_path1_forged_binding_four_check`：伪造绑定核验拒绝；资料不变、记录空、无成功事件；拒绝审计必须存在（`len == 1`，杜绝空列表放过），逐条核对 action / target / grant_id / task_id / subject / reason；回库核对原始真实授权仍未消费（status 未翻转、consumed_at 为空、uses_remaining 未扣减、grant_id/task_id 不变），伪造绑定不被翻转为有效授权 | **通过（Linux 隔离）** |
| 5 | 元数据适配器未装配直调 | `core/metadata_gateway.py` `_require_assembled` + `_require_ticket` | `test_path5_gateway_not_assembled_bypassed_denied`、`test_path5_not_assembled_is_pre_assembly_diagnostic_boundary`：`MetadataGateway(db).update_book(None, payload)` 抛 `AdapterNotAssembledError`；资料不变、无操作记录、无成功事件；装配前诊断边界不强行补造审计 | **通过（Linux 隔离）** |
| 6 | 本地入库写库（生产形态） | `library/ingest/handler.py::build_import_handler` | `test_ingest_pipeline.py::test_handler_failclosed_when_grant_tasks_present`、`test_d7_f1_local_ingest_chain.py` 生产形态 handler、`test_ui_trial_import_loop.py` 生产 handler 用例：注入生产 `grant_tasks` 即 `GrantTaskError` fail-closed，不落库 | **通过（Linux 隔离）** |
| 3 | 云端上传未授权执行阻断 | `cloud/upload_service.py` → grant / entry | `test_d7_e2_upload_service.py::test_execute_without_grant_blocked`：任务行 aborted / `grant_missing`，puts 零调用、heads 零调用；审计不可用阻断见 `test_audit_unavailable_aborts_zero_transport` | **通过（Linux 隔离，Mock 传输）** |
| 4 | 云端删除未授权 / 身份漂移阻断 | `cloud/delete_service.py` → grant / confirm / entry | `test_d7_e3_delete_service.py`：`test_office_delete_denied_zero_delete`、`test_missing_grant_service_fails_closed`、`test_identity_changed_after_preview_aborts`、`test_size_changed_after_preview_aborts` 等：缺授权/身份漂移阻断，删除传输零调用 | **通过（Linux 隔离，Mock 传输）** |
| — | 本地文件网关破坏性操作未装配直调 | `core/local_gateway.py` delete / overwrite_replace | `test_gateway.py::test_delete_unassembled_rejects`、`test_overwrite_unassembled_rejects`、`test_assembled_adapter_without_ticket_rejects`；`test_entry_point.py` 自构网关 / 自造锚点凭证拒绝用例 | **通过（Linux 隔离）** |
| — | 归档安全替换未装配直调 | `core/archive_storage.py` safe_replace | `test_entry_point.py::test_direct_instantiated_archive_rejects_replace`、`test_self_assemble_archive_rejects_replace` 等：未装配 / 自构锚点拒绝，旧副本保留 | **通过（Linux 隔离）** |
| — | 授权失效 / 对象变化即拒绝 | entry 许可消费 + 对象身份复核 | `test_entry_point.py` 过期 / 撤销 / 重复消费 / 对象不符 / 操作不符拒绝；`test_g0_d5_6_delete_identity_recheck.py` 删除身份复核；`test_d7_e3_delete_service.py` 身份/大小漂移中止 | **通过（Linux 隔离）** |

### 分层边界（不计入 5b 文件 / 元数据写旁路）

- 清洗写回（`clean_service`）、人工复核工作流（`review_service`）属服务内状态机路径，闸门在服务内 / 编排层，与受保护文件 / 元数据写旁路分开标注，不混入本文件四查。
- 版本记录（`versioning`）、种子数据（`seed`）随上游 / 非生产；安全域自身写（grant_service / confirm_service / audit_service / vault / mode_state_store）与任务仓储（`tasks/repository`）属可信域内记录，不是业务旁路。
- UV-9 非阻断静态巡检（import 扫描 / 绕过路径自动化巡检）归 C 类后续迭代；静态 import 层由 5a 扫描器承担，不在 5b 重复。

## 四、测试结果（Linux 隔离实测）

复现命令（工作目录 `_tmp-ncm2-stage2d/ncm2`）：

```
QT_QPA_PLATFORM=offscreen PYTHONPATH=src:tests python3 -m pytest <targets> -q
```

| 套件 | 范围 | 结果 |
| --- | --- | --- |
| 5b 定向 | `tests/test_g0_d5_10_write_bypass_four_check.py` | **5 passed**, 0 failed（2.21s） |
| 绕过链路相关回归 | d5_10 + entry_point + gateway + permit + d7_e2 上传 + d7_e3 删除 + d5_6 身份复核 + d5_9 拒绝审计（9 文件） | **165 passed**, 0 failed（27.98s） |
| 全量 | `tests/` 全部 | **2536 passed, 17 skipped, 0 failed**（591.46s，195 warnings 为既有 SQLAlchemy 弃用与 zip 重名提示，非失败） |

- 云端上传 / 删除关键旁路用例另点名复跑 5 例，全部通过（Mock 传输，无真实远端调用）。
- 17 skipped 为既有 Windows-only / Linux-only 平台分支，数量恒定，Linux 按设计跳过，不计失败。

## 五、环境区分（不混报）

| 环境 | 本轮结果 | 说明 |
| --- | --- | --- |
| Linux 隔离 | 定向 5 / 相关 165 / 全量 2536·17·0 全绿 | 隔离 SQLite + tmp_path + 内存 Mock；旁路用例使用测试专用上下文夹具，仅用于路径行为验证 |
| Windows 实机 | **未运行，继续挂账** | 无 Windows 机器；Linux offscreen 结果不替代 Windows 实机回归；junction / reparse point 实机覆盖沿用 D-WIN 挂账 |
| 真实后端 | **未连接，无真实远端验收** | 未连 Cloudreve / WebDAV / S3；未使用真实凭据；云端旁路用例为 Mock 传输，无真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理 |

## 六、边界与安全约束（沿用既有，不放宽）

- 未改 `ProtectedOperationEntry` / `ProtectedAdapter` / `PolicyGate` / PathGuard / 审计前置 / 副作用前目标串行锁 + 模式锁 / 单次消费 / 完整性 HMAC / 装配锚点；未放宽 fail-closed；保留 ONCE / max_uses=1、执行前复核与锁定语义。
- 未改授权、许可、执行入口、适配器实现与既有攻击链 / 绕过 / 适配器拒绝用例；未新增第三方库；RAR / 7z / EPUB / MOBI / PDF / AZW 继续 unsupported。
- 缤纷 S3 继续暂停：不上传、不迁移、不拆分、不删除既有对象；小蓝 Cloudreve / WebDAV 维持冻结边界，不擅自启用真实操作。
- 不连正式库、不做正式数据写删迁移；不把本批隔离核验表述为生产验收或真实事故恢复结论。
- 不提前启动 5c / 4b / 4c；不重开 F-5a、F-4a。

## 七、挂账与未完成事项

- **UV-9 待独立复核**：5b（绕过路径）最终销账以 ChatGPT 独立源码复核结论为准；本轮不自行宣布 5b 通过。
- **路径 2b 归档副本取源**：归档写副本闸门随 binding 收口，但只读取源残留归 D5-2 外部依赖，本笔不宣称归档取源收口。
- **D-WIN 1C-R1**：Windows junction / reparse point 实机验证继续挂账，Linux 结果不替代。
- **UV-10 / 挂账①**：生产可信链端到端未解除；生产写操作继续 fail-closed。
- 其余挂账（UV-1/2/3/4/5/6/7/8、OI-4/5/6b、跨进程线性化、真实损坏恢复、程序版本标记与回滚）沿用 F-4a R7 矩阵，不在 5b 内解除或扩大。

## 八、证据索引

- 绕过四查定向测试：`tests/test_g0_d5_10_write_bypass_four_check.py`（路径 1 L153；路径 2 L183；路径 5 L221 / L240；伪造绑定 L271）。
- 入口 / 网关 / 许可拒绝：`tests/test_entry_point.py`（未装配直构造 L265、L274；绕过入口直调 L285；伪造凭证 L294；自构适配器 L307、L321、L345）；`tests/test_gateway.py`（L67、L76、L85）；`tests/test_permit.py`。
- 云端旁路：`tests/test_d7_e2_upload_service.py::test_execute_without_grant_blocked`（L602）；`tests/test_d7_e3_delete_service.py`（L236、L299、L392、L420）。
- 适配器闸门：`src/ncm2/security/entry_point.py`（装配 L110–119；分发 L1187–1220）；`src/ncm2/core/metadata_gateway.py`（`_require_assembled` L215；`_require_ticket` L219）；`src/ncm2/core/local_gateway.py`（L175、L185、L210、L216）；`src/ncm2/core/archive_storage.py`（L91）。
- 上游台账：`stage2d-impl_G0-隔离收口_现状核查与缺口核定.md` §1.5；`stage2d-impl_NCM2-F-5a_依赖边界静态检查_验收对照.md`（三类分工）。
