# D7 批次 F · F5 备份 / 恢复 / 发布回滚 —— 只读盘点与实现映射

> 基线：`06e78ba65fa69a68ec19529adb8519b373055982`。
> 性质：F5 开工前只读盘点 + 实现映射；先形成边界，再实施代码。本轮不连接真实云端、不碰正式资料、不启动正式部署。
> 口径：F1–F4 隔离补测范围已通过不等于 F 批次通过；UV-5 只有在备份损坏、恢复失败、恢复验证等演练都有真实隔离证据后才申请复核销账，本轮不自行销账。

## 一、只读盘点事实（源码读取，非推测）

### 1.1 现有备份占位（`src/ncm2/core/backup_storage.py`）

- `BackupStorage`：仅 `Protocol`（`backup(ref, payload) -> dict` / `restore(record) -> bytes`），无业务编排。
- `BackupStoragePlaceholder`：`backup()` / `restore()` 抛 `NotImplementedError`。
- 全仓检索：除该文件外无其他调用方；既有 `tests/test_archive.py` 断言占位满足 Protocol 且抛 `NotImplementedError`（本轮保留不动，真实实现另立类，不删占位、不破坏既有断言）。

### 1.2 数据库使用方式（`src/ncm2/db/database.py`）

- SQLite，`journal_mode=WAL`、`synchronous=FULL`、`foreign_keys=ON`、`busy_timeout=30000`；`NullPool` + 进程内 `RLock` 会话串行化。
- `SCHEMA_VERSION = "13"`；`schema_meta` 表存 `schema_version`；`create_all()` 建表并校正版本号。
- **WAL 一致性约束**：运行时不能直接复制主 `.db` 文件忽略 `-wal/-shm`；一致性快照须走 SQLite backup API（`sqlite3.Connection.backup`）合并 WAL 内容，备份后 `wal_checkpoint(TRUNCATE)` 再关闭。已在隔离环境验证 backup API 可用。

### 1.3 本地资料 / 归档 / 配置 / 凭据边界（`src/ncm2/config.py`、`context.py`）

- `Ncm2Paths`：`root / Library / Archive / Temp / Database / logs`；`NCM2_DATA_DIR` 可覆盖；旧版 `F:\NCM\data` 为只读常量，2.0 不作读写目标。
- 凭据 Vault 条目（`credential_entries` / `vault_meta` / `credential_migration_runs`）落在同一 SQLite 库内，随库快照一并保护；不向备份包外单独导出凭据文件。
- `Archive` 为归档暂存目录；`Temp` 为隔离临时目录；二者不纳入正式备份对象范围。

### 1.4 已有可复用件

| 复用件 | 位置 | 复用方式 |
|---|---|---|
| PathGuard | `core/path_guard.py` | 根边界、穿越 / 重解析点 / 符号链接逃逸检测、`resolve()` / `snapshot()` |
| HashService | `core/hash_service.py` | 文件 / 字节流式 SHA-256 |
| AuditService | `security/audit_service.py` | `begin_intent / mark_started / record_event / complete_intent / list_events`；三档持久化；事件类型沿用既有 11 种，不新增必需事件类型 |
| Database | `db/database.py` | 会话、版本元数据、引擎取底层 DBAPI 连接做一致性快照 |
| 版本标识 | `src/ncm2/__init__.py` `__version__="2.0.0a0"`；`database.py` `SCHEMA_VERSION` | 备份清单记录应用版本与数据结构版本 |

### 1.5 发布产物 / 版本标识 / 已有回滚机制现状

- 本应用是纯桌面 Python 库管理工具：**无安装包 / 分发包 / 程序产物目录**；程序文件版本由 Git 管理，应用内不存在“切换程序文件”的发布单元。
- 既有 `vault_migration.rollback()` 仅限凭据迁移条目回退，不是软件库 / 数据版本回滚，不计入 F5 发布回滚能力（沿用占位登记口径）。
- 结论：当前架构下**可安全回滚的单元 = 数据快照（DB 一致性快照 + Library 资料文件 + 配置 / 版本标识）**；程序版本与数据版本必须分别记录。程序文件版本回滚不在 F5 安全回滚范围内，记为架构边界阻断，不用伪成功测试代替。

