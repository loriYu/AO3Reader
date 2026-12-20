# NCM 2.0 · D5 独立复核补证报告（待复核裁定）

> 状态：D5 核心链路已完成本机编码与补证，**待独立复核裁定**；本报告不自行宣布验收通过，不把测试覆盖等同于生产链路已验证。
> 边界：不重审 D3/D4；不接真实云盘、不写正式库、不碰缤纷云；不执行正式迁移/上传/删除/覆盖。
> 范围：围绕复核四项关键问题定向补证，附源码行号、测试证据、崩溃留存分析与挂账清单。

## 〇、结论分层（先读）

| 分层 | 事项 | 证据 |
| --- | --- | --- |
| **A 已完成·有源码证据** | 唯一可信提交入口；句柄落 context_json；handler 重建绑定；双层核验占用；写路径 binding 收口；confirm/attach/transition/enqueue 顺序与失败中止；句柄冲突不可替换；不可自拼装签名约束 | 见 §一/§二 行号 |
| **B 已完成·有测试证据** | 17 条 D5 链路用例真实装配通过（14 既有 + 3 新增并发）；同一 grant 双任务竞争至多一个副作用；重复执行不二次；独立授权互不干扰；fail-closed 负向 12 类 | 见 §三 与日志 |
| **C 仅设计说明·尚未验证** | 跨进程/跨机器分布式调度与并发（当前进程内线程池 + RLock + SQLite 写锁）；同进程内悬挂 issued 授权的主动回收（现靠重启失效兜底）；preview_digest 未按本次重建对象重新派生（一致性由对象五元组比对承担） | 见 §二/§四 |
| **D 挂账遗留** | 五项，见 §五，不因 D6 开始自动关闭 | §五 |

---

## 一、核对一：confirm / enqueue 事务边界、孤立任务、幂等与绕过入口

调用链：`GrantedTaskService.register_request`（L54–108）→ `confirm_and_enqueue`（L110–128）；仓储 `repository.py`；调度 `scheduler.py`；恢复 `recovery.py`；授权 `grant_service.py`。

### 1.1 confirm 成功后任务持久化失败，已签发授权如何处置

**代码事实**：`confirm_and_enqueue` 顺序为 `confirm`（L120）→ `repo.get`（L121）→ `attach_grant_ref`（L122）→ `transition QUEUED`（L123）→ `scheduler.enqueue`（L127）。

- 若 `attach_grant_ref` 抛 `GrantRefConflictError` / 仓储异常：授权记录已由 `confirm` 转为 `issued`，但任务仍 PENDING、`context_json` 无 `grant_id`。
- **缺口（C 层）**：当前失败路径**未**在事务内主动 `revoke/reject` 这条 issued 授权；代码注释（L115）明确"已落库授权记录按自身状态机留痕，不被本服务静默改写为终态"。
- **兜底**：进程重启 `recover_after_restart()`（`grant_service.py` L496–519）把未消费的 `requested/pending_confirm/issued` 一律转 `EXPIRED`；任务侧 `reconcile_on_start` 把 PENDING 归位 QUEUED，handler 重建绑定时因缺句柄拒绝执行（fail-closed，不放行）。
- **证据**：源码 `grant_task_service.py` L110–128；`grant_service.py` L496–519；`recovery.py` L34–64。现有测试未直接覆盖"attach 失败后 issued 悬挂"分支，属 C 层待补。

### 1.2 持久化成功、入队失败，孤立任务如何恢复

- 任务 `QUEUED` 已落库、`scheduler.enqueue` 抛异常：任务留在仓储 QUEUED，未进内存队列。
- 恢复链路：`reconcile_on_start`（`recovery.py` L45–50）把 PENDING/QUEUED 归位；`restore_pending`（`scheduler.py` L138–151）只把仓储 QUEUED 重新装入内存队列；INTERRUPTED/FAILED/RECOVERING 不自动入队。
- **证据**：`scheduler.py` L138–151、L147–150；`recovery.py` L45–50。

### 1.3 入队成功、返回前崩溃，是否重复建任务 / 重复入队

- 任务记录已落库（`repo.create` 在 `register_request` L81–89），崩溃重启后不会再创建第二条任务记录；`enqueue` 内存去重（`scheduler.py` L118–123：已在 `_queued`/`_running` 则跳过）。
- 重启恢复只扫仓储 QUEUED 回填队列，不重复建任务；FAILED/INTERRUPTED 待核验态不自动重放。

