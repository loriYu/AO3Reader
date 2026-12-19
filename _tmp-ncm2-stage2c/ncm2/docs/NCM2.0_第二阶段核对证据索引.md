# NCM 2.0 第二阶段核对证据索引

> 用途：为本轮《专题覆盖矩阵》《新旧功能映射表》《业务实施顺序》《首批业务开发任务书》提供可回溯的源码 / 测试 / 设计稿 / 旧版位置索引。
> 核对时间：2026-12-19；基线分支 `feat/ncm2-base`；新版包 `ncm2`（版本 `2.0.0a0`）；旧版基线 v0.4.207。
> 证据口径：每项判断须能回指到下文具体文件 / 行 / 测试用例；回指不到的事实在矩阵中标【待核实】，不补全。

## 1. 运行与隔离基线（已核实）

| 项 | 值 / 路径 | 证据 |
|---|---|---|
| 新版工程根 | `F:\NCM\ncm2\` | 目录实读 |
| Git 仓库根 / 分支 | `F:\NCM` / `feat/ncm2-base`；main 为旧版 v0.4.207 | `git branch --show-current` |
| 测试解释器 | `F:\NCM\rt\venv\Scripts\python.exe`（Python 3.13.18，pytest 9.2.0，SQLAlchemy 2.1.9） | M6 交付说明 / 既有日志 |
| 测试命令 | 工作目录 `F:\NCM\ncm2`；`python -m pytest tests/ -v` | `tests/conftest.py` |
| 隔离数据库 | `F:\NCM\data_ncm2\Database\ncm2.db`；隔离数据根 `F:\NCM\data_ncm2`（`NCM2_DATA_DIR` 可覆盖） | `src/ncm2/config.py` |
| 正式库（严禁写入） | `F:\NCM\data\Database\library.db`（只读核对，本轮未写） | 审计报告 1.1 / 3.2 |
| 旧版源码 | `F:\NCM\app\novelcloud`；旧版测试 `F:\NCM\app\tests` | 目录实读 |
| 最新全量测试 | **155 passed / 1 skipped**（2.84s；1 skipped 为符号链接权限自动跳过，与任务无关） | `docs/M6_5_pytest_result.txt` 末尾 |
| 本地提交链 | `16b2dd6`(M5b r12) → `1a3d26b` → `5008560`(M6-1) → `8134f4e`(M6-2) → `8ef0089`(M6-3) → `ccc9392`(M6-4) → `4829ac5`(M6-5) → `dbcba68` | 本地 git 历史 |

> 隔离红线（继续有效）：正式库 / 正式数据只读；隔离库 + 隔离资料目录测试；旧版 `app/`、`dev/` 既有改动不纳入 ncm2 提交；文件副作用经 M5b 统一执行入口；耗时任务经 M6 任务中心；不为测试关闭安全校验。

## 2. 新版已实现源码清单（M0–M6，逐项实读）

### 2.1 装配容器与配置

| 文件 | 职责 | 公开接口 / 挂载点 |
|---|---|---|
| `src/ncm2/context.py` | AppContext 依赖装配容器；槽位 `db_session` / `entry` / `task_center`；逆序关闭 | `attach_database()`、`attach_protected_entry()`、`attach()`、`get()`、`slots()`、`iter_services()`、`close()` |
| `src/ncm2/config.py` | 隔离路径解析与目录创建 | `Ncm2Paths`、`load_paths()` |

> 注意：当前 `attach_protected_entry()` 内安全上下文为隔离环境内存最小实现（`mode="local"`, `authorization="rw"`）；生产模式 / 授权实时联动由 04 专题上下文提供者接入（`sec_context.py` 模块说明已标注边界）。

### 2.2 数据层（M1）

| 文件 | 职责 | 公开接口 |
|---|---|---|
| `src/ncm2/db/base.py` | ORM `Base`、`SchemaMeta` 版本元数据表 | — |
| `src/ncm2/db/database.py` | 隔离 SQLite 引擎 / 会话工厂 / RLock；WAL、synchronous NORMAL、foreign_keys ON、busy_timeout 30000；`SCHEMA_VERSION="3"` | `Database(db_path)`、`session()` 上下文、`create_all()`、`close()`、`metadata` |

> 数据层现状：**仅任务中心四张表已注册建表**；无 `books / book_contents / book_files / file_locations / candidates / book_archive_marks / book_distinct_pairs / accounts / password_entries / vault_meta / changes / purge_queue` 业务台账 ORM；无 FTS 搜索表；无版本迁移框架（仅 schema 版本号记录）。

### 2.3 本地文件适配层（M2 / M3 / M4）

| 文件 | 职责 | 公开接口 |
|---|---|---|
| `src/ncm2/core/path_guard.py` | 路径规范化、根目录边界、路径穿越、符号链接 / 重解析点逃逸检查 | `PathGuard(roots)`、`resolve()`、`check()`、`snapshot()`、`roots()`；`PathGuardError`、`PathSnapshot` |
| `src/ncm2/core/hash_service.py` | 原始字节 SHA256 分块哈希 | `HashService()`、`hash_file()`、`hash_bytes()`；`HashError` |
| `src/ncm2/core/local_gateway.py` | 受控本地文件读写入口；删除 / 覆盖替换需装配凭证 + 执行票据 | `LocalFileGateway`；`read_bytes/read_text/hash_file/write_bytes/write_text/copy/rename/delete(path, ticket)/overwrite_replace(target, staged, ticket)`；`GatewayError` |
| `src/ncm2/core/archive_storage.py` | 归档暂存 / 回读 / 校验 / 安全替换（先暂存、回读校验、原子替换） | `ArchiveStorage(...)`；`stage_bytes/read_back/verify/safe_replace`；`ArchiveError` |
| `src/ncm2/core/backup_storage.py` | 软件数据备份入口协议；**当前仅 Protocol + Placeholder，未实现真实备份** | `BackupStorage` Protocol；`BackupStoragePlaceholder` |

### 2.4 安全层（M5a / M5b）

| 文件 | 职责 | 公开接口 |
|---|---|---|
| `src/ncm2/security/entry_point.py` | 唯一可信受保护副作用执行入口；内部装配持有适配器；许可签发 → 上下文快照 → 要素校验 → TOCTOU 预检查 → 目标串行锁 → 原子消费 → 签票据 → 分发 | `ProtectedOperationEntry(...)`；`issue_permit()`、`execute()` |
| `src/ncm2/security/issuer.py` | 许可签发 / 验真 / 撤销 / HMAC 比较 | `PermitIssuer(context)`；`issue()`、`verify()`、`revoke()`、`is_revoked()`、`issuer_id`；`hmac_compare()` |
| `src/ncm2/security/permit.py` | 不可变许可；操作类型 / 状态枚举；HMAC 完整性；单次消费；要素复核 | `OperationKind`（READ_ONLY_QUERY / REMOTE_DOWNLOAD / WRITE / DESTRUCTIVE）、`PermitStatus`、`Permit`（`check/consume/mark_revoked/status/uses_remaining/is_trusted/integrity_payload`） |
| `src/ncm2/security/sec_context.py` | 独立当前安全上下文（模式 / 授权等级）；provider 回调；不可用 / 异常保守拒绝；covers 等级覆盖 | `SecurityContext(mode, authorization, available=, provider=)`；`current()`、`covers()`、`set_available()`、`set_current()` |
| `src/ncm2/security/result.py` | 执行结果与结局分类 | `Outcome`（SUCCESS / DENIED / FAILED / UNCERTAIN）、`ExecutionResult`（`success/denied/failed/uncertain/ok`） |
| `src/ncm2/security/ticket.py` | 装配凭证（锚点配对）与单次执行票据（签名 / 消费） | `AssemblyCredential`、`ExecutionTicket`（`verify/used/consume/payload`）、`new_entry_secret()` |
| `src/ncm2/security/entry.py` | 受保护适配器 / 入口协议契约 | `ProtectedAdapter`、`ProtectedEntry` |
| `src/ncm2/security/errors.py` | 安全错误族（许可 / 撤销 / 对象 / 操作 / 目标 / 模式 / 授权 / 哈希 / 消费 / 并发复用 / 次数用尽 / 未装配 / 篡改 / 冻结 / 上下文不可用 / 票据无效） | 18 个异常类 |

> 安全边界（沿用 M5b 验收口径）：防业务层经正常公开接口及可直接调用的常规内部构造路径绕过入口；不抵御任意代码执行 / 模块内省 / 直接改写实例属性；HMAC 秘密与锚点为进程内凭证，非跨进程加密签名。

### 2.5 任务中心（M6）

| 文件 | 职责 | 公开接口 |
|---|---|---|
| `src/ncm2/tasks/status.py` | 九态状态机与合法转换表、终态判定 | `TaskStatus`（PENDING / QUEUED / RUNNING / SUCCEEDED / FAILED / CANCEL_REQUESTED / CANCELLED / RECOVERING / INTERRUPTED）；转换校验、终态判定 |
| `src/ncm2/tasks/models.py` | 四张表 ORM：`tasks` / `task_events` / `task_logs` / `task_results` | `TaskRecord`、`TaskEvent`、`TaskLog`、`TaskResult` |
| `src/ncm2/tasks/repository.py` | 任务持久化仓储：创建 / 读取 / 列表 / 指纹查重 / 状态转换 / 结果登记 / 进度更新 / 失败记录 / 日志事件追加 | 见模块方法集 |
| `src/ncm2/tasks/scheduler.py` | 调度器：注册 handler、提交、启动 / 停止、并发上限、同类互斥、指纹重复防护、取消请求、异常捕获、结果登记 | `TaskScheduler(...)`；`register(task_type, handler)`、`submit(...)`、`start()`、`stop()`、`request_cancel(task_id)`、`active()`、`running_types()`、`session()` |
| `src/ncm2/tasks/recovery.py` | 重启恢复：在途任务 reconcile、待复核清单、复核后重入队；不确定结果不盲目重放 | `TaskRecovery`；`reconcile_on_start()`、`list_needing_review()`、`requeue_for_review()` |
| `src/ncm2/tasks/errors.py` | 任务错误族 | `TaskError / TaskNotFoundError / InvalidTransitionError / TerminalTaskError` |

> 任务模型现状（与 r4d 09·B.2 字段差距）：主表已有 task_id / task_type / name / description / priority / source / status / fingerprint / params_json / context_json / stage / progress_done / progress_total / message / error_code / error_message / result_summary / recovery_state / created_at / started_at / finished_at；**尚无**：任务类别分组（本地 / 云端 / 临时授权）、所属模式字段、独立的"安全拦截事件"表与事件字段（r4d 09·B.2.1）。

## 3. 新版测试清单（14 个测试文件）

| 测试文件 | 覆盖域 | 对应基础层 |
|---|---|---|
| `tests/conftest.py` | 隔离临时目录 / 隔离库 / 路径夹具 | 全局 |
| `test_database.py` | 隔离库建表、会话事务、schema 版本、关闭 | M1 |
| `test_path_guard.py` | 边界 / 穿越 / 符号链接 / 重解析点守卫 | M2 |
| `test_hash_service.py` | 分块哈希、字节与文件一致 | M3 |
| `test_gateway.py` | 本地读写 / 复制 / 改名 / 删除票据校验 / 覆盖替换 | M4 |
| `test_archive.py` | 归档暂存 / 回读校验 / 安全替换 | M4 |
| `test_entry_contract.py` | 适配器 / 入口协议契约 | M5a |
| `test_permit.py` | 许可签发 / 验真 / 篡改 / 撤销 / 消费 / 并发复用 / 要素复核 | M5b |
| `test_entry_point.py` | 入口装配、拒绝未绑定适配器、预检查、分发 | M5b |
| `test_task_entry_integration.py` | 任务经入口执行受保护操作 / 许可缺失拒绝 | M6-5 |
| `test_tasks.py` | 任务登记、状态机合法 / 非法转换、持久化、恢复 | M6-1 |
| `test_scheduler.py` | 排队 / 启动 / 并发上限 / 同类互斥 / 指纹防护 / 取消 / 异常捕获 | M6-2 |
| `test_progress.py` | 进度 / 阶段 / 日志 / 结果摘要登记 | M6-3 |
| `test_recovery.py` | 重启识别在途、中断处理、待复核、不确定不盲目重试 | M6-4 |

## 4. 设计稿依据路径（"原设计要求"回指）

> 说明：02–10 专题**详细设计稿尚未编制**；00·0.1.1 明确"02–10 专题方案在本批只给架构落点与边界，不展开详细设计"。因此"原设计目标"以第三阶段 00/01 架构落点 + 第一阶段 r4d 冻结稿（修订版 00–13）为准。

| 类别 | 路径 |
|---|---|
| 总体架构 / 专题落点 / 边界 | `F:\NCM\docs\NCM2_方案\第三阶段\00_总体架构与技术决策.md` |
| 模块职责 / 依赖方向 / 旧模块处置 / 接缝 | `F:\NCM\docs\NCM2_方案\第三阶段\01_模块职责与依赖关系.md` |
| 基础层开发计划 | `F:\NCM\docs\NCM2_方案\第三阶段\NCM2.0_基础层开发计划.md` |
| 技术决策 / 待确认事项 | `第三阶段\技术决策记录_V1.md`、`第三阶段\待项目负责人确认事项.md` |
| 导航结构 | `修订版\02_完整导航结构.md` |
| 原版功能迁移矩阵（页面 / 对话框 / 动作 / 入口 / 后台） | `修订版\03_原版功能迁移矩阵.md` |
| 模式职责矩阵 | `修订版\04_办公与居家模式职责矩阵.md` |
| 临时云端授权 | `修订版\05_临时云端授权机制设计.md` |
| 首页 / 总览 | `修订版\06_数据总览与首页设计.md` |
| 核心页面布局 | `修订版\07_核心页面布局方案.md` |
| 风险三维 / 操作影响范围 | `修订版\08_操作影响范围与风险规范.md` |
| 删除归档边界 / 任务中心字段与恢复约束 | `修订版\09_删除归档与任务中心设计.md` |
| 对话框重构 | `修订版\10_对话框与交互重构方案.md` |
| 视觉与隐私脱敏 | `修订版\11_视觉与隐私显示规范.md` |
| 功能去重清单 | `修订版\12_功能去重与简化清单.md` |
| 待确认与风险清单 | `修订版\13_待确认事项与风险清单.md` |
| 现状审计（源码 / DB 事实） | `第二阶段\NCM2.0_第二阶段源码与数据库现状审计报告.md` |
| 专项补审链路 1–6 | `第二阶段\NCM2.0_第二阶段专项补充审计报告.md` |

## 5. 旧版源码位置索引（v0.4.207，"旧版实际能力"回指）

### 5.1 顶层 / core / db / ui

| 域 | 文件 | 职责（审计报告 2.1–2.5） |
|---|---|---|
| 启动 | `main.py` | 单实例锁、QLocalServer 唤醒、先主窗后 `start_services()`、shutdown |
| 装配 | `novelcloud/app.py` `AppContext` | 集中装配配置 / 库 / 密码库 / 安全 / 规则 / 书库 / 各服务与 6 条流水线；handler 映射 `app.py:89–100` |
| core | `core/crypto.py:42–316` | 密码库 Vault：PBKDF2-HMAC-SHA256 → Fernet；`encrypted`/`plain` 双模式；`register_secret` 日志脱敏 |
| core | `core/logs.py` | 文件日志、`audit(...)`、过期日志清理 |
| core | `core/safety.py:39–264` | 路径守卫、`unique_path` 不覆盖、待删清单 + 哈希登记、复制回读校验、`can_clean_local` |
| core | `core/tasks.py:66–686` | 任务中心线程池、状态机、提交 / 取消 / 重试 / 恢复中断 / 等待确认 / 历史清理；`recover_interrupted` `tasks.py:113–122` |
| core | `core/util.py` | `sha256_file`、`pinyin_key`、`force_unlink`、`human_size` |
| core | `core/autostart.py` | 开机自启登记 |
| db | `db/models.py` | 16 张 ORM 表（见 5.3） |
| db | `db/session.py` | `check_same_thread=False`、`timeout=30`、RLock、`session()` 上下文、`create_all()` + `_migrate_columns()`；`SCHEMA_VERSION="1"`，无正式迁移框架 |
| ui | `ui/pages.py` | 40 个页面类；P01–P14 行号见迁移矩阵 5.2 |
| ui | `ui/dialogs.py` | 16 个对话框类；D1–D18 行号见迁移矩阵 |
| ui | `ui/library_widgets.py` | 10 个复用组件；列显隐 / 拖拽 / 抽屉 `library_widgets.py:444-463 / 694` |
| ui | `ui/main_window.py` | 主窗口装配；状态栏按钮 `main_window.py:173-181`；启动 tick 检查 `main_window.py:223-229` |
| ui | `ui/prompts.py` / `screenfit.py` / `theme.py` | 公共提示 / 屏幕适配 / 主题字体 |

### 5.2 页面 / 对话框 / 动作 / 后台 位置（回指 r4d 03 迁移矩阵）

| ID | 旧版位置 |
|---|---|
| P01 全部资料 LibraryPage | `pages.py:389` |
| P02 导入队列 ImportPage | `pages.py:2960` |
| P03 任务进度 TasksPage | `pages.py:3298` |
| P04 待整理 ConfirmPage | `pages.py:5224` |
| P05 归档备份 ArchivePage | `pages.py:6703` |
| P06 最近删除 TrashPage | `pages.py:6396` |
| P07 待删除 PendingDeletePage | `pages.py:6972` |
| P08 待删队列 PurgeQueuePage | `pages.py:10035` |
| P09 云盘账户 AccountsPage | `pages.py:9202` |
| P10 云端对账 CloudReconcilePage | `pages.py:9742` |
| P11 密码库 PasswordPage | `pages.py:7113` |
| P12 规则与词库 RulesPage | `pages.py:7358` |
| P13 运行日志 LogsPage | `pages.py:7675` |
| P14 设置 SettingsPage | `pages.py:7747` |
| D1 VaultDialog | `dialogs.py:52` |
| D2 DeviceRelocateDialog | `dialogs.py:177` |
| D3 BookDetailDialog | `dialogs.py:315` |
| D4 ConfirmBookDialog | `dialogs.py:381` |
| D5 ArchivePasswordDialog | `dialogs.py:948` |
| D6 PasswordEntryDialog | `dialogs.py:970` |
| D7 DeleteBookDialog | `dialogs.py:998` |
| D8 NameRuleDialog | `dialogs.py:1108` |
| D9 ReidentifyDialog | `dialogs.py:1276` |
| D10 RegexCleanDialog | `dialogs.py:1452` |
| D11 SameBookDialog | `dialogs.py:1691` |
| D12 ImportConfirmDialog | `dialogs.py:1869` |
| D13 EditBookDialog | `dialogs.py:2127` |
| D14 SplitBookDialog | `dialogs.py:2293` |
| D15 SerialUpdateDialog | `dialogs.py:2552` |
| D16 CompletionScanDialog | `dialogs.py:2715` |
| D17 AccountDialog | `pages.py:8263` |
| D18 BaiduAccountDialog | `pages.py:2800` |
| 删除动作触发 | `pages.py:6554 _cloud_purger`、`6580 _purge`、`6636 _purge_all` |
| 候选合并 / 打星右键 | `pages.py:1524`；待整理菜单 `pages.py:6153-6174 / 5294-5298` |

### 5.3 旧版 16 张 ORM 表（`db/models.py`）

| 表 | 类 | 备注 |
|---|---|---|
| `schema_meta` | `SchemaMeta` | 版本元数据 |
| `vault_meta` | `VaultMeta` | 密码库模式 / 迭代次数 / 盐；正式库 `mode=plain` |
| `password_entries` | `PasswordEntry` | 压缩包密码条目（114 条，`plain:` 前缀） |
| `accounts` | `Account` | 网盘账户（2 条：webdav primary / s3 backup） |
| `baidu_accounts` | `BaiduAccount` | 百度网盘账户（1 条） |
| `books` | `Book` | 书主表；字段见 `models.py:108-154` |
| `book_archive_marks` | `ArchiveMark` | 归档索引镜像，book_id 主键 |
| `book_distinct_pairs` | `BookDistinctPair` | 人工认定不同的书对（764） |
| `book_contents` | `BookContent` | 正文 / 番外分册 |
| `book_files` | `BookFile` | 实际文件（42,285；`is_current` / `parse_state`） |
| `file_locations` | `FileLocation` | 各位置副本台账（134,914；kind / state / upload_state） |
| `candidates` | `Candidate` | 书名 / 作者 / 简介多来源候选（126,365） |
| `tasks` | `TaskRecord` | 任务记录（旧版状态机） |
| `logs` | `LogRecord` | 审计日志（90,141） |
| `changes` | `ChangeRecord` | 云端外部变更（当前 0 条） |
| `purge_queue` | `PurgeQueue` | 待删队列（当前 0 条） |

### 5.4 业务模块域分组（`modules/`，50 个业务模块）

| 域 | 模块 |
|---|---|
| 账户 / 云端后端 | `accounts.py`、`webdav.py`、`s3.py`、`cloudreve_api.py`、`cloudreve_mount.py`、`baidu_auth.py`、`baidu_pan.py`、`baidu_share.py` |
| 上传 / 版本 / 对账 | `upload.py`、`version_update.py`、`reconcile.py`、`consistency.py`、`sync_audit.py`、`backup_mirror.py`、`sysbackup.py` |
| 导入 / 识别 / 清洗 | `importer.py`、`pipeline.py`、`identify.py`、`library.py`、`library_index.py`、`body_clean.py`、`intro_clean.py`、`adclean.py`、`adlexicon.py`、`titleclean.py`、`byline.py`、`mojibake.py`、`rating_scan.py`、`completion_scan.py`、`dedupe.py`、`dup_scan.py` |
| 归档 / 打包 | `archive.py`、`archiver.py`、`merge.py`、`merger.py` |
| 标签 / 规则 / 密码 | `tagging.py`、`rules.py`、`passwords.py`、`source_platform.py`、`naming.py`、`ad_gen.py` |
| 发布 / 产物 | `mobile_script.py`、`opds.py`、`publish.py`、`preview.py` |
| 删除 / 待删 | `purge_queue.py` |
| 设备同步 | `devicesync.py` |

### 5.5 旧版关键链路源码定位（审计报告 4.1–4.4 / 7.2–7.4）

- 导入识别：`importer.py → pipeline.py → identify.py`；书库主服务 `library.py`（约 192KB）。
- 归档：`archiver.py` 复制旧包到临时文件 → 追加 → 校验 → `os.replace`；校验点 `archiver.py:370/451/454/461`。
- 上传：`upload.py:149 upload()`、`upload.py:423 upload_now()`、回读大小比对 `upload.py:471-474`；`_set_upload_state` `upload.py:366-414`；`_mark_verified:1279`、`mark_local_verified:39`、`reclaim_mislabeled_stale:663`、`fetch_from_cloud:1342`。
- 删除：`library.trash_book` `library.py:3426`；`restore_book` `library.py:3555`；`purge_book` `library.py:3620`；`purge_all_trash`；`purge_queue.py`（snapshot / remote_identity / cloud_status / failure_detail）。
- 备份：`sysbackup.py`（DB + 规则 + 配置，不含正文）；`backup_mirror.py`（备份盘镜像跟随）。
- 凭据：`core/crypto.py`；正式库凭据全部 `plain:` base64（审计 3.3 / 链路 6）。

## 6. 本轮核对未触碰 / 未验证事项（沿用审计 8.2，不写成已通过）

- 隔离环境运行行为、真实云端连通与状态机流转、并发覆盖 / 幂等 / 备份损坏可恢复性、后台链路真实自动行为：**未验证**，须按 10 专题测试计划落地。
- 旧版归档打包是否把书级属性回写进包内文件（G4）；分仓选择规则逐链路落点（G5）；上传 / 归档是否按哈希判重（G6）；清洗身份校验 / 幂等 / 并发覆盖程度（G9）；`changes` 采集链路是否启用（G12）：**待核实**。
- 02–10 专题详细模型、接口、表结构、流程、测试用例：尚未编制，本批矩阵中的"待开发"为架构落点级判断，不替代专题设计评审。
