# NCM2 A26 历史标题标签恢复 · 只读调查 —— 交付台账

> 任务编号：NCM2-TAG-RECOVERY-INV
> 仓库：https://github.com/loriYu/AO3Reader
> NCM1 固定参考 SHA：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
> NCM2 工作基线 HEAD：`3d5316b025523d462c7ca42029e856a6e3640e42`
> 性质：**只读调查 / 可恢复性盘点**；不实现回填、不写正式库、不连正式资料目录、不操作云端。

## 1. 基线与同步状态

| 项 | 值 |
| --- | --- |
| 起点基线 | `3d5316b025523d462c7ca42029e856a6e3640e42`，与 `origin/main` 一致；开工前 `fetch origin`，0 ahead / 0 behind，工作区干净 |
| 远端核对 | 未覆盖或回退他人提交；本批 tracked 改动为 2 份矩阵回填 + 1 份调查报告 + 1 份隔离测试 |
| 工作区 | `__pycache__/`、`dev/`、`logs/`、`.pytest_cache` 为未跟踪本地产物，未入库 |

## 2. 提交链

| 序号 | 提交 SHA | 父提交 | 说明 |
| --- | --- | --- | --- |
| TR-1 | `57d5f81efd705b8dda10d7b79a3d9b4bcb96f8e9` | `3d5316b025523d462c7ca42029e856a6e3640e42` | docs(ncm2-a26-inv): 历史标题标签恢复只读调查报告 + 隔离测试 + 矩阵回填 |
| TR-2 | `ae70eb133f939b386582130cb8a7d6c6b7d1a88f` | `57d5f81efd705b8dda10d7b79a3d9b4bcb96f8e9` | docs(ncm2-a26-inv): 台账收口（提交链 / 指纹 / Raw 核验结论回填） |

## 3. 修改文件清单

### 3.1 业务源码

**本批无业务源码改动**。未新增生产模块、未改表结构、未接入任何回填链路。

### 3.2 隔离测试（TR-1）

- `tests/test_ncm2_tag_recovery_investigation.py`：临时 SQLite + 临时夹具；验证候选从 `original_name` 抽取、关联 `book_id`、歧义排除、缺名不臆造、预览不改变库内 title/author/summary/tags、空简介与无候选口径。7 例。

### 3.3 文档（TR-1）

- `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md`：主调查报告（链路证据、逐来源盘点、逐类标签可恢复性分类、十问回答、风险、下一阶段方案、未验证假设清单、边界声明）。
- `docs/NCM2.0_新旧功能映射表.md`：C 部分新增 A26 条目（S4，调查盘点完成、回填链路未迁入）；标题编号 A01–A26。
- `docs/NCM2.0_第二阶段专题覆盖矩阵.md`：§07 补第 7 条历史标题标签恢复（A26）说明，标注与 A25 广告闭环相互独立。

## 4. 文件指纹（提交前本地口径）

| 文件 | blob SHA1 | 字节 | SHA-256 前 16 |
| --- | --- | --- | --- |
| `tests/test_ncm2_tag_recovery_investigation.py` | `ce02e16d2e61773d1fd4ff4e81770cc248a3ba54` | 8531 | `548511e42976fa9d` |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | `e6bf078fbb0542c0965e333717f9d77331119102` | 23144 | `4040ed73bf9f1276` |
| `docs/NCM2.0_新旧功能映射表.md` | `2341d16eb3b825381d32027803d171fc8ce99f11` | 49804 | `afea2dd505ab00a8` |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | `56daaac6c8728632174d8395eed7b15d1ef67928` | 36251 | `8d5a8ee587844fc6` |

> 台账自身 blob 随收口笔变化，按自指口径不列入指纹表。

## 5. 测试结果

### 5.1 本批隔离测试

- 命令：`PYTHONPATH=src QT_QPA_PLATFORM=offscreen pytest tests/test_ncm2_tag_recovery_investigation.py -q`
- 结果：**7 passed**。

### 5.2 定向回归

- 命令：`PYTHONPATH=src QT_QPA_PLATFORM=offscreen pytest tests/test_writer_metadata.py tests/test_writer_batch_scope.py tests/test_writer_batch_task.py tests/test_writer_preview_consistency.py tests/test_ingest_innext_a.py tests/test_ingest_pipeline.py tests/test_ncm2_tag_recovery_investigation.py -q`
- 结果：**105 passed**。

### 5.3 全量回归

- 命令：`PYTHONPATH=src QT_QPA_PLATFORM=offscreen pytest tests/ -q`
- 结果：**1458 passed, 2 skipped, 0 failed**（基线 1451 passed + 本批新增 7；无回归）。

### 5.4 环境与跨平台声明

- 环境：Debian/Ubuntu Linux x86_64；Python 3.12.11；pytest 9.2.0；`QT_QPA_PLATFORM=offscreen`；`PYTHONPATH=src`。
- **Windows 测试：本批未运行**；2 skipped 为 Windows 专用用例，Linux 结果不冒充 Windows 通过。

## 6. 调查结论要点（详见主报告）

1. 被剥的民间写法标签（CP 向/H1/缓读/高效文/重填文）未落入 NCM1 任何业务字段；本机最稳定线索为 `book_files.original_name`，其次归档旧名、历史备份为待核实来源。
2. 本环境不可达正式库 / 归档库 / 历史备份，**真实恢复率与各类标签数量未实测**，相关判断为【未验证假设】。
3. 词表内版本/状态/质量词本就留有 `tags` / 文件行痕迹；民间写法一律人工确认；书名号内与长句/含标点括号为歧义，不自动提取。
4. 下一阶段回填只写 `summary` 首行，`title`/`author` 不动；复用 Writer 预览/留痕/撤销骨架，过授权、审计、写入保护；与 A25 广告闭环相互独立。

## 7. 边界与挂账

- 未实施：候选提取生产链路、关联视图、预览 UI、人工确认、受控回填、撤销链路；旧资料重扫、清洗预览写回、单本/批量清洗（A25 C2–C5）；简介重抽、书尾垃圾行、命名清理、byline/titleclean。
- 未连接正式库 / 正式资料目录 / 云端；未修改任何书籍标题、作者、简介、文件名；未移动/重命名/删除/覆盖文件；未改动 NCM1 资料。
- 挂账待后续：正式库只读全量统计、归档条目名核对、历史备份可用性核实、民间标签含义与词表补充、多来源冲突比对、多版本错挂风险核对。

## 8. Raw 逐字节核验

按 TR-1 提交 SHA `57d5f81efd705b8dda10d7b79a3d9b4bcb96f8e9` 从 `raw.githubusercontent.com` 下载核验 4 件非台账文件：

| 文件 | HTTP | Content-Length | 下载字节 | 本地字节 | SHA-256 | 结论 |
| --- | --- | --- | --- | --- | --- | --- |
| `tests/test_ncm2_tag_recovery_investigation.py` | 200 | 8531 | 8531 | 8531 | 一致 | PASS |
| `docs/roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` | 200 | 23144 | 23144 | 23144 | 一致 | PASS |
| `docs/NCM2.0_新旧功能映射表.md` | 200 | 49804 | 49804 | 49804 | 一致 | PASS |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 200 | 36251 | 36251 | 36251 | 一致 | PASS |

**合计 4/4 PASS，0 FAIL**；无截断、无编码转义、无远端本地不一致。台账自身 blob 随 TR-2 收口笔变化，按自指口径不列入指纹表。

## 9. 停止状态

本批到此停止，等待 ChatGPT 独立复核调查报告与源码证据。复核通过前不启动标签提取回填开发，不启动广告 C2，不扩大范围。
