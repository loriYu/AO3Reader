# NCM 2.0 · D5 三路径受保护写路径收口整改报告（待独立复核，未宣布通过）

> 状态：三条写路径已接入 `GrantedTaskService` 持久化授权链，测试与回归已跑通；
> **本报告不构成 D5 验收通过结论**，最终结论由独立复核裁定。
> 边界：本轮只整改三条写路径，不重审 D3/D4，不推翻 D5 已完成的核心授权机制，
> 不扩成全项目重构；未连接真实云盘、未写正式库、未触碰缤纷云，未执行任何正式
> 迁移 / 上传 / 删除 / 覆盖。

## 一、整改背景与范围

独立复核裁定 D5 暂不通过，阻断项为三条真实受保护写路径此前绕过唯一可信入口
`GrantedTaskService` 直接创建任务 / 直调 writer（执行层虽会因 `binding=None`
fail-closed 拒绝，但创建入口不统一，不能据此认定唯一可信入口已实现）。

本轮收口的三条路径：

| 路径 | 旧位置（整改前） | 旧问题 |
| --- | --- | --- |
| batch-metadata 批量整理 | `ui/main_window.py` `_submit_batch` / `_batch_handler` | 直接 `scheduler.submit` 入队；handler 直调 `apply_batch`，未传 binding |
| 单条编辑保存 | `ui/dialogs.py` `EditBookDialog._on_save` | 直接 `apply_edit`，未走持久化授权链 |
| 记录撤销 | `ui/pages/records_page.py` `RecordsPage._on_undo` | 直接 `undo`，未走持久化授权链 |

## 二、整改后生产链路（三条统一）

统一收口模型：

1. **提交编排**（`MainWindow`）：`register_request` 登记授权意图（不签发、不入队）
   → `confirm_and_enqueue` 在授权 `confirm` 成功后把 `grant_id` 回写任务
   `context_json`（防覆盖）→ 状态机转 `QUEUED` → 入队。
2. **调度 handler**：从任务 `params_json` 自包含还原参数，经
   `GrantedTaskService.resolve_binding` 凭当前任务记录与库内授权记录重建绑定快照
   （句柄只取任务上下文，业务不可自拼装 / 替换），再把 `binding` 传给 writer。
3. **执行入口**：首次只读核验 → 目标锁内二次核验 → 条件更新原子占用；通过后内部
   签发当场凭证，业务层不持签发动作。
4. **writer**：`apply_edit / apply_batch / undo` 均接收 `binding`；生产形态无绑定
   快照时由入口 fail-closed 拒绝。

### 2.1 单条编辑（meta-edit）

- 编排：`MainWindow._submit_meta_edit(book_id, draft, expected_updated_at)`
  （`main_window.py:178`）。
  - 生产形态：`params = {book_id, draft, expected_updated_at}`，
    `Action.METADATA_WRITE` / `Scope.SINGLE` / `Source.CONFIRMED` / `Mode.HOME`，
    对象 `[GrantObject(book_id)]`，`target_path=book_id`，经
    `_register_and_enqueue`（`main_window.py:165`）登记并确认入队。
  - 隔离旧链回退：`grant_tasks is None` 时直调 `apply_edit`（仅隔离测试形态兼容，
    见第五节兼容口径）。
- handler：`MainWindow._meta_edit_handler`（`main_window.py:224`），
  `_binding_for` 重建绑定（`main_window.py:156`）→ `apply_edit(..., binding=binding)`；
  结果非 `ok` 抛 `PermissionError`，任务落 FAILED，不留部分副作用。
- 对话框：`EditBookDialog` 新增可注入保存回调 `on_save`（`dialogs.py:68/70/77`）；
  `_on_save`（`dialogs.py:203`）保留三道闸门（先预览 / 表单与预览一致 / 只用已确认
  预览草稿与并发快照），回调受理则 `accept`，异常或未受理回到待预览状态；未注入
  回调时回退旧链直调（`dialogs.py:230`）。

### 2.2 记录撤销（undo）

- 编排：`MainWindow._submit_undo(op_id)`（`main_window.py:190`）。
  - 先 `get_record` 核验记录存在并取 `book_id`；生产形态
    `params = {op_id, book_id}`，`Scope.SINGLE`，对象 `[GrantObject(book_id)]`，
    经 `_register_and_enqueue` 入队。
  - 隔离旧链回退：直调 `undo`（`main_window.py:197`）。
- handler：`MainWindow._undo_handler`（`main_window.py:238`），重建绑定 →
  `undo(op_id, task_id=..., binding=binding)`；非 `ok` 抛错落 FAILED。
- 记录页：`RecordsPage` 新增可注入撤销回调 `on_undo`（`records_page.py:66/68/74`）；
  `_on_undo`（`records_page.py:137`）保留 `can_undo` 闸门与确认弹窗，回调受理后
  刷新；未注入回调回退旧链直调（`records_page.py:162`）。

