# NCM 2.0 · D7 批次 C-2 交付台账（本地归档浏览与版本历史只读展示·隔离库）

> 历史 C-1 台账及其 R1 / R1-5 复核补证提交链保留，不覆盖、不改写。
> 本批**未自行宣布验收通过**，提交链与材料交 ChatGPT 独立复核。
> 性质：D7 批次 C 后续子任务，只读浏览展示；不新增 D8，不把 E/F 移出 D7，不重做已验收的 C-1 `book_versions` 与版本登记逻辑。

## 一、本轮目标与边界

### 1.1 目标（只读展示）

让用户在本地资料管理界面查看：

1. 某条资料当前对应的文件与版本；
2. 历史版本列表；
3. 每个版本的 SHA-256、大小、来源路径、原始文件名、登记时间、当前/历史状态；
4. 版本之间的父子关系与变化依据；
5. 同内容不同路径的来源关系；
6. `uncertain` 待确认关系及其状态（不显示成已确认当前）；
7. 归档记录与资料的关联、归档路径/大小/校验状态/时间；归档缺失、损坏、校验失败或关联不明时明确展示异常，不假装正常。

### 1.2 明确不纳入本批（边界，归后续专题）

- 不做版本内容替换、恢复、删除、覆盖；不触发重新归档、不回写归档核验状态。
- 不做云端归档浏览；不连接小蓝云盘、不恢复 S4、不触碰缤纷云。
- 不执行真实上传、下载、删除、覆盖或迁移；不绕过 `GrantedTaskService`，不留生产直写回退。
- 不修改已验收的 D5/D6 安全机制（尤其 D6-D 隐私：低调模式不暴露资料名称/敏感统计/明显内容字样，版本列表、路径、文件名遵守现有隐藏规则，不新增绕过 D6-D 的显示路径）。
- 不引入 RAR / 7z / tar / gz 后端；不加分布式版本锁（R-C1-2 继续保留）。
- 版本比较 UI 不做（R-C1-4 继续保留）；`task_id` 链路透传不在本轮（R-C1-3 继续保留）。

## 二、开工前现状核查（源码事实，不重复造轮子）

### 2.1 已存在、可直接复用的只读能力

| 能力 | 入口（源码位置） | 已能提供的字段 |
|---|---|---|
| 版本只读查询 | `IngestService.list_versions(book_id)` / `get_current_version(book_id)`（`library/ingest/service.py`），底层 `versioning.list_versions / get_current` | `version_id / book_id / source_path / sha256 / size / status / relation / basis / parent_version_id / original_name / task_id / created_at` |
| 归档条目只读查询 | `ArchiveService.list_entries(book_id \| None)`（`library/archive/archive_service.py`） | `entry_id / book_id / version_id / version_no / archive_path / source_sha256 / archive_sha256 / size / kind / status / parent_entry_id / task_id / note / created_at` |

> 注意：`verify_book` / `reconcile_pending` 会回写归档 `status`（写操作），浏览只读**不得**调用；`list_entries` 才是纯只读。

### 2.2 开工前 UI / 装配现状

- `MainWindow` 装配了 library_reader / task_reader / writer / repo / scheduler / grant_tasks，**未注入**任何版本或归档只读服务。
- `DetailPage` 仅渲染 `BookDetail` 元数据，无版本历史 / 归档区块。
- `PresentationController` 已有 title / author / series / tags / summary / platform / mask_label / change_summary / error_text / stat_line 脱敏，但**缺**文件名、来源路径、文件指纹三类脱敏出口。
- 主题：`ThemeController.apply("light" / "dark")`，标准 QWidget 控件跟随 stylesheet。

### 2.3 本轮缺失项与对应源码位置

| 缺失项 | 位置 |
|---|---|
| 面向展示的只读历史查询数据层（未接 `book_versions` / 归档条目） | `library/reader.py` |
| 详情页版本历史 / 归档副本区块 | `ui/pages/detail_page.py` |
| 文件名 / 路径 / 指纹脱敏方法 | `ui/presentation.py` |
| 主窗装配只读 reader 并在详情打开时拉取 | `ui/main_window.py`、`ui/app.py` |

## 三、源码改动文件（源码 / 测试笔 `90f8e67`）

父 SHA：`1d2798de29619b8eeb4c9bbdcf4518688db05bc0`；8 文件，+821 / −9。

