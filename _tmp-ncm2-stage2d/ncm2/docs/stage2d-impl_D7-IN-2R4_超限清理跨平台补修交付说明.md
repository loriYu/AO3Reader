# D7-IN-2 R4 超限清理跨平台补修 交付说明（待独立复核，未验收）

> 批次性质：D7-IN-2 R1/R2/R3 复核后发现的新阻断项，本轮只修这一项，不扩大范围。
> 源码/测试提交：`0963aca083fa222b0398734aaca39395ac5a2e9e`，父提交
> `560d6764f7b74796739eb6ad7c234e012e890cb3`（R1/R2/R3 台账笔）。
> 既有 R1/R2/R3 修复全部保留，未回退。
> 安全边界：本轮仅读写隔离临时目录与隔离 SQLite；不连真实云盘、不写正式库、不恢复小蓝
> S4、不触碰缤纷云、不执行正式迁移 / 上传 / 删除 / 覆盖；未修改 D5/D6 已批准的授权与
> 安全机制；生产可信链仍按挂账① fail-closed。

## 一、问题与修复对照

| # | 问题（R1/R2/R3 现状） | 修复位置 | 修复实现 |
|---|---|---|---|
| R4 | `_stream_extract()` 在 `with open(target, "wb")` 句柄仍打开时直接 `target.unlink()`；Linux 允许删已打开文件，但 Windows 通常因占用抛 `PermissionError`，可能覆盖原本的 `_EntryLimit`，把整包实际超限误分类为普通条目失败，破坏整包中止语义 | `archive/zip_extractor.py` `_stream_extract` / `extract_zip` | ① `_stream_extract` 检测到实际超限时**只抛 `_EntryLimit`**，句柄打开期间不再删文件；② `with` 退出、句柄关闭后，由调用方 `extract_zip` 的 `except _EntryLimit` 分支统一删半成品；③ 新增 `_remove_partial()` 包装删除，`OSError`（含 Windows `PermissionError`）静默吞掉，删除失败不得把 `_EntryLimit` 降级为普通条目失败；④ 两类超限（单文件实际 / 整包累计）仍保持 `truncated=True`，已解压产物一律不进入入库流水线；⑤ 临时目录最终清理逻辑（`service.py` `finally: shutil.rmtree`）保持有效，未改动 |

## 二、删除时序与归类保证

1. **句柄打开期间不删**：`_stream_extract` 内两条超限分支只 `raise _EntryLimit`，不含任何 `unlink`。异常向上传播时，`with zf.open(...)` / `with open(...)` 上下文自动退出、句柄关闭。
2. **调用方关闭后删半成品**：`extract_zip` 的 `except _EntryLimit` 分支在 `_stream_extract` 返回（异常已捕获、句柄已关）之后调用 `_remove_partial(target)`；条目失败分支 `except _ENTRY_READ_ERRORS` 复用同一 helper。
3. **删除失败不覆盖归类**：`_remove_partial` 内 `try: target.unlink(missing_ok=True) except OSError: pass`；删除异常不外抛，限额分支仍置 `truncated=True`、记 `truncate_reason` 为 `_EntryLimit` 原文；条目失败分支仍记 `failed`。半成品若未删成，随临时目录最终 `rmtree` 兜底清理。
4. **整包中止语义不变**：单文件超限 / 整包累计超限均 `break` 中止整包；`service.py` 在 `archive.truncated` 分支直接留痕失败，不遍历 `archive.extracted`，先前已解压的合规条目也不入库。

## 三、测试证据（`tests/test_ingest_archive.py`，本轮新增 2 例 + 更新 2 例断言）

隔离临时目录 + 隔离 SQLite；除手工字节包外样本均为真实可被 `zipfile` 写出 / 读回的字节序列。

| 用例 | 类型 | 覆盖点 | 实测结果 |
|---|---|---|---|
| `test_stream_actual_entry_limit_aborts` | 更新断言 | 单文件超限抛 `_EntryLimit`；`_stream_extract` 内部**未删文件**，句柄退出后文件仍在，由调用方清理 | passed |
| `test_stream_actual_total_limit_aborts` | 更新断言 | 整包累计超限抛 `_EntryLimit`；内部未删，文件保留到调用方关闭句柄后清理 | passed |
| `test_remove_partial_swallows_delete_failure` | 新增 | monkeypatch `Path.unlink` 抛 `PermissionError`（模拟 Windows 占用）；`_remove_partial` 不外抛、不覆盖上层归类，未删成的文件仍在（不冒充已清理） | passed |
| `test_total_limit_excludes_already_extracted_valid_entry` | 新增 | 整包超限中止：先前已解压的合规条目同样不入库；无 `BookRow` / `BookFileRow`；临时目录无残留；无条目被记为 `INGESTED` | passed |