## 二、缺失能力（本轮拟补）

1. 本地备份编排：对象范围清单、SQLite 一致性快照、清单（备份标识 / 创建时间 / 应用版本 / 结构版本 / 相对路径 / 大小 / SHA-256）、临时位置校验后原子提交、中断不留有效标记、不覆盖已有有效备份、禁路径逃逸。
2. 恢复编排：清单 / 路径 / 大小 / SHA-256 校验；拒绝损坏 / 缺文件 / 危险路径 / 穿越 / 符号链接 / 版本不兼容；先暂存验证再受控切换；失败不破坏当前有效数据；恢复后可重新开库并核对关键表 / 资料 / 身份关系；切换前留保护副本。
3. 发布回滚演练：版本化快照单元登记、文件清单与校验值、发布失败回滚上一有效版本、回滚成功 / 失败状态与审计；目标损坏 / 缺失 fail-closed；程序版本与数据版本分别处理。

## 三、拟新增文件（不改既有目录结构）

| 文件 | 职责 |
|---|---|
| `src/ncm2/core/snapshot_backup.py` | 备份清单模型、一致性快照、清单生成与校验、暂存→校验→原子提交、恢复暂存验证→保护副本→受控切换→回退、审计留痕；发布快照单元登记与回滚编排 |
| `tests/test_d7_f5_backup_restore_rollback.py` | 12 类隔离用例，断言 DB 与文件系统最终状态 |
| `docs/stage2d-impl_D7-F5_备份恢复回滚_实现映射.md` | 本映射 |
| 后续 | Linux 定向 / 分组日志、Windows 未运行记录、台账新章（提交链回填） |

> 保留 `core/backup_storage.py` 的 Protocol 与 Placeholder 不动；真实本地实现另立类，避免破坏 `test_archive.py` 既有占位断言。

## 四、数据范围与恢复边界

**备份对象（纳入清单）**

- SQLite 库一致性快照（含业务表、授权 / 审计记录、凭据 Vault 条目、任务与身份关系）。
- `Library` 下纳入登记的资料文件（相对路径 + 大小 + SHA-256）。
- 版本 / 结构标识：应用 `__version__`、`schema_version`、清单生成时间、备份标签。

**不纳入**：`Temp` / `Archive` 暂存、`logs`、备份目录自身；不复制 WAL 副文件进备份包（快照经 checkpoint 落在主库文件）。

**恢复边界**

- 只恢复到同应用 / 同结构版本；结构版本不兼容拒绝盲目恢复。
- 先展开到隔离暂存目录，全部校验通过才允许受控切换；校验失败保留当前有效数据，不做静默覆盖。
- 切换前为当前有效数据建保护副本并校验可读；切换后重新开库核对关键表、资料文件与身份关系；切换失败从保护副本回退。
- 备份 / 恢复 / 回滚全部在隔离目录完成；不对正式数据库、正式资料目录执行备份、恢复、覆盖、删除或切换。

## 五、安全边界（沿用任务书五）

- 仅隔离库、隔离目录、虚构资料、临时发布目录；不连小蓝云盘 / 缤纷云 / 小蓝 S4；不用真实云端凭据；不做正式部署与真实版本回滚。
- 不绕过 D5/D6 授权、审计与生产可信上下文要求；挂账① / UV-10 继续 fail-closed，不为让 F5 通过而伪造生产上下文。
- UV-5 本轮补真实隔离演练证据后再申请复核销账；UV-7、Windows 未运行项、C1–C4、D5 历史挂账继续保留。
- 不改已验收的 E1/E2/E3/E4/D5/D6 机制；如发现直接且可证明的必要依赖，先说明影响再动。
