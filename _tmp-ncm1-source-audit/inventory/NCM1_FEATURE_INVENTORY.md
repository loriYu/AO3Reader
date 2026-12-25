# NCM 1.0 v0.4.207 功能盘点与模块对应关系

> 盘点对象：本目录 `source/` 下交付的 v0.4.207 源码。
> 字段口径（按任务书要求）：功能名称 / 所属页面 / 可执行操作 / 源码文件 / 关键函数或类 / 输入 / 输出 / 依赖模块 / 实现状态 / 已知问题。
> 实现状态分为：**已实现**（源码链路完整、有对应测试）、**部分实现/骨架**（阶段 0 隔离骨架，业务闭环未在本环境接通）、**辅助脚本**（开发/运维用途，非主程序链路）。
> 本盘点只描述源码事实，不代表本环境已连通真实数据库或云端。

## 0. 技术栈与入口

| 项 | 事实 |
|---|---|
| 语言/框架 | Python 3.12，桌面 GUI 为 PySide6（Qt）；本地存储 SQLite（SQLAlchemy ORM）；任务为进程内持久化队列。 |
| 程序入口 | `source/main.py`（启动引导）→ `novelcloud/app.py` 的 `AppContext`（装配上下文、启动服务、关停）→ `novelcloud/ui/main_window.py` 的 `MainWindow`（导航与窗口）。 |
| 依赖清单 | `source/requirements.txt`。 |
| 内嵌资源 | `novelcloud/assets/`：`library_index.html`（索引模板）、`mobile_script.js`（手机端脚本导出）、`updater_script.js`（S3 更新器脚本）；`ui/assets/` 两个 chevron 图标。 |
| 目录分层 | `novelcloud/core/`（安全/启动/加密/任务/日志/工具）、`novelcloud/db/`（ORM 与会话迁移）、`novelcloud/modules/`（业务域 56 个 + `parsers/` 5 个解析器）、`novelcloud/ui/`（界面 7 个模块）。 |

## 1. 界面页面与源码对应总览

界面代码集中在 `novelcloud/ui/pages.py`（14 个页面 + 多个对话框/后台线程）、`dialogs.py`（15 个对话框）、`library_widgets.py`（书架行/卡片组件）、`main_window.py`（主窗口与导航）、`theme.py`（主题）、`prompts.py`（确认/提示）、`screenfit.py`（屏幕适配）。

| 页面（导航项） | 主要类（pages.py 等） | 对应业务模块 | 状态 |
|---|---|---|---|
| 书库（Library） | `LibraryPage` | `library`、`identify`、`tagging`、`upload` | 已实现 |
| 导入（Import） | `ImportPage` | `importer`、`pipeline`、`archive` | 已实现 |
| 任务中心（Tasks） | `TasksPage` | `core/tasks` | 已实现 |
| 待整理/待确认（Confirm） | `ConfirmPage` | `reasons`、`candidates`、`dedupe`、`version_update` | 已实现 |
| 回收站（Trash） | `TrashPage` | `library`、`reconcile`、`purge_queue` | 已实现 |
| 本地归档（Archive） | `ArchivePage` | `archive`、`archiver` | 已实现 |
| 待删队列（PendingDelete） | `PendingDeletePage` | `purge_queue`、`rating_scan` | 已实现 |
| 密码库（Password） | `PasswordPage`、`PasswordEntryDialog` | `passwords`、`core/crypto` | 已实现 |
| 规则词库（Rules） | `RulesPage`、`RuleDialog`、`AdRulePreviewDialog` | `rules`、`adlexicon`、`ad_gen` | 已实现 |
| 日志（Logs） | `LogsPage` | `core/logs` | 已实现 |
| 设置（Settings） | `SettingsPage` | `config`、`constants`、`sysbackup`、`devicesync` | 已实现 |
| 网盘账户（Accounts） | `AccountsPage`、`AccountDialog`、`BaiduAccountDialog`、`BaiduShareDialog` | `accounts`、`baidu_auth`、`baidu_pan` | 已实现 |
| 云端对账（CloudReconcile） | `CloudReconcilePage` | `reconcile`、`consistency`、`sync_audit` | 已实现 |
| 待删队列扫描（PurgeQueue） | `PurgeQueuePage` | `purge_queue`、`rating_scan` | 已实现 |
| 版本比较面板 | `VersionComparePanel` | `dedupe` | 已实现 |
| 多卷合并对话框 | `MergeDialog` | `merge`、`merger` | 已实现 |
| 批量投递对话框 | `BulkDeliveryDialog` | `bulk_delivery` | 已实现 |
| 其他对话框 | `BookDetailDialog`、`ConfirmBookDialog`、`EditBookDialog`、`SplitBookDialog`、`ReidentifyDialog`、`RegexCleanDialog`、`SameBookDialog`、`ImportConfirmDialog`、`ArchivePasswordDialog`、`DeleteBookDialog`、`NameRuleDialog`、`SerialUpdateDialog`、`CompletionScanDialog`、`VaultDialog`、`DeviceRelocateDialog` 等 | 各对应业务模块 | 已实现 |

