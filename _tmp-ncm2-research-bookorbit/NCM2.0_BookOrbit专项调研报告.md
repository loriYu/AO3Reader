# NCM2.0_BookOrbit 专项调研报告

任务编号：NCM2-RESEARCH-BOOKORBIT-01
调研对象：开源项目 BookOrbit（https://github.com/bookorbit/bookorbit）
研究版本：`55b93f66276596337b985efc26140bdd4ac302a8`（main 分支，2026-12-25；含已发布 tag v3.13.0 = `c79c0a58346e229905ce894886e9cfe1333302fc`）
报告性质：只做研究与设计对照，不进入开发；未修改 NCM 2.0 任何源码、数据库、配置、正式资料与云端数据
编制日期：2026-12-25

---

## 0. 结论摘要（先看这一段）

1. **BookOrbit 是一个成熟的自托管电子书 / PDF / 有声书 / 漫画管理与阅读平台**，技术栈是 NestJS + Fastify + Drizzle ORM + PostgreSQL 服务端 + React 客户端，以 Docker 自托管形态交付，许可证 AGPL-3.0。它不是 NCM 这类“本地优先、单机桌面、正文 TXT 为主”的资料治理工具，两者目标用户与数据模型差异很大。
2. **八项调研对象中，BookOrbit 真正“已实现且可复核”的是：Book Dock 入库暂存区、Jobs 任务中心（聚合层）、重复检测与合并、Smart Scopes、自定义字段与批量编辑、多库权限与 API Key、外部库迁移（范围有限）。** Editions 只是“轻模型”（书与文件一对多 + 同作品键 + 别名 + 合并），**没有独立的作品 / 版本实体，也没有文件内容版本历史**；迁移只迁“匹配上的书”的叠加数据，**不创建书目、不迁文件与哈希**。
3. **最值得 NCM 2.0 吸收的是“机制”，不是“产品形态”**：暂存区的停放原因枚举与自动入库闸门顺序、判重键分层与“只有标识符才允许自动关联”、合并时文件退役的引用重映射表、字段挑选与锁定、持久化条件集合（Smart Scopes）、迁移计划工件（快照哈希 / 计划哈希 / 干跑 / 阶段幂等 / 失败续跑）、写回后的原子替换与哈希历史。
4. **明确不能照搬的四件事**：(1) 审计是“尽力而为”，写队列满会丢审计事件——与 NCM“审计不可用必须阻断”直接冲突；(2) 迁移只迁叠加数据、不迁书目/文件/哈希，不足以支撑 NCM 1.0→2.0 的“保留 SHA256、文件位置、状态、云端关联、任务记录与配置”；(3) finalize / merge 由 HTTP 请求直接落盘执行，没有 NCM 的单次许可（ONCE / max_uses=1）与受保护执行入口，不能削弱冻结的安全闸门；(4) 服务端 Postgres + 多用户 Web 架构不适合作为 NCM 桌面主体。
5. **NCM 2.0 已不是空白**：当前工作区 `_tmp-ncm2-stage2d/ncm2` 已有九态任务中心（`tasks/status.py`）、可靠审计与许可（`security/audit_service.py`、`security/permit.py`）、待整理与候选（`library/pending_service.py`、`library/orm.py` 的 `candidates` / `book_distinct_pairs` / `book_versions`）、ZIP 解压与 RAR 占位（`library/ingest/archive/`）。因此本报告的定位是**补差与校准**，不是“引进一整套新体系”。
6. **本次结论的证据边界**：全部结论来自固定 commit 的源码逐文件阅读 + 原始文件 HTTP/字节/SHA256 校验（见附录 A），**未运行 BookOrbit 实例，未执行其测试套件**；凡未核对到的点，§10 逐条列出“未验证”。

---

## 1. BookOrbit 项目基本情况与许可证

| 项目 | 内容 | 证据 |
|---|---|---|
| 名称 | BookOrbit | `README.md` 标题 |
| 定位 | Self-hosted library and reading platform for ebooks, PDFs, audiobooks, and comics（自托管书库与阅读平台） | `README.md` 第 1–6 行 |
| 交付形态 | Docker 自托管 Web + 官方 iOS / Android 客户端（README 中有 App Store / Google Play 徽章） | `README.md` 头部徽章区 |
| 技术栈 | 服务端 NestJS + Fastify + Drizzle ORM + PostgreSQL；客户端 React/Vite；仓库含 `server/`、`client/`、`packages/`、`workers/` | `server/package.json`（`@nestjs/core`、`drizzle-orm`、`fastify`、`pg`）；根 `package.json` scripts 含 `dev:client` / `dev:server` / `build:server` |
| 许可证 | **GNU Affero General Public License v3.0（AGPL-3.0）** | `LICENSE` 首行 "GNU AFFERO GENERAL PUBLIC LICENSE Version 3"；字节 34,523，SHA256 `0d96a4ff…`（附录 A） |
| 研究版本 | 主干 commit `55b93f66…`（2026-12-25），已发布 tag v3.13.0 为其祖先（相隔 71 个提交） | 本地克隆 `git log -1`、`git rev-parse v3.13.0`、`git merge-base --is-ancestor` |
| 官方文档 | `docs/` 下 JOBS.md、API_KEYS.md、METADATA_PROVIDERS.md、KOREADER_HASH_MATCHING.md、READ_ALOUD*.md、DEVELOPMENT.md 等 | `ls docs` |

**许可证对本任务的含义**：AGPL-3.0 是强著佐权许可证。NCM 2.0 若**只借鉴设计思想、数据结构与流程**，不复制其代码，则不受传染；若直接搬运源码片段（尤其是服务端 TS 代码），需按 AGPL 处理发布义务。**本报告的所有建议均按“独立实现、仅借鉴设计”给出，不包含任何代码搬运。**

---

## 2. 研究版本、方法与证据规则

### 2.1 固定版本

- 研究 commit：`55b93f66276596337b985efc26140bdd4ac302a8`
- 已发布基线 tag：`v3.13.0` → `c79c0a58346e229905ce894886e9cfe1333302fc`（2026-12-16），是上述 commit 的祖先，研究版本比发布版多 71 个提交。
- 所有源码引用均指向固定 commit，可直接用 `https://github.com/bookorbit/bookorbit/blob/<SHA>/<path>` 复核；原始字节可用 `https://raw.githubusercontent.com/bookorbit/bookorbit/<SHA>/<path>` 复核。

### 2.2 证据分级（沿用 NCM 2.0 审计口径）

| 标签 | 含义 |
|---|---|
| 【源码事实】 | 可在固定 commit 的具体文件 / 行 / 符号上复核 |
| 【文档事实】 | 来自其官方 `docs/` 或 README，且与源码不冲突 |
| 【文档冲突】 | 文档描述与源码实现不一致，以源码为准并标注 |
| 【静态推断】 | 由代码结构推出的结论，未运行验证 |
| 【未验证】 | 本次未核对到，不得当作已实现 |

### 2.3 本次实际执行的操作

1. 克隆固定 commit 仓库到 `~/.doubao/agent_mode/workspace/.tmp_bookorbit/bookorbit`（只读研究，不提交任何改动）。
2. 逐文件阅读 `server/src/modules/`（book-dock、jobs、book-duplicates、book-merge、book-consolidation、book-alias、smart-scope、custom-metadata、library、api-key、migration、audit、bulk-runs、file-write）、`server/src/db/schema/`、`packages/types/src/`、`docs/`。
3. 对 35 个关键文件做 **HTTP 状态 + 字节数 + SHA256** 三重校验（全部 200，本地克隆字节与远端字节 SHA256 全部一致），见附录 A。
4. 未执行 `pnpm install` / 测试套件 / Docker 启动，因此“运行态行为”一律标【未验证】；单元测试文件的存在与断言内容只作为“设计意图旁证”，不作为“已运行通过”的证明。

---

## 3. 八项功能实际实现情况总表

| # | 功能 | 实现状态 | 一句话结论 | 主要证据 |
|---|---|---|---|---|
| 1 | 入库暂存区 Library Dock | **已实现**（未运行验证） | 有完整状态推进、停放原因、自动入库闸门、暂停/恢复、重扫、丢弃留档；失败文件不进入正式库 | `book-dock` 模块 20+ 个源文件 + `db/schema/book-dock.ts` |
| 2 | 后台任务中心 Jobs | **部分实现**（聚合层，已实现） | 统一“列表/动作/分页/视图”，但**没有统一任务表**；各类型状态由各自模块持久化，重启恢复能力因类型而异 | `packages/types/src/jobs.ts`、`modules/jobs/*`、`modules/bulk-runs/*` |
| 3 | 元数据与重复检测 | **已实现**（元数据多来源优先级部分核对） | 本地元数据来源有显式优先级数组；重复检测分“精确键 / 模糊键 / 同作品键”三层 | `library.metadataPrecedence`、`book-duplicates.*` |
| 4 | Editions 与文件版本 | **部分实现（轻模型）** | 无独立作品/版本实体；书↔多文件 + 同作品键 + 别名 + 合并；无内容版本历史，只有写回哈希历史 | `db/schema/books.ts`、`book-alias`、`book-duplicates`、`file_write_log`、`bookFileHashHistory` |
| 5 | Smart Scopes | **已实现** | 条件集合持久化为 JSONB（规则 + 默认排序 + 公开标记），查询时实时求值，不物化成员 | `db/schema/smart-scopes.ts`、`smart-scope.service.ts` |
| 6 | 自定义字段与批量管理 | **已实现** | 字段定义（类型 + 归档）、按库启用、值用类型化列存储且“至多一个非空”；批量编辑接口存在 | `db/schema/custom-metadata.ts`、`custom-metadata.service.ts`、`bulk-edit-metadata.dto.ts` |
| 7 | 多库、权限与 API | **已实现** | 库级 viewer/editor/owner + 只读库 + 格式白名单；API Key 存 SHA-256、读写级、权限数组、库限定、admin 与库限定互斥 | `libraries.ts`、`library-scope.service.ts`、`api-keys.ts`、`docs/API_KEYS.md` |
| 8 | 数据迁移与恢复 | **部分实现（范围窄）** | 4 个来源适配器、干跑计划工件、匹配优先级、已匹配书的人工决议；**只执行 3 个阶段（共享叠加、封面、用户状态），不创建书目、不迁文件/哈希、无整体回滚** | `db/schema/migration.ts`、`migration.service.ts`、`executor/*`、`planner/matching.service.ts` |

