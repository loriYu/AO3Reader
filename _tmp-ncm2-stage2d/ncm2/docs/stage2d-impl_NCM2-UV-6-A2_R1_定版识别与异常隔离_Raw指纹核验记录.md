# NCM2.0 UV-6 A2 R1 定版识别准确性与单项异常隔离 · Raw 指纹核验记录

- 复核背景：A2 首版（功能提交 `662c16ecac78449d2cbbe185e9d7f015e1aaca24`）经 ChatGPT 独立复核 FAIL，定点两项：① 定版任务识别准确性；② 单项异常隔离范围。本轮只修这两项，不扩大范围。
- 本批 R1 功能提交：`84bfa503cab4819f55c926ff3a0fa78756ca2581`（main，已 push；本地 HEAD 与 `origin/main` 一致，无未推送差异）。
- 任务归属：矩阵 10 待开发 3「后台九类入口行为核查」A 类第 2 项 R1。未改 A1，未重开其他已通过批次。
- 核验口径：按功能提交 SHA 下载 GitHub Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / 物理行数 / SHA256 / Git blob SHA）；请求带 `Cache-Control: no-cache`。物理行数按字节内换行符计数。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验。

## 一、定版识别回查（不靠字段名 / 任务名猜测）

### 1.1 N1 真实枚举值

回查 NCM1 源码副本 `_tmp-ncm1-source-audit/source/novelcloud/constants.py` L79-87：

```
class TaskType:
    IMPORT = "import"
    MERGE = "merge"
    UPLOAD = "upload"
    BACKUP = "backup"
    SCAN_CLOUD = "scan_cloud"
    DEVICE_SYNC = "device_sync"
    BAIDU_SHARE = "baidu_share"
    VERSION_UPDATE = "version_update"
```

`VERSION_UPDATE` 真实类型字符串 = **`version_update`**。

### 1.2 N1 普通任务载荷对照（避免通用字段误判）

| N1 类型 | 载荷真实字段 | 备注 |
| --- | --- | --- |
| `IMPORT`（`importer.py:204`） | `source / source_kind / original_name / phase / name_rule / batch` | 无 `items`、无 `keep_file_id` |
| `MERGE`（`merge.py:127`） | `book_id / content_ids / out_path / mode / include_headings / auto_upload` | 带 `book_id`，但匹配键是 `content_ids`，不是 `keep_file_id` |
| `UPLOAD`（`merge.py:218`） | `file_id / account_id` | — |
| `VERSION_UPDATE`（`version_update.py:81/147`） | 单本 `book_id / title / keep_file_id / drop_file_id / drop_file_ids / completion / account_id / skip_cloud`；批量 `items: [{...}]` | 类型标识 `version_update` |

结论：N1 判定版类的唯一真实依据是**任务类型标识**；`items` / `book_id` / `keep_file_id` 是该类型内部结构，普通任务（MERGE 也带 `book_id`）可能携带近似字段，**不能仅凭载荷名反推**。

### 1.3 本轮识别修正

- `_VERSION_UPDATE_TYPES` 由空置改为 N1 真实值 `frozenset({"version_update"})`，不再在无真实类型值时空置并宣称已按真实类型识别；
- `_is_version_update()` 只按类型标识判定，移除原先"载荷含 `items` 列表 / 同时含 `book_id`+`keep_file_id` 即判版"的反推逻辑；`params` 入参保留，供未来合并分支解析，当前不参与判定；
- 识别为定版类仍按方案 1 跳过，原因保持「定版合并链路尚未迁入 N2」；不新增 `version_update` handler、不创建新任务、不以 `archive-books` 替代。

### 1.4 边界保守说明

N2 现有任务类型集合中现实不存在 `version_update`，隔离测试用该真实类型字符串构造定版夹具；未来 N2 迁入定版链路后，在 `_VERSION_UPDATE_TYPES` 已登记的真实类型上接合并分支。未自行发明其他类型值。

## 二、单项异常隔离范围

