# NCM 2.0 · D6-A 阶段 R4 定向补充记录（待 ChatGPT 最后一次编码前独立复核）

> 状态：第二轮独立源码复核后定向补充，已归档公开仓提交 `eaed442`（父 `80247ef`），
> 待 ChatGPT 最后一次编码前独立复核；归档不等于验收通过。**A-1 / A-2 / A-3 / A-5
> 主体已通过，A-4 挂钩主体通过、测试覆盖本轮补齐**；本记录只覆盖复核列出的两项补充
> 与一项口径收敛，**不代表 D6 实现验收通过**。独立复核再次批准前，D6 其余编码与
> 测试继续按既有门禁口径推进。
>
> 本轮边界：不重新设计 D6、不重做 R3、不改生产源码之外的范围、不新增实际测试之外
> 的交付；不改 D5 授权模型、不改 ONCE / max_uses=1；D5 十项挂账全部保留、不自动
> 销账；不重审 D3/D4/D5。不连接真实云盘、不写正式库、不触碰缤纷云，不执行正式
> 资料迁移 / 上传 / 删除 / 覆盖。
>
> B 入口版本栅栏 / 并发竞争 / 崩溃恢复三档、C 凭证防重放、D 四态 UI 接线仍保持
> 未完成，本轮不提前宣称完成。

## 一、补充对照

### 补充 1 · A-1 首次创建 journal 的父目录 fsync（阻断可靠性收口）

- **复核问题**：首次创建 journal 文件后未对父目录做 fsync，目录项（新文件落名）的
  持久化收口不足；需确保首次创建与后续追加都符合可靠持久化口径，且不改变既有
  append-only 事件日志结构。
- **修改文件**：`src/ncm2/security/audit_service.py`
- **改动要点**：
  - 新增静态辅助 `_fsync_dir(path)`：对父目录打开 fd 做 best-effort fsync；不支持
    目录 fsync 的平台 / 文件系统容错跳过，不据此宣称任意硬件 / 掉电工况下的绝对
    不丢失保证。
  - `_persist_intent_journal()` 首次写 snapshot 行、`_update_journal()` 追加
    update 行两处，文件 `flush + fsync` 之后再调用 `_fsync_dir()`；追加场景目录项
    未变，目录 fsync 为无害的确定性收口。
  - 行结构保持 append-only：snapshot 基线行 + update 增量行，未改为截断重写。
- **测试用例**（`tests/test_d6_audit_service.py`）：
  - `test_journal_dir_fsync_on_create_and_append`：spy `os.open` / `os.fsync`，
    断言首次创建后父目录 fd 被打开（目录持久化路径被调用）、文件内容 fsync 发生；
    `mark_started` 追加后再次走目录持久化路径、文件再次 fsync。部分平台目录 fsync
    抛 OSError 被容错跳过，测试不强求目录 fd 出现在 fsync 记录中。

### 补充 2 · A-4 五类拒绝路径 PERMISSION_DENIED 实际落库测试

- **复核问题**：补齐伪造 / 篡改许可、安全上下文拒绝、批次上下文锚点不符、批次动作
  不符、批次对象越界五类路径的实际落库验证；每项检查业务结果 `DENIED`、事件实际
  落库、关联要素正确、敏感信息脱敏；审计不可用时不伪造记录、不改变业务拒绝分类。
- **修改文件**：
  - `src/ncm2/security/entry_point.py`（挂钩可达性收口）
  - `tests/test_d6_permission_denied_audit.py`（五路径落库用例 + 装配夹具）
- **改动要点**：
  - 入口把持久化当场凭证签发纳入既有 try 保护范围：签发阶段抛出的安全上下文不可用
    / 许可要素异常，改由既有 `SecurityContextUnavailableError` / `PermitError`
    拒绝分支挂钩落 `PERMISSION_DENIED`；不扩大授权范围、不改变 ONCE / max_uses=1
    单次契约。
  - 新增生产形态真实授权链路夹具 `_wire_chain()` / `_valid_binding()`：经
    register → confirm → resolve 出可通过持久化核验的绑定快照，无 Mock。
  - 五类路径逐项断言：业务结果 `DENIED`、事件落库、task / grant / action / target
    关联正确、`result=denied`；事件正文不留凭据原文。
- **测试用例**（`tests/test_d6_permission_denied_audit.py`）：
  - `test_forged_or_tampered_permit_writes_denied_event`：伪造 / 篡改许可拒绝落库，
    action / target / reason 关联正确。
  - `test_security_context_unavailable_writes_denied_event`：安全上下文不可用拒绝
    落库，grant / task / action / target 关联正确。
  - `test_batch_context_from_other_entry_writes_denied_event`：跨入口批次句柄锚点
    不符拒绝落库（该挂钩在绑定归属核验前触发，事件不带 task / grant）。
  - `test_batch_action_mismatch_writes_denied_event`：批次动作与上下文绑定动作不符
    拒绝落库，action / reason 关联正确。
  - `test_batch_object_out_of_scope_writes_denied_event`：目标对象不在授权整批集合
    内拒绝落库，target / reason 关联正确。
  - `test_context_denied_without_audit_service_forges_no_record`：上下文拒绝 + 审计
    不可用，业务拒绝分类不变（`DENIED`），不落伪造事件。