---

## 2. 重点链路详盘（任务书特别要求：待整理、重复处理、版本比较、版本差异、定版）

### 2.1 待整理（待确认中心）

| 字段 | 内容 |
|---|---|
| 功能名称 | 导入后落入"待整理"，人工逐条确认书名/作者/简介/版本/归属，确认后才进入正式书库。 |
| 所属页面 | `ConfirmPage`（待整理）、`ConfirmBookDialog`、`_IntroReviewDialog` / `_BodyReviewDialog` / `_IssueReviewDialog`。 |
| 可执行操作 | 浏览待确认条目；查看正文/简介/问题预览；确认书名/作者；归入待删/重新识别；批量确认；批量投递；清除单条原因；查看候选来源与置信度。 |
| 源码文件 | `novelcloud/ui/pages.py`（`ConfirmPage` 等）、`novelcloud/modules/reasons.py`、`novelcloud/modules/identify.py`、`novelcloud/modules/identify` 候选表（`Candidate`）。 |
| 关键函数/类 | `reasons.split_reasons / category_of / categories_of / drop_category / summarize / short_note / scan_kind`；`identify.parse_filename / identify / build_rename_plan`；`Candidate` ORM（多来源候选、`confirmed` 人工确认优先）。 |
| 输入 | 待确认书籍记录（标题/作者/简介/正文头尾样例/原因串/候选列表）。 |
| 输出 | 确认后的书库记录；被拒绝/重新识别/待删的条目；归类后的原因标签。 |
| 依赖模块 | `library`、`identify`、`tagging`、`reasons`、`core/tasks`。 |
| 实现状态 | 已实现。 |
| 已知问题 | 原因归类是规则归一（"；"分隔长句→少数类别），语义歧义仍可能落入人工判断；候选置信度来自启发式，不保证最优。 |

### 2.2 重复识别 / 查重

| 字段 | 内容 |
|---|---|
| 功能名称 | 判定一组文件是否为同一本书：书名主体分组 + 书头指纹 + 章节/正文相似度，给出疑似重复与人工确认的"不同书"对。 |
| 所属页面 | 书库/待整理内的查重入口，后台线程 `_DupScanWorker`。 |
| 可执行操作 | 触发分组查重；查看两本相似度（首章标题、containment、jaccard）；人工标记"这两本是不同书"；把疑似对送人工核对。 |
| 源码文件 | `novelcloud/modules/dup_scan.py`、`identify.py`；表 `BookDistinctPair`。 |
| 关键函数/类 | `DupScanner`（`__init__ / _book_source / _summary / fingerprint_book / compare / scan_group`）；`fingerprint_text`；`_norm / _shingles / jaccard / containment`；`_is_meta_line / _looks_like_nav`。 |
| 输入 | 书籍记录列表（书名、作者、简介、正文头尾样例、编码、字数/章数）。 |
| 输出 | 分组内疑似重复对及其相似度指标；人工确认的"不同书"边写入 `book_distinct_pairs`，后续分组剔除该边。 |
| 依赖模块 | `library`、`util`（哈希/拼音排序）。 |
| 实现状态 | 已实现。 |
| 已知问题 | 先剥广告再比，避免站点文案干扰；相似度阈值为启发式，跨站重名、同人不同卷仍可能误报/漏报；人工"不同书"判定只免掉该两本之间，新书撞名仍照常提示。 |

