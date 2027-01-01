# NCM1.0 v0.4.207 → NCM2.0 主要日常功能迁移对照总表（五态盘点 R1）

> 性质：**只读现状复核文档**。本轮不改 `src/ncm2/`、不改 `tests/`、不改配置；未跑真实业务数据、未连真实授权后端 / 正式数据库 / 云端 / 用户资料 / 生产凭据。
> 基线：HEAD = `origin/main` = `fc32f13821ec19c7bede6349d02bff69916d465a`；隔离全量基线 **2584 passed / 17 skipped / 0 failed**（退出码 0，沿用既有基线；本轮未新跑全量）。
> 对照对象：NCM1.0 v0.4.207 源码（`_tmp-ncm1-source-audit/source/novelcloud/`）与功能库存 `_tmp-ncm1-source-audit/inventory/NCM1_FEATURE_INVENTORY.md`；NCM2.0 源码 `_tmp-ncm2-stage2d/ncm2/src/ncm2/`、测试 `_tmp-ncm2-stage2d/ncm2/tests/`。
> 口径：每项引用 NCM1 实际模块/函数与 NCM2 实际源码/测试，不只按阶段编号推断。**四层分级**：源码/服务层存在、隔离单元测试通过 ≠ 实际打包验证 ≠ 用户试用验收；隔离 Mock / 内存提供者 / 本地 SQLite 单行不计入生产可信验收。

## 0. 五态定义（本轮口径）

| 态 | 标识 | 含义 |
| --- | --- | --- |
| ① 已完整迁移 | DONE | 服务层落地并有隔离测试覆盖，本地闭环可在隔离库 / 隔离目录内走通（不代表打包发布或用户试用通过） |
| ② 已部分迁移 | PARTIAL | 主链路在，但关键子能力 / 字段 / UI 控件 / 写回口径未补齐 |
| ③ 尚未迁移 | TODO | NCM2 无对应实现（源码与测试均无落点） |
| ④ 有实现未达实际可用 | SKELETON | 隔离骨架 / 服务层存在，但未做打包验证、未在真实环境或用户试用确认；不得把单测通过写成产品可用 |
| ⑤ 前置阻断 | BLOCKED | 依赖 UV-10 生产可信链、部署专题、F-4c 或 G 类环境条件，隔离内不可开工，不提前解除 |

> 边界沿用：`SCHEMA_VERSION="18"` 是 DB 结构 / 补列标识，不是程序发布版本号；数据快照回滚 ≠ 程序文件回滚；事务回滚 ≠ 迁移回滚。

## 1. TXT / ZIP 导入（第一优先级）

