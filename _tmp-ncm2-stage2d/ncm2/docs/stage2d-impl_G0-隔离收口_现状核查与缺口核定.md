# G0 隔离收口 · 现状核查与缺口核定台账（基线 85042b7）

> 本笔为 G0 门禁第一笔：**只读核查 + 缺口核定**，未修改 `src/ncm2/` 业务源码、未修改 `tests/` 既有断言。
> 基线 HEAD `85042b70f81326a5c82c6da990e2e6bf3291c47b`；全量回归基线 1141 passed / 0 failed（182.79s，日志 `dev/logs/g0_baseline_full.log`，exitcode 0）。
> 核查依据：`src/ncm2/` 真实源码与既有 `tests/` 断言；不凭台账描述反推。历史挂账 UV-10、UV-7、C1–C4、D5 十项本轮不销账。

## 0. 范围与禁令复述

- G0 范围（主清单 §3.1 / §5 门禁 1）：2.1 可信提供者接口与负向用例；2.4 D5-2 / D5-6 / D5-9 / D5-10（=UV-9 关键旁路）；UV-6 已实现项 #1–4 复核；UV-9 关键旁路探测。
- 本轮不做：连接小蓝云盘 / 缤纷云 / 小蓝 S4；使用真实云端凭据；操作正式书库；正式资料上传/删除/覆盖/迁移；开放生产云端写路径；解除 fail-closed；新增 D8；启动部署；Windows G1 / 云端 G3 / 正式书库 G2 实测。
- 既有测试断言全部保留，不删、不放宽、不改写；新增测试必须经真实服务入口 / 调度器 / 执行层，不得只测 PolicyGate 孤立组件。

## 1. 逐项核定（源码事实 → 已完成证据 → 缺口 → 分类 → 最小修复 → 验收）

### 1.1 UV-10 / 挂账①（可信上下文提供者 + 受保护写入口）— 保留阻断（A，外部依赖未就位）

- **原始挂账编号 / 来源**：挂账①；台账 §30.5.2 #1、§30.5.3 OI-7、§30.5.4 UV-10；主清单 §2.1。
- **当前源码位置 / 真实调用入口**：
  - `security/context_provider.py`：`ContextProvider` Protocol、`ContextSnapshot`、`LocalModeProvider`（隔离内存实现，RLock + mode_version）；`normalize_mode` 仅接受 `office/home`，其余返回 `None` 保守拒绝。
  - `security/mode_state_store.py::ModeStateStore`：生产权威本地后端，读写 SQLite `mode_state` 单行（key=`current`）；无记录→`None`；读取异常 / 字段损坏 / 等级非法 / 代际非法抛 `SecurityContextUnavailableError`。
  - `security/mode_registry.py::ModeRegistry.from_store`：缺失→`available=False`；损坏 / 不可读向上抛，装配 fail-closed。
  - `context.py`：`attach_mode_registry` 生产须传 database 否则拒；`attach_protected_entry` 缺 grant_service / registry / audit 任一→装配期 RuntimeError；`attach_policy_gate` 缺 registry 拒。
  - `security/policy_gate.py::PolicyGate.decide`：模式 / 等级只取自注入 Provider，不接受调用方覆盖；Provider 缺 / 异常 / 不可用保守拒；等级空 / 未知 / 非法拒；ro 仅只读。
  - `security/entry_point.py::ProtectedOperationEntry.execute`：首次只读核验 + 锁内二次核验（`_reverify_consume_grant`）已落地（OI-7 执行层重验部分）。
- **已完成证据**：生产装配前置检查（授权 / 注册表 / 审计任一缺失装配期拒绝）；闸门 Provider 缺失 / 异常保守拒；D 批次生产形态 18 例 + 真实 `Ncm2Application` 启动装配链 Linux offscreen 取证（`test_d7_batch_d_production_gate.py` 等）。
- **尚未完成的缺口**：
  1. 可信上下文的**生产权威来源真实性**未验收：当前权威状态落在本地 SQLite `mode_state` 单行；真实 HOME/OFFICE 模式来源（设备 / 系统 / 受控标识）到注册表的端到端可信链未接线、未验收。
  2. 受保护写入口在生产形态的开放路径尚未完成可信来源核验闭环。
  3. 跨端 / 多端模式状态同步未做（与 UV-7 耦合，见 2.2）。
