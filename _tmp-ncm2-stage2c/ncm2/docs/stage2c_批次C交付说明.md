# NCM 2.0 批次 C 交付说明：本地归档与版本留痕

## 一、提交信息

| 项 | 值 |
| --- | --- |
| 分支 | `feat/ncm2-base` |
| 业务源码 / 测试 / 截图 / 设计文档提交 | `061e17c5f010e4acb638c5e5fbf908613d781a6e` |
| 父提交（业务提交的父） | `08f61af57f3c9f625cee598c3f86df913fbe80c1`（批次 B fix3） |
| 文档增量提交 | 交付说明在业务提交之上做若干文档增量提交，完整 SHA 以 `git log` 为准 |
| 提交时间 | 源码 2026-12-19 13:18:10 +0800；文档随后增量提交 |
| 提交说明 | `stage2c: 本地归档、版本留痕与一致性核验（C1-C4）`；后续 `docs(stage2c): …` 回填交付说明与提交链 |

提交链：`08f61af5`（B fix3）→ `061e17c5`（业务源码）→ 文档增量提交（见 `git log --oneline`）。未覆盖历史提交；本轮为定向增量提交。

## 二、源码变更清单

### 新增

| 文件 | 职责 |
| --- | --- |
| `src/ncm2/library/archive_service.py` | `ArchiveService`：前置核验、版本判定、副本写入与回读校验、版本历史查询、一致性核验；`build_archive_handler`：`archive-books` 批量任务 handler 工厂 |

### 修改

| 文件 | 变更 |
| --- | --- |
| `src/ncm2/library/orm.py` | 新增 `BookFileRow`、`ArchiveEntryRow` 映射与种类 / 状态常量；唯一约束 `(book_id, source_path)` |
| `src/ncm2/library/models.py` | 新增 `ArchiveChange`、`ArchiveEntryView` 只读视图与预览状态常量 |
| `src/ncm2/db/database.py` | `SCHEMA_VERSION` 4 → 5；`create_all` 显式加载 ORM 模块，保证新表注册不依赖导入顺序 |
| `src/ncm2/ui/app.py` | 装配 `ArchiveService` 并注册 `archive-books` handler；未新增归档按钮或重复入口 |

### 未改动的既有契约

- M5b 许可要素 / 单次消费 / 目标串行锁；M6 九态状态机 / 调度器 / 恢复口径；`books` / `metadata_op_records` / 任务表结构均未改。
- 复用既有操作类型：`READ_ONLY_QUERY`（源字节读取）、`WRITE`（副本可逆写入）；未新增危险操作类型。

## 三、测试清单

### 新增 `tests/test_archive_service.py`（15 例）

| 用例 | 覆盖场景 |
| --- | --- |
| `test_archive_ok_copies_verified_copy_keeps_source` | 正常归档：副本落地、回读哈希一致、源资料保留不丢 |
| `test_archive_preview_does_not_write_copy` | 预览不落副本、不留痕 |
| `test_archive_unknown_book_rejected` | 台账无资料 → 拒绝 |
| `test_archive_missing_source_rejected` | 归档前源文件缺失 → 拒绝，不产生副本 |
| `test_archive_outside_library_rejected` | 源路径越出隔离 Library → 拒绝 |
| `test_archive_directory_source_rejected` | 源为目录 → 拒绝 |
| `test_archive_rejects_if_source_changed_since_preview` | 归档前源内容变化（预览快照不符）→ 拒绝 |
| `test_duplicate_archive_reuses_existing_copy` | 内容未变化重复归档：复用既有副本，不新建、不覆盖 |
| `test_changed_content_creates_new_version_with_parent_link` | 同一资料多版本：版本号递增、父版本链关联、两份副本保留 |
| `test_existing_archive_target_not_overwritten` | 归档目标已存在 → 未经确认不覆盖，既有副本保持 |
| `test_verify_detects_missing_copy` | 历史核验识别副本缺失 |
| `test_verify_detects_mismatched_copy` | 历史核验识别副本哈希不一致 |
| `test_verify_confirms_verified_copy` | 历史核验通过标 verified |
| `test_failed_verification_not_marked_success` | 核验失败不得标记为成功 |
| `test_copies_stay_inside_isolated_archive` | 副本只落在隔离 Archive 目录内 |

### 新增 `tests/test_archive_task.py`（5 例）

