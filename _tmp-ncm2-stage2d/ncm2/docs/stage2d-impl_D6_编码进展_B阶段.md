# NCM 2.0 · D6-B 编码进展记录（待独立复核，未交付验收）

> 状态：**D6-B 编码完成，待 ChatGPT 独立复核**。本记录不代表 D6-B 实现验收通过；
> 在独立代码 / 测试验收前，不继续 D6-C 编码与测试。设计基线为 R4 修订稿（归档 `84d51d3`），
> A 阶段已验收基线 `694392e`。
> 红线遵守：不接真实云盘、不写正式库、不触碰缤纷云；不执行正式迁移 / 上传 / 删除 / 覆盖；
> 不改 ONCE / max_uses=1；不重做 D5 授权模型；不重审 D3/D4/D5；D5 十项挂账全部保留；
> 不修改 D6-A 已通过实现（本轮仅在审计服务新增只读扫描方法，未改 A 既有持久化 / 阻断逻辑）。

## 一、本轮改动文件清单

| 文件 | 性质 | 说明 |
| --- | --- | --- |
| `src/ncm2/security/mode_registry.py` | 新增 | B-1 进程内模式状态源 + 版本栅栏（唯一定序锁） |
| `src/ncm2/security/entry_point.py` | 增量修改 | 入口接入版本快照 / 版本核对 / 资格登记绑定版本号（单对象 + 批次两路径） |
| `src/ncm2/tasks/mode_switch.py` | 新增 | B-4 活动任务分类 + 双向模式切换处理；B-5 MODE_SWITCH 落库 |
| `src/ncm2/tasks/recovery_recheck.py` | 新增 | B-3 崩溃恢复三档受控核对；B-5 RECHECK_ON_RECOVERY 落库 |
| `src/ncm2/tasks/__init__.py` | 增量修改 | 导出分类桶 / 处理方式常量与两个新服务 |
| `src/ncm2/security/audit_service.py` | 增量新增只读方法 | `list_unfinished_intents()`：未闭环意图只读扫描（B-3 用），不改既有 `list_pending_repair` 口径 |
| `tests/test_d6_mode_switch.py` | 新增 | D6-B 独立测试文件（16 用例，非 UI 进程） |

## 二、B-1 模式版本栅栏（R4 §4.2 / R4-2）

### 源码落点
- `mode_registry.py`
  - `ModeRegistry`：RLock 内原子持有 `mode / authorization / available / mode_version`；
    `snapshot()` 锁内取不可变 `ContextSnapshot`；`switch_to()` 同一锁内版本递增后落新模式，
    返回 `SwitchResult(before, after)`；非法模式抛 `ValueError`，不静默降级到放开模式。
  - 暴露 `lock` 共享定序锁：模式切换与动作启动资格登记竞争同一把锁，形成进程内唯一线性化顺序。
  - `current_version()` / `is_available()` / `set_available()`。
- `entry_point.py`
  - 构造新增可选槽位 `mode_registry=None`；未装配（隔离兼容形态）退化为既有二元组上下文，
    版本核对跳过，不破坏既有装配。
  - 辅助 `_resolve_mode_snapshot()`：优先注册表快照；不可用抛 `SecurityContextUnavailableError`；
    未装配回退 `SecurityContext.current()` 二元组（版本记 0）。
  - 辅助 `_version_fresh(snap)`：注册表装配时核对当前版本 == 快照版本；未装配返回 True。
  - `execute`：取版本快照 → covers / 要素校验 → `begin_intent` 携带 `mode_version`；
    进入目标串行锁后，先在 `_mode_lock` 内核对版本新鲜，过期即拒绝取得资格、不占用授权、零副作用；
    `mark_started` 携带快照版本号。
  - `execute_in_batch`：同一版本核对口径逐对象执行；切换生效后尚未取得资格的对象不继续启动。

### 口径边界（如实说明）
- 版本复核在共享定序锁内完成；资格登记（`mark_started`）沿用 A-2 既有顺序（授权占用 →
  许可消费 → 登记），本轮未回改 A-2 阻断逻辑。
- 跨进程 / 跨机器分布式定序不在本轮（挂账项 4）；本方案为进程内内存实现。

## 三、B-2 并发竞争测试（可重复同步控制）

`test_d6_mode_switch.py` 五类竞争，全部使用 `threading.Barrier` / `Event` 显式同步，
不依赖偶然线程调度：