### 1.4 重试 / 重复提交 / 重启幂等

| 场景 | 行为 | 证据 |
| --- | --- | --- |
| 重复 `confirm` | `_assert_transition` 对同态刷新不抛错（issued→issued） | `grant_service.py` L599–607 |
| 二次绑定句柄 | 已存在 `grant_id` 抛 `GrantRefConflictError`，禁止覆盖替换 | `repository.py` L210–213 |
| 重复入队 | 内存 `_queued/_running` 集合去重，重复入队跳过 | `scheduler.py` L118–123 |
| 重启重试 | FAILED/INTERRUPTED 保持待核验，不自动重放；须显式 `requeue_for_review` | `recovery.py` L73–92 |
| 重复提交同一意图 | 调度器按类型+参数指纹在未完成任务范围去重复用 | `scheduler.py` L92–96 |

### 1.5 是否存在绕过 GrantedTaskService 直接建受保护任务 / 入队的生产入口

**已定位一处遗留路径（D 层挂账）**：

- `main_window.py` L102 注册 `batch-metadata` handler；`_submit_batch` L154 经 `scheduler.submit` 直接建任务并入队，**未经过** `GrantedTaskService`（无 register/confirm/grant_id 落库）；`_batch_handler` L189 调 `writer.apply_batch(...)` 不传 `binding`。
- **执行层兜底**：生产形态（`grant_service` 已装配）下，`apply_edit` → `_compatible_permit`（`writer.py` L205–227）binding 为空且非隔离测试返回 `None`；入口 `execute` L159 `grant_service` 非空即 `_authorize_grant`，binding 为空拒绝（`entry_point.py` L250–253），不产生写入副作用。
- 即：**任务创建层绕过未收口，写副作用被入口 fail-closed 阻断**。该路径应后续专题改走 `GrantedTaskService` 可信链（见 §五.4）。

**其他生产入口排查**：`src` 内直接 `repo.create` 仅两处——`grant_task_service.py` L81（可信入口）与 `scheduler.py` L98（`submit` 内部）；未发现业务层直接 `repo.create` 建受保护任务的第三处。

### 1.6 事务边界判定

- 写入步骤跨多个独立会话（attach / transition / enqueue 各开 session），**非单一数据库事务**；步骤间失败不回滚前序已落库状态，靠状态机 + 重启恢复 + fail-closed 兜底。
- 已确认：任一环节中止时任务不进入可执行队列、不产生副作用；悬挂/孤立状态有恢复路径或 fail-closed 拒绝。
- 未在本轮扩大为分布式事务改造（跨进程调度归后续专题，见 §五）。

---

## 二、核对二：resolve_binding 可信来源与摘要一致性

`resolve_binding`（`grant_task_service.py` L132–180）；核验 `grant_service.py` L633–666。

| # | 复核问题 | 代码事实 | 证据/结论 |
| --- | --- | --- | --- |
| 1 | grant_id 是否只能来自持久化任务上下文，业务不能指定/替换 | 句柄仅从 `repo.context(task)` 取 `context_json.grant_id`，缺失拒绝（L151–154）；`resolve_binding` 签名不接收 grant_id 入参 | A 源码证据；`test_business_cannot_self_assemble_binding` 固化签名约束 |
| 2 | handler 是否按真实任务记录重建对象集合 | `object_provider(task)` 按当前任务数据解析（L168）；对象集合空拒绝（L169–170） | A 源码证据 |
| 3 | 对象与授权范围是否严格一致 | `_check_bindings` 加载记录内对象明细，`_objects_equal` 五元组（book_id/file_id/hash/size/version）严格相等，不符 MISMATCH | `grant_service.py` L664–666、L761–764 |
| 4 | param_digest 是否按本次实际参数重算 | `params=repo.params(task)` 后 `GrantService._param_digest(params)` 同口径重算（L172–173） | A 源码证据 |
| 5 | preview_digest 是否约束本次预览快照，而非复制记录值 | **现状（C 层）**：L179 `preview_digest=record.preview_digest` 取记录派生快照值；未按本次重建对象重新派生。对象/版本漂移由对象五元组比对承担；preview_digest 仅与记录值恒等比对 | 见 §四.C |
| 6 | 参数/对象/预览漂移后旧授权能否用 | 参数摘要不符 L659–660；对象不符 L664–666；task_id 不符 L653–654；均 MISMATCH 拒绝 | A 源码证据 |

### 2.1 字段流转

