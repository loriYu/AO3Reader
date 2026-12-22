# NCM 2.0 · D7-1 现状盘点与验收矩阵（stage2d）

> 阶段：D7（原定最后阶段）· 首步 D7-1 现状盘点与验收矩阵。
> 前置基线：D6 整体验收已通过，冻结归档 HEAD `5dbfcc3526bdd36b9c9af483de7d454856a005e9`（main，与 `git ls-remote origin main` 一致）。
> 核对口径：**仅以当前实际读到的源码 / 数据库结构 / 测试为唯一证据**，不沿用旧映射表的旧状态作为完成结论；旧表状态仅作对照线索。
> 状态标签：【源码确认】= 已在当前源码逐行核对；【实际测试】= 已有测试且本轮隔离环境复现通过；【设计边界】= 设计明确划归后续批次 / 不在本轮范围；【未验证】= 未取得可运行证据；【存在缺陷】= 发现可绕过 / 不闭环路径；【高风险未准入】= 涉云端写 / 删除 / 正式迁移 / 凭据迁移，须单独设计、审核、批准后开工。
> 本轮性质：D7-1 盘点与矩阵落位；不新增 D8/E/F 临时阶段；未在本轮擅自开工高风险项。

## 一、基线与环境（本轮实测，2026-12-22 隔离 Linux）

### 1.1 环境

- 执行环境：vm Linux；Python 3.12.11 / pytest 9.2.0 / PySide6 6.12.1 / SQLAlchemy 2.1.9；`QT_QPA_PLATFORM=offscreen`。
- 隔离口径：隔离临时库 / 隔离 journal / 隔离临时目录；`conftest.py` 仅把 `src/` 与工程根加入 `sys.path`；未连真实云盘、未写正式库、未触碰缤纷云。
- 工作区：HEAD `5dbfcc3`；分支 `main`；未跟踪项仅 `__pycache__/`、`dev/`，无业务改动。
- Schema：`SCHEMA_VERSION="8"`（`db/database.py` L24）。

### 1.2 本轮起点全量测试基线

| 分组 | 口径 | 本轮读数 |
| --- | --- | --- |
| 全量非 UI | 排除 Qt 三路径 `test_d5_three_paths_chain.py` 与 UI 三文件（`test_ui_app.py` / `test_ui_b5.py` / `test_ui_preview_consistency.py`） | **587 passed**（57.11s） |
| Qt 三路径链 | 独立进程 `test_d5_three_paths_chain.py` | **19 passed** |
| UI · app | 独立进程 `test_ui_app.py` | **8 passed** |
| UI · b5 | 独立进程 `test_ui_b5.py` | **5 passed** |
| UI · preview 一致性 | 独立进程 `test_ui_preview_consistency.py` | **12 passed** |
| 编译 / 导入 | `compileall` + 导入 `ncm2.ui / app / main_window` | **IMPORT_OK** |
| 合计 | 非 UI 587 + Qt 19 + UI 25 | **631 passed，0 failed** |

> 测试文件 49 个 `test_*.py`；测试函数 584 个（参数化展开后 pytest 收集读数以上表为准）。
> 分组纪律：禁用 `-k` 子串过滤（历史致 Qt 混跑 EXIT=3）；Qt 三路径与 UI 三文件一律独立进程，不与非 UI 混跑。

### 1.3 源码规模事实（【源码确认】）

- 源码 63 个 `*.py`，共 **13049 行**（不含 `__pycache__`）。
- 台账 ORM 9 表（`library/orm.py`）：`books`、`metadata_op_records`、`book_files`、`book_archive_entries`、`auth_grants`、`auth_grant_objects`、`security_audit_events`、`audit_intents`、`confirm_credentials`。
- 模块域：`db/`、`core/`（hash/path_guard/local_gateway/metadata_gateway/archive_storage/backup_storage）、`library/`（reader/writer/validation/tags/seed/archive_service/models/tasks_reader/orm）、`security/`（entry_point/entry/issuer/permit/policy/grant_service/grant_binding/audit_service/confirm_service/context_provider/mode_registry/policy_gate/sec_context/ticket/result/errors/action_mapping）、`tasks/`（models/repository/scheduler/status/recovery/recovery_recheck/mode_switch/grant_task_service/errors）、`ui/`（app/main_window/dialogs/presentation/theme/pages×4）。

