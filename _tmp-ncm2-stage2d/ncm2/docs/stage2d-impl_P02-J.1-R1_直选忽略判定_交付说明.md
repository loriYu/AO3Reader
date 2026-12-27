# P02-J.1-R1 · 补齐直选入口忽略判定交付说明

> 基线：NCM2 `1ad27bc33e125ce7958f1749cd89387e32676454`（= `origin/main`，开工前工作区干净）。
> NCM1 固定审计基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207）。
> 性质：对 P02-J.1 已迁入忽略清单的收口修复——补齐用户直接选择文件/目录时的忽略判定。不扩范围、不新增忽略名、不启动下一批。
> 状态：停在待 ChatGPT 独立复核。未连正式库 / 正式资料目录 / 真实云端，缤纷 S3 继续暂停。

## 一、已确认问题

P02-J.1 落地后 `IngestService.import_paths()` 三条链路中：

- 文件夹递归分支：子项经 `is_ignored_path()`，已接入；
- ZIP 内部条目：经既有安全校验后 `is_ignored_member()`，已接入；
- **直接选择单个文件的分支**：直接 `_classify(resolved, ...)`，未做忽略判断。

因此用户直选 `Thumbs.db`、`desktop.ini`、`.DS_Store` 等文件时，仍可能进入分类或 unsupported 结果；直选忽略目录也未在入口处整体跳过。

## 二、最小修复

`import_paths()` 在既有 `_safe_resolve`（路径守卫 + 符号链接拒绝）通过之后、进入文件/目录分支之前，统一判断：

```
if is_ignored_path(resolved):
    continue
```

- 命中即跳过：不进 `_classify`，不进 imported、unsupported、failed 任一分类。
- 保留既有守卫与符号链接检查顺序，未为忽略规则提前绕过 `_safe_resolve`。
- 直选六项忽略文件全部跳过；直选位于忽略目录内的文件按路径组件命中跳过；直选忽略目录本身整棵不扫描。
- 普通 TXT、普通 ZIP、相似但不命中的文件行为不变。
- 规则未改：仍为 NCM1 固定六项，未增加任何忽略名称。

## 三、本批实际改动

### 3.1 源码

- `src/ncm2/library/ingest/service.py`：在 `_safe_resolve` 成功后、分支判断前补统一 `is_ignored_path(resolved)` 跳过判定（+4 行）。

### 3.2 测试

- `tests/test_ingest_ignore_j1.py` 新增 5 例（文件累计 16 例）：
  1. 直选三个忽略文件逐项跳过，不进 imported/unsupported/failed；
  2. 忽略目录内文件直选跳过，不入库；
  3. 忽略目录本身直选，内部文件不扫描；
  4. 普通 TXT 直选正常导入；
  5. 普通 ZIP 直选仍走 ZIP 导入流程。
- 全部使用隔离 SQLite + 临时目录 + 真实 `IngestService`，未 mock `_classify` 或导入服务。

### 3.3 明确未改

- 不改 ZIP 安全逻辑、DB Schema、ORM、Writer、Gateway、Cloud；不新增规则持久化或 UI；不重开其他批次、不启动下一批。
- 未削弱授权、审计、锁、路径守卫、ZIP 安全校验与 fail-closed。

## 四、测试与证据

### 4.1 覆盖对照任务书第三节

| # | 要求覆盖项 | 对应用例 | 结果 |
|---|---|---|---|
| 1 | 六项忽略文件作为直选输入均不进入 imported/unsupported/failed | `test_direct_ignored_files_skipped` | 通过 |
| 2 | 忽略目录内文件作为直选输入不得入库 | `test_direct_file_inside_ignored_dir_skipped` | 通过 |
| 3 | 忽略目录本身作为直选输入不扫描内部文件 | `test_direct_ignored_dir_not_scanned` | 通过 |
| 4 | 普通 TXT 直选仍正常导入 | `test_direct_normal_txt_still_imported` | 通过 |
| 5 | 普通 ZIP 直选仍走 ZIP 导入流程 | `test_direct_normal_zip_still_imported` | 通过 |

### 4.2 真实测试结果（Linux）

- **Linux 定向**：134 passed, 1 warning（本批新增 5 例 + 既有导入定向套件）。见 `stage2d-impl_P02-J.1-R1_直选忽略判定_Linux定向_result.txt`。
- **Linux 全量**：1658 passed, 2 skipped, 0 failed（基线 1653 + 本批 5）。见 `stage2d-impl_P02-J.1-R1_直选忽略判定_full_regression.txt`。
- **Windows / NTFS**：**未运行**，见 `stage2d-impl_P02-J.1-R1_直选忽略判定_windows_未运行记录.txt`；Linux 结果不替代 Windows 验证。
- 全量首轮调度器并发时序用例偶发失败，已定位为既有 flaky（未触碰 scheduler/task 模块、基线 worktree 通过、清缓存后复跑通过），复跑全量 0 failed；过程如实记录于全量结果文件。

## 五、交付链记录

- 基线 HEAD：`1ad27bc33e125ce7958f1749cd89387e32676454`（= `origin/main`）。
- 源码 / 测试 / 台账提交：`2d2cdcec712fadb7cb3a9cf993964dcdf57a5275`（父 = 基线 `1ad27bc3`）。
- Raw 指纹核验记录提交：`34778e37e009a9638b419ea0eecba218d80bf16a`（父 = 台账提交 `2d2cdce`）。
- 收口笔：本说明回填交付链 SHA，无业务改动；最终 HEAD 以 `git rev-parse HEAD` / `git rev-parse origin/main` 为准。
- Raw 核验见 `stage2d-impl_P02-J.1-R1_直选忽略判定_Raw指纹核验记录.md`。
- 父子关系：`1ad27bc3（基线）→ 2d2cdce（源码/测试/台账）→ 34778e3（Raw 记录）→ 收口笔（本说明回填）`。
