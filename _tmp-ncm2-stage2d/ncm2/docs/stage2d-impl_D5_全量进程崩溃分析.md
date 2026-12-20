# D5 全量进程级崩溃留存与原因分析（核对四）

> 结论先行：四次全量运行均复现进程级 `Fatal Python error: Aborted`（EXIT=3），堆栈位置一致；
> 排除三个 UI 测试模块后，全量两次复现 **422 passed / 1 skipped** 全绿；UI 模块单独跑 25 passed 全绿。
> 判定：**崩溃为 Qt(PySide6) 与非 UI 测试同进程混跑的线程/运行时隔离问题，非 D5 授权链路生产代码缺陷**；
> C 层 abort 的精确触发点需后续 Qt 线程隔离专题进一步定位，本轮 D5 不扩大整改。

## 一、留存证据清单

| 日志 | 结果 | 说明 |
| --- | --- | --- |
| `d5_crash_run1.log` | EXIT=3，Aborted | 全量首次复现，堆栈完整 |
| `d5_crash_run2.log` | EXIT=3，Aborted | 第二次全量复现 |
| `d5_crash_run3.log` | EXIT=3，Aborted | 第三次全量复现 |
| `d5_crash_run4.log` | EXIT=3，Aborted | 第四次全量复现（`-X faulthandler`） |
| `d5_full_run_no_ui.log` | 422 passed / 1 skipped | 排除 UI 三模块后全量，全绿 |
| `d5_full_run.log` | 422 passed / 1 skipped | 同上复跑留存 |
| `d5_concurrency.log` | 3 passed | 新增并发用例独立日志 |

> 首次崩溃（摘要记录：exit 3，停在 48%）的原始 stdout/stderr 当时未重定向落盘；pytest 缓存 `lastfailed` 无本次节点记录，属进程级退出未来得及写缓存。本次补证已把四次复现完整堆栈留存。

## 二、崩溃堆栈（四次一致）

worker 线程（调度器工作线程）：

```
database.py L67 session()
repository.py L361 update_progress
archive_service.py L591 handler
scheduler.py L249 _execute
concurrent/futures/thread.py L59 run / L93 _worker
```

主线程（pytest 测试线程，`test_archive_full_chain_success` 轮询 `_wait`）：

```
sqlalchemy/orm/session.py L5408 sessionmaker().__call__
database.py L68 session()
repository.py L67 get
test_d5_grant_task_chain.py L80 _wait → L183 用例
```

pump 线程：`scheduler.py L188 _pump_loop` 阻塞在队列 `get`。

崩溃点特征：进程内调度器工作线程与 pytest 主线程并发进入 `database.session()`；Abort 发生在 SQLAlchemy 会话工厂创建 / 底层 SQLite 连接阶段。`Extension modules` 列表含 `shiboken6 / PySide6.QtCore/QtGui/QtWidgets`。

## 三、复现矩阵（本机隔离环境）

| 运行组合 | 次数 | 结果 |
| --- | --- | --- |
| 全量 `pytest tests/`（含 UI） | 4 | 4 次全部 EXIT=3 Aborted |
| 排除 `test_ui_app.py / test_ui_b5.py / test_ui_preview_consistency.py` | 2 | 422 passed / 1 skipped 全绿 |
| 仅三个 UI 模块 | 1 | 25 passed 全绿 |
| D4+D5 两文件 | 3 | 38 passed 全绿 |
| 前序归档/上下文/入口/服务 + D5 相关 23 文件 | 1 | 364 passed 全绿 |
| 既有调度/归档任务子集 | 2 | 54 passed 全绿 |
| 最小复现脚本（既有链路 / D5 链路各 20 次） | 40 次 | 全部 EXIT=0 |

## 四、是否涉及并发 / 资源耗尽 / 隔离 / 生产代码

- **并发**：是。触发面为调度器工作线程写进度 + 主线程轮询读，并发会话。
- **资源耗尽**：证据不足，未见内存/句柄耗尽迹象；四次均在同一用例位置 abort。
- **测试隔离**：是主要嫌疑。UI 模块在全量收集/运行阶段被加载，PySide6 运行时与调度器工作线程在同一进程内混用，疑似 Qt 线程绑定 / 事件循环残留干扰后续 C 层调用。
- **生产授权代码**：未发现授权核验、占用、绑定逻辑本身的缺陷；非 UI 全量回归 422 全绿。

## 五、判定与未决

1. **可排除**：D5 授权链路在非 UI 场景下存在稳定并发写坏数据 / 越权占用（非 UI 全量全绿，服务层/入口层/任务链并发用例通过）。
2. **不能排除**：Qt 运行时在同进程内与调度器线程混用导致的 C 层 abort；精确触发点（哪一处 Qt 线程/连接句柄被跨线程使用）需后续专题用 faulthandler + 线程栈逐步二分定位。
3. **临时缓解**：全量回归分进程跑——非 UI 套件与 UI 套件分别启动 pytest 进程；CI/本地均按此隔离。
4. **不删除首次失败记录**：四份 abort 堆栈原样保留，不以复跑通过为由删除。

## 六、复跑口径

- 解释器：`<venv>/Scripts/python.exe`（Python 3.13.18，pytest 9.2.0）。
- 非 UI 全量命令：
  `pytest tests/ -q --ignore=tests/test_ui_app.py --ignore=tests/test_ui_b5.py --ignore=tests/test_ui_preview_consistency.py`
- 1 skipped 为既有 symlink 权限项（WinError 1314），非本轮新增。