每条任务的完整处理过程分阶段纳入独立异常处理，阶段标记 `phase`：

| 阶段 `phase` | 覆盖环节 | 归属异常处理 |
| --- | --- | --- |
| `read_record` | 仓储读取 `repo.get` | 记录不存在（`TaskNotFoundError`）→ 可预期跳过；其余异常 → 该条 failed |
| `read_params` | 参数读取 `repo.params` | 异常 → 该条 failed |
| `classify` | 定版分类 `_is_version_update` | 异常 → 该条 failed |
| `status_check` | 状态读取与 `TaskStatus` 校验 | 异常 → 该条 failed |
| `retry` | 单任务 `retry_failed`（既有门禁） | 门禁拒绝 / 其余异常 → 该条 failed |
| `register_result` | 结果条目登记 | 异常 → 该条 failed |

- 失败条目保留 `task_id / phase / 异常类型 / 原因`，记 `outcome="failed"`，**不伪装**为 skipped 或 success；
- 单条异常不中断后续条目；外层 `_process_one` 再有兜底 `unknown` 阶段隔离未覆盖异常；
- 汇总 `retried / failed / skipped` 由 `results` 实际条目计数，与列表严格一致；
- 批次级参数错误（入参不可迭代等）与系统级不可恢复错误不在单条隔离范围内，照常向上抛出，未被吞掉。

## 三、交付文件指纹（R1 功能提交 `84bfa50`）

| 文件（git 跟踪完整相对路径） | HTTP | Content-Length | Raw 字节 | 物理行数 | SHA256 | Git blob SHA | 比对 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/tasks/action_service.py` | 200 | 20309 | 20309 | 449 | `60018852ff3798349a88626f7bbbebec38af0f523a52129034d234b5ea8abd4f` | `0d80be8c5a1fb11603f1e29aac247646da57a776` | OK（逐字节 `cmp` 一致） |
| `_tmp-ncm2-stage2d/ncm2/tests/test_uv6_a2_retry_many.py` | 200 | 18342 | 18342 | 508 | `cbd1765127870358aace0b0bc9cd23817ca53afaec2e26ca2da8dbbd168be69f` | `2655f72954b679e422e5f5a799813958ac10b08f` | OK（逐字节 `cmp` 一致） |

Raw 地址（功能提交 `84bfa50`）：

- `https://raw.githubusercontent.com/loriYu/AO3Reader/84bfa503cab4819f55c926ff3a0fa78756ca2581/_tmp-ncm2-stage2d/ncm2/src/ncm2/tasks/action_service.py`
- `https://raw.githubusercontent.com/loriYu/AO3Reader/84bfa503cab4819f55c926ff3a0fa78756ca2581/_tmp-ncm2-stage2d/ncm2/tests/test_uv6_a2_retry_many.py`

### 与基线 `662c16e` 字节 / 行数对照

| 文件 | 基线字节 | 基线行数 | R1 字节 | R1 行数 | 增量 | 差异原因 |
| --- | --- | --- | --- | --- | --- | --- |
| `action_service.py` | 18666 | 420 | 20309 | 449 | +1643 字节 / +29 行 | 抽出 `_process_one` 分阶段隔离、`_batch_failed` 辅助；识别常量改真实值、识别逻辑改为仅按类型；文档串同步 |
| `test_uv6_a2_retry_many.py` | 12031 | 328 | 18342 | 508 | +6311 字节 / +180 行 | 既有定版用例改用真实类型值；补强普通任务近似载荷不误判；新增 4 例异常隔离（读取 / 参数 / 分类+状态 / 混合汇总一致） |

`git diff --stat 662c16e…84bfa50`：2 文件，+277 / -68 行（含改写行，行数增量以换行符口径为准）。

## 四、回归用例与任务要求对应

