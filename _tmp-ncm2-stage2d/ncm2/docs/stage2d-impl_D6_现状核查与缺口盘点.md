# NCM 2.0 · D6 现状核查与缺口盘点（只读核查，未编码、未接云端）

> 状态：D5 已经独立复核验收通过；本轮为 D6 启动前的**现状只读核查**，仅以实际读到的
> 源码为证据，逐条标注位置与行号。本轮**未修改生产源码、未写测试、未连接真实云盘、
> 未写正式库、未触碰缤纷云**。
> 阶段定位：设计稿 `stage2d_批次D设计说明.md` §13 分阶段计划——
> **D6 模式切换与审计**：切换活动任务检查与分类处理；UI 三态 / 脱敏接线；审计事件落库
> 与脱敏（准入 / 产出：T22、T23 通过；切换事件可追溯）。D7 为全量回归与交付，不在本轮。
> 本盘点不构成 D6 通过结论；范围与接缝经独立复核拍板后再进入编码。

## 一、核查范围与依据

- 设计稿：`docs/stage2d_批次D设计说明.md` §2.4（三态边界）、§8（模式切换与任务并发）、
  §9（审计事件 / 脱敏与保留）、§13（D6/D7 行）、测试 T17–T19、T21–T23、T35。
- 源码根：`F:\NCM\ncm2\src\ncm2\`；测试根：`F:\NCM\ncm2\tests\`。
- 证据分类口径：【源码事实】= 本地实际读到的代码与行号；【设计要求】= 设计稿规定；
  【缺口】= 现状与设计要求之差；【待拍板】= 设计稿标注需负责人 / 复核确认的项。

## 二、审计事件落库与脱敏（D6 核心）

### 2.1 表结构已就位【源码事实】

- `library/orm.py:214-238` `SecurityAuditEventRow`（表 `security_audit_events`）字段齐全：
  `event_id / event_type / mode / actor / grant_id / task_id / subject / category /
  action / target / scope_ref / snapshot_digest / result / reason / detail_json /
  created_at`。
- `library/orm.py:217-218` 类注释明确：**写入、脱敏、受控审计视图归 D6（`audit_service`），
  本批不提供任何审计事件写入路径**；敏感凭据不得进入本表任何字段。
- `db/database.py:24` `SCHEMA_VERSION = "6"`，D3 已建审计空表。

### 2.2 写入路径与服务缺失【源码事实 + 缺口】

- 全源码检索 `audit / 审计 / Audit`：除 `orm.py` 表结构与 `policy_gate.py` 原因码注释外，
  **不存在 `audit_service.py`，不存在任何向 `security_audit_events` 写入的代码路径**。
- `security/grant_service.py:18` 注释明确：审计事件落库归 D6。
- `security/entry_point.py`（统一执行入口）构造槽位 `:49-69` 当前只挂载
  `grant_service`；`execute` 各分支（拒绝 `:257-266 / 275-281 / 327-338`、占用 `:319-320`、
  结果分发 `:326`）目前**只回写授权状态与任务结果，不落审计事件**。
- 审计事件类型常量（设计稿 §9.2：`MODE_SWITCH / RECHECK_ON_RECOVERY` 等；执行结果类
  `EXEC_SUCCESS / EXEC_DENIED / EXEC_FAIL`）在源码中**尚未定义**；`event_type` 当前为
  自由字符串（`orm.py:224`），任务侧 `task_events.event_type` 同理（`tasks/models.py:72`）。

### 2.3 脱敏与受控视图现状【源码事实 + 缺口】

- `ui/theme.py:149-155` 仅暴露 `set_privacy_mask` / `privacy_mask_enabled` 开关钩子，
  注释为"后续专题接入完整脱敏体系，本批不替换字段"；**无字段级脱敏规则、无摘要展示、
  无审计查询视图**。
- 【设计要求】§9.3：敏感凭据 / 云盘密码 / 访问令牌 / Cookie 不得进入日志 / 审计 / 任务
  参数 / 异常文本，传入前剔除或脱敏；审计事件仅受控视图可见，不随普通列表 / 导出暴露；
  脱敏字段按身份摘要展示。
- 【待拍板】留存期限、可见范围、导出规则；设计稿明确本批不实现无限期保留、不多端同步。
  未拍板前按保守口径：不实现导出、不做远程同步，仅提供受控只读查询。

## 三、模式切换与活动任务分类处理（D6 第二项）

### 3.1 模式状态源现状【源码事实】

- `security/context_provider.py:89-135` `LocalModeProvider`：内存模式状态源，线程安全，
  `set_current(mode, authorization)` 可切换；`snapshot()` 内部异常收敛为 `available=False`。
- `security/sec_context.py:72-75` `SecurityContext.set_current` 同口径切换；
  `:102-122` `snapshot()` 桥接到规范 `ContextSnapshot`。
- `security/context_provider.py:83-86` `ContextProvider` Protocol **只声明 `snapshot()`，
  无撤销 / 变更事件订阅方法**。
- `security/sec_context.py:13-18` 注释明确：生产统一上下文提供者接口（运行模式来源、
  授权范围来源、**授权撤销 / 范围变更事件订阅**）由 04 专题定义，本批不提前引入上下文
  持久化、多端授权同步；接口落地并接入真实状态前，不得宣称"生产模式切换联动 / 授权
  实时联动"已验收。

### 3.2 切换活动任务分类处理现状【源码事实 + 缺口】

- 设计稿 §8：切换生效后强制刷新 UI 三态 / 脱敏与可用动作；排队中（QUEUED）执行前重验
  拒绝；执行中（RUNNING）在下一可中断检查点 / 下一动作前停止，已完成部分按
  UNCERTAIN / FAILED 留痕；重试 / 续跑必须重新核验，不继承已失效授权；**切换事件写审计**。
- `tasks/scheduler.py`：排队 `:98-110`、入队 `:112-123`、执行 `:236-267`、取消 `:179-181`；
  **无模式切换事件入口，无切换时对排队 / 在跑任务的分类检查与停止处理钩子**。
- `tasks/recovery.py:34-64` 启动归位：PENDING/QUEUED 重新入队，RUNNING/CANCEL_REQUESTED
  转 INTERRUPTED 待核验；**恢复链路不做授权 / 模式适用性重验挂钩（D5 执行前重验在入口
  层），切换事件也未落审计**。
- D5 既有执行前重验（`entry_point.py:255-266 / 319-320`）在任务实际执行时核验授权；
  但"切换时点主动分类在跑 / 排队任务并留痕"的调度层动作目前缺失。
- 【待复核拍板】D6 的切换分类处理落点：是在 `ContextProvider` 增加变更通知回调，还是
  在调度器侧增加切换检查方法；是否扩到挂账项 1（生产统一上下文提供者 / 事件订阅接口）。
  该扩面范围需独立复核确认，不擅自纳入。

## 四、UI 三态 / 脱敏接线（D6 第三项）

### 4.1 三态枚举与闸门产出现状【源码事实】

- `security/policy.py:85-91` `Visibility` 四态：`VISIBLE / REDACTED / HIDDEN /
  EXECUTION_FORBIDDEN`（注释：办公模式信息呈现态建议，仅供 UX 层参考，执行层独立兜底）。
- `security/policy_gate.py:339-349` `_visibility`：OFFICE + CLOUD + DENIED →
  `EXECUTION_FORBIDDEN`；OFFICE + CLOUD_READ → `REDACTED`；其余 `VISIBLE`。
- `policy_gate.py:365 / 376 / 411` 准入结论 `PolicyDecision.visibility` 已随结论产出。

### 4.2 UI 接线现状【源码事实 + 缺口】

- `ui/` 目录：`app.py / main_window.py / theme.py / dialogs.py`，页面
  `pages/detail_page.py / library_page.py / records_page.py / tasks_page.py`；
  **无审计视图页，无把闸门 `visibility` 接到页面 / 动作呈现的接线**。
- 测试侧 `tests/test_policy_gate.py` 已覆盖准入判定与部分 `visibility` 建议断言
  （如 `:59` `EXECUTION_FORBIDDEN`），但**无三态 / 脱敏真实呈现接线测试，无审计查询测试**。
- 【边界】09 专题（UI 交互重构：导航 / 列表 / 详情 / 对话框 / 三态呈现 / 脱敏层）整体
  后置；D6 只接闸门已产出的 `visibility` 与既有脱敏钩子，不新增大量重复按钮、不做完整
  UI 体系。

## 五、T22 / T23 对应现状

| 测试 | 设计要求（设计稿 §11） | 现状证据 | 缺口 |
| --- | --- | --- | --- |
| T22 居家危险操作二次确认 | HOME 下 `CLOUD_DELETE` / 批量清理 / 覆盖：常规闸门通过外，另需高风险明确确认；未确认不执行；记录确认要素 | `policy.py:176` HOME + `CLOUD_DELETE` = `RESTRICTED`；`policy_gate.py:274-283` RESTRICTED 直接拒绝准入，**无 `CONFIRMED` 二次确认通道**；`Source.CONFIRMED`（`policy.py:74`）枚举已定义但未在 `decide` 接入 | 高风险额外确认流程与确认要素留痕未实现 |
| T23 审计记录完整性 | 允许 / 拒绝 / 失效 / 切换 / 恢复场景每类事件可查；含对象 / 操作 / 结果 / 原因 / 时间；无敏感凭据落库 | 审计表结构就位（§2.1），无写入路径、无服务、无查询视图（§2.2 / §2.3） | 审计写入、脱敏、受控查询、对称性留痕全部待补 |

## 六、既有挂账保留（本轮不自行销账）

以下为 D5 复核保留的挂账项，D6 仅在设计明确划归处收口，其余保持挂账：

1. SecurityContext 生产统一上下文提供者（含撤销 / 变更事件订阅）——D6 切换分类是否扩面
   待复核拍板（§3.2）。
2. 归档取源字节只读凭证直签。
3. 多对象批量 `max_uses=1` 限制。
4. 跨进程 / 跨机器分布式并发。
5. 悬挂 issued 授权主动回收。
6. `preview_digest` 未按重建对象重新计算。
7. Qt / PySide6 与非 UI 同进程混跑（五份 EXIT=3 原始记录保留，根因未查明；UI / 非 UI
   分进程执行；不写成已解决，不单独阻断本次 D5 授权机制验收）。
8. 缺 D4→D5 逐行源码 diff（本机非 git 仓库无基线）。
9. writer 空变更早退（R2 处理、R3 收口缺绑定边界，最终口径以复核为准）。
10. 其他 batch-metadata 任务创建路径是否存在绕过唯一可信入口——仍待后续源码核查确认。

> 审计落库（原 OI-8）为设计稿明确划归 D6 的事项；D6 完成并经复核前，不在此处标记已解决。

## 七、核查结论（事实陈述）

- 表结构、三态枚举、准入结论 `visibility`、模式状态源、执行前授权重验均已就位；
- **缺失项集中在**：审计服务与写入 / 脱敏 / 受控查询；切换活动任务分类处理与切换事件
  留痕；高风险二次确认通道；UI 三态 / 脱敏接线。
- 上述缺口与设计稿 §13 D6 行、T22 / T23 对应；具体实现接缝、事件类型集合、切换分类
  落点与 UI 接线深度，列入《D6 实施方案与任务书（待独立复核）》，经复核拍板后编码。
