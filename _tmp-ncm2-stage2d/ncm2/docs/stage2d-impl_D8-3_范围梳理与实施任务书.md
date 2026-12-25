# D8-3 范围梳理与实施任务书（仅范围梳理，不含实现）

> 性质：本文件是 D8-3 开工前的范围梳理与候选任务书，**不写业务代码、不启动实现**；结论按【已确定】【待确认】【建议】三档标注，设计建议与待确认事项不作为已决需求。
> 基线：NCM2 当前 HEAD `d48b21b1b8d8267f2af0f6be57a0e794fc51496b`（D8-2 R1 复核整改已关闭）；NCM1 参考源码固定版本 `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`，目录 `_tmp-ncm1-source-audit/`；NCM2 工程目录 `_tmp-ncm2-stage2d/ncm2/`。
> 口径：先核对两侧实际源码与既有设计记录，不凭功能名称或此前总结推断；每项结论回指源码路径或设计文档。未改 D4–D7 安全机制，不放宽授权、审计、fail-closed；不连正式库、正式资料目录或真实云盘；缤纷 S3 继续暂停，不上传、不分流、不迁移、不对账修复、不删已有对象。
> 状态：停在待 ChatGPT 独立审核；本文件通过前不进入 D8-3 编码。

## 0. 既有材料依据（本轮梳理的事实来源）

| 编号 | 材料 | 位置 |
|---|---|---|
| M1 | NCM 2.0 新旧功能映射表（P01–P14 / D1–D18 / A01–A22 / H01–H16 / B01–B06 / 表与模块域） | `docs/NCM2.0_新旧功能映射表.md` |
| M2 | 第二阶段专题覆盖矩阵（02 数据层 / 03 任务中心 / 04 闸门 / 05 上传核验 / 06 删除 / 07 清洗版本 / 08 凭据 / 09 UI / 10 测试） | `docs/NCM2.0_第二阶段专题覆盖矩阵.md` |
| M3 | 第二阶段业务实施顺序（批次 A–F 路线、依赖链、风险分级、后置与禁止事项） | `docs/NCM2.0_第二阶段业务实施顺序.md` |
| M4 | D8-1 待整理迁移功能映射（3.1–3.6 待后续整合清单） | `docs/stage2d-impl_D8-1_待整理迁移_功能映射.md` |
| M5 | D8-2 资料管理功能映射（6.3 本批明确不迁入清单） | `docs/stage2d-impl_D8-2_资料管理_功能映射.md` |
| M6 | NCM1 源码审计目录 | `_tmp-ncm1-source-audit/source/novelcloud/` |

## 1. NCM2 现状盘点（改造前基线，只读核对）

### 1.1 已落地的服务与页面（`src/ncm2/`）

| 层 | 现状 | 位置 |
|---|---|---|
| 资料只读浏览 | `LibraryReader` 列表 / 筛选 / 排序 / 分页 / 列管理 / 搜索穿透；`LibraryPage` 表格 | `library/reader.py`、`ui/pages/library_page.py` |
| 待整理核心闭环 | `PendingService`：待确认列表、版本/候选对照、`confirm_books`、`resolve_candidate`；`PendingPage` | `library/pending_service.py`、`ui/pages/pending_page.py` |
| 本地元数据写回 | `Writer`：单条 / 批量预览（只读不落库）、`METADATA_WRITE` 许可写回、撤销；`records_page` 操作记录 | `library/writer.py`、`ui/pages/records_page.py` |
| 本地入库流水线 | `IngestService.import_paths`：文件 / 文件夹递归枚举、路径守卫、指纹、编码回收、元数据提取、查重候选、幂等落库；`build_import_handler` 注册到调度器 | `library/ingest/service.py`、`library/ingest/handler.py` |
| 归档服务 | `ArchiveService` + 归档任务 handler；`ArchiveEntryRow` | `library/archive_service.py` |
| 清洗闭环编排（Mock） | `CleanService`（A06 链路编排，注入内存 Mock 适配器，默认本地事务，不自动触发云端） | `library/clean_service.py` |
| 云端服务（Mock 编排） | 对账 `reconcile.py`、上传 `upload_service.py`、删除 `delete_service.py`；传输均为内存 Mock，真实 HTTP 归后续 | `cloud/` |
| 安全 / 授权 / 审计 | 入口、许可、上下文、策略闸门、审计、凭证迁移、Vault；Action→Kind 单一映射表 | `security/` |
| 任务中心 | 调度器、状态机、仓储、恢复、授权任务服务 | `tasks/` |
| 页面装配 | 主窗现有：资料 `LibraryPage`、详情 `DetailPage`、任务 `TasksPage`、记录 `RecordsPage`、待整理 `PendingPage`；**无导入队列页、无规则词库页、无账户/密码页、无归档浏览页** | `ui/main_window.py`、`ui/app.py` |

