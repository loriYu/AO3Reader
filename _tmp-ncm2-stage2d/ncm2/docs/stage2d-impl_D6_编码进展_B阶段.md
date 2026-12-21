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
