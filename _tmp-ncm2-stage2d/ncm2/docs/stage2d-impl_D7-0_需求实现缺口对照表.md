# NCM 2.0 · D7 需求实现缺口对照表（stage2d）

> 用途：交 ChatGPT 独立复核。将 D7 原定需求逐项对应到当前实际源码与测试，标注实现状态。
> 核对基线：HEAD `5dbfcc3526bdd36b9c9af483de7d454856a005e9`（main，与远端一致）。
> 口径：**实现证据只取当前实际源码路径 / 关键函数 / 测试文件与隔离测试读数**；设计文档、阶段报告不作为"已实现"证据。尚不存在的功能明确写"尚未实现"。
> 回归读数（隔离 Linux，本轮实测）：非 UI 587 / Qt 三路径 19 / UI 25 / 编译导入 IMPORT_OK，合计 **631 passed，0 failed，0 skipped**。该读数仅证明当前已落地范围在隔离环境通过回归，不代表正式可用。

## 状态分类定义

| 标签 | 含义 |
| --- | --- |
| 【已实现·有源码+测试】 | 源码存在，且有对应隔离测试并在本轮回归通过。 |
| 【部分实现·部分验证】 | 底层 / 局部环节有源码与测试，但整条业务链路未贯通；只覆盖到已落地片段。 |
| 【尚未实现】 | 当前 `src/ncm2/` 内无对应模块 / 类 / 函数；无测试。 |
| 【真实环境限制未验证】 | 代码或设计在隔离环境可运行，但需真实云盘 / 正式库 / 真机才能验证；本轮未连接，保持未验证。 |
| 【历史挂账/技术债务】 | D5 十项挂账或既有技术债务，D7 复核仍成立，不销账。 |

源码根：`_tmp-ncm2-stage2d/ncm2/src/ncm2/`；测试根：`_tmp-ncm2-stage2d/ncm2/tests/`。

---

## 1. 本地完整入库流水线

**状态：【尚未实现】**（局部写回 / 归档环节见第 3、4 项及 D7-2 台账）

**需求**：文件 / 文件夹 / ZIP / RAR 导入入队 → 解压 → 格式 / 编码识别 → 元数据提取 → 查重 → 清洗 → 版本归并 → 完结状态识别 → 台账落库 / 待整理队列。

**源码核查**：

| 核查点 | 结果 |
| --- | --- |
| 导入编排 / 入队入口 | `src/ncm2/` 内无 importer / intake / pipeline 服务；`tasks/scheduler.py` 仅注册本地 `archive-books` 类 handler；无导入任务类型。**未实现**。 |
| 流水线编排 | 无 pipeline / ingest / scan 模块。**未实现**。 |
| 已落地的相邻环节 | 只读浏览 `library/reader.py`；本地元数据写回 `library/writer.py`；本地归档 `library/archive_service.py`（仅局部闭环，见 D7-2）。 |

**测试证据**：无导入 / 流水线测试文件。`tests/` 内无 importer / pipeline / ingest 对应用例。

**缺口说明**：从原始文件到台账的主体入库链路整体缺失；当前台账数据来自隔离样例播种（`library/seed.py`）或人工写回，不经导入流水线。归属 E4 / 02 专题设计评审，本轮不补做。

## 2. ZIP / RAR 解压和文件识别

**状态：【尚未实现】**

**需求**：识别 ZIP / RAR / 压缩包内书籍条目；解压到临时目录；格式（TXT / 目录结构 / 编码）探测与乱码回收。

**源码核查**：

| 核查点 | 结果 |
| --- | --- |
| 解压库调用 | 源码内无 `zipfile` / `rarfile` / 解压 / `extract` 调用（`grep` 无命中）。**未实现**。 |
| 格式 / 编码识别 | 无编码探测 / 乱码回收 / 文件类型识别模块。**未实现**。 |
| 哈希身份 | 仅 `core/hash_service.py::HashService`（SHA256，`hash_file`）用于既有文件身份指纹，不做解压 / 识别。 |