“规划中 / 未经验证”的部分集中列在 §10。

---

## 4. 分项调研

### 4.1 入库暂存区（Library Dock）

#### 4.1.1 实现情况【源码事实】

**已实现。** 有一整套独立于正式书库的暂存目录体系（全局 Unsorted + 每个库自己的 dock 目录），文件从落到暂存区到进入正式库是一条显式状态链，而不是“上传即入库”。

关键文件：

- `server/src/db/schema/book-dock.ts`（暂存区数据表、状态与约束）
- `server/src/modules/book-dock/book-dock-ingest.service.ts`（接收、清洗文件名、元数据队列）
- `server/src/modules/book-dock/book-dock-metadata.service.ts` / `book-dock-metadata.utils.ts`
- `server/src/modules/book-dock/book-dock-finalize.service.ts`（正式入库判定与执行，1,700+ 行，核心）
- `server/src/modules/book-dock/book-dock-duplicate.service.ts`（入库前判重）
- `server/src/modules/book-dock/book-dock-join.service.ts`（把文件当作“已有书的另一种格式”并入）
- `server/src/modules/book-dock/book-dock-work-queue.ts`（带优先级与并发的工作队列）
- `server/src/modules/book-dock/book-dock-processing-state.service.ts`（暂停/恢复，且**持久化**）
- `server/src/modules/book-dock/book-dock-ignored-entries.ts`（忽略目录清单）
- `server/src/modules/book-dock/book-dock-kept-files.service.ts`（“保留原文件”留档）

#### 4.1.2 完整流程【源码事实 + 静态推断】

1. **接收**：`ingestUpload`（`book-dock-ingest.service.ts:115`）先做扩展名白名单校验（`UPLOAD_SUPPORTED_FORMATS`，`packages/types/src/upload.ts:3`），再落到临时路径、写盘、生成唯一目标路径，落一行 dock 记录；目录监听 `book-dock-watcher.service.ts` 会扫描共享目录并忽略回收站/快照/点文件等（`book-dock-ignored-entries.ts:5-30`）。
2. **元数据**：进入带优先级与并发上限的元数据队列（`book-dock-work-queue.ts`，`concurrency` + `priority-desc` + `fifo/lifo`），失败可重排（`reruns`）。
3. **判重**：`findMatches` 按 4 类原因由强到弱匹配**目标库内已有书**：`isbn` → `edition_id` → `work_id` → `title_author`（`book-dock-duplicate.service.ts:11-14`）。其中 `IDENTIFIER_MATCH_REASONS` 只认前三个（`isbn/edition_id/work_id`），**题名 + 作者一致不算标识符命中**（`:16`），这是后面“能否自动并入”的关键分界。
4. **人工审核 → 正式入库**：`finalize`（`book-dock-finalize.service.ts:489`）先算“目标位置、库是否接受、是否重复、是否可并入、路径是否冲突”，再执行写盘。入库前有 `POST /book-dock/finalize/preview`（预览）、`files/:id/keep-both`（保留两份）、`files/set-target`（改目标）、`finalize/discard-duplicates`（丢弃重复）。
5. **自动入库（可选）**：`evaluateAutoFile`（`:1486`）在 `ready` 且未被抑制（`autoFinalizeSuppressed`）时判定；`decideAutoFile`（`:1533`）按“人会关心的顺序”依次检查：

   | 顺序 | 检查 | 不通过时写入的 hold 原因 |
   |---|---|---|
   | 1 | 是否有目标（库 + 目录） | `no_destination` / `no_folder` |
   | 2 | 库是否接受该文件（格式/布局） | `not_allowed_in_library` / `unsupported_layout` |
   | 3 | 目标库内是否已有同书（仅查目标库） | `duplicate`（可「保留两份」豁免） |
   | 4 | 自动入库前置条件：置信度阈值、上传者仍有权限 | `low_confidence` / `waiting_for_manager` |
   | 5 | 目标路径是否已被别的书占用 | `destination_conflict` |

   hold 原因枚举在 schema 里被 CHECK 约束固定为 8 个值：`low_confidence`、`no_destination`、`no_folder`、`not_allowed_in_library`、`duplicate`、`destination_conflict`、`unsupported_layout`、`waiting_for_manager`（`db/schema/book-dock.ts:66`）。
6. **失败隔离与恢复**：处理失败的文件**留在暂存区**，不会半截进入正式库；恢复手段是 `POST /book-dock/rescan`（重扫）、`files/:id/refetch-metadata`（重取元数据）、`files/retry-fetch`（重试抓取）、`files/keep-both`（消除重复阻塞）、`files/set-target`（改目标）。暂停/恢复是全局状态且落 `app_settings`（`book-dock-processing-state.service.ts:19-33`），**重启后仍保持暂停**。
7. **防止未确认数据进入正式库**：`finalize` 只接受 `ready` 状态并通过全部前置检查的候选；自动入库还要额外过置信度与上传者权限；重复项默认阻塞，只有“保留两份”或“并入已有书”两条显式路径能放行。**默认路径是“等人确认”，不是“自动放行”。**

#### 4.1.3 关键数据结构【源码事实】

`book_dock_files`（`db/schema/book-dock.ts`）核心字段：

- `status`（推进态）、`holdReason` + `holdDetail`（为什么停在这里，含 `confidence` / `threshold` / `bookId` / `libraryId` / `keepBoth`）
- `autoFinalizeSuppressed`（该行不参与自动入库，常用于“人正在处理”）
- `targetLibraryId` / 目标目录
- `embeddedMetadata` / `fetchedMetadata` / `selectedMetadata`（三份元数据并存，人工可切换）
- `dockId`（属于哪个库的暂存目录）
- `book_dock_paths` 唯一索引保证同一路径不会被重复收进
- `book_dock_kept_files`（保留原文件：按 path + size + mtime 记住“这份文件已在原地保留”，不再重复收进）

#### 4.1.4 与 NCM 2.0 的关系（重要）

NCM 2.0 已有“待整理（Pending）”原型：`src/ncm2/library/pending_service.py` + `library/orm.py` 的 `books.needs_confirm` / `candidates` / `book_versions` / `book_distinct_pairs`，并且已经明确“候选未人工决议前保持 pending，不自动合并、不自动覆盖、不自动选定版本”。**所以 NCM 不需要新建“暂存区”这个概念，需要的是把 BookOrbit 的“原因可解释 + 失败可恢复 + 闸门顺序固定”补进现有 Pending。**

具体缺口（对照 `pending_service.py` 文件头注释的自述边界）：

| NCM 现状 | BookOrbit 有、NCM 缺 | 建议 |
|---|---|---|
| 有 needs_confirm / candidates，但“为什么停在这里”靠推导 | 行级 `holdReason` + `holdDetail` 枚举（8 值） | 补“停放原因码 + 详情”字段与列表筛选，原因码固定枚举，避免自由文本 |
| 有单条/批量确认与候选决议 | 入库前“闸门顺序”明确（目标→库接受→重复→权限→路径冲突） | 把顺序写成文档 + 预检结果清单，先出“会被什么挡住”，再允许确认 |
| 无全局暂停/恢复 | 暂停落盘、重启仍暂停 | 任务中心/入库队列补“持久化暂停” |
| 无忽略目录清单 | 回收站/快照/AppleDouble 清单 | 文件夹导入必须补（NCM 走文件夹导入，这是高频踩坑点） |
| 有 RAR 占位（`rar_unsupported_reason()`，`library/ingest/service.py:204`） | — | BookOrbit 只支持 cbz/cbr/cb7 这类“单书压缩包”，**没有通用 ZIP/RAR 批量导入**，此点不可借鉴，NCM 自己的归档导入方案更完整 |

---

### 4.2 后台任务中心（Jobs）

#### 4.2.1 实现情况【源码事实】

**已实现“聚合层”，不是“统一任务内核”。**

- 类型清单：`story-guide`、`read-along`、`book-merge`、`chapter-edit`、`chapter-lookup`、`duplicate-scan`、`request-download`、`library-scan`、`metadata-fetch`、`author-enrichment`、`bulk-run`（`packages/types/src/jobs.ts:13-24`）。
- 状态：`queued`、`running`、`paused`、`needs-you`、`completed`、`failed`、`cancelled`（`:29`）。
- 视图：`queue` / `needs-you` / `failed` / `history`（`:39`）。
- 动作：`cancel`、`pause`、`resume`、`retry`、`continue`、`dismiss`、`move-to-top`、`prioritize`（`:47`）。
- 标识：`<type>:<native id>`，如 `metadata-fetch:failed`（`:58`）。
- 每个类型有自己的适配器（`implements JobSource`），共 12 个 `*-job-source.ts`（`grep -l "JobSource<"`）。
- **仓库中不存在 `jobs` 表**（`grep "pgTable('jobs'"` 无结果）；`jobs.service.ts:62` 的 `list()` 是把各来源的行合并后**按 keyset 统一排序分页**（`job-keyset.ts`）。

#### 4.2.2 状态机与持久化【源码事实 + 静态推断】

- 状态**不是**集中在一个状态机里，而是每个类型自己定义“什么算 queued/running/needs-you/completed/failed”，Jobs 只做视图映射。
- 因此“应用关闭后任务如何恢复”**因类型而异**：
  - `bulk-runs`：最完整。启动时 `onApplicationBootstrap` → `repo.interruptRunning()` 把上次运行中留下的 run 标 `interrupted`，并通知发起人（`bulk-run-dispatcher.service.ts:76-90`）；用户可从 Jobs 点 `continue` 从 `index` 续跑（`bulk-runs.service.ts:143`）；单账号未完成上限 `BULK_RUN_MAX_UNFINISHED`（`:90-94`），超限 429；每个条目重新解析执行者身份与权限，吊销即停（`bulk-run-actor.service.ts:41-60`）；结算失败会进 `unsettled` 并在每个 tick 重试（`bulk-run-dispatcher.service.ts` `retryUnsettled`）；关机时“留给下次启动标 interrupted”（同文件注释）。
  - `duplicate-scan`：启动时 `markInterruptedScansFailed()`（`book-duplicates.service.ts:171-173`），**中断的扫描直接标失败**，不续跑；扫描任务在一个内存队列里串行执行，且同一用户同时只允许一个活动扫描（`createScanUnlessActive`）。
  - `book-merge`：`onModuleInit` 里做恢复（`book-merge-recovery.service.ts:31-51`），对 `moving` / `committing` 中断的作业执行 `rollback`，未完成的工作回到可解释状态；并且要求先拿到库级操作闸门（`LibraryOperationGate`）才动文件。
  - 其他类型（metadata-fetch、library-scan 等）由各自模块维护“失败窗口 / 最近一次”语义，本次未逐行核对，见 §10。