| NCM1 功能（模块 / 函数） | NCM2 源码落点 | NCM2 测试 | 五态 | 缺口 / 备注 |
| --- | --- | --- | --- | --- |
| TXT 单文件导入解析（`importer.py`、`parsers/txt`） | `library/ingest/service.py` `_ingest_file`、`_process_one`；`library/ingest/metadata.py`、`txt_meta.py`、`encoding.py` | `test_ncm2_p3_3_import_wiring.py`、`test_ncm2_p3_2_snapshot_parity.py`、`test_ncm2_p3_3_txt_meta.py`、`test_d7_f1_local_ingest_chain.py` | ① 已完整迁移 | 本地 TXT 受理 / 解析 / 元数据留痕闭环；隔离库 + 隔离目录内验证 |
| ZIP 归档包解压提取（`archive.py`、`ArchiveExtractor`、`parsers/`） | `library/ingest/archive/zip_extractor.py` `extract_zip`、`archive/limits.py`、`safety.py`、`service._ingest_archive` | `test_ingest_archive.py`、`test_ingest_innext_a.py`、`test_ncm2_p3_3_r3_resource.py` | ① 已完整迁移 | 本地 ZIP 流式提取 / 条目限额 / 安全替换在位；加密包密码重试后置 |
| 文件夹递归导入（`importer.py` `enqueue_folder`） | `service.import_paths` DFS 枚举：来源策略逐子项复核、软链拒绝、忽略剪枝、文件按路径升序 | `test_ingest_ignore_j1.py`、`test_ncm2_p3_3_import_wiring.py` | ① 已完整迁移 | 递归枚举 + 去重 + 大小稳定判定见 UV-6 A1 扫描侧 |
| RAR / 7Z 归档受理 | `library/ingest/archive/rar.py`（仅 `rar_unsupported_reason` 拒绝口径） | `service._classify` unsupported 分支用例 | ② 已部分迁移 | 仅明确拒绝口径；真实解包依赖 7-Zip，后置 |
| EPUB / PDF / MOBI 解析 | 无对应解析器 | — | ③ 尚未迁移 | 解析器链未迁入；后置解析专题 |
| 监控目录常驻 watcher（`importer.start_watching/stop_watching`） | `library/ingest/watch_scanner.py` 单次扫描纯逻辑（UV-6 A1） | `test_uv6_a1_watch_scanner.py` | ② 已部分迁移 | 枚举 / 大小稳定 / 历史指纹去重 / 活动任务去重 / 可读性在位；常驻线程、周期定时器、自动调度未迁入（挂账） |
| 压缩包密码库自动尝试 | 无 | — | ③ 尚未迁移 | 依赖凭据条目链路（见 §9），后置 |

## 2. 书库列表 / 搜索 / 筛选 / 分类 / 统计（第一优先级）

| NCM1 功能 | NCM2 源码落点 | NCM2 测试 | 五态 | 缺口 / 备注 |
| --- | --- | --- | --- | --- |
| 列表分页 / 排序 / 计数 | `library/reader.py` `LibraryReader.list_page/count/_apply_order` | `test_library_reader.py`、`test_library_reader_d82.py`、`test_ui_library_d82.py` | ① 已完整迁移 | 字段排序 + 分页 + 筛选计数在位 |
| 关键词搜索（书名 / 作者） | `reader._like_any`、`BookQuery` | `test_library_reader.py` | ② 已部分迁移 | 字段直查在位；**FTS5 全文检索（标题/作者/简介/标签 trigram 子串）尚未建** |
| 条件筛选（完结 / 已清洗 / 标签 / 平台等） | `reader._apply_filters`；`library/range_filter.py` `parse_range` | `test_ncm2_d88_range_filter.py` | ① 已完整迁移 | 完结 / 清洗 / 标签 / 平台筛选 + 字数·大小·条目·版本区间控件在位 |
| 统计概览（各档计数 / 聚合） | `reader.statistics`、`reader._aggregate`；`ui/pages/library_page.py` 统计条点击套用筛选 | `test_library_reader.py`、`test_ui_library_d82.py` | ① 已完整迁移 | 服务层聚合 + UI 概览条在位；独立仪表盘首页未建（后置界面完善） |
| 分类 / 标签分组浏览 | `library/tags.py` `merge_groups`；`BookSummary.tags/tag_text` | `test_tags_group_preservation.py` | ② 已部分迁移 | 标签序列化 / 分组在位；按分类树浏览的独立视图未建 |
| 列显隐 / 顺序持久化 | `ui/pages/library_page.py` 列配置（内存态） | `test_ui_library_d82.py` | ② 已部分迁移 | 列布局可运行；布局持久化（落库 / 配置）后置 |
| 拼音自然序排序键（`sort_title/sort_author`） | `orm.py` 有 `sort_title/sort_author` 列；排序键填充链路 | — | ② 已部分迁移 | 列存在；中文自然序排序键生成与实测后置 |

## 3. 作者 / 标签 / 简介 / 完成度 / 评分字段

