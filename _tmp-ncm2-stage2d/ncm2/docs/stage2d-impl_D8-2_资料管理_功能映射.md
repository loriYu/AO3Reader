# D8-2 · 资料管理核心能力 NCM1 → NCM2 功能映射

> 基线：NCM2 `6617ce4e8df1a5de5f0a9fabdeed44bfd7bef0b2`；NCM1 参考基线 `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（目录 `_tmp-ncm1-source-audit/`）。
> 性质：功能整合 D8-2，把 NCM1 成熟的资料列表（LibraryPage）能力迁入 NCM2，由真实隔离数据库驱动，文字列表 / 表格为主。本批只做资料浏览、筛选、排序、分页、列管理、搜索穿透；不迁入重复处理、版本高级动作、导入、广告清洗等后续批次能力。
> 口径：先核对两侧实际源码，不凭功能名称或总结推断；未改 D4–D7 既有安全机制，不放宽授权、审计、fail-closed；不连接真实云盘、不碰正式库 / 正式资料目录；Windows 未运行，不以 Linux 结果替代。
> 状态：停在待 ChatGPT 独立复核；本批不宣布 D8 整体通过、不销账 UV-5、不进入 D8-3。

## 一、NCM1 源码定位（只读盘点，非推测）

| 职责 | NCM1 位置（`_tmp-ncm1-source-audit/source/novelcloud/`） |
|---|---|
| 资料列表页 | `ui/pages.py:390` `LibraryPage` |
| 表头筛选规格 | `ui/pages.py:405` `FILTER_SPECS`（13 列 → 查询 key / 控件类型 / 菜单标题 / 可选值） |
| 可排序列 | `ui/pages.py:397` `SORTABLE_COLUMNS`（0 名称 / 1 来源 / 2 状态 / 6 版本 / 4 字符 / 7 条目 / 5 大小 / 9 日期 / 11 星级） |
| 分页查询 | `modules/library.py:1219` `list_books_page()`：先 `COUNT(*)` 总数 → `SELECT book_id ORDER BY … LIMIT/OFFSET` → 按 ID 组装行 |
| SQL 层筛选 | `modules/library.py:951` `_page_where()`（筛选下推 SQL，不在 Python 过滤当前页） |
| SQL 层排序 | `modules/library.py:1168` `_page_order()`（排序下推 SQL，末位 `book_id` 兜底稳定排序） |
| 行聚合 | `modules/library.py:65` 起 LEFT JOIN `file_locations`；字数 / 章节 / 大小由文件行聚合，更号取 `update_seq` |
| 列布局持久化 | 列显隐 / 顺序存 `ctx.config`（JSON store）；列宽按比例自适应，不持久化列宽 |

### 1.1 NCM1 13 列顺序（与本批 NCM2 列顺序逐项对齐）

| 列序 | NCM1 表头 | NCM1 查询 key | NCM1 控件类型 |
|---:|---|---|---|
| 0 | 名称 | title | text |
| 1 | 来源 | author | text |
| 2 | 完成状态 | completion | choice |
| 3 | 分类 | tag | text |
| 4 | 字符数 | chars | number |
| 5 | 文件大小 | size | number |
| 6 | 版本 | seq | number |
| 7 | 条目数 | chapters | number |
| 8 | 同步状态 | status | status |
| 9 | 导入日期 | created_at | date |
| 10 | 格式 | format | text |
| 11 | 星级 | rating | choice |
| 12 | 是否已清理 | cleaned | choice |

## 二、NCM2 现状盘点（改造前）

| 层 | 现状 | 位置 |
|---|---|---|
| ORM | `BookRow`：title / author / completion / tags(JSON) / rating / body_cleaned / created_at / source_platform 等；`BookFileRow`：source_path / original_name / size / chars / chapter_count / sha256；`BookVersionRow`：source_path / original_name / size / chars / chapter_count / last_chapter / status / relation；`RemoteIdentityLinkRow`：book_id / link_state / backend / object_key / fingerprint | `src/ncm2/library/orm.py` |
| 查询服务 | 既有 `LibraryReader`：`search()` / `get_detail()` / `statistics()` / `platforms()`；只返回单页行，无独立 `count()`、无 SQL 层区间筛选、无分页总量 | `src/ncm2/library/reader.py` |
| 界面 | 既有 `LibraryPage` 为旧 `QListWidget` 列表；筛选 / 排序 / 分页 / 列管理能力未完整落地 | `src/ncm2/ui/pages/library_page.py` |
| 导航 / 装配 | `MainWindow` 资料页为一级页签；`app.py` 装配 reader / presentation | `src/ncm2/ui/main_window.py`、`app.py` |
| 安全入口 | 准入闸门 `Action.METADATA_WRITE` / `Category.LOCAL` / `Scope`；隐私脱敏 `PresentationController`；审计与授权在既有 writer / service 层 | `src/ncm2/security/`、`ui/presentation.py` |
| 数据模型缺口 | NCM2 **无** `file_locations` 表、**无** `update_seq` 更号列、`BookFileRow` **无** 独立 `format` 列 | — |

## 三、13 字段 NCM1 → NCM2 映射与落库口径

| # | 字段 | NCM2 落点（ORM / 派生） | 落库 / 派生口径 | 与 NCM1 差异 |
|---:|---|---|---|---|
| 1 | 名称 title | `BookRow.title` | 直取；空值展示「（未命名）」 | 一致 |
| 2 | 来源 author | `BookRow.author` | 直取；空值展示「作者待补」 | 一致 |
| 3 | 完成状态 completion | `BookRow.completion` | 直取；取值 `已完结 / 未完结 / 未知`；缺省兜底「未知」 | 一致（NCM1 显示文案「已完成 / 进行中」，NCM2 沿用既有完成态词表，映射表注明文案差异） |
| 4 | 分类 tag | `BookRow.tags`（JSON）→ `parse_tags` 拼接标签文本 | 既有标签结构解析后以「、」连接；空值展示「—」 | 一致（NCM1 按标签文本筛选；NCM2 对 `tags` JSON 串做包含匹配） |
| 5 | 字符数 chars | `BookVersionRow.chars` 批量聚合（current 优先，无 current 取首条），回退 `BookFileRow.chars` | 版本留痕字数最大值口径；无聚合来源记 0 | NCM1 字数由 books 表触发器维护冗余列；NCM2 无该冗余列，由版本 / 文件留痕批量聚合，不读正文 |
| 6 | 文件大小 size | `BookVersionRow.size` 聚合，回退 `BookFileRow.size` | 同上；展示按 B / KB / MB 格式化，0 展示「—」 | 聚合来源同上 |
| 7 | 版本 seq | 版本留痕条目数 `len(versions)` | **语义与 NCM1 不同**：NCM1 `seq` 为 `update_seq` 更号；NCM2 无更号来源，本批 seq 呈现为「该书版本条目数」。不伪造更号 | **不兼容项**，见第六节 |
| 8 | 条目数 chapters | `BookVersionRow.chapter_count` 聚合，回退 `BookFileRow.chapter_count` | 入库时只读统计章节数；无聚合来源记 0 | 聚合来源同 chars |
| 9 | 同步状态 sync_status | `RemoteIdentityLinkRow` 聚合：有 `matched` →「已关联」；无关联记录 →「未知」；其余 `link_state` 透传 | 仅如实映射既有远端关联留痕；无记录不臆造在线状态 | NCM1 聚合 `file_locations`（云 / 备份位置）；NCM2 无该表，仅映射既有身份关联留痕 |
| 10 | 导入日期 created_at | `BookRow.created_at` | 直取；格式化 `%Y-%m-%d %H:%M`；空值展示「—」 | 一致 |
| 11 | 格式 file_format | 由 `BookVersionRow / BookFileRow` 的 `source_path / original_name` 扩展名小写派生 | 真实路径后缀；无扩展名记空串，展示「—」，不伪造格式 | NCM1 格式取当前文件扩展名；NCM2 由路径扩展名派生（无独立 format 列） |
| 12 | 星级 rating | `BookRow.rating` | 取值 0 未评 / 1 待删候选 / 2 普通 / 3 重点；展示既有 `RATING_LABELS` | 一致 |
| 13 | 是否已清理 cleaned | `BookRow.body_cleaned` | 布尔；展示「是 / 否」 | 一致 |

### 3.1 数据模型结论

- **本批不新增数据库列、不做 schema 迁移**：13 字段全部由既有 ORM 列 + 路径扩展名 + 版本 / 文件 / 关联留痕聚合派生；`schema_version` 保持 14，不改动 D8-1 已通过的 Schema 13 → 14 迁移逻辑。
- 聚合只取标量统计（计数 / 最大值 / 路径扩展名 / 关联状态），**不读取正文内容**；未为填满表格伪造看似真实的业务默认值。

## 四、已迁入能力（NCM2 落点与实现）

| # | NCM1 能力 | NCM2 落点 | 状态 | 说明 / 差异 |
|---|---|---|---|---|
| 1 | 真实数据库驱动的列表（非静态演示） | `LibraryReader.list_page()`；`LibraryPage` 表格 | 已迁入 | 页面行全部来自注入的隔离 `Database`；无静态演示数据。 |
| 2 | 13 字段展示 | `models.LIBRARY_COLUMNS`；`LibraryPage._row_values()` | 已迁入 | 列顺序与 NCM1 对齐；空值 / 未知 / 缺失元数据按兜底文案呈现。 |
| 3 | 分页（不一次性加载全部正文） | `list_page()`：`COUNT(*)` + `LIMIT/OFFSET`；`DEFAULT_PAGE_SIZE=20`、`MAX_PAGE_SIZE=200`；上一页 / 下一页 / 页码标签 | 已迁入 | 先查筛选总数，再取当页 ID；越界 offset 返回空页；不把全部正文载入内存。 |
| 4 | 刷新 / 加载中 / 空态 / 错误状态 | `LibraryPage.refresh()`；`stat_label` / 表格空行；读取失败兜底文案 | 已迁入 | 读取异常在界面层兜底显示「读取资料失败：…」，不抛到主窗口外；空库显示「共 0 条」。 |
| 5 | 多字段筛选（下推 SQL） | `BookQuery` 各筛选字段；`_apply_filters()` 下推 SQL | 已迁入 | 关键字（名称 / 作者 / 系列 / 简介 / 标签）、完成状态、星级、来源平台、分类、格式、同步状态、已清理、字符 / 大小 / 条目 / 版本区间；多条件 AND 组合。 |
| 6 | 多条件组合筛选 | `BookQuery` 多字段同时生效；`test_combination_filter` | 已迁入 | 筛选在 SQL 层完成，不是只过滤当前已加载页；清除控件条件后恢复完整列表。 |
| 7 | 升序 / 降序排序（下推 SQL） | `_order_expressions()`；排序键 + 升降下拉 | 已迁入 | 支持名称 / 来源 / 完成状态 / 字符数 / 大小 / 版本 / 条目数 / 导入日期 / 星级；末位 `book_id` 兜底稳定排序；聚合列走版本留痕标量子查询。 |
| 8 | 跨分页筛选与排序 | `list_page()` 在 SQL 层组合 where + order + limit/offset | 已迁入 | 筛选 / 排序作用于全部匹配结果，跨页生效。 |
| 9 | 列显示 / 隐藏 | 表头右键菜单勾选；`UiStateStore` 持久化 `hidden` | 已迁入 | 隐藏只改可见性，不删除字段数据；取消勾选恢复。 |
| 10 | 列顺序调整 | 表头拖拽移动；持久化 `order` | 已迁入 | 恢复时按保存顺序逐节归位；重启后生效。 |
| 11 | 列宽调整 | 表头拖拽；持久化 `widths` | 已迁入（本批新增） | NCM1 旧版不持久化列宽（按比例自适应）；NCM2 本批新增列宽持久化，写入隔离数据目录 `ui_state.json`。 |
| 12 | 列设置持久化与重启恢复 | `core/ui_state.py` `UiStateStore`；重建页面对象后从 JSON 恢复 | 已迁入 | JSON 读容错：缺失 / 损坏 / 类型不符回退空配置；写走临时文件 + `os.replace` 原子替换。只存界面偏好，不存正文 / 元数据 / 安全决策。 |
| 13 | 搜索结果进入资料列表 | 关键字框 → `BookQuery.keyword`；结果进同一表格分页 | 已迁入 | 搜索命中在资料管理页展示全部分页结果，不是只弹数字或静态结果。 |
| 14 | 其他页面 / 入口穿透到资料页并带筛选条件 | `MainWindow.open_library_with_filters(filters)`；`LibraryPage.apply_filters()` | 部分迁入 | 窗口层穿透接口就绪并由测试覆盖：切到资料页 + 自动套用完成状态 / 星级等条件。**现有 NCM2 导航无独立统计首页 / 仪表盘卡片**，统计数字点击穿透的挂载控件尚不存在，见第六节边界。 |
| 15 | 组合条件穿透、切换后保留查询条件 | `apply_filters()` 一次性写入多个控件后刷新；控件值即当前查询条件 | 已迁入 | 页面切换 / 刷新后条件随控件保留；穿透入口可传多条件组合。 |
| 16 | 空值 / 未知 / 异常格式 / 缺失元数据 | `_to_summary()` / `_row_values()` 安全默认值 | 已迁入 | 缺失作者 / 标题 / 日期 / 格式 / 关联均有兜底文案；不把缺省当成真实业务值。 |
| 17 | 既有准入 / 隐私门禁保留 | `_apply_entry_states()`；`PresentationController` 脱敏回显 / 文案脱敏 | 已迁入 | 编辑 / 批量整理按钮按准入态呈现；隐私模式下搜索框密码回显、平台 / 标题 / 作者脱敏，筛选条件仍取真实值。 |

## 五、复用的既有链路（不另建绕过门禁的快捷路径）

- **数据库**：复用既有隔离 `Database` / ORM / 会话上下文；本批无写库动作进入资料页只读浏览。
- **任务中心**：资料页不新增任务入队；既有任务中心页与信号保留。
- **审计 / 授权**：本批资料页为只读浏览，不新增批量修改 / 删除 / 覆盖入口；既有「编辑选中 / 批量整理」按钮沿用 D6-D 准入门禁呈现，写回动作仍走既有 writer 编排与审计闭环，不绕过。
- **安全入口**：未修改 `security/`、`presentation.py` 既有判定；未解除 Windows 审计 fail-closed。

## 六、不兼容 / 部分实现 / 边界（如实记录，不伪成功）

### 6.1 不兼容项

1. **seq（版本）语义差异**：NCM1 `seq` 为文件 `update_seq` 更号；NCM2 无更号列与更号来源，本批 seq 取版本留痕条目数，**不是**更号。两版同名列含义不同，迁移后不得按 NCM1 更号口径解读。
2. **同步状态来源差异**：NCM1 聚合 `file_locations` 得到云 / 备份位置；NCM2 无该表，仅映射既有 `RemoteIdentityLinkRow` 身份关联留痕（已关联 / 未知 / 其余 link_state 透传），不代表文件在云端 / 备份盘的实际到位状态。
3. **格式来源差异**：NCM2 无独立 format 列，由路径扩展名派生；路径无扩展名时记空，不臆造 txt/epub 等格式。
4. **完成状态文案**：NCM1 展示「已完成 / 进行中」，NCM2 沿用既有 `已完结 / 未完结 / 未知` 词表，枚举值对应、文案不同。

### 6.2 部分实现 / 未实现

1. **统计数字点击穿透**：穿透接口 `open_library_with_filters` 已实现并测试；但 NCM2 当前无统计首页 / 仪表盘卡片作为挂载点，统计数字本身的展示与点击穿透待后续有统计页面时接线。
2. **大数据量性能压测**：分页为 SQL `LIMIT/OFFSET`，未在隔离环境做十万 / 百万级压测；性能口径满足「不读全正文」，大规模分页性能列入后续验证。
3. **区间筛选的界面控件**：字符 / 大小 / 条目 / 版本区间筛选在服务层 `BookQuery` 已支持并有测试；工具栏本批未铺区间上下限输入控件（沿用 NCM1 列头筛选的控件形态为后续项）。
4. **列宽持久化为本批新增**：与 NCM1 旧版口径不同（NCM1 不持久化列宽）；属增强，不构成对 NCM1 行为的削弱。

### 6.3 本批明确不迁入（后续批次）

- 重复文件识别 / 查重扫描、版本更新候选的自动判定与处置。
- 四项高级版本动作：字数 / 章节 / 序列一键定版、整组拆成独立书、同名不同书跨书判定、本地优先记忆。
- 导入、广告清洗、批量修改 / 删除 / 覆盖等写操作入口。
- 云端真实上传 / 下载 / 删除 / 覆盖 / 迁移；缤纷 S3 继续暂停（不上传、不分流、不迁移、不对账修复、不删已有对象）；当前阶段新上传只走小蓝云盘，本批亦不触发真实云端操作。

## 七、测试覆盖与证据边界

- 服务层定向：13 列 schema 固定、字段从版本聚合、缺聚合兜底未知、选择 / 文本筛选、区间筛选、组合筛选、升降序排序、跨页分页与计数、空关键字与未知元数据。
- UI 层定向：13 列表头、真实行渲染、关键字筛选、完成状态筛选、列隐藏 / 列宽 / 列顺序持久化与重启恢复、`apply_filters` 穿透、空库状态、主窗口穿透。
- 既有回归：D8-1 待整理服务 / UI、Schema 迁移、既有 reader、UI 装配、隐私脱敏遍历全部保留并通过；断言未删减、未放宽。
- 证据边界：测试均在 Linux offscreen 隔离 SQLite / 临时目录 / 虚构数据上运行；**Windows 未运行**，既有 Windows 未运行记录继续保留，不以 Linux 结果替代。