- **可达边界（如实标注）**：D5 收口后生产写 / 副作用只走持久化授权链，旧当场凭证
  链在写侧不可达；伪造 / 篡改许可挂钩的可达路径为只读查询（`READ_ONLY_QUERY`，
  非副作用、不占写授权）。写侧旧链收口属 D5 既有契约，本轮未重构放行。

### 补充 3 · A-3 持久性口径收敛（文档 / 测试证据边界）

- **复核问题**：不得把 PRAGMA 配置测试夸大为任意硬件环境下的绝对断电保证。
- **修改文件**：
  - `src/ncm2/db/database.py`
  - `tests/test_schema_migration.py`
- **改动要点**：
  - 注释口径收敛：`synchronous=FULL` 在 SQLite 语义下每次 commit 落盘 fsync，缩小
    崩溃 / 掉电窗口；不构成对任意硬件、文件系统或掉电工况下绝对不丢失的保证，也不
    凭 commit 返回成功即声称绝对断电持久。配置本身保留 WAL + FULL。
  - 测试 docstring 标明：本用例只核验连接实际读到的 PRAGMA 为 FULL(2) / WAL，不
    证明任意硬件 / 文件系统 / 掉电工况下绝对不丢失。

## 二、回归矩阵（隔离临时库 / 隔离 journal，分进程口径）

| 批次 | 范围 | 结果 | 退出码 | 日志 |
| --- | --- | --- | --- | --- |
| D6 定向全集 | 审计服务 / 入口闸门 / 版本号 / 审计链 / 拒绝挂钩 / 迁移 | 87 passed | 0 | `dev/logs/d6_a_fix_r4_*.log`（定向随基础批次跑） |
| 基础批次（无后台线程） | 单元 + D4/D5 装配 + 迁移 + D6 定向 | 353 passed, 1 skipped | 0 | `dev/logs/d6_a_fix_r4_base.log` |
| 链路 / 线程批次（含 scheduler） | 调度 / 恢复 / 任务链 / 批量 / 启动装配 / 审计链 | 126 passed | 0 | `dev/logs/d6_a_fix_r4_thread.log` |
| Qt 三路径单独进程 | `test_d5_three_paths_chain.py`（QApplication） | EXIT=3（native 访问违例，挂账项 7） | 3 | `dev/logs/d6_a_fix_r4_qt3paths.log` |

- 三 UI 文件（`test_ui_app.py` / `test_ui_b5.py` /
  `test_ui_preview_consistency.py`）按挂账项 7（Qt/PySide6 混跑，根因未查明）
  不与非 UI 同进程混跑，既有 EXIT=3 记录保留，本轮未纳入混跑批次。
- **Qt 批次 crash 对照结论**：本轮同时用 R3 结构（签发在 try 外）与 R4 结构在当前
  环境复跑 `test_d5_three_paths_chain.py`，均在同一位置 native crash（EXIT=3）；
  该混跑冲突属挂账项 7，非本轮改动引入。单用例单独执行可通过，crash 为进程内
  Qt / scheduler 累积状态触发，根因待挂账项 7 另行查明。
- 非 UI 可跑用例合计：479 passed / 1 skipped；全程隔离 `tmp_path`，未连接真实
  云盘、未写正式库、未触碰缤纷云。

## 三、本轮改动文件清单

**源码**
- `src/ncm2/security/audit_service.py`（A-1 目录 fsync 辅助 + 两处写后调用）
- `src/ncm2/security/entry_point.py`（A-4 签发阶段拒绝挂钩可达性收口）
- `src/ncm2/db/database.py`（A-3 持久性注释口径收敛）

**测试**
- `tests/test_d6_audit_service.py`（A-1 目录 fsync 用例）
- `tests/test_d6_permission_denied_audit.py`（A-4 五路径落库用例 + 链路夹具）
- `tests/test_schema_migration.py`（A-3 测试证据边界收敛）

## 四、保留挂账（不自动销账）

- D5 十项挂账全部保留；跨进程 / 跨机器分布式并发不在本轮进程内方案覆盖。
- 挂账项 7：Qt / PySide6 混跑 native 访问违例，根因未查明；UI / 非 UI 分进程执行。
- B 入口版本栅栏临界区、并发唯一线性化竞争、崩溃恢复三档、`MODE_SWITCH` /
  `RECHECK_ON_RECOVERY` 落库；C CONFIRMED 凭证生成 / 签名 / 核验 / 原子占用 /
  防重放；D 四态 UI 接线——均未开始，不在本轮范围。
