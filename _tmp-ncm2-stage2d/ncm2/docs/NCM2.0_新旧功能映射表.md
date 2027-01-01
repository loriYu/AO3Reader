# NCM 2.0 新旧功能映射表（全量核对刷新版）

> 对照基线：NCM 1.0 v0.4.207（`F:\NCM\app\novelcloud`，固定 SHA `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`，源码 `_tmp-ncm1-source-audit/`）→ NCM 2.0 当前 HEAD `89ed27edf0c2b3297a95feacefb3681b1822d982`。
> 功能 ID 沿用 r4d 03 迁移矩阵编号（P01–P14 / D1–D18 / A01–A22 / H01–H16 / B01–B06）；旧版位置见各行"旧版位置"。
> 本表为总迁移矩阵；配套缺口清单、依赖关系与下一批候选见 `docs/stage2d-impl_D8-4_全量迁移矩阵核对_缺口与下一批规划.md`。

## 状态分档（六档，核对 NCM2 实际源码与已验收交付记录，不以文档"已完成"标记为准）

| 档 | 含义 | 判定口径 |
|---|---|---|
| **S1 已迁入·有证据** | NCM1 能力在 NCM2 有真实隔离库/隔离目录实现，页面或服务接线完成，并有隔离测试留证 | 服务/页面在 `src/ncm2/` 落地，对应 `tests/` 用例通过；D8-1 / D8-2 / D8-3 C1 及 D4–D7 已验收批次计入 |
| **S2 已实现·未充分验证** | 服务/编排已落地，但后端为 Mock、未接真实传输，或未端到端验证，或仅服务层无 UI | 代码存在但无真实链路证据；不得标 S1 |
| **S3 仅 UI / 占位** | 有页面骨架、接口协议或占位类，业务闭环未实现 | 接口/壳存在，缺业务逻辑 |
| **S4 尚未迁入** | NCM1 存在对应能力，NCM2 无模块、无表、无入口 | 源码检索无落点 |
| **S5 暂缓** | 有明确依赖待核实/待拍板，范围梳理已排除；非不支持 | 列入后续候选，前置未满足 |
| **S6 明确不支持** | 安全校验未通过的后端，或独立例外通道，后端维持 unsupported | 不接通、不假装支持 |

> 证据列填 NCM2 源码落点 + 对应测试文件；未标测试者为服务层/基础能力已落地但业务端到端证据见对应批次台账。遗留问题、依赖、建议批次见配套规划文档对应条目。

## A. 主页面（P01–P14）

| ID | 旧版位置（NCM1） | 业务职责 | NCM2 落点 | 状态 | 证据 / 遗留 |
|---|---|---|---|---|---|
| P01 | 全部资料 LibraryPage `pages.py:389` | 浏览/搜索/筛选/排序/多选/批量动作主视图 | 资料页 `ui/pages/library_page.py`；`library/reader.py` `LibraryReader`；`library/range_filter.py` 区间解析 | **S1** | 列表/关键字/多字段筛选/升降序/分页/列显隐/列序/列宽/统计穿透；D8-8 补齐字符数/大小/条目数/版本四维度区间筛选（对齐 NCM1 列区间语法：单值/闭区间/>=/<=/>/<，大小维度接受 KB/MB/GB 1024 进制单位，计数维度拒带单位；不可识别输入 fail-closed 不套用条件）；证据 `test_library_reader_d82.py`、`test_ui_library_d82.py`、`test_library_reader.py`、`test_ncm2_d88_range_filter.py`。遗留：FTS 全文检索未迁；统计首页/仪表盘卡片未建 |
| P02 | 导入队列 ImportPage `pages.py:2960` | 文件/文件夹/本包正则/百度分享入队；监控目录；批次结果回看；忽略目录/文件名清单 | 导入页 `ui/pages/import_page.py`；`library/ingest/service.py` `IngestService` + `ingest/handler.py`；`ingest/ignore.py` 统一忽略判定 | **S1（本地 TXT/ZIP 链路 + 忽略清单）** | 文件/文件夹递归枚举、ZIP 受理、批次结果只读回看、最近任务表；忽略目录/文件名清单已迁（P02-J.1，对齐 NCM1 `constants.py` `IGNORED_DIR_NAMES`/`IGNORED_FILE_NAMES`、`importer.py::_ignored()`、`archive.py`）：目录 `__macosx`/`.git`/`.svn`、文件 `thumbs.db`/`desktop.ini`/`.ds_store`，大小写不敏感，目录按路径组件判定；文件夹递归剪枝忽略子树，ZIP 条目提取前过滤，垃圾条目不进产物/unsupported/失败。证据 `test_ui_import_d83.py`、`test_ingest_pipeline.py`、`test_d7_f1_local_ingest_chain.py`、`test_ingest_ignore_j1.py`。**S-2 隔离试用形态**：显式 `--trial` / `NCM2_RUNTIME_MODE=trial`（非法 / 未设回退生产）装配独立 SQLite（`ncm2_trial.db`）与独立试用根目录，复用同一导入服务 / handler / 任务中心；UI 带试用标识；E2E 覆盖 TXT/ZIP/文件夹入库 → 库记录 → 详情 → 编辑保存 → 重启重读，越界 / 软链 / 非支持格式拒绝、幂等、目录外无写入；生产注入绑定槽位仍 fail-closed。**S-2-R1**：分流仅 trial 放行（production 无论 grant_tasks 是否注入、非法形态均拒绝，不以 grant_tasks=None 判试用）；试用根独立变量 `NCM2_TRIAL_DATA_DIR`（缺省 `data_ncm2_trial`），与生产根规范化不相交、软链重叠拒绝；外部注入 context 装配前强制校验库名 / 子目录全部落在试用根内。**S-2-R2**：注入 `paths.root` 必须与配置试用根 `_trial_root()` 规范化一致，独立目录 / 指向他处软链拒绝，指向同一目录软链允许；解析异常 fail-closed，拒绝先于 `attach_database()`。证据 `test_config_trial_isolation.py`。遗留：按包正则导入、百度分享/账号、监控目录 watcher、RAR/7z/EPUB 等见 S5/S6 |
| P03 | 任务进度 TasksPage `pages.py:3298` | 后台任务观察/取消/重试/密码续跑/详情/清理记录 | 任务中心页 `ui/pages/tasks_page.py`；`library/tasks_reader.py` `TaskReader`；`tasks/` 仓储/调度器 | **S1（只读观察）**；取消/重试/续跑/清理记录 **S4** | 任务列表/状态/进度/结果只读回看已接线；证据 `test_tasks.py`、`test_scheduler.py`、`test_task_entry_integration.py`。遗留：分组（本地/云端/待确认/被阻止）字段未铺；取消/重试/等待人工确认续跑、记录清理入口未接 |
| P04 | 待整理 ConfirmPage `pages.py:5224` | 待确认逐本/批量核对、版本对比定版、拆本、退回/回收站 | 待整理页 `ui/pages/pending_page.py`；`library/pending_service.py` `PendingService` | **S1（确认/决议/版本对照展示）**；四项高级版本动作 **S4**；原因细分归类 **S2** | 待确认列表/原因与完结筛选/单条+批量确认/候选同书·不同书决议/版本区大小·字数·章节·末章；证据 `test_pending_service.py`、`test_ui_pending.py`。遗留：原因码细分枚举（版本差异/状态冲突/文件名编码/疑似番外/残缺截断/疑似重复，见 J.1 A1）未迁；一键定版、拆书、跨书撞名判定、偏好旧版记忆未迁；待整理页内联编辑元数据未接。**B1 档 2 补**：待整理受控完结状态回写（`PendingService.confirm_completion`，审计闸门 + 单事务 + 剩余原因重算）与「不同书」免查重对同事务激活已落地，证据 `test_pending_completion_grouping_b1.py`、`test_ui_pending_completion_e2e_b1.py`。**B1 档2-R1**：缺失资料不再伪报 SUCCESS，闭环记 FAILED；仅真实写入后记 SUCCESS，闭环异常不谎报成功。 |
| P05 | 归档备份 ArchivePage `pages.py:6703` | 本地 ZIP 成品库浏览、完整性校验、回刷条目、清理归档暂存 | 归档浏览页 `ui/pages/archive_page.py`；服务 `library/archive_service.py`（DB 分页 `list_entries_page`/`count_entries`）、`library/archive_probe.py`（单条 `probe_entry`/单书 `probe_entries_with_progress` 只读核验）；条目 `book_archive_entries`；`core/archive_storage.py` | **S1（只读浏览 + 版本历史 + 按需异步只读核验，D8-5 R1 已复核通过）** | 跨书归档条目 DB 分页列表、选中条目版本历史/归档明细只读展示、单条/单书按需异步核验、未核验不标 verified、观察结果仅存会话不落库；证据 `test_ui_archive_d85.py`、`test_archive_service.py`、`test_archive_task.py`、`test_archive.py`、`test_archive_probe_c2r1.py`。遗留（S2/S4）：回刷条目预览、暂存清理清单、归档包重打包/A-Z 分包编排、到期清理、归档后原始正文自动删除、云端归档均未做 |
| P06 | 最近删除 TrashPage `pages.py:6396` | 书级回收站：移入/恢复/彻底删除/清空 | 无对应页面/服务；`cloud/delete_service.py` 为云端删除 Mock 编排，非本地回收站 | **S4** | 无 trash/restore 书级工作流；无软删标记流转；删除工作流归属 06 专题，见规划文档 E3 |
| P07 | 待删除 PendingDeletePage `pages.py:6972` | 本地副本待删条目查看、清理失效记录、打开位置 | 无 | **S4** | 无副本级待删区模型与页面 |
| P08 | 待删队列 PurgeQueuePage `pages.py:10035` | 残次定级扫描入队、批量清除、失败重入队 | 无 `purge_queue` 表/服务/页面；`purge` 仅出现在快照备份 | **S4** | 定级与删除解耦的队列三层归属未落地 |
| P09 | 云盘账户 AccountsPage `pages.py:9202` | 账户凭据维护、只读连接检查/写入探针、云端目录浏览、副本维护 | `security/vault.py` 凭据条目存储（加密）；云端 `cloud/` 服务为 Mock；无账户 CRUD 页 | **S2（Vault 条目服务）/ S4（云端账户管理）** | 凭据加密条目生命周期已落地；证据 `test_d7_e4_crypto_vault.py`、`test_d7_e4r1_vault_unlock.py`。遗留：WebDAV/Cloudreve/S3 账户 CRUD、连接探测、目录浏览、副本维护无实现；传输为内存 Mock |
| P10 | 云端对账 CloudReconcilePage `pages.py:9742` | 本地/云端/归档/台账一致性核对与失败分类 | 引擎 `cloud/reconcile.py` `ReconcileEngine`；`cloud/read_service.py`；**无对账页** | **S2（只读引擎，Mock 传输，无页面）** | 证据 `test_d7_e1_cloud_reconcile.py`、`test_d7_e1_r1_cloud_read_assembly.py`。遗留：真实 HTTP 传输未接；幽灵/不一致/错位/重复分类展示、修复操作未接 |
| P11 | 密码库 PasswordPage `pages.py:7113` | 压缩包密码条目增删改、排序、置顶置底、复制、解锁 | `security/vault.py` + `credential_entries`；**无密码库页** | **S2（服务已备，页面未接）** | 加密条目隔离维度/版本共存；证据 `test_d7_e4_crypto_vault.py`。遗留：条目排序/置顶/复制/解锁态 UI、按序试密码链路未接 |
| P12 | 规则与词库 RulesPage `pages.py:7358` | 标签词、正则规则、广告关键词维护/启停/测试 | 内建规则/词典常量与引擎在 `rules/constants.py`/`rules/engine.py`；D8-5-R2 落地 `ui/pages/rules_catalog_page.py` `RulesCatalogPage` 只读浏览页：展示诊断规则集版本/正则规则清单/版本标记词典/规则集摘要与正文清洗规则集版本/规则名清单/摘要，数据全部来自内建常量，原序展示、摘要按常量侧实算，无增删改/启停/导入导出/测试实验室入口；C1 落地 `rules/rule_store.py` `AdRuleStore`（隔离库 `ad_rules` 表）+ `ui/pages/rules_library_page.py` 管理页：用户规则 CRUD/启停/优先级/元数据留痕。C1-R1 复核修复：`target` 范围真正参与诊断——`diagnosis_target_contexts()` 按 body/head/summary 分组（all 三处生效，body/head/summary 仅对应部位），诊断编排按部位取对应分组快照；规则摘要按部位分组记录本次评估到的词库规则，被范围排除的规则不混入对应分组；真实装配链路上诊断预览页服务与词库仓储为同一 `AdRuleStore` 实例 | **S1（内建规则/词典只读浏览、用户规则持久化、管理与范围过滤已迁，隔离 + 装配集成测试留证）/ S4（词典增删、规则导入导出、测试实验室未迁）** | 证据 `tests/test_ncm2_d85_r2_rules_catalog.py`（内置规则只读目录原序/摘要一致/无伪造数据/只读无副作用/异常兜底/真实装配挂接）、`tests/test_ncm2_c1_rule_store.py`、`tests/test_ncm2_c1_rule_ui.py`、`tests/test_ncm2_c1_target_scope.py`（部位隔离/分组快照/启停改范围/摘要口径）、`tests/test_ncm2_c1_app_integration.py`（真实装配同一实例/启停改即时生效/重启复读/缺表 fail-closed）。规则类型 keyword/regex；范围 all/body/head/summary；fail-closed 加载。遗留：NCM1 `lexicon` 词典增删、`export/import_from`、规则测试实验室；误判反馈回流与原始内容恢复属 C5；**导入流水线当前不调用广告诊断服务，新书导入不自动识别（后续批次）**。持久化口径已拍板：入库 SQLite（不写 rules.json） |
| P13 | 运行日志 LogsPage `pages.py:7675` | 审计日志级别筛选、导出诊断、打开目录 | 审计事件表 `security_audit_events` / `audit_intents` 已落；**无审计日志浏览页**；`records_page.py` 为元数据操作记录 | **S4（浏览页）/ S2（事件已留痕）** | 审计落库证据见 `test_d6_audit_chain.py`、`test_d6_audit_service.py`。遗留：级别筛选/导出/目录浏览、任务清理连带保留审计证据的界面未做 |
| P14 | 设置 SettingsPage `pages.py:7747` | 配置项、软件备份、清理维护、外观模式入口 | `config.py` 仅隔离路径；`core/backup_storage.py` 接口占位；`core/snapshot_backup.py` F5 本地快照编排；无设置页 | **S3（路径配置 + 备份占位）/ S4（设置项 UI）** | 软件备份（DB+规则+配置不含正文）完整业务未做；并发/保留天数/通知/备份节奏/外观切换无配置项 |

