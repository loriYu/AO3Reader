# NCM2 批次 D-γ · 模式切换与授权交互界面 · 交付说明

> 开工基线：NCM2 HEAD `cbf1b22fe71bc832383eb8d6970309c631529566`（= `origin/main`，D-β Raw 留证提交；其上功能提交 `b26d48dcdd8d23f4c4f62e9db9358d6628a6cfea`，`git fetch` 核对一致，工作区除 `__pycache__/`、`dev/`、`logs/` 外干净）。
> N1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207 快照）。
> 批次归属：批次 D · D-γ 模式切换与授权交互界面；只做状态呈现 + 既有服务入口接线，不启动 D-δ 生产权威上下文与执行层重验。

## 一、开工前核对结论（回代码取证，非凭口语）

- 既有 `ModeRegistry.snapshot()` 返回 `ContextSnapshot(mode, authorization, available, raw_mode, mode_version)`；`GrantService.list_grants()` 返回授权记录列表；`ModeSwitchService.switch_to(mode, authorization)` 是既有模式切换编排入口。
- D-β 已提供 `ContextEventBus` 与 `MODE_CHANGED` / `AUTHORIZATION_CHANGED` / `GRANT_REVOKED` 三类事件；本批直接复用，不另造平行事件机制。
- 既有 UI 无任何模式 / 授权状态页；`MainWindow` 此前只持有 `policy_gate`、`mode_switch`，未持有 registry / grant_service / bus。
- 试用隔离形态（`trial_app`）不装配 registry / grant_service / bus；新页面及其导航必须在这些依赖为 `None` 时优雅降级、不挂导航。

## 二、本批实现（最小改动，仅状态呈现 + 既有入口接线）

### 1. 新增状态页 `ui/pages/security_status_page.py`

- 只做权威状态呈现与既有服务入口接线：当前模式（居家 / 办公）、授权等级（只读 / 读写）、可信状态、模式代际、模式来源（原始模式串 `raw_mode`）、授权记录表格（授权标识 / 动作 / 范围 / 关联任务 / 状态 / 说明）。
- 模式 / 授权状态一律以 `ModeRegistry.snapshot()` 与 `GrantService.list_grants()` 当场读取的权威状态为准；D-β 事件只触发"重新读取权威状态"，事件载荷本身不作为授权凭证，也不覆盖重读结果。
- 模式切换经既有 `ModeSwitchService.switch_to(...)` 执行；页面不直接改写注册表，不直连授权签发 / 占用 / 撤销。
- 订阅三类事件：`MODE_CHANGED` / `AUTHORIZATION_CHANGED` 走同一上下文回调，`GRANT_REVOKED` 走独立撤销回调；页面 `closeEvent` 取消全部订阅。
- 代际防旧覆新：模式 / 范围事件按 `mode_version` 代际丢弃旧版本事件；`GRANT_REVOKED` 的 `version=0` 是当前既定语义，**不**与模式版本做全局递增比较，按事件类型 + `grant_id` 单独处理。
- 保守呈现：registry 未装配、快照不可用（`available=False`）或读取抛异常时，模式 / 等级 / 来源一律显示"未知"，状态标注"未装配 / 不可用 / 读取失败（保守拒绝）"，不伪造 home / ro / rw；授权列表读取失败不伪造空有效授权。
- 隐私：表格只展示白名单字段，不展示 `preview_digest` / `param_digest` / 目标路径 / 签发身份 / 对象摘要等敏感字段；阻止原因经 `PresentationController.error_text` 脱敏。
- 回调异常不外泄：页面订阅回调内部 try/except 吞掉异常，不导致授权状态回退；总线侧已隔离其他订阅者。

### 2. 主窗口接线 `ui/main_window.py`

- 构造新增可选 `bus` / `registry` / `grant_service` 参数；`security_page` 仅在 `bus` 或 `registry` 非 `None` 时构造，否则为 `None` 并被导航过滤。
- 导航项 `("权限模式", "security_page")` 纳入栈与隐私刷新循环；切到该页时调用 `_refresh()` 重读权威状态。
- 既有 `test_ui_app.py` 无 registry / bus 的装配形态保持 `security_page=None`，导航项被过滤，既有断言不被打破。

