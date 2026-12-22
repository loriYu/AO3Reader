# D7-IN-1 本地入库流水线（第一批）交付说明

> 批次性质：D7 内实质性开发第一优先级「完整本地入库流水线」的第一批隔离实现。
> 基线提交：`21e1f1466efef68dcd143dbc7f53819518fb295d`。
> 安全边界：本轮仅读写隔离临时目录与隔离 SQLite；不连真实云盘、不写正式库、不触碰归档 / 备份目录、不恢复小蓝 S4 请求、不触碰缤纷云；未修改 D5/D6 已批准的授权与安全机制。

## 一、本轮落地链路

文件 / 文件夹受理 → 路径守卫根内校验 → 枚举分类（TXT 受理 / JSON 配对 / 压缩包与其他类型留痕 unsupported）→ 读字节 + SHA256 原始字节指纹 → 编码探测与换码回收 → 元数据提取（文件名解析 + 同名 sidecar JSON 配对）→ 正文 / 简介排版规整 → 完结状态保守识别 → 内容哈希 / 题名作者查重候选 → 幂等落库（`books` + `book_files`）→ M6 任务中心 handler 接入。

## 二、源码清单（`src/ncm2/library/ingest/`）

| 文件 | 职责 | 关键对象 / 函数 |
|---|---|---|
| `models.py` | 受理条目 / 报告数据结构与状态枚举 | `ExtractedMeta`、`IngestItemResult`、`IngestReport`、`STATE_INGESTED/DUPLICATE/CANDIDATE/SKIPPED/UNSUPPORTED/FAILED` |
| `encoding.py` | 字节编码探测与换码回收 | `decode_bytes`、`DecodedText`、`EncodingError`；UTF-8 BOM / UTF-8 严格优先 / GB18030 / UTF-16 / latin-1 兜底，可读率评分 |
| `metadata.py` | 文件名解析、同名 JSON 配对、字段合并 | `extract_meta`、`load_sidecar_json`、`_parse_filename`、`_tags_to_text` |
| `clean.py` | 正文 / 简介规整骨架 | `clean_body`、`clean_summary` |
| `completion.py` | 完结状态保守识别 | `detect_completion`（结尾关键词，信息不足置「未知」） |
| `dedupe.py` | 内容哈希 / 题名作者查重候选 | `lookup`、`DedupeResult`；`duplicate` / `candidate` / `new` |
| `service.py` | 受理编排与幂等落库 | `IngestService.import_paths`、`_process_one`、`_persist`、`_classify`、`_ingest_file` |
| `handler.py` | M6 任务中心接入 | `build_import_handler`（`import-books`，进度 / 取消检查 / 结果留痕） |

落库口径：复用既有 `db.session()` 事务、`uuid4().hex` 主键、`HashService` 原始字节 SHA256；正文不入台账表（设计口径：不把大段文件内容入表），`book_files` 只记身份与指纹。

## 三、测试证据（`tests/test_ingest_pipeline.py`，11 例）

隔离临时目录 + 隔离 SQLite，夹具范式对齐既有 `test_archive_task.py`。

| 用例 | 覆盖点 |
|---|---|
| `test_ingest_new_txt_file` | 新资料端到端入库，reader 可检索，标题 / 作者 / 完结落库 |
| `test_ingest_directory_recursive` | 文件夹递归枚举子目录 |
| `test_ingest_gbk_encoding_recovered` | GB18030 字节换码回收，文本可读、编码标记 |
| `test_ingest_sidecar_json_pairing` | 同名 JSON 覆盖文件名提取，summary/tags/series/平台/完结落库 |
| `test_duplicate_same_hash_marked` | 同哈希判 duplicate，不重复建书 |
| `test_candidate_same_title_author_diff_hash` | 同名同作者不同内容判 candidate，待确认 / 候选标记，记录命中既有书 |
| `test_path_level_idempotent_reimport` | 同路径同哈希二次导入幂等跳过 |
| `test_failure_does_not_block_others` | 空文件失败留痕，不阻断正常条目 |
| `test_unsupported_archive_and_other` | 压缩包 / 其他类型留痕 unsupported |
| `test_path_guard_rejects_outside_root` | 根外路径守卫拒绝，不入库 |
| `test_import_handler_end_to_end` | M6 handler 端到端：submit → 调度 → SUCCEEDED → 结果计数落库 |