#### 4.2.3 并发、队列、优先级【源码事实】

- Jobs 本身不排队；排队在各类型内部（如 `book-dock-work-queue.ts` 的并发 + 优先级、`bulk-run-dispatcher` 的 `config.maxConcurrent` + `claimNext`“跳过别人正在跑的账号”）。
- 跨类型“置顶”：`move-to-top` 只在该任务发起人自己的任务内重排，`prioritize` 可排到所有人前面（`jobs.ts:47` 注释）。
- **没有跨类型的全局并发预算**；各类型各管一段。

#### 4.2.4 关键判断：能否用于统一管理 NCM 的六类任务

**不建议照搬其“聚合层”结构，但应采纳它的三条判据。**

NCM 2.0 现状与 BookOrbit 根本不同：NCM 已有**统一 `tasks` 表 + 九态状态机 + `task_events` / `task_logs` / `task_results`**（`src/ncm2/tasks/status.py`、`tasks/models.py`），且状态机把“取消请求 ≠ 已取消”（`CANCEL_REQUESTED`）、“终态不可重入”写死了。这比 BookOrbit“各类型各自为政”的模型更适合 NCM 的审计与 fail-closed 要求。

可采纳的三条：

1. **“needs-you” 作为一等视图**：把“等人做决定”的任务从“失败”和“排队”里独立出来，与 NCM 的 `pending` / 待确认天然契合（NCM 任务与“待整理”是两层，需要显式互链：任务 id ↔ 候选 id）。
2. **`continue` 与 `retry` 分离**：`retry` 重跑一次失败执行，`continue` 从上次断点续跑（BookOrbit 用它跑 bulk 的 `index`）。NCM 现状态机有 `RECOVERING` / `INTERRUPTED`，但缺“断点续跑”的字段语义（进度游标），建议补“可续跑游标 + 续跑不重复已提交副作用”。
3. **单账号未完成上限**：`BULK_RUN_MAX_UNFINISHED` 这类“防堆积”阈值，对 NCM 批量导入/批量清洗同样必要，且应计入审计（超限被拒绝也要可追溯）。

**不能照搬**：把“每类任务自建状态 + 前端聚合”的模式引入 NCM，会破坏 NCM 已冻结的“任务状态 / 业务对象状态 / 副本核验状态三类独立记录”，也会让审计无法在统一入口判定。

---

### 4.3 资料元数据与重复检测

#### 4.3.1 元数据多来源优先级【源码事实】

每个库有显式优先级数组：

```
metadataPrecedence default: ['folderStructure','embedded','nfoFile','opfFile','sidecar']
formatPriority default: epub > pdf > cbz > cbr > cb7 > mobi > azw3 > azw > fb2 > m4b > mp3 > m4a > opus > ogg > flac
organizationMode default: 'book_per_folder'
readOnly default: false
```

（`server/src/db/schema/libraries.ts:33-52`）

含义：**同一本书的元数据按“来源优先级”取，同一本书多格式时按“格式优先级”取主文件**。这是一条“按字段外的整体来源排序”的简单规则，不是“按字段逐个挑最优”。

【未验证】在线元数据 provider（Google Books / OpenLibrary 等）的字段级合并与评分细节本次未逐行核对（仓库有 `METADATA_PROVIDERS.md` 与 `book-metadata-fetch` 模块），§10 列出。

#### 4.3.2 重复检测：三层键 + 置信度【源码事实】

`book-duplicates.repository.ts` 中三类配对：

| 层 | 键 | 位置 | 语义 |
|---|---|---|---|
| 精确 | `file_hash` / `isbn` / `exact_metadata` | `:399`、`:428-436` | 同内容或同标识，直接成对（`exact_metadata` 在排序时优先级高于模糊） |
| 模糊 | 题名 + 作者 trigram 相似度 | `createFuzzyPairs`（`:455`） | 阈值 = `similarityPercent / 100`（默认由 `DUPLICATE_SIMILARITY` 控制） |
| 同作品 | `of_work` / `of_title` / `of_series` | `createOtherFormatPairs`（`:780`） | 明确是“同一作品的其他格式/其他卷”，原因映射为 `same_work` / `title_author` / `series_position`（`:797-804`） |

归一层：`book-duplicate-normalize.ts`（题名/作者归一、ISBN 归一、ASIN 归一）；分组层：`book-duplicate-grouping.ts`（把书对聚成组，并按 `reason` 统计）。

**重要设计**（可复核）：**“精确键命中”与“模糊相似”是两套语义**。精确键可以支撑“自动并入/自动判定”，模糊相似只能“列候选、等人判”。这条边界在 Dock 里被明确写成 `IDENTIFIER_MATCH_REASONS`（只 `isbn/edition_id/work_id`），并注明“题名 + 作者一致也会匹配到删节版或译本，所以不算标识符”（`book-dock-finalize.service.ts` 注释，`decideAutoFile` 内）。

#### 4.3.3 人工修正与“自动识别错误”【源码事实】

- Dock 行保留三份元数据（`embeddedMetadata` / `fetchedMetadata` / `selectedMetadata`），人工可切换、可 bulk-edit（`POST /book-dock/files/bulk-edit`）、可 preview 文件名（`POST /book-dock/files/preview-names`）。
- 重复组有“忽略/保留”的持久化记录（`book_duplicates.dismissals` 表 + `uniqueIndex`，schema 注释明确“保留或忽略是永久决定，重新扫描不会把它们重新变回未决”）。
- 合并走 `book-merge` 作业，有计划（planner）与执行（executor）两段，执行前后有恢复服务兜底。

#### 4.3.4 重复记录合并时如何保护原有数据【源码事实，最关键】

1. **字段挑选**：`resolveFieldSources`（`server/src/modules/book-consolidation/field-picks.ts:120-151`）
   - 人工 override 优先；
   - **锁定字段永远保留目标书**（`isFieldLocked`）；
   - 音频相关字段（narrators / audibleId / librofmId 等）**跟随音频内容所有者**（`followsAudio`），不是跟随“书”；
   - 目标书字段非空 → 保留目标；为空 → 才从被合并书里找第一个非空补上；
   - 每个字段的“携带列”（如 `sortTitle`、`publishedDatePrecision`）与哪些锁字段一起搬，写在 `BOOK_MERGE_FIELD_SPECS` 里，**不是一把梭复制整行**。
2. **文件退役**：`BOOK_FILE_RETIRE_RULES`（`server/src/modules/book-consolidation/book-file-retire-rules.ts:5-30`）逐个列出“引用 `book_files.id` 的表列”在退役时怎么办：`repoint`（改指向存活文件）、`newer-wins`、`survivor-wins`、`drop`（派生数据删除）、`primary`（书的主文件跟着换）。
   - 其中 `reading_progress` = `newer-wins`、`reading_sessions` = `repoint`、`bookmarks` = `repoint`、`koreader_*` 多条保留、`book_file_hash_history` = `repoint`。
   - 文件本身**不是直接删**：注释明确“直接删会级联掉读者的会话、进度和 KOReader 状态，所以 `retireFile` 先把它们搬到留下的副本”。
   - 还有一个**守卫测试**：schema 新增任何指向 `book_files` 的外键但没在规则表登记，测试会失败（注释原文）。
3. **可恢复**：`book-merge-recovery.service.ts` 在 `onModuleInit` 恢复未完成合并；`moving`/`committing` 中断 → `rollback(job.id, job.moves)`；中途拿不到库闸门就“deferred”，不硬来。

#### 4.3.5 对 NCM 的直接映射

| BookOrbit | NCM 2.0 对应 | 差距 |
|---|---|---|
| 精确键 `file_hash` → duplicate | `ingest/dedupe.py` 第 1 条：SHA256 命中既有 `book_files` → `duplicate` 幂等跳过 | 已一致 |
| 精确键 `isbn` / `exact_metadata` | NCM 以 TXT 为主，无 ISBN；可换为“书名 + 作者 + 完结状态 + 章节数 + 字节数”的**强键** | **缺口：NCM 目前题名+作者只落 candidate，没有“强键直接判同版”的中间档** |
| 模糊 trigram | NCM `match_normalize_title` 精确相等 + 归一（`dedupe.py` 自述“百万级 FTS 归后续专题”） | **缺口：规模上来后需要索引化模糊匹配** |
| 同作品 `of_work/of_title/of_series` | NCM `book_versions` + 候选 | 部分对应，NCM 更细（有 `REL_CHANGED/REL_INITIAL/REL_OTHER_PATH/REL_UNCERTAIN`） |
| 退役引用重映射 | NCM 尚无“合并/退役”落库流程 | **缺口（高价值）**：NCM 一旦合并，`book_files` / 归档条目 / 任务记录 / 云端身份的引用必须有显式规则表 + 守卫测试 |
| 字段挑选 + 锁定 | NCM 有 `metadata_op_records`（before/after 快照、可撤销）+ 候选人工决议 | **缺口（中价值）**：缺“锁定字段永不覆盖 + 空值才补”的确定性规则 |

**TXT / 文件夹 / ZIP / RAR 场景的关键差异**：BookOrbit 的判重建立在“文件哈希 + 内嵌元数据”上，**对 TXT 只有一个哈希可用**；NCM 的主力是 TXT + 文件夹 + 压缩包，因此**NCM 必须自建“书名/作者/完结/章节数/字数”这组文本键**，BookOrbit 只能提供“分层 + 只有强键才自动”的设计原则，不能提供现成键。

---

### 4.4 Editions 与文件版本管理

#### 4.4.1 结论：书与文件“半分离”，没有 Editions 实体【源码事实】

