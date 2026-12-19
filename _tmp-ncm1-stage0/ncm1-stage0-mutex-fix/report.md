# NCM 1.0 阶段 0 · Mutex 所有权缺陷定向修复报告

日期：2026-12-20
范围：仅 `core/single_instance.py` 及其必要测试；不触碰生产业务链路、正式库、正式账户与真实云端。
基线：公开归档提交 `635042d` 中的 `src/core/single_instance.py`。

## 1. 本轮结论

独立复核指出的 P0-1～P0-3 所有权管理缺陷已在源码层修复；P0-4 十项跨进程验证矩阵已在 Windows 真实子进程下落地，无法真实触发的返回值路径（WAIT_FAILED / 句柄创建失败 / 超时）才用内核返回值注入，Mock 不替代任何所有权行为。

- 定向：**25 passed, 1 skipped**（symlink 用例因当前 Windows 环境无建链权限跳过）。
- 全量首轮：783 passed, 2 failed, 1 skipped；其中一条 WebDAV 端到端用例报 10053 连接中止。
- 该 WebDAV 用例单独复跑：**1 passed**；全量复跑：**784 passed, 1 failed, 1 skipped**，唯一失败为既有基线 L5。
- 本轮未为测试全绿修改任何业务逻辑；未接入阶段 1 上传业务开发。

## 2. P0 缺陷逐条对照

### P0-1 WAIT_ABANDONED 错误释放（已修复）

**修复前**：`WaitForSingleObject()` 返回 `WAIT_ABANDONED` 后立即 `ReleaseMutex()`，随后仍按成功返回。

**修复后**（`single_instance.py` L106–109）：
- 取得 `WAIT_ABANDONED` 时仅置 `abandoned=True`；
- **保留当前线程取得的 Mutex 所有权**，不调用 `ReleaseMutex` 提前释放；
- 不提供任何自动恢复旧任务的接口；旧任务恢复前必须先核查本地状态与远端状态（阶段 1 补偿扫描职责）；
- 所有权在持有线程正常退出时由 `release()` 释放。

**证据用例**：`test_wait_abandoned_keeps_ownership_no_premature_release`（取得 abandoned 后同名校验第二实例被拒，证明所有权未被提前释放）；`test_abnormal_exit_marks_next_instance_abandoned`、`test_abandoned_holder_keeps_lock_third_instance_rejected_then_release`（真实跨进程 abandoned 移交）。

### P0-2 release() 所有权释放（已修复）

**修复前**：`release()` 仅 `CloseHandle`，未显式 `ReleaseMutex`；无线程归属记录；无重复释放保护；失败静默。

**修复后**（`single_instance.py` L135–165、L199–216）：
1. acquire 成功后记录持有线程标识 `_owner_tid = threading.get_ident()`（L132）；
2. `release()` 前校验当前线程标识，跨线程不释放、显式记录 `last_error`，不假装成功（L149–156）；
3. 仅当前线程持有 Mutex 时调用 `ReleaseMutex`，成功后再 `CloseHandle`（L158–161）；
4. `ReleaseMutex` 返回失败时把 `GetLastError()` 写入 `last_error`，不静默宣称锁已正常释放（L159–160）；
5. 幂等：`_handle is None` 直接早退，重复 `release()` 不重复释放（L146–147）；
6. 第二实例 `_handle=None`，`release()` 早退，不调用 `ReleaseMutex`（L146、L96–101）。

**证据用例**：`test_cross_thread_release_does_not_claim_success`（主线程持锁、另一线程调 release，断言跨线程错误已记录、所有权仍在所有者线程、第二实例被拒、本线程正常释放）；`test_mutex_reusable_after_release`、`test_lock_reacquired_after_release_while_holder_alive`（正常释放与重获）。

### P0-3 WaitForSingleObject 失败关闭（已修复）

**修复前**：未知返回值可能最终返回成功；`WAIT_TIMEOUT` 被并入成功分支；未校验 `CreateMutexW` 句柄有效性。

**修复后**（`single_instance.py` L80–129）：
- `CreateMutexW` 返回 NULL 或 `INVALID_HANDLE_VALUE` 判创建失败，关闭残留句柄后抛 `SingleInstanceError`（L84–90）；
- `WAIT_OBJECT_0`：成功持有；
- `WAIT_ABANDONED`：取得所有权并标记 abandoned；
- `WAIT_FAILED`：关闭句柄，失败关闭抛错（L120–125）；
- `WAIT_TIMEOUT`：不算成功；已存在场景判第二实例拒绝，否则失败关闭抛错（L110–119）；
- 其他未预期返回值：关闭句柄，失败关闭抛错（L126–129）；
- 任何无法确认当前线程持有 Mutex 的系统级失败抛 `SingleInstanceError`，不允许进入业务流程。

**证据用例**：`test_wait_failed_closes_fast`、`test_create_mutex_handle_failure_closes_fast`、`test_wait_timeout_is_not_success`；各失败用例均断言 `_handle is None` 且 `owns_mutex is False`（失败不留句柄）。

### P0-4 跨进程验证矩阵（十项，全部落地）