- **是否阻止正式启用**：**是（A 阻断）**。未接通可信来源前，生产写路径继续 fail-closed。
- **最小修复方案**：定义生产权威上下文提供者（真实模式来源接口 + 校验规则），替换 / 包装 `LocalModeProvider`，经 `ModeStateStore` 同等 fail-closed 校验接入注册表；补齐执行层授权重验接线；明确 `isolated_test=True` 不得成为生产回退路径。
- **验收测试与通过标准**：生产装配在来源缺失 / 损坏 / 伪造时装配期或首次决策即拒，零副作用落库；来源切换后执行前重验生效、旧授权失效；新增来源缺失 / 等级非法 / 模式不可识别 / 代际错配负向用例全绿。Linux 隔离负向注入可做；端到端真实性需生产 / 准生产环境（B）。
- **环境依赖**：需真实来源环境配合；负向注入可 Linux 隔离。
- **风险及回滚**：误把隔离内存来源当生产可信来源。回滚：保留 `isolated_test` 显式豁免路径；可信提供者未就绪时装配直接失败关闭，不进入可写状态。
- **依赖关系**：A 门禁根节点；被 2.4（D5-2 / D5-9 / D5-10）、2.7、2.8、2.6a 依赖；与 UV-4 并列前置，不互相前置。
- **本笔结论**：**不虚构实现、不用 LocalModeProvider / 内存形态 / 本地 SQLite 冒充真实来源验收**；保留阻断并标注外部依赖。

### 1.2 D5-2 归档取源统一入口 + 凭证核验 — A（隔离收口待下一笔）

- **原始挂账编号 / 来源**：台账 §30.5.2 #2；主清单 §2.4 D5-2。
- **当前源码位置 / 真实调用入口**：`library/archive_service.py`
  - `archive(book_id, source_path, *, task_id, expected_sha256, binding)`（行 201）。
  - 只读取源（行 286–293）：先 `self._entry.issue_permit(READ_ONLY_QUERY, ...)` **业务层直签**，再 `entry.execute(READ_ONLY_QUERY)` 取字节。
  - 写副本（行 304）`_compatible_permit`：binding 非空→`None` 交入口内部签发；仅 `_isolated_test` 才 `issue_permit`；写副本 `entry.execute(WRITE, create_only=True)`。
  - `entry_point.py`：`issue_permit`（行 123）注释明确仅显式隔离测试形态；生产业务层不得直签；只读路径不占持久 grant、不登记审计意图（行 805），但仍要求 permit 存在并经 `_issuer.verify` / `_context.covers` / `permit.check`。
- **已完成证据**：归档取源字节只读性质可确认；隔离归档链有 C-1/C-2 用例（`test_archive_service.py`、`test_archive_task.py`、`test_archive_probe_c2r1.py`）；写副本生产形态已按 binding 收口（无 binding 留空，入口 fail-closed）。
- **尚未完成的缺口（源码核查 + 试改后判定）**：
  1. 只读取源在生产形态仍由业务层 `issue_permit` 直签，未纳入统一凭证核验；与写副本 `_compatible_permit` 的形态判断口径不一致。
  2. 既有归档 / 授权链测试全部 `isolated_test=True` 或既有持久化兼容链路；**缺生产形态（`isolated_test=False` + grant_service/audit）归档取源 / 写入的 fail-closed 负向用例**；缺"未授权取源零归档读取 + PERMISSION_DENIED 审计落库"断言。
  3. **架构卡点（试改确认）**：曾尝试把只读取源按形态收口，发现入口只读路径（`READ_ONLY_QUERY`）非 `side_effect`，不走 persisted 内部签发分支；生产形态下业务层不直签后，`entry.execute` 缺少入口内部只读许可签发，会被"未持有许可"拒绝。该卡点与 UV-10 可信链相邻，本轮不在隔离内硬补，避免半成品破坏既有持久化兼容链路（`test_archive_full_chain_success` 已验证回退后恢复绿）。