| 用例 | 竞争关系 | 断言要点 |
| --- | --- | --- |
| `test_action_before_switch_holds_old_version` | 动作先于切换 | 动作持 v0 快照登记；切换后 v1；资格版本先后顺序确定 |
| `test_switch_before_action_reads_new_version` | 切换先于动作 | 动作读到 v1 新版本，`_version_fresh` 为 True |
| `test_concurrent_action_and_switch_no_mismatch` | 两者同时竞争 | Barrier(2) 并发；快照 mode/authorization/version 字段自洽无错配；版本单调到 20 |
| `test_multiple_actions_concurrent_snapshot_consistent` | 多动作同时申请 | 三路并发各 30 次快照，90 份快照版本口径一致（未切换均 v0） |
| `test_repeated_switches_version_monotonic` | 多次连续切换 | 10 次来回切换，版本号严格单调递增，快照模式不错配 |

## 四、B-3 崩溃恢复三档（R4 §4.2.3 / §3.4）

`recovery_recheck.py` · `RecoveryRecheckService(audit_service, trace_checker)`：
`reconcile_unfinished()` 扫描未闭环意图（STATED / STARTED / REPAIR_PENDING / UNCERTAIN），
按注入的痕迹核对钩子分三档；核对器未注入 / 异常保守归 UNCERTAIN（fail-safe，不自动重跑）。

| 档位 | 痕迹 | 处理 | 事件结论 |
| --- | --- | --- | --- |
| 未产生副作用 | `none` | 不沿用旧资格；意图保持待重验，由显式重准入重新走入口核验；不自动重跑 | `recheck_reenter` |
| 已确认成功 | `success` | 幂等补记 SUCCESS，不重复执行业务副作用 | `verified_success` |
| 无法确认 | `uncertain` | 置 UNCERTAIN 进安全核查，不自动重跑 | `uncertain` |

- STARTED 仅代表取得资格，不等于物理副作用落地；恢复以实际痕迹核对为准，不凭 STARTED 推断成功。
- 补写幂等：同一意图重复核对不重复产生成功事件（`test_recover_success_confirmed_once_no_duplicate`）。
- 边界：`none` 结论不自动闭环，待显式重准入；每次重启核对按次留 RECHECK 事件。
- 痕迹核对由注入钩子完成；隔离测试用临时目录 / 隔离库实际痕迹，恢复过程不重执行业务副作用。

## 五、B-4 活动任务分类与双向处理（R4 §4.1）

`mode_switch.py` · `ModeSwitchService(registry, repo, grant_service, audit_service)`：
分类依据仓储真实任务状态 + 授权记录类别 / 状态，不依据 UI 展示状态。五类桶：
`RUNNING_CLOUD` / `QUEUED_CLOUD` / `ISSUED_EXCEPTION` / `LOCAL` / `TERMINAL`。

### 分类矩阵（双向 × 五类）

| 桶 | HOME → OFFICE | OFFICE → HOME |
| --- | --- | --- |
| RUNNING_CLOUD | 安全检查点停止，转 INTERRUPTED 待核验；已完成部分留痕 | 继续执行，执行前按 HOME 重验（`RECHECK_REQUIRED`），状态保持 RUNNING |
| QUEUED_CLOUD | 不入队，转 INTERRUPTED 待核验 / 待居家 | 可按居家准入重验，保持 QUEUED 待重验 |
| ISSUED_EXCEPTION | 授权走既有 `expire` 置失效待重验；任务转 INTERRUPTED | 保持原范围 / 来源，不自动转常规居家权限，授权仍 ISSUED |
| LOCAL | 继续，状态不变 | 继续，状态不变 |
| TERMINAL | 不动（不在活动清单） | 不动（不在活动清单） |

- 已授权未消费（ISSUED）例外单列，不视为已取得执行资格；切换后准入 / 重验仍走既有入口核验链，
  本服务不绕过执行前授权重验。
- 授权失效只走 `GrantService.expire` 既有受控路径，不放宽 ONCE / max_uses=1。
- 停止 / 出队对象的物理结果四态（SUCCESS / FAILED / INTERRUPTED / UNCERTAIN）由 B-3 按实际
  痕迹落位；编排层不臆断物理副作用结果。

## 六、B-5 审计事件落库（R4 §8.3）

- `MODE_SWITCH`：`mode=after`；`detail_json` 含 `before_mode / after_mode / mode_version /
  direction / counts / tasks[]`（逐对象 task_id / grant_id / bucket / category / action /
  handling / outcome_hint）。
- `RECHECK_ON_RECOVERY`：`task_id / grant_id / action / category / mode`；`result=结论`；
  `detail_json` 含 `intent_id / trace / conclusion / mode_snapshot / mode_version`。