## B. 对话框（D1–D18）

| ID | 旧版位置（NCM1） | 业务职责 | NCM2 落点 | 状态 | 证据 / 遗留 |
|---|---|---|---|---|---|
| D1 | VaultDialog `dialogs.py:52` | 派生密钥加密凭据/解锁会话 | `security/vault.py` + `core/crypto.py`；无解锁对话框 | **S2（服务）/ S4（会话解锁 UI）** | 加解密/锁定状态服务层已备；解锁会话交互未接 |
| D2 | DeviceRelocateDialog `dialogs.py:177` | 新文件批次归位；已入库逐本选择 | 无 | **S4** | 批次/逐本归位选择模式未迁 |
| D3 | BookDetailDialog `dialogs.py:315` | 正文/番外/版本/候选/副本位置只读汇总 | 详情页 `ui/pages/detail_page.py`；`LibraryReader.get_detail` / `HistoryReader`；D8-6 增 `library/preview_service.py` 本地当前版本 TXT 首尾样例只读预览；D8-6-R1 隐私模式预览隐藏脱敏 | **S1（只读详情 + 本地 TXT 首尾样例预览，隐私模式隐藏）** | 证据 `test_library_reader.py`、`test_preview_service.py`、`test_detail_preview_ui.py`。遗留：跨副本位置汇总、番外/正文分组页签、归档包内条目预览按现有数据能力收敛 |
| D4 | ConfirmBookDialog `dialogs.py:381` | 原名/提取字段/候选对照 + 原文预览（`modules/preview.py`：本地路径或归档 ZIP 读开头、多编码识别）+ 拆本/规则入库 | 待整理页内嵌确认/决议；D8-6 落地本地 TXT 开头/结尾样例自动编码识别预览（`preview_service.py`，详情页接入）；**D8-9 待整理页接入同一 `PreviewService` 只读预览面板**，选中条目按 book_id 渲染首尾样例，隐私模式沿用详情页隐藏口径；无归档 ZIP 条目预览、拆本/规则入库对话框 | **S2（对照/决议 + 本地 TXT 预览）/ S4（归档 ZIP 条目预览·拆本·规则入库）** | 候选对照与决议服务层已落地；本地 TXT 首尾样例预览已落地（详情页证据 `test_preview_service.py`、`test_detail_preview_ui.py`；待整理页证据 `test_ui_pending.py` D8-9 用例）；归档包内条目正文预览、手动编码切换、拆本、规则入库未做；D8-9-R1 已修刷新失败旧正文 / 路径残留（异常分支清空预览、清除失效选中，隐私隐藏脱敏） |
| D5 | ArchivePasswordDialog `dialogs.py:948` | 手动输入密码续跑解压/任务 | 无等待密码续跑链路；`credential_entries` 为条目库 | **S4** | 加密包按密码库尝试、错误提示、记住选项未迁 |
| D6 | PasswordEntryDialog `dialogs.py:970` | 密码/备注/来源录入 | Vault 条目服务；无录入表单 | **S2（服务）/ S4（表单）** | 字段校验规则未接 |
| D7 | DeleteBookDialog `dialogs.py:998` | 删除前对象/云端记录提示与确认 | `cloud/delete_service.py` 高风险确认编排 Mock；无删除确认对话框 | **S2（编排 Mock）/ S4（UI 与真实链路）** | 可恢复/不可恢复两类确认框未分；影响清单/云端勾选默认态未接 |
| D8 | NameRuleDialog `dialogs.py:1108` | 规则表单 + 本地样本测试 | 无 | **S4** | 本包正则是否入库全局待确认 |
| D9 | ReidentifyDialog `dialogs.py:1276` | 改前对照，勾选应用识别改动 | 无 | **S4** | 选中/全部/单包三作用域未接 |
| D10 | RegexCleanDialog `dialogs.py:1452` | 正则批量改名/来源，预览后应用 | Writer 仅支持元数据字段写回；无正则批量改名对话框 | **S4** | 本地改名经网关的批量正则链路未迁 |
| D11 | SameBookDialog `dialogs.py:1691` | 分组对照；放入待确认/标记不同书 | 候选决议 `PendingService.resolve_candidate` 单本/单候选；**B1 档 2**：决议不同书同事务激活 `book_distinct_pairs` 生效免查重对，后续查重尊重排除关系；无分组对照视图 | **S2（免查重对决议留痕）/ S4（分组对照）** | 免查重对表 `book_distinct_pairs` 已存在；分组扫描对照属 D11，未授权 |
| D12 | ImportConfirmDialog `dialogs.py:1869` | 批次结果页签（留库/待确认/重复/失败） | 导入结果回看 `ImportResultDialog`（`ui/pages/import_page.py`） | **S1** | 按真实任务结果状态分组，未知状态原样展示；证据 `test_ui_import_d83.py`。遗留：只读/写模式切换条件未涉及 |
| D13 | EditBookDialog `dialogs.py:2127` | 元数据/完结/版本/分类/简介表单；本地/云端状态；服务端改名选项 | Writer `library/writer.py`（title/author/completion/tags/summary/rating）；编辑入口在资料/记录页按准入门禁呈现 | **S1（本地元数据写回闭环）**；服务端改名/MOVE **S4**；`update_seq` 更号 / 来源平台 / 系统派生字段 **S4（未开放编辑）** | 证据 `test_writer_metadata.py`、`test_writer_metadata_edit_loop.py`（D8-7 服务层隔离库 E2E：六字段逐字段回读、多字段同改、系统/派生字段保留、非法越界拒绝、列表详情一致、连续与并发、非白名单剥离）、`test_ui_meta_edit_loop.py`（D8-7 UI 端到端：详情→主窗口回调→落库→重进一致）、`test_ui_import_meta_edit_loop.py`（D8-7-R1 贯通：真实隔离 TXT 经导入链路落库取真实 book_id → 详情入口 → 对话框 → 回调保存六字段 → 重读/列表一致，原文件字节与指纹未变，未触发归档/清洗/版本覆盖/云端；D8-7-R1-R1 补强：走详情页「编辑信息」按钮触发 `edit_requested` 信号 → `_on_edit_detail` 真实建对话框，预览/保存由按钮 clicked 信号触发，不直接构造对话框或直调处理器）；D8-7-R1 复核补强：保存后先退出详情回列表再经 UI 重新进入，详情页界面控件与隔离 SQLite 重读、列表行六字段一致，二次退出重进修改仍在）、`test_writer_batch_scope.py`、`test_writer_batch_task.py`。遗留：`update_seq` 更号（NCM2 `BookRow` 无对应列，未扩 schema）、来源平台表单字段、云端改名选项未接；字符数/章节/大小/版本数/同步状态为文件/版本/云端派生展示，不人工编辑。**最新基线复核（`d7a5ba5`）**：既有贯通用例复跑通过，定向 125 passed、全量 1687 passed / 2 skipped / 0 failed，生产源码与用例未改；见 `stage2d-impl_D8-7-R1-最新基线复核_交付说明.md` |
| D14 | SplitBookDialog `dialogs.py:2293` | 同记录两版本拆成两本独立记录 | 无 | **S4** | 分组重建属破坏性写操作，需授权/审计/回滚保护 |
| D15 | SerialUpdateDialog `dialogs.py:2552` | 新旧版本对比与保留策略（留新/留旧/两版都留） | 版本区只读展示；无留版决策对话框与版本更新链路 | **S4** | 留新/留旧对旧副本处置范围待确认；不静默丢失旧版本 |
| D16 | CompletionScanDialog `dialogs.py:2715` | 结尾判定对照；勾选写入完结/送待处理 | 入库期探测 `ingest/completion.py`；**B1 档 1 只读扫描已迁**：`library/completion_scan_service.py` 经既有任务调度器注册 `completion-scan` handler，三值建议复用 `detect_completion` 口径，NCM1 三类结尾信号（收束语/作者收尾语/末章标题）留痕；结果含建议/信号/证据位置/未知原因，只读不写回；待整理页只读结果列表展示 | **S2（入库探测 + 只读扫描建议）/ S4（勾选回写/送待处理 UI）** | 证据 `test_completion_scan_b1.py`、`test_ui_pending_scan_b1.py`。遗留：勾选后写入已完结、不确定/残缺截断送待处理（`apply_results`/`send_to_pending`）未迁，归档 2 |
| D17 | AccountDialog `pages.py:8263` | 按类型录入 WebDAV/Cloudreve/S3 凭据与角色 | Vault 条目服务；无账户类型切换表单 | **S2（服务）/ S4（表单·后端）** | 类型字段联动未接 |
| D18 | BaiduAccountDialog `pages.py:2800` | 百度 Cookie 凭据录入 | 无 | **S6** | 独立历史例外通道，办公默认禁止；授权态与连通性未联网核实 |

