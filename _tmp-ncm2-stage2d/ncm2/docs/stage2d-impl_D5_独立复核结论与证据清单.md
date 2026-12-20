# NCM 2.0 · D5 独立复核结论与证据清单

> 复核口径：本轮只围绕 D5 未决问题定向核查，不重新审计 D3/D4；生产源码以本机现码为准逐项 Read 核对。
> 安全边界：未连接真实云盘、未写正式资料库、未触碰缤纷云、未执行任何正式迁移/上传/删除/覆盖；测试在 `tmp_path` 隔离库与隔离目录进行。
> 本清单由复核核查产出，**最终验收结论由独立复核裁定**；不自行宣布 D5 通过，不把测试覆盖等同于生产链路已验证。

## 〇、复核结论（建议定级，待独立复核裁定）

**建议：D5 附条件通过（conditionally pass），附硬性收口条件。**

- 授权核验机制本体（可信链内：授权登记 → 确认入队 → 句柄落库 → 重建绑定 → 首次核验 → 目标锁内二次核验 + 原子占用 → 适配器票据兜底）有源码证据与真实装配测试证据，可信链内并发竞争至多一个副作用。
- 执行层 fail-closed 兜底真实生效：绕过可信入口的写调用在入口首次核验被拒，未产生写副作用（有源码证据）。
- **未达成项**：受保护写的任务创建 / 调用面未全部收口到 `GrantedTaskService`，存在 3 条未接入可信链的写路径（见 §一）。按复核原则"能创建受保护任务本轮必须收口"，该缺口在进入 D6 写侧功能前必须闭环；条件完成并补负向测试前，"唯一可信创建入口"不计验收达成。
- 若复核口径将"入口未统一"视为硬性阻断，则应改判 **不通过**；阻断问题清单见 §一.4 与 §七.4。

---

## 一、问题 1：batch-metadata 绕过可信入口（本轮首要裁定项）

### 1.1 实际创建的任务与副作用

- 任务类型：`batch-metadata`，参数 `params = {ids, op, draft, scope}`（`ui/main_window.py` L154–158）。
- 处理器：`MainWindow._batch_handler`（L160–198），逐条调 `writer.apply_batch(...)`（L189–192），操作类型 `METADATA_WRITE`，属 **D5 保护的元数据写库副作用**。
- 结论：这是受保护写任务，不是只读 / 普通任务。

### 1.2 创建链调用链（源码证据）

```
LibraryPage.batch_requested
  → MainWindow._on_batch (main_window.py L139)
  → BatchEditDialog 确认 → MainWindow._submit_batch (L148)
  → TaskScheduler.submit (scheduler.py L80–110)
      ├─ repo.create(...)            # 直接落 PENDING 任务，不经 GrantedTaskService
      ├─ repo.transition(QUEUED)
      └─ scheduler.enqueue(...)     # 直接入内存队列
```

- **未走** `GrantedTaskService.register_request` / `confirm_and_enqueue`：未登记授权请求、未 `confirm`、`context_json` 无 `grant_id`、无绑定快照。
- 任务可被调度器 `pump_loop` 取出并执行（`scheduler.py` L185–220、L245–249）。

### 1.3 处理器侧缺口

`_batch_handler` 调 `apply_batch` 时**不传 `binding`**（main_window.py L189–192）；经 `apply_batch → apply_edit(binding=None)`（writer.py L288–291、L140–203）进入入口。

### 1.4 执行层兜底（真实生效，但不能替代入口收口）

生产装配链：`app.py` L48 `attach_grant_service` → L49 `attach_protected_entry(db)`（`isolated_test` 默认 `False`）→ `context.py` L79 生产缺授权服务拒绝装配；`entry._grant_service` 非空。

`entry.execute`（entry_point.py）：

- L151 `persisted = grant_service is not None and side_effect and binding is not None`；
- L158–162 写 / 副作用进入 `_authorize_grant`；
- L250–253 `binding is None` → 拒绝"缺少持久化授权绑定：受保护副作用须持授权记录"。

