# NCM2 A26 历史标题标签恢复 · 交付台账

> 任务编号：NCM2-TAG-RECOVERY-INV（调查批次）/ NCM2-TAG-RECOVERY-R1（生产只读服务批次）
> 仓库：https://github.com/loriYu/AO3Reader
> NCM1 固定参考 SHA：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
> NCM2 调查批次开工基线 HEAD：`3d5316b025523d462c7ca42029e856a6e3640e42`
> 调查批次复核补证前 HEAD：`fca9cdcbb37c01081516bb4c3574fcfed3ad799b`
> **R1 开工基线 HEAD：`d91b14f8e119fcbc21f4fe1345712a6fe2ef18b8`（= `origin/main`，0 ahead / 0 behind）**
> 性质：调查批次为**只读调查 / 可恢复性盘点**；R1 为**生产只读候选提取 / 书籍关联 / 只读预览**，两批均不实现回填、不写正式库、不连正式资料目录、不操作云端。

## 0. 批次总览

| 批次 | 范围 | 状态 | 主报告 |
| --- | --- | --- | --- |
| 调查批次（TR-1…TR-5） | 只读调查、可恢复性盘点、隔离模拟测试 | 已交付，待独立复核 | 本台账 §1–§9 |
| R1（本轮） | 生产只读候选提取、书籍关联、只读预览（服务层，无 UI、未回填） | 已交付，待独立复核 | 本台账 §10 |

## 1. 基线与同步状态

| 项 | 值 |
| --- | --- |
| 起点基线 | `3d5316b025523d462c7ca42029e856a6e3640e42`，与 `origin/main` 一致；开工前 `fetch origin`，0 ahead / 0 behind，工作区干净 |
| 复核补证基线 | `fca9cdcbb37c01081516bb4c3574fcfed3ad799b`，与 `origin/main` 一致；补证前 0 ahead / 0 behind，未覆盖或回退他人提交 |
| 远端核对 | 未覆盖或回退他人提交；本轮 tracked 改动为 1 份调查报告 + 1 份隔离测试 + 2 份矩阵回填（补证口径） |
| 工作区 | `__pycache__/`、`dev/`、`logs/`、`.pytest_cache` 为未跟踪本地产物，未入库 |

## 2. 提交链

线性链、无合并提交（`git rev-list --merges` 为空）；父子关系逐笔核对如下：

| 序号 | 提交 SHA | 父提交 | 说明 |
| --- | --- | --- | --- |
| TR-1 | `57d5f81efd705b8dda10d7b79a3d9b4bcb96f8e9` | `3d5316b025523d462c7ca42029e856a6e3640e42` | docs(ncm2-a26-inv): 历史标题标签恢复只读调查报告 + 隔离测试 + 矩阵回填 |
| TR-2 | `ae70eb133f939b386582130cb8a7d6c6b7d1a88f` | `57d5f81efd705b8dda10d7b79a3d9b4bcb96f8e9` | docs(ncm2-a26-inv): 台账收口（提交链 / 指纹 / Raw 核验结论回填） |
| TR-2b | `ae27250ec787d229073ef188bf747f6cd836bda9` | `ae70eb133f939b386582130cb8a7d6c6b7d1a88f` | docs(ncm2-a26-inv): 回填台账收口提交 SHA |
| TR-3 | `01213056df42a07d1c8e409da0f60dea3a55ab7e` | `ae27250ec787d229073ef188bf747f6cd836bda9` | docs(ncm2-a26-inv): Windows 补测结果并入报告与台账（新增 Windows 实测记录文件） |
| TR-3b | `fca9cdcbb37c01081516bb4c3574fcfed3ad799b` | `01213056df42a07d1c8e409da0f60dea3a55ab7e` | docs(ncm2-a26-inv): 台账收口（TR-3 提交链 / 指纹 / Raw 核验结论回填） |
| TR-4 | `c18931dc63d0f1d7f393da32081de33c50ebca6b` | `fca9cdcbb37c01081516bb4c3574fcfed3ad799b` | docs(ncm2-a26-inv): 复核补证——NCM1/NCM2 源码证据段、隔离测试边界修正与补例、矩阵口径回填 |
| TR-5 | _本收口笔，SHA 见 git log_ | `c18931dc63d0f1d7f393da32081de33c50ebca6b` | docs(ncm2-a26-inv): 台账收口（提交链 / 指纹 / Raw 核验结论回填） |

> 复核前历史链（TR-1 → TR-3b）与 `git log` 逐笔一致，无未列出的中间提交、无断裂。

## 3. 修改文件清单

### 3.1 业务源码

**本批无业务源码改动**。未新增生产模块、未改表结构、未接入任何回填链路。

### 3.2 隔离测试（TR-1 / TR-4 补证）

- `tests/test_ncm2_tag_recovery_investigation.py`：临时 SQLite + 临时夹具；10 例。验证候选从 `original_name` 抽取、关联 `book_id`、〈〉标签/《》书名号正反例、歧义排除、缺名不臆造、首尾空白与换行逐字节保留、预览不改变库内 title/author/summary/tags、多文件多版本旧版标签不错挂当前版。函数为测试内自包含模拟，未接生产服务。

### 3.3 文档（TR-1 / TR-3 / TR-4 补证）

- `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md`：主调查报告。TR-4 补证：NCM1 固定 SHA 实际源码段与行号（§1.4.1–1.4.3）、NCM2 生产源码现状与骨架/已接通区分（§1.4.4）、括号口径由误写 11 种更正为实测 9 种、隔离测试边界与 10 例清单、版本基线口径、词表自动分类未实现说明。
- `docs/NCM2.0_新旧功能映射表.md`：C 部分 A26 条目（S4，调查盘点完成、回填链路未迁入）；TR-4 补注隔离测试 10 例纯模拟、词表自动分类未实现、9 种括号核实。
- `docs/NCM2.0_第二阶段专题覆盖矩阵.md`：§07 第 7 条历史标题标签恢复（A26）；TR-4 同步补注隔离口径与 9 种括号核实。
- `docs/stage2d-impl_A26_历史标签恢复_windows_实测_result.txt`（TR-3 新增，本轮未改）：Windows 本地 PC 补测记录（环境指纹、分组命令、209 passed / 2 failed 符号链接特权 / 1 warning / 未覆盖项）。

## 4. 文件指纹（提交前本地口径，TR-4 工作区值）

| 文件 | blob SHA1 | 字节 | SHA-256 前 16 | 备注 |
| --- | --- | --- | --- | --- |
| `tests/test_ncm2_tag_recovery_investigation.py` | `1aa476e1d8de53886631c74163984a5a0ef2a72b` | 13627 | `5c9d53289f1174bc` | TR-4 补例后版本 |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `083ae95d5c646183b7c2c0066998992f41376aa4` | 35546 | `272b7474e8424170` | TR-4 补证段 |
| `docs/NCM2.0_新旧功能映射表.md` | `507b449ce076594ef3ced0e50b62e53f5216deff` | 50057 | `6cd49e0936a5448a` | TR-4 口径补注 |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `90327745cbb43fcd73c8f82e645459b6b8ddd715` | 36469 | `f7d3b3d909b0516c` | TR-4 口径补注 |
| `docs/stage2d-impl_A26_历史标签恢复_windows_实测_result.txt` | `96475a288724227dec5f43c661f26026f5732cce` | 3112 | `f15d59036d47d1e1` | TR-3 新增，本轮未改 |

> 台账自身 blob 随收口笔变化，按自指口径不列入指纹表。TR-4 提交后 blob 以 `git hash-object` 与 Raw 核验为准；TR-5 收口回填。

## 5. 测试结果

### 5.1 本批隔离测试（TR-4 补证，Linux 云主机 vm）

- 命令：`PYTHONPATH=src QT_QPA_PLATFORM=offscreen pytest tests/test_ncm2_tag_recovery_investigation.py -q`
- 结果：**10 passed**。

### 5.2 定向回归

- 命令：`PYTHONPATH=src QT_QPA_PLATFORM=offscreen pytest tests/test_writer_metadata.py tests/test_writer_batch_scope.py tests/test_writer_batch_task.py tests/test_writer_preview_consistency.py tests/test_ingest_innext_a.py tests/test_ingest_pipeline.py tests/test_ncm2_tag_recovery_investigation.py -q`
- 结果：**108 passed**。

### 5.3 全量回归

- 命令：`PYTHONPATH=src QT_QPA_PLATFORM=offscreen pytest tests/ -q`
- 结果：**1461 passed, 2 skipped, 0 failed**（复核前 Linux 基线 1458 passed + TR-4 新增 3 例；2 skipped 为 Windows 专用用例；无回归）。104 条 warning 为既有 zipfile 重复名夹具告警，非断言失败。

### 5.4 环境与跨平台结果

**Linux（云主机 vm）**
- 环境：Debian/Ubuntu Linux x86_64；Python 3.12.11；pytest 9.2.0；`QT_QPA_PLATFORM=offscreen`；`PYTHONPATH=src`。
- 隔离 10 passed；定向 108 passed；全量 **1461 passed, 2 skipped, 0 failed**。

**Windows（KEFIRA 本地 PC，2026-12-26 12:10 +0800 补测，历史结果保留不改写）**
- 环境：Windows-11 10.0.22000 AMD64；Python 3.13.16；pytest 9.2.0；SQLAlchemy 2.1.10；**PySide6 未安装**。
- 副本：本地 git clone `origin main @ ae27250`，未改动源码/测试/文档。
- 实跑子集：A26 隔离测试 **7 passed**；writer/ingest/database/schema/归档后端子集合计 **202 passed**；整体 **209 passed, 2 failed, 1 warning**。
- 2 个 failed：`test_ingest_pipeline.py::test_symlink_file_to_outside_root_rejected`、`test_symlink_dir_to_outside_not_recursed`，setup 阶段建符号链接失败，`OSError WinError 1314`（无 `SeCreateSymbolicLinkPrivilege`，需管理员/开发者模式），**非业务断言失败、非本批代码回归**；拒绝逃逸/不递归逻辑在 Linux 已验证。
- 1 warning：`test_duplicate_exact_name_rejected` zipfile 重复名夹具告警，历史既有。
- **未覆盖**：Qt/UI/D6-D 独立进程组、base 全量（PySide6 未装，不擅自安装）；Linux 全量结果仅对 Linux 环境负责。明细见 `stage2d-impl_A26_历史标签恢复_windows_实测_result.txt`。
- 版本关系：Windows 补测基线 `ae27250`，最终收口 `fca9cdc`；两笔之间被测业务源码与测试文件 blob 一致，本轮 TR-4 在 `fca9cdc` 之上继续，测试文件为补例后版本。

## 6. 调查结论要点（详见主报告）

1. 被剥的民间写法标签（CP 向/H1/缓读/高效文/重填文）未落入 NCM1 任何业务字段；本机最稳定线索为 `book_files.original_name`，其次归档旧名、历史备份为待核实来源。NCM1 固定 SHA 实测 **9 种**成对括号，未命中词表的括号内容不落任何业务字段（报告 §1.4.1–1.4.3）。
2. 本环境不可达正式库 / 归档库 / 历史备份，**真实恢复率与各类标签数量未实测**，相关判断为【未验证假设】。
3. 词表内版本/状态/质量词本就留有 `tags` / 文件行痕迹；民间写法一律人工确认；书名号《》内与长句/含标点括号为歧义，不自动提取；〈〉在 NCM1 是标签括号，不是书名号。
4. NCM2 侧 writer + gateway 的预览/留痕/撤销生产骨架已接通，可供下一阶段复用；标签候选提取、关联、预览回填链路尚未接入，词表命中自动分类未实现。下一阶段回填只写 `summary` 首行，`title`/`author` 不动；过授权、审计、写入保护；与 A25 广告闭环相互独立。

## 7. 边界与挂账

- 未实施：候选提取生产链路、关联视图、预览 UI、人工确认、受控回填、撤销链路；旧资料重扫、清洗预览写回、单本/批量清洗（A25 C2–C5）；简介重抽、书尾垃圾行、命名清理、byline/titleclean。
- 未连接正式库 / 正式资料目录 / 云端；未修改任何书籍标题、作者、简介、文件名；未移动/重命名/删除/覆盖文件；未改动 NCM1 资料。
- 挂账待后续：正式库只读全量统计、归档条目名核对、历史备份可用性核实、民间标签含义与词表补充、多来源冲突比对、多版本错挂风险核对。

## 8. Raw 逐字节核验

### 8.1 TR-1（`57d5f81efd705b8dda10d7b79a3d9b4bcb96f8e9`）

当时从 `raw.githubusercontent.com` 下载核验 4 件非台账文件：

| 文件 | HTTP | Content-Length | 下载字节 | 本地字节 | SHA-256 | 结论 |
| --- | --- | --- | --- | --- | --- | --- |
| `tests/test_ncm2_tag_recovery_investigation.py` | 200 | 8531 | 8531 | 8531 | 一致 | PASS |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | 200 | 23144 | 23144 | 23144 | 一致 | PASS（TR-1 版本，TR-3 已回填 Windows 结果） |
| `docs/NCM2.0_新旧功能映射表.md` | 200 | 49804 | 49804 | 49804 | 一致 | PASS |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 200 | 36251 | 36251 | 36251 | 一致 | PASS |

### 8.2 TR-3（`01213056df42a07d1c8e409da0f60dea3a55ab7e`）

| 文件 | blob SHA1 | 字节 | 下载核验 | 结论 |
| --- | --- | --- | --- | --- |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `c68ab2f37351b7375780981ebbde5fb6c193ae70` | 23913 | HTTP 200 / CL 23913 / 下载 23913 / 本地 23913 / SHA-256 一致 | PASS |
| `docs/stage2d-impl_A26_历史标签恢复_windows_实测_result.txt` | `96475a288724227dec5f43c661f26026f5732cce` | 3112 | HTTP 200 / CL 3112 / 下载 3112 / 本地 3112 / SHA-256 一致 | PASS |

**TR-3 合计 2/2 PASS，0 FAIL**；无截断、无编码转义、无远端本地不一致。

### 8.3 TR-4（`c18931dc63d0f1d7f393da32081de33c50ebca6b`）

按固定 SHA 从 `raw.githubusercontent.com` 逐件下载，比对 HTTP 200 / Content-Length / 下载字节 / 本地字节 / SHA-256 / blob：

| 文件 | blob SHA1 | 字节 | 下载核验 | 结论 |
| --- | --- | --- | --- | --- |
| `tests/test_ncm2_tag_recovery_investigation.py` | `1aa476e1d8de53886631c74163984a5a0ef2a72b` | 13627 | HTTP 200 / CL 13627 / 下载 13627 / 本地 13627 / SHA-256 一致 | PASS |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `083ae95d5c646183b7c2c0066998992f41376aa4` | 35546 | HTTP 200 / CL 35546 / 下载 35546 / 本地 35546 / SHA-256 一致 | PASS |
| `docs/NCM2.0_新旧功能映射表.md` | `507b449ce076594ef3ced0e50b62e53f5216deff` | 50057 | HTTP 200 / CL 50057 / 下载 50057 / 本地 50057 / SHA-256 一致 | PASS |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `90327745cbb43fcd73c8f82e645459b6b8ddd715` | 36469 | HTTP 200 / CL 36469 / 下载 36469 / 本地 36469 / SHA-256 一致 | PASS |
| `docs/stage2d-impl_A26_历史标签恢复_windows_实测_result.txt` | `96475a288724227dec5f43c661f26026f5732cce` | 3112 | 沿用 TR-3 已核验结论（本轮未改） | PASS |

**TR-4 合计 4/4 新增件 PASS，1 件沿用历史 PASS，0 FAIL**；无截断、无编码转义、无远端本地不一致。

> 台账自身 blob 随收口笔变化，按自指口径不列入指纹表。

## 9. 调查批次停止状态

本批到此停止，等待 ChatGPT 独立复核调查报告与源码证据。复核通过前不启动标签提取回填开发，不启动广告 C2，不扩大范围。

---

## 10. A26-R1 生产只读候选提取 / 关联 / 预览 · 交付记录

### 10.1 基线与同步状态

| 项 | 值 |
| --- | --- |
| R1 起点基线 | `d91b14f8e119fcbc21f4fe1345712a6fe2ef18b8`，与 `origin/main` 一致；开工前 `fetch origin`，0 ahead / 0 behind，工作区干净 |
| R1-R2 起点基线 | `234b0bc976904bfa7516804480e0686298f2684d`（R1 收口），与 `origin/main` 一致；0 ahead / 0 behind，工作区干净 |
| R1-R3 起点基线 | `271e6579ca3ad3de23eb5106d40150fefd1a95aa`（R1-R2 收口），与 `origin/main` 一致；0 ahead / 0 behind，工作区干净 |
| 远端核对 | 提交前再次 `fetch origin` 核对；未覆盖或回退他人提交 |
| 工作区 | `__pycache__/`、`dev/`、`logs/`、`.pytest_cache` 为未跟踪本地产物，未入库 |

### 10.2 提交链

线性链、无合并提交；R1 提交父子关系在收口笔回填（SHA 见 `git log`）：

| 序号 | 提交 SHA | 父提交 | 说明 |
| --- | --- | --- | --- |
| R1-1 | `41852f48ef8262f2da3ec4cc913e04098b22e8d2` | `d91b14f8e119fcbc21f4fe1345712a6fe2ef18b8` | feat(ncm2-a26-r1): 生产只读标签候选提取 / 书籍关联 / 只读预览服务 + 隔离测试 + 文档矩阵台账 |
| R1-2 | `234b0bc976904bfa7516804480e0686298f2684d` | `41852f48ef8262f2da3ec4cc913e04098b22e8d2` | docs(ncm2-a26-r1): 台账收口（提交链 / 指纹 / Raw 核验结论回填） |
| R1-R2-1 | `1ed8191ba3caa6e26632d76bac799639ec21edd7` | `234b0bc976904bfa7516804480e0686298f2684d` | fix(ncm2-a26-r1): 预览标签仅收 current 且非歧义候选；补版本归属过滤回归用例 |
| R1-R2-2 | `75c8a206f923699ab8b0016359c1f7f7f2bd55a3` | `1ed8191ba3caa6e26632d76bac799639ec21edd7` | docs(ncm2-a26-r1): 台账收口（R1-R2 提交链 / 指纹 / Raw 核验回填） |
| R1-R2-3 | `c611e5ce2c5095d502e2c0825ae916a5eb5f5d85` | `75c8a206f923699ab8b0016359c1f7f7f2bd55a3` | docs(ncm2-a26-r1): 回填 R1-R2-2 自身提交 SHA（收口笔自指回填，非业务改动） |
| R1-R3-1 | `e858f007b818083fbeba67e27149cf86349045b1` | `271e6579ca3ad3de23eb5106d40150fefd1a95aa` | fix(ncm2-a26-r1): 版本身份匹配指纹优先，SHA 与路径冲突时路径不覆盖指纹不一致；补冲突隔离用例 |
| R1-R3-2 | `c5a5f5fc4dae84e80c6fbb37d6e5278078b60301` | `e858f007b818083fbeba67e27149cf86349045b1` | docs(ncm2-a26-r1): 台账收口（R1-R3 提交链 / 指纹 / Raw 核验回填） |
| R1-R3-3 | `58a93995d3fd033cecdfa63a2fe126d7ad58147c` | `c5a5f5fc4dae84e80c6fbb37d6e5278078b60301` | docs(ncm2-a26-r1): 回填 R1-R3-2 自身提交 SHA（收口笔自指回填，非业务改动） |

> 调查批次历史链（TR-1…TR-5）保持不变；R1 在 `d91b14f` 之上接续，R1-R2 在 `234b0bc` 之上修复，R1-R3 在 `271e657` 之上收紧指纹匹配，与 `git log` 逐笔核对，无未列出的中间提交、无断裂。

### 10.3 修改文件清单

#### 10.3.1 业务源码

- `src/ncm2/library/tag_recovery_service.py`（新增，R1-R3 收紧匹配）：生产只读服务。纯函数 `classify_lexicon` / `extract_candidates` / `build_preview_summary`；服务类 `TagRecoveryService` 的 `preview_batch` / `preview_for_book`，版本身份核对 `_current_version` / `_resolve_version` / `_matches`。R1-R2 收紧 `preview_tags` 过滤；R1-R3 收紧 `_matches` 指纹优先：双方 SHA 都在时必须 SHA 相同才匹配，路径相同不能覆盖指纹冲突，仅一方缺 SHA 才降级路径匹配。
- `src/ncm2/library/models.py`（追加，R1-R2 补字段）：A26-R1 只读数据结构 `TagCandidate` / `TagRecoveryPreview`（新增 `preview_tags` 与 `candidates` 明细区分）/ `TagRecoveryBatchResult` 及版本归属 / 分桶 / 复核 / 预览状态常量。R1-R3 未改动。

#### 10.3.2 生产服务隔离测试

- `tests/test_tag_recovery_service.py`（新增，R1-R3 扩至 21 例）：装配真实 `Database` + 临时 SQLite 夹具，直接调用生产服务；覆盖 9 种括号正反例、《》内排除 / 〈〉保留、歧义标点、空 / 嵌套 / 重复括号、词表分桶、缺名不臆造、多文件多版本归属、多来源冲突与不错配、简介空白换行特殊字符逐字节保留、预览不改库内字段、批次容错与只读无写回记录。R1-R2 回归：历史版 / 待核实 / 歧义候选不进 `proposed_summary`；当前版无候选、历史版有候选时简介不变；当前 / 历史同标签不改归属。R1-R3 回归：双方 SHA 相同路径不同按指纹归 current；路径同 SHA 不同（current / historical 均如此）判指纹冲突归 unverified、不误判 historical；一方缺 SHA 路径同降级匹配；双方缺 SHA 路径不同 unverified。

#### 10.3.3 文档

- `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md`：追加 §10 R1 实施记录（基线 / 落点 / 规则 / 已实现·未实现·未验证 / 测试证据边界 / 边界声明）。
- `docs/NCM2.0_新旧功能映射表.md`：A26 条目状态由 S4 调查盘点更新为 S2（R1 服务层只读候选提取 / 关联 / 预览已落地并装配测试；无 UI、未回填）。
- `docs/NCM2.0_第二阶段专题覆盖矩阵.md`：§07 第 7 条同步 R1 进展与未实现 / 未验证边界。
- `docs/stage2d-impl_A26_历史标签恢复_windows_实测_result.txt`：调查批次历史 Windows 记录，本轮未改、不改写。

### 10.4 文件指纹（提交前本地口径，收口笔按最终 HEAD 重算）

| 文件 | blob SHA1 | 字节 | SHA-256 前 16 | 备注 |
| --- | --- | --- | --- | --- |
| `src/ncm2/library/tag_recovery_service.py` | `52e350ead035728d7978d84694d1512e55a53133` | 15466 | `0c6fe90f3da7b3a1` | R1-R3 收紧 `_matches` 指纹优先 |
| `src/ncm2/library/models.py` | `990a46b8ff22c12d2fd4e7375117a1691699f300` | 16070 | `ce9767aeb8b0bc00` | R1-R2 追加 `preview_tags`，本轮未改 |
| `tests/test_tag_recovery_service.py` | `7531700f76ca51be5a0535585fa6fbba334f446c` | 24401 | `cbd6842c00fa2130` | 生产服务隔离测试 21 例 |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `e82dbd64e28d5585f8bb809aa215d01603a925fb` | 46817 | `6bb9e9f26a35b7f8` | §10 R1-R3 段 |
| `docs/NCM2.0_新旧功能映射表.md` | `3625daefaa5ec3e750a24693c75cee714194a298` | 50853 | `19a3edadc70ef3c7` | A26 状态与指纹优先口径 |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `1105b7a80fca1982691a050c06227806834dcaec` | 37294 | `2f034135dbd1f897` | §07 第 7 条更新 |

> 台账自身 blob 随收口笔变化，按自指口径不列入指纹表。上表带 `_收口回填_` 的文件按 R1-R3-1 最终提交口径重算 blob / 字节 / SHA-256 并在 §10.6.3 回填；`models.py` 本轮未改，blob 沿用 R1-R2 已核验值。

### 10.5 测试结果

**Linux（云主机 vm）**
- 环境：Debian/Ubuntu Linux x86_64；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.10；`QT_QPA_PLATFORM=offscreen`；`PYTHONPATH=src`。
- 定向命令：`PYTHONPATH=src QT_QPA_PLATFORM=offscreen pytest tests/test_tag_recovery_service.py -q` → **21 passed**。
- 全量命令：`PYTHONPATH=src QT_QPA_PLATFORM=offscreen pytest tests/ -q` → **1482 passed, 2 skipped, 0 failed**（R1-R2 基线 1477 + R1-R3 新增 5；2 skipped 为 Windows 专用用例；104 条 warning 为既有 zipfile 重复名夹具告警，非断言失败）。

**Windows（KEFIRA 本地 PC）**
- R1-R3 生产服务测试本轮**未在 Windows 复跑**；Linux 结果仅对 Linux 环境负责，不用 Linux 冒充 Windows 通过。
- 调查批次历史 Windows 记录（209 passed / 2 failed 符号链接特权 WinError 1314 / 1 warning）保留不改写，明细见 `stage2d-impl_A26_历史标签恢复_windows_实测_result.txt`。

**未覆盖**：Qt/UI 独立进程组、base 全量未在 Windows 复跑；真实库 / 归档 / 备份不可达，真实恢复率与各类标签数量未实测；R1-R3 未接预览 UI、人工确认、回填与撤销调用。

### 10.6 Raw 逐字节核验

#### 10.6.1 R1-1（`41852f48ef8262f2da3ec4cc913e04098b22e8d2`，历史核验保留）

按 R1-1 从 `raw.githubusercontent.com` 逐件下载，比对 HTTP 200 / Content-Length / 下载字节 / 本地字节 / SHA-256 / blob：

| 文件 | blob SHA1 | 字节 | 下载核验 | 结论 |
| --- | --- | --- | --- | --- |
| `src/ncm2/library/tag_recovery_service.py` | `678915b491c8f4a2cc114b2af01a3c9106800f24` | 14531 | HTTP 200 / CL 14531 / 下载 14531 / 本地 14531 / SHA-256 一致 | PASS |
| `src/ncm2/library/models.py` | `16ee0a369e199f12e2e57712c30582c809395a27` | 15501 | HTTP 200 / CL 15501 / 下载 15501 / 本地 15501 / SHA-256 一致 | PASS |
| `tests/test_tag_recovery_service.py` | `bfe5e9c40f5060ef1ad47b96d22e8e165e55ede5` | 14875 | HTTP 200 / CL 14875 / 下载 14875 / 本地 14875 / SHA-256 一致 | PASS |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `94bb3f1106348e306c4ffd2b08d505a4e1576cac` | 43322 | HTTP 200 / CL 43322 / 下载 43322 / 本地 43322 / SHA-256 一致 | PASS |
| `docs/NCM2.0_新旧功能映射表.md` | `526df96a3f85402f9db61bc3b193e55ba84e35f6` | 50490 | HTTP 200 / CL 50490 / 下载 50490 / 本地 50490 / SHA-256 一致 | PASS |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `1a8e2de3f51c8746edfc611d9de439cc27baee40` | 36940 | HTTP 200 / CL 36940 / 下载 36940 / 本地 36940 / SHA-256 一致 | PASS |

**R1-1 合计 6/6 PASS，0 FAIL**；无截断、无编码转义、无远端本地不一致。台账自身 blob 随收口笔变化，按自指口径不列入核验表。

#### 10.6.2 R1-R2（最终 HEAD 收口回填）

R1-R2 改动 `tag_recovery_service.py` / `models.py` / `test_tag_recovery_service.py` / 调查报告 / 映射表 / 矩阵，按 R1-R2-1（`1ed8191ba3caa6e26632d76bac799639ec21edd7`）从 `raw.githubusercontent.com` 逐件下载核验：

| 文件 | blob SHA1 | 字节 | 下载核验 | 结论 |
| --- | --- | --- | --- | --- |
| `src/ncm2/library/tag_recovery_service.py` | `b8c27ffff6170ad089c7c0c02986ca5a55157628` | 14825 | HTTP 200 / CL 14825 / 下载 14825 / 本地 14825 / SHA-256 `a6c74483…b8b8d366d` 一致 | PASS |
| `src/ncm2/library/models.py` | `990a46b8ff22c12d2fd4e7375117a1691699f300` | 16070 | HTTP 200 / CL 16070 / 下载 16070 / 本地 16070 / SHA-256 `ce9767ae…87d4ad2` 一致 | PASS |
| `tests/test_tag_recovery_service.py` | `0efeb5b308f573a4eb9a5396dc5ee47f619b058c` | 18942 | HTTP 200 / CL 18942 / 下载 18942 / 本地 18942 / SHA-256 `c93f7aec…4d5d75` 一致 | PASS |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `dd1045fc08231f85743e45216026720a851468fa` | 45254 | HTTP 200 / CL 45254 / 下载 45254 / 本地 45254 / SHA-256 `fe1f8d0b…b03865e` 一致 | PASS |
| `docs/NCM2.0_新旧功能映射表.md` | `b5d720ff7d29a9e72c14cabd153c0fd7a5da491f` | 50697 | HTTP 200 / CL 50697 / 下载 50697 / 本地 50697 / SHA-256 `c4a0c006…06cdc325` 一致 | PASS |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `5459187a8a3435072568badbdd6c8c03ae24b021` | 37141 | HTTP 200 / CL 37141 / 下载 37141 / 本地 37141 / SHA-256 `2f2d5c71…04ea3c2c` 一致 | PASS |

**R1-R2 合计 6/6 PASS，0 FAIL**；无截断、无编码转义、无远端本地不一致。台账自身 blob 随收口笔变化，按自指口径不列入核验表。

#### 10.6.3 R1-R3（最终 HEAD 收口回填）

R1-R3 改动 `tag_recovery_service.py` / `test_tag_recovery_service.py` / 调查报告 / 映射表 / 矩阵；`models.py` 本轮未改、blob 沿用 R1-R2 已核验值。按 R1-R3-1（`e858f007b818083fbeba67e27149cf86349045b1`）从 `raw.githubusercontent.com` 逐件下载核验：