| # | 复核要求 | 落地用例 | 方式 |
| --- | --- | --- | --- |
| 1 | 第一实例持锁时第二实例被拒绝 | `test_cross_process_second_instance_rejected_before_business` | 真实子进程 |
| 2 | 正常 release() 后原进程仍存活，第二进程可获锁 | `test_lock_reacquired_after_release_while_holder_alive` | 真实子进程 |
| 3 | abandoned 后当前实例仍持锁 | `test_abandoned_holder_keeps_lock_third_instance_rejected_then_release` | 真实子进程 |
| 4 | abandoned 实例未退出，第三实例仍被拒 | 同上 | 真实子进程 |
| 5 | abandoned 实例正常释放后第三实例才可获 | 同上 | 真实子进程 |
| 6 | 异常终止后下一实例取得锁必须标记 abandoned | `test_abnormal_exit_marks_next_instance_abandoned`（及用例 3） | 真实子进程 |
| 7 | WAIT_FAILED 失败关闭 | `test_wait_failed_closes_fast` | 内核返回值注入 |
| 8 | CreateMutexW 句柄创建失败失败关闭 | `test_create_mutex_handle_failure_closes_fast` | 内核返回值注入 |
| 9 | 失败实例不留句柄 | 上述失败用例断言 `_handle is None` / `owns_mutex is False` | 进程内 |
| 10 | 跨线程释放不得假装成功 | `test_cross_thread_release_does_not_claim_success` | 真实线程 |

**abandoned 时序说明**：Windows 下若等待者在持锁进程退出后才打开同名 Mutex，旧对象可能已随句柄关闭销毁，新建对象不携带 abandoned 历史。因此用例 3/6 中，等待者在第一实例退出前就打开同名 Mutex 并以长超时阻塞等待（`wait_ms=8000`），持锁进程被终止时对象仍存活，内核才移交 `WAIT_ABANDONED` 所有权。骨架 `wait_ms=0` 为启动期快速判断默认值；大于 0 仅用于复现/验证所有权移交。

### P0-5 安全边界（本轮保持）

- 未修改正式生产数据库；
- 未接入正式 `AppContext`；
- 未对正式云端执行任何写操作；
- 未修改正式账户；
- 未启动阶段 1 上传业务开发；
- 未为测试操作真实书库；
- 本轮改动仅限阶段 0 骨架三文件：`core/single_instance.py`、`tests/test_stage0_bootstrap_app.py`、`tests/_stage0_mutex_holder.py`。

## 3. 测试结果与失败分类

### 3.1 定向

命令：`pytest tests/test_stage0_bootstrap_app.py tests/test_stage0_guards.py -v`
结果：**25 passed, 1 skipped**（跳过项：符号链接用例，环境无建链权限）。完整输出见 `evidence/mutex-targeted.log`。

### 3.2 全量回归

- 首轮：`pytest tests/ -q` → 783 passed, 2 failed, 1 skipped。
- 单独复跑 `test_upload_pipeline_end_to_end` → 1 passed。
- 复跑：`pytest tests/ -q` → **784 passed, 1 failed, 1 skipped**。

### 3.3 失败分类

| 用例 | 分类 | 依据 |
| --- | --- | --- |
| `test_upload_name.py::test_renamed_book_goes_back_to_upload_queue`（L5） | **原因尚未最终确定，倾向既有缺陷** | 沿用前轮核实：`_PENDING_SQL` 只判存在 cloud+verified 位置即视为已传，不比对云端名与本地名；改名后旧名 cloud verified 位置未置 stale。本轮未改 `upload.py` / `library.py` 该链路；本地 main 为较早快照、工作区存在 NCM2 批次累积未提交改动，缺修改前全量基线留痕，故不武断定为既有失败，也不判为本轮回归。 |
| `test_webdav.py::test_upload_pipeline_end_to_end` | **全量并发下偶发连接中止，非本轮回归** | 首轮报 10053 `ConnectionAbortedError`（本地 FakeDAV 连接被中止）；单独复跑通过；全量复跑未再复现。本轮三文件均为阶段 0 未跟踪骨架，未修改 `test_webdav.py` 及上传/WebDAV 源码。 |

警告均为既有 `datetime.utcnow()` DeprecationWarning，与本轮无关。

## 4. 归档材料清单

```
ncm1-stage0-mutex-fix/
├── report.md                                  本报告（脱敏副本）
├── src/
│   ├── core/single_instance.py                修复后完整源码
│   ├── tests/test_stage0_bootstrap_app.py      跨进程测试矩阵完整代码
│   └── tests/_stage0_mutex_holder.py           跨进程持锁端子进程
├── diff/
│   ├── single_instance.py.diff                修复前后差异
│   ├── test_stage0_bootstrap_app.py.diff
│   └── _stage0_mutex_holder.py.diff
├── evidence/
│   ├── mutex-targeted.log                     定向逐用例输出
│   ├── mutex-full-regression-first.log        全量首轮（含偶发 10053）
│   ├── mutex-full-regression-rerun.log        全量复跑（仅 L5）
│   └── webdav-pipeline-rerun.log             WebDAV 用例单独复跑通过
└── SHA256SUMS.txt                             脱敏归档副本哈希台账
```

## 5. 遗留项（不影响本轮 Mutex 缺陷闭环）

- 守卫 / Mutex / 审计三处骨架尚未接入生产真实启动链路（L2/L3/L4），接线属阶段 1；
- 独立测试账户与专用 `_ncm_test/` 隔离云端目录仍未准备（L1）；
- L5 缺修改前全量基线留痕，待补基线对账；
- 符号链接用例受当前环境建链权限限制跳过（L7）；
- 非 Windows 退化占位不承诺跨进程强一致（L8）。