## C. 动作清单（A01–A26）

| ID | 旧版文案 | 业务职责 | NCM2 落点 | 状态 | 证据 / 遗留 |
|---|---|---|---|---|---|
| A01 | rename 批量重命名 | 正则批量改名/来源，预览后应用 | 无（Writer 仅字段写回） | **S4** | 预览先行、可回退的批量正则改名链路未迁 |
| A02 | dedupe 重复检查 | 扫同名主体列疑似重复；只读不合并 | `ingest/dedupe.py` 仅入库期候选标记；无独立扫描入口/分组对照 | **S4**（D11，未授权） | 本地查重办公侧；结果进 D11 分组对照 |
| A03 | complete 标记完成 | 一起改完结状态，只改本地记录 | Writer `completion` 字段写回 | **S1** | 只改隔离库记录；证据 `test_writer_metadata.py`。不排云端上传/MOVE |
| A04 | tail_complete 扫结尾判完结 | 读结尾段判完结，清单勾选写入 | 入库探测 `ingest/completion.py`；B1 档 1 只读后台扫描已接任务中心（`completion_scan_service.py` + `completion-scan` handler） | **S2** | 勾选回写、不确定/残缺截断送待处理未做，归档 2 |
| A05 | archive 本地 ZIP 归档 | 正文压入归档字母包；本地副本到期清理 | `library/archive_service.py`；`core/archive_storage.py` | **S2** | 归档写入/校验/替换已备；压包编排、条目索引、到期清理规则未完整落地；归档成功≠可删原始正文 |
| A06 | clean_sync 自动清洗并同步 | 取回→清洗→重传→替换归档→旧版处置闭环 | `library/clean_service.py` 编排（注入内存 Mock，默认本地事务） | **S2（编排 Mock）** | 证据 `test_d7_e4_clean_service.py`。遗留：真实清洗规则、云端重传/替换归档/旧版处置未接通；触发条件、LocalMode 例外、授权动作范围待拍板，不得擅自确定 |
| A07 | body_review 精洗复核 | 人工对照勾选后写回正本；备份盘写入；旧本记清单 | `library/review_service.py` | **S2（服务持久化）/ S4（复核 UI）** | 证据 `test_d7_e4r1_1_review_persist_redact.py`、`test_d7_e4r1_review_service.py`。遗留：人工复核界面、备份盘写入、旧本自动删除未接 |
| A08 | classify 识别分类 | 正文标签行+文件名认分类，回填标签 | Writer `tags` 字段；`library/tags.py` 解析归一 | **S2** | 标签解析/归一已备；正文识别分类回填链路未完整 |
| A09 | intro_preview 重刷简介预览 | 重抽简介对照，只预览不回填 | 无 | **S4** | 简介重抽服务未迁 |
| A10 | open 打开目录 | 打开本地资料目录 | 详情页「打开原文档 / 打开所在目录」经 `PreviewService.local_path` + `PathGuard` 复核后系统默认程序打开；隐私模式禁用外部打开；路径守卫 `core/path_guard.py` 已备 | **S1（本地当前版本文件 / 所在目录）/ S4（归档条目解包、云端副本下载打开）** | 证据 `test_detail_preview_ui.py` S-1 用例（含返回 False / 抛异常脱敏提示三例）；无写库、不触云端；归档包内条目与云端副本打开分支后置 |
| A11 | csv 导出 CSV | 导出当前清单为 CSV | 无 | **S4** | 选保存位置、脱敏导出未做 |
| A12 | json 导出 JSON | 导出当前清单为 JSON | 无 | **S4** | 同上 |
| A13 | trash 移入最近删除 | 选中进回收站，可恢复 | 无 | **S4** | 非直接删；可恢复类确认框未接 |
| A14 | upload_selected 上传选中到主网盘 | 选中上传；已校验跳过；默认不覆盖 | `cloud/upload_service.py` Mock 编排；`CLOUD_UPLOAD` 未开放 | **S2（编排 Mock）/ S6（真实传输）** | 证据 `test_d7_e2_upload_service.py`。真实 HTTP 未接；居家授权、对象范围、审计未接 |
| A15 | upload_pending 上传全部待上传 | 所有待上传项入队列 | 同上，Mock | **S2（编排 Mock）/ S6（真实传输）** | 与 A14 对象区分、全量规模未做 |
| A16 | backup_mirror 同步备份盘 | 主盘已校验正本补缺到备份盘；只补缺不重传已有 | 无对应服务 | **S4** | 备份盘补缺跟随规则待 05 专题 |
| A17 | reidentify 按文件名识别 | 改前对照，勾哪本改哪本 | 无 | **S4** | 三作用域未接 |
| A18 | device_sync 同步/归位设备共享 | 新文件批次归位；已入库逐本选择 | 无 `devicesync` 对应物 | **S4** | 失败回滚待确认 |
| A19 | device_quarantine 清空已判重区 | 清理设备共享判重留档重复文件 | 无 | **S4** | 临时目录/判重留档/到期副本/正式归档 ZIP 分类清理未接 |
| A20 | stale_cleanup 处理旧名副本 | 云端旧名对象挪 `_旧版/书名` 留档（不删）；台账去重 | 无；`CLOUD_MOVE` 未开放 | **S4** | 只留档不删；居家云端 MOVE |
| A21 | mobile 导出手机脚本 | 导出 Scriptable 脚本到 Mobile 目录 | 无 | **S4** | 本地生成不上传；随索引发布居家 |
| A22 | publish 发布目录 | 生成索引 JSONL.GZ + HTML，依次传网盘；不改正文 | 无 `publish`/`opds`/`library_index` 对应物 | **S4** | 本地生成阶段与云端发布拆分未做 |
| A23 | bulk_delivery 整库大批量投递 | 本地硬链接拼「已完结/未完结/完结未知/A-Z」目录树，robocopy 多线程复制进 Cloudreve 挂载盘，客户端队列自行上传；传后 `reconcile()` 只读 PROPFIND 比对大小登记已校验 | 无对应服务；云端批量投递/目录树编排未迁 | **S4** | 高风险云端批量动作；依赖 05 真实传输 + 闸门生产接入 + 对账引擎；前置未满足前不排入本地批次 |
| A24 | legacyfix 旧版遗留名修正 | 扫描口径不符的「（番外）」旧文件名，先出改动清单，确认后网盘 MOVE → 本地改名 → 更新台账文件名/路径 | 无对应扫描/修正服务 | **S4** | 属云端 MOVE + 本地改名 + 台账回写，破坏性/远端动作，需授权 + 审计 + 回滚保护；与 A20 stale_cleanup 同类后置 |
| A25 | clean_loop 广告清洗闭环 | 规则动态录入/停用（关键词/短语/正则，记录来源/时间/版本/范围/误判反馈）→ 已入库资料按选单只读重扫 → 清洗预览对照 → 逐本/批次确认 → 单本及批量清洗 → 原始内容保护与恢复 | P1-B 只读诊断骨架（`rules/constants/engine/adlexicon/ad_diagnosis/suggestion/service`）；C1 落地规则词库持久化与管理（`rules/rule_store.py` + `RulesLibraryPage`）；`library/clean_service.py`、`library/review_service.py` 编排与复核骨架（内存 Mock） | **C1 S1（规则持久化、管理、范围过滤与装配接通已迁）/ C2–C5 S4（闭环主体）/ S2（诊断与服务骨架）** | 闭环五子项（C1 规则管理 / C2 旧资料重扫 / C3 预览确认 / C4 单本·批量清洗 / C5 保护恢复）见 `roadmap-p2-scope_广告清洗闭环需求纳入矩阵登记回执.md` §1；C1-R1 已接通真实装配链路：诊断预览页复用同一持久化词库，范围字段参与部位诊断；复用 P1-B 诊断上下文与完整规则摘要，不另造诊断系统；扫描只读、预览确认后才写回；规则持久化口径已定（入库 SQLite）；依赖 04 闸门 + 07 版本身份，批量清洗与恢复后置，不提前到 P2；**导入流水线当前不触发广告诊断，新书自动识别未在本批实现**；**简介前缀站点元信息剥离（P2 已迁·只读诊断）**：NCM1 `adclean._PREFIX_PATTERNS` 15 条规则 + `strip_meta_prefix` 已迁入 `rules/ad_diagnosis.py`，接入 `diagnose_summary` 只读简介诊断链路，`changed` 短路纳入前缀是否被剥；纯识别/建议层，不写库/不写文件/不触云端；入库写路径 `ingest/clean.py:clean_summary` 不在本批剥前缀，简介写回清洗随 C2–C5 后置；详见 `roadmap-p2-impl_简介前缀剥离_交付台账.md` |
| A26 | tag_recovery 历史标题标签恢复 | 历史标题规范化中被剥的括号标签（早期需求举例的 CP 向/H1/缓读/高效文/重填文等仅为历史需求示例，**不是完整词表，也不是本次真实数据调查的搜索条件**；完整信息类别以 R6 真实历史数据反向调查为依据，不预设完整词表、不以示例词限制候选发现，所有歧义内容仍需人工确认），从原始文件名/归档旧名/历史备份只读找回，关联到具体书籍，出对照预览（标签置简介首行，原简介完整保留，书名作者不动），人工确认后受控回填，留痕可撤销 | **R1-R3 生产只读已落地**：`library/tag_recovery_service.py` 读真实 `BookFileRow.original_name` 抽取候选、关联真实 `book_id/file_id`、按版本身份核对归属（current/historical/unverified）、词表命中/未命中分桶，产出单本与批次只读预览；`TagRecoveryPreview` 区分 `candidates`（全部明细）与 `preview_tags`（仅 current 且非歧义、可进入当前简介），历史版/待核实/歧义候选留明细不进拟恢复简介；版本身份匹配指纹优先：双方 SHA 都在时以 SHA 一致为准，路径相同不能覆盖指纹冲突，仅一方缺 SHA 才降级路径匹配；`library/models.py` 追加只读数据结构；生产服务隔离测试 `test_tag_recovery_service.py` 21 例（真实装配 `Database` + 隔离 SQLite，非测试模拟函数）。**R2 已落地**：只读预览 UI 页 `ui/pages/tag_recovery_page.py` 接入真实服务，单本/批次浏览、四类候选分桶展示、明细字段（原始文件名/文件来源/file_id/版本归属/分类/歧义原因/确认状态）、内存排除并刷新预览、批次异常隔离，页面标注“尚未写入资料库”，勾选不写库；主窗口按是否注入服务条件挂导航。**R2-R1 复核修复**：预览页原简介、拟恢复简介、标签列表展示文本统一走现有 `_mask()` 脱敏（复用 `redact_extended` + `PresentationController` 真实行为，脱敏不反写业务对象/库内数据）；勾选/取消勾选后标签列表与拟恢复简介同源同步刷新；隐私开关切换不改库内记录、不增 `MetadataOpRecord`；历史版/待核实/歧义不可勾选约束不变。**R2-R2 复核修复**：“清空”按钮同时清空书名/作者/拟恢复标签及原简介、拟恢复简介、候选表、资料列表、统计与状态，并清空 `_entries`/`_excluded`/`_current_id` 内存状态；清空不写库、不产生 `MetadataOpRecord`，隐私开/关结果一致。**R3 受控回填 / 撤销编排（服务层，先隔离验证）**：新增 `library/tag_recovery_writer.py` 的 `TagRecoveryWriter`，复用既有 `ProtectedOperationEntry`（授权/审计/屏障/批次上下文/分发）、`MetadataGateway`（事务/乐观并发/白名单兜底/前后快照/撤销冲突检测）、`MetadataOpRecord`（留痕/可撤销标记/撤销留痕）与 `LibraryWriter` 通用撤销；写入前二次只读核对（关联有效、版本归属符合预览、原简介快照一致、标签仍属允许集合、并发快照无冲突），标签置简介首行、原简介逐字节保留，只改 `summary`，不动 `title/author/tags/original_name`；历史版/待核实/歧义/未核实候选拒绝回填，排除项不写入；单本/批量逐本独立结果，`scope` 白名单闸门，部分成功不显整批成功，失败不自动重试；撤销仅恢复本次修改的简介，后续被改则拒绝覆盖。`models.py` 追加 `OP_TAG_RECOVERY`；隔离测试 `test_tag_recovery_writer.py` 37 例真实生产链路。**R3-R1 复核修复**：单本回填强制绑定已确认预览快照 `RecoverySnapshot(book_id, original_summary, updated_at, allowed_tags)`——调用方先 `prepare` 取预览、`capture` 生成快照再随回填传入；快照缺失 / 缺原简介 / 缺更新时间 / 时间格式无效 / book_id 不一致即 fail-closed 拒绝、不留痕，不回退用当前库内容冒充快照、不重新预览覆盖；当前简介与快照原简介、当前 `updated_at` 与快照逐项比对，候选仍属 current 非歧义，所选标签同时落在实时与快照允许集合内；批量 `scope` 每本条目为快照对象，绑定原简介 / 时间 / book_id / 允许候选集合，不只验 book_id；事务内乐观并发检查保留不弱化。**R3-R2 复核修复**：预览对象 `TagRecoveryPreview` 自带预览时 `updated_at`（同会话读取 BookRow 取得，不再预览后单独查库补填）；`capture(preview)` 只从该预览对象构造快照、不重新查库，预览失败 / ID 无效 / 缺更新时间返回 `None`，全部字段来自同一份预览；回填二次校验与网关乐观并发检查不变，批量各本时间来自各自预览不交叉。**R4 UI 接入**：受控回填 / 撤销服务接入既有 `tag_recovery_page.py`，单本 / 批量标签选择、回填前原简介与回填后完整差异预览、明确确认后受控回填；快照由当前内存预览经 `capture` 生成、确认后不重新预览替代，批量每本独立快照不统一补库时间；结果表逐本展示成功 / 跳过 / 冲突 / 拒绝 / 失败，部分成功不显整批成功、失败不自动重试；历史记录区展示时间 / 资料 / 修改前简介 / 状态 / 可撤销，撤销仅调 `writer.undo`，遇后续修改拒绝覆盖；writer 未装配或准入不可用时按钮禁用并提示，不显示虚假成功；`main_window.py` 增 `tag_recovery_writer` 参数传页，`app.py` 复用既有 entry / LibraryWriter / 授权骨架构造 writer。R4 UI 隔离测试 `test_tag_recovery_ui.py` 35 例（真实装配页面 + Writer + Service + Entry + 隔离 SQLite）。**R4-R1 复核修复**：回填 / 撤销入口准入 fail-closed——仅 Writer 已装配且准入明确 `enabled` 才启用按钮；`unavailable`（闸门未装配）/ `disabled`（受控或决策不可取得）/ `hidden`（拒绝）一律禁用（hidden 隐藏入口），处理函数保留执行前准入复核，不只依赖按钮 enabled；不把 unavailable 当允许，不经 isolated_test/legacy 绕过。R4-R1 新增 UI 隔离测试 10 例，UI 合计 45 例。**R5 归档旧名 / 历史备份来源只读调查**：已核实源码层存在 NCM1 归档包内索引（真源，存 book_id/title/author/files: file_id/inner_name/size/sha256/is_current）、外部 archive_index.json 缓存（可由包内索引重建）、`software_backup_*.zip` 整库软件备份、`library-*-before-title.db` 规范化前快照；跨库 book_id/file_id 不等，回连 sha256 优先（双方齐备不一致判指纹冲突归 unverified，路径/文件名/题名/作者不得覆盖；仅一方缺 SHA 且路径完全一致才降级路径匹配），题名/作者仅作辅助核对线索、不覆盖 SHA 冲突，沿用现有指纹匹配与版本归属口径。真实归档 ZIP、备份与旧库在本环境不可达，归档旧名 / 备份来源的留存比例与跨库回连成功率未实测；R5 未接入上述来源、未新增业务代码，恢复率五桶（原始文件名/归档旧名/历史备份/多源交叉/冲突或无法确认）当前不可测量，候选数与词表命中数不计入成功恢复。**R6 真实历史来源只读取证**：在本机对 NCM1 当前库 / 归档 ZIP 及包内与外部索引 / 库快照 / 历史版本台账 CSV / 改名记录做只读核验——books 47261（未删 45212）、files 51760、归档 ZIP 341 个约 15.84 GB、索引 42148 条目/42605 文件、版本台账 2762 条；原始文件名含括号 40898 本（书级），快照与当前库 title 变化 0，规范化前原始信息只留存在原始文件名与归档条目；信息类别按真实分布反向归纳为题材/关系/文风/设定/状态/来源引流/属性描述/简介噪声/原名说明/噪声十类，非预设词表；跨库回连沿用 R5-R1 指纹优先口径。本机 NCM2 本地库为空，NCM1↔NCM2 关联成功率、SHA 冲突比例在本机不可计算；候选发现 40898 本、人工确认 0、受控回填成功 0，本轮未回填、未宣称恢复正式资料。详见调查报告 §10.18。**R7 归档 / 备份来源只读取证与接入准备**：本机只读核验 341 个归档 ZIP（合计约 15.84 GiB）341/341 可打开、0 损坏；台账 2,762 条分层为 L5 674 / L3 1,969 / L1 119，L5 流读 674 条正文 SHA 全部与包内索引一致、0 冲突，去重 488 本；备份侧 12-09 快照 title/author 差异 0、`original_name` 保留带括号原名，两侧 `changes` 表均 0（无标题变更流水），6 个整库备份 5 可读 1 损坏、3 个 staging 库只读打开失败；归档条目↔当前库指纹一致 475、当前库无对应 13（10 已删）、0 冲突、0 路径降级；NCM1→NCM2 关联率因 NCM2 空库不可计算。接入方案复用 R1–R4 候选提取 / 预览 / 人工确认 / 受控回填 / 撤销 / 准入闸门，新增归档索引 / 台账 / 备份只读来源层与 `evidence` 来源标识，多源一致提可信度仍须人工确认、多源冲突单独展示；本轮不改 `src/ncm2/`、未接入生产、未回填。详见调查报告 §10.19。**R8 归档 / 备份来源接入候选服务**：把 R7 已核验的归档 ZIP 包内索引、历史台账 CSV、备份库 `original_name`、`user-titles` 旧→新映射、`name-gap/bracket-rename/name-align` 改名记录接入现有 `TagRecoveryService`；新增 `library/legacy_sources.py` 内存只读读取器（不新增 ORM 表 / 中间持久化库，ZIP 流式按需读索引、备份 SQLite `mode=ro` 只读、CSV/JSON 只读解析，解析错误收集不静默丢弃、重复条目显式检出），`models.py` 追加 `SRC_*` 来源 / `MATCH_*` 依据 / `LEVEL_L1..L5` 层级常量与 `TagCandidate` 五个证据字段；服务层 `_match_legacy` 沿用指纹优先口径（双方 SHA 非空一致→指纹一致，不一致→指纹冲突且路径/题名/作者不得覆盖；一方缺 SHA 且路径完全一致才路径降级；仅题名相同为辅助；其余未关联），`_legacy_version` 冲突→待核实、旧版→历史版、指纹/路径降级一致→当前版；冲突/未关联/历史版/歧义候选留明细不进拟恢复简介，多源冲突分别留证不自动择一；UI 候选表扩为 12 列，新增记录 ID / 关联依据 / 层级 / 指纹四列与来源、依据映射。`imported.json` 无 book_id 属弱关联，不提供读取器、不作可靠关联。本轮落地只读读取服务、服务层可选证据装配点与 UI 证据明细展示；应用装配层尚未把真实外部文件注入 service（`legacy_records` 默认为空，现有库内候选链路行为不变），真实来源接线待 NCM2 具备可隔离访问副本后再接；未回填、未连云端 / 缤纷 S3、未开放生产写入。隔离测试 14 例覆盖损坏归档 / 缺索引 / 重复条目 / SHA 冲突 / 路径降级 / 多源一致与冲突 / 历史版隔离 / 未关联 / 只读无写入。详见调查报告 §10.20。**R8-R1 复核整改**：归档条目当前版资格收紧为必须 L5 正文核验 + 指纹一致，L4/L3/L1/空层级/路径降级/题名辅助即使索引 SHA 相同也归待核实，索引 SHA 字段本身不算 L5 核验凭据；历史台账 CSV 强制 `is_current=False` 归历史来源，同 SHA 也不挂当前版；候选表按当前版可预览 / 历史版本 / 指纹冲突 / 证据不足四组单列，未关联记录剥离本书候选进独立未关联分组（`book_id=""`），冲突双方证据分别展示不合并；明细保留来源定位（包名 / 文件名 / CSV 行号 / JSON 位置）、记录 ID、原始名、依据、层级、指纹并继续脱敏；分组仅展示整理，不加回填 / 自动合并。R8 隔离 17 例、UI 49 例，定向 130、全量 1591 passed / 2 skipped / 0 failed（Linux）；Windows 本轮未复跑，不以 Linux 冒充 Windows。详见调查报告 §10.21。**R8-R2 复核整改**：L5 新增 `ArchiveL5Proof` 凭据结构（归档包身份 / 条目身份 / 索引 SHA / 正文回算 SHA / 核验结果），归档当前版准入须凭据有效 + 身份对应 + 正文==索引 + 记录指纹==索引 + 指纹一致，`level` 字段单独不可信；身份不符 / 指纹不符 / 核验失败均待核实；R7 674 条结果未形成稳定身份映射接入，保持 unverified 不宣称复用；候选表补「来源定位」列，与未关联表一致语义并走脱敏。R8 隔离 22 例、UI 49 例，定向 135、全量 1596 passed / 2 skipped / 0 failed（Linux）；Windows 本轮未复跑。详见调查报告 §10.22。**R8-R2-R1 复核整改**：L5 凭据不再由调用方手工构造自证——新增核验器密封值（私有令牌参与 SHA256，`hmac.compare_digest` 比对），可信凭据只能由受控核验器 `ArchiveL5Verifier` 实际打开 ZIP 条目、唯一定位、流式读正文、实时回算 SHA256 并与索引比对后生成；手工 `verified=True` 对象密封为空不予采信。服务层闸门：密封有效 + 归档包身份一致（拒绝跨包移植）+ 条目身份对应 + 正文==索引 + 记录指纹==索引；归档记录新增 `archive_id`。包不可读 / 条目缺失或重复 / 损坏 / SHA 不符 / 身份不明 / 跨包移植均不出凭据。R7 674 条仍待稳定身份映射接入，保持 unverified。R8 隔离 26 例、UI 49 例，定向 139、全量 1600 passed / 2 skipped / 0 failed（Linux）；Windows 本轮未复跑。详见调查报告 §10.23。**R8-R2-R1-R1 复核整改**：废除公开源码固定密钥 / 可导入密封函数的伪密封方案，不再换另一个硬编码密钥；L5 凭据改为进程内 fail-closed 签发边界——外部手工构造对象签发标记为假不采信，唯一可信路径是受控核验器同一调用链实际开包流读、回算 SHA 后在模块内部签发，边界如实标注不防御已拥有本机代码执行权限的恶意进程。归档包身份改用整包流式 SHA256（非文件名），同名不同内容包身份必不同，凭据不可跨包移植，归档核验后被替换则旧凭据失效。R8 隔离 29 例、UI 49 例，定向 142、全量 1603 passed / 2 skipped / 0 failed（Linux）；Windows 本轮未复跑。详见调查报告 §10.24。**R8-R2-R1-R1-R1 复核整改**：核验器消除“先算包身份、后打开读取”的替换窗口——`ArchiveL5Verifier` 在同一文件句柄上先分块流式读完整包算包身份 SHA，再 seek 回首字节交 zipfile 解析同一份内容，句柄绑定当时 inode，无法证明身份一致不出凭据；服务层 L5 最终闸门凭归档实际路径重算当前磁盘 SHA256，与凭据 / 记录包身份三方一致才放行，路径缺失 / 不可读 / 身份不一致一律 fail-closed，不把内存缓存旧 SHA 当当前身份；复用既有 `path` 字段未扩大数据模型。R8 隔离 32 例、UI 49 例，定向 145、全量 1606 passed / 2 skipped / 0 failed（Linux）；Windows 本轮未复跑。详见调查报告 §10.25。**本轮仍为隔离 SQLite 验证，生产写入放行未开通**。**未实现**：生产环境写入放行、归档旧名/备份来源到 service 的应用装配接线与真实接通（R8 仅落地服务层只读读取器 / 可选装配点 / 证据明细展示，真实外部文件尚未注入）；民间写法一律人工确认，词表不自动定性。既有 `writer.py` + `metadata_gateway.py` 预览/留痕/撤销骨架已被 R3 编排复用，生产放行未开通 | **S2+（R1-R3 服务层只读候选提取/关联/预览 + R2 只读预览 UI + R3 服务层受控回填/撤销编排 + R4 回填/撤销 UI 接入已落地并装配隔离测试；未写回真实库、生产放行未开通）** | 调查报告 `roadmap-tag-recovery_历史标题标签恢复_只读调查报告.md` §10；本机最稳定来源为 `original_name`，归档旧名/备份为待核实来源；9 种括号（〈〉标签括号、《》书名号）；歧义括号不自动提取；与 A25 广告闭环相互独立，不共用回填链路；依赖批次 B 写回骨架 + 07 版本身份 + 04 闸门；正式库/归档/备份本轮不可达，真实恢复率未实测；R1-R2 不回填、不写正式库、不连云端，R2 预览 UI 仅内存选择、不落库；历史调查批次（§1.4/§7）10 例测试为自包含模拟，与本轮生产服务测试分开 |