- `books` 表：书名、作者、系列、ISBN、`editionName`、`primaryFileId` 等（`db/schema/books.ts`）。
- `book_files` 表：一本书下的多个文件（不同格式/不同卷），`role` 区分正文/音频等，`format` 为格式。
- 同一本书的“另一个格式”进入时，走 `book-dock-join.service.ts`：
  - `acceptsFormats(bookFormats, fileFormats)`（`:152`）判断该书是否还缺这个格式；
  - `hasFolderOfItsOwn(book, libraryFolderPath)`（`:73`）判断该书是不是“自己独占一个文件夹”（`book_per_folder` 模式），否则拒绝并入；
  - 并入只在 `organizationMode === 'book_per_folder'` 时允许（`decideAutoFile` 里的 `joinable` 条件）。
- “同作品”关系不靠外键，而靠**重复检测的同作品键 + 合并 + 别名**：
  - `book-alias`：合并后把源书的标题/作者登记为别名，避免下次又被判成新书；
  - `merged-book-alias.interceptor`：查询时把别名映射回存活书。
- **没有 `editions` / `works` 表**（`grep edition` 只命中 `metadata.editionName` 字段）。

#### 4.4.2 文件替换与历史【源码事实】

- 写回元数据到文件时用**原子替换**：`replaceFileAtomically`（`server/src/modules/file-write/formats/shared/atomic-file-replace.ts:12`）——先 `chmod/chown` 继承原文件属性，再单次 `rename`；失败会清理临时文件；注释明确“硬链接原件会与孪生分离，这是刻意的，孪生通常是做种副本”。
- 写回成功后**更新指纹**：`updateFileStateAfterMetadataWrite(bookId, fileId, fileHash, {mtime, sizeBytes})`（`file-write.service.ts:902-905`），并记 `bookFileHashHistory`（reason = `file_write`）。
- **但没有“内容版本历史”**：旧内容不保留副本，只有“哈希历史行”用于缓存失效（`book-file-hash-history.ts` 注释：注册与失效同事务提交；`kobo_download` 重复投递不使缓存失效）。
- 没有“用户手动替换整本书文件”的一等流程（重扫（scanner）会更新哈希，但是否记历史本次未逐行核对，见 §10）。

#### 4.4.3 对 NCM 的数据模型建议

NCM 现状比 BookOrbit **更接近正确方向**：`books` + `book_files`（`sha256` + `size`）+ `book_versions`（`uq_version_content` 唯一键 `book_id + sha256 + size`）+ `candidates` + `book_distinct_pairs`；并且已经写死“同一本书至多一条 `current`、旧版只置 `historical` 不物理删除、身份不确定记 `uncertain`”（`library/ingest/versioning.py` 文件头）。

建议的增量（不推翻现有模型）：

1. **把“作品 / 版本 / 文件”三层的身份写进文档**：`作品（book）` = 一行 `books`；`版本（version）` = 一行 `book_versions`（内容身份 = SHA256 + size）；`文件（file）` = 一行 `book_files`（位置 + 指纹 + 角色）。BookOrbit 缺这一层，NCM 已有，应明确“以 version 为合并单位，不以 file 为单位”。
2. **补“格式角色”与“多格式关联”**：NCM 可给 `book_files` 增加 `format` + `role`（正文/音频/插图/附属），并为“同作品不同格式”建立 `same_work` 关系（可复用 BookOrbit 的 `of_work` 键思想），但**不建独立 editions 表**，避免过度建模。
3. **补“合并/退役引用规则表 + 守卫测试”**（见 4.3.4）：NCM 合并候选时，`candidates`、`book_versions`、`book_files`、归档条目、任务记录、云端身份都要显式声明 `repoint/newer-wins/drop`，并让测试在“新增外键未登记”时失败。
4. **补“替换前快照 + 替换后指纹回写”**：NCM 清洗替换正本必须有“替换前 SHA256/大小/路径/位置”的快照与审计（这是 NCM 冻结基线，BookOrbit 没有对等机制，只可借原子替换手法）。

---

### 4.5 Smart Scopes 智能条件集合

#### 4.5.1 实现情况【源码事实】

**已实现，且正是 NCM 需要的“文字列表 + 条件集合”形态。**

- 表结构（`db/schema/smart-scopes.ts:6-22`）：`userId`、`name`、`icon`、`filter`（JSONB，类型 `GroupRule | null`）、`defaultSort`（JSONB，`SortSpec[]`）、`isPublic`、`coverAspectRatio`、`syncToKobo`、`displayOrder`。
- 条件规则是**树形**（`GroupRule`）：`packages/types/src/query.ts` 定义，服务端用白名单校验器（`server/src/modules/book/utils/group-rule.validator.ts`）校验字段、操作符、嵌套深度，防止任意 SQL 注入式规则。
- **不物化成员**：查询时用同一套 query builder 求值（`smart-scope.service.ts` 的 list/count 路径），数据变化后集合“自动更新”是**自然结果**（没有后台重算任务）。
- 支持 `public`（他人可见）与私有；支持默认排序随集合保存。
- 支持按自定义字段筛选/排序（`CustomRuleField` / `CustomSortField`，`query.ts`），字段 id 以 `custom:` 前缀绑定。

#### 4.5.2 对 NCM 的应用方案

NCM 的核心界面是**文字列表 / 信息表格**，不做封面墙。Smart Scopes 正好提供“保存下来的筛选视图”，建议：

1. **表结构等价物**：`smart_scopes(id, owner, name, filter_json, sort_json, is_public, display_order)`，`filter_json` 存树形规则，**不存结果集**。
2. **求值位置**：在列表查询层（NCM 的 `library/reader.py` 或未来的表格视图查询）统一求值，**不在 UI 层过滤**，保证“集合内计数、导出、批量操作”三者同源。
3. **规则白名单**：字段只允许 NCM 已有列（书名、作者、完结、评分、字数、章节数、清洗状态、归档状态、云端状态、来源平台、导入时间、标签），操作符只允许 `eq/neq/contains/gt/lt/between/in/not_in`，嵌套深度上限（BookOrbit 有，NCM 应设更严）。
4. **视图命名**：对应 NCM 的实际用途——`待整理`、`缺简介`、`章节数异常`、`已完结未上传`、`云端校验失败`、`一星待处理`。这些都可以是保存的条件集合，而不是新页面。
5. **不做**：封面比例、Kobo 同步、公开分享（NCM 单机/单人为主，公开字段可留但默认 false）。

---

### 4.6 自定义字段和批量管理

#### 4.6.1 数据结构【源码事实】

三张表（`db/schema/custom-metadata.ts`）：

| 表 | 作用 | 关键字段 |
|---|---|---|
| `custom_metadata_fields` | 全局字段定义 | `key`(≤100)、`label`、`type`、`displayOrder`、`archivedAt` |
| `custom_metadata_library_fields` | 字段在哪些库启用 | `fieldId`、`libraryId`、`displayOrder` |
| `book_custom_metadata_values` | 值 | `bookId`、`fieldId`、`valueText` / `valueNumber` / `valueDate` / `valueBoolean` |

**校验机制**（源级约束，非常关键）：

- 值表有 CHECK：`single_value_chk` —— 四个类型列**至多一个非空**（`:98-107`）；
- 主键 `(bookId, fieldId)` 保证一书一字段一条值；
- 归档：删除字段不删数据，只写 `archivedAt`（`custom-metadata.service.ts:131`），读取时“归档或不存在”的 id 直接忽略（`:62-66`）；
- 类型到列的映射在服务层集中（`normalizeValue`），不是让调用方随便塞。

#### 4.6.2 批量编辑【源码事实（部分核对）】

- 存在 `POST /book-dock/files/bulk-edit`（暂存区批量编辑）与 `bulkEditMetadata(bookIds, fields, user)`（`book.service.ts:3368`）+ `dto/bulk-edit-metadata.dto.ts`。
- 同目录还有 `bulk-set-metadata`、`bulk-set-metadata-lock`（**字段锁定**）、`bulk-set-rating`、`bulk-set-status`、`bulk-update-tags`、`bulk-refresh-metadata`——批量能力是“按字段族分开的专用接口”，不是一个万能批量更新。
- 【未验证】批量编辑的事务边界、部分失败语义、与审计事件的对应关系，本次未逐行核对（§10）。

#### 4.6.3 对 NCM 的建议

NCM 已有固定字段（书名/作者/简介/标签/评分/完结/来源平台）和“星级分级”。自定义字段应作为**表格视图的扩展列**，建议：

- 只支持 4 种类型：文本、数字、日期、布尔（与 BookOrbit 对齐，够用且好校验）；
- **值列分开存 + “至多一个非空”约束**（比 JSON 一列更好查、更好建索引）；
- 字段**归档不删**（历史值保留，避免迁移/回滚时丢数据）；
- 批量编辑按“字段族”拆接口（评级 / 状态 / 标签 / 锁 / 自定义字段），每类单独审计，**不做万能批量更新**；
- **字段锁定**（`bulk-set-metadata-lock`）值得抄：锁定后清洗/合并/自动识别都不得覆盖，这是 NCM 反复踩“重洗覆盖人工修正”的正解。

---

### 4.7 多库、权限和 API

#### 4.7.1 多库隔离【源码事实】

- `libraries` 表带 `readOnly`、`allowedFormats`、`excludePatterns`、`metadataPrecedence`、`formatPriority`、`organizationMode`（`db/schema/libraries.ts:28-52`）。
- 一个库可有多个根目录（`library_folders`），每本书有 `libraryFolderId` + `folderPath`。
- 库级“操作闸门”：`LibraryOperationGate`（`common/services/library-operation-gate.service.ts`），合并/恢复要先拿到库锁，拿不到就 deferred，不并发动同一库。
- 库之间的数据边界靠：`library_id` 外键 + `LibraryScopeService` 判定，不是靠 UI 隐藏。

#### 4.7.2 权限模型【源码事实】

- 等级：`viewer` < `editor` < `owner`（`library-scope.service.ts:13` `ACCESS_RANK`）。
- 判定入口唯一：`levelFor()`（`:66-72`）——先看 API Key 的库限定，再看“所有者是否超管”，最后按 key 的 access 上限截断（`capped`）。
- `canSee` / `assertVisible` / `assertLevel` / `filterVisible` / `visibleIdsOrAll` 都走同一处，避免各路由各写一套。
- 还有 `library-access.guard`（路由级）与 `@CurrentUser` 权限装饰器。