### 1.2 动作开放状态（`security/action_mapping.py`）

- 已开放分发：`READ_LOCAL`、`METADATA_WRITE`、`LOCAL_WRITE`、`LOCAL_DESTRUCTIVE`、`CLOUD_READ`、`CLOUD_DOWNLOAD`、`DOWNLOAD_BAIDU`。
- 映射 `None`（本批未开放，分发拒绝“未开放”）：`CLOUD_UPLOAD`、`CLOUD_SYNC`、`CLOUD_MOVE`、`CLOUD_DELETE`。
- 未知 Action / 未知 Kind 一律拒绝；持久化授权核验按原始 Action 比对，不按 Kind 代替授权语义。

## 2. 候选能力逐项梳理

> 档位说明：【已确定】＝既有源码 / 设计记录已明确归属或排除；【待确认】＝行为未实测、归属或口径需项目负责人拍板；【建议】＝基于既有路线提出的候选方向，须审核确认后才进入实现。

### 2.1 重复检查（查重 / 分组对照）

| 项 | 结论 |
|---|---|
| 档位 | 【已确定】**排除出 D8-3**，既有设计指向 D11 分组对照。 |
| NCM1 原有行为与依据 | ① `modules/dedupe.py`：`compare_files(new, old)` 输出 `CompareReport`（同书 / 完全重复 / 建议采用 / 建议留当前 / 人工检查），**只读建议，不自动覆盖、不自动删除**；`guard_cleanup` 清理保护判定。② `modules/dup_scan.py`：`DupScanner` 先剥广告再比，首章标题 / 正文 4 字滑窗包含度 / 开篇 3 字 Jaccard / 简介相似 + 人名重合，阈值判同书 / 不同书 / 不确定，不确定留人工。③ `modules/library.py:188` `name_conflict_of(files)` 同名跨书撞名提示。 |
| 设计归属 | 映射表 A02「dedupe 重复检查」结果进 D11 `SameBookDialog`（`dialogs.py:1691`）；本地查重办公侧；矩阵 07 身份一致性。 |
| NCM2 现状 | `library/ingest/dedupe.py` 仅作为入库期候选标记的内部比对；无独立查重扫描入口、无分组对照视图、无免查重对的界面操作。`CandidateRow` / `DistinctPairRow` 表已存在。 |
| 风险 | 查重结论影响后续定版 / 合并 / 删除；误判会导致跨书合并或误删。 |
| 处置 | D8-3 不并入查重扫描、不并入 D11 分组对照；该能力随 07 身份 / 待整理后续批次另行准入。 |

### 2.2 四项高级版本动作

> 来源：M4 §3.1–3.4；M5 §6.3 再次明确未迁入。四项均【已确定】排除出 D8-3，不用简化版替代，不自动改变用户已作出的版本选择。

