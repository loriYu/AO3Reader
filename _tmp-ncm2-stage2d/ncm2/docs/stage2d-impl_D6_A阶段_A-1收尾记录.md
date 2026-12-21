# NCM 2.0 · D6-A 阶段 A-1 收尾记录（待 ChatGPT 最后一次编码前独立复核）

> 状态：第二轮独立复核后，A-2 / A-3 / A-4 / A-5 已通过；本轮仅收尾 A-1 剩余两个
> 可靠性问题。已归档公开仓（提交号见复核通过后回写），待 ChatGPT 最后一次编码前
> 独立复核；**归档不等于 D6 实现验收通过**。独立复核再次批准前，D6 其余编码与测试
> 继续按既有门禁口径推进。
>
> 本轮边界：不重新设计 D6、不重做 A 主体、不改 A-2 STARTED 失败阻断、不改 A-3
> WAL + synchronous=FULL、不改 A-4 五类拒绝挂钩、不改 A-5 schema 6→7；不重做 D5
> 授权模型，不放宽 ONCE / max_uses=1；D5 十项挂账全部保留、不自动销账；不重审
> D3/D4/D5。不连接真实云盘、不写正式库、不触碰缤纷云，不执行正式资料迁移 / 上传 /
> 删除 / 覆盖。
>
> B 入口版本栅栏 / 并发竞争 / 崩溃恢复三档、C 凭证防重放、D 四态 UI 接线仍保持
> 未完成，本轮不提前宣称完成。

## 一、复核问题与改动对照

### 问题 1 · 目录 fsync 失败被静默吞掉，仍可能标记持久化成功

- **复核问题**：旧 `_fsync_dir()` 对目录打开失败、`os.fsync(fd)` 失败均容错返回，
  调用方仍可能将 journal 标记为 `persisted=True`。需区分成功、不支持、真实 I/O 失败；
  真实同步失败必须向上返回失败，不允许在目录同步失败后仍报告可靠持久化成功，也不得
  因此继续执行后续业务副作用。
- **修改文件**：`src/ncm2/security/audit_service.py`
- **改动要点**：
  - `_fsync_dir(path)` 改为：目录 `os.open` 失败或 `os.fsync(fd)` 失败一律抛
    `OSError`，不再静默 `return` / `pass`；失败信息标注对应目录路径。
  - 不支持必要目录同步的平台按失败处理（fail-closed）：调用方据此判该载体不可用，
    不得伪装成可靠持久化成功。
  - 上层 `_persist_intent_journal()` 抛出的 `OSError` 由 `begin_intent()` 既有
    `except OSError` 分支接住，返回 `persisted=False`、`medium=unavailable`；
    `_update_journal()` 既有 `except OSError` 分支返回 `False`，沿用 A-2 STARTED
    失败阻断口径，不在本轮改动。
  - 不凭函数调用返回、内存状态或普通日志视为已可靠登记。

### 问题 2 · 首次创建 journal 目录缺少上一级目录项同步

- **复核问题**：旧实现只同步 journal 目录自身，未确保新建目录在其父目录中的目录项
  完成同步。需按实际创建层级完成必要的目录同步，不能只同步最末级目录而忽略新建
  目录的上级目录项；不支持必要同步的平台必须明确返回不可用，不能伪装成功。
- **修改文件**：`src/ncm2/security/audit_service.py`
- **改动要点**：
  - 新增 `_ensure_journal_dir()`：确保 journal 目录存在，返回需逐级 fsync 的目录链
    （深 → 浅）。链从 journal 目录本身一直到首个已存在祖先（含祖先本身）：新建目录
    链上每一级的目录项（新目录落名进父目录）都要同步，不只同步最末级。
  - 新增 `_fsync_dir_chain(chain)`：逐级 fsync 目录链（深 → 浅）；任一目录同步失败
    抛 `OSError`。
  - 写文件 `flush + fsync` 之后，对文件父目录向上逐级同步目录项；文件目录项落名
    与新建目录链目录项均被覆盖。
  - append-only 事件行结构未改：snapshot 基线行 + update 增量行，未改为截断重写。

## 二、测试用例与结果（隔离临时库 / 隔离 journal 目录）

`tests/test_d6_audit_service.py`、`tests/test_d6_permission_denied_audit.py`：

