# NCM 2.0 第二阶段 · 批次 A 交付说明（本地只读浏览与 UI 基础框架）

- 分支：`feat/ncm2-base`
- 基线：M0–M6 基础层 155 passed / 1 skipped
- 本批结果：**172 passed / 1 skipped**（新增 17 个用例；1 skipped 为符号链接权限自动跳过，与本批无关）
- 范围：主窗口与导航、资料只读模型、资料列表（搜索/筛选/排序/模式切换/统计）、只读详情、任务中心只读页

## 1. 环境与技术栈核对（A0）

| 项 | 实测值 |
|---|---|
| Python（隔离 venv `F:\NCM\rt\venv`） | 3.13.18 |
| PySide6 / Qt | 6.12.0（PySide6_Essentials 6.12.0，QtWidgets/QtCore/QtGui 可导入） |
| SQLAlchemy | 2.1.9；pytest 9.2.0 |
| 旧版 v0.4.207 UI 栈 | PySide6（`requirements.txt` `PySide6>=6.7`，`main_window.py/pages.py/dialogs.py/library_widgets.py` 均 `from PySide6...`） |
| 新旧差异 | 绑定一致，无 Qt 迁移；旧版额外依赖 `rarfile`/`pdfminer.six`，本批不涉及 |
| 最小窗口验证 | offscreen 与真实 windows 平台均可构造 `QApplication`+`QMainWindow`，可见、可关闭 |

未升级全局 Python、未改动旧版依赖；UI 依赖复用隔离 venv 既有 PySide6。`requirements.txt` 放开 PySide6 条目。

## 2. 修改 / 新增文件清单

### 源码（新增 `library/` 数据层、`ui/` 界面层）

| 文件 | 职责 |
|---|---|
| `src/ncm2/library/models.py` | 只读传输对象：`BookSummary` / `BookDetail` / `TaskView` / `LibraryStatistics`；完结状态、星级枚举对齐旧版 |
| `src/ncm2/library/orm.py` | `books` 主表最小只读映射，列名对齐旧版 `Book`；不建 contents/files/locations 完整关系 |
| `src/ncm2/library/reader.py` | `LibraryReader`：只读查询/筛选/排序/统计/平台取值；`BookQuery` 查询条件 |
| `src/ncm2/library/tasks_reader.py` | `TaskReader`：M6 `TaskRepository` 只读适配，映射为 `TaskView`，不暴露状态转换 |
| `src/ncm2/library/seed.py` | 隔离内测/测试样例播种（只写隔离库；正常启动不自动播种） |
| `src/ncm2/library/__init__.py` | 数据层导出 |
| `src/ncm2/ui/theme.py` | 浅色主题 QSS；暗色配色与隐私脱敏开关钩子预留 |
| `src/ncm2/ui/app.py` | `Ncm2Application`：装配上下文/隔离库/只读读者/主题/主窗口；装配与事件循环分离 |
| `src/ncm2/ui/main_window.py` | `MainWindow`：左侧导航 + `QStackedWidget` 内容区统一切换 |
| `src/ncm2/ui/pages/library_page.py` | 资料列表页：搜索、完结/星级/平台筛选、排序、升/降序、标准/紧凑模式、统计 |
| `src/ncm2/ui/pages/detail_page.py` | 资料详情只读页：基础信息汇总，无修改按钮 |
| `src/ncm2/ui/pages/tasks_page.py` | 任务中心只读页：名称/类型/状态/阶段/进度/结果摘要/错误/起止时间，表格禁编辑 |
| `src/ncm2/ui/pages/__init__.py`、`src/ncm2/ui/__init__.py` | 包导出 |

### 修改

| 文件 | 改动 |
|---|---|
| `main.py` | 入口改为装配桌面应用；`create_application()`（不进事件循环）与 `main()`（`exec`）分离；支持 `--seed` 显式播种隔离库 |
| `requirements.txt` | 放开 `PySide6>=6.7` |
| `tests/test_context.py` | M0 冒烟用例改为离线装配应用（offscreen 构造、不进事件循环），断言隔离路径与读者就绪 |

### 测试（新增）

| 文件 | 用例数 |
|---|---|
| `tests/test_library_reader.py` | 9（播种统计、关键字命中/未命中、完结筛选、星级+平台筛选、排序正反序、详情一致、空库、只读层无写方法、任务只读空库与 M6 往返） |
| `tests/test_ui_app.py` | 8（窗口导航、导航切换、列表与搜索、详情打开与返回、任务表只读、空库状态、读取异常兜底、刷新不改库） |

### 证据

- `docs/stage2a_pytest_result.txt`：全量 pytest 原始日志（172 passed / 1 skipped）
- `docs/stage2a_shots/`：真实 windows 平台启动截图 4 张（见第 5 节）