**测试证据**：无解压 / 识别测试文件；`tests/test_hash_service.py` 仅覆盖哈希，不覆盖解压。

**缺口说明**：压缩包入库能力整体缺失；RAR / 7z / dzip 等旧版受理规则在 2.0 无对应实现。归属 E4 专题。

## 3. 元数据提取、查重、清洗

**状态：【部分实现·部分验证】（仅标签归一 / 字段校验 / 作者名清洗；查重与正文清洗未实现）**

**需求**：从正文 / 文件名抽取书名 / 作者 / 简介 / 标签 / 来源平台；同名同作者同哈希列疑似重复并人工免查重对；广告 / 引流 / 水印 / 联系方式 / 软广定位与片段级清洗。

**已落地源码与测试证据**：

| 能力 | 源码路径 | 关键函数 | 测试文件 | 测试证据 |
| --- | --- | --- | --- | --- |
| 标签解析 / 归一 / 分组合并 | `library/tags.py` | `parse_tags`、`normalize_tags_text`、`serialize_tags`、`tags_equal`、`merge_groups` | `test_tags_group_preservation.py` | 本轮隔离回归通过（含在非 UI 587 内） |
| 可写字段校验 / 白名单 | `library/validation.py` | `EDITABLE_FIELDS`、`validate_field`、`filter_editable`、`clean_author` | `test_writer_metadata.py` 等 | 本轮隔离回归通过 |
| 隔离库内元数据写回 | `library/writer.py`、`core/metadata_gateway.py` | `writer.apply_edit` / `apply_batch` / `undo`；`MetadataGateway.update_book` / `apply_undo` | `test_writer_metadata.py`、`test_writer_batch_scope.py`、`test_writer_batch_task.py`、`test_writer_preview_consistency.py`、`test_d5_r2_empty_change.py`、`test_d5_r3_empty_change_production.py` | 本轮 writer 定向 74 passed（与归档专项合并） |

**尚未实现部分**：

| 缺口 | 源码核查 | 测试 |
| --- | --- | --- |
| 正文 / 简介抽取 | 无正文行解析 / 简介抽取模块；`source_platform`、`series` 不在可写白名单 | 无 |
| 查重候选 | 无 dedupe / 候选表；旧版 `candidates`、`book_distinct_pairs` 未建模（`library/orm.py` 无对应表） | 无 |
| 正文 / 简介清洗流水线 | 无 body_clean / intro_clean / adclean / adlexicon / byline / mojibake 模块；`body_cleaned` 仅为台账标记字段，无清洗动作 | 无 |

**缺口说明**：查重与清洗闭环归 E4 / 05、07 专题；旧版原地覆盖 / 旧版丢失行为不无条件继承。

## 4. 完结状态识别与版本归并

**状态：【部分实现·部分验证】（归档版本链指纹在；完结扫描与版本归并规则未实现）**

**需求**：结尾章节扫描 / 残缺截断判定自动打完结；同书多版本识别、留新留旧两版策略、同版跳过判定、版本归并。

**已落地源码与测试证据**：

| 能力 | 源码路径 | 关键函数 | 测试文件 | 测试证据 |
| --- | --- | --- | --- | --- |
| 归档版本链指纹 | `library/orm.py` `BookFileRow` / `ArchiveEntryRow`；`library/archive_service.py` | `_latest_verified`、`_inspect`、`archive`、`verify_book`、`reconcile_pending` | `test_archive.py`、`test_archive_service.py`、`test_archive_task.py` | 本轮归档定向 74 passed（与 writer 专项合并） |
| 完结字段人工写回 | `library/writer.py`（`completion` 在白名单） | `apply_edit` / `apply_batch` | `test_writer_metadata.py` | 本轮隔离回归通过 |

**尚未实现部分**：