## D. 右键菜单 / 抽屉 / 托盘 / 隐藏入口（H01–H16）

| ID | 旧版位置 | 业务职责 | NCM2 落点 | 状态 | 证据 / 遗留 |
|---|---|---|---|---|---|
| H01 | 行右键·分级打星 `pages.py:1524` | 改 `books.rating` | Writer `rating` 字段写回；星级枚举 0/2/3（1 为程序定级标记） | **S1** | 证据 `test_writer_metadata.py`、`test_writer_metadata_edit_loop.py`。星级不授云端/删除/覆盖/迁移/清理/自动同步权限 |
| H02 | 行右键·自动清洗并同步（N 本） | 同 A06 | 同 A06 | **S2** | 同 A06 |
| H03 | 行右键·精洗复核（N 本） | 同 A07 | 同 A07 | **S2** | 同 A07 |
| H04 | 列头右键·列显隐/恢复默认/筛选此列 `library_widgets.py:444-463` | 表格视觉布局与筛选 | 资料页列显隐/列序/列宽持久化（`core/ui_state.py`） | **S1** | 证据 `test_ui_library_d82.py`。遗留：恢复默认、筛选此列未铺 |
| H05 | 待整理右键/更多菜单 `pages.py:6153-6174` | 待整理各动作 | 待整理页确认/决议按钮；其余动作未接 | **S2** | 识别三作用域统一入口未做 |
| H06 | 待整理"更多…"下拉 `pages.py:5294-5298` | 与 H05 重合 | 待收敛唯一主入口 | **S4** | 同一动作唯一入口未落地 |
| H07 | 托盘右键（显示主窗/退出） | 托盘恢复/退出 | 无托盘；`context.py` 生命周期骨架 | **S4** | 退出路径纳入全局退出 |
| H08 | "更多操作"抽屉（17 可拖拽+自定义排序）`library_widgets.py:694` | 低频动作收纳与顺序定制 | 无抽屉 | **S4** | 顺序/显隐持久化保留待做 |
| H09 | 状态栏"发布目录"按钮 `main_window.py:173-181` | 同 A22 | 无 | **S4** | 不再仅弱提示 |
| H10 | 双击行（主表/待整理表） | 打开编辑/逐本确认 | 资料/待整理行切入详情/确认；编辑表单未完整 | **S2** | 保留双击 + 显式按钮 |
| H11 | 表格 Ctrl+A | 全选当前筛选结果 | 无选择辅助 | **S4** | 选择范围待接 |
| H12 | 拖拽列头 | 换视觉列顺序 | 列序拖拽持久化已备 | **S1** | 逻辑列号不变；证据 `test_ui_library_d82.py` |
| H13 | 密码库表格内部拖拽排序 `pages.py:7135-7140` | 整块调整试密码顺序 | 无 | **S4** | — |
| H14 | 启动后定时检查 `main_window.py:223-229` | 后台 tick 检查待确认/版本更新/规则同步 | 无定时任务 | **S5** | 是否自动触发云端动作待核实（P0）；只读检查优先 |
| H15 | 监控目录自动导入 | 后台 watcher 自动落盘触发 | 单次监控目录扫描纯逻辑已落地（UV-6 A1，隔离内 PASS/CLOSED：枚举/大小稳定/历史指纹去重/活动任务去重/可读性/候选登记）；无常驻 watcher | **S5** | 常驻目录监听 / 自动落盘触发未迁入；是否夹带云端触发待核实（P0）；本地链路优先。归档台账 `stage2d-impl_NCM2-UV-6-A1A2_迁移状态归档台账.md` |
| H16 | 工厂函数确认/输入框 `dialogs.py:1073/1091` | 通用确认/输入 | `ui/dialogs.py` 基础组件 | **S3** | 实际形态待实测收敛 |

