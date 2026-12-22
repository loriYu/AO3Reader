# D7-IN-2 R6 最终收尾 交付说明（待独立复核，未验收）

> 批次性质：R1/R2/R3/R4/R5 修复已完成独立源码复核，本轮只处理任务书三项：
> ① 修复 Windows ZIP 安全测试夹具（手工构造原始字节保留反斜杠，三类拒绝保留，
> Linux/Windows 同一样本）；② 修复清理失败留痕在提前返回路径丢失的问题；
> ③ 核实并更正 R5 台账 diff 统计。不重做已通过的 R1–R5，不进入 D7-IN-3。
> 安全边界：本轮仅读写隔离临时目录与隔离 SQLite；不连真实云盘、不写正式库、
> 不恢复小蓝 S4、不触碰缤纷云、不执行正式迁移 / 上传 / 删除 / 覆盖；未修改
> D5/D6 已批准的授权与安全机制；生产可信链仍按挂账① fail-closed。

## 一、任务书三项对照

### 1. R6-1 Windows ZIP 安全测试夹具（`tests/test_ingest_archive.py`）

| # | 任务书要求 | 现状 / 实现 |
|---|---|---|
| 1.1 | 不得删除反斜杠拒绝测试 | 保留 `test_rejected_members_produce_no_rows` 反斜杠断言；函数级单测另补 `validate_member_name("a\\b.txt")[0] is None` |
| 1.2 | 不得放宽 `validate_member_name()` | 未改动 safety 判定规则；穿越 / 绝对路径 / 反斜杠 / 盘符 / UNC / NUL / 非法字符拒绝分支全部保留 |
| 1.3 | 不得把 `a\b.txt` 改成合法路径后仍声称测了反斜杠拒绝 | 样本仍为 `"a\\b.txt"`；未改为正斜杠合法路径 |
| 1.4 | 手工构造原始 ZIP 字节，中央目录与本地文件头条目名真实含反斜杠 | 新增 `_manual_zip_multi()`：`struct` 打包本地头 / 中央目录 / EOCD，条目名原样 `encode` 写入，不经 `zipfile.writestr` 分隔符规范化 |
| 1.5 | 保留父目录穿越、绝对路径、反斜杠三类拒绝验证 | 断言三类理由分别留痕：`父目录穿越` / `绝对路径` / `反斜杠` |
| 1.6 | Linux、Windows 共用同一份原始恶意 ZIP 样本 | 同一 `_manual_zip_multi(members)` 字节；Linux 41 项、Windows archive 41 项均通过 |

**根因定位（R6 相对 R5 的演进，历史结论并存）**：R5 台账 §4.2 当时定性为
"写入侧规范化"；R6 读取标准库源码进一步核验为**读取侧**规范化——`ZipInfo.filename`
经 `_sanitize_filename()` 在 Windows 把 `os.sep`/`os.altsep` 替换为 `/`，而
`ZipInfo.orig_filename` 保留中央目录解码原始名。手工写字节无法在读回后把反斜杠
保留到 `filename`。

**配套修复（`zip_extractor.py`，539c133）**：条目名安全校验改用 `orig_filename`
（`filename` 兜底），使反斜杠 / 穿越 / 绝对路径判定基于归档原始名。该改动不放宽
拒绝规则，仅修正读取通道，避免清洗后的规范化名在 Windows 绕过反斜杠拒绝。

### 2. R6-2 清理失败留痕提前返回路径收口（`src/ncm2/library/ingest/service.py`）

| # | 任务书要求 | 现状 / 实现 |
|---|---|---|
| 2.1 | 统一返回列表构造方式 | `_ingest_archive()` 局部 `results: list[IngestItemResult] = []`；四条返回路径全部返回同一 `results` 引用 |
| 2.2 | finally 追加的清理失败记录不得丢失 | ArchiveError 分支（439 行）、限额中止分支（457 行）、正常分支（482 行）、外层 `except Exception` 分支（488 行）均 `return results`；finally 向同一 `results` 追加清理失败条目（503 行），不再被独立新列表丢弃 |
| 2.3 | 不改变原有归档失败 / 超限不入库 / 条目失败语义 | 状态与 reason 文案未改动；超限整包不入库、条目级失败转 `STATE_FAILED`、安全拒绝转 `STATE_UNSUPPORTED` 语义不变 |
| 2.4 | 不把清理失败误报为已清理成功 | 清理失败以 `STATE_FAILED` 留痕，reason 前缀「临时目录清理失败（未误报入库成功）」；`cleanup_failures` 实例清单保留 |
| 2.5 | 保留 cleanup_failures 实例清单 | `self.cleanup_failures` 字段保留，记录 `task_id` / `path` / `label` / `error` |