`任务记录 params_json`（重算 param_digest）→ `object_provider` 重建对象 → `AuthorizationBinding.from_record`（`grant_binding.py` L62–87：action/scope/target/grant_id 取记录值，对象与摘要由调用方传入）→ 入口 `verify` 逐项严格相等 → 锁内 `verify` 二次核验 + 条件更新原子占用。

### 2.2 不可自拼装约束

`resolve_binding` 签名形参仅 `task, object_provider`；静态约束测试 `test_business_cannot_self_assemble_binding`（签名禁含 grant_id/objects/param_digest/preview_digest/action/scope）；`tasks` 包不导入适配器/装配凭证（`test_task_center_does_not_depend_on_adapters`）。

---

## 三、核对三：新增真实任务链端到端并发测试（无 Mock 授权链路）

新增文件 `tests/test_d5_task_chain_concurrency.py`（302 行，3 条）。装配口径：真实 `GrantService` + 真实仓储/调度器 + 生产形态入口（`isolated_test=False`），tmp_path 隔离库，不接云端。

| 用例 | 覆盖点 | 实际副作用断言 |
| --- | --- | --- |
| `test_concurrent_same_grant_two_tasks_atomic_consume` | 同一授权两任务并发进 handler；竞争原子消费；至多一个成功落副作用 | 记录 CONSUMED、`uses_remaining=0`；归档副本恰好 1 份且文件存在；另一任务 FAILED；无第二份副本 |
| `test_duplicate_enqueue_and_reexecute_no_second_side_effect` | 重复入队 / 重复执行不二次写 | 终态不被重启动；归档副本仍 1 份；授权 CONSUMED；重跑 handler 被拒；条目数不增 |
| `test_concurrent_independent_grants_no_cross_talk` | 两独立授权并发写不同对象，互不交叉 | BID1/BID2 各 1 份落盘；两条授权各自 CONSUMED，无串扰 |

**并发竞争机制**：服务层条件更新 `status=ISSUED AND uses_remaining>0` 原子占用（`grant_service.py` L459–479，rowcount≠1 抛 `GrantConsumedError`）；入口目标锁串行同目标（`entry_point.py` L217、L337–343）；SQLite 写锁串行化。

**既有层覆盖（不重复造用例）**：服务层二次消费拒绝/并发至多一次成功——`test_grant_service.py`；入口层并发副作用至多一次成功——`test_d4_grant_entry.py`。中断/进程恢复不重放：`test_recovery.py`、`test_failed_task_not_replayed_after_restart`。

---

## 四、核对四：进程崩溃分析（摘要）

详见 `stage2d-impl_D5_全量进程崩溃分析.md`。要点：

- 四次全量复现 EXIT=3 Aborted，堆栈一致（worker 写进度 + 主线程轮询读并发会话）；
- 排除三个 UI 模块后全量两次 **422 passed / 1 skipped** 全绿；UI 单独 25 passed 全绿；
- 判定：Qt(PySide6) 与非 UI 同进程混跑隔离问题，**非 D5 授权链路生产代码缺陷**；C 层精确触发点待 Qt 线程隔离专题定位；
- 四份 abort 堆栈原样保留，未以复跑通过删除。

---

## 五、挂账遗留（D 层，不得自动关闭）

1. **SecurityContext 生产上下文提供者**：当前隔离内存 `local/rw` 快照；生产统一上下文提供者接口（模式/授权来源、撤销与范围变更事件）归 04 专题接入验证；隔离快照不得作为生产权限依据。
2. **归档源字节只读凭证直签**：`archive_service.py` L286 取源字节仍经业务层 `issue_permit` 直签 `READ_ONLY_QUERY`；只读、不占写授权记录；是否纳入统一持久化/只读授权链收口留专题。
3. **多对象批量一次性占用**：`max_uses=1`，批量多对象逐条占用受限；放开按对象/批次占用归后续专题，不得靠扩大授权次数绕过一次性语义。
4. **batch-metadata 任务未接可信链（本轮新发现）**：任务创建层走 `scheduler.submit` 绕过 `GrantedTaskService`；执行层虽被入口 fail-closed 阻断，但任务创建链应后续专题收口到可信入口，补齐该路径授权绑定与核验。
5. **Qt/非 UI 同进程混跑 abort 隔离**：测试环境线程隔离问题；临时按非 UI/UI 分进程跑；精确根因与线程隔离方案待专题。

> 另：跨进程/跨机器分布式调度与并发（当前进程内线程池、RLock、SQLite 写锁）归后续调度专题，不在 D5 范围。

