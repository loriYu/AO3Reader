# D5 三路径收口 · 生产源码改动清单与 diff 说明

> 本机源码根 **非 git 仓库**（无 `.git` 基线），无法生成逐行 `git diff`。
> 本清单按"文件 → 关键函数/行号 → 改动要点"交付，供独立复核定位源码；逐行前后
> 对照待取得 D4 基线后补齐（挂账项 8）。本清单不是逐行 diff，也不替代源码核查。

## 一、修改文件

### 1. `src/ncm2/ui/main_window.py`

| 位置 | 行号 | 改动要点 |
| --- | --- | --- |
| 导入 | 文件头 | 新增 `Action / GrantObject / Mode / Scope / Source` 与 `TaskRepository` 导入 |
| `__init__` | 装配段 | 新增 `grant_tasks=None` 形参并落 `self._grant_tasks`；`RecordsPage` 注入 `on_undo=self._submit_undo`；注册 `meta-edit` / `undo` / `batch-metadata` 三类 handler |
| `_binding_for` | 156–163 | 按当前任务记录与实际对象集合经 `resolve_binding` 重建绑定；`grant_tasks is None` 返回 `None`（隔离旧链） |
| `_register_and_enqueue` | 165–176 | 统一可信编排：对象 `GrantObject` 列表 → `register_request` → `confirm_and_enqueue`；`METADATA_WRITE` / `CONFIRMED` / `HOME` |
| `_submit_meta_edit` | 178–188 | 单条编辑提交：生产形态入队 `meta-edit`（SINGLE，params `{book_id, draft, expected_updated_at}`）；旧链回退直调 `apply_edit` |
| `_submit_undo` | 190–203 | 撤销提交：先 `get_record` 取 `book_id`；生产形态入队 `undo`（SINGLE，params `{op_id, book_id}`）；旧链回退直调 `undo` |
| `_submit_batch` | 205–222 | 批量提交：生产形态入队 `batch-metadata`（SELECTED，params `{ids, op, draft, scope}`）；旧链回退 `scheduler.submit` |
| `_meta_edit_handler` | 224–236 | 还原 params → 重建绑定 → `apply_edit(..., binding=binding)`；非 `ok` 抛 `PermissionError` |
| `_undo_handler` | 238–246 | 还原 params → 重建绑定 → `undo(op_id, task_id=..., binding=binding)`；非 `ok` 抛错 |
| `_batch_handler` | 248–278 | 无 `scope` 整批拒绝；有 `scope` 重建绑定 → `apply_batch(..., binding=binding)` |

### 2. `src/ncm2/ui/dialogs.py`

| 位置 | 行号 | 改动要点 |
| --- | --- | --- |
| `EditBookDialog.__init__` | 68–77 | 新增 `on_save: Callable[[str, dict, str\|None], bool] \| None` 注入回调，落 `self._on_save_callback` |
| `_on_save` | 203–244 | 保留三道闸门（先预览 / 表单与预览草稿一致 / 只用已确认草稿与并发快照）；回调存在时受理 `(book_id, draft, expected)`，异常 / 未受理回到待预览；回调缺失回退旧链直调 `apply_edit`（230） |

### 3. `src/ncm2/ui/pages/records_page.py`

| 位置 | 行号 | 改动要点 |
| --- | --- | --- |
| `RecordsPage.__init__` | 66–74 | 新增 `on_undo: Callable[[str], bool] \| None` 注入回调，落 `self._on_undo_callback` |
| `_on_undo` | 137–163 | 保留 `can_undo` 闸门与确认弹窗；回调存在时受理 `op_id`，异常 / 未受理刷新；回调缺失回退旧链直调 `undo`（162） |

### 4. `src/ncm2/ui/app.py`

| 位置 | 行号 | 改动要点 |
| --- | --- | --- |
| `MainWindow` 装配 | 77–80 | 传入 `grant_tasks=self.grant_tasks`，生产形态主窗口接入可信任务入口 |

## 二、新增文件

### 5. `tests/test_d5_three_paths_chain.py`

- 三路径真实任务链测试：正向 3 + 负向 16，共 19 条。
- `app` fixture：生产形态全装配（真实 `GrantService` / 仓储 / 调度器 / 入口
  `isolated_test=False`，真实 `MainWindow` 接线三类 handler），隔离临时库与目录，
  无 Mock 替代核心授权链路。

## 三、未改动项（本轮边界）

- `library/writer.py` 三写方法签名与内部编排未改；`binding` 形参为 D5 既有预留。
- `security/`、`tasks/` 核心授权机制（登记 / 确认 / 句柄持久化 / 重建绑定 / 核验占用 /
  状态机）未改。
- 归档路径 `archive_service.py` 既有接入范例未改。
- 既有隔离测试夹具（`isolated_test=True` 旧当场凭证链）保持通过，未改写为生产形态。

## 四、兼容回退分支（隔离测试形态）

三处旧链回退仅在 `grant_tasks` / 写回调未注入时生效：
`dialogs.py:230`、`records_page.py:162`、`main_window.py:181 / 197 / 213`。
生产形态装配授权服务后，无 `binding` 由执行入口 fail-closed 拒绝，不存在内存直签放行。