- **是否阻止正式启用**：**是（A，安全收口）**；生产形态只读许可签发路径待可信链接线后收口。
- **最小修复方案**：在可信上下文（2.1）接线后，为入口补"生产形态只读查询的内部只读许可签发 / 凭证核验"路径（不占 ONCE 授权）；归档取源与写副本同口径交入口核验；生产形态无绑定即 fail-closed、零读取、落拒绝审计。隔离测试形态保留旧当场凭证链兼容。
- **验收测试与通过标准**：生产形态无 binding 归档取源→拒绝、零归档读取副作用；`PERMISSION_DENIED` 事件落审计；成功路径授权 / 审计 / 回读哈希一致。隔离形态既有断言不回归。
- **环境依赖**：先 Linux 隔离；正式书库接管前复核并入 2.6a。
- **风险及回滚**：越权读取归档。回滚：收口前归档读保持受控入口；生产形态只读链路未就绪前不开放归档取源。
- **依赖关系**：前置 2.1 可信上下文；与 2.4 其余项并列。

### 1.3 D5-6 preview_digest 按本次重建对象重算 — A（隔离收口待下一笔）

- **原始挂账编号 / 来源**：台账 §30.5.2 #6；主清单 §2.4 D5-6。
- **当前源码位置 / 真实调用入口**：
  - `cloud/delete_model.py::compute_preview_digest`（行 168）：`sha256(backend.value ␟ key ␟ identity_fingerprint() ␟ etag)`；`identity_fingerprint()`=`fp|size|version_snapshot`（行 122）。
  - `cloud/delete_service.py`：preview 行 203 基于当时远端快照算 digest 落库；`request_authorization` 行 272 `finalize_preview` 固化；`execute` 行 331 `_recheck_remote` 重读远端 + `_compare_remote` 比对；行 349 `verify` 比对 `record.preview_digest`；行 367 确认凭证带 `row.preview_digest`。
  - `cloud/upload_service.py`：`_recheck_source`（行 467）执行前复读本地源字节重算 sha256 / size；`_resolve_version_id`（行 308）重比对版本身份；verify 带 param/preview digest。
- **已完成证据**：执行前复读源文件 / 远端 head 复核；指纹 / 大小矛盾阻断；身份 / 大小 / 指纹漂移既有负向用例（`test_identity_changed_after_preview_aborts`、`test_size_changed_after_preview_aborts`、`test_object_mismatch_confirm_rejected`、`test_r1_cross_object_authorization_detail_blocked` 等）。
- **尚未完成的缺口（源码核查后判定）**：
  1. `_compare_remote` 只比对 fingerprint 与 size（`delete_service.py` 行 651–660）；不比对 version_snapshot、不比对 etag；而 digest 输入含 version_snapshot 与 etag。
  2. 单对象链路下，本地源 / 远端对象的哈希、大小、版本身份漂移已由执行前复读 + 身份比对阻断；摘要重算的独立增量有限。
  3. **etag 既有定位为辅助描述、不构成身份**（清单与 `delete_model` 口径：ETag 不冒充 SHA-256）。本笔曾尝试在执行前强比对重算 digest，发现会把 etag 正常刷新误判为身份漂移，已回退；不在单对象链路把 etag 纳入执行前强比对。
  4. 多对象 / 重建对象集合的摘要一致性，当前模型未覆盖，归属 D5-3 批量授权模型（C 类）一并设计；真实远端摘要复核并入 2.7-B。