| 文件（相对 `ncm2/`） | 新增 | 删除 | 说明 |
|---|---:|---:|---|
| `src/ncm2/library/models.py` | 22 | 0 | 新增 frozen dataclass `VersionView`（字段对齐 `book_versions` 留痕记录） |
| `src/ncm2/library/reader.py` | 102 | 1 | 新增 `HistoryReader`：只读回读版本链 / 当前版本 / 归档条目 |
| `src/ncm2/ui/app.py` | 3 | 2 | 装配 `HistoryReader(db)` 并传入主窗 |
| `src/ncm2/ui/main_window.py` | 18 | 1 | 可选 `history_reader` 注入；`_open_detail` 只读拉取 + 失败兜底 |
| `src/ncm2/ui/pages/detail_page.py` | 182 | 5 | 版本历史 / 归档副本只读区块、映射文案、父子短码、隐私脱敏 |
| `src/ncm2/ui/presentation.py` | 21 | 0 | 补文件名 / 路径 / 指纹隐私常量与方法 |
| `tests/test_history_reader_c2.py` | 263 | 0 | 只读层 8 例（无 Qt） |
| `tests/test_ui_c2_history.py` | 210 | 0 | offscreen UI 6 例 |

## 四、实现与实际调用路径

### 4.1 数据层（只读，不写库）

- `models.VersionView`：frozen 不可变视图，字段对齐 C-1 留痕记录；缺省字段以空串 / `None` 表示，展示层标“未知”，不猜测补造。
- `reader.HistoryReader(db)`：
  - `list_versions(book_id)`：`select(BookVersionRow).where(book_id=…).order_by(created_at, version_id)`，升序。
  - `get_current_version(book_id)`：`status = current` 取唯一当前版本；无则 `None`。
  - `list_archive_entries(book_id)`：`select(ArchiveEntryRow).where(book_id=…).order_by(created_at, entry_id)`，升序。
  - 查询异常向上传播，由展示层捕获后明确显示“读取失败”，不伪造空成功；空 `book_id` 返回空；复用 ORM 常量，不引入 `ingest` 包以避免循环导入。

### 4.2 展示层

- `presentation` 补常量 `PRIVACY_FILE_NAME / PRIVACY_PATH / PRIVACY_FINGERPRINT` 与方法 `file_name / path / fingerprint`，复用现有隐私开关口径。
- `detail_page` 追加“版本历史”“归档副本”两个只读 `QListWidget`：`NoEditTriggers`、禁拖拽；状态 / 关系 / 归档 kind / status 中文映射：
  - 版本状态：当前 / 历史；关系：首次入库 / 同路径变化 / 跨路径同内容 / 待确认。
  - 归档状态：已核验 / 待核验 / 副本缺失 / 校验不一致 / 已拒绝；归档类型：初始归档 / 变更归档 / 共享副本。
  - 父子版本取短码（前 8 位）；登记时间格式化；备注原样展示并经隐私出口处理。
  - `uncertain` 关系标“待确认”，不标为当前；历史指纹回归场景保留历史记录、唯一当前。
  - 未接入 reader / 读取失败分别有兜底文案；隐私模式下路径、原名、指纹脱敏。
- `main_window._open_detail`：try 经只读 `HistoryReader` 拉取 versions / current / archives；异常置 `history_error`，不伪造空成功；`load_detail` 接 `versions / archives / current / history_error / history_available`。

## 五、新增测试清单

### 5.1 `tests/test_history_reader_c2.py`（8 例，隔离临时目录 + 隔离 SQLite，无 Qt）

| 用例 | 覆盖点 |
|---|---|
| `test_first_ingest_version_readback` | 首次入库版本回读 |
| `test_version_chain_parent_links_and_single_current` | 父子链、唯一当前 |
| `test_other_path_same_content_no_duplicate_version` | 跨路径同内容不重复造版本 |
| `test_uncertain_readback_not_current` | uncertain 不回读为当前 |
| `test_archive_entries_readback_statuses` | 归档条目回读 kind / status |
| `test_empty_book_id_returns_empty` | 空 book_id 返回空 |
| `test_read_failure_propagates` | 读取异常上抛、不吞 |
| `test_revert_to_history_keeps_history_single_current` | 历史指纹回归：保留历史、唯一当前 |

### 5.2 `tests/test_ui_c2_history.py`（6 例，offscreen `QApplication`，隔离库 + 临时目录）