- 事件与模式版本、任务状态、恢复结果相互对应；审计服务缺失 / 不可用时 `persisted=False`、
  `event_id=""`，不伪造已持久化记录，也不改变分类 / 恢复结论。
- 不使用普通日志或内存状态代替已要求持久化的审计记录。

## 七、测试证据（隔离临时库 / 隔离目录，真实服务装配）

| 批次 | 文件 / 范围 | 结果 |
| --- | --- | --- |
| D6-B 定向 | `test_d6_mode_switch.py` | **16 passed** |
| D6 既有回归 | `test_d6_mode_version.py` / `entry_audit_gate.py` / `audit_chain.py` | 10 passed |
| A-4 拒绝路径 | `test_d6_permission_denied_audit.py` | 10 passed |
| D5 链路 / 并发 | `task_chain_concurrency` / `grant_task_chain` / `r2_batch_grant` / `r3_empty_change_production` | 34 passed |
| 全量非 UI 回归 | `tests/` 排除三 UI 文件与 Qt 三路径链 | **491 passed / 1 skipped**；7 failed（见下） |

### 已知平台现象（非本轮回归，归档 Linux 环境复测为准）
- 7 个失败全部位于 `test_d6_audit_service.py` 的 journal 落盘路径：Windows 目录 fd 打开即
  EPERM（`os.open(dir, O_RDONLY)` 抛 PermissionError），A-1 收尾口径下目录 fsync 平台不支持，
  journal 载体 fail-closed 判不可用。该现象在本轮改动前基线即存在；本轮未改 journal 持久化逻辑。
  归档 Linux 环境目录 fsync 可用，既有 A 阶段回归为全绿。
- `test_d5_three_paths_chain.py`（QApplication 进程）单独运行 EXIT=3（PySide6/shiboken6
  原生崩溃），即挂账项 7 既有现象，根因未查明，本轮未复现修复，挂账保留不销账。

## 八、尚未完成与挂账（延续，不自行销账）

- **D6-C**：CONFIRMED 一次性凭证生成 / 签名 / 核验 / 原子占用 / 防重放，未开始。
- **D6-D/E/F**：四态 UI 接线、测试回归与归档，未开始。
- A 阶段剩余缺口（未闭环意图细分拒绝场景、11 事件逐行覆盖、回写失败两维分离 / 重启补写 /
  三档端到端主链）延续不在本轮。
- D5 十项挂账全部保留，不自动销账；挂账项 7（Qt 混跑 EXIT=3）保留。
- 本轮未连接真实云盘、未写正式库、未触碰缤纷云；未执行正式迁移 / 上传 / 删除 / 覆盖。

## 九、归档与一致性核验

- commit SHA：`14ca2f463162625e49a8a13ae722d3e8ae7ad3b3`（7 files changed, 1322 insertions(+), 7 deletions(-)）。
- 父提交 SHA：`694392ebec5000d054cd7dc1e1d1eaef35087d2d`（A-1 收尾基线）。
- 归档分支：`main`，push 结果 `694392e..14ca2f4 main -> main`。
- 提交页：https://github.com/loriYu/AO3Reader/commit/14ca2f463162625e49a8a13ae722d3e8ae7ad3b3

### 文件哈希 / 字节核对（本地 = 暂存 = 公开仓 raw，sha256 前 12 位）

| 文件 | sha256 前 12 | 字节 | raw 核验 |
| --- | --- | --- | --- |
| `src/ncm2/security/mode_registry.py` | `f98881cbb6bd` | 5050 | HTTP 200，一致 |
| `src/ncm2/security/entry_point.py` | `0a3847b14ae9` | 46727 | HTTP 200，一致 |
| `src/ncm2/tasks/mode_switch.py` | `a87b0680dc88` | 15051 | HTTP 200，一致 |
| `src/ncm2/tasks/recovery_recheck.py` | `a10abada7dea` | 6765 | HTTP 200，一致 |
| `src/ncm2/tasks/__init__.py` | `52efb0ab19c1` | 2180 | HTTP 200，一致 |
| `src/ncm2/security/audit_service.py` | `11c8e95eca04` | 31895 | HTTP 200，一致 |
| `tests/test_d6_mode_switch.py` | `58ba25fb88a9` | 20503 | HTTP 200，一致 |

### 归档 Linux 复测（隔离临时库 / 隔离 journal）