## 二、范围一：1.0 功能继承与旧数据兼容

> 对照《新旧功能映射表》P01–P14 / D1–D18 / A01–A22 / H01–H16 / B01–B06 与 16 张旧版台账表。
> 证据边界：1.0 旧版源码位于用户本地 Windows 机器（不在公开仓内），**vm 仓库内无 1.0 业务源码留存**（`pages.py`/`importer.py`/`pipeline.py`/`identify.py` 等检索无命中）；仓库内仅有 stage2a/b/c/d 各轮 2.0 演进快照。旧版行为只能以映射表 / 覆盖矩阵的旧版位置记录为线索，不能在 vm 直读 1.0 源码复核。

| # | 验收项 | 当前实现位置（源码事实） | 测试 / 基线 | 结论 |
| --- | --- | --- | --- | --- |
| 1.1 | 书籍主表 `books` 字段子集 | `orm.py::BookRow` L39–61：book_id/title/author/sort_title/sort_author/summary/tags/series/completion/rating/confirmed/needs_confirm/source_platform/body_cleaned/title_flagged/author_pending/created_at/updated_at | `test_library_reader.py`、`test_writer_metadata.py` 等【实际测试】 | 【源码确认】【部分实现】：只读子集已建；排序拼音键 `sort_title/sort_author` 有列但无 FTS 搜索；`series`/`source_platform` 不在可写白名单。 |
| 1.2 | 正文 / 番外分册 `book_contents` | 无对应 ORM 表与模型 | 无 | 【源码确认】【未实现】：正文不入库、不展示分册。 |
| 1.3 | 文件身份 `book_files` | `orm.py::BookFileRow` L88–105：file_id/book_id/source_path/sha256/size/original_name/时间戳；唯一约束 `(book_id, source_path)` | `test_archive_service.py`、`test_archive_task.py`【实际测试】 | 【源码确认】【部分实现】：只记录隔离 Library 内源文件身份与 SHA256；无版本链 / 当前版本状态字段完整集。 |
| 1.4 | 副本台账 `file_locations`（kind/state/upload_state） | 无对应 ORM 表 | 无 | 【源码确认】【未实现】：本地 / 云端 / 归档三态副本关系未建模。 |
| 1.5 | 识别候选 `candidates` | 无对应 ORM 表 | 无 | 【源码确认】【未实现】。 |
| 1.6 | 人工免查重对 `book_distinct_pairs` | 无对应 ORM 表 | 无 | 【源码确认】【未实现】。 |
| 1.7 | 归档索引镜像 `book_archive_marks` | 由 `book_archive_entries`（`orm.py` L108–131）部分承接；无独立镜像表 | `test_archive_service.py`【实际测试】 | 【源码确认】【部分实现】：归档条目链 `parent_entry_id`/`version_no`/`source_sha256`/`archive_sha256`/`status` 可追溯；整表索引刷新思路未落地。 |
| 1.8 | 云端账户 `accounts` / 百度 `baidu_accounts` | 无对应 ORM 表 | 无 | 【源码确认】【未实现】【高风险未准入】：凭据归 08/E4。 |
| 1.9 | 密码条目 `password_entries` / Vault 元数据 `vault_meta` | 无对应 ORM 表；`core/` 无 crypto/vault 模块 | 无 | 【源码确认】【未实现】【高风险未准入】。 |
| 1.10 | 外部变更采集 `changes` | 无对应 ORM 表 | 无 | 【源码确认】【未实现】【设计边界】：采集是否启用【待核实】。 |
| 1.11 | 待删队列 `purge_queue` | 无对应 ORM 表 | 无 | 【源码确认】【未实现】【高风险未准入】：删除工作流归 06/E3。 |
| 1.12 | 任务表 `tasks` / 日志 `logs` | `tasks/models.py` 四表：`tasks`/`task_events`/`task_logs`/`task_results`；无独立安全拦截事件表 | `test_tasks.py`、`test_scheduler.py`、`test_progress.py`、`test_recovery.py` 等【实际测试】 | 【源码确认】【部分实现】：见范围五。 |
| 1.13 | 旧版 16 表数据兼容读取（正式库只读接管） | 无正式库连接代码；`Database` 仅走隔离 `paths.db_path` | `test_schema_migration.py`（伪旧库构造）【实际测试】 | 【源码确认】【未验证】：不能证明真实历史 Schema 的列 / 约束 / 索引一致性；真实库读取 / 迁移归后续批次，本轮未连正式库。 |