## E. 后台行为（B01–B06）

| ID | 后台行为 | 旧版来源（事实） | NCM2 落点 | 状态 | 遗留 / 待确认 |
|---|---|---|---|---|---|
| B01 | 启动恢复中断任务 | `AppContext.start_services()` 恢复中断、启动 TaskCenter | `tasks/recovery.py` 恢复 reconcile/待复核；`tasks/recovery_recheck.py` | **S2** | 恢复机制已备；模式/授权复查与类别约束待接；办公启动不得自动恢复常规云端任务 |
| B02 | 定时检查弹窗 | `main_window.py:223-229` 两秒 tick | 无定时任务 | **S5** | 只读检查优先；不得由定时检查自动排云端写 |
| B03 | 失败自动重试 | TaskCenter 失败重试入队 | 调度器/状态机已备；单任务 `retry_failed` 与人工触发批量逐条重试编排 `retry_many` 已落地（UV-6 A2，隔离内 PASS/CLOSED）；自动重试调度器未接 | **S2** | 批量编排逐条走既有单任务门禁，结果区分 success/failed/skipped，单项异常隔离、失败原因经 `redact()` 脱敏；定版类批量合并链路未迁入（挂账，`merged_tasks/merged_books` 恒 0）。云端任务重试遵守同步规则与确认；临时授权重试须重新验证授权；是否自动/是否重新授权待确认（P1）。归档台账 `stage2d-impl_NCM2-UV-6-A1A2_迁移状态归档台账.md` |
| B04 | 监控目录触发导入 | watcher 监控目录自动落盘 | 单次扫描纯逻辑已落地（UV-6 A1，隔离内）；无常驻 watcher | **S5** | 本地链路；不夹带云端上传；是否触发云端动作待核实；常驻监听 / 自动落盘触发未迁入 |
| B05 | 退出处理 | `AppContext.shutdown()` 停 watcher/任务中心、锁库关连接 | `context.py` 生命周期；无 watcher | **S3** | 退出时中断任务留痕，重启走 B01；半成品与台账一致性待确认（P1） |
| B06 | 任务续跑（等待密码/确认） | 等待密码/确认任务续跑（D5、任务中心） | 无续跑授权继承链路 | **S4** | 临时授权任务续跑必须重新验证授权有效性与范围，不继承已失效授权；继承规则待确认（P0） |

