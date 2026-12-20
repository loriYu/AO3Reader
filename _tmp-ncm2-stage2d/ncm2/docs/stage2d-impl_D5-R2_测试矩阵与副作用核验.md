# NCM 2.0 · D5-R2 测试矩阵与实际副作用核验（待独立复核）

> 口径：真实 `GrantService` + 真实任务仓储 / 调度器 + 生产形态执行入口
> （`isolated_test=False`）+ 真实 writer，**不用 Mock 冒充核心授权链路**；
> `tmp_path` 隔离库与隔离目录，不写正式库、不接真实云盘。断言落到隔离库记录、
> 操作留痕、授权终态等真实副作用，不只检查返回值或调用次数。
> 种子样本（隔离库）：BID1 河上月色 / 已完结 / rating3；BID2 北岸来信 / 未完结；
> BID3 青峦旧闻 / 已完结；BID5 霜下松声 / 未完结。可做完成变更的未完结对象仅
> BID2、BID5；BID1 已是已完结，同草稿属空变更。

## 一、P0 批量多对象一次性授权模型（`tests/test_d5_r2_batch_grant.py`，9 例）

| 编号 | 用例 | 场景构造 | 实际副作用断言 | 授权终态断言 |
| --- | --- | --- | --- | --- |
| P0-1 | `test_batch_two_books_one_grant_both_written` | BID2、BID5 两本有效对象，一次授权，整批执行 | 两本 `completion` 均写回「已完结」；各留 1 条 `status=ok` 操作记录；任务结果明细所有条目 `ok=True` | `status=consumed`、`uses_remaining=0`；授权对象集合与两本一致 |
| P0-2 | `test_batch_partial_failure_semantics` | BID5 乐观并发快照故意置过期值，BID2 快照正确 | BID2 写回「已完结」并留 1 条记录；BID5 保持「未完结」、0 条记录；条目 BID2 `ok=True`、BID5 `ok=False`/`changed=False`，失败原因含「并发」或「快照」 | 整批授权 `consumed`、`uses_remaining=0`；部分失败不回退授权 |
| P0-3 | `test_batch_object_set_replaced_or_expanded_denied` | 授权绑定 `{BID2,BID5}`；执行集合替换为 `{BID2,BID1}`（替换 + 混入已完结对象） | 批次条目全部 `denied`，原因含「授权」；BID1 保持已完结、BID2 保持未完结；两本均 0 条记录 | 集合核验在占用前拒绝，授权**未被消费**、保持 `ISSUED` |
| P0-4 | `test_batch_param_digest_drift_denied` | 落库后篡改任务参数草稿（标题漂移），授权摘要仍按原草稿固化 | 批次条目全部 `denied`，原因含「授权」；BID2、BID5 保持未完结；两本均 0 条记录 | 授权未被消费、保持 `ISSUED` |
| P0-5 | `test_batch_grant_reuse_no_second_side_effect` | 同一任务 / 同一授权第二次进入 handler | 二次调用抛授权异常；各本记录数与首跑一致（仍为 1），无第二次写入 | `consumed`、`uses_remaining=0` |
| P0-6 | `test_batch_concurrent_competition_one_wins` | 任务 A、伪造复用同一授权句柄的任务 B（独立任务类型 `batch-metadata-reuse` 绕开同类互斥），双线程 `Barrier(2)` 对齐后竞争整批占用 | 成功批次各本留 1 条记录；失败任务无部分副作用；记录所属 `task_id` 集合 ≤ {A,B} 且数量恰为 1（只来自获胜批次） | 授权只被占用一次：`consumed`、`uses_remaining=0` |
| P0-7 | `test_batch_interrupted_restart_no_replay` | `begin_batch` 占用成功后只写回 BID2 即中断；随后 `recover_after_restart` 模拟重启；再尝试二次占用 | BID2 已落库「已完结」；BID5 保持未完结、0 条记录；二次 `begin_batch` 拒绝（`ctx2=None, denied2≠None`），BID5 无新增副作用 | `recover_after_restart` 后授权保持 `consumed` 终态，不被恢复成可执行 |
| P0-8 | `test_batch_object_order_reversed_still_passes` | 授权绑定 `[BID2,BID5]`，执行按反序 `[BID5,BID2]` | 两本均写回「已完结」（集合核验顺序不敏感） | `consumed`、`uses_remaining=0` |
| P0-9 | `test_batch_order_with_unbound_object_rejected` | 反序并混入未绑定对象 BID3 | 批次条目全部 `denied`；BID2、BID5 保持未完结、0 条记录 | 授权未被消费、保持 `ISSUED` |

