# D8-1 第一批 · 待整理业务能力 NCM1 → NCM2 功能映射

> 基线：NCM2 `95d041cf26207ec3dfffa2d8cafd89c83a4ffc70`；NCM1 参考基线 `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（目录 `_tmp-ncm1-source-audit/`）。
> 性质：功能整合第一批，把 NCM1 已有的「待整理（ConfirmPage）」业务能力迁入 NCM2，由真实隔离库业务服务驱动，独立一级页签。
> 口径：本批只做核心闭环；四项高级动作列入「待后续整合」，**不是「不支持 / 不迁入」**；未改 F1–F4、D4–D7 既有安全机制，不放宽授权、审计、fail-closed；不连接真实云盘、不碰正式库 / 正式资料目录；Windows 未运行，不以 Linux 结果替代。
> 状态：停在待 ChatGPT 独立复核；本批不宣布整体通过、不销账 UV-5、不进入第二批。

## 一、NCM1 源码定位（只读盘点，非推测）

| 职责 | NCM1 位置（`_tmp-ncm1-source-audit/source/novelcloud/`） |
|---|---|
| 待整理入口 | `ui/main_window.py:114`（导航项 `("待整理", ConfirmPage(ctx))`） |
| 待整理页面 | `ui/pages.py:5225` `ConfirmPage` |
| 版本对比面板 | `ui/pages.py` `VersionComparePanel`（约 4700 行） |
| 待确认列表 | `modules/library.py:1303` `pending_books(fresh)` |
| 单条确认 | `modules/library.py:1386` `confirm_book(book_id, title, author, completion, note)` |
| 待确认判定 | `modules/library.py:1417` `is_needs_confirm`；`modules/library.py:1522` `confirm_distinct` |
| 版本候选 / 丢弃候选 | `modules/version_update.py:59` `active_book_ids()`；`:158` `discard_candidate()` |
| 原因分类 | `modules/reasons.py`（九类：作者 / 版本 / 书名 / 完结 / 命名 / 附加 / 残缺 / 重复 / 其他） |
| 同名跨书判定 | `modules/library.py:188` `name_conflict_of(files)`（作者种类 + 字数比值 ≥2 倍撞名） |
| 连载偏好旧版 | `modules/library.py:224` `serial_prefer_old(row)`（更号 / 字数 / 章节兜底） |
| 一键批量定版 | `modules/version_update.py:112` `enqueue_keep_bulk(picks)`；单本 `:97` `enqueue_keep` |
| 拆书 / 分段识别 | `modules/identify.py`（书名 / 番外分段正则） |

## 二、已迁入能力（NCM2 落点与实现）

| # | NCM1 能力 | NCM2 落点 | 状态 | 说明 / 差异 |
|---|---|---|---|---|
| 1 | 待确认条目列表（只读，排除已确认） | `library/pending_service.py` `PendingService.list_pending()`；`library/models.py` `PendingItem` | 已迁入 | 直接按 `BookRow.needs_confirm.is_(True)` 查隔离库；不返回已确认条目。NCM1 带缓存（`_pending_cache`），NCM2 本批每次重读隔离库（列表量小、隔离形态），缓存优化列入后续。 |
| 2 | 待确认原因筛选 | `PendingService.list_pending(reason, completion)`；`ui/pages/pending_page.py` 原因下拉 | 已迁入（归并） | NCM1 九类原因；NCM2 由既有标记位 / 候选记录推导为五类：重复/版本候选、作者待补、完结状态待核、书名待定、其他。NCM2 无 `confirm_reason` 文本列，不新增该列。 |
| 3 | 完结状态筛选 | `PendingService.list_pending(completion=...)`；完结下拉 | 已迁入 | 取值复用既有 `COMPLETION_FINISHED / UNFINISHED / UNKNOWN`。 |
| 4 | 刷新与状态更新 | `PendingPage.refresh()`；切页 / 确认 / 决议后自动 `refresh()` 重读 | 已迁入 | 刷新读真实隔离库；读取失败展示错误状态，不伪造空成功。 |
| 5 | 单条确认 | `PendingService.confirm_books([id])` | 已迁入 | 置 `confirmed=True`；`needs_confirm` 按剩余未处理原因重算（见 #8）。 |
| 6 | 批量确认 | `PendingService.confirm_books(ids)`；页面勾选 + 「确认选中」 | 已迁入 | 去重；空选择拒绝；逐条返回结果，缺书报告 not found，不中断整批。 |
| 7 | 重复文件 / 版本更新候选区分 | `PendingService.list_candidates(status)`；`CandidateSummary`；候选状态 `pending / confirmed_same / confirmed_different` | 已迁入 | 候选记录独立于版本留痕；页面按候选挂载「同书 / 不同书」决议按钮，未决议保持 pending。 |
| 8 | 残留原因保留：未处理原因不得被静默清空 | `PendingService.confirm_books()` 内 `needs_confirm` 重算 | 已迁入 | 对齐 NCM1 `confirm_book` 的 `stays` 语义：仍有 pending 候选、作者待补、完结未知、书名待定任一，保留待确认；否则放行。 |
| 9 | 版本比较视图：每候选版本独立显示，含大小 / 字数 / 章节数 / 末章 | `list_versions_for()`；`PendingVersionEntry` / `PendingFileEntry`；页面版本区 | 已迁入（补字段落库） | NCM2 在 `book_files` / `book_versions` 落 `chars / chapter_count / last_chapter` 三列；入库流水线解析后统计落库；版本区逐条展示大小、字数、章节、末章、指纹前缀、原文件名。字数口径＝去空白字符数；章节数＝解析信号 `chapter_count`；末章＝信号证据末条标题。 |
| 10 | 候选人工决议（同书 / 不同书），保留用户决定 | `PendingService.resolve_candidate()` | 已迁入 | 仅 pending 可决议；已决议记录拒绝覆盖，保留既有决定；决议落状态 / 操作者 / 时间 / 备注；不自动合并两本、不切换版本、不删正文。 |
| 11 | 冲突 / 风险提示（不自动覆盖） | 页面状态文案 + 服务层拒绝覆盖既有决定 | 部分迁入 | 候选未决议保持 pending；服务不自动合并 / 覆盖 / 选版。NCM1 的量化撞名冲突提示（`name_conflict_of`）列入「待后续整合」。 |
| 12 | 副作用动作经授权 + 审计门禁，审计不可用阻断 | `PendingService._open_intent()` / `_close_intent()` | 已迁入 | 确认、决议前：audit=None、意图未持久化、STARTED 未持久化，均在任何写库副作用前阻断；闭环返回 `pending_repair` 不谎报成功，留待受控核对与幂等补写。复用既有 `AuditService`，不另建绕过门禁的路径。 |
| 13 | 空状态 / 错误提示 / 加载可用 | `PendingPage` 空态「暂无待整理资料」、读取失败文案、阻断文案 | 已迁入 | 页面可实际加载、筛选、刷新；异常在界面内兜底，不抛到主窗口外。 |

## 三、待后续整合（本批只做源码定位 / 行为核对 / 数据依赖 / 风险分析 / 接入位置，不实现）

> 以下四项为用户已拍板口径：本批不实现、不用简化版替代原有能力、不在迁移中自动改变用户已作出的版本选择；后续批次接入。

### 3.1 字数 / 章节 / 序列一键定版（批量选留版本）

- **NCM1 原有行为**：ConfirmPage 提供「按字数最多 / 文件最大 / 章节最多」一键批量定版；`version_update.enqueue_keep_bulk(picks)` 批量入队，`enqueue_keep` 单本留版，丢弃旧版入队处理。
- **源码定位**：`modules/version_update.py:97 / :112`；页面策略键 `size / chars / chapters / seq`（`ui/pages.py` 排序映射约 398 行）。
- **数据依赖**：候选 / 版本留痕、文件指纹、云端定位；留版丢弃动作属本地破坏性操作，需授权与审计。
- **安全风险**：一键定版可能误把撞名的别的书移入回收；必须先有 3.3 的同名跨书判定作为前置保护。
- **后续接入位置**：`PendingService` 增加批量选留方法，复用既有任务 / 授权 / 审计链路；页面在版本对比区加策略按钮。
- **本批边界**：三列统计量已落库供比较展示，但不据此自动定版。

### 3.2 整组拆成独立书

- **NCM1 原有行为**：把被误合并到同一条记录的一组文件 / 版本拆成各自独立的书。
- **源码定位**：识别分段 `modules/identify.py`；NCM1 页面 / 服务侧拆分动作未在本批盘点范围内形成独立服务函数。
- **数据依赖**：书 / 内容 / 文件分组关系、候选与版本留痕重建。
- **安全风险**：分组重建涉及元数据与正文归属变更，属破坏性写操作，需授权、审计与回滚保护。
- **后续接入位置**：NCM2 待整理服务新增拆书编排，复用 PathGuard / HashService / 审计门禁。

### 3.3 同名不同书跨书判定

- **NCM1 原有行为**：`name_conflict_of(files)` 按「作者种类 + 字数比值 ≥2 倍」判定是否撞名多本书，避免一键定版误伤。
- **源码定位**：`modules/library.py:188`。
- **数据依赖**：作者识别键、字数 / 章节统计（本批三列已落库）。
- **安全风险**：判定结果影响是否允许自动定版；误判会导致跨书合并或误删。
- **后续接入位置**：作为 3.1 一键定版的前置校验，在待整理服务输出冲突风险标记。

### 3.4 本地优先记忆（连载偏好旧版等人工选择记忆）

- **NCM1 原有行为**：`serial_prefer_old(row)` 连载新旧版默认建议（更号优先，无更号时字数 / 章节兜底留旧版）；人工对版本 / 重复项的既有选择被记录并沿用。
- **源码定位**：`modules/library.py:224`。
- **数据依赖**：版本关系、更号 / 字数 / 章节、既往决议记录。
- **安全风险**：偏好规则只能作为建议，最终选择仍由用户决定，不得自动落定。
- **后续接入位置**：候选 / 版本建议层，输出「建议留版」标记，不替代人工决议。

### 3.5 待整理页内联编辑元数据（改名 / 改作者 / 改完结）

- **NCM1 原有行为**：`confirm_book(book_id, title, author, completion, note)` 可在确认表单内同步校正书名 / 作者 / 完结并标注「人工确认」来源。
- **NCM2 现状**：本批 `confirm_books` 只置确认标记与重算待确认状态，不在待整理页内联编辑；元数据编辑走既有详情页 / 编辑对话框（`writer` 路径）。
- **后续接入位置**：待整理流程串接既有编辑入口，或在候选决议表单补充字段；编辑动作同样走授权 + 审计。

### 3.6 破坏性更多操作（删除 / 退回资料 / 移入回收站）

- **NCM1 原有行为**：ConfirmPage 有 `_delete_rows`、`_return_to_library` 等更多操作。
- **NCM2 现状**：本批未在待整理页提供删除 / 退回入口；此类属 `LOCAL_DESTRUCTIVE`，需既有一次性授权 + 审计 fail-closed 保护。
- **后续接入位置**：待整理服务补充破坏性动作编排，接入既有授权闸门与任务中心。

## 四、不兼容项与架构边界（如实记录）

1. **原因列模型不同**：NCM1 用 `confirm_reason` 自由文本列 + 九类拆分；NCM2 无该列，原因由 `author_pending / title_flagged / completion / pending 候选` 既有标记位推导，五类归并。迁移不补文本原因列。
2. **历史既有库新列迁移（已在复核整改补齐）**：`book_files / book_versions` 的 `chars / chapter_count / last_chapter` 六列；全新隔离库由 `create_all()` 建出，既有老库由 `database.py` 的幂等缺列 ALTER 迁移补齐（缺列才加、失败不推进版本号、可重试）。伪旧库口径下的迁移保留 / 幂等 / 失败重试 / 迁移后读路径已隔离验证；真实历史 Schema 13 DDL 逐列一致性仍属未验证边界。
3. **NCM1 缓存 / 拼音排序未迁入**：NCM1 待确认列表带缓存与拼音键排序；NCM2 本批按 `updated_at desc` 重读，缓存与排序优化列入后续。
4. **架构边界**：本应用为纯桌面 Python 库管理工具，无安装包 / 分发包；程序文件版本由 Git 管理，应用内不存在「切换程序文件」的发布单元（沿用 F5 核定口径）。本批不涉及程序版本回滚。
5. **云端策略**：本批不启用任何真实云端操作；缤纷 S3 暂停使用，不新上传 / 分流 / 迁移 / 自动备份 / 对账修复 / 删除已有对象；旧任务账户 ID 不绕过该策略。