| 用例 | 覆盖点 |
|---|---|
| `test_history_and_archive_rendered` | 版本 / 归档区块正常渲染 |
| `test_uncertain_marked_pending_not_current` | uncertain 标待确认、不误标当前 |
| `test_privacy_hides_path_name_fingerprint` | 隐私模式隐藏路径 / 原名 / 指纹 |
| `test_history_unavailable_label` | reader 未接入兜底文案 |
| `test_reader_failure_shows_error` | 读取失败兜底、不伪造空成功 |
| `test_theme_light_and_dark` | 日间 / 夜间主题兼容 |

## 六、测试结果（实际运行，非旧日志替代）

### 6.1 Linux（vm）

环境：Python 3.12.11，pytest 9.2.0，SQLAlchemy 2.1.9，PySide6 6.12.1；命令范式 `PYTHONPATH=src QT_QPA_PLATFORM=offscreen python -m pytest <files> -q`。

| 分组 | 命令（节选） | 结果 |
|---|---|---|
| C-2 定向（C-1 版本回归 + reader + UI） | `tests/test_versions_c1.py tests/test_history_reader_c2.py tests/test_ui_c2_history.py` | 32 passed in 6.16s |
| ingest / IN-next-A / pipeline / ingest_archive / migration / database | `test_ingest_innext_a.py test_ingest_pipeline.py test_ingest_archive.py test_schema_migration.py test_database.py` | 125 passed, 1 warning in 16.09s |
| archive | `test_archive.py test_archive_service.py test_archive_task.py` | 45 passed in 7.21s |
| 既有 UI + C-2 UI | `test_ui_app.py test_ui_b5.py test_ui_preview_consistency.py test_ui_c2_history.py` | 31 passed in 6.59s |
| D6-D 隐私 | `test_d6_d_privacy_leak_closure.py test_d6_d_privacy_platform_search.py test_d6_d_ui_presentation.py` | 35 passed in 6.91s |
| base 全量（排除 7 个独立进程文件） | 非 Qt 进程全量 | 696 passed, 1 warning in 84.22s |
| 三路径链（Qt 独立进程） | `test_d5_three_paths_chain.py` | 19 passed in 6.91s |
| 编译 / 导入枚举 | importlib 枚举 | IMPORT_OK 77 modules |

> base 排除的 7 个独立进程文件：`test_d5_three_paths_chain.py`、`test_ui_app.py`、`test_ui_b5.py`、`test_ui_preview_consistency.py`、`test_d6_d_privacy_leak_closure.py`、`test_d6_d_privacy_platform_search.py`、`test_d6_d_ui_presentation.py`；禁用 `-k` 子串过滤。

### 6.2 Windows（隔离副本 `%TEMP%\ncm2-win-check`，固定检出 `90f8e67`，detached HEAD，副本内不提交）

环境：Windows NT 10.0.22000.0 AMD64；Python 3.13.16（MSC v.1944 64bit）；pytest 9.2.0；SQLAlchemy 2.1.10；git 2.56.1.windows.1；**PySide6 未安装**。

| 分组 | 命令 | 结果 |
|---|---|---|
| C-2 reader + C-1 版本回归（无 Qt） | `python -m pytest tests/test_history_reader_c2.py tests/test_versions_c1.py -q` | 26 passed in 8.23s |
| ingest / migration / database | `test_ingest_innext_a.py test_ingest_pipeline.py test_ingest_archive.py test_schema_migration.py test_database.py` | 123 passed, 2 failed, 1 warning in 22.63s |
| archive | `test_archive.py test_archive_service.py test_archive_task.py` | 45 passed in 12.18s |

- 失败 2 例：`test_symlink_file_to_outside_root_rejected`、`test_symlink_dir_to_outside_not_recursed`，均 `OSError [WinError 1314]`（无 `SeCreateSymbolicLinkPrivilege`，软链夹具无法创建）；与 C-1 R1 Windows 基线相同的环境权限限制，**非 C-2 代码回归**。

**Windows 未覆盖（不以 Linux 结果冒充）**：`test_ui_c2_history.py`、`test_ui_app.py`、`test_ui_b5.py`、`test_ui_preview_consistency.py`、`test_d6_d_privacy_*.py`、`test_d6_d_ui_presentation.py`、`test_d5_three_paths_chain.py`，collection 即 `ModuleNotFoundError: No module named 'PySide6'`；Qt 控件 / UI 展示 / D6-D 隐私 UI / 三路径链未能在 Windows 运行，继续挂账 R-WIN-1。

### 6.3 Windows 副本状态取证（只读，未 add / commit / reset / clean）

