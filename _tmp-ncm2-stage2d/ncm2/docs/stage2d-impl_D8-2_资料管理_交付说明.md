# D8-2 · 资料管理核心能力迁入 —— 交付说明（待独立复核）

> 基线：NCM2 `6617ce4e8df1a5de5f0a9fabdeed44bfd7bef0b2`（推送前本地与 origin/main 一致）。
> NCM1 参考基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（`_tmp-ncm1-source-audit/`）。
> 性质：功能整合 D8-2，把 NCM1 成熟的资料列表能力迁入 NCM2，由真实隔离数据库驱动，文字列表 / 表格为主。本批只做资料浏览、筛选、排序、分页、列管理、搜索穿透；不迁入重复处理、版本高级动作、导入、广告清洗等后续批次能力。
> 状态：停在待 ChatGPT 独立复核。本轮不宣布本批 / D8 整体通过，不销账 UV-5，不进入 D8-3，不开始后续功能迁移。

## 一、交付边界（本批做 / 不做）

**已做**：13 字段真实列表展示；SQL 层分页（COUNT + LIMIT/OFFSET，不读全正文）；多条件组合筛选；升 / 降序排序；列显示 / 隐藏、顺序、宽度持久化与重启恢复；关键字搜索进入列表；窗口层筛选穿透；空态 / 错误 / 未知元数据兜底；既有准入与隐私门禁保留。

**未做（列入映射表待后续整合，不用简化版替代）**：重复查重与版本候选处置；四项高级版本动作（一键定版、整组拆书、同名跨书判定、本地优先记忆）；导入、广告清洗、批量修改 / 删除 / 覆盖；区间筛选界面控件；统计首页卡片及其点击穿透挂载；大数据量压测。详见 `stage2d-impl_D8-2_资料管理_功能映射.md` 第六、七节。

## 二、变更文件清单与逐项 diff 说明

### 2.1 源码（新增）

| 文件 | 类型 | 说明 |
|---|---|---|
| `src/ncm2/core/ui_state.py` | 界面偏好持久化 | `UiStateStore`：键值 JSON 存储，读容错（缺失 / 损坏 / 类型不符回退空 dict），写走临时文件 + `os.replace` 原子替换；只存界面视图偏好，不存正文 / 元数据 / 安全决策；不导入 Qt。 |

### 2.2 源码（修改）

| 文件 | 逐项 diff 说明 |
|---|---|
| `src/ncm2/library/models.py` | 新增 `LIBRARY_COLUMNS`（13 项 key / label / kind，顺序对齐 NCM1）；`BookSummary` 扩派生字段 `tag_text / chars / size / seq / chapters / sync_status / file_format`，均带安全缺省值。 |
| `src/ncm2/library/reader.py` | `BookQuery` 扩筛选（tag / file_format / sync_status / chars·size·chapters·seq 区间）与排序键（completion / chars / size / seq / chapters）；新增 `count()` 与 `list_page() -> (total, rows)`（SQL COUNT + LIMIT/OFFSET，批量按 book_id 聚合 versions / files / links）；`_aggregate()` 只取标量统计与路径扩展名，不读正文；`_to_summary()` 组装派生字段；既有 `search()` 兼容保留（调 `list_page`）。 |
| `src/ncm2/ui/pages/library_page.py` | 重写为 13 列 `QTableWidget`：工具栏关键字 / 完成状态 / 星级 / 来源 / 分类 / 格式 / 同步状态 / 已清理筛选 + 排序键 + 升降序；分页上一页 / 下一页 / 页码；表头右键显隐、拖拽移动、列宽调整，经 `UiStateStore` 持久化；`apply_filters()` 穿透入口；空 / 错误 / 隐私兜底；既有信号 `book_selected / batch_requested`、按钮 `edit_btn / batch_btn`、`stat_label / search_edit / refresh() / select_first() / refresh_presentation() / _apply_entry_states()` 保留。 |
| `src/ncm2/ui/main_window.py` | 构造新增 `state_store=None` 并透传 `LibraryPage`；新增 `open_library_with_filters(filters)`：切到资料页 + 套用筛选条件刷新。 |
| `src/ncm2/ui/app.py` | 装配 `UiStateStore(data_dir/"ui_state.json")` 并传入 `MainWindow`；三行新增，保持原 CRLF 行尾。 |

### 2.3 测试（新增）

| 文件 | 用例 |
|---|---|
| `tests/test_library_reader_d82.py` | 9 例：13 列 schema 固定；字段从版本聚合；缺聚合兜底未知不伪造；选择 / 文本筛选；区间筛选；组合筛选；升降序排序；跨页分页与计数；空关键字与未知元数据。 |
| `tests/test_ui_library_d82.py` | 10 例：13 列表头；真实行渲染；关键字筛选；完成状态筛选；列隐藏持久化与重启恢复；列宽持久化；列顺序持久化与重启恢复；`apply_filters` 穿透；空库状态；主窗口 `open_library_with_filters` 穿透。 |