| 缺口 | 源码核查 | 测试 |
| --- | --- | --- |
| 完结自动扫描判定 | 无 completion_scan / 结尾判定模块；`books.completion` 只能人工标记 | 无 |
| 版本对比 / 归并规则 | 无版本对比、留新留旧两版策略、同版跳过判定服务；`book_files` 仅记 SHA256 / size | 无 |
| 正文分册 / 番外 | 旧版 `book_contents` 未建模 | 无 |

**缺口说明**：完结扫描与版本归并业务规则归 07 / E4 专题；当前归档条目链只记录版本号与父子关系，不做版本择优。

## 5. 小蓝云盘现有约三万本资料的接管和对账

**状态：【尚未实现】＋【真实环境限制未验证】**

**需求**：对接小蓝（Cloudreve v4 前端 / 微软消费级 OneDrive 后端）现有约三万本资料；账户接入、远端清单拉取、本地台账与云端副本对账、缺哈希 / 零大小保守识别、补缺判定。

**源码核查**：

| 核查点 | 结果 |
| --- | --- |
| 远端客户端 | 无 upload / download / reconcile 云端实现；`src/ncm2/` 内无 webdav / s3 / cloudreve / http_client 调用（`grep` 无 `requests` / 远端 HTTP 客户端）。**未实现**。 |
| 账户模型 | 旧版 `accounts`、`baidu_accounts` 未建模；`library/orm.py` 无账户表。**未实现**。 |
| 对账状态模型 | 无核验时间 / 来源 / 强弱校验标记；无清理前回读重算；无补缺判定。**未实现**。 |
| 动作映射 | `security/action_mapping.py`：`CLOUD_READ`→`READ_ONLY_QUERY`（分发仍落到本地网关，无真实云端只读通道）；`CLOUD_DOWNLOAD`→`REMOTE_DOWNLOAD`（分发层未开放拒绝）。 |

**测试证据**：无真实云端对账用例；`tests/test_d4_grant_entry.py` 仅覆盖映射保守拒绝（未开放动作不落本地副作用），不构成云端连通证据。

**缺口说明**：真实云盘连接、三万本接管与对账属高风险未准入；本轮不连接小蓝、不恢复 S4 请求 / 重试 API。归属 E1 / E2 专题，待单独设计 → 复核 → 明确授权后开工。

## 6. 缤纷云 S3 备份及双云分仓

**状态：【尚未实现】＋【真实环境限制未验证】**

**需求**：缤纷云 S3 作为备份 / 终稿主盘；按完结状态分仓路由（已完结正本主盘、未完结 / 未知过渡盘、本地归档冷备）；补缺跟随、只补缺不重传；同一书不在两盘重复存正本。

**源码核查**：

| 核查点 | 结果 |
| --- | --- |
| S3 客户端 | 无 S3 / 后端客户端模块；`grep s3` 无命中。**未实现**。 |
| 双盘角色 / 路由 | 无账户角色模型、无分仓路由编排、无补缺跟随规则。**未实现**。 |
| 备份存储 | `core/backup_storage.py` 为占位 Protocol，`backup` / `restore` 抛 `NotImplementedError`。 |
| 副本台账 | 旧版 `file_locations`（kind / state / upload_state）未建模；无本地 / 云端 / 归档三态副本关系。**未实现**。 |

**测试证据**：无 S3 / 双云 / 分仓测试；无真实后端连通用例。

**缺口说明**：本轮不触碰缤纷云、不做任何远端上传 / 补缺 / 覆盖。归属 E1 / E2 专题，高风险未准入。

## 7. 上传、下载、补缺、删除及恢复工作流

**状态：【尚未实现】**（本地受保护文件操作适配器在；远端工作流未实现）

**需求**：上传 / 补缺 / 下载落地；云端与本地删除（回收站 / 待删区 / 待删队列 / 云端物理删）；删除前快照留证、身份核验、分阶段、复核、补偿、审计；任务失败重试 / 续跑 / 恢复。

**源码核查**：