- **是否阻止正式启用**：**是（A，正确性收口，分类沿用主清单；降级与否交独立复核裁定）**。
- **最小修复方案**：delete 侧维持执行前 head 身份比对兜底；待多对象批量模型定型后，按授权对象集合重算摘要并纳入执行前复核；upload 侧 `_recheck_source` 复读本地哈希 / 大小 + `_resolve_version_id` 版本身份重比对，核对其摘要口径与授权 digest 一致。
- **验收测试与通过标准**：对象漂移 / 重建前后摘要不一致用例阻断；零误放行；成功路径摘要一致。隔离 Mock 收口；真实远端复核并入 2.7 云端沙箱（B）。
- **环境依赖**：先 Linux 隔离 Mock；不前置依赖 2.7。
- **风险及回滚**：误认漂移后对象为同一对象。回滚：维持执行前 head 复核兜底阻断。
- **依赖关系**：前置 2.1；真实远端行为复核与 2.7 并列。

### 1.4 D5-9 writer 空变更授权 / 审计语义 — 既有口径已收口，本轮复核 + 审计事件断言核对

- **原始挂账编号 / 来源**：台账 §30.5.2 #9；主清单 §2.4 D5-9。
- **当前源码位置 / 真实调用入口**：`library/writer.py::apply_edit`
  - 空变更（`not normalized`）：生产形态（`_legacy_allowed()` False，即 `entry.legacy_chain_allowed`）要求 binding 非空，否则拒；binding 在则 `entry.verify_grant_only` 只读核验（不占 ONCE 授权），通过返回 `success(payload={"changed": False, "fields": []})`。
  - `_legacy_allowed`（行 230）读 `entry.legacy_chain_allowed`；writer 不凭 `binding is None` 推断形态。
  - `security/result.py`：Outcome 仅 SUCCESS / DENIED / FAILED / UNCERTAIN，无 SKIPPED；`ExecutionResult.ok` = outcome is SUCCESS。
- **已完成证据**：`tests/test_d5_r3_empty_change_production.py` 8 例锁定口径——缺绑定拒；有效绑定空变更 `res.ok` + `changed=False` + 操作记录为空（`_records(...) == []`）+ 授权保持 ISSUED / `uses_remaining=1`；伪造 / 撤销 / 摘要漂移 / 过期拒；隔离兼容保留；批量缺绑定整批拒。
- **尚未完成的缺口**：
  1. 既有断言查的是 writer 操作记录（`list_records`）为空；**审计事件表（AuditService event）是否不落 EXEC_SUCCESS 事件**尚未直接断言，待核对。
  2. 语义边界：空变更不占授权、不留伪成功——已由既有 R3 覆盖；Outcome 分类不改（避免破坏既有锁定断言）。
- **是否阻止正式启用**：**是（A，语义收口）**；首版前明确空变更不占授权 / 不留伪成功。
- **最小修复方案**：核对审计事件落库口径；若空变更确无审计事件，补一条"空变更不落 EXEC_SUCCESS 审计事件"断言；不改 Outcome 分类、不补占授权。
- **验收测试与通过标准**：空变更不产生 EXEC_SUCCESS、不占一次性授权；操作记录与审计事件均无伪成功。
- **环境依赖**：隔离即可。
- **风险及回滚**：伪成功审计。回滚：空变更早退且不落成功。
- **依赖关系**：前置 2.1。

### 1.5 D5-10 / UV-9 关键旁路：全部写路径统一入口 — A（旁路枚举成文 + 生产形态负向补测）

- **原始挂账编号 / 来源**：台账 §30.5.2 #10；主清单 §2.4 D5-10、§2.9.2 UV-9 拆分。
- **写路径枚举（源码核实）**：