| NCM1 功能 | NCM2 源码落点 | NCM2 测试 | 五态 | 缺口 / 备注 |
| --- | --- | --- | --- | --- |
| 作者识别与文内署名补全 | `library/identify_service.py` `suggest/apply_meta`；`ingest/identify.py`；作者 fallback 文件名→文内署名 | `test_b2b2_identify_service.py`、`test_b2b_identify_engine.py`、`test_ncm2_p3_2_author_body_fallback.py` | ② 已部分迁移 | 文件名 → 文内署名链路在位；**联网检索补全后置**（本环境不接通联网） |
| 标签识别与简介抽取 | `library/tags.py` `parse_tags/normalize_tags_text/serialize_tags`；`ingest/tag_taxonomy.py` | `test_ncm2_p3_b1_tag_platform.py`、`test_tags_group_preservation.py` | ① 已完整迁移 | 标签解析 / 归一 / 序列化在位 |
| 简介去广告重取（`intro_clean.py`） | `library/ingest/intro_clean.py` | `test_b2b_intro_clean.py` | ② 已部分迁移 | 只读诊断 / 建议在位；简介写回清洗随广告闭环受控链路 |
| 完结状态判定（`completion_scan.py`） | `library/completion_scan_service.py`、`completion_batch_service.py`、`ingest/completion.py`、`completion_signals.py` | `test_completion_scan_b1.py`、`test_ncm2_p3_b2_reextract_completion.py`、`test_ui_pending_scan_b1.py` | ① 已完整迁移 | 三值建议 + 信号留痕 + 受控回写（B1 档 2）闭环；只读建议与写回分离 |
| 评分 / 分级打星（`rating_scan.py`） | 台账 `BookRow.rating` 字段存在；无独立分级扫描服务 | 无对应扫描测试 | ③ 尚未迁移 | 见 §10 第一批核定候选；扫描与写回需解耦，apply 回填后置 |
| 来源平台画像标签（`source_platform.py`） | `library/ingest/source_platform.py` `detect_source` | `test_ncm2_p3_b1_tag_platform.py`、`test_d6_d_privacy_platform_search.py` | ① 已完整迁移 | 文件名 / 归档名 / 首尾样例三级识别；只作画像标签，不参与定级 |

## 4. 归档与版本历史（第二优先级）

| NCM1 功能 | NCM2 源码落点 | NCM2 测试 | 五态 | 缺口 / 备注 |
| --- | --- | --- | --- | --- |
| 本地 ZIP 归档库浏览（`archiver.py`、`archive.py`） | `library/archive_service.py`、`archive_probe.py`；`core/archive_storage.py` | `test_archive_service.py`、`test_archive_probe_c2r1.py`、`test_archive.py`、`test_ui_archive_d85.py` | ② 已部分迁移 | 归档条目身份 / 暂存回读校验替换在位；按完结/字母分组压包编排后置 |
| 版本历史查看（多版本留痕） | `reader.HistoryReader.list_versions/get_current_version`；`ingest/versioning.py` | `test_history_reader_c2.py`、`test_ui_c2_history.py` | ① 已完整迁移 | 版本链 / 当前版本标记在位 |
| 归档条目只读浏览（`list_archive_entries`） | `reader.HistoryReader.list_archive_entries`；`ArchiveEntryRow` | `test_archive_service.py` | ① 已完整迁移 | 条目级身份与回指在位 |
| 归档压包编排 / 清理原始正文 | 无编排服务 | — | ③ 尚未迁移 | 依赖清洗闭环与五级身份（§07 矩阵），后置；归档成功≠可删原始正文 |

## 5. 版本比较 / 查重 / 版本操作（第二优先级）