| 文件 | blob SHA1 | 字节 | 下载核验 | 结论 |
| --- | --- | --- | --- | --- |
| `src/ncm2/library/tag_recovery_service.py` | `52e350ead035728d7978d84694d1512e55a53133` | 15466 | HTTP 200 / CL 15466 / 下载 15466 / 本地 15466 / SHA-256 `0c6fe90f…d6a9ed` 一致 | PASS |
| `src/ncm2/library/models.py` | `990a46b8ff22c12d2fd4e7375117a1691699f300` | 16070 | 沿用 R1-R2 已核验（本轮未改） | PASS |
| `tests/test_tag_recovery_service.py` | `7531700f76ca51be5a0535585fa6fbba334f446c` | 24401 | HTTP 200 / CL 24401 / 下载 24401 / 本地 24401 / SHA-256 `cbd6842c…14054` 一致 | PASS |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `e82dbd64e28d5585f8bb809aa215d01603a925fb` | 46817 | HTTP 200 / CL 46817 / 下载 46817 / 本地 46817 / SHA-256 `6bb9e9f2…6cc4b` 一致 | PASS |
| `docs/NCM2.0_新旧功能映射表.md` | `3625daefaa5ec3e750a24693c75cee714194a298` | 50853 | HTTP 200 / CL 50853 / 下载 50853 / 本地 50853 / SHA-256 `19a3edad…d9810` 一致 | PASS |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `1105b7a80fca1982691a050c06227806834dcaec` | 37294 | HTTP 200 / CL 37294 / 下载 37294 / 本地 37294 / SHA-256 `2f034135…9202fb` 一致 | PASS |

**R1-R3 合计 6/6 PASS，0 FAIL**；无截断、无编码转义、无远端本地不一致。台账自身 blob 随收口笔变化，按自指口径不列入核验表。

### 10.7 R1-R3 边界与挂账

- 未实施：预览 UI、人工确认 / 取消界面、受控回填（只写 summary 首行）、Writer 确认写回与撤销调用、归档旧名 / 历史备份来源、重复回填识别与堆叠防护。
- 未连接正式库 / 正式资料目录 / 云端；未修改任何书籍标题、作者、简介、标签或文件名；未执行批量更新或自动修复；未移动 / 重命名 / 删除 / 覆盖文件；未改动 NCM1 资料；未削弱既有授权、审计、fail-closed 与写入保护；未启动 A25 广告 C2。
- 挂账待后续：正式库只读全量统计、归档条目名核对、历史备份可用性核实、民间标签含义与词表补充、多来源冲突比对、多版本错挂风险核对。

### 10.8 R1-R3 停止状态

R1-R3 到此停止，等待 ChatGPT 独立复核生产服务源码、指纹优先匹配逻辑与隔离测试证据。复核通过前不开发人工确认写回、受控回填或预览 UI，不启动广告 C2，不扩大范围。

---

## 11. A26-R2 只读预览 UI 与人工确认流程（先只读，不写回）· 交付记录

### 11.1 基线与同步状态

| 项 | 值 |
| --- | --- |
| R2 开工基线 | `ebd787e2f7a9621a7b4398a8a202ed02bcb4f349`（R1-R3 收口），与 `origin/main` 一致；0 ahead / 0 behind，工作区干净 |
| NCM1 固定参考 | `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4` |
| 范围 | 只读预览 UI + 内存人工确认流程；不接回填、不写库、不连正式库 / 目录 / 云端 |

### 11.2 提交链

> 收口笔按最终 HEAD 回填父子 SHA 与链接；下表业务笔先占位，收口笔补齐。

| 笔 | HEAD | 父提交 | 说明 |
| --- | --- | --- | --- |
| R2-1 | `eba6bdc402212ae68628d8261a20e9b530bf1821` | `ebd787e2f7a9621a7b4398a8a202ed02bcb4f349` | feat(ncm2-a26-r2): 只读预览 UI 页接入真实服务，单本/批次浏览、四类分桶、内存排除与预览刷新，只读不落库；补 UI 隔离测试与文档 |
| R2-2 | `06cab095898b4b8a608ced841bfd97d877a7989f` | `eba6bdc402212ae68628d8261a20e9b530bf1821` | docs(ncm2-a26-r2): 台账收口（提交链 / 指纹 / Raw 核验结论回填） |
| R2-3 | `210a94e2c4838fb9e66ac4b7710a81f7ae3f7e12` | `06cab095898b4b8a608ced841bfd97d877a7989f` | docs(ncm2-a26-r2): 回填 R2-2 自身提交 SHA（收口笔自指回填，非业务改动） |
| R2-4 | _本补列笔，SHA 见 git log_ | `210a94e2c4838fb9e66ac4b7710a81f7ae3f7e12` | docs(ncm2-a26-r2): 台账提交链补列收口自指回填笔（R2-3 自身 SHA） |

### 11.3 修改文件清单

#### 11.3.1 业务源码

- `src/ncm2/ui/pages/tag_recovery_page.py`（新增）：`TagRecoveryPage` 只读预览页。左侧批次书目列表 + 右侧详情；候选明细表（勾选 / 标签 / 版本归属 / 分类 / 歧义原因 / 原始文件名 / 文件来源 / 文件 ID / 确认状态）；原简介只读区 + 拟恢复简介只读区；当前版非歧义候选可在内存勾选排除并复用 `build_preview_summary` 重算预览；历史版 / 待核实 / 歧义候选勾选框禁用；页面标注“尚未写入资料库”；不持有 Writer / 撤销入口。
- `src/ncm2/ui/pages/__init__.py`（修改）：导出 `TagRecoveryPage`。
- `src/ncm2/ui/main_window.py`（修改）：新增可选注入参数 `tag_recovery_service`；导航项“标签恢复”，服务未装配时条件隐藏；页面入栈并纳入隐私模式刷新遍历。
- `src/ncm2/ui/app.py`（修改）：用隔离库 `db` 构造 `TagRecoveryService(db)` 并传入主窗口。

#### 11.3.2 UI 隔离测试

- `tests/test_tag_recovery_ui.py`（新增，12 例）：装配真实 `TagRecoveryService` + 真实 `TagRecoveryPage` + 隔离 SQLite；覆盖单本 / 批次浏览、当前版可预览与历史 / 待核实 / 歧义分桶、明细 file_id / 原始文件名 / 版本归属 / 来源 / 确认状态、内存排除后预览回到原简介与重新勾选恢复、历史版独有标签保持原简介、原简介空白换行特殊字符逐字节保留、预览前后库内字段与 `MetadataOpRecord` 不变、页面无 Writer / 撤销入口、主窗口注入才挂导航、单本异常兜底不崩。

#### 11.3.3 文档

- `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md`：追加 §10.9 R2 落点 / 口径 / 边界，更新 §10.4 已实现与未实现、§10.5 测试数字。
- `docs/NCM2.0_新旧功能映射表.md`：A26 条目状态更新为 S2+，补 R2 UI 已落地与剩余未实现边界。
- `docs/NCM2.0_第二阶段专题覆盖矩阵.md`：§07 第 7 条同步 R2 进展与未实现 / 未验证边界。
- `docs/stage2d-impl_A26_历史标签恢复_windows_实测_result.txt`：调查批次历史 Windows 记录，本轮未改、不改写。

> 本轮服务层 `tag_recovery_service.py` / `models.py` / `test_tag_recovery_service.py` 未改动，blob 沿用 R1-R3 已核验值。

### 11.4 文件指纹（提交前本地口径，收口笔按最终 HEAD 重算）

| 文件 | blob SHA1 | 字节 | SHA-256 前 16 | 备注 |
| --- | --- | --- | --- | --- |
| `src/ncm2/ui/pages/tag_recovery_page.py` | `7a2acf55044bf1ae47ed2e09a6f97f54566dab06` | 16068 | `881ecd1479853274` | R2 新增只读预览页 |
| `src/ncm2/ui/pages/__init__.py` | `8802b7b4c175e5fff156bac5982822100588da92` | 630 | `026b50a1a34d7a5b` | 导出新页面 |
| `src/ncm2/ui/main_window.py` | `c7093d6c8d4157628c77697a828fc0d82fe241fe` | 20931 | `b6e1b1674ebc31ee` | 导航 / 栈 / 注入接线 |
| `src/ncm2/ui/app.py` | `92746717244f8cdd9f2c4a25e174888df3d3028a` | 8587 | `f6ec41a7f9d4f36d` | 构造服务并传入主窗口 |
| `tests/test_tag_recovery_ui.py` | `3b693e478151b3c3f6a3574fa2af503899f39940` | 11147 | `98f863a158e92b1c` | R2 UI 隔离测试 12 例 |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `89606a4ccfa2e7864fbb68696c47f7785efdde8f` | 50908 | `7389ba14c58f1f5d` | §10.9 R2 段 |
| `docs/NCM2.0_新旧功能映射表.md` | `ee515b3b3948f9f2380c354a1532c1d838ba324c` | 51337 | `75a5b86a0d16e09c` | A26 S2+ |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `a42ad68ffd14f4df06fe79e1595ed5bec0019784` | 37833 | `7b8da655b0bccfa` | §07 第 7 条 |

> 台账自身 blob 随收口笔变化，按自指口径不列入指纹表。服务层三文件未改，沿用 R1-R3 已核验指纹。

### 11.5 测试结果

**Linux（云主机 vm）**
- 环境：Debian/Ubuntu Linux x86_64；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.10；`QT_QPA_PLATFORM=offscreen`；`PYTHONPATH=src`。
- 服务层定向：`PYTHONPATH=src QT_QPA_PLATFORM=offscreen pytest tests/test_tag_recovery_service.py -q` → **21 passed**。
- R2 UI 定向：`PYTHONPATH=src QT_QPA_PLATFORM=offscreen pytest tests/test_tag_recovery_ui.py -q` → **12 passed**。
- 全量命令：`PYTHONPATH=src QT_QPA_PLATFORM=offscreen pytest tests/ -q` → **1494 passed, 2 skipped, 0 failed**（R1-R3 基线 1482 + R2 新增 12；2 skipped 为 Windows 专用用例；104 条 warning 为既有 zipfile 重复名夹具告警，非断言失败）。

**Windows（KEFIRA 本地 PC）**
- R2 UI 与服务测试本轮**未在 Windows 复跑**；Linux 结果仅对 Linux 环境负责，不用 Linux 冒充 Windows 通过。
- 调查批次历史 Windows 记录（209 passed / 2 failed 符号链接特权 WinError 1314 / 1 warning）保留不改写，明细见 `stage2d-impl_A26_历史标签恢复_windows_实测_result.txt`。

**未覆盖**：Qt/UI 独立进程组、base 全量未在 Windows 复跑；真实库 / 归档 / 备份不可达，真实恢复率与各类标签数量未实测；R2 未接回填链路、归档旧名 / 备份来源与人工确认落库界面。

### 11.6 Raw 逐字节核验

> 收口笔按 R2-1 最终 HEAD 从 `raw.githubusercontent.com` 逐件下载核验 HTTP 200 / Content-Length / 下载字节 / 本地字节 / SHA-256 / blob，回填下表。台账自身 blob 自指豁免，不列入。

| 文件 | blob SHA1 | 字节 | 下载核验 | 结论 |
| --- | --- | --- | --- | --- |
| `src/ncm2/ui/pages/tag_recovery_page.py` | `7a2acf55044bf1ae47ed2e09a6f97f54566dab06` | 16068 | HTTP 200 / CL 16068 / 下载 16068 / 本地 16068 / SHA-256 `881ecd14…dbdbfce` 一致 | PASS |
| `src/ncm2/ui/pages/__init__.py` | `8802b7b4c175e5fff156bac5982822100588da92` | 630 | HTTP 200 / CL 630 / 下载 630 / 本地 630 / SHA-256 `026b50a1…1019e9d` 一致 | PASS |
| `src/ncm2/ui/main_window.py` | `c7093d6c8d4157628c77697a828fc0d82fe241fe` | 20931 | HTTP 200 / CL 20931 / 下载 20931 / 本地 20931 / SHA-256 `b6e1b167…b0749c7` 一致 | PASS |
| `src/ncm2/ui/app.py` | `92746717244f8cdd9f2c4a25e174888df3d3028a` | 8587 | HTTP 200 / CL 8587 / 下载 8587 / 本地 8587 / SHA-256 `f6ec41a7…003b67` 一致 | PASS |
| `tests/test_tag_recovery_ui.py` | `3b693e478151b3c3f6a3574fa2af503899f39940` | 11147 | HTTP 200 / CL 11147 / 下载 11147 / 本地 11147 / SHA-256 `98f863a1…9db5d50` 一致 | PASS |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `89606a4ccfa2e7864fbb68696c47f7785efdde8f` | 50908 | HTTP 200 / CL 50908 / 下载 50908 / 本地 50908 / SHA-256 `7389ba14…118ad25` 一致 | PASS |
| `docs/NCM2.0_新旧功能映射表.md` | `ee515b3b3948f9f2380c354a1532c1d838ba324c` | 51337 | HTTP 200 / CL 51337 / 下载 51337 / 本地 51337 / SHA-256 `75a5b86a…4451c5d` 一致 | PASS |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `a42ad68ffd14f4df06fe79e1595ed5bec0019784` | 37833 | HTTP 200 / CL 37833 / 下载 37833 / 本地 37833 / SHA-256 `7b8da655…e8e2b43` 一致 | PASS |

**R2 合计 8/8 PASS，0 FAIL**；无截断、无编码转义、无远端本地不一致。台账自身 blob 随收口笔变化，按自指口径不列入核验表。服务层 `tag_recovery_service.py` / `models.py` / `test_tag_recovery_service.py` 本轮未改，blob 沿用 R1-R3 已核验值。

### 11.7 R2 边界与挂账

- 未实施：受控回填（只写 summary 首行）、Writer 确认写回与撤销调用、人工确认提交后的落库界面、归档旧名 / 历史备份来源、重复回填识别与堆叠防护。
- 未连接正式库 / 正式资料目录 / 云端；未修改任何书籍标题、作者、简介、标签或文件名；未执行批量更新或自动修复；未移动 / 重命名 / 删除 / 覆盖文件；未改动 NCM1 资料；未削弱既有授权、审计、fail-closed 与写入保护；未启动 A25 广告 C2。
- 挂账待后续：正式库只读全量统计、归档条目名核对、历史备份可用性核实、民间标签含义与词表补充、多来源冲突比对、多版本错挂风险核对。

### 11.8 R2 停止状态

R2 到此停止，等待 ChatGPT 独立复核只读预览 UI 源码、内存选择不落库边界与隔离测试证据。复核通过前不开发回填链路、不接归档旧名 / 备份来源，不扩大范围。

## 12. A26-R2-R1 复核修复：预览页隐私脱敏与勾选显示同步 · 交付记录

### 12.1 基线与同步状态

| 项 | 值 |
| --- | --- |
| R2-R1 开工基线 | `0ffe51e372e903b8919e89db02733f0668f0d75f`（R2 收口），与 `origin/main` 一致；0 ahead / 0 behind，工作区干净 |
| NCM1 固定参考 | `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4` |
| 范围 | 仅修复预览页三处展示层缺陷（原简介脱敏 / 拟恢复简介脱敏 / 勾选标签与简介同步）；不接回填、不写库、不连正式库 / 目录 / 云端 |

### 12.2 提交链

> 收口笔按最终 HEAD 回填父子 SHA 与链接；下表业务笔先占位，收口笔补齐。

| 笔 | HEAD | 父提交 | 说明 |
| --- | --- | --- | --- |
| R2-R1-1 | `1e7d60ef6f5bfa269788fc9fa5f24fb3f3218324` | `0ffe51e372e903b8919e89db02733f0668f0d75f` | fix(ncm2-a26-r2-r1): 预览页原简介/拟恢复简介/标签列表统一脱敏，勾选后标签与简介同源同步；补脱敏与同步隔离测试 |
| R2-R1-2 | `c2eca5b9ad154a43b76097256fdd42682bb237ae` | `1e7d60ef6f5bfa269788fc9fa5f24fb3f3218324` | docs(ncm2-a26-r2-r1): 台账收口（提交链 / 指纹 / Raw 核验结论回填） |
| R2-R1-3 | `dbd5afca181bd356e6b6409a2a61aa35ea3381d1` | `c2eca5b9ad154a43b76097256fdd42682bb237ae` | docs(ncm2-a26-r2-r1): 回填 R2-R1-2 自身提交 SHA（收口笔自指回填，非业务改动） |
| R2-R1-4 | _本补列笔，SHA 见 git log_ | `dbd5afca181bd356e6b6409a2a61aa35ea3381d1` | docs(ncm2-a26-r2-r1): 台账提交链补列收口自指回填笔（R2-R1-3 自身 SHA） |

### 12.3 修改文件清单

#### 12.3.1 业务源码

- `src/ncm2/ui/pages/tag_recovery_page.py`（修改）：抽出统一辅助 `_refresh_preview_views(entry)`；原简介、拟恢复简介、标签列表展示文本统一经现有 `_mask()`；先在内存生成完整原始预览串再对展示文本脱敏，脱敏不反写业务对象；`_toggle_candidate()` 改为调用统一刷新，标签列表与拟恢复简介同源同步；历史版 / 待核实 / 歧义不可勾选约束不变。

#### 12.3.2 UI 隔离测试

- `tests/test_tag_recovery_ui.py`（修改，12 → 18 例）：新增隐私关闭原简介原样、隐私开启原简介 / 拟恢复简介 / 标签脱敏、切回关闭恢复原文、隐私切换不改库内字段与不增 `MetadataOpRecord`、勾选 / 取消后标签与简介一致；复用真实 `redact_extended` 与 `PresentationController`，不自造测试专用脱敏规则。

#### 12.3.3 文档

- `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md`：追加 §10.10 R2-R1 复核修复段，更新 §10.5 测试数字（服务 21 / UI 18 / 合计 39 / 全量 1500）。
- `docs/NCM2.0_新旧功能映射表.md`：A26 条目补 R2-R1 脱敏与同步口径。
- `docs/NCM2.0_第二阶段专题覆盖矩阵.md`：§07 第 7 条同步 R2-R1 进展与 UI 测试数 18。
- `docs/stage2d-impl_A26_历史标签恢复_windows_实测_result.txt`：调查批次历史 Windows 记录，本轮未改、不改写。

> 本轮服务层 `tag_recovery_service.py` / `models.py` / `test_tag_recovery_service.py` 未改动；R2 既有 `ui/pages/__init__.py` / `ui/main_window.py` / `ui/app.py` 本轮未改，blob 沿用 R2 已核验值。

### 12.4 文件指纹（提交前本地口径，收口笔按最终 HEAD 重算）

| 文件 | blob SHA1 | 字节 | SHA-256 前 16 | 备注 |
| --- | --- | --- | --- | --- |
| `src/ncm2/ui/pages/tag_recovery_page.py` | `8fe5a3dc0637c3eee079efb8fbec15b0bb0c385f` | 16685 | `7948f5e851025739` | R2-R1 脱敏与同步修复 |
| `tests/test_tag_recovery_ui.py` | `48fb0450b396dc2e96f2adc3bf567969fb6329aa` | 15222 | `136c56398dde79a3e` | R2-R1 UI 隔离测试 18 例 |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `971565316b60e392cf47aedb075ec8af2e41e227` | 54007 | `755f4384baa9be094f` | §10.10 R2-R1 段 |
| `docs/NCM2.0_新旧功能映射表.md` | `a6169c7c9e941b872395970ed459ee2685a1bc67` | 51766 | `0347d7ec20b046ad` | A26 补 R2-R1 口径 |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `58fbcadd5549222d491ce79029f1507bf6f06d06` | 38259 | `0e8e408cda624498` | §07 第 7 条 |

> 台账自身 blob 随收口笔变化，按自指口径不列入指纹表。R2 既有未改文件（`__init__.py` / `main_window.py` / `app.py`）与服务层三文件沿用 R2 / R1-R3 已核验指纹。

### 12.5 测试结果

**Linux（云主机 vm）**
- 环境：Debian/Ubuntu Linux x86_64；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.10；`QT_QPA_PLATFORM=offscreen`；`PYTHONPATH=src`。
- 服务层定向：`pytest tests/test_tag_recovery_service.py -q` → **21 passed**。
- R2/R2-R1 UI 定向：`pytest tests/test_tag_recovery_ui.py -q` → **18 passed**。
- 服务 + UI 合计定向：`pytest tests/test_tag_recovery_service.py tests/test_tag_recovery_ui.py -q` → **39 passed**。
- 全量命令：`pytest tests/ -q` → **1500 passed, 2 skipped, 0 failed**（R1-R3 基线 1482 + R2 新增 12 + R2-R1 新增 6；2 skipped 为 Windows 专用用例；104 条 warning 为既有 zipfile 重复名夹具告警，非断言失败）。

**Windows（KEFIRA 本地 PC）**
- R2-R1 服务与 UI 测试本轮**未在 Windows 复跑**；Linux 结果仅对 Linux 环境负责，不用 Linux 冒充 Windows 通过。
- 调查批次历史 Windows 记录保留不改写，明细见 `stage2d-impl_A26_历史标签恢复_windows_实测_result.txt`。

**未覆盖**：Qt/UI 独立进程组、base 全量未在 Windows 复跑；真实库 / 归档 / 备份不可达，真实恢复率与各类标签数量未实测；未接回填链路、归档旧名 / 备份来源与人工确认落库界面。

### 12.6 Raw 逐字节核验

> 收口笔按 R2-R1-1 最终 HEAD 从 `raw.githubusercontent.com` 逐件下载核验 HTTP 200 / Content-Length / 下载字节 / 本地字节 / SHA-256 / blob，回填下表。台账自身 blob 自指豁免，不列入。

| 文件 | blob SHA1 | 字节 | 下载核验 | 结论 |
| --- | --- | --- | --- | --- |
| `src/ncm2/ui/pages/tag_recovery_page.py` | `8fe5a3dc0637c3eee079efb8fbec15b0bb0c385f` | 16685 | HTTP 200 / CL 16685 / 下载 16685 / 本地 16685 / SHA-256 `7948f5e8…19dbbf54` 一致 | PASS |
| `tests/test_tag_recovery_ui.py` | `48fb0450b396dc2e96f2adc3bf567969fb6329aa` | 15222 | HTTP 200 / CL 15222 / 下载 15222 / 本地 15222 / SHA-256 `136c5639…98426b` 一致 | PASS |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `971565316b60e392cf47aedb075ec8af2e41e227` | 54007 | HTTP 200 / CL 54007 / 下载 54007 / 本地 54007 / SHA-256 `755f4384…fbf5852` 一致 | PASS |
| `docs/NCM2.0_新旧功能映射表.md` | `a6169c7c9e941b872395970ed459ee2685a1bc67` | 51766 | HTTP 200 / CL 51766 / 下载 51766 / 本地 51766 / SHA-256 `0347d7ec…e46a8fd5` 一致 | PASS |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `58fbcadd5549222d491ce79029f1507bf6f06d06` | 38259 | HTTP 200 / CL 38259 / 下载 38259 / 本地 38259 / SHA-256 `0e8e408c…3a97f7b36` 一致 | PASS |

**R2-R1 合计 5/5 PASS，0 FAIL**；无截断、无编码转义、无远端本地不一致。台账自身 blob 随收口笔变化，按自指口径不列入核验表。服务层三文件与 R2 既有 `__init__.py` / `main_window.py` / `app.py` 本轮未改，blob 沿用 R2 / R1-R3 已核验值。

### 12.7 R2-R1 边界与挂账

- 未调用 Writer 写回或撤销；未新增数据库字段或持久化预览选择；勾选状态未保存到文件 / 数据库 / 任务记录；未改动 R1 已通过的候选提取、版本归属、指纹匹配规则；未接归档旧名或备份快照来源；未进行真实资料回填，未连接正式数据库 / 正式资料目录 / 云端；未开发回填 / 确认写回 UI；未启动 A25 广告 C2；未顺手重构无关页面或安全模块。
- 挂账待后续：正式库只读全量统计、归档条目名核对、历史备份可用性核实、民间标签词表补充、多来源冲突比对、多版本错挂风险核对。

### 12.8 R2-R1 停止状态

R2-R1 到此停止，等待 ChatGPT 独立复核预览页脱敏与勾选同步源码、隔离测试证据与只读边界。复核通过前不宣布 A26-R2 关闭、不开发回填链路、不接归档旧名 / 备份来源，不启动下一批。

## 13. A26-R2-R2 复核修复：清空操作信息残留 · 交付记录

### 13.1 基线与同步状态

| 项 | 值 |
| --- | --- |
| R2-R2 开工基线 | `0e341a53fa8a8bebb240cfb68bd469b145d93eef`（R2-R1 收口），与 `origin/main` 一致；0 ahead / 0 behind，工作区干净 |
| NCM1 固定参考 | `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4` |
| 范围 | 仅修复“清空”按钮的书名 / 作者 / 标签残留；不接回填、不写库、不连正式库 / 目录 / 云端 |

### 13.2 提交链

> 收口笔按最终 HEAD 回填父子 SHA 与链接；下表业务笔先占位，收口笔补齐。

| 笔 | HEAD | 父提交 | 说明 |
| --- | --- | --- | --- |
| R2-R2-1 | `414617a7f8786c38ac8b9afcc59fd7da407015e6` | `0e341a53fa8a8bebb240cfb68bd469b145d93eef` | fix(ncm2-a26-r2-r2): 清空按钮补齐书名/作者/标签控件及内存状态清理；补清空按钮行为隔离测试（隐私开/关） |
| R2-R2-2 | `85f0af042ed6919782526d73f523715c2622bf2d` | `414617a7f8786c38ac8b9afcc59fd7da407015e6` | docs(ncm2-a26-r2-r2): 台账收口（提交链 / 指纹 / Raw 核验结论回填） |
| R2-R2-3 | `c568879739d1d68560e52ad2aee285fde127c675` | `85f0af042ed6919782526d73f523715c2622bf2d` | docs(ncm2-a26-r2-r2): 回填 R2-R2-2 自身提交 SHA（收口笔自指回填，非业务改动） |
| R2-R2-4 | _本补列笔，SHA 见 git log_ | `c568879739d1d68560e52ad2aee285fde127c675` | docs(ncm2-a26-r2-r2): 台账提交链补列收口自指回填笔（R2-R2-3 自身 SHA） |

### 13.3 修改文件清单

#### 13.3.1 业务源码

- `src/ncm2/ui/pages/tag_recovery_page.py`（修改）：`_clear()` 补齐 `title_label` / `author_label` / `proposed_tags_label` 清空；连同原简介、拟恢复简介、候选表、资料列表、统计、状态一并清空，并清空 `_entries` / `_excluded` / `_current_id` 内存状态。既有脱敏与勾选同步逻辑未改。

#### 13.3.2 UI 隔离测试

- `tests/test_tag_recovery_ui.py`（修改，18 → 20 例）：新增两例真实“清空”按钮点击行为测试（隐私关闭 / 隐私开启各一）；断言书名、作者、拟恢复标签、原简介、拟恢复简介、候选表、资料列表、统计、状态全部清空，`_entries` / `_excluded` 清空、`_current_id` 为 None；清空前后库内字段与 `MetadataOpRecord` 不变。

#### 13.3.3 文档

- `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md`：追加 §10.11 R2-R2 修复段，更新 §10.5 测试数字（服务 21 / UI 20 / 合计 41 / 全量 1502）。
- `docs/NCM2.0_新旧功能映射表.md`：A26 条目补 R2-R2 清空残留口径。
- `docs/NCM2.0_第二阶段专题覆盖矩阵.md`：§07 第 7 条同步 R2-R2 进展与 UI 测试数 20。
- `docs/stage2d-impl_A26_历史标签恢复_windows_实测_result.txt`：调查批次历史 Windows 记录，本轮未改、不改写。

> 本轮服务层 `tag_recovery_service.py` / `models.py` / `test_tag_recovery_service.py` 未改动；R2 既有 `ui/pages/__init__.py` / `ui/main_window.py` / `ui/app.py` 本轮未改，blob 沿用已核验值。

### 13.4 文件指纹（提交前本地口径，收口笔按最终 HEAD 重算）

| 文件 | blob SHA1 | 字节 | SHA-256 前 16 | 备注 |
| --- | --- | --- | --- | --- |
| `src/ncm2/ui/pages/tag_recovery_page.py` | `c8b2ed15503a855d918d4721ac9c86459fdd5639` | 16805 | `18080f27f5e5e831` | R2-R2 清空残留修复 |
| `tests/test_tag_recovery_ui.py` | `c2bac29d58372b0c2d34cc228a6781f2d48b8385` | 17425 | `026609f987c84ab6` | R2-R2 UI 隔离测试 20 例 |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `be61e0e8081b2b30606061f052c2b4a3904076cd` | 56123 | `2f92618b13b2526a` | §10.11 R2-R2 段 |
| `docs/NCM2.0_新旧功能映射表.md` | `4b4acf3638cbdc9a83d7391a4fc382bb0f0d8ef2` | 52067 | `2a52994d3dafb1045` | A26 补 R2-R2 口径 |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `849262e38911d72479993a042e8cde8c5d364a98` | 38528 | `54bdc57d0927b17` | §07 第 7 条 |

> 台账自身 blob 随收口笔变化，按自指口径不列入指纹表。R2 既有未改文件与服务层三文件沿用已核验指纹。

### 13.5 测试结果

**Linux（云主机 vm）**
- 环境：Debian/Ubuntu Linux x86_64；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.10；`QT_QPA_PLATFORM=offscreen`；`PYTHONPATH=src`。
- 服务层定向：`pytest tests/test_tag_recovery_service.py -q` → **21 passed**。
- R2/R2-R1/R2-R2 UI 定向：`pytest tests/test_tag_recovery_ui.py -q` → **20 passed**。
- 服务 + UI 合计定向：`pytest tests/test_tag_recovery_service.py tests/test_tag_recovery_ui.py -q` → **41 passed**。
- 全量命令：`pytest tests/ -q` → **1502 passed, 2 skipped, 0 failed**（R1-R3 基线 1482 + R2 新增 12 + R2-R1 新增 6 + R2-R2 新增 2；2 skipped 为 Windows 专用用例；104 条 warning 为既有 zipfile 重复名夹具告警，非断言失败）。

