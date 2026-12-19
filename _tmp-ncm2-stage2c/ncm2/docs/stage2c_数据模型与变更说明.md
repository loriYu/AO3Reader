# 批次 C 数据模型与数据库变更说明

- 隔离库：`F:\NCM\data_ncm2\Database\ncm2.db`（内测隔离库，非正式库）
- schema 版本：`4 → 5`（`SCHEMA_VERSION`，`db/database.py`）
- 建表方式：沿用 `Base.metadata.create_all`，只补建缺失表，不删改既有表；`create_all` 内显式加载 `library.orm`，不依赖调用导入顺序。
- 正式库 `F:\NCM\data\Database\library.db` 本批未连接、未迁移、未写入。

## 一、新增表

### 1. `book_files`（资料文件身份与当前指纹）

| 列 | 类型 | 约束 / 口径 |
| --- | --- | --- |
| `file_id` | String(32) | 主键，UUID hex |
| `book_id` | String(32) | 索引，关联 `books.book_id` |
| `source_path` | Text | 隔离 Library 内源文件路径 |
| `sha256` | String(64) | 原始字节 SHA256，索引 |
| `size` | Integer | 字节数 |
| `original_name` | String(400) | 源原始文件名（展示用，不参与一致性判定） |
| `created_at` | DateTime | 留痕时间 |
| `updated_at` | DateTime | 指纹更新时间 |
| 唯一约束 | — | `(book_id, source_path)` |

说明：同一 `(book_id, source_path)` 重复归档时更新指纹（哈希 / 大小 / 更新时间），不新增文件身份行。

### 2. `book_archive_entries`（归档副本与版本留痕）

| 列 | 类型 | 约束 / 口径 |
| --- | --- | --- |
| `entry_id` | String(64) | 主键，UUID hex |
| `book_id` | String(32) | 索引，关联 `books.book_id` |
| `file_id` | String(32) | 可空，索引，关联 `book_files.file_id` |
| `version_id` | String(64) | 索引，形如 `<book_id>:v<version_no>` |
| `version_no` | Integer | 该资料版本号，从 1 起 |
| `archive_path` | Text | Archive 内副本路径 |
| `source_sha256` | String(64) | 归档前源内容哈希，索引 |
| `archive_sha256` | String(64) | 回读副本哈希（核验后填写） |
| `size` | Integer | 副本字节数 |
| `kind` | String(20) | `initial` / `changed` / `duplicate`，索引 |
| `status` | String(20) | `verified` / `pending` / `mismatch` / `missing` / `rejected`，索引 |
| `parent_entry_id` | String(64) | 可空，指向上一版本条目（版本链） |
| `task_id` | String(64) | 可空，索引，关联 M6 任务 |
| `note` | Text | 失败原因 / 核验备注 |
| `created_at` | DateTime | 留痕时间 |

## 二、取值口径

### 种类 `kind`

- `initial`：该资料无已核验基线版本，首个归档版本。
- `changed`：基线存在且源哈希与基线不同，产生新版本。
- `duplicate`：基线存在且源哈希与基线相同，内容未变化；复用既有已核验副本，不新建副本、不覆盖既有归档。

### 状态 `status`

- `verified`：副本回读哈希与记录一致。
- `pending`：待核验（预留；本批归档成功即回读校验，不置 pending）。
- `mismatch`：副本回读哈希与记录不一致。
- `missing`：归档副本路径不存在或路径复核被拒。
- `rejected`：台账无记录、路径越界、源为目录、内容不可读等身份 / 内容不可确认情形。

## 三、版本关联与判定规则

1. 基线：同 `book_id` 下最近一条 `status=verified` 条目（按 `created_at`、`entry_id` 倒序）。
2. 无基线 → `initial`，`version_no=1`，`parent_entry_id` 为空。
3. 基线哈希 == 源哈希 → `duplicate`，沿用基线 `version_no` 与副本路径。
4. 基线哈希 != 源哈希 → `changed`，`version_no=基线+1`，`parent_entry_id=基线 entry_id`。
5. 一致性只认原始字节 SHA256；不凭文件名、扩展名、mtime 或大小判定内容是否变化。

## 四、既有表与契约未改动

- `books`、`metadata_op_records`、`tasks` / `task_events` / `task_logs` / `task_results`、`schema_meta` 结构与批次 B 基线一致，本批未改列、未改状态机。
- M5b 许可要素、M6 九态状态机、调度器恢复口径未改；批次 C 仅复用既有操作类型（`READ_ONLY_QUERY` / `WRITE`）与任务登记 / 进度 / 结果接口。
- 旧版 `book_contents` / `book_files` / `file_locations` 完整五级关系与远端对象身份未在本批建模（见设计说明 §九）。

## 五、隔离库升级记录

- 升级前：隔离主库仅 `schema_meta`（历史内测残留），批次 C 新表未建。
- 升级后（`create_all` 落地）：表清单 `books, book_files, book_archive_entries, metadata_op_records, schema_meta, task_events, task_logs, task_results, tasks`；三张业务新表初始 0 行；`schema_meta.schema_version=5`。
- 正式库未连接、未写入。