### 2.3 批量整理（batch-metadata）

- 编排：`MainWindow._submit_batch(op_type, draft, book_ids, scope)`
  （`main_window.py:205`）。
  - 生产形态：`params = {ids, op, draft, scope}`，`Scope.SELECTED`，对象
    `[GrantObject(book_id) for b in ids]`，`target_path=",".join(ids)`，经
    `_register_and_enqueue` 入队。
  - 隔离旧链回退：`scheduler.submit` 直入队（`main_window.py:213`）。
- handler：`MainWindow._batch_handler`（`main_window.py:248`）。
  - 无 `scope` 键的历史参数格式：整批拒绝、不调写回入口（既有闸门保留）。
  - 有 `scope`：`_binding_for` 重建绑定 → `apply_batch(..., binding=binding)`。

### 2.4 装配接线

- `ui/app.py:77-80`：`MainWindow(..., grant_tasks=self.grant_tasks)`，把可信任务
  入口传入主窗口；主窗口构造时注册 `meta-edit` / `undo` / `batch-metadata` 三类
  handler（`main_window.py` 注册段）。

## 三、证据分层

### 3.1 已完成且有源码证据

- 三条路径生产形态均经 `register_request` → `confirm_and_enqueue` 入队，未在
  编排层自行拼装 `grant_id` / 对象集合 / 参数摘要。
- 三个 handler 均经 `resolve_binding` 重建绑定后再调 writer，`binding` 透传到
  `apply_edit / apply_batch / undo`。
- 对话框 / 记录页写意图上抛主窗口编排，UI 层不自行签发内存凭证或拼装授权句柄。
- 装配层把 `grant_tasks` 传入主窗口。

### 3.2 已完成且有测试证据（真实服务 + 生产形态装配，无 Mock 核心授权链路）

新增测试 `tests/test_d5_three_paths_chain.py`，真实 `GrantService` + 真实
仓储 / 调度器 + 生产形态入口（`isolated_test=False`），隔离临时库与隔离目录；
断言落到隔离库记录、操作留痕等真实副作用，不只看返回值或调用次数。

- 正向 3 条：meta-edit 链、undo 链、batch 链各验证：登记授权 → 确认 → 持久化句柄
  → 入队 → handler 重建绑定 → 核验占用 → 业务成功 → 副作用与预期一致；授权记录
  `ISSUED → CONSUMED`，操作记录 `task_id` 与任务绑定。
- 负向 16 条，覆盖：缺 `grant_id`、伪造 / 替换句柄、已消费、已撤销、跨任务复用、
  对象集合漂移、参数摘要漂移、重复执行；undo 另覆盖重复二次撤销；batch 另覆盖
  历史缺 `scope` 白名单拒绝。拒绝用例断言库内无写入副作用、无第二条留痕。

### 3.3 仅有设计说明、尚未独立验证

- 跨进程 / 跨机器分布式调度并发（本轮仍为进程内线程池，不在本批验证范围）。
- 生产形态下 UI 异步任务落定后的界面刷新时序（本轮断言以隔离库真实副作用为准，
  未做长时间 UI 交互观察）。

### 3.4 明确挂账遗留（不因本轮收口或 D6 开始自动关闭）

沿用 D5 既有挂账，并补充本轮新观察项：

1. SecurityContext 生产统一上下文提供者接口（归 04 专题；隔离快照不作为生产权限依据）。
2. 归档取源字节只读凭证业务层直签（继续挂账，确认只读性质与无隐藏副作用）。
3. 多对象批量授权 `max_uses=1` 限制（不通过扩大授权次数绕过一次性授权语义）。
4. 跨进程、跨机器分布式调度并发。
5. 悬挂 `issued` 授权主动回收。
6. `preview_digest` 未按本次重建对象重新计算。
7. Qt/PySide6 与非 UI 同进程混跑问题：四份 `EXIT=3` 原始 abort 记录保留不删、不改写
   为偶发环境错误；后续 UI 与非 UI 分进程执行；精确根因证据不足时如实标注未查明。
8. 缺 D4→D5 逐行源码 diff：本机源码根非 Git 仓库、无 D4 基线，本批仅提供文件 /
   函数 / 行号 / 改动说明，待取得基线后补齐逐行对照。
9. **（本轮新增观察 B1）writer 空变更早退未走持久化核验**：`apply_edit` 在待写值
   与现状一致（`normalized` 为空）时，在签发 / 入口核验之前返回 `success(changed=false)`，
   未经过 `GrantService` 核验与授权 `consume`。该路径无写入副作用，但授权未被核验 /
   占用；隔离旧链与生产链均存在。本轮收口范围为入口接入，未改动该 writer 编排顺序；
   是否空变更也应先核验授权再早退，留待后续专题评估。