| 能力 | 源码路径 | 关键函数 | 测试文件 | 状态 |
| --- | --- | --- | --- | --- |
| 本地受控文件操作 | `core/local_gateway.py` | `read_bytes` / `write_bytes` / `write_bytes_new` / `delete` / `overwrite_replace`；`core/archive_storage.py::safe_replace` | `test_gateway.py`、`test_archive.py` | 【已实现·有源码+测试】（仅本地隔离目录） |
| 远端上传 / 下载 / 补缺 | 无远端客户端；`action_mapping.py` 中 `CLOUD_UPLOAD`/`CLOUD_SYNC`/`CLOUD_MOVE`/`CLOUD_DELETE`→`None`，`REMOTE_DOWNLOAD` 分发拒绝 | — | 无 | 【尚未实现】 |
| 删除工作流 | 无回收站 / 待删区 / 队列 / 云端删除编排；旧版 `purge_queue` 未建模；无快照留证 / 补偿 / 复核编排 | — | 无 | 【尚未实现】 |
| 任务失败恢复 | `tasks/recovery.py`、`tasks/recovery_recheck.py`、`tasks/scheduler.py` | `reconcile_on_start`、`reconcile_unfinished`、取消 / 进度 / 日志 | `test_recovery.py`、`test_task_recovery_runtime.py`、`test_task_entry_integration.py`、`test_scheduler.py` | 【部分实现·部分验证】：启动恢复三档在隔离库成立；后台定时检查 / 自动重试 / 续跑 / 监控目录 / 拆分子任务未核查 |

**缺口说明**：远端上传 / 下载 / 补缺 / 删除归 E1–E3，高风险未准入；删除工作流归 06 专题；后台九类入口行为归 02 / 10 专题（未验证项 UV-6）。

## 8. AppContext 到生产授权执行链的完整接线

**状态：【部分实现·部分验证】＋【历史挂账/技术债务】（挂账①，仍成立）**

**需求**：生产形态下，统一上下文提供者（真实 HOME/OFFICE 模式来源）→ ModeRegistry 模式代际 → PolicyGate 准入决策 → PresentationController 三态展示 → 执行入口 / 授权服务 / 任务服务连成一条可信链；普通调用方无法自造模式 / 授权覆盖参数。

**已落地源码与测试证据**：

| 组件 | 源码路径 | 关键类 / 函数 | 测试文件 | 测试证据 |
| --- | --- | --- | --- | --- |
| 上下文提供者协议 | `security/context_provider.py` | `ContextProvider`、`ContextSnapshot`、`LocalModeProvider` | `test_context.py` | 隔离形态通过 |
| 模式注册表 | `security/mode_registry.py` | `ModeRegistry`（进程内状态源 + RLock 唯一定序锁 + 版本栅栏） | `test_d6_mode_switch.py`、`test_d6_mode_version.py` | 本轮隔离回归通过 |
| 准入闸门 | `security/policy_gate.py` | `PolicyGate.decide`（Provider 缺失 / 异常保守拒绝） | `test_policy_gate.py` | 本轮隔离回归通过 |
| 展示控制器 | `ui/presentation.py` | `PresentationController`（可选 `gate`，`gate_assembled`） | `test_d6_d_ui_presentation.py`、`test_d6_d_privacy_leak_closure.py`、`test_d6_d_privacy_platform_search.py` | 35 passed |
| 授权 / 任务服务 | `security/grant_service.py`、`tasks/grant_task_service.py` | `GrantService.verify`、`GrantedTaskService.register_request` / `confirm_and_enqueue` / `resolve_binding` | `test_grant_service.py`、`test_d5_grant_task_chain.py`、`test_d5_task_chain_concurrency.py` | 本轮隔离回归通过 |

**未接线缺口（生产装配链，源码事实）**：

