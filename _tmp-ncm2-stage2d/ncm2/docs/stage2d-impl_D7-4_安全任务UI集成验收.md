# NCM 2.0 · D7-4 安全 / 任务中心 / UI 集成验收（stage2d）

> 子阶段：D7-4。前置：D7-1 矩阵第四 / 五节；D7-2、D7-3 复核记录。
> 口径：仅以当前源码与隔离测试为证据；隔离临时库 / 隔离目录；未连真实云盘、未写正式库。
> 本轮性质：安全机制隔离闭环复核、生产可信链缺口确认、任务中心 / UI 集成现状核对；不扩大为 UI 重构，不擅自接生产上下文。

## 一、安全机制隔离闭环复核（定向回归）

### 1.1 本轮定向读数（隔离 Linux）

| 分组 | 文件 | 读数 |
| --- | --- | --- |
| D4/D5/D6 安全专项 | `test_d4_grant_entry`、`test_d5_grant_task_chain`、`test_d5_r2_batch_grant`、`test_d5_r2_empty_change`、`test_d5_r3_empty_change_production`、`test_d5_task_chain_concurrency`、`test_d6_audit_chain`、`test_d6_audit_service`、`test_d6_c_confirm`、`test_d6_c_workflow_version`、`test_d6_entry_audit_gate`、`test_d6_mode_switch`、`test_d6_mode_version`、`test_d6_permission_denied_audit`、`test_policy_gate`、`test_permit`、`test_entry_point`、`test_entry_contract`、`test_grant_service`、`test_grant_startup_resilience`、`test_zzz_grant_startup_wiring`、`test_context` | **378 passed** |
| 任务中心非 UI | `test_tasks`、`test_scheduler`、`test_progress`、`test_recovery`、`test_task_entry_integration`、`test_task_recovery_runtime`、`test_d5_task_chain_concurrency` | **45 passed** |
| UI 三文件（独立进程） | `test_ui_app` / `test_ui_b5` / `test_ui_preview_consistency` | **8 + 5 + 12 = 25 passed** |
| D6-D 三态脱敏 | `test_d6_d_ui_presentation`(13) / `test_d6_d_privacy_leak_closure`(15) / `test_d6_d_privacy_platform_search`(7) | **35 passed** |

### 1.2 机制闭环结论（源码事实）

| 机制 | 落点 | 结论 |
| --- | --- | --- |
| 统一执行入口 / 许可 / 票据 / 结局分类 | `security/entry_point.py`、`permit.py`、`ticket.py`、`result.py` | 【源码确认】【实际测试】隔离闭环。 |
| 授权持久化 / 一次性 / 原子占用 / 终态 | `grant_service.py` + `auth_grants`/`auth_grant_objects` | 【源码确认】【实际测试】。 |
| 任务链可信绑定 / 重建核验 / 不可自拼装 | `tasks/grant_task_service.py` + 三条写路径 | 【源码确认】【实际测试】。 |
| 审计落库 / 脱敏 / 意图补写 | `audit_service.py` + `security_audit_events`/`audit_intents` | 【源码确认】【实际测试】。 |
| 模式版本栅栏 / 任务分类 / 恢复三档 | `mode_registry.py`、`tasks/mode_switch.py` | 【源码确认】【实际测试】（进程内）。 |
| 二次确认 / 一次性凭证防重放 | `confirm_service.py` + `confirm_credentials` | 【源码确认】【实际测试】。 |
| 三态 visibility / 隐私脱敏 | `policy_gate.py`、`presentation.py` | 【源码确认】【实际测试】。 |

## 二、生产可信链注入缺口（挂账①，源码确认仍成立）

### 2.1 已备组件（安全层齐备）

- `security/context_provider.py`：`ContextProvider` Protocol、`ContextSnapshot`、`LocalModeProvider`。
- `security/mode_registry.py::ModeRegistry`：进程内模式状态源 + RLock 唯一定序锁 + 版本栅栏；`entry_point` 与 `grant_task_service` 均接受可选 `mode_registry`。
- `security/policy_gate.py::PolicyGate`：基于注入 Provider 的准入决策，Provider 缺失 / 异常保守拒绝。
- `ui/presentation.py::PresentationController`：接受可选 `gate: PolicyGate`，`gate_assembled()` 标识是否装配；未注入时 `decide` 走保守分支。

### 2.2 未接线的生产装配链（缺口事实）

| 环节 | 现状 | 缺口 |
| --- | --- | --- |
| `context.py::attach_protected_entry` | 固定 `SecurityContext(mode="local", authorization="rw")`；未实例化 / 传入 `ModeRegistry` | 生产真实 HOME/OFFICE 模式来源未接入。 |
| `ui/app.py` | 构造 `GrantedTaskService(repo, grant_service, scheduler=...)` **未传 `mode_registry`**；未创建 `PolicyGate`/`ContextProvider` | 可信代际来源在生产链未闭环。 |
| `ui/main_window.py` | 构造 `MainWindow(...)` 未注入 `PolicyGate`/`presentation`；默认 `PresentationController()`（无闸门） | UI 准入三态在生产链未由闸门驱动。 |