**Windows（KEFIRA 本地 PC）**
- R2-R2 服务与 UI 测试本轮**未在 Windows 复跑**；Linux 结果仅对 Linux 环境负责，不用 Linux 冒充 Windows 通过。
- 调查批次历史 Windows 记录保留不改写，明细见 `stage2d-impl_A26_历史标签恢复_windows_实测_result.txt`。

**未覆盖**：Qt/UI 独立进程组、base 全量未在 Windows 复跑；真实库 / 归档 / 备份不可达，真实恢复率与各类标签数量未实测；未接回填链路、归档旧名 / 备份来源与人工确认落库界面。

### 13.6 Raw 逐字节核验

> 收口笔按 R2-R2-1 最终 HEAD 从 `raw.githubusercontent.com` 逐件下载核验 HTTP 200 / Content-Length / 下载字节 / 本地字节 / SHA-256 / blob，回填下表。台账自身 blob 自指豁免，不列入。

| 文件 | blob SHA1 | 字节 | 下载核验 | 结论 |
| --- | --- | --- | --- | --- |
| `src/ncm2/ui/pages/tag_recovery_page.py` | `c8b2ed15503a855d918d4721ac9c86459fdd5639` | 16805 | HTTP 200 / CL 16805 / 下载 16805 / 本地 16805 / SHA-256 `18080f27…92e35b77` 一致 | PASS |
| `tests/test_tag_recovery_ui.py` | `c2bac29d58372b0c2d34cc228a6781f2d48b8385` | 17425 | HTTP 200 / CL 17425 / 下载 17425 / 本地 17425 / SHA-256 `026609f9…3e0f2368` 一致 | PASS |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `be61e0e8081b2b30606061f052c2b4a3904076cd` | 56123 | HTTP 200 / CL 56123 / 下载 56123 / 本地 56123 / SHA-256 `2f92618b…0062849` 一致 | PASS |
| `docs/NCM2.0_新旧功能映射表.md` | `4b4acf3638cbdc9a83d7391a4fc382bb0f0d8ef2` | 52067 | HTTP 200 / CL 52067 / 下载 52067 / 本地 52067 / SHA-256 `2a52994d…d1294402` 一致 | PASS |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `849262e38911d72479993a042e8cde8c5d364a98` | 38528 | HTTP 200 / CL 38528 / 下载 38528 / 本地 38528 / SHA-256 `54bdc57d…fdcdf0` 一致 | PASS |

**R2-R2 合计 5/5 PASS，0 FAIL**；无截断、无编码转义、无远端本地不一致。台账自身 blob 随收口笔变化，按自指口径不列入核验表。服务层三文件与 R2 既有 `__init__.py` / `main_window.py` / `app.py` 本轮未改，blob 沿用已核验值。

### 13.7 R2-R2 边界与挂账

- 未改动 R1 生产候选提取、版本归属、指纹匹配逻辑；未改动已通过的脱敏与勾选同步逻辑；未调用 Writer 写回或撤销；未做真实资料回填；未连接正式数据库 / 正式资料目录 / 云端；未启动 A25 广告 C2；未顺手重构无关页面。
- 挂账待后续：正式库只读全量统计、归档条目名核对、历史备份可用性核实、民间标签词表补充、多来源冲突比对、多版本错挂风险核对。

### 13.8 R2-R2 停止状态

R2-R2 到此停止，等待 ChatGPT 独立复核清空残留修复源码、隔离测试证据与只读边界。复核通过前不宣布 A26-R2 关闭、不开发回填链路、不接归档旧名 / 备份来源，不启动下一批。

## 14. A26-R3 历史标题标签受控回填与撤销编排 · 交付记录

### 14.1 基线与同步状态

| 项 | 值 |
| --- | --- |
| R3 开工基线 | `af45a79c67de1ee21c6249d57e6d32bf14600c06`（R2-R2 收口），与 `origin/main` 一致；0 ahead / 0 behind，工作区干净 |
| NCM1 固定参考 | `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4` |
| 范围 | 仅服务层受控回填 / 撤销编排 + 隔离 SQLite 测试；R2 预览页回填 / 撤销按钮接线留后续批次；不写回真实库、不连正式目录 / 云端 |

### 14.2 提交链

> 收口笔按最终 HEAD 回填父子 SHA 与链接；下表业务笔先占位，收口笔补齐。

| 笔 | HEAD | 父提交 | 说明 |
| --- | --- | --- | --- |
| R3-1 | `80210e019713d2d617bff0e3663837b3bc67c35c` | `af45a79c67de1ee21c6249d57e6d32bf14600c06` | feat(ncm2-a26-r3): 标签恢复受控回填/撤销编排服务 + 隔离测试；补报告/映射表/矩阵 R3 口径 |
| R3-2 | `abd7fe9ea067ca2a9acc36e9cbd6d2240d07c42a` | `80210e019713d2d617bff0e3663837b3bc67c35c` | docs(ncm2-a26-r3): 台账提交链 / 指纹 / Raw 核验结论回填 |
| R3-3 | `80d41886edf83dbbbf2dfcf81572dbb0b1762980` | `abd7fe9ea067ca2a9acc36e9cbd6d2240d07c42a` | docs(ncm2-a26-r3): 回填 R3-2 自身提交 SHA（收口笔自指回填，非业务改动） |
| R3-4 | _补列笔，SHA 见 git log_ | `80d41886edf83dbbbf2dfcf81572dbb0b1762980` | docs(ncm2-a26-r3): 台账提交链补列收口自指回填笔（R3-3 自身 SHA） |

### 14.3 修改文件清单

#### 14.3.1 业务源码

- `src/ncm2/library/tag_recovery_writer.py`（新增）：`TagRecoveryWriter`，单本 / 批量回填编排。写入前二次只读核对（关联有效、版本归属符合预览、原简介快照一致、标签仍属允许集合、并发快照无冲突）；标签置简介首行、原简介逐字节保留，只改 `summary`；历史 / 待核实 / 歧义 / 未核实候选拒绝，排除项不写入；重复执行不重复堆叠标签；批量逐本独立结果、`scope` 白名单闸门、失败不自动重试；撤销委托底层通用受控撤销。复用既有 entry / gateway / record / writer，不另造平行写回体系。
- `src/ncm2/library/models.py`（修改）：追加操作类型常量 `OP_TAG_RECOVERY = "tag_recovery"`；其余只读数据结构未改。

#### 14.3.2 隔离测试

- `tests/test_tag_recovery_writer.py`（新增，20 例）：真实生产 Writer / entry / 网关 / 授权审计骨架 + 隔离 SQLite + 虚构夹具，覆盖任务书 15 条场景（单本 / 批量回填、排除项、四类拒绝、简介逐字节保留、身份字段不变、重复去重、简介 / 版本两类冲突拒绝、失败隔离、可撤销、撤销遇后续修改拒绝覆盖、审计不可用拒绝、授权屏障拒绝、留痕一致）。

#### 14.3.3 文档

- `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md`：追加 §10.12 R3 段，更新 §10.5 测试数字（R1 服务 21 / R3 编排 20 / UI 20 / 合计 61 / 全量 1522）。
- `docs/NCM2.0_新旧功能映射表.md`：A26 条目补 R3 受控回填 / 撤销编排口径与状态。
- `docs/NCM2.0_第二阶段专题覆盖矩阵.md`：§07 第 7 条同步 R3 进展与隔离测试数 20。
- `docs/stage2d-impl_A26_历史标签恢复_windows_实测_result.txt`：调查批次历史 Windows 记录，本轮未改、不改写。

> 本轮 `tag_recovery_service.py` / `test_tag_recovery_service.py` 与 R2 既有 `ui/pages/__init__.py` / `ui/main_window.py` / `ui/app.py` 未改动；R2 页面 `tag_recovery_page.py` / `test_tag_recovery_ui.py` 未改，blob 沿用已核验值。

### 14.4 文件指纹（提交前本地口径，收口笔按最终 HEAD 重算）

| 文件 | blob SHA1 | 字节 | SHA-256 前 16 | 备注 |
| --- | --- | --- | --- | --- |
| `src/ncm2/library/tag_recovery_writer.py` | `95a12c50a2d8736852c7a6290005f10ac56ffe38` | 14501 | `d1b4a3d958d93ddb` | R3 回填 / 撤销编排服务（新增） |
| `src/ncm2/library/models.py` | `85a0043e160e5fad2f525bf6f065f3d3237a0556` | 16193 | `686880bd3ac9ec7f` | 仅追加 `OP_TAG_RECOVERY` 常量 |
| `tests/test_tag_recovery_writer.py` | `5c700316b917876d0f33be4979bb7554d1f727b8` | 13008 | `89743f604718f8e0f` | R3 隔离测试 20 例（新增） |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `855522cbedbeb5ddf596fdc0e20514ac4fa7d361` | 61012 | `07a74174814b2d19` | §10.12 R3 段 |
| `docs/NCM2.0_新旧功能映射表.md` | `66eccd0d6c96e6393c7a785f27d050c4dd2bc559` | 53307 | `8ddd0b6b52f7a140` | A26 补 R3 口径 |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `c5ed57458a5ded51a09ec224c8a5175f19fda7c5` | 39518 | `71da5493090d443d` | §07 第 7 条 |

> 台账自身 blob 随收口笔变化，按自指口径不列入指纹表。R2 既有未改文件与服务层 `tag_recovery_service.py` / `test_tag_recovery_service.py` 沿用已核验指纹。

### 14.5 测试结果

**Linux（云主机 vm）**
- 环境：Debian/Ubuntu Linux x86_64；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.10；`QT_QPA_PLATFORM=offscreen`；`PYTHONPATH=src`。
- R1 服务层定向：`pytest tests/test_tag_recovery_service.py -q` → **21 passed**。
- R3 回填 / 撤销编排定向：`pytest tests/test_tag_recovery_writer.py -q` → **20 passed**。
- R2/R2-R1/R2-R2 UI 定向：`pytest tests/test_tag_recovery_ui.py -q` → **20 passed**。
- 服务 + 编排 + UI 合计定向：**61 passed**。
- 全量命令：`pytest tests/ -q` → **1522 passed, 2 skipped, 0 failed**（R2-R2 基线 1502 + R3 新增 20；2 skipped 为 Windows 专用用例；104 条 warning 为既有 zipfile 重复名夹具告警，非断言失败）。

**Windows（KEFIRA 本地 PC）**
- R3 回填 / 撤销编排测试本轮**未在 Windows 复跑**；Linux 结果仅对 Linux 环境负责，不用 Linux 冒充 Windows 通过。
- 调查批次历史 Windows 记录保留不改写，明细见 `stage2d-impl_A26_历史标签恢复_windows_实测_result.txt`。

**未覆盖**：Qt/UI 独立进程组、base 全量未在 Windows 复跑；真实库 / 归档 / 备份不可达，真实恢复率与各类标签数量未实测；未接归档旧名 / 备份来源、未接回填 / 撤销 UI 按钮与落库界面；生产环境写入放行未开通。

### 14.6 Raw 逐字节核验

> 收口笔按 R3-1 最终 HEAD 从 `raw.githubusercontent.com` 逐件下载核验 HTTP 200 / Content-Length / 下载字节 / 本地字节 / SHA-256 / blob，回填下表。台账自身 blob 自指豁免，不列入。

| 文件 | blob SHA1 | 字节 | 下载核验 | 结论 |
| --- | --- | --- | --- | --- |
| `src/ncm2/library/tag_recovery_writer.py` | `95a12c50a2d8736852c7a6290005f10ac56ffe38` | 14501 | HTTP 200 / CL 14501 / 下载 14501 / 本地 14501 / SHA-256 `d1b4a3d9…a1dc0435` 一致 | PASS |
| `src/ncm2/library/models.py` | `85a0043e160e5fad2f525bf6f065f3d3237a0556` | 16193 | HTTP 200 / CL 16193 / 下载 16193 / 本地 16193 / SHA-256 `686880bd…f4b88b49` 一致 | PASS |
| `tests/test_tag_recovery_writer.py` | `5c700316b917876d0f33be4979bb7554d1f727b8` | 13008 | HTTP 200 / CL 13008 / 下载 13008 / 本地 13008 / SHA-256 `89743f60…5dab3bdf` 一致 | PASS |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `855522cbedbeb5ddf596fdc0e20514ac4fa7d361` | 61012 | HTTP 200 / CL 61012 / 下载 61012 / 本地 61012 / SHA-256 `07a74174…7e314fa5` 一致 | PASS |
| `docs/NCM2.0_新旧功能映射表.md` | `66eccd0d6c96e6393c7a785f27d050c4dd2bc559` | 53307 | HTTP 200 / CL 53307 / 下载 53307 / 本地 53307 / SHA-256 `8ddd0b6b…19031e0e` 一致 | PASS |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `c5ed57458a5ded51a09ec224c8a5175f19fda7c5` | 39518 | HTTP 200 / CL 39518 / 下载 39518 / 本地 39518 / SHA-256 `71da5493…5064b14a` 一致 | PASS |

**R3 合计 6/6 PASS，0 FAIL**；无截断、无编码转义、无远端本地不一致。台账自身 blob 随收口笔变化，按自指口径不列入核验表。R2 既有未改文件与服务层 `tag_recovery_service.py` / `test_tag_recovery_service.py` 沿用已核验值。

### 14.7 R3 边界与挂账

- 复用既有安全骨架：`ProtectedOperationEntry`（授权 / 审计 / 屏障 / 批次上下文 / 分发）、`MetadataGateway`（事务 / 乐观并发 / 白名单兜底 / 前后快照 / 撤销冲突检测）、`MetadataOpRecord`（留痕 / 可撤销标记 / 撤销留痕）、`LibraryWriter` 通用撤销；未另造平行写回体系。
- 未连接正式旧库、正式资料目录、小蓝云盘或缤纷 S3；未执行任何真实资料回填或真实撤销；未解除现有生产授权屏障；隔离 SQLite 结果不宣称生产写入已获准；未为让 UI 按钮可用而绕过 Writer / 授权 / 审计机制；未接归档旧名 / 历史备份来源；未启动 A25 广告 C2；未顺手重构无关页面或安全模块。
- 挂账待后续：R2 预览页回填 / 撤销按钮接线与落库界面、生产环境写入放行授权、正式库只读全量统计、归档条目名核对、历史备份可用性核实、民间标签词表补充、多来源冲突比对、多版本错挂风险核对。

### 14.8 R3 停止状态

R3 到此停止，等待 ChatGPT 独立复核受控回填 / 撤销编排源码、隔离测试证据与安全边界。复核通过前不自行宣布 A26 全部完成、不开发真实回填生产放行、不接归档旧名 / 备份来源，不启动下一批。


## 15. A26-R3-R1 复核修复：单本回填强制绑定已确认预览快照 · 交付记录

### 15.1 基线与同步状态

| 项 | 值 |
| --- | --- |
| R3-R1 开工基线 | `4f2d6f0e3e48346a579aec005390932ca4124cdf`（R3 收口），与 `origin/main` 一致；0 ahead / 0 behind，工作区干净 |
| NCM1 固定参考 | `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4` |
| 范围 | 仅服务层快照强制绑定 fail-closed 整改 + 隔离 SQLite 测试；不接 UI、不改已通过的简介拼接 / 逐字节保留 / 四类候选拒绝规则；不写回真实库、不连正式目录 / 云端 |

### 15.2 提交链

> 收口笔按最终 HEAD 回填父子 SHA 与链接；下表业务笔先占位，收口笔补齐。

| 笔 | HEAD | 父提交 | 说明 |
| --- | --- | --- | --- |
| R3-R1-1 | `94d57065b78f3a5510c525bd67e1da57a2f9fcff` | `4f2d6f0e3e48346a579aec005390932ca4124cdf` | feat(ncm2-a26-r3-r1): 单本回填强制绑定已确认预览快照；补报告/映射表/矩阵 R3-R1 口径 |
| R3-R1-2 | `029a36857fae9febe6f22d952de9686865a08d5f` | `94d57065b78f3a5510c525bd67e1da57a2f9fcff` | docs(ncm2-a26-r3-r1): 台账提交链 / 指纹 / Raw 核验结论回填 |
| R3-R1-3 | `bcf634d81bd8b6a279c30699435298abc5bddd75` | `029a36857fae9febe6f22d952de9686865a08d5f` | docs(ncm2-a26-r3-r1): 回填 R3-R1-2 自身提交 SHA（收口笔自指回填，非业务改动） |

### 15.3 修改文件清单

#### 15.3.1 业务源码

- `src/ncm2/library/tag_recovery_writer.py`（修改）：`apply_recovery(..., snapshot=...)` 强制绑定已确认预览快照；新增 `capture(preview)` 由本次预览构造快照；快照要素 fail-closed 校验（缺失 / 缺原简介 / 缺更新时间 / 时间格式无效 / book_id 不一致），不回退当前库内容冒充快照；简介与 `updated_at` 逐项比对快照，标签同时落在实时与快照允许集合；批量 `scope` 每本条目为快照对象，绑定原简介 / 时间 / book_id / 允许候选集合；去重短路先于快照冲突比对；事务内乐观并发检查保留不弱化。
- `src/ncm2/library/models.py`（修改）：追加冻结数据类 `RecoverySnapshot(book_id, original_summary, updated_at, allowed_tags)`；其余结构未改。

#### 15.3.2 隔离测试

- `tests/test_tag_recovery_writer.py`（修改，28 例）：既有单本 / 批量 / 撤销 / 去重 / 身份字段 / 空简介 / 首尾空格换行等用例同步改为先 `prepare` 取快照、`capture` 生成快照再携带同一份快照执行；新增快照缺失、缺原简介、缺更新时间、两者都缺、时间格式无效、book_id 不一致、预览后简介被改、预览后 `updated_at` 变化、预览后版本归属变化、批量缺某本简介快照独立拒绝、拒绝路径不写库不伪造 `MetadataOpRecord` 等场景。

#### 15.3.3 文档

- `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md`：追加 §10.13 R3-R1 段，更新测试数字（R3 编排 28 / 合计 69 / 全量 1529）。
- `docs/NCM2.0_新旧功能映射表.md`：A26 条目补 R3-R1 快照强制绑定口径与测试数。
- `docs/NCM2.0_第二阶段专题覆盖矩阵.md`：§07 第 7 条同步 R3-R1 进展与隔离测试数 28。

> 本轮 `tag_recovery_service.py` / `test_tag_recovery_service.py` 与 R2 既有 `ui/pages/__init__.py` / `ui/main_window.py` / `ui/app.py` / `tag_recovery_page.py` / `test_tag_recovery_ui.py` 未改动，blob 沿用已核验值。

### 15.4 文件指纹（提交前本地口径，收口笔按最终 HEAD 重算）

| 文件 | blob SHA1 | 字节 | SHA-256 前 16 | 备注 |
| --- | --- | --- | --- | --- |
| `src/ncm2/library/tag_recovery_writer.py` | `cd8998f6da5a8000422e906d23dfcf2a5250e4f3` | 18262 | `31ac4ed0441b0729` | R3-R1 快照强制绑定编排 |
| `src/ncm2/library/models.py` | `49bbc62bc05b520917fb3c4b11c155b1ff43e3ba` | 17199 | `eaa2e21b9e4cbe65` | 追加 `RecoverySnapshot` |
| `tests/test_tag_recovery_writer.py` | `577fae6bbefc3526e94b3ac444b3184a03300cf6` | 17673 | `727fa91a0337ed0c` | R3-R1 隔离测试 28 例 |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `5fd0c547007c6164c86c38703bde1c191df59c9e` | 64870 | `db99b5049bfdb7cf` | §10.13 R3-R1 段 |
| `docs/NCM2.0_新旧功能映射表.md` | `e3171708014d87c8304ccf6dead2fd5033100c33` | 54057 | `02fb91f5223fcb12` | A26 补 R3-R1 口径 |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `1f251adc9ee58ebebc30635b353699255d440511` | 40160 | `b508fa849f90d0e6` | §07 第 7 条 |

> 台账自身 blob 随收口笔变化，按自指口径不列入指纹表。R3 既有未改文件与服务层 `tag_recovery_service.py` / `test_tag_recovery_service.py` 沿用已核验指纹。

### 15.5 测试结果

**Linux（云主机 vm）**
- 环境：Debian/Ubuntu Linux x86_64；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.10；`QT_QPA_PLATFORM=offscreen`；`PYTHONPATH=src`。
- R1 服务层定向：`pytest tests/test_tag_recovery_service.py -q` → **21 passed**。
- R3-R1 回填 / 撤销编排定向：`pytest tests/test_tag_recovery_writer.py -q` → **28 passed**。
- R2/R2-R1/R2-R2 UI 定向：`pytest tests/test_tag_recovery_ui.py -q` → **20 passed**。
- 服务 + 编排 + UI 合计定向：**69 passed**。
- 全量命令：`pytest tests/ -q` → **1529 passed, 2 skipped, 1 failed**；唯一失败为 `test_archive_service.py::test_concurrent_archive_same_target_at_most_one_wins` 并发时序用例，单独复跑通过，与本轮 writer 改动无关；2 skipped 为 Windows 专用用例；104 条 warning 为既有 zipfile 重复名夹具告警，非断言失败。

**Windows（KEFIRA 本地 PC）**
- R3-R1 回填 / 撤销编排测试本轮**未在 Windows 复跑**；Linux 结果仅对 Linux 环境负责，不用 Linux 冒充 Windows 通过。
- 调查批次历史 Windows 记录保留不改写，明细见 `stage2d-impl_A26_历史标签恢复_windows_实测_result.txt`。

**未覆盖**：Qt/UI 独立进程组、base 全量未在 Windows 复跑；真实库 / 归档 / 备份不可达，真实恢复率与各类标签数量未实测；未接归档旧名 / 备份来源、未接回填 / 撤销 UI 按钮与落库界面；生产环境写入放行未开通。

### 15.6 Raw 逐字节核验

> 收口笔按 R3-R1-1 最终 HEAD 从 `raw.githubusercontent.com` 逐件下载核验 HTTP 200 / Content-Length / 下载字节 / 本地字节 / SHA-256 / blob，回填下表。台账自身 blob 自指豁免，不列入。

| 文件 | blob SHA1 | 字节 | 下载核验 | 结论 |
| --- | --- | --- | --- | --- |
| `src/ncm2/library/tag_recovery_writer.py` | `cd8998f6da5a8000422e906d23dfcf2a5250e4f3` | 18262 | HTTP 200 / CL 18262 / 下载 18262 / 本地 18262 / SHA-256 `31ac4ed0…cd120a73` 一致 | PASS |
| `src/ncm2/library/models.py` | `49bbc62bc05b520917fb3c4b11c155b1ff43e3ba` | 17199 | HTTP 200 / CL 17199 / 下载 17199 / 本地 17199 / SHA-256 `eaa2e21b…8889fd12` 一致 | PASS |
| `tests/test_tag_recovery_writer.py` | `577fae6bbefc3526e94b3ac444b3184a03300cf6` | 17673 | HTTP 200 / CL 17673 / 下载 17673 / 本地 17673 / SHA-256 `727fa91a…1a7bf7e9` 一致 | PASS |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `5fd0c547007c6164c86c38703bde1c191df59c9e` | 64870 | HTTP 200 / CL 64870 / 下载 64870 / 本地 64870 / SHA-256 `db99b504…5c26fadb` 一致 | PASS |
| `docs/NCM2.0_新旧功能映射表.md` | `e3171708014d87c8304ccf6dead2fd5033100c33` | 54057 | HTTP 200 / CL 54057 / 下载 54057 / 本地 54057 / SHA-256 `02fb91f5…21dc3393` 一致 | PASS |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `1f251adc9ee58ebebc30635b353699255d440511` | 40160 | HTTP 200 / CL 40160 / 下载 40160 / 本地 40160 / SHA-256 `b508fa84…acca9f70` 一致 | PASS |

**R3-R1 合计 6/6 PASS，0 FAIL**；无截断、无编码转义、无远端本地不一致。台账自身 blob 随收口笔变化，按自指口径不列入核验表。R3 既有未改文件与服务层 `tag_recovery_service.py` / `test_tag_recovery_service.py` 沿用已核验值。

### 15.7 R3-R1 边界与挂账

- 未改动已通过的简介拼接与逐字节保留逻辑、历史版 / 待核实 / 歧义候选拒绝规则；未绕过 `ProtectedOperationEntry` / `MetadataGateway`，未放宽授权或审计要求；未接 UI、未在 R2 页面加回填按钮；未连接正式资料库 / 正式资料目录 / 云端，未执行真实资料回填或撤销；未启动广告 C2。
- 本轮没有任何真实资料写回；隔离 SQLite 结果不宣称生产写入已获准。
- 挂账待后续：R2 预览页回填 / 撤销按钮接线与落库界面、生产环境写入放行授权、正式库只读全量统计、归档条目名核对、历史备份可用性核实、民间标签词表补充、多来源冲突比对、多版本错挂风险核对。

### 15.8 R3-R1 停止状态

R3-R1 到此停止，等待 ChatGPT 独立复核快照强制绑定源码、隔离测试证据与安全边界。复核通过前不自行宣布 R3 通过、不开发真实回填生产放行、不接归档旧名 / 备份来源，不启动下一批。


## 16. A26-R3-R2 复核修复：预览与 RecoverySnapshot 捕获时序一致 · 交付记录

### 16.1 基线与同步状态

| 项 | 值 |
| --- | --- |
| R3-R2 开工基线 | `9894b8b845b829bc968ec42ceef54fe3a389dd55`（R3-R1 收口），与 `origin/main` 一致；0 ahead / 0 behind，工作区干净 |
| NCM1 固定参考 | `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4` |
| 范围 | 仅预览快照捕获时序整改 + 隔离 SQLite 测试；不接 UI、不改已通过的提取 / 版本归属 / 指纹匹配 / 拼接 / 逐字节保留规则；不写回真实库、不连正式目录 / 云端 |

### 16.2 提交链

> 收口笔按最终 HEAD 回填父子 SHA 与链接；下表业务笔先占位，收口笔补齐。

| 笔 | HEAD | 父提交 | 说明 |
| --- | --- | --- | --- |
| R3-R2-1 | `d784839b40a9463fe8b274365467fc832e8aab56` | `9894b8b845b829bc968ec42ceef54fe3a389dd55` | feat(ncm2-a26-r3-r2): 预览携带预览时更新时间，capture 不查库；补报告/映射表/矩阵 R3-R2 口径 |
| R3-R2-2 | `d78d3f05a96e669927ee30d1d977d6000d9c1bf7` | `d784839b40a9463fe8b274365467fc832e8aab56` | docs(ncm2-a26-r3-r2): 台账提交链 / 指纹 / Raw 核验结论回填 |
| R3-R2-3 | `90e6c6413976db9208a0f66d8de306bfa48f8313` | `d78d3f05a96e669927ee30d1d977d6000d9c1bf7` | docs(ncm2-a26-r3-r2): 回填 R3-R2-2 自身提交 SHA（收口笔自指回填，非业务改动） |
| R3-R2-4 | `65f07acd0d8e343d9cea0f68b1a4543debc955e0` | `90e6c6413976db9208a0f66d8de306bfa48f8313` | docs(ncm2-a26-r3-r2): 台账提交链补列收口自指回填笔（R3-R2-3 自身 SHA） |

### 16.3 修改文件清单

#### 16.3.1 业务源码

- `src/ncm2/library/tag_recovery_service.py`（修改）：`preview_for_book()` 在读取 `BookRow` 的同一数据库会话内取 `updated_at` 转 ISO 串，随 `original_summary` / `preview_tags` 进入预览结果；不在预览完成后单独查库补填；`NOT_FOUND` / `ERROR` 分支不带更新时间。
- `src/ncm2/library/models.py`（修改）：`TagRecoveryPreview` 增加 `updated_at` 字段（ISO 串，缺省 `None`）。
- `src/ncm2/library/tag_recovery_writer.py`（修改）：`capture(preview)` 只从预览对象构造 `RecoverySnapshot`，不再查库；预览状态非成功 / 资料 ID 无效 / 缺更新时间返回 `None`；全部字段来自同一份预览；回填二次校验与网关乐观并发检查保留。

#### 16.3.2 隔离测试

- `tests/test_tag_recovery_writer.py`（修改，37 例）：新增预览时间与库记录一致、库内时间变化后 capture 保留旧时间、旧快照回填拒绝、改其他字段推进时间仍拒绝、capture 不访问数据库（桩替换 `db.session`）、预览失败 / 缺更新时间不生成有效快照、完整 prepare→capture→apply 成功、批量各本时间来自各自预览不交叉；既有逐字节保留 / 历史版 / 歧义 / 撤销冲突 / 审计失败 / 授权失败用例全部保留。

#### 16.3.3 文档

- `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md`：追加 §10.14 R3-R2 段，更新测试数字（R3 编排 37 / 合计 78 / 全量 1539）。
- `docs/NCM2.0_新旧功能映射表.md`：A26 条目补 R3-R2 时序口径与测试数。
- `docs/NCM2.0_第二阶段专题覆盖矩阵.md`：§07 第 7 条同步 R3-R2 进展与隔离测试数 37。

> 本轮 R2 既有 `ui/pages/__init__.py` / `ui/main_window.py` / `ui/app.py` / `tag_recovery_page.py` / `test_tag_recovery_ui.py` 与 `test_tag_recovery_service.py` 未改动，blob 沿用已核验值。

### 16.4 文件指纹（提交前本地口径，收口笔按最终 HEAD 重算）