| # | 动作 | NCM1 原有行为与源码依据 | 数据依赖 | 安全风险 | NCM2 现状 | 档位 |
|---:|---|---|---|---|---|---|
| 1 | 字数 / 章节 / 序列一键定版（批量选留版本） | ConfirmPage 提供「按字数最多 / 文件最大 / 章节最多」一键批量定版；`modules/version_update.py:97` `enqueue_keep` 单本留版、`:112` `enqueue_keep_bulk(picks)` 批量入队；页面策略键 `size/chars/chapters/seq` | 候选 / 版本留痕、文件指纹、云端定位；留版丢弃属本地破坏性操作 | 可能误把撞名的别的书移入回收；**必须先有第 3 项跨书判定作为前置保护** | `PendingService` 无批量选留方法；三列统计量仅落库供比较展示，不据此自动定版 | 【已确定】排除；前置依赖未满足 |
| 2 | 整组拆成独立书 | 把被误合并到同一条记录的一组文件 / 版本拆成各自独立的书；分段识别 `modules/identify.py`；NCM1 页面 / 服务侧拆分动作未在前期盘点中形成独立服务函数 | 书 / 内容 / 文件分组关系、候选与版本留痕重建 | 分组重建涉及元数据与正文归属变更，破坏性写操作，需授权、审计与回滚保护 | 无拆书编排 | 【已确定】排除 |
| 3 | 同名不同书跨书判定 | `modules/library.py:188` `name_conflict_of(files)` 按作者种类 + 字数比值 ≥2 倍判定撞名多本书 | 作者识别键、字数 / 章节统计 | 判定结果决定是否允许自动定版；误判导致跨书合并或误删 | 无冲突风险标记输出 | 【已确定】排除；是第 1 项的前置校验 |
| 4 | 本地优先记忆（连载偏好旧版等人工选择记忆） | `modules/library.py:224` `serial_prefer_old(row)` 连载新旧版默认建议（更号优先，无更号时字数 / 章节兜底留旧版）；人工对版本 / 重复项的既有选择被记录沿用 | 版本关系、更号 / 字数 / 章节、既往决议记录 | 偏好规则只能作为建议，最终选择仍由用户决定，不得自动落定 | 候选 / 版本建议层无“建议留版”标记 | 【已确定】排除 |

**关联后置项（M4 §3.5–3.6，同样不进 D8-3）**：待整理页内联编辑元数据（改名 / 改作者 / 改完结）；删除 / 退回资料 / 移入回收站等破坏性更多操作（`LOCAL_DESTRUCTIVE`，需一次性授权 + 审计 fail-closed）。

### 2.3 导入：TXT / 文件夹 / ZIP / RAR 及其他导入入口

#### 2.3.1 NCM1 导入能力盘点（`ui/pages.py:2961` `ImportPage`；`modules/importer.py` `ImportCenter`；`modules/pipeline.py` `ImportPipeline`；`modules/archive.py` `ArchiveExtractor`）

| 导入入口 | NCM1 行为与依据 |
|---|---|
| 导入文件… | `_pick_files` → `enqueue`；受理 `NOVEL_EXTS`（`.txt/.epub/.mobi/.azw/.azw3/.pdf`）与 `ARCHIVE_EXTS`（`.zip/.rar/.7z/.iso/.tar/.dzip`）；常量 `constants.py:8–9` |
| 导入文件夹… | `_pick_folder` → `enqueue_folder`，`recursive` 递归；`importer.py:220` |
| 按包正则导入… | `_pick_archive_with_rule`：给单个压缩包指定文件名正则，可先正则清洗，也可用命名分组直接取书名 / 作者 |
| 百度分享导入… | `_import_baidu_share`：读百度分享链接，转存到网盘临时目录后下载，再解压 / 识别 / 入库；`D18` 百度账号凭据 |
| 百度账号… | `_configure_baidu_account`，百度 Cookie 凭据录入 |
| 打开 Inbox | 打开本地收件目录（无写操作） |
| 看上一批结果 | `_show_last_import_result`：批次结果页签回看（留库 / 待确认 / 重复 / 失败） |
| 监控目录 | 增 / 移除监控目录；`start_watching` 定时扫描，文件大小稳定后自动导入；`H15`/`B04` |
| 解压后端 | 内置 `zipfile` 解 ZIP；RAR / 7Z / 加密 ZIP 走外部 7-Zip CLI（`7z.exe/7za.exe/NanaZipC.exe`），`archive.py:4、172` `find_seven_zip`；文件头识别 `archive.py:90` `is_archive_file` |

