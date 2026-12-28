# B2 本地整理余项 · NCM1→NCM2 迁移矩阵复核与施工计划（只读盘点）

> 性质：本轮为**只读盘点 + 施工计划**，未改业务源码、未提交业务改动、未构建、未对正式库 / 正式资料 / 云端做任何操作。
> 主线 HEAD：`7d4cd6db85b3a5d4d982b11c8383f48d96fd3eb2`（= `origin/main`）。
> NCM1 对照固定 SHA：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（本地快照 `_tmp-ncm1-source-audit/source/novelcloud/`）。
> 对照基线：`docs/NCM2.0_新旧功能映射表.md`、`docs/NCM2.0_第二阶段业务实施顺序.md`、`docs/stage2d-impl_D8-4_全量迁移矩阵核对_缺口与下一批规划.md`。
> 方向调整：暂停「来源读取根放宽 + TOCTOU 安全整改」批次，回到 NCM1 v0.4.207 完整功能迁移主线；优先真实业务能力与可用体验，不做无意义小批次拆分。

## 0. 暂停批次登记（未解决，不得用于生产）

| 项 | 登记口径 |
|---|---|
| 暂停批次 | 「试用来源读取根放宽（方案 A 原位引用）+ 导入错误四分类」，提交 `265ec410e0e2825b8e84d05ad71bd80700332d9c`、指纹记录 `7d4cd6db85b3a5d4d982b11c8383f48d96fd3eb2`。 |
| 状态 | **未解决 / 未通过独立复核**；不标记通过；不用于生产模式。 |
| 守卫口径 | 保留现有严格路径守卫；不为方便导入放宽安全限制。生产装配 `ui/app.py` 未传来源放宽参数，默认 `strict`，行为同改造前；试用侧 wide 装配随本暂停批次一并挂起，后续复核前不作为可用能力交付。 |
| 未关闭安全问题 | ① 外部来源身份边界（软链 / junction / 穿越 / UNC / 设备名 / 排除根）；② TOCTOU 检查后替换 / 导入期间修改；③ 目录递归链接逃逸；④ 权限 / 占用 / 枚举失败与损坏 / 格式的分类落点。四项均记为未关闭，复核通过前不解除。 |
| 边界重申 | 不连 NCM1 正式数据库与正式资料目录；不执行正式云端操作；缤纷 S3 继续暂停；不解除生产授权挂账①、PolicyGate、审计与 fail-closed 门禁；不删除 / 覆盖现有试用数据。 |

## 1. 现状复核（当前 HEAD 实际源码，非历史台账推断）

### 1.1 已落地、有隔离测试证据（S1，本批不重开）

- 资料列表：搜索穿透、多字段筛选、升降序、分页、跨页筛选排序、列显隐 / 列序 / 列宽持久化、四维度区间筛选（`library/reader.py`、`library/range_filter.py`、`ui/pages/library_page.py`）。
- 本地元数据写回闭环：标题 / 作者 / 完结 / 标签 / 简介 / 星级，预览先行、可撤销、非白名单剥离、并发与连续修改（`library/writer.py`，`test_writer_metadata*.py`、`test_ui_meta_edit_loop.py`、`test_ui_import_meta_edit_loop.py`）。
- 待整理确认与决议：列表 / 原因与完结筛选、单条 + 批量确认、候选同书 / 不同书决议、免查重对同事务激活、受控完结回写、缺失资料不伪报 SUCCESS（`library/pending_service.py`、`ui/pages/pending_page.py`）。
- 本地 TXT 首尾样例预览（详情页 + 待整理页接入，`library/preview_service.py`）。
- 归档只读浏览：跨书条目分页、版本历史 / 明细只读、按需异步只读核验（`library/archive_service.py`、`archive_probe.py`、`ui/pages/archive_page.py`）。
- 规则：内建规则 / 词典只读目录（`rules/constants.py`、`rules/engine.py`、`rules_catalog_page.py`）；用户规则本地 SQLite 持久化、CRUD / 启停 / 优先级 / 部位范围、管理页（`rules/rule_store.py`、`rules_library_page.py`）；诊断服务与词库同实例装配（`rules/service.py`、`ad_diagnosis.py`、`rules_diagnosis_page.py`）。
- 广告诊断 / 人工复核 / 受控清洗与恢复编排（`library/ad_clean_service.py`、`library/review_service.py`、`ui/pages/ad_clean_page.py`）；本地快照备份回滚（`core/snapshot_backup.py`）。
- 任务内核：调度器 / 状态机 / 仓储 / 恢复 / 准入与审计 / 隐私脱敏（`tasks/`、`security/`、`library/tasks_reader.py`）。

