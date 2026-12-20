# NCM 2.0 · D5 任务链持久化授权闭环报告

> **【复核补证更新】** 本报告为 D5 初版闭环报告；独立复核补证的最新结论以
> `stage2d-impl_D5_独立复核补证报告.md` 与 `stage2d-impl_D5_全量进程崩溃分析.md` 为准。
> 下方 §五 崩溃判定、§七.4 并发挂账、回归计数已被补证报告更新：并发用例已补 3 条（定向 17 passed）；
> 全量崩溃已复现 4 次并定位为 Qt/非 UI 同进程混跑隔离问题，非 D5 授权链路缺陷；非 UI 全量 422 passed / 1 skipped。
> 本报告原有源码行号与链路描述仍有效，过时表述不删除，仅在此标注更新口径。

> 阶段：D1–D7 之 D5（紧接 D4 已验收 `4708415`）。本轮不重审 D3、不扩大无关范围；隔离临时库，不接真实云盘、不写正式库、不触碰正式资料与缤纷云。
> 回归基线（初版口径）：D4 验收 430 passed / 1 skipped；D5 初版定向 14、相关 340、含 UI 全量 444 passed / 1 skipped。补证后口径见更新指引。

## 一、D5 目标对照

| D5 任务书要求 | 本轮处置 | 状态 |
| --- | --- | --- |
| 唯一可信提交入口在授权 confirm 成功后构造 AuthorizationBinding | `GrantedTaskService.confirm_and_enqueue`：先 `confirm`，再回写句柄、转队列；binding 由 `resolve_binding` 凭记录重建 | 闭环 |
| grant_id 写入任务 context_json | `TaskRepository.attach_grant_ref` 事务内合并 `context_json`；已存在句柄拒绝覆盖 | 闭环 |
| handler 从当前任务上下文读授权引用，结合实际任务对象重建 binding | `resolve_binding(task, object_provider=...)` 为唯一重建入口；对象集合按当前任务数据解析 | 闭环 |
| 执行时与 GrantRecord 的 Action/scope/target/对象集合/param_digest/preview_digest 逐项核验 | 入口 `_authorize_grant` 首次核验 + 锁内 `_reverify_consume_grant` 二次核验后原子占用；`GrantService.verify` 逐项严格相等 | 闭环 |
| writer.apply_edit/undo、archive 归档写入改为持久化授权记录链 | 写路径全部接 `binding`；当场凭证由入口内部签发；旧直签仅隔离测试形态兼容 | 闭环 |
| 删除业务层旧 issue_permit 直签生产路径，不留生产兼容放行 | 生产形态无 binding 即入口 fail-closed；`issue_permit` 标注隔离测试专用；残留只读直签见遗留 §七.2 | 写路径闭环，只读遗留挂追踪 |
| 恢复/重试/重复执行/过期/撤销/并发/异常中断均 fail-closed | 链路负向用例 + 服务层/入口层既有覆盖，见 §四矩阵 | 闭环（并发兜底见 §七.4） |
| 业务调用方不能自行拼装/替换 grant_id、对象集合、参数摘要、授权上下文 | 句柄只由可信入口写；`attach_grant_ref` 冲突拒绝；`resolve_binding` 签名不接收 grant_id/objects/digest；静态约束 tasks 包不依赖适配器 | 闭环 |
| 完整任务链真实装配测试，Mock 不替代真机链路 | `chain` fixture 用真实 GrantService / 仓储 / 调度器 / 生产形态入口装配；归档与元数据写两条正向链路跑通 | 闭环 |
| SecurityContext 固定 local/rw 快照列为生产上下文提供者待办 | 已在报告与源码注释挂追踪；隔离快照不得当作生产权限依据 | 待办挂账 |

## 二、授权链路闭环（源码行号）

### 2.1 唯一可信提交入口 `tasks/grant_task_service.py`

