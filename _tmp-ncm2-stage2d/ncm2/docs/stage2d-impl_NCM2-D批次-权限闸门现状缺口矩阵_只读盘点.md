# NCM2 批次 D（模式权限闸门生产接入）现状缺口矩阵 · 只读盘点

## 1. 基线与环境

| 项 | 值 |
|---|---|
| NCM2 HEAD（本批开工基线） | `3ba20c35241dcd7fde3ab7197b8f7b2de4f245e7`（C 阶段方案丙定位 Raw 留证提交） |
| 远端 `origin/main` | `3ba20c35241dcd7fde3ab7197b8f7b2de4f245e7`（`git fetch` 后逐位一致） |
| 远端仓库 | `https://github.com/loriYu/AO3Reader.git`，分支 `main` |
| N1 固定对照 | `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207）；快照 `_tmp-ncm1-source-audit/source/novelcloud/` |
| N2 源码根 | `_tmp-ncm2-stage2d/ncm2/src/ncm2/`；测试根 `_tmp-ncm2-stage2d/ncm2/tests/` |
| 运行环境 | vm Linux；Python 3.12.11；pytest 9.2.0；PySide6 6.12.1；SQLAlchemy 2.1.9；`QT_QPA_PLATFORM=offscreen` |

> 本轮为**只读取证与施工定位**：未改业务源码、未改测试、未新增 DB 字段、未迁移 Schema、未提交功能代码。结论只取当前主线源码与既有隔离测试读数；设计文档、阶段报告不作为"已实现"证据。

## 2. 蓝图原文（《NCM2.0_第二阶段业务实施顺序.md》§2 批次 D）

> **批次 D：模式权限闸门生产接入（云端/删除前置）**
> - **范围**
>   - 04：上下文提供者接口（模式来源/授权范围源/撤销变更事件）；授权与许可持久化；临时授权模型（对象/操作/目标/范围/有效期/次数/版本哈希）。
>   - 04：模块依赖边界检查 + 依赖检查/绕过路径/适配器拒绝三类自动化测试补齐。
>   - 09：模式三态呈现（只读/隐藏/禁执行）与脱敏层；办公/居家切换状态源接入。
> - **前置依赖**：M5b 入口/许可；02 授权持久化表；批次 A 页面骨架。
> - **风险**：重要；**正式数据**：否（机制与隔离配置）。
> - **验收**：上下文提供者异常/不可用保守拒绝；授权失效/对象变化即拒绝；依赖检查与绕过路径测试通过；模式三态与脱敏在隔离环境生效。
> - **准入条件**：05 云端、06 删除在本批次完成并通过验收前，不获得开发与执行许可。

## 3. 前置依赖现状核对

| 前置 | 蓝图要求 | N2 现状 | 状态 |
|---|---|---|---|
| M5b 入口/许可 | 统一执行入口、许可签发/验真/单次消费/撤销失效、装配受控 | `security/entry_point.py`（ProtectedOperationEntry）、`issuer.py`、`permit.py`、`ticket.py`；入口私有持有适配器，TOCTOU 复核 + 目标串行锁 + 单次执行凭证 + 装配锚点；`security/entry.py` 契约 | **已闭环，可复用** |
| 02 授权持久化表 | 授权/许可/状态落库，重启不沿用已失效授权 | `auth_grants`、`auth_grant_objects`、`mode_state`、`security_audit_events`、`audit_intents`、`confirm_credentials` 六表；`GrantService.recover_after_restart` 未消费一次性授权重启转 EXPIRED | **已闭环，可复用** |
| 批次 A 页面骨架 | 主窗口/导航/列表/详情/任务中心骨架，动作下沉服务 | `ui/main_window.py`、`ui/app.py`、14 个 `ui/pages/` 页面；`PresentationController` 统一决策与脱敏 | **已闭环，可复用** |

## 4. 逐项缺口矩阵

状态口径：**已闭环**（源码 + 隔离测试证据齐备）／**部分实现**（底层落地，整条链路或某子项未贯通）／**缺口**（无对应实现或未自动化）。

### 4.1 上下文提供者接口（模式来源 / 授权范围源 / 撤销变更事件）

| 蓝图子项 | N1 实际 | N2 现状证据 | 状态 | 复用 / 补齐 |
|---|---|---|---|---|
| 模式来源 | N1 单模式桌面应用，无 office/home 模式概念；`core/guards.py` 仅正式库守卫 | `context_provider.py`：`ContextProvider` Protocol + `ContextSnapshot`；`mode_registry.py`：`ModeRegistry.snapshot()`；生产后端 `mode_state_store.py` 从 `mode_state` 单行加载；隔离 `LocalModeProvider` | **部分实现**：接口与进程内/本地持久化来源已落地；**生产权威来源真实性未验收**（挂账①/A 类，见 §6.1） | 复用契约/注册表/存储；补齐真实设备/系统/受控标识来源端到端可信链（受挂账①阻塞） |
| 授权范围源 | N1 无授权等级模型 | 同一 `ContextSnapshot.authorization`（ro/rw）；`sec_context.py` 独立当前上下文；`policy_gate.py` 门槛：空/未知/非法等级保守拒绝，ro 仅只读动作 | **已闭环**（隔离机制内） | 复用；随真实来源一并验收 |
| 撤销/变更事件订阅 | N1 无 | `ContextProvider` 仅 `snapshot()`；全仓无 `subscribe/observer/on_change/on_revoke/event_bus` 回调或事件通道；撤销/失效目前靠核验时**复读快照 + 状态机终态拒绝**兜底，无主动推送订阅 | **缺口** | 需补齐撤销/变更事件订阅接口（模式切换、授权撤销/失效/代际变更），供闸门/入口/任务侧订阅；先隔离内存事件通道，不接跨进程 |

### 4.2 授权与许可持久化

| 蓝图子项 | N2 现状证据 | 状态 | 复用 / 补齐 |
|---|---|---|---|
| 授权记录落库 | `auth_grants`（状态机/模式/类别/动作/范围/来源/目标盘/路径/有效期/次数/摘要/快照包/签发身份/完整性标签）；`auth_grant_objects` 对象明细一对多 | **已闭环** | 复用 |
| 撤销/失效状态落库 | `REJECTED/REVOKED/EXPIRED/MISMATCH` 终态受控转换；审计事件 `GRANT_REVOKED/GRANT_INVALIDATED` 落 `security_audit_events`；journal 兜底 | **已闭环**（落库 + 审计） | 复用；事件**订阅**回写见 §4.1 缺口 |
| 许可（当场凭证）持久化 | `Permit`/`ExecutionTicket` 为进程内单次内存凭证，按设计不落库；授权记录不替代当场凭证 | **已闭环**（符合设计口径，不落库） | 复用，不改为持久化 |
| 重启恢复 | `recover_after_restart`：未消费 REQUESTED/PENDING/ISSUED → EXPIRED，不复用、不自动重放；终态保持 | **已闭环**（单进程边界内） | 复用；跨进程悬挂回收归 UV-7 专项（§6.2） |

### 4.3 临时授权模型（对象 / 操作 / 目标 / 范围 / 有效期 / 次数 / 版本哈希）

| 绑定维度 | N2 字段证据 | 状态 |
|---|---|---|
| 对象 | `GrantObject`：`book_id / file_id / object_hash / size / version_snapshot`；明细集合摘要 `object_hash` 派生 | **已闭环** |
| 操作 | `action`（11 类 Action 枚举，`policy.py`）；类别归属 `action_category` | **已闭环** |
| 目标 | `target_drive / target_path` | **已闭环** |
| 范围 | `scope_kind`（SINGLE/SELECTED/ALL）；OFFICE 例外禁 ALL、明细非空、对象上限 | **已闭环** |
| 有效期 | `expires_at`；核验过期只读拒绝，重启/显式 expire 落终态 | **已闭环** |
| 次数 | `max_uses / uses_remaining`；副作用前原子条件占用，`rowcount != 1` 判并发竞争 | **已闭环**（仅单次 ONCE） |
| 版本哈希 | `object_hash`、`version_snapshot`、`snapshot_json`（含 `mode_version` 代际）；对象集合/预览/参数摘要 SHA256 | **已闭环** |

**模型边界缺口（既有登记，不冒充已实现）**
- 生命周期仅 `ONCE`；`TASK/TTL` 生命周期写入前明确拒绝、未实现（设计预留枚举）。
- 多次使用不支持（`SUPPORTED_MAX_USES=1`）；多对象批量受一次性语义限制（D5-3，C 类设计边界）。
- 真实生产权威来源未接通前，授权签发/核验的可信性端到端未验收（挂账①）。

### 4.4 模块依赖边界检查 + 三类自动化测试

| 测试类别 | 蓝图要求 | N2 现状证据 | 状态 |
|---|---|---|---|
| 适配器拒绝 | 无许可/要素不符/失效/并发复用/伪造参数即拒绝 | `test_entry_point.py` 20+ 例：无许可、伪造/篡改/复用/跨签发器、主体/操作不符、过期/撤销、对象变化、直装网关/归档、自装配、锚点不符、外部自造适配器、伪造装配凭证/票据；`test_d4_grant_entry.py` | **已闭环**，可复用 |
| 绕过路径 | 不存在不经入口触达适配器写/删/替换的路径 | `test_bypass_entry_adapter_call_rejected`、`test_direct_instantiated_*`、`test_self_assemble_*`、`test_g0_d5_10_write_bypass_four_check.py` 五路径（缺绑定/伪造绑定/未装配直连/自造攻击链） | **已闭环**（既有路径探测） |
| 依赖检查 | 模块依赖边界强制：业务层只依赖入口，禁止直禁适配器 | 常量 `entry.py`：`ALLOWED_BUSINESS_DEPENDS_ON=("ProtectedEntry",)`、`FORBIDDEN_BUSINESS_DIRECT_DEPENDS_ON=("ProtectedAdapter",)`；`test_entry_contract.py::test_dependency_boundary_constants_present` **仅断言常量存在**，没有静态/自动化扫描实际 import 关系；全仓无 AST/import 扫描器对业务层违规直依赖判失败 | **缺口** |

**补齐方向**：新增依赖边界静态检查（扫描业务/服务/任务层 import，禁止直禁 `ProtectedAdapter`/网关/归档存储等受保护适配器，只允许经 `ProtectedEntry`）；违规即测试失败；复用既有契约常量与攻击链用例，不另造平行门禁。

### 4.5 模式三态呈现（只读/隐藏/禁执行）+ 脱敏层 + 切换状态源接入

| 蓝图子项 | N2 现状证据 | 状态 | 复用 / 补齐 |
|---|---|---|---|
| 三态呈现 | `presentation.py`：`evaluate_entry` → enabled/disabled/hidden/unavailable；`policy.py` `Visibility`：VISIBLE/REDACTED/HIDDEN/EXECUTION_FORBIDDEN；`PolicyDecision.visibility` 供 UX 参考，执行层独立兜底 | **已闭环**（隔离环境机制内） | 复用 |
| 脱敏层 | `PresentationController` 书名/作者/系列/标签/简介/平台/文件名/路径/指纹/预览统一脱敏；隐私开关只改展示、不回写业务对象/库；14 页面接入 | **已闭环** | 复用 |
| 办公/居家切换状态源 | `ModeSwitchService`（`tasks/mode_switch.py`）五类桶分类 + 旧例外失效 + 审计；注册表共享给闸门/入口/切换服务；状态源为同一 `ModeRegistry` | **部分实现**：服务层接线已落地；**UI 无办公/居家切换控件**（`main_window.py` 接收 `mode_switch` 但无切换入口）；受控例外申请/确认/明细上限界面未完整呈现；`max_exception_objects=20` 待拍板 | 补齐 UI 切换与例外申请/确认链路；真实来源随挂账① |
| 隔离环境生效 | 既有 offscreen 用例：`test_policy_gate.py`、`test_ui_*`、D6-D 三态/脱敏组 | **已闭环**（Linux offscreen） | Windows 实测归 §6.3 |

## 5. 可复用能力清单（不重复造轮子）

- 统一执行入口与当场凭证：`entry_point.py / issuer.py / permit.py / ticket.py`。
- 授权状态机 + 持久化 + 完整性 HMAC + 重启失效：`grant_service.py / grant_binding.py`、`auth_grants*`。
- 准入闸门与默认矩阵/例外硬约束：`policy.py / policy_gate.py / action_mapping.py`。
- 模式注册表/版本栅栏/本地权威存储：`mode_registry.py / mode_state_store.py / sec_context.py / context_provider.py`。
- 审计意图 + 事件落库 + journal 兜底：`audit_service.py`、`audit_intents / security_audit_events`。
- 高风险一次性确认凭证：`confirm_service.py`、`confirm_credentials`。
- 呈现三态 + 脱敏：`ui/presentation.py`。
- 模式切换编排：`tasks/mode_switch.py`。
- 既有攻击链/绕过/适配器拒绝用例组。

## 6. 未闭环 / 阻断项（沿用既有挂账，不销账、不弱化）

### 6.1 挂账① / UV-10（A 类，阻断生产写路径开放）
- 真实 HOME/OFFICE 模式来源（设备/系统/受控标识）到注册表的端到端可信链未接线、未验收；当前权威状态仅本地 SQLite `mode_state` 单行。
- 受保护写入口生产形态的可信来源核验闭环未完成；OI-7 执行层执行前重验授权未完整接线验收。
- 未接通可信来源前，生产写路径继续 fail-closed，不得开放生产写入口。
- 证据：`docs/stage2d-impl_D7-生产启用准备与剩余风险清单.md` §2.1。

### 6.2 UV-7（D 类，架构限制）
- 跨进程/跨机器并发线性化、多端授权同步、跨进程悬挂 `issued` 授权主动回收未实现；首版限定单实例，多进程/多端写同一库 fail-closed。进程内测试不得表述为跨进程安全已通过。

### 6.3 Windows 未实测（B 类环境门禁）
- C1 Windows 缺 PySide6，UI/真实装配例收集期阻断；C2 缺 cryptography 等依赖；C3 Windows `os.open(目录, O_RDONLY)` 抛 PermissionError，journal 落盘成功路径未在 Windows 验证；C4 软链夹具 Windows 特权限制；F5 27 例 + F 集成 6 例未在 Windows 运行。Linux offscreen 结果不冒充 Windows 验收。

### 6.4 其他沿用 A/C 类挂账
- D5-2 归档取源字节只读凭证业务层直签待收口（A）；D5-6 `preview_digest` 未按本次重建对象重算（A）；D5-9 空变更授权/审计语义待定案（A）；D5-10 批量元数据创建旁路入口待确认收口（A）；D5-3 多次/多对象授权模型（C）；D5-7 Qt 混跑 abort 根因专项（D）；D5-8 D4→D5 逐行 diff 文档缺口（C）。

## 7. 建议施工切片（按蓝图既定顺序，不重排、不抢跑）

> 仅为定位建议；本轮不施工。切片 D-δ 受挂账①阻塞，不得提前开放生产写。

| 切片 | 内容 | 前置 | 隔离验证 | 阻断 |
|---|---|---|---|---|
| D-α 依赖边界静态检查 | 扫描业务/服务/任务层 import，禁直禁受保护适配器；违规即失败；复用 `ALLOWED/FORBIDDEN` 常量与既有攻击链用例 | M5b 契约 | Linux 隔离单测 + 静态扫描 | 无 |
| D-β 撤销/变更事件订阅 | Provider 侧模式切换/授权撤销失效/代际变更事件钩子；闸门/入口/任务侧订阅；失效即拒绝，不替代核验复读 | 现有注册表/授权服务 | Linux 隔离注入用例 | 无（机制内聚） |
| D-γ UI 切换与例外入口 | 办公/居家切换控件接 `ModeSwitchService`；例外申请/确认/明细上限呈现接 `PolicyGate`；上限值拍板 | D-β（状态事件）；批次 A 骨架 | Linux offscreen | 真实来源验收随 D-δ |
| D-δ 生产权威上下文 + 执行层重验闭环 | 真实来源提供者接通 `ModeStateStore` 同等 fail-closed 校验；补齐 OI-7 执行前授权重验；生产形态缺失/损坏/伪造零副作用 | 挂账①解除；D-α/β/γ | 隔离负向注入 + 真实来源环境验收 | **挂账① A 类未解除前不开放** |
| 后置专题 | TASK/TTL 生命周期、多次/多对象授权；跨进程线性化；Windows 全量实测 | 各自专项设计评审 | — | 不并入批次 D 首批 |

## 8. 安全边界（本批及后续沿用，不可削弱）

- 上下文提供者异常/不可用/来源缺失/模式或等级非法/代际错配一律 fail-closed 保守拒绝，不回退宽松默认。
- 授权失效、对象变化、模式切换后代际不符即拒绝；一次性授权不可复用、不可跨任务/跨签发器。
- 审计前置（意图落库 + journal 兜底）、PathGuard 路径复核、副作用前目标串行锁 + 模式锁、单次消费、完整性 HMAC、装配锚点配对，既有口径不降低。
- 本轮不连 N1 正式库/正式资料目录/真实云端；不执行真实上传/下载/删除/覆盖/迁移/对账/修复/清理；缤纷 S3 继续暂停，既有对象不动；RAR/7z/EPUB/MOBI/PDF/AZW 继续 unsupported；不为批次 D 开工授予 E1–E4 开发或执行许可；不解除生产授权、审计、PathGuard 门禁。

## 9. 测试基线（只读回归，未改源码/测试）

| 套件 | 命令 | 结果 |
|---|---|---|
| 定向（闸门/入口/授权/模式/上下文 11 套件） | `PYTHONPATH=src QT_QPA_PLATFORM=offscreen python3 -m pytest -q tests/test_policy_gate.py tests/test_entry_contract.py tests/test_entry_point.py tests/test_grant_service.py tests/test_d4_grant_entry.py tests/test_d5_grant_task_chain.py tests/test_d6_mode_switch.py tests/test_d6_mode_version.py tests/test_d7_batch_d_production_gate.py tests/test_d7_batch_d_r2_trusted_mode.py tests/test_context.py` | **282 passed in 40.90s**（0 failed） |
| 全量回归 | 清陈旧 `__pycache__` 后 `PYTHONPATH=src QT_QPA_PLATFORM=offscreen python3 -m pytest -q` | **2212 passed, 2 skipped, 0 failed in 434.72s**（107 warnings）；2 skipped 为既有 Windows 专用用例 |

- **Windows 未实测**：offscreen 结果不冒充 Windows 验收。

## 10. 证据索引

- 上下文/注册表/存储：`security/context_provider.py`、`security/sec_context.py`、`security/mode_registry.py`、`security/mode_state_store.py`
- 准入闸门/矩阵/映射：`security/policy.py`、`security/policy_gate.py`、`security/action_mapping.py`
- 授权模型/绑定/入口/凭证：`security/grant_service.py`、`security/grant_binding.py`、`security/entry_point.py`、`security/entry.py`、`security/issuer.py`、`security/permit.py`、`security/ticket.py`、`security/confirm_service.py`
- 审计：`security/audit_service.py`；ORM 行：`library/orm.py`（`auth_grants`/`auth_grant_objects`/`mode_state`/`security_audit_events`/`audit_intents`/`confirm_credentials`）
- 模式切换：`tasks/mode_switch.py`；呈现：`ui/presentation.py`、`ui/app.py`、`ui/main_window.py`
- 测试：`tests/test_entry_contract.py`、`test_entry_point.py`、`test_policy_gate.py`、`test_grant_service.py`、`test_d4_grant_entry.py`、`test_d5_grant_task_chain.py`、`test_d6_mode_switch.py`、`test_d6_mode_version.py`、`test_d7_batch_d_production_gate.py`、`test_d7_batch_d_r2_trusted_mode.py`、`test_g0_d5_10_write_bypass_four_check.py`
- 既有风险登记：`docs/stage2d-impl_D7-生产启用准备与剩余风险清单.md` §2.1/2.2/2.3/2.4/2.8；覆盖矩阵 `docs/NCM2.0_第二阶段专题覆盖矩阵.md` 04/09 行

## 11. 未改动声明

- 本轮未改业务源码、未改测试、未改数据库/配置、未迁移 Schema；无生产源码或测试文件纳入本批提交。
- 未接云端、未接触 N1 正式库、正式资料目录或真实备份；缤纷 S3 继续暂停；生产授权挂账状态不变。
- 本批停在待 ChatGPT 独立复核；不自行宣布批次 D 通过，不启动 D-δ 及后续施工。