#### 4.7.3 API Key【源码事实】

`db/schema/api-keys.ts`：

- `tokenHash`（**SHA-256 全 token，token 本身不存**，`:18` 注释）；
- `tokenHint`（前 8 位给人认）；
- `audience`：`api` / `opds` / `koreader`（CHECK）；
- `access`：`read` / `write`（CHECK）；
- `permissions`：text 数组（细粒度权限）；
- `admin`：布尔；
- `libraryLimited` + `api_key_libraries`：库限定；
- **DB 级约束**：`admin` 与 `libraryLimited` 互斥（`check 'api_keys_admin_not_library_limited_chk'`），`expiresAt > createdAt`；
- `lastUsedAt` / `lastUsedIp` / `revokedAt`；
- `docs/API_KEYS.md`：Read key 只能 GET + 少量只读 POST，否则 403 `API_KEY_READ_ONLY`；库限定对所有“列/搜/开书/改库/扫描/删库”路由生效；超管 key 必须显式 `admin`，且不能与库限定组合；`API_KEY_SCOPE_EXCEEDS_OWNER` 防越权。

#### 4.7.4 与 NCM HOME/OFFICE、隐私模式、授权体系的兼容性

| 维度 | BookOrbit | NCM 2.0 冻结口径 | 兼容性判断 |
|---|---|---|---|
| 模式（HOME/OFFICE） | 无此概念，单用户角色 | 办公默认禁常规云端操作，居家为常规 | **不兼容**：其权限模型是“人/库/密钥”，不是“场景模式” |
| 隐私显示 | 有 Demo/内容过滤 | 隐私层只改呈现不改权限 | 部分可借“内容过滤”实现，但**不得**把隐私当权限 |
| 高风险授权 | 无单次许可；请求即执行 | ONCE / max_uses=1 + 统一执行入口 + 适配器拒绝 | **不兼容**，不可借其执行路径 |
| 多库隔离 | 有（库/文件夹/授权/闸门） | NCM 单机单库为主，未来多库 | 可借“库级闸门 + 统一判定入口” |
| API 自动化 | 有完整 Key 模型 | NCM 若开自动化接口 | 可借，但**高风险动作仍必须 ONCE** |

**结论**：BookOrbit 的“多库 + 权限 + API Key”可以作为 NCM **未来多库与自动化接口**的参考，但它不解决 NCM 的“模式闸门 + 单次许可”问题，两者是不同层次，不能互相替代。

---

### 4.8 数据迁移与恢复

#### 4.8.1 实现范围【源码事实，必须看清楚】

- 来源适配器 4 个：`audiobookshelf`、`booklore`、`calibre-web-automated`、`grimmory`（`server/src/modules/migration/adapters/`）。
- 计划工件表 `migration_plan_artifacts`：`sourceSnapshotHash`、`profileHash`、`planHash`、`plan`(JSONB)、`sourceData`(JSONB)、`summary`（`db/schema/migration.ts:59-77`）。**计划与“当时的源快照 + 配置”绑定**，源或配置变了，计划哈希就变。
- 运行表 `migration_runs`：`state`、`currentStage`、`errorMessage`、`startedAt/endedAt`（`:95-114`）。
- 指标表 `migration_run_metrics`：按 `stage + entityType` 记 `processed/imported/skipped/unresolved/failed`（`:137-152`）。
- 匹配优先级（`planner/matching.service.ts:41-120`）：`isbn` → `asin` → `file_hash` → `path_mapping` → `title_author`；任一环节命中多个 → 记为 `ambiguous`，**不猜**，落 `unresolved`。
- **执行只有 3 个阶段**：`shared_overlays` → `book_covers` → `user_state`（`executor/migration-executor.service.ts:95-105`）。
  - `shared_overlays`：共享标签/系列等叠加数据；
  - `book_covers`：封面；
  - `user_state`：用户状态（进度、书签、批注等）。
  - **没有“创建书籍 / 导入文件 / 导入哈希 / 导入任务记录”的阶段**（`grep "insert into books"` 在 migration 模块无结果）。
- 因此 BookOrbit 的“迁移”是 **“把旧系统的阅读状态与展示数据，贴到新系统里已经扫描好的同一批书上”**，前提是**文件已经在目标库扫描完毕**。这一点 README/文档容易让人误解为“整库迁移”，属于【文档冲突】，以源码为准。
- 幂等与续跑：`resolveCompletedStages` + `executeStage`（`:178-200`）——已完成阶段跳过；每阶段开始清空该阶段指标；每 25 条检查一次 run 是否仍 `running`（被取消/暂停就抛 `RunInterrupted`）；失败 → `failRun` 记 `errorMessage` + `currentStage`；`retryFailedRun` 只允许 `state=failed` 且有计划工件的 run 重跑（`migration.service.ts:285-320`）。
- **没有回滚**：迁移完成的导入不回滚、不补偿删除；也没有“失败自动还原旧数据”。它靠的是“只写叠加数据、不动原书目录”来降低风险。

#### 4.8.2 对照 NCM 1.0 → NCM 2.0 的迁移要求

NCM 的迁移要求是：**保留 SHA256、文件位置、状态、云端关联、任务记录、配置**，且迁移必须“迁移前检查、数据映射、失败回滚、幂等、原数据完整”。

| 要求 | BookOrbit | 结论 |
|---|---|---|
| 迁移前检查 | 有：源连通/能力探测、快照哈希、干跑计划、unresolved 清单 | **可借**（机制成熟） |
| 数据映射 | 有：用户映射、路径映射、书匹配（5 级策略） | **可借** |
| 失败回滚 | **无** | **不可借**；NCM 必须另有“迁移副本 + 逐条校验 + 可回退” |
| 幂等 | 有（阶段级 + 计划哈希绑定） | **可借** |
| 重复执行 | `retryFailedRun` 续跑同一计划 | **可借**（但 NCM 要保证“已导入条目不会重复写”） |
| 原数据完整 | 只写叠加数据、不动原库 | **可借思路**，但 NCM 迁的是“记录 + 文件 + 位置 + 云端身份”，必须自带快照与校验 |
| SHA256 / 文件位置 / 状态 / 云端关联 / 任务记录 | **完全不涉及** | **不可借**，需 NCM 自建 |

**结论**：BookOrbit 迁移模块只能借“**计划工件 + 干跑 + 匹配优先级 + 阶段幂等 + 失败续跑**”这套骨架；**不能**把它的执行范围当成 NCM 迁移的模板。

---

## 5. 值得借鉴 / 不适合借鉴的设计

### 5.1 值得借鉴（按价值排序）

1. **停放原因枚举 + 详情**（8 个 hold reason，CHECK 约束固定）——把“为什么没入库”变成可查询、可统计、可批量恢复的结构化数据，而不是日志里的一句话。
2. **入库闸门顺序固定**（目标 → 库接受 → 重复 → 权限 → 路径冲突）——先算“会被什么挡住”，再执行；顺序本身就是文档。
3. **判重键分层 + “只有标识符才允许自动关联”**——把“精确判定”和“相似候选”彻底分开，避免“题名+作者”误合删节版/译本。
4. **文件退役引用重映射表 + 守卫测试**——合并最危险的不是删书，是**悄悄丢掉进度/书签/哈希历史**；显式规则表 + “新外键必须登记否则测试失败”是工程上最扎实的防漏。
5. **字段挑选规则 + 字段锁定**（锁定永不覆盖、空值才补、音频字段跟随内容所有者、携带列成组搬迁）。
6. **Smart Scopes**（持久化条件树 + 默认排序 + 查询时求值 + 白名单校验），与 NCM 的文字列表/表格完全契合。
7. **迁移计划工件**（sourceSnapshotHash / profileHash / planHash + 干跑 + unresolved 人工决议 + 阶段幂等 + 失败续跑）。
8. **写回原子替换 + 指纹回写 + 哈希历史**（`replaceFileAtomically` + `updateFileStateAfterMetadataWrite`）。
9. **持久化暂停**（暂停状态落 app_settings，重启仍暂停）。
10. **导入忽略目录清单**（回收站/快照/AppleDouble/`$RECYCLE.BIN` 等）。
11. **API Key 的“哈希存储 + 读写级 + 权限数组 + 库限定 + admin 互斥 + 过期/吊销 + 最后使用 IP”**（面向未来自动化接口）。
12. **单账号未完成上限**（防批量堆积，超限 429 且可审计）。

### 5.2 不适合 NCM（并说明原因）

| 设计 | 为什么不适合 |
|---|---|
| 审计 best-effort（队列满丢弃、写失败仅记日志） | 与 NCM“审计不可用必须阻断、不得先写后补”直接冲突（`audit.service.ts:41-56` 明确“write queue full → audit write dropped”） |
| 迁移只迁叠加数据、不建书目/不迁哈希 | 撑不起 NCM 1.0→2.0 的“保留 SHA256/位置/状态/云端关联/任务/配置” |
| HTTP 请求直接 finalize / merge 落盘 | 绕过 NCM 的单次许可与统一执行入口；必须包 `ProtectedOperationEntry` |
| 服务端 Postgres + 多用户 Web | NCM 是 Windows 桌面 PySide6 + SQLite + 本地优先；引入服务端会破坏“默认不上云/本地优先” |
| 封面墙、阅读目标、阅读连续天数、阅读洞察 | NCM 明确不用封面墙与阅读统计作为核心界面 |
| 长寿命 API Token 作为高风险凭证 | NCM 高风险必须 ONCE / max_uses=1；长寿命 token 属于“持续授权”，只能用于只读/低风险 |
| 自动归档（autoFinalize）作为默认行为 | NCM 的“人工确认”是冻结口径；只能借“阈值 + 闸门”做预检，不能默认自动入库 |
| Kobo / OPDS / KOReader 同步 | 与 NCM 使用场景无关，纯增复杂度 |

---

## 6. 与 NCM 2.0 现有架构的兼容性分析

逐条核对任务书列出的 12 项要求（“兼容/需改造/不兼容”三档）。