| 文件 | blob SHA1 | 字节 | SHA-256 前 16 | 备注 |
| --- | --- | --- | --- | --- |
| `src/ncm2/library/tag_recovery_service.py` | `34f881885b01b562ee5d8b7a4435fc9541c5f6d7` | 15929 | `9792f7cc79283fc3` | 预览携带同会话 updated_at |
| `src/ncm2/library/models.py` | `6c21fa62367cf1ddc320d7e41754a1374ba4529d` | 17233 | `65bbfae8b961d32b` | `TagRecoveryPreview` 加 `updated_at` |
| `src/ncm2/library/tag_recovery_writer.py` | `fde88846f1fc219cfdadef3eba10af46ce7b0353` | 18757 | `42ea5cc839e60256` | `capture` 不查库 |
| `tests/test_tag_recovery_writer.py` | `58ef14c0c7be1cc87ae855c4fe89cf742d36b306` | 22336 | `114e32629f546f59` | R3-R2 隔离测试 37 例 |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `62d56bd3a4e0b822d35810e8ba848f8208bc20da` | 68363 | `96fafcea0931ee46` | §10.14 R3-R2 段 |
| `docs/NCM2.0_新旧功能映射表.md` | `1b458dfd3dd04a54922320122a3428f161f8c54a` | 54488 | `0d269b4e866a1972` | A26 补 R3-R2 口径 |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `f0c6b1a9a9299ad5020efd24a9bd6416ce291f27` | 40505 | `8ca867064a47aff3` | §07 第 7 条 |

> 台账自身 blob 随收口笔变化，按自指口径不列入指纹表。R3-R1 既有未改文件与 `test_tag_recovery_service.py` 沿用已核验指纹。

### 16.5 测试结果

**Linux（云主机 vm）**
- 环境：Debian/Ubuntu Linux x86_64；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.10；`QT_QPA_PLATFORM=offscreen`；`PYTHONPATH=src`。
- R1 服务层定向：`pytest tests/test_tag_recovery_service.py -q` → **21 passed**。
- R3-R2 回填 / 撤销编排定向：`pytest tests/test_tag_recovery_writer.py -q` → **37 passed**。
- R2/R2-R1/R2-R2 UI 定向：`pytest tests/test_tag_recovery_ui.py -q` → **20 passed**。
- 服务 + 编排 + UI 合计定向：**78 passed**。
- 全量命令：`pytest tests/ -q`
  - **首次（残留陈旧 `__pycache__`）**：**1 failed, 1538 passed, 2 skipped**；唯一失败 `tests/test_scheduler.py::test_concurrent_limit_one`（b 任务 3.0s 内未进入 succeeded，断言点在 `_wait_status` 超时，非并发峰值超限）。单项复跑仍失败。
  - **定位排查**：本轮 `9894b8b..HEAD` diff 未触碰 `src/ncm2/db`、`src/ncm2/tasks` 及 scheduler 任何代码；在基线 `9894b8b` 独立 worktree 单跑该用例 **1 passed**；删除当前仓全部陈旧 `__pycache__` 后，`tests/test_scheduler.py` 整组 **9 passed**；判定为陈旧字节码缓存导致的偶发问题，非本轮业务改动引入。
  - **清缓存后全量复跑**：**1539 passed, 2 skipped, 0 failed**（340.12s）。
  - 上一轮曾失败的 `test_archive_service.py::test_concurrent_archive_same_target_at_most_one_wins` 本轮首次即通过，单项复跑 **1 passed**；2 skipped 为 Windows 专用用例；104 条 warning 为既有 zipfile 重复名夹具告警，非断言失败。

**Windows（KEFIRA 本地 PC）**
- R3-R2 回填 / 撤销编排测试本轮**未在 Windows 复跑**；Linux 结果仅对 Linux 环境负责，不用 Linux 冒充 Windows 通过。
- 调查批次历史 Windows 记录保留不改写，明细见 `stage2d-impl_A26_历史标签恢复_windows_实测_result.txt`。

**未覆盖**：Qt/UI 独立进程组、base 全量未在 Windows 复跑；真实库 / 归档 / 备份不可达，真实恢复率与各类标签数量未实测；未接归档旧名 / 备份来源、未接回填 / 撤销 UI 按钮与落库界面；生产环境写入放行未开通。

### 16.6 Raw 逐字节核验

> 收口笔按 R3-R2-1 最终 HEAD 从 `raw.githubusercontent.com` 逐件下载核验 HTTP 200 / Content-Length / 下载字节 / 本地字节 / SHA-256 / blob，回填下表。台账自身 blob 自指豁免，不列入。

| 文件 | blob SHA1 | 字节 | 下载核验 | 结论 |
| --- | --- | --- | --- | --- |
| `src/ncm2/library/tag_recovery_service.py` | `34f881885b01b562ee5d8b7a4435fc9541c5f6d7` | 15929 | HTTP 200 / CL 15929 / 下载 15929 / 本地 15929 / SHA-256 `9792f7cc…f667e801` 一致 | PASS |
| `src/ncm2/library/models.py` | `6c21fa62367cf1ddc320d7e41754a1374ba4529d` | 17233 | HTTP 200 / CL 17233 / 下载 17233 / 本地 17233 / SHA-256 `65bbfae8…f6b8e417` 一致 | PASS |
| `src/ncm2/library/tag_recovery_writer.py` | `fde88846f1fc219cfdadef3eba10af46ce7b0353` | 18757 | HTTP 200 / CL 18757 / 下载 18757 / 本地 18757 / SHA-256 `42ea5cc8…51cc7397` 一致 | PASS |
| `tests/test_tag_recovery_writer.py` | `58ef14c0c7be1cc87ae855c4fe89cf742d36b306` | 22336 | HTTP 200 / CL 22336 / 下载 22336 / 本地 22336 / SHA-256 `114e3262…46124e0c` 一致 | PASS |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `62d56bd3a4e0b822d35810e8ba848f8208bc20da` | 68363 | HTTP 200 / CL 68363 / 下载 68363 / 本地 68363 / SHA-256 `96fafcea…6f15b752` 一致 | PASS |
| `docs/NCM2.0_新旧功能映射表.md` | `1b458dfd3dd04a54922320122a3428f161f8c54a` | 54488 | HTTP 200 / CL 54488 / 下载 54488 / 本地 54488 / SHA-256 `0d269b4e…b031bb02` 一致 | PASS |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `f0c6b1a9a9299ad5020efd24a9bd6416ce291f27` | 40505 | HTTP 200 / CL 40505 / 下载 40505 / 本地 40505 / SHA-256 `8ca86706…f4cd4f2c` 一致 | PASS |

**R3-R2 合计 7/7 PASS，0 FAIL**；无截断、无编码转义、无远端本地不一致。台账自身 blob 随收口笔变化，按自指口径不列入核验表。R3-R1 既有未改文件与 `test_tag_recovery_service.py` 沿用已核验值。

### 16.7 R3-R2 边界与挂账

- 未改动已通过的标签提取、版本归属、指纹匹配规则与简介拼接 / 逐字节保留逻辑；未绕过 `ProtectedOperationEntry` / `MetadataGateway` / `LibraryWriter`，未放宽授权或审计；未接 UI、未加回填按钮；未连接正式资料库 / 正式资料目录 / 云端，未执行真实资料回填或撤销；未启动广告 C2。
- 本轮没有任何真实资料写回；隔离 SQLite 结果不宣称生产写入已获准。
- 挂账待后续：R2 预览页回填 / 撤销按钮接线与落库界面、生产环境写入放行授权、正式库只读全量统计、归档条目名核对、历史备份可用性核实、民间标签词表补充、多来源冲突比对、多版本错挂风险核对。

### 16.8 R3-R2 停止状态

R3-R2 到此停止，等待 ChatGPT 独立复核快照捕获时序源码、隔离测试证据与安全边界。复核通过前不自行宣布 R3 通过、不开发真实回填生产放行、不接归档旧名 / 备份来源，不启动下一批。

## 17. A26-R4：历史标题标签恢复 UI 接入与受控操作界面 · 交付记录

### 17.1 基线与同步状态

| 项 | 值 |
| --- | --- |
| R4 开工基线 | `8d21e72168f664ce4527bf53bd0bc3be3b1b95f7`（R3-R2 收口），与 `origin/main` 一致；0 ahead / 0 behind，工作区干净 |
| NCM1 固定参考 | `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4` |
| 范围 | 把已通过复核的 R3 `TagRecoveryWriter` 受控回填 / 撤销编排接入既有 `TagRecoveryPage`：单本 / 批量标签选择、回填前差异预览、明确确认后受控回填、逐本结果、历史记录查看与符合条件者受控撤销；复用 R3 服务，不另造平行写回体系。不放宽生产授权屏障、不接归档旧名 / 备份来源、不写回真实库、不连正式目录 / 云端 |

### 17.2 提交链

> 收口笔按最终 HEAD 回填父子 SHA 与链接；下表业务笔先占位，收口笔补齐。

| 笔 | HEAD | 父提交 | 说明 |
| --- | --- | --- | --- |
| R4-1 | `d51b42e476c2dcf4f6b61869632997d66036067f` | `8d21e72168f664ce4527bf53bd0bc3be3b1b95f7` | feat(ncm2-a26-r4): 受控回填/撤销接入预览页，单本批量差异确认与逐本结果、记录撤销；补 R4 隔离测试与报告/映射/矩阵口径 |
| R4-2 | `dcb1b69d61fde4c7b1d0d7bc8610af975e7333d6` | `d51b42e476c2dcf4f6b61869632997d66036067f` | docs(ncm2-a26-r4): 台账提交链 / 指纹 / Raw 核验结论回填 |
| R4-3 | `81d97679189d2e6365ebce1b198d07047c391401` | `dcb1b69d61fde4c7b1d0d7bc8610af975e7333d6` | docs(ncm2-a26-r4): 回填 R4-2 自身提交 SHA（收口笔自指回填，非业务改动） |
| R4-4 | `58c1cf30171029939a7ecb9f3e7e84efc376ab46` | `81d97679189d2e6365ebce1b198d07047c391401` | docs(ncm2-a26-r4): 台账提交链补列收口自指回填笔（R4-3 自身 SHA） |

> R4-4 之后另有一笔仅台账定稿收口提交（无业务改动），最终 HEAD 以 `git rev-parse HEAD` 实取为准；台账自身 blob 随收口笔变化，按自指口径不列入指纹 / Raw 核验表。

### 17.3 修改文件清单

#### 17.3.1 业务源码

- `src/ncm2/ui/pages/tag_recovery_page.py`（修改）：构造新增可选 `writer`（`on_recover_single` / `on_recover_batch` / `on_undo` 回调参数保留给未来生产入队，本轮不传回调、走 writer 直调分支，与既有 `RecordsPage` 未注入回调时同构）。新增回填按钮组（确认回填本 / 批量回填所选 / 刷新回填记录）、回填结果表（资料 / 状态 / 是否变更 / 原因说明）、历史回填记录表（时间 / 资料 / 变更摘要 / 状态 / 可撤销）与撤销按钮。单本回填与批量收集均由当前内存预览条目经 `writer.capture(entry)` 生成本次 `RecoverySnapshot`，快照字段全部来自用户当前看到的这份预览，确认之后不重新 `prepare` 替代；批量每本使用各自预览生成的快照，不在批量预览结束后统一读库时间补齐。回填前展示原简介与回填后完整差异，提示原简介逐字节保留、标签置于简介首行；取消确认不调用写回入口、不产生写入。批量逐本独立结果，成功 / 跳过 / 冲突 / 拒绝 / 失败分列，部分成功不显整批成功，失败不自动重试。撤销仅调用 `writer.undo(op_id)`，遇后续修改由 writer 拒绝覆盖并展示冲突原因，页面不直接改库。writer 未装配 / 准入不可用时按钮禁用并明确提示，不显示虚假成功；清空、切换资料、刷新隐私状态时结果表 / 记录表 / 内存缓存同步清空；展示文本沿用既有 `_mask()` 脱敏，不反写业务对象或库内数据。
- `src/ncm2/ui/main_window.py`（修改）：主窗口构造新增 `tag_recovery_writer` 可选参数并存 `self._tag_recovery_writer`，构造 `TagRecoveryPage` 时 `writer=tag_recovery_writer`；服务仍按是否注入条件挂导航。
- `src/ncm2/ui/app.py`（修改）：在 `TagRecoveryService` 之后构造 `TagRecoveryWriter(db, service, entry=entry, writer=self.writer, grant_service=grant_service)`，复用既有 entry / LibraryWriter / 授权骨架，随 `tag_recovery_writer` 传入主窗口；保留既有 CRLF / 混合行尾。

#### 17.3.2 隔离测试

- `tests/test_tag_recovery_ui.py`（修改，35 例）：新增单本预览与标签选择；单本确认成功回填（身份字段不变）；取消确认不写库；预览后简介变化拒绝；预览后更新时间变化拒绝；批量各本使用独立快照；批量部分成功逐本独立展示、不伪装整批成功；批量失败不自动重试、失败本不留第二条记录；历史版 / 待核实 / 歧义候选不进入回填范围；隐私开关下结果与记录脱敏；成功回填后可撤销恢复原简介；撤销遇后续修改拒绝覆盖；授权缺失 UI 不绕过、不显示成功；审计失败 UI 不显示成功；清空 / 切换资料 / 刷新隐私后无残留。既有只读预览、历史版 / 待核实 / 歧义拒绝、撤销冲突、审计失败、授权失败用例全部保留。全部用例装配真实 `TagRecoveryPage` / `TagRecoveryWriter` / `TagRecoveryService` / `LibraryWriter` / `ProtectedOperationEntry`，隔离 SQLite + 虚构夹具，非测试内模拟。

#### 17.3.3 文档

- `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md`：追加 §10.15 R4 段，更新测试数字（服务 21 / 编排 37 / UI 35 / 合计 93 / 全量 1554）。
- `docs/NCM2.0_新旧功能映射表.md`：A26 条目补 R4 UI 接入口径与测试数，未实现项移除回填 / 撤销 UI 接线。
- `docs/NCM2.0_第二阶段专题覆盖矩阵.md`：§07 第 7 条同步 R4 进展与隔离测试数 35。

> 本轮 R3 服务层 `tag_recovery_service.py` / `tag_recovery_writer.py` / `models.py` 与 `test_tag_recovery_writer.py` / `test_tag_recovery_service.py` 未改动，blob 沿用已核验值。

### 17.4 文件指纹（提交前本地口径，收口笔按最终 HEAD 重算）

| 文件 | blob SHA1 | 字节 | SHA-256 前 16 | 备注 |
| --- | --- | --- | --- | --- |
| `src/ncm2/ui/app.py` | `0e4f01d7c64e9ad54cad3cc187e177f97b08de0b` | 9013 | `c23740d5925387c` | 装配 writer 传主窗口，保留混合行尾 |
| `src/ncm2/ui/main_window.py` | `82eb0eb2d31bbeb3b25f5fcf2f00f8f0428e41b4` | 21096 | `f5209115bfbff5c` | 增 `tag_recovery_writer` 参数传页 |
| `src/ncm2/ui/pages/tag_recovery_page.py` | `2bacae1d8cd6d1464fc5b000cb3e82dfb7307e58` | 32855 | `c9bee76c468b867` | R4 回填 / 批量 / 撤销 UI 与快照绑定 |
| `tests/test_tag_recovery_ui.py` | `33490ccf45b2fc0ff075980e5c240a903f2bc77b` | 29621 | `a085f256f5cc88e` | R4 隔离测试 35 例 |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `71351ac5b27fa0b5b045b6b6fa576090438ab9c0` | 72967 | `8b5dbf6167ef70f` | §10.15 R4 段 |
| `docs/NCM2.0_新旧功能映射表.md` | `e1c1e79b37f285aa9d2df436f89a1f74d4388c25` | 55329 | `fea58b3d173e6fd` | A26 补 R4 口径 |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `3356fbb8420452f18dbdc08c096e065e8dc73a55` | 41187 | `b44e6f8bd6a9494` | §07 第 7 条 |

> 台账自身 blob 随收口笔变化，按自指口径不列入指纹表。R3 既有未改文件与 `test_tag_recovery_service.py` 沿用已核验指纹。

### 17.5 测试结果

**Linux（云主机 vm）**
- 环境：Debian/Ubuntu Linux x86_64；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.10；`QT_QPA_PLATFORM=offscreen`；`PYTHONPATH=src`。
- R1 服务层定向：`pytest tests/test_tag_recovery_service.py -q` → **21 passed**。
- R3 回填 / 撤销编排定向：`pytest tests/test_tag_recovery_writer.py -q` → **37 passed**。
- R2/R2-R1/R2-R2/R4 UI 定向：`pytest tests/test_tag_recovery_ui.py -q` → **35 passed**。
- 服务 + 编排 + UI 合计定向：**93 passed**（另历史调查批次 `test_ncm2_tag_recovery_investigation.py` 10 例自包含模拟，与生产链路分开）。
- 全量命令：`pytest -q`
  - **首次（先清全部陈旧 `__pycache__`）**：**1554 passed, 2 skipped, 0 failed**（305.40s）；未出现并发时序用例失败，无需单项复跑。2 skipped 为 Windows 专用用例；104 条 warning 为既有 zipfile 重复名夹具告警，非断言失败。
  - 上一轮曾失败的 `test_archive_service.py::test_concurrent_archive_same_target_at_most_one_wins` 本轮首次即通过；本轮全量首次结果如实记录，未抹掉任何历史首次失败记录。

**Windows（KEFIRA 本地 PC）**
- R4 UI / 服务 / 编排测试本轮**未在 Windows 复跑**；Linux 结果仅对 Linux 环境负责，不用 Linux 冒充 Windows 通过。
- 调查批次历史 Windows 记录保留不改写，明细见 `stage2d-impl_A26_历史标签恢复_windows_实测_result.txt`。

**未覆盖**：Qt/UI 独立进程组、base 全量未在 Windows 复跑；真实库 / 归档 / 备份不可达，真实恢复率与各类标签数量未实测；未接归档旧名 / 备份来源；生产环境写入放行未开通。

### 17.6 Raw 逐字节核验

> 收口笔按 R4-1 最终 HEAD 从 `raw.githubusercontent.com` 逐件下载核验 HTTP 200 / Content-Length / 下载字节 / 本地字节 / SHA-256 / blob，回填下表。台账自身 blob 自指豁免，不列入。

| 文件 | blob SHA1 | 字节 | 下载核验 | 结论 |
| --- | --- | --- | --- | --- |
| `src/ncm2/ui/app.py` | `0e4f01d7c64e9ad54cad3cc187e177f97b08de0b` | 9013 | HTTP 200 / CL 9013 / 下载 9013 / 本地 9013 / SHA-256 `c23740d5…b1d2137` 一致 | PASS |
| `src/ncm2/ui/main_window.py` | `82eb0eb2d31bbeb3b25f5fcf2f00f8f0428e41b4` | 21096 | HTTP 200 / CL 21096 / 下载 21096 / 本地 21096 / SHA-256 `f5209115…00f5a8427` 一致 | PASS |
| `src/ncm2/ui/pages/tag_recovery_page.py` | `2bacae1d8cd6d1464fc5b000cb3e82dfb7307e58` | 32855 | HTTP 200 / CL 32855 / 下载 32855 / 本地 32855 / SHA-256 `c9bee76c…fdcaa418e` 一致 | PASS |
| `tests/test_tag_recovery_ui.py` | `33490ccf45b2fc0ff075980e5c240a903f2bc77b` | 29621 | HTTP 200 / CL 29621 / 下载 29621 / 本地 29621 / SHA-256 `a085f256…784cc8f7` 一致 | PASS |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `71351ac5b27fa0b5b045b6b6fa576090438ab9c0` | 72967 | HTTP 200 / CL 72967 / 下载 72967 / 本地 72967 / SHA-256 `8b5dbf61…52ab18e2b` 一致 | PASS |
| `docs/NCM2.0_新旧功能映射表.md` | `e1c1e79b37f285aa9d2df436f89a1f74d4388c25` | 55329 | HTTP 200 / CL 55329 / 下载 55329 / 本地 55329 / SHA-256 `fea58b3d…0dd1b69a7` 一致 | PASS |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `3356fbb8420452f18dbdc08c096e065e8dc73a55` | 41187 | HTTP 200 / CL 41187 / 下载 41187 / 本地 41187 / SHA-256 `b44e6f8b…6fe3d2424` 一致 | PASS |

**R4 合计 7/7 PASS，0 FAIL**；无截断、无编码转义、无远端本地不一致。台账自身 blob 随收口笔变化，按自指口径不列入核验表。R3 既有未改文件与 `test_tag_recovery_service.py` 沿用已核验值。

### 17.7 R4 边界与挂账

- 未改动已通过的标签提取、版本归属、指纹匹配规则与简介拼接 / 逐字节保留逻辑；未绕过 `ProtectedOperationEntry` / `MetadataGateway` / `LibraryWriter`，未放宽授权或审计要求；未在 UI 层直连数据库写入；未连接正式资料库 / 正式资料目录 / 云端，未执行真实资料回填或撤销；未解除生产授权屏障；隔离 SQLite 结果不冒充生产写入获准；未接归档旧名 / 历史备份来源；未启动广告 C2。
- 本轮没有任何真实资料写回；隔离 SQLite 结果不宣称生产写入已获准。
- 挂账待后续：生产环境写入放行授权、正式库只读全量统计、归档条目名核对、历史备份可用性核实、民间标签词表补充、多来源冲突比对、多版本错挂风险核对；回调入队链路（`on_recover_single` / `on_recover_batch` / `on_undo`）保留参数位，待生产放行形态接入。

### 17.8 R4 停止状态

R4 到此停止，等待 ChatGPT 独立复核回填 / 撤销 UI 接入源码、隔离测试证据与安全边界。复核通过前不自行宣布 A26 全部完成、不开发真实回填生产放行、不接归档旧名 / 备份来源，不启动下一批。

## 18. A26-R4-R1 复核修复：受控回填 / 撤销界面准入不可用状态 fail-closed · 交付记录

### 18.1 基线与同步状态

| 项 | 值 |
| --- | --- |
| R4-R1 开工基线 | `711e156bf0619fe117226ee734bc19f322b14c66`（R4 收口），与 `origin/main` 一致；0 ahead / 0 behind，工作区干净 |
| NCM1 固定参考 | `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4` |
| 范围 | 仅修正回填 / 撤销界面准入不可用状态判定；不扩展功能、不重做 R3 服务层；不改 ProtectedOperationEntry / 审计 / 许可 / 锁 / 模式栅栏 / MetadataGateway / LibraryWriter 既有安全机制；不连正式库 / 目录 / 云端，不执行真实回填或撤销 |

### 18.2 提交链

> 收口笔按最终 HEAD 回填父子 SHA 与链接；下表业务笔先占位，收口笔补齐。

| 笔 | HEAD | 父提交 | 说明 |
| --- | --- | --- | --- |
| R4-R1-1 | `cc650b2821453f30d903a83239da8f1a59078427` | `711e156bf0619fe117226ee734bc19f322b14c66` | fix(ncm2-a26-r4-r1): 回填/撤销准入 fail-closed，unavailable/disabled/hidden 一律禁用，处理函数保留执行前准入复核；补隔离测试与报告/映射/矩阵口径 |
| R4-R1-2 | `f62cfe08bbafa04a71cdf407122671c840ccb2b8` | `cc650b2821453f30d903a83239da8f1a59078427` | docs(ncm2-a26-r4-r1): 台账提交链 / 指纹 / Raw 核验结论回填 |
| R4-R1-3 | `485c79dde9b447520a17841239024aad18f899d9` | `f62cfe08bbafa04a71cdf407122671c840ccb2b8` | docs(ncm2-a26-r4-r1): 回填 R4-R1-2 自身提交 SHA（收口笔自指回填，非业务改动） |
| R4-R1-4 | `281f953632c8953f9a6f312bf63b5b2943d800e5` | `485c79dde9b447520a17841239024aad18f899d9` | docs(ncm2-a26-r4-r1): 台账定稿收口，回填 R4-R1-3 自身 SHA |
| R4-R1-5 | `603f3498127052f9191d0e591109cdf8551450b0` | `281f953632c8953f9a6f312bf63b5b2943d800e5` | docs(ncm2-a26-r4-r1): 台账定稿收口（无业务改动） |
| R4-R1-6 | `db0f1ae2cd8bca37325c77d9579815d661e9bf7b` | `603f3498127052f9191d0e591109cdf8551450b0` | docs(ncm2-a26-r4-r1): 台账补列定稿收口笔（无业务改动） |

> R4-R1-6 为最终定稿收口笔（无业务改动）；其后若仍有台账自指回填笔，最终 HEAD 以 `git rev-parse HEAD` 实取为准。台账自身 blob 随收口笔变化，按自指口径不列入指纹 / Raw 核验表。

### 18.3 修改文件清单

#### 18.3.1 业务源码

- `src/ncm2/ui/pages/tag_recovery_page.py`（修改）：新增 `_action_allowed()`，仅 Writer 已装配且准入状态明确为 `enabled` 才放行；`unavailable` / `disabled` / `hidden` 一律不可操作。`_apply_action_states()` 按该判定启用 / 禁用，`hidden` 隐藏入口，其余不可用态可见但禁用并给只读提示；`entry_state` 调用包异常兜底为 `disabled`。三个处理函数（单本回填 / 批量回填 / 撤销）保留执行前检查：Writer 装配判断之外再经 `_action_allowed()` 复核准入，不只依赖按钮 enabled；不可用直接提示返回，不调用写回入口。

#### 18.3.2 隔离测试

- `tests/test_tag_recovery_ui.py`（修改，45 例）：新增 10 例——Writer 未装配三按钮禁用；Writer 装配但闸门未装配（unavailable）三按钮禁用；决策不可取得（gate 返回 None）三按钮禁用；DENIED → hidden 隐藏且禁用；RESTRICTED 可见但禁用；ALLOWED + Writer 装配才启用；直接调用处理函数在 unavailable / denied 态不写库不留痕；隐私切换与刷新后按钮态保持正确。既有成功回填、撤销、授权失败、审计失败用例保留（授权 / 审计用例注入允许桩闸门放行 UI，再由 Writer 执行层拒绝）。

#### 18.3.3 文档

- `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md`：追加 §10.16 R4-R1 段，更新测试数字（UI 45 / 合计 103 / 全量 1564）。
- `docs/NCM2.0_新旧功能映射表.md`：A26 条目补 R4-R1 准入 fail-closed 口径与测试数。
- `docs/NCM2.0_第二阶段专题覆盖矩阵.md`：§07 第 7 条同步 R4-R1 进展与隔离测试数 45。

> 本轮 R3 服务层 `tag_recovery_service.py` / `tag_recovery_writer.py` / `models.py` 与 `test_tag_recovery_writer.py` / `test_tag_recovery_service.py` 未改动，blob 沿用已核验值。

### 18.4 文件指纹（提交前本地口径，收口笔按最终 HEAD 重算）

| 文件 | blob SHA1 | 字节 | SHA-256 前 16 | 备注 |
| --- | --- | --- | --- | --- |
| `src/ncm2/ui/pages/tag_recovery_page.py` | `87e9fe7e8ad488fa415c29d50a86adc0ed29b52c` | 34100 | `bbd21c9342d4b69` | 准入 fail-closed 判定与执行前复核 |
| `tests/test_tag_recovery_ui.py` | `6b2e0cba59baa9d708b3d471fc29a1df610eaaee` | 35854 | `6736acdf700e6306` | R4-R1 隔离测试 45 例 |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `b2922d96b379ea2a98d7d908a61605f3a53e42be` | 76070 | `295e0dcc1470ed0` | §10.16 R4-R1 段 |
| `docs/NCM2.0_新旧功能映射表.md` | `d058cba1ae697c4c0563f1b2ca3d43c979df3e9b` | 55800 | `0788345900cccf1` | A26 补 R4-R1 口径 |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `4a7b19f7ddd4d91eac4e5e76b75c884b602690da` | 41664 | `8f87b0b0ca6b54b` | §07 第 7 条 |

> 台账自身 blob 随收口笔变化，按自指口径不列入指纹表。R3 既有未改文件与 `test_tag_recovery_service.py` 沿用已核验指纹。

### 18.5 测试结果

**Linux（云主机 vm）**
- 环境：Debian/Ubuntu Linux x86_64；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.10；`QT_QPA_PLATFORM=offscreen`；`PYTHONPATH=src`。
- R1 服务层定向：`pytest tests/test_tag_recovery_service.py -q` → **21 passed**。
- R3 回填 / 撤销编排定向：`pytest tests/test_tag_recovery_writer.py -q` → **37 passed**。
- R2/R2-R1/R2-R2/R4/R4-R1 UI 定向：`pytest tests/test_tag_recovery_ui.py -q` → **45 passed**。
- 服务 + 编排 + UI 合计定向：**103 passed**（另历史调查批次 10 例自包含模拟，与生产链路分开）。
- 全量命令：`pytest -q`
  - **开发阶段首次全量**：**1 failed, 1563 passed, 2 skipped**；唯一失败 `tests/test_scheduler.py::test_concurrent_limit_one`（3.0s 等待阈值内未进入 succeeded）。
  - **定位排查**：本轮 `711e156..HEAD` diff 未触碰 `src/ncm2/db`、`src/ncm2/tasks` 及 scheduler 任何代码；在基线 `711e156` 独立 worktree 单跑该用例 3 次均通过；删除当前仓全部陈旧 `__pycache__` 后 `tests/test_scheduler.py` 整组 **9 passed**；判定为环境负载下的偶发时序抖动，非本轮业务改动引入。
  - **清缓存后全量复跑**：**1564 passed, 2 skipped, 0 failed**（309.25s）。
  - **收口前全量复跑（task-10）**：**1564 passed, 2 skipped, 0 failed**（304.72s，104 warnings），无新增失败。2 skipped 为 Windows 专用用例；104 条 warning 为既有 zipfile 重复名夹具告警与 SQLAlchemy 弃用告警，非断言失败。开发阶段首次失败记录如实保留，未抹掉。

**Windows（KEFIRA 本地 PC）**
- R4-R1 UI / 服务 / 编排测试本轮**未在 Windows 复跑**；Linux 结果仅对 Linux 环境负责，不用 Linux 冒充 Windows 通过。
- 调查批次历史 Windows 记录保留不改写，明细见 `stage2d-impl_A26_历史标签恢复_windows_实测_result.txt`。

