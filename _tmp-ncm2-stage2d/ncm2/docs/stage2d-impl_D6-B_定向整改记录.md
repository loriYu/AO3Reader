# NCM 2.0 · D6-B 定向整改记录（待 ChatGPT 独立复核）

> 状态：**D6-B 定向整改完成，待 ChatGPT 独立复核**。归档不等于验收通过；
> 独立复核明确批准 D6-B 前，不开始 D6-C 编码与测试。本轮只修复复核列出的并发
> 窗口及对应测试，不重新设计 D6-B、不扩大范围。
>
> 复核结论（提交 `14ca2f4`）：版本检查与 STARTED 资格登记没有处于同一个共享定序
> 锁临界区，单对象执行与批次执行均存在。动作可能读到旧版本快照、通过版本核对并
> 释放模式锁后，另一线程完成模式切换递增版本，旧版本动作继续占用授权 / 消费许可 /
> 持久化 STARTED，违反 R4-2 版本栅栏与资格登记原子定序要求。
>
> 本轮边界：不修改 D6-A 已通过实现（除本次整改直接相关处，未发现回归）；不改 D5
> 授权模型、不放宽 ONCE / max_uses=1；不回滚已消费授权来伪造未消费状态；STARTED
> 持久化失败仍阻断副作用分发；不把整段业务副作用执行放进全局模式锁。不连接真实
> 云盘、不写正式库、不触碰缤纷云；不执行正式迁移 / 上传 / 删除 / 覆盖。D5 十项挂账
> 全部保留、不自动销账；C、D 不提前宣称完成。

## 一、问题定位与整改对照

### 单对象路径 `ProtectedOperationEntry.execute`

- **整改前窗口**：`_version_fresh(snap)` 在 `with self._mode_lock` 内核对后即退出
  模式锁；退出锁后才执行 `_reverify_consume_grant()`（授权二次核验占用）、
  `permit.consume()`（许可消费）、`mark_started()`（STARTED 持久化登记）。
- **整改后临界区**（`src/ncm2/security/entry_point.py`，行号以归档现状为准）：
  - L385 `with self._target_lock(str(resolved)):` 目标串行锁；
  - L392 `with self._mode_lock:` 注册表定序锁（模式切换竞争同一把锁）；
  - L393 `_version_fresh(snap)` 版本新鲜核对，过期即拒绝取得资格、不占用授权、零副作用；
  - L411–L412 副作用前授权二次只读核验 + 持久化记录原子占用（条件 `grant_service
    非空 and side_effect and binding 非空`）；
  - L414–L415 许可自身锁内原子消费当场凭证；
  - L422–L435 `mark_started(...)` 同一临界区内可靠持久化 STARTED；登记失败即阻断，
    返回 `FAILED`，不把调用返回 / 内存状态当作已登记；
  - L436–L438 签发单次凭证、`_dispatch` 副作用分发在模式锁**外**执行；L440 业务结果
    回写意图记录在锁外。锁在资格登记成功或明确失败之后释放；`with` 保证锁释放，
    锁内异常由既有外层 except 链收口。

### 批次路径 `ProtectedOperationEntry.execute_in_batch`

- **整改后临界区**：
  - L557 `with self._target_lock(str(resolved)):`；
  - L562 `with self._mode_lock:` 同一把注册表定序锁；
  - L563 版本新鲜核对，过期拒绝该对象取得资格；
  - L578–L579 许可自身锁内原子消费当场凭证（持久化授权已在 `begin_batch` 整批占用，
    此处不重复占用，符合 D5 既有模型、不回滚整批占用）；
  - L581–L594 `mark_started(...)` 同一临界区内可靠持久化，失败阻断；
  - L595–L597 签发凭证、`_dispatch`、结果回写在锁外。

### 口径边界（如实说明）

- 模式切换继续使用同一把注册表锁（`mode_registry.lock`）；未装配注册表的兼容形态
  退化为 `RLock()` 并跳过版本核对，不破坏既有装配。
- 跨进程 / 跨机器分布式定序不在本轮（挂账项 4）；本方案为进程内内存实现。
- STARTED 仅代表取得启动资格，不等于物理副作用落地；崩溃恢复以实际痕迹核对为准。

## 二、新增真实入口确定性并发测试

