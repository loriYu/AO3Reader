# NCM2 批次 D-γ R1 · 跨线程投递与授权列表失败可见性修复 · 交付说明

> 开工基线：NCM2 HEAD `da2cd46accc7ff435ae4a2433505391b7bf7e767`（= `origin/main`，D-γ Raw 留证提交；其上功能提交 `837ffa2c0031569ac5ed885d3d7842de1359114a`）。
> N1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207 快照）。
> 本批仅修 ChatGPT 独立复核发现的两个问题；不启动 D-δ，不扩大改动范围。

## 一、复核发现与修复结论

### 问题 1：Qt UI 跨线程安全

- 现状：D-β `ContextEventBus.publish()` 为同步分发，订阅回调在事件发布线程执行；D-γ 页面回调此前直接刷新 `QLabel` / `QTableWidget`，事件若由任务工作线程发布会构成跨线程操作 Qt 控件。
- 修复：
  - 事件回调（`_on_context_event` / `_on_revoke_event`）不再触碰任何 Qt 控件，只通过 Qt 队列信号（`_sig_refresh_context(int)` / `_sig_refresh_grants()`）把刷新请求投递到页面所属 GUI 线程。
  - GUI 线程槽位（`_refresh_context_versioned` / `_refresh_grants`）收到请求后重新读取 `ModeRegistry.snapshot()` 与 `GrantService.list_grants()`。
  - 事件载荷仍只是通知，不作授权凭证；模式 / 范围事件的 `mode_version` 旧代际过滤保留在 GUI 槽位；`GRANT_REVOKED` 的 `version=0` 继续按事件类型处理，不参与模式代际比较。
  - 页面关闭置 `_closed` 标记并取消订阅；已排队但未执行的刷新请求在槽位内直接返回，不访问已销毁控件。
  - 未通过锁控件、发布线程直接调用 refresh 等方式规避；未改变 D-β 总线的同步语义，未把本批扩大成跨进程事件系统。

### 问题 2：授权列表读取失败必须可见

- 现状：`_refresh_grants()` 在 `list_grants()` 抛异常时清空表格并返回，空表无法区分"没有授权记录"与"读取失败"。
- 修复：
  - 表格下方新增独立状态提示 `_grants_hint`：正常空列表显示"当前没有授权记录"；读取抛异常显示"授权列表读取失败（保守呈现）"；恢复成功后清除错误状态并展示真实记录。
  - 读取失败不显示空列表作为成功结果；不据失败推断授权有效，不改变任何授权状态。
  - 拒绝原因等自由文本经既有 `PresentationController.error_text(...)` 脱敏后展示，未新增平行脱敏机制；既有敏感字段白名单保持不变。

## 二、本批实际改动

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/ui/pages/security_status_page.py` | 新增队列信号跨线程投递；关闭标记与槽位守卫；授权列表空 / 失败 / 恢复状态提示；拒绝原因走既有脱敏；新增线程标识测试可观察接口 |
| `tests/test_d_gamma_security_status_ui.py` | 新增 7 例 R1 定向用例（跨线程模式 / 撤销投递、关闭后待处理刷新、空表 / 失败 / 恢复、拒绝原因脱敏） |

> 未改 D-α AST 依赖边界扫描器；未改 D-β `ContextEventBus` 既有事件语义；未改 `ProtectedOperationEntry` / `ProtectedAdapter` / `PolicyGate` / PathGuard / 审计前置 / 副作用前锁 / ONCE / HMAC / 授权状态机 / 许可签发消费撤销 / 生产权威来源与执行层重验。

## 三、安全边界保留

- 未放宽 fail-closed；未改单次消费 / 一次性授权契约；未扩展 TASK/TTL、多次授权、多对象授权、跨进程能力。
- 事件仍是进程内通知；页面收到事件后仍重读权威快照 / 授权列表，事件通知不等于授权凭证。
- 未解除 UV-7、UV-10 或 Windows 门禁；未连 N1 正式库、正式资料目录或真实云端；未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理；缤纷 S3 继续暂停；未授予 E1–E4 许可。

## 四、Linux / Windows 实测边界

- 本批在 vm Linux（Python 3.12.11，`QT_QPA_PLATFORM=offscreen`）执行；无 Windows 实机，未在 Windows 跑 pytest。队列信号基于 Qt 自带线程亲和投递，无新增平台相关 API；Linux offscreen 结果不冒充 Windows 验收，Windows 差异留待后续实机回归。
