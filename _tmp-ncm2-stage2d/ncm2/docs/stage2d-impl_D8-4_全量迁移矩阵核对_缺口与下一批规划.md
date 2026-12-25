# NCM 2.0 D8-4 全量功能迁移矩阵核对 · 缺口清单与下一批规划（仅盘点，不含实现）

> 性质：本轮只做盘点、对照与规划，**不写业务代码、不启动实现、不修改既有提交**。
> 基线：NCM2 当前 HEAD `58942f85e4ac0b1db1dc8b52f4fe7525f1e8b6cd`（D8-5 R1 归档浏览与版本历史只读视图已复核通过、批次关闭）；NCM1 参考源码固定 SHA `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（`_tmp-ncm1-source-audit/`）。
> 核对口径：逐项对照 NCM2 当前实际源码 `src/ncm2/`、`tests/` 与已验收交付记录；区分六档（S1 已迁入·有证据 / S2 已实现·未充分验证 / S3 仅 UI·占位 / S4 尚未迁入 / S5 暂缓 / S6 明确不支持）。未在隔离环境实测的能力不标 S1；占位/Mock 不标已迁入可用；规划文档、UI 占位、接口占位或未验证功能不标已完成。
> 配套矩阵：`docs/NCM2.0_新旧功能映射表.md`（本规划文档只补缺口、依赖、候选与证据索引，不另建重复台账）。
> 边界：不连正式库、正式资料目录或真实云盘；不做真实上传/下载/删除/覆盖/迁移/清理；缤纷 S3 继续暂停；不擅自启动 R2 / C2 / C3 / D11 或其他实现批次；不重开已通过的 D8-1 / D8-2 / D8-3 C1 / D8-5 R1。

## 1. 现状总览

### 1.1 已验收关闭的批次

| 批次 | 落地能力（S1 有证据） | 证据 |
|---|---|---|
| D8-1 待整理迁移 | 待确认列表、原因/完结筛选、单条+批量确认、候选同书/不同书决议、版本区大小/字数/章节/末章对照、确认与决议经授权+审计门禁 | `test_pending_service.py`、`test_ui_pending.py` |
| D8-2 资料管理 | 真实隔离库列表、13 字段、分页、多字段筛选、组合筛选、升降序、跨页筛选排序、列显隐/列序/列宽持久化、搜索穿透、空值兜底、准入/隐私门禁 | `test_library_reader_d82.py`、`test_ui_library_d82.py`、`test_library_reader.py` |
| D8-3 / C1 本地导入 | 文件/文件夹递归枚举、ZIP 受理、批次结果只读回看、最近任务确定性选择、未知真实状态原样展示 | `test_ui_import_d83.py`、`test_ingest_pipeline.py`、`test_d7_f1_local_ingest_chain.py` |
| D8-5 R1 归档只读视图 | 跨书归档条目 DB 分页列表、选中条目版本历史/归档明细只读、单条/单书按需异步只读核验、未核验不标 verified、观察结果仅存会话不落库、隐私脱敏与稳定排序 | `test_ui_archive_d85.py`、`test_archive_service.py`、`test_archive_probe_c2r1.py` |
| D4–D7 基础与安全 | 路径守卫、哈希、本地网关、执行入口/许可/审计/上下文快照、任务状态机/调度/恢复、身份留痕、Vault 加密、云端只读/上传/删除/清洗/复核 Mock 编排、本地快照备份回滚 | 见 §5 证据索引 |

### 1.2 六档分布（按矩阵条目归类，口径见映射表）

- **S1 已迁入·有证据**：资料列表/筛选/排序/分页/列配置、详情只读、待整理确认与决议、导入 TXT/ZIP 链路、元数据写回（书名/作者/完结/标签/简介/星级）、任务中心只读观察、证据/候选/版本/归档条目表、归档条目只读浏览与版本历史/按需只读核验（D8-5 R1）、Vault 加密条目、本地快照备份回滚、基础安全与任务中心机制。
- **S2 已实现·未充分验证**：归档写入/校验/替换留痕、清洗闭环编排（Mock）、精洗复核服务持久化、云端只读对账引擎、上传/删除编排（Mock）、身份/版本留痕、标签解析、完结入库探测、标签/平台归一、任务恢复与重试机制、审计事件留痕、凭据 Vault 服务、待整理原因基础标记（细分枚举未迁）、内置清洗规则集元数据常量（版本/规则名清单/摘要）。
- **S3 仅 UI / 占位**：备份入口协议 `BackupStorage` 占位、通用确认/输入组件、退出生命周期骨架、设置路径配置。
- **S4 尚未迁入**：回收站/待删区/待删队列、规则词库浏览页与规则持久化、审计日志浏览页、设置页、云端账户管理页、对账页、密码库/账户/规则表单 UI、查重分组对照（D11）、四项高级版本动作、多卷合并、整库大批量投递（`bulk_delivery`）、旧版遗留名修正（`legacyfix`）、CSV/JSON 导出、设备同步、索引/OPDS/发布产物、软件备份完整业务、定时检查、监控目录、任务续跑授权继承、正文预览（`preview.py`）。
- **S5 暂缓**：监控目录 watcher、启动定时检查、任务续跑（均待核实是否夹带云端触发 / 授权继承规则）。
- **S6 明确不支持**：百度分享导入/百度账号；RAR / 7z / iso / tar / gz / bz2 / xz 解压；EPUB / MOBI / PDF / AZW / AZW3 解析（安全校验未通过前维持 unsupported）。

## 2. 缺口清单（按域分组）

> 每项：NCM1 依据 → NCM2 现状与档位 → 遗留问题 → 依赖 → 建议归属。详细条目编号与位置见映射表对应 P/D/A/H/B 行。

### 2.1 资料浏览与详情（路线 A 余项）

| 缺口 | NCM1 依据 | NCM2 现状 | 档 | 遗留 / 依赖 | 建议归属 |
|---|---|---|---|---|---|
| FTS 全文检索（标题/作者/简介/标签子串） | `db/models.py` FTS5 `book_search` 触发器同步 | 关键字走 SQL `LIKE` 聚合；无 FTS 表 | S4 | 依赖 02 台账模型；百万级检索性能待实测 | 路线 A 收尾 / 后续检索专题 |
| 区间筛选界面控件 | 列头区间筛选 | 服务层 `BookQuery` 已支持字符/大小/条目/版本区间；工具栏无上下限控件 | S2 | 依赖资料页工具栏扩展 | 路线 A 余项 |
| 统计首页 / 仪表盘卡片与穿透挂载点 | 状态栏/统计数字点击穿透 | 穿透接口 `open_library_with_filters` 已实现并测试；无挂载卡片 | S2 | 依赖统计页面落地 | 路线 A 余项 |
| 跨副本位置详情汇总 | `BookDetailDialog` 正文/番外/候选/副本位置 | 详情页只读汇总；`file_locations` 仅 `remote_identity_links` 身份留痕 | S2 | 依赖完整位置三态模型（05/07） | 路线 C / 07 |

### 2.2 待整理与识别整理（路线 B 余项）

| 缺口 | NCM1 依据 | NCM2 现状 | 档 | 遗留 / 依赖 | 建议归属 |
|---|---|---|---|---|---|
| 四项高级版本动作：一键定版、整组拆书、跨书撞名判定、偏好旧版记忆 | `version_update.py:97/112`、`library.py:188/224`、`identify.py` | 三列统计量仅落库供比较展示；无批量选留/拆书/冲突标记/偏好建议 | S4 | 前置：跨书判定先于一键定版；属本地破坏性写，需授权+审计+回滚保护 | 路线 B 后续，单列准入；本轮排除 |
| 识别归组动作（重识别、分类回填、完结标记、打星） | D9/A17/A08/A03/H01 | 元数据写回 Writer 已备；识别归组对照界面与三作用域未接 | S2 | 依赖识别纯函数完善；只改本地记录 | 路线 B 余项 |
| 待整理原因细分归类 | `reasons.py` 9 类枚举（作者缺失/书名待定/版本差异/状态冲突/文件名编码/疑似番外/残缺截断/疑似重复/其他） | 已有 5 类基础标记（候选/作者待补/完结待核/书名待定/其他），由既有标记推导；细分枚举未迁 | S2 | 一条可命中多类；枚举固定约束；与既有 5 类合并，不另造一套 | 路线 B 余项 |
| 完结扫描后台任务与对照回写 | `completion_scan.py` `CompletionScanDialog` | `ingest/completion.py` 仅入库期探测 | S2→S4 | 整库扫描、判定依据对照、勾选回写、不确定送待处理；依赖任务中心本地 handler | 路线 B 后续 |
| 简介重抽 / 书名建议 / 署名提取 | `intro_clean.py` `titleclean.py` `byline.py` | 无对应服务 | S4 | 只读/建议类纯函数候选；是否随识别批次迁入另行准入 | 路线 B 后续 |
| 待整理正文预览 | `ConfirmBookDialog`；`modules/preview.py`（本地路径或归档 ZIP 读开头、多编码识别） | 无正文预览 | S4 | 本地正文经网关读取；依赖详情/预览组件；ZIP 开头读取与编码识别 | 路线 B 后续 |

### 2.3 导入与解压（C1 余项）

| 缺口 | NCM1 依据 | NCM2 现状 | 档 | 遗留 / 依赖 | 建议归属 |
|---|---|---|---|---|---|
| 按包正则导入 | `_pick_archive_with_rule` | 无 | S4 | 归属规则/识别链路；规则入库口径待确认 | C2 后续 |
| 监控目录自动导入 | `ImportCenter.start_watching` / H15 / B04 | 无 watcher | S5 | 先核实是否夹带云端触发（P0）；本地链路优先 | 暂缓，待核实 |
| RAR / 7z / 压缩包其他后端 | `archive.py` 外部 7-Zip CLI | `archive/rar.py` 统一返回不可用；7z/tar/gz/bz2/xz 留痕 unsupported | S6 | 前置：隔离环境完成条目限额/路径穿越/软链/隔离目录安全校验后再接开关 | 后置，安全校验通过前不接通 |
| EPUB / MOBI / PDF / AZW 解析 | `modules/parsers/` | 仅 TXT 解析线 | S6 | 依赖对应解析后端与安全校验 | 后置 |
| 同名 sidecar JSON | 随 TXT 配对 | 已随 TXT 配对入库 | S1 | — | 已落地 |

### 2.4 规则词库与清洗（C2 / 07 余项）

| 缺口 | NCM1 依据 | NCM2 现状 | 档 | 遗留 / 依赖 | 建议归属 |
|---|---|---|---|---|---|
| 规则/词库本地只读浏览 | `RulesPage` 三分区；`rules.py` `RuleStore` | 内置规则集常量 `clean_service.py`（`RULE_SET_VERSION`/`RULE_SET_RULES` 4 条/`rule_digest()`）已备；无规则浏览页、无规则表/`rules.json`/词库视图 | **S2（内置规则元数据）/ S4（浏览页）** | 只读展示仅用 NCM2 当前真实存在的内置规则，不得展示不存在的 NCM1 正则/词典/广告词/用户规则；规则顺序固定为元组原序，摘要按原始常量计算 | D8-5 R2 候选（未授权） |
| 用户规则增删改/启停/优先级/导入导出 | `adlexicon.py` `rules.py` | 无 | S4 | 规则存本地 rules.json 还是入库全局待拍板；规则变更回调与手机脚本联动归属未定 | 后置，待口径拍板 |
| 广告规则生成候选（ad_gen）+ ReDoS 测试实验室 | `ad_gen.py` `rules.py:check_pattern` | 无 | S4 | 依赖规则持久化口径；生成结果人工确认保存，不自动生效 | 后置 |
| 完整广告规则 / 夹心片段判定 | `adclean.py` `body_clean.py` | `ingest/clean.py` 仅换行/空白/简介截断骨架 | S2 | 书头/书尾/简介/正文共用规则、夹心广告按句/片段判定、误杀比例保护未迁 | 07 清洗闭环批次 |
| 批量清洗实写闭环 | `body_clean.py` A06 | `CleanService` 编排 Mock（默认本地事务，不自动触发云端） | S2 | 触发条件、LocalMode 例外、授权动作范围不得擅自确定；云端重传/备份盘写入须单独 CLOUD_* 授权+对象范围+确认+审计 | E4 后置 |
| 精洗复核人工界面 | `_BodyReviewDialog` A07 | `ReviewService` 持久化勾选/写回/旧本清单；无复核 UI | S2 | 人工复核链路、旧本默认不自动删 | E4 配套 |

### 2.5 删除、回收站与待删队列（06 专题，高风险后置）

| 缺口 | NCM1 依据 | NCM2 现状 | 档 | 遗留 / 依赖 | 建议归属 |
|---|---|---|---|---|---|
| 书级回收站（移入/恢复/彻底删除/清空） | `library.py:3426/3555/3620` TrashPage | 无软删工作流；`delete_service.py` 为云端删除 Mock | S4 | 可恢复类与不可恢复类确认框分开；快照→身份核验→分阶段→复核→补偿→审计 | E3，前置 D（闸门生产接入） |
| 待删区（副本级） | `PendingDeletePage` | 无 | S4 | 对象是本地副本待删区，非书级回收站 | E3 |
| 待删队列（定级扫描/批量清除/失败重入队） | `purge_queue.py` PurgeQueuePage | 无 `purge_queue` 表/服务 | S4 | 扫描与删除解耦；队列三层归属拆分；定级标记与人工星级分开 | E3 |
| 云端删除 | `reconcile.py` 删除回调 | `cloud/delete_service.py` Mock；`CLOUD_DELETE` 未开放 | S2（Mock）/ S6（真实） | 高风险不可逆；独立闸门+影响清单+明确确认；前置 E1+D+C | E3 最后准入 |

### 2.6 云端副本、对账与账户（05/08，高风险后置）

| 缺口 | NCM1 依据 | NCM2 现状 | 档 | 遗留 / 依赖 | 建议归属 |
|---|---|---|---|---|---|
| 云端适配器与远端对象抽象 | `webdav.py` `cloudreve_api.py` `cloudreve_mount.py` `s3.py` | `cloud/base.py` 抽象 + `cloudreve.py`/`s3.py` 适配器壳；传输内存 Mock | S2 | 真实 HTTP 分片/ Multipart/回读未接；后端能力显式声明 | E1，前置 D |
| 上传核验与补缺 | `upload.py` `backup_mirror.py` | `upload_service.py` Mock；`CLOUD_UPLOAD/SYNC` 未开放 | S2（Mock）/ S6（真实） | 回读哈希核验、历史/当前 verified 区分、缺哈希/零大小保守、备份盘补缺跟随 | E2，前置 E1+D+07 |
| 三方对账与同步体检 | `reconcile.py` `consistency.py` `sync_audit.py` | `reconcile.py` 引擎 + `read_service.py` Mock；无对账页 | S2 | 幽灵/不一致/错位/重复分类展示；修复操作后置；挂载盘缓存误判规避 | E1 只读先行 |
| 云端账户 CRUD / 连接探测 / 目录浏览 | `accounts.py` AccountsPage | Vault 通用凭据；无账户角色/后端类型/探测 | S4 | 依赖 08 Vault 与 05 抽象；只读检查与写入探针分离 | E1/E4 |
| 外部变更 `changes` 采集 | `ChangeRecord` 表 | 无 | S4 | 采集链路是否启用待核实 | 后置 |
| 整库大批量投递（目录树编排） | `bulk_delivery.py`：硬链接拼「完结/未完结/未知/A-Z」目录树，robocopy 进挂载盘，传后只读对账登记已校验 | 无目录树编排/批量投递服务 | S4 | 高风险云端批量动作；依赖 05 真实传输 + 闸门生产接入 + 对账引擎；前置未满足前不排本地批次 | E2/E3 后置 |
| 旧版遗留名修正（云端 MOVE + 台账回写） | `legacyfix.py`：扫描「（番外）」旧文件名，确认后网盘 MOVE → 本地改名 → 更新台账 | 无扫描/修正服务 | S4 | 远端 MOVE + 本地改名 + 台账回写，破坏性/远端动作，需授权 + 审计 + 回滚保护 | E3 后置 |

### 2.7 凭据 Vault（08）

| 缺口 | NCM1 依据 | NCM2 现状 | 档 | 遗留 / 依赖 | 建议归属 |
|---|---|---|---|---|---|
| Vault 锁定/解锁会话与 UI | `core/crypto.py` VaultDialog | `vault.py` 服务 + `core/crypto.py`；无解锁对话框 | S2 | unlock 后内存持钥、lock 清空；锁定态拒绝受保护操作 | E4 |
| plain→encrypted 迁移 | 正式库 114 条目 + 2 账户 + 1 百度全 plain | `vault_migration.py` 迁移编排；隔离演练 | S2 | 备份/逐条校验/中断恢复/失败回滚；正式迁移单独批准 | E4，隔离演练通过后准入 |
| 压缩包密码条目维护页 | `PasswordPage` | 无 UI | S4 | 条目排序/置顶/复制/按序试密码 | E4 配套 |

### 2.8 归档、版本身份与打包（07 / 路线 C 余项）

| 缺口 | NCM1 依据 | NCM2 现状 | 档 | 遗留 / 依赖 | 建议归属 |
|---|---|---|---|---|---|
| 归档浏览页（只读视图） | `ArchivePage` ZIP 成品库/校验/回刷/清理暂存 | `ui/pages/archive_page.py` + `archive_service.py`（DB 分页）+ `archive_probe.py`（单条/单书只读核验）+ 条目表；只读浏览/版本历史/按需核验已落地 | **S1**（D8-5 R1 复核通过） | 遗留：回刷条目预览、暂存清理清单、归档包重打包/A-Z 分包、到期清理、归档后原始正文自动删除、云端归档 | 已落地；写/回刷/清理动作后置 |
| 五级身份与不可变版本标识 | 07 专题口径 | `identity.py` 五级身份快照 + `book_versions` 留痕 | S2 | 原始版本留痕（哈希/大小/路径/时间）、版本状态推进、并发版本锁定、归档条目级内容校验 | 07 完整闭环随 E4 |
| 多卷/番外合并 | `merge.py` `merger.py` MergeDialog | 无 | S4 | 只合并当前版本可提取正文；UTF-8 无 BOM/CRLF；合并校验 | 后续整理专题 |
| 成品库打包编排 | `archiver.py` A-Z 分组 | 归档写入/校验/替换已备；压包编排与到期清理规则未完整 | S2 | 归档成功≠可删原始正文；删除前校验 ZIP 完整性/条目对应/内容校验/台账状态 | 路线 C |

### 2.9 产物发布、设备同步、设置与其他

| 缺口 | NCM1 依据 | NCM2 现状 | 档 | 遗留 / 依赖 | 建议归属 |
|---|---|---|---|---|---|
| 索引 HTML / OPDS / 一键发布 / 手机脚本 | `library_index.py` `opds.py` `publish.py` `mobile_script.py` | 无 | S4 | 本地生成与云端发布拆分；随索引发布居家 | 后置，E2 之后 |
| 设备共享同步 | `devicesync.py` `mobile_script.py` | 无 | S4 | 手机端 Scriptable 上传格式约定；规则改动后重写脚本 | 后置 |
| 软件数据备份 sysbackup（DB+规则+配置不含正文） | `sysbackup.py` | `backup_storage.py` 接口占位；`snapshot_backup.py` 本地快照 | S3/S2 | 备份对象范围、原子写入、完整性校验、失败处理与恢复要求随 08/09 细化 | 后续设置专题 |
| 设置页（目录/并发/保留天数/通知/备份节奏/外观） | `SettingsPage` `config.py` `constants.py` | `config.py` 仅隔离路径；`theme.py` 基础主题；隐私开关在导航 | S3/S4 | 配置项持久化、外观模式切换分组 | 后续设置专题 |
| 开机自启 | `core/autostart.py` HKCU Run 键 | 无 | S4 | 非 Windows 跳过；不需管理员权限 | 后置 |
| CSV / JSON 导出 | A11 / A12 | 无 | S4 | 选保存位置；按当前模式脱敏；不升级高风险 | 后续资料页余项 |
| 分级打星扫描 | `rating_scan.py` | 人工改星 Writer 已备；自动定级扫描无 | S4 | 风险信号/乱码/填零/过短/重复副本识别；处置标记与人工星级分开 | 后续整理专题 |

### 2.10 BookOrbit 借鉴缺口（设计参考，不引入源码/组件）

> 逐项对照见主矩阵 §J。BookOrbit 报告固定 commit `55b93f66…`，未运行其实例/未执行其测试；NCM 2.0 原定完整替代 NCM 1.0 的范围不缩减。下表区分：**NCM1 既有功能待迁**（NCM1 已有、NCM2 缺，应随既有缺口迁回）、**借鉴增量**（NCM1/NCM2 均无，BookOrbit 提供可借机制）、**明确不采用**。

| 借鉴点 | 归类 | NCM1 现状 | NCM2 现状 | 档 | 优先级 | 依赖 |
|---|---|---|---|---|---|---|
| 待整理原因细分枚举（A1，原借鉴增量校准为 NCM1 既有） | **NCM1 既有功能待迁** | `reasons.py` 9 类固定枚举，一条可命中多类 | 5 类基础标记已由既有状态推导；细分枚举未迁 | S2 | P1 | 与既有 5 类合并；枚举固定约束；待整理改造 |
| 入库前预检顺序清单（A2） | 借鉴增量 | 现场判定 | 无前置预检结果结构 | S4 | P1 | 确认前校验链；预览/执行同源 |
| 合并/退役引用重映射规则表 + 守卫测试（A3） | 借鉴增量 | 无显式规则表 | 无退役流程 | S4 | P0 | 先做外键清单；合并流程前置 |
| 字段挑选规则 + 字段锁定（A4/B2） | 借鉴增量 | 无字段锁；有可撤销记录 | 无锁定/空值才补规则 | S4 | P0（随 A3） | 与合并/定版接入；人工 override > 锁 > 非空 > 补空 |
| 判重强键中间档（A5） | 借鉴增量 | 哈希+题名作者两档 | 两档，无强键档 | S4 | P1 | 强键=书名+作者+完结+章节数+字节数；留人工翻案通道 |
| Smart Scopes 持久化条件集合（A6） | 借鉴增量 | 临时筛选，无保存视图 | 无 scope/规则树 | S4 | P1 | 服务层求值；字段/操作符白名单；不物化成员 |
| 原子替换 + 指纹回写 + 哈希历史（A8） | 借鉴增量 | 写回/替换文件 | 有快照/安全替换，无替换前快照+指纹回写闭环 | S4 | P2 | 清洗替换正本/元数据写回；Windows 语义待实测 |
| 迁移计划工件 + 阶段幂等/续跑（A7） | 借鉴增量（骨架） | 被迁移对象，无跨版本迁移 | 本地快照回滚；无迁移计划工件 | S4 | P3 | 前置 A3/A8；回滚与执行范围 NCM 自建 |
| 持久化暂停（B4） | 借鉴增量 | 任务暂停/取消语义 | 无持久化暂停态 | S4 | P2 | 落配置/任务表；不破坏九态转换 |
| 任务 needs-you 视图 + retry/continue 分离 + 续跑游标（B6） | 借鉴增量 | 失败重试入队 | 九态机已备；无视图/游标/分离语义 | S4 | P1 视图 / P2 续跑 | 任务↔候选互链；续跑幂等；授权续跑重验 |
| 批量未完成上限（B5） | 借鉴增量 | 无显式阈值 | 无 | S4 | P4 | 超限拒绝计入审计 |
| 自定义字段体系（B1） | 借鉴增量 | 无 | 无 | S4 | P4 | 表格扩展列；类型化值列；归档不删 |
| 按字段族拆批量接口 + 各自审计（B3） | 借鉴增量 | 批量动作分散 | Writer 批量已备；未按族拆分 | S4 | P4 | 不做万能批量更新 |
| 忽略目录/文件名清单 | **NCM1 既有功能待迁** | `constants.py` IGNORED_DIR_NAMES/IGNORED_FILE_NAMES；`importer._ignored()` | 导入流水线无忽略规则 | S4 | P2 | 文件夹/ZIP 扫描枚举；先迁 NCM1 清单，BookOrbit 条目作扩展 |
| 库级操作闸门（B9） | 借鉴增量·后置 | 单机单库 | 无 | S4 | P4 | 未来多库时参考 |
| API Key 模型（B8） | 仅研究·P5 | 无 | 无 | S4 | P5 | 仅未来自动化接口；高风险仍须 ONCE |
| 自动归档/在线元数据/Editions 轻模型/CBZ/有声书（C1–C5） | 仅研究/不采用 | — | — | S5/S6 | 不排期 | 见主表 J.7 |
| 审计 best-effort / 无回滚迁移 / HTTP 直执行 / Postgres 多用户主体 / 封面墙 / 长寿命 token 高风险 / 无快照合并（D1–D7） | **明确不采用** | — | — | S6 | — | 违反 NCM 冻结基线，见主表 J.7 |

## 3. 依赖关系（对齐既有 A–F 路线现状）

```
02 台账模型（books/files/versions/candidates/pairs/archive_entries 已落地）
  └─► 09 列表/详情/待整理/导入（A、B、C1 已落地 S1）