`tests/test_d6_mode_switch.py` 新增生产形态全链路夹具 `wired_entry`（registry + 真实
GrantService + AuditService + 隔离库 / 隔离目录，`isolated_test=False`），子类
`_CountingEntry` 覆盖 `_dispatch` 计数、可注入固定旧快照 `fixed_snap`、锁内钩子
`entered` Event 与 `version_at_enter`。三场景全部使用 `threading.Event` / 显式
join 同步控制，不依赖 sleep 或偶然线程调度。

| 场景 | 用例 | 断言证据 |
| --- | --- | --- |
| A 动作先取得定序资格 | `test_entry_action_wins_order_switch_cannot_interleave` | 切换线程等 `entered` 后尝试取同一把锁；`res.ok`；`dispatch_calls` 长度 1；授权 `consumed`；`version_at_enter == 0`（资格登记时版本仍 0，切换未插入中间）；最终版本 1；意图 `recorded` 且 `mode_version == "0"` |
| B 切换先取得定序资格 | `test_entry_switch_wins_old_version_rejected_zero_side_effect` | 先 `switch_to(OFFICE)` 递增 v1，动作持切换前固定旧快照 v0；结果 `DENIED`；授权仍 `issued`（未占用）；`dispatch_calls == []`；目标文件不存在；无 `started` 状态意图；`PERMISSION_DENIED` 事件实际落库 |
| C 批次路径 | `test_batch_switch_wins_stale_object_rejected` | `begin_batch` 整批占用（`consumed`，D5 既有模型不回滚）后切换 v1；旧版本批次对象 `execute_in_batch` 被拒；结果 `DENIED`；`dispatch_calls == []`；无 `started` 意图 |

## 三、回归矩阵（隔离临时库 / 隔离 journal，分进程口径）

| 批次 | 范围 | 结果 | 退出码 | 归档日志 |
| --- | --- | --- | --- | --- |
| D6-B 定向 | `test_d6_mode_switch.py`（19 用例：既有 16 + 场景 A/B/C） | 19 passed | 0 | `docs/stage2d-impl_D6-B_fix_directed_result.txt` |
| 相关回归 | D4 入口授权 / D6 闸门 / 审计链 / 审计服务 / D5 链路 / 并发 / 批次 | 72 passed | 0 | `docs/stage2d-impl_D6-B_fix_thread_result.txt` |
| 全量非 UI | `tests/` 排除三 UI 文件与 Qt 三路径链 | 502 passed | 0 | `docs/stage2d-impl_D6-B_fix_base_result.txt` |
| Qt 三路径单独进程 | `test_d5_three_paths_chain.py`（QApplication） | 19 passed（Linux） | 0 | `docs/stage2d-impl_D6-B_fix_qt3paths_result.txt` |

- 本地 Windows 全量非 UI：494 passed / 1 skipped，7 failed 全部位于
  `test_d6_audit_service.py` journal 落盘档（Windows 目录 fd 打开即 EPERM 的已知
  基线现象，非本轮回归；归档 Linux 环境目录 fsync 可用，全量 502 全绿）。
- 三 UI 文件（`test_ui_app.py` / `test_ui_b5.py` /
  `test_ui_preview_consistency.py`）与 Qt 三路径链按挂账项 7 分进程执行，不与非 UI
  混跑；挂账项 7 根因未查明，保留不销账。

## 四、本轮改动文件清单

**源码**
- `src/ncm2/security/entry_point.py`：单对象 `execute`、批次 `execute_in_batch`
  两处资格登记临界区收口（版本核对 → 授权占用 / 许可消费 → STARTED 持久化纳入同一
  `mode_registry.lock` 临界区；dispatch / ticket 留锁外）。

**测试**
- `tests/test_d6_mode_switch.py`：新增 `wired_entry` 夹具与场景 A/B/C 三个确定性
  并发用例。

## 五、保留挂账（不自动销账）

- D5 十项挂账全部保留；跨进程 / 跨机器分布式并发不在本轮进程内方案覆盖（挂账项 4）。
- 挂账项 7：Qt / PySide6 混跑 native 访问违例，根因未查明；UI / 非 UI 分进程执行。
- **D6-C** CONFIRMED 一次性凭证生成 / 签名 / 核验 / 原子占用 / 防重放，未开始。
- **D6-D/E/F** 四态 UI 接线、测试回归与归档，未开始。
- 本轮未连接真实云盘、未写正式库、未触碰缤纷云；未执行正式迁移 / 上传 / 删除 / 覆盖。