### 2.4 测试（既有适配，断言未删 / 未放宽）

| 文件 | 适配说明 |
|---|---|
| `tests/test_ui_app.py` | 取数接口由旧 `list_widget` 改为 `table`（`rowCount()` / `item(r,c)`）；桩方法名 `search` 随刷新链路改为 `list_page`；计数与断言值不变。 |
| `tests/test_d6_d_ui_presentation.py` | 隐私脱敏遍历由旧列表改为表格所有格遍历；断言的标题 / 作者 / 平台明文不得出现、脱敏后不泄露等判定不变。 |
| `tests/test_d6_d_privacy_leak_closure.py` | 两处桩 `search` → `list_page`；隐私遍历改为表格所有格；断言不变。 |

### 2.5 文档 / 日志（本批交付物，非源码、非 UI 原型）

| 文件 | 说明 |
|---|---|
| `docs/stage2d-impl_D8-2_资料管理_功能映射.md` | NCM1→NCM2 功能映射：13 字段落库口径、已迁入 / 部分实现 / 不兼容 / 待后续整合、测试覆盖与边界。 |
| `docs/stage2d-impl_D8-2_资料管理_Linux定向_result.txt` | 服务 + UI 定向组 `-v` 结果。 |
| `docs/stage2d-impl_D8-2_资料管理_full_regression.txt` | 全量回归结果。 |
| `docs/stage2d-impl_D8-2_资料管理_windows_未运行记录.txt` | Windows 未运行如实记录（环境未接入，不以 Linux 替代）。 |
| 台账章节 6.34 | 本批交付链、指纹与边界回填（随台账提交）。 |

### 2.6 文件性质归类

- **源码**：`ui_state.py`（新增）；`models / reader / library_page / main_window / app.py` 中业务逻辑与接线。
- **测试**：两份新增 D8-2 测试；三份既有测试接口适配。
- **文档 / 日志**：映射表、本交付说明、两份结果日志、Windows 未运行记录；台账章节。
- **UI 原型判定**：本批页面由真实隔离库服务驱动，不是静态原型；`prototype-ui/` 既有目录未在本批改动。

## 三、13 字段逐项实现说明

| # | 字段 | 实现 | 缺省兜底 |
|---:|---|---|---|
| 1 | 名称 | `BookRow.title` | 空 →「（未命名）」 |
| 2 | 来源 | `BookRow.author` | 空 →「作者待补」 |
| 3 | 完成状态 | `BookRow.completion` | 缺省 →「未知」 |
| 4 | 分类 | `tags` JSON 经 `parse_tags` 拼接 | 空 →「—」 |
| 5 | 字符数 | 版本留痕 `chars` 聚合（current 优先，回退文件行） | 无聚合来源 → 0 |
| 6 | 文件大小 | 版本留痕 `size` 聚合，回退文件行；B / KB / MB 格式化 | 0 →「—」 |
| 7 | 版本 | 版本留痕条目数（**非 NCM1 更号，见映射表不兼容项**） | 无版本 → 0 |
| 8 | 条目数 | 版本留痕 `chapter_count` 聚合，回退文件行 | 无聚合来源 → 0 |
| 9 | 同步状态 | 身份关联留痕：matched→已关联；无记录→未知；其余 link_state 透传 | 无关联 →「未知」 |
| 10 | 导入日期 | `BookRow.created_at`，`%Y-%m-%d %H:%M` | 空 →「—」 |
| 11 | 格式 | 路径 / 原名扩展名小写派生 | 无扩展名 →「—」 |
| 12 | 星级 | `BookRow.rating`，既有标签映射 | 0 →「未评」 |
| 13 | 是否已清理 | `BookRow.body_cleaned`，是 / 否 | — |

## 四、页面操作与查询行为说明

- **浏览**：主窗口一级导航「资料」进入；表格默认每页 20 条，底部上一页 / 下一页切换，页码标签显示当前 / 总页数。
- **筛选**：关键字框（名称 / 作者 / 系列 / 简介 / 标签）；完成状态、星级、来源平台下拉；分类、格式文本框；同步状态、已清理下拉。多条件 AND 组合，全部在 SQL 层生效。
- **排序**：排序键下拉 + 升 / 降序下拉；可排序列含名称 / 来源 / 完成状态 / 字符数 / 大小 / 版本 / 条目数 / 导入日期 / 星级；同值按 book_id 兜底稳定排序。
- **列管理**：表头右键勾选显隐；拖拽表头移动列顺序；拖拽列边界调整宽度；显隐 / 顺序 / 宽度写入隔离目录 `ui_state.json`，重启后恢复。
- **穿透**：其他页面 / 未来统计入口调用 `open_library_with_filters(filters)`，自动切到资料页并套用条件；控件值即当前查询条件，切换 / 刷新后保留。
- **错误 / 空态**：读取失败在统计行显示「读取资料失败：…」，表格清空不崩溃；空库显示「共 0 条」。
- **准入 / 隐私**：编辑 / 批量整理按钮按准入态呈现；隐私模式下搜索框密码回显、标题 / 作者 / 平台脱敏，筛选条件仍取真实值。