### 1.2 本轮复核确认的真实缺口（S4 / S2，证据位置）

| 域 | NCM1 依据（`modules/`、`ui/pages.py`） | NCM2 现状 | 档 |
|---|---|---|---|
| 任务中心动作 | `pages.py:3299` `TasksPage`：取消任务、失败重试、输入密码续跑、密码库全部试、查看详情、清理已结束、去待确认跳转 | `ui/pages/tasks_page.py` 132 行，**只读观察**；无取消 / 重试 / 清理 / 详情按钮；后端 `scheduler.py:179 request_cancel`、`requeue_and_schedule`、`enqueue` 已具备局部能力，未在页面接线 | S1（只读）/ **S4（动作接线）** |
| 多选批量整理 | `pages.py:390` `LibraryPage` 多选与批量动作；`writer.apply_batch` | `library_page.py:294` 表格为单选；`batch_requested` 信号保留但仅取当前行；`writer.py:129 preview_batch`、`:267 apply_batch`、`:390 undo` 后端已备，缺多选 UI 与批量对话框 | S2（后端）/ **S4（多选交互）** |
| 识别 / 命名纯函数 | `identify.py`（900 行：`parse_filename` / `identify` / `author_from_body` / `build_rename_plan` / 番外判定）、`byline.py`（署名提取）、`titleclean.py`（书名清洗）、`intro_clean.py`（简介清洗）、`naming.py`（落名 / 版本标签剥离） | `ingest/metadata.py` 仅有文件名拆分与 sidecar 读取；**无**识别引擎、署名 / 书名 / 简介清洗、落名规则服务；`library/identify.py` 等模块缺失 | **S4** |
| 识别归组对照应用 | `identify.py` 预览；`dialogs.py:1276` `ReidentifyDialog`、`dialogs.py:1691` `SameBookDialog`（选中 / 全部 / 单包三作用域，勾选应用） | 无识别对照页；写回只能经既有 `writer` 闸门 | **S4**（对照 UI）/ S2（写回后端） |
| 待整理原因细分 | `reasons.py` 9 类枚举与 hints | `library/reasons.py` 已迁入 9 类常量 / ORDER / hints / 归类纯函数；待核对待整理服务是否全量调用细分枚举 | S2（待复核接线深度） |
| 完结扫描回写 | `completion_scan.py` `CompletionScanDialog` 勾选写完结 / 送待处理 | `completion_scan_service.py` 只读建议；`apply_results` / `send_to_pending` 勾选回写未接 | S2（只读扫描）/ S4（回写交互） |
| 审计日志浏览 | `pages.py:7676` `LogsPage` 级别筛选 / 导出 / 打开目录 | 事件已落库（`security_audit_events` / `audit_intents`）；`records_page.py` 仅元数据操作记录；无审计浏览页 | S2（留痕）/ S4（浏览页） |
| 回收站 / 待删区 / 队列 | `TrashPage:6397`、`PendingDeletePage:6973`、`purge_queue.py` / `PurgeQueuePage:10178` | 无软删工作流、无副本待删区、无 `purge_queue` 表 / 服务 / 页；`cloud/delete_service.py` 为云端删除 Mock | **S4**（E3，前置 D 闸门） |
| 高级版本动作 / 拆书 / 合并 | `version_update.py:97/112`、`library.py:188/224`、`pages.py:3631` `VersionComparePanel`、`dialogs.py:2293` `SplitBookDialog`、`pages.py:9686` `MergeDialog`、`merge.py` / `merger.py` | 版本区只读对照；无一键定版、拆书、跨书撞名判定、偏好旧版记忆、多卷合并 | **S4**（破坏性写，需准入 + 审计 + 回滚保护） |
| 规则词库扩展 | `adlexicon.py` 词典增删、`rules.py` 导入导出、`ad_gen.py` 生成候选 + ReDoS 实验室 | 词典增删 / 导入导出 / 测试实验室未迁；用户规则 CRUD 已落地 | S4（后置口径待拍板） |
| 压缩包密码续跑 | `PasswordPage:7114`、`dialogs.py:948/970`、`passwords.py` | 无等待密码续跑链路；`credential_entries` 为条目库 | S4（依赖加密包解压链路） |
| 云端 / 账户 / 对账 | `pages.py:9267` `AccountsPage`、`pages.py:9885` `CloudReconcilePage`、`reconcile.py` / `consistency.py` / `sync_audit.py` | `cloud/` 为内存 Mock；无账户 CRUD / 探测 / 目录浏览 / 对账页 | S2（Mock）/ S6（真实云端，前置 D + E1） |
| 导出 / 设置 / 发布 / 同步 | `library_index.py` / `opds.py` / `publish.py` / `devicesync.py` / `sysbackup.py` / `pages.py:7748` `SettingsPage` / A11/A12 CSV·JSON | 无导出、设置页、索引 / OPDS / 发布、设备同步、完整软件备份业务 | S4（后置专题） |