#### 2.3.2 NCM2 现状（`library/ingest/service.py`、`library/ingest/archive/`）

| 能力 | 现状 | 依据 |
|---|---|---|
| TXT 入库 | 已受理：`_TXT_SUFFIX == ".txt"`，走 `_process_one` | `service.py:65、197` |
| 文件夹递归 | 已受理：`rglob("*")` 递归枚举，逐项重新过守卫 / 来源根，软链条目拒绝 | `service.py:144–156` |
| ZIP | 已受理：`_ZIP_SUFFIX == ".zip"`，`_ingest_archive` 走 `zip_extractor` | `service.py:66、201`、`archive/zip_extractor.py` |
| RAR | **显式 unsupported**：`rar_backend_available()` 统一返回 False；原因注明 rarfile 未安装、无 unrar/7z/bsdtar、外部 `unar` 未通过条目限额 / 路径穿越 / 软链 / 隔离目录安全校验 | `archive/rar.py:19–36`、`service.py:67、203` |
| 7z / tar / gz / bz2 / xz | unsupported，暂不受理 | `service.py:68、205` |
| EPUB / MOBI / PDF / AZW | 归“暂不支持的文件类型”；`parsers/` 仅有 txt 解析线 | `service.py:207`；NCM1 `modules/parsers/epub.py`、`pdf_mobi.py` 未迁入 |
| 同名 JSON sidecar | 随同名 TXT 配对，不单独入库 | `service.py:199` |
| 导入任务接线 | `build_import_handler` 已注册调度器；**无导入队列页面、无批次结果回看视图**；任务创建只能经 `GrantedTaskService`，不提供 `scheduler.submit` 直提交入口 | `app.py:106–117`、`handler.py` |
| 监控目录 watcher | NCM2 无后台 watcher | M2 03 / M3 批次 B |

#### 2.3.3 分档结论

| 子项 | 档位 | 说明 / 边界 |
|---|---|---|
| 导入入口 UI（选择文件 / 文件夹 → 既有 `IngestService`；批次结果只读回看） | 【建议】候选 | 后端流水线与 handler 已存在，缺口是本地链路的入口页面与结果展示；默认不改变 NCM1 入库判定与步骤顺序，只迁移入口、分组与结果呈现。是否在 D8-3 落地须审核拍板。 |
| RAR 后端接通 | 【待确认】 | 前置：先在隔离环境完成外部解压后端的条目限额、路径穿越、软链、隔离目录约束安全测试，再接 `rar_backend_available()` 开关；未通过前维持 unsupported，不假装支持。 |
| 7z / tar 等压缩包、EPUB/MOBI/PDF 解析 | 【待确认】 | 依赖对应解析后端与安全校验；本批不擅自纳入。 |
| 按包正则导入 | 【已确定】排除出 D8-3 | 涉及正则规则与命名分组提取，归属规则 / 识别整理链路；规则入库口径【待确认】（M1 P12/D8）。 |
| 百度分享导入 / 百度账号 | 【已确定】排除出 D8-3 | 百度为独立历史例外通道，办公默认禁止，不并入临时授权通道（M1 P02/D18）；授权态与连通性未联网核实。 |
| 监控目录自动导入 watcher | 【待确认】 | 是否夹带云端触发【待核实/P0】（M1 H15/B04；M2 03）；在该问题核实前不迁入后台自动导入。 |
| 上一批结果回看（只读） | 【建议】候选 | 若导入入口落地，结果页签沿用 NCM1 留库 / 待确认 / 重复 / 失败分组；只读，不夹带批量处置。 |

### 2.4 广告清洗与规则词库

#### 2.4.1 NCM1 实现盘点