## 3. 核心接口

### 数据层（不依赖 Qt，UI 不可直连数据库）

- `LibraryReader(db: Database)`
  - `search(query: BookQuery | None) -> list[BookSummary]`
  - `get_detail(book_id: str) -> BookDetail | None`
  - `statistics() -> LibraryStatistics`
  - `platforms() -> list[str]`
- `BookQuery(keyword, completion, rating, source_platform, body_cleaned, needs_confirm, confirmed, sort_key, sort_desc, limit, offset)`
- `TaskReader(db: Database)`
  - `list_tasks(*, status, task_type) -> list[TaskView]`
  - `get(task_id) -> TaskView | None`

### 界面层

- `Ncm2Application(argv, *, seed, context)`：`.window` / `.library_reader` / `.task_reader` / `.theme` / `.show()` / `.exec()` / `.close()`
- `MainWindow(library_reader, task_reader)`：导航切换、`book_selected` 由列表页触发详情切入、`refresh_current()`
- 页面：`LibraryPage`（`book_selected` 信号）、`DetailPage`（`back_requested` 信号）、`TasksPage`

## 4. 测试与验收对照

| 验收场景 | 覆盖用例 |
|---|---|
| 主窗口正常启动 | `test_window_starts_with_navigation` |
| 导航切换正常 | `test_navigation_switches_pages` |
| 隔离数据库连接成功 | `test_seed_and_statistics`、`test_context` 系列 |
| 资料列表正确展示 | `test_list_shows_seeded_rows_and_search` |
| 搜索结果正确 | `test_keyword_search_hit_and_miss`、`test_list_shows_seeded_rows_and_search` |
| 筛选结果正确 | `test_filter_by_completion`、`test_filter_by_rating_and_platform` |
| 排序结果正确 | `test_sort_order_title_desc` |
| 详情与库记录一致 | `test_detail_matches_record`、`test_open_detail_and_back` |
| 任务中心读取 M6 数据 | `test_task_reader_empty_and_m6_roundtrip` |
| 空数据 / 异常数据 / 库不可用兜底 | `test_empty_library`、`test_empty_library_state`、`test_reader_failure_does_not_crash` |
| 界面操作不改数据库 | `test_ui_refresh_does_not_write_database`、`test_reader_exposes_no_write_methods` |
| 正式库与旧版工作区不变 | 见第 6 节隔离核对 |

## 5. 真实 GUI 启动验证（非 offscreen）

真实 windows 平台（`platformName() = windows`）启动，隔离临时目录播种样例，逐操作截图：

1. `01_列表_全部.png`：导航两项，列表 6 条，筛选/排序/模式下拉齐全，统计"共 6 条"
2. `02_列表_搜索月色.png`：关键字"月色"命中 1 条（河上月色 · 林晚照），统计"共 1 条（库内 6 条）"
3. `03_详情.png`：只读汇总（作者/系列/完结/分级/来源平台/标记/标签/简介/时间），无修改按钮
4. `04_任务中心.png`：10 列表头，空库"共 0 个任务"，表格禁编辑

## 6. 隔离与安全核对

- 正式库 `F:\NCM\data\Database\library.db`：919183360 字节，mtime 2026-12-18 15:54:33，本轮前后一致，未写入。
- 开发隔离库 `F:\NCM\data_ncm2\Database\ncm2.db`：12288 字节，仍仅 `schema_meta`（1 行）；测试与截图均使用 `tmp_path` / 临时目录，未向开发隔离库播种。
- 代码自查：数据层无 `requests`/上传/删除/清理/文件副作用调用；UI 唯一按钮为"返回列表"导航；表格禁编辑；任务页不提供启动/取消/重试。
- 未接入云端写入、上传、删除/回收站、归档替换；未修改旧版 `app/`、`dev/`；未绕过 M5b 入口；未重写 M6 调度器。

## 7. 未完成与待优化（归后续批次，不记为本批缺陷）

- 标签字段当前按旧版原始 JSON 文本展示，尚未做分组/标签的可读解析美化。
- 排序键沿用旧版 `sort_title/sort_author`；样例播种填的是标题原文，真实拼音排序键由后续索引专题接入。
- 详情暂不含章节数、文件数、字数、云端/本地位置等关联统计（contents/files/locations 映射归 02 专题）。
- 暗色主题配色已预留但未打磨；隐私脱敏仅留开关钩子，未实现完整体系。
- 列表分页/深翻页接口预留（`limit/offset`），百万级索引与 FTS 归后续专题。
- 本批样例为内置隔离测试数据；正式资料接入须等 02 专题迁移方案批准。
