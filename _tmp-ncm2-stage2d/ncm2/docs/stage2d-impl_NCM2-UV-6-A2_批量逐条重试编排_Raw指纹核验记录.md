# NCM2.0 UV-6 A2 批量逐条重试编排 · Raw 指纹核验记录

- 施工基线：NCM2 HEAD `98de85bc8ab6cfa067efdf90534dc5c1b2e63db8`（= `origin/main`，A1 R1.4 留证；开工前平齐，工作区无已跟踪改动）。
- 本批 A2 功能提交：`662c16ecac78449d2cbbe185e9d7f015e1aaca24`（main，已 push；本地 HEAD 与 `origin/main` 一致，无未推送差异）。
- 任务归属：矩阵 10 待开发 3「后台九类入口行为核查」之 A 类第 2 项。A1 已经 ChatGPT 独立复核 PASS 并关闭，本批不重开 A1。
- 范围修正（复核方拍板方案 1：骨架先行）：普通可重试任务继续按 N2 现有单任务重试门禁逐条重试；定版 / 版本更新类任务依据真实类型与载荷识别，本轮统一标记跳过，原因记「定版合并链路尚未迁入 N2」，**不**创建新的可执行任务、**不**以归档写入任务代替；未来合并链路迁入后再回填批量合并语义。本批不新增独立 `version_update` 类型、不新增 handler、不改动一键定版现有边界。
- 核验口径：按功能提交 SHA 下载 GitHub Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / 物理行数 / SHA256 / Git blob SHA）；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验。

## 一、开工前逐项对照（不以函数名猜测）

### 1.1 NCM1 `retry_many()` 真实行为（`core/tasks.py` L305-372，已逐行核对）

入参 `task_ids: list[str], force: bool = True`；报告 `{retried, merged_tasks, merged_books, skipped}`。逐条：

1. 记录不存在，或状态不在 `(FAILED, CANCELLED)` → `skipped += 1`；
2. 类型 `VERSION_UPDATE`：解析载荷 `items`（或单本 `book_id/keep_file_id/drop_file_id(s)` 兜底归一），收集 items、累积 `account_id/skip_cloud`，旧记录置 `CANCELLED` 并注明「已并入批量定版（N 本）」，`continue`；
3. 非版本更新类：非 `force` 且 `attempts >= max_attempts` → `skipped`；否则复活为 `PENDING`、清错误 / 消息 / 取消标志 / `finished_at`，`retried += 1`；
4. 遍历结束后若有 items，`submit(VERSION_UPDATE, {items, account_id, skip_cloud}, priority=300)`，回填 `merged_tasks/merged_books`。
> 源码注释：逐条重排版本更新任务会把同一归档包整包重写 N 次（12-03 写满 F 盘的成因）。

### 1.2 NCM2 已有能力（保留，不回退、不重复造）

- 单任务重试 `TaskActionService.retry_failed()`：仅 `FAILED` 可重试；登记一条**新任务**入队，旧失败记录保留为历史（不复活旧记录）；新任务剥离旧 `grant_id`；审计门禁 `_open_intent/_close_intent` 未装配 / 意图未持久化 / STARTED 未持久化即 fail-closed。
- 仓储 `TaskRepository`：get/list/list_active/find_active_by_fingerprint/create/transition/finalize/record_failure/bump_attempts/params/context；无 `max_attempts` 字段，次数限制由调度层 attempts 计数。
- 调度 `submit()`：类型 + 参数指纹活动去重，create 后转 `QUEUED` 入队。
- 已注册类型：`archive-books / import-books / completion-scan / cloud-upload / cloud-delete / batch-metadata / meta-edit / undo`（测试占位 `echo`）。

### 1.3 本批缺失与最小迁入范围

- 批量入口：遍历、分类、逐条走既有单任务门禁；结果区分成功 / 失败 / 跳过及原因，单项失败不掩盖其余条目；
- 不可重试（SUCCEEDED / CANCELLED / 活动态 / 不存在）正确跳过；重复 ID、无效 ID 处理；
- 批量不绕过既有授权 / 状态 / 审计门禁。
- 明确**未**迁入：自动失败重试调度器、父子任务 DAG、常驻线程 / 定时器 / 后台循环、通用批处理框架；定版类批量合并本体。

### 1.4 关键现状核实（N2 无独立定版任务链路）