- `git rev-parse HEAD` = `90f8e679348087db81fe356288348320206f2b51`（= 远端固定检出 SHA，detached no branch）。
- 父 SHA = `1d2798de29619b8eeb4c9bbdcf4518688db05bc0`。
- `status --short --branch` = `## HEAD (no branch)`；`status --porcelain=v1 --untracked-files=all` 为空（无未跟踪且未被忽略文件）。
- `diff --stat` 空：跟踪文件无未提交修改；`diff --cached --stat` 空：暂存区无已暂存源码修改。
- 被忽略缓存：`.pytest_cache/` 5 个文件（`.gitignore / CACHEDIR.TAG / README.md / v/cache/lastfailed / v/cache/nodeids`）；`__pycache__` 目录数 0；`dev/` 不存在。
- 结论：HEAD 与远端固定 SHA 一致，无副本内额外本地提交；跟踪文件与暂存区干净；**源码未被测试改动**；仅存在被忽略的 pytest 缓存。“源码未污染”与“存在未跟踪缓存”已区分，未删除未跟踪文件。

## 七、安全边界与未触碰项

- 仅使用隔离库、隔离资料目录与临时测试数据；未触碰约三万本正式资料。
- 未连接小蓝云盘、未恢复 S4、未触碰缤纷云；无真实上传 / 下载 / 删除 / 覆盖 / 迁移。
- 未绕过 `GrantedTaskService`；生产可信上下文未满足继续 fail-closed。
- 未修改已验收的 D5 / D6 安全机制；D6-D 隐私显示路径未新增绕过出口。
- 未引入分布式版本锁；未做版本比较 UI；`task_id` 链路透传不在本轮。

## 八、风险台账与未决项（沿用历史挂账 + 本批边界，未销账）

| 编号 | 事项 | 口径 |
|---|---|---|
| R-C1-2 | 多线程 / 分布式版本锁定未纳入 | 本批展示只读，不新增锁；继续挂账 |
| R-C1-3 | 版本行 `task_id` 在链路留空 | 本轮透传不在范围；继续挂账 |
| R-C1-4 | 版本比较 / 历史对照 UI 未做 | 本轮仅只读浏览 / 历史展示；继续挂账 |
| R-WIN-1 | Windows Qt / UI / D6-D / base 全量未跑 | 副本未装 PySide6；本轮不冒充通过；继续挂账 |
| R-A3-1 | 旧版完整词库未对齐 | 沿用，未在本批处理 |
| R-A3-2 | 别名冲突裁决未实现 | 沿用，未在本批处理 |
| R-MIG-1 | 无真实降级脚本 | 沿用，未在本批处理 |
| R-G2-1 | 百万级 FTS / 索引与候选对照 UI 未做 | 沿用，未在本批处理 |
| R1fix-R2-NOTE | 展示归一与匹配归一双出口 | 沿用，未在本批合并 |

## 九、提交链与 Raw

- 源码 / 测试笔：`90f8e679348087db81fe356288348320206f2b51`（父 `1d2798de29619b8eeb4c9bbdcf4518688db05bc0`，8 文件 +821 / −9）。
- 日志笔：`c8b08c38453ac77cd4dae5d3f2a5902e877dcd4a`（父 `90f8e679348087db81fe356288348320206f2b51`，9 文件 +108 / −0）。
- 本台账：在日志笔之后独立提交；SHA / 父 SHA / numstat 以 `git log` / `git ls-remote origin main` 为准；不自行宣布验收通过。
- Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；中文文件名路径段 `urllib.parse.quote(seg, safe="")` 分段编码。

### 9.1 源码 / 测试 Raw 核验（固定 `90f8e67`，HTTP 200，Content-Length = 下载字节 = 本地字节，SHA-256 逐一一致）

| 文件（相对 `ncm2/`） | 字节数 | SHA-256 |
|---|---:|---|
| `src/ncm2/library/models.py` | 7462 | `e4f72eaf809c98126074203ffe10d28dd7fc704fdd7884e43c8faa2fc8099200` |
| `src/ncm2/library/reader.py` | 10663 | `12b934c03d57ee41a08b67b2a50114f7a45db8dd05b4976905cc0c90cd44a065` |
| `src/ncm2/ui/app.py` | 5305 | `8ff7f94079784cb1116b2adb378c97e15ad0308b1e12c4203ce0d6aba4d260ee` |
| `src/ncm2/ui/main_window.py` | 14719 | `b61372d60dba5054aab57e1b9924718640b5f801255b185fd7d1e982d8cd336e` |
| `src/ncm2/ui/pages/detail_page.py` | 12937 | `2bf060afb5b7a910923e3790202463c78eeebff8149274dcdffd3e784df3bdeb` |
| `src/ncm2/ui/presentation.py` | 9308 | `b9a989f57eee2b72a5fa71d723faeb26149b4dbb88a17922874cb13e2a2d1917` |
| `tests/test_history_reader_c2.py` | 9926 | `365c78e3bb32757d57806693ff8ba713906d17d1564d13a8bd7b279fa3dcb2b3` |
| `tests/test_ui_c2_history.py` | 7805 | `88b83c808d36307241af4505550aa2ea5a9fa0034c7f83c081fdb071da731091` |