| 用例 | 覆盖场景 |
| --- | --- |
| `test_batch_archive_success` | 批量归档任务成功：两本 verified、进度 2/2、结果留痕 |
| `test_batch_archive_partial_failure_continues` | 部分失败不阻断其余条目；成功条目正常归档 |
| `test_batch_archive_missing_path_mapping_rejected` | 缺源路径映射逐条拒绝，不冒充成功 |
| `test_archive_task_restart_reads_original_params` | 重启恢复读原始 params，不重新生成预览 / 快照 |
| `test_archive_task_interrupted_not_replayed` | 中断任务转 INTERRUPTED，不自动重放、不自动入队 |

### 全量回归

- 原始日志：`docs/stage2c_pytest_result.txt`
- 结果：**246 passed, 1 skipped in 13.82s**（批次 B 基线 226 passed / 1 skipped + 本批新增 20 例；原始日志见 `docs/stage2c_pytest_result.txt`）。

## 四、归档目录与文件清单（本批提交内）

```
ncm2/
├── src/ncm2/
│   ├── db/database.py                    (修改)
│   ├── library/
│   │   ├── archive_service.py            (新增)
│   │   ├── models.py                     (修改)
│   │   └── orm.py                        (修改)
│   └── ui/app.py                         (修改)
├── tests/
│   ├── test_archive_service.py           (新增, 15 例)
│   └── test_archive_task.py              (新增, 5 例)
└── docs/
    ├── stage2c_批次C设计说明.md
    ├── stage2c_数据模型与变更说明.md
    ├── stage2c_pytest_result.txt
    └── stage2c_shots/
        ├── 01_任务中心_批量归档成功.png
        └── 02_资料列表_隔离样例.png
```

## 五、隔离边界证据

| 项 | 状态 |
| --- | --- |
| 正式库 `F:\NCM\data\Database\library.db` | 919,183,360 字节，2026-12-18 15:54:33，本批未连接、未写入、未迁移 |
| 隔离库 `F:\NCM\data_ncm2\Database\ncm2.db` | 184,320 字节，2026-12-19 13:15:32；`create_all` 落地新表，`schema_version=5`；两张新表 `book_files` / `book_archive_entries` 初始 0 行 |
| 隔离库表清单 | `books, book_files, book_archive_entries, metadata_op_records, schema_meta, task_events, task_logs, task_results, tasks` |
| 隔离业务目录 | 隔离 `Library/`、`Archive/`、`logs/`、`Temp/` 均为空目录；测试副本落在用例临时目录，未在隔离业务目录留业务数据 |
| 旧版 `app/novelcloud/`、`dev/` | 工作区残留改动时间戳为 12-16 ~ 12-18，早于本批（12-19）；本轮 `git add` 严格限定 `ncm2/` 路径，未纳入、未修改任何旧版文件；归档仓库禁区检查（Sources/Resources/samples/ipa-out/app/dev 等）为空 |
| 云端动作 | 未接入云盘账户；无上传 / 下载 / 同步 / 云端删除；无回收站 / 批量清理 |
| 文件副作用 | 源读取、副本写入、（既有）覆盖替换全部经 M5b 统一入口；归档服务未直连 `LocalFileGateway` / `ArchiveStorage` 适配器 |

## 六、关键流程截图

- `docs/stage2c_shots/01_任务中心_批量归档成功.png`：`archive-books` 任务 `succeeded`，阶段「本地归档」，进度 2/2，结果摘要「成功 2/2，重复 0」，错误信息 —。
- `docs/stage2c_shots/02_资料列表_隔离样例.png`：隔离库 6 条样例资料只读列表。

## 七、已知问题、未实现内容与后续依赖

1. **UI 归档入口未做**：本批只交付服务层、任务 handler 与只读查询；详情页归档按钮、归档记录浏览页、版本差异可视化留后续 UI 专题。当前台账无正文路径字段，归档源路径由任务参数 `source_paths` 显式提供。
2. **五级身份为本地最小子集**：未移植旧版 `book_contents` / `book_files` / `file_locations` 完整关系与远端对象身份；远端副本、云端位置归后续专题。
3. **并发口径**：同目标串行由入口目标锁、会话由隔离库 RLock 串行化、同类批量任务由 M6 互斥；跨进程 / 多写者并发版本锁定归后续专题。
4. **归档打包 / 分片 / 全局索引 / ZIP**：未实现；归档副本为按 `<book_id>/v<version>_<sha8>.txt` 平铺落盘。
5. **磁盘空间不足 / IO 失败**：落 `FAILED / mismatch` 并记录原因，不留半截副本；暂存副本清理策略（失败副本是否自动清除）留后续明确。
6. **正式库迁移**：未接管、未迁移；隔离库 schema 升级与正式库结构对齐须等 02 专题批准方案。
7. **`rating_reason` 未纳入子集映射**、批量标签整体替换、标签分类词库未移植等沿用批次 B 未决项，本批不补。