### 3. 生产装配共享总线 `ui/app.py`

- 在 `attach_database` 后创建进程内共享 `ContextEventBus()`，传给 `attach_grant_service(db, bus=...)` 与 `attach_mode_registry(database=db, bus=...)`；`MainWindow` 一并传入 bus / registry / grant_service。
- 注册表与授权服务共享同一总线实例；未注入总线的既有装配形态保持 D-β 行为不变。

### 4. 可选 bus 注入点透传

- `AppContext.attach_grant_service(..., bus=None)` / `attach_mode_registry(..., bus=None)` 与 `ModeRegistry.from_store(store, bus=None)` 增加可选 bus 形参并向下透传；未注入时签名与既有装配完全兼容。

## 三、本批实际改动

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/ui/pages/security_status_page.py` | 新增：权限与模式状态页（权威状态展示、事件订阅 / 取消、代际防旧覆新、保守拒绝、隐私白名单、既有切换入口接线） |
| `src/ncm2/ui/main_window.py` | 可选 bus / registry / grant_service 接入；页面构造 / 导航 / 入栈 / 刷新 / 隐私循环；None 降级过滤 |
| `src/ncm2/ui/pages/__init__.py` | 导出 `SecurityStatusPage` |
| `src/ncm2/ui/app.py` | 生产装配创建共享总线并透传注册表 / 授权服务 / 主窗口 |
| `src/ncm2/context.py` | 两个 attach 方法增加可选 bus 形参透传 |
| `src/ncm2/security/mode_registry.py` | `from_store` 增加可选 bus 形参透传 |
| `tests/test_d_gamma_security_status_ui.py` | 新增 12 例定向用例（见测试记录） |

> 本批未改业务服务、任务处理器、授权模型 / Schema、许可、执行入口、适配器实现、配置；未进入 C 阶段。

## 四、既有安全机制全部保留

- 未改 `ProtectedOperationEntry` / `ProtectedAdapter` / `PolicyGate` / PathGuard / 审计前置 / 副作用前目标串行锁 + 模式锁 / ONCE 单次消费 / 完整性 HMAC / 装配锚点；未放宽 fail-closed。
- UI 层不自行判定危险操作是否获准，不建立第二套授权状态或绕过现有状态机；任何实际操作仍经既有授权与执行入口。
- 事件只是通知：页面收到事件后仍重新读取权威快照 / 授权列表；事件通知不等于授权凭证，事件通知丢失或订阅失败时页面不据此假定授权有效。
- 页面为单实例进程内 UI 视图；事件总线仍是 D-β 的进程内内存通道，不是跨进程 / 跨机器事件系统，也不是生产权威事件系统（UV-7 继续挂账）。

## 五、边界与未启动项

- 不连 N1 正式库、正式资料目录或真实云端；不执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 修复 / 清理；缤纷 S3 继续暂停，既有对象不动。
- 不解除挂账①（UV-10）、UV-7 与 Windows 环境门禁；不宣称已接通生产权威模式 / 授权来源；不实现生产权威来源接入（归 D-δ）；不为批次 D 开工授予 E1–E4 开发或执行许可。
- TASK/TTL、多次授权、多对象授权、跨进程能力未扩展；D-δ 生产权威上下文与执行层重验未启动。
- 本批页面不直连授权签发 / 确认 / 撤销动作；授权任务流仍走既有 `GrantService` 状态机与执行入口，页面仅呈现其状态与被阻止原因。

## 六、Linux / Windows 实测边界

- 本批在 vm Linux（Python 3.12.11，`QT_QPA_PLATFORM=offscreen`）执行；无 Windows 实机，未在 Windows 跑 pytest。页面基于 PySide6 普通控件与既有服务调用，无新增平台相关 API；Linux offscreen 结果不冒充 Windows 验收，Windows 差异留待后续实机回归覆盖。