因此 `batch-metadata` 链路在生产形态下**写副作用被入口拒绝**，不会落库；但这只是执行层兜底，**不构成"唯一可信入口已实现"的证据**。

### 1.5 同类绕过写路径（本轮复核新补出，原改动清单漏列）

| 调用点 | 位置 | 受保护操作 | 未传 binding | 执行层兜底 |
| --- | --- | --- | --- | --- |
| 批量整理任务 `batch-metadata` | main_window.py L154 提交 / L189 执行 | METADATA_WRITE（批量） | 是 | `_authorize_grant` L250 拒绝 |
| 单条编辑保存 `EditBookDialog._on_save` | dialogs.py L211–214 `apply_edit(...)` | METADATA_WRITE（单条） | 是（无 `task_id`、无 `binding`） | 同上 |
| 记录撤销 `RecordsPage._on_undo` | records_page.py L143 `undo(rec.op_id)` | METADATA_WRITE（撤销） | 是（无 `task_id`、无 `binding`） | 同上 |

- 生产形态下这三条路径当前都拿不到 binding，执行层一律拒绝；即它们是**未接入可信授权链的死路径**，当前不产生越权写入，但调用 / 创建面未收口。
- 对照样板：`archive-books` 经 `build_archive_handler` → `grant_tasks.resolve_binding` 重建 binding 并传入 `svc.archive(binding=binding)`（archive_service.py L593–615），是已接入可信链的正确形态。

### 1.6 裁定

- **事实**：`batch-metadata` 能够创建受保护（METADATA_WRITE）任务并进入调度队列，创建链绕过唯一可信入口；另有两条 UI 直调写路径同类缺口。
- **收口要求**（条件）：三条路径均须接入 `GrantedTaskService`——授权登记 → 确认入队 → 句柄落 `context_json` → handler 经 `resolve_binding` 重建绑定并把 `binding`（及 `task_id`）传入 `apply_edit / apply_batch / undo`；补齐对应负向测试（缺句柄 / 跨任务 / 已消费 / 漂移拒绝）。
- **不接受**：仅凭"执行层最终拒绝"宣布入口统一已达成。

---

## 二、核心授权链 9 项源码核查（现码行号）

| # | 核查项 | 结论 | 源码位置（本轮 Read 现码） |
| --- | --- | --- | --- |
| 1 | `GrantedTaskService` 是否为受保护任务唯一可信创建入口 | **部分达成**：可信编排存在，但 §一 三条写路径未收口 | `tasks/grant_task_service.py` L54–108、L110–128；绕过点见 §一.5 |
| 2 | `confirm_and_enqueue` 授权确认 / 持久化 / 入队 / 失败恢复 | 分步落库；无跨表单一大事务（见 §二.1） | grant_task_service.py L110–128；repository.py create L102–143、transition L147–192 |
| 3 | `grant_id` 只能从可信持久化上下文读取 | **达成**：仅从 `context_json.grant_id` 读，服务签名不暴露句柄参数；已有句柄禁止覆盖 | grant_task_service.py L151–154；repository.py attach_grant_ref L196–216；不可自拼装测试 test_d5_grant_task_chain.py L529–537 |
| 4 | `resolve_binding` 按实际任务 / 对象 / 授权记录重建 | **达成**（含一处挂账）：回库 `get` → 状态 `issued` → `task_id` 一致核验；对象由 `object_provider` 重建；空对象拒绝 | grant_task_service.py L156–170；grant_service.py `_check_bindings` L633–666、`_objects_equal` L760–764 |
| 5 | param_digest / 对象集合 / 授权字段按实际执行内容重核验 | **部分达成**：`param_digest` 按当前 `params` 重算；对象五元组比对；`preview_digest` 取记录派生值，未按本次重建对象重算（挂账⑦） | grant_task_service.py L172–179；grant_service.py L659–666、L705–717 |
| 6 | 首次核验 → 目标锁内二次核验 → 原子占用保护链 | **达成**：首次 `_authorize_grant`；目标锁内 `_reverify_consume_grant` 二次 `verify` + 条件更新 `consume`，`rowcount != 1` 抛 `GrantConsumedError` 回滚 | entry_point.py L158–162、L217–223、L245–307；grant_service.py consume L424–482 |
| 7 | writer `apply_edit / undo / apply_batch` 与 archive 写入全部接 binding | **签名已接，生产调用点未全传**：四个方法签名均含 `binding` 并透传 `execute`；可信链 handler 真实传入；§一.5 三条 UI 路径未传 | writer.py L140–203、L231–301、L309–358；archive_service.py L201–311、L593–615 |
| 8 | 生产路径不存在旧内存直签绕过 | **达成**：`_compatible_permit` 仅 `isolated_test=True` 分支 `issue_permit`；生产 `isolated_test=False` 返回 `None`，交入口 fail-closed；`issue_permit` 标注隔离测试专用 | writer.py L205–227；archive_service.py L92–115；entry_point.py L100–107、L159–169；context.py L53–89 |
| 9 | 重复入队 / 重试 / 恢复 / 撤销 / 过期 / 并发 fail-closed | **进程内达成**：指纹去重；consume 条件更新；终态 / 撤销 / 过期 / 跨任务 / 漂移拒绝；重启未消费授权失效；失败任务不自动重放。跨进程 / 分布式挂账⑤ | scheduler.py L92–110；grant_service.py verify L392–422、recover L496–519；recovery.py L34–92 |