| 环节 | 现状 | 缺口 |
| --- | --- | --- |
| `context.py::attach_protected_entry` | 固定 `SecurityContext(mode="local", authorization="rw")`；未实例化 / 传入 `ModeRegistry` | 生产真实模式来源未接入。 |
| `ui/app.py` | 构造 `GrantedTaskService(repo, grant_service, scheduler=...)` 未传 `mode_registry`；未创建 `PolicyGate` / `ContextProvider` | 可信代际来源在生产链未闭环。 |
| `ui/main_window.py` | 构造 `MainWindow(...)` 未注入 `PolicyGate` / `presentation`；默认 `PresentationController()`（无闸门） | UI 准入三态在生产链未由闸门驱动。 |

**缺口说明**：安全层组件齐备，但 AppContext → Entry → GrantTaskService → MainWindow 生产可信链尚未连成一条；测试装配中注入闸门 / 注册表验证隔离行为，生产链路无端到端用例。归属挂账①开放后专项接线。

## 9. 真实数据库迁移、备份损坏恢复和发布回滚

**状态：【真实环境限制未验证】＋【尚未实现】（发布回滚流程）**

**需求**：真实历史 Schema 库读取与列 / 约束 / 索引一致；备份损坏可恢复演练；发布前备份、可回退、验收报告与版本标记。

**源码核查**：

| 能力 | 源码路径 | 关键函数 | 测试文件 | 状态 |
| --- | --- | --- | --- | --- |
| 隔离库初始化 / 会话 / 事务 | `db/database.py` | `Database`、`create_all`、WAL + synchronous=FULL、NullPool + RLock | `test_database.py`、`test_schema_migration.py`、`test_sqlite_runs_wal_and_synchronous_full` | 【部分实现·部分验证】隔离库成立 |
| 伪旧库迁移 | `tests/test_schema_migration.py` | `_build_schema6_legacy_db`（现行 ORM 建表 → DROP D 表 → 版本回写） | 同左 | 【真实环境限制未验证】：伪旧库非真实历史快照，只证新表创建 / 样例保留 / 版本推进 / 幂等，不能证明真实历史 Schema 逐列一致 |
| 备份损坏恢复演练 | `core/backup_storage.py` 占位 Protocol；无损坏恢复演练 | — | 无 | 【尚未实现】 |
| 发布 / 回滚流程 | 无发布脚本 / 回滚演练 / 版本标记流程 | — | 无 | 【尚未实现】（归属 F / 10 专题） |

**缺口说明**：真实历史 Schema DDL / 快照在 vm 不可达（1.0 源码与正式库位于 Windows 本地）；正式库读取 / 迁移归 02 专题单独批准。备份损坏恢复、发布回滚归部署 / F 专题，本轮未演练。

## 10. 旧版页面及对话框的功能继承

**状态：【部分实现·部分验证】（4 页 + 2 对话框；12 类旧版页面 / 多数对话框未重构）**

**已落地源码与测试证据**：

| 页面 / 对话框 | 源码路径 | 关键类 | 测试文件 | 测试证据 |
| --- | --- | --- | --- | --- |
| 主窗口 / 导航 | `ui/main_window.py`、`ui/app.py`、`ui/theme.py` | `MainWindow`、`Ncm2Application` | `test_ui_app.py` | 8 passed |
| 资料列表 | `ui/pages/library_page.py`；`library/reader.py` | `LibraryPage`、`LibraryReader.search` | `test_ui_b5.py`、`test_ui_preview_consistency.py` | 5 + 12 passed |
| 资料详情 | `ui/pages/detail_page.py`；`reader.get_detail` | `DetailPage` | 同上 | 本轮隔离回归通过 |
| 任务中心页 | `ui/pages/tasks_page.py`；`library/tasks_reader.py` | `TasksPage`、`TaskReader.list_tasks` | `test_ui_app.py` | 本轮隔离回归通过 |
| 操作记录页 | `ui/pages/records_page.py`；`writer.list_records` | `RecordsPage` | `test_ui_b5.py` | 本轮隔离回归通过 |
| 编辑 / 批量对话框 | `ui/dialogs.py` | `EditBookDialog`、批量对话框 | `test_writer_batch_task.py`、`test_writer_preview_consistency.py` | 本轮隔离回归通过 |