| # | 写路径 | 源码位置 | 生产形态闸门 / 现状 | 分类 |
|---|---|---|---|---|
| 1 | 元数据写回（单条 / 批量） | `library/writer.py` → entry `METADATA_WRITE` | 持久化绑定 + 入口核验；批量经 `batch_ctx`；缺绑定生产形态拒 | 已收口（R2/R3） |
| 2 | 归档副本写入 | `library/archive_service.py` → entry `WRITE` | binding 内部签发；无 binding fail-closed；只读取源残留见 D5-2 | 写路径已收口，取源待 D5-2 |
| 3 | 云端上传 | `cloud/upload_service.py` → grant / entry | 持久化授权 + 复读本地身份复核 | 已收口 |
| 4 | 云端删除 | `cloud/delete_service.py` → grant / confirm / entry | 持久化授权 + 一次性确认凭证 + 执行前复核 | 已收口（摘要层见 D5-6） |
| 5 | 元数据适配器 | `core/metadata_gateway.py` | 锚点 `_require_assembled` + `_require_ticket`（签名 / operation / target 校验 + consume）双兜底；字段白名单；仅由 entry `METADATA_WRITE` 分发 | 已收口 |
| 6 | 本地入库写库 | `library/ingest/handler.py::build_import_handler` | 生产形态 `grant_tasks` 非 None 即 `raise GrantTaskError` fail-closed；`grant_tasks=None` 仅隔离夹具 | 已阻断（生产形态） |
| 7 | 清洗写回 | `library/clean_service.py` | 隔离 Adapter 注入；adapter 未装配 fail-closed；身份核验 `verify_consistency` + 回读指纹 / 大小比对 | 服务内闸门（E4 A06） |
| 8 | 人工复核工作流 | `library/review_service.py` | 候选登记 / 逐项勾选 / 结论人工显式提交；前后快照脱敏；服务内状态机 | 服务内状态机（E4 A07） |
| 9 | 版本记录 | `library/ingest/versioning.py` | 接收上游 session；随入库 / 清洗编排内部调用 | 随上游 |
| 10 | 种子数据 | `library/seed.py` | 开发 / 隔离夹具；非生产写路径 | 非生产 |
| — | 安全域自身写 | grant_service / confirm_service / audit_service / vault / mode_state_store | 可信域自身记录，非业务旁路 | 域内 |
| — | 任务仓储 | `tasks/repository.py` | 任务记录 / 事件 / 结果 / 日志 | 域内 |

- **已完成证据**：主入口受保护；隔离形态回退直提交路径已标注；入库生产形态 fail-closed；元数据适配器锚点 + ticket 双兜底。
- **尚未完成的缺口**：
  1. 受保护写副作用路径（1–5）的生产形态旁路负向用例需逐项核对：未授权直提交零副作用、fail-closed、落 PERMISSION_DENIED 审计。
  2. 清洗（7）/ 复核（8）属工作流记录，其闸门在服务内 / 编排层；需在台账中与"受保护写副作用"区分，避免把工作流记录误判为受保护文件 / 元数据写旁路。
  3. UV-9 非阻断静态检查（import 扫描 / 绕过路径自动化巡检）属 C 类，后续迭代。
- **是否阻止正式启用**：**是（A，绕过路径收口）**；UV-9 非阻断静态检查为 C。
- **最小修复方案**：枚举表落定；对受保护写副作用逐条补 / 核生产形态负向用例（未授权直提交：DB 状态 / 授权状态 / 目标数据 / 审计记录四查）；工作流记录路径单独标注闸门层级。
- **验收测试与通过标准**：旁路探测用例全部 fail-closed；未授权直提交零副作用落库、审计失败。隔离即可，正式书库前复核。
- **环境依赖**：隔离 + 书库前复核。
- **风险及回滚**：越权写库。回滚：旁路入口关闭。
- **依赖关系**：前置 2.1。

### 1.6 UV-6 已实现入口 #1–4 安全边界回归 — C（本轮回归，不引入自动重试 / 续跑）

- **原始挂账编号 / 来源**：台账 §30.5.4 UV-6；主清单 §2.9.1。
- **逐项现状**：