## 三、范围二：本地入库完整闭环（硬性验收项）

> 闭环目标（映射表 / 覆盖矩阵 02、07、批次 A/B/C）：文件 / 文件夹 / ZIP / RAR 导入 → 解压 → 格式 / 编码识别 → 元数据提取（书名 / 作者 / 简介 / 标签 / 来源平台 / 完结）→ 查重 → 清洗 → 版本归并 → 完结状态识别 → 台账落库 / 待整理队列。

| # | 闭环环节 | 当前实现位置（源码事实） | 测试 / 基线 | 结论 |
| --- | --- | --- | --- | --- |
| 2.1 | 导入入口（文件 / 文件夹 / 压缩包 / 分享链接入队） | `ui/` 无导入页 / 导入对话框；`library/` 无 importer 服务；`tasks/` 仅注册 `archive-books` 一个本地 handler | 无 | 【源码确认】【未实现】：无导入编排、无入队入口。 |
| 2.2 | 压缩包解压 / 格式 / 编码识别 | 无 zip / rar 解压模块；无编码探测 / 乱码回收模块；`core/` 无对应网关能力 | 无 | 【源码确认】【未实现】。 |
| 2.3 | 元数据提取（书名 / 作者 / 简介 / 标签 / 平台） | 已有：`tags.py`（标签解析 / 归一 / 序列化 / 分组合并）、`validation.py`（作者分隔符剥除、字段长度 / 取值校验）、`seed.py`（隔离样例播种）；无正文行解析 / 简介抽取 / 平台识别规则 | `test_tags_group_preservation.py`、`test_writer_metadata.py`【实际测试】 | 【源码确认】【部分实现】：标签归一与字段校验在；正文来源识别 / 简介抽取未落地。 |
| 2.4 | 查重（同名 / 同作者 / 同哈希列疑似重复） | 无 dedupe / dup_scan 模块；无候选表（见 1.5） | 无 | 【源码确认】【未实现】。 |
| 2.5 | 清洗（广告 / 引流 / 水印 / 联系方式 / 软广定位与片段级处理） | 无 body_clean / intro_clean / adclean / adlexicon / titleclean / byline / mojibake 模块；`library/` 无清洗服务 | 无 | 【源码确认】【未实现】【设计边界】：清洗闭环归 E4；旧版原地覆盖 / 旧版丢失行为不无条件继承。 |
| 2.6 | 版本归并 / 同版跳过判定 | `book_files` 记 SHA256 / size；`book_archive_entries` 记版本链；无版本对比 / 留新留旧两版策略 / 同版跳过判定服务 | `test_archive_service.py`【实际测试】 | 【源码确认】【部分实现】：身份指纹在；版本归并业务规则（D15）未落地。 |
| 2.7 | 完结状态识别（结尾扫描 / 残缺截断判定） | `books.completion` 字段在；无 completion_scan / 结尾判定模块；完结状态只能经 writer 人工改 | `test_writer_metadata.py`【实际测试】 | 【源码确认】【未实现】：无扫描判定，仅人工标记。 |
| 2.8 | 本地元数据写回闭环（隔离库） | `writer.py`：`preview_edit`/`preview_batch`/`apply_edit`/`apply_batch`/`undo`/`get_record`/`list_records`；白名单 `validation.py::EDITABLE_FIELDS = {title, author, completion, tags, summary, rating}`；写回与操作记录同事务；撤销经 `before_json` 快照比对 | `test_writer_metadata.py`、`test_writer_batch_scope.py`、`test_writer_batch_task.py`、`test_writer_preview_consistency.py`、`test_d5_r2_empty_change.py`、`test_d5_r3_empty_change_production.py`【实际测试】 | 【源码确认】【部分实现】：隔离库内 6 字段编辑 / 批量 / 预览 / 撤销闭环在；`source_platform`/`series` 不可写；空变更早退语义见挂账 9。 |
| 2.9 | 本地归档闭环（暂存 / 回读 / 校验 / 安全替换 / 条目对账） | `archive_service.py`（632 行）：`preview_archive`/`archive`/`list_entries`/`verify_book`/`reconcile_pending`；`core/archive_storage.py` 暂存 / 回读 / 校验 / `safe_replace`；哈希 `core/hash_service.py` | `test_archive.py`、`test_archive_service.py`、`test_archive_task.py`【实际测试】 | 【源码确认】【部分实现】：隔离归档条目留痕 / 校验 / 替换在；压包编排、到期清理规则、归档后原始正文处置未落地（不自动删正文）。 |
| 2.10 | 异常数据分类核查（孤儿候选 / 缺哈希 / 零大小 / 旧盘残留等） | 无分类核查规则；无异常批次清单 | 无 | 【源码确认】【未实现】【设计边界】：只读核查先行，不批量清理。 |

