# NCM 1.0 阶段0 Mutex P0-2 失败路径定向修复（第二轮）

## 1. 本次实际修改文件

- `src/core/single_instance.py`：释放状态机重构（仅此模块）。
- `src/tests/test_stage0_bootstrap_app.py`：新增 3 个失败路径故障注入用例；既有跨进程用例未改动。
- `src/tests/_stage0_mutex_holder.py`：未改动，随附供复核。

未触碰：正式业务代码、正式数据库、正式账户、正式云端目录；未接 AppContext 真实启动链路；未启动阶段1上传开发。

## 2. 代码差异要点（最小 diff，见 `diff/`）

**问题**：上一版 `ReleaseMutex` 返回失败后，代码仍继续 `CloseHandle` 并清空 `_handle / _owner_tid / _second / abandoned`，把失败路径清理成与正常释放相同的状态；`CloseHandle` 返回值未校验。

**修复**：

- 引入释放状态机 `fresh / held / released / release_failed`。
- `ReleaseMutex` 成功：才进入正常清理流程并置 `released`。
- `ReleaseMutex` 失败：记录完整错误（含 `GetLastError`），置 `release_failed`；保留句柄与所有者线程标识作为诊断依据，不关闭仍可能涉及所有权的句柄，不清理成正常释放状态。
- `CloseHandle` 返回值显式校验；失败同样进入 `release_failed`，句柄保留、不二次关闭。
- 对外状态属性：`release_state`、`release_failed`、`is_cleanly_released`；释放失败时 `owns_mutex` 仍为真（所有权未确认释放），应用不得据此认为锁已释放。
- 既有失败错误不被重复 `release` 静默覆盖；同线程可重试，重试成功才转 `released`。
- 占位锁（非 Windows 退化路径）对称补齐失败态与已释放态。

**保持不动**：WAIT_ABANDONED 保留所有权逻辑、跨线程释放保护、WAIT_FAILED / 句柄创建失败 / 超时失败关闭、正常跨进程释放与重获、既有跨进程测试矩阵。

## 3. 测试命令与结果

环境：Windows，`<venv-python>`，工作目录 `<app_root>`。

定向（阶段0 Mutex + 守卫 + 审计用例）：

```
<pytest> tests/test_stage0_bootstrap_app.py tests/test_stage0_guards.py -q
```

结果：**28 passed, 1 skipped**（skipped 为 symlink 建链权限用例，既有基线跳过）。

新增故障注入用例：

- `test_release_mutex_failure_records_error_and_keeps_failed_state`：ReleaseMutex 失败记错误；失败态不报告正常释放；句柄/线程标识保留；重复 release 不清除失败状态与既有错误；Mock 失败不宣称真实系统 Mutex 已释放。
- `test_closehandle_failure_records_error`：CloseHandle 失败记明确错误；句柄保留、不二次关闭。
- `test_normal_release_closes_handle_and_allows_reacquire`：正常 ReleaseMutex 成功后仍按原方式关句柄，另一实例可重获。

全量回归：

```
<pytest> tests/ -q
```

结果：**787 passed, 1 failed, 1 skipped**。唯一失败：`tests/test_upload_name.py::test_renamed_book_goes_back_to_upload_queue`。

## 4. 失败项核实与边界

- 上述唯一失败属既有基线问题（L5）：`pending_files` 只判存在 cloud+verified 位置即视为已传，不比对云端名与本地名。本轮未改 `upload.py / library.py`，改动仅落在 Mutex 子模块，与该失败链路无关。缺修改前全量基线留痕，原因仍标注为"待核实"，未为全绿修改无关业务逻辑。
- 本轮未连接真实云盘、未执行真实上传；Mutex 真实所有权行为仍由 Windows 子进程用例（持锁拒绝第二实例、正常释放重获、abandoned 持锁、异常退出移交）验证；仅无法稳定真实触发的系统 API 错误返回值用 Mock 注入。
- 1 skipped 为非 Windows / symlink 权限跳过，非本轮引入。

## 5. 尚未解决问题（与本轮 Mutex 子模块无关，按遗留项分别处理）

- L1 独立测试账户 + `_ncm_test/` 隔离云端目录尚未准备。
- L2/L3/L4 守卫、Mutex、审计骨架尚未接入真实启动链路（接入前不得对正式库/正式云盘写）。
- L5 改名回排队失败：缺基线对账，待核实。
- L6 正式库 SHA256 未取到（库占用中）。
- L7 symlink 建链权限跳过；L8 非 Windows 退化占位。

## 6. 下一项可直接执行的开发任务

转入 Cloudreve v4 网页直传核心开发，第一步：核实现有 CloudreveAPI 的真实登录、Token、建会话、分片与回调能力，并定位 `kind=webdav` 导致 v4 API 未初始化的问题。本轮 Mutex 子模块收尾不代表阶段0整体验收通过。