### 二.1 事务边界与失败恢复（核对一结论，源码依据）

- **confirm 成功、任务持久化失败**：`confirm` 在授权事务内提交 `ISSUED`；其后 `repo.get / attach_grant_ref / transition` 任一抛错，授权已落 `ISSUED`、任务停在 `PENDING` 未绑句柄。**无补偿式回滚授权**；重启经 `recover_after_restart` 将未消费 `ISSUED` 转 `EXPIRED`，任务不自动重放。分步事务边界，非单一大事务。
- **持久化成功、入队失败**：`transition QUEUED` 已提交；`enqueue` 仅内存队列，失败不落库；任务留仓储 `QUEUED`，重启 `restore_pending` 回填入队（scheduler.py L138–151）。
- **入队成功、返回前崩溃**：重启 `reconcile_on_start` 将 `RUNNING / CANCEL_REQUESTED` 转 `INTERRUPTED` 待核验，不自动重放；`ISSUED` 授权重启失效，二次执行被拒（recovery.py L45–59；grant_service.py L496–519）。
- **幂等**：调度器按"类型 + 参数指纹"在未完成范围内去重；授权一次性占用由条件更新 + `rowcount` 判定；句柄绑定防覆盖。
- **其他绕过入口**：全仓检索 `.submit / repo.create / apply_batch / apply_edit / undo / issue_permit`，除 §一.5 三条写路径与归档只读直签（挂账②）外，未发现其他可直接创建受保护任务或直签生产路径；`reader.py` 全为只读查询，`seed.py` 为隔离样例播种。

### 二.2 适配器层兜底（补充证据）

`MetadataGateway`：未装配抛 `AdapterNotAssembledError`；`_require_ticket` 校验票据签名 / 操作类型 / 目标一致 / 一次性消费（metadata_gateway.py L81–82、L150–151、L214–231）。外部直实例化适配器处于未装配态，受保护写一律拒绝。

---

## 三、三条真实任务链并发测试核查（核对三）

测试文件：`tests/test_d5_task_chain_concurrency.py`（C1–C3）；`tests/test_d5_grant_task_chain.py`（14 条定向）。

### 3.1 装配真实性