> **闭环判定**：本地入库闭环目前**未贯通**。已落地的是"隔离库内元数据人工写回 + 本地归档条目留痕"两段局部闭环；从原始文件到台账的导入 / 识别 / 查重 / 清洗 / 完结扫描链路整体缺失。D7-2 处置范围以此为断点清单，不把局部闭环表述为"入库闭环已完成"。

## 四、范围三：云端链路与双云业务

> 环境红线：云端上传 / 补缺 / 同步 / MOVE / 删除 / 清空、正式库迁移、凭据迁移、索引产物云端发布均属高风险，须单独设计、审核、批准；本轮不连真实云盘、不写云端对象。

| # | 验收项 | 当前实现位置（源码事实） | 测试 / 基线 | 结论 |
| --- | --- | --- | --- | --- |
| 3.1 | 云端适配器 / 统一远端对象抽象 | 无远端客户端类（无 upload / download / reconcile 云端实现）；`security/entry.py::ProtectedAdapter` 为 Protocol 接口；`core/backup_storage.py` 为占位 Protocol，`backup`/`restore` 抛 `NotImplementedError` | 无真实远端用例 | 【源码确认】【未实现】【高风险未准入】（E1/E2）。 |
| 3.2 | 动作→闸门映射（远端写保守拒绝） | `security/action_mapping.py::ACTION_TO_KIND`：`CLOUD_UPLOAD`/`CLOUD_SYNC`/`CLOUD_MOVE`/`CLOUD_DELETE` → `None`（适配器未开放，分发保守拒绝）；`CLOUD_READ`→只读查询；`CLOUD_DOWNLOAD`/`DOWNLOAD_BAIDU`→远端下载（无真实客户端） | `test_d4_grant_entry.py`、`test_policy_gate.py` 等【实际测试】 | 【源码确认】【部分实现】：映射与保守拒绝在；无真实远端通道。 |
| 3.3 | 只读对账 / 核验状态模型（历史 vs 当前 verified、缺哈希 / 零大小保守） | 无核验时间 / 来源 / 强弱校验标记；无清理前回读重算；无补缺判定与备份盘跟随规则 | 无 | 【源码确认】【未实现】【高风险未准入】（E1/E2）。 |
| 3.4 | 双云分仓路由（主盘 / 备份盘补缺、只补缺不重传） | 无账户角色模型；无补缺跟随编排；`accounts` 表未建 | 无 | 【源码确认】【未实现】【高风险未准入】。 |
| 3.5 | 百度分享独立通道 | 无 baidu_auth / baidu_pan / baidu_share 模块；`DOWNLOAD_BAIDU` 独立动作在枚举但无实现 | 无 | 【源码确认】【未实现】【高风险未准入】：不并入临时授权通道，办公默认禁止。 |
| 3.6 | 删除工作流（回收站 / 待删区 / 待删队列 / 云端删除） | 无删除编排服务；无快照留证 / 身份核验 / 分阶段 / 复核 / 补偿 / 审计；本地删除经 `local_gateway` 票据校验为底层能力 | 无删除工作流用例 | 【源码确认】【未实现】【高风险未准入】（E3）。 |

## 五、范围四：D4 / D5 / D6 安全机制综合验收

