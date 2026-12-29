# NCM2 批次 D-β · 上下文撤销 / 变更事件订阅通道 · 交付说明

> 开工基线：NCM2 HEAD `d06a71608336a433c2116977516c7bbd8f277449`（= `origin/main`，D-α-R1 Raw 留证提交；其上功能提交 `b5e4c4275c2fc7c8d630dbeeffb3fd1313e2e788`，`git fetch` 核对一致，工作区除 `__pycache__/`、`dev/`、`logs/` 外干净）。
> N1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207，快照 `_tmp-ncm1-source-audit/source/novelcloud/`）。
> 批次归属：批次 D · D-β 上下文撤销 / 变更事件订阅通道；只建设进程内事件通道机制与隔离环境验证，不启动 D-γ UI 切换与例外入口、D-δ 生产权威上下文与执行层重验。

## 一、开工前核对结论（回代码取证，非凭口语）

- 既有上下文提供者只有只读 `snapshot()` 契约；全仓此前无 subscribe / unsubscribe / observer / event_bus / on_change / on_revoke / dispatch / publish 回调或事件通道。
- 审计层 `audit_service.py` 的 `EVENT_MODE_SWITCH` / `EVENT_GRANT_REVOKED` / `EVENT_GRANT_INVALIDATED` 等是**落库审计日志类型**，不是订阅通知机制，本批未复用为事件总线。
- 模式 / 授权 / 代际唯一进程内定序点仍是 `ModeRegistry`（一把 RLock 内原子更新 mode + authorization + 递增 `mode_version`，权威后端先落盘后提交内存）；事件总线不参与该定序。
- 授权生命周期终态路径（`revoke / reject / mark_mismatch / expire`）走既有状态机白名单与完整性标签；本批只在撤销（`REVOKED`）终态后挂通知事件，其余终态保持既有静默口径。

## 二、本批实现（最小改动，仅事件通道 + 可选注入点）

### 1. 新增进程内事件总线 `security/context_events.py`

- 事件类型：
  - `MODE_CHANGED`：运行模式变化；
  - `AUTHORIZATION_CHANGED`：授权范围等级变化；
  - `GRANT_REVOKED`：授权撤销（终态）。
- 不可变事件 `ContextEvent`：白名单载荷字段 `kind / version / subject / mode / authorization / grant_id / issued_at`。
- `ContextEventBus`：线程安全（RLock），提供 `subscribe(handler, kinds=...)` / `unsubscribe(sub)` / `subscriber_count()` / `recent_handler_errors()`；订阅句柄 `Subscription` 支持 `unsubscribe()` / `close()` 与上下文管理，取消后不再收到事件，可幂等关闭。
- 分发语义：锁内快照当前匹配订阅者后在锁外逐个调用；单个订阅者抛异常被隔离记录，不静默阻断其他订阅者；无订阅者时安全返回。
- 版本代际：事件携带 `version`（模式事件取 `mode_version`；撤销事件无数字代际记 0），供订阅者丢弃旧版本事件、避免旧状态覆盖新状态。
- 隐私：事件不携带许可凭证、HMAC / 完整性标签、对象摘要、目标盘 / 路径、任务参数、签发身份等敏感字段；字段集合与 `EVENT_PAYLOAD_FIELDS` 白名单严格相等。

### 2. 注册表 / 授权服务可选注入点

- `ModeRegistry(..., bus=None)`：`switch_to` 在切换成功后，按前后差异发布事件——模式变了发 `MODE_CHANGED`，授权等级变了发 `AUTHORIZATION_CHANGED`；事件版本 = 切换后权威 `mode_version`。总线为 `None` 时保持既有无事件行为。
- `GrantService(db, ..., bus=None)`：撤销终态（`REVOKED`）后在会话外发布 `GRANT_REVOKED`，载荷只带 `grant_id`；回调失败不回滚状态、不恢复旧授权。拒绝 / 漂移 / 过期终态不发布本批事件。
- 两处均为**可选注入**，未注入时构造签名与既有装配完全兼容；未改动状态机、核验、占用与完整性逻辑。

### 3. 生产装配接线边界

- 本批**未**在 `context.py` 装配容器内新建共享总线槽位，也未把总线接入生产权威来源；生产形态下注册表 / 授权服务如何共享同一总线实例，归 D-δ 生产权威上下文与执行层重验一并接线。本批仅提供可选注入点与隔离验证。

## 三、本批实际改动

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/security/context_events.py` | 新增：事件类型常量、不可变事件、订阅句柄、进程内事件总线（订阅 / 取消 / 类型过滤 / 异常隔离 / 版本代际 / 隐私白名单） |
| `src/ncm2/security/mode_registry.py` | 新增可选 `bus` 参数；切换成功后按差异发布模式 / 授权变化事件；不改动定序锁与权威落盘顺序 |
| `src/ncm2/security/grant_service.py` | 新增可选 `bus` 参数；撤销终态后发布撤销事件；不改动状态机白名单、核验、一次性占用与完整性标签 |
| `src/ncm2/security/__init__.py` | 导出事件类型、事件、总线与订阅句柄 |
| `tests/test_d_beta_context_events.py` | 新增 16 例定向用例（见测试记录） |

> 本批未改业务服务、任务处理器、授权模型 / Schema、许可、执行入口、适配器实现、UI、配置；未进入 C 阶段，未动回刷预览与暂存清单定位。

## 四、既有安全机制全部保留

- 未改 `ProtectedOperationEntry` / `ProtectedAdapter` / `PolicyGate` / PathGuard / 审计前置 / 副作用前目标串行锁 + 模式锁 / ONCE 单次消费 / 完整性 HMAC / 装配锚点；未放宽 fail-closed。
- 事件只是通知：订阅者收到事件后仍须重新读取权威上下文快照与许可复核；总线本身不读取权威来源、不改变授权状态、不做旧授权恢复。
- 事件通道为**单实例进程内内存总线**，明确不是跨进程 / 跨机器事件系统，也不是生产权威事件系统；跨进程线性化、多端同步、跨进程悬挂回收沿用 UV-7 挂账。

## 五、边界与未启动项

- 不连 N1 正式库、正式资料目录或真实云端；不执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 修复 / 清理；缤纷 S3 继续暂停，既有对象不动。
- 不解除挂账①（UV-10）、UV-7 与 Windows 环境门禁；不宣称已接通生产权威模式 / 授权来源；不为批次 D 开工授予 E1–E4 开发或执行许可。
- TASK/TTL、多次授权、多对象授权、跨进程能力未扩展；D-γ UI 切换与例外入口、D-δ 生产权威上下文与执行层重验均未启动。

## 六、Linux / Windows 实测边界

- 本批在 vm Linux（Python 3.12.11，`QT_QPA_PLATFORM=offscreen`）执行；无 Windows 实机，未在 Windows 跑 pytest。事件总线基于标准库线程锁与普通对象分发，无平台相关 API；Linux offscreen 结果不冒充 Windows 验收，Windows 差异留待后续实机回归覆盖。