**未覆盖**：Qt/UI 独立进程组、base 全量未在 Windows 复跑；真实库 / 归档 / 备份不可达，真实恢复率与各类标签数量未实测；未接归档旧名 / 备份来源；生产环境写入放行未开通。

### 18.6 Raw 逐字节核验

> 收口笔按 R4-R1-1 最终 HEAD 从 `raw.githubusercontent.com` 逐件下载核验 HTTP 200 / Content-Length / 下载字节 / 本地字节 / SHA-256 / blob，回填下表。台账自身 blob 自指豁免，不列入。

| 文件 | blob SHA1 | 字节 | 下载核验 | 结论 |
| --- | --- | --- | --- | --- |
| `src/ncm2/ui/pages/tag_recovery_page.py` | `87e9fe7e8ad488fa415c29d50a86adc0ed29b52c` | 34100 | HTTP 200；Content-Length 34100；下载 34100 / 本地 34100；SHA-256 `bbd21c9342d4b6923dc76ae73d8cf95241e1ba6e770b8ef18b183fdb26dab503` 两端一致 | 通过 |
| `tests/test_tag_recovery_ui.py` | `6b2e0cba59baa9d708b3d471fc29a1df610eaaee` | 35854 | HTTP 200；Content-Length 35854；下载 35854 / 本地 35854；SHA-256 `6736acdf700e63068701549d1e5b3086a95bda7c4580405f5263cd5d7f8650c5` 两端一致 | 通过 |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `b2922d96b379ea2a98d7d908a61605f3a53e42be` | 76070 | HTTP 200；Content-Length 76070；下载 76070 / 本地 76070；SHA-256 `295e0dcc1470ed09afb5f1651464046263706ae305e468c66338f57acbe1eb40` 两端一致 | 通过 |
| `docs/NCM2.0_新旧功能映射表.md` | `d058cba1ae697c4c0563f1b2ca3d43c979df3e9b` | 55800 | HTTP 200；Content-Length 55800；下载 55800 / 本地 55800；SHA-256 `0788345900cccf1c138cd9ea02fe367f36e9ee9b5bcaeeae9bd0e397612cf483` 两端一致 | 通过 |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `4a7b19f7ddd4d91eac4e5e76b75c884b602690da` | 41664 | HTTP 200；Content-Length 41664；下载 41664 / 本地 41664；SHA-256 `8f87b0b0ca6b54b9266c8e92a728fe55d89acfc6f05815ec6b48cfe4a878c8a8` 两端一致 | 通过 |

Raw 前缀：`https://raw.githubusercontent.com/loriYu/AO3Reader/cc650b2821453f30d903a83239da8f1a59078427/_tmp-ncm2-stage2d/ncm2/`（中文路径 URL 编码后下载）。5 件 blob 与本地 `git hash-object` 一致，字节逐字节相等。

### 18.7 R4-R1 边界与挂账

- 未改动已通过的标签提取、版本归属、指纹匹配、快照捕获、简介拼接、回填、撤销业务逻辑；未绕过 `ProtectedOperationEntry` / `MetadataGateway` / `LibraryWriter`，未放宽授权或审计；未将 unavailable 转换为 enabled，未通过 isolated_test / legacy 或其他方式绕过准入；未在 UI 层直连数据库写入；未连接正式资料库 / 正式资料目录 / 云端，未执行真实资料回填或撤销；未解除生产授权屏障；隔离 SQLite 结果不冒充生产写入获准；未接归档旧名 / 历史备份来源；未启动广告 C2。
- 本轮没有任何真实资料写回；隔离 SQLite 结果不宣称生产写入已获准。
- 挂账待后续：生产环境写入放行授权、正式库只读全量统计、归档条目名核对、历史备份可用性核实、民间标签词表补充、多来源冲突比对、多版本错挂风险核对；回调入队链路保留参数位，待生产放行形态接入。

### 18.8 R4-R1 停止状态

R4-R1 到此停止，等待 ChatGPT 独立复核准入 fail-closed 源码、隔离测试证据与安全边界。复核通过前不自行宣布 A26 完成、不开发真实回填生产放行、不接归档旧名 / 备份来源，不启动下一批。

## 19. A26-R5：归档旧名与历史备份来源调查及接入规划 · 交付记录

### 19.1 基线与同步状态

| 项 | 值 |
| --- | --- |
| R5 开工基线 | `a62c26a2e051410196aebd38924e809df77dc880`（R4-R1 收口），与 `origin/main` 一致；0 ahead / 0 behind，工作跟踪文件干净 |
| NCM1 固定参考 | `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4` |
| 范围 | 只读调查：梳理 NCM2 归档服务 / 表结构 / 关联键，NCM1 旧库与备份证据位置，给出接入方案、恢复率可测量性结论与下一批最小范围；**不新增业务代码、不改 R3/R4 已通过的写回与撤销逻辑** |

### 19.2 调查结论摘要

- **已在源码层确认存在的证据结构**：NCM2 `BookFileRow.original_name/sha256/source_path`、`BookVersionRow`、`ArchiveEntryRow`；NCM1 归档包内索引（真源，`book_id/title/author/files: file_id/inner_name/size/sha256/is_current`）、外部 `archive_index.json` 缓存、`software_backup_*.zip` 整库软件备份、`library-*-before-title.db` 规范化前快照。
- **本环境不可达**：NCM1 正式库、真实归档 ZIP、软件备份包、规范化前库快照与旧索引 JSON、云端旧副本；留存比例、跨库回连成功率、冲突比例均未实测。
- **跨库关联前提**：NCM1/NCM2 为两套独立库，`book_id/file_id` 不相等；回连只能 sha256 优先（双方齐备必须一致）、题名/作者辅助，沿用现有 `_matches` 指纹匹配与 `_resolve_version` 版本归属口径。
- **恢复率不可测量**：分桶（原始文件名 / 归档旧名 / 历史备份 / 多源交叉 / 冲突或无法确认）当前无真实数据可统计；候选数、词表命中数不计入成功恢复。
- 详细证据行号、关联键可靠性表、接入方案与风险见调查报告 §10.17。

### 19.3 修改文件清单

#### 19.3.1 业务源码 / 隔离测试

无。本轮未改 `src/ncm2/` 任何业务代码，未新增或修改测试文件；R3 服务层、R4 页面与既有测试 blob 沿用 R4-R1 已核验值。

#### 19.3.2 文档

- `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md`：追加 §10.17 R5 专项（来源盘点、可达性、关联键可靠性、接入方案、恢复率可测量性、下一批最小范围与风险、边界声明）。
- `docs/NCM2.0_新旧功能映射表.md`：A26 条目补 R5 归档旧名 / 备份调查结论。
- `docs/NCM2.0_第二阶段专题覆盖矩阵.md`：§07 第 7 条补 R5 只读调查口径。
- 本台账（§19）。

### 19.4 提交链

> 收口笔按最终 HEAD 回填父子 SHA；R5 无业务代码改动，文档提交链如下。

| 笔 | HEAD | 父提交 | 说明 |
| --- | --- | --- | --- |
| R5-1 | `96fc1e83235f95c8b72da40194375946201f78d2` | `a62c26a2e051410196aebd38924e809df77dc880` | docs(ncm2-a26-r5): 归档旧名/历史备份来源只读调查报告 + 映射表/矩阵口径 |
| R5-2 | `7de6f3e25cf4d949dfe444481cbe2e3020505d14` | `96fc1e83235f95c8b72da40194375946201f78d2` | docs(ncm2-a26-r5): 台账提交链 / 指纹 / Raw 核验回填 |
| R5-3 | `ada1bc3209aa7e770e4b143a826445556e4e8221` | `7de6f3e25cf4d949dfe444481cbe2e3020505d14` | docs(ncm2-a26-r5): 台账 R5-2 HEAD 自指回填（最终收口笔） |

> R5-3 为最终定稿收口笔（无业务改动）；其后若仍有台账自指回填笔，最终 HEAD 以 `git rev-parse HEAD` 实取为准。台账自身 blob 随收口笔变化，按自指口径不列入指纹 / Raw 核验表。

### 19.5 测试结果

**Linux（云主机 vm）**
- A26 定向（service 21 + writer 37 + UI 45）：**103 passed**。
- 全量回归：**1564 passed, 2 skipped, 0 failed**（304.54s，104 warnings）。
- 本轮为纯文档改动，未触达业务代码；定向 / 全量结果用于确认无回归。2 skipped 为 Windows 专用用例；warning 为既有 zipfile 重复名 / SQLAlchemy 弃用告警，非断言失败。

**Windows（KEFIRA 本地 PC）**
- R5 本轮未在 Windows 复跑；Linux 结果仅对 Linux 环境负责，不用 Linux 冒充 Windows 通过。历史 Windows 记录保留不改写。

**未覆盖**：真实库 / 归档 / 备份不可达，真实恢复率、归档旧名留存比例、跨库回连成功率均未实测；隔离夹具结果不冒充生产恢复率。

### 19.6 Raw 逐字节核验

> 收口笔按 R5-1 最终 HEAD 从 `raw.githubusercontent.com` 逐件下载核验 HTTP 200 / Content-Length / 字节 / SHA-256 / blob，回填下表。台账自身 blob 自指豁免，不列入。

| 文件 | blob SHA1 | 字节 | 下载核验 | 结论 |
| --- | --- | --- | --- | --- |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `43a900ec9693d8d86892d5b189b225bedda2c634` | 87116 | HTTP 200；Content-Length 87116；下载 87116 / 本地 87116；SHA-256 `c1f125e791899cda186cfd2d32b6c8aa0ebc3364b246066062193c688d2a19df` 两端一致 | 通过 |
| `docs/NCM2.0_新旧功能映射表.md` | `e9ae358c9838bf77f344a6dd476bf48f07e47ff8` | 56672 | HTTP 200；Content-Length 56672；下载 56672 / 本地 56672；SHA-256 `4275883f54c37554a533eace751267e6a59b1b5c46edf06cf6b4f0374e7178ab` 两端一致 | 通过 |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `0302de33385556f025ec4643d8bff04bfb9d169f` | 42334 | HTTP 200；Content-Length 42334；下载 42334 / 本地 42334；SHA-256 `1dc4e5517eb6099e5131cd6a709ea7e0bc8c66835a5dcdd0863e74df94ae1070` 两端一致 | 通过 |

Raw 前缀：`https://raw.githubusercontent.com/loriYu/AO3Reader/96fc1e83235f95c8b72da40194375946201f78d2/_tmp-ncm2-stage2d/ncm2/`（中文路径 URL 编码后下载）。3 件 blob 与本地 `git hash-object` 一致，字节逐字节相等。

### 19.7 R5 边界与挂账

- 未扫描或修改用户真实归档文件；未连接正式资料库 / 正式资料目录 / 云端；未上传、迁移、删除或覆盖任何云端对象；未改动 R3/R4 已通过的写回与撤销逻辑；未降低 SHA、路径冲突、版本归属及歧义候选的 fail-closed 规则；未启动广告 C2。
- 挂账待后续（取得只读访问后）：真实旧库 / 归档 ZIP / 备份的只读枚举与回连；归档旧名与历史备份候选接入；恢复率五桶只读统计；与现有受控回填 / 撤销 / 准入闸门对接。

### 19.8 R5 停止状态

R5 到此停止，等待 ChatGPT 独立复核调查报告与源码证据。复核通过前不自行宣布 A26 全部完成、不接入归档旧名 / 备份来源、不开发真实回填生产放行，不启动下一批。

## 20. A26-R5-R1：跨库 SHA 指纹冲突降级匹配表述文档修正 · 交付记录

### 20.1 基线与范围

| 项 | 值 |
| --- | --- |
| R5-R1 开工基线 | `3608bfd7a6001c0e3c4cd949f96920c4b986b939`（R5 收口 HEAD），与 `origin/main` 一致 |
| 问题 | 调查报告 §10.17.4 归档 ZIP 包内索引 B 行写作“SHA 缺失 / 冲突时降级路径或题名匹配”，与已通过的 R1 `_matches()` 规则歧义：SHA 冲突不得被路径 / 文件名 / 题名 / 作者覆盖 |
| 范围 | 仅修正三份文档中的规则表述；**不改 `_matches()` 源码、不新增测试、不接入归档 / 备份来源** |

### 20.2 统一后的指纹匹配口径（与 R1 `_matches()` 一致）

1. 双方 SHA256 均非空且一致：允许按指纹匹配。
2. 双方 SHA256 均非空但不一致：明确判指纹冲突、结果 `unverified`；禁止再以相同路径、文件名、题名或作者覆盖该冲突。
3. 至少一方 SHA256 缺失：仅当双方非空且路径完全一致时，才允许使用既有 `_matches()` 降级条件做路径匹配。
4. 题名、作者、文件大小、章节数等只能作为辅助证据 / 人工核对线索，不得单独覆盖明确的 SHA 冲突。
5. 所有冲突候选继续留在明细，不进入当前简介拟恢复标签，不允许自动回填。

### 20.3 修改文件清单（仅文档）

- `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md`：§10.17.4 B 行关联键 / 可靠性 / 风险列、§10.17.5 第 2 条、§10.17.7 风险第一条收紧为上述口径；§10.17.4 引导句同步收紧。
- `docs/NCM2.0_新旧功能映射表.md`：A26 条目 R5 跨库回连表述补指纹冲突不可覆盖、路径降级条件。
- `docs/NCM2.0_第二阶段专题覆盖矩阵.md`：§07 第 7 条 R5 口径同步收紧。
- 本台账（§20）。

无业务源码改动、无测试文件改动；R1 既有正确口径（报告 §10.2 附近 R1-R3 回归用例行）未改动。

### 20.4 测试结果

**Linux（云主机 vm）**
- A26 定向（service 21 + writer 37 + UI 45）：**103 passed**（13.00s）。
- 全量回归：**1564 passed, 2 skipped, 0 failed**（164.51s，104 warnings）。
- 本轮为纯文档表述修正，未触达业务代码；定向 / 全量用于确认无回归。

**Windows（KEFIRA 本地 PC）**
- R5-R1 本轮未在 Windows 复跑；Linux 结果仅对 Linux 负责，不用 Linux 冒充 Windows 通过。

### 20.5 提交链

| 笔 | HEAD | 父提交 | 说明 |
| --- | --- | --- | --- |
| R5-R1-1 | `bc1481a2d9f47393bbd624bfcce0d6278db91e84` | `3608bfd7a6001c0e3c4cd949f96920c4b986b939` | docs(ncm2-a26-r5-r1): 收紧跨库 SHA 指纹冲突降级匹配表述（报告/映射/矩阵） |
| R5-R1-2 | `86c547775de35b450c4204ff2b358e9e06006f04` | `bc1481a2d9f47393bbd624bfcce0d6278db91e84` | docs(ncm2-a26-r5-r1): 台账提交链 / 指纹 / Raw 核验回填 |
| R5-R1-3 | 以最终 `git rev-parse HEAD` 实取为准 | `86c547775de35b450c4204ff2b358e9e06006f04` | docs(ncm2-a26-r5-r1): 台账 R5-R1-2 HEAD 自指回填（最终收口笔） |

> R5-R1-3 为最终定稿收口笔（无业务改动）；其后若仍有台账自指回填笔，最终 HEAD 以 `git rev-parse HEAD` 实取为准。台账自身 blob 随收口笔变化，按自指口径不列入指纹 / Raw 核验表。

### 20.6 Raw 逐字节核验

> 收口笔按 R5-R1-1 最终 HEAD 从 `raw.githubusercontent.com` 逐件下载核验 HTTP 200 / Content-Length / 字节 / SHA-256 / blob，回填下表；台账自身 blob 自指豁免，不列入。

| 文件 | blob SHA1 | 字节 | 下载核验 | 结论 |
| --- | --- | --- | --- | --- |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `0f8792932bc7a223209e59d0d6303bdf72ce96bd` | 88014 | HTTP 200；Content-Length 88014；下载 88014 / 本地 88014；SHA-256 `982e539c2bdb27976efc5953fd6eb9431e0860b162ad4700edf78f2a35b1f2ce` 两端一致 | 通过 |
| `docs/NCM2.0_新旧功能映射表.md` | `cdaf8df5d3a756bd6639aae1e04f8d95cb719af3` | 56867 | HTTP 200；Content-Length 56867；下载 56867 / 本地 56867；SHA-256 `2d6642a410529fdeb44a90ede4cfc7240f9434f3bdad141bd4a0e6245661731c` 两端一致 | 通过 |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `093a8a0f276923a4a0be9af26485de6e792e8713` | 42514 | HTTP 200；Content-Length 42514；下载 42514 / 本地 42514；SHA-256 `f94cc10b4e9caa0f35c1c2b0daad45d1a481529017043e0e57b2850d98659002` 两端一致 | 通过 |

Raw 前缀：`https://raw.githubusercontent.com/loriYu/AO3Reader/bc1481a2d9f47393bbd624bfcce0d6278db91e84/_tmp-ncm2-stage2d/ncm2/`（中文路径 URL 编码后下载）。3 件 blob 与本地 `git hash-object` 一致，字节逐字节相等。

### 20.7 边界

- 只改文档，未改 `_matches()` 源码；未新增测试或业务实现；未连接正式数据库、归档目录、备份或云端；未扫描真实文件；未改变 A26-R1 至 R4 已通过实现；未启动广告 C2。本轮无真实资料回填或撤销。

### 20.8 R5-R1 停止状态

R5-R1 到此停止，等待 ChatGPT 独立复核表述口径与文档证据。复核通过前不自行宣布 A26 完成、不接入归档旧名 / 备份来源、不启动下一批。

## 21. A26-R6：真实历史标题信息全量取证与恢复潜力调查 · 交付记录

### 21.1 基线与范围

| 项 | 值 |
| --- | --- |
| R6 开工基线 | `50cf915d26086a94ed1270245a8798ceb3e36bcb`（R5-R1 收口 HEAD），与 `origin/main` 一致 |
| NCM1 固定参考 | `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（源码脱敏快照） |
| 范围 | 本机对 NCM1 真实库 / 归档 ZIP / 库快照 / 版本台账 / 改名记录做**只读**取证，反向调查标题变化与信息类别，按 R5-R1 口径梳理关联规则与恢复潜力；**不新增业务代码、不改 R3/R4/R5 已通过实现、不接入归档或备份来源、不回填** |

### 21.2 取证结论摘要（本机实测，只读）

- **来源可用性**：NCM1 当前库可读（books 47261，未删 45212 / 已删 2049；book_files 51760；file_locations 150470；candidates 159088 全未确认；changes 0）；归档 ZIP 341 个约 15.84 GB，外层索引 42148 条目 / 42605 文件，包内索引仅**抽样**核对正文 SHA 与索引一致（非全量，分层口径见报告 §10.18.2 / §10.18.8）；库快照最早 2026-12-09（32224 books / 34851 files）；版本台账 CSV 2762 条；改名 / 导入记录 JSON 可读。
- **标题变化**：文件级 48680 joined，`original_name` 含括号 44366、`current_name` 145、`title` 8；`original_name` 有括号而规范化后均无括号 44222 条；12-09 快照↔当前 common 32164 本 title 变化 0，规范化在 12-07 前完成，快照未保留更原始 title。
- **信息类别（反向归纳，非预设词表）**：题材 / 关系定位 / 文风 / 设定 / 结局状态（非标签）/ 来源引流（非标签）/ 受攻属性长描述 / 简介噪声 / 原名说明 / 噪声十类；完整括号串约 4.8 万种、长括号串约 9899 条。
- **三态统计**：候选发现（书级未删，原始文件名含括号）40898 本；人工确认 0；受控回填成功 0。NCM1 本机 `candidates` 159088 条 `confirmed` 全为 0。
- **跨库关联**：本机 NCM2 本地库（books/files/archive/records）与正文目录全为空，NCM1↔NCM2 关联成功 / 未验证 / 冲突 / 无法关联数量在本机**不可计算**；待 NCM2 导入真实资料后按 R5-R1 指纹优先口径落地核验。
- 详细来源表、样例链路、类别表、关联键风险与回填条件见调查报告 §10.18。

### 21.3 修改文件清单

#### 21.3.1 业务源码 / 隔离测试

无。本轮未改 `src/ncm2/` 任何业务代码，未新增或修改测试文件；取证为临时只读探查脚本（不进入仓库）。R3 服务层、R4 页面、R5/R5-R1 文档与既有测试 blob 沿用已核验值。

#### 21.3.2 文档

- `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md`：追加 §10.18 R6 真实数据取证（来源可用性与规模、标题变化反向比对、信息类别、关联规则、三态统计、现有可复用与待补能力、无法恢复原因、回填最小条件、边界声明）。
- `docs/NCM2.0_新旧功能映射表.md`：A26 条目补 R6 真实取证结论与不可计算口径。
- `docs/NCM2.0_第二阶段专题覆盖矩阵.md`：§07 第 7 条补 R6 只读取证口径。
- 本台账（§21）。

### 21.4 提交链

> 收口笔按最终 HEAD 回填父子 SHA；R6 无业务代码改动，文档提交链如下。

| 笔 | HEAD | 父提交 | 说明 |
| --- | --- | --- | --- |
| R6-1 | `0352f378153ce3f4b196770ccd23374531494d54` | `50cf915d26086a94ed1270245a8798ceb3e36bcb` | docs(ncm2-a26-r6): 真实历史来源只读调查报告 + 映射表/矩阵口径 |
| R6-2 | `df5ec6cefda6822fcf5f00891ff2e4ee49b73659` | `0352f378153ce3f4b196770ccd23374531494d54` | docs(ncm2-a26-r6): 台账提交链 / 指纹 / Raw 核验回填 |
| R6-3 | `a143b4af8f345d31f3598a1a3347d0ea88a483f3` | `df5ec6cefda6822fcf5f00891ff2e4ee49b73659` | docs(ncm2-a26-r6): 台账 R6-2 HEAD 自指回填 |
| R6-4 | `d751d04fabd238c898b13a393d515a9154cc09ce` | `a143b4af8f345d31f3598a1a3347d0ea88a483f3` | docs(ncm2-a26-r6): 报告 tags 覆盖措辞收口 + 台账指纹回填 |
| R6-5 | `1b6185e16c3e7aa053febe7dff927b3f00823202` | `d751d04fabd238c898b13a393d515a9154cc09ce` | docs(ncm2-a26-r6): 台账 R6-4 HEAD 自指回填 |
| R6-6 | `af75c24b5252cc8f836b3e116b5ec7458c36e5d6` | `1b6185e16c3e7aa053febe7dff927b3f00823202` | docs(ncm2-a26-r6): 台账 R6-5 链记录收口（无业务改动） |
| R6-7 | `9fc28948172072db5fbe29e47f6b66496d7a6c6f` | `af75c24b5252cc8f836b3e116b5ec7458c36e5d6` | docs(ncm2-a26-r6): 台账 R6-6 链记录收口（无业务改动） |
| R6-8 | `dd02a16de68bf7de9b1c3195cafeed2155f82c38` | `9fc28948172072db5fbe29e47f6b66496d7a6c6f` | docs(ncm2-a26-r6): 台账 R6-7 链记录收口（R6 最终定稿收口笔，无业务改动） |

> R6 共 8 笔，R6-8（`dd02a16`）为 R6 最终定稿收口笔（无业务改动）；R6-7（`9fc2894`）不是最终笔。此前台账曾把 R6-7 标为“最终收口笔”，与交付摘要“R6-8 最终收口”并存，造成轮次歧义，本轮按 `git log --format="%h %p"` 逐笔核对父子关系后统一为上表：最终 HEAD 为 `dd02a16`。最终提交不要求在自身提交内容中记录自身 SHA；台账自身 blob 随收口笔变化，按自指口径不列入指纹 / Raw 核验表。

### 21.5 测试结果

**Linux（云主机 vm）**
- A26 定向（service 21 + writer 37 + UI 45）：**103 passed**（11.77s）。
- 全量回归：**1564 passed, 2 skipped, 0 failed**（157.48s，104 warnings）。
- 本轮为纯文档改动，未触达业务代码；定向 / 全量结果用于确认无回归。2 skipped 为 Windows 专用用例；warning 为既有 zipfile 重复名 / SQLAlchemy 弃用告警，非断言失败。

**Windows（KEFIRA 本地 PC）**
- R6 取证环境为 Windows 本机只读探查；A26 隔离测试本轮未在 Windows 复跑；Linux 结果仅对 Linux 环境负责，不用 Linux 冒充 Windows 通过。历史 Windows 记录保留不改写。

**未覆盖**：NCM2 侧为空库，跨库关联成功率、SHA 冲突比例、归档旧名留存与回连数量未实测；隔离夹具结果不冒充生产恢复率；真实库 / 归档 / 云端写入放行未开通。

### 21.6 Raw 逐字节核验

> 收口笔按 R6-1 最终 HEAD 从 `raw.githubusercontent.com` 逐件下载核验 HTTP 200 / Content-Length / 字节 / SHA-256 / blob，回填下表。台账自身 blob 自指豁免，不列入。

| 文件 | blob SHA1 | 字节 | 下载核验 | 结论 |
| --- | --- | --- | --- | --- |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `77f6e3edce71ea90d274cac1bc5e972d275a8ce7` | 101914 | HTTP 200；Content-Length 101914；下载 101914 / 本地 101914；SHA-256 `993ed22b385359397c983efb2543a2e2a920cadce0953b9fd46eb2458486faf5` 两端一致 | 通过 |
| `docs/NCM2.0_新旧功能映射表.md` | `cd580633e892fde26800b7c935b015c24e9c2037` | 57758 | HTTP 200；Content-Length 57758；下载 57758 / 本地 57758；SHA-256 `0189461e438f46a0ca8056649aac82a439358170574c319490bbdc8e3a0688b6` 两端一致 | 通过 |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `dd223e7ef9798efcf7f34e3c3e2a3801be565694` | 43277 | HTTP 200；Content-Length 43277；下载 43277 / 本地 43277；SHA-256 `c04d405b74cd4c8a5874cc8eaed025eb4f52b05f7d289d20f6504d6e04711919` 两端一致 | 通过 |

Raw 前缀：`https://raw.githubusercontent.com/loriYu/AO3Reader/d751d04fabd238c898b13a393d515a9154cc09ce/_tmp-ncm2-stage2d/ncm2/`（中文路径 URL 编码后下载）。3 件 blob 与本地 `git hash-object` 一致，字节逐字节相等。

### 21.7 R6 边界与挂账

- 未修改 NCM1 / NCM2 正式数据库；未执行标题 / 简介 / 归档回填，未做批量清理、归档修改或资料删除；未进行云端上传 / 下载 / 迁移 / 对账，未接触缤纷 S3，未将真实资料上传外部服务；未影响 NCM1 正常使用；不可读 / 缺字段 / 关联失败均如实记录，未猜测补齐。
- 未改动 R3/R4/R5 已通过的写回、撤销与准入逻辑；未降低 SHA、路径冲突、版本归属及歧义候选的 fail-closed 规则；未新增业务代码或测试；未启动广告 C2。
- 挂账待后续（NCM2 导入真实资料后）：归档 ZIP 包内索引只读解析、版本台账 CSV 只读导入、跨库 SHA 关联分桶、类别归纳与人工确认界面；真实回填须满足 §10.18.9 最小条件。

### 21.8 R6 停止状态

R6 到此停止，等待 ChatGPT 独立复核取证数字、来源清单、信息类别与关联口径。复核通过前不自行宣布 A26 全部完成、不接入归档旧名 / 备份来源、不开发真实回填生产放行，不启动下一批。

## 22. A26-R6-R1：R6 报告可复核性与交付台账收口 · 交付记录

### 22.1 基线与范围

| 项 | 值 |
| --- | --- |
| R6-R1 开工基线 | `dd02a16de68bf7de9b1c3195cafeed2155f82c38`（R6 最终 HEAD），与 `origin/main` 一致 |
| 触发 | ChatGPT 独立复核 R6 报告提出的可复核性 / 交付记录问题；本轮只处理文档证据与交付记录，不重新实施 R6、不扩大业务范围 |
| 范围 | ① 为 R6 重要统计数字补计算口径附录；② 明确归档 ZIP 五层核验层级与抽样 / 未核验范围；③ 统一 R6 提交链与最终轮次；④ 映射表 / 矩阵标注早期词面仅为历史示例；⑤ 台账链轮次对齐。**不改 `src/ncm2/`、不改测试、不回填、不连云端 / 缤纷 S3、不改 fail-closed 规则、不启动广告 C2** |

### 22.2 本轮修订内容（对应复核意见）

1. **统计口径附录（报告 §10.18.11）**：逐项给出 48680 joined、44366 含括号、40898 书级候选、约 4.8 万种括号串、9899 长括号串、3300 多 SHA、2699 台账↔索引、12-09 快照 title 变化 0 共 8 项的关联键 / 归并方式；可从 NCM1 固定参考源码快照 `models.py` 复核的链路写明，原始脚本 / SQL / 正则 / 归一规则未留存的部分如实标注“原始计算过程未留存，无法独立复算”，未编造公式。
2. **归档 ZIP 核验五层（报告 §10.18.2 / §10.18.8）**：定义 L1 外部索引有记录 / L2 ZIP 存在 / L3 ZIP 可打开 / L4 包内条目存在 / L5 正文 SHA 与索引一致；2699 条本轮仅核验到 L1，L2–L5 未做全量核验；L5 仅个别抽样（前缀 `b10ac5ad…`），写明抽样范围与未核验范围，不推广为全量验证。
3. **R6 提交链轮次统一（台账 §21.4）**：按 `git log --format="%h %p"` 逐笔核对父子关系，补入 R6-8（`dd02a16`），明确 R6-8 为 R6 最终定稿收口笔，R6-7（`9fc2894`）非最终笔；消除“R6-7 最终收口”与“R6-8 最终收口”的歧义。
4. **示例词口径（映射表 A26、矩阵 §07 第 7 条）**：CP 向 / H1 / 缓读 / 高效文 / 重填文等早期词面仅为历史需求示例，非完整词表、非本次搜索条件；类别以 R6 真实数据反向调查为准，不预设词表、不以示例词限制候选，歧义仍需人工确认。
5. **台账抽样表述对齐（§21.2）**：“包内索引抽样正文 SHA 与索引一致”改为仅抽样、非全量，并指向报告分层口径。