### 2.3 重复处理（定版决策：保留新版/保留旧版/人工检查）

| 字段 | 内容 |
|---|---|
| 功能名称 | 对同一本书的新旧两份文件做差异比较，产出差异报告与建议；不自动覆盖、不自动删除；清理前必须存在已校验的云端副本。 |
| 所属页面 | `VersionComparePanel`、待整理内的保留/丢弃决策。 |
| 可执行操作 | 比较新旧两版；查看哈希/格式/字数/章节/末章差异；按建议选择保留新版或保留旧版；确认后进入版本更新链路；清理旧文件前校验云端副本。 |
| 源码文件 | `novelcloud/modules/dedupe.py`、`version_update.py`。 |
| 关键函数/类 | `CompareReport`（`as_text`）；`compare_files(new, old)`（哈希、格式、字数、章节数、首/末章比较，verdict：建议采用/建议保留当前版本/人工检查）；`guard_cleanup(locations)`（清理守卫：须有已校验云端副本才放行）。 |
| 输入 | 新旧两份文件的元数据与样例（大小、sha256、字数、章节数、首末章标题、版本标记）。 |
| 输出 | 结构化差异报告（文本 + 指标）；清理是否放行的判定与理由。 |
| 依赖模块 | `library`、`upload`、`version_update`。 |
| 实现状态 | 已实现；远端旧对象在条件删除 fencing 落地前一律保留待人工核对（见 2.4）。 |
| 已知问题 | 比较基于元数据与头尾/章节，不做逐字全文 diff； verdict 为建议，最终取舍由人工确认。 |

### 2.4 版本管理 / 版本比较 / 版本差异 / 定版（版本更新链路）

| 字段 | 内容 |
|---|---|
| 功能名称 | 完结/连载版本更新：用户确认"保留新版"后，按序完成归位、登记、旧版清理与云端核对；任何一步失败尽量先保留旧数据；同版重复上传可跳过。 |
| 所属页面 | 待整理/书库版本更新入口；`TasksPage` 查看进度；后台线程 `_SerialUpdateDialog`/`SerialUpdateDialog`。 |
| 可执行操作 | 入队保留新版/批量保留；丢弃候选；查看版本差异；串行更新；查看任务进度与失败原因；放弃待定版本。 |
| 源码文件 | `novelcloud/modules/version_update.py`；表 `Book`（`update_seq/update_source`）、`BookFile`（`is_current/version_tag/update_seq/compare_note`）、`FileLocation`。 |
| 关键函数/类 | `SameEditionSkip`；`VersionUpdateService`（`active_book_ids / enqueue / enqueue_keep / enqueue_keep_bulk / discard_candidate`）；`VersionUpdatePipeline`（`__call__ / _already_finalized / _run_batch / _prepare / _finalize`；`_head_body / _tail_bytes / _tail_body / _drop_path / _same_edition_note / _skip_same_edition`）；`_TaskView`。 |
| 输入 | 候选文件、保留/丢弃文件 id、任务 payload（批次清单）。 |
| 输出 | 归位后的当前版本；更新台账；旧版本地/云端处置结果；同版跳过记录。 |
| 依赖模块 | `dedupe`、`library`、`upload`、`archive`、`core/tasks`、`core/safety`。 |
| 实现状态 | 已实现。 |
| 已知问题 / 护栏 | ① 同版跳过阈值：正文重合 ≥0.97、末段 ≥0.95、字节差 ≤15%（`SAME_EDITION_BODY/TAIL/SIZE_DIFF`）；② `GUARDRAIL_CLOUD_DELETE_ENABLED=False`：条件删除 fencing 未落地前，远端旧对象一律保留待人工核对，不自动删云端；③ 失败项留痕，重排队由人工触发；④ 连载状态版本归位与完结定版走同一套状态机，但完结判定本身见 2.6。 |

### 2.5 多卷正文 / 番外合并