| 批次 | 范围 | 结果 | 归档日志 |
| --- | --- | --- | --- |
| D6-B 定向 | `test_d6_mode_switch.py` | 16 passed | `docs/stage2d-impl_D6-B_directed_result.txt` |
| D5 链路 / 并发 | `task_chain_concurrency` / `grant_task_chain` / `r2_batch_grant` / `r3_empty_change_production` | 34 passed | `docs/stage2d-impl_D6-B_thread_result.txt` |
| 全量非 UI 回归 | `tests/` 排除三 UI 文件与 Qt 三路径链 | 499 passed | `docs/stage2d-impl_D6-B_base_result.txt` |
| Qt 三路径链（单独进程） | `test_d5_three_paths_chain.py` | 19 passed（Linux） | `docs/stage2d-impl_D6-B_qt3paths_result.txt` |

> 本地 Windows 全量非 UI 为 491 passed / 1 skipped，7 failed 为 journal 落盘档 Windows 平台 EPERM
> 已知现象（见第七节），归档 Linux 环境目录 fsync 可用，全量 499 全绿。

## 十、定向整改归档（资格登记纳入同一模式锁临界区，`9e1fd61`）

> 状态：D6-B 定向整改完成，待 ChatGPT 独立复核；批准前不进入 D6-C。详见
> `docs/stage2d-impl_D6-B_定向整改记录.md`。

- commit SHA：`9e1fd614442748e141a48b8dc6c87c40b5e19ce3`。
- 父提交 SHA：`425f646400dd27adc9dc62270699484206cbee07`（首轮台账 / 日志补号提交）。
- 归档分支：`main`，push 结果 `425f646..9e1fd61 main -> main`。
- 提交页：https://github.com/loriYu/AO3Reader/commit/9e1fd614442748e141a48b8dc6c87c40b5e19ce3

### 整改文件哈希 / 字节核对（本地 = 暂存 = 公开仓 raw，sha256 前 12 位）

| 文件 | sha256 前 12 | 字节 | raw 核验 |
| --- | --- | --- | --- |
| `src/ncm2/security/entry_point.py` | `582077bd9f88` | 47496 | HTTP 200，一致 |
| `tests/test_d6_mode_switch.py` | `b9a3541ec07d` | 29805 | HTTP 200，一致 |

### 整改归档 Linux 复测（隔离临时库 / 隔离 journal）

| 批次 | 范围 | 结果 | 归档日志 |
| --- | --- | --- | --- |
| D6-B 定向 | `test_d6_mode_switch.py`（19 用例） | 19 passed | `docs/stage2d-impl_D6-B_fix_directed_result.txt` |
| 相关回归 | D4 入口 / D6 闸门 / 审计链 / 审计服务 / D5 链路 / 并发 / 批次 | 72 passed | `docs/stage2d-impl_D6-B_fix_thread_result.txt` |
| 全量非 UI 回归 | `tests/` 排除三 UI 文件与 Qt 三路径链 | 502 passed | `docs/stage2d-impl_D6-B_fix_base_result.txt` |
| Qt 三路径链（单独进程） | `test_d5_three_paths_chain.py` | 19 passed（Linux） | `docs/stage2d-impl_D6-B_fix_qt3paths_result.txt` |

> 本地 Windows 全量非 UI 为 494 passed / 1 skipped，7 failed 为 journal 落盘档 Windows
> 平台 EPERM 已知现象（见第七节），归档 Linux 环境全量 502 全绿。

## 十一、并发测试补强归档（`bef21a4`，场景 A 强握手 + 场景 C 批次真并发）

> 状态：**D6-B 并发测试补强完成，待 ChatGPT 最终独立复核**。ChatGPT 最终批准 D6-B 前，
> 不得进入 D6-C。本轮不重新设计 D6-B、不扩大整改范围；生产源码零改动。

### 11.1 本轮范围与生产边界

- 上一轮定向整改（`9e1fd61`）已由独立复核确认：单对象 `execute` 与批次 `execute_in_batch`
  的版本核对、授权二次核验占用、当场许可消费、STARTED 持久化登记，均在同一
  `mode_registry.lock` 临界区内完成；业务 `_dispatch` 留在锁外。本轮**不重新修改上述生产代码**。
- 本轮仅在独立测试文件 `tests/test_d6_mode_switch.py` 补强两个确定性并发用例；fixture 移除
  上一轮临时的观测子类与诊断输出。未为测试改动生产锁语义、未新增生产环境绕过开关。
- 生产 `src/ncm2/security/entry_point.py` 哈希回到 `9e1fd61` 基线（`582077bd9f88` / 47496），
  与归档基线逐字节一致。

### 11.2 场景 A：单对象持锁强握手（`test_entry_action_holds_lock_through_qualification_handshake`，L756）

确定性握手序列（Event 显式同步，不用 sleep 判定竞争成立）：

1. 动作线程进入资格登记临界区、`_version_fresh` 版本核对通过后，在锁内设暂停点
   （`inside_reached` 置位）并等待 `release_inside` 放行；
