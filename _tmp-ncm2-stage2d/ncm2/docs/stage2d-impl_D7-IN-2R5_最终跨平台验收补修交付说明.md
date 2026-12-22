# D7-IN-2 R5 最终跨平台验收补修 交付说明（待独立复核，未验收）

> 批次性质：R1/R2/R3/R4 源码修复已完成独立源码复核，本轮完成 ① Windows 真实
> 环境超限/清理实测；② 临时目录清理失败留痕收口。不重新开发解压器，不扩大范围。
> 源码/测试提交：`db53bbbc680aed4d84808b0f9e51a7f1cb9b571a`，父提交
> `1f0892a42f3203e63448760b0252d2feed612eba`（R4 台账笔）。
> 既有 R1/R2/R3/R4 修复全部保留，未回退。
> 安全边界：本轮仅读写隔离临时目录与隔离 SQLite；不连真实云盘、不写正式库、
> 不恢复小蓝 S4、不触碰缤纷云、不执行正式迁移 / 上传 / 删除 / 覆盖；未修改
> D5/D6 已批准的授权与安全机制；生产可信链仍按挂账① fail-closed。

## 一、本轮任务书要求与实现对照

### 1. 临时目录清理失败处理（`src/ncm2/library/ingest/service.py`）

| # | 任务书要求 | 现状（R4 及以前） | 本轮实现 |
|---|---|---|---|
| 1.1 | 清理成功时正常结束 | `finally: shutil.rmtree(extract_dir, ignore_errors=True)`，成功 / 失败均静默 | `finally` 改为 `shutil.rmtree(extract_dir, ignore_errors=False)`；清理成功路径行为不变，正常结束 |
| 1.2 | 清理失败不能声称已清理成功 | 原 `ignore_errors=True` 吞掉所有清理异常，外部无法区分"已清理"与"未清理" | `except OSError` 时把失败记入实例清单 `self.cleanup_failures`，字段 `task_id` / `path` / `label` / `error`（`error = 类型名: 异常`）；不再静默吞掉 |
| 1.3 | 记录清理失败的路径、异常和任务标识，供后续恢复处理 | 无记录 | 记录项含任务标识 `task_id`（空任务记 `""`）、目录路径 `path`、归档标签 `label`、异常 `error`；并向 `results` 追加一条 `STATE_FAILED` 留痕条目，reason 文案为「临时目录清理失败（未误报入库成功）: 路径=…; 异常=…; 任务=…」 |
| 1.4 | 不得把清理失败误报为入库成功 | 清理失败不影响入库判定，但无显式留痕 | 清理失败条目以 `STATE_FAILED` 出现；清理记录不改动 products 入库判定，不把超限包改成成功 |
| 1.5 | 不得因清理失败改变超限整包不入库的语义 | —— | 超限整包仍按失败留痕；清理失败与超限判定相互独立；整包超限后已解压合规条目不入库的语义不变 |

### 2. Windows 真实运行（任务书 R5 第 1 点）

实测环境与原始日志见同目录 `stage2d-impl_D7-IN-2R5_windows_实测_result.txt`。

| 任务书要求 | Windows 实测结果 | 对应用例 |
|---|---|---|
| 单文件实际解压超限 | PASSED（真实 Windows Python 运行） | `test_stream_actual_entry_limit_aborts` |
| 整包累计实际解压超限 | PASSED | `test_stream_actual_total_limit_aborts` |
| 超限异常后句柄已关闭再执行半成品删除 | 由 R4 代码结构保证（`_stream_extract` 内只抛 `_EntryLimit`，句柄随 `with` 退出关闭，删除仅在调用方 `except` 分支）；Windows 端到端超限路径真实运行，未出现 `PermissionError` 覆盖限额归类 | 上述两例 + `test_remove_partial_swallows_delete_failure` |
| 超限后无 BookRow、无 BookFileRow | PASSED | `test_over_limit_package_no_rows_and_temp_cleanup` |
| 已解压合规条目整包超限后不入库 | PASSED | `test_total_limit_excludes_already_extracted_valid_entry` |
| 临时目录无残留 | PASSED（上述两例断言 `ingest-extract` 下无残留） | 同上 |
| 清理成功测试 | PASSED | `test_temp_dir_cleaned_after_success` |
| 清理失败被正确记录、任务仍保持失败 | PASSED（Windows 真实运行） | `test_cleanup_failure_recorded_on_success_path`、`test_cleanup_failure_keeps_over_limit_archive_failed` |

