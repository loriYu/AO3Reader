# NCM 2.0 · D6-A 阶段 R3 定向整改记录（已归档公开仓，待 ChatGPT 独立复核）

> 状态：第一轮独立源码复核后定向整改，**A 主体方向认可但本轮暂不通过 A 阶段复核**。
> 本记录只覆盖复核列出的 A-1 ~ A-5 五项；**不代表 D6 实现验收通过**。在独立复核
> 再次批准前，D6 其余编码与测试继续按既有门禁口径推进。本轮整改产物已归档公开仓
> 提交，供独立复核；归档不等于验收通过。
>
> 红线遵守：不连接真实云盘、不写正式库、不触碰缤纷云；不改 ONCE / max_uses=1；
> 不重做 D5 授权模型；D5 十项挂账全部保留、不自动销账；不重审 D3/D4/D5。
> B 入口版本栅栏 / 并发竞争 / 崩溃恢复三档、C 凭证防重放、D 四态 UI 接线仍保持
> 未完成，本轮不提前宣称完成。

## 一、整改对照（A-1 ~ A-5）

### A-1 journal 更新崩溃安全性（阻断项）

- **复核问题**：`_update_journal()` 用 `open(path, "w")` 截断重写整个 JSONL，
  更新中途崩溃会破坏此前已提交的意图记录。
- **修改文件**：`src/ncm2/security/audit_service.py`
- **改动要点**：
  - journal 改为 **append-only 追加式事件日志**：初始意图落一条 `snapshot` 完整基线
    行；后续状态更新追加一条 `update` 增量事件行，`flush + fsync` 提交确认，
    不再截断重写。
  - `_load_journal()` 按 `intent_id` 归并：snapshot 为基线、update 增量覆盖，取
    每条意图最后一次状态；单行 JSON 损坏逐行跳过，不再因一行坏数据报废整份 journal。
  - 崩溃语义：已 fsync 落盘的历史行保持完整，崩溃最多丢失最后一条未确认尾行。
- **测试用例**（`tests/test_d6_audit_service.py`）：
  - `test_journal_append_only_keeps_prior_snapshot_after_update`：更新后 snapshot 行
    与 update 行都在；重启归并最新状态为 `started`，原始要素保留。
  - `test_journal_recovers_prior_intent_after_corrupted_tail`：追加一条损坏半写尾行
    模拟崩溃，重启后此前已提交意图仍可被 `list_pending_repair` 识别，坏行被跳过。

### A-2 STARTED 持久化失败阻断（阻断项）

- **复核问题**：入口调用 `mark_started()` 后未检查持久化是否成功，可能在 STARTED
  未可靠登记时仍继续分发副作用。
- **修改文件**：
  - `src/ncm2/security/audit_service.py`
  - `src/ncm2/security/entry_point.py`
- **改动要点**：
  - `_update_intent()` 返回持久化是否成功（bool）：优先库；库不可用 / 找不到行降级
    journal；两者均失败返回 `False`。`mark_started()` 返回该布尔值，不再是无返回值。
  - 库临时不可用降级 journal 落盘成功，视为可靠登记；journal 也不可用 / 意图不存在
    则返回 `False`。
  - 入口 `execute()` 与 `execute_in_batch()`：取得 `STARTED` 登记结果后，若为
    `False`，**阻断分发**，关闭意图记 `FAILED` 并返回失败结果；不把函数调用返回、
    内存状态或普通日志视为已登记。
  - 许可已按 ONCE 消费，失败路径**不回滚、不篡改 D5 单次契约**，结果留待受控核查。
- **测试用例**：
  - `tests/test_d6_audit_service.py`
    - `test_mark_started_false_when_neither_medium_persists`：库与 journal 都无法
      登记时 `mark_started` 返回 `False`。
    - `test_mark_started_falls_back_to_journal_when_db_unavailable`：库临时不可用
      时降级 journal 落盘成功，返回 `True`，重启归并为 `started`。
  - `tests/test_d6_audit_chain.py`
    - `test_started_persist_failure_blocks_dispatch_no_side_effect`：真实链装配下
      模拟 STARTED 持久化失败，结果为 `FAILED`，目标资料未被改写（零副作用），意图
      按 `failed` 回写留痕，不凭 STARTED 推断成功。

### A-3 SQLite 执行前持久化耐久性（阻断可靠性确认）

- **复核问题**：SQLite WAL 使用 `synchronous=NORMAL`，需核验并调整为符合执行前
  可靠持久化承诺的配置；不能仅凭 commit 成功声称断电级持久性。
- **修改文件**：`src/ncm2/db/database.py`
- **改动要点**：`PRAGMA synchronous` 由 `NORMAL` 调整为 `FULL`；WAL 下每次
  commit 落盘 fsync，匹配执行前意图 / 审计记录的断电级持久化承诺。`journal_mode`
  保持 WAL，`foreign_keys=ON`、`busy_timeout=30000` 不变。
- **测试用例**（`tests/test_schema_migration.py`）：
  - `test_sqlite_runs_wal_and_synchronous_full`：连接后读取 `PRAGMA synchronous`
    返回 `2`（FULL），`PRAGMA journal_mode` 返回 `wal`。

### A-4 PERMISSION_DENIED 前置拒绝挂钩

- **复核问题**：补齐授权核验拒绝、凭证伪造、上下文拒绝、缺失绑定、许可拒绝等前置
  拒绝点的事件落库；验证落库与脱敏；审计不可用时按 R4 规则处理。