| # | NCM 2.0 要求 | BookOrbit 实际 | 判断 | 说明 |
|---|---|---|---|---|
| 1 | 本地优先，默认不自动上传云端 | 文件就在本地库目录；无云端上传概念（只有 KOReader/OPDS 同步） | **兼容（思想一致）** | 但不能引入其“服务端 + 外部数据库”形态 |
| 2 | 云端统一小蓝，暂不启用缤纷云 | 无云端层 | **无对应（不冲突）** | 云端任务仍由 NCM 自建，BookOrbit 无可借 |
| 3 | 高风险操作必须授权 | 有权限，但无逐次授权；请求即执行 | **不兼容** | 必须改造为“准入 + 执行边界”两层 |
| 4 | 危险操作可靠审计，审计不可用继续阻断 | 审计异步、队列满即丢、写失败只记日志 | **不兼容（必须拒绝）** | NCM 侧已有 `security/audit_service.py` 的 fail-closed，不得被其模式污染 |
| 5 | ONCE / max_uses=1 | 无单次许可；API Key 是长寿命 token | **不兼容** | NCM `security/permit.py` 已实现单次消费 + HMAC 完整性校验，保持 |
| 6 | ProtectedOperationEntry 必须执行 | 无统一执行入口；`finalize`/`merge` 直接落盘 | **不兼容** | 所有借鉴来的写操作必须挂到 NCM 执行入口 |
| 7 | 迁移保留 SHA256/位置/状态/云端关联/任务/配置 | 只迁叠加数据，不迁书目/文件/哈希 | **部分兼容（仅骨架）** | 借计划工件与幂等；执行范围必须 NCM 自建 |
| 8 | 支持 TXT/文件夹/ZIP/RAR 本地导入 | 支持 epub/kepub/pdf/djvu/mobi/azw/azw3/cbz/cbr/cb7/fb2/m4b/m4a/mp3/opus/ogg/flac；**无 TXT、无通用 ZIP/RAR 批量导入** | **不兼容（能力缺口）** | NCM 的 RAR 目前也只是占位（`rar_unsupported_reason`），不能指望 BookOrbit |
| 9 | 不用封面墙、阅读统计作核心界面 | 产品核心就是封面墙 + 阅读进度/目标/连续天数 + 洞察 | **不兼容（形态相反）** | 只借数据层，不借 UI |
| 10 | 文字列表、信息表格为主 | 有列表/表格查询能力，但主界面是封面网格 | **部分兼容** | 可借其查询/条件集合/批量接口，不借其视觉 |
| 11 | 保留隐私保护原则 | 有 Demo/内容过滤，隐私当成“可见性” | **需改造** | NCM 隐私是“只改呈现不改权限”，两者不能混 |
| 12 | HOME/OFFICE 双模式 | 无模式概念 | **不兼容** | 其权限模型是“角色 + 库 + 密钥”，无法映射模式闸门 |

**总体判断**：BookOrbit 与 NCM 2.0 **在“数据层机制”上高度可借，在“执行与安全层”上几乎完全不可借**。任何借鉴都必须落在 NCM 已冻结的两级闸门之内，且不得削弱 ONCE、可靠审计、执行入口三条基线。

---

## 7. 建议纳入 / 暂缓 / 不采用清单（A / B / C / D）

分类定义：**A 强烈建议纳入；B 有价值，建议后续纳入；C 暂时保留研究；D 不建议采用。**

### 7.1 A 类（强烈建议纳入，仅设计层，不涉及本批开发）

| 编号 | 建议 | 对应 BookOrbit 证据 | NCM 落点 | 为什么是 A |
|---|---|---|---|---|
| A1 | **停放原因码 + 详情**：待整理条目必须有结构化“为什么停在这里”，枚举固定、可筛选、可批量恢复 | `db/schema/book-dock.ts:50,66`（8 值 CHECK）；`finalize:1596-1610` | `library/pending_service.py` + `books/candidates` 增字段；`pending_page.py` 列表列 | 当前“原因靠推导”，无法统计与批量处理；成本低、收益直接 |
| A2 | **入库前预检顺序固定**（目标→库接受→重复→权限→路径冲突），先出“会被什么挡住”的清单，再允许确认 | `decideAutoFile:1533-1610` | Pending 确认前的校验链 + 确认页预览 | 把“确认”从“点按钮试试”变成“先看影响清单” |
| A3 | **合并/退役的引用重映射规则表 + 守卫测试**（新外键未登记即测试失败） | `book-file-retire-rules.ts:5-30` | `book_files` / `book_versions` / `candidates` / 归档条目 / 任务记录的合并流程 | 合并最易“悄悄丢数据”，这是工程级防漏 |
| A4 | **字段挑选规则**：锁定字段永不覆盖、目标非空优先、空值才补、音频/角色跟随内容所有者、携带列成组搬 | `field-picks.ts:120-151`、`BOOK_MERGE_FIELD_SPECS` | 候选决议/版本定版/合并 | 直接解决“重洗覆盖人工修正”的老问题 |
| A5 | **判重三层键 + “仅强键可自动判定”**：内容哈希/强标识 → 同版；题名+作者 → 仅候选 | `book-duplicates.repository.ts:399-436,455,780-804`；`IDENTIFIER_MATCH_REASONS` | `ingest/dedupe.py` 增“强键”档（书名+作者+完结+章节数+字节数） | 现在只有“哈希同/题名同”两档，中间档缺失导致大量手工 |
| A6 | **Smart Scopes 式条件集合**（持久化条件树 + 默认排序 + 查询时求值 + 白名单校验） | `smart-scopes.ts`、`group-rule.validator.ts` | 资料列表/表格视图的“保存视图” | 与 NCM 文字列表形态完全契合，替代封面墙的最佳工具 |
| A7 | **迁移计划工件**：源快照哈希 + 配置哈希 + 计划哈希 + 干跑 + unresolved 人工决议 + 阶段幂等 + 失败续跑 | `migration.ts:59-77,95-152`；`matching.service.ts:41-120`；`executor:95-105,178-200`；`retryFailedRun` | NCM 1.0→2.0 迁移 | NCM 迁移正是最需要“可复核、可续跑、不猜”的场景 |
| A8 | **写回原子替换 + 指纹回写 + 哈希历史** | `atomic-file-replace.ts:12`；`file-write.service.ts:902-905` | NCM 清洗替换正本 / 元数据写回 | 防“写到一半断电留下半个文件”；与 NCM 快照要求互补 |

### 7.2 B 类（有价值，建议后续纳入）

| 编号 | 建议 | 依据 | 备注 |
|---|---|---|---|
| B1 | 自定义字段：4 类型 + 类型化值列 + “至多一个非空”约束 + 归档不删 + 按库启用 | `custom-metadata.ts:22-107` | 作为表格扩展列，先做 1–2 个试点字段 |
| B2 | 字段锁定（`bulk-set-metadata-lock`）接入清洗/合并/自动识别 | `dto/bulk-set-metadata-lock.dto.ts` | 与 A4 配套，优先级可提到 A 之后立即做 |
| B3 | 批量编辑“按字段族拆接口”（评级/状态/标签/锁/自定义字段），各自审计 | `bulk-*.dto.ts` | 不做万能批量更新 |
| B4 | 持久化暂停（暂停状态落配置，重启仍暂停） | `book-dock-processing-state.service.ts:19-33` | 任务中心与入库队列都需要 |
| B5 | 单账号未完成上限（防批量堆积，超限拒绝并审计） | `BULK_RUN_MAX_UNFINISHED`、`bulk-runs.service.ts:90-145` | 与 NCM 批量清洗/批量导入配套 |
| B6 | Jobs 视图口径：`needs-you` 独立视图 + `retry`/`continue` 分离 + keyset 跨类型分页 | `jobs.ts:29-58`、`job-keyset.ts`、`bulk-run-dispatcher` | NCM 已有统一 tasks 表，只借“视图与动作语义”，不借数据层 |
| B7 | 导入忽略目录清单 | `book-dock-ignored-entries.ts:5-30` | 文件夹导入必需 |
| B8 | API Key 模型（哈希存储/读写级/权限数组/库限定/admin 互斥/过期吊销/最后使用 IP） | `api-keys.ts:7-46`；`docs/API_KEYS.md` | 仅在 NCM 未来开放自动化接口时启用；高风险仍须 ONCE |
| B9 | 库级操作闸门（同一库的合并/恢复串行化，抢不到就 deferred） | `LibraryOperationGate`、`book-merge-recovery.service.ts:55-70` | 防并发动同一库 |

### 7.3 C 类（暂时保留研究）

| 编号 | 内容 | 保留原因 |
|---|---|---|
| C1 | 自动归档 autoFinalize（阈值 + 上传者权限 + 自动并入） | NCM“人工确认”是冻结口径；只研究“阈值公式 + 闸门顺序”，不启用自动入库 |
| C2 | 在线元数据抓取的多 provider 排序与字段级合并 | 与“本地优先、默认不联网”有张力；需先定“联网抓简介”的边界与回退 |
| C3 | Editions 轻模型（同作品键 + 别名）作为“版本关系”补充 | NCM 已有 `book_versions`，再引入 work/edition 实体有过度建模风险，先研究映射 |
| C4 | KOReader / OPDS / Kobo 同步与哈希匹配 | 与 NCM 场景无关；其 `KOREADER_HASH_MATCHING.md` 只作“外部设备如何用哈希识别文件”的参考 |
| C5 | 有声书 / 漫画（cbz/cbr/cb7）相关流程 | NCM 以 TXT 为主，暂不需要 |

### 7.4 D 类（不建议采用）

| 编号 | 内容 | 原因 |
|---|---|---|
| D1 | 审计 best-effort（队列满丢弃、失败只记日志） | 违反“审计不可用必须阻断” |
| D2 | 只迁叠加数据、不建书目/不迁哈希的迁移执行范围 | 不满足 NCM 迁移要求 |
| D3 | HTTP 请求直接执行 finalize / merge | 绕过 ONCE 与统一执行入口 |
| D4 | 服务端 Postgres + 多用户 Web 作为 NCM 主体 | 破坏本地优先与桌面形态 |
| D5 | 封面墙 / 阅读统计 / 阅读洞察作为核心界面 | 与 NCM 界面口径相反 |
| D6 | 长寿命 API Token 承担高风险动作 | 与 ONCE / max_uses=1 冲突 |
| D7 | 合并时直接移动/删除文件而不留外部快照 | NCM 要求“先快照后副作用 + 可靠审计”，其内部 moves 不足以替代 NCM 的删除/替换工作流 |