### 22.3 修改文件清单

#### 22.3.1 业务源码 / 隔离测试

无。本轮未改 `src/ncm2/` 任何业务代码，未新增或修改测试文件；纯文档修订。

#### 22.3.2 文档

- `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md`：§10.18.2 补五层定义与 B/E 行分层标注；§10.18.6 口径指向；§10.18.8 分层与抽样范围；新增 §10.18.11 统计口径附录。
- `docs/NCM2.0_新旧功能映射表.md`：A26 条目示例词声明。
- `docs/NCM2.0_第二阶段专题覆盖矩阵.md`：§07 第 7 条示例词声明。
- 本台账（§21.4 链轮次修正、§21.2 抽样对齐、新增 §22）。

### 22.4 提交链

> R6-R1 无业务代码改动，文档提交链如下；收口笔按最终 HEAD 回填父子 SHA。

| 笔 | HEAD | 父提交 | 说明 |
| --- | --- | --- | --- |
| R6-R1-1 | `5c3afbe310855e03d4360d158512f9bf4e8c2814` | `dd02a16de68bf7de9b1c3195cafeed2155f82c38` | docs(ncm2-a26-r6-r1): 报告统计口径附录 + 归档核验五层 + 示例词口径 + R6 链轮次收口 |
| R6-R1-2 | 以最终 `git rev-parse HEAD` 实取为准 | `5c3afbe310855e03d4360d158512f9bf4e8c2814` | docs(ncm2-a26-r6-r1): 台账 §22 本轮记录 / 指纹回填（收口自指笔，无业务改动） |

> R6-R1-2 为 R6-R1 最终收口笔（无业务改动）；台账自身 blob 随收口笔变化，按自指口径不列入指纹 / Raw 核验表。

### 22.5 测试结果

**Linux（云主机 vm）**
- A26 定向（service 21 + writer 37 + UI 45）：**103 passed**（12.88s）。
- 全量回归：**1564 passed, 2 skipped, 0 failed**（162.31s，104 warnings）。
- 本轮为纯文档改动，未触达业务代码；定向 / 全量结果用于确认无回归。2 skipped 为 Windows 专用用例；warning 为既有 zipfile 重复名 / SQLAlchemy 弃用告警，非断言失败。

**Windows（KEFIRA 本地 PC）**
- R6-R1 为文档收口，A26 隔离测试本轮未在 Windows 复跑；Linux 结果仅对 Linux 环境负责，不用 Linux 冒充 Windows 通过。历史 Windows 记录保留不改写。

**未覆盖**：NCM2 侧为空库，跨库关联成功率、SHA 冲突比例、归档旧名留存与回连数量仍未实测；隔离夹具结果不冒充生产恢复率；真实库 / 归档 / 云端写入放行未开通。

### 22.6 Raw 逐字节核验

> 按 R6-R1-1 HEAD `5c3afbe310855e03d4360d158512f9bf4e8c2814` 从 `raw.githubusercontent.com` 逐件下载核验 HTTP 200 / Content-Length / 下载字节 / 本地字节 / SHA-256 / blob，结果如下。台账自身 blob 自指豁免，不列入。

| 文件 | blob SHA1 | 字节 | 下载核验 | 结论 |
| --- | --- | --- | --- | --- |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `b24d372169b92cc62296c7d474f1ec2955781aad` | 108401 | HTTP 200；Content-Length 108401；下载 108401 / 本地 108401；SHA-256 `cb01540f107cb6fae879161f8f8efc9806c9e5e5bdb2ef83a8145fe71a603012` 两端一致 | 通过 |
| `docs/NCM2.0_新旧功能映射表.md` | `0b06a7f9534b46ee383d127198fb2d111a78923a` | 58028 | HTTP 200；Content-Length 58028；下载 58028 / 本地 58028；SHA-256 `f3a969b76ac2f608f89d59f44ab576d49aedc8373d0b61f3d49e427d5f3086fa` 两端一致 | 通过 |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `2da672efdc17ddd90b6c63c8c6fad3964f4d5aeb` | 43469 | HTTP 200；Content-Length 43469；下载 43469 / 本地 43469；SHA-256 `7dce8a2d116c413976170130e76d551d4b46a555d7bf8c681f24f661dc6314d9` 两端一致 | 通过 |

Raw 前缀：`https://raw.githubusercontent.com/loriYu/AO3Reader/5c3afbe310855e03d4360d158512f9bf4e8c2814/_tmp-ncm2-stage2d/ncm2/`（中文路径 URL 编码后下载）。3 件 blob 与本地 `git hash-object` 一致，字节逐字节相等。

### 22.7 R6-R1 边界与挂账

- 未修改 NCM1 / NCM2 正式数据库；未执行标题 / 简介 / 归档回填，未做批量清理、归档修改或资料删除；未进行云端上传 / 下载 / 迁移 / 对账，未接触缤纷 S3，未将真实资料上传外部服务；未影响 NCM1 正常使用。
- 未改动 R3/R4/R5/R6 已通过的写回、撤销与准入逻辑；未降低 SHA、路径冲突、版本归属及歧义候选的 fail-closed 规则；未新增业务代码或测试；未启动广告 C2。
- 挂账待后续：R6 探查脚本 / SQL / 正则 / 归一规则若补录进仓库，应同时留存计算文本以实现可独立复算；归档 L2–L5 全量核验、跨库 SHA 关联分桶仍属后续接入归档来源时的能力，本轮未实施。

### 22.8 R6-R1 停止状态

R6-R1 到此停止，等待 ChatGPT 再次独立复核统计口径、归档分层、链轮次与示例词口径。复核通过前不自行宣布 A26 全部完成、不接入归档旧名 / 备份来源、不开发真实回填生产放行，不启动下一批。


## 23. A26-R7：真实归档与历史备份来源只读取证及接入准备 · 交付记录

### 23.1 基线与范围

| 项 | 值 |
| --- | --- |
| R7 开工基线 | `d36de11e80da852b2af5ce8a8915040f5471000e`（R6-R1 最终 HEAD），与 `origin/main` 一致 |
| 触发 | R6 已发现大量标题原始信息，但归档 ZIP 与历史备份未完成实际内容验证、未接入候选提取流程；本轮做只读核验、关联评估与接入准备 |
| 范围 | ① 341 个历史归档 ZIP 逐包 L1–L5 只读核验；② 整库 / 快照备份、改名记录只读取证；③ 按 R5-R1 指纹优先口径做来源关联统计；④ 可靠来源接入现有 A26 候选提取体系的方案评估；⑤ 隔离原型测试覆盖损坏 / 缺失 / 重复条目 / SHA 冲突 / 路径降级 / 多源冲突。**不改 `src/ncm2/` 业务源码、不回填、不连云端 / 缤纷 S3、不改 fail-closed 规则、不启动广告 C2** |

### 23.2 本轮核验与交付结论（本机只读，未接入、未回填）

**归档 ZIP 逐包核验**：341 个 ZIP 合计 15,841,169,795 字节（约 15.84 GiB；完结未知 142 / 已完结 147 / 未完结 52）；341/341 可打开、0 损坏；2 个包包内索引存在重复条目；包内索引 42,256 书、外部索引 42,148 书（差 108）。

**台账 2,762 条五层分布**（严格限定台账指定包内索引 + 该包成员名；宽松归并仅辅助、不提升层级，0 条额外命中）：

| 层级 | 条数 |
| --- | --- |
| L5 正文 SHA 与包内索引一致 | 674 |
| L3 包可打开、条目不在当前重打包包 | 1,969 |
| L1 归档 ZIP 缺失 | 119 |
| 合计 | 2,762 |

**正文 SHA 核验**：674 条 L4 主条目流读正文，SHA 与包内索引一致 674、冲突 0、缺指纹 / 读错 / 超限各 0；其中 59 条与台账历史版本 SHA 相同、615 条归档当前版本已更新；674 条去重到 488 本（包内文件 1,454 个）。1,969 条 L3 与 119 条 L1 无正文可核验，其余包内条目未逐一流读。

**备份取证**：当前库 books 47,261 / files 51,760（SHA 全非空）/ changes 0；最早 12-09 快照与当前库 common 32,164，title 差异 0、author 差异 0、summary 差异 464、`original_name` 列表差异 3,654；两侧 `changes` 表均 0（无标题变更流水）；可读备份库 `original_name` 留带括号原名 2.1 万–3.1 万条、title 基本剥离；6 个整库备份 5 可读、1 个 `software_backup_20261215_170702.zip`（41.5 MB）BadZipFile 损坏；3 个 `_staging_20261217` 库只读打开失败（`attempt to write a readonly database`）；`user-titles` JSON 保留 `{book_id, old, new}` 旧→新映射；`imported.json` 917 条无 book_id 属弱关联；`cloudreve-meta-backup` 为云端元数据库、非正文库。

**关联统计（488 本 L5，R5-R1 口径）**：指纹一致 475、当前库无对应 13（10 已删）、SHA 冲突 0、路径降级 0、unmatched 0；NCM1→NCM2 关联率因 NCM2 空库不可计算。

**接入方案**：复用 R1–R4 候选提取 / 预览 / 人工确认 / 受控回填 / 撤销 / 准入闸门；新增归档索引 / 台账 / 备份只读来源层与 `evidence` 来源标识；多源一致提可信度仍须人工确认，多源冲突单独展示、不自动择一；本轮不改生产源码，原型仅在隔离测试内自包含。

### 23.3 修改文件清单

#### 23.3.1 业务源码

无。本轮未改 `src/ncm2/` 任何业务代码；未接入生产归档 / 备份解析链路。

#### 23.3.2 隔离测试

- `tests/test_a26_r7_archive_source_probe.py`：6 例自包含隔离原型（临时 ZIP 夹具 + 内存对象），覆盖损坏整包不强行读条目、缺失条目最高停 L3、重复条目显式检出不静默去重、SHA 不一致判冲突停 L4 且路径不覆盖、路径降级仅一方缺 SHA 且路径完全一致、多来源冲突分别留明细不互相覆盖；匹配规则复用既有 `TagRecoveryService._matches`，不另造口径。测试内原型函数标注“未接入生产”，未来迁入生产模块须先说明必要性、影响文件与安全边界。

#### 23.3.3 文档

- `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md`：新增 §10.19（取证范围、341 包逐包结果、2,762 条五层分布、正文 SHA 核验与未核验范围、备份可用性与证据、关联统计、多源印证与冲突、可提供信息、接入方案、无法验证事项、口径与边界）。
- `docs/NCM2.0_新旧功能映射表.md`：A26 条目补 R7 核验结论与接入口径。
- `docs/NCM2.0_第二阶段专题覆盖矩阵.md`：§07 第 7 条补 R7 口径。
- 本台账（新增 §23）。

### 23.4 提交链

> R7-1 为报告 / 映射 / 矩阵 / 测试业务笔；R7-2 为台账收口自指笔（无业务改动）。收口笔按最终 HEAD 回填父子 SHA。

| 笔 | HEAD | 父提交 | 说明 |
| --- | --- | --- | --- |
| R7-1 | `16a57cd7e273c9a16be5b43d3e24d3e4e3335a46` | `d36de11e80da852b2af5ce8a8915040f5471000e` | docs(ncm2-a26-r7): 归档/备份只读取证报告 + 隔离原型测试 + 映射矩阵口径 |
| R7-2 | 以最终 `git rev-parse HEAD` 实取为准 | `16a57cd7e273c9a16be5b43d3e24d3e4e3335a46` | docs(ncm2-a26-r7): 台账 §23 本轮记录 / 指纹回填（收口自指笔，无业务改动） |

> R7-2 为 R7 最终收口笔（无业务改动）；台账自身 blob 随收口笔变化，按自指口径不列入指纹 / Raw 核验表。Raw 核验锚定业务笔 R7-1。

### 23.5 测试结果

**Linux（云主机 vm）**
- A26 定向（service 21 + writer 37 + UI 45 + R7 隔离原型 6）：**109 passed**（11.37s）。
- 全量回归：**1570 passed, 2 skipped, 0 failed**（164.44s，105 warnings）。
- 本轮未触达业务源码；定向 / 全量结果用于确认无回归。2 skipped 为 Windows 专用用例；warning 为既有 zipfile 重复名 / SQLAlchemy 弃用告警，非断言失败。

**Windows（KEFIRA 本地 PC）**
- R7 真实归档 / 备份只读探查在 Windows 本机完成（临时只读脚本，未进入仓库）；A26 隔离测试本轮未在 Windows 复跑；Linux 结果仅对 Linux 环境负责，不用 Linux 冒充 Windows 通过。历史 Windows 记录保留不改写。

**未覆盖**：NCM2 侧为空库，NCM1↔NCM2 关联成功率、SHA 冲突比例未实测；4 份旧整包 db 未逐一解包核验；3 个 staging 库只读打开失败未取得正文；1,969 条旧归档条目不在当前重打包包；隔离夹具结果不冒充生产恢复率；真实库 / 归档 / 云端写入放行未开通。

### 23.6 Raw 逐字节核验

> 按 R7-1 HEAD `16a57cd7e273c9a16be5b43d3e24d3e4e3335a46` 从 `raw.githubusercontent.com` 逐件下载核验 HTTP 200 / Content-Length / 下载字节 / 本地字节 / SHA-256 / blob，结果如下。台账自身 blob 自指豁免，不列入。

| 文件 | blob SHA1 | 字节 | 下载核验 | 结论 |
| --- | --- | --- | --- | --- |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `ba1b1cde3b09ae44e4a92d91562fd932208a0c51` | 123612 | HTTP 200；Content-Length 123612；下载 123612 / 本地 123612；SHA-256 `60dcb4ac3bd36fdcd65dc8c5dd62c03d192f6424d175d73e0ca791cd575e23e1` 两端一致 | 通过 |
| `docs/NCM2.0_新旧功能映射表.md` | `02bb997b67eb2a646a9f0d6de6720ff64bbf824a` | 59042 | HTTP 200；Content-Length 59042；下载 59042 / 本地 59042；SHA-256 `624e1523b7c538b81d713826f77e29642a54d68176bb57b2957e4629987b799f` 两端一致 | 通过 |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `2d9ff6511e75b42fa5f5d189e7d11c0e3f2f4cc3` | 44278 | HTTP 200；Content-Length 44278；下载 44278 / 本地 44278；SHA-256 `bea0e758182b929823de0d5359305d9a3c4048ede5950279e462a2f453ebc14e` 两端一致 | 通过 |
| `tests/test_a26_r7_archive_source_probe.py` | `c8145fcf9bd9a41a26d2b09f637593d7e299555c` | 10022 | HTTP 200；Content-Length 10022；下载 10022 / 本地 10022；SHA-256 `128d968a4863d2f2009cc4883cc4387d239790c956aca2e694739796af9bc93e` 两端一致 | 通过 |

Raw 前缀：`https://raw.githubusercontent.com/loriYu/AO3Reader/16a57cd7e273c9a16be5b43d3e24d3e4e3335a46/_tmp-ncm2-stage2d/ncm2/`（中文路径 URL 编码后下载）。4 件 blob 与本地 `git hash-object` 一致，字节逐字节相等。

### 23.7 R7 边界与挂账

- 未修改 NCM1 / NCM2 正式数据库；未执行标签 / 标题 / 简介回填，未做归档重打包、覆盖、删除或迁移；未进行云端上传 / 下载 / 迁移 / 对账，未接触缤纷 S3，未将真实资料上传外部服务；未影响 NCM1 正常使用；不可读 / 缺字段 / 关联失败均如实记录，未猜测补齐。
- 未改动 R1–R6 已通过的候选提取、预览、写回、撤销、准入与指纹 / 路径 / 版本归属 fail-closed 规则；未放宽任何安全规则；未启动广告 C2。
- 挂账待后续：4 份旧整包 db 逐一只读核验；3 个 staging 库在隔离副本确认 WAL / 权限后再核；1,969 条旧归档条目待云端或其他副本核实（本轮禁连云端）；NCM2 导入真实资料后再出 NCM1→NCM2 分桶；归档解析原型迁入生产前须补必要性 / 影响文件 / 安全边界说明并复用现有写回链路。

### 23.8 R7 停止状态

R7 到此停止，等待 ChatGPT 独立复核归档分层、备份证据、关联口径与接入方案。本轮通过只代表历史来源核验与接入准备完成，**不代表 A26 全部完成、不代表历史标签已恢复、不代表正式回填已获授权**；复核通过前不接入归档 / 备份生产来源、不开发真实回填生产放行、不启动下一批，不启动广告 C2。


## 24. A26-R8：归档与历史备份来源接入现有历史标签候选服务 · 交付记录

### 24.1 基线与范围

| 项 | 值 |
| --- | --- |
| R8 开工基线 | `9086f469a700b15fda346d372c470707fba39375`（R7 最终 HEAD），与 `origin/main` 一致 |
| 触发 | R7 已核验归档 ZIP / 备份 / 改名记录，但尚未接入现有 `TagRecoveryService` 候选提取体系；本轮做只读来源接入、候选关联与预览 |
| 范围 | ① 归档包内索引条目、历史台账 CSV、备份库 `original_name`、`user-titles` 旧→新映射、`name-gap/bracket-rename/name-align` 改名记录的只读读取器；② 接入现有服务做指纹优先关联与版本归属；③ 候选页面展示来源类别与证据明细；④ 隔离测试覆盖损坏归档 / 缺失 / 重复条目 / SHA 冲突 / 路径降级 / 多源一致与冲突 / 历史版隔离 / 只读无写入。**不回填、不连云端 / 缤纷 S3、不绕过 R3 Writer 与 R4 准入、不开放生产写入、不改 fail-closed 规则、不启动广告 C2** |

### 24.2 本轮交付结论（只读接入与候选预览，未回填）

**服务层落地**：新增 `library/legacy_sources.py` 内存只读读取器，解析结果统一转为内存 `LegacySourceRecord`；不新增 ORM 表 / 中间持久化库，不写入外部来源，不改资料库结构。归档 ZIP 流式按需读包内索引、不解压正文、不整包入内存；备份 SQLite 以 `mode=ro` 只读打开；CSV / JSON 只读解析；解析错误收集到 `errors`，重复条目显式检出不静默去重。

**关联判定（复用 R1 / R5-R1 保守口径）**：`_match_legacy` 判定指纹一致 / 路径降级 / 指纹冲突 / 题名辅助 / 未关联；`_legacy_version` 冲突→`unverified`、旧版→`historical`、指纹 / 路径降级一致且当前版→`current`、其余→`unverified`。冲突、未关联、历史版、歧义候选留明细并标注依据，被既有 `preview_tags` 过滤排除，不进拟恢复简介；多来源冲突分别留证、单独展示，不自动择一。

**证据字段**：`models.py` 追加 `SRC_*` 来源 / `MATCH_*` 依据 / `LEVEL_L1..L5` 层级常量；`TagCandidate` 追加 `source_record_id / source_sha256 / match_basis / source_level / source_locator` 五个可空默认字段。回填链路只消费 `preview_tags / original_summary / updated_at`，新增字段不破坏既有写回与撤销编排。

**UI**：候选表由 9 列扩为 12 列，新增记录 ID / 关联依据 / 层级 / 指纹四列；补来源类型与关联依据展示映射；展示文本仍走现有 `_mask()` 脱敏，内存条目与库内原简介不回写。

**接入程度**：本轮落地只读读取服务、服务层可选证据装配点（`legacy_records`）与 UI 证据明细展示；应用装配层（`app.py` / 主窗口）尚未调用读取器注入真实外部文件，`legacy_records` 默认为空，现有库内原始文件名候选链路行为不变。真实来源接线待 NCM2 具备可隔离访问的真实资料 / 归档副本后再接。

**弱关联排除**：`imported.json` 无 `book_id`，不提供读取器、不作可靠书籍关联。

### 24.3 修改文件清单

#### 24.3.1 业务源码

- `src/ncm2/library/models.py`：来源 / 依据 / 层级常量；`TagCandidate` 五个证据字段。
- `src/ncm2/library/tag_recovery_service.py`：`__init__` 增可选 `legacy_records`；库内候选后追加外部来源候选；`_match_legacy / _legacy_version`。
- `src/ncm2/library/legacy_sources.py`（新建）：`LegacySourceRecord` + `read_archive_zip / read_ledger_csv / read_backup_db / read_rename_json` + `collect_read_errors`；不依赖 Qt，可直接隔离单测。
- `src/ncm2/ui/pages/tag_recovery_page.py`：来源 / 依据映射；候选表 12 列；明细填充。

#### 24.3.2 隔离测试

- `tests/test_a26_r8_legacy_sources.py`（新建，14 例）：损坏 ZIP 报错不强行读、缺索引报错、重复条目检出不静默去重、归档索引解析带层级、台账 CSV 解析、`user-titles` 旧→新映射、备份 SQLite 只读解析、指纹一致 current 进预览、SHA 冲突不被路径覆盖、一方缺 SHA 路径降级、多源冲突分别留证、历史版不挂当前、未关联 `unverified`、服务只读无写回。
- `tests/test_tag_recovery_ui.py`：确认状态列索引随候选表 9→12 列由 8 调整为 11。

#### 24.3.3 文档

- `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md`：新增 §10.20（接入范围与来源类型、内存只读架构、关联规则、服务层与 UI 改动、接入程度与未接线边界、隔离测试覆盖、未验证事项与边界）。
- `docs/NCM2.0_新旧功能映射表.md`：A26 条目补 R8 口径与未实现边界。
- `docs/NCM2.0_第二阶段专题覆盖矩阵.md`：§07 第 7 条补 R8 口径与未实现边界。
- 本台账（新增 §24）。

### 24.4 提交链

> R8-1 为源码 / 测试 / 报告 / 映射 / 矩阵业务笔；R8-2 为台账收口自指笔（无业务改动）。收口笔按最终 HEAD 回填父子 SHA。

| 笔 | HEAD | 父提交 | 说明 |
| --- | --- | --- | --- |
| R8-1 | `341b293b68785d0f31ff64c366bbdeec47c6bf0f` | `9086f469a700b15fda346d372c470707fba39375` | feat(ncm2-a26-r8): 归档/历史备份来源只读接入候选服务 + 隔离测试 + 报告映射矩阵口径 |
| R8-2 | 以最终 `git rev-parse HEAD` 实取为准 | `341b293b68785d0f31ff64c366bbdeec47c6bf0f` | docs(ncm2-a26-r8): 台账 §24 本轮记录 / 指纹回填（收口自指笔，无业务改动） |

> R8-2 为 R8 最终收口笔（无业务改动）；台账自身 blob 随收口笔变化，按自指口径不列入指纹 / Raw 核验表。Raw 核验锚定业务笔 R8-1。

### 24.5 测试结果

**Linux（云主机 vm）**
- A26 定向（service 21 + writer 37 + UI 45 + R7 隔离原型 6 + R8 隔离 14）：**123 passed**（11.96s）。
- 全量回归：**1584 passed, 2 skipped, 0 failed**（161.95s，106 warnings）。
- 2 skipped 为 Windows 专用用例；warning 为既有 zipfile 重复名 / SQLAlchemy 弃用告警，非断言失败。

**Windows（KEFIRA 本地 PC）**
- R8 隔离测试本轮未在 Windows 复跑；Linux 结果仅对 Linux 环境负责，不用 Linux 冒充 Windows 通过。历史 Windows 记录保留不改写。

**未覆盖**：NCM2 本地空库，真实外部来源未注入，生产归档解析成功率 / 标签恢复率不可测；旧整包 db、staging 库、1,969 条旧归档条目沿用 R7 §10.19.10 挂账；隔离夹具结果不冒充生产恢复率；真实库 / 归档 / 云端写入放行未开通。

### 24.6 Raw 逐字节核验

> 按 R8-1 HEAD `341b293b68785d0f31ff64c366bbdeec47c6bf0f` 从 `raw.githubusercontent.com` 逐件下载核验 HTTP 200 / Content-Length / 下载字节 / 本地字节 / SHA-256 / blob，结果如下。台账自身 blob 自指豁免，不列入。

| 文件 | blob SHA1 | 字节 | 下载核验 | 结论 |
| --- | --- | --- | --- | --- |
| `src/ncm2/library/models.py` | `4784201c3e950d5eeb678d8c7c3324c99c083147` | 19202 | HTTP 200；Content-Length 19202；下载 19202 / 本地 19202；SHA-256 `ede4cf92e953591473a7775ae901ba07114802eec71a2db55aa968f34a4eee51` 两端一致 | 通过 |
| `src/ncm2/library/tag_recovery_service.py` | `5eba9c07fd861ac851e8b0a91c6f8f998007313e` | 19729 | HTTP 200；Content-Length 19729；下载 19729 / 本地 19729；SHA-256 `0b220838c6cb12ccb950ccd9d6b22203b87f8842d41b991bfd93b22ba6d5b672` 两端一致 | 通过 |
| `src/ncm2/library/legacy_sources.py` | `8cf88c9dc3e1e0e5e863a1f641282287d5442101` | 12531 | HTTP 200；Content-Length 12531；下载 12531 / 本地 12531；SHA-256 `348c4b5aaa32f01d5553a21f83ab77c8dd591f58923a183152251ce1fc7aba46` 两端一致 | 通过 |
| `src/ncm2/ui/pages/tag_recovery_page.py` | `e3165d6643c6582ae0bfcd49515ced23406061d2` | 35197 | HTTP 200；Content-Length 35197；下载 35197 / 本地 35197；SHA-256 `66e988a53b68bec1fc3295ce2beaf045a92744bde04483f291317e1f7d209e7a` 两端一致 | 通过 |
| `tests/test_tag_recovery_ui.py` | `35805e56879c481a487ef4808cd7d48f100eb567` | 35855 | HTTP 200；Content-Length 35855；下载 35855 / 本地 35855；SHA-256 `eab8d11d8a70605df59211f62d53f4cb6462f86d9d76c3e1ee873e64ab762f65` 两端一致 | 通过 |
| `tests/test_a26_r8_legacy_sources.py` | `7804d9dab45b787638c80832c1e445528161b736` | 13071 | HTTP 200；Content-Length 13071；下载 13071 / 本地 13071；SHA-256 `41084cae0a4949fde2ed2b552499569a66dc278c09a9a6ed5040f558cea9d373` 两端一致 | 通过 |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `a6b0d5c7d2d72ef737a768adc9fa4725c468742b` | 132815 | HTTP 200；Content-Length 132815；下载 132815 / 本地 132815；SHA-256 `b0ef4f65b8beb59466a691d137c55582e2f905f176623ba02ae717f68dda335e` 两端一致 | 通过 |
| `docs/NCM2.0_新旧功能映射表.md` | `6c146d79c6b5ba165a1b6aceb3107c89f4dbdd06` | 61049 | HTTP 200；Content-Length 61049；下载 61049 / 本地 61049；SHA-256 `4cef737c9530e06640a328340853ac14467a6b6584596364abba770681615f59` 两端一致 | 通过 |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `a0e695fd83a12ff5a9d922d5e5c9be74ad60410c` | 45924 | HTTP 200；Content-Length 45924；下载 45924 / 本地 45924；SHA-256 `13daad1f144f48c59dfbb2fbfef8bdb45f3d19bba7a9a67560553422e5574544` 两端一致 | 通过 |

Raw 前缀：`https://raw.githubusercontent.com/loriYu/AO3Reader/341b293b68785d0f31ff64c366bbdeec47c6bf0f/_tmp-ncm2-stage2d/ncm2/`（中文路径 URL 编码后下载）。9 件 blob 与本地 `git hash-object` 一致，字节逐字节相等。

### 24.7 R8 边界与挂账

- 未修改 NCM1 / NCM2 正式数据库；未执行标签 / 标题 / 简介回填或撤销；未做归档重打包、覆盖、删除或迁移；未进行云端上传 / 下载 / 迁移 / 对账，未接触缤纷 S3，未将真实资料上传外部服务；未影响 NCM1 正常使用；不可读 / 缺字段 / 关联失败均如实记录，未猜测补齐。
- 未改动 R1–R7 已通过的候选提取、预览、写回、撤销、准入与指纹 / 路径 / 版本归属 fail-closed 规则；未放宽任何安全规则；未启动广告 C2。
- 挂账待后续：读取器 → service 的应用装配接线（真实外部文件注入），待 NCM2 具备可隔离访问副本；NCM2 导入真实资料后再出 NCM1→NCM2 分桶；旧整包 db / staging 库 / 1,969 条旧归档条目按 R7 挂账继续核实；未来回填仍走 R3 Writer 快照绑定 / 二次校验 / 乐观并发 / 留痕撤销与 R4 准入闸门。

### 24.8 R8 停止状态

R8 到此停止，等待 ChatGPT 独立复核来源接入范围、关联口径、证据明细展示与安全边界。本轮通过只代表归档 / 历史备份来源的只读接入在服务层落地，**不代表 A26 全部完成、不代表历史标签已恢复、不代表正式回填已获授权**；复核通过前不接入真实外部来源、不开发真实回填生产放行、不启动下一批，不启动广告 C2。


## 25. A26-R8-R1：归档 L5 闸门 / 台账历史归属 / 分组展示复核整改 · 交付记录

### 25.1 基线与范围

| 项 | 值 |
| --- | --- |
| R8-R1 开工基线 | `6a1f3057114c958f03bccd8cdc8c2d1e5e98ebe4`（R8 最终 HEAD），与 `origin/main` 一致 |
| 触发 | ChatGPT 对 A26-R8 独立复核结论为暂不通过，提出三处 fail-closed 缺口：①归档 L4 未经 L5 核验进入当前版预览；②历史台账 CSV 被默认标记为当前版；③未落实分组单列展示、未关联记录被循环挂到每本书 |
| 范围 | 只针对 R8 做 R1 整改：归档当前版 L5 层级闸门、台账强制历史来源、候选四组分列与未关联独立分组、来源定位留证与脱敏；补定向回归测试。**不扩大范围、不启动下一批、不回填、不连云端 / 缤纷 S3、不绕过 R3 Writer 与 R4 准入、不开放生产写入、不改 fail-closed 规则、不启动广告 C2** |