> 上述 7 例在 Windows 本机定向运行：**7 passed, 32 deselected**（Python 3.13.16，
> pytest 9.2.0，Windows 11 专业版 22000，AMD64）。未使用 Linux monkeypatch 结果
> 代替 Windows 实测。

## 二、本轮新增测试（`tests/test_ingest_archive.py`，R5 新增 2 例）

| 用例 | 类型 | 覆盖点 | Linux vm | Windows 本机 |
|---|---|---|---|---|
| `test_cleanup_failure_recorded_on_success_path` | 新增 | 合法 ZIP 入库；monkeypatch `ingest_service.shutil.rmtree` 抛 `OSError("cleanup boom: 目录占用")`；断言 `cleanup_failures` 恰 1 条、含 `ingest-extract` 路径与 `cleanup boom`、`task_id==""`；结果含 1 条 `STATE_FAILED` 清理失败条目 | passed | PASSED |
| `test_cleanup_failure_keeps_over_limit_archive_failed` | 新增 | 混合小合规条目 + 大超限条目，`max_entry_bytes=10MiB`、`max_total_bytes=128`，rmtree 失败；断言无 BookRow / BookFileRow、无 `INGESTED`、存在 `STATE_FAILED`「限额中止」条目、`cleanup_failures` 1 条 | passed | PASSED |

导入补充：`from ncm2.library.ingest import service as ingest_service`，以便对
`shutil.rmtree` 做定点 monkeypatch，不替换其他解压 / 入库行为。

## 三、分组回归读数（本轮真实运行）

### 3.1 Linux（vm，Python 3.12.11，隔离临时库 / 隔离目录）

原始日志见同目录 `stage2d-impl_D7-IN-2R5_*_result.txt`。

| 分组 | 实际数量 / 通过 / 失败 / 跳过 |
|---|---|
| 编译 / 导入 | `IMPORT_OK` 75 modules，0 失败 |
| ingest 定向（pipeline 28 + archive 39） | 67 passed，0 failed，0 skipped |
| 非 UI base（排除 Qt / UI / D6-D 独立进程组） | 619 passed，0 failed，0 skipped |
| Qt 三路径独立进程（`test_d5_three_paths_chain.py`） | 19 passed，0 failed，0 skipped |
| UI 三文件独立进程 | 8 + 5 + 12 = 25 passed，0 failed，0 skipped |
| D6-D 三文件独立进程 | 15 + 7 + 13 = 35 passed，0 failed，0 skipped |

既有 IN-1 28 例、R1/R2/R3/R4 归档用例在 Linux 全绿，无回归。

### 3.2 Windows 本机（Python 3.13.16）

| 分组 | 读数 |
|---|---|
| 归档定向全量（`test_ingest_archive.py`） | **38 passed, 1 failed**，1 warning（退出码 1） |
| R5 定向 7 例 | 7 passed，32 deselected |
| base / Qt / UI / D6-D | 未在 Windows 运行（隔离副本未装 PySide6；本轮范围外），**不得视为 Windows 已验证通过** |

### 3.3 Windows 唯一失败用例定性（如实标注，待独立复核裁定）

- 用例：`test_rejected_members_produce_no_rows`（`tests/test_ingest_archive.py:376`）；
  断言 `_count(db, BookRow) == 0`，实际 1 == 0。