---

## 8. 技术实现难度、潜在风险与依赖关系

### 8.1 难度评估（按 NCM 侧实现，不是改 BookOrbit）

| 建议 | 难度 | 主要工作量 | 风险 |
|---|---|---|---|
| A1 停放原因码 | 低 | 加枚举 + 迁移旧数据 + 列表列 + 筛选 | 枚举设计过细/过粗都会返工；需一次定稳 |
| A2 预检顺序 | 中 | 把校验链抽成纯函数 + 预览结果结构 + UI 呈现 | 与现有确认流程耦合，容易“预览”和“执行”走两套逻辑；必须同源 |
| A3 引用重映射表 | 中高 | 全库梳理 `book_files` 外键 + 规则表 + 守卫测试 + 合并流程接入 | 漏一张表就是数据丢失；必须先做“外键清单”再动手 |
| A4 字段挑选 + 锁定 | 中 | 字段规格表（含携带列）+ 锁定字段持久化 + 合并/定版接入 | 与“候选人工决议”冲突时需要明确优先级（人工 override > 锁 > 非空 > 补空） |
| A5 判重强键 | 中 | 键设计（书名+作者+完结+章节数+字节数）+ 索引 + 阈值 + 误判回收 | 强键过严导致“同版识别不出来”，过松导致误合并；必须留“人工翻案”通道 |
| A6 Smart Scopes | 中低 | 规则树 schema + 白名单校验 + 查询层求值 + 保存视图 UI | 规则树求值若写进 UI，会与导出/批量不一致；必须服务层统一 |
| A7 迁移计划工件 | 高 | 源快照 + 计划哈希 + 干跑 + unresolved 决议 + 阶段幂等 + 续跑 + 校验 | 迁移是高风险区，必须有“迁移副本 + 逐条校验 + 回退”兜底，不能只靠幂等 |
| A8 原子替换 + 指纹回写 | 中 | 临时文件 + rename + 属性继承 + 哈希/大小/mtime 回写 + 历史 | Windows 上 rename 覆盖语义与 POSIX 不同，需按 NCM 平台验证（【未验证】） |
| B1/B2/B3 自定义字段与批量 | 中 | 三表 + 值约束 + 归档 + 按字段族批量接口 | 容易做成“万能批量”，审计粒度会失控 |
| B4 持久化暂停 | 低 | 状态落配置 + 启动读取 | 无 |
| B6 Jobs 视图语义 | 中 | needs-you 视图 + continue 游标 + keyset 分页 | NCM 已有九态，改动要避免破坏状态机合法转换表 |
| B8 API Key | 中 | 表 + 鉴权中间件 + 权限映射 + 审计 | 一旦开放写权限，必须逐路由挂“许可”，否则绕过闸门 |

### 8.2 依赖关系（先做什么，后做什么）

```
A1 停放原因码 ─┐
A2 预检顺序   ─┼→ 待整理页（Pending）改造 ─→ 批量确认/批量恢复
A4 字段挑选/锁定 ─→ A3 合并/退役规则表 ─→ 合并流程（候选决议之后）
A5 判重强键 ─────→ 候选生成质量 ─→ 合并入口
A6 Smart Scopes ─→ 文字列表/表格视图 ─→ B1 自定义字段（扩展列）─→ B3 批量编辑
A7 迁移计划工件 ─→ NCM 1.0→2.0 迁移（依赖 A3 的身份规则、A8 的指纹回写）
A8 原子替换/指纹 ─→ 清洗替换正本、元数据写回
B4/B5/B6 ─→ 任务中心体验（依赖现有九态，不依赖 A 系列）
B8 API Key ─→ 自动化接口（依赖 D3 的反面：所有写操作必须过执行入口）
```

### 8.3 风险清单

1. **把“借机制”做成“借架构”**：最容易发生的偏差是顺手引入服务端/Postgres/多用户模型，直接破坏本地优先。
2. **安全闸门被稀释**：任何“自动入库/自动合并/自动迁移”的便利性设计，都可能成为绕过 ONCE 与审计的入口。
3. **合并丢数据**：没有引用规则表与守卫测试，合并一次就可能丢进度/书签/云端身份。
4. **迁移不可回退**：BookOrbit 没有回滚，NCM 若照抄“只写叠加数据”的思路迁移正式库，会不可逆。
5. **强键误判**：TXT 场景下“书名+作者”重名率远高于 EPUB（同名不同书、同一书不同版本极多），强键必须可翻案。
6. **平台差异**：BookOrbit 是 Linux 容器，NCM 是 Windows 桌面；原子替换、大小写不敏感、路径长度、文件锁语义都不同（【未验证】需在 Windows 实测）。

---

## 9. 最终建议的实施优先级

> 本批**只出研究报告，不进入开发**。下列优先级是“未来若采纳时的顺序建议”，不是本批执行项。

| 优先级 | 建议项 | 理由 |
|---|---|---|
| **P0（先做，且只做设计）** | A3 引用重映射表 + A4 字段挑选/锁定 + A1 停放原因码 | 这三项直接对应 NCM 当前最痛的三件事：合并丢数据、重洗覆盖人工修正、待整理原因不可解释；且都不触碰云端与迁移高风险区 |
| **P1** | A2 预检顺序 + A5 判重强键 + A6 Smart Scopes | 提升“确认前可见、候选更准、列表更好用”，全部是本地只读/低风险能力 |
| **P2** | A8 原子替换/指纹回写 + B4 持久化暂停 + B7 忽略目录 | 工程健壮性；为后续清洗与文件夹导入铺路 |
| **P3** | A7 迁移计划工件（配 NCM 自建迁移执行与回退） | 迁移是高风险，必须等身份规则（A3）与指纹（A8）落地后再做 |
| **P4** | B1/B2/B3 自定义字段与批量族、B5/B6 任务体验、B9 库闸门 | 体验与扩展性，不阻塞主线 |
| **P5（仅研究，不排期）** | B8 API Key、C1–C5 | 涉及对外接口或与 NCM 场景无关，先研究 |

**不建议排期的**：D1–D7 全部。

---

## 10. 尚未验证的内容（必须与结论分开看）

### 10.1 BookOrbit 侧未验证

1. **未运行 BookOrbit 实例**：未启动 Docker，未登录 Demo，未做端到端入库/合并/迁移操作。所有“行为”结论均来自源码阅读与静态推断。
2. **未执行其测试套件**：仓库有大量 `*.test.ts`（单测/集成测），本次只把测试文件当作“设计意图旁证”，**没有运行**，不能声称“测试通过”。
3. **在线元数据 provider 的字段级合并与评分**：`METADATA_PROVIDERS.md` 与 `book-metadata-fetch` 模块存在，但“多 provider 冲突时逐字段如何取舍”本次未逐行核对。
4. **UI 形态**：只看了 schema/服务/文档，未核对其列表与表格视图的实际渲染与交互。
5. **批量编辑的事务边界与部分失败语义**：确认了 `bulkEditMetadata`（`book.service.ts:3368`）与 `bulk-edit-metadata.dto.ts` 存在，未逐行核对其事务、审计与回滚。
6. **scanner 重扫是否记哈希历史**：确认了 `file_write` 与 `kobo_download` 两个 reason 会记 `bookFileHashHistory`，扫描路径是否登记未核对。
7. **GitHub 社交数据**（star / fork / 下载量）：GitHub API 在本机被限流（HTTP 403 rate limit），未取到权威数值；README 徽章来自第三方服务，不作为事实结论。
8. **各任务类型的重启恢复细节**：只核对了 `bulk-runs`、`duplicate-scan`、`book-merge` 三类；其余（`metadata-fetch`、`library-scan`、`chapter-*`、`read-along`、`story-guide`、`request-download`、`author-enrichment`）未逐类核对。

### 10.2 NCM 2.0 侧口径说明

1. 本报告引用的 NCM 2.0 代码为工作区 `_tmp-ncm2-stage2d/ncm2`（隔离库原型），**不是正式库/正式资料**；其中 RAR 仍为占位（`rar_unsupported_reason`），`file_locations` 等完整台账尚未建（`library/orm.py` 文件头注明“不建立旧版 contents/files/locations 完整关系映射，归后续专题”）。
2. 本报告**没有**读取或修改 `F:\NCM` 的任何正式数据；也未连接任何云盘做任何写操作。

---

## 11. 停止声明

- 本批**只完成 BookOrbit 调研与报告**，未修改 NCM 2.0 任何产品源码、数据库、配置、正式资料与云端数据。
- 未启动任何合并、迁移或重构；未宣布 NCM 2.0 已吸收任何 BookOrbit 功能。
- 本报告提交后即停止，等待 ChatGPT 独立审核；**不自行开始下一批功能开发**。

---

## 附录 A：关键文件取证表（固定 commit `55b93f66…`）

校验方式：对每个路径请求 `https://raw.githubusercontent.com/bookorbit/bookorbit/55b93f66276596337b985efc26140bdd4ac302a8/<path>`，记录 HTTP 状态、字节数，并计算 SHA256；同时校验本地克隆同路径文件 SHA256，全部一致（"一致"列全为 SAME）。