| 复核要求 | 用例 | 结果 |
| --- | --- | --- |
| 1. 目录 fsync 正常成功，允许持久化成功 | `test_journal_dir_fsync_on_create_and_append` | passed |
| 2. 目录 fsync 失败，必须返回持久化失败 | `test_journal_dir_fsync_failure_marks_intent_unavailable` | passed |
| 3. 首次创建 journal 目录时验证父目录同步（逐级） | `test_journal_multi_level_new_dir_syncs_parent_entries` | passed |
| 4. 同步失败后 `begin_intent()` 不得返回 `persisted=True` | `test_journal_dir_fsync_failure_marks_intent_unavailable`（断言 `persisted is False`、`medium=unavailable`、`intent_id=""`） | passed |
| 5. 同步失败后入口不得分发任何业务副作用 | `test_audit_dir_sync_failure_blocks_dispatch_no_side_effect`（真实授权链路装配，spy `_dispatch` 零调用） | passed |

- 端到端零副作用用例装配：库不可用降级 journal，journal 目录同步失败时 `begin_intent`
  判持久化不可用，入口在分发副作用前返回；断言业务结果非 `SUCCESS`、`_dispatch`
  零调用，不产生业务副作用，也不把失败记成已可靠持久化。
- 既有 `test_journal_dir_fsync_on_create_and_append` 按逐级同步口径更新：断言
  journal 目录与其父目录均进入打开 / 同步链。

## 三、回归矩阵（隔离环境，分进程口径）

| 批次 | 范围 | 结果 | 退出码 | 日志 |
| --- | --- | --- | --- | --- |
| D6 定向全集 | 审计服务 / 拒绝挂钩两个定向文件 | 26 passed | 0 | `docs/stage2d-impl_D6-A_A1收尾_directed_result.txt` |
| 基础批次（无后台线程） | 单元 + D4/D5 装配 + 迁移 + D6 定向 | 332 passed | 0 | `docs/stage2d-impl_D6-A_A1收尾_base_result.txt` |
| 链路 / 线程批次（含 scheduler） | 调度 / 恢复 / 任务链 / 批量 / 启动装配 / 审计链 | 151 passed | 0 | `docs/stage2d-impl_D6-A_A1收尾_thread_result.txt` |
| Qt 三路径单独进程 | `test_d5_three_paths_chain.py`（QApplication） | 19 passed | 0 | `docs/stage2d-impl_D6-A_A1收尾_qt3paths_result.txt` |

- 非 UI 可跑用例合计：483 passed，EXIT=0（base 332 + thread 151）。
- 三 UI 文件（`test_ui_app.py` / `test_ui_b5.py` /
  `test_ui_preview_consistency.py`）按挂账项 7 不与非 UI 同进程混跑，本轮未纳入
  混跑批次。
- **Qt 批次说明**：Linux 隔离环境单独进程复跑 `test_d5_three_paths_chain.py` 19
  passed，未复现既往 Windows/PySide6 环境下的 native 访问违例。挂账项 7 根因仍未
  查明，UI / 非 UI 分进程执行口径保留。
- 全程隔离 `tmp_path` / 隔离临时库，未连接真实云盘、未写正式库、未触碰缤纷云。

## 四、本轮改动文件清单

**源码**
- `src/ncm2/security/audit_service.py`（A-1 目录 fsync 失败上抛 + 新建目录逐级
  父目录项同步；append-only 行结构未改）

**测试**
- `tests/test_d6_audit_service.py`（目录 fsync 成功 / 失败 / 多级父目录同步用例）
- `tests/test_d6_permission_denied_audit.py`（审计目录同步失败 → 入口零副作用端到端
  用例 + 模拟不可用审计库夹具）

## 五、保留挂账（不自动销账）

- D5 十项挂账全部保留；跨进程 / 跨机器分布式并发不在本轮进程内方案覆盖。
- 挂账项 7：Qt / PySide6 混跑 native 访问违例，根因未查明；UI / 非 UI 分进程执行。
- 未决环境边界：目录 fd 打开 / fsync 在部分平台（如 Windows）不被支持，按 fail-closed
  判 journal 载体不可用；本实现不宣称任意硬件 / 文件系统 / 掉电工况下绝对不丢失。
