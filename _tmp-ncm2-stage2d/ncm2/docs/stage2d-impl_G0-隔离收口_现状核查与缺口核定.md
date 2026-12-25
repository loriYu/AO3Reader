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

#### 1.1.1 第四轮核定（基线 `b8759c2`，只读核查，未改源码 / 测试）

**A. 四类来源分类（源码事实，后三者不得冒充第一类）**

| 类别 | 实例 | 源码位置 | 可否作生产权威 |
|---|---|---|---|
| ① 真实生产权威来源 | **不存在**：全 `src/ncm2/` 无系统配置 / 受控设备状态 / 外部可信服务 / 签名身份作为模式根 | — | — |
| ② 本地持久化单行状态（被当"本地权威"，但与业务库同库可被改写） | `ModeStateStore` 读写 SQLite `mode_state` 单行（key=`current`：mode / authorization / mode_version / updated_at） | `security/mode_state_store.py`；`library/orm.py::ModeStateRow`（行 502） | **否**：非独立可信根，写该库的主体即可改写 |
| ③ 隔离测试提供者（内存 / 回调） | `LocalModeProvider`（RLock + mode_version 内存）；`ModeRegistry` 无后端构造形态；`SecurityContext` provider 回调 / 二元组 | `security/context_provider.py:95`；`security/mode_registry.py:64`；`security/sec_context.py:57` | **否**：显式 `isolated_test` 豁免，不得成生产回退 |
| ④ UI / 用户选择通道 | `ModeSwitchService.switch_to` → `registry.switch_to` → `store.persist` 先落盘后更新内存；当前 `main_window` 未接切换按钮（无 `switch_to` 业务调用点） | `tasks/mode_switch.py:274`；`security/mode_registry.py:139`；`context.py:165` | **否**：用户选择不等于客观权威事实 |

**B. 当前生产装配链（真实调用入口，自底向上）**

`ui/app.py::Ncm2Application.__init__`（行 48–69）
→ `attach_database` → `attach_grant_service` → `attach_mode_registry(database=db)`（`context.py:140`，`isolated_test` 默认 `False`）
→ `ModeStateStore(database)` → `ModeRegistry.from_store(store)`（`mode_registry.py:84`）
→ `attach_audit_service` → `attach_confirm_service` → `attach_policy_gate`（`PolicyGate(provider=registry)`，`context.py:196`）
→ `attach_protected_entry`（`context.py:63`）：`SecurityContext(mode="local", authorization="rw", registry=registry)`，entry / 签发器 / 闸门 / 任务授权共享同一 registry 实例。

快照读取点：`SecurityContext.current()/snapshot()`（`sec_context.py:91/131`）、`PolicyGate.decide`（`policy_gate.py:123`）、`GrantedTaskService._trusted_mode/_issued_mode_version`（`grant_task_service.py:70/97`）。

**C. 谁产生、谁有权改变、有无独立可信根**

- 产生：启动时 `ModeStateStore.load()` 从单行表恢复；无记录 → `None` → `available=False`；损坏 / 不可读 / 等级非法 / 代际非法抛 `SecurityContextUnavailableError`，装配 fail-closed。
- 改变：`registry.switch_to` 先 `store.persist` 落盘成功再提交内存；当前生产 UI 未暴露切换入口，通道代码在位但无业务调用。
- 独立可信根：**无**。`mode_state` 与应用业务库同库同进程，无系统配置、受控设备标识、OS 密钥库、外部可信服务或签名 / 硬件身份参与；全仓唯一环境变量 `NCM2_DATA_DIR`（`config.py:38`）只决定隔离数据目录，不参与模式判定；`Vault` 仅存云端凭据条目，不承载模式权威（`security/vault.py` 头部边界）。

**D. 失败场景 fail-closed 现状（已落地）与残留弱点**

- 已落地：来源缺失（无记录）→ 不可用态；损坏 / 不可读 / 等级非法 / 代际非法 → 装配抛错；提供者异常 → 收敛不可用；模式不可归一 HOME/OFFICE → `_mode_recognized` 拒；快照不可用 / 模式不可识别 → 入口与闸门拒绝。
- **残留弱点（UV-10 未收口根因）**：上述 fail-closed 只保护"读到的那一行状态"，无法防御"状态行被独立篡改"——状态行无外部完整性锚定（无签名、无独立存储、无远程核对）。读取 fail-closed ≠ 来源可信。

**E. 缺失的外部组件 / 接口 / 部署条件（如实列明，未编造替代）**

1. 独立于应用业务库的权威状态承载：系统级配置 / 受控设备绑定状态 / 独立安全存储（OS keychain、系统密钥库、受保护配置文件）或受控外部服务；当前代码无此类接口。
2. 模式 → 客观身份的可核验判据：HOME/OFFICE 由什么客观事实判定（设备归属、受控身份、网络 / 位置边界），需外部定义；当前仅有字符串枚举，无客观判据。
3. 状态完整性锚定：权威记录需防篡改（签名 / 独立哈希 / 远程核对），否则读取层 fail-closed 不等于来源不可伪造。
4. 部署条件：准生产 / 生产环境提供上述来源与校验通道；隔离环境只能做负向注入，不能验收真实性。

**F. 条件性最小接线设计（来源就位后实施，本轮不落地）**

- 新增真实来源 `ContextProvider` 实现，沿用 `snapshot() -> ContextSnapshot(mode, authorization, available, raw_mode, mode_version)` 契约；提供者内部做可达性、完整性 / 签名、新鲜度 / 代际核对，任一失败 → `available=False` 或抛 `SecurityContextUnavailableError`，由既有 registry / entry 闸门 fail-closed。
- 装配：`attach_mode_registry` 生产形态改注入真实提供者；`ModeStateStore` 至多降级为只读本地缓存层（真实来源为权威，缓存不得覆盖权威）。
- 隔离形态 `LocalModeProvider` / 无后端注册表 / 二元组上下文保持显式 `isolated_test` 豁免，不得成为生产回退。
- 验收：来源缺失 / 损坏 / 伪造 / 过期 / 冲突负向用例；切换后执行前重验、旧授权失效；端到端真实性在准生产环境复核。

**第四轮结论**：未找到真实可部署、可验证的权威来源；UV-10 继续 **A 阻断**，生产写路径保持 fail-closed，不用测试提供者宣称完成。

#### 1.1.2 第五轮：外部可信来源接入规格（基线 `2c6953e`，仅文档规格，不实施接线）

- 交付规格文档：`docs/stage2d-impl_G0_UV-10_外部可信来源接入规格.md`。
- 规格覆盖：权威来源要求 R1–R7（独立于业务库 / 可证明来源 / 认证与完整性 / 可识别过期·撤销·冲突·篡改 / 不可用即拒绝 / 不可被调用方覆盖 / 可审计）；HOME/OFFICE 客观身份判据（设备·用户·环境合取，禁入 UI 选择 / DB 字段 / 普通配置文件）；生产提供者接口目标契约（证明要素·有效期·代际·撤销·冲突）；接线位置（`attach_mode_registry` → `ModeRegistry` → `SecurityContext` / `PolicyGate` / entry / 任务授权）；启动·执行前·切换后·恢复前四重验时点；七类失效 / 攻击场景拒绝与审计矩阵；验收标准与等待外部组件清单。
- 状态：当前无可用外部权威来源，标记**等待外部组件或部署条件**；未编写模拟实现，未解除生产 fail-closed。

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

#### 1.2.1 第四轮依赖核定（基线 `b8759c2`，只读核查，未改源码 / 测试）

**A. 归档 / 只读读取入口盘点（源码事实）**

| 入口 | 文件 : 行 | 读取方式 | 受保护入口现状 |
|---|---|---|---|
| 归档源字节取源 | `library/archive_service.py:286–293` | `entry.issue_permit(READ_ONLY_QUERY)` → `entry.execute` → `gateway.read_bytes` | 当场签发链（**生产形态问题点**：业务层直签） |
| 归档副本回读校验 | `core/archive_storage.py:81` `read_back`；`archive_service._probe_copy` | PathGuard + HashService 流式哈希，不落地字节 | 只读观测，无写副作用 |
| 归档只读核验 | `library/archive_probe.py` | 库记录 + 当前文件哈希，不回写状态 | 只读观测 |
| 清洗 reader | `library/clean_service.py:116/496` | reader 注入，当前 `None` | 未装配 fail-closed |
| 上传 reader | `cloud/upload_service.py:55/179/475` | reader 注入，当前 `None` | 未装配 |
| 入库读取 | `library/ingest/service.py:249` | handler 挂账①阻断 | 阻断（`ingest/handler.py:38` 抛 `GrantTaskError`） |

**B. `issue_permit` 调用方盘点**

- `archive_service.py:111`（`_compatible_permit` 旧链，仅 `isolated_test`）、`:286`（归档源字节只读直签）。
- `writer.py:259`（`_compatible_permit`，仅 `isolated_test`）。
- `entry_point.py:154` `_issue_internal_permit`：持久化核验通过后由入口内部签发（写链）。
- `entry_point.py:123` `issue_permit` 公开方法：注释明确**仅限显式隔离测试形态**，生产业务层不得直签。

**C. 生产形态为何不能内部签发只读凭证（卡点核定，源码定位）**

1. `execute` 中 `persisted = grant_service is not None and side_effect and binding is not None`（`entry_point.py:327`）。`READ_ONLY_QUERY` 不在 `_SIDE_EFFECT_KINDS`（`action_mapping.py:40`），`side_effect=False` → 不走 persisted 内部签发分支；`_issue_internal_permit` 仅在 persisted 分支（`entry_point.py:387`）调用。
2. 写链内部签发依赖持久化绑定：binding / grant_id / 对象集合 / 参数摘要 / 预览摘要，经 `GrantService.verify` 核验后由入口内部签发；只读不产生持久化授权记录（不占 ONCE），无现成绑定可重建。
3. 只读凭证的 mode / authorization 必须取自当前可信上下文快照（`issuer.py:65` 调 `SecurityContext.current()`）；该快照根即 UV-10，未就位。权威来源真实可信前，只读凭证无法满足"绑定当前可信上下文、可核验、可拒绝、可审计"的生产要求。
4. 现状两端均不能闭合：生产形态若不直签 `issue_permit`，只读 `execute` 在"未持有许可"分支拒绝（`entry_point.py:392–396`）；若直签则违反"业务层不得经 `issue_permit` 直签"口径。该卡点与 UV-10 相邻，本轮不隔离硬补。

**D. UV-10 接通后只读许可的目标绑定设计（待实施，本轮不落地）**

- 新增入口内部只读凭证签发路径：不占 ONCE、不落持久化授权记录；要素绑定 operation / object(subject·book_id) / target / scope / 当前可信 mode / authorization / object_hash / task_id；模式与等级只取当前 registry 快照，调用方不可覆盖。
- 执行前重验：当前快照与凭证快照逐项一致（模式 / 等级 / 对象 / 目标 / 哈希）；上下文不可用、模式不可识别、对象漂移即 fail-closed。
- 审计：只读拒绝落 `PERMISSION_DENIED`（operation / target / reason）；只读成功不占 ONCE、不伪造 `EXEC_SUCCESS`；只读意图登记沿用既有口径（`READ_ONLY_QUERY` 不 `begin_intent`，`entry_point.py:815`）。
- 归档取源与写副本同口径经 `ProtectedOperationEntry` 核验；无可信绑定即零读取、拒绝审计。不得业务层直签、不得走旧兼容链、不得绕过 entry。

**E. 测试现状佐证（源码事实）**

- 既有归档链测试（`test_archive_service.py:55–60`）：`SecurityContext(mode="local", authorization="rw")` 无 registry 绑定、`isolated_test=True`；`ArchiveService` 未注入 grant_service。全部隔离形态。
- 缺生产形态（`isolated_test=False` + grant_service / audit）归档取源 / 写入 fail-closed 负向用例；缺"未授权取源零归档读取 + `PERMISSION_DENIED` 审计落库"断言。

**第四轮结论**：D5-2 继续 **A 阻断**，前置依赖 UV-10 真实权威来源 + 入口内部只读签发路径；本轮不补实现、不用测试提供者宣称完成，不提前开放归档取源生产形态。

#### 1.2.2 第五轮：接入前置条件规格（基线 `2c6953e`，仅文档规格）

- 依赖图与前置顺序：UV-10 权威来源 → 入口内部只读凭证签发路径 → 生产形态负向测试 → 归档取源纳入统一入口，顺序不可倒置。
- 合法签发入口：归档只读凭证由 `ProtectedOperationEntry` 内部签发，`ArchiveService` 不得经公开 `issue_permit` 直签；只读不占 ONCE、不落持久化授权记录。
- 绑定要素：operation（`READ_ONLY_QUERY`）/ object（subject·book_id）/ target / scope / mode·authorization（取自当前可信快照）/ object_hash / mode_version / task_id；执行前逐项重验，漂移即零读取拒绝。
- 生产负向测试要求与验收标准见规格文档 §6.5 / §8.2；未就位前 D5-2 继续 A 阻断。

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

#### 1.3.1 第二笔收口结论（隔离内已通过；真实远端版本身份仍属外部依赖）

- **本轮源码改动**（提交笔 5，`45260d3`）：
  - `cloud/base.py`：`RemoteObject` 增可选 `version_snapshot`（默认空串；空串表示当前接口无法取得权威版本身份，不得由入队旧值 / 路径 / ETag 回填冒充）。
  - `cloud/delete_model.py`：`from_remote` 透传远端版本快照；`compute_preview_digest` 摘要只绑定后端 / 键 / 身份三元组（SHA-256 | size | version_snapshot），**ETag 移出摘要与身份指纹**，docstring 注明 ETag 不冒充 SHA-256、不参与身份判定。
  - `cloud/delete_service.py`：preview 阶段远端能提供版本身份则固化；`_compare_remote` 增版本快照比对（快照非空而远端为空 → “执行前无法重新取得远端权威版本身份”；两边非空不等 → “版本身份不一致”）；新增 `_current_snapshot_from_remote` 以本次重读远端对象重建当前身份；`_recheck_remote` 用本次重建身份重算摘要，与授权 / 确认绑定的 `preview_digest` 核验，不符 `identity_drift` 中止（需重新预览、授权、确认）。
- **上传链核对**（未重复实现）：`_recheck_source` 复读本地哈希 / 大小 + `_resolve_version_id`（book_id+sha256+size 唯一匹配，None / 多条 / 缺失 fail-closed）+ 执行前段版本身份比对，既有反例 `test_version_changed_before_execution_aborts`、`test_version_unresolved_zero_records_aborts_before_grant`、`test_resolve_version_id_multiple_and_missing_fail_closed` 覆盖。
- **新增测试**（提交笔 6，`6fb7d10`，4 例，走 `DeleteService.execute()` 真实编排）：版本身份变化拒绝且删除传输零调用；ETag 单独变化不误判为身份变化（闭环完成）；绑定版本但重读版本为空 fail-closed；旧 / 篡改摘要 `identity_drift` 拒绝零调用。核对传输调用次数、授权状态、凭证状态、任务状态、审计事件。
- **仍保留的外部依赖（不销账）**：真实协议版本身份字段当前 head 接口不可得；隔离 mock 注入 `version_snapshot` 仅验证核验路径。真实远端版本身份接入随 2.7-B 云端沙箱；快照绑定空版本身份时不强制远端版本，该降级在台账标注为外部依赖。多对象 / 重建对象集合摘要一致性仍归 D5-3 批量模型（C 类）。
- **隔离内状态**：✅ 身份摘要核验路径隔离收口；**生产阻断项未解**：真实远端复核并入 2.7-B，真实可信来源仍归 UV-10。

#### 1.3.2 第三轮复核整改结论（空版本身份 fail-closed）

- **复核发现的缺口**：`_compare_remote` 仅在快照 `version_snapshot` 非空时才要求执行前重取版本身份；旧用例在预览 / 执行均无版本身份时仍允许删除成功。空版本快照被当成合法空身份。
- **本轮源码改动**（源码笔 `ef95094`）：
  - `cloud/delete_model.py::RemoteTargetSnapshot.identity_complete()`：把 `version_snapshot` 非空纳入身份完整性必要条件（三元组 SHA-256 | size | version_snapshot）；空版本快照不得当合法空身份。
  - `cloud/delete_service.py`：preview 阶段远端版本身份为空即中止 `identity_incomplete`，不进入可执行状态；`row.version_snapshot` 只取本次重读远端值，缺失即空，不回退入队旧版本；`_compare_remote` 三元组逐项比对——快照缺版本 / 远端版本为空 / 两边不一致均证据不足拒绝；版本身份只取本次重读远端，不得用入队旧值 / ETag / 路径补造。
  - 上传链核对（未重复实现）：`_resolve_version_id`（book_id+sha256+size 唯一匹配，None / 多条 / 空版本 / 异常 → None fail-closed）既有阻断在位；当前 head 协议接口能否提供同等权威版本身份仍属外部依赖，不宣称上传链三元组完整。
- **新增 / 调整测试**（测试笔 `ba0b91a`，走 `DeleteService.execute()` 真实编排）：预览时版本身份为空拒绝进入可执行态（enqueue / preview 均中止、零删除调用、无授权记录、无成功审计）；预览有版本而执行前版本消失拒绝；三元组 SHA / size / 版本完全一致受控闭环；ETag 单独变化不判身份漂移；SHA / size / 版本任一漂移零删除调用且授权与确认凭证不消费；旧 / 篡改摘要 `identity_drift` 拒绝零调用。既有 e3 闭环夹具与 f3 闭环夹具按三元组口径补默认版本身份，既有闭环 / 反例断言未改。
- **仍保留的外部依赖（不销账）**：真实协议版本身份字段当前 head 接口不可得，隔离 mock 注入 `version_snapshot` 仅验证核验路径；真实远端版本身份接入随 2.7-B 云端沙箱。多对象 / 重建对象集合摘要一致性仍归 D5-3 批量模型（C 类）。
- **隔离内状态**：✅ 空版本身份 fail-closed 路径隔离收口；**生产阻断项未解**：真实远端版本身份接入随 2.7-B，真实可信来源仍归 UV-10。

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

#### 1.4.1 第二笔收口结论（审计事件表证据已补；语义边界未改）

- **核查发现的真实缺口**：既有 R3 断言只查 `writer.list_records()` 操作记录；`writer.apply_edit` 空变更分支调 `entry.verify_grant_only`，而其内部拒绝分支（安全上下文不可用 / 模式不可识别 / `_authorize_grant` denied）只返回 denied，未像副作用路径 `execute_in_batch` 那样落 `PERMISSION_DENIED`。
- **本轮源码改动**（提交笔 5，`45260d3`）：`security/entry_point.py::verify_grant_only` 三处拒绝分支补 `_record_permission_denied` 留痕（落 grant_id / task_id）。**未改 Outcome 枚举、未增加伪造成功事件、未改 ONCE 语义**；隔离测试形态（`_isolated_test=True`）`_record_permission_denied` 内部直接 return 不落库，兼容既有。
- **新增测试**（提交笔 6，`6fb7d10`，5 例，直查 `AuditService.list_events` 实际事件存储）：有效绑定空变更无 `EXEC_SUCCESS`、授权保持 ISSUED / `uses_remaining=1`、操作记录空；缺绑定拒绝零写入无成功事件；撤销绑定拒绝落 `PERMISSION_DENIED`≥1 且无成功事件；过期绑定拒绝落 `PERMISSION_DENIED`≥1 且无成功事件；审计存储不可用（`AuditService(None)`）查询返回空列表的边界标注（空列表表示无法读取，不得据此断言无事件）。
- **隔离内状态**：✅ 空变更授权 / 审计语义隔离收口；**生产阻断项未解**：真实可信来源仍归 UV-10。

#### 1.4.2 第三轮复核整改结论（verify_grant_only 三拒绝分支逐条审计）

- **复核缺口**：第二笔已在 `verify_grant_only` 三拒绝分支补 `_record_permission_denied`，但缺逐条真实调用 + 事件表直查证据。
- **新增测试**（测试笔 `ba0b91a`，新文件 `tests/test_g0_d5_9_grant_only_deny_audit.py`，3 例，真实 `ProtectedOperationEntry.verify_grant_only()` 调用 + 直查 `AuditService.list_events` 实际事件存储）：
  1. 安全上下文不可用（`SecurityContextUnavailableError`）：返回拒绝；落 `PERMISSION_DENIED`，action=`metadata_write`、reason 含“安全上下文不可用”；无 `EXEC_SUCCESS`；无授权记录；业务行未变。
  2. 当前运行模式无法识别（注册表快照非 HOME / OFFICE）：返回拒绝；落 `PERMISSION_DENIED`，reason 含“模式无法识别”；无成功事件；不占授权；业务行未变。
  3. 授权句柄为空（伪造 / 缺失授权绑定）：`_authorize_grant` 拒绝；落 `PERMISSION_DENIED`，subject 落绑定主对象标识以便追溯；无成功事件；无持久化授权记录，不存在 ONCE 被消耗的可能；业务行未变。
- **口径保留**：未改 Outcome 枚举、未增加伪造成功事件、未改 ONCE 语义；既有有效空变更 / 撤销 / 过期测试及其断言保留不改。
- **隔离内状态**：✅ 三拒绝分支审计证据隔离收口；**生产阻断项未解**：真实可信来源仍归 UV-10。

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

#### 1.5.1 第二笔收口结论（元数据 / 适配器旁路四查已补；云端旁路引用既有编排用例；归档取源待 D5-2）

- **新增测试**（提交笔 6，`6fb7d10`，4 例，生产形态 `isolated_test=False` + 真实授权服务 + 真实 `AuditService`，四查 DB 状态 / 授权状态 / 目标数据 / 审计事件）：
  1. 路径 1 单条元数据写回缺绑定：拒绝；资料字段不变、操作记录空、未新增授权记录、无 `EXEC_SUCCESS`。
  2. 路径 2 批量元数据写回缺绑定：整批拒绝；资料不变、记录空、未新增授权、无成功事件。
  3. 路径 5 元数据适配器未装配直调：`MetadataGateway(db).update_book(None, payload)` 抛 `AdapterNotAssembledError`；资料不变、无操作记录、无成功事件。
  4. 路径 1b 伪造绑定：核验拒绝；资料不变、记录空、无成功事件；拒绝审计记录伪造 grant_id 以便追溯。
- **既有编排用例引用（本轮不重复造 mock）**：
  - 路径 3 云端上传未授权执行阻断：`tests/test_d7_e2_upload_service.py::test_execute_without_grant_blocked`（任务行 aborted / `grant_missing`，puts 零调用、heads 零调用）；审计不可用阻断见 `test_audit_unavailable_aborts_zero_transport`。
  - 路径 4 云端删除未授权 / 身份漂移阻断：`tests/test_d7_e3_delete_service.py` 缺授权与身份漂移用例（删除传输零调用）。
  - 路径 2b 归档副本写入：写路径闸门随 binding 收口；生产形态只读取源残留归 D5-2 外部依赖，**本笔不宣称归档取源收口**。
- **分层边界**：清洗（7 `clean_service`）/ 人工复核（8 `review_service`）属服务内状态机路径，闸门在服务内 / 编排层，不在文件 / 元数据写旁路混测；UV-9 非阻断静态检查（import 扫描 / 绕过路径自动化巡检）为 C 类，后续迭代。
- **夹具边界声明**：本文件测试专用上下文夹具仅用于路径行为验证；不据此宣称 UV-10 真实可信来源已经通过。
- **隔离内状态**：✅ 元数据写回 / 适配器旁路隔离四查收口；云端上传 / 删除旁路既有编排证据在位；**生产阻断项未解**：归档取源待 D5-2，真实可信来源归 UV-10，真实云端复核并入 2.7-B。

#### 1.5.2 第三轮复核整改结论（早退拒绝路径审计 + 装配前诊断边界）

- **A 类 · 已装配服务的缺绑定 / 伪造绑定**（源码笔 `ef95094`，`library/writer.py`）：生产形态缺绑定早退（单条空变更、整批批量）在不执行任何目标写入前，经入口 `_record_permission_denied` 补 `PERMISSION_DENIED` 留痕；无有效 grant_id 时授权句柄留空，仍保留 operation / target / reason 可追溯信息，不为补审计伪造有效授权、不占 ONCE、不写目标数据。伪造绑定经既有 `verify_grant_only` 拒绝留痕路径不变。
- **B 类 · 未装配 MetadataGateway 构造绕过**：保留 `AdapterNotAssembledError` fail-closed；适配器构造时不持有 `AuditService` / 入口句柄，该路径无法在适配器层持久化拒绝事件——明确标注为**装配前安全诊断边界**，不算完整审计闭环；不得为补审计自动创建不受控数据库或默认安全上下文绕过装配限制。
- **新增 / 调整测试**（测试笔 `ba0b91a`，`tests/test_g0_d5_10_write_bypass_four_check.py`）：路径 1 单条缺绑定补拒绝审计断言（action / target / grant_id 空 / reason 一致）；路径 2 批量缺绑定逐目标拒绝审计断言；路径 5 新增未装配适配器诊断边界用例（`AdapterNotAssembledError`；资料与记录不变；审计表既无成功事件也不经适配器落拒绝事件；未新增授权、未触发默认放行）。
- **路径四查复核**：路径 1 / 2 / 5 逐条核对数据库状态、授权状态、目标数据、审计事件；路径 3 云端上传、路径 4 云端删除继续引用既有真实编排用例（`test_d7_e2_upload_service.py::test_execute_without_grant_blocked`、`test_d7_e3_delete_service.py` 缺授权 / 身份漂移用例），本轮已在当前 HEAD 复跑通过（79 passed），不只引用历史台账文字。
- **分层边界**：清洗（7）/ 人工复核（8）属服务内状态机路径，不在文件 / 元数据写旁路混测；测试专用上下文夹具仅用于路径行为验证，不据此宣称 UV-10 真实可信来源已通过。
- **隔离内状态**：✅ 早退拒绝留痕与装配前诊断边界隔离收口；**生产阻断项未解**：归档取源待 D5-2，真实可信来源归 UV-10，真实云端复核并入 2.7-B。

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
| UV-10 / 挂账① | **A 阻断** | 真实权威来源未就位；生产写路径 fail-closed；不得以隔离来源冒充。第五轮已出外部来源接入规格（§1.1.2 / 规格文档），接线与验收待外部组件就位 |
| D5-2 | **A** | 生产形态归档取源 / 写入未授权阻断、零读取、审计失败。第五轮已出只读凭证签发前置条件与负向测试规格（§1.2.2）；未就位前继续阻断 |
| D5-6 | **A** | 摘要漂移 / 重建前后不一致阻断；零误放行。隔离内身份摘要核验已收口（笔 5/6）；真实远端版本身份接入随 2.7-B |
| D5-9 | **A** | 空变更不占授权、不落 EXEC_SUCCESS 伪成功。隔离内审计事件表证据已补（笔 5/6）；可信来源归 UV-10 |
| D5-10（=UV-9 关键旁路） | **A** | 受保护写旁路直提交 fail-closed、零副作用。元数据 / 适配器旁路隔离四查已补（笔 6）；云端旁路既有编排证据在位；归档取源待 D5-2 |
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
| UV-10 / 挂账① | 真实 HOME/OFFICE 权威模式来源未接线；第四轮核定确认当前"权威"为应用自身 SQLite `mode_state` 单行，无独立可信根 / 完整性锚定，读取 fail-closed ≠ 来源不可伪造（见 §1.1.1） | 独立于业务库的权威状态承载（系统配置 / 受控设备状态 / OS 密钥库 / 受控外部服务）+ 模式→客观身份判据 + 状态防篡改锚定；准生产环境端到端实测 |
| D5-2 | 生产形态归档取源 / 写入未授权阻断、零读取、审计失败；第四轮核定确认卡点：`READ_ONLY_QUERY` 非 side_effect 不走 persisted 内部签发分支，只读无持久化绑定可重建，凭证模式根归 UV-10（见 §1.2.1） | UV-10 可信来源就位后，补入口内部只读许可签发 / 凭证核验路径 + 生产形态 fail-closed 负向用例（取源零读取 + PERMISSION_DENIED 落库） |
| UV-7 / D5-5 / OI-4 / OI-9 | 跨进程 / 跨机器并发线性化、悬挂授权跨进程回收、跨进程密钥边界未实现 | 多进程 / 多实例环境；跨进程授权状态可见性 + 超时 / 代际失效回收专项 |
| C1–C4 | Windows 平台限制与未实测分组（沿用台账，本轮不复核） | Windows 实测环境（G1） |
| 2.5 程序文件回滚 | 无可验证发布包 / 版本目录 / 原子切换 / 迁移回滚脚本 | 产品分发阶段专项设计 + 干净安装实测 + 回滚演练 |
| UV-2/3/4 | 真实云端 / Vault 演练未做 | 真实云端沙箱 + 受控测试凭据（G3） |

**fail-closed 边界**：在 UV-10 真实可信来源、D5-2 归档取源、2.7-B 真实云端复核就位前，全部生产写路径（元数据写回、归档副本、云端上传 / 删除、入库写库）保持 fail-closed；隔离 Mock 结果不代替真实环境验收。

## 6. 本笔变更确认与下一笔计划

### 6.0 第一笔（基线 85042b7 → c2b796c，仅文档，不改源码 / 测试）

- **本笔变更**：仅新增 / 修订本台账文档；`src/ncm2/` 无改动。D5-6 服务层曾试做执行前摘要强比对（etag 非身份、会误判漂移）已回退；D5-2 归档只读取源曾试做形态收口，发现生产形态缺少入口内部只读许可签发的架构卡点（与 UV-10 相邻），已回退，`git diff` 源码为空；`tests/` 既有断言无改动；未连接任何真实云盘 / 正式书库；未使用真实凭据；未解除 fail-closed。
- **基线回归**：1141 passed / 0 failed（`dev/logs/g0_baseline_full.log`，首跑 182.79s；回退后复跑 176.63s，同为 1141 passed / 0 failed）；归档 / writer / 授权链定向复跑绿（`test_archive_full_chain_success` 回退后恢复）；UV-6 #1–4 定向 29 passed。

### 6.0b 第二笔（基线 c2b796c，隔离内收口 D5-6 / D5-9 / D5-10）

- **本轮源码改动**：4 个 `src/ncm2/` 文件（D5-6 删除链身份摘要核验 + D5-9 空变更拒绝审计留痕），详见 §1.3.1 / §1.4.1。
- **本轮测试改动**：3 个新增测试文件（13 例），未改任何既有测试断言；详见 §1.3.1 / §1.4.1 / §1.5.1。
- **本轮证据文件**：`docs/G0_second_fix_full.diff`（源码笔完整 diff）、`docs/G0_second_pytest_result.txt`（定向 / 相关链 / 全量回归结果）。
- **回归结果**：定向三文件 13 passed（1.76s）；相关链定向 110 passed（11.69s）；全量 **1154 passed / 0 failed**（96.79s，EXIT=0），57 warnings 与基线一致。基线 1141 + 本轮新增 13 = 1154。
- **边界确认**：未连接小蓝云盘 / 缤纷云 / 小蓝 S4；未使用真实凭据；未接触正式书库；未上传 / 删除 / 覆盖 / 迁移正式资料；未开放生产云端写路径；未解除 fail-closed；未销账 UV-10 / UV-7 / C1–C4 / D5 其他历史挂账；未启动 Windows G1 / 云端 G3 / 正式书库 G2 实测；未新增 D8；未部署。

### 6.0c 第三轮（基线 aaa9873，隔离内整改 D5-6 / D5-9 / D5-10 复核缺口）

- **本轮源码改动**：3 个 `src/ncm2/` 文件（D5-6 空版本身份 fail-closed；D5-10 缺绑定早退拒绝留痕），详见 §1.3.2 / §1.5.2。
- **本轮测试改动**：2 个既有测试文件夹具按三元组口径补版本身份，2 个既有测试文件补拒绝审计 / 边界断言，1 个新增测试文件（D5-9 三拒绝分支，3 例）；未放宽既有测试断言，详见 §1.3.2 / §1.4.2 / §1.5.2。
- **本轮证据文件**：`docs/G0_third_fix_full.diff`（源码 + 测试完整 diff）、`docs/G0_third_pytest_result.txt`（定向 / 相关链 / 全量回归结果）。
- **回归结果**：定向 32 passed（4.12s）；宽相关链 168 passed（10.64s）；全量 **1161 passed / 0 failed**（93.82s，EXIT=0），57 warnings 与基线一致。基线 1154 + 本轮新增 7 = 1161。
- **边界确认**：未连接小蓝云盘 / 缤纷云 / 小蓝 S4；未使用真实凭据；未接触正式书库；未上传 / 删除 / 覆盖 / 迁移正式资料；未开放生产云端写路径；未解除 fail-closed；未销账 UV-10 / D5-2 / UV-7 / C1–C4 / D5 其他历史挂账；未启动 Windows G1 / 云端 G3 / 正式书库 G2 实测；未新增 D8；未部署。隔离 Mock 不代替真实云端或生产可信来源验收。

### 6.0d 第四轮（基线 `b8759c2`，只读核定 UV-10 来源 + D5-2 依赖闭环）

- **本轮源码改动**：无。`src/ncm2/` 零改动；未实施任何来源接线 / 只读签发路径（真实来源未就位，按任务书保留阻断）。
- **本轮测试改动**：无。`tests/` 零新增、零放宽、零改写；既有断言全部保留。
- **本轮证据文件**：`docs/G0_fourth_pytest_result.txt`（定向 105 + 全量 1161 结果摘存）；全量原始日志在 `dev/logs/g0_fourth_full.log`（未跟踪，不入库）。
- **核定结论**：UV-10 四类来源核定完成，真实生产权威来源不存在（§1.1.1）；D5-2 归档读取入口盘点 + 卡点定位 + 接通后绑定设计完成（§1.2.1）；两项保持 A 阻断，不销账。
- **回归结果**：归档 / D5 / G0 / 生产闸门定向 **105 passed**（25.03s）；全量 **1161 passed / 0 failed**（188.98s，EXIT=0），57 warnings 与基线一致；本轮无源码改动，全量计数与第三轮基线相同。
- **边界确认**：未连接小蓝云盘 / 缤纷云 / 小蓝 S4；未使用真实凭据；未接触正式书库；未上传 / 删除 / 覆盖 / 迁移正式资料；未开放生产云端写路径；未解除 fail-closed；未销账 UV-10 / D5-2 / UV-7 / C1–C4 / D5 其他历史挂账；未启动 Windows G1 / 云端 G3 / 正式书库 G2 实测；未新增 D8；未部署。隔离 Mock 不代替真实云端或生产可信来源验收。

### 6.0e 第五轮（基线 `2c6953e`，UV-10 外部来源接入规格 + D5-2 前置条件，仅文档）

- **本轮源码改动**：无。`src/ncm2/` 零改动；未实施任何来源接线、提供者实现或只读签发路径（真实来源未就位，按任务书保留阻断）。
- **本轮测试改动**：无。`tests/` 零新增、零放宽、零改写；既有断言全部保留。
- **本轮新增文档**：`docs/stage2d-impl_G0_UV-10_外部可信来源接入规格.md`（权威来源要求 / 身份判据 / 接口契约 / 重验时点 / 失效攻击矩阵 / D5-2 前置条件与依赖图 / 威胁边界 / 验收标准 / 等待外部条件清单）。
- **规格结论**：当前无可用外部权威来源，标记等待外部组件或部署条件；未编写模拟实现。UV-10、D5-2 继续 A 阻断。
- **回归结果**：本轮无源码 / 测试改动，沿用第四轮定向 105 passed、全量 1161 passed / EXIT=0；第五轮复跑定向与全量结果摘存见 `docs/G0_fifth_pytest_result.txt`，原始日志在 `dev/logs/`（未跟踪，不入库）。
- **边界确认**：未连接小蓝云盘 / 缤纷云 / 小蓝 S4；未使用真实凭据；未接触正式书库；未上传 / 删除 / 覆盖 / 迁移正式资料；未解除 fail-closed；未销账 UV-10 / D5-2 / UV-7 / C1–C4 / D5 其他历史挂账；未启动 G1 / G2 / G3 实测；未新增 D8；未部署。规格文档不代表 G0 通过、不代表生产启用准备通过。

### 6.0f Windows 隔离环境验证（基线 `2c6953e` → 本地实测 HEAD `1be266b`，环境阻断 / 未验证，仅取证文档）

- **本轮源码改动**：无。`src/ncm2/` 零改动；本轮未实施任何修复或接线。
- **本轮测试改动**：无。`tests/` 零新增、零放宽、零改写；既有断言全部保留。
- **本轮新增文档**：`docs/stage2d-impl_G0-Windows隔离验证_windows_未运行记录.txt`（Windows 侧环境阻断取证记录）。
- **阻断事实（本轮文件工具只读 + 通道探测实测）**：
  1. 当前 Windows 会话未挂载可用 PowerShell / cmd 命令工具；Bash 在本机被禁用，无法取 OS 版本 / 架构、Python / pytest / PySide6 版本、Git 分支与工作区状态。
  2. 桌面自动化通道（omni_device_use）在 PIP 与 Main 桌面均返回 `computerUse.isPipSystemEnvironmentInitialized`，CU / PIP 系统环境未初始化，不可用。
  3. 现存历史隔离副本 `C:\Users\123\AppData\Local\Temp\ncm2-win-check` 的 `.git\HEAD` = `e1f656056356c122692ba159247555bf000c5bc3`，与本轮基线 `2c6953e` / 实测 HEAD `1be266b` 均不一致，属旧副本，不得作为本轮基线证据。
  4. 可见 Python 安装 `AppData\Local\Programs\Python\Python314\python.exe`，其 site-packages 未发现 pytest / PySide6 / sqlalchemy / cryptography；历史 3.13.16 NCM 环境本轮未在可见路径确认存在。
- **测试结果**：Windows 侧未执行任何 pytest；无定向 / 全量命令原始输出、无通过 / 失败 / 跳过计数、无失败堆栈。Linux 侧背景对照为 1161 passed / EXIT=0（`docs/G0_fifth_pytest_result.txt`），**不冒充 Windows 通过**；全部 Windows 分组记为「环境阻断 / 未验证」，不计通过。
- **Windows 差异核查**：路径分隔符 / 盘符 / Unicode、文件锁 / 占用 / 原子替换 / DB 关闭、权限 / 符号链接、SQLite 并发事务、PySide6 启动信号关闭、临时目录残留——本轮均未实测，不给出兼容结论；待命令通道与隔离环境可用后按记录文档第 3、4 节分组补跑。
- **缺陷判定**：本轮未运行测试，不登记新 Windows 专属缺陷，也不宣布「无缺陷」；通道恢复后若发现缺陷，先停并记录用例 / 源码位置 / 复现证据，修复结果不混入本轮原始验证。
- **边界确认**：未连接小蓝云盘 / 缤纷云 / 小蓝 S4；未使用真实云端凭据；未接触正式书库与正式数据库；未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移；未解除任何生产 fail-closed；未修改已验收的 D5/D6 安全规则；未提前开放 D5-2；未进入 G1/G2/G3；未部署；未新增 D8。UV-10 / D5-2 / UV-7 / C1–C4 及其他历史挂账按原登记保留，不销账。本记录不代表 G0 通过、不代表生产验收。

### 6.0g Windows 验证补跑准备：交付用户本机隔离验证脚本（基线 `1be266b`，仅工具准备，未实跑）

- **本轮定位**：上一轮 Windows 侧因命令执行通道阻断（无挂载 PowerShell/cmd、CU/PIP 环境未初始化）未取得实测证据。本轮不再由 agent 侧直连 Windows 跑测试，改为交付一个用户可在自己 Windows 本机手动执行的隔离验证启动脚本；实测留待用户本机运行并回传日志后，再由 ChatGPT 按固定 SHA 的 Raw 独立复核。**本轮只代表工具准备完成，不代表 Windows 测试通过，不代表 G0 通过。**
- **本轮源码改动**：无。`src/ncm2/` 零改动。
- **本轮测试改动**：无。`tests/` 零新增、零放宽、零改写；既有断言全部保留。
- **本轮新增交付物**：
  - `scripts/Run-WindowsVerify.ps1`：Windows 本机隔离验证启动脚本（兼容 PowerShell 5.1 / 7.x）。
  - `scripts/check_windows_script_static.py`：Linux 侧可复跑的静态结构 / 清单 / 路径 / 危险操作检查脚本。
  - `docs/stage2d-impl_G0-Windows隔离验证脚本_使用说明.md`：启动方式、权限、临时目录、中断、日志位置、基线确认、现场保留等说明。
  - `docs/stage2d-impl_G0-Windows隔离验证脚本_静态检查.txt`：Linux 静态检查原始输出。
- **脚本要点**：
  1. 预检 OS / 架构 / PowerShell / git / python；缺 git 或 python 记环境阻断退出码 2，不假报通过。
  2. 在用户 `%TEMP%` 下新建独立时间戳目录（不复用历史 `ncm2-win-check` 旧副本）；克隆仓库并强制 checkout 到基线 `1be266b65994f04c499dcf83f216d40d58144ac5`，`git rev-parse HEAD` 逐字符比对，不等即退出码 3。
  3. 创建独立 venv，业务依赖严格取自基线内 `requirements.txt`；pytest 作为测试运行器单独安装（版本可 `-PytestVersion` 固定，默认不锁）；依赖 / venv / pytest 安装失败退出码 4，不跳过依赖继续跑。
  4. 隔离环境变量：`NCM2_DATA_DIR` 指向临时库、`QT_QPA_PLATFORM=offscreen`、`PYTHONPATH=src`；主动清除残留云端凭据变量；不注入任何 token / 账号。
  5. 按五组定向执行（D5/D6 安全回归、D7 A–F、生产闸门 / fail-closed、G0 新增、Qt/PySide6 UI），最后单独跑全量；每组保留原始命令、退出码、完整日志（`--tb=long`）、passed/failed/skipped/errors 到结果 JSON 与汇总。
  6. 失败默认保留现场；仅全部通过且显式 `-CleanupOnSuccess` 才清理临时目录。
- **静态检查阶段发现并修正的两处脚本自身缺陷**（仅修脚本自身，未触碰业务源码 / 测试 / 安全规则）：
  1. `-m pytest` 曾被误写成 pytest 自身的 marker 参数（`Add('-m')`/`Add('pytest')`），会被当作 marker 选择导致用例不被收集；已改为解释器调用形式 `& $venvPy -m pytest @pytestArgs`。
  2. 记录命令行时曾误把参数列表当成命令实际执行；已改为纯字符串拼接 `$cmdLine`，不产生副作用。
- **静态检查限制（如实标注）**：Linux 隔离环境未安装 PowerShell 解析器（无 pwsh / powershell），本轮未做 AST / 语法解析；检查范围为基线 SHA、分组清单与实际测试文件一致性（87 个测试文件全覆盖、无多余）、pytest 调用形式、隔离变量、路径拼接、危险动作扫描。脚本能否在 Windows 正确解析与运行，须以本机实跑结果为准；Linux 静态检查不冒充 Windows 实测。
- **本轮未覆盖（环境阻断 / 未验证，不计通过）**：Windows 实跑 D5/D6 回归、D7 A–F、G0 四笔新增、生产闸门 / fail-closed、Qt/PySide6 UI 全部分组；路径分隔符 / 盘符 / Unicode、文件锁 / 占用 / 原子替换 / DB 关闭、权限 / 符号链接、SQLite 并发事务、PySide6 启动信号关闭、临时目录残留——本轮均无实测证据，不给出兼容或无缺陷结论。
- **边界确认**：未连接小蓝云盘 / 缤纷云 / 小蓝 S4；未使用真实云端凭据；未接触 NCM 1.0 正式书库与正式资料；未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移；未解除任何生产 fail-closed；未修改已验收 D5/D6 规则；未因环境问题改源码或放宽测试；未把 Linux 结果记作 Windows 结果；未新增 D8；未部署。UV-10 / D5-2 / UV-7 / C1–C4 等既有挂账全部保留。本轮停在待 ChatGPT 独立复核状态；不宣布 G0 通过、不进入 G1/G2/G3。

### 6.0h Windows 验证脚本第二轮整改：结果隔离 / 工作区完整性 / 清理边界（基线 `1be266b`，仅改验证脚本与检查工具，不改业务源码/测试）

- **本轮定位**：针对上一版验证脚本三类问题做整改，只改 `scripts/` 下验证脚本与检查工具，`src/ncm2/`、`tests/` 零改动。整改通过仍只代表脚本准备完成，不代表 Windows 实测通过，不代表 G0 通过。
- **本轮源码/测试改动**：`src/ncm2/` 零改动；`tests/` 零新增、零放宽、零改写；既有断言与 D5/D6 安全规则未动。
- **整改一 · 结果隔离**：
  1. 每轮生成唯一 `RunId`（时间戳 + GUID 后缀）；日志落 `logs/<RunId>`、结果落 `results/<RunId>` 专属子目录。
  2. 汇总只读本轮 `RunResultDir` 内 JSON，不读取其他轮次 `results` 目录；旧轮次结果不混入本轮 summary。
  3. `-StopOnFirstFailure` 中断时，未执行分组列入 `not_run_groups`，标为未执行，不继承旧轮次通过结果；全量组未跑同样计入未执行。
  4. 每份分组 JSON 记录 `run_id`、`started_at`、`finished_at`、`exit_code`、`command`、`log`、`passed/failed/skipped/errors`、缺失文件。
  5. 回归用例：先构造上一轮六组通过结果，再模拟本轮首组失败提前停止，断言 summary 不含上一轮结果、旧目录文件保留未被清理。
- **整改二 · 工作区完整性**：
  1. `git checkout <BaselineSha>` 后执行 `git status --porcelain`，tracked 改动与 untracked 未跟踪文件同时检查。
  2. 存在任何条目即阻断（退出码 5），不执行 pytest；不 `reset`/`clean`/`checkout --force`/`stash`，不覆盖用户已有文件。
  3. HEAD、`status --porcelain` 原始输出与最终判断写入 `environment.txt`。
  4. 回归用例：临时 git 仓库写入未跟踪文件，`status --porcelain` 非空即判定脏仓库并拒绝。
- **整改三 · 清理边界**：
  1. 默认隔离根位于系统 `%TEMP%`；自定义 `-WorkRoot` 经严格校验，拒绝磁盘根、用户主目录、`Program Files`、工程目录及非专用隔离目录。
  2. 创建专用标记文件 `.ncm2-verify-marker`，记录 RunId、规范化路径、基线、期望子目录结构。
  3. 清理前重新规范化路径、复核安全根、标记存在且 RunId/路径一致、期望子目录结构齐全；任一不匹配拒绝清理，只提示手动处理。
  4. 拒绝 Junction / SymbolicLink 隔离根，防符号链接 / junction 绕过递归删除；递归删除只在 `Remove-VerifyWorkRootSafe` 内发生。
  5. 回归用例：磁盘根 / 工程目录 / 缺标记 / 结构不符均不触发删除，标记齐全的合法根才允许清理。
- **日志完整性核对**：每组日志先写命令与开始时间，pytest 输出以 `Tee-Object -Append` 追加写入（不覆盖前置内容），结束后补写结束时间与退出码；失败堆栈由 `--tb=long` 保留。
- **AST 与回归执行**：本轮环境取得 PowerShell 7.4.6 便携解析器，用 Parser API 对主脚本与回归脚本做 AST 解析，0 parse errors；行为回归脚本在隔离临时目录跑完，15 项断言全部通过（EXIT=0）。静态检查/AST/回归原始输出见 `docs/stage2d-impl_G0-Windows隔离验证脚本_静态检查.txt`。
- **仍未覆盖（环境阻断 / 未验证，不计通过）**：Windows 实跑全部分组与路径/盘符/Unicode、文件锁/占用/原子替换/DB 关闭、权限/符号链接、SQLite 并发、PySide6 启动信号关闭、临时目录残留等兼容性，均无实测证据；Linux 侧静态/AST/模拟回归不冒充 Windows 实测。
- **边界确认**：未连云盘 / 未用真实凭据 / 未触正式书库 / 未执行上传下载删除覆盖迁移 / 未解除 fail-closed / 未改 D5/D6 规则 / 未放宽测试 / 未新增 D8 / 未部署。UV-10 / D5-2 / UV-7 / C1–C4 等既有挂账继续保留。停在待 ChatGPT 独立复核状态；复核通过前不让用户运行有待复核的脚本，不宣布 G0 通过，不进入 G1/G2/G3。

### 6.0i Windows 验证脚本第三轮整改：递归链接防护 + 真实清理函数行为回归（基线 `017db0f9`，仅改验证脚本与检查工具，不改业务源码/测试）

- **本轮定位**：修复第二轮验证脚本两处不足——① 清理只查根自身 LinkType，未递归检查内部目录/文件；② 回归脚本自行复刻安全根判定，未调用主脚本真实清理函数。本轮只改 `scripts/` 下验证脚本、公共模块与检查工具，`src/ncm2/`、`tests/` 零改动。整改通过仍只代表清理安全与行为回归准备完成，不代表 Windows 实测通过，不代表 G0 通过。
- **本轮源码/测试改动**：`src/ncm2/` 零改动；`tests/` 零新增、零放宽、零改写；既有断言与 D5/D6 安全规则未动。
- **整改一 · 公共模块抽取（同一份实现）**：新增 `scripts/verify_common.ps1`，把安全根校验、标记读写与身份核验、后代链接递归扫描、安全清理编排抽成可独立调用的纯函数；主脚本 dot-source 该模块，回归脚本 dot-source 同一模块，不再各写一套近似逻辑。
- **整改二 · 递归链接防护**：
  1. 清理前递归枚举隔离根全部后代（手动栈遍历，非 `-Recurse`），对每个目录/文件检查 `ReparsePoint` 属性与 `LinkType`，覆盖 SymbolicLink、Junction 与其他 ReparsePoint。
  2. 命中链接/重解析点记录后**不入栈、不跟随**其目标目录；枚举异常或属性读取无法判断时保守判拒绝。
  3. 清理编排顺序：规范化 → 存在性 → 根链接检查 → 安全根 → 标记身份/结构 → 后代链接扫描 → 删除前二次复核（根仍非链接、标记未变）→ 删除并 `Test-Path` 验证。
  4. 清理失败不静默吞掉；结果结构化记录 `action`（cleaned/rejected/failed/absent/not-requested/pending）、`reason`、`cleaned`，写入 `cleanup.json` 并回写 `summary.json` 的 `cleanup` 字段；拒绝或失败不报告清理成功。
- **整改三 · 真实函数行为回归**：回归脚本直接调用公共模块真实函数，覆盖：合法根允许清理并记录成功状态；根自身链接 / 后代 Junction / 后代 SymbolicLink / 内部嵌套链接均拒绝且外部目标内容保留；缺标记 / RunId 不符 / 路径不符 / 子目录缺失或被替换为非目录均拒绝。
  - Junction 为 Windows 专有，Linux 无法可靠创建，对应用例标 **SKIP（环境未支持）**，不伪造通过；SymbolicLink 用例在 Linux 实测通过。
  - 不可枚举目录/类型未知、删除前竞态替换两类分支在单次调用内不可外部触发，标 SKIP，由静态规则与代码审查覆盖。
- **静态检查 / AST / 回归执行**：静态检查 py 接入公共模块存在性、递归扫描、不跟随、二次复核、清理状态结构化等断言；AST 对主脚本、公共模块、回归脚本三文件解析，0 parse errors；行为回归 PASS=29 / FAIL=0 / SKIP=3（EXIT=0）。原始输出见 `docs/stage2d-impl_G0-Windows隔离验证脚本_静态检查.txt`。
- **仍未覆盖（环境阻断 / 未验证，不计通过）**：Windows 实跑全部分组与路径/盘符/Unicode、文件锁/占用/原子替换/DB 关闭、权限与真实 Junction/Symlink 行为、SQLite 并发、PySide6 启动信号关闭、临时目录残留等兼容性，均无实测证据；Linux 侧静态/AST/模拟回归不冒充 Windows 实测。
- **边界确认**：未连云盘 / 未用真实凭据 / 未触正式书库 / 未执行上传下载删除覆盖迁移 / 未解除 fail-closed / 未改 D5/D6 规则 / 未放宽测试 / 未新增 D8 / 未部署。UV-10 / D5-2 / UV-7 / C1–C4 等既有挂账继续保留。停在待 ChatGPT 独立复核状态；复核通过前不让用户运行有待复核的脚本，不宣布 G0 通过，不进入 G1/G2/G3。

### 6.0j Windows 验证脚本第四轮整改：删除前全后代二次复核 / RootId-RunId 分离 / 真实汇总函数回归（基线 `f949ab3`，复核对象第三轮主提交 `b89bd6ee`，仅改验证脚本与检查工具，不改业务源码/测试）

- **本轮定位**：ChatGPT 独立复核部分通过、暂不批准用户运行。本轮只修三个当前问题——① 删除前二次复核只重查根目录与标记 RunId，未重扫全部后代；② `-ReuseRepo` 每轮生成新 RunId 却要求旧标记 RunId 相等，正常复用被误拒；③ 结果隔离回归脚本自复刻新旧结果筛选，未验证主脚本真实汇总逻辑。本轮只改 `scripts/` 下验证脚本、公共模块、回归脚本与检查工具，`src/ncm2/`、`tests/` 零改动。整改通过仍只代表验证工具准备完成，不代表 Windows 实测通过，不代表 G0 通过。
- **本轮源码/测试改动**：`src/ncm2/` 零改动；`tests/` 零新增、零放宽、零改写；既有断言与 D5/D6 安全规则未动。
- **整改一 · 删除前二次复核重扫全部后代**：`Remove-VerifyWorkRootSafe` 删除前重读标记，复核 `root_id`、规范化路径、基线、期望子目录结构，并对**全部后代做第二次完整 `Find-ReparseLinks` 链接扫描**（不只重查根目录与标记）；身份变化、结构变化、出现链接、属性未知、复核异常或枚举失败即拒绝自动递归清理，保留现场交人工。二次复核只能缩小 TOCTOU 窗口，**不能完全消除竞态**；说明与注释均不承诺彻底消除，无法证明安全即取消自动递归清理。
- **整改二 · RootId / RunId 身份分离，修复用冲突**：
  1. 标记 schema 拆为 `root_id`（隔离根稳定身份，GUID，新建生成一次、复用不变）与 `run_id`（最近一轮运行，每轮刷新）；另记录 `work_root`、`baseline_sha`、`created_at`、`last_run_at`、`expected_dirs`。
  2. 根身份核验 `Test-RootIdentity` 只核对 `root_id`/路径/基线/结构，**不比对 `run_id`**；复用轮次用 `Update-VerifyMarkerRun` 仅刷新 `run_id`/时间戳，不动 `root_id`/路径/基线/结构。旧格式标记（无 `root_id`）拒绝复用，不自动迁移。
  3. 复用时核对 RootId、规范化路径、基线 SHA、目录结构与仓库状态；每轮 `logs/<RunId>`、`results/<RunId>` 仍独立，不继承旧轮次结果；不自动清理或覆盖不符合条件的旧目录。
- **整改三 · 汇总逻辑抽公共函数，回归调用真实实现**：公共模块新增 `Read-RoundResults`（只读传入结果目录，排除 `summary.json`/`cleanup.json`，不跨目录读旧轮次）与 `Get-NotRunGroups`（按本轮已执行集合推导未执行组）；主脚本与回归脚本调用同一份实现，回归脚本不再另写近似筛选逻辑。真实函数用例验证：旧轮次六组结果不混入新 summary；本轮失败结果保留；未执行组标记 not-run；旧结果文件不被删除；连续两轮复用 RootId 不变、RunId 不同、第二轮结果不混入第一轮、第一轮文件保留。
- **静态检查 / AST / 回归执行**：静态检查 py 接入 RootId/RunId 分离、公共汇总函数接入、复用核对非 run_id、二次复核全后代重扫、竞态口径（不出现“彻底消除”承诺）等断言；AST 对主脚本、公共模块、回归脚本三文件解析，0 parse errors；行为回归 PASS=42 / FAIL=0 / SKIP=3（EXIT=0）。原始输出见 `docs/stage2d-impl_G0-Windows隔离验证脚本_静态检查.txt`。
- **仍未覆盖（环境阻断 / 未验证，不计通过）**：Windows 实跑全部分组与路径/盘符/Unicode、文件锁/占用/原子替换/DB 关闭、权限与真实 Junction/Symlink 行为、SQLite 并发、PySide6 启动信号关闭、临时目录残留、检查→删除窗口间外部竞态替换等兼容性，均无实测证据；Linux 侧静态/AST/模拟回归不冒充 Windows 实测。Junction（Windows 专有）、不可枚举/类型未知、删除前竞态替换三类用例标 SKIP，由静态规则与代码审查覆盖，不伪造通过。
- **边界确认**：未连云盘 / 未用真实凭据 / 未触正式书库 / 未执行上传下载删除覆盖迁移 / 未解除 fail-closed / 未改 D5/D6 规则 / 未放宽测试 / 未新增 D8 / 未部署。UV-10 / D5-2 / UV-7 / C1–C4 等既有挂账继续保留。停在待 ChatGPT 独立复核状态；复核通过前不让用户运行有待复核的脚本，不宣布 G0 通过，不进入 G1/G2/G3。

### 6.0k Windows 验证脚本第五轮整改：取消自动递归清理（保留现场）+ 结果读取完整性阻断（基线 `d27c206`，复核对象第四轮主提交 `94a6df2`，仅改验证脚本与检查工具，不改业务源码/测试）

- **本轮定位**：ChatGPT 独立复核部分通过、暂不批准用户运行。本轮只修两个当前问题——① `Remove-VerifyWorkRootSafe` 两次递归链接扫描完成后仍直接 `Remove-Item -Recurse`，检查与删除之间仍有 TOCTOU 风险；② `Read-RoundResults` 对 JSON 解析失败用空 catch 静默丢弃，且不核对结果文件 `run_id`。本轮只改 `scripts/` 下验证脚本、公共模块、回归脚本与检查工具，`src/ncm2/`、`tests/` 零改动。整改通过仍只代表验证工具准备完成，不代表 Windows 实测通过，不代表 G0 通过。
- **本轮源码/测试改动**：`src/ncm2/` 零改动；`tests/` 零新增、零放宽、零改写；既有断言与 D5/D6 安全规则未动。
- **整改一 · 取消自动递归清理，改为保留现场人工处理**：
  1. 模块 `Remove-VerifyWorkRootSafe` 保留全部 fail-closed 校验：根自身链接 → 安全根 → 根身份（RootId/路径/基线/结构）→ 后代链接递归扫描（不跟随）→ 处置前复核（重读标记身份/路径/基线/结构 + 第二次全后代链接扫描）；任一链接、无法枚举、属性未知、身份或结构变化、复核异常即拒绝（`rejected`/`failed`），保留现场。
  2. 因无法提供“不跟随 ReparsePoint、不删除外部目标”的可靠删除实现，本轮**取消自动递归删除**：模块内不再出现任何 `Remove-Item`；校验通过也返回 `Action=retained`、`Cleaned=$false`、`Retained=$true`，隔离根与日志保留待用户手动处理。`Action` 枚举为 `absent`/`rejected`/`retained`/`failed`（另 `not-requested`/`pending`），不再产出 `cleaned` 动作。
  3. 两次链接扫描只能缩小 TOCTOU 窗口，**不能完全消除竞态**；说明与注释均不承诺彻底消除，`-CleanupOnSuccess` 不降低安全要求、不触发删除；处置结果结构化记录 `cleaned`（恒 false）/`retained`/`reason`，拒绝或失败不静默吞掉、不报告处置成功。
- **整改二 · 结果读取完整性校验与阻断**：
  1. 公共模块 `Read-RoundResults` 增加当前 `RunId` 参数，返回 `@{ Ok=[bool]; Results=[object[]]; Errors=[string[]] }`；逐文件先 try 解析，JSON 损坏记入错误并继续；再核对 `run_id` 非空且等于本轮 RunId；再逐个核对必要字段 `run_id/group/status/exit_code/log`；排除 `summary.json`/`cleanup.json`，只读传入目录本身。
  2. 主脚本接入：`Read-RoundResults -ResultDir <本轮目录> -RunId <本轮 RunId>`，完整性不通过置 `OverallFailed`；`overall_passed = (-not OverallFailed) -and resultsIntegrityOk`；summary 落 `result_read_errors` 错误清单；任一完整性异常都不生成 `overall_passed=true`；旧轮次文件不混入当前汇总。
- **回归与静态检查**：回归脚本保留第四轮已通过的根链接/后代 Junction/SymbolicLink/嵌套链接/缺标记/RootId 不符/路径不符/结构缺失或替换等用例；C1 合法根断言由“清理成功/路径不存在”改为 `retained`/`cleaned=false`/目录仍保留；新增 R1b 结果完整性五类用例（旧轮次结果放入当前目录、缺 `run_id`、`run_id` 不匹配、JSON 损坏、必要字段缺失），断言 `Ok=false`、错误非空、合法本轮结果保留、磁盘异常文件不删、旧轮次独立目录文件原样保留。静态检查 py 接入：模块/主脚本不含递归删除、`retained` 语义、`Read-RoundResults` 带 RunId 与完整性阻断、summary `result_read_errors`、回归不复刻汇总/安全判定等断言；AST 对主脚本、公共模块、回归脚本三文件解析，0 parse errors；行为回归 PASS=52 / FAIL=0 / SKIP=3（EXIT=0）。原始输出见 `docs/stage2d-impl_G0-Windows隔离验证脚本_静态检查.txt`。
- **仍未覆盖（环境阻断 / 未验证，不计通过）**：Windows 实跑全部分组与路径/盘符/Unicode、文件锁/占用/原子替换/DB 关闭、权限与真实 Junction/Symlink 行为、SQLite 并发、PySide6 启动信号关闭、临时目录残留、检查→处置窗口间外部竞态替换等兼容性，均无实测证据；Linux 侧静态/AST/模拟回归不冒充 Windows 实测。Junction（Windows 专有）、不可枚举/类型未知、处置前窗口竞态替换三类用例标 SKIP，由静态规则与代码审查覆盖，不伪造通过。
- **边界确认**：未连云盘 / 未用真实凭据 / 未触正式书库 / 未执行上传下载删除覆盖迁移 / 未解除 fail-closed / 未改 D5/D6 规则 / 未放宽测试 / 未新增 D8 / 未部署。UV-10 / D5-2 / UV-7 / C1–C4 等既有挂账继续保留。停在待 ChatGPT 独立复核状态；复核通过前不让用户运行有待复核的脚本，不宣布 G0 通过，不进入 G1/G2/G3。

### 6.0l Windows 验证脚本第六轮整改：结果目录枚举 fail-closed + 分组一一对应完整性核对（基线 `9848c17`，复核对象第五轮主提交 `fc35e239`，仅改验证脚本与检查工具，不改业务源码/测试）

- **本轮定位**：ChatGPT 独立复核第五轮部分通过——自动删除取消、JSON 错误阻断已通过；但 `Read-RoundResults` 的结果目录枚举与分组完整性仍有遗漏。本轮只修这两个点：① `Get-ChildItem` 用 `SilentlyContinue`，目录枚举失败被静默忽略；目录不存在、空目录仍可能返回 `Ok=true`；② 没有核对本轮所有已执行分组是否都有且只有一份有效结果。本轮只改 `scripts/` 下验证脚本、公共模块、回归脚本与检查工具，`src/ncm2/`、`tests/` 零改动。整改通过仍只代表验证工具准备完成，不代表 Windows 实测通过，不代表 G0 通过。
- **本轮源码/测试改动**：`src/ncm2/` 零改动；`tests/` 零新增、零放宽、零改写；既有断言与 D5/D6 安全规则未动；第五轮取消自动递归清理（保留现场）的安全策略原样保留，未恢复任何自动删除。
- **整改一 · 结果目录枚举 fail-closed**：
  1. 模块 `Read-RoundResults` 增加目录层核对：目录不存在、不是目录、无法读取、无法读取/枚举，一律返回 `Ok=false` 并记入明确 Errors；枚举 `Get-ChildItem` 改为 `-ErrorAction Stop`，不再用 `SilentlyContinue` 静默吞掉枚举异常。
  2. 本轮已有已执行分组、但结果目录为空（无任何有效结果）也阻断；未执行分组不要求结果文件，不误判缺失。
- **整改二 · 分组一一对应完整性核对**：
  1. 模块 `Read-RoundResults` 增加 `ExpectedGroups` 参数（本轮实际已执行分组清单）；返回结构补充 `MissingGroups`/`DuplicateGroups`/`UnknownGroups`。
  2. 每个已执行分组必须有且仅有一份有效结果：**缺失结果、同一分组重复多份、清单外未知分组**均记入错误并阻断；未执行分组不在清单内，不要求结果文件，仍由 `not_run_groups` 单独记录。
  3. 主脚本汇总段把 `$script:ExecutedGroups.Keys` 作为已执行清单传入读取函数；完整性不通过继续置 `OverallFailed`，任一目录/分组异常都不生成 `overall_passed=true`；旧轮次文件不混入当前汇总。
- **回归与静态检查**：回归脚本保留第五轮已通过的根链接 / 后代 Junction / SymbolicLink / 嵌套链接 / 缺标记 / RootId 不符 / 路径不符 / 结构缺失或替换、R1b 五类文件层完整性异常等用例；新增 R1c 目录与分组完整性八类用例——正常完整目录 `Ok=true`、空目录 `Ok=false`、目录不存在 `Ok=false`、已执行分组缺结果 `Ok=false`、同组重复 `Ok=false`、清单外未知分组 `Ok=false`、未执行组无文件不误判缺失 `Ok=true`；不可枚举目录在 Linux 因权限可被穿透读取，不可靠模拟，标 **SKIP** 并保留 Windows 专用验证项。静态检查 py 新增 B3c 断言：目录不存在/枚举失败/空目录阻断、枚举不使用 `SilentlyContinue`、缺失/重复/未知分组阻断、主脚本按 `ExecutedGroups.Keys` 传清单、回归覆盖八类用例。AST 对主脚本、公共模块、回归脚本三文件解析，0 parse errors；行为回归 PASS=69 / FAIL=0 / SKIP=4（EXIT=0）。原始输出见 `docs/stage2d-impl_G0-Windows隔离验证脚本_静态检查.txt`。
- **仍未覆盖（环境阻断 / 未验证，不计通过）**：Windows 实跑全部分组与路径/盘符/Unicode、文件锁/占用/原子替换/DB 关闭、权限与真实 Junction/Symlink 行为、SQLite 并发、PySide6 启动信号关闭、临时目录残留、检查→处置窗口间外部竞态替换等兼容性，均无实测证据；Linux 侧静态/AST/模拟回归不冒充 Windows 实测。Junction（Windows 专有）、不可枚举/类型未知、处置前窗口竞态替换、目录不可枚举四类用例标 SKIP，由静态规则与代码审查覆盖，不伪造通过。
- **边界确认**：未连云盘 / 未用真实凭据 / 未触正式书库 / 未执行上传下载删除覆盖迁移 / 未解除 fail-closed / 未改 D5/D6 规则 / 未放宽测试 / 未新增 D8 / 未部署；未恢复自动递归删除。UV-10 / D5-2 / UV-7 / C1–C4 等既有挂账继续保留。停在待 ChatGPT 独立复核状态；复核通过前不让用户运行有待复核的脚本，不宣布 G0 通过，不进入 G1/G2/G3。

### 6.0m Windows 验证脚本第七轮整改：结果状态与退出码语义一致性校验（基线 `dfddb04`，复核对象第六轮主提交 `39c6b96`，仅改验证脚本与检查工具，不改业务源码/测试）

- **本轮定位**：ChatGPT 独立复核第六轮部分通过——目录及分组完整性检查已通过，但结果状态与退出码的语义一致性仍未验证。本轮只修这一个点：`Read-RoundResults` 此前只检查 `status`、`exit_code` 字段存在且非空，未校验合法值与相互关系。本轮只改 `scripts/` 下验证脚本、公共模块、回归脚本与检查工具，`src/ncm2/`、`tests/` 零改动。整改通过仍只代表验证工具准备完成，不代表 Windows 实测通过，不代表 G0 通过。
- **本轮源码/测试改动**：`src/ncm2/` 零改动；`tests/` 零新增、零放宽、零改写；既有断言与 D5/D6 安全规则未动；第六轮目录枚举与分组完整性、第五轮取消自动递归清理的安全策略原样保留，未恢复任何自动删除。
- **整改一 · 状态枚举与退出码类型校验**：
  1. 模块 `Read-RoundResults` 校验 `status` 仅允许 `passed`/`failed`/`blocked`，未知状态记入错误；`exit_code` 必须为整数类型（int/long/int64），字符串、浮点、空值等非整数类型记入类型非法错误。
  2. 状态与退出码一致性按主脚本实际规则核对：`passed` 退出码必须为 0；`failed` 必须非零（明确表示测试失败）；`blocked` 退出码必须为 -1（阻断记录规则）；状态与退出码矛盾记入明确错误。
- **整改二 · 汇总复核与失败结果保留**：
  1. 模块返回 `HasFailedOrBlocked` 标记，扫描有效结果集中是否存在 `failed`/`blocked`；主脚本汇总段据此复核，不只依赖内存中的 `OverallFailed`。
  2. 合法的 `failed`/`blocked` 结果保留在结果集（不当作 JSON 损坏静默丢弃），但整体不得通过；未知状态、类型非法、矛盾、字段缺失等不可信结果不进有效结果集并阻断汇总；任何失败、阻断或状态不可信都不生成 `overall_passed=true`。
- **回归与静态检查**：回归脚本保留第六轮已通过的目录、分组、RunId、重复、未知分组、旧结果隔离及既有链接/身份/结构用例；新增 R1d 状态/退出码九类用例——`passed/0`、`failed/非零`、`blocked/-1` 合法保留；`passed/非零`、`failed/0`、未知 `status`、字符串 `exit_code`、缺 `exit_code` 均 `Ok=false` 阻断；合法 failed/blocked 保留在结果集，`HasFailedOrBlocked` 与内存标志解耦。静态检查 py 新增 B3d 断言：状态枚举、退出码整数类型、状态-退出码一致性、`HasFailedOrBlocked` 返回、主脚本复核结果集 failed/blocked、回归覆盖九类用例。AST 对主脚本、公共模块、回归脚本三文件解析，0 parse errors；行为回归 PASS=87 / FAIL=0 / SKIP=4（EXIT=0）。原始输出见 `docs/stage2d-impl_G0-Windows隔离验证脚本_静态检查.txt`。
- **仍未覆盖（环境阻断 / 未验证，不计通过）**：Windows 实跑全部分组与路径/盘符/Unicode、文件锁/占用/原子替换/DB 关闭、权限与真实 Junction/Symlink 行为、SQLite 并发、PySide6 启动信号关闭、临时目录残留、检查→处置窗口间外部竞态替换等兼容性，均无实测证据；Linux 侧静态/AST/模拟回归不冒充 Windows 实测。Junction（Windows 专有）、不可枚举/类型未知、处置前窗口竞态替换、目录不可枚举四类用例标 SKIP，由静态规则与代码审查覆盖，不伪造通过。
- **边界确认**：未连云盘 / 未用真实凭据 / 未触正式书库 / 未执行上传下载删除覆盖迁移 / 未解除 fail-closed / 未改 D5/D6 规则 / 未放宽测试 / 未新增 D8 / 未部署；未恢复自动递归删除。UV-10 / D5-2 / UV-7 / C1–C4 等既有挂账继续保留。停在待 ChatGPT 独立复核状态；复核通过前不让用户运行有待复核的脚本，不宣布 G0 通过，不进入 G1/G2/G3。

### 6.0n Windows 验证脚本第八轮整改：封闭 failed 与 blocked 退出码重叠 + 越界整数安全阻断（基线 `709ebd1`，仅改验证脚本与检查工具，不改业务源码/测试）

- **本轮定位**：ChatGPT 独立复核第七轮部分通过——自动删除取消、JSON 错误阻断、目录与分组完整性、状态/退出码语义已过；但 `Read-RoundResults` 旧规则允许 `status=failed` 配 `exit_code=-1`，与 `blocked` 专用退出码 -1 重叠；且未约束退出码安全整数范围，超大整数收窄到 `int` 存在 OverflowException 中断汇总的风险。本轮只修这一个点，`src/ncm2/`、`tests/` 零改动。整改通过仍只代表验证工具准备完成，不代表 Windows 实测通过，不代表 G0 通过。
- **本轮源码/测试改动**：`src/ncm2/` 零改动；`tests/` 零新增、零放宽、零改写；既有断言与 D5/D6 安全规则未动；第七轮目录/分组/RunId/重复/未知/旧结果隔离、第五轮取消自动递归清理策略原样保留，未恢复任何自动删除。主脚本汇总复核段（第七轮接入的 `HasFailedOrBlocked`）本轮未改动。
- **整改 · 状态与退出码严格不重叠**：
  1. `passed` 退出码必须为整数 0；`failed` 退出码必须为正整数(>0)；`blocked` 退出码必须为整数 -1；其余组合（含 `failed/-1`、`failed/0`、`blocked/非-1`）一律记入明确错误，结果完整性检查失败，整体不得通过。
  2. 退出码先判 int 安全范围（`[int]::MinValue`..`[int]::MaxValue`）再收窄到 `int`；越界整数明确记入"超出安全整数范围"错误并阻断，不触发类型转换 OverflowException，汇总流程不因此意外中断；字符串/浮点/空值仍记类型非法。
- **回归与静态检查**：回归脚本保留第七轮 R1d 及 R1/R1b/R1c 全部状态、类型、结果集、分组完整性用例；新增 R1e 用例——`passed/0`、`failed/1`、`failed/2` 合法（failed/blocked 计入 `HasFailedOrBlocked` 整体失败）；`failed/-1`、`failed/0`、`blocked/1`、越界整数 `9999999999` 均 `Ok=false` 阻断，越界用例函数正常返回结果对象。静态检查 py 断言更新为严格规则文案，并新增安全整数范围/越界阻断、R1e 不重叠与越界用例覆盖断言。AST 对主脚本、公共模块、回归脚本三文件解析，0 parse errors；行为回归 PASS=98 / FAIL=0 / SKIP=4（EXIT=0）。原始输出见 `docs/stage2d-impl_G0-Windows隔离验证脚本_静态检查.txt`。
- **仍未覆盖（环境阻断 / 未验证，不计通过）**：Windows 实跑全部分组与路径/盘符/Unicode、文件锁/占用/原子替换/DB 关闭、权限与真实 Junction/Symlink 行为、SQLite 并发、PySide6 启动信号关闭、临时目录残留、检查→处置窗口间外部竞态替换等兼容性，均无实测证据；Linux 侧静态/AST/模拟回归不冒充 Windows 实测。Junction（Windows 专有）、不可枚举/类型未知、处置前窗口竞态替换、目录不可枚举四类用例标 SKIP，由静态规则与代码审查覆盖，不伪造通过。
- **边界确认**：未连云盘 / 未用真实凭据 / 未触正式书库 / 未执行上传下载删除覆盖迁移 / 未解除 fail-closed / 未改 D5/D6 规则 / 未放宽测试 / 未新增 D8 / 未部署；未恢复自动递归删除。UV-10 / D5-2 / UV-7 / C1–C4 等既有挂账继续保留。停在待 ChatGPT 独立复核状态；复核通过前不让用户运行有待复核的脚本，不宣布 G0 通过，不进入 G1/G2/G3。

### 6.0o G0 Windows 隔离实测准备与交付（第九轮：仅准备材料，不改脚本/业务源码/测试）

- **本轮定位**：第八轮源码复核通过后，尚未进行 Windows 实测。本轮只整理面向普通用户的隔离验证准备材料（操作说明、检查清单、异常与现场保留、安全边界、工具文件清单、结果回传说明、交付报告、附件包 ZIP），推送固定版本供 ChatGPT 独立复核。本轮**不运行** Windows 主验证脚本、不让用户运行、不宣布 G0 通过、不进入 G1。
- **本轮源码/测试改动**：`src/ncm2/` 零改动；`tests/` 零新增、零放宽、零改写；第九轮准备材料时四个 `scripts/` 验证工具脚本未改动，字节/哈希固定于第八轮版本（`Run-WindowsVerify.ps1` 27732 / `verify_common.ps1` 22075 / `test_windows_verify_isolation.ps1` 44937 / `check_windows_script_static.py` 21444）；路径规则修复后当前指纹见 §6.14b。第五轮取消自动递归清理、RootId/RunId 分离、目录与分组完整性、状态/退出码严格规则、failed/blocked 不重叠与越界阻断等既有结论原样保留。
- **材料与脚本一致性核对**：操作说明中的 Windows 10/11、PowerShell 5.1/7.x（不强制 7.4.6）、预装 Git/Python、venv/依赖/pytest 脚本自准备、无需管理员、≥2GB 磁盘建议、GitHub 连通性检查、参数表（`-BaselineSha/-RepoUrl/-WorkRoot/-ReuseRepo/-KeepOnFailure/-StopOnFirstFailure/-CleanupOnSuccess/-PytestVersion`）、退出码 0/1/2/3/4/5/6、分组 G0–G5、环境变量 `NCM2_DATA_DIR/QT_QPA_PLATFORM/PYTHONPATH` 与 5 个被清除凭据变量，均与磁盘脚本逐项核对一致。
- **静态检查（本轮允许）**：AST 三文件 0 parse errors；Python 静态规则 0 FAIL；行为回归 PASS=98 / FAIL=0 / SKIP=4（EXIT=0）；分组测试文件数 87。Linux 静态/AST/模拟回归不冒充 Windows 实测。
- **交付物**：`docs/windows-verify-delivery/` 下 7 份文档 + `完整附件包.zip`（6 份操作文档 + 4 脚本；交付报告与 ZIP 单独交付，不进 ZIP 避免自引用哈希循环）。附件本地字节/SHA-256、GitHub Raw、HTTP 状态、逐字节匹配与上传记录见 §6.15 及交付报告附件核对表。
- **仍未覆盖（不计通过）**：Windows 本机实跑、真实 Junction/Symlink 行为、文件锁/占用/原子替换/DB 关闭、SQLite 并发、PySide6 启动信号关闭、临时目录残留、检查→处置窗口竞态替换等，均无实测证据。
- **边界确认**：未连云盘 / 未用真实凭据 / 未触正式书库 / 未执行上传下载删除覆盖迁移 / 未解除 fail-closed / 未改 D5/D6 / 未恢复自动递归删除 / 未部署；UV-10 / D5-2 / UV-7 / C1–C4 挂账继续保留。停在待 ChatGPT 独立复核状态；复核通过前不让用户运行有待复核的脚本，不宣布 G0 通过，不进入 G1/G2/G3。

### 6.1 提交链与 Raw 核验（连续父子，未改写历史）

| 笔 | 类型 | 完整 SHA | 父 SHA | numstat | Raw 核验 |
|---|---|---|---|---|---|
| 1 | G0 现状核查台账（仅文档） | `1fa86867b7daf0dd81adf8e58f87eb39af05af75` | `85042b70f81326a5c82c6da990e2e6bf3291c47b` | 1 文件，+220 / −0 | 见笔 1 Raw（初版 24603 字节） |
| 2 | 台账校准 + UV-6 取证（仅文档） | `ae4e921c2ab6b34f01276dbd560c6866a9692ee3` | `1fa86867b7daf0dd81adf8e58f87eb39af05af75` | 1 文件，+21 / −18 | 远端 Raw 26708 字节，sha256 与本地 `c73fe10e2f37974560d9d74747e0e9d0020533f093c6d09e3c92a5fdd23cbbc2` 双匹配 |
| 3 | 台账回填提交链与 Raw 核验（仅文档） | `c184bf7dd99d4c3fa48086ac15653b26f8ed3329` | `ae4e921c2ab6b34f01276dbd560c6866a9692ee3` | 1 文件，+12 / −1 | 远端 Raw 27800 字节，sha256 与本地 `e8b004b4671d9861f64d8d1996e6865eb91e031d8a083f45cda93becb242ca4a` 双匹配 |
| 5 | 第二笔源码（D5-6 + D5-9） | `45260d318954fce6e83e1f0e6dd007ab643d7967` | `c2b796c1660b8f58342d753ada464f976abf46c6` | 4 文件，+72 / −8（base.py 3/0；delete_model.py 7/3；delete_service.py 49/2；entry_point.py 13/3） | Raw 见 §6.2 源码链接 |
| 6 | 第二笔测试（D5-6 4 + D5-9 5 + D5-10 4） | `6fb7d102ff1e04ce80113209d4b67aeab4b547b9` | `45260d318954fce6e83e1f0e6dd007ab643d7967` | 3 文件，+787 / −0（d5_10 250/0；d5_6 303/0；d5_9 234/0） | Raw 见 §6.2 测试链接 |
| 7 | 第二笔台账 + 证据文件（仅文档） | `34f6a590fbd4305fd09409acef4499c8d3c05fad` | `6fb7d102ff1e04ce80113209d4b67aeab4b547b9` | 3 文件，+299 / −12（diff 176/0；result 38/0；台账 85/12） | 远端 Raw 38728 字节，sha256 `4c12624a434535339e40bfa9fe13716b65d993d8a18019a683cc65e8501b166b` 双匹配（笔 7 版本） |
| 8 | 台账回填笔（仅文档） | `f7c3e79fa1a8ed8c5ecdd8d9a03fd013df11fca2` | `34f6a590fbd4305fd09409acef4499c8d3c05fad` | 1 文件，+7 / −5 | 回填笔 7 SHA / numstat / Raw；台账自身哈希不回填 |
| 9 | 台账 §5 补充（仅文档） | `3f7c33bd75060a45a8520daa85d1087284c25445` | `f7c3e79fa1a8ed8c5ecdd8d9a03fd013df11fca2` | 1 文件，+3 / −0 | 补 D5-2 阻断行与生产写路径 fail-closed 总声明 |
| 10 | 第三轮源码（D5-6 空版本身份 fail-closed + D5-10 早退留痕） | `ef9509447220dc59e8f47bbce81409164699f53e` | `aaa98737784ed6f0df8673d47faa2d61d087acca` | 3 文件，+37 / −19（delete_model.py 5/1；delete_service.py 20/14；writer.py 12/4） | Raw 见 §6.2 第三轮源码链接 |
| 11 | 第三轮测试（D5-6 反例 + D5-9 三分支 + D5-10 四查） | `ba0b91a96fb3021249d198db699ed1f5fd6bc9be` | `ef9509447220dc59e8f47bbce81409164699f53e` | 5 文件，+344 / −10（d7_e3 6/4；d7_f3 2/1；d5_10 45/2；d5_6 87/3；d5_9_grant_only 204/0） | Raw 见 §6.2 第三轮测试链接 |
| 12 | 第三轮台账 + 证据文件（仅文档） | `d4411656073ba1843e8495f6b1f3a3198fe4a8e3` | `ba0b91a96fb3021249d198db699ed1f5fd6bc9be` | 3 文件，+717 / −0（diff 606/0；result 40/0；台账 71/0） | Raw 见 §6.3 笔 12 链接 |
| 13 | 第三轮台账回填笔（仅文档） | `b8759c2e28ee301b9cef1ae701f98e5b30f283be` | `d4411656073ba1843e8495f6b1f3a3198fe4a8e3` | 1 文件，+5 / −5 | 回填笔 12 SHA / numstat / Raw；台账自身哈希不回填 |
| 14 | 第四轮台账 + 核定证据（仅文档） | `5a17f34bd577c1db2f0cbc0c64d008aa33de0d51` | `b8759c2e28ee301b9cef1ae701f98e5b30f283be` | 2 文件，+142 / −4（result 25/0；台账 117/4） | Raw 见 §6.4 |
| 15 | 第四轮台账回填笔（仅文档） | `999cdf34215194ddc52017545d5af47dbd944b76` | `5a17f34bd577c1db2f0cbc0c64d008aa33de0d51` | 1 文件，+5 / −4 | 回填笔 14 SHA / numstat / Raw；台账自身哈希不回填 |
| 16 | 第四轮台账回填笔（落库笔 15 自身统计文字，仅文档） | `676b8f6da3f5bd87d6f6609d2001f8cf04e055f8` | `999cdf34215194ddc52017545d5af47dbd944b76` | 1 文件，+1 / −1 | 文字回填落库；自身哈希不回填 |
| 17 | 第四轮台账回填笔（补登回填链，仅文档） | `aaac22c6c68e58ae882fc4f48eecd051c72b8d3a` | `676b8f6da3f5bd87d6f6609d2001f8cf04e055f8` | 1 文件，+1 / −0 | 补登笔 16 行；落库笔自身哈希不回填 |
| 18 | 第五轮规格文档 + 结果摘存 + 台账（仅文档） | `24a1e01c54ea0f7dab920d610a1329991f2b20b8` | `2c6953e7f1c07b012bcd314cfbdd600724d27b7e` | 3 文件，+317 / −2（规格 253/0；result 25/0；台账 39/2） | Raw 见 §6.5 |
| 19 | 第五轮台账回填笔（仅文档） | `da5bee35b511bec6e58aa7efecb735188870065b` | `24a1e01c54ea0f7dab920d610a1329991f2b20b8` | 1 文件，+5 / −5 | 回填笔 18 SHA / numstat / Raw；台账自身哈希不回填 |
| 20 | G0 Windows 隔离验证环境阻断取证（仅文档） | `3541e763b52e1e92367bcb13d62bdbf658b5ce78` | `1be266b65994f04c499dcf83f216d40d58144ac5` | 2 文件，+157 / −0（记录 142/0；台账 15/0） | Raw 见 §6.6；Windows 侧未实跑，不计通过 |
| 21 | 笔 20 台账回填笔（仅文档） | `07b9bbdf322a7b421ec15c0be1871eb72fe11be8` | `3541e763b52e1e92367bcb13d62bdbf658b5ce78` | 1 文件，+16 / −0（台账 16/0） | 回填笔 20 SHA / numstat / Raw；台账自身哈希不回填 |
| 22 | G0 Windows 验证脚本工具准备（脚本 + 说明 + 静态检查 + 台账 6.0g；不改源码/测试） | `41a30bfb2c8bde42930374f0d18cbd347c80210e` | `07b9bbdf322a7b421ec15c0be1871eb72fe11be8` | 5 文件，+787 / −0（说明 129/0；静态检查 23/0；台账 26/0；ps1 486/0；check py 123/0） | Raw 见 §6.7；Linux 静态检查未冒充 Windows 实测 |
| 24 | G0 Windows 脚本第二轮整改（隔离/完整性/清理边界 + 回归脚本 + 静态检查更新 + 台账 6.0h；不改源码/测试） | `61a4c279e262395dc850fc8555bcbbf4b0e02964` | `b4612fc7e50c357f77d94f96c55d5845f379e76d` | 6 文件，+690 / −170（说明 74/35；静态检查 27/6；台账 27/0；ps1 262/79；check py 140/50；回归 ps1 160/0） | Raw 见 §6.8；AST 0 错误、行为回归通过，未冒充 Windows 实测 |
| 26 | G0 Windows 脚本第三轮整改（公共模块 + 递归链接防护 + 真实函数回归 + 静态检查/说明/台账 6.0i；不改源码/测试） | `b89bd6eeefef395c278ef593c5af3a2a93390018` | `017db0f9ace7a641e4164d2a2388916db0ae0d0f` | 7 文件，+630 / −218（说明 17/10；静态检查 79/6；台账 38/0；ps1 31/119；check py 40/8；回归 ps1 240/85；公共模块 222/0） | Raw 见 §6.9；AST 三文件 0 错误、回归 PASS=29/FAIL=0/SKIP=3，未冒充 Windows 实测 |
| 28 | G0 Windows 脚本第四轮整改（全后代二次复核 + RootId/RunId 分离 + 公共汇总函数真实回归 + 静态检查/说明/台账 6.0j；不改源码/测试） | `94a6df240b1da9cc622aa101c3f3c8781e80441d` | `f949ab389e91c1f1540495c59030e59e2e42a50b` | 7 文件，+360 / −125（说明 25/13；静态检查 39/16；台账 35/0；ps1 24/21；check py 33/11；回归 ps1 103/44；公共模块 101/20） | Raw 见 §6.10；AST 三文件 0 错误、回归 PASS=42/FAIL=0/SKIP=3，未冒充 Windows 实测 |
| 29 | 第四轮台账回填笔（笔 28 SHA/numstat/Raw 双匹配值，仅文档） | `d27c206eb970b7e41fca1a2f7b4456c691ce21e5` | `94a6df240b1da9cc622aa101c3f3c8781e80441d` | 1 文件，+11 / −11 | 回填笔 28 SHA / numstat / Raw；台账自身哈希不回填 |
| 30 | G0 Windows 脚本第五轮整改（取消自动递归清理保留现场 + 结果读取完整性阻断 + 静态检查/说明/台账 6.0k；不改源码/测试） | `fc35e239e4bbd83f40111e0ce1da094fac57b9cb` | `d27c206eb970b7e41fca1a2f7b4456c691ce21e5` | 7 文件，+361 / −142（说明 24/22；静态检查 40/21；台账 39/0；ps1 39/19；check py 49/18；回归 ps1 78/23；公共模块 92/39） | Raw 见 §6.11；AST 三文件 0 错误、回归 PASS=52/FAIL=0/SKIP=3，未冒充 Windows 实测 |
| 31 | 第五轮台账回填笔（笔 30 SHA/numstat/Raw 双匹配值，仅文档） | `e9229ee73a3443fb3476840dd2d947f1b11bcb4a` | `fc35e239e4bbd83f40111e0ce1da094fac57b9cb` | 1 文件，+12 / −12 | 回填笔 30 SHA / numstat / Raw；台账自身哈希不回填 |
| 32 | 第五轮台账补登笔（补登回填链，仅文档） | `9848c172ed916cacc98bb7930a0696f34932c8e7` | `e9229ee73a3443fb3476840dd2d947f1b11bcb4a` | 1 文件，+1 / −1 | 补登笔 31 行；落库笔自身哈希不回填 |
| 33 | G0 Windows 脚本第六轮整改（目录枚举 fail-closed + 分组一一对应核对 + 回归 R1c + 静态检查/说明/台账 6.0l；不改源码/测试） | `39c6b96313697d4be14672bf0a21350c6c69d4d0` | `9848c172ed916cacc98bb7930a0696f34932c8e7` | 7 文件，+293 / −29（说明 6/2；静态检查 34/6；台账 38/0；ps1 4/3；check py 32/0；回归 ps1 101/5；公共模块 78/13） | Raw 见 §6.12；七文件远端 HTTP 200、字节/SHA-256 逐字节 MATCH；AST 三文件 0 错误、回归 PASS=69/FAIL=0/SKIP=4，未冒充 Windows 实测 |
| 34 | 第六轮台账回填笔（笔 33 SHA/numstat/Raw 双匹配值，仅文档） | `b2e5ac4396a6bc54385f1eb33781e54c25329452` | `39c6b96313697d4be14672bf0a21350c6c69d4d0` | 1 文件，+12 / −11 | 回填笔 33 SHA / numstat / Raw；台账自身哈希不回填 |
| 35 | 第六轮台账补登笔（补登回填链，仅文档） | `d560bf8c6172c1d6daff3fc5ef05a182efc762e2` | `b2e5ac4396a6bc54385f1eb33781e54c25329452` | 1 文件，+2 / −2 | 补登笔 34 行；落库笔自身哈希不回填 |
| 36 | 第六轮台账收尾补登笔（落库补登笔 35 自身 SHA/numstat，仅文档） | `dfddb0419c838bd232a031e068334ec153f96a15` | `d560bf8c6172c1d6daff3fc5ef05a182efc762e2` | 1 文件，+1 / −1 | 落库笔 35 自身哈希不回填 |
| 37 | G0 Windows 脚本第七轮整改（状态枚举/退出码整数类型/状态-退出码一致性校验 + 结果集复核 failed/blocked + 回归 R1d + 静态检查/说明/台账 6.0m；不改源码/测试） | `3f631cbe03d688421b3d7367f06cadb76e740fc3` | `dfddb0419c838bd232a031e068334ec153f96a15` | 7 文件，+224 / −14（说明 3/1；静态检查 32/6；台账 39/0；ps1 5/3；check py 25/0；回归 ps1 81/2；公共模块 39/2） | Raw 见 §6.13；七文件远端 HTTP 200、字节/SHA-256 逐字节 MATCH；AST 三文件 0 错误、回归 PASS=87/FAIL=0/SKIP=4，未冒充 Windows 实测 |
| 38 | 第七轮台账回填笔（笔 37 SHA/numstat/Raw 双匹配值，仅文档） | `31e1ec31b10061d8434c0140873802c2874a90f2` | `3f631cbe03d688421b3d7367f06cadb76e740fc3` | 1 文件，+13 / −13 | 回填笔 37 SHA / numstat / Raw；台账自身哈希不回填 |
| 39 | 第七轮台账补登笔（补登回填链，仅文档） | `19c12148386cac64f67290e6418903ade9d7269d` | `31e1ec31b10061d8434c0140873802c2874a90f2` | 1 文件，+2 / −2 | 补登笔 38 行；落库笔自身哈希不回填 |
| 40 | 第七轮台账收尾补登笔（落库补登笔 39 自身 SHA/numstat，仅文档） | `f7cdcf0d01b31c1dfb468ac5d762725a3a016437` | `19c12148386cac64f67290e6418903ade9d7269d` | 1 文件，+2 / −2 | 落库笔 39 自身哈希不回填 |
| 41 | G0 Windows 脚本第八轮整改（failed/blocked 退出码严格不重叠 + 越界整数安全阻断 + R1e 回归 + 静态检查/说明/台账 6.0n；不改源码/测试） | `156bdffb2c260262b1d237b70bd8f93630f7567e` | `709ebd180b8a6a395397a73966213fa73d203a87` | 6 文件，+145 / −34（说明 3/3；静态检查 24/10；台账 34/0；check py 14/9；回归 ps1 50/5；公共模块 20/7） | Raw 见 §6.14；六文件远端 HTTP 200、字节/SHA-256 逐字节 MATCH；AST 三文件 0 错误、回归 PASS=98/FAIL=0/SKIP=4，未冒充 Windows 实测 |
| 42 | 第八轮台账回填笔（笔 41 SHA/numstat/Raw 双匹配值，仅文档） | `b7a79066bafc878c99c27c2ee296c444830e32d3` | `156bdffb2c260262b1d237b70bd8f93630f7567e` | 1 文件，+12 / −12 | 回填笔 41 SHA / numstat / Raw；台账自身哈希不回填 |
| 43 | 第八轮台账补登笔（补登回填链，仅文档） | `c8fd7846f86d9275f567932c8cb6e5644a0e36d2` | `b7a79066bafc878c99c27c2ee296c444830e32d3` | 1 文件，+2 / −2 | 补登笔 42 行；落库笔自身哈希不回填 |
| 44 | 第八轮台账收尾补登笔（落库补登笔 43 自身 SHA/numstat，仅文档） | `5084e0e44284af46595dc256c7157e5698f0f63e` | `c8fd7846f86d9275f567932c8cb6e5644a0e36d2` | 1 文件，+2 / −2 | 落库笔 43 自身哈希不回填 |
| 45 | G0 Windows 实测准备交付（7 份交付文档 + 附件包 ZIP + 台账 6.0o；不改脚本/源码/测试） | `1b499241aa88dac5cf937ed4cfa4baf9fb290d22` | `9cd33bb3f2fdb989e1cc7c7018622b980a5ef90c` | 8 文件，文本 +641 / −0（台账 34/0；操作说明 207/0；回传说明 54/0；异常停止 111/0；检查清单 55/0；安全边界 50/0；文件清单 69/0；交付报告 125/0）+ 1 二进制 ZIP | Raw 见 §6.15；十二文件远端 HTTP 200、字节/SHA-256 逐字节 MATCH；AST 三文件 0 错误、回归 PASS=98/FAIL=0/SKIP=4，未冒充 Windows 实测 |
| 46 | 第九轮台账/报告回填笔（笔 45 SHA/numstat/Raw 双匹配值落库，仅文档） | `7123c856a0789b321a4433af60ad9af7e431c237` | `1b499241aa88dac5cf937ed4cfa4baf9fb290d22` | 2 文件，台账 13/13、报告 16/15 | 回填笔 45 SHA/numstat/Raw；台账与报告自身哈希不回填 |
| 47 | 第九轮附件上传状态补登笔（落库 12 项附件已上传对话及上传核对表，仅文档） | `8a1109e0d984b15d3ca8ee58fde53259c55a6f8b` | `7123c856a0789b321a4433af60ad9af7e431c237` | 2 文件，台账 3/1、报告 12/12 | 补登笔 46 行；落库笔自身哈希不回填 |
| 48 | 第九轮收尾补登笔（落库笔 47 自身 SHA/numstat 与最终 Raw 链接，仅文档） | `fb9364fd7d7b2a2105018b079e65ccf16501ee36` | `8a1109e0d984b15d3ca8ee58fde53259c55a6f8b` | 2 文件，台账 2/2、报告 1/1 | 落库笔 47 自身哈希不回填 |
| 49 | 第十轮交付记录修正（区分主交付/回填/补登/收尾/最终 HEAD，报告自身 Raw 指向最终 HEAD；仅文档，不改脚本/源码/测试） | `ed54ec9536efccdca5e0dc22d421c57a0d76762f` | `2bc00b2af0b6d69664a1747ef5e6c4916912c0ff` | 2 文件，台账 26/0、报告 24/9 | Raw 见 §6.16；报告 HEAD 版远端 200、字节/SHA-256 逐字节 MATCH；未执行 Windows 主验证脚本 |
| 50 | 第十轮台账回填与报告版本口径收口（报告自身版本以台账 §6.16 为准；仅文档） | `f1432242108da606b846e6018e298a06769405ba` | `ed54ec9536efccdca5e0dc22d421c57a0d76762f` | 2 文件，台账 4/4、报告 7/6 | 报告最新版 14760 / `c92283f1…`，远端 200 MATCH；台账自身哈希不回填 |
| 51 | 第十轮台账回填（§6.16 报告最终字节/SHA/Raw 与链表；仅台账） | `dd1bc6fa2fb0255350e3128d0b620df13c44e7e9` | `f1432242108da606b846e6018e298a06769405ba` | 1 文件，台账 4/3 | 报告 Raw 基址落最终 HEAD；台账自身哈希不回填 |
| 52 | 第十轮台账报告 Raw 基址落最终 HEAD（仅台账） | `1f7cd63a85332ed07b6b91709c0f1e4041b507c9` | `dd1bc6fa2fb0255350e3128d0b620df13c44e7e9` | 1 文件，台账 3/2 | 报告 blob 不变（14760 / `c92283f1…`）；台账自身哈希不回填 |
| 53 | 第十轮台账 §6.16 回填 12 项附件上传清单；报告 Raw 基址落最终 HEAD（仅台账） | `50a498cc0ce9c9ab6eec17c9ec2f14b8330f3af0` | `1f7cd63a85332ed07b6b91709c0f1e4041b507c9` | 1 文件，台账 20/2 | 报告 blob 不变；12 附件已上传对话；台账自身哈希不回填 |
| 54 | 第十轮台账报告 Raw 基址落最终 HEAD（仅台账） | `2e547716c2647ae5dbc840ff37fd62d92d6ea234` | `50a498cc0ce9c9ab6eec17c9ec2f14b8330f3af0` | 1 文件，台账 3/2 | 历史中间版本 50a498cc 不再冒充当前 HEAD；台账自身哈希不回填 |
| 55 | 第十一轮报告链补全至当前 HEAD、台账标注历史中间版本（仅文档） | `18d0b50064c2a8f3c9565a4f859f2f309c1555b4` | `2e547716c2647ae5dbc840ff37fd62d92d6ea234` | 2 文件，台账 12/6、报告 13/8 | 历史中间版本；台账自身哈希不回填 |
| 56 | 第十一轮报告链追溯台账、台账报告版本口径收口（报告入库提交） | `33b75776e35ea88e6992176833905a08f7d3b7f3` | `18d0b50064c2a8f3c9565a4f859f2f309c1555b4` | 2 文件，台账 6/5、报告 3/2 | 报告最新版 15949 / `1dd39daf…`，远端 200 MATCH；报告固定 Raw 笔 56，非仓库 HEAD；台账自身哈希不回填 |
| 57 | 第十一轮台账回填报告上传链接（仅台账，报告入库后） | `ed33a23fc1b2e73fe6573ca12cbcfcf105ca0fec` | `33b75776e35ea88e6992176833905a08f7d3b7f3` | 1 文件，台账 1/1 | 台账回填提交，不含报告变更；台账自身哈希不回填 |
| 58 | 第十一轮台账报告 Raw 基址落 main（仅台账，当前 main HEAD） | `b3aed73669b0003efbdfd46df406fbe03916fe65` | `ed33a23fc1b2e73fe6573ca12cbcfcf105ca0fec` | 1 文件，台账 1/1 | 父提交为笔 57；报告 blob 不变（15949 / `1dd39daf…`）；台账自身哈希不回填 |
| 59 | G0 路径规则修复：WorkRoot 边界判断放行默认 TEMP 专用目录（仅脚本，不改业务源码/测试） | `f39a928638980e9bee39c36760ade4ba16c9beaf` | `a92fa157a215260d76a914da4f7f8ec166b2c829` | 2 文件，公共模块 44/15、回归 ps1 44/0 | 四脚本指纹见 §6.14b 历史笔 59；Linux 隔离内 AST 0 错误、回归 PASS=103/FAIL=0/SKIP=4；未运行 Windows 主验证脚本 |
| 61 | G0 收紧 WorkRoot 放行范围：仅临时根下一层专用目录允许（仅脚本，不改业务源码/测试） | `97a080d8bf1c79174e1eca586ceee0546b28eb4d` | `d44b250b63cda905928d006d9852b39f0006a6fe` | 2 文件，公共模块 改、回归 ps1 改（+90 / −21） | 历史版本，已被笔 62 取代；指纹见 §6.14b 历史笔 61；Linux 隔离内 AST 0 错误、回归 PASS=111/FAIL=0/SKIP=4；未运行 Windows 主验证脚本 |
| 62 | G0 祖先路径链链接检查 + TEMP/TMP 重叠边界修正（仅脚本，不改业务源码/测试） | `bcacd20fd9571118cde7a37efe2110fc39456e66` | `006b87afffa05c37de312d4f40c4a54e7510db8d` | 3 文件，主脚本接入祖先链检查、公共模块 改、回归 ps1 改（+223 / −14） | 历史版本，已被笔 64 取代；指纹见 §6.14b 历史笔 62；Linux 隔离内 AST 三文件 0 错误、回归 PASS=122/FAIL=0/SKIP=6；未运行 Windows 主验证脚本 |
| 63 | G0 文档回填：祖先链检查与 TEMP/TMP 重叠边界口径、当前工具指纹（仅文档） | `42b23064f1b3db4f4745f43c5cdead2b81d2fec4` | `bcacd20fd9571118cde7a37efe2110fc39456e66` | 4 文件，台账 改、清单/安全边界/操作说明 改 | 历史文档笔；台账自身哈希不回填；Linux 回归 PASS=122/FAIL=0/SKIP=6；未运行 Windows 主验证脚本 |
| 64 | G0 祖先路径链四态身份判定：不可访问/身份不确定 fail-closed（仅脚本，不改业务源码/测试） | `087c252c5f477a7b93a2d1550cc6f090c103770f` | `0ba4d0d7ab57436f74e25eff6a21aa9f65a37edb` | 2 文件，公共模块 改、回归 ps1 改（+76 / −22） | 历史版本，已被笔 66 取代；指纹见 §6.14b 历史笔 64；Linux 隔离内 AST 三文件 0 错误、回归 PASS=127/FAIL=0/SKIP=8；未运行 Windows 主验证脚本 |
| 65 | G0 文档回填：祖先链四态口径、当前工具指纹 087c252、本轮回归留证（仅文档） | `871337af61be19f55be21bc465530ce2627f52e5` | `087c252c5f477a7b93a2d1550cc6f090c103770f` | 5 文件，台账 改、清单/安全边界/操作说明 改、静态日志 改 | 历史文档笔；台账自身哈希不回填；Linux 回归 PASS=127/FAIL=0/SKIP=8；未运行 Windows 主验证脚本 |
| 66 | G0 C10 异常分支真实回归：Presence/ReparseEntry 可选注入钩子，LinkType 读取纳入 fail-closed（仅脚本，不改业务源码/测试） | `bf5b5590cc16127e2a319f8a0a64d899d377ce83` | `a26f2d103db4722d75c6b4e466a2ee4110dce97d` | 2 文件，公共模块 改、回归 ps1 改（+206 / −14） | 历史版本，已被笔 68 取代；指纹见 §6.14b 历史笔 66；Linux 隔离内 AST 三文件 0 错误、回归 PASS=162/FAIL=0/SKIP=6；未运行 Windows 主验证脚本 |
| 67 | G0 文档回填：笔 66 工具指纹、四态异常口径、PASS=162 回归留证（仅文档，台账除外） | `4957ac0e43d337b446b91f1a22adf9c5e7418d86` | `bf5b5590cc16127e2a319f8a0a64d899d377ce83` | 4 文件，清单/安全边界/操作说明 改、静态日志 改 | 历史文档笔；台账自身哈希不回填；Linux 回归 PASS=162/FAIL=0/SKIP=6；未运行 Windows 主验证脚本 |
| 68 | G0 C10 兼容性与断言加固：PS5.1 平台判断兼容、ACL 精确恢复、keeper SHA-256 完整性断言（仅回归脚本，不改业务源码/测试/公共模块） | `1cbee587485e70b0c2a8a5a18737e55b95c4672e` | `a975422fcdba75a816ab5b9223ddaf08cf35ba56` | 1 文件，回归 ps1 改（+114 / −25） | 四脚本当前指纹见 §6.14b 笔 68；Linux 隔离内 AST 三文件 0 错误、回归 PASS=179/FAIL=0/SKIP=6；未运行 Windows 主验证脚本 |
| 69 | G0 文档回填：笔 68 工具指纹、平台兼容/ACL/keeper 口径、PASS=179 回归留证（仅文档，台账除外） | `ee8e13cfebb72ada0fc2bcda413e1b72d28fb8b8` | `1cbee587485e70b0c2a8a5a18737e55b95c4672e` | 3 文件，清单/操作说明 改、静态日志 改 | 交付文档与日志指纹随本笔入库；台账自身哈希不回填；Linux 回归 PASS=179/FAIL=0/SKIP=6；未运行 Windows 主验证脚本 |
| 71 | G0 W1 ACL 完整恢复：三层 ACL（原始/夹具/拒绝态）、构造/验证/恢复失败分类、恢复核验后清理测试目录、5.1 不读未定义 $IsWindows（仅回归脚本，不改业务源码/测试/公共模块） | `eb6fbbbc54044ed35d73fe784127e14cf27a7987` | `bd7e38b5eb0b15d03ea3d4f5904805eb04cc1b20` | 1 文件，回归 ps1 改（+93 / −34） | 四脚本当前指纹见 §6.14b 笔 71；Linux 隔离内 AST 三文件 0 错误、回归 PASS=179/FAIL=0/SKIP=6；未运行 Windows 主验证脚本 |
| 72 | G0 文档回填：笔 71 工具指纹、三层 ACL 恢复/失败分类口径、PASS=179 回归留证（仅文档，台账除外） | `f5735b11ec69a772df6aeca280310a220b30b69a` | `eb6fbbbc54044ed35d73fe784127e14cf27a7987` | 3 文件，清单/操作说明 改、静态日志 改 | 交付文档与日志指纹随本笔入库；台账自身哈希不回填；Linux 回归 PASS=179/FAIL=0/SKIP=6；未运行 Windows 主验证脚本 |
| 74 | G0 W1 ACL 状态时机拆分：attempted/applied 分步标记、两类故障替身回归（写后读失败/写异常状态不可确认）、Linux 清理可观察错误处理与删除后复查（仅回归脚本，不改业务源码/测试/公共模块） | `202591fec7fe9c61d5544b33a5187718b174677d` | `ca1c37225ddac8f75f1a0088746f68a58096f7f6` | 1 文件，回归 ps1 改 | 四脚本当前指纹见 §6.14b 笔 74；Linux 隔离内 AST 三文件 0 错误、回归 PASS=193/FAIL=0/SKIP=6；未运行 Windows 主验证脚本 |
| 75 | G0 文档回填：笔 74 工具指纹/状态时机与故障替身口径/PASS=193 回归留证（仅文档，台账除外） | `6db6bbe18341d2899c8534d3c208cc563fca3ab9` | `202591fec7fe9c61d5544b33a5187718b174677d` | 3 文件，清单/操作说明 改、静态日志 改 | 交付文档与日志指纹随本笔入库；台账自身哈希不回填；Linux 回归 PASS=193/FAIL=0/SKIP=6；未运行 Windows 主验证脚本 |
| 77 | G0 清单三未改脚本版本标注措辞修正（仅清单，避免与笔 74 主提交混淆） | `d284a064444861c7e15a533939feb1a2fb5d1f64` | `a7ededb7896ae2a13173763761f1988ad32bd173` | 1 文件，清单 改 | 文档自身哈希不回填；脚本指纹不变；Linux 回归沿用 PASS=193/FAIL=0/SKIP=6；未运行 Windows 主验证脚本 |
| 78 | G0 W1 三态分类互斥收口：Pass 需真实拒绝验证成功且原始 ACL 完整恢复并核验成功，生产调用处三态分流不重复计数，新增 Pass/恢复失败 Fail/未尝试 Skip 三态替身回归（仅回归脚本，不改业务源码/测试/公共模块） | `7d222a796e56952494b10e22e38a0c878210284f` | `3c7204fb80e30aaba130d75b1771d3537ec25576` | 1 文件，回归 ps1 改 | 四脚本当前指纹见 §6.14b 笔 78；Linux 隔离内 AST 三文件 0 错误、回归 PASS=206/FAIL=0/SKIP=6；未运行 Windows 主验证脚本 |
| 79 | G0 文档回填：笔 78 工具指纹/W1 三态互斥分类口径/PASS=206 回归留证（仅文档，台账除外） | `b2efaa22d6787990ee6d7e999ea83150fef26219` | `7d222a796e56952494b10e22e38a0c878210284f` | 3 文件，清单/操作说明 改、静态日志 改 | 交付文档与日志指纹随本笔入库；台账自身哈希不回填；Linux 回归 PASS=206/FAIL=0/SKIP=6；未运行 Windows 主验证脚本 |
| 80 | G0 W1 清理决策与 ACL 比对完整性：处置决策结合 Classified/OriginalSaved/Attempted/RestoreOk，合法 Skip 未触碰不追加恢复 FAIL、恢复失败不在清理分支重复计数、清理成败独立记录；Compare-AclRules 补 IsInherited；决策四情形与清理失败注入回归（仅回归脚本，不改业务源码/测试/公共模块） | `d76b967592760ce9677d01963a6eff3c1ada7765` | `9127167c201b6b5d8f664d364b9aae11cf206e12` | 1 文件，回归 ps1 改 | 四脚本当前指纹见 §6.14b 笔 80；Linux 隔离内 AST 三文件 0 错误、回归 PASS=217/FAIL=0/SKIP=6；未运行 Windows 主验证脚本 |
| 81 | G0 文档回填：笔 80 工具指纹/W1 清理决策与 IsInherited 口径/PASS=217 回归留证（仅文档，台账除外） | `3261ab0f0a1733bc395f3365bd8705ee190dfa0f` | `d76b967592760ce9677d01963a6eff3c1ada7765` | 3 文件，清单/操作说明 改、静态日志 改 | 交付文档与日志指纹随本笔入库；台账自身哈希不回填；Linux 回归 PASS=217/FAIL=0/SKIP=6；未运行 Windows 主验证脚本 |
| 82 | G0 清理决策矛盾态收口：未触碰只认 Attempted=false，OriginalSaved=false 但 Attempted=true 矛盾态 fail-closed 保留现场；生产分流抽 Invoke-W1ProductionFlow 可注入函数，回归与生产同一分支；六决策情形 + 四生产流集成回归（仅回归脚本，不改业务源码/测试/公共模块） | `19b8116057d6d60c299c4f13b93c36c38513e010` | `11a97556c11e8cac344b945ed30c3901370f1ff6` | 1 文件，回归 ps1 改 | 四脚本当前指纹见 §6.14b 笔 82；Linux 隔离内 AST 三文件 0 错误、回归 PASS=236/FAIL=0/SKIP=6；未运行 Windows 主验证脚本 |
| 83 | G0 文档回填：笔 82 工具指纹/清理决策矛盾态与生产分流集成回归口径/PASS=236 回归留证（仅文档，台账除外） | `b52ce43710d032d74f555f459e6d09e2a294a081` | `19b8116057d6d60c299c4f13b93c36c38513e010` | 3 文件，清单/操作说明 改、静态日志 改 | 交付文档与日志指纹随本笔入库；台账自身哈希不回填；Linux 回归 PASS=236/FAIL=0/SKIP=6；未运行 Windows 主验证脚本 |
| 84 | G0 Retain 最终状态收口：Retain 按最终实际状态判定（仅清理成功才 Retain=false，未执行/恢复失败/清理失败/复查仍存在一律 Retain=true）；抽共用记账 Invoke-W1ProductionTally（RecordGlobal 开关，回归只取增量不污染全局汇总）；F1-F5 三态计数增量与失败来源回归（仅回归脚本，不改业务源码/测试/公共模块） | `d2076edf4ec9a4df5d4d99d8fb1fe5c464c97339` | `2439601e4d263f7f0c585ce49ef3511767ed4d51` | 1 文件，回归 ps1 改 | 四脚本当前指纹见 §6.14b 笔 84；Linux 隔离内 AST 三文件 0 错误、回归 PASS=248/FAIL=0/SKIP=6；未运行 Windows 主验证脚本 |
| 85 | G0 文档回填：笔 84 工具指纹/Retain 最终状态与三态计数口径/PASS=248 回归留证（仅文档，台账除外） | `d75715a7f107786928bf6ad6954d80aef1a700ba` | `d2076edf4ec9a4df5d4d99d8fb1fe5c464c97339` | 3 文件，清单/操作说明 改、静态日志 改 | 交付文档与日志指纹随本笔入库；台账自身哈希不回填；Linux 回归 PASS=248/FAIL=0/SKIP=6；未运行 Windows 主验证脚本 |
| 86 | G0 Tally 生产记账开关启用：Invoke-W1ProductionTally 的 RecordGlobal 默认开启，生产调用实际写入全局 PASS/SKIP/FAIL，返回增量不重复叠加；回归显式 -RecordGlobal:$false 只取归类增量；补 T1-T5 生产/回归双模式全局计数差值回归（仅回归脚本，不改业务源码/测试/公共模块） | `a5c88c1cd9dffe0361fc1c06d800ea3a7dbf75c3` | `204e87f3ce094cdfec4c51d8afd325f06c3f9cad` | 1 文件，回归 ps1 改 | 四脚本当前指纹见 §6.14b 笔 86；Linux 隔离内 AST 三文件 0 错误、回归 PASS=250/FAIL=0/SKIP=6；未运行 Windows 主验证脚本 |
| 87 | G0 文档回填：笔 86 工具指纹/RecordGlobal 生产记账与双模式计数口径/PASS=250 回归留证（仅文档，台账除外） | `c3765a58e30498a38123822b05a92dc4a11004a6` | `a5c88c1cd9dffe0361fc1c06d800ea3a7dbf75c3` | 3 文件，清单/操作说明 改、静态日志 改 | 交付文档与日志指纹随本笔入库；台账自身哈希不回填；Linux 回归 PASS=250/FAIL=0/SKIP=6；未运行 Windows 主验证脚本 |
| 88 | G0 计数回滚收口：T1-T4 改为基线→注入→快照增量→只抵消注入票→再断言，断言产生的 PASS/FAIL 不被整体回滚清掉；抽 Undo-W1InjectedTally；补可开关（W1_TALLY_FAULT_SELFTEST=1）触发的反向自检 R1-R4，故意错误预期产生 FAIL 并保留进汇总、注入票抵消后不污染统计（仅回归脚本，不改业务源码/测试/公共模块/主脚本） | `10e2398569664a5410459af207b5169e2942c801` | `7194cb8e17d3c80f4a01c16429277d5600203807` | 1 文件，回归 ps1 改 | 四脚本当前指纹见 §6.14b 笔 88；Linux 隔离内 AST 三文件 0 错误、正常回归 PASS=260/FAIL=0/SKIP=6、退出 0；反向自检 FAIL=4（预期保留断言失败）、退出 1；未运行 Windows 主验证脚本 |
| 89 | G0 文档回填：笔 88 工具指纹/计数回滚与反向自检口径/PASS=260 与反向 FAIL=4 留证（仅文档，台账除外） | `e37b8674e481a8dc3d116e6c9805a944c4dc0b6f` | `10e2398569664a5410459af207b5169e2942c801` | 3 文件，清单/操作说明 改、静态日志 改 | 交付文档与日志指纹随本笔入库；台账自身哈希不回填；Linux 正常回归 PASS=260/FAIL=0/SKIP=6、反向自检 FAIL=4；未运行 Windows 主验证脚本 |
| 91 | G1 Windows 隔离实测环境阻断取证：会话仅一个 Linux Ubuntu 22.04 云主机，无真实 Win10/11、无 PS 5.1、无 Windows 命令/ACL/Junction 通道，环境阻断未实测；新增阻断记录文档，不改脚本/源码/测试/公共模块/主脚本 | `49936870ff29a552e628282db9ef3bb1d8bdfd99` | `c8689a46a32727b516dc71032e0bb6669082d1f9` | 1 文件，阻断记录 txt 新增 | 记录指纹/环境盘点/未实测项见 §6.17；Linux 隔离内对照正常 PASS=260/FAIL=0/SKIP=6、反向自检 FAIL=4；未运行 Windows 主验证脚本；未宣布 G0 通过、未进入正式启用 |

- 第二笔相对基线 `c2b796c`：源码仅上述 4 文件、测试仅上述 3 个新增文件；无既有测试断言改动；证据文件 2 个随台账笔入库。
- **下一笔候选（待本笔复核后推进，隔离内；受 2.1 可信链前置约束）**：
  1. UV-10：真实 HOME/OFFICE 权威提供者接线与端到端核验（**外部依赖**；第四轮核定确认当前无独立可信根，未就位前生产写路径保持 fail-closed；隔离内无法替代验收）。
  2. D5-2：待 UV-10 可信来源就位后，补入口生产形态只读查询的内部许可签发 / 凭证核验路径，归档取源纳入统一入口；配套生产形态 fail-closed 负向用例（取源零读取 + PERMISSION_DENIED 审计失败落库）。
  3. D5-10：UV-9 非阻断静态检查（import 扫描 / 绕过路径自动化巡检）C 类后续迭代。
  4. D5-6：多对象 / 重建对象集合摘要一致性随 D5-3 批量模型设计；真实远端版本身份字段接入随 2.7-B。
- **状态**：停在待 ChatGPT 独立复核；本笔不宣布 G0 通过、不宣布生产启用准备通过、不启动真实云端或正式书库操作。

### 6.2 第二笔 Raw 链接与本地双匹配值（推送后远端核验）

基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/`

**笔 5 源码（`45260d3`）**

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `src/ncm2/cloud/base.py` | 7274 | `4dd7ceb32cc4729624d7bf03fc5c19a7cc98b2dfae641086e7838b97134b689c` | `…/45260d318954fce6e83e1f0e6dd007ab643d7967/src/ncm2/cloud/base.py` |
| `src/ncm2/cloud/delete_model.py` | 6406 | `a0c7d7a7d04071b8f96c7fca1cb64e54e04319417287b30a23c5305dff8cd8d8` | `…/45260d318954fce6e83e1f0e6dd007ab643d7967/src/ncm2/cloud/delete_model.py` |
| `src/ncm2/cloud/delete_service.py` | 33531 | `411fae28569e362336bce7fd27d50e8bdbfea4c74725952691f0dd728a2d6828` | `…/45260d318954fce6e83e1f0e6dd007ab643d7967/src/ncm2/cloud/delete_service.py` |
| `src/ncm2/security/entry_point.py` | 58478 | `2ef9affa0242ce80bf4004ac2f9b409c9e063de47b7b48f95f78614035989efd` | `…/45260d318954fce6e83e1f0e6dd007ab643d7967/src/ncm2/security/entry_point.py` |

**笔 6 测试（`6fb7d10`）**

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `tests/test_g0_d5_6_delete_identity_recheck.py` | 11938 | `2af426676864c3f0c33b53a7c7f3355b5620b72bb1cc8e64f4e35117eb10a991` | `…/6fb7d102ff1e04ce80113209d4b67aeab4b547b9/tests/test_g0_d5_6_delete_identity_recheck.py` |
| `tests/test_g0_d5_9_empty_change_audit_events.py` | 8943 | `af63c68bc88d5ab6737d2257bbc74ddf5a34be958ff4146a79775510b1d68a8a` | `…/6fb7d102ff1e04ce80113209d4b67aeab4b547b9/tests/test_g0_d5_9_empty_change_audit_events.py` |
| `tests/test_g0_d5_10_write_bypass_four_check.py` | 10475 | `54666f923de975d731511307a5d323fe3fe6023788aa1deb57ac54165b2c0237` | `…/6fb7d102ff1e04ce80113209d4b67aeab4b547b9/tests/test_g0_d5_10_write_bypass_four_check.py` |

**笔 7 台账 + 证据（`34f6a59`）**

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `docs/G0_second_fix_full.diff` | 9138 | `7308124c3a59e8d621e6415b411fe2569f17276370826da3cadcae31b5d6926e` | `…/34f6a590fbd4305fd09409acef4499c8d3c05fad/docs/G0_second_fix_full.diff` |
| `docs/G0_second_pytest_result.txt` | 1886 | `b144b43a0cbe2970ce257e8c2536bfc1ffce0504ef155545d9471d721846cd38` | `…/34f6a590fbd4305fd09409acef4499c8d3c05fad/docs/G0_second_pytest_result.txt` |
| 本台账（笔 7 版本） | 38728 | `4c12624a434535339e40bfa9fe13716b65d993d8a18019a683cc65e8501b166b` | `…/34f6a590fbd4305fd09409acef4499c8d3c05fad/docs/stage2d-impl_G0-%E9%9A%94%E7%A6%BB%E6%94%B6%E5%8F%A3_%E7%8E%B0%E7%8A%B6%E6%A0%B8%E6%9F%A5%E4%B8%8E%E7%BC%BA%E5%8F%A3%E6%A0%B8%E5%AE%9A.md` |

> 注：笔 8 为回填笔（仅文档），台账自身字节 / sha256 以笔 7 版本为准；笔 8 不再回填自身哈希。

### 6.3 第三轮 Raw 链接与本地双匹配值（推送后远端核验）

基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/`

**笔 10 源码（`ef95094`）**

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `src/ncm2/cloud/delete_model.py` | 6674 | `b159add644685311cb82f6fd6b73b6cd8d9993cce9abd24568567df74dbd35e6` | `…/ef9509447220dc59e8f47bbce81409164699f53e/src/ncm2/cloud/delete_model.py` |
| `src/ncm2/cloud/delete_service.py` | 33808 | `b2220c9e70d1cc7016023003242384bf848481968a6298d2f3af3a20d17f178b` | `…/ef9509447220dc59e8f47bbce81409164699f53e/src/ncm2/cloud/delete_service.py` |
| `src/ncm2/library/writer.py` | 20221 | `0610a5f7b6099c2d7c1e6988a696c6221eff229f25eea6832172049b873899b9` | `…/ef9509447220dc59e8f47bbce81409164699f53e/src/ncm2/library/writer.py` |

**笔 11 测试（`ba0b91a`）**

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `tests/test_d7_e3_delete_service.py` | 57833 | `440e0e179c4a8d7acef0266a3cd2423617f2110f7a3233f550d19e9a7301dd5b` | `…/ba0b91a96fb3021249d198db699ed1f5fd6bc9be/tests/test_d7_e3_delete_service.py` |
| `tests/test_d7_f3_cloud_isolation_chain.py` | 15159 | `81c6faba7afd3042b474ef6f3562c38bd0caa6bc163816032063108e7c2da5dd` | `…/ba0b91a96fb3021249d198db699ed1f5fd6bc9be/tests/test_d7_f3_cloud_isolation_chain.py` |
| `tests/test_g0_d5_10_write_bypass_four_check.py` | 12740 | `e36a81620e6af06ebd7075de77e619193020b952efe6656dd01cdaaa9269c452` | `…/ba0b91a96fb3021249d198db699ed1f5fd6bc9be/tests/test_g0_d5_10_write_bypass_four_check.py` |
| `tests/test_g0_d5_6_delete_identity_recheck.py` | 15529 | `83f7a3ca1f59869fc18716d956cc183a3d91413f281f9a2368402567abac4990` | `…/ba0b91a96fb3021249d198db699ed1f5fd6bc9be/tests/test_g0_d5_6_delete_identity_recheck.py` |
| `tests/test_g0_d5_9_grant_only_deny_audit.py` | 7439 | `3709564f3f60fe397d34c956bf8dcea1dfaa7992caeaa956565b326d55bb83a9` | `…/ba0b91a96fb3021249d198db699ed1f5fd6bc9be/tests/test_g0_d5_9_grant_only_deny_audit.py` |

**笔 12 台账 + 证据（`d441165`）**

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `docs/G0_third_fix_full.diff` | 28802 | `31b4bd22e0be291293bc8b7f83243226c6191551bc47839c5522ad895c2f3ad9` | `…/d4411656073ba1843e8495f6b1f3a3198fe4a8e3/docs/G0_third_fix_full.diff` |
| `docs/G0_third_pytest_result.txt` | 2155 | `0804025468b09a170b91b7ca51be93253fd9ee0aca1dea2ec937a50ae8913cfb` | `…/d4411656073ba1843e8495f6b1f3a3198fe4a8e3/docs/G0_third_pytest_result.txt` |
| 本台账（笔 12 版本） | 51370 | `c4ea6b06a638a5610cb1769a456d183479a9cb56a92bdf489cb70983dcbcf227` | `…/d4411656073ba1843e8495f6b1f3a3198fe4a8e3/docs/stage2d-impl_G0-%E9%9A%94%E7%A6%BB%E6%94%B6%E5%8F%A3_%E7%8E%B0%E7%8A%B6%E6%A0%B8%E6%9F%A5%E4%B8%8E%E7%BC%BA%E5%8F%A3%E6%A0%B8%E5%AE%9A.md` |

### 6.4 第四轮 Raw 链接与本地双匹配值（推送后远端核验）

> 本轮无源码 / 测试改动，仅台账文档与结果摘存；无 `*_fix_full.diff`。

基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/`

**笔 14 台账 + 证据（`5a17f34bd577c1db2f0cbc0c64d008aa33de0d51`）**

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `docs/G0_fourth_pytest_result.txt` | 1776 | `868a0e962e51e2a830db84efc64b358e68f59d835e6decee4e349ea5a681cd1c` | `…/5a17f34bd577c1db2f0cbc0c64d008aa33de0d51/docs/G0_fourth_pytest_result.txt` |
| 本台账（笔 14 版本） | 65225 | `a307c3a11b9fab97166114d907c40692560bb77defcc18dd2608a1c6a5079d6e` | `…/5a17f34bd577c1db2f0cbc0c64d008aa33de0d51/docs/stage2d-impl_G0-%E9%9A%94%E7%A6%BB%E6%94%B6%E5%8F%A3_%E7%8E%B0%E7%8A%B6%E6%A0%B8%E6%9F%A5%E4%B8%8E%E7%BC%BA%E5%8F%A3%E6%A0%B8%E5%AE%9A.md` |

### 6.5 第五轮 Raw 链接与本地双匹配值（推送后远端核验）

> 本轮无源码 / 测试改动；新增规格文档、结果摘存与台账修订；无 `*_fix_full.diff`。

基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/`

**笔 18 规格文档 + 证据（`24a1e01c54ea0f7dab920d610a1329991f2b20b8`）**

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `docs/stage2d-impl_G0_UV-10_外部可信来源接入规格.md` | 20860 | `0d58ee098e1e967f0bf0d0fcc45464b8d976f0cf9beb0982bf3ad9e3ab08c350` | `…/24a1e01c54ea0f7dab920d610a1329991f2b20b8/docs/stage2d-impl_G0_UV-10_%E5%A4%96%E9%83%A8%E5%8F%AF%E4%BF%A1%E6%9D%A5%E6%BA%90%E6%8E%A5%E5%85%A5%E8%A7%84%E6%A0%BC.md` |
| `docs/G0_fifth_pytest_result.txt` | 1876 | `9f59ee17468421d6eabd180367542c28ae9ed7c7b8e4a1e277cf1075736f141a` | `…/24a1e01c54ea0f7dab920d610a1329991f2b20b8/docs/G0_fifth_pytest_result.txt` |
| 本台账（笔 18 版本） | 70745 | `d2ee91277475a20416d8be9b4a2dcca65ef35bdbf68392c2ce67facb7e957d86` | `…/24a1e01c54ea0f7dab920d610a1329991f2b20b8/docs/stage2d-impl_G0-%E9%9A%94%E7%A6%BB%E6%94%B6%E5%8F%A3_%E7%8E%B0%E7%8A%B6%E6%A0%B8%E6%9F%A5%E4%B8%8E%E7%BC%BA%E5%8F%A3%E6%A0%B8%E5%AE%9A.md` |

### 6.6 G0 Windows 隔离验证 · 环境阻断取证 Raw 链接与本地双匹配值（推送后远端核验）

> 本轮无源码 / 测试改动；新增 Windows 阻断取证记录文档与台账 6.0f 节；无 `*_fix_full.diff`；Windows 侧未实跑 pytest。

基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/`

**笔 20 Windows 阻断取证（`3541e763b52e1e92367bcb13d62bdbf658b5ce78`）**

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `docs/stage2d-impl_G0-Windows隔离验证_windows_未运行记录.txt` | 10380 | `4e9f62506043ac3b33ec3a014b5c9e89755b5d22fc0e48a7c2792417183a9d35` | `…/3541e763b52e1e92367bcb13d62bdbf658b5ce78/docs/stage2d-impl_G0-Windows%E9%9A%94%E7%A6%BB%E9%AA%8C%E8%AF%81_windows_%E6%9C%AA%E8%BF%90%E8%A1%8C%E8%AE%B0%E5%BD%95.txt` |
| 本台账（笔 20 版本） | 74182 | `d51df99d095d533d436754c82257bbac6b5a46052c3501e8ca036c82fdbe329a` | `…/3541e763b52e1e92367bcb13d62bdbf658b5ce78/docs/stage2d-impl_G0-%E9%9A%94%E7%A6%BB%E6%94%B6%E5%8F%A3_%E7%8E%B0%E7%8A%B6%E6%A0%B8%E6%9F%A5%E4%B8%8E%E7%BC%BA%E5%8F%A3%E6%A0%B8%E5%AE%9A.md` |

> 注：笔 20 提交时本地链领先远端（远端 `refs/heads/main` 仍为 `b8759c2e28ee301b9cef1ae701f98e5b30f283be`）；上表 Raw 待推送远端后核验双匹配。

### 6.7 G0 Windows 验证脚本工具准备 · Raw 链接与本地双匹配值（推送后远端核验）

> 本轮无业务源码 / 测试改动；新增验证脚本、静态检查脚本、使用说明、静态检查日志与台账 6.0g 节；Linux 静态检查未做 PowerShell AST 解析，不冒充 Windows 实测。

基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/`

**笔 22 工具准备（`41a30bfb2c8bde42930374f0d18cbd347c80210e`，父 `07b9bbdf322a7b421ec15c0be1871eb72fe11be8`）**

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `scripts/Run-WindowsVerify.ps1` | 20134 | `1a160e1ec191f9c7b6ac113c57d9e787d0e78ef5b10c4bde057b3d22235fba2b` | `https://raw.githubusercontent.com/loriYu/AO3Reader/41a30bfb2c8bde42930374f0d18cbd347c80210e/_tmp-ncm2-stage2d/ncm2/scripts/Run-WindowsVerify.ps1` |
| `scripts/check_windows_script_static.py` | 5592 | `b9f99ef72ab9d10cd6e91352a902ef4a023d5e7aa706642ec3cde1373f7f42e4` | `https://raw.githubusercontent.com/loriYu/AO3Reader/41a30bfb2c8bde42930374f0d18cbd347c80210e/_tmp-ncm2-stage2d/ncm2/scripts/check_windows_script_static.py` |
| `docs/stage2d-impl_G0-Windows隔离验证脚本_使用说明.md` | 7600 | `df1d7de881d53213ad0ef9a3955aa0406400fa9deed0b8b782892c1fa753f36a` | `https://raw.githubusercontent.com/loriYu/AO3Reader/41a30bfb2c8bde42930374f0d18cbd347c80210e/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-Windows%E9%9A%94%E7%A6%BB%E9%AA%8C%E8%AF%81%E8%84%9A%E6%9C%AC_%E4%BD%BF%E7%94%A8%E8%AF%B4%E6%98%8E.md` |
| `docs/stage2d-impl_G0-Windows隔离验证脚本_静态检查.txt` | 1585 | `00fa89537afbb39482758de4b2e9c085ca08bebac04c79aad29f997d6206bb12` | `https://raw.githubusercontent.com/loriYu/AO3Reader/41a30bfb2c8bde42930374f0d18cbd347c80210e/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-Windows%E9%9A%94%E7%A6%BB%E9%AA%8C%E8%AF%81%E8%84%9A%E6%9C%AC_%E9%9D%99%E6%80%81%E6%A3%80%E6%9F%A5.txt` |
| 本台账（笔 22 版本） | 80755 | `5f4055e86c2622f4c8673bf01dc2fa62291013d0b534cf87a111d2b603ad3dda` | `https://raw.githubusercontent.com/loriYu/AO3Reader/41a30bfb2c8bde42930374f0d18cbd347c80210e/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-%E9%9A%94%E7%A6%BB%E6%94%B6%E5%8F%A3_%E7%8E%B0%E7%8A%B6%E6%A0%B8%E6%9F%A5%E4%B8%8E%E7%BC%BA%E5%8F%A3%E6%A0%B8%E5%AE%9A.md` |

> 核验：五文件远端 HTTP 均为 200，远端字节数与 SHA-256 与本地逐字节匹配（MATCH=YES）。台账自身哈希在回填笔不再回填。

### 6.8 G0 Windows 脚本第二轮整改 · Raw 链接与本地双匹配值（推送后远端核验）

> 本轮无业务源码 / 测试改动；整改验证脚本、新增隔离/完整性/边界回归脚本、更新静态检查与使用说明、台账 6.0h 节；AST 0 错误、行为回归通过，Linux 静态/AST/模拟回归不冒充 Windows 实测。

基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/`

**笔 24 第二轮整改（`61a4c279e262395dc850fc8555bcbbf4b0e02964`，父 `b4612fc7e50c357f77d94f96c55d5845f379e76d`）**

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `scripts/Run-WindowsVerify.ps1` | 29254 | `01b8a272bdc24c6ca909216534c467cb0d66b34655dc5f337364adfa2f88f6fd` | `https://raw.githubusercontent.com/loriYu/AO3Reader/61a4c279e262395dc850fc8555bcbbf4b0e02964/_tmp-ncm2-stage2d/ncm2/scripts/Run-WindowsVerify.ps1` |
| `scripts/test_windows_verify_isolation.ps1` | 9201 | `6217cb3bfa2589d42b1e1f0f6411cd8d0a8080f4eacd1c05b53902da60d95cf9` | `https://raw.githubusercontent.com/loriYu/AO3Reader/61a4c279e262395dc850fc8555bcbbf4b0e02964/_tmp-ncm2-stage2d/ncm2/scripts/test_windows_verify_isolation.ps1` |
| `scripts/check_windows_script_static.py` | 10212 | `545e477300459ea88f2640dec34451f89b6799b825b772184a20508a4e6ce3dc` | `https://raw.githubusercontent.com/loriYu/AO3Reader/61a4c279e262395dc850fc8555bcbbf4b0e02964/_tmp-ncm2-stage2d/ncm2/scripts/check_windows_script_static.py` |
| `docs/stage2d-impl_G0-Windows隔离验证脚本_使用说明.md` | 10891 | `03ecc8c2ff0df49f231a8b15995e1fdf153aa53894f962ba79a5aa954c8c7cd4` | `https://raw.githubusercontent.com/loriYu/AO3Reader/61a4c279e262395dc850fc8555bcbbf4b0e02964/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-Windows%E9%9A%94%E7%A6%BB%E9%AA%8C%E8%AF%81%E8%84%9A%E6%9C%AC_%E4%BD%BF%E7%94%A8%E8%AF%B4%E6%98%8E.md` |
| `docs/stage2d-impl_G0-Windows隔离验证脚本_静态检查.txt` | 3125 | `576d1974031c050025a786363840fe4306f3aba32037b88eb0073e823f5e3133` | `https://raw.githubusercontent.com/loriYu/AO3Reader/61a4c279e262395dc850fc8555bcbbf4b0e02964/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-Windows%E9%9A%94%E7%A6%BB%E9%AA%8C%E8%AF%81%E8%84%9A%E6%9C%AC_%E9%9D%99%E6%80%81%E6%A3%80%E6%9F%A5.txt` |
| 本台账（笔 24 版本） | 87701 | `51d520fb076707efaa37271928d1a56d4a86a96700ddfeb7a31e99305de4a205` | `https://raw.githubusercontent.com/loriYu/AO3Reader/61a4c279e262395dc850fc8555bcbbf4b0e02964/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-%E9%9A%94%E7%A6%BB%E6%94%B6%E5%8F%A3_%E7%8E%B0%E7%8A%B6%E6%A0%B8%E6%9F%A5%E4%B8%8E%E7%BC%BA%E5%8F%A3%E6%A0%B8%E5%AE%9A.md` |

> 核验：六文件远端 HTTP 均为 200，远端字节数与 SHA-256 与本地逐字节匹配（MATCH=YES）。台账自身哈希在回填笔不再回填。

### 6.9 G0 Windows 脚本第三轮整改 · Raw 链接与本地双匹配值（推送后远端核验）

> 本轮无业务源码 / 测试改动；抽取公共安全模块、补递归链接防护与清理状态结构化、回归脚本改测真实函数、更新静态检查与使用说明、台账 6.0i 节；AST 三文件 0 错误、行为回归 PASS=29/FAIL=0/SKIP=3，Linux 静态/AST/模拟回归不冒充 Windows 实测。

基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/`

**笔 26 第三轮整改（`b89bd6eeefef395c278ef593c5af3a2a93390018`，父 `017db0f9ace7a641e4164d2a2388916db0ae0d0f`）**

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `scripts/Run-WindowsVerify.ps1` | 25776 | `6aa8be7346cc3b56deece977277fc1230012027a8a73ad4d182128f78cac96da` | `https://raw.githubusercontent.com/loriYu/AO3Reader/b89bd6eeefef395c278ef593c5af3a2a93390018/_tmp-ncm2-stage2d/ncm2/scripts/Run-WindowsVerify.ps1` |
| `scripts/verify_common.ps1` | 10164 | `0dcbfafdc1675e6f2deea0cd99b87ea710db0c0ca38ece6e7cb4adb16ebc702a` | `https://raw.githubusercontent.com/loriYu/AO3Reader/b89bd6eeefef395c278ef593c5af3a2a93390018/_tmp-ncm2-stage2d/ncm2/scripts/verify_common.ps1` |
| `scripts/test_windows_verify_isolation.ps1` | 19446 | `4568f23be4c64748b6cfa5ae8ad4a59a66769732c310d2d8ccb47bd42753eade` | `https://raw.githubusercontent.com/loriYu/AO3Reader/b89bd6eeefef395c278ef593c5af3a2a93390018/_tmp-ncm2-stage2d/ncm2/scripts/test_windows_verify_isolation.ps1` |
| `scripts/check_windows_script_static.py` | 12139 | `0b75c45c6a4a490e17402bdd990aef1cc79da216f6e56f7be66c6a78bd6b369a` | `https://raw.githubusercontent.com/loriYu/AO3Reader/b89bd6eeefef395c278ef593c5af3a2a93390018/_tmp-ncm2-stage2d/ncm2/scripts/check_windows_script_static.py` |
| `docs/stage2d-impl_G0-Windows隔离验证脚本_使用说明.md` | 12901 | `543a1c7864f0427a4326febe686fc3341eba3e4ad3dc6a3a4900b9f0434da224` | `https://raw.githubusercontent.com/loriYu/AO3Reader/b89bd6eeefef395c278ef593c5af3a2a93390018/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-Windows%E9%9A%94%E7%A6%BB%E9%AA%8C%E8%AF%81%E8%84%9A%E6%9C%AC_%E4%BD%BF%E7%94%A8%E8%AF%B4%E6%98%8E.md` |
| `docs/stage2d-impl_G0-Windows隔离验证脚本_静态检查.txt` | 7233 | `5f636b0a332c784fe38ec9f7bd244d6e33e8fb490315ba111fc42c349014f41e` | `https://raw.githubusercontent.com/loriYu/AO3Reader/b89bd6eeefef395c278ef593c5af3a2a93390018/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-Windows%E9%9A%94%E7%A6%BB%E9%AA%8C%E8%AF%81%E8%84%9A%E6%9C%AC_%E9%9D%99%E6%80%81%E6%A3%80%E6%9F%A5.txt` |
| 本台账（笔 26 版本） | 97161 | `76bccfdc1d6cb5e56e282b7d37dc0f560ca8e698bc9cba8dc166af9dd777279c` | `https://raw.githubusercontent.com/loriYu/AO3Reader/b89bd6eeefef395c278ef593c5af3a2a93390018/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-%E9%9A%94%E7%A6%BB%E6%94%B6%E5%8F%A3_%E7%8E%B0%E7%8A%B6%E6%A0%B8%E6%9F%A5%E4%B8%8E%E7%BC%BA%E5%8F%A3%E6%A0%B8%E5%AE%9A.md` |

> 核验：七文件远端 HTTP 均为 200，远端字节数与 SHA-256 与本地逐字节匹配（MATCH=YES）。台账自身哈希以笔 26 版本为准，回填笔不再回填自身哈希。

### 6.10 G0 Windows 脚本第四轮整改 · Raw 链接与本地双匹配值（推送后远端核验）

> 本轮无业务源码 / 测试改动；全后代二次复核、RootId/RunId 分离、公共汇总函数抽取与真实回归、更新静态检查与使用说明、台账 6.0j 节；AST 三文件 0 错误、行为回归 PASS=42/FAIL=0/SKIP=3，Linux 静态/AST/模拟回归不冒充 Windows 实测。

基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/`

**笔 28 第四轮整改（`94a6df240b1da9cc622aa101c3f3c8781e80441d`，父 `f949ab389e91c1f1540495c59030e59e2e42a50b`）**

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `scripts/Run-WindowsVerify.ps1` | 26070 | `37b70dff17382b132dcfe01bf15455484d1ef7f07ad2715e3ba58fb725d2660d` | `https://raw.githubusercontent.com/loriYu/AO3Reader/94a6df240b1da9cc622aa101c3f3c8781e80441d/_tmp-ncm2-stage2d/ncm2/scripts/Run-WindowsVerify.ps1` |
| `scripts/verify_common.ps1` | 14502 | `618ab1384349ea1715e76e570f3b23f156dc73444bd858e448ff551b7374fb96` | `https://raw.githubusercontent.com/loriYu/AO3Reader/94a6df240b1da9cc622aa101c3f3c8781e80441d/_tmp-ncm2-stage2d/ncm2/scripts/verify_common.ps1` |
| `scripts/test_windows_verify_isolation.ps1` | 23537 | `89eb6c86591bb35b66c212f09cce9c5020c49fb037ff7230107096943737d45d` | `https://raw.githubusercontent.com/loriYu/AO3Reader/94a6df240b1da9cc622aa101c3f3c8781e80441d/_tmp-ncm2-stage2d/ncm2/scripts/test_windows_verify_isolation.ps1` |
| `scripts/check_windows_script_static.py` | 13869 | `96530238c34275da41c936040e2347c2aae10746bb4bf80966710089c031400b` | `https://raw.githubusercontent.com/loriYu/AO3Reader/94a6df240b1da9cc622aa101c3f3c8781e80441d/_tmp-ncm2-stage2d/ncm2/scripts/check_windows_script_static.py` |
| `docs/stage2d-impl_G0-Windows隔离验证脚本_使用说明.md` | 14559 | `4050a7c6db348e78bd27c78b41c3a8ea46fcf77c25afd10c6fc77a0e4b16a3ad` | `https://raw.githubusercontent.com/loriYu/AO3Reader/94a6df240b1da9cc622aa101c3f3c8781e80441d/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-Windows%E9%9A%94%E7%A6%BB%E9%AA%8C%E8%AF%81%E8%84%9A%E6%9C%AC_%E4%BD%BF%E7%94%A8%E8%AF%B4%E6%98%8E.md` |
| `docs/stage2d-impl_G0-Windows隔离验证脚本_静态检查.txt` | 9010 | `c3d6a6145cb6fcf65a21bc4e5e73f0c073c9751c26a986fbe45440754b71116a` | `https://raw.githubusercontent.com/loriYu/AO3Reader/94a6df240b1da9cc622aa101c3f3c8781e80441d/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-Windows%E9%9A%94%E7%A6%BB%E9%AA%8C%E8%AF%81%E8%84%9A%E6%9C%AC_%E9%9D%99%E6%80%81%E6%A3%80%E6%9F%A5.txt` |
| 本台账（笔 28 版本） | 104833 | `ee6efa10a6d9611c09ff5d59fc63b16d5a7b2c4115162743bf0697f37a6e4f7b` | `https://raw.githubusercontent.com/loriYu/AO3Reader/94a6df240b1da9cc622aa101c3f3c8781e80441d/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-%E9%9A%94%E7%A6%BB%E6%94%B6%E5%8F%A3_%E7%8E%B0%E7%8A%B6%E6%A0%B8%E6%9F%A5%E4%B8%8E%E7%BC%BA%E5%8F%A3%E6%A0%B8%E5%AE%9A.md` |

> 核验：七文件远端 HTTP 均为 200，远端字节数与 SHA-256 与本地逐字节匹配（MATCH=YES）。台账自身哈希以笔 28 版本为准，回填笔不再回填自身哈希。

### 6.11 G0 Windows 脚本第五轮整改 · Raw 链接与本地双匹配值（推送后远端核验）

> 本轮无业务源码 / 测试改动；取消自动递归清理（保留现场）、结果读取完整性阻断、更新静态检查与使用说明、台账 6.0k 节；AST 三文件 0 错误、行为回归 PASS=52/FAIL=0/SKIP=3，Linux 静态/AST/模拟回归不冒充 Windows 实测。

基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/`

**笔 30 第五轮整改（`fc35e239e4bbd83f40111e0ce1da094fac57b9cb`，父 `d27c206eb970b7e41fca1a2f7b4456c691ce21e5`）**

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `scripts/Run-WindowsVerify.ps1` | 27344 | `39c0accb8cfb2ae36e7677ee30f96cc5a56cc186b9f2d283f7ca3494044c80ab` | `https://raw.githubusercontent.com/loriYu/AO3Reader/fc35e239e4bbd83f40111e0ce1da094fac57b9cb/_tmp-ncm2-stage2d/ncm2/scripts/Run-WindowsVerify.ps1` |
| `scripts/verify_common.ps1` | 16428 | `99e953a67ca3c8b711e303a2921e0c677e121b09e5cc460fec88f5906b522861` | `https://raw.githubusercontent.com/loriYu/AO3Reader/fc35e239e4bbd83f40111e0ce1da094fac57b9cb/_tmp-ncm2-stage2d/ncm2/scripts/verify_common.ps1` |
| `scripts/test_windows_verify_isolation.ps1` | 27576 | `c603a71cd6478cfd2ff75bbe36442da7bb4e463ea9a42a05552d3114f756ddc2` | `https://raw.githubusercontent.com/loriYu/AO3Reader/fc35e239e4bbd83f40111e0ce1da094fac57b9cb/_tmp-ncm2-stage2d/ncm2/scripts/test_windows_verify_isolation.ps1` |
| `scripts/check_windows_script_static.py` | 16453 | `2dcc0020cd05faf1fae8976776aec495f4402c55a019dd8d698c4ba4328fa8be` | `https://raw.githubusercontent.com/loriYu/AO3Reader/fc35e239e4bbd83f40111e0ce1da094fac57b9cb/_tmp-ncm2-stage2d/ncm2/scripts/check_windows_script_static.py` |
| `docs/stage2d-impl_G0-Windows隔离验证脚本_使用说明.md` | 16126 | `aff5ad943a6ac7972e283daeb95287bd05b1a287c6d23f89958cfeef5acc7eea` | `https://raw.githubusercontent.com/loriYu/AO3Reader/fc35e239e4bbd83f40111e0ce1da094fac57b9cb/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-Windows%E9%9A%94%E7%A6%BB%E9%AA%8C%E8%AF%81%E8%84%9A%E6%9C%AC_%E4%BD%BF%E7%94%A8%E8%AF%B4%E6%98%8E.md` |
| `docs/stage2d-impl_G0-Windows隔离验证脚本_静态检查.txt` | 10773 | `4042f1644f35d44af558c3142fde4ed8441feb5a08fd778b4da5bb8e98988654` | `https://raw.githubusercontent.com/loriYu/AO3Reader/fc35e239e4bbd83f40111e0ce1da094fac57b9cb/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-Windows%E9%9A%94%E7%A6%BB%E9%AA%8C%E8%AF%81%E8%84%9A%E6%9C%AC_%E9%9D%99%E6%80%81%E6%A3%80%E6%9F%A5.txt` |
| 本台账（笔 30 版本） | 113664 | `c436248ca8d63185d2d7cb8201854243ce326650a551e924835c591a8116f943` | `https://raw.githubusercontent.com/loriYu/AO3Reader/fc35e239e4bbd83f40111e0ce1da094fac57b9cb/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-%E9%9A%94%E7%A6%BB%E6%94%B6%E5%8F%A3_%E7%8E%B0%E7%8A%B6%E6%A0%B8%E6%9F%A5%E4%B8%8E%E7%BC%BA%E5%8F%A3%E6%A0%B8%E5%AE%9A.md` |

> 核验：七文件远端 HTTP 均为 200，远端字节数与 SHA-256 与本地逐字节匹配（MATCH=YES）。台账自身哈希以笔 30 版本为准，回填笔不再回填自身哈希。

### 6.12 G0 Windows 脚本第六轮整改 · Raw 链接与本地双匹配值（推送后远端核验）

> 本轮无业务源码 / 测试改动；结果目录枚举 fail-closed、分组一一对应核对、更新静态检查与使用说明、台账 6.0l 节；AST 三文件 0 错误、行为回归 PASS=69/FAIL=0/SKIP=4，Linux 静态/AST/模拟回归不冒充 Windows 实测。

基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/39c6b96313697d4be14672bf0a21350c6c69d4d0/_tmp-ncm2-stage2d/ncm2/`

**笔 33 第六轮整改（`39c6b96313697d4be14672bf0a21350c6c69d4d0`，父 `9848c172ed916cacc98bb7930a0696f34932c8e7`）**

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `scripts/Run-WindowsVerify.ps1` | 27493 | `d8f9e96e3c9da4296c7eb63ec321d08728fef03e6483edf680b8fcdd4c084f42` | `https://raw.githubusercontent.com/loriYu/AO3Reader/39c6b96313697d4be14672bf0a21350c6c69d4d0/_tmp-ncm2-stage2d/ncm2/scripts/Run-WindowsVerify.ps1` |
| `scripts/verify_common.ps1` | 19318 | `4dab65f42da859d18274cbb714e367523ff2073f55d6e2f58efe10b713c98181` | `https://raw.githubusercontent.com/loriYu/AO3Reader/39c6b96313697d4be14672bf0a21350c6c69d4d0/_tmp-ncm2-stage2d/ncm2/scripts/verify_common.ps1` |
| `scripts/test_windows_verify_isolation.ps1` | 34446 | `56565fe2061fbf58ac6b763ca26b9de508b248a07e7373cf6a5755993d67dd02` | `https://raw.githubusercontent.com/loriYu/AO3Reader/39c6b96313697d4be14672bf0a21350c6c69d4d0/_tmp-ncm2-stage2d/ncm2/scripts/test_windows_verify_isolation.ps1` |
| `scripts/check_windows_script_static.py` | 18925 | `08bd69027e774ef1e97748641ffba3cc6ee6031b4570645a611b2386a1b5e7f6` | `https://raw.githubusercontent.com/loriYu/AO3Reader/39c6b96313697d4be14672bf0a21350c6c69d4d0/_tmp-ncm2-stage2d/ncm2/scripts/check_windows_script_static.py` |
| `docs/stage2d-impl_G0-Windows隔离验证脚本_使用说明.md` | 17428 | `d7823f42362617727fb54943c3806c8144daa72d95a6fd1ad406c5ecb9890465` | `https://raw.githubusercontent.com/loriYu/AO3Reader/39c6b96313697d4be14672bf0a21350c6c69d4d0/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-Windows%E9%9A%94%E7%A6%BB%E9%AA%8C%E8%AF%81%E8%84%9A%E6%9C%AC_%E4%BD%BF%E7%94%A8%E8%AF%B4%E6%98%8E.md` |
| `docs/stage2d-impl_G0-Windows隔离验证脚本_静态检查.txt` | 12768 | `e5ffd4a471d11b307dbca67f490826b0fbe3dd2321842f140def74bb10bab168` | `https://raw.githubusercontent.com/loriYu/AO3Reader/39c6b96313697d4be14672bf0a21350c6c69d4d0/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-Windows%E9%9A%94%E7%A6%BB%E9%AA%8C%E8%AF%81%E8%84%9A%E6%9C%AC_%E9%9D%99%E6%80%81%E6%A3%80%E6%9F%A5.txt` |
| 本台账（笔 33 版本） | 123543 | `82bf1225373d5badbe000494aa9d9c3cdb4c53de649d8da0c8b7a91d5e091d04` | `https://raw.githubusercontent.com/loriYu/AO3Reader/39c6b96313697d4be14672bf0a21350c6c69d4d0/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-%E9%9A%94%E7%A6%BB%E6%94%B6%E5%8F%A3_%E7%8E%B0%E7%8A%B6%E6%A0%B8%E6%9F%A5%E4%B8%8E%E7%BC%BA%E5%8F%A3%E6%A0%B8%E5%AE%9A.md` |

> 核验：七文件远端 HTTP 均为 200，远端字节数与 SHA-256 与本地逐字节匹配（MATCH=YES）；台账自身哈希以笔 33 版本为准，回填笔不再回填自身哈希。

### 6.13 G0 Windows 脚本第七轮整改 · Raw 链接与本地双匹配值（推送后远端核验）

> 本轮无业务源码 / 测试改动；结果状态枚举、退出码整数类型、状态-退出码一致性校验、结果集复核 failed/blocked，更新静态检查与使用说明、台账 6.0m 节；AST 三文件 0 错误、行为回归 PASS=87/FAIL=0/SKIP=4，Linux 静态/AST/模拟回归不冒充 Windows 实测。

基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/3f631cbe03d688421b3d7367f06cadb76e740fc3/_tmp-ncm2-stage2d/ncm2/`

**笔 37 第七轮整改（`3f631cbe03d688421b3d7367f06cadb76e740fc3`，父 `dfddb0419c838bd232a031e068334ec153f96a15`）**

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `scripts/Run-WindowsVerify.ps1` | 27732 | `9fc4d60fda4afbf83f86af11fce3ed0a0c5d8c15f8ba428e5558e846602fd977` | `https://raw.githubusercontent.com/loriYu/AO3Reader/3f631cbe03d688421b3d7367f06cadb76e740fc3/_tmp-ncm2-stage2d/ncm2/scripts/Run-WindowsVerify.ps1` |
| `scripts/verify_common.ps1` | 21353 | `0f0db5732582bcbf7134deb9951ef369a59ccdaf90c4366b5965c9e72608bbd2` | `https://raw.githubusercontent.com/loriYu/AO3Reader/3f631cbe03d688421b3d7367f06cadb76e740fc3/_tmp-ncm2-stage2d/ncm2/scripts/verify_common.ps1` |
| `scripts/test_windows_verify_isolation.ps1` | 40905 | `f3cc9a2ad3a91ee780bb67c6285ff587e58a7b39ce25743a6a6815c57260c84e` | `https://raw.githubusercontent.com/loriYu/AO3Reader/3f631cbe03d688421b3d7367f06cadb76e740fc3/_tmp-ncm2-stage2d/ncm2/scripts/test_windows_verify_isolation.ps1` |
| `scripts/check_windows_script_static.py` | 20869 | `b18383a068f0b07c3e9497d8805ed49a46d8f6b7b9e381261ebf3ecbd99d348a` | `https://raw.githubusercontent.com/loriYu/AO3Reader/3f631cbe03d688421b3d7367f06cadb76e740fc3/_tmp-ncm2-stage2d/ncm2/scripts/check_windows_script_static.py` |
| `docs/stage2d-impl_G0-Windows隔离验证脚本_使用说明.md` | 18332 | `a31a99da0897ecc025d81500e38725085b58ae9ddc33c19cfc6863cb768a814a` | `https://raw.githubusercontent.com/loriYu/AO3Reader/3f631cbe03d688421b3d7367f06cadb76e740fc3/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-Windows%E9%9A%94%E7%A6%BB%E9%AA%8C%E8%AF%81%E8%84%9A%E6%9C%AC_%E4%BD%BF%E7%94%A8%E8%AF%B4%E6%98%8E.md` |
| `docs/stage2d-impl_G0-Windows隔离验证脚本_静态检查.txt` | 14608 | `3b904ef4733977078a0dc4c27c4ad47c0a795d7380922f6054ca77b23b7d773b` | `https://raw.githubusercontent.com/loriYu/AO3Reader/3f631cbe03d688421b3d7367f06cadb76e740fc3/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-Windows%E9%9A%94%E7%A6%BB%E9%AA%8C%E8%AF%81%E8%84%9A%E6%9C%AC_%E9%9D%99%E6%80%81%E6%A3%80%E6%9F%A5.txt` |
| 本台账（笔 37 版本） | 131463 | `5869c41c11dae52793ee5a46d8948436ccc5ea1ec85b365988a22c3aa29f6bc3` | `https://raw.githubusercontent.com/loriYu/AO3Reader/3f631cbe03d688421b3d7367f06cadb76e740fc3/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-%E9%9A%94%E7%A6%BB%E6%94%B6%E5%8F%A3_%E7%8E%B0%E7%8A%B6%E6%A0%B8%E6%9F%A5%E4%B8%8E%E7%BC%BA%E5%8F%A3%E6%A0%B8%E5%AE%9A.md` |

> 核验：七文件远端 HTTP 均为 200，远端字节数与 SHA-256 与本地逐字节匹配（MATCH=YES）；台账自身哈希以笔 37 版本为准，回填笔不再回填自身哈希。

### 6.14 G0 Windows 脚本第八轮整改 · Raw 链接与本地双匹配值（推送后远端核验）

> 本轮无业务源码 / 测试改动；failed/blocked 退出码严格不重叠（passed=0、failed=正整数>0、blocked=-1）、越界整数安全范围阻断、R1e 回归，更新静态检查与使用说明、台账 6.0n 节；AST 三文件 0 错误、行为回归 PASS=98/FAIL=0/SKIP=4，Linux 静态/AST/模拟回归不冒充 Windows 实测。

基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/156bdffb2c260262b1d237b70bd8f93630f7567e/_tmp-ncm2-stage2d/ncm2/`

**笔 41 第八轮整改（`156bdffb2c260262b1d237b70bd8f93630f7567e`，父 `709ebd180b8a6a395397a73966213fa73d203a87`）**

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `scripts/verify_common.ps1` | 22075 | `6cd49fae258d8c3a7fb107cccc6232164d84070a89906b6cd9814b3db6be1d54` | `https://raw.githubusercontent.com/loriYu/AO3Reader/156bdffb2c260262b1d237b70bd8f93630f7567e/_tmp-ncm2-stage2d/ncm2/scripts/verify_common.ps1` |
| `scripts/test_windows_verify_isolation.ps1` | 44937 | `9c3037edfa089e3f8ff74156980ad33f10ef6c42733ed22b402f7dfe5675830d` | `https://raw.githubusercontent.com/loriYu/AO3Reader/156bdffb2c260262b1d237b70bd8f93630f7567e/_tmp-ncm2-stage2d/ncm2/scripts/test_windows_verify_isolation.ps1` |
| `scripts/check_windows_script_static.py` | 21444 | `242446fc369bfae42bb3265dbadde890cfa3f5e54eb282b73cc5c784a9018e39` | `https://raw.githubusercontent.com/loriYu/AO3Reader/156bdffb2c260262b1d237b70bd8f93630f7567e/_tmp-ncm2-stage2d/ncm2/scripts/check_windows_script_static.py` |
| `docs/stage2d-impl_G0-Windows隔离验证脚本_使用说明.md` | 18525 | `266e88cbcd2e103d0cf2c5ad149c5d0b1dd8e9f83654f95b01727545f3d83bd4` | `https://raw.githubusercontent.com/loriYu/AO3Reader/156bdffb2c260262b1d237b70bd8f93630f7567e/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-Windows%E9%9A%94%E7%A6%BB%E9%AA%8C%E8%AF%81%E8%84%9A%E6%9C%AC_%E4%BD%BF%E7%94%A8%E8%AF%B4%E6%98%8E.md` |
| `docs/stage2d-impl_G0-Windows隔离验证脚本_静态检查.txt` | 15583 | `1c4e52a7a8b0072f2efcb8c7dcb5fd11338d6a92ad9d716720e01d877caddfcc` | `https://raw.githubusercontent.com/loriYu/AO3Reader/156bdffb2c260262b1d237b70bd8f93630f7567e/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-Windows%E9%9A%94%E7%A6%BB%E9%AA%8C%E8%AF%81%E8%84%9A%E6%9C%AC_%E9%9D%99%E6%80%81%E6%A3%80%E6%9F%A5.txt` |
| 本台账（笔 41 版本） | 139397 | `35d9e5cff25bd99e1b49ff8640856529f50c2ace0844faf676a0c0df28102569` | `https://raw.githubusercontent.com/loriYu/AO3Reader/156bdffb2c260262b1d237b70bd8f93630f7567e/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-%E9%9A%94%E7%A6%BB%E6%94%B6%E5%8F%A3_%E7%8E%B0%E7%8A%B6%E6%A0%B8%E6%9F%A5%E4%B8%8E%E7%BC%BA%E5%8F%A3%E6%A0%B8%E5%AE%9A.md` |

> 核验：六文件远端 HTTP 均为 200，远端字节数与 SHA-256 与本地逐字节匹配（MATCH=YES）；台账自身哈希以笔 41 版本为准，回填笔不再回填自身哈希。

### 6.14b G0 Windows 验证工具 · 工具主提交指纹（推送后远端核验）

> 本轮无业务源码 / 公共模块 / 测试改动，仅改回归脚本：修复 T1–T4 双模式计数回归中"断言结果被整体回滚"的问题——计数顺序改为保存基线 → 注入生产票 → 快照实际增量 → 只抵消本轮注入票（Undo-W1InjectedTally，按 dPass/dSkip/dFail 减注入增量）→ 再执行 Assert-That，断言产生的 PASS/FAIL 留在全局、不被回滚清掉；另补可开关（环境变量 `W1_TALLY_FAULT_SELFTEST=1`）触发的反向自检 R1–R4：对 Pass/Skip/Fail/Skip+清理失败四类各注入一票，故意制造错误预期必须产生一条断言 FAIL 并保留进最终汇总，注入生产票抵消后不污染统计；正常回归不触发该自检。RecordGlobal 生产记账开关、Retain 最终状态、三态分类、清理决策、ACL 恢复规则均不变。历史 §6.14 第八轮指纹、笔 59/笔 61/笔 62/笔 64/笔 66/笔 68/笔 71/笔 74/笔 78/笔 80/笔 82/笔 84/笔 86 工具提交指纹均保留不改写；**当前可运行工具版本以本节笔 88 为准**。AST 三文件 0 错误、正常行为回归 PASS=260/FAIL=0/SKIP=6（退出 0），反向自检 FAIL=4（预期保留的断言失败，退出 1）；Linux 隔离内结果不冒充 Windows 实测。

**笔 88 计数回滚收口与反向自检（`10e2398569664a5410459af207b5169e2942c801`，父 `7194cb8e17d3c80f4a01c16429277d5600203807`）· 当前版本**

基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/10e2398569664a5410459af207b5169e2942c801/_tmp-ncm2-stage2d/ncm2/`

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `scripts/Run-WindowsVerify.ps1` | 28402 | `004f76b9ef68804369d9f73bf37e6e0277d3a19e022930a90e59b76761c66638` | `https://raw.githubusercontent.com/loriYu/AO3Reader/10e2398569664a5410459af207b5169e2942c801/_tmp-ncm2-stage2d/ncm2/scripts/Run-WindowsVerify.ps1` |
| `scripts/verify_common.ps1` | 30890 | `538261171c365e231ca4f671c3e54e8762a3cfab0781ad5296b8b28ac559ce94` | `https://raw.githubusercontent.com/loriYu/AO3Reader/10e2398569664a5410459af207b5169e2942c801/_tmp-ncm2-stage2d/ncm2/scripts/verify_common.ps1` |
| `scripts/test_windows_verify_isolation.ps1` | 114442 | `66a68fc4292cd00d58566f271caa58eaf2529aa7c7714db692a76e5c29f1ea0a` | `https://raw.githubusercontent.com/loriYu/AO3Reader/10e2398569664a5410459af207b5169e2942c801/_tmp-ncm2-stage2d/ncm2/scripts/test_windows_verify_isolation.ps1` |
| `scripts/check_windows_script_static.py` | 21444 | `242446fc369bfae42bb3265dbadde890cfa3f5e54eb282b73cc5c784a9018e39` | `https://raw.githubusercontent.com/loriYu/AO3Reader/10e2398569664a5410459af207b5169e2942c801/_tmp-ncm2-stage2d/ncm2/scripts/check_windows_script_static.py` |

**笔 86 Tally 生产记账开关启用与双模式计数回归（`a5c88c1cd9dffe0361fc1c06d800ea3a7dbf75c3`，父 `204e87f3ce094cdfec4c51d8afd325f06c3f9cad`）· 历史版本，已被笔 88 取代，不作当前可运行版本推荐**

基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/a5c88c1cd9dffe0361fc1c06d800ea3a7dbf75c3/_tmp-ncm2-stage2d/ncm2/`

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `scripts/Run-WindowsVerify.ps1` | 28402 | `004f76b9ef68804369d9f73bf37e6e0277d3a19e022930a90e59b76761c66638` | `https://raw.githubusercontent.com/loriYu/AO3Reader/a5c88c1cd9dffe0361fc1c06d800ea3a7dbf75c3/_tmp-ncm2-stage2d/ncm2/scripts/Run-WindowsVerify.ps1` |
| `scripts/verify_common.ps1` | 30890 | `538261171c365e231ca4f671c3e54e8762a3cfab0781ad5296b8b28ac559ce94` | `https://raw.githubusercontent.com/loriYu/AO3Reader/a5c88c1cd9dffe0361fc1c06d800ea3a7dbf75c3/_tmp-ncm2-stage2d/ncm2/scripts/verify_common.ps1` |
| `scripts/test_windows_verify_isolation.ps1` | 110155 | `92b2277a6e28e24ee625a0095da9495814f83bd78ce981819a8ee3b3810e793e` | `https://raw.githubusercontent.com/loriYu/AO3Reader/a5c88c1cd9dffe0361fc1c06d800ea3a7dbf75c3/_tmp-ncm2-stage2d/ncm2/scripts/test_windows_verify_isolation.ps1` |
| `scripts/check_windows_script_static.py` | 21444 | `242446fc369bfae42bb3265dbadde890cfa3f5e54eb282b73cc5c784a9018e39` | `https://raw.githubusercontent.com/loriYu/AO3Reader/a5c88c1cd9dffe0361fc1c06d800ea3a7dbf75c3/_tmp-ncm2-stage2d/ncm2/scripts/check_windows_script_static.py` |

**笔 84 Retain 最终状态收口与三态计数回归（`d2076edf4ec9a4df5d4d99d8fb1fe5c464c97339`，父 `2439601e4d263f7f0c585ce49ef3511767ed4d51`）· 历史版本，已被笔 88 取代，不作当前可运行版本推荐**

基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/d2076edf4ec9a4df5d4d99d8fb1fe5c464c97339/_tmp-ncm2-stage2d/ncm2/`

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `scripts/Run-WindowsVerify.ps1` | 28402 | `004f76b9ef68804369d9f73bf37e6e0277d3a19e022930a90e59b76761c66638` | `https://raw.githubusercontent.com/loriYu/AO3Reader/d2076edf4ec9a4df5d4d99d8fb1fe5c464c97339/_tmp-ncm2-stage2d/ncm2/scripts/Run-WindowsVerify.ps1` |
| `scripts/verify_common.ps1` | 30890 | `538261171c365e231ca4f671c3e54e8762a3cfab0781ad5296b8b28ac559ce94` | `https://raw.githubusercontent.com/loriYu/AO3Reader/d2076edf4ec9a4df5d4d99d8fb1fe5c464c97339/_tmp-ncm2-stage2d/ncm2/scripts/verify_common.ps1` |
| `scripts/test_windows_verify_isolation.ps1` | 104937 | `fcb806c5033008808d63f0023f44170c8f916fc4bd4eaa2f6856a5c568ee76c8` | `https://raw.githubusercontent.com/loriYu/AO3Reader/d2076edf4ec9a4df5d4d99d8fb1fe5c464c97339/_tmp-ncm2-stage2d/ncm2/scripts/test_windows_verify_isolation.ps1` |
| `scripts/check_windows_script_static.py` | 21444 | `242446fc369bfae42bb3265dbadde890cfa3f5e54eb282b73cc5c784a9018e39` | `https://raw.githubusercontent.com/loriYu/AO3Reader/d2076edf4ec9a4df5d4d99d8fb1fe5c464c97339/_tmp-ncm2-stage2d/ncm2/scripts/check_windows_script_static.py` |

**笔 82 清理决策矛盾态收口与生产分流集成回归（`19b8116057d6d60c299c4f13b93c36c38513e010`，父 `11a97556c11e8cac344b945ed30c3901370f1ff6`）· 历史版本，已被笔 84 取代，不作当前可运行版本推荐**

基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/19b8116057d6d60c299c4f13b93c36c38513e010/_tmp-ncm2-stage2d/ncm2/`

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `scripts/Run-WindowsVerify.ps1` | 28402 | `004f76b9ef68804369d9f73bf37e6e0277d3a19e022930a90e59b76761c66638` | `https://raw.githubusercontent.com/loriYu/AO3Reader/19b8116057d6d60c299c4f13b93c36c38513e010/_tmp-ncm2-stage2d/ncm2/scripts/Run-WindowsVerify.ps1` |
| `scripts/verify_common.ps1` | 30890 | `538261171c365e231ca4f671c3e54e8762a3cfab0781ad5296b8b28ac559ce94` | `https://raw.githubusercontent.com/loriYu/AO3Reader/19b8116057d6d60c299c4f13b93c36c38513e010/_tmp-ncm2-stage2d/ncm2/scripts/verify_common.ps1` |
| `scripts/test_windows_verify_isolation.ps1` | 101127 | `35bade236d801edc9070f092d8d3ce37e52fc5c3ab2d48f149d0f313202a2404` | `https://raw.githubusercontent.com/loriYu/AO3Reader/19b8116057d6d60c299c4f13b93c36c38513e010/_tmp-ncm2-stage2d/ncm2/scripts/test_windows_verify_isolation.ps1` |
| `scripts/check_windows_script_static.py` | 21444 | `242446fc369bfae42bb3265dbadde890cfa3f5e54eb282b73cc5c784a9018e39` | `https://raw.githubusercontent.com/loriYu/AO3Reader/19b8116057d6d60c299c4f13b93c36c38513e010/_tmp-ncm2-stage2d/ncm2/scripts/check_windows_script_static.py` |

**笔 80 W1 清理决策与 ACL 比对完整性（`d76b967592760ce9677d01963a6eff3c1ada7765`，父 `9127167c201b6b5d8f664d364b9aae11cf206e12`）· 历史版本，已被笔 84 取代，不作当前可运行版本推荐**

基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/d76b967592760ce9677d01963a6eff3c1ada7765/_tmp-ncm2-stage2d/ncm2/`

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `scripts/Run-WindowsVerify.ps1` | 28402 | `004f76b9ef68804369d9f73bf37e6e0277d3a19e022930a90e59b76761c66638` | `https://raw.githubusercontent.com/loriYu/AO3Reader/d76b967592760ce9677d01963a6eff3c1ada7765/_tmp-ncm2-stage2d/ncm2/scripts/Run-WindowsVerify.ps1` |
| `scripts/verify_common.ps1` | 30890 | `538261171c365e231ca4f671c3e54e8762a3cfab0781ad5296b8b28ac559ce94` | `https://raw.githubusercontent.com/loriYu/AO3Reader/d76b967592760ce9677d01963a6eff3c1ada7765/_tmp-ncm2-stage2d/ncm2/scripts/verify_common.ps1` |
| `scripts/test_windows_verify_isolation.ps1` | 96280 | `92de5a5c401e0149a60c29c0af3592b4c1664e4cc4bd20d570f82207c235a9ba` | `https://raw.githubusercontent.com/loriYu/AO3Reader/d76b967592760ce9677d01963a6eff3c1ada7765/_tmp-ncm2-stage2d/ncm2/scripts/test_windows_verify_isolation.ps1` |
| `scripts/check_windows_script_static.py` | 21444 | `242446fc369bfae42bb3265dbadde890cfa3f5e54eb282b73cc5c784a9018e39` | `https://raw.githubusercontent.com/loriYu/AO3Reader/d76b967592760ce9677d01963a6eff3c1ada7765/_tmp-ncm2-stage2d/ncm2/scripts/check_windows_script_static.py` |

**笔 78 W1 三态分类互斥收口（`7d222a796e56952494b10e22e38a0c878210284f`，父 `3c7204fb80e30aaba130d75b1771d3537ec25576`）· 历史版本，已被笔 80 取代，不作当前可运行版本推荐**

> 规则（笔 78）：`Invoke-W1AclFixture` 最终三态收口。Pass 条件必须同时满足 `OriginalSaved / Attempted / Applied / FixtureRead / VerifyOk / RestoreAttempted / RestoreOk` 全为 true，且未传 `-SkipVerify`（SkipVerify 仅供故障替身，不得让生产跳过真实拒绝验证后被判 Pass）；不满足成功条件时，恢复已尝试但未成功记 Fail，其余未尝试修改的环境构造失败记 Skip。生产调用处 `switch` 按 `Classified` 三态分流：Pass 只记 PASS、Skip 只记 SKIP、Fail 只记 FAIL，不再由 `VerifyOk` 单独补发 PASS，杜绝同一项同时计入 PASS+SKIP 或 PASS+FAIL。W1c 替身（验证成功 + 恢复成功 → Pass）、W1d 替身（验证成功但恢复失败 → Fail，不得因 VerifyOk=true 记 Pass）、W1e 替身（未尝试修改且无法构造 → Skip）分别断言，每种只命中一种分类。

**笔 74 W1 ACL 状态时机拆分与故障替身回归（`202591fec7fe9c61d5544b33a5187718b174677d`，父 `ca1c37225ddac8f75f1a0088746f68a58096f7f6`）· 历史版本，已被笔 78 取代，不作当前可运行版本推荐**

基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/202591fec7fe9c61d5544b33a5187718b174677d/_tmp-ncm2-stage2d/ncm2/`

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `scripts/Run-WindowsVerify.ps1` | 28402 | `004f76b9ef68804369d9f73bf37e6e0277d3a19e022930a90e59b76761c66638` | `https://raw.githubusercontent.com/loriYu/AO3Reader/202591fec7fe9c61d5544b33a5187718b174677d/_tmp-ncm2-stage2d/ncm2/scripts/Run-WindowsVerify.ps1` |
| `scripts/verify_common.ps1` | 30890 | `538261171c365e231ca4f671c3e54e8762a3cfab0781ad5296b8b28ac559ce94` | `https://raw.githubusercontent.com/loriYu/AO3Reader/202591fec7fe9c61d5544b33a5187718b174677d/_tmp-ncm2-stage2d/ncm2/scripts/verify_common.ps1` |
| `scripts/test_windows_verify_isolation.ps1` | 86493 | `4fa543a71f28ea35f1fe1fce4b35f94f1149c16e899fb1fdb9f97d7fec6daede` | `https://raw.githubusercontent.com/loriYu/AO3Reader/202591fec7fe9c61d5544b33a5187718b174677d/_tmp-ncm2-stage2d/ncm2/scripts/test_windows_verify_isolation.ps1` |
| `scripts/check_windows_script_static.py` | 21444 | `242446fc369bfae42bb3265dbadde890cfa3f5e54eb282b73cc5c784a9018e39` | `https://raw.githubusercontent.com/loriYu/AO3Reader/202591fec7fe9c61d5544b33a5187718b174677d/_tmp-ncm2-stage2d/ncm2/scripts/check_windows_script_static.py` |

> 规则（笔 74）：W1 夹具构造→真实拒绝验证→原始 ACL 恢复编排抽为可注入委托函数 `Invoke-W1AclFixture`（Reader/Writer/Presence/RuleFactory 均可注入；生产路径用真实 `Get-Acl`/`Set-Acl`/`Test-AncestorPathPresence`）。状态分四步记录：`OriginalSaved`（原始 ACL 已保存）、`Attempted`（首次 Set-Acl 已尝试，调用前置位）、`Applied`（首次 Set-Acl 已成功，Writer 返回后立即置位，不等后续读取）、`FixtureRead`（夹具读取完成）。只有能证明尚未尝试修改且无任何修改发生才记 SKIP；Set-Acl 已尝试后的读取异常、夹具读取异常、真实验证异常、恢复异常一律记 FAIL；原始 ACL 已保存即进入恢复流程，恢复失败保留现场。W1a/W1b 故障替身回归：注入内存替身 ACL 与规则工厂，分别覆盖“Set-Acl 成功后夹具读取 Get-Acl 抛异常”（Applied=true、非 Skip、恢复流程触发、读取不可用致恢复核验失败不冒充成功）与“Set-Acl 调用即抛异常、修改状态不可确认”（Applied=false、非 Skip、恢复流程触发且恢复成功）。Linux 分支清理：`Remove-Item -ErrorAction Stop` 可观察错误处理，删除后 `Test-Path` 复查目录不存在，异常/残留记 FAIL 且不计 SKIP，只删本轮 `$wTarget`；chmod 755 权限恢复 finally 保留，非零退出码记 FAIL，不被后续删除错误掩盖。本轮未改公共模块四态判定与 fail-closed 口径；祖先链检查与创建之间仍有 TOCTOU 窗口，只能缩小、不能消除。

**笔 74 复核问题、修复与未验证事项（ChatGPT 独立复核未通过后整改）**

- **问题一 · ACL 修改状态标记时机偏晚**：原代码 `$aclBuilt` 在 Set-Acl 成功、随后 Get-Acl 读夹具成功后才置位；若 Set-Acl 已成功而紧接着 Get-Acl 失败，catch 因标记仍为 false 误记 SKIP，尽管 ACL 可能已被改变。
  - **修复**：拆分 `Attempted`/`Applied` 两个独立标记——Set-Acl 调用前置 `Attempted`，Writer 返回后立即置 `Applied`，不等后续读取；分类规则收紧为只有“原始未保存且首次 Set-Acl 未尝试”才允许 SKIP，Set-Acl 已尝试后的任何异常一律 FAIL；首次 Set-Acl 一旦开始尝试，异常即尝试恢复已保存的原始 ACL。
- **问题二 · 缺两类可控故障回归**：未覆盖“Set-Acl 成功后读取失败”“Set-Acl 调用异常、修改状态无法确认”两类，无法证明不误记 SKIP 且会尝试恢复。
  - **修复**：新增 W1a/W1b 故障替身回归，Reader/Writer/RuleFactory 注入内存替身；W1a 验证写后读失败记 FAIL、Applied=true、恢复流程触发、读取不可用致恢复核验失败不冒充成功；W1b 验证写异常记 FAIL、Applied=false、恢复流程触发且恢复成功。替身仅替换平台专有 ACL API，编排/分类/恢复触发逻辑走真实函数。
- **问题三 · Linux 分支清理静默忽略**：原 `Remove-Item -ErrorAction SilentlyContinue` 未确认删除成功，残留被静默。
  - **修复**：`-ErrorAction Stop` 可观察错误处理，删除后 `Test-Path` 复查目录不存在，异常/残留记 FAIL 并带完整路径与原因，不计 SKIP；只删本轮 `$wTarget`；chmod 755 权限恢复 finally 保留，非零退出码记 FAIL，不被后续删除错误掩盖。
- **平台判断顺带核对**：PS 5.1 分支只依赖 `$env:OS` 判 Windows，不读取未定义的 `$IsWindows`；PS 7.x 需要回退时才经 `Get-RuntimeIsWinVar` 读取；P1–P4 纯函数回归覆盖 5.1 Windows / 7.x Windows / 7.x Linux 三态；平台判定结果不变。
- **回归覆盖（真实调用公共模块，不复刻近似逻辑）**：P1–P4 平台判断纯函数；K1 keeper 哈希三态；E1–E4、C2/C4/C5/O/Q/R 外部目标 SHA-256 一致；W1 真实 ACL 拒绝（Windows 受控 ACL；Linux chmod 000 不可模拟则如实 SKIP 并记原因）；W1a/W1b 故障替身；既有 U1–U6/V1–V2/S1–S4 继续通过。
- **SKIP 口径（环境不可靠模拟，不伪造通过）**：Linux 普通用户 chmod 000 仍可读目录属性、无法模拟 Windows ACL 拒绝读属性，W1 在 Linux 标 SKIP 并记录环境原因，不计 PASS；Junction（Linux 不可建）、不可枚举/类型未知、竞态替换窗口继续标 SKIP。SKIP 与 PASS 分别计数，不把 SKIP 计作通过。
- **未验证（环境阻断，不计通过）**：Windows 本机实跑全部分组、PS 5.1 本机执行、真实 ACL 拒绝读属性、三层 ACL 完整恢复与无关 Deny 保留、故障注入在真实 Windows ACL 下的分类与恢复、测试目录清理在 Windows 下的实际行为、Junction/Symlink 祖先链行为、路径/盘符/Unicode、文件锁/占用/原子替换/DB 关闭、SQLite 并发、PySide6 启动信号关闭等均无实测证据；本轮 PS 5.1 兼容、ACL 状态时机与清理逻辑为静态核查 + 纯函数/Linux 隔离回归，未在 Windows 本机运行。Linux 隔离内 AST/静态/模拟回归不冒充 Windows 实测。TOCTOU 风险只能缩小、不能消除。
- **边界确认**：未连云盘 / 未用真实凭据 / 未触正式书库与正式数据库 / 未执行真实上传下载删除覆盖迁移 / 未解除 fail-closed / 未改 `src/ncm2/`、`tests/`、公共模块与正式测试 / 未放宽回归 / 未让用户改脚本或绕过检查。UV-10、D5-2、UV-7、C1–C4 等既有挂账继续保留。停在待 ChatGPT 独立复核状态；复核通过前不允许用户开始 Windows 实测，不进入 G1，不宣布 G0 通过。

**笔 78 复核问题、修复与未验证事项（ChatGPT 独立复核未通过后整改）**

- **问题 · 成功状态未分类，成功项被同时记 Pass 与 Fail/Skip**：`Invoke-W1AclFixture` 初始化 `Classified='Skip'`，仅在失败时置 Fail，真实验证成功且恢复成功后未置 Pass；生产调用处又把所有非 Skip 结果直接记 Fail，再单独按 `VerifyOk` 记 Pass，Windows 上 W1 真正成功时可能同时记录 SKIP 与 PASS（或 PASS 与 FAIL）。
  - **修复**：明确三态互斥——Pass 仅限 `OriginalSaved/Attempted/Applied/FixtureRead/VerifyOk/RestoreAttempted/RestoreOk` 全 true 且未传 `-SkipVerify`；Skip 仅限尚未尝试修改且能证明未发生修改的环境构造失败；Fail 为验证失败、Set-Acl 后异常、恢复失败或状态无法确认。生产调用处 `switch` 按 `Classified` 分流，Pass 只记 PASS、Skip 只记 SKIP、Fail 只记 FAIL，不再由 `VerifyOk` 单独补发 PASS。
- **回归覆盖**：W1c 替身（拒绝验证成功 + ACL 恢复成功 → Pass，断言各必要状态位全 true）；W1d 替身（拒绝验证成功但恢复回写异常 → Fail，`VerifyOk=true` 但 `RestoreOk=false`，不得记 Pass）；W1e 替身（原始 ACL 读取失败、未尝试修改 → Skip，`Applied=false`、未进入恢复流程）。三类分别断言，每种只命中一种分类。
- **未验证（环境阻断，不计通过）**：Windows 本机实跑全部分组、PS 5.1 本机执行、真实 ACL 拒绝读属性、三层 ACL 完整恢复与无关 Deny 保留、真实 Windows ACL 下三态分类与恢复行为、测试目录清理在 Windows 下的实际行为等均无实测证据；本轮三态分类逻辑为静态核查 + 纯函数/Linux 替身回归，未在 Windows 本机运行。Linux 隔离内 AST/静态/模拟回归不冒充 Windows 实测。
- **边界确认**：未连云盘 / 未用真实凭据 / 未触正式书库与正式数据库 / 未执行真实上传下载删除覆盖迁移 / 未解除 fail-closed / 未改 `src/ncm2/`、`tests/`、公共模块与正式测试 / 未放宽回归 / 未让用户改脚本或绕过检查。UV-10、D5-2、UV-7、C1–C4 等既有挂账继续保留。停在待 ChatGPT 独立复核状态；复核通过前不允许用户开始 Windows 实测，不进入 G1，不宣布 G0 通过。

**笔 80 复核问题、修复与未验证事项（ChatGPT 独立复核未通过后整改）**

- **问题一 · 合法 SKIP 被清理分支追加 FAIL**：生产调用处先按 `Classified` 三态分流，随后又仅凭 `RestoreOk` 决定清理；合法 Skip 发生在原始 ACL 保存之前，`RestoreOk=false` 属正常状态，原代码仍走 else 追加"原始 ACL 未完整恢复"FAIL，导致合法 Skip 同时计入 SKIP 与 FAIL。
  - **修复**：抽出 `Get-W1CleanupDecision` 纯决策函数，结合 `Classified/OriginalSaved/Attempted/RestoreOk`：`RestoreOk=true` 可清理；合法 Skip 且从未尝试修改（`OriginalSaved=false` 或 `Attempted=false`）按无需恢复路径可清理；其余未恢复成功保留现场。恢复失败已由三态分流记 Fail，清理分支不再重复记第二次恢复 FAIL；清理成败与验证/恢复状态分别记录。
- **问题二 · 清理失败与恢复失败混为一类**：原清理失败未区分问题来源。
  - **修复**：抽出 `Invoke-W1TargetCleanup`（Remover 可注入），返回 `Removed/Error`；清理失败单独记 FAIL，文案标注"清理失败非恢复失败"，保留路径与原因，只删本轮 `$wTarget`。
- **问题三 · ACL 规则比对缺 IsInherited 字段**：`Compare-AclRules` 原只比对身份/权限/类型/继承/传播标志，未比对是否继承而来。
  - **修复**：规则指纹追加 `IsInherited`；回归证明仅 IsInherited 不同判不相同、全字段一致判相同。
- **回归覆盖**：决策四情形——A 合法 Skip + 未触碰 + RestoreOk=false（可清理、不记恢复失败）；B Fail + 已尝试 + RestoreOk=false（保留现场、不重复计数）；C Pass + RestoreOk=true（可清理）；D 合法 Skip 且清理动作注入失败（决策仍可清理，`Removed=false`、Error 非空，失败来源为清理而非恢复）。IsInherited 两条比对断言；注入失败目录用真实 Remover 清理无残留。
- **未验证（环境阻断，不计通过）**：Windows 本机实跑全部分组、PS 5.1 本机执行、真实 ACL 拒绝读属性、三层 ACL 完整恢复与无关 Deny 保留、真实 Windows ACL 下清理决策与目录删除行为等均无实测证据；本轮清理决策与比对逻辑为静态核查 + 纯函数/Linux 替身回归，未在 Windows 本机运行。Linux 隔离内 AST/静态/模拟回归不冒充 Windows 实测。
- **边界确认**：未连云盘 / 未用真实凭据 / 未触正式书库与正式数据库 / 未执行真实上传下载删除覆盖迁移 / 未解除 fail-closed / 未改 `src/ncm2/`、`tests/`、公共模块与正式测试 / 未放宽回归 / 未让用户改脚本或绕过检查。UV-10、D5-2、UV-7、C1–C4 等既有挂账继续保留。停在待 ChatGPT 独立复核状态；复核通过前不允许用户开始 Windows 实测，不进入 G1，不宣布 G0 通过。

**笔 82 复核问题、修复与未验证事项（ChatGPT 独立复核未通过后整改）**

- **问题一 · 清理决策矛盾态被误判为未触碰放行**：原 `neverTouched = (-not OriginalSaved) -or (-not Attempted)`，当 `OriginalSaved=false` 但 `Attempted=true` 时仍被认定为从未触碰，存在放行风险。
  - **修复**：“从未触碰”只以 `Attempted=false` 为准，`OriginalSaved` 仅作观测字段；`OriginalSaved=false` 但 `Attempted=true` 属矛盾/状态不可信，fail-closed 保留现场、不得清理。`RestoreOk=true` 且核验成功仍允许清理；合法 Skip 且 `Attempted=false` 允许清理；其余未恢复成功/状态不可信一律保留现场。
- **问题二 · 生产清理分流缺集成回归**：此前测试主要覆盖决策函数与清理函数本身，未真正覆盖生产调用处完整分流。
  - **修复**：三态分流 + 清理决策 + 清理动作抽为可注入 `Invoke-W1ProductionFlow`，生产块与回归调用同一函数，不另复制近似逻辑；返回 `Status/CanClean/Retain/Cleaned/CleanupError/RestoreFailure/CleanupFailure`，失败归类互斥（RestoreFailure=验证/恢复问题，CleanupFailure=清理问题）。
- **回归覆盖**：六决策情形——D1 Skip/OS=false/At=false 可清理；D2 Skip/OS=true/At=false 可清理；D3 Skip/OS=false/At=true 矛盾态保留现场；D4 Skip/OS=true/At=true 保留现场；D5 Fail/At=true/RestoreOk=false 保留现场；D6 Pass/RestoreOk=true 可清理。四生产流情形——F1 合法 Skip 清理成功（只记 SKIP、不记恢复失败、目录已删）；F2 Fail 已尝试恢复失败（记一次恢复 FAIL、保留现场、不执行清理、目录保留）；F3 Pass 清理成功（只记 PASS、目录已删）；F4 合法 Skip 清理失败（仍记 SKIP、独立记清理问题 FAIL、不得记为恢复失败、目录保留）。各断言状态、成败、失败原因与目录保留；清理失败目录用真实 Remover 清理无残留。
- **未验证（环境阻断，不计通过）**：Windows 本机实跑全部分组、PS 5.1 本机执行、真实 ACL 拒绝读属性、三层 ACL 完整恢复与无关 Deny 保留、真实 Windows ACL 下清理决策与目录删除行为等均无实测证据；本轮决策与分流逻辑为静态核查 + 纯函数/Linux 替身回归，未在 Windows 本机运行。Linux 隔离内 AST/静态/模拟回归不冒充 Windows 实测。
- **边界确认**：未连云盘 / 未用真实凭据 / 未触正式书库与正式数据库 / 未执行真实上传下载删除覆盖迁移 / 未解除 fail-closed / 未改 `src/ncm2/`、`tests/`、公共模块与正式测试 / 未放宽回归 / 未让用户改脚本或绕过检查。UV-10、D5-2、UV-7、C1–C4 等既有挂账继续保留。停在待 ChatGPT 独立复核状态；复核通过前不允许用户开始 Windows 实测，不进入 G1，不宣布 G0 通过。

**笔 84 复核问题、修复与未验证事项（ChatGPT 独立复核未通过后整改）**

- **问题一 · Retain 返回的是清理前决策而非最终实际状态**：原 `Invoke-W1ProductionFlow` 直接回传决策函数的 `Retain`，当决策允许清理但实际删除失败时，目录仍存在、`CleanupFailure=true`，而 `Retain` 仍可能为 false。
  - **修复**：`Retain` 改按最终实际状态重算——仅 `CanClean -and Cleaned`（现场确实清理成功）才 `Retain=false`；清理未执行、恢复失败、清理失败、删除后复查仍存在一律 `Retain=true`。未放宽任何清理放行条件。
- **问题二 · 三态计数缺直接断言**：此前 F1–F4 只检查 Status 与失败布尔值，未直接断言最终 PASS/SKIP/FAIL 计数与失败来源。
  - **修复**：三态分流与清理结果记录抽为共用 `Invoke-W1ProductionTally`，生产 Windows 块与回归调用同一套归类逻辑，不另写近似统计；`RecordGlobal` 开关控制是否写全局 `$script:Pass/Skip/Fail`，回归注入场景只取增量、不把故意注入的失败票计入全局汇总。
- **回归覆盖**：F1 Skip 清理成功（PASS=0/SKIP=1/FAIL=0，Retain=false，目录已删）；F2 Fail 已尝试恢复失败（PASS=0/SKIP=0/FAIL=1 恢复失败，Retain=true，目录保留、不调 Remover）；F3 Pass 清理成功（PASS=1/SKIP=0/FAIL=0，Retain=false，目录已删）；F4 Skip 清理失败（PASS=0/SKIP=1/FAIL=1 清理问题非恢复失败，Retain=true，目录保留）；F5 Remover 表面成功但复查仍存在（CleanupFailure=true、Retain=true、RestoreFailure=false，记一条清理 FAIL）。各断言计数增量、失败来源、清理是否执行与目录保留；注入失败目录用真实 Remover 清理无残留。
- **未验证（环境阻断，不计通过）**：Windows 本机实跑全部分组、PS 5.1 本机执行、真实 ACL 拒绝读属性、三层 ACL 完整恢复与无关 Deny 保留、真实 Windows ACL 下清理决策与目录删除行为等均无实测证据；本轮 Retain 判定与计数逻辑为静态核查 + 纯函数/Linux 替身回归，未在 Windows 本机运行。Linux 隔离内 AST/静态/模拟回归不冒充 Windows 实测。
- **边界确认**：未连云盘 / 未用真实凭据 / 未触正式书库与正式数据库 / 未执行真实上传下载删除覆盖迁移 / 未解除 fail-closed / 未改 `src/ncm2/`、`tests/`、公共模块与正式测试 / 未放宽回归 / 未让用户改脚本或绕过检查。UV-10、D5-2、UV-7、C1–C4 等既有挂账继续保留。停在待 ChatGPT 独立复核状态；复核通过前不允许用户开始 Windows 实测，不进入 G1，不宣布 G0 通过。

**笔 86 复核问题、修复与未验证事项（ChatGPT 独立复核未通过后整改）**

- **问题 · 生产记账开关未启用**：`Invoke-W1ProductionTally` 定义了 `[switch]$RecordGlobal` 但默认关闭；回归调用显式 `-RecordGlobal:$false` 且只读返回增量，因此回归计数正常；但 Windows 生产调用未传该开关，导致不执行 Assert-Pass/Assert-Skip/Assert-Fail，返回增量又被丢弃，W1 结果不会进入全局统计。
  - **修复**：`RecordGlobal` 默认改为开启（`$true`），生产调用显式传入 `-RecordGlobal` 实际写全局 `$script:Pass/Skip/Fail`；返回的 `dPass/dSkip/dFail` 仅为归类增量，生产不再把返回增量手动叠加到全局，避免重复记账。回归仍显式 `-RecordGlobal:$false`，只取增量、不污染全局汇总。Retain、清理决策、ACL 恢复、三态分类规则均未改动。
- **回归覆盖（T1–T5，均调用生产共用函数，不另写近似统计）**：T1 生产模式 Pass 全局只 +1 PASS；T2 生产模式 Skip 全局只 +1 SKIP；T3 生产模式 Fail 恢复失败全局只 +1 FAIL、不重复；T4 生产模式 Skip+清理失败全局 SKIP+1/FAIL+1，失败归类为清理问题而非恢复失败；T5 `RecordGlobal=false` 全局三计数完全不变、返回增量正确。每项前后读取 `$script:Pass/Skip/Fail` 差值，不只看函数返回值；生产模式注入票在断言后回滚，不污染最终汇总。
- **未验证（环境阻断，不计通过）**：Windows 本机实跑全部分组、PS 5.1 本机执行、真实 ACL 拒绝读属性、三层 ACL 完整恢复与无关 Deny 保留、真实 Windows ACL 下记账与目录删除行为等均无实测证据；本轮记账开关与计数逻辑为静态核查 + 纯函数/Linux 替身回归，未在 Windows 本机运行。Linux 隔离内 AST/静态/模拟回归不冒充 Windows 实测。
- **边界确认**：未连云盘 / 未用真实凭据 / 未触正式书库与正式数据库 / 未执行真实上传下载删除覆盖迁移 / 未解除 fail-closed / 未改 `src/ncm2/`、`tests/`、公共模块与正式测试 / 未放宽回归 / 未让用户改脚本或绕过检查。UV-10、D5-2、UV-7、C1–C4 等既有挂账继续保留。停在待 ChatGPT 独立复核状态；复核通过前不允许用户开始 Windows 实测，不进入 G1，不宣布 G0 通过。

**笔 88 计数回滚收口与反向自检（ChatGPT 独立复核未通过后整改）**

- **问题 · 断言结果被计数回滚清除**：T1–T4 原流程为保存基线 → 调用生产记账函数 → `Assert-That` 核对全局差值 → 把 `$script:Pass/Skip/Fail` 整体恢复到基线。最后一步会连同 `Assert-That` 失败产生的 FAIL 一起清除，导致回归失败可能不进入最终 FAIL 统计；注入的生产票与断言票共用同一组全局计数，整体回滚无法区分。
  - **修复**：抽出 `Undo-W1InjectedTally`，只按 Tally 返回的 `dPass/dSkip/dFail` 抵消本轮注入增量；T1–T4 顺序改为保存基线 → 注入生产票 → 快照实际增量（局部变量，此阶段不产生断言票）→ 只抵消注入票 → 再执行 `Assert-That`。断言在抵消之后产生，其 PASS/FAIL 留在全局、不被整体回滚清掉。未改动 RecordGlobal 生产记账开关、Retain 最终状态、三态分类、清理决策、ACL 恢复规则。
- **反向自检 R1–R4（可开关触发，正常回归不运行）**：环境变量 `W1_TALLY_FAULT_SELFTEST=1` 时，对 Pass / Skip / Fail / Skip+清理失败四类各注入一票，分别构造可控错误预期：断言必须产生一条 FAIL 并保留进最终汇总；注入的生产 PASS/SKIP/FAIL 票抵消后不污染统计。每项核对注入票清零、返回增量与预期一致、断言 FAIL 抵消注入后仍保留。R1 对应 Pass、R2 对应 Skip、R3 对应 Fail、R4 对应 Skip+清理失败。
- **回归实测（Linux 隔离内，纯函数/Linux 替身）**：正常模式（开关关）T1–T5 全部通过，`PASS=260 / FAIL=0 / SKIP=6`，退出码 0，分组 87，AST 三文件 0 parse errors，临时目录无残留；反向自检模式（开关开）`PASS=280 / FAIL=4 / SKIP=6`，退出码 1，4 条 FAIL 为预期保留的断言失败（R1–R4 各 1 条），注入生产票已抵消、未污染汇总。
- **未验证（环境阻断，不计通过）**：Windows 本机实跑全部分组、PS 5.1 本机执行、真实 ACL 拒绝读属性、三层 ACL 完整恢复、真实 Windows 记账与目录删除行为等均无实测证据；本轮计数回滚顺序与反向自检为静态核查 + 纯函数/Linux 替身回归，未在 Windows 本机运行。Linux 隔离内 AST/静态/模拟回归不冒充 Windows 实测。
- **边界确认**：未连云盘 / 未用真实凭据 / 未触正式书库与正式数据库 / 未执行真实上传下载删除覆盖迁移 / 未解除 fail-closed / 未改 `src/ncm2/`、`tests/`、公共模块 `verify_common.ps1`、正式测试与 `Run-WindowsVerify.ps1` / 未放宽回归 / 未让用户改脚本或绕过检查。UV-10、D5-2、UV-7、C1–C4 等既有挂账继续保留。停在待 ChatGPT 独立复核状态；复核通过前不允许用户开始 Windows 实测，不进入 G1，不宣布 G0 通过。

**笔 71 W1 ACL 原始权限完整恢复（`eb6fbbbc54044ed35d73fe784127e14cf27a7987`，父 `bd7e38b5eb0b15d03ea3d4f5904805eb04cc1b20`）· 历史版本，已被笔 74 取代，不作当前可运行版本推荐**

基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/eb6fbbbc54044ed35d73fe784127e14cf27a7987/_tmp-ncm2-stage2d/ncm2/`

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `scripts/Run-WindowsVerify.ps1` | 28402 | `004f76b9ef68804369d9f73bf37e6e0277d3a19e022930a90e59b76761c66638` | `https://raw.githubusercontent.com/loriYu/AO3Reader/eb6fbbbc54044ed35d73fe784127e14cf27a7987/_tmp-ncm2-stage2d/ncm2/scripts/Run-WindowsVerify.ps1` |
| `scripts/verify_common.ps1` | 30890 | `538261171c365e231ca4f671c3e54e8762a3cfab0781ad5296b8b28ac559ce94` | `https://raw.githubusercontent.com/loriYu/AO3Reader/eb6fbbbc54044ed35d73fe784127e14cf27a7987/_tmp-ncm2-stage2d/ncm2/scripts/verify_common.ps1` |
| `scripts/test_windows_verify_isolation.ps1` | 80456 | `6c630816afc55b68b0c411335947178da9487fa0282c55c414c9c79c58216806` | `https://raw.githubusercontent.com/loriYu/AO3Reader/eb6fbbbc54044ed35d73fe784127e14cf27a7987/_tmp-ncm2-stage2d/ncm2/scripts/test_windows_verify_isolation.ps1` |
| `scripts/check_windows_script_static.py` | 21444 | `242446fc369bfae42bb3265dbadde890cfa3f5e54eb282b73cc5c784a9018e39` | `https://raw.githubusercontent.com/loriYu/AO3Reader/eb6fbbbc54044ed35d73fe784127e14cf27a7987/_tmp-ncm2-stage2d/ncm2/scripts/check_windows_script_static.py` |

> 规则（笔 71）：W1 采用三层 ACL 状态——`$originalAcl`（任何修改之前保存的真正原始 ACL）、`$fixtureAcl`（原始 ACL + 一条与本次无关的 Write Deny 夹具基准）、拒绝态（夹具基准 + 本次 Read Deny）。恢复先回夹具基准移除本次 Read Deny，再回真正原始 ACL；`Compare-AclRules` 完整比对 Access 规则集合（身份/权限/类型/继承/传播标志），不只看 Deny 数量，不留测试添加权限。构造、真实拒绝验证、ACL 恢复三阶段分别记录；仅首次 Set-Acl 成功前的环境不可构造记 SKIP，其后夹具设置异常、验证异常、结果不符、恢复异常一律记 FAIL；恢复 try 不受前面断言失败影响必须执行。原始 ACL 恢复核验成功后才删除测试目录，恢复失败保留现场并 FAIL。平台判断：`Test-IsWindowsPlatform` 纯函数不变，新增 `Get-RuntimeIsWinVar` 仅 PS 7.x 读取 `$IsWindows`，PS 5.1 分支不触碰未定义变量。本轮未改公共模块四态判定与 fail-closed 口径；祖先链检查与创建之间仍有 TOCTOU 窗口，只能缩小、不能消除。

**笔 71 复核问题、修复与未验证事项（ChatGPT 独立复核未通过后整改）**

- **问题一 · 恢复的 ACL 不是真正原始 ACL**：原顺序先加测试 Write Deny 再保存 `$savedAcl`，finally 回写的是已带测试 Write Deny 的 ACL，测试结束可能留下测试添加的权限。
  - **修复**：任何 ACL 修改之前先保存 `$originalAcl`；无关 Write Deny 作为独立夹具状态建立后再保存 `$fixtureAcl`；Read Deny 的添加/验证/恢复以夹具基准为准；W1 完成后先回夹具基准、再回真正原始 ACL；`Compare-AclRules` 完整核对规则集合，确认无测试残留。
- **问题二 · catch 把真实失败误分类为 SKIP**：原 catch 把整个测试过程异常统一记 SKIP。
  - **修复**：区分三阶段——首次 Set-Acl 成功前确实无法构造受控 ACL 才记 SKIP；ACL 已成功设置后，真实函数执行异常、结果不符合预期、权限恢复异常一律记 FAIL，不包装成环境不支持；`$aclBuilt/$verifyOk/$restoreOk` 分别记录构造/验证/恢复结果；finally 等价的恢复步骤不受前面断言失败影响。
- **问题三 · 临时目录残留**：W1 自建 `wTarget` 测试目录此前不在恢复后清理范围。
  - **修复**：原始 ACL 恢复并核验成功后才安全删除测试目录及其测试文件；恢复失败不强行删除、保留现场并记录路径与原因；删除失败记 FAIL；不影响其他测试目录或外部目标。
- **平台判断顺带核对**：调用处不再直接引用未定义的 `$IsWindows`；PS 5.1 只依赖 `$env:OS` 判 Windows，PS 7.x 需要回退时才读取 `$IsWindows`；平台判定结果不变。
- **回归覆盖（真实调用公共模块，不复刻近似逻辑）**：P1–P4 平台判断纯函数；K1 keeper 哈希三态；E1–E4、C2/C4/C5/O/Q/R 外部目标 SHA-256 一致；W1 真实 ACL 拒绝（Windows 受控 ACL；Linux chmod 000 不可模拟则如实 SKIP 并记原因）；既有 U1–U6/V1–V2/S1–S4 继续通过。
- **SKIP 口径（环境不可靠模拟，不伪造通过）**：Linux 普通用户 chmod 000 仍可读目录属性、无法模拟 Windows ACL 拒绝读属性，W1 在 Linux 标 SKIP 并记录环境原因，不计 PASS；Junction（Linux 不可建）、不可枚举/类型未知、竞态替换窗口继续标 SKIP。SKIP 与 PASS 分别计数，不把 SKIP 计作通过。
- **未验证（环境阻断，不计通过）**：Windows 本机实跑全部分组、PS 5.1 本机执行、真实 ACL 拒绝读属性、三层 ACL 完整恢复与无关 Deny 保留、测试目录清理在 Windows 下的实际行为、Junction/Symlink 祖先链行为、路径/盘符/Unicode、文件锁/占用/原子替换/DB 关闭、SQLite 并发、PySide6 启动信号关闭等均无实测证据；本轮 PS 5.1 兼容与 ACL 恢复逻辑为静态核查 + 纯函数/Linux 隔离回归，未在 Windows 本机运行。Linux 隔离内 AST/静态/模拟回归不冒充 Windows 实测。TOCTOU 风险只能缩小、不能消除。
- **边界确认**：未连云盘 / 未用真实凭据 / 未触正式书库与正式数据库 / 未执行真实上传下载删除覆盖迁移 / 未解除 fail-closed / 未改 `src/ncm2/`、`tests/`、公共模块与正式测试 / 未放宽回归 / 未让用户改脚本或绕过检查。UV-10、D5-2、UV-7、C1–C4 等既有挂账继续保留。停在待 ChatGPT 独立复核状态；复核通过前不允许用户开始 Windows 实测，不进入 G1，不宣布 G0 通过。

**笔 68 C10 兼容性与断言加固（`1cbee587485e70b0c2a8a5a18737e55b95c4672e`，父 `a975422fcdba75a816ab5b9223ddaf08cf35ba56`）· 历史版本，已被笔 71 取代，不作当前可运行版本推荐**

基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/1cbee587485e70b0c2a8a5a18737e55b95c4672e/_tmp-ncm2-stage2d/ncm2/`

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `scripts/Run-WindowsVerify.ps1` | 28402 | `004f76b9ef68804369d9f73bf37e6e0277d3a19e022930a90e59b76761c66638` | `https://raw.githubusercontent.com/loriYu/AO3Reader/1cbee587485e70b0c2a8a5a18737e55b95c4672e/_tmp-ncm2-stage2d/ncm2/scripts/Run-WindowsVerify.ps1` |
| `scripts/verify_common.ps1` | 30890 | `538261171c365e231ca4f671c3e54e8762a3cfab0781ad5296b8b28ac559ce94` | `https://raw.githubusercontent.com/loriYu/AO3Reader/1cbee587485e70b0c2a8a5a18737e55b95c4672e/_tmp-ncm2-stage2d/ncm2/scripts/verify_common.ps1` |
| `scripts/test_windows_verify_isolation.ps1` | 77373 | `fb86789e4719ffa01cccb94e1f01c403d8b4bc0a7bcda29b45f3a3f281368ef8` | `https://raw.githubusercontent.com/loriYu/AO3Reader/1cbee587485e70b0c2a8a5a18737e55b95c4672e/_tmp-ncm2-stage2d/ncm2/scripts/test_windows_verify_isolation.ps1` |
| `scripts/check_windows_script_static.py` | 21444 | `242446fc369bfae42bb3265dbadde890cfa3f5e54eb282b73cc5c784a9018e39` | `https://raw.githubusercontent.com/loriYu/AO3Reader/1cbee587485e70b0c2a8a5a18737e55b95c4672e/_tmp-ncm2-stage2d/ncm2/scripts/check_windows_script_static.py` |

> 规则（笔 68）：回归脚本内 `Test-IsWindowsPlatform` 纯函数判定平台——`$env:OS` 为 `Windows_NT` 即判 Windows；PS 7.x 无 OS 线索时才回退 `$IsWindows`；PS 5.1 不读取未定义变量。W1 ACL 测试前保存原始 ACL，仅施加本次拒绝规则，结束后回写保存的 ACL（不遍历删除 Deny 规则），并断言原有无关 Deny 规则保留、本次新增规则已恢复；恢复失败记 FAIL，不静默吞掉。外部目标 keeper 测试前后读取 SHA-256 比对，文件不存在/内容变化/读取失败均判 FAIL。本轮未改公共模块四态判定与 fail-closed 口径；祖先链检查与创建之间仍有 TOCTOU 窗口，只能缩小、不能消除。

**笔 68 复核问题、修复与未验证事项（ChatGPT 独立复核未通过后整改）**

- **问题一 · PS 5.1 系统判断不可靠**：回归脚本用 `$IsWindows` 判断平台；该自动变量在 Windows PowerShell 5.1 中不可用，5.1 下会错误进入 Linux chmod 分支。
  - **修复**：抽出纯函数 `Test-IsWindowsPlatform`（OS 环境变量优先，PS 7.x 回退 `$IsWindows`）；P1–P4 纯函数回归覆盖 PS 5.1 Windows、PS 7.x Windows、PS 7.x Linux，以及 5.1 不传 IsWinVar 仍按 OS 判定；生产调用经参数传入，不在 5.1 读取未定义变量。静态核查未使用 PS 7 专有语法（`??`/`?.`/`Join-String`/`-Parallel` 等）。
- **问题二 · W1 ACL 恢复可能误删原有权限**：原 finally 删除目录 ACL 中所有 Deny 规则，可能清除原有无关 Deny；恢复异常被空 catch 静默吞掉。
  - **修复**：测试前保存原始 ACL，另预置一条与本次测试无关的 Write Deny 作为回归装置；仅加本次 Read Deny；结束后回写保存的 ACL，校验恢复后无关 Write Deny 仍在、本次 Read Deny 已移除；恢复失败记 FAIL。不修改测试目录以外权限。
- **问题三 · 外部目标完整性断言不足**：原 `Assert-AncestorRejected` 仅检查 keeper.txt 是否存在。
  - **修复**：测试前记录 keeper SHA-256，测试后重读比对；不存在/变化/读取失败均 FAIL。K1 反向用例校验哈希可读非空、内容变化后改变、缺失返回 null。E1–E4 与 C2/C4/C5/O/Q/R 外部目标断言统一走 `Assert-KeeperUnchanged`。
- **回归覆盖（真实调用公共模块，不复刻近似逻辑）**：P1–P4 平台判断；K1 keeper 哈希三态；E1–E4、C2/C4/C5/O/Q/R 外部目标 SHA-256 一致；W1 真实 ACL 拒绝（Windows 受控 ACL；Linux chmod 000 不可模拟则如实 SKIP 并记原因）；既有 U1–U6/V1–V2/S1–S4 继续通过。
- **SKIP 口径（环境不可靠模拟，不伪造通过）**：Linux 普通用户 chmod 000 仍可读目录属性、无法模拟 Windows ACL 拒绝读属性，W1 在 Linux 标 SKIP 并记录环境原因，不计 PASS；Junction（Linux 不可建）、不可枚举/类型未知、竞态替换窗口继续标 SKIP。SKIP 与 PASS 分别计数，不把 SKIP 计作通过。
- **未验证（环境阻断，不计通过）**：Windows 本机实跑全部分组、PS 5.1 本机执行、真实 ACL 拒绝读属性与 ACL 精确恢复、Junction/Symlink 祖先链行为、路径/盘符/Unicode、文件锁/占用/原子替换/DB 关闭、SQLite 并发、PySide6 启动信号关闭、临时目录残留等均无实测证据；本轮 PS 5.1 兼容性为静态核查 + 纯函数回归，未在 Windows 本机运行。Linux 隔离内 AST/静态/模拟回归不冒充 Windows 实测。TOCTOU 风险只能缩小、不能消除。
- **边界确认**：未连云盘 / 未用真实凭据 / 未触正式书库与正式数据库 / 未执行真实上传下载删除覆盖迁移 / 未解除 fail-closed / 未改 `src/ncm2/`、`tests/`、公共模块与正式测试 / 未放宽回归 / 未让用户改脚本或绕过检查。UV-10、D5-2、UV-7、C1–C4 等既有挂账继续保留。停在待 ChatGPT 独立复核状态；复核通过前不允许用户开始 Windows 实测，不进入 G1，不宣布 G0 通过。

**笔 66 C10 异常分支真实回归（`bf5b5590cc16127e2a319f8a0a64d899d377ce83`，父 `a26f2d103db4722d75c6b4e466a2ee4110dce97d`）· 历史版本，已被笔 68 取代，不作当前可运行版本推荐**

- **问题 · C10 三类异常原直接无条件 SKIP，证据不足**：回归脚本对「祖先目录存在但无权读取」「属性读取抛异常/目录类型或身份无法确认」「TEMP/TMP 上级路径访问异常」三类直接 `Assert-Skip`，并非 Windows 专有测试的实际实现；文档却写成相应拒绝分支由 Windows 本机回归覆盖。
  - **修复**：三类异常改为调用生产公共模块真实函数——U 段直接调 `Test-AncestorPathPresence` 做四态分类（ItemNotFound→Missing；UnauthorizedAccess/IOException/DirectoryNotFound→Inaccessible；返回 null→Indeterminate；正常目录→Present 对照）；V 段调 `Test-ReparseEntry`，用 reader 替身抛异常触发 Attributes/LinkType catch 分支；E 段端到端调 `Test-AncestorPathLinks` + 替身，覆盖祖先无权读取、身份不可确认（null）、IO 异常、TEMP 祖先异常不被正常 TMP 豁免。替身经可选 scriptblock 钩子注入，其余路径仍走真实 `Get-Item`/成员属性；不另写近似判断逻辑，不只断言代码文本存在。
  - **每个用例断言**：最终判定拒绝、返回原因明确、未创建隔离根、未写身份标记、外部目标 keeper.txt 保留不变。
- **回归覆盖（真实调用公共模块，不复刻近似逻辑）**：U1–U6 四态分类；V1–V2 属性/链接类型读取异常阻断；E1–E4 端到端拒绝与外部目标不变；W1 真实目录访问拒绝（Windows 受控 ACL 拒绝读、测后恢复权限；Linux 探测 chmod 000，若仍 Present 则如实 SKIP 并记原因）；既有 N/O/P/Q/R/T、S1–S4 重叠四类继续通过。
- **SKIP 口径（环境不可靠模拟，不伪造通过）**：Linux 普通用户 chmod 000 仍可读目录属性、无法模拟 Windows ACL 拒绝读属性，W1 在 Linux 标 SKIP 并记录环境原因，不计 PASS；Junction（Linux 不可建）、不可枚举/类型未知、竞态替换窗口继续标 SKIP。SKIP 与 PASS 分别计数，不把 SKIP 计作通过。
- **未验证（环境阻断，不计通过）**：Windows 本机实跑全部分组、真实权限拒绝 / Junction/Symlink 祖先链行为、路径/盘符/Unicode、文件锁/占用/原子替换/DB 关闭、SQLite 并发、PySide6 启动信号关闭、临时目录残留等均无实测证据；Linux 隔离内 AST/静态/模拟回归不冒充 Windows 实测。TOCTOU 风险只能缩小、不能消除。
- **边界确认**：未连云盘 / 未用真实凭据 / 未触正式书库与正式数据库 / 未执行真实上传下载删除覆盖迁移 / 未解除 fail-closed / 未改 `src/ncm2/`、`tests/` 与正式测试 / 未放宽回归 / 未让用户改脚本或绕过检查。UV-10、D5-2、UV-7、C1–C4 等既有挂账继续保留。停在待 ChatGPT 独立复核状态；复核通过前不允许用户开始 Windows 实测，不进入 G1，不宣布 G0 通过。

**笔 64 祖先链四态身份判定（`087c252c5f477a7b93a2d1550cc6f090c103770f`，父 `0ba4d0d7ab57436f74e25eff6a21aa9f65a37edb`）· 历史版本，已被笔 66 取代，不作当前可运行版本推荐**

基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/087c252c5f477a7b93a2d1550cc6f090c103770f/_tmp-ncm2-stage2d/ncm2/`

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `scripts/Run-WindowsVerify.ps1` | 28402 | `004f76b9ef68804369d9f73bf37e6e0277d3a19e022930a90e59b76761c66638` | `https://raw.githubusercontent.com/loriYu/AO3Reader/087c252c5f477a7b93a2d1550cc6f090c103770f/_tmp-ncm2-stage2d/ncm2/scripts/Run-WindowsVerify.ps1` |
| `scripts/verify_common.ps1` | 29455 | `3ac4b3dc61489d314a35e40d9f87482e1fc330af9069ccfa6aa9c3cb04d07573` | `https://raw.githubusercontent.com/loriYu/AO3Reader/087c252c5f477a7b93a2d1550cc6f090c103770f/_tmp-ncm2-stage2d/ncm2/scripts/verify_common.ps1` |
| `scripts/test_windows_verify_isolation.ps1` | 60965 | `3ca21cbdecd3a98250a39210cf78e716e1da07e381303c154b2f3e6d2a5f1657` | `https://raw.githubusercontent.com/loriYu/AO3Reader/087c252c5f477a7b93a2d1550cc6f090c103770f/_tmp-ncm2-stage2d/ncm2/scripts/test_windows_verify_isolation.ps1` |
| `scripts/check_windows_script_static.py` | 21444 | `242446fc369bfae42bb3265dbadde890cfa3f5e54eb282b73cc5c784a9018e39` | `https://raw.githubusercontent.com/loriYu/AO3Reader/087c252c5f477a7b93a2d1550cc6f090c103770f/_tmp-ncm2-stage2d/ncm2/scripts/check_windows_script_static.py` |

> 规则（笔 64）：祖先链每级经 `Test-AncestorPathPresence` 四态判定——Present（存在可读，查 ReparsePoint）/ Missing（确认不存在，仅允许出现在待创建叶子段，已存在祖先之后再出现缺失层级拒绝）/ Inaccessible（访问被拒绝或不可读，拒绝）/ Indeterminate（身份不可确认，拒绝）。不再使用 Test-Path false 直接跳过放行；不跟随链接；保留磁盘根、TEMP/TMP、WorkRoot、Junction/SymbolicLink/其他 ReparsePoint 既有检查。祖先链检查与后续创建之间仍有 TOCTOU 窗口，只能缩小、不能消除。

**笔 64 复核问题、修复与未验证事项（ChatGPT 独立复核未通过后整改）**

- **问题 · 祖先路径不可访问被静默跳过**：原 `Test-AncestorPathLinks` 用 `Test-Path -LiteralPath $dir` 返回 false 即 `continue`。Test-Path false 无法区分路径确实不存在、路径不可访问、判断发生异常；无法判断的路径被静默跳过，与 fail-closed 要求不符。
  - **修复**：新增 `Test-AncestorPathPresence` 四态判定；`Get-Item -ErrorAction Stop` 成功返回对象记 Present；`ItemNotFoundException` 记 Missing；其他异常（拒绝访问 / IO 错误 / 不可读）记 Inaccessible；未抛错但未返回对象记 Indeterminate。Inaccessible / Indeterminate 一律拒绝（退出码 6）；Missing 仅在尚未遇到 Present 的待创建叶子段允许，进入存在区段后再遇 Missing 拒绝，避免缺失层级遮蔽上层已存在祖先的链接检查。未使用 SilentlyContinue、未忽略异常、未默认放行。
- **回归覆盖（真实调用 `Test-AncestorPathLinks` / `Test-AncestorPathPresence`，不复刻近似逻辑）**：正常存在可读祖先→允许；待创建叶子段连续缺失→允许且检查未创建隔离根；TEMP/TMP/WorkRoot 父级 Symlink→拒绝且外部目标保留、隔离根未创建；TEMP/TMP 上级 Junction→SKIP；无权读取、属性抛异常、身份/类型不可确认、TEMP/TMP 上级访问异常→SKIP（Linux 普通用户不可靠模拟）；TEMP/TMP 相同/互不相关/互相嵌套四类重叠边界继续通过。既有 C0、C2/C4/C5/C6/C7、C8/C9 用例继续通过。
- **SKIP 口径（环境不可靠模拟，不伪造通过）**：访问被拒绝、属性读取抛异常、目录类型/身份不可确认、Junction（Windows 专有）、不可枚举/类型未知、检查→创建竞态替换窗口，对应分支在 Linux 标 SKIP，由静态规则、`Test-ReparseEntry` 异常处理与 Windows 本机回归覆盖。
- **未验证（环境阻断，不计通过）**：Windows 本机实跑全部分组、真实权限拒绝 / Junction/Symlink 祖先链行为、路径/盘符/Unicode、文件锁/占用/原子替换/DB 关闭、SQLite 并发、PySide6 启动信号关闭、临时目录残留等均无实测证据；Linux 隔离内 AST/静态/模拟回归不冒充 Windows 实测。TOCTOU 风险只能缩小、不能消除。
- **边界确认**：未连云盘 / 未用真实凭据 / 未触正式书库与正式数据库 / 未执行真实上传下载删除覆盖迁移 / 未解除 fail-closed / 未改 `src/ncm2/`、`tests/` 与正式测试 / 未放宽回归 / 未让用户改脚本或绕过检查。UV-10、D5-2、UV-7、C1–C4 等既有挂账继续保留。停在待 ChatGPT 独立复核状态；复核通过前不允许用户开始 Windows 实测，不进入 G1，不宣布 G0 通过。

**笔 62 祖先链检查 + TEMP/TMP 重叠修正（`bcacd20fd9571118cde7a37efe2110fc39456e66`，父 `006b87afffa05c37de312d4f40c4a54e7510db8d`）· 历史版本，已被笔 64 取代，不作当前可运行版本推荐**

基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/bcacd20fd9571118cde7a37efe2110fc39456e66/_tmp-ncm2-stage2d/ncm2/`

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `scripts/Run-WindowsVerify.ps1` | 28402 | `004f76b9ef68804369d9f73bf37e6e0277d3a19e022930a90e59b76761c66638` | `https://raw.githubusercontent.com/loriYu/AO3Reader/bcacd20fd9571118cde7a37efe2110fc39456e66/_tmp-ncm2-stage2d/ncm2/scripts/Run-WindowsVerify.ps1` |
| `scripts/verify_common.ps1` | 27434 | `2cc90d446b7827e384f1f55c071e72b80f86d4a6153874b87906131f495bebed` | `https://raw.githubusercontent.com/loriYu/AO3Reader/bcacd20fd9571118cde7a37efe2110fc39456e66/_tmp-ncm2-stage2d/ncm2/scripts/verify_common.ps1` |
| `scripts/test_windows_verify_isolation.ps1` | 59121 | `352d3efa7667f09fbc9aeb574fafc9ebcddaf86cec56f2debc6e9276eaf6ce15` | `https://raw.githubusercontent.com/loriYu/AO3Reader/bcacd20fd9571118cde7a37efe2110fc39456e66/_tmp-ncm2-stage2d/ncm2/scripts/test_windows_verify_isolation.ps1` |
| `scripts/check_windows_script_static.py` | 21444 | `242446fc369bfae42bb3265dbadde890cfa3f5e54eb282b73cc5c784a9018e39` | `https://raw.githubusercontent.com/loriYu/AO3Reader/bcacd20fd9571118cde7a37efe2110fc39456e66/_tmp-ncm2-stage2d/ncm2/scripts/check_windows_script_static.py` |

> 规则（笔 62）：创建目录/写标记前逐级检查磁盘根到 WorkRoot 的现存父级链及 TEMP/TMP 本身与父级链；任一级 Junction/SymbolicLink/其他 ReparsePoint、属性不可读、类型未知、身份不可判一律 fail-closed，不跟随链接。路径边界仍仅放行 TEMP/TMP 下一层、叶名符合 `ncm2-win-verify-` 前缀的专用目录；TEMP/TMP 分别完整校验，互相嵌套时的深层子级拒绝；前缀不绕过锚点/工程目录/磁盘根/身份校验。祖先链检查与后续创建之间仍有 TOCTOU 窗口，只能缩小、不能消除。

**笔 62 复核问题、修复与未验证事项（ChatGPT 独立复核未通过后整改）**

- **问题一 · 祖先路径链链接未检查**：原 `Find-ReparseLinks` 只从 WorkRoot 起扫描后代，不查父级；主脚本通过 `Test-AllowedWorkRoot` 后直接创建 WorkRoot、写标记。若 TEMP/TMP 本身或其路径上某级父目录是 Junction/SymbolicLink/其他 ReparsePoint，实际写入位置已被重定向而现有检查发现不了。
  - **修复**：公共模块新增 `Test-AncestorPathLinks`，在任何隔离根写操作之前，逐级检查磁盘根到 WorkRoot 的现存父级链，以及 TEMP/TMP 本身与其父级链；任一级为链接、属性不可读、类型未知、身份/结构不可判一律 fail-closed，不跟随链接；主脚本在边界校验通过后、`Test-Path`/写标记之前调用该函数，失败退出码 6。不以检查 WorkRoot 本身和后代链接代替父级路径检查。
- **问题二 · TEMP/TMP 重叠首匹配退出**：原遍历临时根时命中第一个即退出循环，跳过另一个临时根的限制。
  - **修复**：重构临时根判定，对 TEMP、TMP 分别计算关系（相等/一层/深层/无关），任一相等→拒、任一深层→拒、都不命中→拒；不再提前 break；TEMP 为 TMP 父级、TMP 为 TEMP 父级、二者相同、二者互不相关四类分别校验。
- **回归覆盖（真实调用公共模块函数，不复刻近似逻辑）**：C10 段——正常 TEMP 祖先链无链接→允许；TEMP 本身 Symlink→拒且外部目标保留；TEMP 上级 Junction→SKIP；TMP 本身 Symlink→拒；WorkRoot 父级链接→拒；属性不可读/身份不可判→SKIP；TEMP/TMP 相同→允许；互不相关→允许；TEMP 为 TMP 父级（嵌套）→拒；TMP 为 TEMP 父级（嵌套）→拒。既有 C0 路径边界、C2/C4/C5/C6/C7 链接与身份用例继续通过。
- **SKIP 口径（环境不可靠模拟，不伪造通过）**：Junction（Windows 专有，Linux 不可建）、不可枚举/类型未知、属性不可读、身份不可判、检查→创建竞态替换窗口，对应分支在 Linux 标 SKIP，由静态规则与代码审查覆盖。
- **未验证（环境阻断，不计通过）**：Windows 本机实跑全部分组、真实 Junction/Symlink 祖先链行为、路径/盘符/Unicode、文件锁/占用/原子替换/DB 关闭、SQLite 并发、PySide6 启动信号关闭、临时目录残留等均无实测证据；Linux 隔离内 AST/静态/模拟回归不冒充 Windows 实测。祖先链检查与后续创建之间的 TOCTOU 风险只能缩小、不能消除。
- **边界确认**：未连云盘 / 未用真实凭据 / 未触正式书库与正式数据库 / 未执行真实上传下载删除覆盖迁移 / 未解除 fail-closed / 未改 `src/ncm2/`、`tests/` 与正式测试 / 未放宽回归 / 未让用户改脚本或绕过检查。UV-10、D5-2、UV-7、C1–C4 等既有挂账继续保留。停在待 ChatGPT 独立复核状态；复核通过前不允许用户开始 Windows 实测，不进入 G1，不宣布 G0 通过。

**笔 61 收紧 WorkRoot 放行范围（`97a080d8bf1c79174e1eca586ceee0546b28eb4d`，父 `d44b250b63cda905928d006d9852b39f0006a6fe`）· 历史版本，已被笔 62 取代，不作当前可运行版本推荐**

基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/97a080d8bf1c79174e1eca586ceee0546b28eb4d/_tmp-ncm2-stage2d/ncm2/`

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `scripts/Run-WindowsVerify.ps1` | 27732 | `9fc4d60fda4afbf83f86af11fce3ed0a0c5d8c15f8ba428e5558e846602fd977` | `https://raw.githubusercontent.com/loriYu/AO3Reader/97a080d8bf1c79174e1eca586ceee0546b28eb4d/_tmp-ncm2-stage2d/ncm2/scripts/Run-WindowsVerify.ps1` |
| `scripts/verify_common.ps1` | 24384 | `643a7cad11a18cbb78fb61f43030bc9d6b419af5e44ad7e80e66cc864d296f58` | `https://raw.githubusercontent.com/loriYu/AO3Reader/97a080d8bf1c79174e1eca586ceee0546b28eb4d/_tmp-ncm2-stage2d/ncm2/scripts/verify_common.ps1` |
| `scripts/test_windows_verify_isolation.ps1` | 50820 | `4c2d295fcfcb0228eeebd7c7800d6d1178400d3eaefeb844893ad7e2918b09e7` | `https://raw.githubusercontent.com/loriYu/AO3Reader/97a080d8bf1c79174e1eca586ceee0546b28eb4d/_tmp-ncm2-stage2d/ncm2/scripts/test_windows_verify_isolation.ps1` |
| `scripts/check_windows_script_static.py` | 21444 | `242446fc369bfae42bb3265dbadde890cfa3f5e54eb282b73cc5c784a9018e39` | `https://raw.githubusercontent.com/loriYu/AO3Reader/97a080d8bf1c79174e1eca586ceee0546b28eb4d/_tmp-ncm2-stage2d/ncm2/scripts/check_windows_script_static.py` |

**笔 59 路径规则修复（`f39a928638980e9bee39c36760ade4ba16c9beaf`，父 `a92fa157a215260d76a914da4f7f8ec166b2c829`）· 历史版本，已被笔 61 取代，不作当前可运行版本推荐**

基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/f39a928638980e9bee39c36760ade4ba16c9beaf/_tmp-ncm2-stage2d/ncm2/`

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `scripts/Run-WindowsVerify.ps1` | 27732 | `9fc4d60fda4afbf83f86af11fce3ed0a0c5d8c15f8ba428e5558e846602fd977` | `https://raw.githubusercontent.com/loriYu/AO3Reader/f39a928638980e9bee39c36760ade4ba16c9beaf/_tmp-ncm2-stage2d/ncm2/scripts/Run-WindowsVerify.ps1` |
| `scripts/verify_common.ps1` | 23307 | `b139225d0570d9322cfddbc8187a5fa47ff2204b9cc0c4ff6452595ec9b5dd51` | `https://raw.githubusercontent.com/loriYu/AO3Reader/f39a928638980e9bee39c36760ade4ba16c9beaf/_tmp-ncm2-stage2d/ncm2/scripts/verify_common.ps1` |
| `scripts/test_windows_verify_isolation.ps1` | 47527 | `ed1645fd7820f1464f470b2e40cf5fea845e95f8aac4821436f681fa8e045cdd` | `https://raw.githubusercontent.com/loriYu/AO3Reader/f39a928638980e9bee39c36760ade4ba16c9beaf/_tmp-ncm2-stage2d/ncm2/scripts/test_windows_verify_isolation.ps1` |
| `scripts/check_windows_script_static.py` | 21444 | `242446fc369bfae42bb3265dbadde890cfa3f5e54eb282b73cc5c784a9018e39` | `https://raw.githubusercontent.com/loriYu/AO3Reader/f39a928638980e9bee39c36760ade4ba16c9beaf/_tmp-ncm2-stage2d/ncm2/scripts/check_windows_script_static.py` |

### 6.15 G0 Windows 实测准备交付（第九轮）· Raw 链接与本地双匹配值（推送后远端核验）

> 本轮无业务源码 / 测试改动；`scripts/` 四脚本未改动（哈希同 §6.14 第八轮版本）；新增 `docs/windows-verify-delivery/` 7 份交付文档与附件包 ZIP。AST 三文件 0 错误、行为回归 PASS=98/FAIL=0/SKIP=4，Linux 静态/AST/模拟回归不冒充 Windows 实测。

基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/1b499241aa88dac5cf937ed4cfa4baf9fb290d22/_tmp-ncm2-stage2d/ncm2/`

**笔 45 第九轮准备交付（`1b499241aa88dac5cf937ed4cfa4baf9fb290d22`，父 `9cd33bb3f2fdb989e1cc7c7018622b980a5ef90c`）**

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `docs/windows-verify-delivery/Windows 实测操作说明.md` | 11041 | `09930fd53b56108b4c2420a9cd59ecfc4564005bc7afc8ef0f718dc9f84d72a9` | `https://raw.githubusercontent.com/loriYu/AO3Reader/1b499241aa88dac5cf937ed4cfa4baf9fb290d22/_tmp-ncm2-stage2d/ncm2/docs/windows-verify-delivery/Windows%20%E5%AE%9E%E6%B5%8B%E6%93%8D%E4%BD%9C%E8%AF%B4%E6%98%8E.md` |
| `docs/windows-verify-delivery/Windows 运行前检查清单.md` | 3027 | `e9f7db70201deb864b126106d4f1135d1d8b832f3812fdad648987cf00cf7f45` | `https://raw.githubusercontent.com/loriYu/AO3Reader/1b499241aa88dac5cf937ed4cfa4baf9fb290d22/_tmp-ncm2-stage2d/ncm2/docs/windows-verify-delivery/Windows%20%E8%BF%90%E8%A1%8C%E5%89%8D%E6%A3%80%E6%9F%A5%E6%B8%85%E5%8D%95.md` |
| `docs/windows-verify-delivery/Windows 异常停止与现场保留说明.md` | 8271 | `adf7bc565aaa55fc438226a815680ab87a97bcd030d8250e55444ebb2cb413d2` | `https://raw.githubusercontent.com/loriYu/AO3Reader/1b499241aa88dac5cf937ed4cfa4baf9fb290d22/_tmp-ncm2-stage2d/ncm2/docs/windows-verify-delivery/Windows%20%E5%BC%82%E5%B8%B8%E5%81%9C%E6%AD%A2%E4%B8%8E%E7%8E%B0%E5%9C%BA%E4%BF%9D%E7%95%99%E8%AF%B4%E6%98%8E.md` |
| `docs/windows-verify-delivery/Windows 隔离验证安全边界.md` | 5571 | `edd7f949ff264d22d0852e2935b04b549d65caca1fa5a68b4e8288febeb4ceee` | `https://raw.githubusercontent.com/loriYu/AO3Reader/1b499241aa88dac5cf937ed4cfa4baf9fb290d22/_tmp-ncm2-stage2d/ncm2/docs/windows-verify-delivery/Windows%20%E9%9A%94%E7%A6%BB%E9%AA%8C%E8%AF%81%E5%AE%89%E5%85%A8%E8%BE%B9%E7%95%8C.md` |
| `docs/windows-verify-delivery/Windows 验证工具文件清单.txt` | 4238 | `7a0ce24ec9f8ceef5ee49608264791f19800de1133bc3acd6976223cb6e9e2c1` | `https://raw.githubusercontent.com/loriYu/AO3Reader/1b499241aa88dac5cf937ed4cfa4baf9fb290d22/_tmp-ncm2-stage2d/ncm2/docs/windows-verify-delivery/Windows%20%E9%AA%8C%E8%AF%81%E5%B7%A5%E5%85%B7%E6%96%87%E4%BB%B6%E6%B8%85%E5%8D%95.txt` |
| `docs/windows-verify-delivery/Windows 实测结果回传说明.md` | 3618 | `c7f486956bb6d8fd9eca57c70c220dfc720ecd5c9581aa8bb60d8e3b2c6260a7` | `https://raw.githubusercontent.com/loriYu/AO3Reader/1b499241aa88dac5cf937ed4cfa4baf9fb290d22/_tmp-ncm2-stage2d/ncm2/docs/windows-verify-delivery/Windows%20%E5%AE%9E%E6%B5%8B%E7%BB%93%E6%9E%9C%E5%9B%9E%E4%BC%A0%E8%AF%B4%E6%98%8E.md` |
| `docs/windows-verify-delivery/本轮交付报告.md` | 见入库版本 | 见入库版本 | `https://raw.githubusercontent.com/loriYu/AO3Reader/8a1109e0d984b15d3ca8ee58fde53259c55a6f8b/_tmp-ncm2-stage2d/ncm2/docs/windows-verify-delivery/%E6%9C%AC%E8%BD%AE%E4%BA%A4%E4%BB%98%E6%8A%A5%E5%91%8A.md` |
| `docs/windows-verify-delivery/完整附件包.zip` | 52909 | `04193822f215b027385dcf28fb198db0cbef4321a9f7aca7bb7aaf84bc1a3e38` | `https://raw.githubusercontent.com/loriYu/AO3Reader/1b499241aa88dac5cf937ed4cfa4baf9fb290d22/_tmp-ncm2-stage2d/ncm2/docs/windows-verify-delivery/%E5%AE%8C%E6%95%B4%E9%99%84%E4%BB%B6%E5%8C%85.zip` |
| 四脚本（未改动，哈希同 §6.14） | — | 见 §6.14 | `https://raw.githubusercontent.com/loriYu/AO3Reader/156bdffb2c260262b1d237b70bd8f93630f7567e/_tmp-ncm2-stage2d/ncm2/scripts/` |
| 本台账（笔 45 版本） | 146711 | `0fdbfdbcda8f95ca6e9ab019b492b509d06ebb642ed0dbf86643827c1aa815b5` | `https://raw.githubusercontent.com/loriYu/AO3Reader/1b499241aa88dac5cf937ed4cfa4baf9fb290d22/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-%E9%9A%94%E7%A6%BB%E6%94%B6%E5%8F%A3_%E7%8E%B0%E7%8A%B6%E6%A0%B8%E6%9F%A5%E4%B8%8E%E7%BC%BA%E5%8F%A3%E6%A0%B8%E5%AE%9A.md` |

> 核验：八个交付文件 + 四脚本共十二文件，远端 HTTP 均为 200，远端字节数与 SHA-256 与本地逐字节匹配（MATCH=YES）；台账自身哈希以笔 45 版本为准，回填笔不再回填自身哈希。

### 6.16 G0 第十轮 · 交付报告提交链 / Raw / 附件记录修正（推送后远端核验）

> 本轮只修第九轮交付报告的提交链、Raw 引用与附件交付记录；`src/ncm2/`、`tests/`、四个 `scripts/` 零改动；未执行 Windows 主验证脚本，不开展 Windows 实测。

**概念区分（不混写）**：

| 角色 | SHA |
|---|---|
| 主交付提交（笔 45） | `1b499241aa88dac5cf937ed4cfa4baf9fb290d22` |
| 回填提交（笔 46） | `7123c856a0789b321a4433af60ad9af7e431c237` |
| 附件上传状态补登（笔 47） | `8a1109e0d984b15d3ca8ee58fde53259c55a6f8b` |
| 收尾补登（笔 48） | `fb9364fd7d7b2a2105018b079e65ccf16501ee36` |
| 第九轮收尾 HEAD（历史） | `2bc00b2af0b6d69664a1747ef5e6c4916912c0ff` |
| 第十轮修正提交（笔 49） | `ed54ec9536efccdca5e0dc22d421c57a0d76762f` |
| 台账回填/口径收口（笔 50，历史中间版本） | `f1432242108da606b846e6018e298a06769405ba` |
| 台账回填（笔 51，历史中间版本） | `dd1bc6fa2fb0255350e3128d0b620df13c44e7e9` |
| 报告 Raw 落 HEAD（笔 52，历史中间版本） | `1f7cd63a85332ed07b6b91709c0f1e4041b507c9` |
| 上传清单回填（笔 53，历史中间版本） | `50a498cc0ce9c9ab6eec17c9ec2f14b8330f3af0` |
| 台账收尾（笔 54，历史中间版本） | `2e547716c2647ae5dbc840ff37fd62d92d6ea234` |
| 第十一轮链补全（笔 55，历史中间版本） | `18d0b50064c2a8f3c9565a4f859f2f309c1555b4` |
| **报告入库提交（笔 56，当前报告文件版本）** | **`33b75776e35ea88e6992176833905a08f7d3b7f3`** |
| 台账回填提交（笔 57，报告入库后） | `ed33a23fc1b2e73fe6573ca12cbcfcf105ca0fec` |
| **当前 main HEAD（父提交为笔 57）** | **`b3aed73669b0003efbdfd46df406fbe03916fe65`** |

**版本口径**：6 份操作文档与 ZIP 自笔 45 后未变，Raw 固定主交付提交 `1b499241…`（主交付文件版本，非最终 HEAD）；四脚本固定当前工具主提交笔 88 `10e23985…`（§6.14b，历史第八轮 `156bdffb…`、笔 59 `f39a9286…`、笔 61 `97a080d8…`、笔 62 `bcacd20…`、笔 64 `087c252…`、笔 66 `bf5b559…`、笔 68 `1cbee58…`、笔 71 `eb6fbbb…`、笔 74 `202591fe…`、笔 78 `7d222a79…`、笔 80 `d76b9675…`、笔 82 `19b81160…`、笔 84 `d2076edf…`、笔 86 `a5c88c1c…` 指纹见 §6.14/§6.14b 保留不改写，旧版本不作当前可运行版本推荐）；报告自身最新版本 Raw 固定指向报告入库提交笔 56 `33b75776…`，**不等于**仓库当前 main HEAD。报告自身字节/SHA-256 记入本节，不在报告内自引用；台账自身不回填自身最终 SHA。

| 文件 | 本地字节 | 本地 sha256 | Raw |
|---|---|---|---|
| `docs/windows-verify-delivery/本轮交付报告.md`（最新版本，报告入库提交） | 15949 | `1dd39daf752437074860259530b2dacdb1378079adfa4af6c2db0b2ed1fdd780` | `https://raw.githubusercontent.com/loriYu/AO3Reader/33b75776e35ea88e6992176833905a08f7d3b7f3/_tmp-ncm2-stage2d/ncm2/docs/windows-verify-delivery/%E6%9C%AC%E8%BD%AE%E4%BA%A4%E4%BB%98%E6%8A%A5%E5%91%8A.md` |
| 6 份操作文档 + ZIP（主交付文件版本，笔 45） | 见 §6.15 | 见 §6.15 | `https://raw.githubusercontent.com/loriYu/AO3Reader/1b499241aa88dac5cf937ed4cfa4baf9fb290d22/_tmp-ncm2-stage2d/ncm2/docs/windows-verify-delivery/` |
| 四脚本（当前工具主提交 §6.14b 笔 88） | 见 §6.14b | 见 §6.14b | `https://raw.githubusercontent.com/loriYu/AO3Reader/10e2398569664a5410459af207b5169e2942c801/_tmp-ncm2-stage2d/ncm2/scripts/` |

> 核验：报告最新版本远端 HTTP 200，字节数 15949、SHA-256 `1dd39daf…` 与本地逐字节匹配（MATCH=YES）；其余主交付文件与脚本沿用 §6.14/§6.15 已核验值，本轮复核十二附件 HTTP 均 200、逐字节 MATCH。

**本轮 12 项附件上传对话清单**（上传前已逐个核对本地字节/SHA-256 与固定 SHA Raw 一致；ZIP 内 10 条目逐一 MATCH；CDN 链接为临时上传地址）：

| 附件 | 字节 | SHA-256（前 12 位） | 对话上传链接 |
|---|---|---|---|
| 完整附件包.zip | 52909 | `04193822f215b0` | https://aka.doubaocdn.com/s/dznmi4kJb7 |
| 本轮交付报告.md | 15949 | `1dd39daf752437` | https://my.feishu.cn/file/WN49b4Jpco3LDXxvI8Bc5v4v61f |
| Windows 实测操作说明.md | 11041 | `09930fd53b5610` | https://my.feishu.cn/file/M5iDbXz2SoMIt6xd67FcBzHU6Ub |
| Windows 运行前检查清单.md | 3027 | `e9f7db70201deb` | https://my.feishu.cn/file/DLb8bSKP7oQmtJxFaDqc9waX6Qb |
| Windows 异常停止与现场保留说明.md | 8271 | `adf7bc565aaa55` | https://my.feishu.cn/file/NAp6b1S4poZyD2xCLk1cS6pd6ad |
| Windows 隔离验证安全边界.md | 5571 | `edd7f949ff264d` | https://my.feishu.cn/file/HF0Gbd3hmoi4B8xmW5gcEvYe6Ph |
| Windows 验证工具文件清单.txt | 4238 | `7a0ce24ec9f8ce` | https://aka.doubaocdn.com/s/XTo4JGu8EY |
| Windows 实测结果回传说明.md | 3618 | `c7f486956bb6d8` | https://my.feishu.cn/file/QarfbRNIuogu8RxYjglcyLSw6hf |
| Run-WindowsVerify.ps1 | 27732 | `9fc4d60fda4afb` | https://aka.doubaocdn.com/s/ClSWPgel7D |
| verify_common.ps1 | 22075 | `6cd49fae258d8c` | https://aka.doubaocdn.com/s/lJCw2n5YBT |
| test_windows_verify_isolation.ps1 | 44937 | `9c3037edfa089e` | https://aka.doubaocdn.com/s/ToUVzY92Ug |
| check_windows_script_static.py | 21444 | `242446fc369bba` | https://aka.doubaocdn.com/s/EbKj20wM6y |


### 6.17 G1 Windows 隔离实测 · 环境阻断记录（推送后远端核验）

> 背景：第十三轮 G0 计数回滚收口 + 反向自检经代码复核通过后，进入 G1「Windows 隔离实测准备与执行」。本轮先做环境盘点与固定版本核验；**会话内不存在任何真实 Windows 10/11 主机**，无法运行 `Run-WindowsVerify.ps1`，整体停在环境阻断状态。本轮未宣布 G0 通过、未进入正式启用、未解除任何安全限制。

**6.17.1 固定版本核验（vm / Linux 实测，非 Windows 实测）**

| 项 | 固定值 / 实测值 |
|---|---|
| 任务书工具版本 | `10e2398569664a5410459af207b5169e2942c801`（笔 88，回归脚本） |
| 任务书业务基线 | `1be266b65994f04c499dcf83f216d40d58144ac5`（主脚本 `-BaselineSha` 默认值） |
| 本地 HEAD / 远端 main | `c8689a46a32727b516dc71032e0bb6669082d1f9`（一致，工作区仅未跟踪 `__pycache__/`、`dev/`） |

四脚本本地字节 / SHA-256（与冻结指纹逐项一致，本轮未改脚本）：

| 脚本 | 字节 | SHA-256 |
|---|---|---|
| `scripts/Run-WindowsVerify.ps1` | 28402 | `004f76b9ef68804369d9f73bf37e6e0277d3a19e022930a90e59b76761c66638` |
| `scripts/verify_common.ps1` | 30890 | `538261171c365e231ca4f671c3e54e8762a3cfab0781ad5296b8b28ac559ce94` |
| `scripts/test_windows_verify_isolation.ps1` | 114442 | `66a68fc4292cd00d58566f271caa58eaf2529aa7c7714db692a76e5c29f1ea0a` |
| `scripts/check_windows_script_static.py` | 21444 | `242446fc369bfae42bb3265dbadde890cfa3f5e54eb282b73cc5c784a9018e39` |

**6.17.2 环境盘点结论（本轮实测）**

- 执行环境仅一个：env_id=vm，设备名「云主机」，Ubuntu 22.04.5 LTS，内核 6.6.95.bck.4-rc6-amd64 x86_64；pwsh 7.4.6，`$IsWindows=False`、`$IsLinux=True`。
- 无 `powershell.exe`（无 Windows PowerShell 5.1）、无 `cmd.exe`；无 wine、无 RDP 客户端、无 Windows 挂载、无远端 Windows 主机凭据；桌面控制后端 cu plane 返回 40003，无可用图形桌面拉起终端。
- Linux 侧工具链：git 2.34.1、Python 3.12.11（pytest 9.2.0）；GitHub 在 Linux 侧 `ls-remote` 可达。上述仅为 Linux 侧背景，不代表 Windows 本机环境。
- 缺失项（环境阻断直接原因）：真实 Windows 10/11 主机；Windows PS 5.1 / 7.x 命令通道；原生 ACL 拒绝/Set-Acl 恢复/Junction/文件锁环境；Windows 独立隔离副本与虚拟环境。

**6.17.3 Linux 隔离内可运行回归对照（背景证据，非 Windows 通过结论）**

- 静态检查（带 PWSH）：回归 PASS=260 / FAIL=0 / SKIP=6，退出码 0；分组测试文件数 87；AST 三文件无 parse error。
- 直跑回归（正常模式）：PASS=260 / FAIL=0 / SKIP=6，退出码 0。
- 反向自检（`W1_TALLY_FAULT_SELFTEST=1`）：PASS=280 / FAIL=4 / SKIP=6，退出码 1（4 条为 R1–R4 各 1 条预期保留的断言失败，注入生产票已抵消、未污染汇总）。
- 临时目录残留（Linux `/tmp`，脚本自有样例、非用户数据、非隔离根）：`ncm2-anc-*` 47 个约 4.6M、`ncm2-verify-target-*` 141 个约 1.2M、`ncm2-win-verify-*` 0；W1/祖先链/外部目标 keeper 目录按「保留现场 / 外部目标内容完整保留」设计有意不在自动递归删除清单内，本轮未改既有清理策略。

**6.17.4 未实测清单（不计通过，待环境接入后补跑）**

- 定向分组：G0_d5_d6_security、G1_d7_a_to_f、G2_production_gate、G3_g0_new、G4_qt_ui；全量 G5_full_suite。
- 点名覆盖项：Windows 分组测试、全量测试、PS 5.1/7.x 兼容性、W1 真实 ACL 拒绝/恢复/三态记账、临时目录清理与删除后复查、失败保留现场——本轮均无 Windows 实测证据。
- 本轮无 Windows 测试失败堆栈、无新缺陷判定；不宣布「无缺陷」或「Windows 无兼容问题」。

**6.17.5 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件 | 备注 |
|---|---|---|---|---|---|
| 91 | 文档（阻断记录） | `49936870ff29a552e628282db9ef3bb1d8bdfd99` | `c8689a46a32727b516dc71032e0bb6669082d1f9` | 1 文件，阻断记录 txt 新增 | 本轮无工具脚本改动 |
| 92 | 台账（本笔） | 提交后生成，不在台账内自引用 | `49936870ff29a552e628282db9ef3bb1d8bdfd99` | 1 文件，台账 改 | 台账自身 blob 指纹以提交后 `git show` / `sha256sum` 为准 |

| 文件 | 字节 | SHA-256 | Raw（笔 91） |
|---|---|---|---|
| `docs/stage2d-impl_G1-Windows隔离实测_环境阻断记录.txt` | 10180 | `890a3668dad1abe078b3bd91ac7ab0388b73dfa2757c41b57b6238428b30fdaf` | `https://raw.githubusercontent.com/loriYu/AO3Reader/49936870ff29a552e628282db9ef3bb1d8bdfd99/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G1-Windows%E9%9A%94%E7%A6%BB%E5%AE%9E%E6%B5%8B_%E7%8E%AF%E5%A2%83%E9%98%BB%E6%96%AD%E8%AE%B0%E5%BD%95.txt` |

**6.17.6 边界与停止条件**

未连接小蓝云盘 / 缤纷云 / OneDrive / WebDAV；未使用真实云端凭据；未接触正式书库与正式数据库；未执行真实上传/下载/删除/覆盖/迁移；未解除任何 fail-closed；未修改 `src/ncm2/`、`tests/`、`verify_common.ps1`、`Run-WindowsVerify.ps1`、check 脚本与回归脚本；未进入 G2/G3；未部署；未新增 D8。UV-10 / D5-2 / UV-7 / C1–C4 等历史挂账按原登记保留，不销账。状态：停在 G1 环境阻断，等待真实 Windows 10/11 环境（含 PS 5.1/7.x、Git、Python、GitHub 可达）接入后按 §6.17.4 补跑，完成后交 ChatGPT 独立复核。

### 6.18 G1 Windows 隔离实测 · 真机接入后取证（Win11 22H2 / pwsh 7.6.4，待独立复核）

> 背景：§6.17 的「云端无真实 Windows 环境」阻断结论为历史记录，原样保留不覆盖。本节记录真机接入后的实测取证。ChatGPT 复核后授权范围：**仅允许修改** `test_windows_verify_isolation.ps1` 的 R1c-4 平台分支；继续冻结 `src/ncm2/`、`tests/`、`verify_common.ps1`、`Run-WindowsVerify.ps1`、`check_windows_script_static.py`。原有 10 个主脚本失败全部保留挂账，未通过调整预期、跳过测试或修改正式测试消除。本轮不宣布 G1 通过、不宣布 G0 通过、不进入正式启用、不进入 G2/G3。

**6.18.1 真机环境快照（实测，非 Linux 替身）**

| 项 | 实测值 |
|---|---|
| OS | Microsoft Windows NT 10.0.22000.0（Windows 11 22H2，AMD64） |
| 身份 | `KEFIRA\Lori`（SID `S-1-5-21-4101211280-799079411-562374847-1001`） |
| 权限 | 非管理员（IsAdmin=False，中等完整性）；Administrators 组 deny-only；缺 SeCreateSymbolicLinkPrivilege |
| PowerShell | pwsh 7.6.4（回归脚本实测所用）；Windows PS 5.1 可执行存在，本轮未实测（见 §6.18.5） |
| Git / Python | git 2.56.1.windows.1；Python 3.13.16（pytest 9.2.0，隔离 venv） |
| 基线 / 工具版本 | 业务基线 `1be266b65994f04c499dcf83f216d40d58144ac5`；任务书工具版本 `10e2398569664a5410459af207b5169e2942c801` |

**6.18.2 固定版本核验（真机暂存逐项比对字节 / SHA-256，全部 MATCH）**

| 脚本 | 字节 | SHA-256 | 状态 |
|---|---|---|---|
| `scripts/Run-WindowsVerify.ps1` | 28402 | `004f76b9ef68804369d9f73bf37e6e0277d3a19e022930a90e59b76761c66638` | 冻结，未改 |
| `scripts/verify_common.ps1` | 30890 | `538261171c365e231ca4f671c3e54e8762a3cfab0781ad5296b8b28ac559ce94` | 冻结，未改 |
| `scripts/test_windows_verify_isolation.ps1` | 115026 | `30e48af4f4c8261af7025e65e419d7ddb119c76fa579e6c80549acc1af67e830` | 本轮唯一改动（R1c-4 平台分支） |
| `scripts/check_windows_script_static.py` | 21444 | `242446fc369bfae42bb3265dbadde890cfa3f5e54eb282b73cc5c784a9018e39` | 冻结，未改 |

**6.18.3 主脚本业务 pytest（隔离 venv，基线 1be266b6，pwsh 7.6.4）**

RunId `20261225-083613-be303df7`；隔离根 `C:\Users\123\AppData\Local\Temp\ncm2-win-verify-20261225-083613-be303df7`；处置 `not-requested`，`cleaned=False`，`retained=True`（现场保留）。

| 分组 | passed | failed | skipped | 退出码 |
|---|---|---|---|---|
| G0_d5_d6_security | 386 | 7 | 1 | 1 |
| G1_d7_a_to_f | 599 | 3 | 0 | 1 |
| G2_production_gate | 51 | 0 | 0 | 0 |
| G3_g0_new | 20 | 0 | 0 | 0 |
| G4_qt_ui | 97 | 0 | 0 | 0 |
| G5_full_suite（全量） | 1150 | 10 | 1 | 1 |

整体通过：False。Linux（vm，Python 3.12.11）对照全量 1161 passed / 0 failed / 0 skipped；总数对齐 `1161 = 1150 + 10 + 1`，Windows 的 10 failed + 1 skipped 全部对应 Linux 通过用例，属平台特有问题，基线本身不红。

全量 10 个失败（保留挂账，根因在冻结列，本轮不修）：

- **A 类 · 符号链接夹具特权（WinError 1314，缺 SeCreateSymbolicLinkPrivilege；夹具构造阶段即抛 OSError，被测拒绝逻辑未触达）**
  1. `test_restore_rejects_symlink_escape` — `tests/test_d7_f5_backup_restore_rollback.py:321`
  2. `test_symlink_file_to_outside_root_rejected` — `tests/test_ingest_pipeline.py:320`
  3. `test_symlink_dir_to_outside_not_recursed` — `tests/test_ingest_pipeline.py:338`
- **B 类 · audit journal 目录链 fsync（Windows 目录 fd 不支持 fsync，OSError → intent 降级 unavailable / persisted=False）**
  4. `test_db_failure_journal_ok_is_equivalent_pre_audit` — `tests/test_d6_audit_service.py:75`
  5. `test_two_dimensions_separated_success_not_downgraded_on_audit_failure` — :101
  6. `test_journal_append_only_keeps_prior_snapshot_after_update` — :199
  7. `test_journal_dir_fsync_on_create_and_append` — :243
  8. `test_journal_multi_level_new_dir_syncs_parent_entries` — :289
  9. `test_journal_recovers_prior_intent_after_corrupted_tail` — :312
  10. `test_mark_started_falls_back_to_journal_when_db_unavailable` — :336

1 skipped：`test_path_guard.py:81`（symlink 特权缺失，夹具正确标 SKIP，非失败）。A 类根因在 `tests/` 夹具与当前用户特权；B 类根因在 `src/ncm2/security/audit_service.py` 目录链 fsync 平台适配；二者均在冻结列。

**6.18.4 回归脚本真机两轮实测（pwsh 7.6.4）**

| 轮次 | 环境 | PASS | FAIL | SKIP | 退出码 |
|---|---|---|---|---|---|
| 正常轮 | 隔离临时目录 | 244 | 1 | 9 | 1 |
| 反向自检轮（`W1_TALLY_FAULT_SELFTEST=1`） | 隔离临时目录 | 264 | 5 | 9 | 1 |

- **R1c-4 收口（本轮唯一脚本改动）**：原 Linux 专用 `id -u` / `chmod 000/755` 目录不可枚举模拟在 Windows 因命令不存在导致崩溃；现按 `Test-IsWindowsPlatform` 判平台，Windows 判真直接 `Assert-Skip`（真实计入全局计数、记录明确原因），Linux 保留原逻辑逐字未改。真机实测 SKIP 原文：`R1c-4 无法枚举目录：Windows 平台无 Linux id/chmod 权限位模型，不可用该方式模拟目录不可枚举（Linux 专用模拟项跳过；Windows ACL 拒绝路径由 W1 段另行验证）`。其余测试 PASS/FAIL/SKIP 语义未改。
- **正常轮唯一未抵消真实 FAIL（C10-W 真机 ACL 拒绝验证，挂账待收口）**：`[FAIL] W1 Windows 夹具/验证/恢复未通过: 验证未拒绝: Present`。最小复现取证：Deny Read 规则确实生效（`Get-ChildItem` 枚举抛 `UnauthorizedAccessException`），但夹具 Presence 探测走 `Test-AncestorPathPresence`（默认 `Get-Item -Force`，只读目录元数据，不读目录内容），Deny Read 对其不抛错，仍返回 Present，导致 `VerifyOk=false`、分类 Fail。ACL 恢复核验成功（RestoreOk=true，否则决策函数不会判可清理），夹具目录已按决策清理。该缺口在回归脚本夹具的 Presence 探测方式，不在本轮 R1c-4 授权内；未改夹具探测、未调预期、未跳过该项，记真实 FAIL 并挂账。**不得将该 W1 拒绝验证项记为通过。**
- **SKIP 构成（汇总口径 9）**：R1c-4 平台 SKIP 1；symlink 构造特权不足 SKIP 6（`Administrator privilege required for this operation`）；C8 不可枚举/类型未知 1；C9 处置前竞态复核 1。日志另有 2 条 W1 替身构造失败注入票，已由 `Undo-W1InjectedTally` 抵消，不计入汇总。
- **反向自检轮 FAIL=5**：C10-W 真实 FAIL 1 + w1r1–r4 各 1 条故意制造的断言失败；四条自检均通过「断言 FAIL 抵消注入后仍保留在汇总」核对，注入生产票抵消后清零、未污染汇总。断言失败不被回滚、注入票不进汇总，口径成立。

**6.18.5 PowerShell 5.1 · 本轮未实测（明确原因）**

未运行 5.1 回归。根因：`verify_common.ps1` 与回归脚本为 UTF-8 无 BOM，PS 5.1 按系统 ANSI(GBK) 解码中文注释/字符串产生 mojibake，解析阶段即 ParserError（`Unexpected token '}'`，`Not all parse errors were reported`），无法进入执行。本轮授权冻结公共模块 `verify_common.ps1`，不修改、不绕过该编码问题；5.1 兼容性待后续授权评估公共模块补 UTF-8 BOM 后再验。

**6.18.6 现场与临时目录**

主脚本隔离根 `retained=True` / `cleaned=False`，现场保留供人工处置，未自动递归删除；回归脚本自有样例目录按脚本收尾逻辑清理，诊断临时目录取证后清理。真机临时副本为实测目录，非交付物；交付以 vm 仓库固定 commit 为准。两轮完整原始日志留真机临时路径（`ncm2-g1-regr-pwsh7-r1.log` / `ncm2-g1-regr-pwsh7-self.log` / `ncm2-g1-regr-pwsh51.log`），人工整理摘录见 §6.18.7 证据 txt。

**6.18.7 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件 | 备注 |
|---|---|---|---|---|---|
| 93 | 脚本（R1c-4 收口） | `81c03e880ead7052e5e9fdb576df24ec79d4244c` | `cb2882b995b5368ea87a3aa8dc77e233fed86d10` | 1 文件，回归脚本 R1c-4 平台分支 | 已推送远端 main |
| 94 | 文档（真机实测证据） | `68caecd8c473e67522c3a70dad44ffb4b41c4151` | `81c03e880ead7052e5e9fdb576df24ec79d4244c` | 1 文件，证据 txt 新增 | 已推送远端 main |
| 95 | 台账（本笔） | 提交后生成，不在台账内自引用 | `68caecd8c473e67522c3a70dad44ffb4b41c4151` | 1 文件，台账 改 | 台账自身 blob 指纹以提交后 `git show` / `sha256sum` 为准 |

| 文件 | 字节 | SHA-256 | Raw |
|---|---|---|---|
| `scripts/test_windows_verify_isolation.ps1`（笔 93） | 115026 | `30e48af4f4c8261af7025e65e419d7ddb119c76fa579e6c80549acc1af67e830` | `https://raw.githubusercontent.com/loriYu/AO3Reader/81c03e880ead7052e5e9fdb576df24ec79d4244c/_tmp-ncm2-stage2d/ncm2/scripts/test_windows_verify_isolation.ps1` |
| `docs/stage2d-impl_G1-Windows隔离实测_真机回归_result.txt`（笔 94） | 11009 | `00c02fd3e82bc6ca454fdf4e7deb722390f8164e20f2b0a399f585291ccc116a` | `https://raw.githubusercontent.com/loriYu/AO3Reader/68caecd8c473e67522c3a70dad44ffb4b41c4151/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G1-Windows%E9%9A%94%E7%A6%BB%E5%AE%9E%E6%B5%8B_%E7%9C%9F%E6%9C%BA%E5%9B%9E%E5%BD%92_result.txt` |

**6.18.8 边界与停止条件**

未连接小蓝云盘 / 缤纷云 / OneDrive / WebDAV；未使用真实云端凭据；未接触正式书库与正式数据库；未执行真实上传/下载/删除/覆盖/迁移；未解除任何 fail-closed；除 R1c-4 平台分支外未改 `src/ncm2/`、`tests/`、`verify_common.ps1`、`Run-WindowsVerify.ps1`、check 脚本；未进入 G2/G3；未部署；未新增 D8。UV-10 / D5-2 / UV-7 / C1–C4 及本轮新增的 W1 夹具 Presence 探测局限、PS 5.1 编码阻断按原登记保留，不销账。状态：停在 G1 真机取证阶段，存在上述真实 FAIL 与未实测项，交 ChatGPT 独立复核；不宣布 G1 通过、不宣布 G0 通过、不进入正式启用、不解除任何安全限制。

### 6.19 G1 W1 夹具 Presence 探测收口 · 真机复测（Win11 22H2 / pwsh 7.6.4，待独立复核）

> 背景：§6.18 挂账的 C10-W 夹具 Presence 探测局限——默认 `Get-Item -Force` 只读目录元数据，Read Deny 下仍返回 Present，识别不出目录内容访问被拒绝。本轮在回归脚本内收口该探测缺口；`src/ncm2/`、`tests/`、`verify_common.ps1`、`Run-WindowsVerify.ps1`、`check_windows_script_static.py` 继续冻结，未改业务逻辑。

**6.19.1 环境与版本核验（真机暂存逐项 MATCH）**

| 项 | 实测值 |
|---|---|
| OS | Windows NT 10.0.22000.0（Win11 22H2，AMD64） |
| 身份 | `KEFIRA\Lori`，非管理员，中等完整性，缺 SeCreateSymbolicLinkPrivilege |
| PowerShell | pwsh 7.6.4；PS 5.1 本轮未实测（口径同 §6.18.5） |
| 业务基线 | `1be266b65994f04c499dcf83f216d40d58144ac5` |
| 工具提交 | 笔 96 `51d485a0c76903bcaf62fa0091a43cbd84839cda`（仅回归脚本） |

| 脚本 | 字节 | SHA-256 | 状态 |
|---|---|---|---|
| `scripts/Run-WindowsVerify.ps1` | 28402 | `004f76b9ef68804369d9f73bf37e6e0277d3a19e022930a90e59b76761c66638` | 冻结 |
| `scripts/verify_common.ps1` | 30890 | `538261171c365e231ca4f671c3e54e8762a3cfab0781ad5296b8b28ac559ce94` | 冻结 |
| `scripts/test_windows_verify_isolation.ps1` | 120275 | `5d95d2af63cb790dab14d55f10fc93f886e95ce93751ac335f82743e28192610` | 本轮改动 |
| `scripts/check_windows_script_static.py` | 21444 | `242446fc369bfae42bb3265dbadde890cfa3f5e54eb282b73cc5c784a9018e39` | 冻结 |

**6.19.2 修复内容（仅回归脚本）**

1. 新增 `Test-W1DirectoryAccess`：真实执行目录枚举（`Get-ChildItem -LiteralPath ... -Force`），取代只读元数据的 `Get-Item`。枚举目录内容才需要 ListDirectory/Read 权限，能在 Read Deny 下真实抛访问拒绝。四态严格分类：`Present`（枚举成功，含空目录）/ `Missing`（ItemNotFound、DirectoryNotFound，确认不存在）/ `Inaccessible`（仅 `UnauthorizedAccessException`）/ `Indeterminate`（其他 IO/未知异常，fail-closed 但不计为拒绝）；不把 Present、普通 IO 错误或未知异常伪装成 Inaccessible。Enumerator 可注入，生产路径默认真实枚举。
2. 夹具默认 Presence 委托切换为 `Test-W1DirectoryAccess`。
3. 阶段三拒绝验证收紧：仅 `State=Inaccessible` 且原因标注 `UnauthorizedAccessException` 才记 VerifyOk；Missing / Indeterminate / Present 一律不放行。
4. 阶段四恢复核验：规则集合逐项比对（身份/权限/类型/继承/传播/IsInherited）一致后，再真实枚举一次；恢复后目录必须 Present，否则仍判恢复未完成。恢复失败保留现场记 FAIL，不自动删除现场。
5. 新增 W1f 探测分类回归：P1 真实枚举 Present；P2 UnauthorizedAccessException → Inaccessible；P3 IOException → Indeterminate（不得伪装拒绝）；P4 ItemNotFoundException → Missing（不得伪装拒绝）。
6. W1c 替身适配新时序：第 1 次 Presence 为拒绝验证（Inaccessible），第 2 次为恢复后枚举（Present）。

**6.19.3 真机回归结果（pwsh 7.6.4）**

| 轮次 | PASS | FAIL | SKIP | 退出码 |
|---|---|---|---|---|
| 正常轮 | 253 | 0 | 9 | 0 |
| 反向自检轮（`W1_TALLY_FAULT_SELFTEST=1`） | 273 | 4 | 9 | 1 |

- 正常轮无未抵消真实 FAIL；日志两条 `[FAIL]` 文本为既有 T3/T4 注入票（恢复失败、清理失败），已由 `Undo-W1InjectedTally` 抵消，汇总 FAIL=0。
- 自检轮 FAIL=4 = w1r1–r4 各 1 条故意断言失败；四条「断言 FAIL 抵消注入后仍保留在汇总」核对全部 PASS，注入生产票抵消后清零、未污染汇总。
- C10-W 真机段：`[PASS] W1 Windows ACL 拒绝读取被真实函数判定为不可访问，原始 ACL 已完整恢复`，随后测试目录已清理。
- W1f-P1~P4 全 PASS；W1c「拒绝验证与恢复后枚举各调用一次 Presence 探测」PASS；W1d「验证成功但恢复失败记 FAIL」口径 PASS。
- vm（Linux）静态检查：69 项结构/规则断言 PASS；4 个 FAIL 仍为 vm 无 pwsh/AST 解析器的环境性阻断（基线一致，与本轮改动无关），退出码 1。

**6.19.4 ACL 三环节取证（独立最小复现，真实 Get-Acl/Set-Acl/Get-ChildItem）**

- 环节 0 拒绝前：原始 ACL 已保存（OriginalSaved=True），规则集合 3 条继承规则（Administrators / Lori / SYSTEM，FullControl Allow，IsInherited=True）。
- 环节 1 拒绝时：施加 Read Deny 后真实枚举 → `Inaccessible`，原因 `UnauthorizedAccessException :: Access to the path '...\ncm2-w1-acl-evi-8a094076' is denied.`；拒绝来自目标目录 ACL，非路径不存在、文件锁或未知异常。
- 环节 2 恢复后：规则集合与原始逐字段一致（含 IsInherited=True），重新枚举 `Present`。
- 结论：拒绝被识别=True、规则一致=True、恢复后可枚举=True；取证临时目录已删除。
- 原始日志留真机临时目录：`ncm2-g1-regr-pwsh7-r2.log`（19768 字节 / 322 行）、`ncm2-g1-regr-pwsh7-r2-self.log`（22447 字节 / 356 行）、`ncm2-w1-acl-evidence.log`（1157 字节 / 12 行）。

**6.19.5 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件 | 备注 |
|---|---|---|---|---|---|
| 96 | 脚本（W1 探测收口） | `51d485a0c76903bcaf62fa0091a43cbd84839cda` | `771d5c3a47447bb3d7531a4ad43899da401e39f2` | 1 文件，回归脚本 | 已推送远端 main |
| 97 | 文档（真机复测记录） | `77679dca8acdfbcd1b17a72e2ab15481869233ff` | `51d485a0c76903bcaf62fa0091a43cbd84839cda` | 1 文件，证据 txt 新增 | 已推送远端 main |
| 98 | 台账（本笔） | 提交后生成，不在台账内自引用 | `77679dca8acdfbcd1b17a72e2ab15481869233ff` | 1 文件，台账 改 | 台账自身 blob 指纹以提交后 `git show` / `sha256sum` 为准 |

| 文件 | 字节 | SHA-256 | Raw |
|---|---|---|---|
| `scripts/test_windows_verify_isolation.ps1`（笔 96） | 120275 | `5d95d2af63cb790dab14d55f10fc93f886e95ce93751ac335f82743e28192610` | `https://raw.githubusercontent.com/loriYu/AO3Reader/51d485a0c76903bcaf62fa0091a43cbd84839cda/_tmp-ncm2-stage2d/ncm2/scripts/test_windows_verify_isolation.ps1` |
| `docs/stage2d-impl_G1-W1探测修复_真机复测_result.txt`（笔 97） | 7792 | `1058a94439736c37afd2de8866a00f5078c92353913d5b120ee466dffd58d4ea` | `https://raw.githubusercontent.com/loriYu/AO3Reader/77679dca8acdfbcd1b17a72e2ab15481869233ff/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G1-W1%E6%8E%A2%E6%B5%8B%E4%BF%AE%E5%A4%8D_%E7%9C%9F%E6%9C%BA%E5%A4%8D%E6%B5%8B_result.txt` |

**6.19.6 边界与停止条件**

未连接小蓝云盘 / 缤纷云 / OneDrive / WebDAV；未使用真实云端凭据；未接触正式书库与正式数据库；未执行真实上传/下载/删除/覆盖/迁移；未解除任何 fail-closed；除回归脚本 W1 探测收口外未改冻结列；未进入 G2/G3；未部署；未新增 D8。UV-10 / D5-2 / UV-7 / C1–C4、PS 5.1 编码阻断继续保留；主脚本 10 个失败（3 symlink WinError 1314 + 7 audit journal 目录链 fsync）本轮未重跑，按 §6.18.3 继续挂账。状态：停在 G1 复测取证阶段，交 ChatGPT 独立复核；不宣布 G1 通过、不宣布 G0 通过、不进入正式启用、不解除任何安全限制。

### 6.20 G1 审计 journal 目录项持久化 Windows 兼容修复 · 真机复测（Win11 22H2 / pwsh 7.6.4，待独立复核）

> 背景：§6.18 挂账 C3 组 7 例 `test_d6_audit_service.py`——真机 Windows 上 `_fsync_dir` 对目录 fd 执行 `os.fsync` 抛 OSError（Errno 13），journal 被判 unavailable、`persisted=False`。历史最小复现：`os.open(目录, O_RDONLY)` 打开即 Errno 13；只读目录句柄 `FlushFileBuffers` 返回错误 5。本轮仅处理审计持久化兼容性；symlink 测试、PS 5.1 编码、W1 已通过的 ACL 探测代码不在范围。

**6.20.1 环境与版本核验（真机 + Linux 分列，不混写）**

| 项 | 真机（KEFIRA，Windows） | 云主机（vm，Linux） |
|---|---|---|
| OS | Windows NT 10.0.22000.0（Win11 22H2，AMD64） | Ubuntu 22.04.5 |
| 身份 | `KEFIRA\Lori`，非管理员，中等完整性，缺 SeCreateSymbolicLinkPrivilege | 沙箱用户 |
| Python / pytest | 3.13.16 / 9.2.0（隔离根 `.venv`） | 3.12.11 / 9.2.0 |
| PowerShell | pwsh 7.6.4；PS 5.1 未实测（口径同 §6.18.5） | 无 pwsh（环境性基线） |
| 业务基线 | `1be266b65994f04c499dcf83f216d40d58144ac5` | 同左 |

| 文件 | 字节 | SHA-256 | 来源笔 | 状态 |
|---|---|---|---|---|
| `src/ncm2/security/audit_service.py` | 35479 | `953d721c1a51cc204060075e481bd528907075ceb311d2b639bdb368219964ea` | 笔 99 | 本轮改动 |
| `tests/test_d6_audit_service.py` | 20755 | `a2c45f7852ae1b898dda8b3c697ef115cd9de1805685bafd6aaf000de6c62295` | 笔 100 | 本轮改动（笔 99 初版被笔 100 取代） |

- 真机工作区 `core.autocrlf=true` 检出 CRLF：audit_service.py 36340 字节 / 861 CRLF，测试文件 21266 字节 / 511 CRLF；字节差与行数一一对应，纯行尾转换。Raw 下载 LF 副本复核与 vm 入库 blob 完全一致。

**6.20.2 修复内容（仅两个文件，冻结列未触碰）**

1. `_fsync_dir` 按平台分派：win32 走新增 `_fsync_dir_windows`；其余平台保持原 POSIX 路径（`os.open(O_RDONLY)` + `os.fsync(fd)`），Linux 目录 fsync 不退化。
2. `_fsync_dir_windows`（ctypes kernel32 延迟加载，非 win32 不加载）：`CreateFileW` 以 `GENERIC_READ|GENERIC_WRITE` + `FILE_FLAG_BACKUP_SEMANTICS` 打开目录句柄 → `FlushFileBuffers` → `finally CloseHandle`；打开返 `INVALID_HANDLE_VALUE` 或 flush 返 0，均带 Win32 错误码抛 OSError，不吞异常、不空操作、不强改 persisted。
3. 写 journal 顺序未变：`open(a)` → `write` → `f.flush()` → `os.fsync(f.fileno())` → 目录链逐级同步（深→浅）；文件内容先可靠刷新再做目录项同步。全代码无 `os.replace`/`rename`/原子替换路径，journal 纯 append-only；记录格式、事件顺序、阻断规则未改。
4. 测试：两个既有 spy 用例改平台分支；新增 `_FakeKernel32`/`_FakeFunc`（对齐 ctypes 函数签名接口，可挂 restype/argtypes，记录句柄关闭）；新增 `TestWindowsDirSync` 四例（真实 flush / 不存在目录 / 打开失败 / flush 失败关句柄）；新增两个跨平台分派用例。

**6.20.3 持久化机制与保证边界**

- 依据：MSDN `FlushFileBuffers` 句柄需 `GENERIC_WRITE`，只读句柄返错误 5；MS-FSA §2.1.5.7 DirectoryStream flush 持久化目录关联元数据。真机最小复现方案 C：读写句柄 + BACKUP_SEMANTICS，open OK、flush OK lastError=0。
- 边界：不宣称任意硬件/文件系统/掉电工况绝对不丢失；不支持某同步操作的平台按失败处理、调用方判 journal 不可用，继续 fail-closed。未把 `_fsync_dir` 改空操作；未吞目录同步异常后直接返成功；未把 `persisted=False` 强改 True；未丢弃审计事件。

**6.20.4 真机回归结果（pwsh 7.6.4，隔离临时目录 + 隔离虚拟环境）**

D6 审计组三文件：`34 passed, 1 skipped in 4.48s`。

7 个原失败用例逐项：

| # | 用例 | 结果 |
|---|---|---|
| 1 | `test_db_failure_journal_ok_is_equivalent_pre_audit` | PASSED |
| 2 | `test_two_dimensions_separated_success_not_downgraded_on_audit_failure` | PASSED |
| 3 | `test_journal_append_only_keeps_prior_snapshot_after_update` | PASSED |
| 4 | `test_journal_dir_fsync_on_create_and_append` | PASSED |
| 5 | `test_journal_multi_level_new_dir_syncs_parent_entries` | PASSED |
| 6 | `test_journal_recovers_prior_intent_after_corrupted_tail` | PASSED |
| 7 | `test_mark_started_falls_back_to_journal_when_db_unavailable` | PASSED |

Windows 专用 4 例真机真实执行：`test_real_existing_directory_flushes` / `test_missing_directory_fails_closed` / `test_open_failure_fails_closed` / `test_flush_failure_fails_closed_and_closes_handle` 全部 PASSED；分派用例 `test_fsync_dir_dispatches_to_windows_impl_on_win32` PASSED，`test_fsync_dir_keeps_posix_path_on_non_windows` 真机 SKIPPED（POSIX 目录 fd 路径仅非 Windows 可用）。

真机全量：`3 failed, 1162 passed, 2 skipped, 57 warnings in 169.53s`。3 个 FAILED 全部为既往 symlink 夹具特权问题（WinError 1314）：`test_restore_rejects_symlink_escape`、`test_symlink_file_to_outside_root_rejected`、`test_symlink_dir_to_outside_not_recursed`；未调预期、未跳过、未改正式测试。2 个 SKIPPED：POSIX 分派用例 1 + `test_path_guard.py` symlink 环境跳过 1。原 7 例 audit 目录链 fsync 失败在真机全量中不再出现，无新增失败。

**6.20.5 Linux（vm）回归结果（与真机分列）**

- D6 三文件：`31 passed, 4 skipped in 3.59s`（4 例 Windows 专用在 Linux 跳过）。
- 全量：`1163 passed, 4 skipped, 0 failed in 117.65s`（基线 1161 passed；+2 分派测试、+4 Windows skip）。
- 静态检查 `check_windows_script_static.py`：69 项断言 PASS；4 个 FAIL 为 vm 无 pwsh/AST 解析器的环境性阻断（基线一致，与本轮改动无关），退出码 1；测试清单 87 = 87。`py_compile`/AST 均通过。

**6.20.6 fail-closed 失败注入证据**

- 打开失败（真机 `test_open_failure_fails_closed`）：替身返 `INVALID_HANDLE_VALUE` → OSError；`begin_intent` 返 `persisted=False` / `medium='unavailable'` / `intent_id=''`，零伪造记录。
- flush 失败（真机 `test_flush_failure_fails_closed_and_closes_handle`）：替身返 0 → OSError；句柄 `finally` 关闭（`closed==[1]`）；`begin_intent` 判不可用。
- 跨层阻断（真机 PASSED）：`test_journal_dir_fsync_failure_marks_intent_unavailable`、`test_audit_dir_sync_failure_blocks_dispatch_no_side_effect`、`test_started_persist_failure_blocks_dispatch_no_side_effect`：目录同步失败阻断副作用、不侧写、不伪造持久化。

**6.20.7 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件 | 备注 |
|---|---|---|---|---|---|
| 98 | 台账（§6.19） | `ca13b3388d4ed7625503454e62cbe9397a8ef7c3` | 上一轮 | 1 文件，台账 改 | 已推送远端 main |
| 99 | 代码（源码+测试首笔） | `ccbf6ddab4d02a0f779036ca022143826337ff40` | `ca13b3388d4ed7625503454e62cbe9397a8ef7c3` | 2 文件，audit_service.py + 测试 | 已推送远端 main |
| 100 | 代码（测试替身修订） | `945b1a74f769daec54924a730607e04e54c87a21` | `ccbf6ddab4d02a0f779036ca022143826337ff40` | 1 文件，测试 | 已推送远端 main |
| 101 | 文档（真机复测记录） | `809cb40a04b6adb4c82990161338c59ba94677bd` | `945b1a74f769daec54924a730607e04e54c87a21` | 1 文件，证据 txt 新增 | 已推送远端 main |
| 102 | 台账（本笔） | 提交后生成，不在台账内自引用 | `809cb40a04b6adb4c82990161338c59ba94677bd` | 1 文件，台账 改 | 台账自身 blob 指纹以提交后 `git show` / `sha256sum` 为准 |

| 文件 | 字节 | SHA-256 | Raw |
|---|---|---|---|
| `src/ncm2/security/audit_service.py`（笔 99） | 35479 | `953d721c1a51cc204060075e481bd528907075ceb311d2b639bdb368219964ea` | `https://raw.githubusercontent.com/loriYu/AO3Reader/809cb40a04b6adb4c82990161338c59ba94677bd/_tmp-ncm2-stage2d/ncm2/src/ncm2/security/audit_service.py` |
| `tests/test_d6_audit_service.py`（笔 100） | 20755 | `a2c45f7852ae1b898dda8b3c697ef115cd9de1805685bafd6aaf000de6c62295` | `https://raw.githubusercontent.com/loriYu/AO3Reader/809cb40a04b6adb4c82990161338c59ba94677bd/_tmp-ncm2-stage2d/ncm2/tests/test_d6_audit_service.py` |
| `docs/stage2d-impl_G1-审计journal目录持久化兼容_真机复测_result.txt`（笔 101） | 12380 | `3a6c72b32f82e86dac478c4000194070ae1efb0137f0f8ff2971ef9766c805a2` | `https://raw.githubusercontent.com/loriYu/AO3Reader/809cb40a04b6adb4c82990161338c59ba94677bd/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G1-%E5%AE%A1%E8%AE%A1journal%E7%9B%AE%E5%BD%95%E6%8C%81%E4%B9%85%E5%8C%96%E5%85%BC%E5%AE%B9_%E7%9C%9F%E6%9C%BA%E5%A4%8D%E6%B5%8B_result.txt` |

**6.20.8 未实测 / 挂账项（本轮不销账）**

- PowerShell 5.1 未实测：脚本 UTF-8 无 BOM，5.1 按 GBK 解码中文 ParserError；公共模块冻结，不补 BOM、不绕过。
- 3 例 symlink WinError 1314（缺 SeCreateSymbolicLinkPrivilege）继续挂账，属真实 Windows 兼容性问题，未通过调预期/跳过/改正式测试消除。
- 本轮 7 例 audit journal 目录链 fsync 用例真机复测转 PASS，按结果销账；是否解除对应阻断由独立复核与后续轮次判定。既有挂账：UV-10、D5-2、UV-7、C1–C4；PS 5.1 编码阻断继续保留。

**6.20.9 边界与停止条件**

未连接小蓝云盘 / 缤纷云 / OneDrive / WebDAV；未使用真实云端凭据；未接触正式书库与正式数据库；未执行真实上传/下载/删除/覆盖/迁移；未运行真实生产审计写入；未运行 `Run-WindowsVerify.ps1`（仅手动 pytest）；未解除任何 fail-closed；未修改 `src/ncm2/` 其余文件、`tests/` 其余文件、`verify_common.ps1`、`Run-WindowsVerify.ps1`、`check_windows_script_static.py`；未进入 G2/G3；未部署；未新增 D8。状态：停在 G1 真机复测取证阶段，交 ChatGPT 独立复核；不宣布 G1 通过、不宣布 G0 通过、不进入正式启用、不解除任何安全限制。

### 6.21 G1 审计 journal 目录项持久化语义核定 · Windows 普通用户态 fail-closed 收口（Win11 22H2 / pwsh 7.6.4，待独立复核）

> 背景：§6.20 的目录句柄 `FlushFileBuffers` 实现仅证明 API 返回成功、未抛异常，未证明目录项已可靠持久化。本轮回到证据层重新核定该 Win32 序列是否有官方契约支撑。查证结论：MSDN 目录句柄 flush 无目录项持久化契约；MS-FSA 协议要求到本地 API 映射未公开；外部断电 / ETW 实测目录句柄 flush 零元数据写入；卷级 flush 需特权（真机 Errno 5）；TxF 已弃用。普通用户态 Windows 上无可证明的目录项持久化机制，按 fail-closed 收口。symlink 测试、PS 5.1 编码、W1 ACL 探测代码、其余安全模块不在本轮范围。

**6.21.1 环境与版本核验（真机 + Linux 分列，不混写）**

| 项 | 真机（KEFIRA，Windows） | 云主机（vm，Linux） |
|---|---|---|
| OS | Windows NT 10.0.22000.0（Win11 22H2，AMD64） | Ubuntu 22.04.5 |
| 身份 | `KEFIRA\Lori`，非管理员，缺 SeCreateSymbolicLinkPrivilege | 沙箱用户 |
| 文件系统 | C:/D:/E:/F: 均 NTFS，本地固定盘（DriveType 3），非网络盘 | ext4 |
| Python / pytest | 3.13.16 / 9.2.0（隔离根 `.venv`） | 3.12.11 / 9.2.0 |
| PowerShell | pwsh 7.6.4；PS 5.1 未实测（口径同 §6.18.5） | 无 pwsh（环境性基线） |
| 业务基线 | `1be266b65994f04c499dcf83f216d40d58144ac5` | 同左 |
| 本轮代码 SHA | `df789e4`（源码+测试同一笔） | 同左 |

**6.21.2 查证依据、反证与逐项结论**

- MSDN `FlushFileBuffers`（https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-flushfilebuffers ）：公开语义仅覆盖指定文件句柄缓冲写入设备，Remarks 讨论文件内容缓冲、卷根 flush（需管理员）、unbuffered I/O；**未声明目录句柄 flush 会持久化目录索引 / MFT 目录项**。
- MSDN `CreateFileW`（https://learn.microsoft.com/en-us/windows/win32/api/FileAPI/nf-fileapi-createfilew ）：`FILE_FLAG_BACKUP_SEMANTICS` 仅说明可打开目录句柄，未承诺目录项持久化范围。
- MS-FSA §2.1.5.7（https://learn.microsoft.com/en-us/openspecs/Windows_protocols/ms-fsa/0de7dc40-9627-437e-a4df-c4696cdc3d02 ）：DirectoryStream flush 要求持久化目录结构（Note 80 标识 NTFS-specific）；但该协议要求到本地 Win32/Native API 序列（句柄访问权、flush 范围）的映射在公开文档未明确，不能据协议条文直接认定目录句柄 flush 满足本地目录项持久化。
- Microsoft Q&A 答主（Microsoft External Staff，https://learn.microsoft.com/en-my/answers/questions/6078290/windows-ntfs-what-supported-user-mode-api-can-dura ）：未找到可 confidently 推荐的普通非事务 NTFS 调用序列；公开 `FlushFileBuffers` 文档未清晰确立父目录持久化保证；MS-FSA 到本地 API 的映射是公开缺口。
- 外部断电 / ETW 实测反证（LevelDB fork，https://github.com/takomitkm/leveldb/tree/main/docs/powercut ）：E17 父目录句柄 `CreateFileW(GENERIC_WRITE, BACKUP_SEMANTICS)` + `FlushFileBuffers` API 成功返回，但零设备级 MFT/索引元数据写入，断电后新建目录项丢失，重复 flush 无效；E21 flush IRP 与设备写入测量；E29 未从 `MOVEFILE_WRITE_THROUGH`/`FILE_WRITE_THROUGH` 建立可复现命名空间持久化屏障。
- 卷级 flush 真机实测：普通用户 `\\.\C:` / `\\.\D:` `CreateFileW(GENERIC_WRITE, OPEN_EXISTING)` 均 `lastError=5`（ERROR_ACCESS_DENIED）；卷设备 / 卷根句柄 flush 是唯一被实验验证能产生必需元数据写入的路径，但普通非提权用户拿不到卷句柄。
- TxF（https://learn.microsoft.com/en-us/windows/win32/fileio/deprecation-of-txf ）：微软已弃用并建议另寻替代，商品盘存在掉电脆弱期、不能事后补持久化，不作为通用持久化方案。
- 上游旁证：SQLite `SQLITE_IOERR_DIR_FSYNC`（https://www3.sqlite.org/matrix/rescode.html ）描述目录 fsync 为 unix VFS 步骤，内置 Windows VFS 无对应目录 fsync；Python `os.fsync`（https://docs.python.org/3/library/os.html ）Windows 走标准库 `_commit()`，标准库不提供目录 fsync。
- 适用范围限定：结论来自真机本地 NTFS + 普通非管理员身份；ReFS、FAT/exFAT、网络盘（SMB/云盘）、提权环境及其他 Windows 版本未在本轮取证，不外推。

**6.21.3 代码改动（仅 Windows 分支 + 对应测试，冻结列未触碰）**

1. 源码 `audit_service.py`：移除无契约依据的 ctypes 目录句柄 + `FlushFileBuffers` 序列；`_fsync_dir_windows(path)` 直接抛 `OSError`，消息列明机制缺口（目录句柄 flush 无契约且实测零元数据写入；卷级 flush 需管理员 / SeManageVolumePrivilege；TxF 已弃用），由调用方判 journal 不可用。
2. `_fsync_dir` 分派骨架保留；POSIX 路径（`os.open(O_RDONLY)` + `os.fsync(fd)`）原样不动，Linux 目录 fsync 行为不退化；文件内容刷新链路（`f.flush()` + 文件 fd `os.fsync`）不动；写 journal 顺序、append-only 记录格式、事件顺序、失败阻断规则未改；全代码仍无 `os.replace`/`rename`/原子替换路径。
3. 测试 `test_d6_audit_service.py`：删除 `_FakeFunc`/`_FakeKernel32` ctypes 替身（实现不再调 kernel32 序列）；`TestWindowsDirSync` 改为目录同步恒抛 OSError、begin_intent `persisted=False`/`medium='unavailable'`/`intent_id=''` 零伪造；两个目录链 spy 用例 win32 分支改 fail-closed 断言，POSIX 分支保留原 `os.open/os.fsync` spy；跨平台分派用例保留。

**6.21.4 真机回归结果（pwsh 7.6.4，隔离临时目录 + 隔离虚拟环境）**

- D6 审计组三文件：`5 failed, 60 passed, 1 skipped in 10.63s`。
- 上一轮 7 例重新核定（fail-closed 后真机真实结果）：

| # | 用例 | 真机结果 | 形态 |
|---|---|---|---|
| 1 | `test_db_failure_journal_ok_is_equivalent_pre_audit` | FAILED | begin_intent `persisted=False` / `medium=unavailable` |
| 2 | `test_two_dimensions_separated_success_not_downgraded_on_audit_failure` | FAILED | 同上，journal 判不可用 |
| 3 | `test_journal_append_only_keeps_prior_snapshot_after_update` | FAILED | 同上 |
| 4 | `test_journal_dir_fsync_on_create_and_append` | PASSED | win32 分支已改 fail-closed 断言 |
| 5 | `test_journal_multi_level_new_dir_syncs_parent_entries` | PASSED | win32 分支已改 fail-closed 断言 |
| 6 | `test_journal_recovers_prior_intent_after_corrupted_tail` | FAILED | begin_intent 不可用，无意图可恢复 |
| 7 | `test_mark_started_falls_back_to_journal_when_db_unavailable` | FAILED | journal 不可用，`medium != journal` |

- 5 个 FAILED 全部为依赖 journal 落盘成功的用例；形态一致：目录同步抛 OSError 被 `_persist_intent_journal` 捕获后判 `unavailable`，未伪造持久化、未写入伪造审计记录。属真实平台限制，未调预期、未跳过、未改正式测试。
- Windows 专用 2 例（真机真实执行）：`test_windows_dir_sync_raises_mechanism_gap` PASSED（恒抛 OSError，不静默返回成功、不做无契约句柄 flush）；`test_begin_intent_marks_unavailable_without_fabrication` PASSED（不可用 + 零伪造记录）。
- 真机全量：`8 failed, 1155 passed, 2 skipped, 57 warnings in 164.86s`。8 个 FAILED = 本轮 fail-closed 平台限制 5 例（上表 1/2/3/6/7）+ 既往 symlink 特权挂账 3 例（WinError 1314，缺 SeCreateSymbolicLinkPrivilege）：`test_restore_rejects_symlink_escape`、`test_symlink_file_to_outside_root_rejected`、`test_symlink_dir_to_outside_not_recursed`。2 个 SKIPPED：POSIX 分派 1 + `test_path_guard.py` symlink 环境跳过 1。

**6.21.5 Linux（vm）回归结果（与真机分别记录，不混写）**

- D6 三文件：`64 passed, 2 skipped in 8.16s`（2 例 Windows 专用在 Linux 跳过）。
- 全量：`1163 passed, 2 skipped, 0 failed in 125.16s`（与上一轮基线一致，无回归）。
- 静态检查 `check_windows_script_static.py`：结构 / 规则断言 PASS；4 个 FAIL 仍为 vm 无 pwsh / AST 解析器的环境性阻断（基线一致，与本轮改动无关），退出码 1；测试清单 87 = 87。`py_compile` 通过；Linux 侧独立探针：`_fsync_dir_windows` 直调恒抛 OSError，begin_intent → `persisted=False`/`intent_id=''`/`medium=unavailable`，`mark_started` → `False`。

**6.21.6 fail-closed 失败注入与阻断证据**

- 机制缺口直抛：真机探针直调 `_fsync_dir_windows` → OSError，消息含“普通用户态无可证明目录项持久化机制 / 目录句柄 FlushFileBuffers 无契约且实测零元数据写入 / 卷级 flush 需特权 / TxF 已弃用”。
- begin_intent 阻断：`persisted=False`、`intent_id=''`、`medium='unavailable'`、`audit_state='missing'`；`mark_started` 返回 `False`，不冒充已登记。
- 跨层阻断（真机 / Linux 均 PASSED）：`test_journal_dir_fsync_failure_marks_intent_unavailable`、`test_audit_dir_sync_failure_blocks_dispatch_no_side_effect`、`test_started_persist_failure_blocks_dispatch_no_side_effect`：目录同步失败阻断副作用、不侧写、不伪造持久化。
- 未做的降级：未把 `_fsync_dir` 改成空操作；未吞异常后返回成功；未把 `persisted=False` 改成 True；未丢弃审计事件；未改 append-only / 写入顺序 / 阻断规则；未改 Linux 目录 fsync 行为。

**6.21.7 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件 | 备注 |
|---|---|---|---|---|---|
| 103 | 代码（源码+测试） | `df789e4` | `477de55c1b66ac42e746d7ef0a76bc2111bb431b` | 2 文件，audit_service.py + 测试 | 已推送远端 main |
| 104 | 文档（语义核定记录） | `a92b2f4` | `df789e4` | 1 文件，证据 txt 新增 | 已推送远端 main |
| 105 | 台账（本笔） | 提交后生成，不在台账内自引用 | `a92b2f4` | 1 文件，台账 改 | 台账自身 blob 指纹以提交后 `git show` / `sha256sum` 为准 |

| 文件 | 字节（LF） | SHA-256 | Raw |
|---|---|---|---|
| `src/ncm2/security/audit_service.py`（笔 103） | 35881 | `f65477ea8552db01ae7fc5b503639b5fb67300a798043b137870f2bbda112686` | `https://raw.githubusercontent.com/loriYu/AO3Reader/df789e4/_tmp-ncm2-stage2d/ncm2/src/ncm2/security/audit_service.py` |
| `tests/test_d6_audit_service.py`（笔 103） | 18183 | `d729fb82c5c32221736357817d112108e9463438f6c04850f8b27dfd7f248b5e` | `https://raw.githubusercontent.com/loriYu/AO3Reader/df789e4/_tmp-ncm2-stage2d/ncm2/tests/test_d6_audit_service.py` |
| `docs/stage2d-impl_G1-审计journal目录持久化语义核定_fail-closed收口_真机复测_result.txt`（笔 104） | 14580 | `f72f592019c5ed3d9a5f65c51ed15e1a913541c4b29c4dabb978b4c659bb42b6` | `https://raw.githubusercontent.com/loriYu/AO3Reader/a92b2f4/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G1-%E5%AE%A1%E8%AE%A1journal%E7%9B%AE%E5%BD%95%E6%8C%81%E4%B9%85%E5%8C%96%E8%AF%AD%E4%B9%89%E6%A0%B8%E5%AE%9A_fail-closed%E6%94%B6%E5%8F%A3_%E7%9C%9F%E6%9C%BA%E5%A4%8D%E6%B5%8B_result.txt` |

- 真机检出 CRLF（`core.autocrlf=true`）：audit_service.py 36720 字节 / SHA-256 `D971F8450E83473828BFB7CE6297446434200284D007DB913F6A8D05A5ECE0F3`；测试 18622 字节 / `179B44BE30A06D9CF08E837778625638BC2D87AB8AF80B3FD33260F418C3BE7B`；字节差与行数一一对应，纯行尾转换，语义未改。

**6.21.8 未实测 / 挂账项（本轮不销账）**

- PowerShell 5.1 未实测：脚本 UTF-8 无 BOM，5.1 按 GBK 解码中文 ParserError；公共模块冻结，不补 BOM、不绕过编码问题。
- 3 例 symlink WinError 1314（缺 SeCreateSymbolicLinkPrivilege）继续挂账，属真实 Windows 兼容性问题，未通过调预期、跳过测试或改正式测试消除。
- 5 例依赖 journal 落盘的审计例在真机 fail-closed 下失败，属平台限制挂账；后续若取得提权环境 / 可证明的目录项持久化机制，再重新核定，本轮不解除对应阻断。
- 既有挂账：UV-10、D5-2、UV-7、C1–C4；PS 5.1 编码阻断继续保留。

**6.21.9 边界与停止条件**

未连接小蓝云盘 / 缤纷云 / OneDrive / WebDAV；未使用真实云端凭据；未接触正式书库与正式数据库；未执行真实上传/下载/删除/覆盖/迁移；未运行真实生产审计写入；未运行 `Run-WindowsVerify.ps1`（仅手动 pytest）；未解除任何 fail-closed；未修改 `src/ncm2/` 其余文件、`tests/` 其余文件、`verify_common.ps1`、`Run-WindowsVerify.ps1`、`check_windows_script_static.py`；未进入 G2/G3；未部署；未新增 D8。状态：停在 G1 真机复测取证阶段，交 ChatGPT 独立复核；不宣布 G1 通过、不宣布 G0 通过、不进入正式启用、不解除任何安全限制。
### 6.22 G1 Windows 普通用户态审计持久化可行方案 · 技术调研（研究轮，不改正式代码，待独立复核）

**6.22.1 本轮问题与决策口径**

研究轮，不改正式代码：核定普通 Windows 用户权限下是否存在有明确 API 契约、足够证据、能满足 NCM 2.0 审计安全要求的持久化方案（承接 DB 不可用时的审计 intent 兜底 journal）。决策三档：有契约证据 → 出完整方案 + 隔离原型 + 故障注入；仅理论推测 → 维持 fail-closed；找不到普通用户可证明方案 → 明确报告不具备正式启用条件，不降审计要求。

**6.22.2 调研结论（命中第三档：维持 fail-closed）**

- 有文档契约的只有"已存在文件的内容 + 文件自身元数据（大小、MFT 文件记录）"刷新（文件句柄 `FlushFileBuffers` / `os.fsync`→MS `_commit()`）。
- **新建 / 删除 / 重命名产生的目录项（文件名→MFT 记录映射、父目录索引、位图分配）持久化，普通用户态无文档化、可调用、可证明的 API**：目录句柄 flush 无公开目录项持久化契约且外部断电实测零元数据写入；卷级 flush 需管理员（真机 WinError 5）；TxF 已弃用；MS-FSA DirectoryStream flush 要求到本地 Win32 序列的映射未公开闭环。
- 候选方案评估：
  - A 目录句柄 flush：已否决，fail-closed 现状，本轮不恢复。
  - B 预创建 journal、运行期纯追加：只把目录项屏障前移到初始化期；初始化完成到首条事件之间断电仍丢目录项；`_ensure_journal_dir()` 运行期按需 mkdir 兜底，屏障未消除。不满足"已落盘事件不丢"。
  - C 注册表 HKCU + `RegFlushKey`：持久化契约存在（MS-RRP 写 backing store、HKCU 普通用户可写），但 HKCU 可被使用者篡改抹除（防抵赖不达标）、覆盖式存储非 append-only、值/键/hive 配额限制长期增长、无标准回放模型；不作替代载体。
  - D Windows 事件日志：事件源注册需管理员（Vista+ 必须管理凭据），普通用户不可自包含写入。否决。
  - E TxF：微软弃用、商品盘掉电脆弱期、不能事后补持久化。否决。
  - F 卷设备 / 卷根句柄 flush：普通用户 ACCESS_DENIED。否决。
  - G 本地 SQLite 兜底：库文件创建/替换同样走目录项屏障；SQLite 文档承认 Windows flush 原语部分实现可能不可靠、命名空间损坏只能缓解。否决。
  - H 提权服务 / 系统托管存储：超出本轮普通用户态范围，仅记录为未来单独立项方向，本轮不实现、不评估达标。
- NTFS `$LogFile` 恢复只保证文件系统一致性，不保证最新内容 / 目录项存活；应用不主动屏障，崩溃 / 断电窗口内未落盘部分不保证存活。

**6.22.3 环境与基线指纹（本轮无代码改动，HEAD `ac4e1f5`）**

| 文件 | 字节（LF） | SHA-256 |
|---|---|---|
| `src/ncm2/security/audit_service.py` | 35881 | `f65477ea8552db01ae7fc5b503639b5fb67300a798043b137870f2bbda112686` |
| `tests/test_d6_audit_service.py` | 18183 | `d729fb82c5c32221736357817d112108e9463438f6c04850f8b27dfd7f248b5e` |

基线与 §6.21 MATCH；本轮未改 `src/ncm2/`、`tests/`、`verify_common.ps1`、`Run-WindowsVerify.ps1`、`check_windows_script_static.py`。

**6.22.4 Linux（vm）回归结果（与真机分别记录）**

- D6 审计组三文件（`test_d6_audit_service.py` / `test_d6_audit_chain.py` / `test_d6_c_confirm.py`，口径同 §6.21）：`64 passed, 2 skipped in 8.13s`（前轮基线 `64 passed, 2 skipped / 8.16s`，无漂移）。
- 全量：`1163 passed, 2 skipped, 57 warnings in 124.15s`（前轮 `1163 passed, 2 skipped, 0 failed / 125.16s`，无回归）。
- 静态检查 `check_windows_script_static.py`：结构 / 规则断言 PASS；4 个 FAIL 为 vm 无 pwsh / AST 解析器环境性阻断（基线一致）；测试清单 87 = 87。

**6.22.5 真机状态与挂账（本轮不销账）**

本轮无代码改动，真机隔离副本沿用前轮 `df789e4`，未重新上机；fail-closed 状态、5 例 journal 依赖失败、3 例 symlink WinError 1314、PS 5.1 编码阻断继续挂账，口径同 §6.21。结论适用范围：真机 Win11 22H2 本地 NTFS；ReFS / FAT/exFAT / 网络盘 / 提权环境 / WSL 未取证，不外推。

**6.22.6 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件 | 备注 |
|---|---|---|---|---|---|
| 106 | 文档（调研报告） | `bf4b27a996098d903c1c71a9caf4e4a947bb6183` | `ac4e1f5268dc163caa9da2906f0a0cf0bdcfaa90` | 1 文件，调研 txt 新增 | 已推送远端 main |
| 107 | 台账（本笔） | 提交后生成，不在台账内自引用 | `bf4b27a996098d903c1c71a9caf4e4a947bb6183` | 1 文件，台账 改 | 台账自身 blob 指纹以提交后 `git show` / `sha256sum` 为准 |

| 文件 | 字节（LF） | SHA-256 | Raw |
|---|---|---|---|
| `docs/stage2d-impl_G1-Windows普通用户态审计持久化方案调研_result.txt`（笔 106） | 22888 | `89993b13b469a0ff91f4a46d7a08fbdb74f7bf2908fdc473487cd0afa8fa3ce5` | `https://raw.githubusercontent.com/loriYu/AO3Reader/bf4b27a996098d903c1c71a9caf4e4a947bb6183/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G1-Windows%E6%99%AE%E9%80%9A%E7%94%A8%E6%88%B7%E6%80%81%E5%AE%A1%E8%AE%A1%E6%8C%81%E4%B9%85%E5%8C%96%E6%96%B9%E6%A1%88%E8%B0%83%E7%A0%94_result.txt` |

**6.22.7 边界与停止条件**

未恢复目录句柄 FlushFileBuffers 旧方案；未空操作 / 吞异常 / 伪造 `persisted=True`；未改 append-only、审计格式、事件顺序、失败阻断规则；未改 Linux 目录 fsync 行为；未把 5 个审计失败改 skip 或放宽断言；未改 3 个 symlink 用例或 PS 5.1 验证脚本；未连云盘 / 真实凭据 / 正式数据库 / 正式书库；未运行真实生产审计写入。状态：停在 G1 研究轮取证阶段，交 ChatGPT 独立复核；不宣布 G1 通过、不宣布 G0 通过、不进入正式启用、不解除任何安全限制；Windows 普通用户态审计 journal 维持 fail-closed 不可用判定。

### 6.23 NCM 2.0 UI 第一轮 · 可交互界面原型（纯前端演示，待独立复核）

**6.23.1 本轮目标与定位**

启动 NCM 2.0 UI 第一轮：交付一个可启动、可点击、可切换的高保真界面原型，供直接比较页面结构、三种导航布局与主题方案；本轮是 UI 工作，不改任何已通过的安全规则。原型为纯前端静态 SPA，内嵌虚构演示数据，不读取正式书库、不连接真实数据库或云盘；不代表 NCM 2.0 已正式可用，不接入真实数据与云端。

**6.23.2 技术选型与改动边界**

- 选型：原生 HTML / CSS / JS 静态单页应用，无构建步骤、无 npm 依赖、无后端服务；独立目录 `prototype-ui/`，与现有 `src/ncm2/ui/`（PySide6 桌面应用）只读参考、互不改动。
- 运行：浏览器直接打开 `index.html`，或任意静态服务器（如 `python3 -m http.server`）访问；无头自测依赖 Python 3.12 + Playwright（仅自测环境需要）。
- 边界：本轮未改 `src/ncm2/`、`tests/`、`verify_common.ps1`、`Run-WindowsVerify.ps1`、`check_windows_script_static.py`；未动符号链接测试、PS 5.1 编码问题与 W1 ACL 探测代码。

**6.23.3 页面与交互覆盖**

- 8 个页面：首页（统计概览 + 可点击统计入口）、资料列表（表格 / 搜索 / 完结 / 归档 / 云端筛选 / 排序 / 分页）、资料详情（元数据 / 完结 / 归档 / 云端 / 标签 / 简介）、任务中心（进行中 / 排队 / 已完成 / 失败分组 + 进度条）、云端管理（小蓝云盘 / 缤纷云 S3 状态）、安全与审计（安全概览 / 授权管理 / 操作记录 / 异常中心）、主题中心（官方主题预览切换 / 复制并修改 / 自定义保存删除）、设置（家庭办公模式切换 / 三布局预览 / 常规与关于占位）。
- 三种导航布局共用同一套页面与演示数据，可实时切换：A 左侧固定菜单；B 顶部横向菜单；C 左侧菜单 + 顶部工具栏；最终布局不在原型阶段预选。
- 主题方案 C：办公明亮 / 家庭温暖 / 深色三套官方主题；可调背景 / 面板 / 文字 / 强调色 / 边框 / 隔行，复制已有主题修改后可命名保存；主题手动选择，不按时间 / 地点自动切换，不引入 GPS 或位置证明。
- 家庭 / 办公模式与视觉主题解耦，手动切换并本地记忆，互不绑定；演示操作（下载 / 归档 / 云端备份 / 同步等）仅弹出标注「未执行真实操作」的提示。

**6.23.4 自测结果（vm 无头环境，与真机分别记录）**

- 环境：vm Ubuntu 22.04.5，Chromium 146.0.7680.31，Python 3.12.11 / Playwright；脚本 `prototype-ui/selftest/selftest.py`，日志 `prototype-ui/selftest/selftest-log.txt`。
- 结果：26 项检查全部 PASS，覆盖导航可达、统计卡带筛选进列表、搜索 / 筛选 / 排序 / 分页、详情跳转、主题切换即时生效、编辑器弹窗保存与关闭、布局 B / C 切换、家庭 / 办公模式切换、演示 toast 标注未执行真实操作、无页面 JS 报错。
- 真机（Win11 22H2）本轮未上机：原型为纯前端，不依赖真机桌面环境；真机浏览验证留待后续批次。

**6.23.5 交付文件指纹（LF，提交后以 `git show` / `sha256sum` 为准）**

| 文件 | 字节（LF） | SHA-256 |
|---|---|---|
| `prototype-ui/index.html` | 761 | `86a8992bba612d6a92e1494de4521332cd7b8acbc9c73d177f28a95feed9f225` |
| `prototype-ui/assets/data.js` | 10706 | `375d76af00892d15b907bf96735db6f1ed20330b2d11b0f8d312df2e3b3d558b` |
| `prototype-ui/assets/themes.js` | 2505 | `9659187d96252980c9f006f5eb7d98d6cb990c9f791c7dc7581474996d936e9c` |
| `prototype-ui/assets/styles.css` | 8059 | `11cc50e912bec2402d2c5071cd49f071c7822b29c2afcd88f46c2e2dfce7dade` |
| `prototype-ui/assets/app.js` | 30298 | `9b7a61a46952f514db5c8a26d05b98a1e9a77166eb7f917dcf27aa1b84ea458e` |
| `prototype-ui/selftest/selftest.py` | 7073 | `8defcf6dd54de604bdfec35e0ae78926b206bc9f2e3b46315be66dba99f86c76` |
| `prototype-ui/README.md` | 5577 | `8c30909aaf73197b1a0a41779ef88107c7d559a66b567b441407dcab7da67304` |
| `prototype-ui/selftest/selftest-log.txt` | 988 | `665060b65e34a9717f1eebd169be83c909e88753d537451ac29f412064e1ff1d` |
| `prototype-ui/screenshots/`（14 张 PNG，合计 1,206,532 B） | 目录 | 逐张字节见提交 `git show --numstat`；Raw 基址见 6.23.6 |

**6.23.6 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件 | 备注 |
|---|---|---|---|---|---|
| 108 | 代码（原型前端 + 自测脚本） | `d23f9ccc8218b876c043377c367868b792260341` | `1abd707940cc3bccbaf716d9879d68fa6914e59a` | 6 文件，+1199 | 已推送远端 main |
| 109 | 文档证据（README + 14 截图 + 自测日志） | `e5a851c1a98425400961a194221c40eafd76b2c1` | `d23f9ccc8218b876c043377c367868b792260341` | 16 文件，+135 | 已推送远端 main |
| 110 | 台账（本笔） | 提交后生成，不在台账内自引用 | `e5a851c1a98425400961a194221c40eafd76b2c1` | 1 文件，台账 改 | 台账自身 blob 指纹以提交后 `git show` / `sha256sum` 为准 |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/prototype-ui/<rel>`；截图文件名均为 ASCII，路径段不做 URL 编码；固定 SHA 核验以 `curl -sL` 下载字节与 SHA-256 比对为准。

**6.23.7 边界与停止条件**

原型使用独立演示数据，不读取正式书库；不连接小蓝云盘、缤纷云或任何真实云端账户；不执行真实上传、下载、删除、覆盖、迁移、恢复；未修改已通过的 D4 / D5 / D6 / D7 安全机制，未解除 Windows 审计不可用时的 fail-closed 限制；界面按钮不绕过授权、二次确认与审计展示位，演示按钮与真实功能在文案上明确区分。本轮不接入真实后端 / 云盘，不实现真实业务写操作；状态：停在 UI 原型取证阶段，交 ChatGPT 独立复核；不宣布 NCM 2.0 正式可用、不宣布 G1 / G0 通过、不进入正式启用。

### 6.24 NCM 2.0 UI 第一轮修正 · 作者 / 标签统计分布与列表穿透（纯前端演示，待独立复核）

**6.24.1 本轮目标与复核缺口**

独立复核指出：第一轮原型首页「作者」「标签」两张统计卡只显示去重总数，点击后不带筛选条件、进入全部资料列表，不符合「点击作者 / 标签进入对应资料列表」的原始需求；资料列表也缺少作者、标签筛选。本轮只修这一个问题，不扩展其他 UI 工作。

**6.24.2 改动内容**

- 首页「作者」「标签」分布由演示数据动态聚合（`distBy`）：作者按 `author` 计数，标签展开 `tags` 计数，按数量降序、名称升序；每项显示名称与对应资料数量，数量不写死。分布项较多时卡片限高纵向滚动，首页不拥挤。
- 点击作者 / 标签分布项，携带对应 `author` / `tag` 条件进入资料列表，列表只显示匹配作品。
- 资料列表新增作者下拉、标签下拉；与既有完结 / 归档 / 云端 / 简介条件 AND 组合生效。
- 当前生效的筛选条件以可清除徽标展示：可单项点 × 清除，或一键「清除全部」；切换任意筛选条件回到第一页。
- 既有完结 / 未完结 / 未知 / 归档 / 云端 / 简介 / 总数统计卡与原页面、布局、主题、模式逻辑保持不变。

**6.24.3 自测结果（vm 无头环境，与真机分别记录）**

- 环境：vm Ubuntu 22.04.5，Chromium 146，Python 3.12.11 / Playwright；脚本 `prototype-ui/selftest/selftest.py`，日志 `prototype-ui/selftest/selftest-log.txt`。
- 结果：101 项检查全部 PASS，0 FAIL。覆盖：作者 / 标签分布计数与演示数据一致；逐个作者点击穿透只显示本人作品、条数一致、下拉选中本人；逐个标签点击穿透只显示含该标签作品、条数一致；作者 × 完结组合筛选一致；生效徽标单项清除、全部清除恢复完整列表；无交集组合空结果；搜索 / 排序 / 分页 / 详情跳转；主题、布局、模式切换；演示 toast 标注未执行真实操作；无页面 JS 报错。
- 真机（Win11）本轮未上机：原型为纯前端，不依赖真机桌面环境；真机浏览验证留待后续批次。Linux 业务回归本轮未涉及 `src/ncm2/`、`tests/` 改动，未跑正式 pytest 全量。

**6.24.4 交付文件指纹（LF，提交后以 `git show` / `sha256sum` 为准）**

| 文件 | 字节（LF） | SHA-256 |
|---|---|---|
| `prototype-ui/assets/app.js` | 33523 | `74e7a5dea7e2ffc6e98b5b56e41e25def00b048adc18861f812802ead0d4ddb8` |
| `prototype-ui/assets/styles.css` | 9272 | `d1f3c55cc40da2c290835c90da31a2986c893c5e7d37284f459b371b30a619f4` |
| `prototype-ui/selftest/selftest.py` | 13541 | `d1e7ba907fb63b9236ca02a3e6d14d505f487d8a1d9f5a731e70153c4aecf7b2` |
| `prototype-ui/README.md` | 6296 | `97336e1a3459071e295cf08b3ec490cdadba2537b2fdf0963a2ea1d93886780b` |
| `prototype-ui/selftest/selftest-log.txt` | 5910 | `8df0d3a044cd0bd5f7ca9826cecb37a616d99262435d080438c83ccde3545dd1` |
| `prototype-ui/screenshots/15-home-dist.png` | 86687 | `9739985f911dedf2822fac5bd9b757b0aa685f7f3fe1fb56fcf7bad2569e3b5c` |
| `prototype-ui/screenshots/16-library-combo.png` | 57100 | `216627a0b4e27420b55483031e9b29ddc9a2854753b6b1a539c5fc90a253d9ce` |
| `prototype-ui/screenshots/17-library-badges.png` | 57633 | `3244f8afe9137945b9b62de086c1522d41b41500ed596f567c7567fd3d90bf32` |

`prototype-ui/index.html`、`assets/data.js`、`assets/themes.js` 本轮未改，指纹沿用 6.23.5。

**6.24.5 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件 | 备注 |
|---|---|---|---|---|---|
| 111 | 代码（前端逻辑 + 样式 + 自测脚本） | `17cbd0e` | `d8823f7e3e71d62567d74cd8fa252af726da3e10` | 3 文件，app.js +79/-3、styles.css +49、selftest.py +138/-14 | 待推送远端 main |
| 112 | 文档证据（README + 自测日志 + 3 张截图） | `4fb1989` | `17cbd0e` | 5 文件，README +9/-5、selftest-log +77/-1、截图 3 张新增 | 待推送远端 main |
| 113 | 台账（本笔） | 提交后生成，不在台账内自引用 | `4fb1989` | 1 文件，台账 改 | 台账自身 blob 指纹以提交后 `git show` / `sha256sum` 为准 |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/prototype-ui/<rel>`；截图文件名均为 ASCII，路径段不做 URL 编码；固定 SHA 核验以 `curl -sL` 下载字节与 SHA-256 比对为准。

**6.24.6 边界与停止条件**

本轮未修改 `src/ncm2/`、`tests/`、`verify_common.ps1`、`Run-WindowsVerify.ps1`、`check_windows_script_static.py`；未动符号链接测试、PowerShell 5.1 编码问题与 W1 ACL 探测代码；未改 Windows 审计 fail-closed 限制；未连接真实数据库、正式书库或云盘，未使用真实凭据，未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 恢复。演示按钮与真实功能在文案上明确区分，不绕过授权、二次确认与审计展示位。状态：停在 UI 原型取证阶段，交 ChatGPT 独立复核；不自行宣布 UI 第一轮最终验收通过、不宣布 G1 / G0 通过、不接入真实数据与云端。

### 6.25 NCM 2.0 UI 第一轮修正 · 五条件完整组合筛选测试（仅补测试证据，待独立复核）

**6.25.1 本轮目标与边界**

代码复核未发现作者、标签筛选逻辑错误；本轮只补测试证据，不修改任何 UI 功能代码、其他页面、主题、导航或安全机制。演示数据不新增（五条件交集已存在），未伪造统计结果。

**6.25.2 新增测试内容**

在 Playwright 无头自测中增加一组完整五条件组合：作者、标签、完结状态、归档状态、云端状态同时生效。

- 期望结果全部由 `NCM_DEMO.BOOKS` 在脚本侧动态过滤计算，不写死结果数量或书名。
- 组合选取：作者=林澈、标签=科幻、完结=completed、归档=yes、云端=yes（演示数据中交集为 b01《长夜余烬》、b04《星落十二行》，由动态计算得出）。
- 逐项验证：页面显示总数与期望数量一致；书名集合与期望一致；每行同时满足全部五项条件；生效徽标数量为 5、徽标文案正确；单项清除标签条件后，其余四项条件仍保留，结果收敛到四条件期望；清除全部后恢复完整列表。

**6.25.3 自测结果（vm 无头环境，与真机分别记录）**

- 环境：vm Ubuntu 22.04.5，Chromium 146，Python 3.12.11 / Playwright；脚本 `prototype-ui/selftest/selftest.py`，日志 `prototype-ui/selftest/selftest-log.txt`。
- 结果：112 项检查全部 PASS，0 FAIL（上一轮 101 项全部保留继续通过，本轮新增 11 项断言）。
- 真机（Win11）本轮未上机：原型为纯前端，不依赖真机桌面环境；未改动 `src/ncm2/`、`tests/`，未跑正式 pytest 全量。

**6.25.4 交付文件指纹（LF，提交后以 `git show` / `sha256sum` 为准）**

| 文件 | 字节（LF） | SHA-256 |
|---|---|---|
| `prototype-ui/selftest/selftest.py` | 17380 | `2f588c8ba5e1e596a60b58e5fec0bd787f3a9b366d539c5aebf534b1f1c8c6e3` |
| `prototype-ui/selftest/selftest-log.txt` | 6779 | `98244e6a8868aeadc540be11067370ed337f69671938788281a92a5939e499ff` |
| `prototype-ui/README.md` | 6398 | `16bfdb95d634c50505200c6e1b1b6ec8f543bc8a2d5b3155368194080d7a5523` |

本轮未改 `app.js`、`styles.css`、`data.js`、`themes.js`、`index.html`，其指纹沿用 6.24.4 / 6.23.5。

**6.25.5 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件 | 备注 |
|---|---|---|---|---|---|
| 114 | 测试（自测脚本） | `9591b18` | `b43a646` | 1 文件，selftest.py +61 | 待推送远端 main |
| 115 | 文档证据（README + 自测日志） | `6c1904e` | `9591b18` | 2 文件，README、selftest-log | 待推送远端 main |
| 116 | 台账（本笔） | 提交后生成，不在台账内自引用 | `6c1904e` | 1 文件，台账 改 | 台账自身 blob 指纹以提交后 `git show` / `sha256sum` 为准 |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/prototype-ui/<rel>`；截图文件名均为 ASCII，路径段不做 URL 编码；固定 SHA 核验以 `curl -sL` 下载字节与 SHA-256 比对为准。

**6.25.6 边界与停止条件**

本轮未修改正式源码、其他页面、主题、导航与安全机制；未动符号链接测试、PowerShell 5.1 编码问题与 W1 ACL 探测代码；未解除 Windows 审计 fail-closed 限制；未连接真实数据库、正式书库或云盘，未使用真实凭据，未执行真实写操作。状态：停在 UI 原型测试取证阶段，交 ChatGPT 独立复核；不自行宣布 UI 第一轮最终验收通过、不宣布 G1 / G0 通过、不进入下一轮 UI 设计。

### 6.26 NCM 2.0 UI 原型 · 五条件组合清除全部复位测试补证（仅补测试证据，待独立复核）

**6.26.1 本轮目标与边界**

基线 `a9721c3`。本轮只修补测试证据，不修改任何 UI 功能代码、正式源码、正式测试、安全机制与审计 fail-closed 行为；不新增演示数据；不连接真实数据库、书库、云盘，不执行真实写操作。

**6.26.2 新增 / 补强的断言**

在五条件组合（作者=林澈、标签=科幻、完结、已归档、已备份）测试基础上：

1. 单项清除标签徽标后，补充「完结」筛选控件仍为 `completed` 的断言；保留既有的四条件结果集合、作者、归档、云端条件保留检查。
2. 五条件组合后点击「清除全部」，新增断言：
   - 页面结果总数恢复为 `len(NCM_DEMO.BOOKS)`；
   - 页面书名集合恢复为完整演示数据集合（翻页收集全部书名，与动态计算的完整标题集合比对）；
   - 生效筛选徽标数量为 0；
   - 作者、标签、完结、归档、云端五个筛选控件均恢复默认值 `all`。
3. 期望值继续由演示数据动态计算，未写死数量或书名。

**6.26.3 自测结果（vm 无头环境，与真机分别记录）**

- 环境：vm Ubuntu 22.04.5，Chromium 146，Python 3.12.11 / Playwright；脚本 `prototype-ui/selftest/selftest.py`，日志 `prototype-ui/selftest/selftest-log.txt`。
- 结果：121 项检查全部 PASS，0 FAIL（上一轮 112 项全部保留继续通过，本轮新增 9 项断言：清除标签后完结保留 1、清除全部总数 1、完整书名集合 1、徽标 0 1、五控件复位 5）。
- 真机（Win11）本轮未上机；原型为纯前端，不依赖真机桌面环境；未改动 `src/ncm2/`、`tests/`，未跑正式 pytest 全量。

**6.26.4 交付文件指纹（LF，提交后以 `git show` / `sha256sum` 为准）**

| 文件 | 字节（LF） | SHA-256 |
|---|---|---|
| `prototype-ui/selftest/selftest.py` | 18984 | `7e956be14e795eb7f457ccc6666aaf74def792d4b2c4779eacb3d4a9854242ab` |
| `prototype-ui/selftest/selftest-log.txt` | 7295 | `b61d5da630977ca668648f4a1838181a9d9be138aea240b8c6b88b92e4a93608` |
| `prototype-ui/README.md` | 6471 | `c9c3d5982dda3cac42534e8246abba37a9dc73054b8edb5c1aeea1d5974c0598` |

本轮未改 `app.js`、`styles.css`、`data.js`、`themes.js`、`index.html`，其指纹沿用 6.25.4 / 6.24.4。

**6.26.5 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件 | 备注 |
|---|---|---|---|---|---|
| 117 | 测试（自测脚本） | `88a2888` | `a9721c3` | 1 文件，selftest.py | 待推送远端 main |
| 118 | 文档证据（README + 自测日志） | `6e02a6d` | `88a2888` | 2 文件，README、selftest-log | 待推送远端 main |
| 119 | 台账（本笔） | 提交后生成，不在台账内自引用 | `6e02a6d` | 1 文件，台账 改 | 台账自身 blob 指纹以提交后 `git show` / `sha256sum` 为准 |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/prototype-ui/<rel>`；路径段为 ASCII，不做 URL 编码；固定 SHA 核验以 `curl -sL` 下载字节与 SHA-256 比对为准。

**6.26.6 边界与停止条件**

本轮未修改正式源码、正式测试、其他页面、主题、导航与安全机制；未动符号链接测试、PowerShell 5.1 编码问题与 W1 ACL 探测代码；未解除 Windows 审计 fail-closed 限制；未新增演示数据；未连接真实数据库、正式书库或云盘，未使用真实凭据，未执行真实写操作。状态：停在 UI 原型测试取证阶段，交 ChatGPT 独立复核；不自行宣布 UI 第一轮验收通过、不宣布 G1 / G0 通过、不进入下一轮 UI 设计。

### 6.27 NCM 1.0 v0.4.207 源码收集 / 脱敏 / 上传 / 功能盘点（源码审计交付，待独立复核）

**6.27.1 本轮目标与边界**

任务：把当前使用的 NCM 1.0 v0.4.207 完整脱敏源码收集、脱敏后上传到 GitHub `loriYu/AO3Reader` 独立目录 `_tmp-ncm1-source-audit/`，并附文件清单（相对路径 + 字节数 + SHA-256）与功能盘点文档。本轮**只做源码收集、脱敏、上传、功能盘点**，未开发、未修改 NCM 1.0 / NCM 2.0 任何功能逻辑、规则、断言或安全机制。

基线 HEAD（推送前本地与 origin/main 一致）：`ac918b34ae03c0d121c5dbbbf5c2b47cf1e02b2d`。

**6.27.2 版本与来源核对**

- 版本：`APP_VERSION = "0.4.207"`（`source/novelcloud/constants.py`）。
- 主取源：真机 `F:\NCM\app`（当前运行工作区，以工作区字节为准，非本地 git 已提交快照）。
- 对照源：`F:\NCM\release\NCM-0.4.207\app` 发布快照、`docs` 过程文档。
- 比对结论（明细 `evidence/app_classified.csv`、`evidence/release_classified.csv`、`evidence/diff-report.md`）：
  - release 无独有文件；app 工作区独有 21 个文件（core 安全/启动片段、`real_*` 探针、新增测试、强制启动 bat）。
  - 7 个共有文件工作区侧已更新（models、accounts、cloudreve_api、upload、pages、test_cloudreve_api、test_upload_state），以 app 工作区为准。

**6.27.3 纳入 / 排除与脱敏**

- 纳入 227 个文件（MANIFEST 口径，不含自身；git 跟踪含 MANIFEST 共 228），总字节 3,232,219。后缀：`.py 204`（含 database-schema 副本 2）、`.bat 3`、`.html 1`、`.js 2`、`.ps1 2`、`.png 2`、`.md 9`、`.txt 1`、`.csv 2`、`.json 1`、`.sha256 1`。
- 刻意未上传：真实数据库/WAL/SHM、书库正文、归档 ZIP、密码库内容、真实账号/密码/Token/密钥、个人隐私配置；`__pycache__/.pyc/.pytest_cache`、运行日志、界面预览截图、真实取样 CSV、历史 `.bak` 副本、0 字节垃圾；发布目录 26 份过程验收/测试/台账报告；便携运行时与数据目录。
- 脱敏：源码内无硬编码真实凭据；内嵌 JS 的 S3 密钥/端点/桶为 `__S3_*__` 占位符；探针脚本凭据来自环境变量；密码/令牌入库 Fernet 密文。仅 3 个源码文件 + 1 个文档做身份/域名泛化（真实盘域名 → `pan.example.cn`，真实邮箱 → `*@example.com`），其余纳入文件经 SHA-256 与真机字节级一致。

**6.27.4 交付文件指纹（提交后以 `git show` / `sha256sum` 为准）**

| 文件 | 字节（LF） | SHA-256 |
|---|---:|---|
| `_tmp-ncm1-source-audit/README.md` | 8303 | `089449e172ed6162c1aef585e189e21f8c3694eda95e7093a0048ec713a169ed` |
| `_tmp-ncm1-source-audit/MANIFEST.sha256` | 23531 | `4351941ee506664daaccd5107b7e0fc30774fed26f701933852c60f56f380e34` |
| `_tmp-ncm1-source-audit/inventory/NCM1_FEATURE_INVENTORY.md` | 29706 | `f8b5a6c7d8732e45850f06f26e592fc882b90dece6fbdb9a776b1e8b3fb8293b` |
| `_tmp-ncm1-source-audit/evidence/diff-report.md` | 9002 | `95cfef6c6c289d0153ebdb2dadea8977ea745f19f1bb8c5c9468a4bfe7345e35` |
| `_tmp-ncm1-source-audit/config-template/config.example.json` | 1621 | `24b1bcbd5748681601e3f791a50c3f339c7873b3674b5949ff5561d3d3fa6312` |
| `_tmp-ncm1-source-audit/database-schema/SCHEMA.md` | 6874 | `7aeb5885aff147e195de2da1b5eca3cc731c9da2a8df3d2ee60bd44bcb8f1d13` |
| `_tmp-ncm1-source-audit/database-schema/models.py` | 19749 | `63c60ebc2118c6d2a70b5a611dcc453a86b1cee70e4fef0bffbf762f60d897b4` |
| `_tmp-ncm1-source-audit/database-schema/session.py` | 19564 | `beb2eb51fffe8fd1d5e4f8a3214e9fe69496d08272c5aa08a7335e87c5a80f8e` |
| `_tmp-ncm1-source-audit/source/main.py` | 7117 | `76dc9c3f9b4532860e240073d45de9e3b1795dfb8510f22a101a1089c1b290ab` |
| `_tmp-ncm1-source-audit/source/requirements.txt` | 136 | `94ef5cbf5776b7a0b58ecb5672c63b436c7b44b65b986b42cac9ce637971f460` |
| `_tmp-ncm1-source-audit/source/novelcloud/constants.py` | 3199 | `4169fb339a3280c9d11bd33a33cec45884c4016c90b42c9be664ffdd8d8ded25` |
| `_tmp-ncm1-source-audit/source/novelcloud/modules/dedupe.py` | 4187 | `054e5d0891d21363b6f27602f55cf3c335a07ed8568570c754d59de2171af442` |
| `_tmp-ncm1-source-audit/source/novelcloud/modules/version_update.py` | 53900 | `f21fdc6b649460239534ea77109ffd8a29b1b3d4fd00672e984cdced8b048918` |
| `_tmp-ncm1-source-audit/source/novelcloud/ui/pages.py` | 478365 | `25e167930b2aa73dedc7556036fb4cd58fb263726fbbdaae1daa160e7d955dd4` |

全量逐文件字节/SHA-256 见 `MANIFEST.sha256`；未列入上表的源码/测试/资源以 MANIFEST 为准。

**6.27.5 自测与远端核验**

- 环境：vm Ubuntu 22.04.5，Python 3.12.11；202 个交付 `.py` 经 AST/`py_compile` 语法解析通过（4 个带 BOM 文件 `py_compile` 可编译，BOM 为真机原貌未改）；未在本环境执行业务 pytest、未连真实库与云端。
- 远端核验：推送后 `origin/main` 与本地 HEAD 一致；全量 227 个纳入文件经 Raw 链接逐一下载，HTTP 200，字节数与 SHA-256 与 MANIFEST 记录一致（227/227，失败 0）；回填后的 README、MANIFEST 单独复核一致。

**6.27.6 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件范围 | 文件数 |
|---|---|---|---|---|---:|
| 基线 | — | `ac918b34ae03c0d121c5dbbbf5c2b47cf1e02b2d` | — | 推送前 origin/main | — |
| 1 | 源码 | `1b383795aa93a4e02d7064ae0b5bb7b30d076bed` | `ac918b34ae03c0d121c5dbbbf5c2b47cf1e02b2d` | `source/` | 124 |
| 2 | 测试 | `6b53debe30d9efa9f077f442bf9c627bbaa88c3c` | `1b383795aa93a4e02d7064ae0b5bb7b30d076bed` | `tests/` | 89 |
| 3 | 文档 | `dc6f143911c5c031712d4f068a93e89a050ce7ba` | `6b53debe30d9efa9f077f442bf9c627bbaa88c3c` | `docs/` | 5 |
| 4 | 模板 / 表结构 | `7e97eb1281ab8865b7c7542d76e691860d994fb9` | `dc6f143911c5c031712d4f068a93e89a050ce7ba` | `config-template/`、`database-schema/` | 4 |
| 5 | 盘点 / 证据 / 清单 | `7cb04295d847e7b4d9a9e146c57254c641ec7a3d` | `7e97eb1281ab8865b7c7542d76e691860d994fb9` | `inventory/`、`evidence/`、`README.md`、`MANIFEST.sha256` | 6 |
| 6 | 文档回填 | `e5b413095cbb3d7847def5a169bec2f908c1960e` | `7cb04295d847e7b4d9a9e146c57254c641ec7a3d` | `README.md`、`MANIFEST.sha256` | 2 |
| 7 | 台账 | `8ee54a114da49261246817e5b88b21df95ef65d6` | `e5b413095cbb3d7847def5a169bec2f908c1960e` | 台账 1 文件 | — |
| 8 | 证据完善 | `a70c200964f6c75bb0049e56767a618695e98ea3` | `8ee54a114da49261246817e5b88b21df95ef65d6` | `evidence/diff-report.md`、`MANIFEST.sha256` | 2 |
| 9 | 台账回填（本笔） | 提交后生成，不在台账内自引用 | `a70c200964f6c75bb0049e56767a618695e98ea3` | 台账 1 文件 | — |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm1-source-audit/<rel>`；ASCII 路径不编码，中文路径段按百分号编码；固定 SHA 核验以 `curl -sL` 下载字节与 SHA-256 比对为准。台账自身 Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md`。

**6.27.7 边界与停止条件**

本轮未修改 NCM 1.0 / NCM 2.0 正式源码、正式测试、主题、导航与已通过的安全机制；未解除 Windows 审计 fail-closed 限制；未连接真实数据库、正式书库或云盘，未使用真实凭据，未执行真实上传/下载/删除/覆盖/迁移/恢复；未改三个符号链接失败用例与 PS 5.1 验证脚本。状态：停在源码审计交付状态，交 ChatGPT 独立源码审核；不自行宣布源码审核通过，不开始 NCM 1.0 与 2.0 整合开发。

**6.27.8 提交链记录修正（纯文档，不改功能源码 / 测试 / 安全代码）**

基线（本轮修正前 HEAD）：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`。本轮只修正 `_tmp-ncm1-source-audit/README.md` 第 8 节提交链记录：原表格只列到第 5 笔，与实际后续提交不一致；现补齐到第 9 笔，每笔填完整 SHA 与完整父 SHA，并单列归属（NCM1 交付目录 / 仓库外部台账），注明第 7、9 笔为仓库外部 NCM2 台账提交、未改 NCM1 源码目录；说明最终源码目录内容以固定 SHA `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4` 查看。README 改动后重生成 MANIFEST 并逐条回读比对（227 文件、0 不一致）。

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件范围 | 文件数 |
|---|---|---|---|---|---:|
| 9 | 台账回填 | `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4` | `a70c200964f6c75bb0049e56767a618695e98ea3` | 仓库外部台账 1 文件（未改 NCM1 目录） | — |
| 10 | README/MANIFEST 修正 | `1c2bf4d55b56cde4672e1bd532b49327f9310d95` | `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4` | NCM1 目录：`README.md`、`MANIFEST.sha256` | 2 |
| 11 | 台账回填（本笔） | 提交后生成，不在台账内自引用 | `1c2bf4d55b56cde4672e1bd532b49327f9310d95` | 台账 1 文件 | — |

笔 10 修正后最新指纹（覆盖 6.27.4 中 README.md、MANIFEST.sha256 两条历史快照值；其余文件指纹不变）：

| 文件 | 字节（LF） | SHA-256 |
|---|---:|---|
| `_tmp-ncm1-source-audit/README.md` | 9632 | `7aa67839bf6c77dcf3fb9abeb708e2f0eccbc3bc1bc15002598352a6b2c7e948` |
| `_tmp-ncm1-source-audit/MANIFEST.sha256` | 23531 | `bd3b960b126c654f45175eed261bf55b361c189109b38b8582979dc6ba766361` |

- 远端核验：笔 10 推送为 fast-forward（`eaa36658..1c2bf4d` main -> main）；README、MANIFEST 经 Raw 链接以 `1c2bf4d55b56cde4672e1bd532b49327f9310d95` 下载，字节数与 SHA-256 本地一致（2/2）。
- 边界：本轮未改 NCM1 目录内任何功能源码、测试、证据文件（仅 README 记录与 MANIFEST 重生成）；未连真实库/云盘，未执行真实写操作；状态仍停在待 ChatGPT 独立复核，不宣布 UI 第一轮验收通过，不进入下一轮开发。

### 6.28 NCM 2.0 D7-F · F5 备份/恢复/发布回滚 方案 2 软件/正文拆分备份（待独立复核）

**6.28.1 本轮目标与边界**

任务：在固定基线 `bd4dea28d8a716d616c1a16e61523510eabfa055` 上，按用户裁定方案 2 调整 F5 备份边界——软件运行数据与资料正文拆分为不同备份单元；既有 F5 主体（基线六笔提交落地）与既有通过测试保留，不推倒重做、不删减既有测试。本轮只做 F5，不改 F1–F4、D4–D7 既有安全机制，不动 UI、导航、主题，不解除生产门禁。

基线 HEAD（推送前本地与 origin/main 一致）：`bd4dea28d8a716d616c1a16e61523510eabfa055`。

**6.28.2 方案 2 口径与实现**

- 软件备份单元：数据库元数据、规则、配置、必要任务状态；不含 Library 正文文件条目。
- 资料数据备份单元：Library 正文 + 文件清单 / 哈希 / 版本关联，随完整批次采集并写入配对清单。
- 软件发布回滚只恢复软件单元，不覆盖用户新增或更新的正文；完整灾难恢复按同一快照编号恢复软件 + 正文并验证关联完整性。
- 清单扩展 `snapshot_id`（批次统一快照编号）、`unit`（full/software/body）、`pairing`（正文 ↔ DB 关联清单）；旧清单缺字段按默认值兼容解析。
- 新增 `backup_software()`（软件独立备份）、`restore_software()`（软件独立恢复，只替换 DB）；`_verify_pairing()` 完整恢复后双向核对正文存在性 / 大小 / SHA-256 / 文件名，不符 fail-closed；`rollback_release` 按目标单元类型决定是否恢复正文。
- `core/backup_storage.py` 的 Protocol 与 Placeholder 保留不动；既有保护副本复制化、Library 逐文件核对、STARTED 门禁、重开异常收口、失败兜底审计闭环、读写自检探针等机制未放宽。

**6.28.3 测试与环境**

- 环境：vm Ubuntu 22.04.5；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；cryptography 51.0.1；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`。
- F5 定向组：`tests/test_d7_f5_backup_restore_rollback.py`，36 passed / 0 failed（13.85s）；既有 31 例保留未删未放宽，本轮新增 5 例（软件备份不含正文/配对、软件回滚保正文、发布回滚保正文、full 恢复配对一致性、配对不符 fail-closed）。
- 全量回归：`pytest tests/ -q`，1172 passed / 2 skipped / 0 failed（219.66s）；2 个 skipped 为既有 Windows 专用路径用例（`test_d6_audit_service.py:391/396`），Linux 下按设计跳过，非本轮引入。
- Windows 未运行：本轮证据均为 Linux offscreen，不以 Linux 结果替代 Windows 结果。

**6.28.4 交付文件指纹（HEAD `8bc20eda`，内容 SHA-256，提交后以 `git show` 为准）**

| 文件 | 字节（LF） | SHA-256 |
|---|---:|---|
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/core/snapshot_backup.py` | 61276 | `d454e4a16782ad8793994e5cd4a1d686ad7800426f3262c9738d0f07e0eb7619` |
| `_tmp-ncm2-stage2d/ncm2/tests/test_d7_f5_backup_restore_rollback.py` | 55851 | `dd2b4927f3785911663282e63a792ce15482c82f97fdfd9d90949d2220885ac1` |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_D7-F5_软件正文拆分备份交付说明.md` | 8051 | `a310ef82aeadff1d5bb1fefba03e376f354318f343819f465e3018f83d8e1b5b` |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_D7-批次F5_备份恢复回滚_方案2_Linux_result.txt` | 10441 | `60f1acf0800636947ad72ac2382e6caccc0e9387aa7bfee5c7bd9ed6d6ec8f31` |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_D7-批次F5_备份恢复回滚_方案2_full_regression.txt` | 1426 | `974874309aaec15f544cd076afab4dd9da1d053ff75bb2b0d4010f9a8afbff19` |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_D7-F_集成验收_范围清单与能力映射.md` | 20608 | `a0f21559f2999b485b1ea6a239cc300b06f899bc06293e48e1fa7491bcb3a4c6` |

**6.28.5 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件范围 |
|---|---|---|---|---|
| 基线 | — | `bd4dea28d8a716d616c1a16e61523510eabfa055` | — | 推送前 origin/main |
| 1 | 源码 | `ab44d01079835aab68b9e6bc6de78b9d1151f1c5` | `bd4dea28d8a716d616c1a16e61523510eabfa055` | `src/ncm2/core/snapshot_backup.py` |
| 2 | 测试 | `00e7f241415e802cae0d9e471f7fca47691eba09` | `ab44d01079835aab68b9e6bc6de78b9d1151f1c5` | `tests/test_d7_f5_backup_restore_rollback.py` |
| 3 | 文档 | `8bc20eda908e814962dabc952c6e6d22090da760` | `00e7f241415e802cae0d9e471f7fca47691eba09` | 交付说明 + 两份结果日志 + D7-F 映射回填 |
| 4 | 台账回填（本笔） | 提交后生成，不在台账内自引用 | `8bc20eda908e814962dabc952c6e6d22090da760` | 台账 1 文件 |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径不编码，中文路径段按百分号编码；固定 SHA 核验以 `curl -sL` 下载字节与 SHA-256 比对为准。台账自身 Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md`。

**6.28.6 边界与停止条件**

本轮未修改正式源码以外的已验收机制；未连接真实小蓝云盘 / 缤纷云 / 小蓝 S4，未使用真实凭据，未操作正式数据库与正式资料目录，未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 恢复；未新增演示数据以外的业务对象。`UNIT_BODY` 正文独立单元类型为预留，正文独立备份 / 恢复方法本轮未单独暴露，完整灾难恢复由 full 批次承载。状态：停在待 ChatGPT 独立复核；不宣布 D7-F 整体通过，不自行销账 UV-5，不进入下一批，不开始功能整合开发。

### 6.29 NCM 2.0 D7-F · F5 复核整改（软件回滚脱节 / 强制审计 / 程序版本边界，待独立复核）

**6.29.1 本轮目标与边界**

任务：在固定基线 `0602587db8a87bed4ecaed08d7dc320f5165b120`（推送前本地与 origin/main 一致）上，只修复上一轮方案 2 交付经独立复核指出的三个缺口，不进入其他批次，不改 F1–F4、D4–D7 已有安全机制，不处理 UI，不解除生产门禁。既有通过测试保留，不删减、不降低断言；只用隔离库 / 临时目录 / 虚构数据 / 模拟发布环境。

**6.29.2 三个缺口与整改**

- 缺口一（软件回滚脱节）：软件独立回滚由整库文件替换改为表级合并。新增数据范围分组常量——`SOFTWARE_STATE_TABLES`（软件状态表，当前仅 `mode_state`）、`USER_DATA_TABLES`（用户资料表）、`OPERATION_LOG_TABLES`（授权 / 审计 / 任务操作记录表）、`PRESERVED_ON_SOFTWARE_ROLLBACK`（资料 + 操作记录）。软件回滚只从快照合并软件状态表，用户资料表与操作 / 审计记录表保留当前，不删除、不覆盖；回滚后核对软件状态表对齐快照、保留表数量未减少、DB ↔ 当前正文双向配对一致，并反向扫描 Library 孤儿正文。完整灾难恢复（full）保持整库回到快照时点的基线语义。
- 缺口二（审计 None 绕过）：危险操作入口前置 `_require_audit()`；审计入口缺失、意图句柄缺失、`persisted=False`、`begin_intent` 抛异常、`mark_started` 未持久化、结果事件落库 `persisted=False` 均在副作用发生前 fail-closed；不用内存日志冒充持久化审计。D6 三档可靠来源判定与补写恢复机制未改动。
- 缺口三（程序版本边界）：明确数据快照回滚 ≠ 程序版本回滚；程序文件版本由 Git / 发布管理承担，F5 只做发布前数据保护与数据恢复；全仓核查当前无独立隔离程序发布 / 版本管理实现，不虚构程序回滚能力。

**6.29.3 测试与环境**

- 环境：vm Ubuntu 22.04.5；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；cryptography 51.0.1；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`。
- F5 定向组：`tests/test_d7_f5_backup_restore_rollback.py`，45 passed / 0 failed（15.20s）；既有 36 例保留未删，本轮新增 9 例（缺口一 5 例：新增资料保留、更新正文与哈希保留、已删资料不复活、哈希不符 fail-closed、孤儿正文 fail-closed；缺口二 4 例：无审计五操作阻断、意图未持久化阻断、登记异常阻断、结果事件持久化失败阻断）。上一轮 `test_release_rollback_software_unit_keeps_body` 内“DB 回到 v1 一本”的断言与复核新口径冲突，按裁定改为两本记录都保留并双向配对通过；用例与其余断言保留。
- 全量回归：`pytest tests/ -q`，1181 passed / 2 skipped / 0 failed（237.95s）；2 个 skipped 为既有 Windows 专用路径用例（`test_d6_audit_service.py:391/396`），Linux 按设计跳过，非本轮引入。
- 观察记录：全量首跑曾出现 `test_scheduler.py::test_same_type_mutex` 单次失败，单独与整文件重跑均通过，判定为既有调度时序 flaky，与本轮改动无代码路径交集；本轮留证全量为 0 failed。

**6.29.4 交付文件指纹（HEAD `88f7cd86`，内容 SHA-256，`git show` 为准）**

| 文件 | 字节（LF） | SHA-256 |
|---|---:|---|
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/core/snapshot_backup.py` | 73107 | `f8bce49ca779453af72e5adec84a58747d5b59c4e4362809a555d4611cc701c1` |
| `_tmp-ncm2-stage2d/ncm2/tests/test_d7_f5_backup_restore_rollback.py` | 63655 | `328f84350054d20d89b0ba072ffb8259a6490685651c4f757762fd57e08004c0` |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_D7-F5_复核整改_软件回滚脱节与强制审计交付说明.md` | 9655 | `9968288fded79761c119af03d9c63890a4a6c9006637e360deff50296c362058` |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_D7-批次F5_备份恢复回滚_复核整改_Linux_result.txt` | 6011 | `69ce95c1890826cd9359c645c998d318344a8c8b366a23b0f54bc51c9ccd1077` |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_D7-批次F5_备份恢复回滚_复核整改_full_regression.txt` | 2601 | `9e85687a2ed878f7de94fba3d5392f4c72180878084b40413a7b4d2c41171903` |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_D7-F_集成验收_范围清单与能力映射.md` | 22402 | `988795f012716a43aa8ec83bd2327fde3c1c993f983c707f1d72d284c0e56d18` |

**6.29.5 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件范围 |
|---|---|---|---|---|
| 基线 | — | `0602587db8a716d616c1a16e61523510eabfa055` | — | 推送前 origin/main |
| 1 | 源码 | `60d92bd085d568bc2da2c80b5e25cc4c00c04d6a` | `0602587db8a716d616c1a16e61523510eabfa055` | `src/ncm2/core/snapshot_backup.py` |
| 2 | 测试 | `b498b633a306bfe5afae4c10a915b6e6e58ab6cb` | `60d92bd085d568bc2da2c80b5e25cc4c00c04d6a` | `tests/test_d7_f5_backup_restore_rollback.py` |
| 3 | 文档 | `88f7cd86ebb6ce9cf11d8368ef2594cc8382b17d` | `b498b633a306bfe5afae4c10a915b6e6e58ab6cb` | 交付说明 + 两份结果日志 + D7-F 映射 5.2 回填 |
| 4 | 台账回填（本笔） | 提交后生成，不在台账内自引用 | `88f7cd86ebb6ce9cf11d8368ef2594cc8382b17d` | 台账 1 文件 |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径不编码，中文路径段按百分号编码；固定 SHA 核验以 `git show <sha>:<rel>` 字节数与 SHA-256 比对为准。台账自身 Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md`。

**6.29.6 边界与停止条件**

本轮未修改 F1–F4、D4–D7 既有安全机制；未放宽授权、审计、一次性许可或 fail-closed 规则；未连真实小蓝云盘 / 缤纷云，未使用真实凭据，未操作正式数据库与正式资料目录，未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 恢复；未新增演示数据以外的业务对象；`core/backup_storage.py` 的 Protocol 与 Placeholder 保留不动。Windows 未运行，证据均为 Linux offscreen，不以 Linux 结果替代。状态：停在待 ChatGPT 独立复核；不宣布 D7-F 整体通过，不自行销账 UV-5，不进入下一批，不开始功能整合开发。

### 6.30 NCM 2.0 D7-F · F5 三轮复核整改（审计闭环状态判定 / 发布登记纳入审计 / 恢复意图关联，待独立复核）

**6.30.1 本轮目标与边界**

任务：在固定基线 `a1b6a3410ea3974380d4efa0f42f474ea0087082`（推送前本地与 origin/main 一致）上，只修复第三轮独立复核指出的三项审计闭环缺口；资料回滚整改已被复核确认通过，本轮不改动既有软件回滚资料表合并逻辑、正文配对逻辑与 D4–D7 安全机制。既有通过测试保留，不删减、不降低断言；只用隔离库 / 临时目录 / 虚构数据 / 模拟发布环境。

**6.30.2 三缺口整改**

- 缺口一（闭环状态判定）：`_complete_audit()` 读取 `complete_intent()` 返回的落库维度；仅 `RECORDED` 视为闭环成功，`PENDING_REPAIR` / `MISSING` 在成功路径 fail-closed，业务已落地但审计待补写，不谎报成功、不自动重复执行副作用；失败闭环不掩盖原始失败原因。
- 缺口二（发布登记纳入审计）：`register_release()` 补 begin 意图 / 持久化校验 / STARTED 校验，均在 copytree 与创建发布单元前阻断；audit=None、意图未持久化、登记异常、STARTED 未持久化均在产生文件副作用前拒绝；失败清理半成品发布目录，成功闭环并关联事件。
- 缺口三（恢复意图关联）：结果事件带 `intent_id` 与意图双向关联；完整灾难恢复整库替换 DB 后在重开库补记可追溯闭环意图（detail 记录原始 intent_id 与是否补记），不静默丢失本次恢复意图；软件回滚 / 发布回滚成功闭环 recorded，不留孤立 STARTED；失败回退意图关联 EXEC_FAILURE。

**6.30.3 测试与环境**

- 环境：vm Ubuntu 22.04.5；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；cryptography 51.0.1；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`。
- F5 定向组：`tests/test_d7_f5_backup_restore_rollback.py`，**56 passed / 0 failed**（22.31s）；既有 45 例保留未删，本轮新增 11 例（发布登记阻断 3、登记闭环与半成品清理 3、闭环状态 fail-closed 2、恢复 / 回滚意图关联 3）。
- 全量回归：`pytest tests/ -q`，**1192 passed / 2 skipped / 0 failed**（244.09s）；2 个 skipped 为既有 Windows 专用用例（`test_d6_audit_service.py:391/396`），Linux 按设计跳过，非本轮引入。
- 观察记录：全量首跑曾出现 `test_d5_three_paths_chain.py::test_meta_edit_object_set_drift_denied` 单次失败；单独与整文件重跑均通过，该文件不引用 `snapshot_backup` / `register_release`，与本轮改动无代码路径交集，判定为既有时序 flaky；本轮全量留证跑为 0 failed。

**6.30.4 交付文件指纹（HEAD `1dcd4c18`，内容 SHA-256，`git show` 为准）**

| 文件 | 字节（LF） | SHA-256 |
|---|---:|---|
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/core/snapshot_backup.py` | 78171 | `f52afff942a9cfa9f57f1511659bfd3854634ba2173dbd96308b54b05cb44443` |
| `_tmp-ncm2-stage2d/ncm2/tests/test_d7_f5_backup_restore_rollback.py` | 72452 | `78688de0b4f298b87f1008490b805a60be4d644df0a8285bed00648dd791c34f` |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_D7-F5_三轮复核整改_审计闭环交付说明.md` | 8837 | `ffbfb29be670313448a728d79907f5f4ecad1e3407dbbfc40682cf045376dba2` |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_D7-批次F5_备份恢复回滚_三轮复核整改_Linux_result.txt` | 7221 | `71bb22feb5b60865b423255cc287de48348c6d963a618b8ff95669baf283ba3f` |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_D7-批次F5_备份恢复回滚_三轮复核整改_full_regression.txt` | 2602 | `54ca195e5a3f8bedb2f03ef4928fd978e5ce298ecbe9edcd5ccc742de710a7e5` |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_D7-F_集成验收_范围清单与能力映射.md` | 24259 | `9b95a44d049a3fd0415c45b38dd6c41af8cd1c5715488f7c91c87a8ab247b1b6` |

**6.30.5 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件范围 |
|---|---|---|---|---|
| 基线 | — | `a1b6a3410ea3974380d4efa0f42f474ea0087082` | — | 推送前 origin/main |
| 1 | 源码 | `e4769594ecb128e925c522e329fdac1190252078` | `a1b6a3410ea3974380d4efa0f42f474ea0087082` | `src/ncm2/core/snapshot_backup.py` |
| 2 | 测试 | `ee7c689a199dc0618331a66a1420d12291c925b0` | `e4769594ecb128e925c522e329fdac1190252078` | `tests/test_d7_f5_backup_restore_rollback.py` |
| 3 | 文档 | `1dcd4c18463606c444e1e0368620058ac8c079b3` | `ee7c689a199dc0618331a66a1420d12291c925b0` | 交付说明 + 两份结果日志 + D7-F 映射 5.3 回填 |
| 4 | 台账回填（本笔） | 提交后生成，不在台账内自引用 | `1dcd4c18463606c444e1e0368620058ac8c079b3` | 台账 1 文件 |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径不编码，中文路径段按百分号编码；固定 SHA 核验以 `git show <sha>:<rel>` 字节数与 SHA-256 比对为准。

**6.30.6 边界与停止条件**

本轮未修改 F1–F4、D4–D7 既有安全机制；未放宽授权、审计、一次性许可或 fail-closed 规则；未改既有软件回滚资料表合并与正文配对逻辑；未连真实小蓝云盘 / 缤纷云，未使用真实凭据，未操作正式数据库与正式资料目录，未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 恢复；未新增演示数据以外的业务对象；`core/backup_storage.py` 的 Protocol 与 Placeholder 保留不动。Windows 未运行，证据均为 Linux offscreen，不以 Linux 结果替代。状态：停在待 ChatGPT 独立复核；不宣布 D7-F 整体通过，不自行销账 UV-5，不进入下一批，不开始功能整合开发。

### 6.31 NCM 2.0 D7-F · F5 四轮复核整改（`register_release` 失败闭环异常不掩盖原始业务异常，待独立复核）

**6.31.1 本轮目标与边界**

任务：在固定基线 `13d6d539d921b9aeca6ab56ad5ddc6e5d1173e9f`（推送前本地与 origin/main 一致）上，只修复第四轮独立复核指出的一处异常处理缺口；第三轮三项审计整改已通过源码核对。既有 56 例 F5 测试与全部断言保留，不删减、不放宽；只用隔离库 / 临时目录 / 虚构数据 / 模拟发布环境。

**6.31.2 缺口整改**

- 缺口（失败闭环覆盖原始异常）：`register_release()` except 分支在清理半成品目录后直接调用 `_complete_audit(success=False)`，未捕获闭环自身异常；`complete_intent()` 抛异常时闭环异常会替换原始复制 / 登记异常。本轮将失败闭环单独包一层 `try/except Exception`，闭环异常被收口不向上传播，原始业务异常原样 `raise`；半成品目录清理逻辑保留不变；未伪造审计成功，未闭环意图留待 D6 受控核对与幂等补写，不自动重放副作用。

**6.31.3 测试与环境**

- 环境：vm Ubuntu 22.04.5；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；cryptography 51.0.1；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`。
- F5 定向组：`tests/test_d7_f5_backup_restore_rollback.py`，**57 passed / 0 failed**（11.76s）；既有 56 例保留未删，本轮新增 1 例 `test_register_release_failure_audit_loop_error_keeps_original`（copytree 原始异常叠加 `complete_intent` 闭环异常：断言原始 OSError 保留、半成品目录已清理、无登记成功事件、意图未闭环 success）。
- 全量回归：`pytest tests/ -q`，**1193 passed / 2 skipped / 0 failed**（123.26s）；2 个 skipped 为既有 Windows 专用用例（`test_d6_audit_service.py:391/396`），Linux 按设计跳过，非本轮引入；本轮全量留证跑为 0 failed，未复现既有时序 flaky。

**6.31.4 交付文件指纹（源码/测试/文档分笔，内容 SHA-256，`git show` 为准）**

| 文件 | 字节（LF） | SHA-256 |
|---|---:|---|
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/core/snapshot_backup.py` | 78460 | `45b08cb88f6bb76a68b7382b4f3405f8f72d0c838566613bcb6e4d2807896f21` |
| `_tmp-ncm2-stage2d/ncm2/tests/test_d7_f5_backup_restore_rollback.py` | 73819 | `f6e0dec14a70d94842413a52f8ac323ee7d0365846d9a8ec9223fddfac13bf10` |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_D7-F5_四轮复核整改_闭环异常容错交付说明.md` | 4793 | `c298be4e39fda81f62043c0884f9dfd1e4effbd9023d0066dfa64184bdc653ca` |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_D7-批次F5_备份恢复回滚_四轮复核整改_Linux_result.txt` | 7343 | `6eaa5057032215bed6f0f5d6612acc7b7dddd6e384be7f8aa51ce688b79f3cb2` |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_D7-批次F5_备份恢复回滚_四轮复核整改_full_regression.txt` | 2603 | `bca296ee81af65d183783920991139797229b2924a36eded8b930e72a4b70804` |

**6.31.5 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件范围 |
|---|---|---|---|---|
| 基线 | — | `13d6d539d921b9aeca6ab56ad5ddc6e5d1173e9f` | — | 推送前 origin/main |
| 1 | 源码 | `252c5e9e3080cb827b3478eda0713041f764f36c` | `13d6d539d921b9aeca6ab56ad5ddc6e5d1173e9f` | `src/ncm2/core/snapshot_backup.py` |
| 2 | 测试 | `d5b115a2493c67cd141e319c6798ff19efe32277` | `252c5e9e3080cb827b3478eda0713041f764f36c` | `tests/test_d7_f5_backup_restore_rollback.py` |
| 3 | 文档 | `fb51ed6bec79b4fc73b8c3fd2ce425153ad22f0a` | `d5b115a2493c67cd141e319c6798ff19efe32277` | 交付说明 + 两份结果日志 |
| 4 | 台账回填（本笔） | 提交后生成，不在台账内自引用 | `fb51ed6bec79b4fc73b8c3fd2ce425153ad22f0a` | 台账 1 文件 |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径不编码，中文路径段按百分号编码；固定 SHA 核验以 `git show <sha>:<rel>` 字节数与 SHA-256 比对为准。

**6.31.6 边界与停止条件**

本轮未修改 F1–F4、D4–D7 既有安全机制；未放宽授权、审计、一次性许可或 fail-closed 规则；未改既有软件回滚资料表合并、正文配对与恢复链路意图关联逻辑；未连真实小蓝云盘 / 缤纷云，未使用真实凭据，未操作正式数据库与正式资料目录，未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 恢复；未新增演示数据以外的业务对象；`core/backup_storage.py` 的 Protocol 与 Placeholder 保留不动。Windows 未运行，证据均为 Linux offscreen，不以 Linux 结果替代。状态：停在待 ChatGPT 独立复核；不宣布 D7-F 整体通过，不自行销账 UV-5，不进入下一批，不开始功能整合开发。

### 6.32 NCM 2.0 D8-1 第一批 · 待整理业务能力迁入（隔离库驱动，独立一级页签，待独立复核）

**6.32.1 本轮目标与边界**

任务：在固定基线 `95d041cf26207ec3dfffa2d8cafd89c83a4ffc70`（推送前本地与 origin/main 一致）上，把 NCM1（参考基线 `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`，目录 `_tmp-ncm1-source-audit/`）已有的「待整理（ConfirmPage）」能力迁入 NCM2，由真实隔离库业务服务驱动，作为独立一级页签；优先沿用 NCM1 成熟流程，不另造不兼容流程。本批只做核心闭环；一键定版、整组拆书、同名跨书判定、本地优先记忆、页内联编辑元数据、删除/退回等破坏性动作列入功能映射表「待后续整合」，不实现、不用简化版替代、不自动改变用户已作出的版本选择。

**6.32.2 实现要点**

- 服务层 `library/pending_service.py`：只读 `list_pending / list_versions_for / list_candidates`；受控动作 `confirm_books`（单条/批量）、`resolve_candidate`（同书/不同书决议）。确认后置 `confirmed=True`，按剩余未处理原因（pending 候选 / 作者待补 / 完结未知 / 书名待定）重算 `needs_confirm`，对齐 NCM1 `confirm_book` 的 `stays` 语义；候选仅 pending 可决议，拒绝覆盖既有决定，不自动合并 / 选版 / 删正文。
- 审计前置 `_open_intent`：audit=None、意图未持久化、STARTED 未持久化均在任何写库副作用前阻断；闭环 `_close_intent` 返回 recorded/pending_repair/missing，`pending_repair` 不谎报成功，留待受控核对与幂等补写。复用既有 `AuditService`，不另建绕过门禁的路径。
- 版本比较字段落库：`book_files / book_versions` 追加 `chars / chapter_count / last_chapter`；入库流水线解析后统计（字数＝去空白字符数，章节数＝`signal.chapter_count`，末章＝信号证据末条标题）；视图模型与只读视图在 `library/models.py`。
- UI 层 `ui/pages/pending_page.py`：原因 / 完结筛选、刷新、勾选列表、版本/文件线索区、确认与决议按钮；空态 / 错误 / 阻断文案；数据全部来自注入服务，无静态演示数据。主窗口导航新增一级「待整理」页签，未装配服务时隐藏；纳入切页刷新与隐私/准入结论刷新遍历。

**6.32.3 测试与环境**

- 环境：vm Ubuntu 22.04.5；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；cryptography 51.0.1；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`。隔离 SQLite、临时目录、虚构资料，未连真实云盘、未碰正式库/正式资料。
- 服务 + UI 定向组：`test_pending_service.py` 19 例 + `test_ui_pending.py` 8 例，**27 passed / 0 failed**（3.29s）。
- schema 定向组：`test_schema_migration.py`，**10 passed / 0 failed**（1.72s），含新增 `test_pending_version_compare_columns_present`。
- 全量回归：`pytest tests/ -q`，**1221 passed / 2 skipped / 0 failed**（120.69s）；基线 1193 passed / 2 skipped，本批新增 28 例（19 服务 + 8 UI + 1 schema 列断言）。2 个 skipped 为既有 Windows 专用用例（`test_d6_audit_service.py:391/396`），Linux 按设计跳过，非本轮引入。

**6.32.4 交付文件指纹（源码/测试/文档分笔，内容 SHA-256，`git show` HEAD blob 为准）**

源码（笔 1 `c015699`）：

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `src/ncm2/library/pending_service.py` | 16095 | `6bd9a3d88e2a9122a368e308dec377fba0742f1582f25f5fa164224dc8d0e46f` |
| `src/ncm2/ui/pages/pending_page.py` | 10088 | `d65cfa38d771b7e4f5bc46356652dccc214a6dd3d2784293ff9206c5cbe7610f` |
| `src/ncm2/library/orm.py` | 47583 | `372bd46c5f3e4c7dda429212046d749de8377863117799a1d069069ffd18336e` |
| `src/ncm2/library/ingest/versioning.py` | 8583 | `970985b685fac93118f5104caebf214ad0450d14b239624faa1d0d21b384f75d` |
| `src/ncm2/library/ingest/service.py` | 40241 | `93922660b97890fbfff72fee435e6d19133b50f0a1f0d2718aceac1cc7998653` |
| `src/ncm2/library/models.py` | 10764 | `6469b3c7c988da212748e22caedff3f4ae0526f692037bd3ed66a9f2162883b2` |
| `src/ncm2/db/database.py` | 4003 | `133fff8d41584f47b888c97630bbda7858d9c016b87cb8f9c992ef32cd1c9e83` |
| `src/ncm2/ui/main_window.py` | 17235 | `b56e1465e2d221a9134fc2a1013573409d49a70c619c05840068b29b83824067` |
| `src/ncm2/ui/app.py`（CRLF） | 7941 | `d3cd3c8e372dd7d30cf1de095a15d5fffb152f35475233aa71f7686573d52110` |
| `src/ncm2/ui/pages/__init__.py` | 302 | `fc3a9a1ceab151d12421b54f0ea8bd974eb1868ee94f14578592c116d95cf794` |

测试（笔 2 `c859951`）：

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `tests/test_pending_service.py` | 16369 | `c4e004265bf349a2b7188be76360cdfe11d7f175e0899dd3fd57301570c5413e` |
| `tests/test_ui_pending.py` | 8227 | `7106e8ce391863f0a01aa2d6d9813581c43e8b438355e8c06c42eca8c04daf08` |
| `tests/test_schema_migration.py`（CRLF） | 12186 | `2ac582735cd26077bc9476ab4aeea9fac4f9be564ad0a18dbb80250cb6ece646` |

文档 / 日志（笔 3 `39769ec`）：

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `docs/stage2d-impl_D8-1_待整理迁移_功能映射.md` | 11623 | `1b01089ac08b7013e3b706be8e2422e9b9279963139bbd0c78fda48226f1b86f` |
| `docs/stage2d-impl_D8-1_待整理迁移_交付说明.md` | 10752 | `99d0bd8006d59878ab79f5b83b0dbfe1af5c51cc8287b0ca6f41c6a7453b0938` |
| `docs/stage2d-impl_D8-1_待整理迁移_Linux_result.txt` | 2813 | `d3e5a6f1d16ca399184facd436b83eaa0f71564448eb0352d4bfdd4347f19042` |
| `docs/stage2d-impl_D8-1_待整理迁移_schema_result.txt` | 99 | `9752c0c7d29e038c5133f9d81d4c113ce5969c96d4a7480d3f3605134edd84f1` |
| `docs/stage2d-impl_D8-1_待整理迁移_full_regression.txt` | 2603 | `c77936412a3ccdbcb7532083ab05455f448fef8ba7af8f624cf56a980bffb195` |
| `docs/stage2d-impl_D8-1_待整理迁移_windows_未运行记录.txt` | 4041 | `41e784db7f70a2e3f2c14239f5b80c2195fe14a572fc65e1b6dd58717e609d5b` |

**6.32.5 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件范围 |
|---|---|---|---|---|
| 基线 | — | `95d041cf26207ec3dfffa2d8cafd89c83a4ffc70` | — | 推送前 origin/main |
| 1 | 源码 | `c0156998886ff143f8acd2f78f68ee835a11723b` | `95d041cf26207ec3dfffa2d8cafd89c83a4ffc70` | 10 个源码文件（服务/视图/ORM/入库/接线/导航） |
| 2 | 测试 | `c8599518241656e9a314d75dc7eea60ea55d22b1` | `c0156998886ff143f8acd2f78f68ee835a11723b` | 3 个测试文件 |
| 3 | 文档 | `39769ec2193e5981a817d2cb755fce2b0fa5dae1` | `c8599518241656e9a314d75dc7eea60ea55d22b1` | 映射表 / 交付说明 / 三份结果日志 / Windows 未运行记录 |
| 4 | 台账回填（本笔） | 提交后生成，不在台账内自引用 | `39769ec2193e5981a817d2cb755fce2b0fa5dae1` | 台账 1 文件 |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径不编码，中文路径段按百分号编码；固定 SHA 核验以 `git show <sha>:<rel>` 字节数与 SHA-256 比对为准。

**6.32.6 边界与未决项（如实记录，不伪成功）**

- 未改 F1–F4、D4–D7 既有安全机制；未放宽授权、审计、一次性许可或 fail-closed；未解除生产门禁。
- 历史既有库新列补全迁移未验证：三列对全新隔离库由 `create_all()` 建出；既有项目老库列补全迁移脚本不在本批验证范围。
- Windows 未运行：全部证据来自 Linux offscreen，不以 Linux 结果替代；既有 Windows 未运行记录继续保留。
- 未接入真实云端操作；缤纷 S3 暂停，不新上传 / 分流 / 迁移 / 自动备份 / 对账修复 / 删除已有对象；旧任务账户 ID 不绕过该策略。
- 高级动作（一键定版 / 拆书 / 同名跨书判定 / 本地记忆 / 页内联编辑 / 破坏性更多操作）列入映射表待后续整合，本批不实现。
- 状态：停在待 ChatGPT 独立复核；不宣布本批 / D8 整体通过，不自行销账 UV-5，不进入第二批，不开始后续功能迁移。

### 6.33 NCM 2.0 D8-1 复核整改 · Schema 13 → 14 缺列真实迁移（待独立复核）

**6.33.1 本轮目标与边界**

复核指出：第一批新增 `book_files / book_versions` 的 `chars / chapter_count / last_chapter` 六列，但 `Database.create_all()` 仅 `Base.metadata.create_all()` 补表并回写版本号，不给既有表加列；schema 测试只验证新建库，未验证真实缺列的旧 Schema 13 库。本轮在固定基线 `dcddc241d6a2edc03972b27549244b56bb8561a3` 上补齐幂等、可重试的缺列 ALTER 迁移。不改 D4–D7 安全机制，不连正式数据库或真实资料，只用隔离 SQLite / 临时目录 / 虚构数据。

**6.33.2 实现要点**

- `db/database.py` 新增 `_COLUMN_ADDITIONS`（表 → {列名: ADD COLUMN DDL}）；列定义与 ORM 兼容：`chars / chapter_count` 为 `INTEGER DEFAULT 0 NOT NULL`，`last_chapter` 为 `VARCHAR(400) DEFAULT '' NOT NULL`。
- `create_all()` 流程：`create_all` 补新表 → `_migrate_column_additions()` 按 inspector 实际列结构逐条 ALTER 缺列 → 二次校验六列全部存在后，才把 `schema_version` 推进到 14。
- 缺列才加、已存在跳过，重复执行幂等；不重建表、不清空数据、不覆盖旧记录；任何 ALTER 抛错或二次校验缺列即抛 `RuntimeError`，版本号不推进，再次启动可安全重试。

**6.33.3 测试与环境**

- 环境：vm Ubuntu 22.04.5；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`。
- schema 定向：`test_schema_migration.py` **14 passed / 0 failed**（2.42s）；既有 10 例保留未改，新增 4 例：旧库数据保留 + 默认值、幂等不加重复列、迁移失败版本不推进 + 重试成功、迁移后 `PendingService.list_pending / list_versions_for` 可读。
- D8-1 定向（pending 服务 + UI + schema）：**41 passed / 0 failed**（5.84s）。
- 全量回归：**1225 passed / 2 skipped / 0 failed**（135.11s）；上一轮 1221 passed / 2 skipped，本轮新增 4 例；2 个 skipped 为既有 Windows 专用用例，非本轮引入。
- 证据边界：旧库由现行 ORM 建表后 DROP 六列、回写版本号构造（伪旧库），非真实历史 Schema 13 结构快照；可证明缺列升级路径补列、保留、默认值、幂等与失败不推进，历史真实 DDL / 约束 / 索引逐列一致性不在覆盖范围。

**6.33.4 交付文件指纹（内容 SHA-256，`git show` HEAD blob 为准）**

源码（笔 1 `1c6a94f`）：

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `src/ncm2/db/database.py` | 7242 | `6e28156f8b59db5f111e20fd9c7ddc5b53f936c8d2153afb446d5f773fe7ee2d` |

测试（笔 2 `6b7a158`）：

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `tests/test_schema_migration.py` | 18928 | `a0ac508d1067544b01a813dc486d84aea85a2a269dd88313a1c16d5c8691117a` |

文档 / 日志（笔 3 `2ff7dbc`，Linux 定向日志 -v 版本随本笔回填）：

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `docs/stage2d-impl_D8-1_复核整改_13to14列迁移交付说明.md` | 5156 | `fca9f23685955a9f7004f86c666198e01a6d51bcbe1277f5d12d4abe4a8ceac1` |
| `docs/stage2d-impl_D8-1_复核整改_13to14迁移_result.txt` | 1729 | `c39dd083f2fde17f005b12977ac7868dda1d176106bbec089758297718c199aa` |
| `docs/stage2d-impl_D8-1_复核整改_13to14迁移_windows_未运行记录.txt` | 3224 | `3586d3d4134380b38e2ad24b330b159da3004fecef2a879b280cff60849cc237` |
| `docs/stage2d-impl_D8-1_待整理迁移_Linux_result.txt` | 4080 | `912fb928581402306a2e64300927ccd9c1c76b284cf764cdf50c51421d8d85db` |
| `docs/stage2d-impl_D8-1_待整理迁移_schema_result.txt` | 99 | `e2560b5e78cdc5c71492f86d68d749610e8335fd3c7e10e872442d4244205d14` |
| `docs/stage2d-impl_D8-1_待整理迁移_full_regression.txt` | 2683 | `d35368f877200e56332c3510d93475a14989048ee0b6fbb915a90cd73b7424a2` |
| `docs/stage2d-impl_D8-1_待整理迁移_功能映射.md` | 11822 | `2ae5c9c50e3fe9610d09c527f000348f904ea10a877e03cf15338ba52b8fd452` |

**6.33.5 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件范围 |
|---|---|---|---|---|
| 基线 | — | `dcddc241d6a2edc03972b27549244b56bb8561a3` | — | 推送前 origin/main |
| 1 | 源码 | `1c6a94fddfbb7135593f7b176e432e9057480c7f` | `dcddc241d6a2edc03972b27549244b56bb8561a3` | `src/ncm2/db/database.py` |
| 2 | 测试 | `6b7a158037cd077088aacbd19f3fcdd29ba1f528` | `1c6a94fddfbb7135593f7b176e432e9057480c7f` | `tests/test_schema_migration.py` |
| 3 | 文档 | `2ff7dbcdf89381fd5600f96670922a1cf7b19cd7` | `6b7a158037cd077088aacbd19f3fcdd29ba1f528` | 整改说明 / 迁移日志 / 映射口径 / 全量日志 / Windows 记录 |
| 4 | 台账回填（本笔） | 提交后生成，不在台账内自引用 | `2ff7dbcdf89381fd5600f96670922a1cf7b19cd7` | 台账 1 文件 + Linux 定向日志 -v 版 |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径不编码，中文路径段按百分号编码；固定 SHA 核验以 `git show <sha>:<rel>` 字节数与 SHA-256 比对为准。

**6.33.6 边界与停止条件**

- 未改 D4–D7 安全机制；未放宽授权、审计、一次性许可或 fail-closed；未连真实云盘、未操作正式数据库与正式资料目录，未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移。
- 迁移只覆盖本批新增六列；其他历史批次表结构差异沿用既有 create_all + DROP 旧表补建口径。
- Windows 未运行：证据均为 Linux offscreen，不以 Linux 结果替代；既有 Windows 未运行记录继续保留。
- 高级动作仍在映射表待后续整合；状态：停在待 ChatGPT 独立复核，不宣布本批 / D8 整体通过，不自行销账 UV-5，不进入 D8-2。

### 6.34 NCM 2.0 D8-2 资料管理核心能力迁入（真实隔离库驱动，待独立复核）

**6.34.1 本轮目标与边界**

复核指出：D8-1 待整理已关闭，本轮把 NCM1 成熟资料列表（LibraryPage）迁入 NCM2，建立真实数据驱动、可筛选 / 排序 / 分页 / 列管理 / 搜索穿透的资料页。固定基线 `6617ce4e8df1a5de5f0a9fabdeed44bfd7bef0b2`；NCM1 参考基线 `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（`_tmp-ncm1-source-audit/`）。先核对两侧实际源码后再实施；不改 D4–D7 安全机制，不连正式库 / 正式资料 / 真实云盘，只用隔离 SQLite、临时目录、虚构数据。

**6.34.2 实现要点**

- `models.LIBRARY_COLUMNS` 固定 13 列（key/label/kind，顺序对齐 NCM1）；`BookSummary` 扩派生字段 `tag_text/chars/size/seq/chapters/sync_status/file_format`，缺省安全值。
- `reader.LibraryReader`：`BookQuery` 扩筛选（tag/file_format/sync_status/字符·大小·条目·版本区间）与排序键；`count()` + `list_page()`（SQL COUNT + LIMIT/OFFSET，先查总数再取当页 ID）；`_aggregate()` 批量按 book_id 聚合 versions/files/links，只取标量统计与路径扩展名，不读正文；`_to_summary()` 组装派生字段；既有 `search()` 兼容保留。
- 新增 `core/ui_state.UiStateStore`：JSON 偏好持久化，读容错、写原子替换；只存界面偏好，不存正文 / 元数据 / 安全决策。
- `LibraryPage` 重写为 13 列 `QTableWidget`：筛选 / 排序 / 分页 / 列显隐 / 拖拽顺序 / 列宽持久化 / `apply_filters` 穿透 / 空态与错误兜底；既有信号与准入按钮保留。
- `MainWindow` 透传 `state_store`，新增 `open_library_with_filters(filters)`；`app.py` 装配 `UiStateStore`（保持原 CRLF 行尾）。
- **本批不新增数据库列、不做 schema 迁移**：13 字段由既有列 + 路径扩展名 + 留痕聚合派生；`schema_version` 保持 14，不改动 D8-1 已通过的 13→14 迁移逻辑。

**6.34.3 测试与环境**

- 环境：vm Ubuntu 22.04.5；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；SQLite 3.49.1；`QT_QPA_PLATFORM=offscreen`。
- D8-2 定向（服务 9 + UI 10）：**19 passed / 0 failed**（3.61s）。
- D8-1 及既有适配回归（pending 服务/UI、schema 迁移、既有 reader、UI 装配、隐私脱敏遍历）：**86 passed / 0 failed**（11.96s）。
- 全量回归：**1244 passed / 2 skipped / 0 failed**（147.17s）；上一轮 1225 passed / 2 skipped，本轮新增 19 例，合计吻合；2 个 skipped 为既有 Windows 专用用例，非本批引入。
- 既有 3 份测试仅随表格接口调整取数方式与桩方法名，断言未删、未放宽。

**6.34.4 交付文件指纹（内容 SHA-256，`git show` HEAD blob 为准）**

源码（笔 1 `b5ae729`）：

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `src/ncm2/library/models.py` | 12349 | `157597cc3be6c7b64074439593f8a712b3a42f959c513b92ab6f1d9969f064df` |
| `src/ncm2/library/reader.py` | 19948 | `4c7437f27bfc98de8ceedb6b76489e0b40dcfa335a3ffb07e45b4c7833a29987` |
| `src/ncm2/core/ui_state.py` | 2068 | `153e15c7476d54999e2f4633257bce260bb5b83ed0629fdcc617b7da3480487d` |
| `src/ncm2/ui/pages/library_page.py` | 21027 | `997c5c11c0506ba648bb719fa496e9b311e7017123aeed27385a2ab3f396b4fb` |
| `src/ncm2/ui/main_window.py` | 17711 | `2b0e9104a89c8efe0e25326ab574907c999c27bbb0341fcfa776d1c83df3a4a9` |
| `src/ncm2/ui/app.py` | 8109 | `322415a55cd7cb39419cf37afd8613b8fbebaf1c86fad4211a7541816c67d8c6` |

测试（笔 2 `c969996`）：

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `tests/test_library_reader_d82.py` | 9152 | `1969a0dce9abf2dfe99a11c8aa85ca04b0c34caabf93a95c8e1ab47fe9d53e62` |
| `tests/test_ui_library_d82.py` | 7610 | `36718ed7a67568af8aafc55648724ea30d1f081069a0998173fae080138af64c` |
| `tests/test_ui_app.py` | 3943 | `9861dbcd3cee5b80f717f9b26e7d06cba76aaee4b4e5334665053da815de7203` |
| `tests/test_d6_d_ui_presentation.py` | 14138 | `d57bcadc15edf8e5701dbdc741481bcc08794efdfdce15ea7fe3cc9b8c8b826b` |
| `tests/test_d6_d_privacy_leak_closure.py` | 19668 | `5df3aab0c79fb081f551571518711be0d20c00d9d852f3cd91ec8628df5073bd` |

文档 / 日志（笔 3 `3bb944e`）：

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `docs/stage2d-impl_D8-2_资料管理_交付说明.md` | 12546 | `f2b58b4b0912c08dc402086a4971ce8a234afb715698658eca35f374932df69d` |
| `docs/stage2d-impl_D8-2_资料管理_功能映射.md` | 15564 | `13f6503256e343527b6824a01526984039f491ac33e2add206efebb254bce18c` |
| `docs/stage2d-impl_D8-2_资料管理_Linux定向_result.txt` | 2052 | `ea204c401fba8a6f28a5c03000f55643bf1404f7ed8c1db7eaed061031224a3a` |
| `docs/stage2d-impl_D8-2_资料管理_full_regression.txt` | 2683 | `f159b3cc447c8c60e7a359c44a8136ea2163481d77bda4f2975cffff13632961` |
| `docs/stage2d-impl_D8-2_资料管理_windows_未运行记录.txt` | 4171 | `4f8bb97d757376324c0eb8bd11e58ac791e1116af26181692c549d6d207e76ef` |

**6.34.5 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件范围 |
|---|---|---|---|---|
| 基线 | — | `6617ce4e8df1a5de5f0a9fabdeed44bfd7bef0b2` | — | 推送前 origin/main |
| 1 | 源码 | `b5ae72916cd79e1b85df5dc5ffe0c05183936ec3` | `6617ce4e8df1a5de5f0a9fabdeed44bfd7bef0b2` | 6 个源码文件 |
| 2 | 测试 | `c96999680df02cc198d5c59125e768821fa536b8` | `b5ae72916cd79e1b85df5dc5ffe0c05183936ec3` | 2 个新增测试 + 3 个既有适配测试 |
| 3 | 文档 | `3bb944e28882f97d21489d90476a6b284323e725` | `c96999680df02cc198d5c59125e768821fa536b8` | 交付说明 / 功能映射 / 定向与全量日志 / Windows 记录 |
| 4 | 台账回填（本笔） | 提交后生成，不在台账内自引用 | `3bb944e28882f97d21489d90476a6b284323e725` | 台账 1 文件 |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径不编码，中文路径段按百分号编码；固定 SHA 核验以 `git show <sha>:<rel>` 字节数与 SHA-256 比对为准。

**6.34.6 不兼容 / 边界与停止条件**

- 不兼容：`seq` 在 NCM2 为版本条目数，非 NCM1 `update_seq` 更号；同步状态仅映射既有身份关联留痕，不代表云端 / 备份实际到位；格式由路径扩展名派生；完成状态词表沿用既有「已完结/未完结/未知」。
- 部分实现：统计数字点击穿透的窗口接口就绪并测试，但现有导航无统计卡片挂载点；区间筛选服务层支持、工具栏控件未铺；大数据量分页未压测。
- 本批未迁入：重复查重、四项高级版本动作、导入、广告清洗、批量写操作、真实云端操作。缤纷 S3 继续暂停，当前阶段新上传只走小蓝云盘，本批不触发真实云端。
- 未改 D4–D7 安全机制；未放宽授权、审计、一次性许可或 fail-closed；未连真实云盘、未操作正式数据库与正式资料目录。
- Windows 未运行：证据均为 Linux offscreen，不以 Linux 结果替代；既有 Windows 未运行记录继续保留。
- 状态：停在待 ChatGPT 独立复核，不宣布本批 / D8 整体通过，不自行销账 UV-5，不进入 D8-3。

### 6.35 NCM 2.0 D8-2 复核整改 R1：聚合口径一致性与统计穿透（待独立复核）

**6.35.1 本轮目标与边界**

复核指出两项缺陷：① chars / size / chapters 在展示（`_aggregate` 取 CURRENT）、SQL 区间筛选、SQL 排序（`_version_max` 取历史最大值）三处口径不一致；② `statistics()` 服务方法既有但 UI 无可点击入口。固定基线 `6a87c1b662e3997114b05940ce55b4334437c7bd`（推送前 origin/main）。只修本轮两项；不改 D4–D7 安全机制，不改 D8-1 Schema 13→14 迁移，不连正式库 / 正式资料 / 真实云盘，只用隔离 SQLite、临时目录、虚构数据。

**6.35.2 实现要点**

- 统一口径：chars / size / chapters 取值顺序 ① current 版本行 → ② 无 current 回退最新观测版本（`created_at`、`version_id` 降序首条）→ ③ 文件留痕首条 → ④ 0。SQL 层 `_current_value(col, fallback_file_col)` 标量子查询 `coalesce(current, latest, file_sub, 0)`；筛选与排序表达式同口径；Python 层 `_aggregate` 回退 latest 同排序。
- `seq` 口径不变：仍为版本条目数（`_version_count()`），不伪称 NCM1 `update_seq`；不删历史版本记录、不改用户既有版本决策。
- `statistics()` by_rating 对空 rating 归一到 0（空值兜底不崩）；不伪造统计值。
- 资料页顶部新增统计 chips 条：数据全部来自真实 `statistics()`；维度全部 / 完成状态 / 星级 / 来源平台；点击 chip 调 `apply_filters()` 套用条件进入对应分页结果；统计读取失败单独兜底；隐私模式平台名脱敏、计数不显明文；`refresh()` 先重算统计。未新增独立统计首页 / 仪表盘，未改既有一级导航索引。

**6.35.3 测试与环境**

- 环境：vm Ubuntu 22.04.5；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；SQLite 3.49.1；`QT_QPA_PLATFORM=offscreen`。
- D8-2 定向（reader 14 + UI 16）：**30 passed / 0 failed**（4.79s）。
- D8-1 迁移 / 待整理回归：**41 passed / 0 failed**（6.64s）。
- 既有 reader / UI 装配 / 隐私脱敏适配回归：**45 passed / 0 failed**（5.99s）。
- 全量回归：**1255 passed / 2 skipped / 0 failed**（140.36s）；上一轮 D8-2 交付 1244 passed / 2 skipped，本轮新增 11 例（reader 5 + UI 6），合计吻合；2 个 skipped 为既有 Windows 专用用例，非本轮引入。
- 口径一致性覆盖：当前版本压过更大历史版本（展示 + 区间筛选 + 升降序）；无 current 回退最新观测版本（展示 + 筛选 + 排序）；三字段升降序按当前值；跨分页排序稳定无重复无遗漏。

**6.35.4 交付文件指纹（内容 SHA-256，`git show` HEAD blob 为准）**

源码（笔 1 `9c4408b`）：

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `src/ncm2/library/reader.py` | 21661 | `19f8fdb2527ef98835534e73ad0cba2bff2657f4ce653d5cd084cc9b0f70a49d` |
| `src/ncm2/ui/pages/library_page.py` | 22991 | `870ccde6d6255ab6bc92f19f5c015321bca08ca658221765584f16f1b62517c1` |

测试（笔 2 `bbaf3ab`）：

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `tests/test_library_reader_d82.py` | 16054 | `b88332d454ea2bd5bd54eac18d018708033af7b006bf5d81e19cba11fc02e546` |
| `tests/test_ui_library_d82.py` | 10271 | `d658f960bf4a23ae5312f24adb984553cd1bffd1cde3ec702e0e536811da636b` |

文档 / 日志（笔 3 `6a452a4`，笔 5 日志 / 说明随最终回归刷新）：

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `docs/stage2d-impl_D8-2-R1_聚合口径与统计穿透_交付说明.md` | 9550 | `30c062c70e16143f5343f9ece2904fa3b84c39afe957a66d8696b9e324c6e290` |
| `docs/stage2d-impl_D8-2-R1_聚合口径与统计穿透_Linux定向_result.txt` | 3030 | `a47f7152321d1070f622640003c1178c6a82a431ecff860fd71d14e7f0cd5ee7` |
| `docs/stage2d-impl_D8-2-R1_聚合口径与统计穿透_full_regression.txt` | 2683 | `ea70a6ee9bb15523780117c205e80868ae212b38bb2242f538358dfacab8467e` |
| `docs/stage2d-impl_D8-2-R1_聚合口径与统计穿透_windows_未运行记录.txt` | 3990 | `50842c9eb6cbc022b7783724be8a3de9695922b3ecfde2bbc8489cca1c5a769e` |

**6.35.5 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件范围 |
|---|---|---|---|---|
| 基线 | — | `6a87c1b662e3997114b05940ce55b4334437c7bd` | `3bb944e28882f97d21489d90476a6b284323e725` | 推送前 origin/main |
| 1 | 源码 | `9c4408b8aa9cefc18fc555d9928c5393ad5ae708` | `6a87c1b662e3997114b05940ce55b4334437c7bd` | reader.py / library_page.py |
| 2 | 测试 | `bbaf3ab793a7f374c46695a25d22180229a2412f` | `9c4408b8aa9cefc18fc555d9928c5393ad5ae708` | 两份 D8-2 测试 |
| 3 | 文档 | `6a452a49d635546b3d4f535da53b3a4165e645ed` | `bbaf3ab793a7f374c46695a25d22180229a2412f` | 交付说明 / 定向与全量日志 / Windows 记录 |
| 4 | 台账回填 | `7ad7c064a318dc85277bbcfd8f8ec71ed0eb0022` | `6a452a49d635546b3d4f535da53b3a4165e645ed` | 台账 1 文件 |
| 5 | 测试（补未知态穿透） | `f77c05f7658db7a810f437b741326f514411cd88` | `7ad7c064a318dc85277bbcfd8f8ec71ed0eb0022` | test_ui_library_d82.py |
| 6 | 文档（刷新回归数字） | `8f72d549fd6b0f1b37a554b442eb455f90b8f0e7` | `f77c05f7658db7a810f437b741326f514411cd88` | 交付说明 / 定向与全量日志 |
| 7 | 台账回填（本笔） | 提交后生成，不在台账内自引用 | `8f72d549fd6b0f1b37a554b442eb455f90b8f0e7` | 台账 1 文件 |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径不编码，中文路径段按百分号编码；固定 SHA 核验以 `git show <sha>:<rel>` 字节数与 SHA-256 比对为准。

**6.35.6 未实现 / 边界与停止条件**

- 统计维度仅覆盖 total / 完成状态 / 星级 / 来源平台；标签、格式、同步状态当前无聚合来源，未造统计 chip，列入后续项。
- 统计入口挂在资料页顶部 chips；NCM2 无独立统计首页，未新增导航页。区间筛选工具栏控件、大数据量分页压测仍为后续项（沿用上一轮边界）。
- 本批未迁入：重复查重、四项高级版本动作、导入、广告清洗、批量写操作、真实云端操作。缤纷 S3 继续暂停；当前阶段新上传只走小蓝云盘，本轮不触发真实云端。
- 未改 D4–D7 安全机制；未放宽授权、审计、一次性许可或 fail-closed；未连真实云盘、未操作正式数据库与正式资料目录。
- Windows 未运行：证据均为 Linux offscreen，不以 Linux 结果替代；既有 Windows 未运行记录继续保留。
- 状态：停在待 ChatGPT 独立复核，不宣布本批 / D8 整体通过，不自行销账 UV-5，不进入 D8-3。

### 6.36 NCM 2.0 D8-2 R1 最终复核：聚合回退选择顺序确定化（待独立复核）

**6.36.1 本轮目标与边界**

复核指出：聚合回退的多条候选记录选择次序不确定——SQL 子查询与 Python 聚合均存在无 `ORDER BY` 的取首条，依赖数据库未声明顺序。任务书固定基线 `4befdf4cbb18590f06e258ebd5a78c2bbff0fe6f`；其间并入只读调研笔 `a183f7c21bc0866f281d87521f03b0536e097bd5`（仅一份调研报告 md，不含源码 / 测试改动），本轮实际父提交为该笔。本轮只修选择确定性，不扩展功能；不改 D4–D7 安全机制，不改 D8-1 Schema 13→14 迁移，不连正式库 / 正式资料 / 真实云盘。

**6.36.2 定序规则（SQL 与 Python 同一套）**

- **多条 CURRENT 版本**：按 `created_at` 降序、`version_id` 降序取首条；仅在展示 / 取值上定序，不回写、不改写既有版本状态、历史记录与用户决定。
- **多条文件留痕**：按 `created_at` 降序、`file_id` 降序取首条；`created_at` 相同时以 `file_id` 兜底。
- **latest 回退**：沿用 `created_at` 降序、`version_id` 降序首条。
- SQL `_current_value()` 三层子查询（current / latest / file_sub）均带上述稳定 `ORDER BY`；Python `_aggregate()` 版本行、文件留痕按同一倒序取首条；两侧规则一致，不依赖未声明顺序。

**6.36.3 测试与环境**

- 环境：vm Ubuntu 22.04.5；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；SQLite 3.49.1；`QT_QPA_PLATFORM=offscreen`。
- D8-2 定向（reader 17 + UI 16）：**33 passed / 0 failed**（4.93s）。
- D8-1 迁移 / 待整理 + 既有 reader / UI 装配 / 隐私脱敏适配回归：**86 passed / 0 failed**（11.29s）。
- 全量回归：**1258 passed / 2 skipped / 0 failed**（141.32s）；2 个 skipped 为既有 Windows 专用用例，非本轮引入。
- 新增定序用例：无版本记录多文件留痕取较新文件（展示 + 筛选 + 排序）；多条 CURRENT 取较新版本（展示 + 筛选 + 排序）；文件留痕同刻按 file_id 兜底；重复查询结果一致。历史版本优先、无 current 回退、三字段升降序、跨分页稳定等既有用例全部保留未删。

**6.36.4 交付文件指纹（内容 SHA-256，`git show` HEAD blob 为准）**

源码（笔 1 `c378965`）：

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `src/ncm2/library/reader.py` | 22765 | `c388facd2c9505877bbfc7bbf4b12df5ff560116f25874cb32be815ac55f3679` |
| `src/ncm2/ui/pages/library_page.py` | 22991 | `870ccde6d6255ab6bc92f19f5c015321bca08ca658221765584f16f1b62517c1`（本轮未改） |

测试（笔 2 `b4e737b`）：

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `tests/test_library_reader_d82.py` | 20145 | `703cbac2ff5214dd2b8e72ddc10a8b74aa5f3184fb683efab4e20aba38c70a6d` |
| `tests/test_ui_library_d82.py` | 10271 | `d658f960bf4a23ae5312f24adb984553cd1bffd1cde3ec702e0e536811da636b`（本轮未改） |

文档 / 日志（笔 3 `54ff4a2`）：

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `docs/stage2d-impl_D8-2-R1_聚合口径与统计穿透_交付说明.md` | 10335 | `6007ea2cc0d24b4937eebcb82ac4790c5c2b19773e6b93d53cab17ea9861de4b` |
| `docs/stage2d-impl_D8-2-R1_聚合口径与统计穿透_Linux定向_result.txt` | 3301 | `6c38f063bc0b59a58e2ca474149dd484c7a68f8e4927f82f710517bc70c9ddab` |
| `docs/stage2d-impl_D8-2-R1_聚合口径与统计穿透_full_regression.txt` | 2683 | `5266105c2454fcc034e7f6882b9820f92e7835bdce3288fce122aa2544d14ce0` |
| `docs/stage2d-impl_D8-2-R1_聚合口径与统计穿透_windows_未运行记录.txt` | 4225 | `abce74e27a6dee1cedbb73a1974640dbc577e147801eaba731c4722aa56944e9` |

**6.36.5 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件范围 |
|---|---|---|---|---|
| 基线 | — | `4befdf4cbb18590f06e258ebd5a78c2bbff0fe6f` | `8f72d549fd6b0f1b37a554b442eb455f90b8f0e7` | 任务书固定基线 |
| 并入只读调研 | 文档 | `a183f7c21bc0866f281d87521f03b0536e097bd5` | `4befdf4cbb18590f06e258ebd5a78c2bbff0fe6f` | BookOrbit 调研报告 1 份（无源码改动） |
| 1 | 源码 | `c378965b0e8ef092a5db2d47be91b6a647e8f060` | `a183f7c21bc0866f281d87521f03b0536e097bd5` | reader.py |
| 2 | 测试 | `b4e737bcacc288b99ab9969426ef2b8d718f7dec` | `c378965b0e8ef092a5db2d47be91b6a647e8f060` | test_library_reader_d82.py |
| 3 | 文档 | `54ff4a2099913427f1d881d1da8490c80488b42a` | `b4e737bcacc288b99ab9969426ef2b8d718f7dec` | 交付说明 / 定向与全量日志 / Windows 记录 |
| 4 | 台账回填（本笔） | 提交后生成，不在台账内自引用 | `54ff4a2099913427f1d881d1da8490c80488b42a` | 台账 1 文件 |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径不编码，中文路径段按百分号编码；固定 SHA 核验以 `git show <sha>:<rel>` 字节数与 SHA-256 比对为准。

**6.36.6 未实现 / 边界与停止条件**

- 本轮仅收敛聚合回退选择次序，未新增功能、未改字段语义；`seq` 仍为版本条目数。
- 未迁入重复查重、四项高级版本动作、导入、广告清洗、批量写操作、真实云端操作。缤纷 S3 继续暂停；当前阶段新上传只走小蓝云盘，本轮不触发真实云端。
- 未改 D4–D7 安全机制；未放宽授权、审计、一次性许可或 fail-closed；未连真实云盘、未操作正式数据库与正式资料目录。
- Windows 未运行：证据均为 Linux offscreen，不以 Linux 结果替代；既有 Windows 未运行记录继续保留。
- 状态：停在待 ChatGPT 最终复核，不宣布本批 / D8 整体通过，不自行销账 UV-5，不进入 D8-3。

### 6.37 NCM 2.0 D8-3 / C1：本地导入页迁入（待独立复核）

**6.37.1 本轮目标与边界**

D8-3 范围梳理通过独立审核后，首批仅实施 C1：把 NCM1 导入页在本地导入范围内的既有能力迁入 NCM2，复用既有 `IngestService` / `import-books` 调度链路与任务中心，不另造后台。任务书固定基线 `199332bb79d08146d2913588159dda91d12e3cf1`；其间并入 8 笔只读 BookOrbit 调研文档（`c06f6a0`…`9e46b82`，不含源码 / 测试改动），本轮实际父提交为 `9e46b82`。本批只做 C1，不启动 C2（规则词库）、C3（云端 / 批量动作分组）、D11（查重分组对照）；不改 D4–D7 安全机制，不改 D8-1 Schema 13→14 迁移，不连正式库 / 正式资料 / 真实云盘。

**6.37.2 迁移范围与口径**

- **已迁入**：文件多选导入（`.txt / .zip`）；文件夹递归导入；打开本地资料目录（只读浏览）；最近导入任务表（任务中心按 `import-books` 过滤，时间 / 状态 / 说明 / 进度）；批次结果按真实条目状态分组只读回看；重复提交幂等；进度展示；隐私脱敏；刷新不写库。
- **暂缓**：监控目录 watcher（增 / 移除 / 立即扫描 / 强制重导入 / 启用开关）——后台自动扫描线程未接入，是否夹带云端触发待核实。
- **明确不支持及原因**：按包正则导入（规则 / 识别链路，归 C2 后续）；百度分享 / 百度账号（独立历史例外通道，办公默认禁止）；RAR / 7z / iso / tar / gz / bz2 / xz、EPUB / MOBI / PDF / AZW（对应解压 / 解析后端未通过安全校验，维持 unsupported）。
- **状态来源**：成功 / 待确认 / 重复 / 跳过 / 不支持 / 待复核 / 失败等分组与条目明细全部来自 `task_results.detail_json` 真实落库记录，UI 不补造分组、状态或统计值。
- **生产绑定**：挂账①未接通（ModeRegistry / 上下文 / PolicyGate 生产链未装配 + 新入库对象授权快照模型未定型）；生产形态（`grant_tasks` 非 None）fail-closed，不在无授权绑定下创建入库任务；隔离旧链仅用于隔离测试。

**6.37.3 测试与环境**

- 环境：vm Ubuntu 22.04.5；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；SQLite 3.49.1；`QT_QPA_PLATFORM=offscreen`。
- 定向组（C1 新测试 + 既有 ingest / UI 既有适配回归）：**150 passed / 0 failed**（27.02s）。
- 全量回归：**1269 passed / 2 skipped / 0 failed**（233.49s）；2 个 skipped 为既有 Windows 专用路径用例，非本轮引入。
- 新增 `test_ui_import_d83.py` 11 例：单文件 / 多文件 / 文件夹、ZIP 受理与穿越成员拒绝、不支持格式留痕不入库、重复提交幂等、结果回看分组与真实报告一致、空记录兜底、生产绑定缺失 fail-closed、隐私脱敏、刷新不写库。既有 ingest / UI 用例未删；`test_ui_app.py` / `test_ui_b5.py` 仅随新增导入页更新导航项数量与顺序，断言未删 / 未放宽。
- 本批无 schema 变更，`schema_version` 保持 14。

**6.37.4 交付文件指纹（内容 SHA-256，`git show` 对应提交 blob 为准）**

源码（笔 1 `ffdbb94`）：

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `src/ncm2/ui/pages/import_page.py` | 13587 | `9b6c72427f7a953e65fcef56eb9d868b7194426c1cb85a96a86e547ac9f3dbe2` |
| `src/ncm2/library/tasks_reader.py` | 3061 | `c24b15648f4f9c03d7b9eb18e29256b68347277916eec5e445b007a1e008a12c` |
| `src/ncm2/library/ingest/handler.py` | 3772 | `520cf1c0c04cacb8741bc0a993fec496b3f48afca10ffee2838414fda2f4a437` |
| `src/ncm2/ui/main_window.py` | 18391 | `9a4251bb9f0d44919b864bc1dccaaccd4b8b9810bb0d6851e834468a7ac6e482` |
| `src/ncm2/ui/pages/__init__.py` | 363 | `2bbcb44ba0040fe119df7f8e2a47438ff51dad1a13e9bfc2e932c1e52498d83d` |
| `src/ncm2/ui/app.py` | 8147 | `e8ed8b6c755b6dae51582e7b128cab8439cab7b8b080bc7034f1b53eaa45c57e` |

测试（笔 2 `f688731`）：

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `tests/test_ui_import_d83.py` | 12132 | `202b0f2e8f7bf740d5ef6b6df10bb2e88c1376ca8d8a89dcebaca3f325dbcb1f` |
| `tests/test_ui_app.py` | 4061 | `646c9d0a7e99b3aeafe1b014a6a4ca26d8e33bb59f2d4b55aeb8f5285dfec9d7` |
| `tests/test_ui_b5.py` | 5485 | `e890f7bdd59d22e03d85ecfe0c36b638897a9fee3584c49c4be4f4abe639ffce` |

文档 / 日志（笔 3 `271c444`）：

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `docs/stage2d-impl_D8-3-C1_本地导入_交付说明.md` | 8650 | `bb2bc0597fb9c7da9fa46cadad8b7ba10aab8ad37c9c914bced75dd409a951e5` |
| `docs/stage2d-impl_D8-3-C1_本地导入_功能映射.md` | 7072 | `b190a78b48d6838dfdc22b7887e1df5efc3611ab21db3dc9db1df9161d8bf43b` |
| `docs/stage2d-impl_D8-3-C1_本地导入_Linux定向_result.txt` | 14180 | `61cf3c6fd87642e6d7c7c02321e7eb0deb0a4d5a64b14c8c6593a2417eb62c8a` |
| `docs/stage2d-impl_D8-3-C1_本地导入_full_regression.txt` | 2683 | `2dd65524a3ffbb5b4b50eabb8533467c091a213cba582ed5bcd09b7e566fda62` |
| `docs/stage2d-impl_D8-3-C1_本地导入_windows_未运行记录.txt` | 4439 | `d70ec6c36b9cc7062cf46e75a43eacc56d0f51287865a16a49ff32d0150c2c55` |

**6.37.5 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件范围 |
|---|---|---|---|---|
| 基线 | — | `199332bb79d08146d2913588159dda91d12e3cf1` | `72942e03c41de38b3cd16ba02e6b40170bbc2953` | 任务书固定基线 |
| 并入只读调研 | 文档 | `9e46b820071a07ca274501acf657b8ffe8b75934` | `1d648a2…`（8 笔 research 文档链尾） | BookOrbit 调研报告，无源码 / 测试改动 |
| 1 | 源码 | `ffdbb94c002b6b07b19c8a518ce6199d4d0a5d90` | `9e46b820071a07ca274501acf657b8ffe8b75934` | 6 个源码文件 |
| 2 | 测试 | `f6887317e504800d8b8d061b397924d781ee740f` | `ffdbb94c002b6b07b19c8a518ce6199d4d0a5d90` | 3 个测试文件 |
| 3 | 文档 | `271c444804d0a0cf4d0168166fcc380324964be9` | `f6887317e504800d8b8d061b397924d781ee740f` | 交付说明 / 功能映射 / 定向与全量日志 / Windows 记录 |
| 4 | 台账回填 | `b693cc353df3ba3cc72bfd1efd03cb69ea42318c` | `271c444804d0a0cf4d0168166fcc380324964be9` | 台账 1 文件 |
| 5 | Raw 核验记录 | `9bc822b68bb8dfef3ca7eb75982f9343ea52846c` | `b693cc353df3ba3cc72bfd1efd03cb69ea42318c` | 核验记录 1 文件（14/14 PASS） |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径不编码，中文路径段按百分号编码；固定 SHA 核验以 `git show <sha>:<rel>` 字节数与 SHA-256 比对为准。核验记录文档自身哈希不回填台账。

**6.37.6 未实现 / 边界与停止条件**

- 未迁入重复查重（D11）、四项高级版本动作、广告清洗与规则词库（C2）、批量写操作与云端动作分组（C3）；本批不新增自动清洗、自动查重、自动批量修改，不新增云端上传 / 下载 / 删除 / 覆盖 / 迁移 / MOVE。
- 未通过安全校验的解压 / 解析后端（RAR / 7z / tar / gz / EPUB / MOBI / PDF / AZW）维持 unsupported，待后续批次安全校验通过后再接。
- 未改 D4–D7 安全机制；未放宽授权、审计、一次性许可或 fail-closed；未解除生产门禁；未连真实云盘、未操作正式数据库与正式资料目录。
- Windows 未运行：证据均为 Linux offscreen，不以 Linux 结果替代；既有 Windows 未运行记录继续保留。
- 缤纷 S3 继续暂停（不上传 / 不分流 / 不迁移 / 不对账修复 / 不删已有对象），本批不触发真实云端操作。
- 状态：停在待 ChatGPT 独立复核，不宣布本批 / D8-3 整体通过，不自行销账挂账①，不进入 C2 / C3 / D11。

### 6.38 NCM 2.0 D8-3 / C1 R1：未知状态完整展示与最近任务确定化（ChatGPT 独立复核通过，2026-12-25）

**6.38.1 本轮目标与边界**

C1 复核指出两项缺陷：① 结果回看只遍历固定已知状态顺序，未知真实状态被静默隐藏；② “看上一批结果”取 `tasks[-1]`，仓储仅按 `created_at` 升序、无次排序键，同刻任务次序不确定。任务书固定基线 `227cc6b39fc6f6e2f2fe4752ecea8f86d7a221c6`（C1 交付 HEAD）。主体实现保留，不推倒重做；本轮只修这两项，不扩展功能；不改 D4–D7 安全机制，不改 D8-1 Schema 13→14 迁移，不改 D8-2 已验收成果，不连正式库 / 正式资料 / 真实云盘。

**6.38.2 整改要点**

- **未知状态展示**：已知状态按 `_GROUP_ORDER` 既有顺序；未知真实状态按首次出现顺序追加，分组头保留原始状态值与真实数量，条目按真实记录展示；不映射为成功 / 失败等已知状态，不补造记录或状态；隐私模式继续对名称 / 标题 / 作者 / 原因脱敏。
- **最近任务确定化**：导入页侧 `_ordered_tasks()` 按 `(created_at, task_id)` 稳定排序，同刻以 `task_id` 兜底；任务表展示与回看选择共用同一排序；未改动仓储全局业务排序；最新任务无终态结果时不回退更早批次，不误显其他结果。

**6.38.3 测试与环境**

- 环境：vm Ubuntu 22.04.5；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；SQLite 3.49.1；`QT_QPA_PLATFORM=offscreen`。
- 定向组：**154 passed / 0 failed**（27.58s；较 C1 的 150 新增 4 例）。
- 全量回归：**1273 passed / 2 skipped / 0 failed**（230.65s；较 C1 的 1269 新增 4 例）；2 个 skipped 为既有 Windows 专用用例，非本轮引入。
- 新增 4 例：未知状态原样展示（原始值 / 条目 / 已知标签在前 / 未并入已知计数）；未知状态隐私脱敏；最近任务无结果不回退；同刻任务重复查询一致、按 task_id 兜底。既有 11 例全部保留未删。
- 本轮无 schema 变更，`schema_version` 保持 14。

**6.38.4 交付文件指纹（内容 SHA-256，`git show` 对应提交 blob 为准）**

源码（笔 1 `a3d0caa`）：

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `src/ncm2/ui/pages/import_page.py` | 14857 | `dc0627976bc136f39482f622587d92e78132648f4a9b461db858ab45ff955278` |

测试（笔 2 `fac4559`）：

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `tests/test_ui_import_d83.py` | 17087 | `13a238275d6f2a006ece329f22e3b0435b2563dda5d27180108e70a59b126fea` |

文档 / 日志（笔 3 `1aafdf8`）：

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `docs/stage2d-impl_D8-3-C1-R1_未知状态与最近任务确定化_交付说明.md` | 6231 | `d1a0af42ae2e557fb14cb207679beefd8457d35fe02bbcc398f37edc65ee00b8` |
| `docs/stage2d-impl_D8-3-C1-R1_未知状态与最近任务确定化_Linux定向_result.txt` | 14523 | `fa641d21b926e9df8103d28fb143dc40d44fabf3ff5b8014e34b99aae728fb98` |
| `docs/stage2d-impl_D8-3-C1-R1_未知状态与最近任务确定化_full_regression.txt` | 2683 | `ac8c5c512641f94ca58395bbffe9521b8f3c3457e193bdd5fcefb9890f7bad67` |
| `docs/stage2d-impl_D8-3-C1-R1_未知状态与最近任务确定化_windows_未运行记录.txt` | 3649 | `a59156f4df7bbda365b7e376b54bf69c8e529745b1905e777d68e80d6b1511fd` |

**6.38.5 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件范围 |
|---|---|---|---|---|
| 基线 | — | `227cc6b39fc6f6e2f2fe4752ecea8f86d7a221c6` | `9bc822b68bb8dfef3ca7eb75982f9343ea52846c` | C1 交付 HEAD |
| 1 | 源码 | `a3d0caa0f40192f8f7c0bde40024f65d20760225` | `227cc6b39fc6f6e2f2fe4752ecea8f86d7a221c6` | import_page.py |
| 2 | 测试 | `fac4559dafceff17ade974f95c6ec3b969ae8955` | `a3d0caa0f40192f8f7c0bde40024f65d20760225` | test_ui_import_d83.py |
| 3 | 文档 | `1aafdf88eb603dd0a0340d7c8cbf152eff955041` | `fac4559dafceff17ade974f95c6ec3b969ae8955` | 交付说明 / 定向与全量日志 / Windows 记录 |
| 4 | 台账回填 | `e619e3108b12f2f3d6695c7b706e9cad25fca408` | `1aafdf88eb603dd0a0340d7c8cbf152eff955041` | 台账 1 文件 |
| 5 | Raw 核验记录 | `920a3bdeca07d65135adb94f855427891aec8ce9` | `e619e3108b12f2f3d6695c7b706e9cad25fca408` | 核验记录 1 文件（6/6 PASS） |
| 6 | 台账补链 | `3cf7173d3b54394927980d3cfde7fcb2e0fda115` | `920a3bdeca07d65135adb94f855427891aec8ce9` | 台账 1 文件（回填笔 4/5 SHA） |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径不编码，中文路径段按百分号编码；固定 SHA 核验以 `git show <sha>:<rel>` 字节数与 SHA-256 比对为准。核验记录文档自身哈希不回填台账。

**6.38.6 未实现 / 边界与停止条件**

- 未接通挂账①生产授权绑定；生产形态仍 fail-closed。RAR / 7z / tar / gz / EPUB / MOBI / PDF / AZW 维持 unsupported。
- 未迁入重复查重（D11）、四项高级版本动作、广告清洗与规则词库（C2）、批量写操作与云端动作分组（C3）；未新增自动清洗 / 自动查重 / 自动批量修改，未新增云端上传 / 下载 / 删除 / 覆盖 / 迁移 / MOVE。
- 未改 D4–D7 安全机制；未放宽授权、审计、一次性许可或 fail-closed；未解除生产门禁；未连真实云盘、未操作正式数据库与正式资料目录。
- Windows 未运行：证据均为 Linux offscreen，不以 Linux 结果替代；既有 Windows 未运行记录继续保留。
- 缤纷 S3 继续暂停（不上传 / 不分流 / 不迁移 / 不对账修复 / 不删已有对象），本批不触发真实云端操作。
- 状态：D8-3 / C1 R1 已经 ChatGPT 独立复核通过（见 6.38.7）；不宣布 D8-3 / NCM 2.0 整体通过，不自行销账挂账①，不进入 C2 / C3 / D11。

**6.38.7 复核结论与销账状态**

- 复核结论：D8-3 / C1 R1 已经 ChatGPT 独立复核通过；通过日期 **2026-12-25**；复核通过时最终 HEAD **`3cf7173d3b54394927980d3cfde7fcb2e0fda115`**。
- 本批交付记录、六笔提交链（含笔 6 台账补链）、定向 154 passed / 全量 1273 passed 与 Raw 核验 6/6 PASS 原始证据保留不改写、不覆盖。
- 以下事项继续保留、未销账，不随本批通过一并关闭：
  - **挂账①生产授权绑定未接通**：生产形态继续 fail-closed，不在无授权绑定下创建入库任务。
  - **Windows 尚未运行**：现有证据均为 Linux offscreen，Linux 测试不能替代 Windows 验证；Windows 未运行记录继续保留。
  - **RAR / 7z / EPUB 等继续 unsupported**：在安全校验另行通过前不接通对应后端。
  - **缤纷 S3 继续暂停**：不恢复上传、分流、迁移、对账修复或删除已有对象。
- 边界：本轮仅做台账 / 进度记录收尾，未改业务源码、测试与既有交付证据；未启动 C2 / C3 / D11，未扩大 D8-3 范围，不将 D8-3 或 NCM 2.0 标记为整体完成。

### 6.39 NCM 2.0 D8-4 全量迁移矩阵核对 · 缺口清单与下一批候选规划（纯盘点 / 规划，待独立复核）

**6.39.1 本轮目标与边界**

承接 D8-1、D8-2、D8-3/C1 已关闭结论，本轮只做全量功能迁移矩阵核对、缺口对照、依赖梳理与下一批候选规划，**不写业务代码、不启动实现、不改既有提交**。以 NCM 1.0 v0.4.207（固定 SHA `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`）实际源码为基线，逐项对照 NCM 2.0 当前真实源码 `src/ncm2/` 与已验收交付记录，按六档分级（S1 已迁入·有证据 / S2 已实现·未充分验证 / S3 仅 UI·占位 / S4 尚未迁入 / S5 暂缓 / S6 明确不支持）。已结束的 BookOrbit 专项研究作为设计参考纳入同一矩阵与规划，不另开独立项目，不引入其源码 / 组件，不缩减 NCM 1.0 既定替代范围。

**6.39.2 盘点范围与方法**

- 对照既有总迁移矩阵（`NCM2.0_新旧功能映射表.md`，沿用 P01–P14 / D1–D18 / A01–A22 / H01–H16 / B01–B06 + 表映射 + 模块域编号），在主表上刷新六档状态、落点、证据、遗留、依赖与建议批次，未另建重复台账。
- 缺口清单、依赖关系、下一批候选（优先级 / 实施边界 / 隔离测试要求 / 安全门禁）与证据索引见规划文档；BookOrbit 借鉴逐项对照 NCM1 / NCM2 现状，区分「已有对应·不重复规划」「NCM1 既有功能待迁缺口」「借鉴增量·纳入待迁移」「仅研究 / 明确不采用」。
- 未验证 / 占位 / 仅界面功能不标 S1；未在隔离环境实测的旧版行为标【待核实】。

**6.39.3 测试与环境**

- 本轮为纯文档盘点与规划，**未跑业务回归**；无 schema 变更，`schema_version` 保持 14；既有全量回归基线 1273 passed / 2 skipped / 0 failed 以 6.38.3 为准，本轮不重复计数。
- 环境：vm Ubuntu 22.04.5；Python 3.12.11；隔离库原型；`QT_QPA_PLATFORM=offscreen`。Linux offscreen 结果不能替代 Windows 验证。

**6.39.4 交付文件指纹（内容 SHA-256，`git show` 对应提交 blob 为准；台账自身与核验记录文档哈希不回填）**

文档（笔 1 `da38893`）：

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `docs/NCM2.0_新旧功能映射表.md` | 43671 | `fb186f57defc53eb2d44381ab1a802889f5f35becfcda42d10e0c4dfb4969a79` |
| `docs/stage2d-impl_D8-4_全量迁移矩阵核对_缺口与下一批规划.md` | 34809 | `a6bbcf58f53871afdacc30e93160f81349bc77f90e42d9ffadf4832aeff5c6b7` |

**6.39.5 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件范围 |
|---|---|---|---|---|
| 基线 | — | `89ed27edf0c2b3297a95feacefb3681b1822d982` | `3cf7173d3b54394927980d3cfde7fcb2e0fda115` | C1 R1 复核通过 HEAD |
| 1 | 文档 | `da38893cb920b99a2e418991f95adac2f7665a13` | `89ed27edf0c2b3297a95feacefb3681b1822d982` | 矩阵刷新 + 规划文档 2 文件 |
| 2 | 台账回填 | `9db8f75e41cddfd2edb3cf3070e7dbd7bf4f6fd1` | `da38893cb920b99a2e418991f95adac2f7665a13` | 台账 1 文件 |
| 3 | Raw 核验记录 | `d2eee96b6d61b4ad7d5de6eb69449dcccb70ba9a` | `9db8f75e41cddfd2edb3cf3070e7dbd7bf4f6fd1` | 核验记录 1 文件（3/3 PASS） |
| 4 | 台账补链 | `35dc6f4ef1cee7dbdd46c63ef7efff51841efeda` | `d2eee96b6d61b4ad7d5de6eb69449dcccb70ba9a` | 台账 1 文件（回填笔 2/3 SHA） |
| 5 | 台账补链 | `ed7c6199b62618f5d6a6817ea2518092c428c88d` | `35dc6f4ef1cee7dbdd46c63ef7efff51841efeda` | 台账 1 文件（回填笔 4 自身 SHA） |
| 6 | 台账补录 | `a14542fb8b6fc8adecdc2e246c0f051ef58ba427` | `ed7c6199b62618f5d6a6817ea2518092c428c88d` | 台账 1 文件（补录笔 5 提交链） |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径不编码，中文路径段按百分号编码；固定 SHA 核验以 `git show <sha>:<rel>` 字节数与 SHA-256 比对为准。

**6.39.6 未实现 / 边界与停止条件**

- 本轮未改业务源码、测试与既有交付证据；未连正式数据库、正式资料目录或真实云盘；未做真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 清理；缤纷 S3 继续暂停。
- 未启动 C2、C3、D11 或其他实现批次；未重开已通过的 D8-1、D8-2、C1；未将 D8-3 或 NCM 2.0 标记为整体完成。
- RAR / 7z / EPUB / MOBI / PDF / AZW 等继续 unsupported；挂账①生产授权绑定未接通，生产形态继续 fail-closed；LocalMode 例外与授权动作范围待拍板，不在本轮决策。
- BookOrbit 调研为静态阅读 + 字节/SHA256 校验，未运行其实例、未执行其测试套件；借鉴项在 NCM 落地前须以 NCM 隔离测试为准，不把 BookOrbit 静态推断当作已验证行为。
- 下一批候选须经独立审核与项目负责人明确授权后再开工；本轮停止在待复核状态。

**6.39.7 复核状态与未销账事项**

- 状态：**待 ChatGPT 独立复核**；本轮为规划盘点，不构成任何功能验收结论。交付链最终 HEAD 以 6.39.5 表末笔及推送后 `origin/main` 为准。
- 以下事项继续保留、未销账：
  - **挂账①生产授权绑定未接通**：生产形态继续 fail-closed。
  - **Windows 尚未运行**：现有证据均为 Linux offscreen，Linux 测试不能替代 Windows 验证；Windows 未运行记录继续保留。
  - **RAR / 7z / EPUB 等继续 unsupported**：安全校验另行通过前不接通对应后端。
  - **缤纷 S3 继续暂停**：不恢复上传、分流、迁移、对账修复或删除已有对象。
  - **规则持久化口径、批量选择作用域、LocalMode 例外、watcher / 定时 tick 是否夹带云端触发**等待确认事项，不在本轮代决。

### 6.40 NCM 2.0 D8-4 R1：安全前置依赖矛盾修正（纯文档，待独立复核）

**6.40.1 本轮目标与边界**

ChatGPT 独立复核发现 D8-4 规划文档存在依赖方向矛盾：§3.1 将挂账①生产闸门列为云端写/本地破坏性动作准入前置，而 §4 候选 4 却写成"05 云端、06 删除完成并验收前，闸门不获得开发与执行许可"，把"云端/删除完成"反向写成闸门前置，形成循环依赖。本轮只统一依赖方向，不改业务源码、测试、数据库或既有已通过批次；不接通生产可信上下文、不解除 fail-closed；不启动 C2 / C3 / D11 或其他功能实现。

**6.40.2 修改前后依赖对照（仅规划文档 3 处，4 增 4 删）**

| 位置 | 修改前（矛盾） | 修改后（统一方向） |
|---|---|---|
| §3.1 关键前置未满足项 | "这是所有云端写、本地破坏性动作准入的前置，本轮不接通、不决策" | 明确"生产闸门是云端写操作、删除操作及其他受保护副作用准入的前置条件"；闸门未完成并独立验收前，上述动作不得获得开发与执行许可；本轮不接通生产可信上下文、不解除 fail-closed、不销账 |
| §4 候选 4 准入条件 | "05 云端、06 删除在本批完成并通过验收前，不获得开发与执行许可"（把云端/删除完成写成闸门前置） | 改为"准入定位（依赖方向）"：本候选是 05 云端写、06 删除及其他受保护副作用的准入前置，不是反过来；闸门须单独设计、隔离测试、独立验收，未通过前上述动作不得获得开发与执行许可；边界明确"不把云端/删除完成作为自身前置" |
| §4.2 通用验收条件·安全授权 | 仅写写/删/覆盖/迁移须经入口+许可+复核，未点明闸门前置方向 | 补：生产闸门（挂账①）是云端写、删除及其他受保护副作用准入的前置；闸门未接通并独立验收前，这些动作维持 fail-closed，不得获得开发与执行许可 |

**6.40.3 其他依赖矛盾排查结论**

- 已复查规划文档 §3 依赖图、§2 各域缺口表（回收站/云端删除/云端适配器/上传核验）、§2.10 借鉴项表、§4.1 排序、§4.2、§5 证据索引，以及主矩阵 `NCM2.0_新旧功能映射表.md`：其余闸门相关表述均为"闸门/D 为云端写、删除准入前置"方向，未发现其他可明确证明的循环依赖或前后矛盾。
- §3 依赖图方向（04 闸门 → 05 云端 → 06 删除；04 闸门 → 06 本地删除）与修正后口径一致，未改动。
- 本轮未新增任何依赖结论；未把设计建议或待确认事项当成已决需求。

**6.40.4 测试与环境**

- 本轮为纯文档整改，未跑业务回归；无 schema 变更，`schema_version` 保持 14；既有全量回归基线 1273 passed / 2 skipped / 0 failed 以 6.38.3 为准。
- 环境：vm Ubuntu 22.04.5；Python 3.12.11；隔离库原型；`QT_QPA_PLATFORM=offscreen`。

**6.40.5 交付文件指纹（内容 SHA-256，`git show` 对应提交 blob 为准；台账自身与核验记录文档哈希不回填）**

文档（笔 1 `f125984`）：

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `docs/stage2d-impl_D8-4_全量迁移矩阵核对_缺口与下一批规划.md` | 35460 | `1a1741ab731eaaa0bdd61374dd8493464af13f9d397624d226999284da64b26b` |

**6.40.6 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件范围 |
|---|---|---|---|---|
| 基线 | — | `315d1f2716c9f1a9a4983ca5ee9a989c6b07ea0c` | `a14542fb8b6fc8adecdc2e246c0f051ef58ba427` | D8-4 初版 HEAD |
| 1 | 文档 | `f1259842939ac0063a997cb84e0a8f77be500292` | `315d1f2716c9f1a9a4983ca5ee9a989c6b07ea0c` | 规划文档 1 文件 |
| 2 | 台账回填 | `c5c2e899a0188fce8021ac0eb78de76b91269a2a` | `f1259842939ac0063a997cb84e0a8f77be500292` | 台账 1 文件 |
| 3 | Raw 核验记录（预期值） | `938a8b928da64502875f9d983e0b1b3cd8983a50` | `c5c2e899a0188fce8021ac0eb78de76b91269a2a` | 核验记录 1 文件 |
| 4 | Raw 核验记录（远端实测回填） | `4fc18093ad57937d3507fe1369e860f909ae7d44` | `938a8b928da64502875f9d983e0b1b3cd8983a50` | 核验记录 1 文件 |
| 5 | 台账补链 | （本笔） | `4fc18093ad57937d3507fe1369e860f909ae7d44` | 台账 1 文件（回填笔 2/3/4 SHA） |

核验记录文档最终 HEAD（笔 4 `4fc1809`）blob 指纹：6916 字节 / `47d526b883fdb8485557b510abdf2bb9843f17eecd0e8554064fa8c37e6006e9`；台账与核验记录自身 blob 哈希不回填台账。

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径不编码，中文路径段按百分号编码；固定 SHA 核验以 `git show <sha>:<rel>` 字节数与 SHA-256 比对为准。

**6.40.7 未实现 / 边界与停止条件**

- 未接通挂账①生产授权绑定；生产形态继续 fail-closed；未解除生产门禁。
- 未改 D4–D7 安全机制、D8-1 Schema 迁移、D8-2 与 C1 已验收成果；未连正式数据库、正式资料目录或真实云盘；缤纷 S3 继续暂停。
- RAR / 7z / EPUB / MOBI / PDF / AZW 等继续 unsupported；Windows 尚未运行，Linux offscreen 结果不替代 Windows 验证。
- 本轮未实施任何功能，未将 D8-4 标记为通过；状态：待 ChatGPT 独立复核。

### 6.41 NCM 2.0 D8-5：下一批只读视图范围与依赖拆分（纯规划，待独立复核）

**6.41.1 本轮目标与边界**

基于已通过的全量迁移矩阵，规划下一批两项本地只读视图：R1 归档浏览与版本历史只读视图、R2 规则词库内置规则只读浏览。本轮只核对源码/服务/页面/数据/测试依赖、判断并行性、界定最小范围与排除项、给出隔离测试与验收标准；不写业务代码、不启动实现、不修改既有提交。

**6.41.2 规划要点（详见 D8-5 规划文档 §2–§7）**

- **R1 归档浏览与版本历史只读视图**：服务层已备——`HistoryReader`（`reader.py:475`）、`ArchiveService.list_entries`（纯查询）、`ArchiveProbe.probe_entries`（只读观察不写库）、`VersionView`/`ArchiveEntryView`；缺口为独立跨书归档浏览页与导航/栈注册。排除 `verify_book`（回写状态）、`archive`、`reconcile_pending` 及一切删除/回刷/云端动作。
- **R2 规则词库内置规则只读浏览**：真实可展示为 `RULE_SET_VERSION` / `RULE_SET_RULES`（4 条规则名）/ `rule_digest()` / `clean_body`·`clean_summary` 动作简述；NCM1 的正则规则、词典、广告词、用户规则在 NCM2 不存在，页面不得伪造；规则持久化、增删改、启停、导入导出、ReDoS 实验室后置。
- **并行性**：两项服务层、数据层、页面层相互独立，可拆两个独立批次并具备并行条件；唯一公共面是 `main_window._NAV_ITEMS` 与 `QStackedWidget` 注册，并行需协调合并顺序。推荐 R1 先行、R2 随后，人力允许时可并行。
- **测试口径**：隔离库 + offscreen；R1 复用 `test_ui_c2_history.py` / `test_archive_service.py` / `test_archive_probe_c2r1.py` 夹具模式；验收要求真实数据、无 Mock 冒充、稳定排序、空态/错误态兜底、隐私脱敏、只读无副作用、不放宽既有安全断言。

**6.41.3 测试与环境**

本轮纯规划，未跑业务回归；无 schema 变更，`schema_version` 保持 14；既有全量回归基线以 6.38.3 为准。环境：vm Ubuntu 22.04.5；Python 3.12.11；隔离库原型；`QT_QPA_PLATFORM=offscreen`。

**6.41.4 交付文件指纹（内容 SHA-256，`git show` 对应提交 blob；台账与核验记录自身哈希不回填台账）**

| 文件 | 提交 SHA | 字节 | SHA-256 |
|---|---|---:|---|
| `docs/stage2d-impl_D8-5_下一批只读视图范围与依赖拆分.md` | `1d85687fe22e46d7a8bab100cda889e5eb1e8277` | 21897 | `2c04a43ac029a5d54b4f147d2ce6bed67028724aac06c4f444998ea6c87ead87` |

**6.41.5 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件范围 |
|---|---|---|---|---|
| 基线 | — | `006ac9c619dfb31d35abb743a7c74a76d2751c52` | `4fc18093ad57937d3507fe1369e860f909ae7d44` | D8-4 R1 最终 HEAD |
| 1 | 规划文档 | `1d85687fe22e46d7a8bab100cda889e5eb1e8277` | `006ac9c619dfb31d35abb743a7c74a76d2751c52` | D8-5 规划文档 1 文件 |
| 2 | 台账回填 | `bb41a8a6e3ef4318cabdb7da35709bc0c97360b8` | `1d85687fe22e46d7a8bab100cda889e5eb1e8277` | 台账 1 文件 |
| 3 | Raw 核验记录（预期值） | `8bb3ccfc4bd05f76d150f778bb6aca3e0119ddf5` | `bb41a8a6e3ef4318cabdb7da35709bc0c97360b8` | 核验记录 1 文件 |
| 4 | Raw 核验记录（远端实测回填） | `f5cf50c8da091006ae5417a9b1b10aa160984a8a` | `8bb3ccfc4bd05f76d150f778bb6aca3e0119ddf5` | 核验记录 1 文件 |
| 5 | 台账补链 | （本笔） | `f5cf50c8da091006ae5417a9b1b10aa160984a8a` | 台账 1 文件（回填笔 2/3/4 SHA） |

核验记录文档最终 HEAD（笔 4 `f5cf50c`）blob 指纹：3180 字节 / `ae3e5db4d0522cd50f5ffe1a5fe98b5f5fbd9a050e3a2a03dceae45f3e36cff3`；台账与核验记录自身 blob 哈希不回填台账。

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径不编码，中文路径段按百分号编码；固定 SHA 核验以 `git show <sha>:<rel>` 字节数与 SHA-256 比对为准。

**6.41.6 未实现 / 边界与停止条件**

- 未接通挂账①生产授权绑定；生产形态继续 fail-closed；云端写、删除及其他受保护副作用在闸门独立验收前不得获得开发/执行许可。
- 未改业务源码、测试、数据库或既有已通过批次；未连正式库/正式资料/真实云盘；缤纷 S3 继续暂停。
- RAR / 7z / EPUB / MOBI / PDF / AZW 等继续 unsupported；Windows 尚未运行，Linux offscreen 结果不替代 Windows 验证。
- 本轮未实施任何功能，未将 D8-5 标记为通过；状态：待 ChatGPT 独立复核及项目负责人授权。

### 6.42 NCM 2.0 D8-5 R1：归档只读性能与规则顺序约束补齐（纯规划，待独立复核）

**6.42.1 本轮目标与边界**

ChatGPT 独立复核 D8-5 规划后提出三项明确约束，本轮只回填规划文档与必要台账记录，不修改 `src/ncm2/`、`tests/` 或主矩阵；不实施页面、分页接口或探针功能；不接通挂账①、不解除 fail-closed；不连正式库/正式资料/真实云盘；缤纷 S3 继续暂停；不启动 C2 / C3 / D11。

**6.42.2 整改要点（详见 D8-5 规划文档 R1/R2 章节）**

- **R1 按需触发核验**：页面打开只读取 DB 归档留痕，不自动批量读文件算哈希；仅用户主动选择单条/单书后才发起对应只读核验；异步执行不阻塞 UI；展示进度、真实结果与失败状态；未核验不得显示 `verified`；禁止调用 `verify_book()` / `reconcile_pending()` 或任何回写方法，核验结果不落库。
- **R1 数据库分页**：列表走 DB 分页查询，不得全量读入再 Python 切片；稳定排序至少 `created_at` + `entry_id`；支持总数/页码/翻页；选中后再加载详情版本历史；不读正文；不引入写库/缓存持久化/云端行为；新增分页接口列为未来 R1 实施内容，本轮不改源码。
- **R2 规则顺序固定**：`RULE_SET_RULES` 元组原始顺序即展示顺序，不按字母或其他键重排；`rule_digest()` 用原始常量实际计算，不自行重排生成/展示摘要；四条规则名称与数量与源码一致。

**6.42.3 测试与环境**

本轮纯规划文档整改，未跑业务回归；无 schema 变更，`schema_version` 保持 14；环境：vm Ubuntu 22.04.5；Python 3.12.11；隔离库原型；`QT_QPA_PLATFORM=offscreen`。

**6.42.4 交付文件指纹（内容 SHA-256，`git show` 对应提交 blob；台账与核验记录自身哈希不回填台账）**

| 文件 | 提交 SHA | 字节 | SHA-256 |
|---|---|---:|---|
| `docs/stage2d-impl_D8-5_下一批只读视图范围与依赖拆分.md` | `e92babd3d20152ad3262f00a39becb805e8190be` | 24575 | `3b14578aa2e167cb43fae70b3338cfac9bc601988a9ce19ef5ce2f7fce4079a4` |

**6.42.5 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件范围 |
|---|---|---|---|---|
| 基线 | — | `d94c838ab811423a6c2be03850dc0a1fdd96afdf` | `f5cf50c8da091006ae5417a9b1b10aa160984a8a` | D8-5 最终 HEAD |
| 1 | 规划文档 | `e92babd3d20152ad3262f00a39becb805e8190be` | `d94c838ab811423a6c2be03850dc0a1fdd96afdf` | D8-5 规划文档 1 文件 |
| 2 | 台账回填 | `b3dd78944db8bff1652cc99ce03eb7961c8a5fb3` | `e92babd3d20152ad3262f00a39becb805e8190be` | 台账 1 文件 |
| 3 | Raw 核验记录（预期值） | `88bb0a22ad53e18e3e07c320146b7d34fdb4f043` | `b3dd78944db8bff1652cc99ce03eb7961c8a5fb3` | 核验记录 1 文件 |
| 4 | Raw 核验记录（远端实测回填） | `fa6571f5660d8739257fb3b8433c454dcc3dc461` | `88bb0a22ad53e18e3e07c320146b7d34fdb4f043` | 核验记录 1 文件 |
| 5 | 台账补链 | （本笔） | `fa6571f5660d8739257fb3b8433c454dcc3dc461` | 台账 1 文件（回填笔 2/3/4 SHA） |

核验记录文档最终 HEAD（笔 4 `fa6571f`）blob 指纹：6148 字节 / `3a761eccd318e647618613bbcf9727e27a941ec8731d492232a46c22b3657040`；台账与核验记录自身 blob 哈希不回填台账。

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径不编码，中文路径段按百分号编码；固定 SHA 核验以 `git show <sha>:<rel>` 字节数与 SHA-256 比对为准。

**6.42.6 未实现 / 边界与停止条件**

- 未接通挂账①生产授权绑定；生产形态继续 fail-closed；云端写、删除及其他受保护副作用在闸门独立验收前不得获得开发/执行许可。
- 未改业务源码、测试、数据库或既有已通过批次；未连正式库/正式资料/真实云盘；缤纷 S3 继续暂停。
- RAR / 7z / EPUB / MOBI / PDF / AZW 等继续 unsupported；Windows 尚未运行，Linux offscreen 结果不替代 Windows 验证。
- 本轮未实施任何功能，未将 D8-5 标记为通过；状态：待 ChatGPT 独立复核及项目负责人授权。


### 6.43 NCM 2.0 D8-5 R2：归档单条/单书核验语义明确（纯规划，待独立复核）

**6.43.1 本轮目标与边界**

ChatGPT 确认 R1 的按需异步核验、DB 分页、规则顺序约束已补齐后，本轮只解决一个问题：明确归档单条核验与单书核验的范围语义。本轮只回填规划文档与必要台账记录，不修改 `src/ncm2/`、`tests/` 或主矩阵；不实施页面、单条接口或探针功能；不接通挂账①、不解除 fail-closed；不连正式库/正式资料/真实云盘；缤纷 S3 继续暂停；不启动 C2 / C3 / D11。

**6.43.2 整改要点（详见 D8-5 规划文档 §5.1 / §2.2 / §2.3 / §2.4 / §6.2）**

- **单条核验范围**：用户选中某一条归档记录时，只核验该条，不得顺带核验同一本资料的其他归档记录；现有 `ArchiveProbe.probe_entries(book_id)` 仅按 `book_id` 返回该书全部条目、不支持传入 `entry_id`，无法满足单条核验；如需单条核验，须新增单条只读核验接口，列为未来 R1 实施内容，本轮不改源码。
- **单书核验范围**：仅当用户主动选择整本资料时，才核验该资料的全部归档记录（对应现有 `probe_entries(book_id)` 全条目范围）。
- **共同约束**：单条与单书核验都必须异步、只读、不落库、不修改原始记录状态；进度与结果按实际核验范围展示，单条核验只报告该条，不得把部分核验显示成整本核验完成，也不得在单条核验完成时把同书其他条目标为已核验。
- **保留既有约束**：按需触发、DB 分页、稳定排序（`created_at` + `entry_id`）、隐私脱敏、规则元组原顺序、只读无副作用等 R1/R2 既有要求不变。

**6.43.3 测试与环境**

本轮纯规划文档整改，未跑业务回归；无 schema 变更，`schema_version` 保持 14；环境：vm Ubuntu 22.04.5；Python 3.12.11；隔离库原型；`QT_QPA_PLATFORM=offscreen`。规划新增隔离用例 R1-T10（核验范围不连带、不夸大）。

**6.43.4 交付文件指纹（内容 SHA-256，`git show` 对应提交 blob；台账与核验记录自身哈希不回填台账）**

| 文件 | 提交 SHA | 字节 | SHA-256 |
|---|---|---:|---|
| `docs/stage2d-impl_D8-5_下一批只读视图范围与依赖拆分.md` | `8619834d3286d118ee878c84030fa0c499b6969c` | 26121 | `88c72bcb1ec358abd8099bd29b1f5691a5e24aff09368871f728ef9be9dfc603` |

**6.43.5 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件范围 |
|---|---|---|---|---|
| 基线 | — | `c8a54ffb5790f17da24defcc14ceea993f662a62` | `fa6571f5660d8739257fb3b8433c454dcc3dc461` | D8-5 R1 最终 HEAD |
| 1 | 规划文档 | `8619834d3286d118ee878c84030fa0c499b6969c` | `c8a54ffb5790f17da24defcc14ceea993f662a62` | D8-5 规划文档 1 文件 |
| 2 | 台账回填 | `fb0a6be7e959f7fcff089b01c3b72c4651f0955d` | `8619834d3286d118ee878c84030fa0c499b6969c` | 台账 1 文件 |
| 3 | Raw 核验记录（预期值） | `159c2d8be9fde2e0669a5df629dfe3191f238ee6` | `fb0a6be7e959f7fcff089b01c3b72c4651f0955d` | 核验记录 1 文件 |
| 4 | Raw 核验记录（远端实测回填） | `7e060587d6dd1bf37c6443d1e90fc33e91ac97eb` | `159c2d8be9fde2e0669a5df629dfe3191f238ee6` | 核验记录 1 文件 |
| 5 | 台账补链 | （本笔） | `7e060587d6dd1bf37c6443d1e90fc33e91ac97eb` | 台账 1 文件（回填笔 2/3/4 SHA） |

核验记录文档最终 HEAD（笔 4 `7e06058`）blob 指纹：9083 字节 / `c3da8cff9e8e5d038c9fa45bfef5f7ff6c200ded83e5fa7a6e766b1ef8e497a8`；台账与核验记录自身 blob 哈希不回填台账。

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径不编码，中文路径段按百分号编码；固定 SHA 核验以 `git show <sha>:<rel>` 字节数与 SHA-256 比对为准。

**6.43.6 未实现 / 边界与停止条件**

- 未接通挂账①生产授权绑定；生产形态继续 fail-closed；云端写、删除及其他受保护副作用在闸门独立验收前不得获得开发/执行许可。
- 未改业务源码、测试、数据库或既有已通过批次；未连正式库/正式资料/真实云盘；缤纷 S3 继续暂停。
- RAR / 7z / EPUB / MOBI / PDF / AZW 等继续 unsupported；Windows 尚未运行，Linux offscreen 结果不替代 Windows 验证。
- 本轮未实施任何功能，未将 D8-5 或 NCM 2.0 标记为通过；状态：待 ChatGPT 独立复核及项目负责人授权。


### 6.44 NCM 2.0 D8-5 R1：归档浏览与版本历史只读视图（实施落地，待独立复核）

**6.44.1 本轮目标与边界**

经项目负责人授权，按已通过的 D8-5 规划实施 R1「归档浏览与版本历史只读视图」；本轮只做 R1，**未启动 R2**。落实数据库分页、单条/单书独立核验、异步执行、隐私脱敏、稳定排序、真实状态展示与只读无副作用；使用隔离数据库与隔离归档目录测试，不接触正式资料与真实云盘；挂账①继续 fail-closed，缤纷 S3 继续暂停；不连接正式库/正式资料/真实云盘；不启动 C2 / C3 / D11；不重开已通过批次。

**6.44.2 落地改动（严格限于 R1 范围）**

- **服务层（只读查询 + 单条只读核验）**：
  - `ArchiveService.count_entries(book_id=None)`：DB `count` 统计，不载入行；`list_entries_page(book_id=None, offset=0, limit=20)`：DB `LIMIT/OFFSET` 分页，稳定排序 `created_at` + `entry_id` 升序；纯查询不回写。既有 `list_entries()` 全量方法保留，签名与返回兼容既有测试。
  - `ArchiveProbe.probe_entry(entry_id)`：按单条归档记录只读核验，不连带同书其他条目；记录不存在返回 `None`；不回写库、不改历史状态。
- **页面层（只读浏览）**：
  - 新增 `ArchivePage`：跨书归档条目分页列表 + 选中条目版本历史 / 归档明细只读展示；未核验条目显式标注「未核验」；记录状态与本次观察分列；观察结果仅存本次会话内存，不落库。
  - 按需异步核验：单条 / 单书两档互不连带；`QThread` 后台线程只读探针，测试路径可注入同步 runner；空态 / 错误态兜底；路径 / 指纹 / 文件名走 `PresentationController` 脱敏；版本历史排序沿用 `HistoryReader` 既有稳定次序（`created_at` + `version_id`）。
  - `main_window` 注册导航项与栈（`archive_service` 为 `None` 时不挂导航）；`app.py` 注入既有 `archive_service`。
- **明确排除**：未做归档写入 / 删除 / 覆盖 / 回刷 / 重新归档 / 清理临时文件 / 云端归档；未提供任何写、删、覆盖、回刷、云端触发入口；未绑定可触发副作用的 handler；未读取正文内容；分页未引入新的写库、缓存持久化或云端行为。

**6.44.3 测试与环境**

- 定向隔离用例 `tests/test_ui_archive_d85.py`：9 例通过，覆盖 R1-T1~T10（打开不触发核验、DB 分页与稳定排序、版本历史次序稳定、空态、读取失败兜底、隐私脱敏、单条/单书核验范围不连带、未核验不标 verified、只读无副作用）。
- 全量回归：`1282 passed, 2 skipped`（含本轮新增 9 例；既有用例未删除、未放宽安全断言）。
- 环境：vm Ubuntu 22.04.5；Python 3.12.11；隔离临时库 / 隔离归档目录；`QT_QPA_PLATFORM=offscreen`。Windows 尚未运行，Linux offscreen 结果不替代 Windows / NTFS 验证。

**6.44.4 交付文件指纹（内容 SHA-256，`git show` 对应提交 blob；台账与核验记录自身哈希不回填台账）**

| 文件 | 提交 SHA | 字节 | SHA-256 |
|---|---|---:|---|
| `src/ncm2/library/archive_service.py` | `3bfb8f0246d1e30c61bc6b87f2813b90288e91b7` | 29862 | `318c52491b9ee89d45af65e2ba33a9eca876825994f11ddd12c227b606b83e40` |
| `src/ncm2/library/archive_probe.py` | `3bfb8f0246d1e30c61bc6b87f2813b90288e91b7` | 8185 | `7665ea8cc8a80b6bd592216957076182f9cb33dcf8b53a9f380436beb41946cb` |
| `src/ncm2/ui/pages/archive_page.py` | `3bfb8f0246d1e30c61bc6b87f2813b90288e91b7` | 15919 | `1347acbed688719aab4a2716c8650a8452e5e0b2c39fc58fb06ac5142ff05663` |
| `src/ncm2/ui/pages/__init__.py` | `3bfb8f0246d1e30c61bc6b87f2813b90288e91b7` | 416 | `09b8e6aee34c67b0b55d96c065d319e49807459d49a15f210ed6c21cd9067dea` |
| `src/ncm2/ui/main_window.py` | `3bfb8f0246d1e30c61bc6b87f2813b90288e91b7` | 19079 | `2c1fbf5279268500e3e1e7b031ec9c612a99185114f52f2c2299ca336bf57d45` |
| `src/ncm2/ui/app.py` | `3bfb8f0246d1e30c61bc6b87f2813b90288e91b7` | 8198 | `6e70b2465274dc34505a122de5a9502f8b31d489e563dab7fdb9fefb9674d6ea` |
| `tests/test_ui_archive_d85.py` | `3bfb8f0246d1e30c61bc6b87f2813b90288e91b7` | 12190 | `6ae60beef6ed4f253787ce9d555bd0bfd323d317eecd295bea3fa3fdd8d16beb` |

**6.44.5 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件范围 |
|---|---|---|---|---|
| 基线 | — | `87aeaffe28c705ac97b483bc312a70c19a3c606b` | `7e060587d6dd1bf37c6443d1e90fc33e91ac97eb` | D8-5 R2 最终 HEAD |
| 1 | feat 服务层 | `a1d2615f95b7d01d6046a83c28bdecf2e7749f0c` | `87aeaffe28c705ac97b483bc312a70c19a3c606b` | archive_service.py / archive_probe.py |
| 2 | feat UI | `3446616c7ef1e3dd656bf5ca668ffff61c067d33` | `a1d2615f95b7d01d6046a83c28bdecf2e7749f0c` | archive_page.py / pages/__init__.py / main_window.py / app.py |
| 3 | test | `3bfb8f0246d1e30c61bc6b87f2813b90288e91b7` | `3446616` | test_ui_archive_d85.py |
| 4 | 台账回填 | `500ac4ceddefe26cb80a29a7c18d3c24e9cd9e97` | `3bfb8f0246d1e30c61bc6b87f2813b90288e91b7` | 台账 1 文件 |
| 5 | Raw 核验记录（预期值） | `db874327330c92ce3d4c36d32a40aaa64c6903cc` | `500ac4ceddefe26cb80a29a7c18d3c24e9cd9e97` | 核验记录 1 文件 |
| 6 | Raw 核验记录（远端实测回填） | `2d70d1623ec2216b3d9acdeb63401c8794b7d638` | `db874327330c92ce3d4c36d32a40aaa64c6903cc` | 核验记录 1 文件 |
| 7 | 台账补链 | （本笔） | `2d70d1623ec2216b3d9acdeb63401c8794b7d638` | 台账 1 文件（回填笔 4/5/6 SHA） |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码；固定 SHA 核验以 `git show <sha>:<rel>` 字节数与 SHA-256 比对为准。

**6.44.6 未实现 / 边界与停止条件**

- 未接通挂账①生产授权绑定；生产形态继续 fail-closed；云端写、删除及其他受保护副作用在闸门独立验收前不得获得开发 / 执行许可。
- R2「规则词库内置规则只读浏览」本轮未实施；未启动 C2 / C3 / D11；未重开已通过批次；未连正式库 / 正式资料 / 真实云盘；缤纷 S3 继续暂停。
- RAR / 7z / EPUB / MOBI / PDF / AZW 等继续 unsupported；Windows 尚未运行，Linux offscreen 结果不替代 Windows / NTFS 验证（原子替换、路径大小写、长路径、文件锁 / 占用、重解析点 / 软链 / ACL、目录项持久化等待实测）。
- 本轮仅实施 R1，未将 R2、D8-5 或 NCM 2.0 标记为整体通过；状态：待 ChatGPT 独立复核及项目负责人确认。


### 6.45 NCM 2.0 D8-5 R1.1：核验进度反馈与真实 QThread 集成测试（待独立复核）

**6.45.1 本轮目标与边界**

ChatGPT 独立复核 R1 后，仅修两个待修问题：①补齐后台核验进度反馈；②补真正的 QThread 集成测试。本轮只修 D8-5 R1 当前问题，不启动 R2 / C2 / C3 / D11；不改变已通过的分页与核验范围逻辑；不调用 `verify_book` / `archive` / `reconcile_pending`；不接通挂账①、不解除 fail-closed；缤纷 S3 继续暂停；隔离 SQLite / 隔离归档目录 / offscreen，不连正式库 / 正式资料 / 真实云盘。

**6.45.2 改动要点**

- **进度反馈**：`ArchiveProbe` 新增 `probe_entries_with_progress(book_id, progress_cb)`，逐条只读核验后回调 `(done, total)`；既有 `probe_entries` 委托新方法，接口语义不变、不回写。`_ProbeWorker` 新增 `progress` 信号；单条显示「正在核验本条…」，单书按「已完成条数/总条数」展示；进度信号经队列连接回到 UI 线程更新控件，不由后台线程直接操作。
- **状态与恢复**：核验期间两按钮禁用防重复触发；成功、失败、异常退出均恢复按钮状态；进度轨迹与观察结果仅存本次会话内存，不落库、不改历史记录；未完成的部分核验不显示成整本核验完成。
- **真实线程测试**：新增 3 例隔离集成用例，覆盖生产默认后台线程（非同步 runner）、worker 挂靠非主线程、核验期间事件循环可响应、单条只调 `probe_entry`、单书只调整书核验、逐条进度信号更新 UI、成功结果返回并恢复按钮、异常展示真实错误并恢复按钮、核验前后留痕不变。

**6.45.3 测试与环境**

- 定向隔离用例 `tests/test_ui_archive_d85.py`：**12 passed**（含本轮新增 3 例真实 QThread 集成）。
- 全量回归：**1285 passed, 2 skipped**（既有用例未删除、未放宽安全断言）。
- 环境：vm Ubuntu 22.04.5；Python 3.12.11；隔离临时库 / 隔离归档目录；`QT_QPA_PLATFORM=offscreen`。Windows / NTFS 尚未运行，Linux offscreen 结果不替代 Windows 验证。

**6.45.4 交付文件指纹（内容 SHA-256，`git show` 对应提交 blob；台账与核验记录自身哈希不回填台账）**

| 文件 | 提交 SHA | 字节 | SHA-256 |
|---|---|---:|---|
| `src/ncm2/library/archive_probe.py` | `6547c5e44212a3b2343a2ef9f58080a7ebec5556` | 8885 | `6c3164a9d2c8c42aeebe9efb8e3e595049443993a19e44660786941e9cd43807` |
| `src/ncm2/ui/pages/archive_page.py` | `6547c5e44212a3b2343a2ef9f58080a7ebec5556` | 17410 | `bf975f9ca57cd4be6759bd44be5d336eefcb9372042fcefc62e2ac6ce68e97a9` |
| `tests/test_ui_archive_d85.py` | `6547c5e44212a3b2343a2ef9f58080a7ebec5556` | 17085 | `12be26cdf99e9d023061072a52efac747bbbfd60f515142971434323c951e9d3` |

**6.45.5 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件范围 |
|---|---|---|---|---|
| 基线 | — | `d99d13a791020d0ae7978b74c66897940b19abcd` | `2d70d1623ec2216b3d9acdeb63401c8794b7d638` | D8-5 R1 实施最终 HEAD |
| 1 | feat 进度反馈 | `f23a8e5160addb6f26571bad67bc110aac1fccf1` | `d99d13a791020d0ae7978b74c66897940b19abcd` | archive_probe.py / archive_page.py |
| 2 | test 线程集成 | `6547c5e44212a3b2343a2ef9f58080a7ebec5556` | `f23a8e5160addb6f26571bad67bc110aac1fccf1` | test_ui_archive_d85.py |
| 3 | 台账回填 | `9bde7621bdaf97c45110efec0afcf7f01df4d48e` | `6547c5e44212a3b2343a2ef9f58080a7ebec5556` | 台账 1 文件 |
| 4 | Raw 核验记录（预期值） | `85f31b28879bd97b543b93c364f93648435e97fe` | `9bde7621bdaf97c45110efec0afcf7f01df4d48e` | 核验记录 1 文件 |
| 5 | Raw 核验记录（远端实测回填） | `073e8f1f270fb80c1ee462a5b58168a1e66338e6` | `85f31b28879bd97b543b93c364f93648435e97fe` | 核验记录 1 文件 |
| 6 | 台账补链 | （本笔） | `073e8f1f270fb80c1ee462a5b58168a1e66338e6` | 台账 1 文件（回填笔 3/4/5 SHA） |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码；固定 SHA 核验以 `git show <sha>:<rel>` 字节数与 SHA-256 比对为准。

**6.45.6 未实现 / 边界与停止条件**

- 未接通挂账①生产授权绑定；生产形态继续 fail-closed；云端写、删除及其他受保护副作用在闸门独立验收前不得获得开发 / 执行许可。
- R2「规则词库内置规则只读浏览」仍未实施；未启动 C2 / C3 / D11；未重开已通过批次；未连正式库 / 正式资料 / 真实云盘；缤纷 S3 继续暂停。
- RAR / 7z / EPUB / MOBI / PDF / AZW 等继续 unsupported；Windows 尚未运行，Linux offscreen 结果不替代 Windows / NTFS 验证。
- 本轮仅修 R1.1 两项问题，未将 R2、D8-5 或 NCM 2.0 标记为整体通过；状态：待 ChatGPT 独立复核及项目负责人确认。


### 6.46 NCM 2.0 D8-5 R1.2：修正真实 QThread 事件循环响应测试证据（待独立复核）

**6.46.1 本轮目标与边界**

- 仅修正真实 QThread 集成测试证据：用 `threading.Event` 屏障把后台 Worker 明确停在运行态，UI 线程经 `QTimer` 单次回调确认事件循环被处理、并在回调当场断言后台线程仍在运行，再释放屏障继续核验；消除依赖核验文件足够慢、调度碰巧命中的侥幸条件。
- 只改测试文件；不改分页、进度功能、核验范围与既有只读边界；未启动 R2 / C2 / C3 / D11。

**6.46.2 改动要点**

- `_install_probe_spy` 支持可选 `hold` 屏障：后台线程进入探针前 `hold.wait(timeout=5)`，由 UI 定时器回调释放；探针仍为只读核验，不回写库。
- 新增 `_arm_release_timer`：注册单次定时器，回调在 UI 线程记录事件循环执行、线程存在、`isRunning()`、worker 挂靠后台线程四项证据后释放屏障。
- `_wait_real_probe` 内部断言观测到 `isRunning=True`（不再只统计 `saw_running` 而不使用）；屏障固定后台线程运行态，轮询不赌调度。
- 三项真实线程用例接入屏障与证据断言：单条只调 `probe_entry`；单书只调 `probe_entries_with_progress` 且进度 `[(1,3),(2,3),(3,3)]`；异常后显示失败、按钮恢复、不回填虚假结果；核验前后归档记录状态一致。

**6.46.3 测试与环境**

- 定向隔离用例 `tests/test_ui_archive_d85.py`：**12 passed**（重复 3 轮稳定，无 flaky）。
- 全量回归：**1285 passed, 2 skipped**（既有用例未删除、未放宽安全断言）。
- 环境：vm Ubuntu 22.04.5；Python 3.12.11；隔离临时库 / 隔离归档目录；`QT_QPA_PLATFORM=offscreen`。Windows / NTFS 尚未运行，Linux offscreen 结果不替代 Windows 验证。

**6.46.4 交付文件指纹（内容 SHA-256，`git show` 对应提交 blob；台账与核验记录自身哈希不回填台账）**

| 文件 | 提交 SHA | 字节 | SHA-256 |
|---|---|---:|---|
| `tests/test_ui_archive_d85.py` | `4d1b694b0e11f627a4e789518be50199cf757ebb` | 20000 | `02f9a5ab761c05f1bef4e0ce99dfd3e3ea3ec6bc3a8e87cf1b00b51c6a94c750` |

**6.46.5 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件范围 |
|---|---|---|---|---|
| 基线 | — | `c00700ad3fc2019816d1295ba13c102c1ec03870` | `40b51f915a980b85cfb2b8349f69277c665667b7` | D8-5 R1.1 最终 HEAD |
| 1 | test QThread 证据 | `4d1b694b0e11f627a4e789518be50199cf757ebb` | `c00700ad3fc2019816d1295ba13c102c1ec03870` | test_ui_archive_d85.py |
| 2 | 台账回填 | `bb83a309832145b8fd8e35f4d86fea7455026d61` | `4d1b694b0e11f627a4e789518be50199cf757ebb` | 台账 1 文件 |
| 3 | Raw 核验记录（预期值） | `3a60f03aa8801ffd2de2d0122e22a763f586fc60` | `bb83a309832145b8fd8e35f4d86fea7455026d61` | 核验记录 1 文件 |
| 4 | Raw 核验记录（远端实测回填） | `f28de792e6c96dba05870ea703a5a49eb9410fab` | `3a60f03aa8801ffd2de2d0122e22a763f586fc60` | 核验记录 1 文件 |
| 5 | 台账补链 | （本笔） | `f28de792e6c96dba05870ea703a5a49eb9410fab` | 台账 1 文件（回填笔 2/3/4 SHA） |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码；固定 SHA 核验以 `git show <sha>:<rel>` 字节数与 SHA-256 比对为准。

**6.46.6 未实现 / 边界与停止条件**

- 未接通挂账①生产授权绑定；生产形态继续 fail-closed；云端写、删除及其他受保护副作用在闸门独立验收前不得获得开发 / 执行许可。
- R2「规则词库内置规则只读浏览」仍未实施；未启动 C2 / C3 / D11；未重开已通过批次；未连正式库 / 正式资料 / 真实云盘；缤纷 S3 继续暂停。
- RAR / 7z / EPUB / MOBI / PDF / AZW 等继续 unsupported；Windows 尚未运行，Linux offscreen 结果不替代 Windows / NTFS 验证。
- 本轮仅修 R1.2 测试证据，未将 R2、D8-5 或 NCM 2.0 标记为整体通过；状态：待 ChatGPT 独立复核及项目负责人确认。


### 6.47 NCM 2.0 D8-5 R1.3：消除 QThread 屏障测试启动竞态（待独立复核）

**6.47.1 本轮目标与边界**

- 仅修正真实 QThread 集成测试的启动竞态：屏障增加 `entered` 到达标记，后台 Worker 进入探针后先 `entered.set()` 再阻塞在 `hold.wait`；UI 主线程在处理 QTimer 事件前等待并断言 `entered.wait` 成功，确保后台已真实到达屏障。
- 只改测试文件；不改分页、进度功能、核验范围与既有只读边界；未启动 R2 / C2 / C3 / D11。

**6.47.2 改动要点**

- `_install_probe_spy` 增加 `entered` 事件：进入 entry / book 探针先 `entered.set()` 再 `hold.wait(timeout=5)`。
- 新增 `_wait_entered`：主线程不处理事件循环，等待后台到达屏障后记录 `entered_before_timer` 证据。
- `_arm_release_timer` 回调断言：`entered.is_set()`、线程存在且 `isRunning()`、worker 挂靠后台线程、回调在 UI 主线程执行；随后 `hold.set()` 释放。
- 三项真实线程用例（单条 / 单书进度 / 异常恢复）采用相同同步顺序；异常用例同样先标记到达再阻塞释放。

**6.47.3 测试与环境**

- 定向隔离用例 `tests/test_ui_archive_d85.py`：**12 passed**（重复 3 轮稳定，无 flaky）。
- 全量回归：**1285 passed, 2 skipped**（二次全量干净；首次全量 `test_scheduler.py::test_same_type_mutex` 跨用例调度偶发失败，单跑 / 模块三轮 / 二次全量均通过，属既有调度时序 flaky，与本轮归档测试无代码交集）。
- 环境：vm Ubuntu 22.04.5；Python 3.12.11；隔离临时库 / 隔离归档目录；`QT_QPA_PLATFORM=offscreen`。Windows / NTFS 尚未运行，Linux offscreen 结果不替代 Windows 验证。

**6.47.4 交付文件指纹（内容 SHA-256，`git show` 对应提交 blob；台账与核验记录自身哈希不回填台账）**

| 文件 | 提交 SHA | 字节 | SHA-256 |
|---|---|---:|---|
| `tests/test_ui_archive_d85.py` | `3fa4dcde762fa51b9d66178ada3f8a8e71956d08` | 21568 | `85072293e17989b323526aa6b0e73cd240791a85e56c487f314bbd0b36964152` |

**6.47.5 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件范围 |
|---|---|---|---|---|
| 基线 | — | `3691725857bad06d0f3858aaf24c3a559a6fa3a1` | `b691633c515270314d448fec06e0cc591064bc9a` | D8-5 R1.2 最终 HEAD |
| 1 | test 屏障到达标记 | `3fa4dcde762fa51b9d66178ada3f8a8e71956d08` | `3691725857bad06d0f3858aaf24c3a559a6fa3a1` | test_ui_archive_d85.py |
| 2 | 台账回填 | `2dc82c0ea017cfc6e6076e35b45a61e887dca0cd` | `3fa4dcde762fa51b9d66178ada3f8a8e71956d08` | 台账 1 文件 |
| 3 | Raw 核验记录（预期值） | `3a982232187b2b3589e88b85c82c1282b020018e` | `2dc82c0ea017cfc6e6076e35b45a61e887dca0cd` | 核验记录 1 文件 |
| 4 | Raw 核验记录（远端实测回填） | `daec10164961ec0d2cddf360f6f3b9c10d57fe05` | `3a982232187b2b3589e88b85c82c1282b020018e` | 核验记录 1 文件 |
| 5 | 台账补链 | （本笔） | `daec10164961ec0d2cddf360f6f3b9c10d57fe05` | 台账 1 文件（回填笔 2/3/4 SHA） |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码；固定 SHA 核验以 `git show <sha>:<rel>` 字节数与 SHA-256 比对为准。

**6.47.6 未实现 / 边界与停止条件**

- 未接通挂账①生产授权绑定；生产形态继续 fail-closed；云端写、删除及其他受保护副作用在闸门独立验收前不得获得开发 / 执行许可。
- R2「规则词库内置规则只读浏览」仍未实施；未启动 C2 / C3 / D11；未重开已通过批次；未连正式库 / 正式资料 / 真实云盘；缤纷 S3 继续暂停。
- RAR / 7z / EPUB / MOBI / PDF / AZW 等继续 unsupported；Windows 尚未运行，Linux offscreen 结果不替代 Windows / NTFS 验证。
- 本轮仅修 R1.3 测试启动竞态，未将 R2、D8-5 或 NCM 2.0 标记为整体通过；状态：待 ChatGPT 独立复核及项目负责人确认。

### 6.48 NCM 2.0 D8-5 R1.3.1：补齐异常线程测试显式断言（待独立复核）

**6.48.1 本轮目标与边界**

- 仅在异常线程用例 `test_real_thread_error_recovers` 的定时器证据断言处，补 `thread_present`、`worker_on_background` 两条显式断言；与单条 / 单书两例的证据断言口径对齐。
- 只改测试文件；不改业务源码、分页、进度功能、核验范围、屏障顺序与既有只读边界；未启动 R2 / C2 / C3 / D11。

**6.48.2 改动要点**

- `test_real_thread_error_recovers`：在 `thread_running` 断言前后补 `evidence["thread_present"] is True` 与 `evidence["worker_on_background"] is True`，显式断言后台线程存在、Worker 挂靠后台线程。
- 其余断言（`entered_before_timer` / `timer_ran` / `entered_set` / `thread_running` / `on_main_thread`）、异常恢复结果（真实错误展示、按钮恢复、不留进度、不回填结果）保持不变。

**6.48.3 测试与环境**

- 定向隔离用例 `tests/test_ui_archive_d85.py`：**12 passed**（重复 3 轮稳定，无 flaky）。
- 全量回归：**1285 passed, 2 skipped**（无失败；既有 SQLAlchemy 弃用告警与本轮无关）。
- 环境：vm Ubuntu 22.04.5；Python 3.12.11；隔离临时库 / 隔离归档目录；`QT_QPA_PLATFORM=offscreen`。Windows / NTFS 尚未运行，Linux offscreen 结果不替代 Windows 验证。

**6.48.4 交付文件指纹（内容 SHA-256，`git show` 对应提交 blob；台账与核验记录自身哈希不回填台账）**

| 文件 | 提交 SHA | 字节 | SHA-256 |
|---|---|---:|---|
| `tests/test_ui_archive_d85.py` | `7c677776c4e06b0616795e150e123fcaa206ee90` | 21674 | `08f8723452177320bdd88301db39b7fff23689439d03993a16be023ee368a670` |

**6.48.5 提交链与 Raw（连续父子，台账自身哈希不回填）**

| 笔 | 类型 | 提交 SHA | 父 SHA | 文件范围 |
|---|---|---|---|---|
| 基线 | — | `8a3bb3e5e88871248e54746b8887886bd1073f36` | `3bdd5e6b9b48db8c522e1d9ec01045762b4f0923` | D8-5 R1.3 最终 HEAD |
| 1 | test 异常用例显式断言 | `7c677776c4e06b0616795e150e123fcaa206ee90` | `8a3bb3e5e88871248e54746b8887886bd1073f36` | test_ui_archive_d85.py |
| 2 | 台账回填 | `a6cbeda137e28af2d874381273dd01ae4fed6982` | `7c677776c4e06b0616795e150e123fcaa206ee90` | 台账 1 文件 |
| 3 | Raw 核验记录（预期值） | `6e51ebc8a5c0e639c1d219b3c77abefad3b988c3` | `a6cbeda137e28af2d874381273dd01ae4fed6982` | 核验记录 1 文件 |
| 4 | Raw 核验记录（远端实测回填） | `7b530c291233f088b22ecd1e826a2f9d4451f554` | `6e51ebc8a5c0e639c1d219b3c77abefad3b988c3` | 核验记录 1 文件 |
| 5 | 台账补链 | （本笔） | `7b530c291233f088b22ecd1e826a2f9d4451f554` | 台账 1 文件（回填笔 2/3/4 SHA） |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码；固定 SHA 核验以 `git show <sha>:<rel>` 字节数与 SHA-256 比对为准。

**6.48.6 未实现 / 边界与停止条件**

- 未接通挂账①生产授权绑定；生产形态继续 fail-closed；云端写、删除及其他受保护副作用在闸门独立验收前不得获得开发 / 执行许可。
- R2「规则词库内置规则只读浏览」仍未实施；未启动 C2 / C3 / D11；未重开已通过批次；未连正式库 / 正式资料 / 真实云盘；缤纷 S3 继续暂停。
- RAR / 7z / EPUB / MOBI / PDF / AZW 等继续 unsupported；Windows 尚未运行，Linux offscreen 结果不替代 Windows / NTFS 验证。
- 本轮仅补 R1.3.1 异常线程测试两条显式断言，未将 R2、D8-5 或 NCM 2.0 标记为整体通过；状态：待 ChatGPT 独立复核及项目负责人确认。

### 6.49 NCM 2.0 D8-5 R1：归档浏览与版本历史只读视图（ChatGPT 独立复核通过，批次关闭，2026-12-25）

**6.49.1 收尾范围**

- 本小节为 D8-5 R1 批次关闭记录。R1 主体（6.44）及配套测试整改 R1.1（6.45）/ R1.2（6.46）/ R1.3（6.47）/ R1.3.1（6.48）已经 ChatGPT 独立复核通过，本批次关闭。
- 本轮仅做必要台账收尾，不改业务源码、测试与既有交付证据；不启动 R2 / C2 / C3 / D11，不重开已通过批次。

**6.49.2 复核结论与最终 HEAD**

- 复核结论：D8-5 R1「归档浏览与版本历史只读视图」已经 ChatGPT 独立复核通过，批次关闭；通过日期 **2026-12-25**。
- 复核通过时最终 HEAD：**`66cf97dd925d40570fc2b61caf426916becd7e80`**。
- 各子批次锚点（逐笔提交链与 Raw 证据见 6.44.5–6.48.5 及《D8-5 Raw 指纹核验记录》，原始记录保留不改写）：

| 小节 | 子批次 | 最终 HEAD |
|---|---|---|
| 6.44 | R1 归档浏览与版本历史只读视图实施落地 | `2d70d1623ec2216b3d9acdeb63401c8794b7d638` |
| 6.45 | R1.1 核验进度反馈与真实 QThread 集成测试 | `c00700ad3fc2019816d1295ba13c102c1ec03870` |
| 6.46 | R1.2 修正真实 QThread 事件循环响应测试证据 | `b691633c515270314d448fec06e0cc591064bc9a` |
| 6.47 | R1.3 消除 QThread 屏障测试启动竞态 | `3bdd5e6b9b48db8c522e1d9ec01045762b4f0923` |
| 6.48 | R1.3.1 补齐异常线程测试显式断言 | `66cf97dd925d40570fc2b61caf426916becd7e80` |

- R1 全链自实施基线 `87aeaffe28c705ac97b483bc312a70c19a3c606b` 起，连续父子提交至最终 HEAD `66cf97dd925d40570fc2b61caf426916becd7e80`；分页、单条 / 单书独立核验范围、异步执行、隐私脱敏、稳定排序、真实状态展示与只读无副作用等验收项以复核结论为准。

**6.49.3 保留未解除事项（不随本批通过一并销账）**

- **挂账①生产授权绑定未接通**：生产形态继续 fail-closed，不在无授权绑定下创建入库任务；云端写、删除及其他受保护副作用在闸门独立验收前不得获得开发 / 执行许可。
- **Windows / NTFS 尚未运行**：现有证据均为 Linux offscreen，Linux 测试不能替代 Windows 验证；原子替换、路径大小写、长路径、文件锁 / 占用、重解析点 / 软链、ACL、目录项持久化等待实测；Windows 未运行记录继续保留。
- **缤纷 S3 继续暂停**：不恢复上传、分流、迁移、对账修复或删除已有对象，本批不触发真实云端操作。
- **RAR / 7z / EPUB / MOBI / PDF / AZW 等继续 unsupported**：在安全校验另行通过前不接通对应后端。

**6.49.4 R2 状态与停止条件**

- R2「规则词库内置规则只读浏览」仍未实施，未获得自动实施授权；本轮不启动 R2。
- 未启动 C2 / C3 / D11；未重开已通过批次；未连正式库 / 正式资料 / 真实云盘；未改业务源码。
- 本批通过仅覆盖 D8-5 R1，不代表 D8-5 整体或 NCM 2.0 整体通过；等待下一批范围安排与项目负责人授权。