`chain` fixture（concurrency L87–129；chain L98–151）使用真实 `Database(tmp_path)`、真实 `GrantService(db)`、真实 `ProtectedOperationEntry(grant_service=..., isolated_test=False 默认)`、真实 `TaskRepository / ArchiveService / LibraryWriter / TaskScheduler(max_concurrent=2) / GrantedTaskService / build_archive_handler`。**未使用 `unittest.mock` 或桩件冒充授权链路**；隔离库与隔离目录，不接云端。

### 3.2 三条并发用例断言

| 用例 | 场景 | 实际副作用断言 | 授权终态断言 |
| --- | --- | --- | --- |
| C1 `test_concurrent_same_grant_two_tasks_atomic_consume` L145–196 | 同一授权双任务 Barrier 对齐竞争；任务 B 跨任务复用句柄（负向攻击构造） | 归档副本恰好 1 份、落盘存在；B 任务 `FAILED`；条目只对应一个任务 | `consumed`、`uses_remaining == 0` |
| C2 `test_duplicate_enqueue_and_reexecute_no_second_side_effect` L208–254 | 终态任务重复入队；重复直接调 handler | 副本仍 1 份；重复调用抛异常、无第二次写入 | 授权 `consumed` |
| C3 `test_concurrent_independent_grants_no_cross_talk` L261–302 | 两独立授权并发写不同对象 | 各自 1 份条目、落盘存在，无串扰 | 两条授权各自 `consumed` |

### 3.3 定向链 fail-closed 负向（14 条内）

缺句柄 / 伪造句柄 / 已消费 / 已撤销 / 过期 / 跨任务 / 对象集合漂移 / 参数摘要漂移 / 句柄冲突禁止替换 / 不可自拼装签名 / 重启不重放 / 任务中心不导入适配器——均断言 `error_code` 与"无副本落盘 / 库内未改写"；正向两条断言副本 `verified`、隔离库标题真实写回、操作记录 `task_id` 绑定。

### 3.4 本轮复跑

`pytest tests/test_d5_grant_task_chain.py tests/test_d5_task_chain_concurrency.py -q` → **17 passed in 3.92s，EXIT=0**，与归档日志（定向 17 / 并发 3）一致。

---

## 四、Qt/PySide6 全量崩溃处理状态（核对四）

- 留存：4 次 `EXIT=3 Aborted` 原始堆栈（`d5_crash_run1~4.log`），首次失败记录未删除。
- 复现矩阵：含 UI 全量 4 次均 abort；排除三个 UI 模块 422 passed / 1 skipped；UI 单独 25 passed；D4+D5 两文件全绿。
- 当前定性：**Qt(PySide6) 与非 UI 同进程混跑的线程 / 运行时隔离嫌疑**；非 UI 全量全绿，未发现授权核验 / 占用 / 绑定逻辑本身缺陷。
- **未决**：C 层 abort 精确触发点（哪一处 Qt 线程 / 连接句柄被跨线程使用）根因证据不足，**不写成已查明**；后续按 UI / 非 UI 分进程执行 pytest；精确定位归 Qt 线程隔离专题。
- 该问题作为独立技术债务保留（挂账⑧），原则上不单独阻断 D5 授权链路验收。

> 措辞收紧建议：归档分析 L5"非 D5 授权链路生产代码缺陷"应表述为"现有证据未指向授权链路逻辑缺陷"，C 层精确根因未定。

---

## 五、缺少逐行生产 diff 的分层声明

- 本机 `源码根目录` 非 git 仓库、无 D4 基线，**本轮未取得逐行前后对照**；现有交付为"文件 → 函数 / 行号 → 改动要点"清单（`stage2d-impl_D5_源码改动清单与diff说明.md`）。
- 分层：
  - **已有实际源码证据**：§二表内标注"达成"的核验 / 占用 / 兜底 / 防覆盖项，本轮已 Read 现码定位。
  - **仅有函数 / 行号与改动摘要**：改动清单所列新增 / 修改文件的具体改动行，未经逐行前后比对。
  - **尚未取得逐行对照**：D4→D5 全部源码变更；待取得 D4 基线与 D5 实际源码后，以 `git diff <D4 基线>` 补齐。