| R1 任务书要求 | 测试方法 | 结果 |
| --- | --- | --- |
| 普通任务含通用 `items` 载荷、不符合 N1 定版类型及结构，应正常重试 | `test_retry_many_does_not_misjudge_normal_tasks_as_version_update`（类型 `merge`，载荷含 `items/book_id/keep_file_id/content_ids`） | PASSED |
| 真实 N1 定版类型及载荷被识别，正确跳过且不入队 | `test_retry_many_skips_version_update_no_new_task`（类型 `version_update`，spy `submit` 计数为 0） | PASSED |
| 普通与定版混合时两类结果正确 | `test_retry_many_mixed_batch_results` | PASSED |
| 单条 `repo.get()` 异常，后续仍处理 | `test_retry_many_repo_get_error_isolated`（phase `read_record`） | PASSED |
| 单条 `repo.params()` 异常，后续仍处理 | `test_retry_many_params_error_isolated`（phase `read_params`） | PASSED |
| 单条状态 / 分类异常，后续仍处理 | `test_retry_many_classify_and_status_error_isolated`（phase `classify` / `status_check`） | PASSED |
| 异常条目均进 failed，汇总数量与结果列表一致 | `test_retry_many_mixed_failures_summary_and_outcome_consistent` + `_assert_summary_matches_results` | PASSED |
| 既有审计 fail-closed / 状态门禁 / 旧记录保留 / 新任务登记继续通过 | `test_retry_many_audit_missing_fails_closed_no_new_task`、`test_retry_many_status_gate_still_applied`、`test_retry_many_retries_multiple_failed` | PASSED |

## 五、测试读数

| 项 | 命令 | 读数 | 性质 |
| --- | --- | --- | --- |
| A2 测试文件 | `python3 -m pytest tests/test_uv6_a2_retry_many.py -q` | **13 passed**（3.96s） | 豆包隔离环境自测 |
| 相关回归（A1 扫描器 / tasks / 动作 / 归档 / writer batch / ingest 链，11 个测试文件） | `python3 -m pytest tests/test_uv6_a1_watch_scanner.py tests/test_b2_task_action.py tests/test_tasks.py tests/test_task_entry_integration.py tests/test_task_recovery_runtime.py tests/test_archive_task.py tests/test_writer_batch_scope.py tests/test_writer_batch_task.py tests/test_ingest_pipeline.py tests/test_ingest_ignore_j1.py tests/test_ingest_innext_a.py -q` | **154 passed**（28.66s） | 豆包隔离环境自测 |
| 全量 | `python3 -m pytest tests/ -q` | **2580 passed / 17 skipped / 0 failed**（701.95s，退出码 0） | 豆包隔离环境自测 |
| 基线对照 | A2 首版全量 2576 passed / 17 skipped；本批新增 4 例异常隔离 → 2580，skipped 17 不变，0 failed | 无回归 | — |
| 环境 | Linux VM；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；QT_QPA_PLATFORM=offscreen；非 root；未连真实后端 | — | — |

> 读数口径：以上为**豆包在隔离环境自测**结果，不是 ChatGPT 独立验证；独立复核结论以 ChatGPT 源码复核为准，本记录不替代独立验收。17 skipped 为既有 Windows-only / Linux-only 平台分支，非失败。

## 六、本轮边界与未触碰项

- 只修改 `src/ncm2/tasks/action_service.py` 与 `tests/test_uv6_a2_retry_many.py`；未改其他生产模块、其他测试文件及既有留证。
- 未新增任务类型 / handler / 线程 / 定时器 / 后台循环；未实现自动失败重试调度器、父子 DAG、通用批处理框架。
- 未改变单任务重试既有安全门禁（状态 / 审计 / 授权句柄剥离口径沿用 `retry_failed`）。
- 未接云端、未执行真实导入、未写正式资料库；未启动 F-4c / G；未重开 A1 及其他已通过批次。

## 七、待复核与后续

- 待 ChatGPT 再次独立源码复核；复核通过前不宣布 A2 验收通过，不自行开始 A2 之后的后台行为。
- 定版类批量合并语义仍挂账：待 N2 迁入独立定版任务链路后，在真实类型上回填合并任务数 / 书目数与批量提交；当前 `merged_tasks / merged_books` 恒 0。