2. 切换线程先置 `about_to_lock`（已到达 `switch_to` 取锁调用前一步，证明线程确实跑到取锁点，
   而非仅启动），再调用 `registry.switch_to(...)`；
3. 主线程在动作持锁窗口内判定：`switched` 未置位（切换尚未从 `switch_to` 返回、未生效）；
   非阻塞探测 `registry.lock.acquire(blocking=False)` 返回 False（定序锁仍被动作线程持有，
   切换线程阻塞在取锁上）；原始版本字段 `_mode_version == 0`（旧版本未被递增）；
4. 放行 `release_inside`：动作完成许可消费 + STARTED 持久化登记、退出临界区后，切换才生效。

断言证据：

- 动作取得资格时仍是旧版本：`entry.version_at_enter == 0`；
- STARTED 可靠持久化：意图记录唯一、`status == "recorded"`、`mode_version == "0"`；
- 副作用分发仅一次：`len(entry.dispatch_calls) == 1`；授权一次性占用 `consumed`；
- 放行后版本正确递增：`registry.current_version() == 1`；
- 线程异常经 `thread_error` 列表传回主线程，`join` 后断言无异常。

### 11.3 场景 C：批次路径真正并发竞争（`test_batch_action_holds_lock_through_qualification_handshake`，L844）

- 经真实 `begin_batch()` 建立批次上下文，保留 D5 整批授权一次性占用模型（授权 `consumed`，
  不在此回滚 ONCE / max_uses=1）；
- 批次对象进入 `execute_in_batch` 版本核对 + STARTED 登记临界区后锁内暂停；切换线程竞争
  同一把注册表定序锁被阻塞；放行后批次先完成 STARTED 登记，切换随后完成；
- 顺序口径另由既有 `test_batch_switch_wins_stale_object_rejected`（L717）覆盖：切换先发生、
  旧版本批次对象被拒，授权不占用、许可不消费、STARTED 未登记、`_dispatch` 零调用。

断言证据：

- 批次先取得资格：`res.ok`、`dispatch_calls == 1`（锁外分发一次，无重复分发 / 未登记启动）；
- STARTED 绑定旧版本：`version_at_enter == 0`、意图 `recorded`、`mode_version == "0"`；
- 放行后版本 `current_version() == 1`；整批授权保持 `consumed`，不擅自回滚 ONCE。

### 11.4 可重复性说明

- 同步原语：`threading.Event`（`inside_reached` / `about_to_lock` / `switched` /
  `release_inside`）+ 非阻塞锁探测 `acquire(blocking=False)`；不使用 `time.sleep` 作为竞争
  成立依据；所有等待设显式 timeout（事件 3.0s、阻塞窗口 0.5s、join 5.0s），不永久挂起。
- 切换线程在取锁前一步发信号，证明其已尝试获取同一把锁；主线程以事件未置位 + 非阻塞探测
  False + 原始版本号三者互证切换被阻塞在临界区外。
- 线程内任何异常均追加到 `thread_error`，主线程 join 后断言为空，不静默吞掉。

### 11.5 归档与一致性核验

- 源码/测试 commit SHA：`bef21a4df806aa4d075338d0a05fa7880a0f4662`。
- 父提交 SHA：`7a36c3dffd80f9b16930631b2a9b051deb535d8a`（上一轮台账 / 日志补号提交）。
- 归档分支：`main`；本轮仅 1 个测试文件改动（1 file changed, 198 insertions(+), 2 deletions(-)）。

| 文件 | sha256 前 12 | 字节 | 说明 |
| --- | --- | --- | --- |
| `src/ncm2/security/entry_point.py` | `582077bd9f88` | 47496 | 生产零改动，回到 `9e1fd61` 基线 |
| `tests/test_d6_mode_switch.py` | `f835f01f9769` | 38503 | 两新并发用例 + fixture 去观测子类 |

### 11.6 归档 Linux 复测（隔离临时库 / 隔离 journal，Python 3.12.11 / pytest 9.2.0）

| 批次 | 范围 | 结果 | 归档日志 |
| --- | --- | --- | --- |
| D6-B 定向 | `test_d6_mode_switch.py`（21 用例） | 21 passed | `docs/stage2d-impl_D6-B_reinforce_directed_result.txt` |
| 相关回归 | D4 入口 / D6 闸门 / 审计链 / 审计服务 / D5 链路 / 并发 / 批次 / 空变更 | 121 passed | `docs/stage2d-impl_D6-B_reinforce_thread_result.txt` |
| 全量非 UI 回归 | `tests/` 排除三 UI 文件与 Qt 三路径链 | 504 passed | `docs/stage2d-impl_D6-B_reinforce_base_result.txt` |
| Qt 三路径链（单独进程） | `test_d5_three_paths_chain.py` | 19 passed | `docs/stage2d-impl_D6-B_reinforce_qt3paths_result.txt` |
| UI 三文件（单独进程） | `test_ui_app.py` / `test_ui_b5.py` / `test_ui_preview_consistency.py` | 25 passed | `docs/stage2d-impl_D6-B_reinforce_ui_result.txt` |