> 继承 D6 批准基线：A 审计落库与脱敏、B 模式切换分类版本栅栏、C 高风险二次确认防重放、D UI 三态与隐私显示。本节为 D7 综合复核，不改 D5 授权模型 / ONCE / max_uses=1，不改 D6-A/B/C 既有机制。

| # | 验收项 | 当前实现位置（源码事实） | 测试 / 基线 | 结论 |
| --- | --- | --- | --- | --- |
| 4.1 | 统一执行入口（签发→快照→要素校验→TOCTOU 预检→目标串行锁→原子消费→签票据→分发） | `security/entry_point.py::ProtectedOperationEntry`；`security/permit.py` 许可 HMAC 完整性 / 单次消费 / 撤销失效；`security/ticket.py` 票据；`security/result.py` 结局分类 | `test_entry_point.py`、`test_entry_contract.py`、`test_permit.py`、`test_grant_service.py`【实际测试】 | 【源码确认】【实际测试】：基础准入与执行边界在隔离环境闭环。 |
| 4.2 | 授权持久化与一次性约束 | `auth_grants`/`auth_grant_objects`；ONCE / max_uses=1 / 条件更新原子占用 / 终态不可改写；`grant_service.py` 重启失效恢复 | `test_d5_grant_task_chain.py`、`test_d5_r2_batch_grant.py`、`test_grant_startup_resilience.py`、`test_zzz_grant_startup_wiring.py`【实际测试】 | 【源码确认】【实际测试】。批量多对象授权受 max_uses=1 限制（挂账 3）。 |
| 4.3 | 任务链可信绑定（context_json 持久化 / handler 重建核验 / 不可自拼装） | `tasks/grant_task_service.py`；`tasks/recovery.py`、`recovery_recheck.py`；三条写路径（元数据写 / 撤销 / 批量）接入 | `test_d5_task_chain_concurrency.py`、`test_d5_three_paths_chain.py`(19)、`test_task_entry_integration.py`、`test_task_recovery_runtime.py`【实际测试】 | 【源码确认】【实际测试】。 |
| 4.4 | 审计事件落库与脱敏 | `security/audit_service.py`；`security_audit_events`/`audit_intents` 两表；11 种事件；执行前审计三档可靠来源（库可用 / journal-outbox fsync / `persisted=False` 不伪造）；意图生命周期幂等补写；凭据 / 邮箱 / 站点脱敏；生产缺审计 fail-closed | `test_d6_audit_chain.py`、`test_d6_audit_service.py`、`test_d6_entry_audit_gate.py`、`test_d6_permission_denied_audit.py`【实际测试】 | 【源码确认】【实际测试】。 |
| 4.5 | 模式版本栅栏 / 活动任务分类 / 崩溃恢复三档 | `security/mode_registry.py::ModeRegistry`（进程内状态源 + RLock 唯一定序锁 + 版本栅栏）；`tasks/mode_switch.py`；五类桶双向分类；`MODE_SWITCH`/`RECHECK_ON_RECOVERY` 落库 | `test_d6_mode_switch.py`、`test_d6_mode_version.py`【实际测试】 | 【源码确认】【实际测试】。跨进程 / 跨机器分布式不在本轮（挂账 4）。 |
| 4.6 | 高风险二次确认 / 一次性凭证防重放 | `security/confirm_service.py`；`confirm_credentials` 表；签发身份 / HMAC / 过期 / 逐项绑定 / 条件更新原子占用 / 并发重放至多一次；HOME+高风险双条件闸门；未知模式 fail-closed；代际绑定防往返复活 | `test_d6_c_confirm.py`、`test_d6_c_workflow_version.py`【实际测试】 | 【源码确认】【实际测试】。 |
| 4.7 | 三态 visibility 与隐私脱敏 | `security/policy_gate.py::PolicyGate`（enabled/disabled/hidden/unavailable，上下文缺失 fail-closed）；`ui/presentation.py::PresentationController`；标题 / 作者 / 系列 / 标签 / 简介 / 平台 / 任务名 / 变更摘要 / 计数脱敏；平台下拉 itemData 保留真实值 | `test_policy_gate.py`、`test_d6_d_ui_presentation.py`(13)、`test_d6_d_privacy_leak_closure.py`(15)、`test_d6_d_privacy_platform_search.py`(7)【实际测试】 | 【源码确认】【实际测试】。 |
| 4.8 | 生产可信链注入（上下文提供者 / 注册表 / 闸门接线） | 组件齐备：`context_provider.py::ContextProvider/LocalModeProvider`、`mode_registry.py::ModeRegistry`、`policy_gate.py::PolicyGate`、`presentation.py::PresentationController`；**但生产装配链未连**：`context.py::attach_protected_entry` 固定 `SecurityContext(mode="local", authorization="rw")`，未实例化 / 传入 ModeRegistry；`ui/app.py` 构造 `GrantedTaskService` 未传 `mode_registry`，未向 `MainWindow` 注入 PolicyGate（`main_window.py` 用默认 `PresentationController()`） | 测试装配中注入闸门验证；生产链路无端到端用例 | 【源码确认】【存在缺口 / 挂账 1】：安全层组件已备，AppContext→Entry→GrantTaskService→MainWindow 可信链尚未在生产装配连成一条；生产真实 HOME/OFFICE 模式来源待开放后接入。 |
| 4.9 | 依赖边界静态检查（业务 / handler 不得 import / 实例化受保护适配器） | 无独立静态边界检查脚本；依赖检查 / 绕过路径自动化测试未补齐 | 无专项 | 【源码确认】【未实现】【设计边界】：归 04 三类测试补齐。 |