## 六、交付材料清单（`源码根目录/dev/`）

### 6.1 报告与分析

| 文件 | 内容 |
| --- | --- |
| `stage2d-impl_D5_任务链持久化授权闭环报告.md` | D5 主闭环报告（链路/行号/清单/矩阵） |
| `stage2d-impl_D5_独立复核补证报告.md` | 本报告 |
| `stage2d-impl_D5_全量进程崩溃分析.md` | 崩溃留存与根因分析 |

### 6.2 测试日志

| 日志 | 结果 | 范围 |
| --- | --- | --- |
| `d5_directed.log` | 17 passed | D5 链路 14 + 并发 3 |
| `d5_concurrency.log` | 3 passed | 新增并发独立日志 |
| `d5_related.log` | 364 passed | 授权/入口/归档/任务/调度/写作/恢复相关 23 文件 |
| `d5_full_run.log` | 422 passed / 1 skipped | 非 UI 全量 |
| `d5_crash_run1~4.log` | EXIT=3 Aborted | 四份全量崩溃堆栈 |
| `d5_full_run_no_ui.log` | 422 passed / 1 skipped | 排除 UI 全量复跑 |

### 6.2.1 辅助脚本与排查材料（非 D5 生产源码）

| 文件 | 性质 |
| --- | --- |
| `repro_concurrent_db.py` | D5 链路最小并发复现脚本（20 次循环对照证据），非生产代码 |
| `shot_a.png` / `shot_b.png` | 缤纷云监控截图副本（1.0 支线背景），与 D5 复核无关 |
| `d5_full_run_rerun{1,2,3,4}.log` | 与 `d5_crash_run{1,2,3,4}.log` 同源的四份 abort 堆栈副本 |

### 6.3 测试命令与实际结果（本机 `<venv>/Scripts/python.exe`）

| 批次 | 命令要点 | 结果 |
| --- | --- | --- |
| 定向 | `pytest tests/test_d5_grant_task_chain.py tests/test_d5_task_chain_concurrency.py -q` | 17 passed |
| 并发独立 | `pytest tests/test_d5_task_chain_concurrency.py -q` | 3 passed |
| 相关 | 23 个授权/任务/归档/写作/恢复相关文件 | 364 passed |
| 非 UI 全量 | `pytest tests/ -q --ignore=test_ui_app.py --ignore=test_ui_b5.py --ignore=test_ui_preview_consistency.py` | 422 passed / 1 skipped |

- 1 skipped 为既有 symlink 权限项（WinError 1314），非本轮新增。

### 6.4 修改文件清单（本机 `源码根目录`，非 git 仓库）

| 文件 | 类型 | 关键内容 |
| --- | --- | --- |
| `src/ncm2/tasks/grant_task_service.py` | 新建 | 可信提交入口 + 绑定重建器 |
| `src/ncm2/security/grant_binding.py` | 修改 | `from_record` 工厂 + `subject` |
| `src/ncm2/security/entry_point.py` | 修改 | persisted 分支 / 内部签发 / 双层核验占用 |
| `src/ncm2/tasks/errors.py` | 修改 | `GrantRefConflictError` |
| `src/ncm2/tasks/repository.py` | 修改 | `attach_grant_ref` + `params/context` 辅助 |
| `src/ncm2/tasks/__init__.py` | 修改 | 导出可信入口/异常 |
| `src/ncm2/library/writer.py` | 修改 | 写路径接 binding + `_compatible_permit` |
| `src/ncm2/library/archive_service.py` | 修改 | 归档写路径接 binding + handler 接线 |
| `src/ncm2/ui/app.py` | 修改 | 生产装配链 |
| `tests/test_d5_grant_task_chain.py` | 新建 | 14 条链路集成/负向用例 |
| `tests/test_d5_task_chain_concurrency.py` | 新建 | 3 条真实任务链并发用例 |

> 本机非 git 仓库，逐行 `git diff` 待归档到版本库后生成；本清单以文件 + 关键函数行号 + 改动要点交付。

## 七、边界声明

- 本轮仅隔离临时库/临时目录测试；未写入正式资料库（只读），未上传/重传/覆盖/移动/删除云端对象，未触碰缤纷云。
- 1.0 小蓝后台分批上传自然运行中，本轮未干预；缤纷云解封前继续冻结。
- 本轮按指示先将源码/测试/证据材料归档推送公开仓；归档推送不代表验收通过，D5 仍待独立复核裁定，不自行宣布通过。
