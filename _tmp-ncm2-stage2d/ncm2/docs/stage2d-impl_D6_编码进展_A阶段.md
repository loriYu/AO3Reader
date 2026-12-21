# NCM 2.0 · D6 编码进展记录（A 阶段，未交付验收，待独立复核）

> 状态：编码进行中。本记录仅为阶段进展，**不代表 D6 实现验收通过**；在 ChatGPT
> 独立代码 / 测试验收前，不自行宣布通过。设计基线为 R4 修订稿（归档 `84d51d3`）。
> 红线遵守：不接真实云盘、不写正式库、不触碰缤纷云；不改 ONCE/max_uses=1；
> 不重做 D5 授权模型；不重审 D3/D4/D5；D5 十项挂账全部保留。

## 一、本轮已落地（有源码 / 测试证据）

### A-1 审计服务层（`security/audit_service.py`，新建）
- 11 种 §9.1 事件类型常量与 `AUDIT_EVENT_TYPES`；业务结果→结果事件默认映射。
- 执行前审计三档可靠来源（R4-1）：库可用 → 意图落库；库不可用 → journal/outbox
  落盘 + flush/fsync 提交确认；两者均不可用 → `persisted=False`，不伪造持久化记录。
- `begin_intent` / `mark_started`（STARTED≠副作用落地）/ `record_event`（脱敏后落库）
  / `complete_intent`（两维回写：RECORDED 或 REPAIR_PENDING）/ `list_pending_repair`
  / `replay_repair`（幂等去重、不重执行业务副作用、UNCERTAIN 不自动重试）/ `list_events`。
- `redact()`：凭据键值对 / 邮箱 / 站点标识脱敏为 `<redacted>`，装饰器占位保护。
- 意图记录要素：task_id/grant_id/action/category/mode_snapshot/mode_version/
  object_summary/preview_digest/status/outcome/audit_state/event_id/medium/detail。

### A-2 持久化载体与 schema
- `library/orm.py` 末尾新增 `AuditIntentRow`（表 `audit_intents`）及意图状态 / 审计维度 /
  持久化来源常量；`db/database.py` `SCHEMA_VERSION` 由 `"6"` 升 `"7"`。
- `security/__init__.py` 导出 `AuditService / IntentHandle / AUDIT_EVENT_TYPES / redact`。

### A-3 入口 fail-closed 槽位与审计生命周期挂钩（`security/entry_point.py`）
- `__init__` 新增 `audit_service` 槽位；生产形态（`not isolated_test`）副作用前缺审计
  服务即 fail-closed 拒绝；隔离测试形态（`legacy_chain_allowed`）保留既有豁免。
- `execute` / `execute_in_batch` 接入生命周期：副作用前 `begin_intent`（三档判定，
  未持久化即阻断零写入）→ 占用 / 消费后 `mark_started` 登记资格 → 分发 →
  `complete_intent` 按实际 outcome 回写；各异常分支按 DENIED/FAILED/UNCERTAIN 回写。
- 批次逐对象单独开意图（R4 §4.2.2 第 6 条）。只读查询不登记执行前意图、不因审计不可用阻断。
- 内部辅助：`_open_audit_intent` / `_close_audit_intent`；意图详情 JSON 回解析 target 回填事件。

### B-1 模式版本号原子更新（`security/context_provider.py`）
- `ContextSnapshot` 新增 `mode_version`；`LocalModeProvider` 在同一 RLock 内先递增版本
  再落新模式（不出现 mode/version 错配中间态），`current_version()` / `snapshot()` 携带版本。

## 二、测试证据（隔离临时库，真实服务装配）

| 测试文件 | 用例 | 结果 |
| --- | --- | --- |
| `test_d6_audit_service.py` | 服务层三档 / 两维 / 补写幂等 / 脱敏 | 9 passed |
| `test_d6_entry_audit_gate.py` | 生产缺审计阻断 / 隔离豁免 / 只读不拦截 | 3 passed |
| `test_d6_mode_version.py` | 版本初始 / 原子递增 / 单调 / 并发不错配 | 4 passed |
| `test_d6_audit_chain.py` | 成功路径 EXEC_SUCCESS 落库 + 意图闭环 RECORDED；脱敏不落凭据原文 | 2 passed |
| `test_schema_migration.py` | `audit_intents` 建表 / 版本回写 / 索引断言 | 通过 |

- 非 Qt 基础批次（无后台线程）：356 passed / 1 skipped。
- 链路 / 线程批次（含 scheduler）：107 passed。
- `test_d5_three_paths_chain.py`（QApplication 进程）单独跑：19 passed。
- 装配补 `audit_service=AuditService(db)` 的既有 D4/D5 测试回归通过（74 passed 于定向批次）。

## 三、尚未完成（下一阶段，未自行扩大范围）

- **A 拒绝路径事件落库**：授权核验拒绝 / 凭证伪造 / 上下文拒绝等前置与 except 分支的
  `PERMISSION_DENIED` 事件尚未挂主链；当前有意图句柄的分支走 `complete_intent`，
  无意图的前置拒绝点待补事件落库（R4 §8.1-2 拒绝与成功同等留痕）。
- **B 入口版本栅栏临界区**：版本复核 + STARTED 原子登记临界区、并发唯一线性化竞争测试、
  崩溃恢复三档（未产生 / 已成功 / 无法确认）、双向 × 五类对象分类、`MODE_SWITCH` /
  `RECHECK_ON_RECOVERY` 事件落库；当前仅 provider 版本号基础落地。
- **C CONFIRMED 可信确认凭证**：生成 / 签名 / 核验 / 原子占用 / 防重放（伪造、跨任务、
  跨对象、preview_digest 漂移、过期、二次使用、并发竞争最多一个成功）尚未实现。
- **D 四态接线**：VISIBLE/REDACTED/HIDDEN/EXECUTION_FORBIDDEN 呈现态与执行约束态拆分未接 UI。
- 端到端审计矩阵剩余条目（三档端到端、回写失败两维分离、重启恢复补写、11 事件逐行覆盖）待补。
- 源码 / 测试 / 日志 / 归档证据未交付；未归档公开仓（待编码收尾 + 独立复核后）。

## 四、挂账与环境记录

- 挂账项 7（Qt/PySide6 混跑 EXIT=3，根因未查明）保留：全量单进程偶发 0xC0000005 /
  Aborted，崩在 scheduler 后台线程 `path_guard.resolve`；分进程 / 分批跑全部通过，
  已确认非本轮 A 挂钩引入。回归按分批进程口径执行，UI 与非 UI 分进程。
- D5 十项挂账全部保留，不自动销账；跨进程 / 跨机器分布式并发（挂账项 4）不在本轮进程内方案覆盖。
- 全量回归分组口径：排除三 UI 文件；`test_d5_three_paths_chain.py` 为 QApplication 文件，
  归 Qt 组单独进程，不与非 Qt 同进程混跑。
