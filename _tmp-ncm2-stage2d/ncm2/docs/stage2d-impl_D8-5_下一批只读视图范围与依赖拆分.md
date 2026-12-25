# NCM 2.0 D8-5 下一批只读视图范围与依赖拆分（仅规划，不含实现）

> 性质：本轮只做源码核对、依赖拆分与范围规划，**不写业务代码、不启动实现、不修改既有提交**。
> 基线：D8-4 R1 最终 HEAD `006ac9c619dfb31d35abb743a7c74a76d2751c52`；NCM1 参考源码固定 SHA `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（`_tmp-ncm1-source-audit/`）。
> 核对口径：以 NCM2 当前实际源码 `src/ncm2/`、`tests/` 与已验收交付记录为准，区分六档（S1 已迁入·有证据 / S2 已实现·未充分验证 / S3 仅 UI·占位 / S4 尚未迁入 / S5 暂缓 / S6 明确不支持）；未在隔离环境实测的能力不标 S1，Mock/占位不标已迁入可用。
> 配套矩阵：`docs/NCM2.0_新旧功能映射表.md`；本规划只补两项候选的现状、缺口、依赖、范围、测试与顺序，不另建重复台账。
> 边界：不连正式库、正式资料目录或真实云盘；不做真实上传/下载/删除/覆盖/迁移/清理；缤纷 S3 继续暂停；不启动 C2 / C3 / D11，不修改业务源码和测试；不重开已通过的 D8-1 / D8-2 / D8-3 / C1。

## 1. 本轮候选与总体结论

### 1.1 两项候选

| 编号 | 候选 | 目标形态 | 数据来源性质 |
|---|---|---|---|
| R1 | 归档浏览与版本历史只读视图 | 独立只读页面：归档条目分页列表、单书版本历史、归档条目只读核验状态 | 隔离库既有留痕表（`book_versions` / `book_archive_entries`）+ 按需异步只读文件观察 |
| R2 | 规则词库内置规则只读浏览 | 独立只读页面：展示 NCM2 当前真实存在的内置清洗规则元数据（版本 / 规则名清单 / 清单摘要 / 动作简述） | 代码内建常量，无 DB 读取、无文件读取副作用 |

### 1.2 总体判断（先给结论）

- 两项服务层、页面层、导航挂载点相互独立，**可拆成两个独立批次，具备并行实施条件**；唯一公共面是 `main_window` 导航项与 `QStackedWidget` 注册，并行时需在该文件做合并顺序约定（见 §4）。
- 两项均为**本地只读、无受保护副作用**，不依赖挂账①生产闸门接入，不触发云端写/删/替换；闸门继续阻断云端写、删除及其他受保护副作用，本轮不通、不销账。
- 两项都必须展示真实数据，不得用 Mock/占位清单冒充正式结果；R2 只展示 NCM2 真实存在的内置规则，不得补造 NCM1 的正则规则库、词典或用户规则。
- 推荐顺序：**R1 先、R2 后**（理由见 §7）；若人力允许，二者可并行，但 R1 受既有服务层复用与既有测试面约束更大，建议优先排期。

## 2. R1 归档浏览与版本历史只读视图：源码现状与迁移缺口

### 2.1 NCM1 基线（仅作对照，不引源码/组件）

- NCM1 `ui/pages.py:6704 ArchivePage`：本地 ZIP 归档库表（压缩包 / 大小 / 修改时间 / 条目），含"校验归档完整性（只检测不修复）""清理临时文件""刷新归档条目（回写预览）"等动作。
- NCM1 `ui/pages.py:7359 RulesPage` 与 R1 无关，归入 R2 对照。
- NCM1 归档页的"清理临时文件""回刷归档条目"属写/回刷动作，NCM2 本批只读范围**不复制**这些动作。

### 2.2 NCM2 已有实现（S2，服务层与留痕已备，页面缺口）

| 能力 | NCM2 位置 | 只读口径 | 状态 |
|---|---|---|---|
| 版本历史只读查询 | `src/ncm2/library/reader.py:475 HistoryReader`；`list_versions(book_id)` 491、`get_current_version(book_id)` 505、`list_archive_entries(book_id)` 521 | 只查 `book_versions` / `book_archive_entries`，不提供恢复/替换/删除/覆盖/重新归档；查询异常向上传播，展示层兜底"读取失败"，不伪造空成功 | S2 |
| 归档条目查询 | `src/ncm2/library/archive_service.py:378 ArchiveService.list_entries(book_id=None)` | `book_id` 为空时返回全量记录（**当前一次返回全部，无分页，待补 DB 分页接口**）；按 `created_at`、`entry_id` 升序；纯查询 | S2 |
| 归档条目只读核验 | `src/ncm2/library/archive_probe.py:55 ArchiveProbe`；`probe_entries(book_id)` 66 | 只读回读记录 + 检查当前文件存在性/大小/哈希/关联；**不写库、不动文件**；返回 `ArchiveProbeResult`（`recorded_status` / `observed` / `conflict` / `detail`）。**现接口仅按 `book_id` 核验该书全部条目，不支持传入 `entry_id` 做单条核验** | S2 |
| 视图模型 | `src/ncm2/library/models.py:292 ArchiveEntryView`、`331 VersionView` | 字段缺省以空串 / `None` 表示，展示层标"未知"，不猜测补造 | S2 |
| ORM 留痕表 | `src/ncm2/library/orm.py:162 book_archive_entries`、`483 book_versions` | 既有隔离库表 | S2 |
| 详情页内嵌只读展示 | `src/ncm2/ui/pages/detail_page.py:210-339`（版本历史 / 归档副本列表）；主窗 `main_window.py:208 _open_detail` 经 `HistoryReader` / `ArchiveProbe` 拉取传入 | 单书详情内的版本/归档只读展示已接线 | S2 |
| 组装注入 | `src/ncm2/ui/app.py:78 history_reader`、`80 archive_probe`、`85 archive_service`；`MainWindow` 构造参数已含 `history_reader` / `archive_probe` | 服务实例已在应用层组装 | S2 |

### 2.3 迁移缺口（S4：独立归档浏览页）

- **无独立归档浏览页**：现有版本/归档只读展示只挂在单书详情页内；缺少跨书全量归档条目列表、跨书版本历史汇总、条目核验状态总览的一级页面。
- **导航与栈注册缺失**：`main_window.py:43 _NAV_ITEMS` 仅资料/导入/待整理/任务中心/操作记录；`QStackedWidget` 未注册归档浏览页。
- **全量只读核验入口未接 UI**：`ArchiveProbe.probe_entries` 为单书方法，按 `book_id` 核验该书全部归档条目、不支持单条 `entry_id`；实际读取归档文件并计算 SHA-256；独立浏览页不得在打开或列表加载时自动批量触发，只能在用户主动选择单条/单书后按需、异步核验。单条核验需新增只读核验接口，列为未来 R1 实施内容，本轮不改源码。
- **分页查询缺失**：`ArchiveService.list_entries()` 一次返回全部记录，无数据库分页接口；跨书全量条目不能一次性加载到 UI，需补分页查询（列为未来 R1 实施内容）。

### 2.4 明确排除项（本批 R1 不做）

- 不调用 `ArchiveService.verify_book()`（`archive_service.py:390`，会重算哈希并**回写**条目状态）；不调用 `archive()`（201，归档写入）、`reconcile_pending()`（412，待处置回写）。
- 不在页面打开或列表加载时自动批量读取归档文件并计算哈希；核验只在用户主动选择单条/单书后按需、异步触发；单条核验只核验该条、不连带同书其他条目；不读取正文内容；分页不在 Python 侧全量切片。
- 不做归档后原始正文删除、备份盘跟随、云端归档、条目回刷写回、清理临时文件、包内索引重写。
- 不引入归档包解压/重打包、A-Z 分包编排、到期清理规则（属 07 / 路线 C 后置）。
- 不做 D11 跨书查重分组、四项高级版本动作（一键定版/拆书/跨书判定/偏好记忆）。
- 页面不提供任何写、删、覆盖、回刷、云端触发按钮；只读页不得绑定可触发副作用的 handler。

## 3. R2 规则词库内置规则只读浏览：源码现状与迁移缺口

### 3.1 NCM1 基线（仅作对照，不引源码/组件）

- NCM1 `modules/rules.py:133 RuleStore`：`DEFAULT_RULES`（正则规则 `id/name/target/pattern`）、`lexicon`（版本/状态/质量标记词典）、`ad_keywords`（广告关键词），持久化于 rules.json，含 `on_changed` 回调联动手机脚本。
- NCM1 `ui/pages.py:7359 RulesPage`：左词典分区、右正则表（名称/作用对象/启用/表达式）、正则测试实验室；`RuleDialog` 7571、`AdRulePreviewDialog` 7612。
- NCM1 的规则增删改、启停、优先级、导入导出、广告规则生成、ReDoS 实验室，均不在本批只读范围。

### 3.2 NCM2 已有实现（真实存在的内置规则元数据）

| 能力 | NCM2 位置 | 真实可展示内容 | 状态 |
|---|---|---|---|
| 规则集版本 | `src/ncm2/library/clean_service.py:58 RULE_SET_VERSION = "clean-v1"` | 规则集版本号字符串 | S2（常量） |
| 内置规则名清单 | `clean_service.py:61 RULE_SET_RULES`：`body_line_normalize`、`trailing_whitespace`、`blank_line_compress`、`summary_collapse` | 4 条规则名；**元组原始顺序即页面展示顺序，不得另行按字母或其他键重排**；清单用于摘要留痕，不含正则/关键词 | S2（常量） |
| 规则清单摘要 | `clean_service.py:80 rule_digest()`：对规则名清单做 SHA-256 | 摘要必须用原始常量顺序实际计算；**不得自行重排规则名再生成或展示摘要**；清单摘要与被清洗内容无关；入库侧 `clean_tasks.rule_digest` 留痕 | S2 |
| 清洗实际动作 | `src/ncm2/library/ingest/clean.py:21 clean_body`（换行归一、行尾空白裁剪、空行压缩）、`32 clean_summary`（简介截断）；调用点 `ingest/service.py:288-289`、`clean_service.py:222/297` | 动作可作只读简述展示；NCM2 当前无独立"规则描述/目标/表达式"配置字段 | S2 |

### 3.3 迁移缺口（S4：规则浏览页）

- **无规则浏览页面**：无规则词库一级页、无规则清单只读视图；`_NAV_ITEMS` 与栈注册均未含。
- **无可展示的正则规则/词典/广告词清单**：NCM2 未迁入 NCM1 的 `DEFAULT_RULES` 正则、`lexicon` 词典、`ad_keywords`；这些在 NCM2 当前代码中**不存在**，页面不得列出或伪造。
- **规则持久化未建**：无规则表 / rules.json / 用户规则存储；规则增删改、启停、生效回调、导入导出、ReDoS 实验室、广告规则生成候选，全部后置（依赖规则持久化口径拍板，属 C2 / 07 余项）。

### 3.4 明确排除项（本批 R2 不做）

- 不做规则增删改、启停、优先级调整、导入导出、规则入库；不接规则变更回调或手机脚本联动。
- 不做广告规则生成候选、正则 ReDoS 测试实验室、夹心片段判定规则编辑器。
- 不新建规则持久化表 / rules.json；不把 NCM1 用户规则、词典、广告词迁移进 NCM2 展示。
- 页面只读；不触发清洗任务、不回写任务记录、不触发云端重传或备份盘写入。

## 4. 依赖关系图与并行性判断

### 4.1 依赖关系图

```
[既有已验收：台账模型 / ORM 留痕表 / PresentationController 隐私脱敏 / 任务中心只读观察]
        │
        ├── R1 归档浏览与版本历史只读视图
        │      ├── HistoryReader（reader.py，纯查询，已备）
        │      ├── ArchiveService.list_entries（纯查询；全量返回，待补分页接口）
        │      ├── ArchiveProbe.probe_entries（只读观察，按需异步，不写库，已备；仅单书全条目，单条核验接口待未来 R1 新增）
        │      ├── 视图模型 VersionView / ArchiveEntryView（已备）
        │      └── 新增：独立归档浏览 Page + main_window 导航/栈注册
        │
        └── R2 规则词库内置规则只读浏览
               ├── RULE_SET_VERSION / RULE_SET_RULES / rule_digest（代码常量，已备）
               ├── clean_body / clean_summary 动作简述（ingest/clean.py，已备）
               └── 新增：独立规则浏览 Page + main_window 导航/栈注册