### 任务书要求项与本轮覆盖对照（如实标注）

| 任务书要求 | 覆盖情况 |
|---|---|
| 验证超限异常发生时目标文件句柄已关闭后才执行删除 | 由代码结构保证：删除只在调用方 `except` 分支（`_stream_extract` with 退出后）；`_stream_extract` 内不删由两个流式单测“文件仍在”断言佐证；`_remove_partial` 为唯一删除入口 |
| Windows 环境真实运行单文件超限测试 | **未完成**：本轮运行环境为 Linux（vm，Python 3.12.11），无 Windows Python 运行环境；Windows 单文件超限实测留待 Windows 环境补测 |
| Windows 环境真实运行整包累计超限测试 | **未完成**：同上，待 Windows 环境补测 |
| 超限后无 BookRow、无 BookFileRow | 已覆盖（Linux 集成层 `test_over_limit_package_no_rows_and_temp_cleanup`、`test_total_limit_excludes_already_extracted_valid_entry`） |
| 超限后临时目录无残留 | 已覆盖（上述两例断言 `ingest-extract` 下无残留） |
| 已解压合规条目整包超限后不入库 | 已覆盖（`test_total_limit_excludes_already_extracted_valid_entry`） |

> **跨平台验证状态如实声明**：本轮仅在 Linux 完成回归，**未在 Windows 真实运行**超限路径；不得视为跨平台验证通过。Windows 上文件占用删除行为、路径分隔符与权限位差异需在 Windows Python 环境补测后再下结论。

## 四、分组回归读数（本轮真实运行，日志见同目录 `stage2d-impl_D7-IN-2R4_*_result.txt`）

| 分组 | 实际数量 / 通过 / 失败 / 跳过 |
|---|---|
| 编译 / 导入 | `IMPORT_OK` 75 modules（Python 3.12.11，Linux vm） |
| ingest 定向（pipeline 28 + archive 37） | 65 passed，0 failed，0 skipped |
| 非 UI base（排除 Qt / UI / D6-D 独立进程组） | 617 passed，0 failed，0 skipped |
| Qt 三路径独立进程（`test_d5_three_paths_chain.py`） | 19 passed，0 failed，0 skipped |
| UI 三文件独立进程 | 8 + 5 + 12 = 25 passed，0 failed，0 skipped |
| D6-D 三文件独立进程 | 15 + 7 + 13 = 35 passed，0 failed，0 skipped |

base 617 = R1/R2/R3 基线 615 + 本轮归档新增 2；既有 IN-1 28 例、R1/R2/R3 35 例全绿，无回归。

## 五、明确局限与未接通项（不冒充已完成，挂账不销账）

- **Windows 实测未完成**：超限清理的跨平台行为仅在 Linux 验证；Windows `PermissionError` 占用删除、路径与权限差异待 Windows 环境补测。
- **流式实际累计超限端到端触发限制**：标准库 `zipfile` 解压层对元数据大小 / CRC 做一致性校验，声明大小与实际不符的包先在解压层被拒；`_EntryLimit` 调用方删除路径在端到端难以经 `extract_zip` 触发（声明预检先拦），实际流式累计超限由 `_stream_extract` 单元层直接证明，与 R1/R2/R3 台账记录的限制一致。
- RAR / 7z / tar / gz 解压未接通；外部解压后端未纳入隔离 / 限额 / 穿越审计。
- 生产可信链仍受挂账①阻断 fail-closed；TOCTOU 沿用已知局限；强杀进程后临时目录残留未覆盖。
- **挂账延续**：D5 十项挂账、D3 未验证项、D7 UV 清单继续保留，本批未销账；未连接真实云盘、未写正式库、未恢复小蓝 S4、未触碰缤纷云。

## 六、结论

本批仅完成 R4 超限半成品清理跨平台时序补修（句柄关闭后删除、删除失败不覆盖限额归类）与 Linux 回归；**Windows 实测未完成，不代表跨平台验证通过，不代表 D7-IN-2 验收通过或 D7 正式可用**。等待 ChatGPT 再次独立复核；复核通过前不进入 D7-IN-3，不开展云端业务、章节解析、版本归并或其他 D7 子任务。