| 字段 | 内容 |
|---|---|
| 功能名称 | 把同一本书的多个分卷/番外文件合并为统一 TXT；只合并"当前版本"里能提取正文的文件。 |
| 所属页面 | `MergeDialog`；任务中心查看合并任务。 |
| 可执行操作 | 选择参与合并的内容分组；选择输出路径；执行合并；校验合并结果；注册合并后的新文件版本。 |
| 源码文件 | `novelcloud/modules/merge.py`、`merger.py`；表 `BookContent`（`kind=main/extra`）、`BookFile`。 |
| 关键函数/类 | `MergeService`（`candidates / default_output / enqueue`）；`MergePipeline`（`__call__ / _metadata / _read_all / _register`）；`merger.merge_parts / merge_extra_files / write_txt / verify_merged`；`volume_number`。 |
| 输入 | 书 id、参与合并的 content_ids、输出路径、合并模式（正文/番外）。 |
| 输出 | UTF-8 无 BOM、CRLF 换行的合并 TXT；合并文件在书库的登记记录；合并校验结果（最小字数）。 |
| 依赖模块 | `parsers`、`library`、`core/tasks`。 |
| 实现状态 | 已实现。 |
| 已知问题 | 合并只拼接不改写正文；分卷标题处理依赖 `_part_title`；缺正文的文件不参与合并；番外与正文分 `kind` 管理。 |

### 2.6 完结状态判定

| 字段 | 内容 |
|---|---|
| 功能名称 | 扫正文结尾判定完结/未完结/未知：收束语、作者收尾语、末章标题三类信号；只读最后一段，本地 seek 或归档解出条目。 |
| 所属页面 | 设置/书库内的完结扫描入口；`CompletionScanDialog`。 |
| 可执行操作 | 扫描指定完结状态书籍；查看判定依据；把判定结果回写书库；不确定的送待整理。 |
| 源码文件 | `novelcloud/modules/completion_scan.py`；表 `Book.completion`、`tail_signal`。 |
| 关键函数/类 | `classify`；`is_ongoing_book`；`strip_wrap / end_core / is_junk_line / strip_tail_junk`；`decode / read_tail / _read_full_text / read_chapter_titles / directory_core_chapter`；`target_books / scan / apply_results / send_to_pending`。 |
| 输入 | 书籍记录及其位置（本地/挂载盘/归档）、编码。 |
| 输出 | 完结/未完结/未知判定 + 末章信号；回写结果或送待整理清单。 |
| 依赖模块 | `library`、`archive`、`util`。 |
| 实现状态 | 已实现。 |
| 已知问题 | 基于结尾信号启发式，作者在番外/作话里收尾、断章搬运可能误判；置信度低的条目保守送人工。 |

---

## 3. 其余功能域逐项盘点

### 3.1 导入与解压

| 字段 | 内容 |
|---|---|
| 功能名称 | 手动导入、批量导入、文件夹递归、监控目录；ZIP/RAR/7Z/TXT/EPUB/PDF/MOBI 解压与解析；大小稳定后才处理，按路径+大小+mtime 去重。 |
| 所属页面 | `ImportPage`、`ImportConfirmDialog`、`ImportCenter`。 |
| 源码文件 | `modules/importer.py`、`pipeline.py`、`archive.py`、`modules/parsers/`（`base/epub/pdf_mobi/txt`）。 |
| 关键函数/类 | `ImportCenter`（`is_imported / enqueue / enqueue_many / enqueue_folder / scan_once / start_watching / stop_watching / mark_done / mark_imported`）；`ImportPipeline`（`_phase_extract / _phase_parse / _phase_finish`）；`ArchiveExtractor.extract`；`find_seven_zip / list_archive_names / PasswordRequired`。 |
| 输入 | 文件/文件夹路径、监控目录配置、压缩包密码。 |
| 输出 | 导入任务入队；解压出的正文；解析出的元数据；待确认条目。 |
| 依赖模块 | `core/tasks`、`core/safety`、`identify`、`tagging`、`rules`。 |
| 状态 | 已实现。 |
| 已知问题 | RAR/7Z/加密 ZIP 依赖 7-Zip 可用；加密包按密码库尝试；监控有稳定时间窗口，文件仍在写入时不处理。 |

### 3.2 元数据识别与署名补全