- 样本：`"../../evil.txt"`、`"/etc/abs.txt"`、`"a\\b.txt"`。
- 核验结论（以源码与实测为准）：
  1. `validate_member_name` 直调核验：`../` 穿越、绝对路径、含反斜杠条目（含
     `..\`、盘符 `C:\`）在 Windows 全部拒绝；唯一放行的 `a/b.txt` 是合法嵌套正斜杠路径，
     落在解压目录内，未越界。
  2. 标准库 zipfile 在 Windows 写入侧把反斜杠规范化为正斜杠：`ZipInfo('a\b.txt')`
     写包后 `namelist` 读回为 `['a/b.txt']`；夹具反斜杠样本因此不再命中反斜杠拒绝分支。
     同一夹具在 Linux（vm）读回仍保留反斜杠并被拒绝，故 Linux 通过、Windows 失败。
- 定性：**测试夹具跨平台行为差异**，不是安全判定函数放行穿越 / 绝对路径；落库的 1 条
  BookRow 对应规范化后的合法嵌套 `a/b.txt`，位于解压目录内，不构成目录逃逸。
- 处置：本轮**未修改**该既有安全测试与防护源码；夹具跨平台适配（Windows 下如何构造
  保留反斜杠字节的样本，或按平台区分断言）列为待独立复核裁定项，见 §五。不得为过测试
  削弱穿越 / 反斜杠拒绝规则。

## 四、源码与提交清单

### 4.1 R5 源码/测试笔（已推送远端 `main`）

| 项 | 值 |
|---|---|
| 完整 SHA | `db53bbbc680aed4d84808b0f9e51a7f1cb9b571a` |
| 父提交 SHA | `1f0892a42f3203e63448760b0252d2feed612eba` |
| 分支 | `main` |
| diff 统计 | 2 文件，+72 / −3 |
| 文件 1 | `_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/service.py`（+22 / −3） |
| 文件 2 | `_tmp-ncm2-stage2d/ncm2/tests/test_ingest_archive.py`（+50 / −0） |

### 4.2 R5 台账/日志笔（本笔，提交后以远端 `main` 链为准）

| 项 | 值 |
|---|---|
| 完整 SHA | 本提交在 `main` 链上的 SHA（文档不内写自身提交 SHA，避免自指不一致；以 `git log` / 远端提交为准） |
| 父提交 SHA | `db53bbbc680aed4d84808b0f9e51a7f1cb9b571a` |
| 分支 | `main` |
| 归档文件 | 本说明 + 7 份分组 / 实测日志（`stage2d-impl_D7-IN-2R5_*`） |

## 五、明确局限、未接通项与挂账（不冒充已完成，挂账不销账）

- **Windows 夹具差异待裁定**：`test_rejected_members_produce_no_rows` 在 Windows
  因 stdlib zipfile 反斜杠规范化而失败；防护函数本身无缺口，但夹具跨平台适配方案
  需独立复核裁定后再动测试。该用例在 Linux 仍通过。
- **Windows 分组覆盖不全**：base / Qt / UI / D6-D 未在 Windows 运行；Windows 仅
  覆盖归档定向与本轮新增清理用例，不构成全量跨平台验证通过。
- **流式实际累计超限端到端触发限制**：与 R1/R2/R3/R4 台账一致——标准库解压层对
  元数据大小 / CRC 做一致性校验，声明大小与实际不符的包先在解压层被拒；流式累计超限
  由 `_stream_extract` 单元层直接证明。
- RAR / 7z / tar / gz 解压未接通；外部解压后端未纳入隔离 / 限额 / 穿越审计；本轮未
  接入任何未经审计的外部解压后端。
- 生产可信链仍受挂账①阻断 fail-closed；TOCTOU 沿用已知局限；强杀进程后临时目录残留
  未覆盖；清理失败清单目前仅留痕于内存实例，未持久化到恢复队列（后续恢复处理专题）。
- **挂账延续**：D5 十项挂账、D3 未验证项（OI-4/5/6 等）、D7 UV-1～UV-10 继续保留，
  本批未销账；未连接真实云盘、未写正式库、未恢复小蓝 S4、未触碰缤纷云。

## 六、结论

本批完成 R5 临时目录清理失败留痕收口（清理异常记录路径 / 异常 / 任务标识，不冒充成功、
不误报入库成功、不改变超限整包不入库语义）与 Windows 本机定向实测（7 例 PASSED）；
Linux 全分组回归绿。**Windows 归档全量存在 1 例既有夹具跨平台差异失败（待复核裁定），
Qt/UI/base/D6-D 未在 Windows 运行**；本批不代表 D7-IN-2 验收通过，不代表跨平台全量
验证通过，也不代表 D7 正式可用。等待 ChatGPT 再次独立复核；复核通过前不进入 D7-IN-3，
不开展云端业务、章节解析、版本归并或其他 D7 子任务。