公共面：main_window._NAV_ITEMS 与 QStackedWidget 注册（R1/R2 各加一项）
隔离边界：两项均不依赖挂账①生产闸门；不依赖云端服务；不依赖 R1/R2 彼此。
```

### 4.2 并行性结论

| 维度 | R1 | R2 | 是否互相阻塞 |
|---|---|---|---|
| 服务层 | 复用既有 HistoryReader / ArchiveService / ArchiveProbe | 读取代码常量，无服务层改动 | 否 |
| 数据层 | 读 `book_versions` / `book_archive_entries` | 无 DB 读取 | 否 |
| 页面层 | 新增独立归档浏览 Page 文件 | 新增独立规则浏览 Page 文件 | 否（不同文件） |
| 组装层 | `app.py` 注入既有实例；`main_window` 注册导航/栈 | 同上，注册导航/栈 | 弱公共面：`main_window.py` 同一文件，并行需约定先后提交或分开合并 |
| 测试层 | 隔离库 + 既有归档/历史测试夹具模式 | 常量只读展示，无夹具依赖 | 否 |

- **可拆两个独立批次**：R1、R2 各自有独立页面、独立数据源、独立验收标准，不存在"必须先做 R2 才能做 R1"或反向依赖。
- **可并行实施**：服务/数据/页面/测试均解耦；唯一需协调的是 `main_window.py` 导航项与栈注册的合并顺序，避免并行改同一位置产生冲突；`app.py` 注入参数可在各自批次内追加，互不覆盖既有服务实例。
- 不建议把两项合并成一个批次：R1 复用既有归档/历史服务层并受既有测试面约束，R2 是纯常量只读展示，二者风险面与验证范围不同，拆分便于独立复核与独立回退。

## 5. 最小实施范围（待授权后按此实现，本轮不落地）

### 5.1 R1 最小范围

1. **归档条目分页列表（数据库分页，不全量加载）**：
   - 列表走数据库分页查询（`LIMIT/OFFSET` 或等价分页子句），**不得先全量读入内存再由 Python 切片**；展示总数、当前页码、总页数与上一页/下一页翻页。
   - 稳定排序至少为 `created_at` + `entry_id` 升序；版本历史按 `created_at` + `version_id` 升序；同键次序确定、可重复复现。
   - 选中某条记录后，再按需加载该条目/书籍的版本历史与归档明细；列表页不预加载全部详情。
   - 不读取正文内容；分页不引入新的写库、缓存持久化或云端行为。
   - 现有 `ArchiveService.list_entries()` 一次返回全部记录，不满足分页要求；**新增分页查询接口列为未来 R1 实施内容，本轮不修改源码**。
2. **只读核验按需触发、异步执行**：
   - 页面打开时**只读取数据库归档留痕**，不自动对归档文件执行哈希核验；不得在列表加载时批量调用 `probe_entries`。
   - 核验范围分两档，互不连带：
     - **单条核验**：用户在列表中主动选中某一条归档记录时，**只核验该条记录**，不得顺带核验同一本资料的其他归档条目；现有 `ArchiveProbe.probe_entries(book_id)` 仅按 `book_id` 返回该书全部条目、不支持传入 `entry_id`，**无法满足单条核验；如需单条核验，须新增单条只读核验接口，列为未来 R1 实施内容，本轮不修改源码**。
     - **单书（整本）核验**：仅当用户主动选择整本资料时，才核验该资料的全部归档记录（对应现有 `probe_entries(book_id)` 全条目范围）。
   - 单条与单书核验都必须**异步**（后台线程/任务）、**只读**、**不落库**、**不修改原始记录状态**；核验结果不覆盖既有记录。
   - 进度与结果**按实际核验范围展示**：单条核验只报告该条结果；不得把部分条目核验显示成整本核验完成，也不得在单条核验完成时把同书其他条目标为已核验。
   - 全程只读：不调用 `verify_book()`、`reconcile_pending()` 或任何回写方法；核验结果不落库、不覆盖既有记录状态。
3. **只读核验状态展示**：`recorded_status` / `observed` / `conflict` / `detail` 分列；区分"记录状态"与"本次只读观察"，不把观察失败伪装成成功；观察结论与本次核验范围（单条 / 单书）一并标注。
4. 接入既有隐私脱敏（`PresentationController`）：名称、路径、指纹、作者/标题等按既有脱敏规则在展示层处理，不落库明文回显。
5. 导航项与栈注册：在 `main_window` 追加归档浏览页入口与 `QStackedWidget` 注册。
6. 空态 / 错误态：无条目显示明确空态；读取异常不吞掉，展示层显示"读取失败"并保留错误来源，不伪造空成功；字段缺失标"未知"。

### 5.2 R2 最小范围

1. 新增独立规则浏览 Page，只读展示：规则集版本号、内置规则名清单（逐条列名）、规则清单摘要（`rule_digest()`）、对应清洗动作简述（来自 `clean_body` / `clean_summary` 既有行为）。
2. **规则顺序固定**：页面显示顺序与 `RULE_SET_RULES` 常量原顺序完全一致，不按字母或其他键重排；四条规则的名称和数量必须与源码一致，不增删；`rule_digest()` 必须使用原始常量实际计算，不自行重排规则名生成或展示摘要。
3. 页面数据直接来自代码内建常量，不构造 Mock 规则表；展示项与 `RULE_SET_RULES` / `RULE_SET_VERSION` / `rule_digest()` 一一对应，清单条数与名称不得增删。
4. 导航项与栈注册：在 `main_window` 追加规则浏览页入口与注册。
5. 明确标注：当前 NCM2 内置规则范围；NCM1 的正则规则 / 词典 / 广告词与用户规则不在本页展示（页面可给"规则编辑/启停/导入导出后置"的只读说明，不提供入口）。

## 6. 隔离测试方案与验收标准

### 6.1 测试环境与夹具（沿用既有隔离模式）

- 环境：vm Linux，`QT_QPA_PLATFORM=offscreen`，临时隔离库 / 隔离归档目录（`tmp_path` + `NCM2_DATA_DIR`）；不连正式库、正式资料、真实云盘。
- 复用既有夹具模式：`tests/test_ui_c2_history.py:39 _build`（`HistoryReader` 装配 + `MainWindow`）、`tests/test_archive_service.py:64 env`（隔离库 + `ArchiveService` + 路径守卫）、`tests/test_archive_probe_c2r1.py`（探针只读核验）。
- 测试不新增写入路径；断言以服务层真实返回为准，不伪造服务返回。

### 6.2 R1 隔离测试用例（建议）

| # | 用例 | 验收点 |
|---|---|---|
| R1-T1 | 隔离库写入多条版本/归档留痕后打开归档浏览页 | 列表条目数、字段与服务层分页查询一致；真实数据展示，无 Mock 冒充；页面打开不读取归档文件、不触发哈希核验 |
| R1-T2 | 分页查询 | 走数据库分页；总数/页码/总页数/翻页正确；跨页排序稳定（`created_at` + `entry_id` 升序）；重复翻页次序一致；不出现 Python 侧全量切片 |
| R1-T3 | 同书多条版本 / 多条归档条目 | 版本排序稳定（`created_at` + `version_id` 升序）；重复打开次序一致；同键不出现随机顺序 |
| R1-T4 | 空库 / 无条目 | 显示明确空态，不报错、不伪造条目 |
| R1-T5 | 服务查询抛异常（monkeypatch 抛错） | 页面显示"读取失败"，不吞异常、不回退到空成功；错误态可追溯 |
| R1-T6 | 隐私模式开关 | 名称/路径/指纹/作者/标题按既有规则脱敏；关闭隐私后回显；脱敏只改展示不改库 |
| R1-T7 | 按需触发核验 | 未主动选择时不调用 `probe_entries`；选中单条/单书后才触发对应核验；核验异步执行不阻塞 UI；展示进度、真实结果与失败状态；单条核验只触发该条，单书核验才覆盖该书全部条目 |
| R1-T8 | 未核验不得标 verified | 未核验条目显示"未核验/未知"，不得显示 `verified`；记录状态与本次观察结论分列；观察缺失/不符时标 `conflict`，不把失败标成成功 |
| R1-T9 | 只读无副作用 | 浏览前后隔离库表哈希/条目数不变；未调用 `verify_book` / `archive` / `reconcile_pending` / 任何回写方法；未产生写文件、删除、云端请求；核验结果不落库 |
| R1-T10 | 核验范围不连带、不夸大 | 选中单条时只核验该条，同书其他条目不被触发、不被标已核验；单书核验完成才标记该书范围；部分核验不得显示为整本核验完成；结果与本次核验范围（单条/单书）一致 |

### 6.3 R2 隔离测试用例（建议）

| # | 用例 | 验收点 |
|---|---|---|
| R2-T1 | 打开规则浏览页 | 展示版本号、规则名清单、清单摘要，与 `RULE_SET_VERSION` / `RULE_SET_RULES` / `rule_digest()` 完全一致；条数/名称一一对应；显示顺序与常量原顺序完全一致，未按字母重排 |
| R2-T2 | 清单摘要一致性 | 页面摘要等于 `rule_digest()` 按原始常量顺序实际计算值；规则名清单未被重排；不自行重排生成或展示摘要 |
| R2-T3 | 无伪造数据 | 页面不出现 NCM1 正则规则、词典、广告词或用户规则；未展示不存在的规则描述/表达式 |
| R2-T4 | 只读无副作用核验 | 打开页面不写库、不写文件、不触发清洗任务、不发云端请求；无规则增删改路径 |
| R2-T5 | 空态 / 错误态 | 常量缺失或读取异常时显示"未知/读取失败"，不补造默认规则 |

### 6.4 通用验收标准（两项共同）

- 页面展示的均为隔离环境真实数据；无 Mock/占位清单冒充正式结果。
- 无写库、写文件、删除、覆盖、回刷、规则修改、云端触发等副作用；只读页面不绑定可触发副作用的 handler。
- 隐私脱敏沿用既有 `PresentationController`，脱敏只在展示层；字段缺失标"未知"，不猜测补造。
- 排序稳定、确定、可重复复现；空态/错误态有明确兜底，不吞异常、不伪造空成功。
- 既有测试不删除、不放宽安全断言；新增测试在隔离环境通过；Linux offscreen 结果不替代 Windows 验证，Windows/NTFS 相关行为继续标"待实测"。
- 不引入长寿命凭证或绕过执行入口的直执行路径；闸门未接通前，任何受保护副作用维持 fail-closed。

## 7. 推荐先后顺序及理由

**推荐：R1 先行，R2 随后；人力允许时可并行。**

- **R1 价值更高**：归档/版本历史是 NCM2 既有留痕能力（S2）唯一缺的只读出口，补齐后可直接观察版本身份与归档副本状态，服务层与测试基础最厚，复用既有 `HistoryReader` / `ArchiveProbe` / 详情页只读链路。
- **R2 范围更窄、风险更低**：纯常量只读展示，无数据层与文件观察依赖；但当前可展示内容有限（仅 4 条规则名 + 版本 + 摘要），规则主体（正则/词典/广告词/持久化）待 C2 / 07 口径拍板后再迁，故 R2 排后不影响整体可用性推进。
- **依赖关系上无强制先后**：R1 不依赖 R2，R2 不依赖 R1；并行时仅需协调 `main_window.py` 导航/栈注册的合并顺序。若分批交付，建议 R1 先出独立批次并复核通过后，再开 R2，便于独立回退与独立核验。

## 8. 证据索引

### 8.1 NCM2 源码（基线 HEAD `006ac9c`）

| 主题 | 文件:行 |
|---|---|
| 版本/归档只读查询 | `src/ncm2/library/reader.py:475 HistoryReader`（491 / 505 / 521） |
| 归档服务全量查询 | `src/ncm2/library/archive_service.py:72`（`list_entries` 378；`verify_book` 390 排除；`archive` 201 排除；`reconcile_pending` 412 排除） |
| 归档只读探针 | `src/ncm2/library/archive_probe.py:55`（`probe_entries` 66） |
| 视图模型 | `src/ncm2/library/models.py:292 ArchiveEntryView`、`331 VersionView` |
| ORM 留痕表 | `src/ncm2/library/orm.py:162 book_archive_entries`、`483 book_versions` |
| 内置规则常量 | `src/ncm2/library/clean_service.py:58`（版本）、`61`（规则名清单）、`80 rule_digest` |
| 清洗动作 | `src/ncm2/library/ingest/clean.py:21 clean_body`、`32 clean_summary`；调用 `ingest/service.py:288-289`、`clean_service.py:222/297` |
| 主窗导航/栈 | `src/ncm2/ui/main_window.py:43 _NAV_ITEMS`、`130 QStackedWidget`、`208 _open_detail` |
| 应用组装 | `src/ncm2/ui/app.py:78/80/85` |
| 既有页面只读展示 | `src/ncm2/ui/pages/detail_page.py:210-339` |

### 8.2 NCM2 既有测试（复用/对照）

- `tests/test_ui_c2_history.py`：详情页版本/归档只读渲染、隐私脱敏、不可用标签、读取失败兜底、主题。
- `tests/test_archive_service.py`：归档服务隔离库环境、归档/预览/未知书拒绝。
- `tests/test_archive_probe_c2r1.py`：探针只读核验与冲突分类。
- `tests/test_archive_task.py`、`tests/test_history_reader_c2.py`、`tests/test_versions_c1.py`：归档任务、历史读取、版本留痕。

### 8.3 NCM1 对照（固定 SHA `eaa36658…`，仅参考不引入）

- `ui/pages.py:6704 ArchivePage`、`7359 RulesPage`、`7571 RuleDialog`、`7612 AdRulePreviewDialog`；`modules/rules.py:133 RuleStore`（`DEFAULT_RULES` / `lexicon` / `ad_keywords`）。

### 8.4 BookOrbit 对照（仅设计参考，不引源码/组件）

- 版本/重复管理：NCM2 已有 `book_versions` 留痕与哈希判重（S2），R1 为其只读出口；BookOrbit Editions 为轻模型、无内容版本历史，不构成额外依赖，不重复建设。
- 自定义字段、智能筛选、迁移预览与回滚等借鉴项与本轮两项无关，不纳入本批；规则持久化口径、批量作用域、LocalMode 例外等待拍板事项继续保留，不在本轮代决。

## 9. 未销账事项与边界（继续保留）

- **挂账①生产授权绑定未接通**：生产形态继续 fail-closed；本轮不接通、不销账；云端写、删除及其他受保护副作用在闸门独立验收前不得获得开发/执行许可。
- **Windows 尚未运行**：现有隔离证据均为 Linux offscreen；原子替换、路径大小写、长路径、文件锁/占用、NTFS 重解析点/软链/ACL、目录项持久化等 Windows 行为未实测，Linux 结果不替代 Windows 验证。
- **RAR / 7z / EPUB / MOBI / PDF / AZW 等继续 unsupported**；缤纷 S3 继续暂停，不恢复上传、分流、迁移、对账修复或删除对象。
- 不连接正式数据库、正式资料目录或真实云盘；不启动 C2 / C3 / D11；不重开已通过批次；未实现项不得标完成。
- 状态：本规划待 ChatGPT 独立复核及项目负责人授权；本轮未实施任何功能，不宣布 D8-5 或 NCM 2.0 整体通过。