- **修改文件**：`src/ncm2/security/entry_point.py`
- **改动要点**：
  - 新增内部辅助 `_record_permission_denied()`：前置拒绝点落 `PERMISSION_DENIED`
    事件，关联 task / grant / action / target；敏感字段由 `AuditService.redact`
    脱敏；只记账，不占用 / 消费许可。
  - 挂钩点：授权核验拒绝、生产缺授权服务、缺失绑定、批次空对象、批次占用 / 核验
    失败、批次上下文锚点不符、批次动作不符、批次对象越界；无意图句柄的前置拒绝在
    对应 `except` 分支补落事件；已有意图句柄的分支仍由 `complete_intent(DENIED)`
    落 `PERMISSION_DENIED`，不重复记账。
  - 审计服务缺失 / 隔离豁免时不落库、不伪造记录；事件写入失败不改变业务拒绝结果
    分类，也不因补审计而放宽授权。
- **测试用例**（`tests/test_d6_permission_denied_audit.py`，新文件）：
  - `test_grant_denial_writes_permission_denied_event`：授权核验拒绝落一条
    `PERMISSION_DENIED`，grant / task / action / target 关联正确，`result=denied`。
  - `test_missing_binding_denied_with_audit_event`：缺失绑定拒绝落事件，业务结果
    仍为 `DENIED`。
  - `test_audit_unavailable_keeps_denied_classification_without_forged_record`：审计
    无可靠库时拒绝分类不变（`DENIED`），不抛异常、不落伪造事件。

### A-5 迁移测试口径修正（6 → 7）

- **复核问题**：迁移测试遗留 5→6、版本记为 6 等旧说明，需统一为本轮实际 6→7 口径，
  同时保留伪旧库证据边界、不扩大证明范围。
- **修改文件**：`tests/test_schema_migration.py`
- **改动要点**：
  - 模块 docstring、构造函数与注释统一为 Schema 6 → 7；伪旧库由现行 ORM 建表后
    DROP 批次 D 表、回写版本 `6`（旧版），升级后推进到 `7`。
  - 测试更名为 `test_schema_version_advances_to_7`；幂等用例版本说明改为 7。
  - 证据边界保留：伪旧库非真实历史快照，不证明历史 Schema 6 全部列 / 约束 / 索引
    逐列一致；该范围仍属未验证 / 设计边界。

## 二、回归矩阵（隔离临时库 / 隔离 journal，分进程口径）

| 批次 | 范围 | 结果 | 退出码 | 日志 |
| --- | --- | --- | --- | --- |
| D6 定向全集 | 审计服务 / 入口闸门 / 版本号 / 审计链 / 拒绝挂钩 / 迁移 | 33 passed | 0 | `docs/stage2d-impl_D6-A_R3整改_directed_result.txt` |
| 基础批次（无后台线程） | 单元 + D4/D5 装配 + 迁移 + D6 定向 | 402 passed, 1 skipped | 0 | `docs/stage2d-impl_D6-A_R3整改_base_result.txt` |
| 链路 / 线程批次（含 scheduler） | 调度 / 恢复 / 任务链 / 批量 / 启动装配 / 审计链 | 70 passed | 0 | `docs/stage2d-impl_D6-A_R3整改_thread_result.txt` |
| Qt 三路径单独进程 | `test_d5_three_paths_chain.py`（QApplication） | 19 passed | 0 | `docs/stage2d-impl_D6-A_R3整改_qt3paths_result.txt` |

- 三 UI 文件（`test_ui_app.py` / `test_ui_b5.py` /
  `test_ui_preview_consistency.py`）按挂账项 7（Qt/PySide6 混跑，根因未查明）
  不与非 UI 同进程混跑，既有 EXIT=3 记录保留，本轮未纳入混跑批次。
- 合计可跑非 UI 与单独进程用例：491 passed / 1 skipped。

## 三、本轮改动文件清单

**源码**
- `src/ncm2/security/audit_service.py`（A-1 / A-2）
- `src/ncm2/security/entry_point.py`（A-2 / A-4）
- `src/ncm2/db/database.py`（A-3）

**测试**
- `tests/test_d6_audit_service.py`（A-1 / A-2 新增 4 例）
- `tests/test_d6_audit_chain.py`（A-2 新增 1 例）
- `tests/test_d6_permission_denied_audit.py`（A-4 新增 3 例，新文件）
- `tests/test_schema_migration.py`（A-3 新增 1 例；A-5 口径修正）

## 四、延续未完成项（不在本轮整改范围）

- A 拒绝路径：前置 `PERMISSION_DENIED` 挂钩已补；其余无意图句柄的细分拒绝场景与
  11 事件逐行覆盖仍待后续矩阵补齐。
- B 入口版本栅栏临界区、并发唯一线性化竞争、崩溃恢复三档、`MODE_SWITCH` /
  `RECHECK_ON_RECOVERY` 事件落库：仅 provider 版本号基础落地，入口栅栏待完成。
- C CONFIRMED 可信确认凭证生成 / 签名 / 核验 / 原子占用 / 防重放：未开始。
- D 四态（VISIBLE / REDACTED / HIDDEN / EXECUTION_FORBIDDEN）呈现态与执行约束态
  拆分接 UI：未开始。
- D5 十项挂账全部保留；跨进程 / 跨机器分布式并发不在本轮进程内方案覆盖。