- 不能把改动清单称为完整逐行 diff；缺 diff 不推翻已有测试证据，但未核实的源码变化不得视为已独立验证。

---

## 六、证据分层汇总

### A. 已有源码证据（本轮 Read 现码核对）

- 可信入口编排、句柄仅从上下文读取、句柄防覆盖、不可自拼装签名；
- 回库 issued / 同任务 / 对象五元组 / param_digest 核验；首次核验 → 锁内二次核验 + 条件更新原子占用；
- 生产形态旧直签不进入；适配器装配锚点 + 票据一次性兜底；
- 绕过路径在入口首次核验被拒（执行层兜底真实生效）；
- 重启状态归位、未消费授权失效、失败任务不自动重放。

### B. 已有测试证据

- D5 定向 17 passed（含并发 3）；本轮复跑 17 passed；
- 归档相关回归 364 passed；非 UI 全量 422 passed / 1 skipped（1 skipped 为既有 symlink 权限项 WinError 1314）；
- 并发用例断言真实落盘副本数、库内行、授权终态与操作记录绑定，非仅返回状态 / 调用次数。

### C. 仅设计说明、尚未独立验证

- 跨进程 / 跨机器分布式调度与并发（现为进程内线程池 + RLock + SQLite 写锁）；
- 同进程内悬挂 `issued` 授权主动回收（现靠重启失效兜底）；
- `preview_digest` 未按本次重建对象重新派生（一致性由对象五元组比对承担）；
- confirm 与任务持久化的跨表单事务原子性（现分步落库，靠重启失效 + 待核验兜底）。

### D. 挂账遗留（不因 D5 通过或 D6 开始自动关闭）

1. SecurityContext 生产统一上下文提供者接口（现固定 `local / rw` 内存快照，归 04 专题；隔离快照不得作为生产权限依据）。
2. 归档取源字节只读凭证业务层直签（archive_service.py L286）；待确认只读性质及无隐藏副作用。
3. 多对象批量授权受 `max_uses=1` 限制；后续专题处理，不得扩大授权次数绕过一次性授权语义。
4. **任务创建 / 调用面入口统一性缺口（§一.5 三条路径）**：本轮附条件通过的硬性收口项。
5. 跨进程 / 跨机器分布式调度并发。
6. 悬挂 `issued` 授权主动回收。
7. `preview_digest` 未按本次重建对象重新计算。
8. Qt/PySide6 与非 UI 同进程混跑 abort（独立技术债务；分进程执行；根因未定）。

---

## 七、最终交付物索引

| 材料 | 位置 / 说明 |
| --- | --- |
| batch-metadata 完整调用链与裁定 | 本清单 §一 |
| D5 核心授权链关键源码 | 本清单 §二（行号）；源码 `src/ncm2/` |
| 三条并发测试具体代码 | `tests/test_d5_task_chain_concurrency.py` L145–303 |
| 定向链测试代码 | `tests/test_d5_grant_task_chain.py` L158–569 |
| 测试日志 | `d5_directed.log` / `d5_concurrency.log` / `d5_related.log` / `d5_full_run.log` / `d5_full_run_no_ui.log` |
| 原始崩溃记录 | `d5_crash_run1~4.log` |
| D4→D5 变更对照 | 缺逐行 diff，见 §五；待基线补齐 |
| 最终遗留事项清单 | 本清单 §六.D |

## 八、边界声明

- 本轮未连接真实云盘、未写正式资料库、未触碰缤纷云；未执行正式资料迁移 / 上传 / 删除 / 覆盖。
- 本轮复跑：D5 两文件 17 passed；非 UI 全量（排除三个 UI 模块）422 passed / 1 skipped，与既有归档日志一致，源码未漂移。相关 364 passed 数字引用既有归档日志。
- D5 是否通过以独立复核裁定为准；归档公开不代表验收通过。
