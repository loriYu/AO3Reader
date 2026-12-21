# NCM 2.0 · D5-R3 测试矩阵与实际副作用核验（待独立复核）

> 口径：真实 `GrantService` + 真实 writer + 真实 `ProtectedOperationEntry`
> （`isolated_test=False`）+ 真实任务仓储 / 可信任务入口，**不用 Mock 冒充核心授权
> 链路**；`tmp_path` 隔离库与隔离目录，不写正式库、不接真实云盘。断言落到隔离库记录、
> 操作留痕、授权终态等真实副作用，不只检查返回值或调用次数。
> 种子样本（隔离库）：BID1 河上月色 / 已完结（空变更）；BID2 北岸来信 / 未完结（有效变更）。

## 一、生产形态空变更（`tests/test_d5_r3_empty_change_production.py`，8 例）

| 编号 | 用例 | 场景构造 | 实际副作用断言 | 授权终态断言 |
| --- | --- | --- | --- | --- |
| R3-1 | `test_production_missing_binding_empty_change_denied` | 生产形态，`binding=None`，空变更直调 `apply_edit` | 结果 `not ok`，原因含“缺少持久化授权绑定”；标题 / 完结状态不变；0 条操作记录；无写入副作用 | 无授权可消费 |
| R3-2 | `test_production_valid_binding_empty_change_ok` | 生产形态，有效绑定，空变更 | 结果 `ok`，`changed=False`；标题 / 完结状态不变；0 条操作记录 | 不消费授权：`status=issued`、`uses_remaining=1` |
| R3-3 | `test_production_forged_binding_empty_change_denied` | 手工拼装不存在的伪造句柄绑定（仅验证核验拒绝） | 结果 `not ok`；资料不变；0 条记录 | 伪造句柄核验拒绝 |
| R3-4 | `test_production_revoked_binding_empty_change_denied` | `confirm` 后 `revoke`，终态记录装配绑定 | 结果 `not ok`；资料不变；0 条记录 | 授权 `status=revoked` |
| R3-5 | `test_production_param_drift_empty_change_denied` | 落库后篡改任务参数草稿，授权摘要按原草稿固化 | 结果 `not ok`；资料不变；0 条记录 | 授权未被消费（`!= consumed`） |
| R3-6 | `test_production_expired_binding_empty_change_denied` | `confirm` 后 `expire`，终态记录装配绑定 | 结果 `not ok`；资料不变；0 条记录 | 授权 `status=expired` |
| R3-7 | `test_isolated_test_legacy_compat_preserved` | 显式隔离测试形态（`isolated_test=True`、未装配授权服务），`binding=None` 空变更 | 隔离兼容回归不破坏：结果 `ok`、`changed=False`；完结状态不变 | 隔离形态不走持久化授权链 |
| R3-8 | `test_production_batch_missing_binding_rejected` | 生产形态批量路径 `apply_batch`，`binding=None`，范围白名单含有效对象 BID2 | 条目全 `denied`、`changed=False`；BID2 保持未完结；0 条记录；不逐本尝试 | 无授权可消费 |

## 二、任务书场景对照

| 任务书要求场景 | 对应用例 |
| --- | --- |
| 生产形态 + `binding=None` + 空变更：拒绝 | R3-1 |
| 生产形态 + 有效 `binding` + 空变更：`changed=False`，授权仍 ISSUED | R3-2 |
| 生产形态 + 伪造 `binding` + 空变更：拒绝 | R3-3 |
| 生产形态 + 已撤销 `binding` + 空变更：拒绝 | R3-4 |
| 生产形态 + 参数摘要漂移 + 空变更：拒绝 | R3-5 |
| 生产形态 + 已过期授权 + 空变更：拒绝 | R3-6 |
| 显式隔离测试模式既有兼容行为：回归不破坏 | R3-7 |
| 批量路径生产缺绑定不放行（不只 handler 层拦截） | R3-8 |

## 三、拒绝路径统一核验口径

- 所有负向用例断言：资料数据未变化、无新增操作记录、无写入副作用；任务 / 调用结果明确
  为拒绝，不是成功的空变更。
- 有效空变更断言：`changed=False`；无资料写入与操作记录；授权 `ISSUED`、
  `uses_remaining=1`。
- 批量路径在 writer 层即设缺绑定闸门，不依赖上层 handler 拦截。

## 四、回归结果（实际执行）

| 分组 | 结果 | 日志 |
| --- | --- | --- |
| R3+R2 定向（R3 8 + R2 15） | 23 passed | `d5_r3_directed.log` |
| 相关回归（D4/D5 链 + 并发 + writer） | 153 passed | `d5_r3_related.log` |
| 非 UI 全量 | 445 passed, 1 skipped | `d5_r3_full_run_no_ui.log` |
| UI 分进程（app / b5 / preview） | 8 + 5 + 12 = 25 passed | `d5_r3_ui_split_process.log` |
| UI 三路径链 | `EXIT=3 Aborted`（既有挂账项 7，第五份原始记录保留） | `d5_crash_run5.log` |

> Qt/PySide6 与非 UI 同进程混跑问题继续挂账：UI 与非 UI 分进程执行；`EXIT=3` 原始
> 记录保留不删、不改写为偶发环境错误，精确根因未查明。