| 字段 | 内容 |
|---|---|
| 功能名称 | 文件名解析 + 正文/元数据辅助识别书名/作者/完结；作者补全优先级：文件名 → 文内署名 → 联网检索（本环境未接通联网）。 |
| 源码文件 | `modules/identify.py`、`byline.py`、`tagging.py`。 |
| 关键函数/类 | `Identity`；`parse_filename / identify / build_rename_plan / normalize / similar / to_simplified`；`byline.extract_author_byline`；`tagging.extract_tags / summary_of`。 |
| 输入 | 文件名、正文头尾样例、简介、命名规则。 |
| 输出 | 候选书名/作者/标签/完结；重命名计划。 |
| 状态 | 已实现（联网补全为可选路径）。 |

### 3.3 命名、广告、标签与正文清洗

| 功能 | 源码文件 | 关键函数/类 | 状态/已知问题 |
|---|---|---|---|
| 文件命名规范化 | `modules/naming.py` | 命名规则匹配与规范化（书名 - 作者.txt 格式） | 已实现；规则可启停/调优先级。 |
| 广告/脏话清洗（书头/书尾/简介共用规则） | `modules/adclean.py` | 站点/群号/版权声明信号匹配，按句子判定整句丢弃 | 已实现；保守优先避免误杀正文。 |
| 广告正则启发式提炼 | `modules/ad_gen.py` | 变量抽象为通配，固定中文话术做锚点 | 已实现；非语义理解。 |
| 手工自定义广告规则表 | `modules/adlexicon.py` | 关键词子串 + 自定义正则，忽略大小写 | 已实现。 |
| 正文夹缝广告批量清洗 | `modules/body_clean.py` | 遍历当前本地文件，剔除章节夹缝广告/导航/署名行 | 已实现；只处理本地有当前文件的书。 |
| 简介去广告重取 | `modules/intro_clean.py` | 判断简介是否残留广告句/站点统计/谐音群号/裸编号 | 已实现。 |
| 标签识别与简介抽取 | `modules/tagging.py` | `extract_tags / summary_of / as_json / parse_json / normalize_manual` | 已实现；标签体系按用户自定分类。 |
| 书名清洗建议（只算不改） | `modules/titleclean.py` | 给脏书名可核对的修正建议，不猜书名 | 已实现。 |
| 乱码文件名还原 | `modules/mojibake.py` | GBK 被当西文编码的文件名补救 | 已实现；先换编码重试，救不回才判损坏。 |
| 旧版"（番外）"遗留整理 | `modules/legacyfix.py` | 修正历史误标番外的命名与云端记录 | 辅助/已实现。 |

### 3.4 书库列表、详情与本地文件管理

| 功能 | 源码文件 | 关键函数/类 | 状态/已知问题 |
|---|---|---|---|
| 书籍主记录、正文/番外、文件、位置管理，列表与导出 | `modules/library.py` | 书库服务；表 `Book/BookContent/BookFile/FileLocation` | 已实现。 |
| 书架行/卡片组件、列布局、筛选排序 | `ui/library_widgets.py`、`pages.py` | 行组件、列宽/显隐、分页与深翻页索引 | 已实现。 |
| 详情查看与编辑 | `dialogs.py`：`BookDetailDialog`、`EditBookDialog`、`SplitBookDialog` | 详情/编辑/拆书 | 已实现。 |
| 本地 ZIP 归档库 | `modules/archiver.py`、`archive.py` | `ArchiveService`（`available/root/stage_root/index_path/retain_days`）；按完结/字母分组打包；`ArchiveMark` 镜像索引 | 已实现；归档索引在 `archive_index.json`，分页走 EXISTS 查询。 |
| 删除/恢复/回收站 | `modules/library.py`、`reconcile.py`、`purge_queue.py` | 软删 `deleted_at/trash_reason`；云端回收站同步/恢复 | 已实现；删除经 `core/safety` 守卫。 |
| 残次待删队列（扫描与删除解耦） | `modules/purge_queue.py` | `PurgeQueueService`（`enqueue / run_rating_scan / pending_entries / entries / stats / process_purge / requeue_failed`）；`PurgeQueue` 表 | 已实现；扫描落 pending，删除批量消费，成功 done/失败 failed 留 `snapshot` 与 `remote_identity`。 |
| 分级打星扫描 | `modules/rating_scan.py` | `select_targets / assess / scan / summarize / apply`；风险信号、乱码/填零/过短/重复副本识别 | 已实现；处置标记与人工星级分开。 |

### 3.5 云端：上传、下载、同步、对账