### 25.2 本轮交付结论（复核整改，只读接入与候选预览，未回填）

**问题一 · 归档 L5 层级闸门**：`_legacy_version` 归档分支收紧——旧版记录归 `historical`；当前版归档条目必须同时满足 `source_level == L5` 且 `match_basis == fingerprint` 才允许 `current`。L4 / L3 / L1 / 空层级、路径降级、题名辅助线索，即使索引 SHA 与库内相同也归 `unverified`；索引中的 SHA 字段本身不算 L5 核验凭据；复用 R7 674 条 L5 结果须经记录身份与指纹对应接入，不凭文件名或数量推定；冲突记录无论层级一律 `unverified`。

**问题二 · 台账强制历史来源**：`read_ledger_csv` 记录强制 `is_current=False`，归历史来源；历史台账即使历史 SHA 与当前文件相同，历史文件名标签也不挂当前版；未来若有可证明的当前版台账记录，须有明确当前版本字段或独立可信证据，不臆测。

**问题三 · 分组单列与未关联独立分组**：`preview_for_book()` 剥离 `unmatched` 记录，不再进入本书 `candidates`；新增 `legacy_unmatched()` 批次级方法，对全部书都未关联的记录归入独立分组（`book_id=""`）。候选表按当前版可预览 / 历史版本 / 指纹冲突 / 证据不足四组渲染，每组前插分组标题行；冲突双方证据分别展示、不自动合并；历史与当前分开；明细保留来源定位（包名 / 文件名 / CSV 行号 / JSON 位置）、记录 ID、原始名、依据、层级、指纹；展示文本继续走 `_mask()` 脱敏，内存对象与库内原简介不回写。分组仅展示与证据整理，不增加回填、自动修复或自动合并行为。

**未越界**：本轮未改动 `models.py`、`tag_recovery_writer.py`、ORM、DB、Cloud；读取器仍只读，Writer / ORM / DB / Cloud 未扩大修改范围。

### 25.3 修改文件清单

#### 25.3.1 业务源码

- `src/ncm2/library/tag_recovery_service.py`：`_legacy_version` 归档 L5 闸门重写；`preview_for_book` 剥离 unmatched；新增 `legacy_unmatched()` 独立未关联分组。
- `src/ncm2/library/legacy_sources.py`：台账 CSV 记录 `is_current=False`。
- `src/ncm2/ui/pages/tag_recovery_page.py`：分组常量与判定、`unmatched_table`、行填充与未关联刷新、清空残留。

#### 25.3.2 隔离测试

- `tests/test_a26_r8_legacy_sources.py`（17 例）：损坏 ZIP、缺索引、重复条目、归档索引解析带层级、台账解析（断言 `is_current=False`）、改名映射、备份只读解析；L4 同 SHA 不进预览、可信 L5 同 SHA 进预览、L4 冲突保留证据、归档路径降级待核实、多源冲突分别留证、历史版不挂当前、台账同 SHA 仍历史、未关联不归属本书、定位与证据字段留证、服务只读无写回。
- `tests/test_tag_recovery_ui.py`（49 例，本轮新增 4 例）：四组分列与未关联独立分组、未关联不归属本书、候选行证据字段留证、隐私脱敏覆盖候选与未关联明细、只读无写回且 Writer 未装配时入口禁用。

#### 25.3.3 文档

- `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md`：新增 §10.21（三处复核问题整改口径、改动边界、隔离测试覆盖、回归结果、未验证事项与停止状态）。
- `docs/NCM2.0_新旧功能映射表.md`：A26 条目补 R8-R1 口径与未实现边界。
- `docs/NCM2.0_第二阶段专题覆盖矩阵.md`：§07 第 7 条补 R8-R1 口径与未实现边界。
- 本台账（新增 §25）。

### 25.4 提交链

> R8-R1-1 为源码 / 测试 / 报告 / 映射 / 矩阵业务笔；R8-R1-2 为台账收口自指笔（无业务改动）。收口笔按最终 HEAD 回填父子 SHA。

| 笔 | HEAD | 父提交 | 说明 |
| --- | --- | --- | --- |
| R8-R1-1 | `2f33b9c6fa9918488f96fb0e079f93264a96c6b0` | `6a1f3057114c958f03bccd8cdc8c2d1e5e98ebe4` | feat(ncm2-a26-r8-r1): 归档 L5 闸门 / 台账历史归属 / 候选分组与未关联独立分组复核整改 + 隔离测试 + 报告映射矩阵口径 |
| R8-R1-2 | 以最终 `git rev-parse HEAD` 实取为准 | `2f33b9c6fa9918488f96fb0e079f93264a96c6b0` | docs(ncm2-a26-r8-r1): 台账 §25 本轮记录 / 指纹回填（收口自指笔，无业务改动） |

> R8-R1-2 为 R8-R1 最终收口笔（无业务改动）；台账自身 blob 随收口笔变化，按自指口径不列入指纹 / Raw 核验表。Raw 核验锚定业务笔 R8-R1-1。

### 25.5 测试结果

**Linux（云主机 vm）**
- A26 定向（service 21 + writer 37 + UI 49 + R7 隔离原型 6 + R8 隔离 17）：**130 passed**（12.70s）。
- 全量回归：**1591 passed, 2 skipped, 0 failed**（166.85s，106 warnings）。
- 2 skipped 为 Windows 专用用例；warning 为既有 zipfile 重复名 / SQLAlchemy 弃用告警，非断言失败。

**Windows（KEFIRA 本地 PC）**
- R8-R1 隔离测试本轮未在 Windows 复跑；Linux 结果仅对 Linux 环境负责，不用 Linux 冒充 Windows / NTFS 通过。历史 Windows 记录保留不改写。

**未覆盖**：NCM2 本地空库，真实外部来源未注入，生产归档解析成功率 / 标签恢复率不可测；旧整包 db、staging 库、1,969 条旧归档条目沿用 R7 §10.19.10 挂账；隔离夹具结果不冒充生产恢复率；真实库 / 归档 / 云端写入放行未开通。

### 25.6 Raw 逐字节核验

> 按 R8-R1-1 HEAD `2f33b9c6fa9918488f96fb0e079f93264a96c6b0` 从 `raw.githubusercontent.com` 逐件下载核验 HTTP 200 / Content-Length / 下载字节 / 本地字节 / SHA-256 / blob，结果如下。台账自身 blob 自指豁免，不列入。

| 文件 | blob SHA1 | 字节 | 下载核验 | 结论 |
| --- | --- | --- | --- | --- |
| `src/ncm2/library/legacy_sources.py` | `7622c333f6a65ddcd0610d9c4ef9a341a40a0ae1` | 12804 | HTTP 200；Content-Length 12804；下载 12804 / 本地 12804；SHA-256 `726eedb2261e0e48591242956dbec628d03f53515a3f799e299d3688b7df332d` 两端一致 | 通过 |
| `src/ncm2/library/tag_recovery_service.py` | `1db4c2b497b36bf60cec48ad2256e19b3e3dffad` | 23020 | HTTP 200；Content-Length 23020；下载 23020 / 本地 23020；SHA-256 `a346bce8c7d96d68a0dfff99642cbd7ed728d754d317c83189806799f56432d4` 两端一致 | 通过 |
| `src/ncm2/ui/pages/tag_recovery_page.py` | `f27a1685d108b0baae2762ebe23bc607ae50c9e7` | 39769 | HTTP 200；Content-Length 39769；下载 39769 / 本地 39769；SHA-256 `5efde1e52257ed6b299e856089477e83a3ea12c4cfdd69a17058101dc6d9d9cc` 两端一致 | 通过 |
| `tests/test_a26_r8_legacy_sources.py` | `79652edb418977640b938c432f5befcdbd8e11c4` | 15435 | HTTP 200；Content-Length 15435；下载 15435 / 本地 15435；SHA-256 `088baa949560c2b2822e2ea5c9c0c5aa6151bc4d9d4c34946c957bf0550a6bfe` 两端一致 | 通过 |
| `tests/test_tag_recovery_ui.py` | `762ce8c88a03964f0bb15649ad75920460b08dee` | 42492 | HTTP 200；Content-Length 42492；下载 42492 / 本地 42492；SHA-256 `f025f1886cfb9a59b310dc297cfe2b236084d5db5b7acd566507728a66c3c346` 两端一致 | 通过 |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `e2489553a66f20fa47eca8a721c8e1695cce2481` | 140670 | HTTP 200；Content-Length 140670；下载 140670 / 本地 140670；SHA-256 `9b4ab3d02e26b05dea5f02909b100df7f1f9f025f6c6cead53071d73aa93aca6` 两端一致 | 通过 |
| `docs/NCM2.0_新旧功能映射表.md` | `f3ceadae88c116733a61ce60fd19ec691078cb7d` | 61965 | HTTP 200；Content-Length 61965；下载 61965 / 本地 61965；SHA-256 `c4a3ee756a0f4c658cba4e75e34727a02910d07f50290c318aa0d69e88171c4e` 两端一致 | 通过 |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `8f7a2156b9fd4e6fed57a4682fb9c0aba5ec5505` | 46652 | HTTP 200；Content-Length 46652；下载 46652 / 本地 46652；SHA-256 `9d8026abf6f9128550bc12707e0fd6f795e8211a650a9ae7709fbb7940cce115` 两端一致 | 通过 |

Raw 前缀：`https://raw.githubusercontent.com/loriYu/AO3Reader/2f33b9c6fa9918488f96fb0e079f93264a96c6b0/_tmp-ncm2-stage2d/ncm2/`（中文路径 URL 编码后下载）。8 件 blob 与本地 `git hash-object` 一致，字节逐字节相等。

### 25.7 R8-R1 边界与挂账

- 未修改 NCM1 / NCM2 正式数据库；未执行标签 / 标题 / 简介回填或撤销；未做归档重打包、覆盖、删除或迁移；未进行云端上传 / 下载 / 迁移 / 对账，未接触缤纷 S3，未将真实资料上传外部服务；未影响 NCM1 正常使用；不可读 / 缺字段 / 关联失败均如实记录，未猜测补齐。
- 未改动 R1–R7 已通过部分，未放宽任何安全规则；未启动广告 C2。
- 挂账待后续：读取器 → service 的应用装配接线（真实外部文件注入），待 NCM2 具备可隔离访问副本；NCM2 导入真实资料后再出 NCM1→NCM2 分桶；旧整包 db / staging 库 / 1,969 条旧归档条目按 R7 挂账继续核实；未来回填仍走 R3 Writer 快照绑定 / 二次校验 / 乐观并发 / 留痕撤销与 R4 准入闸门。

### 25.8 R8-R1 停止状态

R8-R1 到此停止，等待 ChatGPT 再次独立复核三处整改（L5 层级闸门、台账历史归属、分组展示与未关联独立分组）、回归覆盖与安全边界。本轮通过只代表 R8 复核缺口完成整改，**不代表 A26 全部完成、不代表历史标签已恢复、不代表正式回填已获授权**；复核通过前不接入真实外部来源、不开发真实回填生产放行、不启动下一批，不启动广告 C2。



## 26. A26-R8-R2：L5 真实核验凭据结构 / 候选表来源定位列复核整改 · 交付记录

### 26.1 基线与范围

| 项 | 值 |
| --- | --- |
| R8-R2 开工基线 | `9777bc59350c4f23056d96361b418876bad76fa5`（R8-R1 收口 HEAD），与 `origin/main` 一致 |
| 触发 | ChatGPT 二次独立复核仍暂不通过，确认 R8-R1 已修部分（台账强制历史、未关联独立分组、四类分组、脱敏只读边界）保留；剩两项最小缺口：① L5 不能只信 `level` 字段，必须绑定真实核验凭据；② 单本候选表补来源定位列 |
| 范围 | 只做 R8-R2 最小整改：归档 L5 凭据结构与可信闸门、候选表定位列；补定向回归测试。**不扩大范围、不启动 A26 下一批、不回填、不连云端 / 缤纷 S3、不绕过 R3 Writer 与 R4 准入、不开放生产写入、不改 fail-closed 规则、不启动广告 C2** |

### 26.2 本轮交付结论（复核整改，只读接入与候选预览，未回填）

**问题一 · L5 必须验证真实核验凭据，不能只信 level 字段**：`legacy_sources.py` 新增不可变凭据结构 `ArchiveL5Proof`，绑定归档包身份 `archive_id`、条目身份 `entry_ref`、索引 SHA `index_sha256`、正文流读回算 SHA `body_sha256`、核验结果 `verified`；`LegacySourceRecord` 增可选 `l5_proof`，缺省 `None`。`tag_recovery_service.py` 新增 `_l5_proof_trusted()`：凭据非空且 `verified=True`、`entry_ref` 对应记录 `record_id` 或 `book_ref`、`body_sha256 == index_sha256` 且非空、记录指纹 `sha256 == index_sha256`，五项全满足才可信。归档条目进入当前版 `current` 还须 `level=L5` 且 `match_basis=fingerprint`（与 NCM2 当前文件 SHA 一致）。`level` 字段单独不可信；身份不匹配、正文 ≠ 索引、记录指纹 ≠ 索引、核验失败一律 `unverified`。**R7 674 条流读核验结果尚未形成可用稳定身份映射接入**，读取器不构造 `l5_proof`，对应记录全部保持 `unverified`，如实记为待接入，不宣称已复用、不伪造可信 L5。

**问题二 · 单本候选表补齐来源定位列**：`tag_recovery_page.py` 候选表在「指纹」与「确认状态」之间新增「来源定位」列，与未关联表一致定位语义（归档包名及条目、CSV 文件名及行号、JSON 文件及记录位置、备份 DB 文件名）；定位字段继续走 `_mask()` 脱敏；确认状态列索引由 11 顺延为 12。分组仅展示与证据整理，不增加回填、自动修复或自动合并行为。

**未越界**：本轮未改动 `models.py`、`tag_recovery_writer.py`、ORM、DB、Cloud；凭据类放 `legacy_sources` 而非 models；读取器仍只读，Writer / ORM / DB / Cloud 未扩大修改范围。

### 26.3 修改文件清单

#### 26.3.1 业务源码

- `src/ncm2/library/legacy_sources.py`：新增 `ArchiveL5Proof` 凭据结构；`LegacySourceRecord` 追加 `l5_proof` 可选字段。
- `src/ncm2/library/tag_recovery_service.py`：新增 `_l5_proof_trusted()`；归档当前版准入收紧为凭据可信 + 层级 L5 + 指纹一致。
- `src/ncm2/ui/pages/tag_recovery_page.py`：候选表 13 列，补「来源定位」列并填充、脱敏。

#### 26.3.2 隔离测试

- `tests/test_a26_r8_legacy_sources.py`（22 例）：有效凭据 + 当前库 SHA 一致进预览；反向：手工 L5 无凭据不进、身份不匹配、正文 ≠ 索引 SHA、记录指纹 ≠ 索引 SHA、`verified=False` 均不进；L4 同 SHA 不进、L4 冲突留证、路径降级待核实、多源冲突分别留证、历史版不挂当前、台账同 SHA 仍历史、未关联不归属本书、定位证据留证、只读无写回。
- `tests/test_tag_recovery_ui.py`（49 例）：唯一可信 L5 记录配 `ArchiveL5Proof`；候选行与未关联行均展示来源定位；隐私开启时候选与未关联定位明文脱敏；只读无写回且 Writer 未装配时入口禁用。

#### 26.3.3 文档

- `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md`：新增 §10.22（两项整改口径、改动边界、隔离测试覆盖、回归结果、未验证事项与停止状态）。
- `docs/NCM2.0_新旧功能映射表.md`：A26 条目补 R8-R2 口径与未实现边界。
- `docs/NCM2.0_第二阶段专题覆盖矩阵.md`：§07 第 7 条补 R8-R2 口径与未实现边界。
- 本台账（新增 §26）。

### 26.4 提交链

> R8-R2-1 为源码 / 测试 / 报告 / 映射 / 矩阵业务笔；R8-R2-2 为台账收口自指笔（无业务改动）。收口笔按最终 HEAD 回填父子 SHA。

| 笔 | HEAD | 父提交 | 说明 |
| --- | --- | --- | --- |
| R8-R2-1 | `b2a0e8ec6cfd0d79263a3989ba0396122de04e33` | `9777bc59350c4f23056d96361b418876bad76fa5` | feat(ncm2-a26-r8-r2): L5 核验凭据结构收紧准入 + 候选表来源定位列 + 隔离测试与报告映射矩阵口径 |
| R8-R2-2 | 以最终 `git rev-parse HEAD` 实取为准 | `b2a0e8ec6cfd0d79263a3989ba0396122de04e33` | docs(ncm2-a26-r8-r2): 台账 §26 本轮记录 / 指纹回填（收口自指笔，无业务改动） |

> R8-R2-2 为 R8-R2 最终收口笔（无业务改动）；台账自身 blob 随收口笔变化，按自指口径不列入指纹 / Raw 核验表。Raw 核验锚定业务笔 R8-R2-1。

### 26.5 测试结果

**Linux（云主机 vm）**
- A26 定向（service 21 + writer 37 + UI 49 + R7 隔离原型 6 + R8 隔离 22）：**135 passed**（14.22s）。
- 全量回归：**1596 passed, 2 skipped, 0 failed**（160.55s，106 warnings）。
- 2 skipped 为 Windows 专用用例；warning 为既有 zipfile 重复名 / SQLAlchemy 弃用告警，非断言失败。

**Windows（KEFIRA 本地 PC）**
- R8-R2 隔离测试本轮未在 Windows 复跑；Linux 结果仅对 Linux 环境负责，不用 Linux 冒充 Windows / NTFS 通过。历史 Windows 记录保留不改写。

**未覆盖**：NCM2 本地空库，真实外部来源未注入，生产归档解析成功率 / 标签恢复率不可测；旧整包 db、staging 库、1,969 条旧归档条目沿用 R7 §10.19.10 挂账；隔离夹具结果不冒充生产恢复率；真实库 / 归档 / 云端写入放行未开通。

### 26.6 Raw 逐字节核验

> 按 R8-R2-1 HEAD `b2a0e8ec6cfd0d79263a3989ba0396122de04e33` 从 `raw.githubusercontent.com` 逐件下载核验 HTTP 200 / Content-Length / 下载字节 / 本地字节 / SHA-256 / blob，结果如下。台账自身 blob 自指豁免，不列入。

| 文件 | blob SHA1 | 字节 | 下载核验 | 结论 |
| --- | --- | --- | --- | --- |
| `src/ncm2/library/legacy_sources.py` | `789a0d3a5615af7cf872e4e2641cb71b0f522bcd` | 14050 | HTTP 200；Content-Length 14050；下载 14050 / 本地 14050；SHA-256 `07740af2aed6f028e4ed51b7318c25c949440d29ad31bb6144ceb67db578305e` 两端一致 | 通过 |
| `src/ncm2/library/tag_recovery_service.py` | `6897be3b44f2cdb64f168f60a5e051eca431b3ab` | 24195 | HTTP 200；Content-Length 24195；下载 24195 / 本地 24195；SHA-256 `af46fc6383cef9fd4c74cd486962ac460d792f45f0a055f8799cdb731eb312b7` 两端一致 | 通过 |
| `src/ncm2/ui/pages/tag_recovery_page.py` | `701554903ad23c1a7c8bde04bb4ad50b4e7c5978` | 39872 | HTTP 200；Content-Length 39872；下载 39872 / 本地 39872；SHA-256 `3688dd7e2f3d59793eaa97172651861b5b9db289662f58d2286f1be284e6fdf7` 两端一致 | 通过 |
| `tests/test_a26_r8_legacy_sources.py` | `f493392a30c853326d9e3f6c852df01fbff5e31b` | 18661 | HTTP 200；Content-Length 18661；下载 18661 / 本地 18661；SHA-256 `56f3f1f5c0f4ec818c5ec361d189af32cea155d844e8eb155b55c14e2b437962` 两端一致 | 通过 |
| `tests/test_tag_recovery_ui.py` | `589e9206cc8b9ffe24ae1f9323eeeccd8e3c5c35` | 42904 | HTTP 200；Content-Length 42904；下载 42904 / 本地 42904；SHA-256 `05d2361239488e5d0bceffa0a9c10f74724ab75a332f9b968dde9b89fc86215a` 两端一致 | 通过 |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `dd9b32434c09683b0f376626571d520a935053de` | 146171 | HTTP 200；Content-Length 146171；下载 146171 / 本地 146171；SHA-256 `b400daa6709025e226edfabff340d5612f0bf2f679885890aa9dcbf96dbe290b` 两端一致 | 通过 |
| `docs/NCM2.0_新旧功能映射表.md` | `62ef1ff2011f3e1ee4ee0874ba3bb611a871ab79` | 62633 | HTTP 200；Content-Length 62633；下载 62633 / 本地 62633；SHA-256 `223ca43c17f2e2b1f5b25e18304662711c69b02eb214bd384a9c396a6ffd78ef` 两端一致 | 通过 |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `971ada9a82704a2ca24e6ffdfd559f7733283cb7` | 47250 | HTTP 200；Content-Length 47250；下载 47250 / 本地 47250；SHA-256 `3d47a468a7422661da572ba15d602544ebf072341e1df1d81c7be300edc9392f` 两端一致 | 通过 |

Raw 前缀：`https://raw.githubusercontent.com/loriYu/AO3Reader/b2a0e8ec6cfd0d79263a3989ba0396122de04e33/_tmp-ncm2-stage2d/ncm2/`（中文路径 URL 编码后下载）。8 件 blob 与本地 `git hash-object` 一致，字节逐字节相等。

### 26.7 R8-R2 边界与挂账

- 未修改 NCM1 / NCM2 正式数据库；未执行标签 / 标题 / 简介回填或撤销；未做归档重打包、覆盖、删除或迁移；未进行云端上传 / 下载 / 迁移 / 对账，未接触缤纷 S3，未将真实资料上传外部服务；未影响 NCM1 正常使用；不可读 / 缺字段 / 关联失败均如实记录，未猜测补齐。
- 未改动 R1–R7 已通过部分，未放宽任何安全规则；未启动广告 C2。
- 挂账待后续：R7 674 条 L5 结果的稳定身份映射接入（包身份 / 条目身份 / 索引 SHA / 正文回算 SHA 对应关系）形成后再接线；读取器 → service 的应用装配接线待 NCM2 具备可隔离访问副本；NCM2 导入真实资料后再出 NCM1→NCM2 分桶；旧整包 db / staging 库 / 1,969 条旧归档条目按 R7 挂账继续核实；未来回填仍走 R3 Writer 快照绑定 / 二次校验 / 乐观并发 / 留痕撤销与 R4 准入闸门。

### 26.8 R8-R2 停止状态

R8-R2 到此停止，等待 ChatGPT 再次独立复核两项整改（L5 真实核验凭据闸门、候选表来源定位列）、回归覆盖与安全边界。本轮通过只代表 R8-R2 复核缺口完成整改，**不代表 A26 全部完成、不代表历史标签已恢复、不代表正式回填已获授权**；复核通过前不接入真实外部来源、不开发真实回填生产放行、不启动下一批，不启动广告 C2。



## 27. A26-R8-R2-R1：L5 凭据密封核验器 / 归档包身份一致性复核整改 · 交付记录

### 27.1 基线与范围

| 项 | 值 |
| --- | --- |
| R8-R2-R1 开工基线 | `e623a19aca9f811391796e67d7aaaeed8f46c390`（R8-R2 收口 HEAD），与 `origin/main` 一致 |
| 触发 | ChatGPT 对 R8-R2 最终独立复核仍暂不通过；单本候选来源定位列已通过。剩余两项：① 公开可构造的 `ArchiveL5Proof` 不能自证可信，必须由受控核验器真实开包流读生成；② 服务层补归档包身份一致性校验，拒绝跨包移植 |
| 范围 | 只做 R8-R2-R1 最小整改：L5 凭据密封核验器、归档包身份一致性闸门；补定向回归测试。**不扩大范围、不启动 A26 下一批、不回填、不连云端 / 缤纷 S3、不绕过 R3 Writer 与 R4 准入、不开放生产写入、不改 fail-closed 规则、不启动广告 C2** |

### 27.2 本轮交付结论（复核整改，只读接入与候选预览，未回填）

**问题一 · 可信 L5 凭据只能由受控核验器真实流读生成**：`ArchiveL5Proof` 是公开可实例化的 frozen 对象，调用方可手填 `verified=True`，服务层不能仅凭字段一致性采信。整改新增内部密封值 `_sealed`（模块私有令牌参与 SHA256 计算，`hmac.compare_digest` 重算比对）；可信凭据只能由 `ArchiveL5Verifier` 实际打开指定 ZIP 条目、按条目名唯一定位、分块流式读取正文、实时回算 SHA256、与索引记录 SHA 比对通过后密封生成。手工构造对象密封为空，`_proof_is_sealed` 直接判 False。包不可读、条目缺失 / 重复（无法唯一定位）/ 身份不明、正文读取失败或损坏、正文 SHA ≠ 索引 SHA、索引 SHA / 条目名为空，均返回 `None`，不产生可信凭据。

**问题二 · 归档包身份一致性（拒绝跨包移植）**：归档记录新增 `archive_id`（包名 / 稳定包标识），读取器从归档包名填入；凭据 `archive_id` 必须与记录实际来源包身份一致。即使条目 ID、条目名、SHA 完全相同，把一个 ZIP 的核验凭据挂到另一个 ZIP 的记录上，包身份不匹配即拒绝；缺失 / 不匹配 / 无法确认包身份均不进当前版预览。服务层闸门顺序：密封有效 → 包身份一致 → 条目身份对应 → 正文 SHA == 索引 SHA → 记录指纹 == 索引 SHA。

**保留**：R8-R2 已通过的单本候选来源定位列、历史台账强制历史、未关联独立分组、四组分列、隐私脱敏与只读边界均保留不变。

**未越界**：本轮未改动 `models.py`、`tag_recovery_writer.py`、ORM、DB、Cloud；读取器仍只读，Writer / ORM / DB / Cloud 未扩大修改范围。

### 27.3 修改文件清单

#### 27.3.1 业务源码

- `src/ncm2/library/legacy_sources.py`：密封凭据结构与密封校验；`LegacySourceRecord.archive_id` 字段；`ArchiveL5Verifier` 受控流读核验器（真实开包、唯一定位、流式读正文、实时回算 SHA、与索引比对、失败不出凭据）。
- `src/ncm2/library/tag_recovery_service.py`：`_l5_proof_trusted` 增加密封校验与归档包身份一致性闸门。

#### 27.3.2 隔离测试

- `tests/test_a26_r8_legacy_sources.py`（26 例）：手工 `verified=True` 无密封不可信；真实隔离 ZIP 流读生成密封凭据进预览；正文替换 / 损坏、索引 ≠ 正文、重复条目、缺失条目、跨包移植、条目身份不一致均拒绝；无真实凭据的 L5 不进拟恢复简介；L4 / 冲突 / 路径降级 / 历史 / 台账历史 / 未关联 / 只读无写回保留。
- `tests/test_tag_recovery_ui.py`（49 例）：唯一可信 L5 记录由真实隔离 ZIP 经核验器生成；候选行与未关联行展示来源定位；隐私开启定位 / 标签 / 指纹脱敏；历史版 / 未关联 / 只读用例保留。

#### 27.3.3 文档

- `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md`：新增 §10.23（两项整改口径、改动边界、隔离测试覆盖、回归结果、未验证事项与停止状态）。
- `docs/NCM2.0_新旧功能映射表.md`：A26 条目补 R8-R2-R1 口径与未实现边界。
- `docs/NCM2.0_第二阶段专题覆盖矩阵.md`：§07 第 7 条补 R8-R2-R1 口径与未实现边界。
- 本台账（新增 §27）。

### 27.4 提交链

> R8-R2-R1-1 为源码 / 测试 / 报告 / 映射 / 矩阵业务笔；R8-R2-R1-2 为台账收口自指笔（无业务改动）。收口笔按最终 HEAD 回填父子 SHA。

| 笔 | HEAD | 父提交 | 说明 |
| --- | --- | --- | --- |
| R8-R2-R1-1 | `44e878e3b3e486f09ac98fea2418d0700b6fac85` | `e623a19aca9f811391796e67d7aaaeed8f46c390` | feat(ncm2-a26-r8-r2-r1): L5 凭据密封核验器（真实流读生成）+ 归档包身份一致性闸门 + 隔离测试与报告映射矩阵口径 |
| R8-R2-R1-2 | 以最终 `git rev-parse HEAD` 实取为准 | `44e878e3b3e486f09ac98fea2418d0700b6fac85` | docs(ncm2-a26-r8-r2-r1): 台账 §27 本轮记录 / 指纹回填（收口自指笔，无业务改动） |

> R8-R2-R1-2 为 R8-R2-R1 最终收口笔（无业务改动）；台账自身 blob 随收口笔变化，按自指口径不列入指纹 / Raw 核验表。Raw 核验锚定业务笔 R8-R2-R1-1。

### 27.5 测试结果

**Linux（云主机 vm）**
- A26 定向（service 21 + writer 37 + UI 49 + R7 隔离原型 6 + R8 隔离 26）：**139 passed**（14.00s）。
- 全量回归：**1600 passed, 2 skipped, 0 failed**（167.29s，107 warnings）。
- 2 skipped 为 Windows 专用用例；warning 为既有 zipfile 重复名 / SQLAlchemy 弃用告警，非断言失败。

**Windows（KEFIRA 本地 PC）**
- R8-R2-R1 隔离测试本轮未在 Windows 复跑；Linux 结果仅对 Linux 环境负责，不用 Linux 冒充 Windows / NTFS 通过。历史 Windows 记录保留不改写。