## 五、测试与结果

### 5.1 环境（Linux offscreen）

- vm Ubuntu 22.04.5；Python 3.12.11（`/opt/python3.12/bin/python3`）；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；SQLite 3.49.1；`QT_QPA_PLATFORM=offscreen`。
- 测试均使用隔离 SQLite、临时目录、虚构资料；未连接真实云盘、未操作正式库 / 正式资料。

### 5.2 定向组结果

- D8-2 服务 + UI：`pytest tests/test_library_reader_d82.py tests/test_ui_library_d82.py -v` → **19 passed / 0 failed**（3.61s）。逐用例见 `stage2d-impl_D8-2_资料管理_Linux定向_result.txt`。
- D8-1 及既有适配回归：`pytest tests/test_pending_service.py tests/test_ui_pending.py tests/test_schema_migration.py tests/test_library_reader.py tests/test_ui_app.py tests/test_d6_d_ui_presentation.py tests/test_d6_d_privacy_leak_closure.py -q` → **86 passed / 0 failed**（11.96s）。

### 5.3 全量回归

- 命令：`PYTHONPATH=src QT_QPA_PLATFORM=offscreen python -m pytest tests/ -q`。
- 结果：**1244 passed / 2 skipped / 0 failed**（147.17s）。全量见 `stage2d-impl_D8-2_资料管理_full_regression.txt`。
- 对比基线：D8-1 迁移交付时 1225 passed / 2 skipped；本批新增 19 例（服务 9 + UI 10），合计 1244，吻合。
- 2 个 skipped 为既有 Windows 专用路径用例，Linux 按设计跳过，非本批引入。
- 既有偶发时序 flaky（`test_scheduler.py`、`test_d5_three_paths_chain.py`）与本批代码路径无交集；本批全量留证 0 failed。

### 5.4 本批无 schema 变更

- 13 字段全部由既有列 + 路径扩展名 + 留痕聚合派生，未新增数据库列；`schema_version` 保持 14，不改动 D8-1 已通过的 Schema 13 → 14 迁移逻辑；无迁移失败 / 重试用例需求（本批不涉及）。

## 六、隔离运行启动方式

- 工程目录：`_tmp-ncm2-stage2d/ncm2/`。
- 环境：`PYTHONPATH=src`；无显示环境加 `QT_QPA_PLATFORM=offscreen`。
- 启动隔离桌面版：`python main.py`（`--seed` 仅向隔离库写入内置样例便于浏览，默认不播种）。
- 隔离数据目录由既有路径配置 / `NCM2_DATA_DIR` 覆盖；默认不连接正式库与云端。
- 浏览路径：左侧一级导航「资料」→ 关键字 / 下拉筛选 → 排序 → 翻页；表头右键管理列显隐，拖拽调顺序 / 宽度。

## 七、边界与未决项（如实记录，不伪成功）

- 仅隔离 SQLite、隔离临时目录、虚构资料、模拟场景；不连小蓝云盘 / 缤纷云，不使用真实凭据；不碰正式数据库、正式资料目录，不执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 恢复。
- 未改 D4–D7 既有安全机制；未放宽授权、审计、一次性许可或 fail-closed；未解除生产门禁。
- **统计首页穿透部分实现**：窗口穿透接口就绪并测试；现有导航无统计卡片挂载点，统计数字点击穿透待后续有统计页面时接线。
- **区间筛选控件未铺**：服务层区间查询已支持并有测试；工具栏区间上下限输入为后续项。
- **大数据量性能未压测**：分页为 SQL LIMIT/OFFSET，十万 / 百万级分页性能列入后续验证。
- **Windows 未运行**：本批全部证据来自 Linux offscreen；Windows 结果不以 Linux 结果替代，既有 Windows 未运行记录继续保留。
- 缤纷 S3 继续暂停（不上传、不分流、不迁移、不自动备份、不对账修复、不删已有对象）；当前阶段新上传只走小蓝云盘，本批亦不触发真实云端操作。
- 观察项（非本批引入，不销账）：SQLAlchemy 2.1 SADeprecationWarning；既有 zipfile 重复名 UserWarning；UV-5、UV-7 及历史挂账继续保留。
- 本批是否通过由 ChatGPT 独立复核决定；不自行销账，不进入 D8-3。