| NCM1 功能 | NCM2 源码落点 | NCM2 测试 | 五态 | 缺口 / 备注 |
| --- | --- | --- | --- | --- |
| 重复识别 / 查重分组（`dup_scan.py`、`identify.py`） | `library/ingest/dedupe.py` `DedupeResult/lookup`；`register_distinct/revoke_distinct` | `test_d6_c_workflow_version.py`、`test_pending_completion_grouping_b1.py` | ② 已部分迁移 | 指纹 / 不同书排除关系在位；正文相似度（jaccard/containment/shingle）完整指标后置 |
| 同版跳过判定（`version_update.py` `SameEditionSkip`） | `ingest/versioning.py` `is_same_content`；`service.register_version_change/uncertain` | `test_versions_c1.py`、`test_ncm2_p3_3_r4_discard_state.py` | ① 已完整迁移 | 哈希 / 大小 / 版本登记在位；同版正文重合度阈值口径按既有 `version_update.py` 规则 |
| 版本比较报告（`dedupe.compare_files`：哈希/格式/字数/章节/首末章 + verdict 建议） | 版本指标留痕（`BookFileRow.chars/chapter_count/last_chapter`）；无两版对比报告服务 | 无对比报告用例 | ③ 尚未迁移 | 指标字段在位；结构化对比报告 + 建议 verdict 未迁入 |
| 定版 / 保留新版 / 丢弃候选（`VersionUpdateService/Pipeline`） | `service.resolve_candidate`、`pending_service`；定版类合并挂账 | `test_ncm2_p3_3_r4_discard_state.py`、`test_d6_c_workflow_version.py` | ② 已部分迁移 | 候选决议 / 不同书排除在位；批量定版合并编排、旧版清理云端核对后置（UV-6 A2 仅迁重试编排，定版合并挂账） |
| 多卷 / 番外合并（`merge.py`、`merger.py`） | 无合并服务（`tags.py` 的 `merge_groups` 为标签分组，非正文合并） | — | ③ 尚未迁移 | 正文拼接 / 合并校验 / 合并后版本登记未迁入 |

## 6. 广告规则 / 诊断 / 预览 / 确认清洗（第二优先级）

| NCM1 功能 | NCM2 源码落点 | NCM2 测试 | 五态 | 缺口 / 备注 |
| --- | --- | --- | --- | --- |
| 规则词库（手工关键词 + 自定义正则，启停 / 作用域） | `rules/rule_store.py`、`rules/adlexicon.py`、`rules/service.py` | `test_ncm2_c1_rule_store.py`、`test_ncm2_c1_target_scope.py` | ① 已完整迁移 | 词库 CRUD / 作用域在位；导入导出 / 误判回流后置 |
| 规则识别引擎（`adclean.py` 句子判定） | `rules/engine.py`、`rules/suggestion.py`、`ingest/clean.py` | `test_ncm2_p1b_engine.py`、`test_ncm2_p1b_rules_data.py`、`test_ncm2_p1b_service.py` | ① 已完整迁移 | 句子级判定 / 建议在位 |
| 规则诊断与只读预览（`rules_diagnosis` 页） | `rules/ad_diagnosis.py` `diagnose_summary`；`ui/pages/rules_diagnosis_page.py`、`rules_library_page.py`、`rules_catalog_page.py` | `test_ncm2_p1b_ad_diagnosis.py`、`test_ncm2_p1b_suggestion.py`、`test_ncm2_p1b_ui.py`、`test_ncm2_d85_r2_rules_catalog.py` | ① 已完整迁移 | 诊断预览 / 内置规则只读浏览在位 |
| 广告清洗闭环：重扫 → 差异预览 → 人工确认 → 受控写回 → 备份保护 / 还原 | `library/ad_clean_service.py`（scan/preview/confirm/confirm_batch/restore）；`ui/pages/ad_clean_page.py` | `test_c2c5_ad_clean_service.py`、`test_c2c5_r3_ui_loop.py`、`test_ncm2_p2_r2_junk_line.py` | ① 已完整迁移 | 扫描与写回解耦；确认前不改旧资料；备份 + 还原回读核验在位；准入不可用时 fail-closed |
| 简介前缀剥离（P2） | `rules/ad_diagnosis.py` 只读诊断链路 | `test_b2b_intro_clean.py` | ① 已完整迁移 | 纯识别层不写库；简介写回随闭环 |
| 夹缝广告 / 正文批量清洗（`body_clean.py`） | `library/clean_service.py`；`ad_clean_service` 受控写回 | `test_d7_e4_clean_service.py` | ② 已部分迁移 | 受控清洗在位；正文广告密度 / 排版破碎通读判据钩子留后置 |