## 2. 依赖与门禁约束（决定排序）

```
02 台账模型（已落地）
  ├─► 09 列表 / 详情 / 编辑 / 待整理 / 导入（A、B 主体已落地）
03 任务内核（调度 / 状态机 / 恢复已落地）
  ├─► 本地整理类 handler、任务动作接线（本批 B2 范围）
04 闸门生产接入（挂账①，未接通；生产上下文提供者 / 授权持久化 / 临时授权模型未建模）
  ├─► 05 云端上传 / 核验 / 补缺 ──► 06 删除工作流（云端联动）
  ├─► 06 可恢复类本地删除（回收站）
  ├─► 07 完整五级身份 ──► 清洗实写闭环 / 副本处置 / 高级版本动作
08 Vault 服务（S2）─► 账户 / 密码条目维护
```

- **挂账①未销账**：生产形态 `grant_tasks` 非 None 即 fail-closed；闸门未接通并独立验收前，云端写、删除、批量不可逆清理、正式数据迁移不获得开发与执行许可。
- 本批建议范围**不依赖**闸门生产接入：均为隔离库内本地只读建议、经既有 `writer` / 执行入口 + 许可 + 审计的本地元数据写回、任务记录级动作。

## 3. 建议下一批（B2：本地整理余项，可合并为两个交付单元）

> 排序原则：日常高频优先、被依赖优先、本地低风险优先；相关功能合并交付，不拆成孤立小批次。每个单元都必须有真实服务实现、持久化、页面操作与必要测试，不接受按钮 / 空页面 / 文档占位。

### 单元 B2-a：任务中心本地动作闭环（优先，高频入口）

- **内容**：把 `TasksPage` 从只读观察补成可操作的本地任务中心——
  - 取消进行中 / 排队任务（接 `scheduler.request_cancel`）；
  - 失败任务重试 / 重新入队（接 `enqueue` / `requeue_and_schedule` 既有恢复口径；续跑不继承已失效授权，必要时重新校验）；
  - 查看任务详情（payload / 结果 / 错误 / 尝试次数只读展开，脱敏沿用 `presentation`）；
  - 清理已结束记录（仅删任务记录，不碰书库与磁盘文件；审计留痕）；
  - 去待确认跳转保留既有信号。
- **不做**：压缩包密码续跑 / 密码库全试（依赖加密包链路，后置）；云端任务分组与云端重试。
- **写入门禁**：取消 / 重试 / 清理任务记录经既有执行入口与审计；审计不可用 fail-closed；不确定状态保守保留。
- **证据落点**：`tasks/scheduler.py`、`tasks/repository.py`、`library/tasks_reader.py`、`ui/pages/tasks_page.py`。

### 单元 B2-b：资料多选批量整理 + 识别 / 命名纯函数迁入

