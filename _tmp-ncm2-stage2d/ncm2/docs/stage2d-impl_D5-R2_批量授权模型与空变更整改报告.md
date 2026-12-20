# NCM 2.0 · D5-R2 批量一次性授权模型与空变更语义整改报告（待独立复核，未宣布通过）

> 状态：P0 批量多对象一次性授权执行模型、B1 空变更授权语义已编码并通过定向 / 相关 /
> 全量回归；**本报告不构成 D5 验收通过结论**，最终结论由独立复核裁定。
> 边界：本轮只定向整改 P0 / B1 两项，不重做 D5 已完成的核心授权机制，不重审 D3/D4，
> 不扩成全项目重构、不新增阶段；未连接真实云盘、未写正式库、未触碰缤纷云，未执行
> 任何正式迁移 / 上传 / 删除 / 覆盖。

## 一、整改背景与本轮范围

第二轮独立复核确认三条写路径入口收口已获源码与测试证据，但 D5 暂不通过，遗留两项：

### P0 · 批量多对象一次性授权执行模型冲突

- `GrantService` 仅支持 `LIFECYCLE_ONCE`，`SUPPORTED_MAX_USES=1`；`consume` 首次
  成功后授权进入 `CONSUMED` 终态，`uses_remaining=0`。
- 旧 `LibraryWriter.apply_batch` 循环逐本调 `apply_edit`，每本都进入受保护执行入口，
  在目标锁内 `verify + consume`；第一本 consume 后授权已 `CONSUMED`，第二本及以后
  被 `GrantConsumedError` 拒绝。旧批量正向测试实际只有一本有效写回对象，不能证明
  多对象批量执行成功。

### B1 · 空变更授权语义缺口

- 旧 `apply_edit` 在规范化结果为空（草稿与现状一致，`normalized` 为空）时，在
  签发 / 入口核验之前直接 `return success(changed=False)`，既未 `verify` 也未
  `consume`；缺授权 / 伪造 / 撤销 / 漂移的空变更可无核验通过。

### 本轮明确不放宽的约束（任务书锁定）

- 不放宽一次性授权语义、不增加 `max_uses`、不允许同一授权重复消费；
- 业务层不得自行签发 / 伪造子授权；不得把一次授权拆成未经用户确认的多个授权；
- 不得因第一本失败就允许其他对象绕过整批授权约束；
- 不为通过测试只修改测试数据或跳过第二本书。

## 二、P0 批量授权执行模型（落地设计）

### 2.1 模型概览

「一次授权绑定整批对象集合 → 批次开始前整批核验 → 锁内一次原子占用 → 占用后批次内
逐对象在同一受控执行上下文执行」。授权对象集合、操作类型、范围、目标、参数摘要、
预览摘要在授权记录上整体固化；批次内逐对象不再回库核验 / 重复 consume 持久化授权，
但仍逐对象完成当场凭证要素校验、归属核验与单次分发。

### 2.2 入口新增结构与方法（`security/entry_point.py`）

| 结构 / 方法 | 位置 | 职责 |
| --- | --- | --- |
| 嵌套类 `_BatchContext` | `entry_point.py:134-160` | 持有已核验绑定快照、批次动作、授权对象 `book_id` 集合与入口锚点归属；`ensure_object(book_id)` 核验单对象属于授权整批集合，越界 / 替换 / 扩大抛 `ObjectMismatchError`。上下文由入口内部构造，业务层不可自造 |
| `begin_batch(operation, binding)` | `entry_point.py:162-217` | 整批只读核验（`_authorize_grant`）→ 入口锁内 `_reverify_consume_grant` 整批二次核验 + 原子占用一次 → 构造 `_BatchContext`。任一核验 / 占用失败返回 `(None, denied)`，零写入 |
| `execute_in_batch(batch_ctx, operation, target, payload, ...)` | `entry_point.py:331-414` | 批次上下文锚点归属核验 → 动作一致性核验 → 单对象归属授权集合核验 → 内部签发单对象当场凭证 → 要素校验 → 目标锁内只消费当场凭证、**不回库核验 / 不重复 consume 授权** → 签票分发 |
| `verify_grant_only(operation, binding)` | `entry_point.py:416-426` | 持久化授权只读核验（不占用、不消费），供空变更早退前核验；通过返回 `None`，否则拒绝结果 |
| 错误导入补 `ObjectMismatchError` | `entry_point.py:34` | 归属核验异常类型（`ObjectMismatchError(PermitError)`，被批次执行 `except PermitError` 收口） |

### 2.3 writer 侧编排（`library/writer.py`）