## 7. 自动任务 / 重试 / 续跑 / watcher（第三优先级）

| NCM1 功能 | NCM2 源码落点 | NCM2 测试 | 五态 | 缺口 / 备注 |
| --- | --- | --- | --- | --- |
| 持久化任务队列 + 九态状态机 | `tasks/repository.py`、`tasks/status.py` | `test_scheduler.py`、`test_recovery.py`、`test_task_entry_integration.py` | ① 已完整迁移 | 排队 / 并发 / 互斥 / 指纹防护 / 取消 / 结果登记在位 |
| 中断恢复 / 待复核重入队 | `tasks/recovery.py`、`recovery_recheck.py`、`task_recovery_runtime` | `test_task_recovery_runtime.py`、`test_recovery_recheck`（相关） | ① 已完整迁移 | 不确定不盲目重放；RUNNING 不当成功 |
| 批量逐条重试编排（`retry_many`） | `tasks/`；UV-6 A2 落地 | `test_uv6_a2_retry_many.py`、`test_d7_e2_r2_overwrite_scheduler.py` | ① 已完整迁移（隔离内） | 普通失败逐条走门禁；单项异常隔离；结果区分成功/失败/跳过；失败原因 redact 脱敏；**隔离内 PASS/CLOSED，非生产验收** |
| 监控目录单次扫描（UV-6 A1） | `library/ingest/watch_scanner.py` | `test_uv6_a1_watch_scanner.py` | ① 已完整迁移（隔离内） | 纯逻辑单次扫描；无线程定时器 / 真实目录监听 |
| 任务类别分组（本地 / 云端 / 临时授权）与模式字段 | `tasks/` 有 source / context_json 留位；无分组视图 | — | ② 已部分迁移 | 调度器在位；分组视图与所属模式字段后置 |
| 常驻 watcher / 定时周期检查 / 失败自动重试调度 / 拆分子任务 | 无常驻线程 / 定时器 / 子任务拆分 | — | ③ 尚未迁移 | 挂账：定时周期检查、自动重试调度、中断自动续跑、常驻 watcher、子任务拆分后置；不新建 A3 |
| 安全拦截事件独立建模 | 审计链路 `tasks/`/`d6_audit_*`；独立拦截事件表未建 | `test_d6_audit_chain.py`、`test_d6_permission_denied_audit.py` | ② 已部分迁移 | 拒绝事件落库在位；独立拦截事件表与事件字段后置（矩阵 03） |

## 8. 删除 / 备份 / 恢复（第三优先级）

| NCM1 功能 | NCM2 源码落点 | NCM2 测试 | 五态 | 缺口 / 备注 |
| --- | --- | --- | --- | --- |
| 本地资料删除 / 软删标记 | `cloud/delete_service.py`、`delete_handler.py`；`library` 写链路 | `test_d7_e3_delete_service.py`、`test_d7_e3_delete_handler.py`、`test_d7_f2_delete_record_action.py` | ② 已部分迁移 | 本地删除经入口票据校验在位；回收站 / 待删区 / 待删队列语义拆分后置 |
| 数据快照备份 / 恢复 / 受控切换 / 保护副本回退（F-4a） | `core/snapshot_backup.py`、`core/backup_storage.py` | `test_d7_f5_backup_restore_rollback.py` | ① 已完整迁移（隔离内） | 数据快照闭环；**数据快照回滚 ≠ 程序文件回滚** |
| 删除前快照留证 / 身份核验 / 分阶段 / 复核 / 补偿 | 无统一删除工作流编排 | — | ③ 尚未迁移 | 矩阵 06：删除工作流服务、快照、身份核验、分阶段、补偿、审计留痕后置（高风险，依赖 04 闸门 / 07 身份） |
| 待删队列（扫描与删除解耦，`purge_queue.py`） | 无对应表 / 服务 | — | ③ 尚未迁移 | 分级扫描产出待删候选后，队列消费链路后置；与评分扫描（§3）联动 |
| 程序文件备份与回滚 | 无（部署专题） | — | ⑤ 前置阻断 | 属部署专题 / F-4c 本体，被 UV-10 + 部署双线阻断，隔离内不施工 |
| 旧版 v0.4.207 共存 / 切换 / 回退 | 无 | — | ⑤ 前置阻断 | F-4c 本体，阻断未解除不开工 |