## 六、范围五：UI / 任务中心 / 隐私体验

| # | 验收项 | 当前实现位置（源码事实） | 测试 / 基线 | 结论 |
| --- | --- | --- | --- | --- |
| 5.1 | 主窗口 / 导航骨架 | `ui/main_window.py::MainWindow`；`ui/app.py::Ncm2Application`；`ui/theme.py` 主题 | `test_ui_app.py`(8)【实际测试】 | 【源码确认】【部分实现】：仅落地资料 / 任务等少数区，其余旧版区域占位或缺失。 |
| 5.2 | 资料列表（搜索 / 筛选 / 排序 / 多选 / 列表模式） | `ui/pages/library_page.py::LibraryPage`；`reader.py::search`（BookQuery 过滤 / 排序）；状态行计数 | `test_ui_b5.py`(5)、`test_ui_preview_consistency.py`(12)【实际测试】 | 【源码确认】【部分实现】：列表模式；列显隐 / 顺序配置未落地。 |
| 5.3 | 资料详情（信息区 / 简介 / 页签只读汇总） | `ui/pages/detail_page.py::DetailPage`；`reader.py::get_detail` | 同上【实际测试】 | 【源码确认】【部分实现】：正文 / 番外 / 候选 / 副本位置页签无数据支撑（1.2/1.4/1.5 未建模）。 |
| 5.4 | 任务中心页（状态 / 进度 / 失败原因 / 分组） | `ui/pages/tasks_page.py::TasksPage`；`tasks_reader.py`；`tasks/` 仓储 / 调度器 | `test_ui_app.py`【实际测试】 | 【源码确认】【部分实现】：只读展示在；本地 / 云端 / 待确认 / 被阻止分组视图未做；拦截事件无独立展示。 |
| 5.5 | 操作记录页 | `ui/pages/records_page.py::RecordsPage`；`writer.list_records` | `test_ui_b5.py`【实际测试】 | 【源码确认】【部分实现】：元数据操作记录可查。 |
| 5.6 | 本地元数据编辑 / 批量对话框 | `ui/dialogs.py`（EditBook / Batch）；`main_window.py` 编辑 / 批量 / 撤销提交与 handler | `test_writer_batch_task.py`、`test_writer_preview_consistency.py`【实际测试】 | 【源码确认】【部分实现】：6 字段本地编辑闭环在；服务端改名 / MOVE 未进入。 |
| 5.7 | 尚未落地的旧版 UI 页面 | 导入队列(P02)、待整理确认(P04)、归档备份浏览(P05)、最近删除(P06)、待删除(P07)、待删队列(P08)、云盘账户(P09)、云端对账(P10)、密码库(P11)、规则词库(P12)、运行日志(P13)、设置(P14) | 无 | 【源码确认】【未实现】：对应对话框 D1–D18 多数未重构。 |
| 5.8 | 任务类别 / 模式字段；独立拦截事件表 | `tasks/models.py::TaskRecord` 有 task_type/source/status/context_json 等；无类别分组（本地 / 云端 / 临时授权）列、无所属模式列；无独立安全拦截事件表 | 无 | 【源码确认】【未实现】：归 03 待开发。 |
| 5.9 | 隐私显示模式开关 | `main_window.set_privacy_mode`；脱敏覆盖已接线页面；关闭态保留诊断 | `test_d6_d_privacy_leak_closure.py`【实际测试】 | 【源码确认】【实际测试】。 |