- `GrantedTaskService.register_request`（L54–108）：先建 PENDING 任务（params 落动作参数、context 空），再 `submit_request` 登记授权、`finalize_preview` 固化对象/摘要；**不 confirm、不入队**。授权服务未装配即拒绝创建写/副作用任务（L78–79）。
- `GrantedTaskService.confirm_and_enqueue`（L110–128）：顺序 `confirm` → `attach_grant_ref` 回写句柄 → 状态机转 `QUEUED` → `scheduler.enqueue`；任一环节失败不产生副作用。
- `GrantedTaskService.resolve_binding`（L132–180）：handler 唯一重建入口。
  - 句柄取自任务 `context_json.grant_id`，缺失拒绝（L151–154）；
  - 回库读记录：不存在拒绝（L156–158）；状态非 `issued` 拒绝（L159–162）；`task_id` 与当前任务不符拒绝，不跨任务复用（L163–166）；
  - 对象集合空拒绝（L168–170）；param_digest 按当前 `params_json` 同口径重算（L172–173）；preview_digest 取记录派生快照（L179）；
  - 经 `AuthorizationBinding.from_record` 装配不可变快照（L175–180）。
- `ObjectProvider`（L35）：对象身份解析责任在业务装配侧，任务授权服务只回库比对，不臆造对象身份。

### 2.2 任务仓储 `tasks/repository.py`

- `attach_grant_ref`（L196–216）：事务内合并 `context_json`；`ctx.get("grant_id")` 已存在抛 `GrantRefConflictError`（L210–213），禁止落库后替换/伪造授权上下文。
- `params`（L454–456）/ `context`（L458–460）静态取值辅助。

### 2.3 绑定快照 `security/grant_binding.py`

- `AuthorizationBinding.from_record`（L62–87）：action/scope/target_drive/target_path/grant_id 取记录值；对象集合与摘要由调用方按当前任务实际数据重建。
- `subject`（L89–92）：绑定主对象标识（首个对象 book_id），供入口内部签发当场凭证。
- `from_objects`（L37–60）保留供 D4 测试/复核形态。

### 2.4 执行入口 `security/entry_point.py`

- 持久化形态判定 L151：`persisted = grant_service 非空 and side_effect and binding 非空`。
- 首次核验 L158–169：已装配服务调 `_authorize_grant`；生产模式未装配服务直接 fail-closed 拒绝，不退回旧当场凭证链。
- 当场凭证 L172–184：持久化形态由 `_issue_internal_permit`（L109–129）内部签发；隔离测试形态沿用外部传入凭证并做签发器真伪复核。
- `_authorize_grant`（L245–281）：binding/句柄空拒绝；动作映射拒绝；`GrantService.verify` 逐项核验，`GrantError` 收敛为 denied。
- `_reverify_consume_grant`（L283–307）：目标锁内二次只读核验后条件更新原子占用；并发竞争/已占用由服务层抛 `GrantConsumedError`。
- `issue_permit`（L100–107）：文档标注**仅限显式隔离测试形态**，不作为生产放行路径。

### 2.5 业务编排收口

- `library/writer.py`
  - `apply_edit`（L140–203）、`undo`（L309–358）、`apply_batch`（L231–301）均接 `binding` 形参；
  - `_compatible_permit`（L205–227）：binding 非空返回 `None`（交入口内部签发）；binding 空且非隔离测试返回 `None`（入口 fail-closed）；仅 `isolated_test` 才委托旧 `issue_permit`。
- `library/archive_service.py`
  - `_compatible_permit`（L92–115）口径同 writer；
  - `archive`（L201–374）写步骤传同一 binding；
  - `build_archive_handler`（L572–632）：注入 `grant_tasks` 后，handler 执行前 `resolve_binding`（L593–598），逐条归档传同一 binding。
- `ui/app.py` 装配 L57–71：`GrantService` 先挂载 → 入口注入 → writer/archive 传服务 → `GrantedTaskService(repo, grant_service, scheduler=...)`（L65–67）→ archive handler 注册传入 `grant_tasks`（L68–71）。

## 三、改动文件清单（本机 `源码根目录`）