10. batch-metadata 入口统一性：本轮已收口到 `GrantedTaskService`；是否仍存在其他
    绕过唯一可信入口的任务创建路径，以独立复核源码核查为准。

## 四、测试与回归结果（实际执行）

环境：隔离 venv 环境（pytest 9.2.0 / SQLAlchemy 2.1.9 / PySide6 6.12.0），
隔离临时库，不接云端。

| 分组 | 命令 | 结果 | 日志 |
| --- | --- | --- | --- |
| 新三路径任务链（整文件） | `pytest tests/test_d5_three_paths_chain.py -q` | 19 passed，EXIT=0（复跑两次稳定） | `d5_three_paths_chain_full.log` |
| 新三路径逐条独立进程 | 19 条用例各起独立进程 | 19/19 passed | 见 §3.2 说明 |
| 相关定向（D5 链 + 并发 + D4 入口） | `pytest tests/test_d5_grant_task_chain.py tests/test_d5_task_chain_concurrency.py tests/test_d4_grant_entry.py -q` | 41 passed | `d5_three_paths_related.log` |
| 既有 UI（b5 / app / preview） | `pytest tests/test_ui_b5.py tests/test_ui_app.py tests/test_ui_preview_consistency.py -q` | 25 passed，EXIT=0 | `d5_three_paths_ui.log` |
| 非 UI 全量 | `pytest tests/ --ignore=tests/test_ui_app.py --ignore=tests/test_ui_b5.py --ignore=tests/test_ui_preview_consistency.py --ignore=tests/test_d5_three_paths_chain.py -q` | 422 passed, 1 skipped | `d5_three_paths_nonui_full.log` |

既有归档结果保留（不重跑）：定向 17 passed、真实任务链并发 3 passed、相关回归
364 passed、非 UI 全量 422 passed / 1 skipped。

## 五、隔离旧链兼容口径

为保留既有隔离测试（`isolated_test=True`、未装配授权服务）的 writer 单元契约，
三条路径在 `grant_tasks` / 回调未注入时回退旧当场凭证链直调；该回退仅存在于
隔离测试形态，生产形态装配授权服务后无 `binding` 由入口 fail-closed 拒绝。
回退分支与生产链的分界见 §2 各路径标注。

## 六、修改文件清单与关键行号

| 文件 | 改动 | 关键位置 |
| --- | --- | --- |
| `src/ncm2/ui/main_window.py` | 新增 `grant_tasks` 装配槽；`_binding_for` / `_register_and_enqueue`；三路径提交编排与三个 handler；注册三类任务 | `__init__`（装配）；`_binding_for:156`；`_register_and_enqueue:165`；`_submit_meta_edit:178`；`_submit_undo:190`；`_submit_batch:205`；`_meta_edit_handler:224`；`_undo_handler:238`；`_batch_handler:248` |
| `src/ncm2/ui/dialogs.py` | `EditBookDialog` 新增 `on_save` 注入回调；`_on_save` 回调化，保留三道闸门 | `__init__:68`；`on_save:70`；`_on_save_callback:77`；`_on_save:203`；回调受理 `217-219`；旧链回退 `230` |
| `src/ncm2/ui/pages/records_page.py` | `RecordsPage` 新增 `on_undo` 注入回调；`_on_undo` 回调化，保留 `can_undo` 闸门 | `__init__:66`；`on_undo:68`；`_on_undo_callback:74`；`_on_undo:137`；回调受理 `149-151`；旧链回退 `162` |
| `src/ncm2/ui/app.py` | 主窗口传入 `grant_tasks` | `MainWindow` 装配 `77-80` |
| `tests/test_d5_three_paths_chain.py` | 新增三路径真实任务链正向 3 + 负向 16 测试 | 全文 |

> 说明：本机源码根非 Git 仓库、无 D4 基线，上表为文件 / 函数 / 行号 / 改动说明，
> **不是逐行前后对照 diff**；逐行差异待取得 D4 基线后补齐（挂账项 8）。

## 七、执行边界与后续顺序

- 本轮只做三路径定向收口与必要整改，不扩大为全项目重新审计，不重审 D3/D4。
- 未连接真实云盘、未写正式数据库、未触碰缤纷云；未执行正式迁移 / 上传 / 删除 / 覆盖。
- 三路径收口材料归档公开仓后，再提交独立复核；通过后按 D4 归档节奏推送 GitHub，
  再继续原定 D6，保持 D1–D7 完整目标，不新增阶段、不跳阶段、不暂停、不缩减。
- 本报告不自行宣布 D5 通过；测试覆盖不等同生产链路已验证；未验证项不得标记为完成。