## 七、范围六：稳定性 / 恢复 / 部署

| # | 验收项 | 当前实现位置（源码事实） | 测试 / 基线 | 结论 |
| --- | --- | --- | --- | --- |
| 6.1 | 任务状态机九态 / 合法转换 / 终态判定 | `tasks/status.py`；`tasks/models.py` | `test_tasks.py`【实际测试】 | 【源码确认】【实际测试】。 |
| 6.2 | 调度：排队 / 并发上限 / 同类互斥 / 指纹防护 / 取消 / 异常捕获 / 进度 / 日志 / 结果 | `tasks/scheduler.py`（register/submit/enqueue/requeue_and_schedule/restore_pending/start/stop/request_cancel/_pump_loop/_execute） | `test_scheduler.py`、`test_progress.py`【实际测试】 | 【源码确认】【实际测试】。 |
| 6.3 | 异常恢复：未执行 / 中断 / 成功三档；不确定不盲目重放 | `tasks/recovery.py::reconcile_on_start`；`recovery_recheck.py`；重启归位 PENDING→QUEUED，RUNNING/CANCEL_REQUESTED→INTERRUPTED 待核验 | `test_recovery.py`、`test_task_recovery_runtime.py`、`test_task_entry_integration.py`【实际测试】 | 【源码确认】【实际测试】。启动恢复在 `app.py` 装配链自动执行。 |
| 6.4 | 并发幂等 / 损坏可恢复 / 后台九类入口行为 | 现有并发覆盖：授权双实例竞争、任务链真并发；无备份损坏恢复演练；无定时检查 / 监控目录 / 失败自动重试 / 续跑 / 拆分子任务等后台行为核查 | 部分【实际测试】 | 【源码确认】【未验证】：归 10 / F 集成阶段。 |
| 6.5 | 发布与回滚流程（备份 / 可回退 / 验收报告 / 版本标记） | 无发布脚本 / 回滚演练 / 版本标记流程；`backup_storage.py` 占位 | 无 | 【源码确认】【未实现】【设计边界】（F）。 |
| 6.6 | 数据库连接 / 会话 / 事务 / 线程隔离 | `db/database.py` 隔离引擎 / NullPool / 会话工厂 / RLock / WAL / synchronous=FULL / foreign_keys ON / busy_timeout 30000；`check_same_thread=False`；会话上下文 commit/rollback | `test_database.py`、`test_schema_migration.py`、`test_sqlite_runs_wal_and_synchronous_full`【实际测试】 | 【源码确认】【实际测试】。worker 会话生命周期与调度器衔接策略未单列（归 02 待开发）。 |
| 6.7 | Qt / 非 UI 同进程混跑稳定性 | 历史 native 访问违例 EXIT=3；现行口径为分进程执行，根因未查明 | 分进程全绿【实际测试】 | 【源码确认】【技术债务 / 挂账 7】。 |

## 八、D5 十项挂账保留清单（D7 全程不销账）

> 以下挂账在 D7 继续保留，不因 D7 综合验收自动销账；本轮复核源码后，标注其当前仍成立与否（事实以源码为准）。

