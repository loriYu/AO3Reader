# NCM 1.0 数据库表结构与迁移说明

> 数据源：`source/novelcloud/db/models.py`（ORM 模型）、`source/novelcloud/db/session.py`（引擎、建表、补列、索引、FTS）。
> 本目录同时附 `models.py`、`session.py` 源码副本，便于独立复核；与 `source/` 内原件一致。
> 数据库为 SQLite，WAL 模式；本文件只描述结构与迁移逻辑，不含任何真实库数据。

## 1. 引擎与连接参数（session.py）

- 通过 SQLAlchemy 建立 engine；连接事件回调设置 PRAGMA：
  - `journal_mode=WAL`
  - `synchronous=NORMAL`
  - `foreign_keys=ON`
  - `busy_timeout=30000`
- 建表顺序：`Base.metadata.create_all(engine)` 先建新表；随后 `_migrate_columns()` 手工为已存在的老库补列、补索引。`create_all` 不会给老表加列，也不会补索引，这部分由迁移代码显式处理。
- 老库补列：读取 `PRAGMA table_info(...)`，缺列才 `ALTER TABLE ... ADD COLUMN`。
- 排序/检索索引：见第 4 节。
- 子串检索：使用 SQLite FTS5 trigram 分词器建 `book_search` 虚拟表，以 `books.rowid` 为键，触发器在 books 增删改时同步。

## 2. ORM 表清单（models.py）

| 模型类 | 表名 | 职责 | 主要字段（节选） |
|---|---|---|---|
| `SchemaMeta` | `schema_meta` | 结构版本等键值元数据 | `key`(PK), `value` |
| `VaultMeta` | `vault_meta` | 密码库模式与派生参数 | `id`(PK), `salt`, `verifier`, `iterations`(默认 260000), `mode`(encrypted/plain), `created_at` |
| `PasswordEntry` | `password_entries` | 密码库条目（网盘密码/口令等），密文入库 | `id`(PK), `cipher`(Fernet 密文), `note`, `source`, `success_count`, `try_count`, `sort_order`, `enabled`, `created_at`, `updated_at` |
| `Account` | `accounts` | 网盘账户（WebDAV / Cloudreve v4 / S3 等） | `id`(PK), `name`, `kind`, `role`(primary/backup), `base_url`, `root_path`, `username`, `cipher`(密码/令牌密文), `extra`(JSON), `enabled`, 时间戳 |
| `BaiduAccount` | `baidu_accounts` | 百度网盘 Cookie 账户（单条） | `id`(PK), `name`, `cipher`, `enabled`, 时间戳 |
| `Book` | `books` | 书籍主记录 | `book_id`(PK), `title`, `author`, `sort_title`, `sort_author`, `summary`, `tags`(JSON 标签), `series`, `completion`, `title_source`, `author_source`, `confirmed`, `needs_confirm`, `confirm_reason`, `tail_signal`, `note`, `deleted_at`(回收站), `trash_reason`, `needs_archive`, `archive_name`, `update_seq`, `update_source`, `rating`, `rating_reason`, `body_cleaned`, `body_cleaned_at`, `source_platform`, `author_pending`, `title_flagged`, 时间戳 |
| `ArchiveMark` | `book_archive_marks` | 本地 ZIP 归档索引镜像（已归档 book_id） | `book_id`(PK) |
| `BookDistinctPair` | `book_distinct_pairs` | 人工确认「是两本不同书」的书对，查重分组时去掉这条边 | `pair_id`(PK), `book_a`, `book_b`, `note`, `created_at` |
| `BookContent` | `book_contents` | 一本书的正文/番外分组 | `content_id`(PK), `book_id`(FK), `kind`(main/extra), `seq`, `title`, `note`, `created_at` |
| `BookFile` | `book_files` | 分组下的具体文件版本 | `file_id`(PK), `content_id`(FK), `format`, `size`, `sha256`, `chars`, `chars_no_space`, `chinese_chars`, `chapter_count`, `first_chapter`, `last_chapter`, `encoding`, `version_tag`, `quality_flags`, `volume_info`, `volume_index`, `update_seq`, `original_name`, `current_name`, `is_current`, `compare_note`, `parse_state`, `parse_note`, `head_sample`, `tail_sample`, `source_ref`, 时间戳 |
| `FileLocation` | `file_locations` | 文件在本地/云端/备份/待删的存储位置 | `location_id`(PK), `file_id`(FK), `kind`(local/cloud/backup/pending_delete/temp), `account_id`, `path`, `state`(pending/verified/failed/cleanup_ready), `remote_id`, `size`, `sha256`, `retain_until`, `verified_at`, `note`, `upload_state`, `upload_state_detail`(JSON), `created_at` |
| `Candidate` | `candidates` | 书名/作者/简介的多来源候选项，人工确认优先 | `id`(PK), `book_id`(FK), `field`, `value`, `source_kind`, `source_ref`, `confidence`, `confirmed`, `created_at` |
| `TaskRecord` | `tasks` | 后台任务队列与状态机 | `task_id`(PK), `type`, `status`, `priority`, `payload`(JSON), `progress`, `message`, `attempts`, `max_attempts`, `parent_id`, `error`, `cancel_requested`, `confirm_prompted`, `serial_prompted`, 起止时间戳 |
| `LogRecord` | `logs` | 运行/审计日志 | `id`(PK), `ts`, `level`, `module`, `task_id`, `action`, `message`, `detail` |
| `ChangeRecord` | `changes` | 云端外部变更记录（新增/改名/删除/替换） | `id`(PK), `ts`, `account_id`, `kind`, `path`, `old_path`, `detail`, `handled` |
| `PurgeQueue` | `purge_queue` | 残次待删队列（扫描落队列、删除批量消费） | `entry_id`(PK), `book_id`(unique), `reason`, `snapshot`(删除前台账快照 JSON), `status`, `message`, `remote_identity`(远端对象身份 JSON), `cloud_status`, `failure_detail`(JSON), `created_at` |