| # | 后台入口 | 源码位置 | 既有测试 | 属性 | 首版口径 |
|---|---|---|---|---|---|
| 1 | 启动任务恢复 `reconcile_on_start`（PENDING/QUEUED 重入队） | `tasks/recovery.py` | `test_recovery.py`、`test_task_recovery_runtime.py` | 状态归位，不产生新业务副作用；不绕过许可 | 随 2.1 可信链隔离验证后可用 |
| 2 | 中断 / 失败意图重检 `RecoveryRecheckService`（uncertain 不自动重跑） | `tasks/recovery_recheck.py` | recovery recheck 相关用例 | 安全相关：无法确认即 uncertain，不重放副作用 | 同 1 |
| 3 | 手动取消 `request_cancel` | `tasks/scheduler.py` | `test_scheduler.py` | 中止进行中任务；留审计 | 随既有链可用 |
| 4 | 显式核验后手动重跑 `requeue_for_review` | `tasks/recovery.py` | recovery / 调度链用例 | 涉授权 / 审计 / 副作用重排；须人工确认无不可逆副作用后重排 | 仅核验界面人工触发，不自动重跑 |
| 5 | 失败自动重试 | 未实现 | 无 | 涉副作用重复 / 授权复用 | **首版暂不开放**，列入禁止清单 |
| 6 | 中断任务自动续跑 | 未实现自动续跑；INTERRUPTED 待核验 | 无 | 涉副作用 | **首版暂不开放**，列入禁止清单 |
| 7 | 定时 / 周期检查调度 | 未实现（仅进程内内存轮询，无周期 / cron） | 无 | 后台自动触发；涉授权时效 | **首版暂不开放** |
| 8 | 监控目录自动发现入库 | 未实现（无目录监听 / 自动发现） | 无 | 自动入库副作用；涉去重 / 解压安全 | **首版暂不开放**，首版仅手动入库 |
| 9 | 拆分子任务 | 未实现 | 无 | 任务自动拆分；涉粒度与权限继承 | **首版暂不开放** |

- **已完成证据**：#1–4 代码路径与既有隔离用例存在；#5–9 无实现代码。本笔定向回归 29 passed（`test_recovery` / `test_task_recovery_runtime` / `test_scheduler` / `test_grant_startup_resilience` / `test_zzz_grant_startup_wiring`）；源码排查无 `retry/auto_retry`、自动续跑、目录监听、子任务拆分路径；`poll_interval` 为进程内内存轮询间隔，非定时 cron；`requeue_and_schedule` 属人工核验后重跑（#4）；`mode_switch` 明确不自动续跑已失效部分。
- **本轮缺口 / 边界**：回归确认 #1–4 未引入失败自动重试、中断自动续跑或其他自动副作用重放；#5–9 保持未实现、不开放。
- **分类**：#1–4 为 C（受控能力已实现，对真实数据开放随 A 门禁）；#5–9 为 C（首版暂不开放）。
- **验收**：#1–4 回归既有用例绿；代码中无自动重试 / 自动续跑触发路径。
- **环境依赖**：隔离；真实数据开放随 2.1。

## 2. 四态归类对照（与主清单 §3 一致，不复合主态）

| 编号 | 主态 | 首版受限条件 / 暂不开放范围 |
|---|---|---|
| UV-10 / 挂账① | **A 阻断** | 真实权威来源未就位；生产写路径 fail-closed；不得以隔离来源冒充 |
| D5-2 | **A** | 生产形态归档取源 / 写入未授权阻断、零读取、审计失败 |
| D5-6 | **A** | 摘要漂移 / 重建前后不一致阻断；零误放行 |
| D5-9 | **A** | 空变更不占授权、不落 EXEC_SUCCESS 伪成功 |
| D5-10（=UV-9 关键旁路） | **A** | 受保护写旁路直提交 fail-closed、零副作用 |
| UV-9 非阻断静态检查 | **C** | import 扫描 / CI 巡检后续补 |
| UV-6 #1–4 | **C** | 受控能力已实现；真实数据开放随 A 门禁 |
| UV-6 #5–9 | **C（首版暂不开放）** | 自动重试 / 自动续跑 / 定时调度 / 目录监听入库 / 子任务拆分 |
| D5-3 | **C** | 维持 `max_uses=1` 单对象；多对象模型后续设计 |
| D5-5 / 2.2（UV-7、OI-4、OI-9） | **D** | 首版限定单实例；禁止多进程 / 多端同时写同一库、禁止跨进程复用悬挂授权；跨端写入 fail-closed；进程内测试不代表跨进程安全 |
| D5-7 | **D** | 后台任务与 UI 主线程隔离现行边界下运行；Windows 实测无阻断崩溃；根因专项后续 |
| 2.5（OI-11） | **D** | 程序包 / 迁移回滚机制不存在；隔离开发测试档不阻断；受控试运行 / 可分发 / 可生产三档为硬阻断前置；G2 只做设计与边界确认 |