| 文件 | 类型 | 关键内容 |
| --- | --- | --- |
| `src/ncm2/tasks/grant_task_service.py` | 新建 | 可信提交入口 + 绑定重建器（180 行） |
| `src/ncm2/security/grant_binding.py` | 修改 | `from_record` 工厂 + `subject` 属性 |
| `src/ncm2/security/entry_point.py` | 修改 | persisted 分支 / `_issue_internal_permit` / 双层核验占用 |
| `src/ncm2/tasks/errors.py` | 修改 | `GrantRefConflictError` |
| `src/ncm2/tasks/repository.py` | 修改 | `attach_grant_ref` + `params/context` 辅助 |
| `src/ncm2/tasks/__init__.py` | 修改 | 导出 `GrantedTaskService/GrantTaskError/GrantRefConflictError` |
| `src/ncm2/library/writer.py` | 修改 | 写路径接 binding + `_compatible_permit` |
| `src/ncm2/library/archive_service.py` | 修改 | 归档写路径接 binding + handler 接线 |
| `src/ncm2/ui/app.py` | 修改 | 生产装配链 |
| `tests/test_d5_grant_task_chain.py` | 新建 | 14 条真实链路集成/负向用例（569 行） |

## 四、fail-closed 测试矩阵（`tests/test_d5_grant_task_chain.py`）

### 4.1 正向真实链路（生产形态装配，真实 GrantService/仓储/调度器/入口）

| 用例 | 链路 | 断言点 |
| --- | --- | --- |
| `test_archive_full_chain_success` L158 | 提交→确认→句柄落 context_json→调度→重建绑定→核验占用→副本落盘 | context_json 含 grant_id；记录 ISSUED→CONSUMED；任务 SUCCEEDED；副本 verified 落盘；结果明细对象一致 |
| `test_metadata_edit_full_chain_success` L209 | 元数据写同链路 | 隔离库标题写回；记录 consumed；操作记录 task_id 关联、status ok |

### 4.2 任务链层 fail-closed 负向

| 用例 | 场景 | 拒绝来源 / 结果 |
| --- | --- | --- |
| `test_missing_grant_ref_denied` L257 | 任务上下文缺 grant_id | `GrantTaskError`，任务 FAILED，无副本 |
| `test_forged_grant_ref_denied` L279 | 伪造/自造 grant_id | `GrantNotFoundError`，FAILED，无副作用 |
| `test_consumed_grant_denied_in_chain` L302 | 记录已消费 | `GrantTaskError`（不可执行），FAILED |
| `test_revoked_grant_denied_in_chain` L340 | 记录已撤销 | `GrantTaskError`，FAILED |
| `test_expired_grant_denied_in_chain` L371 | 记录过期 | 重建放行，入口核验抛过期；条目 denied，副本不落盘 |
| `test_cross_task_binding_rejected` L403 | 授权记录跨任务复用 | `GrantMismatchError`，FAILED |
| `test_object_set_drift_denied` L437 | 对象集合被替换为另一本 | 入口核验拒绝，BID1/BID2 均无副本 |
| `test_param_digest_drift_denied` L475 | 任务参数篡改致摘要漂移 | 入口核验拒绝，无副本 |
| `test_grant_ref_conflict_blocks_replace` L510 | 已绑句柄二次绑定 | `GrantRefConflictError`，禁止覆盖替换 |
| `test_business_cannot_self_assemble_binding` L529 | 重建入口自拼装约束 | 签名只接 task + object_provider，不接收 grant_id/objects/digest/action/scope |
| `test_failed_task_not_replayed_after_restart` L540 | 失败任务重启 | reconcile/restore_pending 不自动重放，保持 FAILED |
| `test_task_center_does_not_depend_on_adapters` L563 | 静态约束 | tasks 包不引用 LocalFileGateway/ArchiveStorage/AssemblyCredential/ExecutionTicket |

### 4.3 既有层覆盖（不重复造用例）

- 服务层：一次性占用/二次消费拒绝/并发至多一次成功/过期/撤销/重启不复用——`test_grant_service.py`。
- 入口层：并发副作用至多一次成功、生产缺服务阻断、无 binding 拒绝——`test_d4_grant_entry.py`。