| 方法 | 位置 | 本轮改动 |
| --- | --- | --- |
| `apply_edit(..., binding, batch_ctx=None)` | `writer.py:140-146, 184-221` | 签名新增 `batch_ctx`；执行分支：有 `batch_ctx` 走 `execute_in_batch`，否则走既有 `execute`（单条 / 撤销链） |
| `apply_batch(..., binding=None)` | `writer.py:250-344` | `binding` 非空且 `scope` 非空时先 `begin_batch` 整批占用；占用失败则逐条记 `denied` 条目（reason=`整批授权拒绝: …`），不逐本尝试、零写入；占用成功后逐本传 `batch_ctx` 执行 |

### 2.4 状态转换与批次语义

**整批占用前（`begin_batch` 核验阶段）**

- 核验项：句柄存在、动作可映射且与分发一致、授权记录状态有效（非已消费 / 撤销 / 过期 /
  失配）、对象集合 / 范围 / 目标 / 参数摘要 / 预览摘要一致；任一不符即拒绝，
  **零写入，授权保持 `ISSUED`**（未被占用）。

**整批占用（`begin_batch` 锁内）**

- `GrantService.consume` 条件更新：`status=ISSUED and uses_remaining>0` 的记录置
  `CONSUMED`、`uses_remaining=0`，rowcount≠1 抛 `GrantConsumedError`。并发竞争 /
  已占用由服务层拒绝，整批失败零写入。占用成功授权进入 `CONSUMED` 终态。

**占用成功后（批次内逐对象）**

- 逐对象在同一 `_BatchContext` 执行：对象必须属于授权整批集合（顺序不敏感，反序通过；
  混入未绑定对象拒绝）；逐对象当场凭证要素校验、目标锁串行、单次消费当场凭证后分发。
- **部分成功 / 部分失败**：单对象数据冲突、乐观并发快照过期等只记该对象失败 / denied，
  不影响其余对象尝试；已成功条目落库并留一条成功操作记录，失败条目保持原状、无留痕；
  授权保持 `CONSUMED`，部分失败不回退授权、不放行其余条目绕过约束。

**进程中断 / 重启恢复**

- 占用后、后续对象写回前中断：已落库的部分副作用保留；未写条目保持原状。
- 重启 `recover_after_restart`：`REQUESTED / PENDING_CONFIRM / ISSUED` 转
  `EXPIRED`，`CONSUMED` 与终态保持，不被恢复成可执行；已占用授权二次 `begin_batch`
  整批拒绝，不自动重放已产生的副作用。

**重试 / 重复执行**

- 已 `CONSUMED` 授权重复进入整批占用即拒绝，不产生第二次写入；重复执行不留第二条留痕。

### 2.5 空变更（B1）裁定口径

- **空变更不消费一次性授权**：无资料写入、无操作记录副作用，不构成需占用的一次性
  受保护副作用；核验通过返回 `changed=False`，授权保持 `ISSUED`、`uses_remaining=1`。
- **但早退前必须完成持久化授权只读核验**（`verify_grant_only` → `verify`，不占用）：
  缺授权 / 伪造 / 已撤销 / 已过期 / 摘要漂移一律 fail-closed 拒绝，零副作用。
- 未消费授权按既有重启失效 / 过期机制收口，不永久悬挂（悬挂 `issued` 主动回收仍为
  挂账项 5）。
- 隔离旧链（`binding is None`）维持既有兼容行为；生产形态无绑定快照由入口 fail-closed。

## 三、证据分层

### 3.1 已完成且有源码证据

- `begin_batch` 整批核验 + 锁内一次原子占用；`_BatchContext` 入口私有构造、锚点归属、
  对象集合归属核验；`execute_in_batch` 不再回库核验 / 重复 consume 持久化授权。
- `apply_batch` 整批占用失败时逐条记 denied、不逐本尝试；占用成功后批次内逐本携带
  `batch_ctx`；`apply_edit` 批次 / 单条两条分发路径分离。
- 空变更分支在 `binding` 非空时先 `verify_grant_only` 只读核验，通过才返回
  `changed=False`，不占用授权。
- 生产形态装配授权服务后，业务层不持签发动作、不自行拼装授权句柄；当场凭证由入口
  内部签发（沿用 D5 既有收口，本轮未改动该部分）。

### 3.2 已完成且有测试证据（真实服务 + 生产形态装配，无 Mock 核心授权链路）

- 新增 `tests/test_d5_r2_batch_grant.py`：P0 九例；真实 `GrantService` + 真实仓储 /
  调度器 + 生产形态入口（`isolated_test=False`）+ 真实 writer，`tmp_path` 隔离库与
  隔离目录；断言落到隔离库记录、操作留痕、授权终态等真实副作用。