| 功能 | 源码文件 | 关键函数/类 | 状态/已知问题 |
|---|---|---|---|
| 上传主网盘 + 校验 + 本地保留倒计时 + 本地清理 | `modules/upload.py` | `UploadRouter`（`should_use_api/should_use_mount/upload`）；`UploadService`（`pending_files/enqueue/list_unfinished_uploads/reconcile_unfinished_uploads/reverify_unfinished`）；`mark_local_verified` | 已实现；上传状态机 `upload_state` 记录 pending/uploading/registered/unknown/pending_hash/conflict/verified。 |
| Cloudreve v4 后端直传 | `modules/cloudreve_api.py` | 脱离桌面客户端挂载盘的直传客户端；协议依据开源前端 + 真机实测 | 已实现。 |
| Cloudreve 挂载盘上传后端 | `modules/cloudreve_mount.py` | 挂载盘复制仅写本地缓存，须 WebDAV 回读核对 | 已实现；复制返回 ≠ 上传完成。 |
| 通用 WebDAV 客户端 | `modules/webdav.py` | PROPFIND/GET/PUT/DELETE，后端为 OneDrive 网关的实测适配 | 已实现。 |
| S3 兼容对象存储（缤纷云 Bitiful S4） | `modules/s3.py` | S3 兼容客户端；凭据来自配置/环境变量 | 已实现。 |
| 网盘账户服务（多账户、密文保存、连接实测） | `modules/accounts.py` | 账户 CRUD、角色 primary/backup、连接探测 | 已实现；密码/令牌只存 Fernet 密文，列表不返回明文。 |
| 百度网盘 Cookie 账户 | `modules/baidu_auth.py` | 单条当前账号密文入库 | 已实现。 |
| 百度分享下载（Cookie 会话版） | `modules/baidu_pan.py`、`baidu_share.py` | 网页分享页 + 转存 + 下载到 Inbox | 已实现；非官方开放接口，受网盘风控影响。 |
| 备份网盘镜像 | `modules/backup_mirror.py` | 把主盘已校验正本批量补一份到备份盘 | 已实现；只镜像正本。 |
| 云端一致性核对（幽灵/不一致/错位/重复） | `modules/consistency.py` | `scan_cloud / total_rows / summarize` | 已实现；只核对 `kind='cloud' & state='verified'`。 |
| 三方对账（DB+本地 ↔ 云端 ↔ ZIP 归档） | `modules/reconcile.py` | `ReconcileService`（`scan/_db_cloud_paths/_cloud_paths/_scan_archive/fix/_delete_cloud/_move_orphan/sync_trashed/restore_cloud_trashed/write_report`） | 已实现；修复操作区分云端删除/移动孤儿/回收站同步，受安全守卫约束。 |
| 同步体检（版本回读校验） | `modules/sync_audit.py` | 逐本对当前版与云端真实文件，规避挂载盘缓存读到 0 字节误判 | 已实现。 |
| 设备共享同步（手机→电脑） | `modules/devicesync.py`、`mobile_script.py` | 手机端 Scriptable 上传 txt，电脑端收进书库；规则改动后重写手机脚本 | 已实现；约定格式见 `docs/设备共享同步对接说明.md`。 |

### 3.6 任务中心与后台队列

| 字段 | 内容 |
|---|---|
| 功能 | 持久化任务队列、状态机、并发、取消、等待密码/确认、退出安全恢复。 |
| 源码文件 | `novelcloud/core/tasks.py`；表 `TaskRecord`。 |
| 关键函数/类 | `TaskCenter`（持久化队列、并发调度、取消标记、等待确认/密码）；`TaskCancelled/TaskWait/TaskCon...`；状态 `pending → running → success/failed`，`cancel_requested`，`attempts/max_attempts`，`confirm_prompted/serial_prompted`。 |
| 状态 | 已实现；任务 payload 保存阶段与进度，任何一步失败留痕。 |

### 3.7 设置、规则词库、密码库、系统备份