分组回归读数（本轮真实运行，日志见同目录 `stage2d-impl_D7-IN-1_*_result.txt`）：

- 新测试定向：11 passed
- 非 UI base（排除 Qt / UI 独立进程组）：598 passed（基线 587 + 新增 11）
- Qt 三路径独立进程：19 passed
- UI 三文件独立进程：8 + 5 + 12 = 25 passed
- 全模块编译导入：IMPORT_OK

## 四、原定需求对照（十项重点）

| # | 原定需求 | 本轮状态 | 证据 |
|---|---|---|---|
| 1 | 本地完整入库流水线 | **部分实现**：TXT 文件 / 文件夹受理、提取、配对、查重、规整、完结、幂等落库、失败恢复已闭环；解压接入、完整清洗、版本自动归并未完成 | `service.py`、`test_ingest_pipeline.py` |
| 2 | ZIP / RAR 解压和文件识别 | **部分实现**：TXT 格式识别完成；ZIP/RAR/7z 等识别后标记 unsupported，本轮不解压 | `service._classify`、`test_unsupported_archive_and_other` |
| 3 | 元数据提取、查重、清洗 | **部分实现**：文件名 / JSON 元数据提取、哈希 + 题名作者查重、排版规整骨架完成；广告 / 引流 / 水印 / 联系方式规则定位与片段级删除、完整简介清洗未做 | `metadata.py`、`dedupe.py`、`clean.py` |
| 4 | 完结状态识别与版本归并 | **部分实现**：结尾关键词保守完结判定完成；多版本比较与自动归并仅落候选标记，未做归并 / 定版 | `completion.py`、`dedupe.py` |
| 5 | 小蓝云盘约三万本接管与对账 | **尚未实现**，本轮未触及 | — |
| 6 | 缤纷云 S3 适配、双云分仓与备份 | **尚未实现**，本轮未触及 | — |
| 7 | 云端上传 / 下载 / 补缺 / 删除 / 恢复工作流 | **尚未实现**，本轮未触及 | — |
| 8 | AppContext 到生产授权执行链完整接线 | **尚未实现**，本轮 handler 预留 `grant_tasks` 注入位，未接生产可信链 | `handler.py` |
| 9 | 真实旧库迁移、备份损坏恢复、发布回滚 | **尚未实现**，本轮未触及 | — |
| 10 | 旧版页面及对话框功能继承 | **尚未实现**，本轮未触及 | — |

## 五、明确局限与未实现项（不冒充已完成）

- 解压与临时目录安全管理：ZIP/RAR 本轮仅识别留痕，未实现解压、临时目录隔离与压缩包内条目安全核验。
- 清洗：`body_cleaned=True` 仅表示已过排版规整骨架，不等同人工复核完成的精洗；广告规则库、夹心广告片段级删除、乱码后正文规整归后续批次。
- 查重：候选不自动合并 / 覆盖；候选 / 免查重对独立表建模、题名 FTS 与百万级索引归后续专题；缺作者场景仅题名相同的保守候选标记。
- 完结识别：无章节结构解析；残篇 / 截断双页签判定归后续批次。
- 元数据：平台别名归一、标题 / 作者词库待与旧版对齐；本轮不据题材 / 作者名硬猜平台。
- 版本归并：同版跳过判定、版本比较定版、原始留痕链未在本轮落地。

## 六、结论

本批仅完成本地入库流水线第一批隔离实现与回归；**不代表 D7 通过，不代表 NCM 2.0 正式可用或正式交付**。十项原定需求中第 5–10 项尚未实现，第 1–4 项为部分实现，后续批次在 D7 内继续补齐。
