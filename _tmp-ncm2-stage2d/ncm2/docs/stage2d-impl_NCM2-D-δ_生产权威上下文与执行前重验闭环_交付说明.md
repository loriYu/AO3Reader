# NCM2 批次 D-δ · 生产权威上下文来源与执行前重验闭环 · 交付说明

> 开工基线：NCM2 HEAD `d807961d631a922a571e891aa985a4a7749e3965`（= `origin/main`，D-γ R1 Raw 留证提交；其上功能提交 `627559fc27db050660517666d8ec3836f4b50244`）。
> N1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207 快照）。
> 本批解决挂账① / UV-10（生产权威模式来源可信链，本地隔离段）与 OI-7（执行前权威上下文重新核验）；不自行宣布 D-δ 通过，不启动 D-δ 之后批次或 E1–E4。

## 一、盘点结论（开工前只读取证）

现有装配链（生产形态 AppContext）：

`ModeStateStore`（隔离 SQLite 单行表 `mode_state`）→ `ModeRegistry.from_store` →
`SecurityContext(registry=)` → `PolicyGate(provider=registry)` →
`ProtectedOperationEntry(mode_registry=registry)`。

入口 `execute()` / `begin_batch()` / `execute_in_batch()` 既有流程：首次读快照 → 授权首核 →
当场凭证核验 → covers 覆盖 → permit.check → 审计意图 → 对象复核 → 目标锁 →
模式锁内版本栅栏 → 确认凭证 → 锁内二次核验占用 → 消费许可 → STARTED → 分发。

### 识别出的缺口（本批据此收口）

1. **OI-7 临界区内未重读权威快照**：原模式锁内只把入口快照与 `registry.current_version()`
   比版本号，授权复核 / 确认 / STARTED 仍用入口快照的 mode / version / auth；入口快照读取到
   拿锁之间存在上下文漂移窗口。
2. **注册表读取异常被归到通用异常 → UNCERTAIN**：fail-closed 口径下应判保守拒绝。
3. **权威来源严格校验内联在 store 内**：未抽出共享；未来外部来源无统一 fail-closed 校验口径。

## 二、本批实际改动

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/security/authoritative_source.py` | 新增：`PersistedModeState` 不可变记录、`validate_authoritative_state` 共享严格校验、`ModeSource` Protocol（load / persist）契约。非法模式 / 非法等级 / 非负整数代际任一不符即抛 `SecurityContextUnavailableError`，不在来源层静默降级为 ro 或默认模式。 |
| `src/ncm2/security/mode_state_store.py` | 重构：删除内联校验与 `PersistedModeState`，委托到 `authoritative_source`；对外名 `ModeStateStore`、兼容转发 `_validate` 与单行主键 `current` 保持不变。 |
| `src/ncm2/security/entry_point.py` | 三处资格登记临界区（`begin_batch` / `execute` / `execute_in_batch`）在副作用分发前重读 fresh 权威快照；`_resolve_mode_snapshot` 读取异常 fail-closed 收口；新增 `_fresh_authoritative_snapshot` / `_snapshot_stale`；临界区按 fresh 快照重做 covers 覆盖复核、确认闸门、授权二次核验占用与 STARTED 留痕。 |
| `tests/test_d_delta_authoritative_context.py` | 新增 11 例定向用例（见测试记录）。 |

### 执行前重验闭环（OI-7）

- 入口首读快照仅用于首次只读核验；进入资格登记临界区（同一把注册表定序锁）后，
  经 `_fresh_authoritative_snapshot` 重读注册表当前权威快照。
- 重读失败 / 不可用 / 模式不可识别 → `SecurityContextUnavailableError` → 保守拒绝，零副作用。
- 与入口快照在**代际 / 模式 / 授权等级**任一漂移即判旧快照失效（`_snapshot_stale`），
  拒绝取得资格；不沿用页面展示快照、任务创建时授权结果或事件载荷。
- 临界区内按 fresh 快照复核许可授权等级覆盖；授权被缩小后旧许可不得放行。
- 未装配注册表的兼容 / 隔离形态原样返回入口快照，不新增权威来源，保留既有口径。

### 权威来源边界（挂账① / UV-10 本地段）

- 生产 HOME/OFFICE 模式、授权等级、代际的唯一可信取值来自装配注入的 `ModeRegistry`，
  注册表再经 `ModeSource` 后端加载 / 落盘。
- UI 选择、本地内存缓存、事件载荷、构造默认值都不能伪装成生产权威状态
  （用例 `test_constructor_default_and_event_payload_do_not_override_authority`）。
- 来源缺失返回 `None`（注册表构造保守不可用态）；不可读 / 损坏抛不可用错误。
- 事件仍只负责通知刷新，绝不是执行授权凭证；执行层判断一律重读权威快照。

## 三、安全边界保留（未改动）

- 未改 D-α AST 模块依赖边界扫描器。
- 未改 D-β `ContextEventBus` 既有同步分发语义与事件类型。
- 未改 `ProtectedOperationEntry` / `ProtectedAdapter` / `PolicyGate`；未改 PathGuard、
  审计前置、副作用前锁、ONCE / max_uses=1、HMAC、授权状态机、许可签发 / 消费 / 撤销逻辑。
- 未扩展 TASK / TTL、多次授权、多对象授权、跨进程能力。
- 未改生产权威来源接入之外的执行层重验之外链路；未接 N1 正式库 / 正式目录 / 真实云端。

## 四、仍未关闭的边界（据实记录，不销账）

- **挂账① / UV-10 残余**：真实设备 / 系统 / 受控标识来源的端到端可信链仍未接通；本批只接通
  本地隔离 SQLite 后端 + 共享 fail-closed 校验 + 执行前重读闭环。外部来源端到端可信链留待后续批次。
- **UV-7 未解决**：跨进程 / 跨机器分布式并发线性化、多端授权同步、悬挂 issued 回收仍未关闭，
  首版限单实例；本批不宣称已解决。
- **Windows C1–C4 未实测**：全部用例在 vm Linux offscreen 执行，Linux offscreen 不冒充 Windows 验收。
- 其他沿用 A / C 类挂账（D5-2、D5-6、D5-9、D5-10、D5-3、D5-7、D5-8）见既有缺口矩阵 §6.4，本批不涉及。

## 五、测试结果（详见测试记录）

- D-δ 定向：11 passed；定向 + 可信模式 + 生产闸门：42 passed（0 failed）。
- 安全相关回归：343 passed（0 failed）。
- 全量回归：2280 passed, 2 skipped, 0 failed（280.47s，107 warnings）。

## 六、Linux / Windows 实测边界

- 本批在 vm Linux（Python 3.12.11，`QT_QPA_PLATFORM=offscreen`）执行；无 Windows 实机，
  未在 Windows 跑 pytest。新逻辑为进程内注册表重读与锁内复核，无新增平台相关 API；
  Windows 差异留待后续实机回归。

## 七、交付物

- 功能代码 + 测试 + 本交付说明 + 测试记录 + 定向 / 相关回归 / 全量结果留存。
- Raw 指纹核验记录见同前缀 `_Raw指纹核验记录.md`（push 后按 main 分支取 Raw 比对）。