- 新增 `tests/test_d5_r2_empty_change.py`：B1 六例；同口径真实链路装配。
- 测试矩阵与逐条副作用断言见配套文档
  `stage2d-impl_D5-R2_测试矩阵与副作用核验.md`。

### 3.3 仅有设计说明、尚未独立验证

- 跨进程 / 跨机器分布式调度并发（本轮仍为进程内线程池，不在本批验证范围，挂账项 4）。
- 生产形态下 UI 异步任务落定后的界面刷新时序（本轮断言以隔离库真实副作用为准）。

### 3.4 明确挂账遗留（不因本轮收口或 D6 开始自动关闭）

沿用 D5 十项挂账，本轮状态标注如下：

1. SecurityContext 生产统一上下文提供者接口（归 04 专题）——**保留挂账**。
2. 归档取源字节只读凭证业务层直签——**保留挂账**。
3. 多对象批量授权 `max_uses=1` 限制——**保留挂账**；本轮 P0 在不放宽该限制、不增加
   授权次数的前提下解决批量执行模型，`max_uses` 仍为 1。
4. 跨进程、跨机器分布式调度并发——**保留挂账**。
5. 悬挂 `issued` 授权主动回收——**保留挂账**；空变更未消费授权保持 `ISSUED`，依赖
   既有重启失效 / 过期机制，主动回收仍未实现。
6. `preview_digest` 未按本次重建对象重新计算——**保留挂账**。
7. Qt/PySide6 与非 UI 同进程混跑问题：四份 `EXIT=3` 原始 abort 记录保留不删、不改写
   为偶发环境错误；后续 UI 与非 UI 分进程执行；精确根因证据不足时如实标注未查明
   ——**保留挂账**。
8. 缺 D4→D5 逐行源码 diff：本机源码根非 Git 仓库、无 D4 基线，本批仅提供文件 / 函数 /
   行号 / 改动说明，待取得基线后补齐逐行对照——**保留挂账**。
9. ~~writer 空变更早退未走持久化核验~~——**本轮 B1 已定向处理**，核验通过证据见
   §3.2 与配套测试矩阵；最终口径以独立复核为准。
10. batch-metadata 入口统一性是否仍有其他绕过唯一可信入口的任务创建路径——**保留挂账**，
    以独立复核源码核查为准。

## 四、测试与回归结果（实际执行）

环境：隔离 venv（pytest 9.2.0 / SQLAlchemy 2.1.9 / PySide6 6.12.0），隔离临时库，
不接云端。

| 分组 | 命令口径 | 结果 | 日志 |
| --- | --- | --- | --- |
| R2 定向（P0 九例 + B1 六例） | `pytest tests/test_d5_r2_batch_grant.py tests/test_d5_r2_empty_change.py -q` | 15 passed | `d5_r2_directed.log` |
| R2 相关回归（D4/D5 链 + 并发 + writer 各模块） | `pytest test_grant_service.py test_d4_grant_entry.py test_d5_grant_task_chain.py test_d5_task_chain_concurrency.py test_writer_batch_scope.py test_writer_metadata.py test_writer_batch_task.py test_writer_preview_consistency.py -q` | 153 passed | `d5_r2_related.log` |
| 非 UI 全量 | `pytest tests/ --ignore=<4 个 Qt 文件> -q` | 437 passed, 1 skipped | `d5_r2_full_run_no_ui.log` |
| UI 分进程（三路径 / app / b5 / preview） | 四个 Qt 文件各起独立进程 | 19 + 8 + 5 + 12 = 44 passed | `d5_r2_ui_split_process.log` |

既有归档结果保留（不重跑）：三路径任务链 19 passed、定向 17 passed、真实任务链并发
3 passed、相关回归 364 passed、非 UI 全量 422 passed / 1 skipped。

## 五、修改文件清单与关键行号

详见配套文档 `stage2d-impl_D5-R2_源码改动清单与diff说明.md`。

> 说明：本机源码根非 Git 仓库、无 D4 基线，清单为文件 / 函数 / 行号 / 改动说明，
> **不是逐行前后对照 diff**；逐行差异待取得 D4 基线后补齐（挂账项 8）。

## 六、执行边界与后续顺序

- 本轮只做 P0 / B1 定向整改与必要测试，不扩大为全项目重新审计，不重审 D3/D4。
- 未连接真实云盘、未写正式数据库、未触碰缤纷云；未执行正式迁移 / 上传 / 删除 / 覆盖。
- 材料归档公开仓后再提交独立复核；通过后按既有归档节奏推送 GitHub，再继续原定 D6，
  保持 D1–D7 完整目标，不新增阶段、不跳阶段、不暂停、不缩减。
- 本报告不自行宣布 D5 通过；测试覆盖不等同生产链路已验证；未验证项不得标记为完成。