| 模块 | 职责与依据 | 写 / 只读 |
|---|---|---|
| `modules/adclean.py` | 书头 / 书尾 / 简介 / 正文共用规则：`is_ad_line`、`strip_ad_spans`、`match_body_rule`、`is_body_ad_line`、`clean_body`、`clean_head`、`diagnose_body`；夹心广告按句 / 片段判定 | 判定 + 纯函数清洗 |
| `modules/adlexicon.py` | 用户自定义广告关键词 / 正则叠加表；`set_extra_ad_keywords/set_extra_ad_patterns`、`hit_extra_ad`；由 `RuleStore` 持久化到 `rules.json`，启动与规则变更时注入；四处清洗判定叠加该表 | 用户规则叠加 |
| `modules/body_clean.py` | `BodyCleanService` 正文广告批量清洗：遍历本地当前文件，剔除夹缝广告 / 导航 / 署名行；**默认 `dry_run=True`** 只扫描命中样本与统计；写回前原件备份到 `Backup/body_clean-<时间戳>/`；清洗后短于原文 60% 判疑似误杀跳过不写 | 批量写回（带保守保护） |
| `modules/intro_clean.py` | `IntroCleaner` 回到文件开头重抽简介（归档书从 ZIP 流式读不落盘）；不清洗旧文本本身，重抽比删更干净 | 简介重抽 |
| `modules/titleclean.py` | `clean_title` 只给可核对的修正建议，高风险交人工；只算不改 | 只读建议 |
| `modules/byline.py` | `extract_author_byline` 文内署名候选提取；抓不到返回空串，不猜测 | 只读提取 |
| `modules/rules.py` | `RuleStore`：版本标记词库 `lexicon`、文件名 / 章节清理正则 `rules`、广告关键词 `ad_keywords`；`rules.json` 导入 / 导出 / 启停 / 调优先级；`check_pattern` ReDoS 风险检查（拒嵌套量词 / 超长模式，有限长度文本执行） | 规则持久化 |
| `modules/ad_gen.py` | `generate_ad_rule`：从粘贴广告原文启发式提炼候选正则（变量抽象通配、中文话术留锚点）；须在原文自测命中 + 过 ReDoS 检查，人工确认后保存；提炼不出中文锚点退化为关键词子串 | 规则生成（人工确认保存） |
| `ui/pages.py:7359` `RulesPage` | 三分区：左侧版本标记词库；右侧文件名 / 章节清理正则 + 正则测试实验室；广告清洗区（广告段生成规则 + 关键词增删） | 规则维护页 |

#### 2.4.2 NCM2 现状

| 能力 | 现状 | 依据 |
|---|---|---|
| 内置基础清洗 | `library/ingest/clean.py`：`clean_body`、`clean_summary` 内置规则清洗；`CleanService` 记录 `rule_version` 规则版本指纹 | `ingest/clean.py`、`orm.py:833` |
| 用户自定义规则持久化 | **无**：ORM 无规则 / 词库 / 关键词表；无 `rules.json` 读写；无 `RuleStore` / `adlexicon` 对应物 | `library/orm.py` 表清单；`src/ncm2/` 检索无 `rules.json/lexicon/ad_keyword` |
| 规则生成 / ReDoS 检查 | 无 `ad_gen`、无规则测试实验室 | — |
| 规则词库页面 | 无 `RulesPage` 对应视图 | `ui/pages/` |
| 批量清洗实写 | `CleanService` 为 E4 闭环编排（Mock 适配器、默认本地事务、冲突停止 / 失败留场 / 回读哈希 / 幂等）；不自动触发云端上传 / 删除 / 覆盖 | `library/clean_service.py` 头部注释 |

#### 2.4.3 分档结论