### 9.2 日志笔 Raw 核验（固定 `c8b08c3`，中文文件名 percent-encode；HTTP 200，CL = 下载字节 = 本地字节，SHA-256 逐一一致；Raw 可达，未使用 API Contents 回退）

| 文件（相对 `ncm2/docs/`） | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次C-2_archive_result.txt` | 402 | `a500000a8c30fb53b2bf5539f8f57a5b8642d506882772b3505c72b34b973680` |
| `stage2d-impl_D7-批次C-2_base_result.txt` | 1771 | `70b477635eaaf9b57715947bf5ca5687a484db6e5a3456903ba74273486c55b7` |
| `stage2d-impl_D7-批次C-2_c2定向_result.txt` | 473 | `8737deb1845bf1a1dbee5b04f2c1bd5280b647803384ac5915d8e584e864c230` |
| `stage2d-impl_D7-批次C-2_compile_import_result.txt` | 186 | `2714988c45b57524bf0cfacf31c0d1dafc691f2663aa9d7c43ff493a80048e37` |
| `stage2d-impl_D7-批次C-2_d6d_result.txt` | 464 | `372ac78fba3a6da247d7408d27270f0bf4fd905a15799315c71715264eb20b5c` |
| `stage2d-impl_D7-批次C-2_ingest_result.txt` | 938 | `0dde9ffc03a64ae09b7846e2246ba5e763b8bc9bfc13c944603c05bea8e26a82` |
| `stage2d-impl_D7-批次C-2_qt_result.txt` | 358 | `6de370acc53627f22081f52bbf1a92a2b9f4d0ca78db8c033729778c3d0b618d` |
| `stage2d-impl_D7-批次C-2_ui_result.txt` | 451 | `eadc0bca80717c2a309486c68885840dde13bcb13a45b13ad17a4a762a34611e` |
| `stage2d-impl_D7-批次C-2_windows_实测_result.txt` | 3725 | `e3f91266bd3cf676eaaf68550a98858c51e57bd9632ddc78ca75f00990a173f5` |

- 核验命令：Python `urllib.request` 取固定 SHA Raw URL（路径段 `urllib.parse.quote(seg, safe="")` 分段编码），记录 HTTP 状态、最终响应 URL、`Content-Length`、实际下载字节与 `hashlib.sha256`；与本地 `read_bytes` 字节数 / SHA-256 比对，全部一致。
- 台账文件自身随台账笔更新；其 Raw 以最后一笔固定 SHA 为准，不在本表列历史快照哈希，避免台账内容与其自身哈希互相漂移。

## 十、本地与远端状态

### 10.1 本批提交链（父 → 子）

| 序 | 笔类型 | 完整 SHA | 父 SHA | 文件 / numstat |
|---|---|---|---|---|
| 1 | 源码 / 测试 | `90f8e679348087db81fe356288348320206f2b51` | `1d2798de29619b8eeb4c9bbdcf4518688db05bc0` | 8 文件，+821 / −9 |
| 2 | 日志（Linux 8 + Windows 1） | `c8b08c38453ac77cd4dae5d3f2a5902e877dcd4a` | `90f8e679348087db81fe356288348320206f2b51` | 9 文件，+108 / −0 |
| 3 | 台账初版 | `e08f4879c76a57bfe20e30e10c2c85e63e2e9c20` | `c8b08c38453ac77cd4dae5d3f2a5902e877dcd4a` | 1 文件，+233 / −0 |
| 4 | 台账修订（最终收口） | 本笔（SHA / 父 SHA 以 `git log` 为准） | `e08f4879c76a57bfe20e30e10c2c85e63e2e9c20` | 1 文件，见提交后 `git show --numstat` |

- 历史 C-1 及其 R1 / R1-5 提交链保留，未回退。
- 工作区已跟踪改动清空；未跟踪项仅 `__pycache__/`、`dev/`（本地调试 / 缓存，不入库）。
- 推送后核对远端 `main` 指向最终收口台账笔。