**未覆盖**：NCM2 本地空库，真实外部来源未注入，生产归档解析成功率 / 标签恢复率不可测；旧整包 db、staging 库、1,969 条旧归档条目沿用 R7 §10.19.10 挂账；隔离夹具结果不冒充生产恢复率；真实库 / 归档 / 云端写入放行未开通。

### 27.6 Raw 逐字节核验

> 按 R8-R2-R1-1 HEAD `44e878e3b3e486f09ac98fea2418d0700b6fac85` 从 `raw.githubusercontent.com` 逐件下载核验 HTTP 200 / Content-Length / 下载字节 / 本地字节 / SHA-256 / blob，结果如下。台账自身 blob 自指豁免，不列入。

| 文件 | blob SHA1 | 字节 | 下载核验 | 结论 |
| --- | --- | --- | --- | --- |
| `src/ncm2/library/legacy_sources.py` | `0e0f9139266ac50379fe36bbde3ea11723a9b742` | 19128 | HTTP 200；Content-Length 19128；下载 19128 / 本地 19128；SHA-256 `c6df74e346e28cc1dfb7a58f7aeaa6fca0ea7209ffb2b37675045fc620ed528e` 两端一致 | 通过 |
| `src/ncm2/library/tag_recovery_service.py` | `141789e4cf3e28c4d9276237d615291b228c6495` | 24971 | HTTP 200；Content-Length 24971；下载 24971 / 本地 24971；SHA-256 `bb6a63264e3b2e84fb6604c6ffc9bf3ed17fbfad17509be697dc7a44252b9102` 两端一致 | 通过 |
| `tests/test_a26_r8_legacy_sources.py` | `1cabd8b902487029b14f155249ccd96638bfcd5f` | 23716 | HTTP 200；Content-Length 23716；下载 23716 / 本地 23716；SHA-256 `e48258592257dfca7887b0a5cb235ac60eae56061d1f7f276d98ea615ebb0031` 两端一致 | 通过 |
| `tests/test_tag_recovery_ui.py` | `87f7bdea167ba28fa65a3613bd5de22ae0ffbb90` | 43933 | HTTP 200；Content-Length 43933；下载 43933 / 本地 43933；SHA-256 `96af4fe92fd5ac668b62a281d6ed13d775f93e0cb712f5671850f76ed9d8d417` 两端一致 | 通过 |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `67a980f607aca7a0f93710eedcd76f750eb1e74b` | 152578 | HTTP 200；Content-Length 152578；下载 152578 / 本地 152578；SHA-256 `8787c0a7241217f76a7ec9569cc1bcbeb9574ee486e217f4cab3399bc3fed228` 两端一致 | 通过 |
| `docs/NCM2.0_新旧功能映射表.md` | `8fddb8f81007acd3277fcbe0edc4f53d2c1f5c0e` | 63521 | HTTP 200；Content-Length 63521；下载 63521 / 本地 63521；SHA-256 `e24951e91b3fa80feaaa15070d789910f89d8f5f54049e8b81ee90caaa29a8e8` 两端一致 | 通过 |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `22cf9c8f60417d958114dd65e97fd112f590ef77` | 47941 | HTTP 200；Content-Length 47941；下载 47941 / 本地 47941；SHA-256 `db75df3a906eb1b609eb7431518142c3777d6c32b331e2522b9c1b7db6690bc1` 两端一致 | 通过 |

Raw 前缀：`https://raw.githubusercontent.com/loriYu/AO3Reader/44e878e3b3e486f09ac98fea2418d0700b6fac85/_tmp-ncm2-stage2d/ncm2/`（中文路径 URL 编码后下载）。7 件 blob 与本地 `git hash-object` 一致，字节逐字节相等。

### 27.7 R8-R2-R1 边界与挂账

- 未修改 NCM1 / NCM2 正式数据库；未执行标签 / 标题 / 简介回填或撤销；未做归档重打包、覆盖、删除或迁移；未进行云端上传 / 下载 / 迁移 / 对账，未接触缤纷 S3，未将真实资料上传外部服务；未影响 NCM1 正常使用；不可读 / 缺字段 / 关联失败均如实记录，未猜测补齐。
- 未改动 R1–R7 已通过部分，未放宽任何安全规则；未启动广告 C2。
- 挂账待后续：R7 674 条 L5 结果的稳定身份映射接入（包身份 / 条目身份 / 索引 SHA / 正文回算 SHA 对应关系）形成后再由核验器接线；读取器 → service 的应用装配接线待 NCM2 具备可隔离访问副本；NCM2 导入真实资料后再出 NCM1→NCM2 分桶；旧整包 db / staging 库 / 1,969 条旧归档条目按 R7 挂账继续核实；未来回填仍走 R3 Writer 快照绑定 / 二次校验 / 乐观并发 / 留痕撤销与 R4 准入闸门。

### 27.8 R8-R2-R1 停止状态

R8-R2-R1 到此停止，等待 ChatGPT 再次独立复核两项整改（L5 密封核验器真实流读生成、归档包身份一致性拒绝跨包移植）、回归覆盖与安全边界。本轮通过只代表 R8-R2-R1 复核缺口完成整改，**不代表 A26 全部完成、不代表历史标签已恢复、不代表正式回填已获授权**；复核通过前不接入真实外部来源、不开发真实回填生产放行、不启动下一批，不启动广告 C2。



## 28. A26-R8-R2-R1-R1：废除伪密封 / 包内容身份核验复核整改 · 交付记录

### 28.1 基线与范围

| 项 | 值 |
| --- | --- |
| R8-R2-R1-R1 开工基线 | `f5c18f47388d7c456b317769baf7f7b459742619`（R8-R2-R1 收口 HEAD），与 `origin/main` 一致 |
| 触发 | ChatGPT 对 R8-R2-R1 复核仍暂不通过；来源定位列、真实 ZIP 流读与 SHA 回算路径已确认。剩余两项：① `_VERIFIER_SECRET` 为公开源码固定常量、`_seal_proof` 为可导入普通函数，调用方可读取密钥自行生成合法密封值伪造凭据；② `archive_id` 仅用文件名，不能区分同名但内容不同的归档包 |
| 范围 | 只做 R8-R2-R1-R1 最小整改：废除伪密封方案、改进程内 fail-closed 签发边界、包内容流式 SHA 身份；补定向回归测试。**不扩大范围、不启动 A26 下一批、不回填、不连云端 / 缤纷 S3、不绕过 R3 Writer 与 R4 准入、不开放生产写入、不改 fail-closed 规则、不启动广告 C2** |

### 28.2 本轮交付结论（复核整改，只读接入与候选预览，未回填）

**问题一 · 废除硬编码密钥密封，改进程内 fail-closed 签发边界**：单进程 Python 架构下不存在防御已拥有本机代码执行权限调用方的不可伪造边界，继续用固定常量 / 私有函数 / SHA 混淆只是制造假象。移除 `_VERIFIER_SECRET`、`_seal_proof`、`_proof_is_sealed` 旧攻击路径，不再换另一个硬编码密钥。外部调用方直接构造的 `ArchiveL5Proof` 签发标记 `_issued` 为假，服务层一律不采信；唯一置真路径是受控核验器 `ArchiveL5Verifier` 在同一受控调用链实际开包、流读正文、回算 SHA 并比对通过后在模块内部签发。边界如实标注：只区分核验器同一调用链产物与外部手工声明对象，**不防御已经可以修改本机代码 / 反射改哨兵的恶意进程**。

**问题二 · 归档包身份改用整包内容流式 SHA256**：核验器构造时分块流式计算整包 SHA256（不整体读入内存）作为包内容身份；凭据绑定该包身份、条目身份、索引 SHA 与正文回算 SHA。服务层校验记录包内容身份与凭据一致；同名不同内容包身份必不同，凭据不可跨包移植；包身份缺失或无法计算一律 `unverified`；归档核验后被替换，包内容身份改变，旧凭据失效。读取器 `read_archive_zip` 记录 `archive_id` 同口径填整包流式 SHA256。

**保留**：R8-R2 起已通过的单本候选来源定位列、历史台账强制历史、未关联独立分组、四组分列、隐私脱敏与只读边界均保留不变。

**未越界**：本轮未改动 `models.py`、`tag_recovery_writer.py`、ORM、DB、Cloud；读取器仍只读，Writer / ORM / DB / Cloud 未扩大修改范围。

### 28.3 修改文件清单

#### 28.3.1 业务源码

- `src/ncm2/library/legacy_sources.py`：移除密封令牌 / 密封函数；`_hash_file_stream` 流式包身份；签发标记；`ArchiveL5Verifier` 包内容身份流读核验器（真实开包、唯一定位、流式读正文、回算包 SHA 与正文 SHA、比对通过才签发、失败不出凭据）。
- `src/ncm2/library/tag_recovery_service.py`：`_l5_proof_trusted` 改为签发标记 + 包内容身份一致性闸门。

#### 28.3.2 隔离测试

- `tests/test_a26_r8_legacy_sources.py`（29 例）：旧密封攻击路径符号已移除；手工构造 `verified=True` 签发标记为假不可信；真实隔离 ZIP 流读签发进预览；归档被替换旧凭据失效；同名不同内容跨包移植拒绝；正文替换 / 损坏、索引 ≠ 正文、重复条目、缺失条目、身份不符、包不可读均拒绝；L4 / 冲突 / 路径降级 / 历史 / 台账历史 / 未关联 / 只读无写回保留。
- `tests/test_tag_recovery_ui.py`（49 例）：唯一可信 L5 记录由真实隔离 ZIP 经核验器生成；候选行与未关联行展示来源定位；隐私开启定位 / 标签 / 指纹脱敏；历史版 / 未关联 / 只读用例保留。

#### 28.3.3 文档

- `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md`：新增 §10.24（两项整改口径、改动边界、隔离测试覆盖、回归结果、未验证事项与停止状态）。
- `docs/NCM2.0_新旧功能映射表.md`：A26 条目补 R8-R2-R1-R1 口径与未实现边界。
- `docs/NCM2.0_第二阶段专题覆盖矩阵.md`：§07 第 7 条补 R8-R2-R1-R1 口径与未实现边界。
- 本台账（新增 §28）。

### 28.4 提交链

> R8-R2-R1-R1-1 为源码 / 测试 / 报告 / 映射 / 矩阵业务笔；R8-R2-R1-R1-2 为台账收口自指笔（无业务改动）。收口笔按最终 HEAD 回填父子 SHA。

| 笔 | HEAD | 父提交 | 说明 |
| --- | --- | --- | --- |
| R8-R2-R1-R1-1 | `56e6d494d680ae78920d77ef7fd312f67ea0a975` | `f5c18f47388d7c456b317769baf7f7b459742619` | feat(ncm2-a26-r8-r2-r1-r1): 废除伪密封 + 包内容流式 SHA 身份核验器 + 隔离测试与报告映射矩阵口径 |
| R8-R2-R1-R1-2 | 以最终 `git rev-parse HEAD` 实取为准 | `56e6d494d680ae78920d77ef7fd312f67ea0a975` | docs(ncm2-a26-r8-r2-r1-r1): 台账 §28 本轮记录 / 指纹回填（收口自指笔，无业务改动） |

> R8-R2-R1-R1-2 为 R8-R2-R1-R1 最终收口笔（无业务改动）；台账自身 blob 随收口笔变化，按自指口径不列入指纹 / Raw 核验表。Raw 核验锚定业务笔 R8-R2-R1-R1-1。

### 28.5 测试结果

**Linux（云主机 vm）**
- A26 定向（service 21 + writer 37 + UI 49 + R7 隔离原型 6 + R8 隔离 29）：**142 passed**（15.32s）。
- 全量回归：**1603 passed, 2 skipped, 0 failed**（164.63s，107 warnings）。
- 2 skipped 为 Windows 专用用例；warning 为既有 zipfile 重复名 / SQLAlchemy 弃用告警，非断言失败。

**Windows（KEFIRA 本地 PC）**
- R8-R2-R1-R1 隔离测试本轮未在 Windows 复跑；Linux 结果仅对 Linux 环境负责，不用 Linux 冒充 Windows / NTFS 通过。历史 Windows 记录保留不改写。

**未覆盖**：NCM2 本地空库，真实外部来源未注入，生产归档解析成功率 / 标签恢复率不可测；旧整包 db、staging 库、1,969 条旧归档条目沿用 R7 §10.19.10 挂账；隔离夹具结果不冒充生产恢复率；真实库 / 归档 / 云端写入放行未开通。

### 28.6 Raw 逐字节核验

> 按业务笔 R8-R2-R1-R1-1 HEAD 从 `raw.githubusercontent.com` 逐件下载核验 HTTP 200 / Content-Length / 下载字节 / 本地字节 / SHA-256 / blob，结果如下（业务笔提交后回填）。台账自身 blob 自指豁免，不列入。

| 文件 | blob SHA1 | 字节 | 下载核验 | 结论 |
| --- | --- | --- | --- | --- |
| `src/ncm2/library/legacy_sources.py` | `56e65f0a35801fcf0b3ceaed2777625bae85d1d6` | 20106 | HTTP 200；Content-Length 20106；下载 20106 / 本地 20106；SHA-256 `edee7b4ffca720f3fbce8c8130dabbf9eb14c3eae6f17d3d139b118b2af15f1b` 两端一致 | 通过 |
| `src/ncm2/library/tag_recovery_service.py` | `bcec6e3e67fb97f1afb3fe426b0460edf7e41a06` | 25139 | HTTP 200；Content-Length 25139；下载 25139 / 本地 25139；SHA-256 `caec640d05e591799e2ebc79145f60dae8f98d2072b187c8f8fe714922238bd9` 两端一致 | 通过 |
| `tests/test_a26_r8_legacy_sources.py` | `3e6bf9b066cb77085f1546081177cc68713f6885` | 26603 | HTTP 200；Content-Length 26603；下载 26603 / 本地 26603；SHA-256 `eb1dc17f046f0619b3b4e3ecaefea77bc807abfd9434b07344697a82c33738c0` 两端一致 | 通过 |
| `tests/test_tag_recovery_ui.py` | `08beae17c603afaa925c7670f7f1de1eeacf89c0` | 43963 | HTTP 200；Content-Length 43963；下载 43963 / 本地 43963；SHA-256 `85533d0c68beae7203c9c82c6ae24c606afc6c0f3272114839886352b6d0c51e` 两端一致 | 通过 |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `5896a2fe743fc8416624a4f6d427d76c48651b40` | 159834 | HTTP 200；Content-Length 159834；下载 159834 / 本地 159834；SHA-256 `680a505250edebc221c86a0a9f28ad6f57c8832a3ab0cf46d50d0de1c59eff05` 两端一致 | 通过 |
| `docs/NCM2.0_新旧功能映射表.md` | `7a1bf15d2a0af2aec065c00fb4f57f5ca811cda0` | 64286 | HTTP 200；Content-Length 64286；下载 64286 / 本地 64286；SHA-256 `0200bdca182415f2ab6c35be4d28ee7a874683b616fb07681fec5872605c3bcc` 两端一致 | 通过 |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `29bb1797525af335d4e309072a3f6f1549c098d7` | 48706 | HTTP 200；Content-Length 48706；下载 48706 / 本地 48706；SHA-256 `369761d4acaada5661ac8fefb8f926853f06a1ff1056e9c8bb968fd303ba7e3f` 两端一致 | 通过 |

Raw 前缀：`https://raw.githubusercontent.com/loriYu/AO3Reader/56e6d494d680ae78920d77ef7fd312f67ea0a975/_tmp-ncm2-stage2d/ncm2/`（中文路径 URL 编码后下载）。7 件 blob 与本地 `git hash-object` 一致，字节逐字节相等。

### 28.7 R8-R2-R1-R1 边界与挂账

- 未修改 NCM1 / NCM2 正式数据库；未执行标签 / 标题 / 简介回填或撤销；未做归档重打包、覆盖、删除或迁移；未进行云端上传 / 下载 / 迁移 / 对账，未接触缤纷 S3，未将真实资料上传外部服务；未影响 NCM1 正常使用；不可读 / 缺字段 / 关联失败均如实记录，未猜测补齐。
- 未改动 R1–R7 已通过部分，未放宽任何安全规则；未启动广告 C2。
- 挂账待后续：R7 674 条 L5 结果的稳定身份映射接入（包内容身份 / 条目身份 / 索引 SHA / 正文回算 SHA 对应关系）形成后再由核验器接线；读取器 → service 的应用装配接线待 NCM2 具备可隔离访问副本；NCM2 导入真实资料后再出 NCM1→NCM2 分桶；旧整包 db / staging 库 / 1,969 条旧归档条目按 R7 挂账继续核实；未来回填仍走 R3 Writer 快照绑定 / 二次校验 / 乐观并发 / 留痕撤销与 R4 准入闸门。

### 28.8 R8-R2-R1-R1 停止状态

R8-R2-R1-R1 到此停止，等待 ChatGPT 再次独立复核两项整改（废除伪密封改 fail-closed 签发边界、包内容流式 SHA 身份拒绝跨包移植与归档替换失效）、回归覆盖与安全边界。本轮通过只代表 R8-R2-R1-R1 复核缺口完成整改，**不代表 A26 全部完成、不代表历史标签已恢复、不代表正式回填已获授权**；复核通过前不接入真实外部来源、不开发真实回填生产放行、不启动下一批，不启动广告 C2。


## 29. A26-R8-R2-R1-R1-R1：核验后归档文件替换失效修复 · 交付记录

### 29.1 基线与范围

| 项 | 值 |
| --- | --- |
| R8-R2-R1-R1-R1 开工基线 | `afb0ec45ed3ddf40e61ec0aedd232d3bdaa669da`（R8-R2-R1-R1 收口 HEAD），与 `origin/main` 一致 |
| 触发 | ChatGPT 对 R8-R2-R1-R1 复核确认旧硬编码密封路径已删除、进程内签发边界已如实收缩、整包 SHA256 已接入；剩余两项：① 核验器构造时先算整包 SHA、`verify()` 再第二次打开 ZIP，两次独立打开之间存在文件替换窗口；② `_l5_proof_trusted()` 仅比较 `proof.archive_id` 与 `record.archive_id` 两个内存旧字符串，未验证磁盘归档当前内容身份，归档核验后被替换时旧凭据仍可能被接受 |
| 范围 | 只做 R8-R2-R1-R1-R1 最小整改：核验器同句柄消除替换窗口、服务层凭可靠路径复核归档当前磁盘身份；补定向回归测试。**不扩大范围、不启动 A26 下一批、不回填、不连云端 / 缤纷 S3、不绕过 R3 Writer 与 R4 准入、不开放生产写入、不改 fail-closed 规则、不启动广告 C2** |

### 29.2 本轮交付结论（复核整改，只读接入与候选预览，未回填）

**问题一 · 核验器同句柄消除替换窗口**：`ArchiveL5Verifier.__init__` 不再提前打开文件计算包身份，`archive_id` 返回最近一次成功核验绑定的包身份；`verify()` 在**同一个** `open(zip_path, "rb")` 句柄上先 `seek(0)` 分块流式读完整包算包身份 SHA256，再 `seek(0)` 交 `zipfile.ZipFile(raw)` 解析同一份内容，唯一定位条目后流读正文回算 body SHA。句柄打开后绑定当时底层 inode，句柄内不随路径替换跳到新文件；用于签发凭据的包身份 SHA 与实际被打开读取的是同一份归档。包身份无法计算、条目重复 / 缺失 / 身份不明、正文读取失败、索引 SHA ≠ 正文 SHA、记录包身份与本包身份不一致时一律返回 `None`，不出凭据。

**问题二 · 服务层复核归档当前磁盘身份**：L5 最终准入闸门在既有校验（签发标记、`verified`、包身份内存一致、条目身份对应、正文 SHA == 索引 SHA、记录指纹 == 索引 SHA）之后，凭 `record.path`（归档文件实际路径；仅文件名 / locator 不算路径证据）用公开流式哈希 `hash_archive_file` 重新计算归档当前磁盘内容 SHA256；路径为空 / 计算失败 / 返回空串一律拒绝；当前磁盘 SHA 必须同时等于 `proof.archive_id` 与 `record.archive_id`，三方一致才放行。复用既有 `LegacySourceRecord.path` 字段，未扩大数据模型；`read_archive_zip` 产出记录 `path = str(zip_path)`。不把内存缓存旧 SHA 当作当前文件身份。

**保留**：R8-R2-R1-R1 废除伪密封、进程内 fail-closed 签发边界、整包内容身份口径；R8-R2 起已通过的单本候选来源定位列、历史台账强制历史、未关联独立分组、四组分列、隐私脱敏与只读边界均保留不变。

**未越界**：本轮未改动 `models.py`、`tag_recovery_writer.py`、ORM、DB、Cloud；读取器仍只读，Writer / ORM / DB / Cloud 未扩大修改范围。

### 29.3 修改文件清单

#### 29.3.1 业务源码

- `src/ncm2/library/legacy_sources.py`：核验器同句柄签发（先算包身份 SHA 再解析同一份内容）；`hash_archive_file` 公开流式身份接口；`read_archive_zip` 记录填归档实际路径。
- `src/ncm2/library/tag_recovery_service.py`：`_l5_proof_trusted` 闸门新增归档当前磁盘身份复核（凭可靠路径重算、三方一致才放行）。

#### 29.3.2 隔离测试

- `tests/test_a26_r8_legacy_sources.py`（32 例）：新增经服务层最终准入 `preview_for_book` → `_legacy_version` → `_l5_proof_trusted` 的反向用例——核验后替换 ZIP 内容、删除 ZIP、ZIP 变为坏字节不可读、记录路径为空（仅留 locator）均拒绝；正向真实隔离 ZIP 流读签发进预览；同名不同内容跨包移植（填 B 包路径、挂 A 包凭据）拒绝；原有手工构造凭据、伪造 `verified=True`、索引 ≠ 正文、重复 / 缺失条目、身份不符、包不可读、L4 / 冲突 / 历史 / 台账历史 / 未关联 / 只读无写回保留。
- `tests/test_tag_recovery_ui.py`（49 例）：夹具补可靠归档路径与签发后回填包身份；唯一可信 L5 记录由真实隔离 ZIP 经核验器生成；候选行与未关联行展示来源定位；隐私开启定位 / 标签 / 指纹脱敏；历史版 / 未关联 / 只读用例保留。

#### 29.3.3 文档

- `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md`：新增 §10.25（两项整改口径、改动边界、隔离测试覆盖、回归结果、未验证事项与停止状态）。
- `docs/NCM2.0_新旧功能映射表.md`：A26 条目补 R8-R2-R1-R1-R1 口径与未实现边界。
- `docs/NCM2.0_第二阶段专题覆盖矩阵.md`：§07 第 7 条补 R8-R2-R1-R1-R1 口径与未实现边界。
- 本台账（新增 §29）。

### 29.4 提交链

> R8-R2-R1-R1-R1-1 为源码 / 测试 / 报告 / 映射 / 矩阵业务笔；R8-R2-R1-R1-R1-2 为台账收口自指笔（无业务改动）。收口笔按最终 HEAD 回填父子 SHA。

| 笔 | HEAD | 父提交 | 说明 |
| --- | --- | --- | --- |
| R8-R2-R1-R1-R1-1 | `59cfaf8ba846ad80a0c5126d86475f22149da56e` | `afb0ec45ed3ddf40e61ec0aedd232d3bdaa669da` | feat(ncm2-a26-r8-r2-r1-r1-r1): 核验器同句柄签发 + 服务层磁盘身份复核 + 隔离测试与报告映射矩阵口径 |
| R8-R2-R1-R1-R1-2 | `c8421a1884791439d34b9063297febfac7052ae7` | `59cfaf8ba846ad80a0c5126d86475f22149da56e` | docs(ncm2-a26-r8-r2-r1-r1-r1): 台账 §29 本轮记录 / 指纹回填（收口自指笔，无业务改动） |

> R8-R2-R1-R1-R1-2 为 R8-R2-R1-R1-R1 最终收口笔（无业务改动）；台账自身 blob 随收口笔变化，按自指口径不列入指纹 / Raw 核验表。Raw 核验锚定业务笔 R8-R2-R1-R1-R1-1。

### 29.5 测试结果

**Linux（云主机 vm）**
- A26 定向（service 21 + writer 37 + UI 49 + R7 隔离原型 6 + R8 隔离 32）：**145 passed**（15.21s）。
- 全量回归：**1606 passed, 2 skipped, 0 failed**（166.70s，107 warnings）。
- 2 skipped 为 Windows 专用用例；warning 为既有 zipfile 重复名 / SQLAlchemy 弃用告警，非断言失败。

**Windows（KEFIRA 本地 PC）**
- R8-R2-R1-R1-R1 隔离与回归测试本轮**未在 Windows 运行**；Linux 结果仅对 Linux 环境负责，不用 Linux 冒充 Windows / NTFS 通过。历史 Windows 记录保留不改写。

**未覆盖**：NCM2 本地空库，真实外部来源未注入，生产归档解析成功率 / 标签恢复率不可测；旧整包 db、staging 库、1,969 条旧归档条目沿用 R7 §10.19.10 挂账；隔离夹具结果不冒充生产恢复率；真实库 / 归档 / 云端写入放行未开通。

### 29.6 Raw 逐字节核验

> 按业务笔 R8-R2-R1-R1-R1-1 HEAD 从 `raw.githubusercontent.com` 逐件下载核验 HTTP 200 / Content-Length / 下载字节 / 本地字节 / SHA-256 / blob，结果如下。台账自身 blob 自指豁免，不列入。

| 文件 | blob SHA1 | 字节 | 下载核验 | 结论 |
| --- | --- | --- | --- | --- |
| `src/ncm2/library/legacy_sources.py` | `330f9031657a29fcc18094c05928a84c5be43387` | 21773 | HTTP 200；Content-Length 21773；下载 21773 / 本地 21773；SHA-256 `d88210198c119863ace28cb8273bf15bdda00cd5c37d29f5d74a100851f2bbf7` 两端一致 | 通过 |
| `src/ncm2/library/tag_recovery_service.py` | `38d2bd2c17cc26915a42a39ca787bc82beae9947` | 25988 | HTTP 200；Content-Length 25988；下载 25988 / 本地 25988；SHA-256 `86fa1dc8446847c724030487247860b3594314cd82323c010c2c37646e66100f` 两端一致 | 通过 |
| `tests/test_a26_r8_legacy_sources.py` | `d1279105a7e298a929615b59178c74b7a2fafbfe` | 28739 | HTTP 200；Content-Length 28739；下载 28739 / 本地 28739；SHA-256 `78f08060ce4fc694bdc2f824297ab7583fcb65df35e00a7e647180e05342fd8e` 两端一致 | 通过 |
| `tests/test_tag_recovery_ui.py` | `86f9339c3b354308340c20cab6452e8a7d763e70` | 43995 | HTTP 200；Content-Length 43995；下载 43995 / 本地 43995；SHA-256 `7d1a08e9ddb8400c2c2890034bdd0543427d0aa43619cc868460006458ec5033` 两端一致 | 通过 |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `3b17f3bc31e26c48a6678230a1d7b33e0a862213` | 166414 | HTTP 200；Content-Length 166414；下载 166414 / 本地 166414；SHA-256 `ec2f306ab37d904ba75a3c40a4a4e7823fa04d475dd53f10c93651e8e6bd70d6` 两端一致 | 通过 |
| `docs/NCM2.0_新旧功能映射表.md` | `aaad7a28c9febf6e990bad08d3a6218eb01a5117` | 65044 | HTTP 200；Content-Length 65044；下载 65044 / 本地 65044；SHA-256 `265173983c662ec0cd0e33f1487906f5529581ccf28bd8b93f87cef58cafb541` 两端一致 | 通过 |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `609da69d34c7100d5b338bfcd6ecd715f158bbc7` | 49464 | HTTP 200；Content-Length 49464；下载 49464 / 本地 49464；SHA-256 `e7e0596ff329ebe899222a69b21d16fcb65e2e78f4a70bdfe0cdfa5b3f167e40` 两端一致 | 通过 |

Raw 前缀：`https://raw.githubusercontent.com/loriYu/AO3Reader/59cfaf8ba846ad80a0c5126d86475f22149da56e/_tmp-ncm2-stage2d/ncm2/`（中文路径 URL 编码后下载）。7 件 blob 与本地 `git hash-object` 一致，字节逐字节相等。

### 29.7 R8-R2-R1-R1-R1 边界与挂账

- 未修改 NCM1 / NCM2 正式数据库；未执行标签 / 标题 / 简介回填或撤销；未做归档重打包、覆盖、删除或迁移；未进行云端上传 / 下载 / 迁移 / 对账，未接触缤纷 S3，未将真实资料上传外部服务；未影响 NCM1 正常使用；不可读 / 缺字段 / 关联失败均如实记录，未猜测补齐。
- 未改动 R1–R7 已通过部分，未放宽任何安全规则；未启动广告 C2。
- 挂账待后续：R7 674 条 L5 结果的稳定身份映射接入（包内容身份 / 条目身份 / 索引 SHA / 正文回算 SHA 对应关系）形成后再由核验器接线；读取器 → service 的应用装配接线待 NCM2 具备可隔离访问副本；NCM2 导入真实资料后再出 NCM1→NCM2 分桶；旧整包 db / staging 库 / 1,969 条旧归档条目按 R7 挂账继续核实；未来回填仍走 R3 Writer 快照绑定 / 二次校验 / 乐观并发 / 留痕撤销与 R4 准入闸门。

### 29.8 R8-R2-R1-R1-R1 停止状态

R8-R2-R1-R1-R1 到此停止，等待 ChatGPT 再次独立复核两项整改（核验器同句柄消除替换窗口、服务层凭可靠路径复核归档当前磁盘身份）、回归覆盖与安全边界。本轮通过只代表 R8-R2-R1-R1-R1 复核缺口完成整改，**不代表 A26 全部完成、不代表历史标签已恢复、不代表正式回填已获授权**；复核通过前不接入真实外部来源、不开发真实回填生产放行、不启动下一批，不启动广告 C2。