| 子项 | 档位 | 说明 / 边界 |
|---|---|---|
| 规则词库本地只读浏览（版本标记词 / 内置正则 / 广告关键词的现状展示） | 【建议】候选 | 对齐 M3 批次 B“规则与词库本地只读浏览先行；编辑后置”；只读不构成规则入库决策。是否在 D8-3 落地须审核拍板。 |
| 用户规则增删 / 启停 / 优先级 / 导入导出 | 【待确认】 | 规则存本地 `rules.json` 还是入库全局【待确认】（M1 P12/D8）；涉及规则变更回调与手机脚本联动，归属未拍板前不实现。 |
| 广告段生成候选规则（`ad_gen`）与 ReDoS 测试实验室 | 【待确认】 | 依赖规则持久化口径；生成结果须人工确认保存，不自动生效。 |
| 批量清洗实写闭环（`body_clean` 链路 / A06 重传替换归档 / 旧版处置） | 【已确定】排除出 D8-3 | 归属 07/E4 清洗闭环；**不得擅自确定自动清洗闭环的触发条件、LocalMode 例外或授权动作范围**；云端重传 / 备份盘写入须单独经 CLOUD_* 授权、对象范围授权、确认与审计。 |
| 简介重抽、书名建议、署名提取（只读 / 建议类纯函数） | 【待确认】 | 可作为识别整理链路的纯函数候选；是否随识别批次迁入另行准入，本批不实现。 |

### 2.5 批量写操作与云端动作分组

#### 2.5.1 NCM1 动作分组（M1 A01–A22）

| 分组 | 动作（ID / 文案） | 归属与风险 |
|---|---|---|
| 本地元数据写回 | A03 标记完成、A08 识别分类、A17 按文件名识别、H01 分级打星、A09 简介重刷预览、A11/A12 导出 CSV/JSON | 只改本地记录 / 预览不回填；普通—重要 |
| 本地破坏性 | A13 移入最近删除、删除 / 退回、待删队列清除、A19 清空已判重区 | 可恢复 / 不可恢复须分开；高风险，06 删除工作流 |
| 云端上传 / 补缺 | A14 上传选中到主网盘、A15 上传全部待上传、A16 同步备份盘（只补缺不重传已有） | 高风险，05；居家（办公走临时例外） |
| 云端留档 / 移动 | A20 旧名对象挪 `_旧版/书名` 留档（只留档不删） | 高风险，05 云端 MOVE |
| 清洗闭环 | A06 自动清洗并同步、A07 精洗复核 | 07 + 05 + 06 + 04，高风险 |
| 整库批量投递 | `modules/bulk_delivery.py` `BulkDelivery`：本地硬链接拼 A-Z 目录树，交 Cloudreve 客户端排队上传，传后 `reconcile` 只读 PROPFIND 登记已校验 | 特殊批量，依赖挂载盘与客户端队列 |
| 产物发布 | A21 导出手机脚本、A22 发布目录（索引 JSONL.GZ + HTML） | 本地生成 / 云端发布拆分 |

#### 2.5.2 NCM2 现状

- 本地元数据批量写回已落地：`Writer.preview_batch` + `execute_in_batch`，整批授权占用受控批次上下文（D5-R2 P0），`METADATA_WRITE`，可撤销；`test_writer_batch_scope.py` / `test_writer_batch_task.py` 覆盖。
- 云端上传 / 删除 / 对账服务为 Mock 编排，未接真实传输；`CLOUD_UPLOAD/SYNC/MOVE/DELETE` 在映射表中 `None` 未开放。
- 批量选择范围（选中 / 全部 / 单包）与既有 `Writer` 批次 scope 的对齐口径，现有实现仅覆盖传入 book_id 的批量元数据编辑。

#### 2.5.3 分档结论

| 子项 | 档位 | 说明 / 边界 |
|---|---|---|
| 新增批量修改 / 删除 / 覆盖 / 云端写入口 | 【已确定】排除出 D8-3 | 本批不新增受保护副作用动作；既有写回仍走 M5b 入口 + 许可 + 审计闭环，不绕过。 |
| 云端动作分组梳理（上传选中 / 全部待传 / 备份盘补缺 / 旧名留档 / 整库投递） | 【建议】仅做现状与分组呈现梳理 | 不实现真实云端动作；分组归属、对象范围、授权类型待 04 闸门生产接入与 05 批次准入后再定。 |
| 批量选择作用域（选中 / 全部 / 单包）对齐 | 【待确认】 | 与既有 `Writer` 批次 scope、06 删除队列的作用域口径统一前，不新造批量范围语义。 |
| LocalMode 例外 / 办公居家授权动作范围 | 【待确认】 | 不擅自确定；归属 04 模式上下文与临时授权模型设计。 |