| # | 文件路径 | HTTP | 字节 | SHA256 |
|---|---|---|---|---|
| 1 | docs/JOBS.md | 200 | 9,098 | `39ee9a87838f58b0c304dfcef43aa2a932b84c565783665f806b0a1a49ed495b` |
| 2 | docs/API_KEYS.md | 200 | 8,335 | `569cda44628ad401114679ac187af6e0efdc35795830d353d06dd8cf2e63c8c1` |
| 3 | LICENSE | 200 | 34,523 | `0d96a4ff68ad6d4b6f1f30f713b18d5184912ba8dd389f86aa7710db079abcb0` |
| 4 | packages/types/src/jobs.ts | 200 | 7,654 | `4a4a1201918751c64c8c9768ba682c1ea62c4c48b0cf3f822098e7125f2b6fe2` |
| 5 | packages/types/src/upload.ts | 200 | 3,440 | `2945ffbb2e726632ff472d0846ea44b372d8c7cbda416532840aca2a9cf2bd79` |
| 6 | packages/types/src/query.ts | 200 | 18,822 | `461dd032f59c7fa1054dfe6e718c22bd8c4de85cd258a6953c3198bc3a06dcb9` |
| 7 | server/src/db/schema/book-dock.ts | 200 | 7,197 | `ef01d412ef668db1d1b78eb184c9ce5efd1343af1291d6a689ab380ac8be03e8` |
| 8 | server/src/db/schema/books.ts | 200 | 6,246 | `391a4ea0e3340391e05d00c908f08b4e23ca052b0464f8e27212fe6bb8e37afa` |
| 9 | server/src/db/schema/libraries.ts | 200 | 7,394 | `3b812f8d48e293add856cfcea7a60dbb814518d17f350dfc158c84c4075d412c` |
| 10 | server/src/db/schema/book-duplicates.ts | 200 | 9,028 | `d139a6568fc235a3ac526d1941c45f44162a7aa1a3e89fb0cd3f266951c85f1c` |
| 11 | server/src/db/schema/smart-scopes.ts | 200 | 2,241 | `1b48e87b31a0ca5f34fdd9e93f4aaf221628a6342d50e96808f5c69fd4d5428a` |
| 12 | server/src/db/schema/custom-metadata.ts | 200 | 4,160 | `b41b994dff5c9b36a46f954366f657df768b1b04c11c4799eb2cbbf1a6249c31` |
| 13 | server/src/db/schema/api-keys.ts | 200 | 2,796 | `d131f448654c0021ac9f281bdebf8538965e80b4a15f0d6550c4f6bf64b8a129` |
| 14 | server/src/db/schema/migration.ts | 200 | 8,009 | `7fd9c303cabefe5211f6d155c8f9ed6f29571e4ce7f4c4f8169971b1ad490da5` |
| 15 | server/src/db/schema/bulk-runs.ts | 200 | 3,620 | `fd37f270527b440be7cf65a1c0742dc9e2bea2b04022a4b1ecace0f0bad03fa0` |
| 16 | server/src/db/schema/audit.ts | 200 | 2,316 | `a06adb3297959f2f93a742d9b5b48f5483ac647f6d28c1c019f869f696e707f3` |
| 17 | server/src/modules/book-dock/book-dock-ingest.service.ts | 200 | 33,240 | `20301915bc6df2afdbc0e0a554acdcec6b077290c29590b88af64fb972398794` |
| 18 | server/src/modules/book-dock/book-dock-finalize.service.ts | 200 | 122,329 | `e5db1bfce54609e2113524b30431583e044f0b98e1e578afc1e55e610b0e5788` |
| 19 | server/src/modules/book-dock/book-dock-join.service.ts | 200 | 13,809 | `29d489a9c27ebc0fa015eb60cdd51bb412ed67aa6c4fa3fe2d7032af29938797` |
| 20 | server/src/modules/book-duplicates/book-duplicates.service.ts | 200 | 24,732 | `616150d0a25e067cee5b95f68d166d796058ebc3c5be0ada415122ca44891593` |
| 21 | server/src/modules/book-duplicates/book-duplicate-grouping.ts | 200 | 4,877 | `c577d6c41fbbddddc545f6d14586748a77952f582f1e7e3b10a50aae41aaa35a` |
| 22 | server/src/modules/book-duplicates/book-duplicate-normalize.ts | 200 | 4,896 | `6b9887370a9706917864951d6b0634262e48132ccc00d5210b60300447840f99` |
| 23 | server/src/modules/book-merge/book-merge-recovery.service.ts | 200 | 5,835 | `6dd4a47526aca2da2ac67a91e2a816eea6764d233dce37ab70835b5d1f67814c` |
| 24 | server/src/modules/book-merge/book-merge.executor.ts | 200 | 16,703 | `fe980d2de109b6fdc5d883684f6ac510071ff3fe42e4dac1fc742d3de7f4dcb9` |
| 25 | server/src/modules/smart-scope/smart-scope.service.ts | 200 | 15,859 | `20339a19a14eb007c2ec90bb5cf522e35d8aaa1fde31dff3164c7d9db1d9b5b4` |
| 26 | server/src/modules/custom-metadata/custom-metadata.service.ts | 200 | 15,490 | `433da8f669bbce8c88e49c3aad12d7754c5972d2a31f0142ee192fc25ad2f4e0` |
| 27 | server/src/common/library-scope/library-scope.service.ts | 200 | 6,497 | `9f14d9f93415e05f07cad1591dda7fe823a85f2724aa3826d39ad411f5d3ccc0` |
| 28 | server/src/common/guards/api-key-policy.guard.ts | 200 | 1,932 | `43a3e5fd52426d409d32b1d4d805be5898daeba767ca456e367a983abc8f0516` |
| 29 | server/src/modules/bulk-runs/bulk-run-dispatcher.service.ts | 200 | 17,810 | `dfa013e7d3187224f24e21b376cc79991a08d12a0a0acd3bf25ecbee2a6dfafd` |
| 30 | server/src/modules/migration/migration.service.ts | 200 | 21,723 | `9399d43c18a2213fdcd2f2f09b7cb5d9461b80e3f6f30d1f8d5109e0d4e3b4a1` |
| 31 | server/src/modules/migration/planner/matching.service.ts | 200 | 22,342 | `30f43941dc7654d0d9c611fde8ac34b0ee196f424ad0153bca28dea72f7de529` |
| 32 | server/src/modules/file-write/formats/shared/atomic-file-replace.ts | 200 | 2,256 | `5ef9e47061a109a431cdd32a0e725a8ebffe6c422871e49bed3d8a7e4ba0343d` |
| 33 | server/src/modules/audit/audit.service.ts | 200 | 10,075 | `aed0287d8becdd9a329863cc459b904389215b62ae9775c5e8c72d6ce66bb97b` |
| 34 | server/src/modules/jobs/job-source.ts | 200 | 2,736 | `47917db57796f20df924856233f643798be0b2e86fe1bbe3682bc11c3fdefe53` |
| 35 | server/src/modules/jobs/jobs.service.ts | 200 | 9,791 | `794bb2c1c2338e2ebe9f5ac5465931e3067650e8d688b96a9d932669f22fef24` |

> 说明：表中 35 项全部为 200 且 SHA256 与本地克隆一致；行号引用基于该 commit 的实际文件内容。

---

## 附录 B：固定 SHA 复核链接（可直接打开）

- 仓库主页（固定版本）：`https://github.com/bookorbit/bookorbit/tree/55b93f66276596337b985efc26140bdd4ac302a8`
- Jobs 文档：`https://github.com/bookorbit/bookorbit/blob/55b93f66276596337b985efc26140bdd4ac302a8/docs/JOBS.md`
- API Key 文档：`https://github.com/bookorbit/bookorbit/blob/55b93f66276596337b985efc26140bdd4ac302a8/docs/API_KEYS.md`
- Dock 最终入库核心：`https://github.com/bookorbit/bookorbit/blob/55b93f66276596337b985efc26140bdd4ac302a8/server/src/modules/book-dock/book-dock-finalize.service.ts`
- Dock 数据表：`https://github.com/bookorbit/bookorbit/blob/55b93f66276596337b985efc26140bdd4ac302a8/server/src/db/schema/book-dock.ts`
- 判重扫描：`https://github.com/bookorbit/bookorbit/blob/55b93f66276596337b985efc26140bdd4ac302a8/server/src/modules/book-duplicates/book-duplicates.service.ts`
- 合并恢复：`https://github.com/bookorbit/bookorbit/blob/55b93f66276596337b985efc26140bdd4ac302a8/server/src/modules/book-merge/book-merge-recovery.service.ts`
- Smart Scopes 表：`https://github.com/bookorbit/bookorbit/blob/55b93f66276596337b985efc26140bdd4ac302a8/server/src/db/schema/smart-scopes.ts`
- 自定义字段表：`https://github.com/bookorbit/bookorbit/blob/55b93f66276596337b985efc26140bdd4ac302a8/server/src/db/schema/custom-metadata.ts`
- 迁移表结构：`https://github.com/bookorbit/bookorbit/blob/55b93f66276596337b985efc26140bdd4ac302a8/server/src/db/schema/migration.ts`
- 迁移匹配：`https://github.com/bookorbit/bookorbit/blob/55b93f66276596337b985efc26140bdd4ac302a8/server/src/modules/migration/planner/matching.service.ts`
- 审计实现（可看到 best-effort 丢弃）：`https://github.com/bookorbit/bookorbit/blob/55b93f66276596337b985efc26140bdd4ac302a8/server/src/modules/audit/audit.service.ts`

---

## 附录 C：NCM 2.0 侧对照文件（只读引用，未修改）

| 主题 | 文件 | 本报告用途 |
|---|---|---|
| 九态任务机 | `_tmp-ncm2-stage2d/ncm2/src/ncm2/tasks/status.py` | 证明 NCM 已有统一状态机，Jobs 只能借视图/动作语义 |
| 可靠审计 | `_tmp-ncm2-stage2d/ncm2/src/ncm2/security/audit_service.py` | 与 BookOrbit best-effort 审计对照 |
| 单次许可 | `_tmp-ncm2-stage2d/ncm2/src/ncm2/security/permit.py` | 与 BookOrbit 无许可执行对照 |
| 执行入口 | `_tmp-ncm2-stage2d/ncm2/src/ncm2/security/entry_point.py` | 所有借鉴写操作的必经边界 |
| 待整理 | `_tmp-ncm2-stage2d/ncm2/src/ncm2/library/pending_service.py` | 停放原因码/预检顺序的落点 |
| 判重 | `_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/dedupe.py` | 强键档缺口 |
| 版本 | `_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/versioning.py` | 版本身份已有，缺退役引用规则 |
| 数据表 | `_tmp-ncm2-stage2d/ncm2/src/ncm2/library/orm.py` | `books` / `book_files` / `book_versions` / `candidates` / `book_distinct_pairs` |
| 归档导入 | `_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/archive/` | ZIP 有、RAR 占位 |

> 以上 NCM 侧文件位于本次工作区仓库 `AO3Mirror-repo` 的 `_tmp-ncm2-stage2d` 目录，为隔离库原型；本报告未对其做任何写入。

---

**报告结束。等待独立审核。**