1. **生产统一上下文提供者未开放**（对应 4.8）：`context.py` 固定 local/rw 内存快照；`app.py` 未传 `mode_registry`、未注入 PolicyGate / PresentationController。【源码确认：仍成立】
2. **归档取源字节只读凭证业务层直签**（`archive_service.py` L286 附近）：只读性质及无隐藏副作用待确认。【待复核】
3. **多对象批量授权受 max_uses=1 限制**；不得扩大授权次数绕过一次性语义。【源码确认：仍成立】
4. **跨进程 / 跨机器分布式调度并发**：本轮进程内定序不覆盖跨进程 / 跨机器线性化。【设计边界：仍成立】
5. **悬挂 issued 授权（及凭证）主动回收**：跨进程 / 重启后失效回收未实现。【源码确认：仍成立】
6. **`preview_digest` 未按本次重建对象重新计算**。【待复核】
7. **Qt/PySide6 与非 UI 同进程混跑 abort（EXIT=3）根因未查明**；现行分进程执行。【技术债务：仍成立】
8. **缺 D4→D5 逐行 diff**；待基线补齐。【文档缺口：仍成立】
9. **writer 空变更早退（B1）**；空变更授权语义边界待专题收口。【源码确认：仍成立，见 `test_d5_r3_empty_change_production.py`】
10. **其他 batch-metadata 创建路径绕过入口待确认**。【待复核】

另：**远端适配器未开放**——`CLOUD_UPLOAD`/`CLOUD_SYNC`/`CLOUD_MOVE`/`CLOUD_DELETE` 映射 `None`，云端真实远端副作用端到端用例待适配器开放后补。

## 九、环境边界与准入分类（D7 全程延续）

**隔离范围内可继续核查 / 最小必要整改（普通 / 重要风险，不涉正式数据）**：
- 本地元数据写回、本地归档条目留痕、只读浏览、任务调度 / 恢复 / 状态机、安全准入与授权机制、UI 只读 / 三态 / 脱敏在隔离库的行为复核。

**高风险未准入（须单独设计 → 复核 → 明确授权后开工，本轮不擅自实施）**：
- 云端上传 / 补缺 / 同步 / MOVE / 删除 / 清空；备份盘跟随；正式库读取与迁移；凭据 plain→encrypted 迁移；索引产物云端发布；真实云盘连通；删除工作流落地。

**纪律**：不删测试、不降断言、不排除测试文件制造全绿；归档日志不得写成复核方本地重跑；mock 测试不得写成真实云端验收；不新增 D8/E/F 临时阶段；未验证不写成通过。

## 十、D7-2 ～ D7-5 处置口径（矩阵落位）

| 子阶段 | 范围 | 本轮可推进的边界 |
| --- | --- | --- |
| D7-2 本地入库完整闭环 | 以第三节断点清单为基准：复核已落地局部闭环（元数据写回 / 归档留痕）的完整性与一致性；缺口环节如实标注；隔离范围内做最小必要缺陷整改；不虚构未落地链路为通过 | 不实现导入 / 识别 / 查重 / 清洗 / 完结扫描的完整业务流水线（归批次 E4 / 后续专题设计评审）。 |
| D7-3 旧数据接管与云端链路（隔离） | 台账模型与 1.0 16 表的对照复核；隔离伪旧库读取 / 版本一致性；云端链路在隔离 mock 下的映射与保守拒绝复核 | 不连真实云盘 / 正式库；云端适配 / 上传 / 对账 / 删除留待 E1–E3 单独准入。 |
| D7-4 安全 / 任务中心 / UI 集成验收 | 复核 4.1–4.7 安全机制隔离闭环；核 4.8 生产可信链注入缺口；任务中心分组 / 拦截事件表缺口；UI 未落地页面清单确认 | 生产可信链接线若属挂账 1 开放范围，按门禁单独评审；不扩大为 UI 重构。 |
| D7-5 全量回归 / 部署 / 最终验收 | 分组全量回归（非 UI / Qt 三路径 / UI 三文件 / 编译导入）；未验证项逐项覆盖或标记；形成最终验收报告与挂账 / 限制披露 | 发布回滚演练、云端连通、损坏恢复演练归 F，未准入前如实列为未交付项。 |

## 十一、未决事项（不补全事实）

- 1.0 旧版源码 / 正式库在 vm 不可达（位于 Windows 本地）；旧版行为与真实库结构对照以隔离伪旧库 + 映射表为限，不能在本轮直读 1.0 源码复核。
- G4 属性是否回写包内、G5 分仓规则逐链路落点、G6 哈希判重、G9 清洗身份 / 幂等 / 并发程度、G12 `changes` 采集是否启用：【待核实】，以隔离环境或源码逐链路复核为准。
- 挂账 2 / 6 / 10 需在对应链路逐行复核后更新成立性。