## 3. D8-3 建议范围（候选，须审核拍板后生效）

> 以下为基于既有路线提出的**候选块**，均为【建议】，不是已决需求；每块默认保留 NCM1 既有业务行为，只迁移入口、模式、分组与步骤呈现，不改变判定口径。

| 候选块 | 内容 | 依赖 | 风险 / 正式数据 | 备注 |
|---|---|---|---|---|
| C1 本地导入入口与批次结果回看 | 文件 / 文件夹选择接入既有 `IngestService`；批次结果只读分组（留库 / 待确认 / 重复 / 失败）；不新增解压后端、不接 watcher、不接百度 | 既有 IngestService / handler；M6 调度；M5b 入口 | 普通—重要；否（隔离库 + 隔离资料目录） | 若落地，RAR/7z/EPUB 等维持现状 unsupported 并明示原因 |
| C2 规则词库只读浏览（候选） | 内置规则 / 词库 / 关键词现状只读展示；不含增删改、不含规则入库 | 02 台账模型；09 UI | 普通；否 | 规则持久化口径拍板前不做编辑 |
| C3 云端 / 批量动作分组呈现梳理（文档级） | 把既有动作按本地元数据 / 本地破坏性 / 云端上传补缺 / 云端留档 / 清洗闭环 / 产物发布分组，标注开放状态与未开放项 | M2 04/05/06/07；M1 动作表 | 普通；否（仅梳理，不实现） | 不产生新副作用入口 |

**明确不进入 D8-3 的范围**：重复检查 / D11 分组对照；四项高级版本动作；待整理页内联编辑与破坏性更多操作；按包正则导入；百度分享 / 百度账号；监控目录 watcher；RAR/7z/EPUB 等未通过安全校验的解析后端；规则编辑与入库；批量清洗实写闭环；任何云端上传 / 下载 / 删除 / 覆盖 / 迁移 / MOVE / 补缺；整库批量投递与产物云端发布。

## 4. 前置依赖

| 依赖 | 现状 | 影响候选块 |
|---|---|---|
| 02 台账只读 / 可写模型 | 已落地（books / files / versions / candidates / distinct pairs 等） | C1/C2 |
| M6 任务中心调度 / 状态 / 恢复 | 已落地 | C1（导入任务入队与回看） |
| M5b 统一入口 / 许可 / 审计 | 已落地；生产上下文提供者 / 授权持久化 / 临时授权模型见 M2 04 | 所有写 / 副作用动作 |
| 04 闸门生产接入（上下文提供者、授权持久化、临时授权绑定） | 部分实现；未完成 | 任何云端写、本地破坏性动作（本批均不实现，仅记录前置） |
| RAR / 外部解压后端安全校验 | 未完成（`archive/rar.py` 边界记录） | 解压类后端接通 |
| 规则持久化口径（本地 rules.json vs 入库全局） | 【待确认】 | C2 编辑能力 |
| 07 五级身份 / 版本留痕 | 部分实现 | 清洗闭环、批量定版（本批排除） |

## 5. 隔离测试方案（D8-3 若获准实现时执行；本轮不写测试代码）