> 本地 Windows（Python 3.13.18）全量非 UI 为 496 passed / 1 skipped，7 failed 为 journal 落盘档
> Windows 平台 EPERM 已知现象（见第七节）；归档 Linux 环境全量 504 全绿。Qt / UI 用例均与非 UI
> 分进程执行，未混跑。

### 11.7 延续未决与挂账

- D6-C（CONFIRMED 一次性凭证防重放）、D6-D/E/F（四态 UI 接线 / 回归 / 归档）未开始，待 D6-B
  最终复核批准后按既定顺序推进。
- D5 十项挂账全部保留，不自动销账；挂账项 7（Qt/PySide6 混跑 EXIT=3）根因未查明，继续保留。
- 本轮未连接真实云盘、未写正式库、未触碰缤纷云；未执行正式迁移 / 上传 / 删除 / 覆盖。

## 十二、最终并发证据补充归档（`b715e6b`，锁代理观测真正进入底层 acquire）

> 状态：**D6-B 最终并发证据补充完成，待 ChatGPT 最终验收**。ChatGPT 最终批准 D6-B 前，
> 不得进入 D6-C。本轮生产源码零改动，不重新设计 D6-B、不扩大整改范围。

### 12.1 上一轮证据缺口与本轮整改

- 上一轮（`bef21a4`）场景 A/C 的 `about_to_lock` 事件在 `registry.switch_to()` 调用**之前**发出，
  只能证明切换线程运行到调用前一步，**不能严格证明其已进入同一把锁的 `acquire` 操作**。
- 本轮在 `tests/test_d6_mode_switch.py` 新增测试专用锁代理 `_LockProxy`：
  - 构造接收原有底层 `threading.RLock` 与 `lock_attempted` Event；
  - `acquire(blocking, timeout)` **先在进入底层取锁调用时 `set()` 事件**，再委托 `self._inner.acquire(...)`；
  - `release()` / `__enter__` / `__exit__` / `_is_owned()` 全部委托底层 RLock，上下文管理器语义不变；
  - 代理仅包装同一把底层锁，**不另造锁代替**；不新增生产环境绕过开关、不改生产锁语义。
- fixture `wired_entry` 在**入口装配之前**替换 `registry._lock = _LockProxy(registry._lock, lock_attempted)`，
  使入口 `self._mode_lock` 与注册表 `switch_to` 内部 `with self._lock` 共用同一代理、同一底层 RLock；
  代理随 fixture 函数级重建，测试结束随 registry 丢弃，不跨用例残留。

### 12.2 两个观测口径的区分（关键）

- **线程已发出请求（旧 `about_to_lock`，已废弃）**：信号在调用 `switch_to` 前置位，仅证明线程跑到调用前一步，
  不证明已接触锁；本轮已从两个并发用例移除该信号。
- **已进入底层锁 acquire（本轮 `lock_attempted`）**：信号由代理 `acquire()` 发出，即切换线程真正调用到
  定序锁代理的取锁方法、并即将阻塞在底层 RLock 上；主线程等待该事件作为“切换已竞争同一把锁”的证据。

### 12.3 场景覆盖与同一性断言

- 场景 A `test_entry_action_holds_lock_through_qualification_handshake`（单对象 `execute`）：
  动作线程在锁内持锁暂停 → 切换线程经代理进入底层 acquire 被阻塞 → 主线程等待 `lock_attempted`，
  互证切换未完成（`switched` 未置位）、非阻塞探测 `acquire(blocking=False)` 返回 False、原始版本号 `_mode_version == 0`；
  放行后动作先完成许可消费 + STARTED 持久化登记并退出临界区，切换随后完成、版本递增到 1。
- 场景 C `test_batch_action_holds_lock_through_qualification_handshake`（真实 `begin_batch` + `execute_in_batch`）：
  同一握手口径；保留 D5 整批授权一次性占用模型，不回滚 ONCE / max_uses=1；不因整批已占用而绕过版本栅栏。
