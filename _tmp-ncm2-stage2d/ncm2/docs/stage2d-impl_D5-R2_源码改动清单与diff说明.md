# NCM 2.0 · D5-R2 源码改动清单与 diff 说明（待独立复核）

> **口径声明**：本机源码根不是 Git 仓库、没有 D4 基线，本清单只提供文件 / 函数 /
> 行号 / 改动说明，**不是逐行前后对照 diff**。逐行差异待取得 D4 基线与 D5 实际源码后
> 补齐（挂账项 8）。下表行号基于本轮整改后源码现状，供独立复核定位。
> 证据分层：标注「源码证据」的条目已在本轮读取实际源码核对；标注「测试证据」的条目
> 由隔离库真实链路测试断言支撑；未在表内出现的模块本轮未改动。

## 一、生产源码改动

### 1. `src/ncm2/security/entry_point.py`（源码证据）

| 位置 | 符号 | 本轮改动 | 说明 |
| --- | --- | --- | --- |
| L34 | `errors` 导入 | 补 `ObjectMismatchError` | 批次对象归属核验异常类型；`ObjectMismatchError(PermitError)`，由 `execute_in_batch` 的 `except PermitError` 收口为拒绝结果 |
| L134-160 | 嵌套类 `_BatchContext` | 新增 | 一次整批授权占用后的受控执行上下文；`__slots__=("_anchor","binding","operation","object_ids","_lock")`；持有已核验绑定快照、批次动作、授权对象 `book_id` 集合、入口锚点；`ensure_object(book_id)` 核验对象属于授权整批集合，越界抛 `ObjectMismatchError`。类由入口内部构造，业务层拿不到签发 / 占用接口 |
| L162-217 | `begin_batch(operation, binding)` | 新增 | 整批授权核验 + 一次原子占用：`_authorize_grant` 首次整批只读核验 → `self._lock` 内 `_reverify_consume_grant` 二次核验 + 条件更新占用一次 → 构造 `_BatchContext` 返回 `(ctx, None)`；任一核验 / 占用失败返回 `(None, denied)`，零写入。`binding` 为空、对象集合为空、生产模式未装配授权服务均 fail-closed |
| L331-414 | `execute_in_batch(batch_ctx, operation, target, payload, *, subject, object_hash)` | 新增 | 批次上下文内逐对象执行：①上下文锚点归属核验（跨入口 / 自造句柄拒绝）；②批次动作一致性核验；③单对象归属授权集合核验；④内部签发单对象当场凭证；⑤上下文 / 要素校验；⑥目标锁内只消费当场凭证，**不回库核验 / 不重复 consume 持久化授权**；⑦签票分发。异常分级与 `execute` 一致 |
| L416-426 | `verify_grant_only(operation, binding)` | 新增 | 持久化授权只读核验（不占用、不消费），复用 `_authorize_grant`；通过返回 `None`，否则返回拒绝结果。供空变更早退前核验 |

### 2. `src/ncm2/library/writer.py`（源码证据）

| 位置 | 符号 | 本轮改动 | 说明 |
| --- | --- | --- | --- |
| L140-146 | `apply_edit(...)` 签名 | 新增 `batch_ctx: Any = None` 关键字参数 | 批次上下文槽位；缺省走单条 / 撤销链 |
| L184-197 | `apply_edit` 空变更分支 | 改为先只读核验 | `normalized` 为空时，`binding` 非空先调 `entry.verify_grant_only`；`denied` 即返回拒绝结果，通过才返回 `success(changed=False)`，授权不被占用。隔离旧链（`binding is None`）维持既有兼容 |
| L212-221 | `apply_edit` 执行分发 | 分两条路径 | 有 `batch_ctx` 走 `execute_in_batch`；否则走既有 `execute`（单条编辑 / 撤销链） |
| L283-288 | `apply_batch` 整批占用 | 新增 | `binding` 非空且 `scope` 非空时先 `entry.begin_batch` 整批核验 + 占用；得到 `batch_ctx` 或 `batch_denied` |
| L304-315 | `apply_batch` 整批拒绝条目 | 新增 | `batch_denied` 非空时逐条记 `denied` 条目（reason=`整批授权拒绝: …`），不逐本尝试、不产生写入副作用 |
| L331-334 | `apply_batch` 逐本分发 | 传 `batch_ctx` | 占用成功后逐本 `apply_edit(..., binding=binding, batch_ctx=batch_ctx)` |

## 二、未改动的关键边界（源码证据）

- `GrantService` 生命周期仍为 `LIFECYCLE_ONCE`、`SUPPORTED_MAX_USES=1`；`consume`
  条件更新 `ISSUED → CONSUMED`、`uses_remaining=0` 的逻辑本轮未放宽。
- 单条编辑 / 撤销链 `apply_edit`（无 `batch_ctx`）、`undo` 仍走既有 `execute` 入口，
  本轮未改其授权核验 / 占用流程。
- 第一轮收口的 UI 编排与 handler 层（`ui/main_window.py`、`ui/dialogs.py`、
  `ui/pages/records_page.py`）本轮未改动；`_batch_handler` 仍经 `resolve_binding`
  重建绑定后调 `apply_batch(..., binding=binding)`。
- `_compatible_permit` 未改：生产形态（`binding` 非空）返回 `None`，当场凭证由入口
  内部签发；旧直签分支仅 `isolated_test=True` 隔离测试形态保留。

## 三、测试改动（测试证据）

| 文件 | 改动 | 用例 |
| --- | --- | --- |
| `tests/test_d5_r2_batch_grant.py` | 新增 | P0 九例：两本一次授权均写回；部分冲突失败语义；集合替换 / 扩大拒绝；参数摘要漂移拒绝；授权复用无第二次副作用；双任务竞争最多一胜；中断重启不重放；反序通过；混入未绑定对象拒绝 |
| `tests/test_d5_r2_empty_change.py` | 新增 | B1 六例：有效空变更不消费授权；缺句柄拒绝；伪造句柄拒绝；已撤销拒绝；参数漂移拒绝；`verify_grant_only` 有效通过 / 撤销拒绝 |
| `tests/test_entry_point.py` L395-408 | 公开 API 白名单更新 | 断言入口公开面 ⊆ `{issue_permit, execute, begin_batch, execute_in_batch, verify_grant_only}`；三者为受控调用面，不暴露适配器 / 凭证 / 句柄 / 装配签票 |

## 四、尚不能独立验证的内容

- 本轮未取得 D4 基线，无法提供本轮改动的逐行前后对照（挂账项 8）。
- 跨进程 / 跨机器分布式调度并发未在本批验证（挂账项 4）；P0-6 竞争用例为进程内双线程
  对齐竞争，不代表跨进程 / 跨机器结论。
- 生产形态 UI 异步落定后的界面刷新时序未做长时间交互观察；断言以隔离库真实副作用为准。