## 五、回归结果（本机隔离环境，解释器 `<venv>/Scripts/python.exe`）

| 批次 | 范围 | 结果 | 日志 |
| --- | --- | --- | --- |
| 定向 | `test_d5_grant_task_chain.py` | **14 passed** | `dev/d5_directed.log` |
| 相关 | D4 入口/授权服务/任务/调度/归档/写作/恢复相关 19 个文件 | **340 passed** | `dev/d5_related.log` |
| 全量 | `tests/` 全量 | **444 passed / 1 skipped** | `dev/d5_full_run.log` |

- 1 skipped 为 symlink 权限项（WinError 1314），非本轮新增；
- **崩溃判定（已更新，初版"偶发"结论作废）**：全量崩溃后经 4 次复现均 EXIT=3 Aborted，堆栈一致；排除三个 UI 模块后全量两次 422 passed / 1 skipped 全绿，UI 单独 25 passed 全绿。判定为 Qt(PySide6) 与非 UI 测试同进程混跑隔离问题，非 D5 授权链路生产代码缺陷；C 层精确根因待 Qt 隔离专题。详见 `stage2d-impl_D5_全量进程崩溃分析.md`，四份 abort 堆栈原样留存，未以复跑通过删除。

## 六、真实链路证据口径

- `chain` fixture（测试 L96–143）：tmp_path 隔离目录 → `Database.create_all` + `seed_sample` → 真实 `GrantService(db)` → `PathGuard/HashService/SecurityContext/PermitIssuer` → 生产形态 `ProtectedOperationEntry(..., database=db, grant_service=grant_service)`（`isolated_test=False`）→ `TaskRepository` → `ArchiveService/LibraryWriter` → `TaskScheduler` → `GrantedTaskService` → 注册 archive handler。
- 正向用例断言真实落盘/落库：归档副本文件存在且 `ARCHIVE_STATUS_VERIFIED`；元数据写回隔离库标题；授权记录终态 CONSUMED；操作记录 task_id 关联。
- 未用 Mock 替代授权服务、仓储或调度器；未接任何真实云盘对象。

## 七、遗留待办（挂追踪，不因 D6 开始关闭）

1. **SecurityContext 生产上下文提供者**：当前为隔离内存 `local/rw` 快照（`security/sec_context.py` L12–18 已标注生产接入边界）。生产模式的统一上下文提供者接口（运行模式/授权范围来源、撤销与范围变更事件订阅）归 04 专题接入并验证；在此之前隔离环境快照**不得**当作生产权限依据。
2. **归档源字节只读凭证直签**：`archive_service.py` L286 取源字节仍经业务层 `issue_permit` 直签 `READ_ONLY_QUERY` 只读凭证。只读不占写授权记录；是否把只读取出也纳入统一持久化/只读授权链收口，留后续专题评估。
3. **多对象批量一次性占用**：授权记录 `max_uses=1`，批量多对象逐条占用受此限制；放开为按对象/批次占用归后续专题。
4. **任务链端到端并发用例（已补，挂账口径更新）**：复核三已新增 `tests/test_d5_task_chain_concurrency.py` 3 条真实任务链并发用例（真实 GrantService/仓储/调度器/生产形态入口，无 Mock）：同一 grant 双任务竞争至多一个副作用、重复入队/重跑不二次写、独立授权互不串扰；独立日志 `d5_concurrency.log` 3 passed。跨进程/跨机器分布式调度并发仍归后续调度专题，不在 D5 范围。

## 八、边界声明

- 本轮仅在隔离临时库与临时目录上测试；未写入正式资料库（只读），未上传/重传/覆盖/移动/删除任何云端对象，未触碰缤纷云对象。
- 1.0 后台小蓝分批上传自然运行中，本轮未干预、未重启/暂停/重扫/手工重传；缤纷云解封前继续冻结。
- 本报告为 D5 本机交付与复核材料；材料已先行归档公开仓，归档不代表验收通过，D5 仍待独立复核裁定。