**尚未落地旧版页面**（`src/ncm2/ui/` 内无对应页面 / 对话框）：

导入队列、待整理确认、归档备份浏览、最近删除、待删除、待删队列、云盘账户、云端对账、密码库、规则词库、运行日志、设置；对应对话框 D1–D18 多数未重构。

**任务中心分组缺口**：`tasks/models.py::TaskRecord` 无类别分组列（本地 / 云端 / 临时授权）、无所属模式列；`TaskReader` 仅按状态列表返回，无本地 / 云端 / 待确认 / 被阻止分组视图。拦截事件数据层已落 `security_audit_events`（含 `PERMISSION_DENIED` / `DEFAULT_DENY`），但 UI 无独立被阻止分组视图。

**缺口说明**：旧版页面 / 对话框重构归 F / 09 专题；列显隐 / 顺序配置未落地。

---

## 汇总状态矩阵

| # | 需求项 | 状态 | 已落地证据 | 主要缺口归属 |
| --- | --- | --- | --- | --- |
| 1 | 本地完整入库流水线 | 尚未实现 | 隔离样例播种 / 人工写回 | E4 / 02 专题 |
| 2 | ZIP / RAR 解压与文件识别 | 尚未实现 | 仅 SHA256 身份指纹 | E4 专题 |
| 3 | 元数据提取、查重、清洗 | 部分实现·部分验证 | 标签归一 / 字段校验 / 作者名清洗 / 隔离写回 | E4 / 05 / 07 专题 |
| 4 | 完结识别与版本归并 | 部分实现·部分验证 | 归档版本链指纹 / 完结字段人工写回 | 07 / E4 专题 |
| 5 | 小蓝云盘接管与对账 | 尚未实现＋真实环境未验证 | 仅动作映射保守拒绝 | E1 / E2（高风险未准入） |
| 6 | 缤纷云 S3 备份与双云分仓 | 尚未实现＋真实环境未验证 | 备份存储占位 Protocol | E1 / E2（高风险未准入） |
| 7 | 上传 / 下载 / 补缺 / 删除 / 恢复 | 尚未实现（本地文件适配器在；远端工作流未实现） | 本地受控读写 / 任务启动恢复 | E1–E3 / 06 / 02 专题 |
| 8 | AppContext→生产授权执行链接线 | 部分实现＋挂账① | 安全层组件齐备，测试装配隔离通过 | 挂账①开放后专项 |
| 9 | 真实库迁移 / 备份损坏恢复 / 发布回滚 | 真实环境未验证＋部分尚未实现 | 隔离库初始化 / 伪旧库迁移 / WAL-FULL | 02 / 部署 / F 专题 |
| 10 | 旧版页面与对话框继承 | 部分实现·部分验证 | 4 页 + 2 对话框 | F / 09 专题 |

## 未验证边界（保持未验证，不写成通过）

- 真实云盘连通、上传 - 回读 - 核验 - 补缺、云端对账、双云分仓：未连接真实后端。
- 真实历史 Schema 列 / 约束 / 索引一致性、正式库读取：vm 不可达 1.0 库。
- 备份损坏恢复演练、发布 / 回滚演练、后台九类入口行为、跨进程 / 跨机器并发、FTS 与百万级分页排序性能：未覆盖或未验证。

## 安全边界声明（本轮遵守）

- 未连接真实云盘；未恢复小蓝 S4 请求 / 重试 API；未写正式数据库；未触碰缤纷云；未执行正式迁移 / 上传 / 下载 / 删除 / 覆盖。
- 未修改 D5 / D6 已批准安全机制；未销账 D5 十项挂账（挂账清单见 D7-5 最终验收报告 §六）。
- 本轮仅归档 D7 验收文档、本对照表与测试日志；不追加代码整改。本归档不代表 D7 最终通过，不代表 NCM 2.0 达到正式可用 / 正式交付条件。