### 3. R6-3 台账 diff 统计更正（不改写已提交历史 commit）

以 `git show --numstat` 实测为准（历史 commit 内容未回写，仅在本说明更正口径）：

| R5 提交 | 类型 | 实测 numstat | 文件明细 |
|---|---|---|---|
| `db53bbbc680aed4d84808b0f9e51a7f1cb9b571a`（父 `1f0892a4`） | 源码/测试笔 | **2 文件，+72 / −3** | `service.py` +22/−3；`test_ingest_archive.py` +50/−0 |
| `e9d6acd84c2863e48b98d10fad4ae403545b52be`（父 `db53bbb`） | 台账/日志笔 | **8 文件，+416 / −0** | 7 份 `R5_*_result.txt` + 1 份 R5 交付说明 md，全部纯新增 |

更正说明：R5 台账笔 GitHub 页面显示 8 文件、+416；原交付记录曾误写为 +134。
据 numstat 实测更正为 **8 文件 +416/−0**；历史 commit 不覆盖、不改写。

## 二、R6 源码 / 测试提交清单（已推送远端 `main`）

| 提交 | 父提交 SHA | diff 统计 | 文件明细 |
|---|---|---|---|
| `12cb865743b3ea20f007f376613ac6ae8e660cf1` | `e9d6acd84c2863e48b98d10fad4ae403545b52be` | 2 文件，+92 / −5 | `service.py` +6/−4；`test_ingest_archive.py` +86/−1 |
| `539c1331915e943389a67fa271aae78ee04fe268` | `12cb865743b3ea20f007f376613ac6ae8e660cf1` | 2 文件，+7 / −1 | `zip_extractor.py` +6/−1；`test_ingest_archive.py` +1/0 |
| R6 台账/日志笔（本笔） | `539c1331915e943389a67fa271aae78ee04fe268` | 本笔提交后以 `git log` / 远端为准 | 本说明 + 7 份 `R6_*_result.txt` |

R6 源码/测试累计（相对 R5 台账笔 `e9d6acd`）：3 文件，+99 / −6
（`zip_extractor.py` +6/−1、`service.py` +6/−4、`test_ingest_archive.py` +87/−1）。

分支：`main`。

## 三、R6 新增 / 改动测试（`tests/test_ingest_archive.py`）

| 用例 | 类型 | 覆盖点 | Linux vm | Windows 本机 |
|---|---|---|---|---|
| `test_rejected_members_produce_no_rows`（改造） | 端到端 | 手工字节包三类拒绝（穿越 / 绝对路径 / 反斜杠），无 BookRow / BookFileRow | passed | PASSED |
| `test_corrupt_archive_cleanup_failure_recorded`（新增） | 端到端 | 损坏 ZIP（`b"bad"`）+ rmtree 抛 OSError；调用方结果含归档失败与清理失败记录，`cleanup_failures` 1 条，无 rows | passed | PASSED |
| `test_unexpected_exception_cleanup_failure_recorded`（新增） | 端到端 | monkeypatch `extract_zip` 抛 `RuntimeError` 走外层 Exception 分支 + rmtree 失败；结果含异常失败与清理失败记录，无 rows | passed | PASSED |
| `test_safety_rejects_traversal_absolute_illegal`（补强） | 函数级 | 补 `validate_member_name("a\\b.txt")[0] is None` 反斜杠直接断言 | passed | passed |
| `_manual_zip_multi`（构造器） | 夹具 | 多条目手工字节，条目名原样保留，Linux/Windows 共用 | —— | —— |

## 四、分组回归读数（本轮真实运行）

### 4.1 Linux（vm，Python 3.12.11，隔离临时库 / 隔离目录）

原始日志见同目录 `stage2d-impl_D7-IN-2R6_*_result.txt`。