全仓检索确认：N2 尚未迁入独立「版本更新 / 一键定版」任务链路；`pending_service` 仅做「同书 / 不同书」候选决议，多处矩阵 / 交付说明把「一键定版 / 拆书」列为后续准入、本批排除。N1 `VERSION_UPDATE` 载荷围绕 `book_id/keep_file_id/drop_file_ids/completion/account_id/skip_cloud`（留版删旧版 + 归档按包合并重写），N2 既无该类型也无对应 handler。故按复核方方案 1，定版类本轮只跳过并挂账，不制造不可执行的僵尸任务。

## 二、交付文件指纹（功能提交 `662c16e`）

| 文件（git 跟踪完整相对路径） | HTTP | Content-Length | Raw 字节 | 物理行数 | SHA256 | Git blob SHA | 比对 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/tasks/action_service.py` | 200 | 18666 | 18666 | 420 | `0a573fe31b2394d1c2f3c868608bcabda8e97b6d833fb6ac059b2ff13b7d66fc` | `c7838813a7bf2511d496129bf7aca4078e241745` | OK（逐字节 `cmp` 一致） |
| `_tmp-ncm2-stage2d/ncm2/tests/test_uv6_a2_retry_many.py` | 200 | 12031 | 12031 | 328 | `b4c313171346c76548dcafdc9bee398866201338943482a33aecfe6c0191c43f` | `007a4c306bb13ebdccc9a487a51da7437167aa50` | OK（逐字节 `cmp` 一致） |

Raw 地址（功能提交 `662c16e`）：

- `https://raw.githubusercontent.com/loriYu/AO3Reader/662c16ecac78449d2cbbe185e9d7f015e1aaca24/_tmp-ncm2-stage2d/ncm2/src/ncm2/tasks/action_service.py`
- `https://raw.githubusercontent.com/loriYu/AO3Reader/662c16ecac78449d2cbbe185e9d7f015e1aaca24/_tmp-ncm2-stage2d/ncm2/tests/test_uv6_a2_retry_many.py`

### 与基线（`98de85b`）字节 / 行数差异对照

| 文件 | 基线字节 | 基线行数 | 本轮字节 | 本轮行数 | 增量 | 差异原因 |
| --- | --- | --- | --- | --- | --- | --- |
| `action_service.py` | 11948 | 281 | 18666 | 420 | +6718 字节 / +139 行 | 新增 `retry_many` 批量编排、`_is_version_update` / `_batch_entry` 辅助、定版类常量与文档串；既有单任务逻辑零改动（纯新增，无删改） |
| `test_uv6_a2_retry_many.py` | —（新文件） | — | 12031 | 328 | 新增 | A2 隔离测试 9 例，基线无同名文件 |

物理行数按字节内换行符计数；`action_service.py` 增量 139 行与 `git diff --stat`（+139 insertions，0 删除）一致。

> 与 A1 报告行数差异说明：A1 系列报告记录的是 `test_uv6_a1_watch_scanner.py`（654 行），本轮 A2 涉及的是 `action_service.py` 与新测试文件 `test_uv6_a2_retry_many.py`；A1 扫描器文件本轮**零改动**（`git diff 98de85b…662c16e -- tests/test_uv6_a1_watch_scanner.py` 为空），不存在跨文件行数可比性。

## 三、落点与验收对照

| A2 验收重点 | 实现落点 | 结果 |
| --- | --- | --- |
| 多个普通任务逐条重试 | `retry_many` 对 FAILED 条目逐条调 `retry_failed`，登记新任务、旧记录保留历史 | 用例 `test_retry_many_retries_multiple_failed` PASSED |
| 单项失败不掩盖其他结果 | `retry_failed` 抛 `TaskActionDeniedError` 或其他异常均隔离到该条目 `failed`，继续下一条；`ok` 仅在有 failed 时为 False | 用例 `test_retry_many_isolated_failure_does_not_mask_others` PASSED |
| 不可重试任务正确跳过 | SUCCEEDED / CANCELLED / 活动 QUEUED / 不存在 ID 分别记 `unavailable` / `invalid` 跳过 | 用例 `test_retry_many_skips_unretryable_records` PASSED |
| 版本更新任务合并语义（本轮挂账） | 识别到定版类记 `skipped`，原因「定版合并链路尚未迁入 N2」；不 submit、不调归档写入；`merged_tasks/merged_books` 恒 0 | 用例 `test_retry_many_skips_version_update_no_new_task` PASSED |
| 混合任务类型批量结果 | 普通重试 + 定版跳过 + 成功跳过 + 不存在，分类齐全 | 用例 `test_retry_many_mixed_batch_results` PASSED |
| 重复选择及无效任务 ID | 重复 ID 记跳过；空串 / None / 空白归一为无效空标识 | 用例 `test_retry_many_duplicate_and_empty_ids` PASSED |
| 批量不绕过单任务授权 / 状态 / 次数门禁 | 普通条目复用 `retry_failed` 既有审计与状态门禁；审计未装配整体 fail-closed，不产生新任务 | 用例 `test_retry_many_audit_missing_fails_closed_no_new_task` / `test_retry_many_status_gate_still_applied` PASSED |
| 定版载荷不误伤普通任务 | 仅 `items` 非空 dict 列表，或同时含 `book_id` + `keep_file_id` 才判定版；普通单 `book_id` 不误判 | 用例 `test_retry_many_does_not_misjudge_normal_tasks_as_version_update` PASSED |