- 既有顺序测试 `test_batch_switch_wins_stale_object_rejected` 保留：切换先发生、旧版本批次对象被拒，
  授权不占用、许可不消费、STARTED 未登记、`_dispatch` 零调用。
- 两个并发用例均加同一性断言：
  `entry._mode_lock is registry._lock`（同一代理实例）与
  `entry._mode_lock._inner is registry._lock._inner`（同一把底层 RLock）。

### 12.4 断言证据（两场景一致）

- STARTED 记录唯一：`len(intents) == 1`，`status == "recorded"`，`mode_version == "0"`；
- 分发仅一次：`len(entry.dispatch_calls) == 1`，业务 `_dispatch` 留在锁外；
- 授权消费符合 D5：单对象 `consumed`；批次整批保持 `consumed`，不擅自回滚 ONCE；
- 取得资格时为旧版本：`version_at_enter == 0`；放行后 `current_version() == 1`；
- 无未登记启动；线程异常经 `thread_error` 传回主线程，`join` 后断言为空，不静默吞掉；
- 同步原语为 `Event` + 非阻塞锁探测，不使用 `sleep` 判定竞争成立；等待均设显式 timeout，不永久挂起。

### 12.5 归档与一致性核验

- 源码/测试 commit SHA：`b715e6ba6724d2686fd83f3034acd55555cb8d41`。
- 父提交 SHA：`f28b42ac9a0b4747e08c4bbbd906a25bf914c4b1`（上一轮台账 / 日志提交）。
- 归档分支：`main`；本轮仅 1 个测试文件改动，生产源码零改动。

| 文件 | sha256 前 12 | 字节 | 说明 |
| --- | --- | --- | --- |
| `src/ncm2/security/entry_point.py` | `582077bd9f88` | 47496 | 生产零改动，基线未变 |
| `tests/test_d6_mode_switch.py` | `72bd0c473a5f` | 40871 | `_LockProxy` 代理 + 两用例同一性断言与 acquire 观测 |

### 12.6 归档 Linux 复测（隔离临时库 / 隔离 journal，Python 3.12.11 / pytest 9.2.0）

| 批次 | 范围 | 结果 | 归档日志 |
| --- | --- | --- | --- |
| D6-B 定向 | `test_d6_mode_switch.py`（21 用例） | 21 passed | `docs/stage2d-impl_D6-B_final_directed_result.txt` |
| 相关回归 | D4 入口 / D6 闸门 / 审计链 / 审计服务 / D5 链路 / 并发 / 批次 / 空变更 | 121 passed | `docs/stage2d-impl_D6-B_final_thread_result.txt` |
| 全量非 UI 回归 | `tests/` 排除三 UI 文件与 Qt 三路径链 | 504 passed | `docs/stage2d-impl_D6-B_final_base_result.txt` |
| Qt 三路径链（单独进程） | `test_d5_three_paths_chain.py` | 19 passed | `docs/stage2d-impl_D6-B_final_qt3paths_result.txt` |
| UI 三文件（单独进程） | `test_ui_app.py` / `test_ui_b5.py` / `test_ui_preview_consistency.py` | 25 passed | `docs/stage2d-impl_D6-B_final_ui_result.txt` |

> 本地 Windows（Python 3.13.18）全量非 UI 为 496 passed / 1 skipped，7 failed 为 journal 落盘档
> Windows 平台 EPERM 已知现象（见第七节）；归档 Linux 环境全量 504 全绿。Qt / UI 与非 UI 分进程执行，未混跑。

### 12.7 延续未决与挂账

- D6-C、D6-D/E/F 未开始，待 D6-B 最终复核批准后按既定顺序推进。
- D5 十项挂账全部保留，不自动销账；挂账项 7（Qt/PySide6 混跑 EXIT=3）根因未查明，继续保留；
  本地 Windows 竞争窗口内 `current_version()` / `snapshot()` 读数假象根因未定性，用例已规避为只读原始
  `_mode_version` 字段，Linux 不复现，不据此销账。
- 本轮未连接真实云盘、未写正式库、未触碰缤纷云；未执行正式迁移 / 上传 / 删除 / 覆盖。

## 十三、最终锁竞争信号修正归档（`5631705`，clear 历史事件残留）

> 状态：**D6-B 最终锁竞争证据修正完成，待 ChatGPT 最终验收**。ChatGPT 正式批准前不进入 D6-C；
> 本轮生产源码零改动，不重新设计 D6-B、不扩大范围。

### 13.1 上一轮证据缺口与本轮整改

- `lock_attempted` Event 在 `_write_grant()` 等前置操作中也可能被设置；场景 A、C 在上一轮启动切换线程前
  未清除旧信号，不能排除测试读到历史遗留信号。
