# NCM 2.0 · D7-3 旧数据接管与云端链路复核（隔离，stage2d）

> 子阶段：D7-3。前置：D7-1 矩阵第一节（台账表对照）、第四节（云端链路）。
> 口径：仅以当前源码与隔离测试为证据；隔离临时库 / 隔离目录；未连真实云盘、未写正式库、未碰缤纷云。
> 本轮性质：旧版数据结构对照复核、隔离伪旧库读取 / 版本一致性核查、云端动作映射与保守拒绝隔离复核；不实现云端适配 / 上传 / 对账 / 删除，不读取正式库。

## 一、旧版 16 表 → 现行 9 表对照（源码事实）

### 1.1 现行 ORM 表（`library/orm.py` + `tasks/models.py`）

`books`、`metadata_op_records`、`book_files`、`book_archive_entries`、`auth_grants`、`auth_grant_objects`、`security_audit_events`、`audit_intents`、`confirm_credentials`；任务域 `tasks`、`task_events`、`task_logs`、`task_results`；版本元数据 `schema_meta`（`db/base.py`）。

### 1.2 对照表

| 旧版表（映射表 F） | 现行落点 | 状态 |
| --- | --- | --- |
| `schema_meta` | `db/base.py::SchemaMeta` + `SCHEMA_VERSION="8"` | 【源码确认】基础已备；无正式列迁移框架。 |
| `books` | `orm.py::BookRow`（只读子集） | 【源码确认】部分实现：字段见 D7-1 §1.1；无 FTS。 |
| `book_files` | `orm.py::BookFileRow` | 【源码确认】部分实现：身份 + SHA256/大小。 |
| `tasks` | `tasks/models.py::TaskRecord`（九态） | 【源码确认】部分实现：无类别 / 模式字段（见 D7-4）。 |
| `logs` | `task_logs` + `security_audit_events` 分承 | 【源码确认】部分实现：独立审计事件表已建，敏感脱敏在 D6-A。 |
| `book_contents` | 无 | 【源码确认】未实现。 |
| `file_locations` | 无 | 【源码确认】未实现。 |
| `book_archive_marks` | 由 `book_archive_entries` 部分承接 | 【源码确认】部分实现：无独立镜像表 / 整表刷新。 |
| `book_distinct_pairs` | 无 | 【源码确认】未实现。 |
| `candidates` | 无 | 【源码确认】未实现。 |
| `accounts` | 无 | 【源码确认】未实现（高风险未准入）。 |
| `baidu_accounts` | 无 | 【源码确认】未实现（高风险未准入）。 |
| `password_entries` | 无 | 【源码确认】未实现（高风险未准入）。 |
| `vault_meta` | 无 | 【源码确认】未实现（高风险未准入）。 |
| `changes` | 无 | 【源码确认】未实现；采集是否启用【待核实】。 |
| `purge_queue` | 无 | 【源码确认】未实现（高风险未准入）。 |

### 1.3 隔离伪旧库迁移核查（`test_schema_migration.py`）

- 构造方式：现行 ORM 全量建表 → DROP 批次 D 表 → 版本号回写 6，再 `create_all` 升级。**属伪旧库，非真实历史 Schema 导出快照**。
- 已验证（隔离）：新表 / 关键索引创建；注入样例旧表数据升级后保留；版本号推进到当前 `SCHEMA_VERSION`；重复 `create_all` 幂等；空库初始化与升级库表集合一致；测试库位于 `tmp_path` 隔离路径；WAL + synchronous=FULL。
- **不能证明**：真实历史 Schema 的全部列 / 约束 / 索引与现行逐列一致；无旧版 `_migrate_columns()` 列补齐逻辑；无旧库 FTS 迁移；真实库读取 / 迁移方案归 02 专题单独批准。

### 1.4 发现的口径项（非阻断）

- **D-1**：`test_schema_migration.py` docstring / 用例标题仍写 "6→7"，而 `SCHEMA_VERSION="8"`；断言实际比对 `SCHEMA_VERSION` 当前值，行为正确，仅注释标题滞后。记为文档口径候选项，本轮不改测试。
- **D-2**：现行 ORM 按现行列建表；旧库若缺现行列，ORM 读取兼容性未在真实旧库上验证（vm 不可达 1.0 库）。【未验证】