- **环境**：隔离 SQLite、临时资料目录、虚构数据；`QT_QPA_PLATFORM=offscreen`；不连正式库、正式资料目录、真实云盘。
- **C1 导入候选**：TXT 单文件、多文件、文件夹递归（含子目录 / sidecar JSON）、ZIP 夹具；断言落库身份 / 指纹 / 幂等跳过（同路径同哈希不重复入库）；单条失败不阻断其余；RAR / 7z / EPUB 等断言进入 unsupported 并带明确原因，不假装支持；批次结果分组与实际一致；取消检查可中断。
- **C2 只读候选**：规则 / 词库展示只读；无写库路径；隐私脱敏回显沿用既有 `PresentationController`。
- **安全回归**：不经入口触达适配器写 / 删 / 替换的路径测试；未开放 Action 分发拒绝；审计意图持久化失败 fail-closed；拒绝路径 Mock 传输调用次数为零。
- **既有回归**：D8-1 待整理迁移、D8-2 资料管理、Schema 13→14 迁移、既有 reader / UI 装配 / 隐私脱敏、D4–D7 安全测试全部保留并通过；断言不删减、不放宽。
- **性能口径**：导入枚举与入库不一次性读取全部正文；大规模分页 / 目录扫描性能列入后续验证。
- **双环境记录**：Linux offscreen 实测；Windows 未运行须如实标注，不以 Linux 结果替代。

## 6. 验收标准（D8-3 实现准入后对照）

1. 范围边界与本文件 §3/§2 一致：排除项未混入；建议项落地前有明确拍板记录；待确认项未被当成已决需求。
2. 所有数据来自隔离库 / 隔离目录真实读取，无静态演示数据、不伪造字段值；空值 / 未知 / 缺失元数据按兜底口径呈现。
3. 新增写 / 副作用动作一律经既有执行入口、许可签发 / 消费、审计留痕；审计不可用时 fail-closed；未开放云端动作保持拒绝。
4. 既有 NCM1 行为保留：步骤顺序、分组命名、判定口径不被简化改变；差异项在映射文档逐项记录。
5. 隔离测试覆盖 §5 全部候选块；既有测试全绿；Linux / Windows 结果分别记录。
6. 不连接正式库 / 正式资料 / 真实云盘；缤纷 S3 已有对象保持原样，不上传 / 分流 / 迁移 / 对账 / 删除。
7. 交付含：功能映射表、变更文件清单与 diff、逐字段 / 动作实现说明、定向与全量回归日志、固定提交 SHA 与 Raw 指纹、未实现 / 未验证边界说明。

## 7. 未实现 / 未验证边界（如实记录）

- NCM1 部分行为未在隔离环境实测（云端探针、自动云端触发、备份失败回滚、百度连通性、watcher 夹带判定），相关结论标【待确认】，不写成通过。
- 规则是否入库全局、规则变更与手机脚本联动口径、批量选择作用域统一口径、LocalMode 例外与授权动作范围，均待项目负责人拍板。
- 本轮未改动任何源码、测试与既有提交；未运行业务回归；无新增测试证据。

## 8. 提交与核验（本轮仅范围文档）

- 本轮交付：本范围梳理文档 1 份；不新增业务源码 / 测试 / 配置。
- 提交链（连续父子）：
  - 基线（D8-2 R1 关闭）：`d48b21b1b8d8267f2af0f6be57a0e794fc51496b`；其后并入只读调研修订笔 `9846af8d1dccfc650bfb863ef06e8a29c604d9e6`（父 `d48b21b`，仅一份 BookOrbit 审核修订 md，无源码改动）。
  - 本轮范围文档笔：`72942e03c41de38b3cd16ba02e6b40170bbc2953`，父 `9846af8d1dccfc650bfb863ef06e8a29c604d9e6`。
- 首笔文档指纹（`git show 72942e0:<rel>` 与 Raw 下载逐字节比对一致）：26887 字节；SHA-256 `0e5a347b07f7d0be42d2d4f7c67d9e96e540158e84cd267be5e9186293137b80`；HTTP 200，Content-Length 与下载字节一致。
- Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_D8-3_范围梳理与实施任务书.md`（中文段百分号编码）。文档回填本节后产生的第二笔 blob 哈希不在本文档内自引用。
- 完成后停在待 ChatGPT 独立审核状态；不宣布 D8 整体通过、不销账 UV-5、不进入 D8-3 实现。