## 3. 无环依赖（沿用主清单 §4，G0 内部不引入新环）

```
2.1 可信上下文（A 根节点，本笔保留阻断）
  ├─→ 2.4 A 收口：D5-2 / D5-6 / D5-9 / D5-10(UV-9 关键旁路)
  ├─→ 2.7-A 云端传输接线 ──→ 2.7-B 云端沙箱实测（B）
  ├─→ 2.8-A 例外入口收口 ──→ 2.8-B 桌面实测（B）
  └─→ 2.6a-A 本地接管规程收口
2.2 并发线性化（D，单实例受限边界）约束 2.7 / 2.8
2.3 Windows 实测（B）
2.5 程序包 / 迁移回滚（D；G2 仅设计与边界确认）
2.6a-A ──→ 2.6a-B 正式快照本地实测（B，不依赖云端）
2.6a-B ──┐
         ├─→ 2.6b 三方对账（B，后置汇合点）
2.7-B ───┘
2.7-B ──→ 2.8-B 云端例外动作开放；2.6b ──→ G4 正式启用评审
```

**G0 内部依赖**：D5-2 / D5-6 / D5-9 / D5-10 均以 2.1 可信上下文为前置；D5-6 真实远端复核与 2.7 并列、不前置依赖；D5-10 工作流记录路径与受保护写副作用分层，不形成反向依赖。

## 4. 首版允许运行边界与禁止开放能力清单

### 4.1 首版允许（受限边界内）
- 单实例、单进程内运行；本地隔离库；交互式单条 / 经入口的受控操作。
- UV-6 #1–4：启动恢复、不确定不重检重跑、手动取消、核验后人工手动重跑。
- 既有隔离 Mock 链路（上传 / 删除 / Vault / 备份恢复演练）仅在隔离环境复演，不触达真实远端。

### 4.2 明确禁止开放（首版）
- 生产云端写路径（上传 / 删除 / 覆盖 / 迁移 / 补缺）在 2.7-B 沙箱取证前保持 fail-closed。
- 多进程 / 多端并发写同一库；跨进程复用悬挂 `issued` 授权；跨端共用授权状态。
- 失败自动重试、中断自动续跑、定时周期调度、监控目录自动入库、子任务自动拆分。
- 无持久化授权绑定的任何受保护写副作用；业务层直签许可 / 直读归档源字节（生产形态）。
- 把 Linux 隔离 Mock 结果代替 Windows 实测、真实云端沙箱、正式书库对账。
- 程序包升级 / 回滚、版本化迁移回滚在机制不存在前对外承诺产品级发布回滚能力。

## 5. 保留阻断项与外部依赖（本笔不销账）

| 项 | 阻断原因 | 所需外部依赖 |
|---|---|---|
| UV-10 / 挂账① | 真实 HOME/OFFICE 权威模式来源未接线；本地 SQLite 单行不足以证明来源不可伪造 | 真实设备 / 系统 / 受控标识提供者 + 校验规则；准生产环境端到端实测 |
| UV-7 / D5-5 / OI-4 / OI-9 | 跨进程 / 跨机器并发线性化、悬挂授权跨进程回收、跨进程密钥边界未实现 | 多进程 / 多实例环境；跨进程授权状态可见性 + 超时 / 代际失效回收专项 |
| C1–C4 | Windows 平台限制与未实测分组（沿用台账，本轮不复核） | Windows 实测环境（G1） |
| 2.5 程序文件回滚 | 无可验证发布包 / 版本目录 / 原子切换 / 迁移回滚脚本 | 产品分发阶段专项设计 + 干净安装实测 + 回滚演练 |
| UV-2/3/4 | 真实云端 / Vault 演练未做 | 真实云端沙箱 + 受控测试凭据（G3） |