## 9. 云端账户及文件对账（高风险 / 后置）

| NCM1 功能 | NCM2 源码落点 | NCM2 测试 | 五态 | 缺口 / 备注 |
| --- | --- | --- | --- | --- |
| 云端只读对账 / 一致性核对 | `cloud/reconcile.py`、`cloud/read_service.py`、`local_reader.py` | `test_d7_e1_cloud_reconcile.py`、`test_d7_e1_r1_cloud_read_assembly.py`、`test_d7_e1_r2_http_readonly.py` | ② 已部分迁移（隔离只读） | 隔离装配 / 只读链路在位；真实云端连通未验收 |
| 上传核验清理链路 | `cloud/upload_service.py`、`upload_handler.py`、`upload_transport.py` | `test_d7_e2_upload_service.py`、`test_d7_f3_cloud_isolation_chain.py` | ② 已部分迁移（隔离骨架） | 本地哈希 / 网关在位；远端对象抽象、能力声明、清理前回读重算、补缺跟随后置 |
| 网盘账户 / 凭据密文保存 | `cloud/credentials.py`、`core/crypto.py`、`security/vault.py`、`vault_migration.py` | `test_d7_e4_crypto_vault.py`、`test_d7_e4r1_vault_migration_assembly.py`、`test_d7_e4r1_vault_unlock.py`、`test_d7_e4_vault_migration.py` | ② 已部分迁移（隔离内） | Vault 加解密 / 锁定 / plain→encrypted 迁移隔离演练在位；真实凭据维护与生产写入后置 |
| WebDAV / Cloudreve / S3 适配 | `cloud/base.py`、`http_transport.py`、`cloudreve.py`、`s3.py` | `test_d7_e1_r3_credential_scheme.py`、`test_d7_e1_r4_loopback_host.py` | ④ 有实现未达实际可用 | 隔离传输 / 凭据方案在位；真实后端连通、回读核验、条件操作未验收；**小蓝 Cloudreve/WebDAV 优先，缤纷 S3 继续暂停** |
| 云端删除独立闸门 / 预览 / 确认 | `cloud/delete_transport.py` 拒绝口径 | `test_d7_e3_delete_handler.py` | ⑤ 前置阻断 | 云端删除 fencing 未落地前一律保留待人工核对；办公模式禁止云端删除触发 |
| 百度网盘 Cookie / 分享下载 | 无 | — | ③ 尚未迁移 | 外部非官方通道，后置 |
| 备份网盘镜像 / 设备共享同步 / 手机脚本 | 无 | — | ③ 尚未迁移 | 后置；设备同步跨机场景不在本批范围 |
| 账户切换 / 连接实测 | 隔离凭据方案测试 | `test_d7_e1_r3_credential_scheme.py` | ④ 有实现未达实际可用 | 真实账户连通实测后置 |

## 10. 第一批可开工项核定与依赖判定

### 10.1 隔离内不被阻断、可优先推进的本地缺口