> 结论：安全层组件齐备，但 AppContext → Entry → GrantTaskService → MainWindow 的生产可信链尚未连成一条；测试装配中注入闸门 / 注册表验证隔离行为，生产链路无端到端用例。挂账①**仍成立**。该接线属开放生产上下文，按门禁单独评审，本轮不改生产代码。

## 三、任务中心集成现状

| 项 | 源码事实 | 结论 |
| --- | --- | --- |
| 任务模型字段 | `tasks/models.py::TaskRecord`：task_type/source/status/context_json/params_json/stage/进度/错误/结果/恢复态 | 【源码确认】无类别分组列（本地 / 云端 / 临时授权）、无所属模式列。 |
| 读取器 | `library/tasks_reader.py::TaskReader.list_tasks` 仅按状态列表返回 `TaskView`，不分组 | 【源码确认】无本地 / 云端 / 待确认 / 被阻止分组视图。 |
| 拦截事件数据层 | `security_audit_events` 字段：event_id/event_type/mode/actor/grant_id/task_id/subject/category/action/target/scope_ref/snapshot_digest/result/reason/detail_json；含 `PERMISSION_DENIED`/`DEFAULT_DENY` 等拦截类 | 【源码确认】拦截事件数据已落审计表、字段可承接任务关联与阻止原因；但任务中心 UI 无独立被阻止分组视图，未单列拦截事件入口。 |
| 调度 / 恢复 | 九态状态机、并发 / 互斥 / 指纹 / 取消 / 进度 / 日志 / 结果 / 恢复 reconcile | 【源码确认】【实际测试】45 passed。 |

## 四、UI 集成现状

| 已落地 | 位置 | 结论 |
| --- | --- | --- |
| 主窗口 / 导航 / 主题 | `main_window.py`、`theme.py` | 【源码确认】【实际测试】。 |
| 资料列表（搜索 / 筛选 / 排序 / 列表模式） | `pages/library_page.py` | 【源码确认】【实际测试】；列显隐 / 顺序配置未落地。 |
| 资料详情 | `pages/detail_page.py` | 【源码确认】【实际测试】；正文 / 番外 / 候选 / 副本位置页签无数据支撑。 |
| 任务中心页 | `pages/tasks_page.py` | 【源码确认】只读展示，无分组。 |
| 操作记录页 | `pages/records_page.py` | 【源码确认】元数据操作记录可查。 |
| 编辑 / 批量对话框 | `dialogs.py`（EditBook / Batch） | 【源码确认】6 字段本地闭环；服务端改名 / MOVE 未进入。 |

**未落地旧版页面**（D7-1 §5.7 已列）：导入队列、待整理确认、归档浏览、最近删除、待删除、待删队列、云盘账户、云端对账、密码库、规则词库、运行日志、设置；对话框 D1–D18 多数未重构。

## 五、挂账复核（成立性以源码为准）

| 挂账 | 复核结论 |
| --- | --- |
| 2. 归档取源只读凭证业务层直签 | **仍成立**。`archive_service.archive` 经 `entry.issue_permit(READ_ONLY_QUERY, ...)` 当场签只读许可（L286 附近），分发本地网关 `read_bytes`，无写副作用；未走授权记录链。只读性质可确认，直签路径待专题收口。 |
| 6. `preview_digest` 未按重建对象重算 | **仍成立**。`grant_task_service.resolve_binding` L201–212：对象集合由 provider 按当前任务重建，`param_digest` 按当前 params 重算；`preview_digest` 直接取 `record.preview_digest`，未按本次重建对象刷新。对象漂移由对象集合 `_objects_equal` 比对兜底，预览摘要本身不随重建重算。 |
| 10. batch-metadata 等创建路径绕过入口 | **仍成立（受限）**。`main_window` 三个提交入口（meta-edit L219 / undo L235 / batch L251）存在 `if self._grant_tasks is None` 回退：直调 writer 或直 `scheduler.submit`，不经授权确认链。生产装配 `app.py` 注入了 `grant_tasks`（非 None），当前生产形态不走回退；回退仅在 grant_tasks 未装配的隔离 / 测试形态可达。属备用绕过路径，需专题确认是否在生产形态移除该回退。 |

## 六、代码整洁候选项（非阻断，随门禁评审）

- **C-1**：`archive_service._compatible_permit` L110 访问入口私有 `_isolated_test`；与 writer 走公开 `legacy_chain_allowed` 口径不统一。两者等价，行为一致；收口为公开属性留待评审，本轮不改生产代码。

## 七、D7-4 结论

- D4/D5/D6 安全机制在隔离环境闭环成立，定向回归全绿；任务中心调度 / 恢复 / 任务链隔离可用；UI 已落地页面隔离行为全绿。
- 生产可信链（挂账①）尚未接线；任务类别 / 模式字段与 UI 分组视图缺失；多数旧版页面 / 对话框未落地。这些缺口如实披露，不判为已交付。