| 功能 | 源码文件 | 关键函数/类 | 状态/已知问题 |
|---|---|---|---|
| 常规设置（目录、并发、保留天数、通知、备份节奏等） | `modules/config.py`、`constants.py` | `config.py` 模板默认值；真实配置在本机数据目录 | 已实现；交付仅提供脱敏模板。 |
| 规则 + 版本标记词库（可导入导出/启停/优先级） | `modules/rules.py` | 规则存 `rules.json`，导入导出、启用前复核 | 已实现。 |
| 密码库（加密存储、按顺序尝试、统计来源） | `modules/passwords.py`、`core/crypto.py` | `Vault`（encrypted/plain 两模式）；PBKDF2-HMAC-SHA256 260000 轮派生 Fernet 密钥；`PasswordEntry` | 已实现；主密码不入库，盐值/迭代次数在 `vault_meta`。 |
| 软件数据备份（数据库+规则+配置，不含正文） | `modules/sysbackup.py` | SQLite 在线备份接口一致快照；默认保留最近 10 份 | 已实现；备份前 `wal_checkpoint(TRUNCATE)`。 |
| 开机自启 | `core/autostart.py` | 只写 HKCU 注册表 Run 键，非 Windows 跳过 | 已实现；不需管理员权限。 |
| 主题/外观 | `ui/theme.py` | 主题模式切换、系统配色跟随 | 已实现（NCM 1.0 为跟随系统/内置主题，与 NCM 2.0 方案 C 无关）。 |

### 3.8 索引、OPDS 与发布

| 功能 | 源码文件 | 关键函数/类 | 状态/已知问题 |
|---|---|---|---|
| 书库索引 HTML 生成并上传主网盘 | `modules/library_index.py`、`assets/library_index.html` | 单文件离线可用，gzip+base64 内嵌，懒渲染 | 已实现；搜索覆盖书名/作者/状态/路径/标签/简介，命中加权。 |
| 静态 OPDS 目录（阅读器可浏览树） | `modules/opds.py` | 层级保留双路径，分页目录 | 已实现。 |
| 一键发布（手机索引 JSONL.GZ + HTML 索引，同次上传） | `modules/publish.py` | 两份产物共用一次发布；`_OPDSWorker/_PublishWorker` | 已实现。 |
| 整库大批量投递（A-Z 目录树） | `modules/bulk_delivery.py` | 交给 Cloudreve 客户端排队上传 | 辅助/已实现。 |

### 3.9 安全、授权、审计与日志

| 功能 | 源码文件 | 关键函数/类 | 状态/说明 |
|---|---|---|---|
| 统一安全管理层（路径白名单、移动/覆盖/删除/清理守卫） | `core/safety.py` | `Safety`、`SafetyError`；所有移动/覆盖/删除/清理必经此层 | 已实现。 |
| 上传前审计记录骨架（隔离实现） | `core/audit.py` | `UploadAudit`：动作前结构化记录账户/目录/任务/动作 | **阶段 0 隔离骨架**；落盘持久化在普通 Windows 用户态下维持 fail-closed（见挂账）。 |
| 启动前置引导骨架 | `core/bootstrap.py` | `StartupHandle`，对齐真实启动顺序 | **阶段 0 隔离骨架**。 |
| 正式数据库路径守卫 | `core/guards.py` | 命中已知正式生产库路径则拒绝打开 | **阶段 0 隔离骨架**。 |
| 单实例 Mutex 骨架 | `core/single_instance.py` | 操作系统原子互斥体，第二实例直接拒 | **阶段 0 隔离骨架**。 |
| 日志（文件日志 + DB 审计日志，自动脱敏密码/令牌） | `core/logs.py` | `_MaskFilter`；表 `LogRecord` | 已实现；敏感字段在日志层打码。 |
| 加密与密码库保护 | `core/crypto.py` | `VaultError/VaultLocked/Vault` | 已实现。 |
| 外部变更记录 | `modules/` 表 `ChangeRecord` | 云端新增/改名/删除/替换留痕，`handled` 标记 | 已实现。 |

> 边界说明：阶段 0 骨架为隔离实现，不代表审计 journal 在 Windows 普通用户态已可靠持久化；该判定维持 fail-closed，本轮不启用、不改判。

### 3.10 开发/运维辅助脚本（`source/scripts/`，非主程序链路）