## 二、云端链路（隔离映射与保守拒绝复核）

### 2.1 动作映射（`security/action_mapping.py` L25–37）

| Action | 分发层 OperationKind | 现状 |
| --- | --- | --- |
| `READ_LOCAL` | `READ_ONLY_QUERY` | 本地网关只读，已落地。 |
| `METADATA_WRITE` | `METADATA_WRITE` | 元数据适配器，已落地。 |
| `LOCAL_WRITE` | `WRITE` | 本地网关创建 / 写入，已落地。 |
| `LOCAL_DESTRUCTIVE` | `DESTRUCTIVE` | 本地网关删 / 覆盖替换 / 归档替换，已落地（票据校验）。 |
| `CLOUD_READ` | `READ_ONLY_QUERY` | 【源码确认】映射在，但分发到本地网关 `read_bytes`（`entry_point.py` L1085–1087）；**无真实云端只读通道**，不落地远端查询。 |
| `CLOUD_UPLOAD` | `None` | 【源码确认】未开放，准入层拒绝。 |
| `CLOUD_SYNC` | `None` | 【源码确认】未开放，准入层拒绝。 |
| `CLOUD_MOVE` | `None` | 【源码确认】未开放，准入层拒绝。 |
| `CLOUD_DELETE` | `None` | 【源码确认】未开放，准入层拒绝。 |
| `CLOUD_DOWNLOAD` | `REMOTE_DOWNLOAD` | 【源码确认】分发层未开放拒绝（`entry_point.py` L1134–1136）；无真实远端客户端。 |
| `DOWNLOAD_BAIDU` | `REMOTE_DOWNLOAD` | 【源码确认】同上；独立通道，不并入临时授权。 |

### 2.2 适配器装配事实

- 无远端客户端类（无 upload / download / reconcile 云端实现）；`ProtectedAdapter` 为 Protocol 接口。
- `core/backup_storage.py` 为占位 Protocol，`backup`/`restore` 抛 `NotImplementedError`。
- 远端写 / 删 / 同步 / 移动在映射层即 `None`，分发前拒绝；未开放动作不产生本地副作用（`test_unopened_cloud_action_denied` 断言目标文件未创建）。

### 2.3 隔离测试覆盖（本轮定向回归）

`test_schema_migration.py`（7）、`test_d4_grant_entry.py`、`test_policy_gate.py` 合并 **74 passed**，0 failed。覆盖：

- 11 类 Action 全部在单一映射表；未知 / 非 Action → `None`；
- 本地 / 云端只读虽同映射 `READ_ONLY_QUERY`，类别不同、原始 Action 保留；
- 两条下载通道同映射 `REMOTE_DOWNLOAD`，原始 Action 分别保留；
- 四类未开放云端动作映射 `None`；入口拒绝且不落本地文件；
- 策略矩阵：OFFICE 默认拒绝云端写 / 删；例外白名单仅 `CLOUD_UPLOAD`，其余归类 / 删除 / 同步 / 下载不开放。

## 三、未落地与未验证项（移交后续专题，本轮不补齐）

- 云端适配器与统一远端对象抽象、后端能力声明、核验状态模型（历史 / 当前 verified、缺哈希 / 零大小保守）、补缺与备份盘跟随规则、只读 / 写入探针分离：归 E1/E2，高风险未准入。
- 删除工作流（回收站 / 待删区 / 队列 / 云端删除）：归 E3，高风险未准入。
- 凭据 Vault / 账户 / 百度条目 / plain→encrypted 迁移：归 E4，高风险未准入。
- 真实云端连通、上传 - 回读 - 核验 - 补缺沙箱用例：无，待适配器开放后补；当前 mock / 隔离用例不写成真实云端验收。
- 真实历史 Schema 一致性、正式库读取：vm 不可达，【未验证】。

## 四、D7-3 结论

- 旧数据接管：现行 9 表仅覆盖 2.0 自有批次；1.0 旧版 11 表未建模；伪旧库迁移只证明新表创建 / 样例保留 / 版本推进 / 幂等，**不能证明真实历史结构兼容**；正式库迁移属后续批准项。
- 云端链路：隔离映射与保守拒绝闭环成立（未开放动作准入 / 分发双层拒绝、不产生本地副作用）；**无真实远端通道**，云端业务能力整体未实现，归 E1–E3 单独准入。