### 定版类识别口径（显式、可审计）

- 类型标识集合 `_VERSION_UPDATE_TYPES`：本轮为空（未来链路迁入后在此登记类型名）；
- 载荷特征（对齐 N1 `VERSION_UPDATE` 真实字段）：`items` 为非空 dict 列表；或同时存在非空 `book_id` 与 `keep_file_id`；
- 不靠任务名猜测；普通归档 / 导入类型载荷不含 `keep_file_id`，不会被误判。

## 四、测试读数

| 项 | 命令 | 读数 | 性质 |
| --- | --- | --- | --- |
| A2 测试文件 | `python3 -m pytest tests/test_uv6_a2_retry_many.py -q` | **9 passed**（2.55s） | 豆包隔离环境自测 |
| 相关回归（A1 扫描器 / tasks / 动作 / 归档 / writer batch / ingest 链，11 个测试文件） | `python3 -m pytest tests/test_uv6_a1_watch_scanner.py tests/test_b2_task_action.py tests/test_tasks.py tests/test_task_entry_integration.py tests/test_task_recovery_runtime.py tests/test_archive_task.py tests/test_writer_batch_scope.py tests/test_writer_batch_task.py tests/test_ingest_pipeline.py tests/test_ingest_ignore_j1.py tests/test_ingest_innext_a.py -q` | **154 passed**（24.59s） | 豆包隔离环境自测 |
| 全量 | `python3 -m pytest tests/ -q` | **2576 passed / 17 skipped / 0 failed**（731.16s，退出码 0） | 豆包隔离环境自测 |
| 基线对照 | A1 R1.4 全量 2567 passed / 17 skipped；本批新增 A2 9 例 → 2576，skipped 17 不变，0 failed | 无回归 | — |
| 环境 | Linux VM；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；QT_QPA_PLATFORM=offscreen；非 root；未连真实后端 | — | — |

> 读数口径：以上为**豆包在隔离环境自测**结果，不是 ChatGPT 独立验证；独立复核结论以 ChatGPT 源码复核为准，本记录不替代独立验收。17 skipped 为既有 Windows-only / Linux-only 平台分支，非失败。

## 五、本轮边界与未触碰项

- **未实现自动失败重试调度器**：无后台自动重排；批量仅由调用方显式触发。
- **未加父子任务 DAG**、未加常驻线程 / 定时器 / 后台循环；未扩大为通用批处理框架。
- **未改变单任务重试既有安全门禁**：状态门禁、审计 fail-closed、授权句柄剥离口径全部沿用 `retry_failed`。
- **未执行真实导入**：未调用入库 handler；未连接云端、未写正式资料库。
- **未新增 `version_update` 任务类型 / handler**；未改动一键定版既有边界；定版合并为挂账扩展位置，**不**标记为已迁移能力，也**不**永久排除。
- 未修改其他生产模块、其他测试文件及既有留证；未重开 F-4a / F-4b / F-5a / F-5b / F-5c 或其他已通过批次；未启动 A2 之后的 F-4c / G；未重开 A1。

## 六、待复核与后续

- 待 ChatGPT 独立源码复核；复核通过前不宣布 A2 验收通过，不自行开始 A2 之后的后台行为。
- 定版类批量合并语义待 N2 迁入独立定版任务链路后，在 `retry_many` 回填合并任务数 / 书目数与批量提交；当前 `merged_tasks / merged_books` 恒 0。
- 真实目录挂载、长驻线程、真实后端往返等仍归 UV-6 / UV-2 真实环境挂账，本批隔离结果不替代真机验收。