| 类别 | 文件 | 说明 |
|---|---|---|
| 真机探针 | `real_dav_test.py`、`real_cloudreve_test.py`、`real_cloudreve_idx_probe.py`、`real_cloudreve_multipart_test.py`、`real_cloudreve_unknown_test.py`、`real_account_v4_login_check.py`、`real_account_rollback_e2e.py` | 凭据来自环境变量；在开发机运行，交付副本不执行。 |
| 界面截图 | `shot.py`、`shot_confirm.py`、`shot_confirm_live.py`、`shot_delete.py`、`shot_merge.py`、`shot_trash.py` | 生成界面预览截图。 |
| 冒烟 | `smoke_trash.py`、`smoke_ui_trash.py` | 冒烟走查。 |
| 监控 | `monitor_cloudreve_upload.py`、`monitor_upload_network.ps1`、`watch_cloud_migration_notify.ps1` | 上传/迁移监控通知。 |
| 批量整理/投递/对账 | `batch_upload_release.py`、`batch_upload_sample.py`、`export_upload_tree.py`、`title_clean_batch.py`、`compact_clean119_zips.py`、`compact_history_zips.py`、`migrate_paren_names.py`、`reconcile_cloud_upload.py`、`account_snapshot_rollback.py`、`probe_sizes.py`、`verify_batch_sample.py` | 一次性/批量运维。 |
| 演示/自检 | `seed_demo.py`（演示数据种子，占位凭据）、`selftest.py` | 自检/种子。 |

## 4. 数据库与迁移（详见 `database-schema/SCHEMA.md`）

- 16 张 ORM 表：`schema_meta / vault_meta / password_entries / accounts / baidu_accounts / books / book_archive_marks / book_distinct_pairs / book_contents / book_files / file_locations / candidates / tasks / logs / changes / purge_queue`；另 FTS5 虚拟表 `book_search`（trigram 子串检索，触发器同步）。
- 建表/迁移：`Base.metadata.create_all` 建新表 + `_migrate_columns` 老库补列/补索引；PRAGMA `WAL / synchronous=NORMAL / foreign_keys=ON / busy_timeout=30000`；部分索引覆盖活跃书/待确认书/当前版本等高频查询。
- 关系级联：Book→Content→File→Location 级联删除；`purge_queue` 不设外键，done 留痕不随书删除。

## 5. 测试覆盖概览

- `tests/` 共 89 个 `.py`，覆盖：导入/解析、识别命名、查重、版本比较与更新、合并、广告/标签/简介清洗、归档/解压、上传/上传状态、WebDAV/Cloudreve/S3/百度、账户切换、对账、回收站、待删队列、分级打星、完结扫描、规则词库、密码库、设备同步、主题/列布局等。
- 测试为隔离桩/夹具环境，不连真实库与云端；部分夹具含构造书名样例与 fsid（解析测试用），非真实书库数据。
- 测试明细以仓库 `tests/` 内用例为准；本盘点不逐条复制用例断言。

## 6. 已知问题与挂账（本轮不改、不调预期）

1. **审计 journal 持久化**：Windows 普通用户态下审计落盘维持 fail-closed；目录项刷新无可靠契约，未采用未证明的目录句柄 FlushFileBuffers 方案。
2. **远端旧对象删除护栏**：`GUARDRAIL_CLOUD_DELETE_ENABLED=False`，条件删除 fencing 落地前云端旧对象一律保留待人工核对。
3. **解析/识别启发式**：书名/作者/完结/标签/相似度均为规则与启发式判定，歧义条目保守送人工，不承诺全自动准确。
4. **百度网盘非官方接口**：分享下载受网盘风控/页面结构变化影响，可能失效。
5. **遗留技术债**：历史繁体硬编码、部分页面列宽/深翻页在超大数据量下的表现，需在后续轮次结合真实规模评估；本目录不包含真实库规模数据。
6. **阶段 0 骨架**：`audit/bootstrap/guards/single_instance` 为隔离骨架，业务闭环未在本环境接通。

## 7. 本轮边界（与任务书一致）

- 本轮只做源码收集、脱敏、上传与功能盘点，**未开发、未修改** NCM 1.0 / NCM 2.0 任何功能逻辑、规则或断言。
- 未上传真实数据库、书库正文、归档 ZIP、密码库内容、真实凭据；未连接真实云端账户。
- 等待独立源码审核；在审核完成前，不宣布源码审核通过，不开始 1.0 与 2.0 整合开发。