## F. 台账表映射（旧版 16 表 → 新版落点）

| 旧版表 | 旧版类 | NCM2 落点（`library/orm.py` / `tasks/models.py` / `db/base.py`） | 状态 | 遗留备注 |
|---|---|---|---|---|
| `schema_meta` | SchemaMeta | `db/base.py` `SchemaMeta` + schema 版本元数据（`schema_version` 14） | **S1** | 迁移框架（备份/中断恢复/校验/回滚/报告）仍待 02 专题 |
| `vault_meta` | VaultMeta | `vault_meta`（`VaultMetaRow`） | **S1** | 模式/迭代/盐/锁定状态随 Vault 服务落地 |
| `password_entries` | PasswordEntry | `credential_entries`（`CredentialEntryRow`，PBKDF2+Fernet 加密） | **S1** | 试密码顺序、条目排序/置顶 UI 未接 |
| `accounts` | Account | 无独立云端账户表；`credential_entries` 通用凭据化 | **S4** | 主盘/备份盘角色、后端类型、连接探测未建模 |
| `baidu_accounts` | BaiduAccount | 无 | **S6** | 百度独立通道，未迁入 |
| `books` | Book | `books`（`BookRow`） | **S1** | 字段以 `orm.py:81–104` 为准；FTS 检索未建 |
| `book_contents` | BookContent | 无 | **S4** | 正文/番外分册分组模型未迁 |
| `book_files` | BookFile | `book_files`（`BookFileRow`） | **S1** | 版本标识/解析状态随 `book_versions` 补齐 |
| `file_locations` | FileLocation | `remote_identity_links`（`RemoteIdentityLinkRow`）身份关联留痕 | **S2** | kind/state/upload_state 三态完整位置关系未建模；当前仅已关联/未知/link_state 透传，不代表云端实际到位 |
| `book_archive_marks` | ArchiveMark | `book_archive_entries`（`ArchiveEntryRow`） | **S1** | 归档条目索引镜像；浏览页已接（D8-5 R1），回刷条目预览/暂存清理未接 |
| `book_distinct_pairs` | BookDistinctPair | `book_distinct_pairs`（`DistinctPairRow`） | **S1** | 查重排除口径随 D11 分组对照完善 |
| `candidates` | Candidate | `candidates`（`CandidateRow`） | **S1** | 多来源候选与置信度展示随待整理页 |
| `tasks` | TaskRecord | `tasks` / `task_events` / `task_logs` / `task_results`（`tasks/models.py`） | **S1** | 类别/模式/拦截事件字段待补；分组视图未铺 |
| `logs` | LogRecord | `security_audit_events` + `audit_intents` + `metadata_op_records` | **S2** | 独立审计日志浏览/导出/保留策略未接；敏感脱敏已在服务层 |
| `changes` | ChangeRecord | 无 | **S4** | 外部变更采集链路是否启用待核实 |
| `purge_queue` | PurgeQueue | 无 | **S4** | 持久化→数据层、调度→任务层、删除决策→业务工作流三层未拆 |

> NCM2 额外表（非 NCM1 直接对应，属安全/任务编排）：`auth_grants`、`auth_grant_objects`、`confirm_credentials`、`book_versions`、`mode_state`、`upload_tasks`、`delete_tasks`、`credential_migration_runs`、`clean_tasks`、`review_tasks`、`review_items`、`metadata_op_records`。

## G. 业务模块域映射（`modules/` 56 模块 → NCM2 归属）

| 旧版域 | 旧版模块（NCM1） | NCM2 归属 | 状态 |
|---|---|---|---|
| 账户/云端后端 | `accounts.py` `webdav.py` `s3.py` `cloudreve_api.py` `cloudreve_mount.py` `baidu_auth.py` `baidu_pan.py` `baidu_share.py` | `cloud/` 适配器抽象（base/cloudreve/s3）；传输为内存 Mock；百度无 | **S2（抽象+Mock）/ S4（真实后端）/ S6（百度）** |
| 上传/版本/对账 | `upload.py` `version_update.py` `reconcile.py` `consistency.py` `sync_audit.py` `backup_mirror.py` `sysbackup.py` | `cloud/upload_service.py` `cloud/reconcile.py` `cloud/read_service.py`；版本留痕 `ingest/versioning.py` `library/identity.py`；软件备份 `core/snapshot_backup.py` `core/backup_storage.py` | **S2（Mock 编排/本地快照）**；真实上传核验、备份盘补缺、三方对账、同步体检、sysbackup 完整业务 **S4** |
| 导入/识别/清洗 | `importer.py` `pipeline.py` `identify.py` `library.py` `library_index.py` `body_clean.py` `intro_clean.py` `adclean.py` `adlexicon.py` `titleclean.py` `byline.py` `mojibake.py` `rating_scan.py` `completion_scan.py` `dedupe.py` `dup_scan.py` | `library/ingest/`（service/pipeline/metadata/normalize/encoding/clean/completion/dedupe/versioning）；`library/reader.py` `pending_service.py` `clean_service.py` `review_service.py` | **S1**：导入流水线、入库元数据提取、编码回收、候选标记、完结探测、版本留痕；**S2**：基础清洗骨架、标签解析、识别归一；**S4**：完整广告规则/夹心片段判定、简介重抽、书名建议、署名提取、乱码文件名补救完善、分级打星扫描、查重分组对照 |
| 归档/打包 | `archive.py` `archiver.py` `merge.py` `merger.py` | `library/archive_service.py`、`library/archive_probe.py`、`ui/pages/archive_page.py`；`ingest/archive/zip_extractor.py`；`core/archive_storage.py` | **S1**：归档条目只读浏览/版本历史/按需只读核验（R1）；**S2**：归档写入/校验/替换留痕；**S4**：合并编排、成品库 A-Z 分包打包、到期清理规则 |
| 标签/规则/密码 | `tagging.py` `rules.py` `passwords.py` `source_platform.py` `naming.py` `ad_gen.py` | `library/tags.py`；`security/vault.py`；`ingest/normalize.py` 平台别名归一 | **S2**：标签结构、凭据加密、平台别名；**S4**：规则词库持久化、规则启停/优先级/导入导出、广告规则生成、命名规范、规则测试实验室 |
| 发布/产物 | `mobile_script.py` `opds.py` `publish.py` `preview.py` | 无 | **S4** |
| 删除/待删 | `purge_queue.py` | 无独立工作流；`cloud/delete_service.py` Mock | **S4**（本地删除/回收站/待删队列）/ **S2**（云端删除编排 Mock） |
| 设备同步 | `devicesync.py` | 无 | **S4** |

