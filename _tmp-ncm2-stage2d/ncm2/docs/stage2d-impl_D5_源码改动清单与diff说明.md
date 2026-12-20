# D5 生产源码改动清单与 diff 说明

> 本机 `源码根目录` **非 git 仓库**（无 `.git` 基线），无法在本机生成逐行 `git diff`。
> 逐行 diff 待材料归档到版本库后，由 `git diff <D4 基线>` 生成（参照 D4 两份 diff 命名）；归档不代表 D5 验收通过。
> 本清单按"文件 → 关键函数/行号 → 改动要点"交付，供独立复核定位源码。

## 一、新增文件

### 1. `src/ncm2/tasks/grant_task_service.py`（180 行，新建）

| 函数 | 行号 | 改动要点 |
| --- | --- | --- |
| `ObjectProvider` 类型别名 | L35 | handler 按当前任务重建对象集合的回调签名 |
| `register_request` | L54–108 | 可信提交入口：建 PENDING 任务（params/context 落库）→ `submit_request` 登记授权 → `finalize_preview` 固化对象/摘要；不 confirm、不入队；授权服务未装配即拒绝创建写/副作用任务 |
| `confirm_and_enqueue` | L110–128 | `confirm` → `attach_grant_ref` 回写句柄 → 转 QUEUED → `enqueue`；任一环节失败中止，不产生副作用 |
| `resolve_binding` | L132–180 | handler 唯一重建入口：句柄从 `context_json` 取（缺拒绝）→ 回库核验记录存在/issued/同任务 → 对象由 provider 重建（空拒绝）→ param_digest 按当前 params 重算 → `from_record` 装配；preview_digest 取记录派生快照 |

### 2. `tests/test_d5_grant_task_chain.py`（569 行，新建）

- 14 条：正向真实链路 2 + 任务链 fail-closed 负向 12；`chain` fixture L98–151 真实装配（tmp_path 隔离库、真实 GrantService/仓储/调度器/生产形态入口，无 Mock）。

### 3. `tests/test_d5_task_chain_concurrency.py`（302 行，新建）

- 3 条真实任务链并发：同 grant 双任务竞争原子消费、重复入队/重跑不二次写、独立授权互不串扰；断言真实落盘副本数与授权终态，不只查返回状态。

## 二、修改文件

### 4. `src/ncm2/security/grant_binding.py`（92 行）

| 函数 | 行号 | 改动要点 |
| --- | --- | --- |
| `from_objects` | L37–60 | 原有：调用方全字段装配（保留） |
| `from_record` | L62–87 | **新增** D5 可信重建工厂：action/scope/target_drive/target_path/grant_id 取记录值；对象与 param_digest/preview_digest 由调用方按当前任务重建传入 |
| `subject` | L89–92 | 新增：主对象标识（首个对象 book_id），供入口内部签发当场凭证 |

### 5. `src/ncm2/security/entry_point.py`（421 行）

| 位置 | 行号 | 改动要点 |
| --- | --- | --- |
| `issue_permit` | L100–107 | 标注隔离测试专用，业务层生产路径不再调用 |
| `_issue_internal_permit` | L109–129 | 持久化形态由入口内部签发当场凭证，业务层不持签发动作 |
| persisted 判定 | L151 | 已装配授权服务的写/副作用必须携带 binding |
| 首次核验 | L158–169 | 生产形态缺授权服务 fail-closed；隔离测试显式保留旧链 |
| 锁内二次核验占用 | L217–223 | 目标锁内 `verify` 二次核验后 `_reverify_consume_grant` 原子占用 |
| `_authorize_grant` | L245–281 | binding=None / 句柄空 / 动作无法映射 / 动作不符 / verify 失败均拒绝 |
| `_reverify_consume_grant` | L283–307 | 锁内复核 + 条件更新占用，不符抛 GrantError |

### 6. `src/ncm2/tasks/errors.py`（29 行）

| 异常 | 行号 | 改动要点 |
| --- | --- | --- |
| `GrantRefConflictError` | L28–29 | 新增：任务已绑定授权句柄时禁止替换/覆盖 |

### 7. `src/ncm2/tasks/repository.py`（490 行）

| 函数 | 行号 | 改动要点 |
| --- | --- | --- |
| `attach_grant_ref` | L196–216 | 合并写 `context_json.grant_id`；已存在句柄抛 `GrantRefConflictError`；任务不存在抛 `TaskNotFoundError` |
| `params` | L454–456 | 新增：取 `params_json` 字典辅助 |
| `context` | L458–460 | 新增：取 `context_json` 字典辅助 |

### 8. `src/ncm2/tasks/__init__.py`（34 行）

| 位置 | 行号 | 改动要点 |
| --- | --- | --- |
| 导出 | L27–29 | 导出 `GrantedTaskService` / `GrantTaskError` / `GrantRefConflictError` |

### 9. `src/ncm2/library/writer.py`（390 行）

| 函数 | 行号 | 改动要点 |
| --- | --- | --- |
| `apply_edit` | L140–203 | 写路径接 `binding`；缺省仅隔离测试兼容旧当场凭证链 |
| `_compatible_permit` | L205–227 | 生产形态 binding 为空返回 None，交入口 fail-closed；仅隔离测试才走旧直签 |
| `apply_batch` | L231–301 | 接受 `binding` 透传 `apply_edit`；scope 白名单闸门保留 |
| `undo` | L309–358 | 受控撤销同样接 `binding`，经入口核验恢复 before 快照 |

### 10. `src/ncm2/library/archive_service.py`（632 行）

| 函数 | 行号 | 改动要点 |
| --- | --- | --- |
| `_compatible_permit` | L92–115 | 归档写路径兼容逻辑，同 writer 口径 |
| `archive` | L201–374 | 归档写路径接 binding；取源字节只读凭证仍 `issue_permit` 直签（L286，挂账项 2） |
| `build_archive_handler` | L572–632 | 注入 `grant_tasks` 后经 `resolve_binding`（L593–598）重建绑定；未注入保留隔离测试旧链，不作生产形态 |

### 11. `src/ncm2/ui/app.py`（109 行）

| 位置 | 行号 | 改动要点 |
| --- | --- | --- |
| 装配链 | L57–71 | 挂载 `grant_tasks`（L65–67）与归档 handler 注册（L68–71） |

## 三、未在本批改动、但复核定位到的遗留点

- `ui/main_window.py` L102 注册 `batch-metadata`；`_submit_batch` L154 走 `scheduler.submit` 绕过 `GrantedTaskService`；`_batch_handler` L189 `apply_batch` 不传 binding。执行层由入口 fail-closed 阻断写副作用；任务创建链收口挂账（补证报告 §五.4）。

## 四、diff 归档口径

- D4 基线提交：`4708415`（父 `5d3ef50`）。
- 归档时在版本库执行 `git diff 4708415 -- src/ncm2 tests/` 生成逐行 diff；Windows 侧 CRLF，vm 解包须转 LF 再 `git hash-object`。