## 6. 本笔变更确认与下一笔计划

- **本笔变更**：仅新增 / 修订本台账文档；`src/ncm2/` 无改动。D5-6 服务层曾试做执行前摘要强比对（etag 非身份、会误判漂移）已回退；D5-2 归档只读取源曾试做形态收口，发现生产形态缺少入口内部只读许可签发的架构卡点（与 UV-10 相邻），已回退，`git diff` 源码为空；`tests/` 既有断言无改动；未连接任何真实云盘 / 正式书库；未使用真实凭据；未解除 fail-closed。
- **基线回归**：1141 passed / 0 failed（`dev/logs/g0_baseline_full.log`，首跑 182.79s；回退后复跑 176.63s，同为 1141 passed / 0 failed）；归档 / writer / 授权链定向复跑绿（`test_archive_full_chain_success` 回退后恢复）；UV-6 #1–4 定向 29 passed。

### 6.1 提交链与 Raw 核验（连续父子，未改写历史）

| 笔 | 类型 | 完整 SHA | 父 SHA | numstat | Raw 核验 |
|---|---|---|---|---|---|
| 1 | G0 现状核查台账（仅文档） | `1fa86867b7daf0dd81adf8e58f87eb39af05af75` | `85042b70f81326a5c82c6da990e2e6bf3291c47b` | 1 文件，+220 / −0 | 见笔 1 Raw（初版 24603 字节） |
| 2 | 台账校准 + UV-6 取证（仅文档） | `ae4e921c2ab6b34f01276dbd560c6866a9692ee3` | `1fa86867b7daf0dd81adf8e58f87eb39af05af75` | 1 文件，+21 / −18 | 远端 Raw 26708 字节，sha256 与本地 `c73fe10e2f37974560d9d74747e0e9d0020533f093c6d09e3c92a5fdd23cbbc2` 双匹配 |
| 3 | 台账回填提交链与 Raw 核验（仅文档） | `c184bf7dd99d4c3fa48086ac15653b26f8ed3329` | `ae4e921c2ab6b34f01276dbd560c6866a9692ee3` | 1 文件，+12 / −1 | 远端 Raw 27800 字节，sha256 与本地 `e8b004b4671d9861f64d8d1996e6865eb91e031d8a083f45cda93becb242ca4a` 双匹配 |

- 当前 HEAD Raw（笔 3，c184bf7）：
  `https://raw.githubusercontent.com/loriYu/AO3Reader/c184bf7dd99d4c3fa48086ac15653b26f8ed3329/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md`
- 本两笔相对基线 `85042b7`：`src/ncm2/` 无改动、`tests/` 无改动；仅上述台账文档变更。
- **下一笔候选（待本笔复核后推进，隔离内；受 2.1 可信链前置约束）**：
  1. D5-2：待入口补生产形态只读查询的内部许可签发 / 凭证核验路径后，归档取源纳入统一入口；配套生产形态 fail-closed 负向用例（取源零读取 + PERMISSION_DENIED 审计失败落库）。
  2. D5-9：空变更不落审计事件断言核对（不改 Outcome、不补占授权）。
  3. D5-10：受保护写旁路生产形态负向用例四查（DB 状态 / 授权状态 / 目标数据 / 审计记录）；清洗 / 复核工作流记录路径单独标注闸门层级。
  4. UV-6 #1–4 定向回归；全量回归取证。
  5. D5-6：维持单对象身份比对兜底；多对象集合摘要一致性随 D5-3 批量模型设计。
- **状态**：停在待 ChatGPT 独立复核；本笔不宣布 G0 通过、不宣布生产启用准备通过、不启动真实云端或正式书库操作。