03 任务中心（调度/状态机/恢复/只读观察已落地 S1）
  └─► 本地整理 handler、后台扫描、云端任务分组（待接）
04 闸门（入口/许可/审计/快照已落地 S1；生产上下文提供者/授权持久化/临时授权绑定 = 挂账① 未接通）
  └─► 05 云端上传/核验/补缺 ──► 06 删除工作流（云端联动）
  └─► 06 可恢复类本地删除
07 身份/版本留痕（本地哈希/归档替换/身份快照 S2）
  └─► 归档校验 / 清洗闭环 / 副本处置 / E4 五级身份
08 Vault（加密条目服务 S2）
  └─► 账户 / 百度 / 压缩包密码条目维护
10 测试贯穿各批次；集成发布回滚收尾（F）
```

### 3.1 关键前置未满足项

- **闸门生产接入（挂账①）**：生产上下文提供者、授权持久化、临时授权对象/范围/有效期/次数/哈希绑定未建模；生产形态 `grant_tasks` 非 None 时 fail-closed。**生产闸门是云端写操作、删除操作及其他受保护副作用准入的前置条件**：闸门未完成并独立验收前，上述动作不得获得开发与执行许可。本轮不接通生产可信上下文、不解除 fail-closed、不决策；本项不销账。
- **07 完整五级身份**：清洗闭环、批量定版、副本处置依赖原始留痕与并发锁定；当前为本地最小留痕。
- **05 真实传输**：当前上传/删除/对账均为内存 Mock，真实 HTTP 与后端能力声明未接。

## 4. 下一批候选范围（建议，须项目负责人授权后生效；不擅自开工）

> 排序遵循既有原则：先形成可运行产品体验、旧版成熟高频优先、被依赖优先、高风险与正式数据后置；同时权衡日常使用价值、依赖成熟度、现有代码复用、安全风险与测试成本。以下均为【建议】候选块，不是已决需求；每块默认保留 NCM1 既有业务行为，只迁移入口、模式、分组与步骤呈现，不改变判定口径。
>
> **已关闭项**：归档浏览与版本历史只读视图（原候选 1）已由 D8-5 R1 落地并复核通过（S1），从下一批候选移除；其回刷、清理、打包、自动删除等写动作仍后置，见 §2.8。

### 候选 1（推荐首选，本地只读 / 纯常量 / 服务已备）：规则词库内置规则只读浏览（D8-5 R2）

- **内容**：独立只读页面展示 NCM2 当前真实存在的内置清洗规则元数据——规则集版本号、内置规则名清单（`RULE_SET_RULES` 4 条，元组原序）、清单摘要（`rule_digest()`）、对应清洗动作简述；不含增删改、不含规则入库、不含测试实验室。
- **依赖**：内置规则常量 `clean_service.py`（已备 S2）；09 UI 导航/栈注册；不依赖 02 模型、不依赖文件观察。
- **排序理由**：① 安全风险最低——纯代码常量只读，无 DB 读取、无文件读取、无受保护副作用；② 现有代码复用最充分，规则版本/清单/摘要与动作简述均已存在，只需补只读视图；③ 测试成本小，夹具依赖少，可隔离验收；④ 不挂闸门生产接入，不触发云端动作。短板是当前可展示内容有限（仅 4 条规则名 + 版本 + 摘要），规则主体待 C2 口径拍板，但补齐规则可见性本身有独立价值。
- **风险 / 正式数据**：普通；否（隔离库/无数据读取）。
- **测试要求**：展示与 `RULE_SET_VERSION`/`RULE_SET_RULES`/`rule_digest()` 逐条一致；条数/名称不增删；显示顺序与常量原序一致、不按字母重排；摘要按原始常量计算；不出现 NCM1 正则/词典/广告词/用户规则；打开页面不写库、不写文件、不触发清洗任务、不发云端请求；空态/错误态兜底。
- **安全门禁**：只读；规则编辑/启停/导入导出后置；不绑定可触发副作用的 handler。
- **明确不做**：用户规则持久化、规则生效回调/手机脚本联动、广告规则生成、正则 ReDoS 实验室、夹心片段规则编辑、规则入库。

### 候选 2（本地写回 / 需门禁，日常价值高）：识别归组、原因细分归类与完结扫描后台化

- **内容**：待整理识别归组对照（三作用域：选中/全部/单包）、待整理原因细分枚举对齐 NCM1 `reasons.py`、完结扫描本地任务化与对照回写；纯函数识别（署名/简介/书名建议）按准入并入。
- **依赖**：Writer 元数据写回（已备 S1）；任务中心本地 handler 与状态机；识别纯函数完善；原因枚举与既有 5 类标记合并。
- **排序理由**：① 日常使用价值高——待整理是 NCM2 主线流程，归组/完结判定/原因筛选直接影响整理效率；② 本地记录改动，不触云端，风险面受控；③ Writer/任务内核/待整理服务已有基础，复用度较高。排候选 1 之后：本块属本地写回动作，须经统一入口 + `METADATA_WRITE` 许可 + 审计，测试要覆盖预览先行、可回退、失败不回写，成本与门禁要求高于候选 1；且部分口径（批量作用域、完结置信度、是否并入纯函数建议）待前置确认。
- **风险 / 正式数据**：重要；否（隔离库）。
- **测试要求**：预览先行、可回退；改动落隔离库任务记录与审计；不触发云端上传/MOVE；失败可回退；原因细分一条可命中多类；不把不确定项标为已确认。
- **安全门禁**：写回经 M5b 入口 + `METADATA_WRITE` 许可 + 审计；审计不可用 fail-closed；不继承已失效授权。
- **前置待确认**：批量选择作用域口径；完结置信度口径；原因枚举与既有 5 类的合并方式；是否随本批并入简介重抽/书名建议纯函数。

### 候选 3（本地只读 / 轻交互，体验余项）：资料浏览与预览补齐

- **内容**：资料页区间筛选控件（服务层 `BookQuery` 已支持字符/大小/条目/版本区间，工具栏补上下限控件）、统计首页/仪表盘卡片与既有穿透挂载点、待整理/详情正文预览（本地路径或归档 ZIP 读开头、多编码识别）。
- **依赖**：资料页工具栏；`BookQuery`（已备）；详情/预览组件；路径守卫与本地网关（已备 S1）。
- **排序理由**：均为本地只读或轻交互体验补齐，风险低；但相对候选 1/2，日常价值偏边缘、部分依赖页面骨架调整，故列第三。区间筛选与统计卡片可独立成小批，正文预览依赖预览组件，可拆分为更小准入单元。
- **风险 / 正式数据**：普通；否（隔离库 + 隔离目录）。
- **测试要求**：区间筛选服务层与界面一致；统计数字与穿透结果同源；预览读取不触正文写操作；脱敏沿用既有 `PresentationController`。
- **明确不做**：FTS 全文检索（归后续检索专题）；正文编辑；云端预览。

### 候选 4（高风险前置，未授权，单列）：闸门生产接入（挂账①）

- **内容**：上下文提供者接口、授权/许可持久化、临时授权模型、模块依赖边界检查与三类安全测试补齐。
- **依赖**：M5b 入口/许可；02 授权持久化表；页面骨架。
- **风险 / 正式数据**：重要；否（机制与隔离配置）。
- **准入定位（依赖方向）**：本候选是 05 云端写、06 删除及其他受保护副作用的**准入前置**，不是反过来。闸门生产接入须单独设计、隔离测试、独立验收；在其完成并通过独立验收前，05 云端写、06 删除及其他受保护副作用不得获得开发与执行许可。
- **边界**：本轮不接通生产可信上下文、不解除 fail-closed；本候选不把“云端/删除完成”作为自身前置；不销账挂账①。

### 4.1 借鉴项与 NCM1 缺口合并排序原则

下一批候选同时评估两类缺口，避免重复建设：

- **NCM1 既有功能缺口**：NCM1 已有、NCM2 尚未迁回的能力（如忽略目录清单、待整理原因、归档浏览页等），优先随对应既有批次迁回，不另起新体系。
- **BookOrbit 借鉴增量**：NCM1、NCM2 均无的机制（原因码、退役规则表、字段挑选/锁定、强键档、保存视图等），按报告 §9 价值与风险排序，且必须落在 NCM 已冻结的两级闸门之内。
- **去重规则**：同一能力若 NCM2 已有对应实现（如统一任务内核、哈希判重、版本身份、待整理人工确认口径），只补其明确缺口，不照搬 BookOrbit 结构（如各类型自建状态聚合层）。
- **借鉴项优先级映射**（与 §2.10 对应，供排期参考，非已决开发项）：
  - P0（先做设计，本地、低风险前置）：A3 退役引用规则表+守卫测试、A4 字段挑选/锁定。A3/A4 属合并/定版流程，须单独准入与审计保护，不混入只读浏览候选。（A1 原因细分枚举已校准为 NCM1 既有待迁，见 §2.10，随候选 2 评估。）
  - P1（本地只读/低风险）：A2 预检顺序、A5 判重强键、A6 保存视图、B6 needs-you 视图。
  - P2（工程健壮性）：A8 原子替换/指纹回写、B4 持久化暂停、B7 忽略目录清单、B6 续跑游标。
  - P3（高风险，前置满足后）：A7 迁移计划工件 + NCM 自建回滚。
  - P4/P5（体验/扩展/研究）：B1/B2/B3/B5/B9、B8 API Key。

### 4.2 通用验收条件（所有候选块通用）

- **安全授权**：所有写/删/覆盖/迁移动作必须经统一执行入口 + 单次许可（ONCE / max_uses=1）+ 模式/权限/授权/身份复核；未获授权或授权对象/范围/有效期/次数/版本哈希不符，fail-closed 拒绝；不得借借鉴项引入长寿命凭证或绕过入口的直执行路径。生产闸门（挂账①）是云端写、删除及其他受保护副作用准入的前置；闸门未接通并独立验收前，这些动作维持 fail-closed，不得获得开发与执行许可。
- **审计**：受保护副作用必须落审计事件；审计不可用即阻断（不得先写后补、不得 best-effort 丢弃）；拒绝/超限/续跑/撤销等决策均可在审计追溯。
- **恢复与幂等**：中断任务留可解释状态；续跑不重复已提交副作用；合并/迁移类操作有替换前快照与引用重映射规则；失败可回退到已知良好状态；临时授权任务续跑须重新验证授权，不继承已失效授权。
- **隐私**：脱敏只改呈现不改权限；名称/标题/作者/原因等在展示层脱敏，不落库明文回显。
- **Windows / NTFS 未验证事项（如实保留，不冒充已验证）**：当前隔离测试均为 Linux offscreen；原子替换 rename 覆盖语义、路径大小写不敏感、长路径、文件锁/占用、NTFS 重解析点/软链/ACL、目录项持久化等 Windows 行为未在 Windows 实测。涉及这些路径的借鉴项（A8 原子替换、A3 退役重映射、文件替换）验收时必须标注"Linux 已验证 / Windows 待实测"，Linux 结果不能替代 Windows 验证。
- **边界**：候选块不得缩减 NCM1 既有功能；未实现项不得标完成；RAR/7z/EPUB 等继续 unsupported；缤纷 S3 继续暂停；不连正式库/正式资料/真实云盘。

### 明确后置与禁止（本规划不纳入下一批）

- **D11 查重分组对照**：独立专题，不并入待整理或导入；依赖跨书判定与免查重对界面。
- **四项高级版本动作**：一键定版/拆书/跨书判定/偏好记忆，待跨书判定前置保护满足后单列准入。
- **云端 E1–E4**：真实上传/核验/补缺、删除工作流、凭据正式迁移、清洗闭环实写；前置闸门生产接入 + 07 身份 + 隔离演练通过。
- **整库大批量投递 / 旧版遗留名修正**：`bulk_delivery` 目录树编排投递、`legacyfix` 云端 MOVE + 本地改名 + 台账回写；高风险云端批量/远端动作，前置真实传输 + 闸门生产接入 + 对账引擎满足后再排。
- **RAR/7z/EPUB 等解析后端**：安全校验通过前维持 unsupported。
- **百度通道**：独立例外，办公默认禁止。
- **产物发布/设备同步/软件备份完整业务/设置页/导出**：后置专题。
- 不新增未经批准的自动清洗、自动查重、自动批量修改；不增加云端上传/删除/覆盖/迁移/MOVE。

## 5. 证据索引（NCM2 源码与测试落点）

### 5.1 源码目录（`src/ncm2/`）

| 域 | 落点 |
|---|---|
| 台账只读/详情/统计 | `library/reader.py`（`LibraryReader` / `HistoryReader` / `BookQuery`）、`library/models.py`、`library/orm.py` |
| 待整理 | `library/pending_service.py`、`ui/pages/pending_page.py` |
| 元数据写回 | `library/writer.py`、`library/validation.py`、`library/tags.py`、`core/metadata_gateway.py`、`ui/pages/records_page.py` |
| 导入流水线 | `library/ingest/`（`service.py` `handler.py` `metadata.py` `normalize.py` `encoding.py` `clean.py` `completion.py` `dedupe.py` `versioning.py` `models.py`）、`library/ingest/archive/`（`zip_extractor.py` `rar.py` `safety.py` `limits.py`） |
| 归档 / 版本身份 | `library/archive_service.py`、`library/archive_probe.py`、`library/identity.py`、`core/archive_storage.py`、`ui/pages/archive_page.py` |
| 清洗 / 复核 | `library/clean_service.py`、`library/review_service.py`、`library/ingest/clean.py` |
| 云端 Mock 编排 | `cloud/`（`read_service.py` `reconcile.py` `upload_service.py` `upload_transport.py` `delete_service.py` `delete_transport.py` `authorizer.py` `base.py` `cloudreve.py` `s3.py`） |
| 安全 / 授权 / 审计 / Vault | `security/`（`entry_point.py` `permit.py` `policy_gate.py` `policy.py` `audit_service.py` `grant_service.py` `grant_binding.py` `vault.py` `vault_migration.py` `mode_registry.py` `confirm_service.py` `result.py`） |
| 任务中心 | `tasks/`（`scheduler.py` `repository.py` `models.py` `status.py` `recovery.py` `recovery_recheck.py` `grant_task_service.py`）、`library/tasks_reader.py` |
| 基础层 | `core/`（`path_guard.py` `hash_service.py` `local_gateway.py` `crypto.py` `ui_state.py` `snapshot_backup.py` `backup_storage.py`）、`db/`、`config.py` |
| UI 装配 | `ui/main_window.py`（导航 6 页：资料/导入/待整理/归档/任务中心/操作记录）、`ui/app.py`、`ui/presentation.py`、`ui/theme.py`、`ui/pages/`（`library_page.py` `import_page.py` `pending_page.py` `archive_page.py` `tasks_page.py` `records_page.py` `detail_page.py`） |

### 5.2 对应测试文件（`tests/`）

| 能力域 | 测试文件 |
|---|---|
| 资料列表/筛选/排序/列配置 | `test_library_reader_d82.py`、`test_ui_library_d82.py`、`test_library_reader.py` |
| 待整理 | `test_pending_service.py`、`test_ui_pending.py` |
| 导入流水线/归档解压 | `test_ui_import_d83.py`、`test_ingest_pipeline.py`、`test_ingest_archive.py`、`test_ingest_innext_a.py`、`test_d7_f1_local_ingest_chain.py` |
| 元数据写回/标签 | `test_writer_metadata.py`、`test_writer_batch_scope.py`、`test_writer_batch_task.py`、`test_writer_preview_consistency.py`、`test_tags_group_preservation.py` |
| 归档服务/任务/探针/只读视图 | `test_archive_service.py`、`test_archive_task.py`、`test_archive.py`、`test_archive_probe_c2r1.py`、`test_ui_archive_d85.py`、`test_versions_c1.py`、`test_history_reader_c2.py` |
| 清洗/复核/身份 | `test_d7_e4_clean_service.py`、`test_d7_e4_review_service.py`、`test_d7_e4r1_1_review_persist_redact.py`、`test_d7_e4r1_review_gate.py`、`test_d7_e4_identity.py`、`test_d7_e4r1_clean_identity.py`、`test_d7_e4r1_2_remote_link_reverify.py`、`test_d7_e4r1_3_remote_version_authority.py` |
| 云端 Mock（只读/上传/删除/对账） | `test_d7_e1_cloud_reconcile.py`、`test_d7_e1_r1_cloud_read_assembly.py`、`test_d7_e2_upload_service.py`、`test_d7_e3_delete_service.py` |
| Vault / 凭据 | `test_d7_e4_crypto_vault.py`、`test_d7_e4r1_vault_unlock.py`、`test_d7_e4_vault_migration.py`、`test_d7_e4r1_redact_wiring.py`、`test_d7_e4_redact_ext.py` |
| 安全门禁/审计/模式 | `test_d4_grant_entry.py`、`test_d5_*`、`test_d6_audit_chain.py`、`test_d6_audit_service.py`、`test_d6_c_confirm.py`、`test_d6_c_workflow_version.py`、`test_d6_d_privacy_*`、`test_d6_entry_audit_gate.py`、`test_d6_mode_switch.py`、`test_d6_permission_denied_audit.py`、`test_d7_batch_d_*`、`test_g0_*`、`test_grant_service.py`、`test_grant_startup_resilience.py`、`test_policy_gate.py`、`test_permit.py`、`test_entry_point.py`、`test_entry_contract.py` |
| 任务中心 | `test_tasks.py`、`test_scheduler.py`、`test_recovery.py`、`test_task_entry_integration.py`、`test_task_recovery_runtime.py`、`test_progress.py` |
| 基础层/备份回滚 | `test_path_guard.py`、`test_hash_service.py`、`test_gateway.py`、`test_database.py`、`test_schema_migration.py`、`test_d7_f5_backup_restore_rollback.py`、`test_d7_f4_concurrency_idempotency.py`、`test_d7_f_batch_integration.py` |

> 测试基线：最近一次全量回归 1285 passed / 2 skipped / 0 failed（2 skipped 为既有 Windows 专用用例，Linux 按设计跳过）；本轮未跑业务回归（纯文档盘点），基线数字以台账 R1.3.1 留证为准。

### 5.3 研究依据（BookOrbit 专项，只读引用）

| 内容 | 路径 |
|---|---|
| 专项调研报告（A/B/C/D 建议、兼容性矩阵、未验证清单、35 文件取证表） | `research/bookorbit/NCM2.0_BookOrbit专项调研报告.md`（固定 commit `55b93f66276596337b985efc26140bdd4ac302a8`） |
| NCM2 现状对照附件 | `research/bookorbit/NCM2_现有架构对照要点.md` |
| 取证哈希清单 | `research/bookorbit/evidence/bookorbit-files.sha256.tsv` |

> BookOrbit 仅作设计参考：不复制其源码/组件，不引入 AGPL 代码；所有借鉴落点在 NCM2 `src/ncm2/` 独立实现。

## 6. 未销账事项与边界（如实保留）

- **挂账①生产授权绑定未接通**：生产形态继续 fail-closed；不在无授权绑定下创建入库/云端/破坏性任务。本规划不销账、不决策。
- **Windows 尚未运行**：现有证据均为 Linux offscreen，Linux 测试不能替代 Windows 验证；既有 Windows 未运行记录继续保留。
- **RAR / 7z / EPUB 等继续 unsupported**：安全校验另行通过前不接通对应后端。
- **缤纷 S3 继续暂停**：不恢复上传、分流、迁移、对账修复或删除已有对象。
- 本轮未修改业务源码、测试与既有交付证据；未连正式库/正式资料/真实云盘；未启动 R2 / C2 / C3 / D11 或其他实现批次；D8-5 R2「规则词库内置规则只读浏览」仍未实施、未获得自动实施授权；未将 D8-3 或 NCM 2.0 标记为整体完成。
- **BookOrbit 调研未验证边界**：调研基于固定 commit `55b93f66…` 源码逐文件阅读 + 字节/SHA256 校验；未运行 BookOrbit 实例、未执行其测试套件；在线元数据 provider 字段级合并、批量编辑事务边界、scanner 重扫哈希历史、各任务类型重启恢复细节未逐行核对（报告 §10.1）。借鉴项在 NCM 落地前须以 NCM 隔离测试为准，不把 BookOrbit 静态推断当作已验证行为。
- 状态：停在待 ChatGPT 独立复核；下一批候选须经项目负责人明确授权后再开工。