按任务优先级（导入/书库 → 归档/版本/清洗 → 自动任务/删除/备份 → 其他）复核当前源码：

- 第一优先级 TXT/ZIP 导入与书库浏览/筛选/统计/编辑：服务层已基本完整（§1、§2 ①/②），剩余 FTS 全文检索、拼音排序键、列布局持久化属增强项，不阻断日常本地浏览。
- 第二优先级归档/版本/清洗：版本历史、规则词库、诊断、清洗闭环在位（§4、§6 ①）；归档压包编排、版本对比报告、查重相似度指标后置。
- 第三优先级本地删除/快照恢复：本地删除与数据快照在位（§8 ①/②）；删除工作流编排、待删队列后置。

### 10.2 候选第一批：分级打星只读扫描（dry-run，不写库）

- **NCM1 依据**：`modules/rating_scan.py`——三档铺底（1 待删候选 / 2 两星普通 / 3 三星重点人工抬）+ 0 存疑；扫描与写回解耦；元数据不全不压档、乱码换编码救回不压档、来源平台只作画像标签。
- **NCM2 现状**：`BookRow.rating` 字段与 `author_pending/title_flagged` 在位；无独立扫描服务（§3 评分行为 ③）。
- **可隔离内做的最小子集**：只读扫描服务——取在册当前正本 → 按台账已有字段（title/author/chars/chapter_count/sha256/size/tags/completion）判级与风险信号 → 同哈希聚合标副本 → 产出定级结果与汇总；**dry-run 不调用 Writer、不写 `books.rating`、不写文件、不触云端**。
- **字段适配前置核实点**（开工前须逐项确认）：
  1. NCM2 台账无 `head_sample/tail_sample/encoding/parse_state` 列；首尾样例与编码须经 `PreviewService` 按需只读取得，不臆造台账字段。
  2. 乱码 / 填零损坏判据复用 `ingest/encoding.py` `decode_bytes`；救回不压档，救不回才判损坏。
  3. 重复副本按 `sha256` 聚合，正本优先有本地位置者，副本标 `copy`；空哈希不计。
  4. apply 回填（写 rating/reason/platform/author_pending/title_flagged）后置到受控写回批次，复用既有 Writer + 审计闸门，不在只读扫描批内落地。
- **边界**：不新建 ORM 表；不判企业级 / 多人 / 跨机器；不连正式库 / 云端；扫描前后文件字节与数量不变。

### 10.3 明确不在本批范围（阻断或后置）

- 程序文件备份回滚、旧版共存切换、DB downgrade 迁移链：**⑤ 部署专题 / F-4c 阻断**，不开工。
- 真实云端适配连通、云端删除、生产凭据维护、对账写删：**高风险后置**，隔离只读骨架不冒充生产可用。
- FTS 检索、EPUB/PDF/MOBI 解析、多卷合并、拆书、OPDS/HTML 索引发布、设备同步、百度通道：**③ 尚未迁移**，按后续专题顺序立项。

## 11. 未验证声明与边界

- 本轮未改 `src/ncm2/`、`tests/`、配置；未连真实 Cloudreve/WebDAV/S3，未用真实凭据，未操作正式数据库与用户资料，未做正式发布 / 安装 / 回滚。
- 已关闭批次（F-1、F-2、F-4a、F-5a/b/c、F-4b、审计 8.2、UV-6 A1/A2、UV-7B-IMPL、D-WIN 0/1A/1B/1C-R1 等）继续有效，不重开、不返工。
- UV-10、部署专题、F-4c 维持 BLOCKED；本总表不解除任何前置阻断，不启动 F-4c 本体，不进入 G。
- 上述 ①/② 判定均为隔离环境服务层与单测口径，不等于打包验证通过或用户试用可用；真实产品可用性须以真实打包版本复测 TXT/ZIP 导入与主要 UI 功能为准。
- 本盘点为豆包隔离环境只读复核，不构成 ChatGPT 独立复核结论。