## H. 基础层已具备、直接复用的能力（不重复实现）

| 能力 | NCM2 落点 | 复用于 | 状态 |
|---|---|---|---|
| 隔离库连接/会话/事务/版本元数据 | `db/database.py`、`db/base.py` | 02 台账模型 | **S1** |
| 路径守卫（边界/穿越/符号链接/重解析点） | `core/path_guard.py` | 所有本地路径操作 | **S1** |
| 原始字节 SHA256 | `core/hash_service.py` | 版本留痕/核验/归档校验 | **S1** |
| 受控本地读写/复制/改名/删除/覆盖替换 | `core/local_gateway.py`、`core/metadata_gateway.py` | 业务文件读写 | **S1** |
| 归档暂存/回读/校验/安全替换 | `core/archive_storage.py` | 归档链路 | **S1** |
| 统一执行入口 + 许可签发/验真/消费/撤销 | `security/entry_point.py` 等 | 05/06/07 受保护副作用 | **S1** |
| 任务登记/状态机/调度/并发/互斥/取消/恢复 | `tasks/` 全模块 | 全部后台业务 handler | **S1** |
| 执行结局分类（成功/拒绝/失败/不确定） | `security/result.py` | 任务结果与业务结果 | **S1** |
| 备份入口协议 | `core/backup_storage.py` | sysbackup 专用备份实现 | **S3（占位）** |
| 本地数据快照备份/恢复/发布回滚 | `core/snapshot_backup.py` | F5 数据快照保护 | **S2** |

## I. 待确认事项（不补全事实，待项目负责人拍板）

- 规则持久化口径：**已拍板入库 SQLite**（C1 `ad_rules` 表，不写 `rules.json`）；规则变更与旧版手机 Scriptable 脚本的联动归属仍挂账（NCM1 `on_changed` 回调，NCM2 本批未接）。
- 批量选择作用域（选中 / 全部 / 单包）与既有 Writer 批次 scope、删除队列作用域口径统一。
- LocalMode 例外与办公/居家授权动作范围；临时授权绑定对象/操作/目标/范围/有效期/次数/哈希模型（挂账①）。
- watcher 监控目录、定时检查是否夹带云端触发；任务续跑授权继承规则。
- 外部变更 `changes` 采集是否启用；FTS 全文检索是否按旧版拼音键思路重建。
- 未在隔离环境实测的旧版行为（云端探针、备份失败回滚、百度连通性、挂载盘缓存误判），以对应批次隔离测试核实后再定论。

## J. BookOrbit 设计借鉴对照（仅设计参考，不引入其源码/组件）

> 来源：已结束的专项研究 `research/bookorbit/NCM2.0_BookOrbit专项调研报告.md`（固定 commit `55b93f66276596337b985efc26140bdd4ac302a8`；未运行其实例、未执行其测试套件）。
> 定位：BookOrbit 仅作机制借鉴，不直接复制其源码、数据结构或组件；不引入其服务端 Postgres / 多用户 Web / 封面墙形态。NCM 2.0 原定"完整替代 NCM 1.0"的范围不因借鉴项缩减。
> 判定口径：**已有对应·不重复规划**（NCM1 已有且 NCM2 已迁入，或属 NCM1 既有功能待迁缺口，归 §2 对应域）／**借鉴增量·纳入待迁移**（NCM1、NCM2 均无，BookOrbit 提供可借机制）／**仅研究**／**明确不采用**。

### J.1 入库暂存区（对照 BookOrbit Library Dock）

| 借鉴点 | NCM 1.0 现状 | NCM 2.0 现状 | 判定 | 档 | 优先级 | 依赖 / 备注 |
|---|---|---|---|---|---|---|
| 暂存区状态链（文件落暂存→人工确认→正式入库，默认不自动放行） | `ImportPage` 导入队列 + `ConfirmPage` 待整理；候选未决议前不自动合并/覆盖/定版 | `library/pending_service.py` + `candidates`/`book_versions`/`needs_confirm`；同一人工确认口径 | **已有对应·不重复规划**：不新建"暂存区"概念，复用 Pending | S1 | — | 与 D8-1 已验收口径一致；不得改成默认自动入库 |
| 停放原因码 + 详情（固定枚举，可筛选/统计/批量恢复） | `modules/reasons.py` 9 类固定枚举（作者缺失/书名待定/版本差异/状态冲突/文件名编码/疑似番外/残缺截断/疑似重复/其他），一条可命中多类，供汇总与筛选 | **B1 档 1 只读归类已迁**：`library/reasons.py` 九类枚举/固定排序/切分归类/汇总/简写/扫尾档位对齐 NCM1 固定快照；`categories_for_markers` 把既有 5 类结构化标记映射到九类（作者待补→作者缺失，完结待核→状态冲突，书名待定→书名待定，其他→其他原因；**通用候选标记只表示待决议状态，不单独证明版本差异或疑似重复，无其他可靠证据时落其他原因**）；归类结果只读派生、不落库、不改原始标记；待整理列表行只读展示归类。版本差异、疑似重复、文件名/编码、疑似番外、残缺/截断在 NCM2 五类标记中无直接结构化来源，本批不据候选状态或关键词反推 | **已迁入·只读档 1**；写回 / 批量恢复未迁 | S2 | P1 | 证据 `test_reasons_b1.py`、`test_ui_pending_scan_b1.py`（B1-R1 修正：候选标记不再过度归类版本差异/疑似重复）。档 2 待准入：A08 分类回填、A17/D9 重识别对照、勾选后写回 |
| 入库前预检顺序固定（目标→库接受→重复→权限→路径冲突），先出"会被什么挡住"清单再确认 | 确认动作在 `ConfirmBookDialog` 内现场判定 | 确认/决议服务已落地；无前置预检结果清单结构 | **借鉴增量·纳入待迁移**（A2） | S4 | P1 | 落点确认前校验链 + 预览；预览与执行必须同源，不得两套逻辑 |
| 全局暂停/恢复持久化（重启仍暂停） | 任务中心有暂停/取消语义 | 任务中心无持久化暂停态 | **借鉴增量·纳入待迁移**（B4） | S4 | P2 | 状态落配置/任务表，启动读取；不影响九态合法转换 |
| 忽略目录/文件名清单 | **NCM1 已有**：`constants.py` `IGNORED_DIR_NAMES={__macosx,.git,.svn}`、`IGNORED_FILE_NAMES={thumbs.db,desktop.ini,.ds_store}`；`importer.py:_ignored()` 复用 | **已迁（P02-J.1 + R1）**：`ingest/ignore.py` 统一常量与谓词；文件夹枚举剪枝忽略子树，ZIP 条目提取前过滤，直选文件/目录入口统一 `is_ignored_path` 跳过；证据 `test_ingest_ignore_j1.py`（16 例） | **已有对应·已迁入**：NCM1 六项清单逐项对齐，未加 BookOrbit 扩展项 | S1 | — | 目录按路径组件、文件名按文件名本身判定，大小写不敏感；空值/异常输入安全返回不忽略；直选入口在 `_safe_resolve` 之后判定，守卫顺序未绕过；BookOrbit 回收站/AppleDouble 等扩展项未纳入 |
| 失败隔离（处理失败留暂存，不半截进正式库）+ 重扫/重取/重试 | 失败条目留导入/待处理队列 | 任务终态 `FAILED/INTERRUPTED`；失败条目不自动入库 | **已有对应·部分缺口**：隔离原则已具备；重扫/重试入口见 §2.2 | S2 | P2 | 续跑与重试语义见 J.2 |

### J.2 后台任务中心（对照 BookOrbit Jobs）

| 借鉴点 | NCM 1.0 现状 | NCM 2.0 现状 | 判定 | 档 | 优先级 | 依赖 / 备注 |
|---|---|---|---|---|---|---|
| 统一任务内核（统一任务表 + 状态机 + 事件/日志/结果） | `TasksPage` 观察/取消/重试 | `tasks/` 统一表 + 九态机 + `task_events/task_logs/task_results`；终态不可重入 | **已有对应·不重复规划**：不照搬 BookOrbit"各类型自建状态+前端聚合" | S1 | — | 其聚合层结构与 NCM 冻结的三类独立记录冲突，不可引入 |
| `needs-you` 一等视图（等人决定的任务独立于失败/排队） | 待确认在独立 ConfirmPage | 任务与待整理是两层；无任务 id↔候选 id 显式互链 | **借鉴增量·纳入待迁移**（B6 视图语义） | S4 | P1 | 落点任务中心视图分组；显式互链候选；不改变业务对象状态 |
| `retry`（重跑失败执行）与 `continue`（断点续跑）分离 + 续跑游标 | 失败重试入队；无断点游标 | 状态机有 `RECOVERING/INTERRUPTED`；无进度游标字段；续跑不重复已提交副作用的语义未落地 | **借鉴增量·纳入待迁移**（B6 动作语义） | S4 | P2 | 落点任务记录进度游标；续跑幂等；临时授权续跑须重新验证授权（见 §2.6/B06） |
| 单账号/主体未完成上限（防堆积，超限拒绝并审计） | 无显式阈值 | 无批量未完成上限 | **借鉴增量·纳入待迁移**（B5） | S4 | P4 | 超限拒绝计入审计，可追溯；阈值计入批量导入/清洗 |
| keyset 跨类型分页 | 任务列表分页 | 任务列表分页 | **借鉴增量·低优先**（B6） | S4 | P4 | 仅视图层；不改动现有列表业务排序 |