### P0 覆盖的任务书场景对照

| 任务书要求场景 | 对应用例 |
| --- | --- |
| 两本有效对象，一次授权，两本均成功写入 | P0-1 |
| 多本中部分数据冲突失败，其余按明确批次语义 | P0-2 |
| 授权对象集合被替换 / 扩大，整批拒绝 | P0-3 |
| 参数摘要漂移，整批拒绝 | P0-4 |
| 授权重复使用，第二次执行不产生副作用 | P0-5 |
| 同一授权被两个任务竞争，最多一个批次获胜 | P0-6 |
| 执行中断后重启，不自动重复执行已产生副作用 | P0-7 |
| 对象顺序变化不造成集合核验绕过 | P0-8（反序通过）、P0-9（混入未绑定对象拒绝） |

## 二、B1 空变更授权语义（`tests/test_d5_r2_empty_change.py`，6 例）

| 编号 | 用例 | 场景构造 | 实际副作用断言 | 授权终态断言 |
| --- | --- | --- | --- | --- |
| B1-1 | `test_empty_change_valid_grant_not_consumed_no_side_effect` | BID1 草稿与现状一致（空变更），有效授权 | 标题仍为「河上月色」、完结状态不变；0 条操作记录；结果 `changed=False` | 空变更不消费授权：`status=issued`、`uses_remaining=1` |
| B1-2 | `test_empty_change_missing_grant_denied` | 任务缺授权句柄（未挂 `grant_id`） | 任务落 FAILED，`error_code=GrantTaskError.__name__`，原因含「授权句柄」；标题 / 资料不变、0 条记录 | 无授权可消费 |
| B1-3 | `test_empty_change_forged_grant_denied` | 签发后用不存在的伪造句柄替换任务上下文 | 任务落 FAILED，`error_code` 非空；资料不变、0 条记录 | 伪造句柄核验拒绝 |
| B1-4 | `test_empty_change_revoked_grant_denied` | 授权 `confirm` 后 `revoke`，再入队执行 | 任务落 FAILED，`error_code=GrantTaskError.__name__`，原因含「不可执行」；资料不变、0 条记录 | 授权 `status=revoked` |
| B1-5 | `test_empty_change_param_drift_denied` | 落库后篡改任务参数草稿（标题漂移） | 任务落 FAILED；标题 / 完结状态不变、0 条记录 | 授权未被消费 |
| B1-6 | `test_verify_grant_only_accepts_valid_rejects_revoked` | 直调服务层只读核验：先有效绑定，再撤销同一绑定 | 有效绑定 `verify_grant_only` 返回 `None` 且无写入；撤销后返回拒绝结果、资料不变、0 条记录 | 有效核验后授权仍 `issued`；撤销后核验拒绝 |

### B1 覆盖的任务书场景对照

| 任务书要求场景 | 对应用例 |
| --- | --- |
| 正常空变更 | B1-1 |
| 无授权空变更 | B1-2 |
| 伪造授权空变更 | B1-3 |
| 已撤销授权空变更 | B1-4 |
| 参数漂移空变更 | B1-5 |
| 服务层只读核验有效性 / 撤销拒绝 | B1-6 |

## 三、拒绝路径统一核验口径

- 所有负向用例均断言：拒绝时**无资料写入**（`completion` / 标题保持原状）、**无操作
  记录留痕**；被占用拒绝的授权不进入 `CONSUMED`。
- 重复执行用例断言记录数不增长，不留第二条留痕。
- 中断 / 重启用例断言已落库部分副作用保留、未完成条目不自动重放。
- 调度器同类任务互斥：并发竞争用例通过独立任务类型使两个 handler 能进入并发池竞争，
  避免同类第二任务在互斥等待上死锁。

## 四、回归结果（实际执行）

| 分组 | 结果 | 日志 |
| --- | --- | --- |
| R2 定向（P0 9 + B1 6） | 15 passed | `d5_r2_directed.log` |
| R2 相关回归（D4/D5 链 + 并发 + writer） | 153 passed | `d5_r2_related.log` |
| 非 UI 全量 | 437 passed, 1 skipped | `d5_r2_full_run_no_ui.log` |
| UI 分进程（三路径 / app / b5 / preview） | 19 + 8 + 5 + 12 = 44 passed | `d5_r2_ui_split_process.log` |

> Qt/PySide6 与非 UI 同进程混跑问题继续挂账（挂账项 7）：UI 与非 UI 测试分进程执行；
> 四份 `EXIT=3` 原始 abort 记录保留不删、不改写为偶发环境错误，精确根因未查明。