## 3. 非 ORM 虚拟表

- `book_search`：FTS5 trigram 全文/子串检索表，列对应书籍可检索文本；键为 `books.rowid`，由触发器 `book_search_ai / book_search_au / book_search_ad` 同步。早期试验结构按 `book_id` 存，迁移代码检测到旧结构会重建。

## 4. 关键索引（session.py 显式创建）

- `books(sort_title)`、`books(sort_author)`、`books(sort_title, sort_author, book_id)`、`books(sort_author, sort_title, book_id)`
- `file_locations(file_id, kind, state)`、`file_locations(kind, state, file_id)`、`file_locations(path, kind, state)`
- `book_files(is_current)`、`book_files(content_id, is_current)`、`book_files(content_id, chars, chapter_count, size)`
- 部分索引（活跃书、待确认书）：`books(sort_title, sort_author, book_id) WHERE deleted_at IS NULL AND needs_confirm=0`；`books(sort_author, sort_title, book_id) WHERE deleted_at IS NULL AND needs_confirm=0`；`books(updated_at) WHERE deleted_at IS NULL`；`books(needs_confirm, updated_at) WHERE needs_confirm=1`
- 旧索引 `ix_books_live_title / ix_books_live_author` 在迁移中被 DROP 后重建为上述部分索引。

## 5. 关系与级联

- `Book` 1—N `BookContent` 1—N `BookFile` 1—N `FileLocation`；内容/文件/位置删除走 `cascade="all, delete-orphan"`，外键 `ondelete="CASCADE"`。
- `PurgeQueue` 不设外键：书被清理后，队列 done 记录需保留做审计留痕，不能随 `books` 级联删除。
- `Candidate` 挂在 `books` 下，级联删除。

## 6. 备注

- 凭据字段（`Account.cipher`、`PasswordEntry.cipher`、`BaiduAccount.cipher`）只存 Fernet 密文；主密码不入库，盐值与迭代次数在 `VaultMeta`。
- 本目录不含真实 `.db / .db-wal / .db-shm`、不含真实账号、密码、Token 或密钥；任何运行期数据库都在本机数据目录，不在源码交付范围内。