- 本轮**仅修改 `tests/test_d6_mode_switch.py`** 两个并发场景：不改 `_LockProxy` 生产语义、不改任何生产源码、
  不新增诊断开关、不使用 sleep 代替同步。

### 13.2 修正时序（场景 A、C 一致）

1. 完成授权准备（`_write_grant` / 真实 `begin_batch` 整批占用）；
2. 动作 / 批次线程启动，确认 `inside_reached`（已进入锁内暂停点、持有模式定序锁）；
3. **`lock_attempted.clear()`**：在切换线程启动之前清除历史残留信号；
4. 启动切换线程；
5. 等待 `lock_attempted`——必须是本轮切换线程经代理 `acquire` 发出的新取锁信号；
6. 继续验证切换未完成（`switched` 未置位）、底层锁仍由动作线程持有（非阻塞探测 `acquire(blocking=False)`
   返回 False）、原始版本号 `_mode_version == 0`；
7. 放行，验证 STARTED 持久化登记完成后切换才生效、版本递增到 1。

`clear()` 严格位于 `inside_reached.wait()` 之后、`t_switch.start()` 之前：场景 A L851，场景 C L954。

### 13.3 保留的既有断言与同步口径

- 线程异常经 `thread_error` 传回主线程，`join` 后断言为空，不静默吞掉；所有等待设显式 timeout，不永久挂起；
- STARTED 记录唯一、`recorded`、`mode_version == "0"`；`dispatch_calls == 1`（`_dispatch` 锁外）；
- 单对象授权 `consumed`；批次整批保持 `consumed`，不回滚 ONCE / max_uses=1；`version_at_enter == 0`；无未登记启动；
- 既有顺序测试 `test_batch_switch_wins_stale_object_rejected`（切换先发生、旧版本批次对象被拒）保留不动。

### 13.4 归档与一致性核验

- 测试 commit SHA：`5631705c2e1980c5d11363979ba029b4946d088b`。
- 父提交 SHA：`32d78b9edfcbaa5378524a4a3c93f3216b45a0c4`（上一轮台账 / 日志提交）。
- 归档分支：`main`；本轮仅 1 个测试文件改动，生产源码零改动。

| 文件 | sha256 前 12 | 字节 | 说明 |
| --- | --- | --- | --- |
| `src/ncm2/security/entry_point.py` | `582077bd9f88` | 47496 | 生产零改动，基线未变 |
| `tests/test_d6_mode_switch.py` | `ff1dee276bb3` | 41405 | 两场景在取锁观测前 clear 历史事件 |

### 13.5 归档 Linux 复测（隔离临时库 / 隔离 journal，Python 3.12.11 / pytest 9.2.0）

| 批次 | 范围 | 结果 | 归档日志 |
| --- | --- | --- | --- |
| D6-B 定向 | `test_d6_mode_switch.py`（21 用例） | 21 passed | `docs/stage2d-impl_D6-B_signal_directed_result.txt` |
| 相关回归 | D4 入口 / D6 闸门 / 审计链 / 审计服务 / D5 链路 / 并发 / 批次 / 空变更 | 121 passed | `docs/stage2d-impl_D6-B_signal_thread_result.txt` |
| 全量非 UI 回归 | `tests/` 排除三 UI 文件与 Qt 三路径链 | 504 passed | `docs/stage2d-impl_D6-B_signal_base_result.txt` |
| Qt 三路径链（单独进程） | `test_d5_three_paths_chain.py` | 19 passed | `docs/stage2d-impl_D6-B_signal_qt3paths_result.txt` |
| UI 三文件（单独进程） | `test_ui_app.py` / `test_ui_b5.py` / `test_ui_preview_consistency.py` | 25 passed | `docs/stage2d-impl_D6-B_signal_ui_result.txt` |

> 本地 Windows 平台 journal 落盘 EPERM 为已知基线（见第七节）；归档 Linux 环境全量 504 全绿。
> Qt / UI 与非 UI 分进程执行，未混跑。

### 13.6 延续未决与挂账

- D6-C、D6-D/E/F 未开始，待 D6-B 最终复核批准后按既定顺序推进。
- D5 十项挂账全部保留，不自动销账；挂账项 7（Qt/PySide6 混跑 EXIT=3）根因未查明，继续保留；
  本地 Windows 竞争窗口内 `current_version()` / `snapshot()` 读数假象根因未定性，用例已规避为只读原始
  `_mode_version` 字段，Linux 不复现，不据此销账。
- 本轮未连接真实云盘、未写正式库、未触碰缤纷云；未执行正式迁移 / 上传 / 删除 / 覆盖。