- **内容**：
  1. 表格多选（`ExtendedSelection`）与批量整理入口：勾选多本 → 批量元数据写回对话框（标题 / 作者 / 完结 / 标签 / 星级 / 简介预览），复用 `writer.preview_batch` / `apply_batch` / `undo`；逐本成功 / 失败 / 跳过留痕，失败可回退。
  2. 识别 / 命名纯函数迁入为隔离服务：`byline.extract_author_byline`、`titleclean.clean_title`、`intro_clean.IntroCleaner`、`naming.sanitize / build_name / versioned_name`、`identify` 的文件名解析 / 作者提取 / 番外判定 / 改名计划；先出**只读建议**（候选书名 / 作者 / 番外标记 / 落名建议），不自动改写。
  3. 识别对照应用：待整理 / 资料页内查看建议 → 勾选应用，写回经既有 `writer` 闸门 + 审计；三作用域（选中 / 全部 / 单包）按 NCM1 口径实现，不确定项不自动落库。
  4. 复核 `reasons.py` 细分枚举在待整理服务的接线深度；补齐一条可命中多类的归类。
- **不做**：正则批量改名（A01/D10）无预览回滚保护前不开放；跨书查重分组对照（D11）独立专题后置；简介重抽自动回填（A09）后置为只读建议。
- **证据落点**：`library/identify.py`（新）、`library/naming.py`（新）、`library/titleclean.py`（新）、`library/intro_clean.py`（新）、`library/byline.py`（新）、`library/writer.py`（复用）、`ui/pages/library_page.py`、`ui/pages/pending_page.py`、新增批量对话框。

### 3.1 明确后置（本批不排期）

- 回收站 / 待删区 / 待删队列（E3，前置 D 闸门 + C 版本留痕）。
- 一键定版 / 拆书 / 跨书撞名判定 / 偏好旧版记忆 / 多卷合并（破坏性写，单列准入 + 审计 + 回滚保护）。
- 广告清洗实写闭环（旧资料重扫 / 批量清洗 / 正本替换 / 备份盘写入）、五级身份（E4，前置 D + 07）。
- 云端适配 / 上传补缺 / 对账修复 / 账户 CRUD / 连接探测（E1/E2，前置 D）。
- 压缩包密码续跑、规则词典增删 / 导入导出 / ReDoS 实验室、CSV·JSON 导出、设置页、索引 / OPDS / 发布、设备同步、完整软件备份业务。
- RAR / 7z / EPUB / MOBI / PDF / AZW 解析继续 unsupported；缤纷 S3 暂停。

## 4. 测试要求（通用）

- 隔离 `tmp_path` + 隔离 SQLite；不连正式库 / 正式资料 / 云端。
- B2-a：取消 / 重试 / 清理 / 详情状态流转正确；重试幂等不重复已提交副作用；清理只删记录不动文件；审计事件可追溯；准入不可用 fail-closed；隐私脱敏生效。
- B2-b：多选批量预览先行、逐本结果留痕、失败可回退；识别纯函数与 NCM1 快照样本逐条对照（书名 / 作者 / 番外 / 落名）；建议只读不自动改写；勾选应用经 writer 闸门与审计；重启后改动持久化。
- 既有导入 / 待整理 / 编辑 / 归档 / 规则 / 清洗 / 任务内核回归全量保持全绿。
- **Windows 未实测声明**：现有证据均为 Linux offscreen；多选交互、文件锁、NTFS 路径大小写 / 长路径、原子替换语义在 Windows 实机复测前标注「Linux 已验证 / Windows 待实测」，不以 Linux 结果冒充 Windows 验收。

## 5. 边界与停手

- 本轮未改业务源码、测试与既有交付证据；未连正式库 / 正式资料 / 真实云盘；未启动删除 / 云端 / 高级版本动作。
- 不重开已通过批次；未实现项不标完成；不新增未经批准的自动清洗 / 自动查重 / 自动批量修改。
- 本计划为建议范围，待 ChatGPT 独立复核与正式施工指令后开工；开工前以 NCM1 快照固定样本与 NCM2 现有服务接口再做一次逐文件取证。