| 分组 | 实际数量 / 通过 / 失败 / 跳过 |
|---|---|
| 编译 / 导入 | `IMPORT_OK` 75 modules，0 失败 |
| ingest 定向（pipeline 28 + archive 41） | 69 passed，0 failed，0 skipped |
| 非 UI base（排除 Qt / UI / D6-D 独立进程组） | 621 passed，0 failed，0 skipped |
| Qt 三路径独立进程（`test_d5_three_paths_chain.py`） | 19 passed，0 failed，0 skipped |
| UI 三文件独立进程 | 8 + 5 + 12 = 25 passed，0 failed，0 skipped |
| D6-D 三文件独立进程 | 15 + 7 + 13 = 35 passed，0 failed，0 skipped |

### 4.2 Windows 本机（Python 3.13.16，Windows 11 专业版 Build 22000，AMD64）

| 分组 | 读数 |
|---|---|
| 归档全量（`test_ingest_archive.py`） | **41 passed, 0 failed, 0 skipped**，1 warning（退出码 0） |
| R6/R5 定向 10 例（显式节点） | 10 passed，0 failed |
| pipeline（`test_ingest_pipeline.py`） | 26 passed，**2 failed**（软链两例 1314 setup 特权失败，见下） |
| base / Qt / UI / D6-D | 未在 Windows 运行（隔离副本未装 PySide6；本轮范围外），**不得视为 Windows 已验证通过** |

### 4.3 Windows pipeline 两例失败定性（如实标注，不记为通过）

- 失败用例：`test_symlink_file_to_outside_root_rejected`、`test_symlink_dir_to_outside_not_recursed`。
- 失败位置：测试夹具 setup 阶段 `Path.symlink_to` / `os.symlink`，被测解压 / 入库逻辑尚未执行。
- 异常：`OSError: [WinError 1314] 客户端没有所需的特权`。探针复跑同样 1314。
- 定性：当前 Windows 进程缺少 `SeCreateSymbolicLinkPrivilege`（需管理员 / 开发者模式）；
  与本轮 `orig_filename` 改动无关。软链拒绝 / 不递归外部目录逻辑在 Linux 由 pipeline 28
  例全绿覆盖；Windows 端到端软链用例需在具备软链特权的环境复跑。

## 五、明确局限、未接通项与挂账（不冒充已完成，挂账不销账）

- **Windows 软链用例环境特权受限**：两例在 1314 特权下未执行到被测逻辑；需具备软链
  特权的 Windows 环境复跑。本轮未为通过测试跳过或放宽软链拒绝判定。
- **Windows 分组覆盖不全**：base / Qt / UI / D6-D 未在 Windows 运行；Windows 仅覆盖
  归档全量与本轮定向用例，不构成全量跨平台验证通过。
- **流式实际累计超限端到端触发限制**：与 R1/R2/R3/R4/R5 台账一致——标准库解压层对
  元数据大小 / CRC 做一致性校验，声明大小与实际不符的包先在解压层被拒；流式累计超限
  由 `_stream_extract` 单元层直接证明。
- RAR / 7z / tar / gz 解压未接通；外部解压后端未纳入隔离 / 限额 / 穿越审计；本轮未
  接入任何未经审计的外部解压后端。
- 生产可信链仍受挂账①阻断 fail-closed；TOCTOU 沿用已知局限；强杀进程后临时目录残留
  未覆盖；清理失败清单目前仅留痕于内存实例，未持久化到恢复队列（后续恢复处理专题）。
- **挂账延续**：D5 十项挂账、D3 未验证项（OI-4/5/6 等）、D7 UV-1～UV-10 继续保留，
  本批未销账；未连接真实云盘、未写正式库、未恢复小蓝 S4、未触碰缤纷云。

## 六、结论

本批完成 R6 三项：手工反斜杠恶意 ZIP 夹具（三类拒绝保留，Linux/Windows 同一样本）、
清理失败留痕提前返回路径收口（四条路径返回同一 `results`，清理失败记录不丢失）、
R5 diff 统计更正（源码笔 2 文件 +72/−3；台账笔 8 文件 +416/−0，原 +134 系误记）。
Linux 全分组回归绿；Windows 归档全量 41 passed / 0 failed，定向 10 例 PASSED；
Windows pipeline 两软链例因 1314 特权在 setup 失败，未记为通过。

**本批不代表 D7-IN-2 验收通过，不代表跨平台全量验证通过，也不代表 D7 正式可用。**
等待 ChatGPT 再次独立复核；复核通过前不进入 D7-IN-3，不开展云端业务、章节解析、
版本归并或其他 D7 子任务。