### J.3 自定义字段（对照 BookOrbit Custom Metadata）

| 借鉴点 | NCM 1.0 现状 | NCM 2.0 现状 | 判定 | 档 | 优先级 | 依赖 / 备注 |
|---|---|---|---|---|---|---|
| 固定元数据字段 | 书名/作者/简介/标签/评分/完结/来源平台 | Writer 可写 `title/author/completion/tags/summary/rating` | **已有对应·保留**，不得因自定义字段缩减固定字段 | S1 | — | 见 D13/A03/A08/H01 |
| 自定义字段体系（文本/数字/日期/布尔；类型化值列；至多一个非空；归档不删；按库启用） | NCM1 无自定义字段体系 | NCM2 无 | **借鉴增量·纳入待迁移**（B1） | S4 | P4 | 表格扩展列；先 1–2 个试点字段；值列分开存+约束；字段归档不删历史值；单机单库，"按库启用"先简化 |
| 字段锁定（锁定后清洗/合并/自动识别不得覆盖） | NCM1 无（其 `lock` 为线程/DB 写锁，非字段锁） | NCM2 无锁定字段概念 | **借鉴增量·纳入待迁移**（B2，配套 A4） | S4 | P1（随 A4） | 落点字段规格表；人工 override > 锁 > 目标非空 > 空值才补 |
| 按字段族拆批量接口（评级/状态/标签/锁/自定义字段），各自审计 | 批量改星级/标签/完结分散在菜单 | Writer 批量写回已落地；按字段族拆分接口未做 | **借鉴增量·纳入待迁移**（B3） | S4 | P4 | 不做万能批量更新；每类单独审计；作用域口径待拍板（§I） |

### J.4 智能筛选 / 保存视图（对照 BookOrbit Smart Scopes）

| 借鉴点 | NCM 1.0 现状 | NCM 2.0 现状 | 判定 | 档 | 优先级 | 依赖 / 备注 |
|---|---|---|---|---|---|---|
| 临时列头/字段筛选与排序 | 列头筛选、升降序 | `BookQuery` 服务层多字段筛选/排序/分页 | **已有对应·不重复规划** | S1 | — | 见 P01 |
| 持久化条件集合（条件树 + 默认排序 + 查询时求值 + 白名单校验） | 无保存视图；筛选不持久化 | 无 scope/保存视图表；无规则树 | **借鉴增量·纳入待迁移**（A6） | S4 | P1 | 落点资料列表"保存视图"；求值统一在服务层，保证计数/导出/批量同源；字段白名单限 NCM2 既有列，操作符白名单，嵌套深度上限；不物化成员 |
| 公开/分享视图、封面比例、外部设备同步 | NCM1 无 | NCM2 无 | **明确不采用**：单机单人，公开默认 false；Kobo/OPDS 同步与场景无关 | S6 | — | 见 D 类排除 |

### J.5 重复文件与版本管理（对照 BookOrbit Duplicates / Editions / File Write）

| 借鉴点 | NCM 1.0 现状 | NCM 2.0 现状 | 判定 | 档 | 优先级 | 依赖 / 备注 |
|---|---|---|---|---|---|---|
| 内容哈希判重 | SHA256 命中既有文件 → duplicate 幂等跳过 | `ingest/dedupe.py` 第 1 档：哈希命中 `duplicate` | **已有对应·一致** | S1 | — | 强键/模糊键分层见下 |
| 判重三层键：精确键可自动判定，题名+作者仅落候选 | 哈希 + 题名作者两档；无强键中间档 | `dedupe.py` 两档：hash `duplicate` / title_author `candidate`；无"强键"中间档 | **借鉴增量·纳入待迁移**（A5） | S4 | P1 | 强键=书名+作者+完结+章节数+字节数；TXT 重名率高，必须保留人工翻案通道；模糊索引化归后续检索专题（D11） |
| 合并/退役引用重映射规则表 + 守卫测试（新外键未登记即测试失败） | 合并/退役无显式引用规则表 | 无退役流程；`book_files`/`book_versions`/`candidates`/归档条目/任务记录/云端身份引用无显式规则 | **借鉴增量·纳入待迁移**（A3） | S4 | P0 | 先做外键清单，再定 repoint/newer-wins/survivor-wins/drop/primary 规则；守卫测试防漏；高价值防数据丢失 |
| 字段挑选规则（锁定不覆盖、目标非空优先、空值才补、携带列成组搬） | 无确定性挑选规则 | 有 `metadata_op_records` before/after 快照可撤销；无锁定/空值才补规则 | **借鉴增量·纳入待迁移**（A4） | S4 | P0 | 与 A3 合并流程配套；人工 override > 锁 > 非空 > 补空 |
| 原子替换 + 替换后指纹回写 + 哈希历史 | 写回/替换文件 | `core/archive_storage.py` 暂存/回读/校验/安全替换；`core/snapshot_backup.py` 本地快照；无"替换前快照+替换后 SHA256/大小/mtime 回写+历史"闭环 | **借鉴增量·纳入待迁移**（A8） | S4 | P2 | 落点清洗替换正本/元数据写回；Windows 覆盖 rename 语义与 POSIX 不同，须 Windows 实测（未验证项） |
| 作品/版本/文件三层身份（以 version 为合并单位，不以 file 为单位） | 版本留痕 | `books`+`book_files`+`book_versions`（book_id+sha256+size 唯一）+ `identity.py` 五级身份 | **已有对应·方向更完整**：不建独立 editions/works 实体 | S2 | — | 文档化三层身份；`format/role` 与同作品关系为后续可选扩展（C3 仅研究） |
| 模糊相似索引化匹配 | 精确相等 + 归一 | 精确相等 + 归一；百万级 FTS/索引归后续专题 | **暂缓·归 D11/检索专题** | S5 | 后置 | 不并入 D8-3；见 §2.1 与查重 D11 |

### J.6 数据迁移预览与回滚（对照 BookOrbit Migration）

| 借鉴点 | NCM 1.0 现状 | NCM 2.0 现状 | 判定 | 档 | 优先级 | 依赖 / 备注 |
|---|---|---|---|---|---|---|
| 迁移计划工件（源快照哈希 + 配置/计划哈希 + 干跑 + unresolved 人工决议 + 阶段幂等 + 失败续跑） | NCM1 为被迁移对象，无跨版本迁移 | `snapshot_backup.py` 本地快照备份/恢复/回滚；`db/base.py` schema 迁移框架；无 NCM1→2 迁移计划工件 | **借鉴增量·纳入待迁移**（A7，仅骨架） | S4 | P3 | 落点迁移专题；前置 A3 身份规则、A8 指纹回写；干跑计划与源快照/配置绑定，变更即哈希变 |
| 迁移失败回滚（迁移副本 + 逐条校验 + 可回退） | — | 本地快照可回滚；跨版本迁移回退未建 | **NCM 自建·不可借 BookOrbit**：BookOrbit 迁移无回滚，不可照搬 | S4 | P3 | 迁移高风险区；必须自带快照+逐条校验+回退，不能只靠幂等 |
| 迁移执行范围（书目/文件/哈希/位置/状态/云端关联/任务/配置完整保留） | — | 台账子集已落地；完整 locations 关系未建 | **NCM 自建**：BookOrbit 只迁叠加数据、不建书目/哈希，不可作为模板 | S4 | P3 | 见 §2.6 file_locations 缺口 |

### J.7 其余建议（B 类后置 / C 类仅研究 / D 类不采用）

| 编号 | 内容 | 判定 | 说明 |
|---|---|---|---|
| B7 | 导入忽略目录清单扩展（回收站/快照/AppleDouble） | 借鉴增量·随 J.1 忽略清单 | 先迁 NCM1 既有清单，条目扩展另议 |
| B9 | 库级操作闸门（同库合并/恢复串行化，抢不到 deferred） | 借鉴增量·后置（P4） | NCM 单机单库；未来多库时参考；不引入多用户权限模型 |
| B8 | API Key 模型（哈希存储/读写级/权限数组/库限定/admin 互斥/过期吊销/最后使用 IP） | 仅研究·P5 | 仅未来开放自动化接口时启用；高风险动作仍须 ONCE，长寿命 token 不得承担高风险 |
| C1 | 自动归档 autoFinalize（阈值+权限+自动并入） | **仅研究** | NCM 人工确认是冻结口径；只研究阈值公式与闸门顺序，不启用自动入库 |
| C2 | 在线元数据多 provider 排序与字段级合并 | **仅研究** | 与本地优先、默认不联网有张力；先定联网抓简介边界与回退 |
| C3 | Editions 轻模型（同作品键+别名）补充版本关系 | **仅研究** | NCM 已有 book_versions，再引 work/edition 实体有过度建模风险 |
| C4 | KOReader/OPDS/Kobo 同步与哈希匹配 | **不采用（与场景无关）** | 仅作外部设备哈希识别参考 |
| C5 | 有声书/漫画（cbz/cbr/cb7）流程 | **不采用（与场景无关）** | NCM 以 TXT 为主 |
| D1 | 审计 best-effort（队列满丢弃、失败只记日志） | **明确不采用** | 违反 NCM"审计不可用必须阻断"（`audit_service.py` fail-closed） |
| D2 | 只迁叠加数据、不建书目/哈希的迁移范围 | **明确不采用** | 不满足 NCM 迁移保留要求 |
| D3 | HTTP 请求直接执行 finalize/merge | **明确不采用** | 必须挂 NCM 统一执行入口 + ONCE 许可 |
| D4 | 服务端 Postgres + 多用户 Web 作为 NCM 主体 | **明确不采用** | 破坏本地优先与桌面 PySide6/SQLite 形态 |
| D5 | 封面墙/阅读统计/连续天数/阅读洞察作核心界面 | **明确不采用** | 与 NCM 文字列表/信息表格口径相反 |
| D6 | 长寿命 API Token 承担高风险动作 | **明确不采用** | 与 ONCE/max_uses=1 冲突 |
| D7 | 合并时直接移动/删除文件不留外部快照 | **明确不采用** | NCM 要求先快照后副作用 + 可靠审计 |
