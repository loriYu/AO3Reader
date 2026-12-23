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

---

## 十一、C-2 R1 定向补修：归档副本真实状态只读核验

> 本章为 C-2 收口后的定向补修记录；前九、十章 C-2 历史台账与提交链保留，不覆盖、不改写。
> 本轮只修“归档副本当前真实状态未核验”这一缺口，不重做 C-2，不新增 D8，不进入 D / E / F 批次。

### 11.1 复核缺口（源码事实）

C-2 的 `HistoryReader` 仅回读数据库 `ArchiveEntryRow.status`，**未检查归档文件当前是否存在、大小是否一致、SHA-256 是否匹配，也未核对归档条目与 book / version 的关联**。页面可能把已经丢失或损坏的归档副本继续显示为“已核验”。

### 11.2 修复件与只读边界

复用现有归档目录配置、`PathGuard` 路径守卫、`HashService` 流式哈希与归档数据模型，未重复造轮子：

| 文件（相对 `ncm2/`） | 改动 | 说明 |
|---|---|---|
| `src/ncm2/library/models.py` | +31 / −0 | 新增 9 个观察态常量与 frozen dataclass `ArchiveProbeResult`（`entry / observed / recorded_status / conflict / detail / actual_size / actual_sha256`） |
| `src/ncm2/library/archive_probe.py` | +199 / −0（新建） | `ArchiveProbe(db, paths)`：`PathGuard([paths.archive])` 限定归档根 + `HashService()` 分块流式算 SHA；`probe_entries(book_id)` 逐条只读核验 |
| `src/ncm2/ui/app.py` | +5 / −1 | 装配 `ArchiveProbe(db, context.paths)` 并传入主窗 |
| `src/ncm2/ui/main_window.py` | +12 / −2 | 可选 `archive_probe` 注入；`_open_detail` 独立 try 拉取 probes，异常置 `probes=None` 且 `history_error=True`，不伪造空成功 |
| `src/ncm2/ui/pages/detail_page.py` | +73 / −6 | 归档区块优先消费 probe 结果（观察态·记录态双标注、冲突单独标注、实际大小 / 哈希回退记录值）；无 probes 时回退纯记录视图；隐私模式路径 / 指纹脱敏 |

**只读边界（严格保持，未降级）**：

- 不调用会回写状态的 `verify_book` / `reconcile_pending`；不回写 `ArchiveEntryRow.status / note`；不改动 `archive_sha256 / size / archive_path` 等历史记录。
- 不重新归档；不修复、删除、移动或覆盖归档文件；不自动把数据库旧状态改成新状态。
- 路径先经 `PathGuard` 做根边界比较并逐级扫描重解析点，拒绝路径穿越与符号链接越根；哈希按块流式读取，不全量载入内存。
- `ArchiveProbe` 不实例化 `ArchiveService`，无 `verify_book / reconcile_pending / archive / record_entry` 写回写方法（测试用例 `test_probe_does_not_invoke_writeback_service` 断言）。

### 11.3 记录态 / 观察态 / 检查失败三态区分

探针把两类状态分开表达，互不替代：

- **数据库历史记录状态 `recorded_status`**：只读回读 `ArchiveEntryRow.status`，历史留痕，不修改。
- **本次只读观察状态 `observed`**：对当前文件做存在性 / 大小 / 流式 SHA / 关联核对的结论。
- **冲突标记 `conflict`**：`recorded_status == VERIFIED` 且 `observed != OK` 时为真；此时记录称已核验、但本次观察未通过，两类状态分别保留并标注“记录与实际冲突”。

观察态枚举（`models.py`）：

| 观察态 | 含义 |
|---|---|
| `ok` | 文件存在、大小匹配、哈希匹配、关联有效，当前检查通过 |
| `missing` | 归档副本文件不存在 |
| `size_mismatch` | 实际大小与记录不一致 |
| `hash_mismatch` | 实际 SHA-256 与记录不一致（含记录哈希缺失 / 非法、副本与源哈希不一致） |
| `path_invalid` | 路径不安全、越出归档根目录、为目录或被守卫拒绝 |
| `inaccessible` | 无法访问 / 读状态或哈希读取抛异常，检查失败，不伪造通过 |
| `link_missing` | 归档与资料关联缺失（version_id 空 / book 行不存在） |
| `version_missing` | 归档关联的版本行不存在 |
| `link_conflict` | 归档归属与资料 / 版本冲突（version.book_id ≠ entry.book_id） |

只有当前文件存在、大小匹配、哈希匹配、关联有效，才展示为“当前检查通过”；记录原状态为 `VERIFIED` 但实际检查失败时，不再继续显示绿色 / 正常“已核验”。隐私模式继续隐藏路径、原始文件名与指纹。

### 11.4 新增测试清单（`tests/test_archive_probe_c2r1.py`，10 例；隔离临时目录 + 隔离 SQLite，真实临时归档文件）

| 用例 | 覆盖点 |
|---|---|
| `test_probe_ok_when_file_matches` | 文件存在、大小 / SHA 匹配 → 当前检查通过 |
| `test_probe_missing_when_file_deleted` | 删除归档文件 → 副本缺失 |
| `test_probe_hash_mismatch_when_content_changed` | 等长异字节篡改 → 哈希不一致 |
| `test_probe_size_mismatch_when_size_changed` | 改变文件大小 → 大小不一致 |
| `test_probe_path_invalid_outside_archive_root` | 路径越出允许根目录 → 拒绝访问并显示路径异常 |
| `test_probe_link_conflict_and_missing` | book_id / version_id 不匹配、关联缺失 → 关联异常 |
| `test_probe_verified_record_but_missing_flags_conflict` | 库内 `VERIFIED` 但文件已删 → 冲突标记，不显示当前通过 |
| `test_probe_inaccessible_when_hash_read_fails` | 哈希读取抛异常 → 不可访问，不伪造通过 |
| `test_probe_is_readonly_database_unchanged` | 只读检查前后数据库记录完全一致（快照比对） |
| `test_probe_does_not_invoke_writeback_service` | 检查过程不调用任何回写状态的归档服务方法 |

### 11.5 双端实测结果（实际运行，非旧日志替代）

#### 11.5.1 Linux（vm）

环境：Python 3.12.11，pytest 9.2.0，SQLAlchemy 2.1.9，PySide6 6.12.1；命令范式 `PYTHONPATH=src QT_QPA_PLATFORM=offscreen python -m pytest <files> -q`。

| 分组 | 结果 |
|---|---|
| C-2 R1 定向（probe + HistoryReader + C-1 版本回归） | 42 passed in 7.39s |
| ingest / IN-next-A / pipeline / ingest_archive / migration / database | 125 passed, 1 warning in 14.79s |
| archive 三文件 | 45 passed in 6.99s |
| 既有 UI + C-2 UI | 31 passed in 6.48s |
| D6-D 隐私 | 35 passed in 6.69s |
| 三路径链（Qt 独立进程） | 19 passed in 6.64s |
| base 全量（排除 7 个独立进程文件） | 706 passed, 1 warning in 81.53s |
| 编译 / 导入枚举 | IMPORT_OK 78 modules |

> base 排除的 7 个独立进程文件与 C-2 台账一致；禁用 `-k` 子串过滤。既有 C-1 版本回归、HistoryReader、UI 隐私与主题测试继续通过。

#### 11.5.2 Windows（隔离副本 `%TEMP%\ncm2-win-check`，固定检出 `b7daa3d`，detached HEAD，副本内不提交）

环境：Windows NT 10.0.22000.0 AMD64；Python 3.13.16（MSC v.1944 64bit）；pytest 9.2.0；SQLAlchemy 2.1.10；git 2.56.1.windows.1；**PySide6 未安装**。

| 分组 | 结果 |
|---|---|
| probe + HistoryReader + C-1 版本回归（无 Qt） | 36 passed in 5.76s |
| archive 三文件 | 45 passed in 7.24s |
| ingest / migration / database | 123 passed, 2 failed, 1 warning in 13.34s |

- 失败 2 例：`test_symlink_file_to_outside_root_rejected`、`test_symlink_dir_to_outside_not_recursed`，均 `OSError [WinError 1314]`（无 `SeCreateSymbolicLinkPrivilege`，软链夹具无法创建）；与 C-1 R1 / C-2 Windows 基线相同的环境权限限制，**非 C-2 R1 代码回归**。

**Windows 未覆盖（不以 Linux 结果冒充）**：`test_ui_c2_history.py`、`test_ui_app.py`、`test_ui_b5.py`、`test_ui_preview_consistency.py`、`test_d6_d_privacy_*.py`、`test_d6_d_ui_presentation.py`、`test_d5_three_paths_chain.py`，collection 即 `ModuleNotFoundError: No module named 'PySide6'`；Qt 控件 / UI 展示 / D6-D 隐私 UI / 三路径链未能在 Windows 运行，继续挂账 R-WIN-1。

### 11.6 Windows 隔离副本状态取证（只读，未 add / commit / reset / clean）

- 取证时间：2026-12-22 16:49:49 +08:00。
- `git rev-parse HEAD` = `b7daa3d599f23b3f3501b94d752ec2ff87185bc6`（= 远端固定检出 SHA，detached no branch）。
- 父 SHA = `84201a44f2a25856dbcc198a48b76cb5dbd67603`。
- `status --short --branch` = `## HEAD (no branch)`；`status --porcelain=v1 --untracked-files=all` 为空（无未跟踪且未被忽略文件）。
- `diff --stat` 空：跟踪文件无未提交修改；`diff --cached --stat` 空：暂存区无已暂存源码修改。
- `git log b7daa3d..HEAD` 为空：固定 SHA 之后无新提交，无副本内额外本地提交。
- 被忽略缓存：`.pytest_cache/` 5 个文件（`.gitignore / CACHEDIR.TAG / README.md / v/cache/lastfailed / v/cache/nodeids`）；`__pycache__` 目录数 0；`dev/` 不存在。
- 结论：HEAD 与远端固定 SHA 一致，无副本内额外本地提交；跟踪文件与暂存区干净；**源码未被测试改动**；仅存在被忽略的 pytest 缓存。“源码未污染”与“存在未跟踪缓存”已区分，未删除未跟踪文件。

### 11.7 提交链与 Raw 核验

| 序 | 笔类型 | 完整 SHA | 父 SHA | numstat |
|---|---|---|---|---|
| 1 | 源码 / 测试 | `b7daa3d599f23b3f3501b94d752ec2ff87185bc6` | `84201a44f2a25856dbcc198a48b76cb5dbd67603` | 6 文件，+621 / −9 |
| 2 | 日志（Linux 8 + Windows 1） | `566a9ca09241b70e1c522dc15928cfb6b5f2d582` | `b7daa3d599f23b3f3501b94d752ec2ff87185bc6` | 9 文件，+86 / −0 |
| 3 | 台账修订（本笔） | 见提交后 `git show --numstat` | `566a9ca09241b70e1c522dc15928cfb6b5f2d582` | 1 文件，见提交后 numstat |

- Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；中文文件名路径段 `urllib.parse.quote(seg, safe="")` 分段编码。
- 核验命令：Python `urllib.request` 取固定 SHA Raw URL，记录 HTTP 状态、最终响应 URL、`Content-Length`、实际下载字节与 `hashlib.sha256`；与本地 `read_bytes` 字节数 / SHA-256 比对，全部一致。

#### 11.7.1 笔 1 源码 / 测试 Raw 核验（固定 `b7daa3d`，HTTP 200，CL = 下载字节 = 本地字节，SHA-256 逐一一致）

| 文件（相对 `ncm2/`） | 字节数 | SHA-256 |
|---|---:|---|
| `src/ncm2/library/archive_probe.py` | 7690 | `11cc42f11bd8c0574b7cec217231ee13ac186f7435b29ae2ee5374bde42b9a98` |
| `src/ncm2/library/models.py` | 8579 | `879d5022042d4ad23d4a1744234a37faac7415f7706c45eab3377d28b472ad2b` |
| `src/ncm2/ui/app.py` | 5567 | `b5627f9053ca80b4da1d64e86e4c12f85057f6addf42c52bb14e04d7f8e80dbd` |
| `src/ncm2/ui/main_window.py` | 15171 | `053deb4c901db1ee6960cc63c518bb9ded0312940151b60a17befb5c06830646` |
| `src/ncm2/ui/pages/detail_page.py` | 15543 | `38e7702190f8af6aa18fff711c6e9994e11d89478d8ae72bd1045232b8e2e8fa` |
| `tests/test_archive_probe_c2r1.py` | 11724 | `4593e9b67c56984316c6853d9da2c7577a4db88ebc8b9920757c60a4922333b7` |

#### 11.7.2 笔 2 日志 Raw 核验（固定 `566a9ca`，中文文件名 percent-encode；HTTP 200，CL = 下载字节 = 本地字节，SHA-256 逐一一致；Raw 可达，未使用 API Contents 回退）

| 文件（相对 `ncm2/docs/`） | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次C-2-R1_archive_result.txt` | 99 | `d7c975c4d8522cd635c2f9207049baf99e2b984db7a92d39697bf96435a4d7e3` |
| `stage2d-impl_D7-批次C-2-R1_base_result.txt` | 1222 | `b1cc62d86f8ff901434bad99948a70ce226a2b11191240e0d9a3786064302bb2` |
| `stage2d-impl_D7-批次C-2-R1_c2定向_result.txt` | 99 | `e0d8349621d3448ccd1fc412a674bd0a989922cde4fd145d0110722e74d15b8c` |
| `stage2d-impl_D7-批次C-2-R1_compile_import_result.txt` | 21 | `95307ba1f8efcde5777648b13fdcc228a1aa5bbafd60b3fb9c92703e1d1ba3e3` |
| `stage2d-impl_D7-批次C-2-R1_d6d_result.txt` | 99 | `ccac8bb47c4af8ca7b780441604bf8fa46543f71b979e023a180999f88887c6b` |
| `stage2d-impl_D7-批次C-2-R1_ingest_result.txt` | 572 | `a3e85170c71c24ca80023f4ac0ef88328be49fa3d096decbce8118e634b211c6` |
| `stage2d-impl_D7-批次C-2-R1_qt_result.txt` | 99 | `69e36058d4b22b91c63144ec63f633c7959a11a2c47549ba1dfa8bc61f0622d8` |
| `stage2d-impl_D7-批次C-2-R1_ui_result.txt` | 99 | `44517918086366dd84147e8df8101473018b53f73a9fbc771b64c82e917e8270` |
| `stage2d-impl_D7-批次C-2-R1_windows_实测_result.txt` | 3951 | `773da6b9456390db5d96bd438af0238762949044969db0bcc6de69d8fa77dce7` |

- 台账文件自身随台账笔更新；其 Raw 以最后一笔固定 SHA 为准，不在本表列历史快照哈希，避免台账内容与其自身哈希互相漂移。

### 11.8 边界与挂账沿用

- 仅使用隔离库、隔离资料目录与临时测试数据；未触碰约三万本正式资料；未连接小蓝云盘 / S4 / 缤纷云；无真实上传 / 下载 / 删除 / 覆盖 / 迁移。
- 未绕过 `GrantedTaskService`；未修改 D5 / D6 安全机制；未引入分布式锁或版本比较 UI；未清理、未删除历史记录。
- 挂账沿用：R-C1-2、R-C1-3、R-C1-4、R-WIN-1、R-A3-1、R-A3-2、R-MIG-1、R-G2-1、R1fix-R2-NOTE；本轮不销账。

## 十二、C-2 R2 定向修复：归档探针诊断信息隐私脱敏

> 本章为 C-2 R1 收口后的展示层隐私接线记录；前十一章 C-2 / C-2 R1 历史台账与提交链保留，不覆盖、不改写。
> 本轮只修“探针诊断详情未走统一隐私出口”这一缺口，不重做 C-2 R1，不新增阶段，不进入 D / E / F 批次。

### 12.1 复核缺口（源码事实）

R1 的 `ArchiveProbe` 核验逻辑与三态模型已通过独立检查，但 `detail_page.py` 的 `_format_probe()` 中 `probe.detail` 直接 `parts.append(probe.detail)`，未调用既有 `PresentationController.error_text()` 出口。而 `archive_probe.py` 三类异常文案可能携带绝对路径：

- `archive_probe.py:94` 路径守卫异常 `f"路径复核拒绝: {exc}"`；
- `archive_probe.py:104` 状态读取异常 `f"读取文件状态失败: {exc}"`；
- `archive_probe.py:111` 哈希读取异常 `f"副本哈希读取失败: {exc}"`。

同区块的路径（`self._pres.path`）、指纹（`self._pres.fingerprint`）、备注（`self._pres.error_text`）此前已走出口，仅诊断详情 `probe.detail` 为旁路。隐私模式开启时，绝对路径可能经该诊断串在详情文字中泄露；已排查无 `setToolTip / statusTip / WhatsThis` 等其他旁路暴露路径。

### 12.2 修复件与边界

| 文件（相对 `ncm2/`） | 改动 | 说明 |
|---|---|---|
| `src/ncm2/ui/pages/detail_page.py` | +6 / −1 | `_format_probe()` 的 `probe.detail` 分支：`self._pres` 存在时经 `self._pres.error_text(probe.detail)` 脱敏；`self._pres` 为 `None` 时保留原文。其余 path / fingerprint / note 出口未动 |
| `tests/test_ui_c2_r2_privacy.py` | +265 / −0（新建） | 8 例 offscreen UI 隐私回归，断言最终展示字符串而非仅 `PresentationController` 单测返回 |

**本轮明确未改（保持 R1 状态判断与只读边界）**：

- 未改 `ArchiveProbe` 路径核验、存在性、大小、流式 SHA-256、book_id / version_id 关联核验；
- 未改 `recorded_status / observed / conflict` 状态模型；
- 未改数据库只读边界与归档文件只读边界；不回写 `ArchiveEntryRow`，不调用 `verify_book / reconcile_pending`，不重新归档、不修复 / 删除 / 移动 / 覆盖归档文件。

### 12.3 隐私出口行为

`PresentationController.error_text()`（`presentation.py:219`）既有实现，本轮仅接线、未改其逻辑：

- 隐私关闭：返回原始诊断串（空值回退 `_FALLBACK_REASON="未知原因"`），保留排查信息；
- 隐私开启：统一返回 `PRIVACY_ERROR="操作未能完成，请稍后重试"`，不含资料名称、路径、具体内容；不把原始异常串经状态栏 / tooltip / 通知旁路展示。

隐私切换重脱敏链路沿用既有装配：`MainWindow.set_privacy_mode()` → 各页 `refresh_presentation()` → `DetailPage.load_detail(...)` → `_render_history()` 重渲染，已打开的详情页随开关切换重新脱敏（由用例 `test_privacy_toggle_re_masks_open_detail` 覆盖）。

### 12.4 新增测试清单（`tests/test_ui_c2_r2_privacy.py`，8 例；offscreen `QApplication`，隔离库 + 临时目录）

| 用例 | 覆盖点 |
|---|---|
| `test_privacy_off_keeps_diagnostic` | 隐私关闭时 `probe.detail` 诊断信息仍可正常显示 |
| `test_privacy_on_hides_linux_path` | 隐私开启时 Linux 绝对路径不出现在归档详情文字 |
| `test_privacy_on_hides_windows_drive_path` | 隐私开启时 Windows 盘符路径不出现在归档详情文字 |
| `test_privacy_on_path_invalid_detail_no_path` | 路径越界错误信息不泄漏绝对路径 |
| `test_privacy_on_inaccessible_hash_detail_no_path` | 文件不可访问 / 哈希读取异常不泄漏文件路径 |
| `test_privacy_toggle_re_masks_open_detail` | 隐私开关切换后，已打开的详情页重新脱敏 |
| `test_privacy_hides_path_fingerprint_name_detail` | 路径、指纹、原始文件名、异常详情全部符合 D6-D 隐私规则 |
| `test_probe_statuses_not_regressed` | 观察态 / 记录态 / 冲突标签展示不回归 |

夹具构造 `ArchiveProbeResult` 注入 `StubProbe.probe_entries`；伪造路径常量含 Linux `/home/user/...` 与 Windows `C:\Users\123\...` 双形态，SHA 占位为 `"d"*64 / "e"*64`。

### 12.5 双端实测结果（实际运行，非旧日志替代）

#### 12.5.1 Linux（vm）

环境：Python 3.12.11，pytest 9.2.0，SQLAlchemy 2.1.9，PySide6 6.12.1；命令范式 `PYTHONPATH=src QT_QPA_PLATFORM=offscreen python -m pytest <files> -q`。

| 分组 | 结果 |
|---|---|
| R2 定向（R2 隐私 8 + R1 probe 10 + HistoryReader 8 + C-1 版本 18 + 既有 C-2 UI 6） | 50 passed in 9.26s |
| ingest / IN-next-A / pipeline / ingest_archive / migration / database | 125 passed, 1 warning in 14.97s |
| archive 三文件 | 45 passed in 7.12s |
| 既有 UI + C-2 UI | 31 passed in 6.39s |
| D6-D 隐私 | 35 passed in 6.50s |
| 三路径链（Qt 独立进程） | 19 passed in 6.91s |
| base 全量（排除 7 个独立进程文件） | 714 passed, 1 warning in 80.82s |
| 编译 / 导入枚举 | IMPORT_OK 78 modules |

> base 排除的 7 个独立进程文件与 C-2 / R1 台账一致；禁用 `-k` 子串过滤。base 714 较 R1 706 多 8，即本轮 R2 新增 8 例计入。既有 C-1 版本回归、HistoryReader、R1 探针测试、UI 隐私与主题测试继续通过。

#### 12.5.2 Windows（隔离副本 `%TEMP%\ncm2-win-check`，固定检出 `038eea4`，detached HEAD，副本内不提交）

环境：Windows NT 10.0.22000.0 AMD64；Python 3.13.16（MSC v.1944 64bit）；pytest 9.2.0；SQLAlchemy 2.1.10；git 2.56.1.windows.1；**PySide6 未安装**。

| 分组 | 结果 |
|---|---|
| probe + HistoryReader + C-1 版本回归（无 Qt） | 36 passed in 6.93s |
| archive 三文件 | 45 passed in 8.63s |
| ingest / migration / database | 123 passed, 2 failed, 1 warning in 16.05s |

- 失败 2 例：`test_symlink_file_to_outside_root_rejected`、`test_symlink_dir_to_outside_not_recursed`，均 `OSError [WinError 1314]`（无 `SeCreateSymbolicLinkPrivilege`，软链夹具无法创建）；与 C-1 R1 / C-2 / R1 Windows 基线相同的环境权限限制，**非 R2 代码回归**。

**Windows 未覆盖（不以 Linux 结果冒充）**：本轮新增 `test_ui_c2_r2_privacy.py` collection 即 `ModuleNotFoundError: No module named 'PySide6'`；既有 `test_ui_c2_history.py`、`test_ui_app.py`、`test_ui_b5.py`、`test_ui_preview_consistency.py`、`test_d6_d_privacy_*.py`、`test_d6_d_ui_presentation.py`、`test_d5_three_paths_chain.py` 同样未在 Windows 运行。R2 offscreen UI 隐私回归与 Qt 控件 / UI 展示 / D6-D 隐私 UI / 三路径链继续挂账 R-WIN-1；纯隐私辅助逻辑若无 Qt 依赖可在 Windows 补测，本轮 R2 用例均为 offscreen UI 用例，受 PySide6 缺失限制。

### 12.6 Windows 隔离副本状态取证（只读，未 add / commit / reset / clean）

- 取证时间：2026-12-22 17:13:39 +08:00。
- `git rev-parse HEAD` = `038eea4e675d16c719b36d13bacbe79ddee5141a`（= 远端固定检出 SHA，detached no branch）。
- 父 SHA = `44318d5a7eb1125c52e57f654b3f20d66bc8c1fa`。
- `status --short --branch` = `## HEAD (no branch)`；`status --porcelain=v1 --untracked-files=all` 为空（无未跟踪且未被忽略文件）。
- `diff --stat` 空：跟踪文件无未提交修改；`diff --cached --stat` 空：暂存区无已暂存源码修改。
- `git log 038eea4..HEAD` 为空：固定 SHA 之后无新提交，无副本内额外本地提交。
- 被忽略缓存：`.pytest_cache/` 5 个文件（`.gitignore / CACHEDIR.TAG / README.md / v/cache/lastfailed / v/cache/nodeids`）；`__pycache__` 目录数 0；`dev/` 不存在。
- 结论：HEAD 与远端固定 SHA 一致，无副本内额外本地提交；跟踪文件与暂存区干净；**源码未被测试改动**；仅存在被忽略的 pytest 缓存。“源码未污染”与“存在未跟踪缓存”已区分，未删除未跟踪文件。

### 12.7 提交链与 Raw 核验

| 序 | 笔类型 | 完整 SHA | 父 SHA | numstat |
|---|---|---|---|---|
| 1 | 源码 / 测试 | `038eea4e675d16c719b36d13bacbe79ddee5141a` | `44318d5a7eb1125c52e57f654b3f20d66bc8c1fa` | 2 文件，+271 / −1 |
| 2 | 日志（Linux 8 + Windows 1） | `0428a4f0084559cd394ebc4e9e513dd29db43cb2` | `038eea4e675d16c719b36d13bacbe79ddee5141a` | 9 文件，+115 / −0 |
| 3 | 台账修订（本笔） | 见提交后 `git show --numstat` | `0428a4f0084559cd394ebc4e9e513dd29db43cb2` | 1 文件，见提交后 numstat |

- Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；中文文件名路径段 `urllib.parse.quote(seg, safe="")` 分段编码。
- 核验命令：Python `urllib.request` 取固定 SHA Raw URL，记录 HTTP 状态、最终响应 URL、`Content-Length`、实际下载字节与 `hashlib.sha256`；与本地 `read_bytes` 字节数 / SHA-256 比对，全部一致。

#### 12.7.1 笔 1 源码 / 测试 Raw 核验（固定 `038eea4`，HTTP 200，CL = 下载字节 = 本地字节，SHA-256 逐一一致）

| 文件（相对 `ncm2/`） | 字节数 | SHA-256 |
|---|---:|---|
| `src/ncm2/ui/pages/detail_page.py` | 15865 | `29fb25f1952c9bc1ad8cce83f080f8d34efe1c74de07879c35a28fe2ba666bd2` |
| `tests/test_ui_c2_r2_privacy.py` | 10152 | `5f96f8f79c0109b52cfc20888de1caffb80d86a6f35cb2acde027ed05eaa849a` |

#### 12.7.2 笔 2 日志 Raw 核验（固定 `0428a4f`，中文文件名 percent-encode；HTTP 200，CL = 下载字节 = 本地字节，SHA-256 逐一一致；Raw 可达，未使用 API Contents 回退）

| 文件（相对 `ncm2/docs/`） | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次C-2-R2_archive_result.txt` | 448 | `dff3876138b51ac0979617ea082bd3eabda397c02d31717ff3ea367735be4bf2` |
| `stage2d-impl_D7-批次C-2-R2_base_result.txt` | 773 | `d6bebd0cafa5395e0c426aca35b85669edd6c51f91c373106659145e867ccf4f` |
| `stage2d-impl_D7-批次C-2-R2_c2定向_result.txt` | 625 | `0ec858a5b31518f3577132ecfc861c6088148ebda6d0aa36e2149b3fdecf7643` |
| `stage2d-impl_D7-批次C-2-R2_compile_import_result.txt` | 217 | `e3e53ab506f1cdf72eee81c9863c6738685201a67c10c2b014b3f8217408f668` |
| `stage2d-impl_D7-批次C-2-R2_d6d_result.txt` | 487 | `27763939ea3aee9c80b144133afa79344552f6cf9a4044c93339b50c4327ef1f` |
| `stage2d-impl_D7-批次C-2-R2_ingest_result.txt` | 728 | `20808fb507171f4b91066c60a236280efe9f183994b35b302039d3a2aed2c36e` |
| `stage2d-impl_D7-批次C-2-R2_qt_result.txt` | 434 | `b9754af6d29c28285ea42e95bac0ef57bf3a7b9a4a7b45ac8e455b66d7323a5a` |
| `stage2d-impl_D7-批次C-2-R2_ui_result.txt` | 481 | `d4d47fb33aba8ebdf0b1a6721d7d9e83ffc157b300f5ec33e7d13362c4df1980` |
| `stage2d-impl_D7-批次C-2-R2_windows_实测_result.txt` | 4004 | `dd40c32d8493bca0df6158a98b87204b13e785d7658e355ab2d5284d8abb4e8e` |

- 台账文件自身随台账笔更新；其 Raw 以最后一笔固定 SHA 为准，不在本表列历史快照哈希，避免台账内容与其自身哈希互相漂移。

### 12.8 边界与挂账沿用

- 仅使用隔离库、隔离资料目录与临时测试数据；未触碰约三万本正式资料；未连接小蓝云盘 / S4 / 缤纷云；无真实上传 / 下载 / 删除 / 覆盖 / 迁移。
- 未绕过 `GrantedTaskService`；未修改 D5 / D6 安全机制，本轮仅修复 C-2 展示层对既有 D6-D 隐私出口的接线；未引入分布式锁或版本比较 UI；未清理、未删除历史记录。
- 挂账沿用：R-C1-2、R-C1-3、R-C1-4、R-WIN-1、R-A3-1、R-A3-2、R-MIG-1、R-G2-1、R1fix-R2-NOTE；本轮不销账。

## 十三、D7 批次 D：模式权限闸门生产接入（第一轮实施）

> 状态：隔离库实施完成，待 ChatGPT 独立复核；未经独立验收不视为批次 D 通过，不进入 E1。

### 13.1 本轮目标与复用边界

- 目标：把已验收的 D5/D6 安全机制接入真实生产装配链，使办公 / 居家模式、任务来源、授权范围、高风险确认共同形成可验证的生产权限闸门。
- 复用不重建：ModeRegistry（模式状态 + 版本栅栏 + 共享锁）、GrantService（签发 / 核验 / 占用 / 消费 / 恢复）、GrantedTaskService（唯一可信提交入口）、PolicyGate（准入矩阵）、ProtectedOperationEntry（执行层唯一调用面）、AuditService（三档审计）、ConfirmService（高风险一次性凭证）、ModeSwitchService（分类 + 失效 + 留痕）、RecoveryRecheckService（三档重检）均为既有验收件，本轮只做生产接线，未改其判定规则。
- 未重做：D5/D6 已验收机制的内部规则；未进入 E1–E4 / F 云端工作流；入库新对象授权快照模型未定型，import handler 继续 fail-closed（D5 挂账①子项）。

### 13.2 生产装配链（源码事实，`ui/app.py` `Ncm2Application`）

装配顺序：

1. `attach_database()`；
2. `attach_grant_service(db)`（启动恢复先于开放）；
3. `attach_mode_registry()`（唯一可信模式 / 授权 / 代际来源，初始 office / rw / available=True）；
4. `attach_audit_service(db)`（执行前意图三档持久化）；
5. `attach_confirm_service(db)`（高风险凭证服务，绑定审计）；
6. `attach_policy_gate()`（Provider 绑定注册表）；
7. `attach_protected_entry(db)`（注入 registry / audit / confirm / grant_service；生产形态缺 registry / audit / grant 任一即装配期 RuntimeError fail-closed）；
8. `LibraryWriter` / `ArchiveService` / `TaskRepository` / `TaskScheduler`；
9. `GrantedTaskService(repo, grant_service, scheduler, mode_registry=registry, isolated_test=False)`；
10. `ModeSwitchService(registry, repo, grant_service, audit)`、`RecoveryRecheckService(audit)`；
11. `MainWindow(..., policy_gate=gate, mode_switch=...)`；
12. `TaskRecovery.reconcile_on_start()` → `RecoveryRecheckService.reconcile_unfinished()` → `restore_pending()` → `scheduler.start()`。

共享关系（装配烟雾核验，`test_assembly_shares_single_registry`）：entry._mode_registry / gate._provider / grant_tasks._mode_registry 为同一注册表实例；entry._audit_service 为同一审计实例；entry._confirm_service 已装配；entry.legacy_chain_allowed=False；grant_tasks._isolated_test=False。

### 13.3 缺口与修复件（D-1 ～ D-4）

| 编号 | 缺口（改动前源码事实） | 修复位置 | 接线口径 |
|---|---|---|---|
| D-1 | `SecurityContext` 固定 `local/rw` 内存快照，非真实运行状态；调用方可传模式 | `security/sec_context.py`；`context.py`；`tasks/grant_task_service.py` | 上下文绑定唯一注册表，`current()/snapshot()` 取注册表快照（含 mode_version）；编排服务生产形态模式只取注册表快照，忽略调用方伪造 mode；上下文缺失 / 不可用 / 异常 fail-closed |
| D-2 | 闸门未装配、未注入 Provider；执行入口未注入 registry / audit / confirm；UI 提交前无准入 | `context.py`；`ui/app.py`；`ui/main_window.py` | 槽位 mode_registry / audit_service / confirm_service / policy_gate；闸门 Provider=注册表；入口注入三服务；`_admit()` 提交前准入，拒绝即不登记、不入队；生产 legacy 链关闭 |
| D-3 | 办公 / 居家规则未在生产装配生效 | 复用既有矩阵，闸门 Provider=注册表后生效 | office 本地允许、云端默认拒绝；例外仅 CLOUD_UPLOAD + SINGLE/SELECTED + 明细非空 + 上限 20；home 仍过统一授权服务；居家不绕过授权 / 审计 / 确认 |
| D-4 | 切换失效 / 恢复重检服务未在启动链接线 | `ui/app.py` | ModeSwitchService 装配；切换失效旧 ISSUED；RecoveryRecheckService 启动重检，三档不重放副作用；不确定保持拒绝 |

生产 fail-closed 检查顺序（`context.attach_protected_entry`）：grant_service → registry → audit；任一缺失即装配期拒绝，不退回固定 local/rw 快照或无审计兜底形态。

### 13.4 新增测试清单（`tests/test_d7_batch_d_production_gate.py`，18 例；纯 Python，无 PySide6 导入）

夹具 `prod` 按生产装配顺序经 `AppContext` 装配（复刻 `Ncm2Application` 顺序），断言真实装配路径对象关系，不手搓独立类代替装配。

| # | 用例 | 对应任务书要求 |
|---|---|---|
| 1 | test_assembly_shares_single_registry | ① 正常生产上下文读取；共享同一可信来源 |
| 2 | test_production_assembly_is_not_isolated | 生产形态标识，旧链关闭 |
| 3 | test_production_assembly_requires_registry | ④ 上下文缺失 / 来源不可信拒绝（装配期） |
| 4 | test_production_assembly_requires_audit | ⑬ 审计不可用阻断（装配期要求） |
| 5 | test_context_unavailable_blocks_write_decision | ② 上下文缺失拒绝写入 |
| 6 | test_unknown_mode_is_rejected_not_fallback_home | ③ 来源不可信 / 非法模式拒绝，不回落居家 |
| 7 | test_ro_authorization_blocks_write | 只读授权等级门槛拒绝 |
| 8 | test_office_local_write_admitted | ⑤ 办公本地写入授权路径 |
| 9 | test_office_cloud_upload_default_denied | ⑥ 办公云端默认拒绝 |
| 10 | test_office_exception_binding_validated | ⑦ 例外对象 / 动作 / 范围 / 明细数量校验 |
| 11 | test_home_still_requires_persisted_grant | ⑧ 居家仍过统一授权服务，闸门放行 ≠ 执行层放行 |
| 12 | test_high_risk_requires_confirmation | ⑨ 高风险二次确认，无凭证拒绝 |
| 13 | test_switch_invalidates_old_grant | ⑩ 切换后旧授权失效（模式 / 代际不符，转 expired） |
| 14 | test_recovery_recheck_wired_and_idempotent | ⑫ 崩溃恢复重检接线且幂等 |
| 15 | test_audit_failure_blocks_production_write | ⑬ 审计三档不可用阻断，零落盘 |
| 16 | test_import_handler_production_fail_closed | ⑭ 入库写入口生产 fail-closed |
| 17 | test_writer_production_legacy_disabled | ⑭ 元数据写编排无生产直写绕过 |
| 18 | test_production_grant_task_requires_trusted_source | ④ 生产编排缺可信来源，确认签发 fail-closed |

既有底层覆盖（不重复造测试）：闸门矩阵 / 例外 / ro-rw 门槛见 `test_policy_gate.py`；审计缺失阻断 / 凭证防重放 / 版本并发竞争见 `test_d6_entry_audit_gate.py`、`test_d6_c_workflow_version.py`、`test_d6_mode_switch.py`。

### 13.5 双端实测结果（实际运行，非旧日志替代）

#### 13.5.1 Linux（vm）

- 环境：Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`。
- 编译 / 导入：py_compile 6 文件 OK；关键模块导入 OK（日志 compile_import）。
- 定向回归（D 新生产测试 + D5 授权链 + D6 模式 / 版本 / 确认 / 审计 + 闸门 + 入口 / 写入 / 归档 + 启动装配）：**281 passed**（日志 directed）。
- base 全量（排除 7 个独立进程文件）：**732 passed, 1 warning**；7 个独立进程文件单独分组：**79 passed**（日志 base）。
- 警告：`test_ingest_archive.py` 重复条目名 zipfile UserWarning（既有夹具），非本轮回归。

#### 13.5.2 Windows（隔离副本 `%TEMP%\ncm2-win-check`，2026-12-23 上线后补跑，实际执行）

- 环境：Windows AMD64（PowerShell 7.6.4）；Python 3.13.16；pytest 9.2.0；SQLAlchemy 2.1.10；git 2.56.1；**PySide6 未安装**。副本快进到 `89bafd6`（与 origin/main 一致）。
- 定向组（probe / reader / C-1 版本 / 归档 / 授权链 / 闸门 / 版本代际 / 确认 / 模式切换 + D 新生产测试，14 文件）：**301 passed**（34.80s，0 failed）；其中 D 新生产形态 18 例在 Windows 全部通过。
- 全量（排除 9 个收集期即失败的 Qt 文件）：**14 failed, 703 passed, 1 skipped, 1 warning**（74.21s）。失败 / 跳过按根因分类，均为平台或环境限制，非本轮 D 接线引入的功能缺陷：
  - **PySide6 未装 · UI 链未覆盖（C1+C2，共 14 例）**：收集期 ERROR 9 文件（`test_d5_three_paths_chain`、`test_d6_d_privacy_leak_closure`、`test_d6_d_privacy_platform_search`、`test_d6_d_ui_presentation`、`test_ui_app`、`test_ui_b5`、`test_ui_c2_history`、`test_ui_c2_r2_privacy`、`test_ui_preview_consistency`）；运行期经 `main → ncm2.ui.app` 链失败 5 例（`test_context::test_entrypoint_builds_isolated_app`、`test_grant_startup_resilience::test_recovery_failure_preserves_original_error…`、`test_zzz_grant_startup_wiring` 三例）。以 Linux offscreen 实测为准，Windows 标注未覆盖。
  - **audit journal 目录项持久化平台限制（C3，7 例，`test_d6_audit_service.py`）**：Windows 上 `os.open(目录, O_RDONLY)` 抛 PermissionError [Errno 13]，目录句柄不可开，journal 兜底判 `unavailable`、`persisted=False`；fail-closed 语义被遵守，但 journal 落盘成功路径未在 Windows 验证。本轮未改 D6 已验收的 `audit_service` 规避。
  - **软链创建特权限制（C4，WinError 1314）**：`test_ingest_pipeline` 软链 file/dir 2 failed；`test_path_guard.py:81` 主动 skip 1 例。沿用既有 R-A3 / R-MIG 基线。
  - 警告：`test_ingest_archive.py` 重复条目名 zipfile UserWarning（既有夹具）。
- 完整命令、清单与根因取证见 Windows 日志 `stage2d-impl_D7-批次D_windows_实测_result.txt`。

### 13.6 提交链与 Raw 核验

| 序 | 笔类型 | 完整 SHA | 父 SHA | numstat |
|---|---|---|---|---|
| 1 | 源码 / 测试 | `5560ed97c431bf65eb096aaf5e3fb5f73b2df6d1` | `f26c2606fd0b6a580442d298203dcda3ab2e153a` | 6 文件，+563 / −23 |
| 2 | 日志（Linux 3 + Windows 1 离线记录） | `285e02f433df11146c022ec01b21145cd32effe0` | `5560ed97c431bf65eb096aaf5e3fb5f73b2df6d1` | 4 文件，+86 / −0 |
| 3 | 台账修订（D 批次十三章） | `89bafd611145bddbb2849b06e669fdc03a13710d` | `285e02f433df11146c022ec01b21145cd32effe0` | 1 文件，+122 / −0 |
| 4 | Windows 上线补跑日志回填 | `cdd2926cbdf4eb558f1217b0e6ba8caf8cc1e43b` | `89bafd611145bddbb2849b06e669fdc03a13710d` | 1 文件，+80 / −32 |
| 5 | 台账补证（本笔，Windows 实测回填） | 见提交后 `git show --numstat` | `cdd2926cbdf4eb558f1217b0e6ba8caf8cc1e43b` | 1 文件，见提交后 numstat |

Raw 基址与核验命令同 12.7：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；中文文件名路径段 `urllib.parse.quote(seg, safe="")` 分段编码；记录 HTTP 状态、最终 URL、Content-Length、实际下载字节与 `hashlib.sha256`，与本地字节 / 哈希逐一比对。

#### 13.6.1 笔1 源码 / 测试 Raw 核验（固定 `5560ed9`，HTTP 200，CL = 下载字节 = 本地字节，SHA-256 逐一一致）

| 文件（相对 `ncm2/`） | 字节数 | SHA-256 |
|---|---:|---|
| `src/ncm2/context.py` | 10405 | `624e6065b8f8f93c0f0b3d4a7c8d07569849aa1e77f85d120296ea357cb0ae2a` |
| `src/ncm2/security/sec_context.py` | 7011 | `bb5dd2137a0c5e7a298293794c6f87c1e54a4b13520cc68141e4e4b7e3226e67` |
| `src/ncm2/tasks/grant_task_service.py` | 10500 | `5a220a8d1657cc09ae3328873e6f31f5861fbbd32786aa878466654d4f070817` |
| `src/ncm2/ui/app.py` | 6768 | `5fe0ef3bfb75a8910582a93b08ca2bf826205b93a7f9884b0fdd9109e74f202e` |
| `src/ncm2/ui/main_window.py` | 16607 | `4d0b2091fd684e10929368e4bb6daa342e7ca0b4a116b64f4f7732a2020fb50b` |
| `tests/test_d7_batch_d_production_gate.py` | 15828 | `e18e9729e0c12125c42bec969ab2842bdfd441d8fd37aceefea910f341761f17` |

#### 13.6.2 笔2 日志 Raw 核验（固定 `285e02f`，中文文件名 percent-encode；HTTP 200，CL = 下载字节 = 本地字节，SHA-256 逐一一致；Raw 可达，未使用 API Contents 回退）

| 文件（相对 `ncm2/docs/`） | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次D_compile_import_result.txt` | 387 | `5883a529d7e54007ee62ab855bf6966455f35939204eded7d9b22a9470114e5f` |
| `stage2d-impl_D7-批次D_directed_result.txt` | 717 | `dcd35edf1552c2c0159291e0c04b45de62446632bfb065cfc446565fd064438b` |
| `stage2d-impl_D7-批次D_base_result.txt` | 2127 | `a6fd40cb430920017a8b1fd67161debb9b15bcbf51016b20c577c9501f4f8231` |
| `stage2d-impl_D7-批次D_windows_实测_result.txt` | 2982 | `212000fdc0ba7b47371f6ae095ddff35751f7119eaf7b4dbd32311fc59660e39` |

> 注：上表 Windows 日志哈希为笔2 `285e02f` 时点的离线记录快照；该文件在笔4 被上线补跑结果替换，新快照见 13.6.3。

#### 13.6.3 笔4 Windows 日志回填 Raw 核验（固定 `cdd2926`，中文文件名 percent-encode；HTTP 200，CL = 下载字节 = 本地字节，SHA-256 一致）

| 文件（相对 `ncm2/docs/`） | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次D_windows_实测_result.txt` | 6781 | `512eca0cdb440509e50e55a87645166a3a6796fd30d8e5d74c0aa5fccbccdb97` |

- 台账文件自身随台账笔更新；其 Raw 以最后一笔固定 SHA 为准，不在本表列历史快照哈希，避免台账内容与其自身哈希互相漂移。

### 13.7 边界与挂账沿用

- 仅使用隔离库、隔离目录与临时测试数据；未触碰约三万本正式资料；未连接小蓝云盘 / S4 / 缤纷云；无真实上传 / 下载 / 删除 / 覆盖 / 迁移。
- 未绕过 `GrantedTaskService`；未修改 D5 / D6 已验收安全机制来规避问题；生产 fail-closed 未改为默认放行；测试专用上下文未当作生产可信上下文。
- 未销账 D5 十项挂账其他项；入库新对象授权快照模型未定型，import handler 继续 fail-closed。
- 未覆盖 / 未决：Windows 非 UI 组已于 2026-12-23 补跑（定向 301、全量 703 passed）；Windows 仍未覆盖 —— 全部 PySide6 · UI 组（收集 9 + 运行期 5，R-WIN-1）、audit journal 目录项持久化（目录句柄 Errno 13，C3）、软链逃逸夹具（WinError 1314，C4）；模式持久化 / 多端授权同步归后续阶段；办公 / 居家切换 UI 控件本轮未新增（服务层已接线，切换经 ModeSwitchService）；百万级 FTS / 索引（R-G2-1）等历史挂账沿用。
- 状态：待 ChatGPT 独立读取源码 / 测试 / 日志 / 台账 / 提交链复核；未经独立验收不宣布批次 D 通过，不进入 E1。

## 十四、D7 批次 D · R2 定向修复：生产可信模式上下文（D-1）

> 状态：隔离库实施完成，待 ChatGPT 独立复核；未经独立验收不视为批次 D 通过，不进入 E1。
> 本轮只修 D-1（生产统一可信模式上下文来源）；不重做已完成的 D-2 闸门接线、D-3 模式规则、D-4 切换 / 恢复服务；不修改 D5/D6 已验收机制。

### 14.1 R1 复核阻断缺口（源码事实，改动前）

R1 独立复核暂不通过，阻断点经源码核实为：

- `ModeRegistry` 为进程内存实现，无持久化读取；`context.attach_mode_registry()` 每次新建内存注册表并以硬编码 `office / rw`、`available=True` 初始化（改动前 `context.py`）。
- `Ncm2Application` 装配时无参调用 `attach_mode_registry()`，无条件使用默认 office/rw；多个组件共享同一内存注册表，不能证明生产模式来自可信、连续的真实状态。
- `mode_registry.py` 顶部标注“隔离环境内存实现、生产统一上下文提供者仍挂账”；`sec_context.py` 顶部说明与实际生产接线状态不一致。
- 启动时既不读取权威状态来源，也无缺失 / 损坏 / 不可读 / 版本不一致时的 fail-closed 路径。

### 14.2 修复件与生产装配链（源码事实）

复用既有验收件，未改其判定规则：`PolicyGate`（准入矩阵）、`GrantService`（签发 / 核验 / 占用 / 消费）、`GrantedTaskService`（唯一可信提交入口）、`ProtectedOperationEntry`（执行层唯一调用面）、`AuditService`、`ConfirmService`、`ModeSwitchService`、`RecoveryRecheckService` 规则不变。

新增 / 改动件：

| 文件 | 改动 | 关键行号 |
|---|---|---|
| `src/ncm2/library/orm.py` | 新增单行表 `mode_state`（主键 `key="current"`；`mode` / `authorization` / `mode_version` / `updated_at`） | ORM 模型 `ModeStateRow` |
| `src/ncm2/security/mode_state_store.py`（新） | `ModeStateStore`：`load()` / `persist()` + `_validate`；缺失返回 `None`，非法模式 / 非法授权 / 负代际 / 代际非整数 / 不可读 / 落盘失败抛 `SecurityContextUnavailableError` | `load` 65–79；`persist` 81–103；`_validate` 38–56 |
| `src/ncm2/security/mode_registry.py` | 构造签名向后兼容；新增 `from_store(store)` 工厂；注册表持有 `store` / `mode_version`；`switch_to` 先落盘后写内存 | `__init__` 64–81；`from_store` 84–97；`switch_to` 139–164 |
| `src/ncm2/context.py` | `attach_mode_registry(mode, authorization, *, available, database, isolated_test)`：生产形态从 `database` 接 `ModeStateStore` → `ModeRegistry.from_store`；未传权威后端且非隔离 → 装配期 `RuntimeError("权威模式状态来源…")`；`isolated_test=True` 才走隔离内存形态 | `attach_mode_registry` 134–160；生产缺后端 156–157 |
| `src/ncm2/security/sec_context.py` | 顶部说明更新为 D-1 落地口径：绑定注册表后 `current()/snapshot()` 取注册表快照；本地单进程已落地，跨端 / 多端仍挂账 | 模块文档串 |
| `src/ncm2/security/context_provider.py` | 模块口径注明 `LocalModeProvider` 仅隔离内存，生产持久化见 `mode_state_store.py` | 模块文档串 |
| `src/ncm2/ui/app.py` | 生产装配传 `database=db`：`attach_mode_registry(database=db)` | `app.py:56` |

生产装配顺序（在十三章链路上替换注册表来源）：`attach_database()` → `attach_grant_service(db)` → `attach_mode_registry(database=db)`（本地权威持久化后端）→ `attach_audit_service(db)` → `attach_confirm_service(db)` → `attach_policy_gate()` → `attach_protected_entry(db)` → … → `GrantedTaskService(..., mode_registry=registry, isolated_test=False)` → `ModeSwitchService` / `RecoveryRecheckService`。

### 14.3 fail-closed 口径与切换 / 失效语义

- **来源缺失**：`store.load()` 无记录返回 `None`，`from_store` 构造保守不可用态 `available=False` / `mode=""` / `authorization=ro` / `mode_version=0`；不写宽松默认记录，不回落 office/rw、home/rw。
- **损坏 / 不可读**：非法模式、非法授权等级、负代际、代际非整数（含 `bool`）、DB session 异常均抛 `SecurityContextUnavailableError`；生产装配未传权威后端抛 `RuntimeError`，不构造可放行注册表。
- **切换原子性**（`mode_registry.py:151–162`）：持锁 → 计算 `new_version = mode_version + 1` → **先 `store.persist` 成功** → 再更新内存 `mode_version / mode / authorization` 并置 `available=True`；persist 失败抛错，下方内存写入不执行，旧模式 / 旧版本快照保持，不出现新旧错配。
- **旧授权失效**：切换经 `ModeSwitchService.switch_to` → `registry.switch_to` → 分类双向处理 → `grant_service.expire` 失效旧 ISSUED；verify/consume 经 `_check_mode_snapshot` 比对模式与代际，不符抛 `GrantModeMismatchError` 并受控置 expired。
- **伪造不可覆盖**：`SecurityContext` 绑定注册表后 `current()/snapshot()` 只取注册表快照；编排服务生产形态忽略调用方传入的 `requested_mode`，固化到授权记录的可信模式取注册表值。
- **隔离路径显式隔离**：隔离内存形态仅在 `isolated_test=True` 下可用；生产形态缺权威后端装配期拒绝，隔离形态不构成生产回退路径。

### 14.4 新增测试清单（`tests/test_d7_batch_d_r2_trusted_mode.py`，13 例；纯 Python + SQLite，无 PySide6 导入）

夹具 `_assemble(root)` 按生产装配顺序复刻 `Ncm2Application`（隔离库 / `tmp_path`），断言真实装配路径对象关系，不手搓独立类代替生产启动。

| # | 用例 | 断言对象 |
|---|---|---|
| 1 | `test_first_startup_missing_source_blocks_protected_write` | 首次缺失：`available=False` / `mode=""` / `authorization=ro`；闸门 `CONTEXT_UNAVAILABLE` 拒绝；编排签发抛 `GrantTaskError`，不落 ISSUED |
| 2 | `test_restart_recovers_authoritative_state` | 同库重新装配（模拟重启）恢复 home/rw/version=1；新旧实例不同但同源；`store.load()` 一致 |
| 3 | `test_caller_fabricated_mode_cannot_override` | 伪造 context/编排传入 OFFICE 被忽略；快照与授权记录固化模式仍取注册表 HOME |
| 4–7 | `test_corrupted_state_fails_closed`（参数化 4 例） | 非法模式 `local` / 非法授权 `admin` / 负代际 `-1` / 代际非整数 `"x"`：装配抛 `SecurityContextUnavailableError` |
| 8 | `test_unreadable_state_fails_closed` | DB 不可读（session 抛错占位库）：`store.load()` 抛不可用错误，不构造可放行注册表 |
| 9 | `test_switch_persists_atomically` | 两次切换内存快照与权威落盘一致，代际 1→2 连续 |
| 10 | `test_switch_failure_keeps_old_snapshot` | 落盘失败（注入失败后端）抛错且保持旧 office/rw/version=1，不错配 |
| 11 | `test_old_grant_invalidated_after_switch` | 切换前签发授权切换后 verify 抛 `GrantModeMismatchError`，记录置 expired |
| 12 | `test_all_components_share_single_authoritative_registry` | entry / gate / grant_tasks / `entry._context` 同一注册表实例，读取同一快照 |
| 13 | `test_isolated_path_is_explicit_not_fallback` | 生产缺后端装配抛 `RuntimeError("权威模式状态来源…")`；隔离形态须显式 `isolated_test=True` |

既有底层覆盖沿用：闸门矩阵 / 例外 / ro-rw 门槛见 `test_policy_gate.py`；审计缺失阻断 / 凭证防重放 / 版本并发竞争见 `test_d6_entry_audit_gate.py`、`test_d6_c_workflow_version.py`、`test_d6_mode_switch.py`；D 生产形态 18 例见 `test_d7_batch_d_production_gate.py`（本轮夹具适配 `isolated_test=True`）。

### 14.5 双端实测结果（实际运行，非旧日志替代）

#### 14.5.1 Linux（vm）

- 环境：Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`。
- 编译 / 导入：py_compile 9 文件 OK；服务层关键模块导入 OK（日志 `_R2_compile_import_result.txt`）。
- 定向回归：**368 passed**（38.19s；日志 `_R2_directed_result.txt`）。
- base 全量（排除 7 个独立进程文件）：**745 passed, 1 warning**；7 个独立进程文件单独分组：**79 passed**（日志 `_R2_base_result.txt`）。
- 警告：`test_ingest_archive.py` 重复条目名 zipfile UserWarning（既有夹具），非本轮回归。

#### 14.5.2 Windows（隔离副本 `%TEMP%\ncm2-win-check`，固定检出 `a50a7da`，detached HEAD，副本内不提交；实际执行）

- 环境：Windows AMD64（PowerShell 7.6.4）；Python 3.13.16 (MSC v.1944 64bit)；pytest 9.2.0；SQLAlchemy 2.1.10；git 2.56.1；**PySide6 未安装**。取证时间 2026-12-23 08:59:34 +08:00。
- 编译 / 导入：py_compile 9 文件 OK；服务层 6 模块导入 OK；`app.py` 运行期导入被 PySide6 阻断（`ModuleNotFoundError`，`app.py:16`），UI 链未覆盖。
- 定向组（R2 可信模式 + D 生产闸门 + D6 模式 / 版本 / 确认 / 审计 + 闸门 + 入口 / 写入 + 授权服务，15 文件）：**314 passed in 37.84s**（0 failed）= R1 基线 301 + R2 新增 13；R2 13 例在 Windows 全部通过。
- 全量（排除 9 个收集期即失败的 Qt 文件）：**14 failed, 716 passed, 1 skipped, 1 warning in 78.67s**。对比 R1 Windows 基线 14 failed / 703 passed / 1 skipped / 1 warning：passed 净增 13（R2 新增），失败 / 跳过 / 警告数量与分类一致，未见本轮新增回归。
- 失败 / 跳过分类（沿用 R1 基线，本轮不销账）：
  - **C1+C2 · PySide6 未装 UI 未覆盖**：收集期 ERROR 9 文件；运行期经 `main → ncm2.ui.app` 链失败 5 例（`test_context::test_entrypoint_builds_isolated_app`、`test_grant_startup_resilience::test_recovery_failure_preserves_original_error…`、`test_zzz_grant_startup_wiring` 三例）。以 Linux offscreen 实测为准，Windows 标注未覆盖。
  - **C3 · audit journal 目录项持久化平台限制 7 例**（`test_d6_audit_service.py`）：Windows `os.open(目录, O_RDONLY)` 抛 PermissionError [Errno 13]，journal 兜底判 `unavailable` / `persisted=False`；fail-closed 语义被遵守，落盘成功路径未在 Windows 验证。未改 D6 已验收 `audit_service`。
  - **C4 · 软链特权限制（WinError 1314）**：`test_ingest_pipeline` 软链 file/dir 2 failed；`test_path_guard.py:81` 主动 skip 1 例。沿用既有 R-A3 / R-MIG 基线。
  - 警告：`test_ingest_archive.py` 重复条目名 zipfile UserWarning（既有夹具）。
- 完整命令、清单与根因取证见 Windows 日志 `stage2d-impl_D7-批次D_R2_windows_实测_result.txt`。

### 14.6 提交链与 Raw 核验

| 序 | 笔类型 | 完整 SHA | 父 SHA | numstat |
|---|---|---|---|---|
| 1 | 源码 / 测试 | `f2e94764f63cd9d495c555a5eb4a2f955b41a4a4` | `7be96e2933ad81a38221ba69719a0427450dfe3d` | 9 文件，+568 / −35 |
| 2 | Linux 日志（3 份） | `a50a7da0026130c6d24f56a3c4178a9737810a2a` | `f2e94764f63cd9d495c555a5eb4a2f955b41a4a4` | 3 文件，+53 / −0 |
| 3 | Windows 日志（1 份） | `f8d3b60f019cca9e152c2780db2f4cb6e8cfc6e9` | `a50a7da0026130c6d24f56a3c4178a9737810a2a` | 1 文件，+122 / −0 |
| 4 | 台账（十四章，本笔） | 见提交后 `git show --numstat` | `f8d3b60f019cca9e152c2780db2f4cb6e8cfc6e9` | 1 文件，见提交后 numstat |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；中文文件名路径段 `urllib.parse.quote(seg, safe="")` 分段编码；记录 HTTP 状态、Content-Length、实际下载字节与 `hashlib.sha256`，与本地字节 / 哈希逐一比对。下列各笔固定 SHA 核验均为 HTTP 200，Content-Length = 下载字节 = 本地字节，下载 SHA-256 = 本地 SHA-256。

#### 14.6.1 笔1 源码 / 测试 Raw 核验（固定 `f2e9476`，相对 `ncm2/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `src/ncm2/context.py` | 11375 | `d785bd23ff842a1939b399ef2fe71777ffa58bfe82882f1d0c69a9ed8d36e673` |
| `src/ncm2/library/orm.py` | 23981 | `e4547033cd9b0c3784939b8d88f96de6c5cc477f6550cfb9d53c8cbc7b287525` |
| `src/ncm2/security/context_provider.py` | 6144 | `6bf3cc1a39f192f3f59f148680364e8553cf3c6eae6c4e4bbcea11c9eec8bde7` |
| `src/ncm2/security/mode_registry.py` | 7372 | `8ec2f2e94d453bb41f1eb23e510dd3fb1cb90807e4c2357ff0b79384e510280c` |
| `src/ncm2/security/mode_state_store.py` | 4388 | `b48ac8dbcbb71d243177736f03e496035053041edfa5a488e718a58f3625d562` |
| `src/ncm2/security/sec_context.py` | 7097 | `a7ebf2a5a81a22150b1938e3bc55933b192f2f102f0ae1cda6777189e0f786b6` |
| `src/ncm2/ui/app.py` | 6863 | `e2064f7bafff5016b7b4440b54bbdb67357fa74cca6c9d5fa56470f468099411` |
| `tests/test_d7_batch_d_production_gate.py` | 15888 | `cc8715a984dcf13d09e2c4b085bd6e6005c66bfb1ef0a4ef56763847f5bc3811` |
| `tests/test_d7_batch_d_r2_trusted_mode.py` | 14067 | `67f85e0646078c1c29e7f01f18f92b4c908e7843e2212915fe252844facfe260` |

#### 14.6.2 笔2 Linux 日志 Raw 核验（固定 `a50a7da`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次D_R2_compile_import_result.txt` | 457 | `d07c6c4148b1e19441aac633d025a7c2d43d591165dde9979cdf66c4551b72c4` |
| `stage2d-impl_D7-批次D_R2_directed_result.txt` | 951 | `8e60633908a5449a69707785f2756781a87c3e75bc584abeed7a2d55dd10bc7b` |
| `stage2d-impl_D7-批次D_R2_base_result.txt` | 2162 | `9b17f1cf5b8519d8d547ed1b69f7628bfb6369ce8b527875f92a3af87a462086` |

#### 14.6.3 笔3 Windows 日志 Raw 核验（固定 `f8d3b60`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次D_R2_windows_实测_result.txt` | 9596 | `e6a5c2bcdf77e2b23e10feae2f92ad62794d895c16e85fde97729d6a71cb18bf` |

> 台账文件自身随台账笔更新；其 Raw 以最后一笔固定 SHA 为准，不在本表列历史快照哈希，避免台账内容与其自身哈希互相漂移。

### 14.7 边界与挂账沿用

- 仅使用隔离库、隔离目录与临时测试数据；未触碰约三万本正式资料；未连接小蓝云盘 / S4 / 缤纷云；无真实上传 / 下载 / 删除 / 覆盖 / 迁移。
- 未绕过 `GrantedTaskService`；未修改 D5 / D6 已验收授权、审计、确认和执行机制来规避问题；生产 fail-closed 未改为默认放行；测试专用上下文未当作生产可信上下文。
- 本轮只落本地单进程权威持久化；**跨进程 / 跨机器分布式并发定序、多端授权同步不在本轮**，沿用历史挂账，未自行选取宽松默认值。
- 未销账 D5 十项挂账其他项；入库新对象授权快照模型未定型，import handler 继续 fail-closed。
- Windows 未覆盖 / 受限沿用：全部 PySide6 · UI 组（收集 9 + 运行期 5，R-WIN-1）、audit journal 目录项持久化（目录句柄 Errno 13，C3）、软链逃逸夹具（WinError 1314，C4）；办公 / 居家切换 UI 控件本轮未新增（服务层已接线，切换经 `ModeSwitchService`）；百万级 FTS / 索引（R-G2-1）等历史挂账沿用。
- 状态：待 ChatGPT 独立读取源码 / 测试 / 日志 / 台账 / 提交链复核；未经独立验收不宣布批次 D 通过，不进入 E1。

## 十五、D7 批次 D · R2-补证：真实 Ncm2Application 启动集成测试

> 状态：隔离库测试完成，待 ChatGPT 独立复核；未经独立验收不视为批次 D 通过，不进入 E1。
> 本轮只补真实应用启动测试，不重写 D-1 实现，不重做 D-2~D-4，不进入 E1–E4/F。

### 15.1 复核缺口与本轮目标

- R2 十四章 13 例新增测试使用 `_assemble()` 复刻 `Ncm2Application` 装配顺序，并未实际实例化应用；复核指出这是“必须走真实生产装配入口”的验收缺口。
- 本轮新增测试经 `main.create_application` 真实构造 `Ncm2Application`（隔离库 / `tmp_path` / `QT_QPA_PLATFORM=offscreen`，不进事件循环），在真实装配链上核验权威模式状态的首启、恢复、失败关闭、共享来源与缺来源阻断。
- 未改 `ModeStateStore` / `ModeRegistry` / D5/D6 已验收机制；未发现需要扩大修复的源码缺陷。

### 15.2 真实装配链与覆盖点（源码事实）

真实入口：`main.py` `create_application` → `Ncm2Application.__init__`（`ui/app.py`）。装配顺序复用十四章链路：`attach_database` → `attach_grant_service` → `attach_mode_registry(database=db)` → `attach_audit_service` → `attach_confirm_service` → `attach_policy_gate` → `attach_protected_entry` → 读者 / 写回 / 归档 / 调度器 → `GrantedTaskService`（`isolated_test=False`）→ `ModeSwitchService` / `RecoveryRecheckService` → `MainWindow` → 启动恢复 / 重检 / 恢复待执行任务。

测试可访问的真实应用对象：`app._registry`（注册表）、`app.mode_switch`（切换服务）、`app.grant_tasks`（编排入口）、`app.repo`（任务仓储）、`app.context.get("entry" / "policy_gate" / "grant_service")`。

### 15.3 新增测试清单（`tests/test_d7_batch_d_r2_application_boot.py`，8 例；纯测试文件，无 PySide6 导入自写，应用链由被测装配拉入）

| # | 用例 | 断言对象 |
|---|---|---|
| 1 | `test_boot_empty_db_registry_unavailable_and_writes_denied` | 空库首启真实应用：`available=False / mode="" / authorization=ro / version=0`；闸门 `CONTEXT_UNAVAILABLE` 拒绝；不回落 office/home |
| 2 | `test_boot_switch_persists_then_restart_recovers` | 首启 `mode_switch.switch_to(home,rw)` 落盘；close；二次启动同库恢复 home/rw/version=1；两实例注册表不同但同源；`ModeStateStore.load()` 一致 |
| 3–6 | `test_corrupted_authority_fails_boot_closed`（参数化 4 例） | 非法模式 `local` / 非法授权 `admin` / 负代际 `-1` / 代际非整数 `"x"`：`create_application` 抛 `SecurityContextUnavailableError`，装配失败关闭，不回落默认 |
| 7 | `test_real_boot_components_share_one_registry` | entry._mode_registry / gate._provider / grant_tasks._mode_registry / entry._context._registry 均为 `app._registry` 同一实例；读取同源快照 |
| 8 | `test_missing_authority_source_blocks_register_request` | 空库首启缺可信来源：`grant_tasks.register_request` 抛 `GrantTaskError`；拒绝路径未留任务登记（`repo.list()` 为空） |

### 15.4 双端实测结果（实际运行，非旧日志替代）

#### 15.4.1 Linux（vm，offscreen）

- 环境：Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`。
- 编译 / 导入：py_compile 1 文件 OK；`main.create_application` 导入 OK。
- 新真实应用启动测试：**8 passed**（2.58s）。
- 定向回归（真实应用组 + R2 + D 闸门 + 模式切换 / 版本 / 授权，10 文件）：**206 passed**（22.61s，0 failed）。
- base 全量（排除 7 个独立进程文件）：**753 passed, 1 warning**（79.70s）；对比 R2 基线 745 passed，净增 8，无新增 failed。
- 独立进程分组（7 文件单独）：**79 passed**（14.50s，与基线一致）。
- 警告：`test_ingest_archive.py` 重复条目名 zipfile UserWarning（既有夹具），非本轮回归。

#### 15.4.2 Windows（隔离副本 `%TEMP%\ncm2-win-check`，实际取证）

- 环境：Windows AMD64；Python 3.13.16；pytest 9.2.0；SQLAlchemy 2.1.10；git 2.56.1；**PySide6 未安装**。取证时间 2026-12-23 09:19:47 +08:00。
- 副本 HEAD `a50a7da`（本批提交取证时未到达；取证到 github.com:443 连接被重置，fetch 重试失败）；工作区干净，副本内未提交。
- 阻断最小复现：`python -c "import ncm2.ui.app"` 在 `app.py:16` 抛 `ModuleNotFoundError: No module named 'PySide6'`（退出码 1）。本批 8 例真实应用启动测试经同一装配链导入，**在 Windows 未覆盖运行**；以 Linux offscreen 实测为准，不以 Linux 结果冒充 Windows 通过。
- 沿用 R1 既有平台限制（不在本轮销账）：PySide6 · UI 组收集期 9 文件 + 运行期 5 例（C1+C2）；audit journal 目录句柄 Errno 13（C3，7 例）；软链 WinError 1314（C4，2 failed + 1 skip）。
- 完整取证见 Windows 日志 `stage2d-impl_D7-批次D_R2-补证_application_boot_windows_实测_result.txt`。

### 15.5 提交链与 Raw 核验

| 序 | 笔类型 | 完整 SHA | 父 SHA | numstat |
|---|---|---|---|---|
| 1 | 新增测试 | `df9c404e19d4a13495c3e4af8e12d2e1f8d8bae5` | `e304cf9c7d318a68ec7ebb6f00b2fadf8fd927dd` | 1 文件，+200 / −0 |
| 2 | Linux 日志 | `da930d0232c38dc39f3be9670b8306fb558bfe56` | `df9c404e19d4a13495c3e4af8e12d2e1f8d8bae5` | 1 文件，+54 / −0 |
| 3 | Windows 日志 | `ac14869625a26b3f5f5f4ca9a5be56ebaf64093d` | `da930d0232c38dc39f3be9670b8306fb558bfe56` | 1 文件，+44 / −0 |
| 4 | 台账（十五章，本笔） | 见提交后 `git show --numstat` | `ac14869625a26b3f5f5f4ca9a5be56ebaf64093d` | 1 文件，见提交后 numstat |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；中文文件名路径段 `urllib.parse.quote(seg, safe="")` 分段编码；下列各笔固定 SHA 核验均为 HTTP 200，Content-Length = 下载字节 = 本地字节，下载 SHA-256 = 本地 SHA-256。

#### 15.5.1 笔1 测试 Raw 核验（固定 `df9c404`，相对 `ncm2/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `tests/test_d7_batch_d_r2_application_boot.py` | 7604 | `b99333ad1e71e1df64f8df8ee9cb4efa6358d15847336b37b93d5b95209b1c65` |

#### 15.5.2 笔2 Linux 日志 Raw 核验（固定 `da930d0`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次D_R2-补证_application_boot_result.txt` | 4140 | `98c4d939a76fba62f02794e736e4d36add2ec4d9fff9292efa628f37c982d4f6` |

#### 15.5.3 笔3 Windows 日志 Raw 核验（固定 `ac14869`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次D_R2-补证_application_boot_windows_实测_result.txt` | 3683 | `6dddc2801d224c003e294c534d9ad86b05ece8ca7fc24f4fc649e7c338374896` |

> 台账文件自身随台账笔更新；其 Raw 以最后一笔固定 SHA 为准，不在本表列历史快照哈希。

### 15.6 边界与挂账沿用

- 仅使用隔离库、隔离目录与临时测试数据；未触碰约三万本正式资料；未连接小蓝云盘 / S4 / 缤纷云；无真实上传 / 下载 / 删除 / 覆盖 / 迁移。
- 未绕过 `GrantedTaskService`；未修改 D5 / D6 已验收授权、审计、确认和执行机制；生产 fail-closed 未改为默认放行；测试专用上下文未当作生产可信上下文。
- 跨进程 / 跨机器分布式并发定序、多端授权同步仍不在本轮，沿用历史挂账；入库新对象授权快照模型未定型，import handler 继续 fail-closed。
- Windows 未覆盖：本批 8 例真实应用启动测试（PySide6 未装，W1）；取证时网络受限副本未拉取本批提交（W2）；C1/C2/C3/C4 既有平台限制沿用。待 PySide6 安装且网络恢复后可在 Windows 补跑同一文件。
- 状态：待 ChatGPT 独立读取源码 / 测试 / 日志 / 台账 / 提交链复核；未经独立验收不宣布批次 D 通过，不进入 E1。

## 十六、D7 批次 D · R3 定向：真实启动权威状态读取异常 fail-closed 集成测试

> 状态：隔离库测试完成，待 ChatGPT 独立复核；未经独立验收不视为批次 D 通过，不进入 E1。
> 本轮只补真实应用启动时的权威状态读取异常测试，不重写 D-1 实现，不重做 D-2~D-4，不进入 E1–E4/F。

### 16.1 复核缺口与本轮目标

- R2-补证十五章已覆盖空库首启不可用、切换落盘重启恢复、四类损坏记录失败关闭、四组件共享注册表、缺来源登记 fail-closed。复核指出唯一补证缺口：**真实应用启动入口下，权威模式状态存储读取异常时的失败关闭行为尚未得到集成测试证明**。
- 本轮在现有 `tests/test_d7_batch_d_r2_application_boot.py` 新增 1 例真实应用启动集成测试：经 `main.create_application([])` 进入真实 `Ncm2Application` 装配链，对 `ModeStateStore.load()` 注入受控读取异常，验证 fail-closed。
- 未改 `ModeStateStore` / `ModeRegistry` / `AppContext` / `Ncm2Application`；未改 D5/D6 已验收机制；未发现需要扩大修复的源码缺陷。

### 16.2 真实装配链与读取异常注入点（源码事实）

真实入口：`main.py` `create_application` → `Ncm2Application.__init__`（`ui/app.py`）。权威状态读取发生在可信模式注册表步：

- `app.py:56`：`self._registry = self.context.attach_mode_registry(database=db)`；
- `context.py:159`：`store = ModeStateStore(database)`；`context.py:160`：`registry = ModeRegistry.from_store(store)`；
- `mode_registry.py:92`：`state = store.load()`；
- `mode_state_store.py` `load()`：读取 session 异常在 `except Exception` 中收敛为 `SecurityContextUnavailableError`；缺失返回 `None`（保守不可用态），损坏 / 不可读抛不可用错误。

装配顺序（`app.py`）：注册表步 56 先于审计 57、确认 58、准入闸门 59、执行入口 60；编排服务 `grant_tasks` 装配于 79；主窗口 112。注册表步抛错即中断，后续闸门 / 执行入口 / 编排服务均未装配，不产生可放行宽松注册表。

注入口径：monkeypatch `ModeStateStore.load` 类方法（装配链上所有实例继承），注入受控 `SecurityContextUnavailableError`（等效安全异常，语义＝不可读）；调用由 `create_application([])` 真实装配过程触发，测试不直接实例化 store、不直接调 `load()` 后断言。

### 16.3 测试清单（`tests/test_d7_batch_d_r2_application_boot.py`，9 例；本轮新增第 9 例）

| # | 用例 | 断言对象 |
|---|---|---|
| 1 | `test_boot_empty_db_registry_unavailable_and_writes_denied` | 空库首启：`available=False / mode="" / authorization=ro / version=0`；闸门 `CONTEXT_UNAVAILABLE` 拒绝；不回落 office/home |
| 2 | `test_boot_switch_persists_then_restart_recovers` | 首启 `mode_switch.switch_to(home,rw)` 落盘；close；二次启动同库恢复 home/rw/version=1；两实例注册表不同但同源；`ModeStateStore.load()` 一致 |
| 3–6 | `test_corrupted_authority_fails_boot_closed`（参数化 4 例） | 非法模式 `local` / 非法授权 `admin` / 负代际 `-1` / 代际非整数 `"x"`：`create_application` 抛 `SecurityContextUnavailableError`，失败关闭 |
| 7 | `test_real_boot_components_share_one_registry` | entry / gate / grant_tasks / context 四组件绑定 `app._registry` 同一实例，读取同源快照 |
| 8 | `test_missing_authority_source_blocks_register_request` | 空库首启缺可信来源：`register_request` 抛 `GrantTaskError`；`repo.list()` 为空（零落盘副作用） |
| 9 | `test_boot_authority_state_store_read_error_fails_closed`（本轮新增） | 注入 `ModeStateStore.load` 受控读取异常：`create_application` 抛 `SecurityContextUnavailableError`；读取异常计数 ==1（确由真实装配链在注册表步触发，非测试直接调用）；消息含“不可读”；后续执行入口装配未到达（`attach_protected_entry` 观测标记 False），未产生可放行宽松注册表或可执行任务入口，不回落 office/home |

### 16.4 双端实测结果（实际运行，非旧日志替代）

#### 16.4.1 Linux（vm，offscreen）

- 环境：Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`。
- 编译 / 导入：py_compile 1 文件 OK；`main.create_application` 导入 OK。
- 新真实应用启动测试：**9 passed**（2.77s）。
- 定向回归（真实应用组 + R2 + D 闸门 + 模式切换 / 版本 / 授权，10 文件）：**207 passed**（23.46s，0 failed）；基线 R2-补证 206 passed，净增 1（本轮新增用例），无新增 failed。
- base 全量（排除 7 个独立进程文件）：**754 passed, 1 warning**（79.75s，0 failed）；对比基线 753 passed，净增 1，无新增 failed。
- 独立进程分组（7 文件单独）：**79 passed**（14.76s，0 failed，与基线一致）。
- 警告：`test_ingest_archive.py` 重复条目名 zipfile UserWarning（既有夹具），非本轮回归。

#### 16.4.2 Windows（隔离副本 `%TEMP%\ncm2-win-check`，实际取证）

- 环境：Windows AMD64；Python 3.13.16；pytest 9.2.0；SQLAlchemy 2.1.10；git 2.56.1；**PySide6 未安装**。取证时间 2026-12-23 09:46:57 +08:00。
- 副本 detached HEAD `a50a7da`；`fetch origin main` 后 `origin/main=8e379d1`；工作区未 checkout 本批，副本内不提交。git 协议可达；`raw.githubusercontent.com` 443 发送失败。
- 阻断最小复现：`python -c "import ncm2.ui.app"` 在 `app.py:16` 抛 `ModuleNotFoundError: No module named 'PySide6'`（退出码 1）。本批 9 例真实应用启动测试经同一装配链导入，**在 Windows 未覆盖运行**；以 Linux offscreen 实测为准，不以 Linux 结果冒充 Windows 通过。
- 沿用既有平台限制（不在本轮销账）：C1/C2 PySide6 未装（UI 组收集 9 文件 + 运行期 5 例，本轮真实应用测试同被阻断）；C3 audit journal 目录句柄 Errno 13（7 例）；C4 软链 WinError 1314（2 failed + 1 skip）。
- 完整取证见 Windows 日志 `stage2d-impl_D7-批次D_R3_读取异常_application_boot_windows_实测_result.txt`。

### 16.5 提交链与 Raw 核验

| 序 | 笔类型 | 完整 SHA | 父 SHA | numstat |
|---|---|---|---|---|
| 1 | 新增测试 | `b850a1ff70bc5c71e152bb613271d94abb01cf92` | `8e379d116a9ce002e1921544040d4a1d71030115` | 1 文件，+52 / −1 |
| 2 | Linux 日志 | `d8ff6dbc7e0b5636647cf978928f1460013150ba` | `b850a1ff70bc5c71e152bb613271d94abb01cf92` | 1 文件，+63 / −0 |
| 3 | Windows 日志 | `7b610a2c2dd839d622ca4ef0c615802c16facfa7` | `d8ff6dbc7e0b5636647cf978928f1460013150ba` | 1 文件，+51 / −0 |
| 4 | 台账（十六章，本笔） | 见提交后 `git show --numstat` | `7b610a2c2dd839d622ca4ef0c615802c16facfa7` | 1 文件，见提交后 numstat |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；中文文件名路径段 `urllib.parse.quote(seg, safe="")` 分段编码；下列各笔固定 SHA 核验均为 HTTP 200，Content-Length = 下载字节 = 本地字节，下载 SHA-256 = 本地 SHA-256。

#### 16.5.1 笔1 测试 Raw 核验（固定 `b850a1f`，相对 `ncm2/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `tests/test_d7_batch_d_r2_application_boot.py` | 9906 | `7ce146b47bdc36918754b9a713f95cc1c691543e9949394cdb9b256508b363a7` |

#### 16.5.2 笔2 Linux 日志 Raw 核验（固定 `d8ff6db`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次D_R3_读取异常_application_boot_result.txt` | 5369 | `1927b47735ec46988739e60fa408992618c57df1bedb9c229be10909747a58da` |

#### 16.5.3 笔3 Windows 日志 Raw 核验（固定 `7b610a2`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次D_R3_读取异常_application_boot_windows_实测_result.txt` | 3383 | `e14c8d95bbc5d5c0921f4610bd3d5f3efdba98776466e789cb17217b585e905d` |

> 台账文件自身随台账笔更新；其 Raw 以最后一笔固定 SHA 为准，不在本表列历史快照哈希，避免台账内容与其自身哈希互相漂移。

### 16.6 边界与挂账沿用

- 仅使用隔离库、隔离目录与临时测试数据；未触碰约三万本正式资料；未连接小蓝云盘 / S4 / 缤纷云；无真实上传 / 下载 / 删除 / 覆盖 / 迁移。
- 未绕过 `GrantedTaskService`；未修改 D5 / D6 已验收授权、审计、确认和执行机制；生产 fail-closed 未改为默认放行；测试专用上下文未当作生产可信上下文。
- 未重写 `ModeStateStore` / `ModeRegistry` / `AppContext` / `Ncm2Application`；未改 D-2、D-3、D-4；未改变缺失 / 损坏状态 fail-closed 语义。
- 跨进程 / 跨机器分布式并发定序、多端授权同步仍不在本轮，沿用历史挂账；入库新对象授权快照模型未定型，import handler 继续 fail-closed。
- Windows 未覆盖：本批 9 例真实应用启动测试（PySide6 未装，阻断于 `app.py:16`）；C1/C2/C3/C4 既有平台限制沿用。待 PySide6 安装且网络恢复后可在隔离副本 checkout 本批提交、offscreen 补跑同一文件。
- 状态：待 ChatGPT 独立读取源码 / 测试 / 日志 / 台账 / 提交链复核；未经独立验收不宣布批次 D 通过，不进入 E1。

## 十七、D7 批次 E1：云端适配与只读对账

> 状态：ChatGPT 独立复核通过（2026-12-23）。验收基线：E1 初始提交 `d750afc`，R1 最终提交 `4b95adc`；五笔提交链及源码、测试、双端日志、台账已完成独立复核，D7 批次 E1 正式通过。
> 本轮只建只读适配层与对账引擎 + 隔离测试；不连真实云盘、不读正式云端资料，不扩为上传 / 删除 / 凭据管理 / 正式迁移。

### 17.1 复核缺口与本轮目标

- D7 批次 D 已经独立复核通过。E1 为原定业务批次 E 第一个子批：云端适配器与统一远端对象抽象、后端能力显式声明、只读连接检查、只读对账（对应实施顺序第 89–91、119 行）。
- 本轮目标：定义可测试、可替换、只读的统一云端适配接口；落地 Cloudreve v4（小蓝主用）与 S3 兼容（缤纷云备份）两个只读适配器；实现本地清单与远端对象清单的只读对账；小蓝 S4 暂停，不发任何请求。
- 复用与新增边界（开工前只读核查结论）：
  - **复用既有（不重写）**：安全层动作枚举 `Action.CLOUD_READ/CLOUD_UPLOAD/...` 与模式矩阵；`PolicyGate.decide`；`ModeRegistry` 可信快照；`LocalModeProvider`；本地清单来源 `BookRow`/`BookFileRow`；`Database` 会话；隔离库 / `tmp_path` / conftest `sys.path` 口径。
  - **本轮新增**：`src/ncm2/cloud/` 包（`errors` / `base` / `cloudreve` / `s3` / `reconcile` / `__init__`）。
  - **未接**：真实 HTTP 传输层、真实凭据管理、云端入口装配、UI 云端操作入口；本轮全部经注入内存 mock 传输。
- 接入边界（R1 已收口，详见十八章）：对账引擎与适配器经既有 `PolicyGate` / `ModeRegistry` 核验 `CLOUD_READ`；云端只读服务在 R1 接入真实 `Ncm2Application` 装配链（不传入 MainWindow / 任务中心），不构造真实凭据。审计 / 确认机制面向受保护副作用，本轮只读对账不触发其写路径。

### 17.2 源码事实（模块与口径）

**`errors.py`（错误分类层级）**

- 基类 `CloudError(RuntimeError)`，带 `kind` / `status` / 安全消息；子类：`CloudNotFoundError`(not_found) / `CloudAccessDeniedError`(access_denied) / `CloudRequestFailedError`(request_failed) / `CloudTimeoutError`(timeout) / `CloudRateLimitedError`(rate_limited) / `CloudPaginationError`(pagination) / `CloudMetadataIncompleteError`(metadata_incomplete) / `CloudHashUnavailableError`(hash_unavailable) / `CloudIdentityUncertainError`(identity_uncertain)。
- `classify_http_status(status)`：404→NotFound；401/403→AccessDenied；429→RateLimited；5xx 及其余非 2xx→RequestFailed。`classify_transport_error(exc)`：传输层 `TimeoutError` / 超时类名→Timeout；其余网络异常→RequestFailed；已是 CloudError 原样返回。
- 纪律：NotFound 只在明确 404 / 明确空键时抛；网络失败、超时、权限失败、限流、畸形响应、元数据不全**不得**归为"远端不存在"；错误消息不含令牌 / 签名 / Cookie。

**`base.py`（统一接口与数据模型）**

- `CloudBackend`：CLOUDREVE / S3_COMPAT / S4_PAUSED；`Capabilities`：list_objects / head_object / metadata_hash / prefix；`CloudConfig`：backend / endpoint / bucket / object_prefix / timeout_seconds / page_size / credential_ref / capabilities，`is_paused()` 判 S4。
- `RemoteObject`：backend / key / normalized_path / name / size / last_modified / fingerprint / fingerprint_algorithm / etag / identity_confidence / raw；`has_sha256()` 仅当算法 `sha256` 且 64 位 hex；`metadata_complete()` 判 size + last_modified 非空。`Page`：items / next_cursor / truncated / backend；`TransportResponse`：status / headers / body / `ok` / `text()`；`CloudTransport` Protocol 仅描述只读 `request`。
- 规范化：`normalize_object_key`（反斜杠转斜杠、去前导 / 折叠重复斜杠 / 去尾斜杠，保留大小写）；`object_name`；`is_sha256_hex`；`join_prefix`；`require_not_paused`；`parse_timestamp`（Unix 时间戳 / ISO 8601 / HTTP RFC 1123）。

**`cloudreve.py`（Cloudreve v4 只读适配器）**

- `list_dir(prefix, cursor)`：GET `/api/v3/directory`；`head_object(key)`：GET `/api/v3/file/<key>`；解析纯函数 `_parse_directory` / `_parse_object` 独立于传输层。
- 分页：按 `data.total` / `data.page` 与 `page_size` 偏移口径算截断与下一游标；截断却无游标抛 `CloudPaginationError`；空目录返回空 `Page`；JSON 解析失败抛 RequestFailed，不伪装空目录。
- 名称自带目录分隔符时视为完整相对键保留路径；否则按父前缀拼接。目录记录一般无可比对 SHA-256，指纹留空，不拿 ETag 顶替。类内无任何写方法；构造期 `require_not_paused` 拦截 S4。

**`s3.py`（S3 兼容只读适配器）**

- `list_dir` / `list_objects(prefix, cursor)`：ListObjectsV2，GET `/<bucket>`，query `list-type=2` / `prefix` / `max-keys` / `continuation-token`；`head_object(key)`：HEAD `/<bucket>/<key>`。
- XML 解析兼容 `Contents` 包裹与平铺两形态，忽略命名空间；`IsTruncated` / `NextContinuationToken` 透传；截断却无 token 抛 PaginationError。
- ETag 去引号记入 `etag`，`fingerprint_algorithm="etag"`，`has_sha256()` 恒 False；缺 Size / LastModified 标 partial / uncertain。S3 Key 为相对 Bucket 完整键，prefix 已含在 Key 中，不重复拼接。无 Put / Delete / Copy / Multipart / 分片方法。

**`reconcile.py`（只读对账引擎）**

- `collect_local_inventory(db)`：只读 `select(BookFileRow, BookRow).join(...)` 采集，路径同口径规范化，哈希 / 大小取记录，不回扫文件系统重算。
- `MatchStatus` 七档：MATCHED / REMOTE_MISSING / LOCAL_MISSING / IDENTITY_MISMATCH / INCOMPLETE_METADATA / IDENTITY_CONFLICT / REMOTE_READ_FAILED。`LocalItem` / `ReconcileItem`（status / basis / local / remote / detail）/ `ReconcileReport`（items / summary / incomplete / backend / generated_at / local_count / remote_count）。
- `ReconcileEngine(adapter, *, gate=None, registry=None, isolated_test=False)`：`_authorize` 先查注册表快照可用（`available` 且模式可归一），再过闸门 `decide(CLOUD_READ, CLOUD, ALL, object_count)`；两者均未注入且非隔离测试抛 AccessDenied。`_fetch_remote` 分页全量迭代；`reconcile` 远端异常整批标 REMOTE_READ_FAILED 且 `incomplete=True`，不误判缺失。`_compare` 按 normalized_path 对齐：多命中→IDENTITY_CONFLICT；单命中走 `_match_one`（本地缺哈希或远端无 sha256→INCOMPLETE_METADATA；指纹不一致 / 大小矛盾→IDENTITY_MISMATCH；一致→MATCHED）；远端未被命中→LOCAL_MISSING。

### 17.3 测试清单（`tests/test_d7_e1_cloud_reconcile.py`，27 例）

| # | 用例 | 断言对象 |
|---|---|---|
| 1 | `test_cloudreve_list_pagination_and_metadata` | 两页续接；size / 时间戳（ISO + Unix）解析；无 SHA-256，ETag 不顶替 |
| 2 | `test_cloudreve_head_object_metadata` | 单对象 name / size / etag 解析；无可比对哈希 |
| 3 | `test_s3_list_pagination_and_metadata` | ListObjectsV2 两页 token 续接；Key / ETag(去引号) / Size / LastModified 映射；算法 etag，`has_sha256()`=False |
| 4 | `test_s3_head_object_from_headers` | HEAD 头 Content-Length / RFC 1123 时间 / ETag 映射 |
| 5 | `test_empty_directory_is_not_an_error` | 200 空目录→空 Page，非错误、非缺失 |
| 6 | `test_request_failure_is_not_masked_as_empty_directory` | 畸形 data / 非法 JSON→RequestFailed，不伪装空目录 |
| 7 | `test_access_denied_distinct_from_not_found` | Cloudreve 403→AccessDenied，404→NotFound，类型不同 |
| 8 | `test_s3_access_denied_and_not_found` | S3 403→AccessDenied，404→NotFound |
| 9 | `test_cloudreve_record_without_hash_is_not_sha256` | 无哈希记录 fingerprint=None，`has_sha256()`=False |
| 10 | `test_s3_etag_like_hex_is_not_treated_as_sha256` | 形似 64 位 hex 的 ETag 仍标 etag，不当 SHA-256 |
| 11 | `test_object_missing_name_is_metadata_incomplete` | 缺名称→MetadataIncomplete |
| 12 | `test_cloudreve_truncated_without_cursor_is_pagination_error` | has_more=true 无游标→PaginationError |
| 13 | `test_s3_truncated_without_token_is_pagination_error` | IsTruncated=true 无 token→PaginationError |
| 14 | `test_transport_timeout_classified_as_timeout` | 传输层 TimeoutError→Timeout，不归缺失 |
| 15 | `test_rate_limited_429_is_distinct_from_missing` | 429→RateLimited，与 NotFound 区分 |
| 16 | `test_malformed_s3_xml_is_request_failed_not_empty` | 非法 XML→RequestFailed，不返回空清单 |
| 17 | `test_reconcile_seven_statuses_with_basis` | 七类结果各 1（MATCHED / REMOTE_MISSING / IDENTITY_MISMATCH / INCOMPLETE_METADATA / IDENTITY_CONFLICT / LOCAL_MISSING）；每条带 basis 与 detail；incomplete=False |
| 18 | `test_remote_read_failure_is_not_remote_missing` | 500→全批 REMOTE_READ_FAILED，incomplete=True；不误判 REMOTE_MISSING；detail 记 request_failed |
| 19 | `test_gate_denies_cloud_read_and_skips_adapter` | OFFICE / 不可用闸门拒绝；`transport.calls=[]` |
| 20 | `test_registry_unavailable_denies_and_skips_adapter` | 注册表快照不可用拒绝；`transport.calls=[]` |
| 21 | `test_production_missing_trusted_source_denies` | 生产无 gate / registry 非隔离→fail-closed；`transport.calls=[]` |
| 22 | `test_home_context_allows_readonly_reconcile` | HOME / rw 可用上下文放行；跑通对账，backend=cloudreve |
| 23 | `test_reconcile_does_not_write_local_db` | 对账前后 books / book_files 行数与 (path, sha, size) 快照一致 |
| 24 | `test_s4_paused_backend_rejected_at_construction` | S4_PAUSED 构造期被拦截，不发请求 |
| 25 | `test_adapters_expose_no_write_methods` | 公共方法不含 upload/delete/put/copy/move/multipart/download/overwrite/rename |
| 26 | `test_transport_sees_only_read_methods` | 全程请求方法仅 GET / HEAD |
| 27 | `test_error_message_never_carries_credential` | 错误消息不含凭据引用明文 / Bearer；适配器不持凭据明文 |

### 17.4 双端实测结果（实际运行，非旧日志替代）

#### 17.4.1 Linux（vm，offscreen）

- 环境：Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`。
- 编译 / 导入：py_compile cloud 包 6 文件 + 测试 1 文件 OK；`ncm2.cloud` 导入 OK。
- E1 隔离测试：**27 passed**（2.04s，0 failed）。
- D 批次定向回归（4 文件：production_gate / r2_application_boot / r2_trusted_mode / policy_gate）：**83 passed**（6.06s，0 failed，无新增失败）。
- 全量：**860 passed, 1 warning**（98.33s，0 failed）；警告为既有 `test_ingest_archive.py` zipfile 重复名 UserWarning，非本轮引入。

#### 17.4.2 Windows（隔离副本 `%TEMP%\ncm2-win-check`，实际取证）

- 环境：Windows AMD64；Python 3.13.16；pytest 9.2.0；SQLAlchemy 2.1.10；git 2.56.1.windows.1；**PySide6 未安装**。取证时间 2026-12-23 10:21:14 +08:00。
- 副本 fetch 后 `origin/main=8bfe64a`，checkout 8395d98 取证；工作区干净，副本内不提交。
- E1 云端适配 / 对账隔离测试：**27 passed**（2.16s，0 failed，0 skipped）。云端层纯标准库 + SQLAlchemy 只读采集，不经 `ui/app.py` 装配链，不依赖 PySide6，故在未装 PySide6 的副本可实际运行。
- D 非启动类定向子集（production_gate / r2_trusted_mode / policy_gate）：**74 passed**（4.88s，0 failed）。
- **未覆盖**：D 批次 9 例真实 `Ncm2Application` 启动集成测试经 `app.py:16` 导入 PySide6，副本未装 PySide6，收集 / 运行即被 `ModuleNotFoundError: No module named 'PySide6'` 阻断，Windows 未覆盖运行；以 Linux offscreen 实测为准，不以 Linux 结果冒充 Windows 通过。E1 本轮未新增经真实应用启动装配链的用例。
- 沿用既有平台限制（不在本轮销账）：C1/C2 PySide6 未装；C3 audit journal 目录句柄 Errno 13（7 例）；C4 软链 WinError 1314（2 failed + 1 skip）。
- 完整取证见 Windows 日志 `stage2d-impl_D7-批次E1_cloud_reconcile_windows_实测_result.txt`。

### 17.5 提交链与 Raw 核验

| 序 | 笔类型 | 完整 SHA | 父 SHA | numstat |
|---|---|---|---|---|
| 1 | 源码（cloud 包 6 文件） | `1bbaf8103bafdb1424428b264c72d804abbee3f1` | `d47a061e16124bcf501e5518d84627c41e02d3c2` | 6 文件，+1148 / −0 |
| 2 | 隔离测试 | `048d33f220b13573de8dc4c5c861a47240ad0ade` | `1bbaf8103bafdb1424428b264c72d804abbee3f1` | 1 文件，+627 / −0 |
| 3 | Linux 日志 | `8395d98c037bffb2212e5244a6b7ae3c6c2137b1` | `048d33f220b13573de8dc4c5c861a47240ad0ade` | 1 文件，+125 / −0 |
| 4 | Windows 日志 | `8bfe64abe52d4e8b7e258bb1c1e1fa82f336b47a` | `8395d98c037bffb2212e5244a6b7ae3c6c2137b1` | 1 文件，+57 / −0 |
| 5 | 台账（十七章，本笔） | 见提交后 `git show --numstat` | `8bfe64abe52d4e8b7e258bb1c1e1fa82f336b47a` | 1 文件，见提交后 numstat |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；中文文件名路径段 `urllib.parse.quote(seg, safe="")` 分段编码；下列各笔固定 SHA 核验均为 HTTP 200，下载字节 = 本地字节，下载 SHA-256 = 本地 SHA-256。

#### 17.5.1 笔1 源码 Raw 核验（固定 `1bbaf81`，相对 `ncm2/src/ncm2/cloud/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `__init__.py` | 1969 | `a205bfc4cfe6442a7bc356aca400bd87f0ef0979584b58c6788687d8316f1718` |
| `base.py` | 7044 | `a943254a02f17defd8866b8d4a5e4331b979dbd6a46388478e8fb4b65ceffdbe` |
| `cloudreve.py` | 8321 | `3bbed4bb24479d788647bc78e0716ac7542cd9a6f374324e82f0533864b31d03` |
| `errors.py` | 4928 | `b1ff71fd1480c699b90b883a11eb754986eebce373fefa53e9661a85dd167a89` |
| `reconcile.py` | 12433 | `2449976bb894e0f1d5676a0eee73740287932e3b817f8bb097fbb5d2c7aadb53` |
| `s3.py` | 7959 | `14d52577e21c16e1fc6cb908f9ba70c504d5f0ea8ea2170cf59ad76dd0f1ebd6` |

#### 17.5.2 笔2 测试 Raw 核验（固定 `048d33f`，相对 `ncm2/tests/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `test_d7_e1_cloud_reconcile.py` | 23424 | `ce095067e6ec3cd1005f629228339e8d72d501db8577ed151975d48a3716a4ce` |

#### 17.5.3 笔3 Linux 日志 Raw 核验（固定 `8395d98`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次E1_cloud_reconcile_result.txt` | 8253 | `216a15b96458cd4668e5562261e158d03e7406168e4dd968611bbfe7d32f932d` |

#### 17.5.4 笔4 Windows 日志 Raw 核验（固定 `8bfe64a`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次E1_cloud_reconcile_windows_实测_result.txt` | 3981 | `015f2dfe9688c5baf4e31808553f25e6634f5d9474195866feec6954b1fadb58` |

> 台账文件自身随台账笔更新；其 Raw 以最后一笔固定 SHA 为准，不在本表列历史快照哈希，避免台账内容与其自身哈希互相漂移。

### 17.6 边界与挂账沿用

- 仅使用隔离库、隔离目录与临时测试数据；未触碰约三万本正式资料；未连接真实小蓝云盘 / 缤纷云 / 小蓝 S4；无真实上传 / 下载 / 删除 / 覆盖 / 移动 / 迁移；未使用真实云端凭据。
- 未重写 `ModeStateStore` / `ModeRegistry` / `AppContext` / `Ncm2Application`；未改 D-2、D-3、D-4；未改 D5 / D6 已验收授权、审计、确认与执行机制；生产 fail-closed 未改为默认放行。
- Cloudreve v4 真实端点路径 / 字段名、S3 兼容真实签名头与 ETag 语义本轮按通用协议建模；真实联调归后续批次，不在本轮假定远端就绪。
- 小蓝 S4 保持暂停，构造期拦截，不发任何请求；E1 不提供真实云端访问入口，不因只读绕过既有模式权限。
- 跨进程 / 跨机器分布式并发定序、多端授权同步仍不在本轮，沿用历史挂账；Windows PySide6 未装（C1/C2）、audit journal 目录句柄（C3）、软链特权（C4）沿用，不在本轮销账。
- 状态：ChatGPT 独立复核通过（2026-12-23，基线 `4b95adc`）；源码 / 测试 / 日志 / 台账 / 提交链经独立复核。E1 完成不代表允许真实云端操作；本批通过仅表示只读适配与对账在隔离环境具备验收证据，真实云盘上传尚未验证。

## 十八、D7 批次 E1 R1：受控装配 + 授权收口 + 零字节清单

> 状态：ChatGPT 独立复核通过（2026-12-23）。R1 三缺口定向修复随 E1 一并通过复核；验收基线 R1 最终提交 `4b95adc`，父链 `d750afc → 3b9d204 → e233289 → 88437f9 → 54b3e78 → 4b95adc`。
> 本轮只做 R1 三缺口定向修复：装配接线不开放入口、授权收口到适配器必经端口、零字节清单保留；不连真实云盘、不读正式云端资料，不扩为上传 / 删除 / 凭据管理 / 正式迁移。

### 18.1 复核缺口与本轮目标

E1 首版五笔提交链已推送但未通过独立复核，复核指出三个明确缺口，R1 逐项定向修复：

1. **未接入真实应用装配链**：E1 云端只读服务停在孤立层，与已确定的"装配接线，但不开放入口"方案不符。
2. **适配器可绕过权限闸门**：`CloudreveAdapter` / `S3CompatAdapter` 可绕过 `ReconcileEngine` 直接调用传输层，远端读取不一定经过 `CLOUD_READ` 检查。
3. **零字节文件被误判大小缺失**：`collect_local_inventory` 用 `file_row.size or None`，把合法零字节（size=0）误判为大小元数据未知。

- **复用既有（不重写）**：`ModeRegistry` 可信快照、`PolicyGate.decide`、`LocalModeProvider`、D5/D6 已验收的授权 / 审计 / 确认机制、隔离库 / `tmp_path` / conftest 口径；既有 E1 的错误分类、远端模型、规范化、Cloudreve / S3 适配器解析与对账七档结论保留。
- **本轮新增**：`src/ncm2/cloud/authorizer.py`（受控授权端口）、`src/ncm2/cloud/read_service.py`（只读服务门面）；`context.py` 新增槽位与装配方法，`ui/app.py` 接入真实装配链。
- **本轮未接**：真实 HTTP 传输层、真实凭据管理、UI / 任务中心云端入口；全部远端交互经注入内存 mock transport，内置隔离配置只指向 `example.test` 保留域。

### 18.2 源码事实（模块与口径）

**`authorizer.py`（受控授权端口，新增）**

- `CloudReadAuthorizer` Protocol：`check_read(*, object_count=None)`。
- `PolicyCloudReadAuthorizer(gate, registry)`：生产授权器。`gate` / `registry` 任一为 `None` 构造期即抛 `CloudAccessDeniedError`（kind=`context_unavailable`），不留可放行的只读端口；`check_read` 固定 `action=CLOUD_READ`、`category=CLOUD`、`scope=Scope.ALL`，`decision.allowed` 为假抛 `CloudAccessDeniedError`。
- 动作固定 `CLOUD_READ`：不接受调用方把 `CLOUD_UPLOAD` / DOWNLOAD / SYNC 等写动作冒充只读；模式 / 授权只取自注入的注册表 Provider 快照，不提供可伪造当前模式的参数入口。
- `IsolatedTestAuthorizer`：空 `check_read`，仅隔离测试显式构造使用；文档与类名明确不作为生产回退路径，`isolated_test` 等测试标记不影响生产装配路径自动启用。

**`read_service.py`（只读服务门面，新增）**

- `CloudReadService(gate, registry, *, transports=None, configs=None)`：内部用 `PolicyCloudReadAuthorizer` 绑定既有闸门 / 注册表；`_normalized_backend` 归一枚举或值字符串；`register_transport(backend, transport)` 登记隔离传输。
- 只读入口：`list_remote(backend, prefix, cursor)`、`head_object(backend, key)`、`reconcile(*, backend, db, local_items, remote_prefix)`；未注册传输抛 `CloudRequestFailedError`（kind=`transport_unavailable`），不联网。
- 内置隔离配置：S3 兼容 `https://s3.example.test`、Cloudreve `https://cloudreve.example.test`，`credential_ref=""`，不持有凭据明文；无上传 / 下载 / 删除 / 覆盖 / 移动 / 复制 / 迁移方法。

**适配器收口（`cloudreve.py` / `s3.py`，改动）**

- 构造签名由 `(config, transport)` 改为 `(config, transport, authorizer)`；`_request` 首行 `self._authorizer.check_read()`，通过后才调底层 `transport.request`。
- 授权拒绝在触达传输前抛出，拒绝路径 mock transport 调用次数为零；绕过 `ReconcileEngine` 直调 `list_dir` / `head_object` 同样先过授权端口。
- 解析纯函数、分页口径、路径规范化、ETag 不当 SHA-256、S4 构造期拦截等 E1 既有行为保留；未新增任何写方法。

**`context.py`（依赖容器，改动）**

- `_SLOTS` 白名单新增 `"cloud_read_service"`；`attach_cloud_read_service()`：先取 `mode_registry` / `policy_gate`，任一未挂载即在装配期抛 `RuntimeError` fail-closed；构造 `CloudReadService(gate, registry)` 挂槽返回。

**`ui/app.py`（真实装配链，改动）**

- 装配顺序：`attach_policy_gate()` → `attach_cloud_read_service()` → `attach_protected_entry(...)`；服务挂到 `self.cloud_read_service`，**未**传入 `MainWindow` 构造参数，任务中心 / UI 不持有云端服务引用。
- 装配不主动发起请求：首次只读调用才经授权端口核验 `CLOUD_READ`；不为装配默认启用云端访问，不接真实传输 / 凭据。

**`reconcile.py`（对账引擎，改动）**

- 构造由 `(adapter, *, gate=None, registry=None, isolated_test=False)` 改为 `(adapter, *, isolated_test=False)`；引擎不再重复持有闸门 / 注册表，授权由适配器内置授权端口兜底。
- `reconcile` 远端异常分类：`CloudAccessDeniedError` 向上抛出（授权拒绝不归入 `REMOTE_READ_FAILED`）；其余 `CloudError` 仍整批标 `REMOTE_READ_FAILED`、`incomplete=True`，不误判远端缺失。
- 零字节修复：`size=file_row.size if file_row.size is not None else None`；仅 `None` 表示大小未知，合法 `0` 作为有效值保留。

### 18.3 测试清单（`tests/test_d7_e1_r1_cloud_read_assembly.py`，11 例）

| # | 用例 | 断言对象 |
|---|---|---|
| 1 | `test_cloud_read_service_assembled_in_real_application` | 经 `main.create_application` 真实启动；`app.cloud_read_service` 为 `CloudReadService`，与上下文槽同一实例；授权器复用既有 `policy_gate` 与 `app._registry` 同一实例 |
| 2 | `test_no_cloud_entry_exposed_to_ui` | `MainWindow` 构造参数不含 `cloud_read_service`；公开方法名不含云端入口（`list_remote` / `head_object` / `reconcile` / `upload` / `cloudreve` / `s3` 等）；窗口实例不持云端服务引用 |
| 3 | `test_home_allows_read_transport_receives_request` | HOME / rw 放行：授权端口通过，mock transport 收到只读请求；全部请求方法为 GET / HEAD |
| 4 | `test_office_denies_read_transport_zero` | OFFICE 受控拒绝：授权端口在触达传输前抛 `CloudAccessDeniedError`，`transport.calls == []` |
| 5 | `test_unavailable_context_denies_transport_zero` | 空库首启权威上下文 `available=False`：授权端口按不可用拒绝，`transport.calls == []` |
| 6 | `test_production_missing_source_authorizer_fails_closed` | 生产缺闸门 / 注册表：`PolicyCloudReadAuthorizer(None, None)` 构造期抛 `CloudAccessDeniedError` |
| 7 | `test_direct_adapter_call_cannot_bypass_gate_office` | 绕过引擎直调 Cloudreve / S3 适配器 `list_dir` / `head_object`：OFFICE 拒绝，两个适配器各自 `transport.calls == []` |
| 8 | `test_engine_call_also_protected_office` | 经 `ReconcileEngine` 调用：适配器内置授权端口兜底，抛 `CloudAccessDeniedError`，`transport.calls == []` |
| 9 | `test_zero_byte_file_size_preserved` | `BookFileRow.size=0`：`collect_local_inventory` 输出 `LocalItem.size == 0` 且 `is not None`，不误判大小缺失 |
| 10 | `test_service_has_no_real_transport_assembled` | `CloudReadService(gate, registry)` 无 transports 注入：`list_remote` 抛 `CloudRequestFailedError`（transport_unavailable），不联网 |
| 11 | `test_isolated_test_authorizer_is_explicit_only` | `IsolatedTestAuthorizer` 可显式构造、空核验；该豁免形态不在生产装配路径自动启用 |

### 18.4 双端实测结果（实际运行，非旧日志替代）

#### 18.4.1 Linux（vm，offscreen）

- 环境：Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`。
- 编译 / 导入：py_compile cloud 包 + `context.py` / `ui/app.py` + 两测试文件 OK；`ncm2.cloud` 导入 OK，无循环导入。
- R1 受控装配 / 授权收口 / 零字节隔离测试：**11 passed**（2.69s，0 failed）。
- E1 既有 27 例回归（夹具随授权端口签名更新）：**27 passed**；合并 E1 + R1 **38 passed**。
- D 批次已验收机制定向回归（production_gate / r2_application_boot / r2_trusted_mode / policy_gate）：**40 passed**（0 failed，未重写 D5/D6）。
- 全量：**871 passed, 1 warning**（97.15s，0 failed）；警告为既有 `test_ingest_archive.py` zipfile 重复名 UserWarning，非本轮引入。

#### 18.4.2 Windows（隔离副本 `%TEMP%\ncm2-win-check`，实际取证）

- 环境：Windows AMD64；Python 3.13.16；pytest 9.2.0；SQLAlchemy 2.1.10；git 2.56.1.windows.1；**PySide6 未安装**。取证时间 2026-12-23 10:39:33 +08:00；基线 `origin/main=88437f9`，checkout 后取证，工作区干净，副本内不提交。
- E1 既有 27 例回归：**27 passed**（2.96s，0 failed，0 skipped）。云端层纯标准库 + SQLAlchemy 只读采集，不经 `ui/app.py` 装配链，不依赖 PySide6。
- R1 隔离可跑子集（不经真实装配链的 6 例）：**6 passed, 5 deselected**（1.06s，0 failed）。
- **未覆盖**：R1 真实装配 5 例（#1/#2/#3/#4/#5）经 `main.create_application` 真实实例化 `Ncm2Application`，导入链触发 `app.py:16` 的 `from PySide6.QtWidgets import QApplication`，副本未装 PySide6，运行即被 `ModuleNotFoundError: No module named 'PySide6'` 阻断；全文件结果 6 passed / 5 failed（5 例失败均为环境阻断，非断言失败）。该 5 例以 Linux offscreen 实测为准，**不以 Linux 结果冒充 Windows 通过**。
- D 非启动类定向子集（production_gate / r2_trusted_mode / policy_gate）：**74 passed**（4.20s，0 failed）。
- 沿用既有平台限制（不在本轮销账）：C1/C2 PySide6 未装；C3 audit journal 目录句柄 Errno 13（7 例）；C4 软链 WinError 1314（2 failed + 1 skip）。
- 完整取证见 Windows 日志 `stage2d-impl_D7-批次E1-R1_cloud_read_assembly_windows_实测_result.txt`。

### 18.5 提交链与 Raw 核验

| 序 | 笔类型 | 完整 SHA | 父 SHA | numstat |
|---|---|---|---|---|
| 1 | 源码（authorizer / read_service / 适配器收口 / context / app / reconcile） | `3b9d2045344dddaa7c0b33559742fe8d6d4dd5f9` | `d750afc8bdab08865db45fbbdef97d07bbd6dd8f` | 8 文件，+316 / −50 |
| 2 | 隔离测试（R1 新增 1 文件 + E1 夹具更新 1 文件） | `e2332892cba21b91809cb5968ba70293c90ddb7a` | `3b9d2045344dddaa7c0b33559742fe8d6d4dd5f9` | 2 文件，+369 / −37 |
| 3 | Linux 日志 | `88437f9c799907931d62a0d6390b7c61ad4deb05` | `e2332892cba21b91809cb5968ba70293c90ddb7a` | 1 文件，+98 / −0 |
| 4 | Windows 日志 | `54b3e78469153a14b258acbdaaccb7fa1b52634b` | `88437f9c799907931d62a0d6390b7c61ad4deb05` | 1 文件，+87 / −0 |
| 5 | 台账（十八章，本笔） | 见提交后 `git show --numstat` | `54b3e78469153a14b258acbdaaccb7fa1b52634b` | 1 文件，见提交后 numstat |

提交链连续：`d750afc → 3b9d204 → e233289 → 88437f9 → 54b3e78 → 台账笔`；祖先链未改写，远端 `main` 指针与本地 HEAD 一致后推送。

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；中文文件名路径段 `urllib.parse.quote(seg, safe="")` 分段编码；下列各笔固定 SHA 核验均为 HTTP 200，下载字节 = 本地字节，下载 SHA-256 = 本地 SHA-256。

#### 18.5.1 笔1 源码 Raw 核验（固定 `3b9d204`，相对 `ncm2/src/ncm2/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `cloud/__init__.py` | 2238 | `7742b47552cfd5d052359b596d8f9446c80594d8932ac7b13fcc838c7285b822` |
| `cloud/authorizer.py` | 3300 | `bb20a7bb555581e8cabb2a8b2a58023c5f76d8897156fc0c4a65916e1e6c201c` |
| `cloud/cloudreve.py` | 8844 | `e5babe57f926f7f63168982075ac2ebef0c3ff25c30e5908247b10fa85cdd7e2` |
| `cloud/read_service.py` | 6365 | `8c8d8cb05b9be10ba5dae6479a4d4069a17fe161404d52235b373d87808e1ed1` |
| `cloud/reconcile.py` | 11578 | `436a56e21fa0bda223fad5371040b10fa3940f69e4daa1775bab33409b4f0764` |
| `cloud/s3.py` | 8482 | `bf89b9de4ba4ab9bb4ff17dae306f69f556ddd9129701fb6c04399741a4f4984` |
| `context.py` | 12665 | `9171a553b0124ae1841aed775eeec4b9b8024e3d76ab4efd26b23cb8036d254d` |
| `ui/app.py` | 7147 | `83640c37a258b5e36a18a018b2613e1c71c08c3b7e939253c6550710cbc03295` |

#### 18.5.2 笔2 测试 Raw 核验（固定 `e233289`，相对 `ncm2/tests/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `test_d7_e1_cloud_reconcile.py` | 24591 | `b10a82076d0ad56cc320200581401e9ba14241a1b48ac098e3c26c4a2f7a0e38` |
| `test_d7_e1_r1_cloud_read_assembly.py` | 11870 | `dec15608eec7996a02ac9c7f0807e13843464b9200e180dbc790f7e2cd7a3790` |

#### 18.5.3 笔3 Linux 日志 Raw 核验（固定 `88437f9`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次E1-R1_cloud_read_assembly_result.txt` | 7440 | `bd8d04599936a9d27155ce812744a8f49010f0ba1ebada1a1c6a492116262f05` |

#### 18.5.4 笔4 Windows 日志 Raw 核验（固定 `54b3e78`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次E1-R1_cloud_read_assembly_windows_实测_result.txt` | 6285 | `47708392fb62699174df770249dc83561b66d61130761347fd4ebf834bf79589` |

> 台账文件自身随台账笔更新；其 Raw 以最后一笔固定 SHA 为准，不在本表列历史快照哈希，避免台账内容与其自身哈希互相漂移。

### 18.6 边界与挂账沿用

- 仅使用隔离库、隔离目录与临时测试数据；未触碰约三万本正式资料；未连接真实小蓝云盘 / 缤纷云 / 小蓝 S4；无真实上传 / 下载 / 删除 / 覆盖 / 移动 / 复制 / 迁移；未使用真实云端凭据。
- 未重写 `ModeStateStore` / `ModeRegistry` / `AppContext` / `Ncm2Application`；未改 D-2、D-3、D-4；未改 D5 / D6 已验收授权、审计、确认与执行机制；生产 fail-closed 未改为默认放行。
- 云端服务只装配到应用上下文槽位，不传入 `MainWindow` / 任务中心；服务不装配真实传输 / 凭据，内置隔离配置仅指向 `example.test` 保留域；`isolated_test` 标记与 `IsolatedTestAuthorizer` 不进生产回退路径。
- Cloudreve v4 真实端点路径 / 字段名、S3 兼容真实签名头与 ETag 语义本轮按通用协议建模；真实联调归后续批次，不在本轮假定远端就绪。
- 小蓝 S4 保持暂停，构造期拦截，不发任何请求；本轮不提供真实云端访问入口，不因只读绕过既有模式权限。
- 跨进程 / 跨机器分布式并发定序、多端授权同步仍不在本轮，沿用历史挂账；Windows PySide6 未装（C1/C2）、audit journal 目录句柄（C3）、软链特权（C4）沿用，不在本轮销账。
- 状态：ChatGPT 独立复核通过（2026-12-23，基线 `4b95adc`）；R1 源码 / 测试 / 日志 / 台账 / 提交链经独立复核。E1 / R1 完成不代表允许真实云端操作；本批通过仅表示受控装配 / 授权收口 / 零字节清单在隔离环境具备验收证据，真实云盘上传尚未验证。

## 十九、D7 批次 E2：云端上传、核验与补缺（隔离编排）

> 状态：待 ChatGPT 独立复核（2026-12-23）。开工基线 E1/R1 验收通过最终提交 `4b95adc`；归档修正笔 `8d91de6`。本批只在隔离库 + 内存 mock transport 内建立可测试、可恢复、可核验的上传 / 补缺工作流，不连真实云盘、不持真实凭据、不触碰正式资料。
> 本批完成不代表允许真实云端操作，也不代表 E3 已经开始；"隔离 mock 上传通过"与"真实云端上传尚未验证"须明确区分。

### 19.1 本轮目标、复用与新增边界

在 E1 只读对账（`CloudReadService` / `ReconcileEngine` / 七档 `MatchStatus`）之上，建立上传任务模型与状态机、上传传输抽象、基于对账结果的补缺队列、失败恢复与幂等、上传前 / 后完整性核验，复用既有 CLOUD_UPLOAD 授权、审计与确认机制。

- **复用既有（不重写已验收机制）**：`ModeRegistry` 可信快照、`PolicyGate.decide` 闸门矩阵、`GrantService` 授权草稿 / 预览 / 确认 / 核验 / 占用 / 撤销、`AuditService` 意图持久化 / 启动登记 / 闭环、`HashService` 哈希、E1 对账报告与远端对象模型、隔离库 / `tmp_path` / conftest 口径。
- **本轮新增**：`src/ncm2/cloud/upload_model.py`（任务模型 / 状态机 / 候选分流 / 幂等键）、`src/ncm2/cloud/upload_transport.py`（上传传输抽象与分块 / 回执）、`src/ncm2/cloud/upload_service.py`（编排服务）；ORM 新增 `upload_tasks` 表与状态 / 核验结论常量；`context.py` 新增 `cloud_upload_service` 槽位与受控装配方法；`ui/app.py` 接入真实装配链（不开放入口）。
- **本轮未接**：真实 HTTP 上传 / 删除 / 覆盖 / 移动 / 复制 / 迁移、真实凭据管理、UI / 任务中心云端写入口；`transports` 装配留空，命中未注册后端即阻断，不联网。
- **确认的既有死路（沿用事实，不再尝试）**：`HIGH_RISK_ACTIONS` 仅含 `CLOUD_DELETE` / `LOCAL_DESTRUCTIVE`，`ConfirmService.issue` 对非高风险动作抛 `ConfirmMismatchError`；CLOUD_UPLOAD 不走 ConfirmService 高风险一次性凭证通道，上传二次确认复用 GrantService 自身 `submit_request → finalize_preview → confirm → verify → consume` 链路。

### 19.2 源码事实（模块与口径）

**`upload_model.py`（任务模型 / 状态机 / 分流，新增）**

- `UploadStage`：`QUEUED / PREVIEWED / AUTHORIZED / UPLOADING / VERIFYING / COMPLETED / FAILED / ABORTED / UNKNOWN`，与 `upload_tasks.status` 留痕口径一致；`TERMINAL_STAGES = {COMPLETED, ABORTED}`（终态不得被静默改写），`RECOVERABLE_STAGES = {FAILED, UNKNOWN}`（可在重新核验 / 授权后受控重试）。
- `VerifyState`：`UNVERIFIED / MATCHED / HASH_UNAVAILABLE / MISMATCH`。
- `LocalSnapshot`：`book_id / file_id / normalized_path / title / author / sha256 / size / source_path / version_snapshot`；`identity_fingerprint` 拼接本地身份指纹；`identity_complete` 判定身份是否可判定。`size=None` 表示大小未知，`0` 是合法零字节，不压成未知。
- `UploadCandidate`：`snapshot / backend / target_path / source_status / basis / needs_overwrite`；`idempotency_key` = sha256(后端 + 规范化目标路径 + 本地身份指纹[哈希|大小])，路径相同但身份不同不算同一任务。
- `ExcludedCandidate`：被排除项的路径 / 对账状态 / 排除依据 / book_id / remote_key。
- `UploadPlan`：`eligible / excluded / backend`，`local_count` 给出本地命中数。
- `classify_for_upload(report, backend, *, target_prefix="")`：把 E1 对账报告分流。合格入队仅 `REMOTE_MISSING`（`needs_overwrite=False`）与 `IDENTITY_MISMATCH`（`needs_overwrite=True`，须授权 + 二次确认，不自动覆盖）；`MATCHED / LOCAL_MISSING / INCOMPLETE_METADATA / IDENTITY_CONFLICT / REMOTE_READ_FAILED` 全部排除并记录依据；`REMOTE_READ_FAILED` 不得误判为远端缺失。

**`upload_transport.py`（上传传输抽象，新增）**

- `UploadResult`：`ok / status / etag / remote_size` 等回执字段；`iter_chunks(data, chunk_size)` 分块流式迭代。
- `UploadTransport` Protocol：仅 `put_object(...)` 与 `head_object(backend, key)`；不定义 Put 之外的写方法，不暴露 Delete / Copy / Multipart Upload 等操作。真实 HTTP 传输归后续批次，本轮由内存 mock 实现该协议。

**`upload_service.py`（编排服务，新增）**

- 构造 `UploadService(db, *, gate, registry, grant_service=None, audit=None, transports=None, reader=None, hash_service=None)`；`gate` / `registry` 任一为 `None` 构造期即抛 `CloudAccessDeniedError`（kind=`context_unavailable`），生产缺可信权限来源 fail-closed，不留可放行上传服务。
- 编排入口：`build_plan(report, backend, target_prefix)` → `enqueue(candidate)` → `prepare(task_id)`（固化本地快照）→ `request_authorization(task_id, *, source, scope)` → `confirm_task(task_id)` → `execute(task_id)` → `recover_pending()`。
- 闸门核验 `_gate_check`：固定 `action=CLOUD_UPLOAD`、`category=CLOUD`、`scope` 由入参解析，`PolicyDecision.allowed` 为假即拒绝；OFFICE / 上下文不可用 / 缺 gate / registry 一律 fail-closed；拒绝路径在触达传输前抛出，mock transport 调用次数为零。动作固定 CLOUD_UPLOAD，不接受把 CLOUD_READ 冒充上传，也不反向用 CLOUD_UPLOAD 当 CLOUD_READ；模式只取自注入注册表快照，不提供可伪造当前模式的参数入口。
- 授权链路：`request_authorization` 先过闸门，再经 GrantService `submit_request` + `finalize_preview`，并 `_begin_intent` 持久化审计意图；意图无法持久化即撤销授权草稿并 `_abort`（audit_unavailable），不进入执行。`confirm_task` 经既有 grant 确认通道签发授权。`execute` 取 `GrantRecord` 真实 `param_digest / preview_digest` 回传 `verify`（只读核验绑定，不占用），启动资格经 `audit.mark_started` 可靠登记后才上传；`consume` 原子占用授权。
- 执行前复读源文件 `_recheck_source`：与 prepare 快照比对，源变化 → `_abort`（source_changed），不沿用过期快照；阻断留痕后返回 `None`，不抛未捕获异常。
- 上传后核验 `_verify_remote`：远端有 SHA-256 才比指纹 + 大小；远端无哈希（ETag / 空）→ `HASH_UNAVAILABLE`（ETag 不当 SHA-256）；大小矛盾 → `MISMATCH`，回填 `verify_state`、撤销授权、闭环 FAILED，不报完成；`MATCHED` 才闭环 `COMPLETED`。
- 中断恢复 `recover_pending`：扫描 `UNKNOWN / UPLOADING / FAILED` 等不确定任务，先 `head_object` 核验远端现状再定——远端匹配 → COMPLETED；远端不存在 → FAILED 待重试；身份不确定 / 矛盾 → ABORTED，不盲目重放或覆盖远端对象。

**`library/orm.py`（数据留痕，改动）**

- 新增 `upload_tasks` 表 `UploadTaskRow`：`task_id`（主键）、`idempotency_key`（唯一约束 `uq_upload_idempotency`）、`backend / target_path / source_path / book_id / file_id / local_sha256 / local_size / version_snapshot / status / phase / checkpoint_bytes / remote_etag / remote_size / remote_fingerprint / fingerprint_algorithm / verify_state / grant_id / intent_id / fail_reason / error_kind / attempts / created_at`。
- `local_size` / `remote_size` 可空：`None` = 大小未知，`0` = 合法零字节；上传状态常量 `QUEUED / PREVIEWED / AUTHORIZED / UPLOADING / VERIFYING / COMPLETED / FAILED / ABORTED / UNKNOWN`，核验结论常量 `UNVERIFIED / MATCHED / HASH_UNAVAILABLE / MISMATCH`。

**`context.py` / `ui/app.py`（受控装配，改动）**

- `_SLOTS` 白名单新增 `cloud_upload_service`；`attach_cloud_upload_service(database=None)`：先取 `mode_registry` / `policy_gate`，任一未挂载即在装配期抛 `RuntimeError` fail-closed；复用既有 `grant_service` / `audit_service` / `db_session`，`transports=None`、`reader=None`，挂槽返回。
- 装配顺序：`attach_policy_gate()` → `attach_cloud_read_service()` → `attach_cloud_upload_service(db)` → `attach_protected_entry(...)`；上传服务挂到 `self.cloud_upload_service`，**未**传入 `MainWindow` 构造参数，任务中心 / UI 不持有云端写服务引用。装配不主动发起请求，不为装配默认启用云端访问，不接真实传输 / 凭据。

### 19.3 测试清单（`tests/test_d7_e2_upload_service.py`，20 例）

| # | 用例 | 断言对象 |
|---|---|---|
| 1 | `test_upload_success_matched` | 远端有 SHA-256，指纹 + 大小一致 → COMPLETED，核验 MATCHED，授权占用、审计闭环 SUCCESS |
| 2 | `test_upload_remote_mismatch_not_completed` | 远端指纹 / 大小不一致 → 核验 MISMATCH，任务 FAILED、授权撤销、不报完成 |
| 3 | `test_upload_etag_only_is_hash_unavailable` | 远端仅 ETag 无 SHA-256 → HASH_UNAVAILABLE，ETag 不被当作 SHA-256 比对 |
| 4 | `test_upload_size_mismatch_without_hash` | 无哈希但大小矛盾 → MISMATCH，不误判通过 |
| 5 | `test_recover_remote_present_matched` | 重启恢复：远端已存在且身份匹配 → 判 COMPLETED，不重复上传 |
| 6 | `test_recover_remote_absent_keeps_failed` | 重启恢复：远端不存在 → FAILED 待重试，不盲目重放 |
| 7 | `test_recover_remote_conflict_aborts_without_overwrite` | 重启恢复：身份冲突 / 不确定 → ABORTED，不自动覆盖远端 |
| 8 | `test_enqueue_idempotent_same_identity` | 同身份重复入队命中幂等键，不新建任务 |
| 9 | `test_enqueue_same_path_different_identity_is_new_task` | 同路径不同身份 → 新任务，不按路径去重 |
| 10 | `test_source_changed_after_prepare_aborts` | prepare 后源文件变化 → ABORTED(source_changed)，不用过期快照上传 |
| 11 | `test_office_upload_denied_zero_transport` | OFFICE 受控拒绝：触达传输前阻断，mock transport 调用次数为零 |
| 12 | `test_context_unavailable_zero_transport` | 权威上下文不可用：按不可用拒绝，transport 调用次数为零 |
| 13 | `test_missing_gate_or_registry_fails_closed` | 生产缺闸门 / 注册表：构造期 fail-closed，不留可放行上传服务 |
| 14 | `test_execute_without_grant_blocked` | 无授权记录 / 授权记录已不存在：阻断上传，不触达传输 |
| 15 | `test_audit_unavailable_aborts_zero_transport` | 审计意图不可靠持久化：撤销草稿并 ABORTED，transport 调用次数为零 |
| 16 | `test_zero_byte_size_zero_preserved` | 零字节本地文件 `size == 0` 且 `is not None`，不误判元数据缺失 |
| 17 | `test_size_unknown_is_none_not_zero` | 大小未知落 `None`，不被压成 0 |
| 18 | `test_classify_split_by_reconcile_status` | 七档对账分流：仅 REMOTE_MISSING / IDENTITY_MISMATCH 入队，其余排除并记依据 |
| 19 | `test_read_failure_not_misclassified_missing` | REMOTE_READ_FAILED 不入队，不被误判为远端缺失 |
| 20 | `test_upload_service_assembled_in_real_application` | 经 `main.create_application` 真实启动；`app.cloud_upload_service` 为 `UploadService`，复用既有 gate / registry / grant / audit；UI / 任务中心不持写入口 |

### 19.4 双端实测结果（实际运行，非旧日志替代）

#### 19.4.1 Linux（vm，offscreen）

- 环境：Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`。
- E2 隔离编排测试：**20 passed**（3.91s，0 failed）。
- E1 / R1 既有回归：**38 passed**（3.41s，0 failed；E1 27 + R1 11）。
- D 批次已验收机制定向回归：**40 passed**（6.58s，0 failed，未重写 D5/D6）。
- 全量：**891 passed, 1 warning**（110.22s，0 failed；既有 871 + E2 20）；警告为既有 `test_ingest_archive.py` zipfile 重复名 UserWarning，非本轮引入。

#### 19.4.2 Windows（隔离副本 `%TEMP%\ncm2-win-check`，实际取证）

- 环境：Windows AMD64；Python 3.13.16；pytest 9.2.0；SQLAlchemy 2.1.10；git 2.56.1.windows.1；**PySide6 未安装**。取证时间 2026-12-23 11:12:36 +08:00；基线 `origin/main=bdddde53`，checkout 后取证，副本内不提交。
- E2 服务层可跑子集：**19 passed, 1 failed**（3.57s，0 断言失败；1 例失败为 PySide6 环境阻断，非断言失败）。E2 服务层为纯标准库 + SQLAlchemy + 既有安全服务，不经 `ui/app.py` 装配链，不依赖 PySide6。
- **未覆盖**：E2 真实装配 1 例（#20）经 `main.create_application` 真实实例化 `Ncm2Application`，导入链触发 `app.py:16` 的 `from PySide6.QtWidgets import QApplication`，副本未装 PySide6，运行即被 `ModuleNotFoundError: No module named 'PySide6'` 阻断；该例以 Linux offscreen 实测为准，**不以 Linux 结果冒充 Windows 通过**。
- E1 既有 27 例回归：**27 passed**（1.89s，0 failed）。R1 隔离可跑子集：**6 passed, 5 deselected**（0.97s，R1 真实装配 5 例沿用既有 PySide6 阻断记录）。D 非启动类定向子集：**74 passed**（4.31s，0 failed）。
- 沿用既有平台限制（不在本轮销账）：C1/C2 PySide6 未装；C3 audit journal 目录句柄 Errno 13；C4 软链 WinError 1314（2 failed + 1 skip）。
- 完整取证见 Windows 日志 `stage2d-impl_D7-批次E2_upload_service_windows_实测_result.txt`。

### 19.5 提交链与 Raw 核验

| 序 | 笔类型 | 完整 SHA | 父 SHA | numstat |
|---|---|---|---|---|
| 1 | 源码（upload_model / upload_transport / upload_service / orm / context / app / `__init__` 导出） | `231037cb63b134f98b9ffec7e33461c6122c8c27` | `8d91de6eb9467fc25f7cc2b767e59a9afcc3dfce` | 7 文件，+1027 / −4 |
| 2 | 隔离测试（E2 新增 1 文件） | `767e5f59c6806b953b23f3f83170583e3916b88a` | `231037cb63b134f98b9ffec7e33461c6122c8c27` | 1 文件，+744 / −0 |
| 3 | Linux 日志 | `bdddde53fbb1e878621fa3c31a739307c0cb9744` | `767e5f59c6806b953b23f3f83170583e3916b88a` | 1 文件，+135 / −0 |
| 4 | Windows 日志 | `dd27d935a8bc815459724cb63df6ed7f1524e561` | `bdddde53fbb1e878621fa3c31a739307c0cb9744` | 1 文件，+86 / −0 |
| 5 | 台账（十九章，本笔） | 见提交后 `git show --numstat` | `dd27d935a8bc815459724cb63df6ed7f1524e561` | 1 文件，见提交后 numstat |

提交链连续：`8d91de6 → 231037c → 767e5f5 → bdddde5 → dd27d93 → 台账笔`；祖先链未改写，远端 `main` 指针与本地 HEAD 一致后推送。

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；中文文件名路径段 `urllib.parse.quote(seg, safe="")` 分段编码；下列各笔固定 SHA 核验均为 HTTP 200，下载字节 = 本地字节，下载 SHA-256 = 本地 SHA-256。

#### 19.5.1 笔1 源码 Raw 核验（固定 `231037c`，相对 `ncm2/src/ncm2/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `cloud/__init__.py` | 3122 | `f10733416cbf8398c9a242f4edb4467cd53d1448a4012a21893b4ad5e4c677c1` |
| `cloud/upload_model.py` | 8702 | `562736bf98fe8336b2906bd4199971801e4eac9e3fd02aebcfe562ce5481c60b` |
| `cloud/upload_service.py` | 23956 | `32746fe79ac5994d6c75e85b7f589b5624ba5aca69a2c3be2ffb9761ddef1588` |
| `cloud/upload_transport.py` | 2644 | `f1a29614c88faf38b702d7c803f4aa67f283bb02f20b56c353b45d74c1d4ece3` |
| `context.py` | 14291 | `cee585aab99c71fc19598eeec05b090a9269665e28e51de9d7e408cbb3cd42b1` |
| `library/orm.py` | 28108 | `0b31108b3309db4b01170ea9f574fba89a302b797178f19428330153cba7a032` |
| `ui/app.py` | 7455 | `bd9bb810c94391dab5ebfd2ce733cb51b5fa24ae3b944d561734ce58c52d5fb9` |

#### 19.5.2 笔2 测试 Raw 核验（固定 `767e5f5`，相对 `ncm2/tests/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `test_d7_e2_upload_service.py` | 29811 | `7973a541a50767b63130cc804c262a7100daba521a39ded514a2771b7738b302` |

#### 19.5.3 笔3 Linux 日志 Raw 核验（固定 `bdddde5`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次E2_upload_service_result.txt` | 10814 | `05c829c50cd0774d54ea1e37f3715553300c3479b460d6c98ef3c238c09db6f7` |

#### 19.5.4 笔4 Windows 日志 Raw 核验（固定 `dd27d93`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次E2_upload_service_windows_实测_result.txt` | 6963 | `a6a72bd56a42c0d325a4482e8b8ad698c843b131cc87163f2e49cbb883c4082f` |

> 台账文件自身随台账笔更新；其 Raw 以最后一笔固定 SHA 为准，不在本表列历史快照哈希，避免台账内容与其自身哈希互相漂移。

### 19.6 边界与挂账沿用

- 仅使用隔离库、隔离目录与临时测试数据；未触碰约三万本正式资料；未连接真实小蓝云盘 / 缤纷云 / 小蓝 S4；无真实上传 / 下载 / 删除 / 覆盖 / 移动 / 复制 / 迁移；未使用真实云端凭据。
- 未重写 `ModeStateStore` / `ModeRegistry` / `AppContext` / `Ncm2Application`；未改 D-2、D-3、D-4；未改 D5 / D6 已验收授权、审计、确认与执行机制；生产 fail-closed 未改为默认放行。
- 上传服务只装配到应用上下文槽位，不传入 `MainWindow` / 任务中心；服务不装配真实传输 / 凭据，`transports` 留空，命中未注册后端即阻断；`isolated_test` 等测试标记不影响生产装配路径自动启用。
- 授权动作固定 `CLOUD_UPLOAD`，闸门矩阵 OFFICE 拒绝 / HOME 放行；上传二次确认走 GrantService 自身通道，不复用 ConfirmService 高风险一次性凭证（该通道对 CLOUD_UPLOAD 抛 ConfirmMismatchError，属既有事实）。
- Cloudreve v4 真实端点路径 / 字段名、S3 兼容真实签名头与 ETag 语义、真实分块 / 断点续传协议本轮按通用协议建模；真实联调归后续批次，不在本轮假定远端就绪。
- 小蓝 S4 保持暂停，不发任何请求；本轮不提供真实云端访问入口，不因上传编排而绕过既有模式权限。
- 跨进程 / 跨机器分布式并发定序、多端授权同步、真实断点续传与分片上传协调仍不在本轮，沿用历史挂账；Windows PySide6 未装（C1/C2）、audit journal 目录句柄（C3）、软链特权（C4）沿用，不在本轮销账。
- 状态：待 ChatGPT 独立复核（2026-12-23）。E2 完成不代表允许真实云端操作；本批通过仅表示上传 / 补缺编排、状态机、核验、恢复幂等与权限审计复用在隔离环境具备验收证据，真实云盘上传尚未验证，E3 尚未开始。

## 二十、D7 批次 E2 · R1：零字节大小核验 + 版本身份贯通（定向修复）

> 状态：待 ChatGPT 独立复核（2026-12-23）。开工基线 E2 主体台账笔 `5a72b12`；本批只修复复核确认的两个缺口，不重做 E2，不重写 UploadService / 状态机 / ORM / 权限服务。仍在隔离库 + 内存 mock transport 内验证，不连真实云盘、不持真实凭据、不触碰正式资料。
> 本批为定向整改：既有 E2 主体结论未被宣告通过；"隔离 mock 上传通过"与"真实云端上传尚未验证"须明确区分，E3 尚未开始。

### 20.1 复核缺口与本轮目标

E2 主体源码与隔离测试经初步独立复核暂不验收，确认两个缺口，本轮只修这两点：

1. **零字节文件大小核验被跳过**：`UploadService.prepare()` 用 `row.local_size and size != row.local_size` 真值判断，合法零字节 `local_size=0` 被 `and` 短路、跳过大小比较。
2. **版本快照传递丢失**：`LocalSnapshot` 定义了 `version_snapshot`，但 E1 对账对象构造链路未携带该字段；上传任务与授权绑定未贯通版本身份。

- **方案拍板（方案 1：上传编排层补查，不改 E1）**：E1 `LocalItem` 与对账采集层保持不变；E2 在候选进入授权前，按 `book_id + sha256 + size` 到 `book_versions` 查询真实 `version_id`，贯通 `book_versions → UploadTask.version_snapshot → GrantObject → 授权预览 → 执行前复核`。
- **版本身份硬约束**：只使用库内真实存在的 `version_id`，禁止路径 / 哈希 / 自造编号冒充版本 ID；查询必须唯一命中，零条 / 多条 / 字段缺失 / 大小未知 / 版本号为空一律 fail-closed，不猜测、不任选；授权对象绑定具体版本身份，两个不同 `version_id` 不被视为同一授权对象；授权后、实际执行前重新核对版本身份，变化即阻断并要求重新授权；查询失败 / 字段缺失 / 身份不确定时不继续授权或上传。
- **复用既有（不重写）**：`ModeRegistry` 可信快照、`PolicyGate` 闸门、`GrantService` 授权闭环、`AuditService` 意图持久化、E1 对账报告与远端对象模型、既有 `GrantObject` 对象指纹（已纳入 `version_snapshot`）。

### 20.2 源码事实（模块与口径）

**`upload_service.py`（编排服务，定向改动；未改 E1 / ORM 表结构）**

- **缺口一 · 零字节大小核验**：`prepare()` 大小判断由 `if row.local_size and size != row.local_size:` 改为 `if row.local_size is not None and size != row.local_size:`；仅 `None` 表示大小未知，合法零字节 `0` 参与比较，不被真值判断短路跳过。前置证据判断（哈希缺失或大小未知 → `metadata_incomplete`）与哈希核验分支保持不变；`_recheck_source()` 执行前复读此前已是 `is not None` 口径，本轮未改。
- **缺口二 · 版本身份贯通**：
  - 新增静态方法 `_resolve_version_id(session, *, book_id, sha256, size)`：按 `book_id + sha256 + size` 查 `book_versions`；`book_id` / `sha256` 空或 `size is None` → `None`；查询异常 → `None`；结果数 `!= 1` → `None`；`version_id` 去空白后为空 → `None`。仅返回库内真实 `version_id`。
  - `request_authorization()`：闸门通过、`grant` 服务可用后先解析版本身份；`None` 即 `_abort(version_unresolved)`，不提交授权请求；命中后 `row.version_snapshot = version_id`，再构造授权对象并 `finalize_preview`（`snapshot_json=version_snapshot`）。
  - `execute()`：源复读、授权记录存在性核验之后、`verify` 之前，重查当前版本身份；`None` 或与 `row.version_snapshot` 不符 → `_abort(version_changed)`，不触达传输。版本重核刻意排在 `grant_missing` 检查之后，以免无授权例先报 `version_changed` 覆盖既有 `grant_missing` 断言。
  - `UploadTaskView` 新增 `version_snapshot: str` 字段，`_view(row)` 回填 `row.version_snapshot`，供测试经视图断言留痕。
- **对象绑定指纹**：`GrantObject` 指纹 / 摘要计算已纳入 `version_snapshot`（既有 `grant_service.py`）；不同 `version_id` 产生不同对象签名 / 摘要，授权绑定对齐自然拒绝跨版本对象，本轮未改该指纹算法。
- **未改动**：E1 `LocalItem` / `collect_local_inventory` 采集层；ORM `upload_tasks` / `book_versions` 表结构；D5/D6 授权、审计、确认与执行机制；`isolated_test` 测试标记不影响生产路径。

### 20.3 测试清单（`tests/test_d7_e2_upload_service.py`，26 例；既有 20 + R1 新增 6）

| # | 用例 | 断言对象 |
|---|---|---|
| 1 | `test_upload_success_matched` | 远端有 SHA-256，指纹 + 大小一致 → COMPLETED，核验 MATCHED，授权占用、审计闭环 SUCCESS |
| 2 | `test_upload_remote_mismatch_not_completed` | 远端指纹 / 大小不一致 → MISMATCH，FAILED、授权撤销、不报完成 |
| 3 | `test_upload_etag_only_is_hash_unavailable` | 仅 ETag 无 SHA-256 → HASH_UNAVAILABLE，ETag 不当 SHA-256 |
| 4 | `test_upload_size_mismatch_without_hash` | 无哈希但大小矛盾 → MISMATCH |
| 5 | `test_recover_remote_present_matched` | 重启恢复：远端身份匹配 → COMPLETED，不重复上传 |
| 6 | `test_recover_remote_absent_keeps_failed` | 远端不存在 → FAILED 待重试，不盲目重放 |
| 7 | `test_recover_remote_conflict_aborts_without_overwrite` | 身份冲突 / 不确定 → ABORTED，不自动覆盖远端 |
| 8 | `test_enqueue_idempotent_same_identity` | 同身份重复入队命中幂等键 |
| 9 | `test_enqueue_same_path_different_identity_is_new_task` | 同路径不同身份 → 新任务 |
| 10 | `test_source_changed_after_prepare_aborts` | prepare 后源变化 → ABORTED(source_changed)，传输零调用 |
| 11 | `test_office_upload_denied_zero_transport` | OFFICE 拒绝，触达传输前阻断，mock transport 调用次数为零 |
| 12 | `test_context_unavailable_zero_transport` | 上下文不可用拒绝，transport 调用次数为零 |
| 13 | `test_missing_gate_or_registry_fails_closed` | 缺 gate / registry 构造期 fail-closed |
| 14 | `test_execute_without_grant_blocked` | 无授权记录 → ABORTED(grant_missing)，不触达传输 |
| 15 | `test_audit_unavailable_aborts_zero_transport` | 审计意图未持久化 → ABORTED(audit_unavailable)，传输零调用 |
| 16 | `test_zero_byte_size_zero_preserved` | 零字节 `size == 0` 且 `is not None`，不误判缺失（0→0 既有例） |
| 17 | `test_size_unknown_is_none_not_zero` | 大小未知落 `None`，不被压成 0 |
| 18 | `test_classify_split_by_reconcile_status` | 七档对账分流，仅两档入队，排除项带依据 |
| 19 | `test_read_failure_not_misclassified_missing` | REMOTE_READ_FAILED 不入队，不误判缺失 |
| 20 | `test_upload_service_assembled_in_real_application` | 经 `main.create_application` 真实启动装配，UI / 任务中心不持写入口（Windows 被 PySide6 阻断，见 20.4.2） |
| 21 | `test_zero_byte_grown_to_nonzero_aborts` | **R1 新增**：快照 `0` → 实际非零 → `source_changed` 阻断；快照 0 未被压成未知（覆盖 0→非零；0→0 由 #16 覆盖，None 由 #17 覆盖） |
| 22 | `test_version_snapshot_bound_from_book_versions` | **R1 新增**：唯一命中真实 `version_id=v-abc123`，任务视图 `version_snapshot` 回填，授权记录 `objects[0].version_snapshot` 携带同一版本身份 |
| 23 | `test_version_unresolved_zero_records_aborts_before_grant` | **R1 新增**：零条版本记录 → 授权前 ABORTED(version_unresolved)，无 grant_id，transport.puts / heads 均为空 |
| 24 | `test_version_changed_before_execution_aborts` | **R1 新增**：授权后执行前版本身份改变 → ABORTED(version_changed)，需重新授权，transport.puts / heads 均为空 |
| 25 | `test_distinct_version_ids_are_distinct_grant_objects` | **R1 新增**：同书同哈希同大小、不同 `version_snapshot` → `_objects_equal` 为 False；同版本则相等 |
| 26 | `test_resolve_version_id_multiple_and_missing_fail_closed` | **R1 新增**：零条 / 多条 / book_id 或哈希缺失 / 大小 None / 版本号为空 → 解析器均返回 None，不猜测任选 |

> 既有 5 个走到授权 / 执行的旧例与 `source_changed` 例补 `_seed_version` 版本夹具（先插 `BookRow` 以满足 `book_versions.book_id` 外键）；旧例断言口径未改。

### 20.4 双端实测结果（实际运行，非旧日志替代）

#### 20.4.1 Linux（vm，offscreen）

- 环境：Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`；取证时间 2026-12-23 12:24:28 +0800。
- E2-R1 服务层全量：**26 passed**（4.38s，0 failed；既有 20 + 新增 6）。
- E1 / R1 既有回归：**38 passed**（3.46s，0 failed；E1 27 + R1 11）。
- D 批次已验收机制定向回归：**40 passed**（5.41s，0 failed）。
- D4/D5/D6 授权 / 安全链路回归：**357 passed**（37.31s，0 failed）。
- 全量：**897 passed, 1 warning**（76.43s，0 failed；既有 891 + R1 新增 6）；警告为既有 `test_ingest_archive.py` zipfile 重复名 UserWarning，非本轮引入。
- 编译 / 导入：`py_compile` OK；`ncm2.cloud` 包导入 OK，懒加载无循环导入。

#### 20.4.2 Windows（隔离副本 `%TEMP%\ncm2-win-check`，实际取证）

- 环境：Windows AMD64；Python 3.13.16；pytest 9.2.0；SQLAlchemy 2.1.10；git 2.56.1.windows.1；**PySide6 未安装**。取证时间 2026-12-23 12:31:10 +08:00；基线 `origin/main=d3463668`，checkout 后取证，副本内不提交。
- E2-R1 服务层可跑子集：**25 passed, 1 failed**（5.25s，0 断言失败；1 例失败为 PySide6 环境阻断，非断言失败）。R1 新增 6 例经 `-k` 单独复核 **6 passed, 20 deselected**（1.82s）。
- **未覆盖**：真实装配 1 例（#20）经 `main.create_application` 真实实例化 `Ncm2Application`，导入链触发 `app.py:16` 的 `from PySide6.QtWidgets import QApplication`，副本未装 PySide6，运行即被 `ModuleNotFoundError: No module named 'PySide6'` 阻断；该例以 Linux offscreen 实测为准，**不以 Linux 结果冒充 Windows 通过**。
- E1 既有 27 例：**27 passed**（2.16s，0 failed）；R1 隔离可跑子集：**6 passed, 5 deselected**（1.20s，真实装配 5 例沿用既有 PySide6 阻断记录）。D 非启动类定向子集：**74 passed**（4.32s，0 failed）。
- 沿用既有平台限制（不在本轮销账）：C1/C2 PySide6 未装；C3 audit journal 目录句柄 Errno 13；C4 软链 WinError 1314（2 failed + 1 skip）。
- 完整取证见 Windows 日志 `stage2d-impl_D7-批次E2-R1_upload_service_windows_实测_result.txt`。

### 20.5 提交链与 Raw 核验

| 序 | 笔类型 | 完整 SHA | 父 SHA | numstat |
|---|---|---|---|---|
| 1 | 源码（`cloud/upload_service.py`） | `9fdb4fde1eb421fc9fa2900d7dc8f50f151c41e9` | `5a72b121339b51f268911d04ff93f6050cc05833` | 1 文件，+56 / −1 |
| 2 | 隔离测试（`tests/test_d7_e2_upload_service.py`） | `4368c6f8e6b7b8d828ff415ec861ae6a81780d27` | `9fdb4fde1eb421fc9fa2900d7dc8f50f151c41e9` | 1 文件，+212 / −1 |
| 3 | Linux 日志 | `d346366881c92714a3fe6971948834df75d6ee94` | `4368c6f8e6b7b8d828ff415ec861ae6a81780d27` | 1 文件，+127 / −0 |
| 4 | Windows 日志 | `c763e05530b27557ff0ff666d5849c81675e2de6` | `d346366881c92714a3fe6971948834df75d6ee94` | 1 文件，+97 / −0 |
| 5 | 台账（二十章，本笔） | 见提交后 `git show --numstat` | `c763e05530b27557ff0ff666d5849c81675e2de6` | 1 文件，见提交后 numstat |

提交链连续：`5a72b12 → 9fdb4fd → 4368c6f → d346366 → c763e05 → 台账笔`；祖先链未改写，远端 `main` 指针与本地 HEAD 一致后推送。

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；中文文件名路径段 `urllib.parse.quote(seg, safe="")` 分段编码；下列各笔固定 SHA 核验均为 HTTP 200，下载字节 = 本地字节，下载 SHA-256 = 本地 SHA-256。

#### 20.5.1 笔1 源码 Raw 核验（固定 `9fdb4fd`，相对 `ncm2/src/ncm2/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `cloud/upload_service.py` | 26484 | `004a60c2dc3bd22b06cf292f49863e1c3c6848d2dd56023338ca67895dbef451` |

#### 20.5.2 笔2 测试 Raw 核验（固定 `4368c6f`，相对 `ncm2/tests/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `test_d7_e2_upload_service.py` | 38361 | `8537ef98f849861d888f9aa1637dbd905560ff8a341ebf70b876fa80edae0c9f` |

#### 20.5.3 笔3 Linux 日志 Raw 核验（固定 `d346366`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次E2-R1_upload_service_result.txt` | 10869 | `fc4abc1dd068e75015a5cd19a932454e6d237ea4de308010290be10f1354da28` |

#### 20.5.4 笔4 Windows 日志 Raw 核验（固定 `c763e05`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次E2-R1_upload_service_windows_实测_result.txt` | 8099 | `80fdb635ba29ab3198468b4ec30fac5f88f4463f1c35e0d0cce5f70976122cf4` |

> 台账文件自身随台账笔更新；其 Raw 以最后一笔固定 SHA 为准，不在本表列历史快照哈希，避免台账内容与其自身哈希互相漂移。

### 20.6 边界与挂账沿用

- 仅使用隔离库、隔离目录与临时测试数据；未触碰约三万本正式资料；未连接真实小蓝云盘 / 缤纷云 / 小蓝 S4；无真实上传 / 下载 / 删除 / 覆盖 / 移动 / 复制 / 迁移；未使用真实云端凭据。
- 未改 E1 `LocalItem` / 对账采集层；未改 ORM 表结构；未重写 UploadService 状态机 / 授权 / 审计 / 确认机制；未改 D5/D6 已验收机制；生产 fail-closed 未改为默认放行；`isolated_test` 测试标记不影响生产路径。
- 版本身份只取自 `book_versions` 库内真实 `version_id`，不由路径 / 哈希 / 自造编号生成；编排层补查不改 E1 已验收只读适配层。
- 真实 HTTP 上传传输（Cloudreve v4 分片 / S3 Multipart）未接入，归后续批次；本轮全部 mock transport。真实云端上传 / 核验尚未在真实小蓝云盘 / 缤纷云验证，隔离 mock 通过不代表真实链路可用。
- 既有平台限制挂账沿用不销：C1/C2 PySide6 未装（Windows 真实装配例阻断）、C3 audit journal 目录句柄 Errno 13、C4 软链 WinError 1314；跨进程 / 跨机器并发定序、多端授权同步、真实断点续传与分片协调沿用历史挂账。
- 状态：待 ChatGPT 独立复核（2026-12-23）。本轮定向整改不宣布 E2 通过，不进入 E3；E2 完成不代表允许真实云端操作，真实云盘上传尚未验证，E3 尚未开始。
## 二十一、D7 批次 E3：云端删除工作流（高风险操作 · 隔离实现）

> 状态：待 ChatGPT 独立复核（2026-12-23）。开工基线 E2/R1 最终提交 `94d727b5e33e1cd2a0704d873b4a4b82c8e91bc6`；E1、D、E2 均已通过 ChatGPT 独立复核。本批实现删除任务模型 / 状态机 / 预览 / 授权 / 二次确认 / 执行前复核 / 删除传输抽象 / 审计 / 中断恢复，只在隔离数据库、临时数据与内存 Mock Transport 中验证；不开放真实云端删除，不触碰正式资料，不进入 E4/F。
> 本批为高风险写通道隔离实现：隔离 mock 删除通过不等于真实云端删除已验证；本轮不提供真实云端删除入口，未开放 UI / 任务中心删除按钮。

### 21.1 本轮目标、复用与边界

- **复用既有（不重写、不建第二条执行通道）**：`Action.CLOUD_DELETE`、`Category.CLOUD`、`Scope.SINGLE / SELECTED / ALL`；`PolicyGate` 与可信 `ModeRegistry`；D5 `GrantService` 对象绑定 / 授权预览 / 一次性授权 / 原子占用 / 失效；D6 `ConfirmService` 高风险一次性确认凭证；D6 `AuditService` 意图 / 启动资格 / 结果记录 / 恢复补写；E1 只读适配器与远端对象模型；E2 任务状态 / 幂等 / 快照 / 恢复设计经验。
- **权限与确认硬约束**：删除动作全程固定 `CLOUD_DELETE`，不借 `CLOUD_UPLOAD` / `CLOUD_READ`；OFFICE 默认拒绝，且 `CLOUD_DELETE` 不进 OFFICE 例外白名单；HOME 按既有策略矩阵进入受控高风险通道，必须二次确认；复用既有授权对象 / 操作 / 范围 / 模式快照绑定；SINGLE / SELECTED 绑定明确对象明细，空集合 / 目录通配 / 隐式全量不构成合法授权；ALL 不得成为删除入口；缺可信上下文 / 授权服务 / 确认服务 / 审计服务一律 fail-closed；拒绝路径断言 mock 删除调用次数为零。
- **对象身份与范围**：删除候选来自明确、可追溯的对象选择及身份依据；不凭"远端多余 / 名称重复 / 本地不存在"等单一推断自动删除；同一对象同操作同范围重复入队幂等；不同对象身份不能共用同一授权；身份不完整 / 冲突 / 无法唯一确认即停止；不以路径 / 文件名 / ETag 冒充 SHA-256；不做目录递归 / 通配符 / 隐式扩展范围删除。

### 21.2 源码事实（模块与口径）

**`delete_model.py`（任务模型 / 状态机 / 身份快照，新增）**

- `DeleteStage`：`QUEUED / PREVIEWED / AUTHORIZED / DELETING / VERIFYING / COMPLETED / FAILED / ABORTED / UNKNOWN`，与 `delete_tasks.status` 留痕口径一致；`TERMINAL_STAGES = {COMPLETED, ABORTED}`（终态不得被静默改写），`RECOVERABLE_STAGES = {FAILED, UNKNOWN, DELETING, VERIFYING}`（重新核验 / 授权后受控重试，不自动重复删除）。
- `DeleteVerifyState`：`UNVERIFIED / GONE / PRESENT / UNCERTAIN`。
- `RemoteTargetSnapshot`：`backend / key / book_id / file_id / fingerprint / fingerprint_algorithm / size / etag / identity_confidence / version_snapshot`；`has_sha256()` 仅当算法为 `sha256` 且 64 位十六进制才算可比对哈希，ETag 不计；`identity_fingerprint()` 拼接 哈希 | 大小 | 版本快照；`identity_complete()` 判定键非空、置信度非 `uncertain`、至少具备大小或可用 SHA-256、存在指纹时必须是可用 SHA-256。`size=None` 表示大小未知，`0` 是合法零字节。
- `DeleteCandidate`：`snapshot / scope / object_count / basis`；`basis` 为空表示来源不明，不进删除队列；`idempotency_key` = sha256(后端 + 规范化远端键 + 远端身份指纹)，键同身份不同不算同一任务。
- `compute_preview_digest`：固化本次预览影响范围摘要（后端 / 键 / 身份指纹 / ETag），授权对象与确认凭证绑定同一摘要，预览漂移即失效。

**`delete_transport.py`（删除传输抽象，新增）**

- 与 E1 只读 `CloudTransport` 分离；本抽象不向 E1 只读适配器补任何写方法。传输层不做授权 / 确认判定，授权、二次确认、审计在编排服务层完成。
- `DeleteResult`：`ok / status / outcome / remote_size / etag / fingerprint / fingerprint_algorithm / raw`；回执档位 `DELETED / MISSING / REJECTED / TIMEOUT / UNCERTAIN`。`ok` 仅表示返回成功类回执，编排层仍须 `head_object` 复核对象确实不存在，不得凭回执标成功。
- `DeleteTransport` Protocol：`delete_object(backend, key, *, fingerprint, size, etag)` 与 `head_object(backend, key)`；`head_object` 不存在返回 `None`，不得以读取失败 / 异常冒充"对象不存在"；不持有 / 回显真实凭据明文。真实 HTTP 删除协议归后续批次，本轮由内存 mock 实现。

**`delete_service.py`（编排服务，新增）**

- 构造 `DeleteService(db, *, gate, registry, grant_service=None, confirm_service=None, audit=None, transports=None)`；`gate` / `registry` 任一为 `None` 构造期即抛错 fail-closed，不留可放行删除编排。
- 编排入口：`enqueue(candidate)` → `preview(task_id)` → `request_authorization(task_id, *, source, scope)` → `confirm_task(task_id)` → `execute(task_id, credential=None)` → `recover_pending()`。
- 闸门核验 `_gate_check`：固定 `action=CLOUD_DELETE`、`category=CLOUD`；`PolicyGate.decide(action, category, scope, source, object_count)`；模式 / 授权等级只取自注入注册表快照，`decide` 不接收模式参数，调用方无法伪造当前模式。`is_denied` 一律拒绝；`RESTRICTED`（HOME 受控高风险）不被当作无条件允许，进入授权 + 二次确认通道，未照搬上传的 `allowed` 二值判断。
- 范围硬约束：`Scope.ALL` 在编排层直接 `_abort(scope_forbidden)`（不依赖授权服务层对 HOME ALL 的放行口径）；`SINGLE` 必须恰好 1 个对象；`SELECTED` 绑定明确对象明细。
- 服务可用性 fail-closed：缺 `GrantService` / `ConfirmService` 即在编排层 `_abort(grant_unavailable / confirm_unavailable)`；审计意图无法持久化即撤销授权草稿并 `_abort(audit_unavailable)`，不进入执行。
- 授权链路：复用 `GrantService.submit_request` → `finalize_preview` → `confirm`；`GrantObject` 绑定 book_id / file_id / object_hash / size / version_snapshot，对象签名 / 摘要纳入身份指纹；`confirm_task` 经 `ConfirmService.issue` 绑定 `grant_id / task_id / action / scope / objects / preview_digest / target_drive / target_path`。
- 执行前复核：`execute` 先 `head_object` 重读远端现状与预览快照逐项比较（身份 / 大小 / 指纹 / 读取成功）；对象不存在、身份变化、大小变化、指纹矛盾、远端读取失败、授权变化、模式变化、凭证失效均阻断；不因预览时存在即认定执行时仍是同一对象。
- 授权 / 凭证核验：`grant.verify` 只读核验（不占用），模式 / 版本快照变化即失效；`ConfirmService.verify_and_consume` 条件更新一次性消费，rowcount≠1 判并发 / 已消费；`audit.mark_started` 可靠登记后才分发删除副作用。
- 回执 ≠ 核实：删除回执成功后 `head_object` 复核对象不存在（gone）才 `COMPLETED`；仍存在 → `FAILED(verify_present)` 并撤销授权；身份不确定 → 停止待核验；超时 / 不确定 / 复核读取失败 → `UNKNOWN(uncertain)`，不自动重删，不伪装成功。
- 中断恢复 `recover_pending`：扫描 `FAILED / UNKNOWN / DELETING / VERIFYING` 任务，先远端核验现状再定——gone → COMPLETED；present → FAILED 待核验；身份不确定 → ABORTED(identity_uncertain)；读取失败保持 uncertain 待核验；不盲目重放或重复删除。

**`library/orm.py`（数据留痕，改动；不改既有表结构）**

- 新增 `delete_tasks` 表 `DeleteTaskRow`：`task_id`（主键）、`idempotency_key`（唯一约束 `uq_delete_idempotency`）、`backend / target_key / book_id / file_id / remote_fingerprint / fingerprint_algorithm / remote_size / etag / version_snapshot / scope / object_count / status / phase / verify_state / grant_id / credential_id / intent_id / preview_digest / fail_reason / error_kind / attempts / created_at / updated_at`。
- `remote_size` 可空：`None` = 大小未知，`0` = 合法零字节；删除阶段常量 `QUEUED / PREVIEWED / AUTHORIZED / DELETING / VERIFYING / COMPLETED / FAILED / ABORTED / UNKNOWN`，复核结论常量 `UNVERIFIED / GONE / PRESENT / UNCERTAIN`。

**`context.py` / `ui/app.py`（受控装配，改动）**

- `_SLOTS` 白名单新增 `cloud_delete_service`；`attach_cloud_delete_service(database=None)`：先取 `mode_registry` / `policy_gate`，任一未挂载即在装配期抛 `RuntimeError` fail-closed；复用既有 `grant_service` / `confirm_service` / `audit_service` / `db_session`，`transports=None`，挂槽返回。
- 装配顺序在 `attach_cloud_upload_service(db)` 之后挂载 `cloud_delete_service`；服务仅挂 context 槽位，**未**传入 `MainWindow` 构造参数，任务中心 / UI 不持有删除服务引用；装配不主动发起请求，不为装配默认启用云端访问，不接真实传输 / 凭据。

### 21.3 测试清单（`tests/test_d7_e3_delete_service.py`，20 例）

| # | 用例 | 断言对象 |
|---|---|---|
| 1 | `test_home_single_delete_closed_loop` | HOME 单对象闭环：预览→授权→一次性确认→执行前复核→删除→head 复核 gone→COMPLETED，授权占用、审计 SUCCESS |
| 2 | `test_office_delete_denied_zero_delete` | OFFICE 拒绝，触达传输前阻断，mock delete 调用零 |
| 3 | `test_office_exception_cannot_allow_delete` | OFFICE 例外白名单不含 CLOUD_DELETE，例外不放行删除 |
| 4 | `test_context_unavailable_zero_delete` | 可信上下文不可用（registry available=False）拒绝，delete 零调用 |
| 5 | `test_missing_grant_service_fails_closed` | 缺 GrantService → ABORTED(grant_unavailable)，fail-closed |
| 6 | `test_missing_confirm_service_fails_closed` | 缺 ConfirmService → ABORTED(confirm_unavailable)，fail-closed |
| 7 | `test_audit_intent_not_persisted_zero_delete` | 缺 AuditService / 意图未持久化 → ABORTED(audit_unavailable)，delete 零调用 |
| 8 | `test_credential_missing_rejected` | 未带确认凭证阻断，delete 零调用 |
| 9 | `test_credential_replay_rejected` | 一次性凭证重放（已消费）→ 拒绝，二次执行不触达传输 |
| 10 | `test_object_mismatch_confirm_rejected` | 授权对象明细与确认绑定不一致 → 拒绝，不删除 |
| 11 | `test_identity_changed_after_preview_aborts` | 预览后对象身份（指纹）变化 → 阻断，需重新核验 / 授权，delete 零调用 |
| 12 | `test_size_changed_after_preview_aborts` | 预览后大小变化 → 阻断，delete 零调用 |
| 13 | `test_remote_read_failure_aborts` | 执行前远端 head 读取失败 → 阻断，不删除 |
| 14 | `test_enqueue_idempotent_same_identity` | 同对象同操作同范围重复入队 → 既有任务，幂等不新建 |
| 15 | `test_repeat_execute_no_second_delete` | 重复执行不造成二次删除（授权已占用 / 凭证已消费） |
| 16 | `test_timeout_uncertain_no_replay` | 超时 / 回执不确定 → UNKNOWN(uncertain)，不自动重复删除，不伪装成功 |
| 17 | `test_verify_still_present_not_success` | 删除回执成功但复核对象仍存在 → FAILED(verify_present)，不标成功 |
| 18 | `test_recover_gone_present_uncertain` | 恢复三态：gone → COMPLETED；present → FAILED(present)；身份不确定 → ABORTED(identity_uncertain)；读取失败保持 uncertain |
| 19 | `test_all_scope_forbidden` | Scope.ALL 编排层硬拒绝（scope_forbidden）；SINGLE 必须恰好 1 对象 |
| 20 | `test_delete_service_assembled_in_real_application` | 经 `main.create_application` 真实启动装配 `cloud_delete_service`，生产 `transports=None`，UI / 任务中心不持删除入口（Windows 被 PySide6 阻断，见 21.4.2） |

### 21.4 双端实测结果（实际运行，非旧日志替代）

#### 21.4.1 Linux（vm，offscreen）

- 环境：Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`；取证时间 2026-12-23 12:57:52 +0800。
- E3 删除服务层全量：**20 passed**（4.28s，0 failed）。
- E1 / E2 云端既有回归：**64 passed**（5.70s，0 failed；E1 27 + E1-R1 11 + E2 26）。
- D 批次已验收机制定向回归：**40 passed**（4.99s，0 failed）。
- D4/D5/D6 授权 / 安全链路回归：**296 passed**（24.65s，0 failed）。
- 全量：**917 passed, 1 warning**（80.31s，0 failed；既有 897 + E3 新增 20）；警告为既有 `test_ingest_archive.py` zipfile 重复名 UserWarning，非本轮引入。
- 编译 / 导入：`py_compile` OK；`ncm2.cloud` 包导入 OK，懒加载无循环导入。

#### 21.4.2 Windows（隔离副本 `%TEMP%\ncm2-win-check`，实际取证）

- 环境：Windows AMD64；Python 3.13.16；pytest 9.2.0；SQLAlchemy 2.1.10；git 2.56.1.windows.1；**PySide6 未安装**。取证时间 2026-12-23 13:00:27 +08:00；基线 `origin/main=ea29c42`，checkout 后取证，副本内不提交。
- E3 隔离可跑子集：**19 passed, 1 failed**（4.69s，0 断言失败；1 例失败为 PySide6 环境阻断，非断言失败）；排除真实装配例复核 **19 passed, 1 deselected**（4.27s）。
- **未覆盖**：真实装配 1 例（#20）经 `main.create_application` 真实实例化 `Ncm2Application`，导入链触发 `app.py:16` 的 `from PySide6.QtWidgets import QApplication`，副本未装 PySide6，运行即被 `ModuleNotFoundError: No module named 'PySide6'` 阻断；该例以 Linux offscreen 实测为准，**不以 Linux 结果冒充 Windows 通过**。
- E1 既有 27 例：**27 passed**（2.16s，0 failed）；E1-R1 隔离可跑子集：**6 passed, 5 deselected**（1.18s，真实装配 5 例沿用既有 PySide6 阻断记录）；E2 上传：**25 passed, 1 failed**（4.47s，1 例为既有上传真实装配例 PySide6 阻断，沿用记录）；D 非启动类定向子集：**74 passed**（4.65s，0 failed）。
- 沿用既有平台限制（不在本轮销账）：C1/C2 PySide6 未装；C3 audit journal 目录句柄 Errno 13；C4 软链 WinError 1314（2 failed + 1 skip）。
- 完整取证见 Windows 日志 `stage2d-impl_D7-批次E3_delete_service_windows_实测_result.txt`。

### 21.5 提交链与 Raw 核验

| 序 | 笔类型 | 完整 SHA | 父 SHA | numstat |
|---|---|---|---|---|
| 1 | 源码（`cloud/delete_model.py` / `delete_transport.py` / `delete_service.py`、`library/orm.py`、`context.py`、`ui/app.py`、`cloud/__init__.py`） | `46fa176128bc86689ad4d7c982ddd13cd4826465` | `94d727b5e33e1cd2a0704d873b4a4b82c8e91bc6` | 7 文件，+1050 / −4 |
| 2 | 隔离测试（`tests/test_d7_e3_delete_service.py`） | `11ece2d32a3da808bac5d5b38e39ec1e31c0c8a6` | `46fa176128bc86689ad4d7c982ddd13cd4826465` | 1 文件，+711 / −0 |
| 3 | Linux 日志 | `ea29c4283602131cc7faffcdc65fd2e2587b078f` | `11ece2d32a3da808bac5d5b38e39ec1e31c0c8a6` | 1 文件，+119 / −0 |
| 4 | Windows 日志 | `aec642f066385de09b1875567008b0ffb10b70d8` | `ea29c4283602131cc7faffcdc65fd2e2587b078f` | 1 文件，+94 / −0 |
| 5 | 台账（二十一章，本笔） | 见提交后 `git show --numstat` | `aec642f066385de09b1875567008b0ffb10b70d8` | 1 文件，见提交后 numstat |

提交链连续：`94d727b → 46fa176 → 11ece2d → ea29c42 → aec642f → 台账笔`；祖先链未改写，远端 `main` 指针与本地 HEAD 一致后推送。

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；中文文件名路径段 `urllib.parse.quote(seg, safe="")` 分段编码；下列各笔固定 SHA 核验均为 HTTP 200，下载字节 = 本地字节，下载 SHA-256 = 本地 SHA-256。

#### 21.5.1 笔1 源码 Raw 核验（固定 `46fa176`，相对 `ncm2/src/ncm2/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `cloud/__init__.py` | 3805 | `a617500bbcd3e372df2e1e44a370dd697cd45c4955635f9b2318ab72328a57e7` |
| `cloud/delete_model.py` | 6113 | `27b7035ddad2bfa216531b1884d6a843e4b67b7278ba01cc76893fa1f16e9e9c` |
| `cloud/delete_service.py` | 28475 | `677c0abdb8fcd38fbbd673d533c639933e65700988c8409786f0f82128a75922` |
| `cloud/delete_transport.py` | 2968 | `f5bdd4d0935a95771960027620ae160061003780f622206ee3cd239b596c2a82` |
| `context.py` | 15919 | `f5a9c5eb0bc86c76bca020b28a54065aabb62eba8ccee34c3a055288ec626154` |
| `library/orm.py` | 32313 | `95fa76a230ed6e2261add1302af0304fe70b165a2ada40a9e6b0e1ca0941df2c` |
| `ui/app.py` | 7766 | `2f3183f2543c328bb17631dd6c56637404ba6e9f88f046363cb477e9408f6402` |

#### 21.5.2 笔2 测试 Raw 核验（固定 `11ece2d`，相对 `ncm2/tests/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `test_d7_e3_delete_service.py` | 28764 | `f52c1cd6318a9abc38c6ad762020a6d0f7b391c8205785bd34724eddf3004afa` |

#### 21.5.3 笔3 Linux 日志 Raw 核验（固定 `ea29c42`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次E3_delete_service_result.txt` | 11355 | `3d2a950289ec9cf3f1b71fa37ec961238bfd1639fae5298338121bea788dab0b` |

#### 21.5.4 笔4 Windows 日志 Raw 核验（固定 `aec642f`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次E3_delete_service_windows_实测_result.txt` | 7560 | `9f425f04c14de237618d41a31e7b28cf75cb3322b4cfa1891b6d469047b1330c` |

> 台账文件自身随台账笔更新；其 Raw 以最后一笔固定 SHA 为准，不在本表列历史快照哈希，避免台账内容与其自身哈希互相漂移。

### 21.6 边界与挂账沿用

- 仅使用隔离库、隔离目录与临时测试数据；未触碰约三万本正式资料；未连接真实小蓝云盘 / 缤纷云 / 小蓝 S4；无真实上传 / 下载 / 删除 / 覆盖 / 移动 / 复制 / 迁移；未使用真实云端凭据。
- 未改 E1 只读适配层 / 对账采集层；未改 ORM 既有表结构（仅新增 `delete_tasks` 表）；未重写删除状态机之外的授权 / 审计 / 确认机制；未改 D5/D6 已验收机制；生产 fail-closed 未改为默认放行；`isolated_test` 测试标记不影响生产路径；构造无测试标记参数。
- 真实 HTTP 删除传输（Cloudreve v4 / S3 删除接口）未接入，归后续批次；本轮全部 mock transport。真实云端删除尚未在真实小蓝云盘 / 缤纷云 / 小蓝 S4 验证，隔离 mock 通过不代表真实链路可用。
- 既有平台限制挂账沿用不销：C1/C2 PySide6（Windows 未装，真实启动装配例阻断）、C3 audit journal 目录句柄 Errno 13、C4 软链 WinError 1314；跨进程 / 跨机器并发定序、多端授权同步、真实删除回执一致性与远端复核协调沿用历史挂账。
- 状态：待 ChatGPT 独立复核（2026-12-23）。本批不宣布 E3 通过，不进入 E4/F；E3 完成不代表允许真实云端操作，真实云盘删除尚未验证，未开放任何真实云端删除入口。

## 二十二、D7 批次 E3-R1：删除竞态收口 / SELECTED 单对象 / 执行审计强制 / None 与 0 区分（定向修复）

> 状态：待 ChatGPT 独立复核（2026-12-23）。修复基线 E3 首轮台账提交 `ffa3883bf3f35d8174639a8007f1aa944e03a20b`；E1、D、E2 均已通过复核。本轮只修复首轮独立复核指出的四项缺口，不重做 E3，不追加新功能，不进入 E4/F。
> 边界沿用：隔离库 / 临时数据 / 内存 Mock Transport；不连真实小蓝云盘 / 缤纷云 / 小蓝 S4，不用真实凭据，不碰正式资料；不改 E1、D5、D6 已验收机制，不改 ORM 既有表结构，不重写授权 / 确认 / 审计机制。

### 22.1 复核缺口与本轮目标

1. **并发远端读取状态竞态**：原 `DeleteService` 用实例级共享 `_head_ok` 保存读取成败，并发任务互相覆盖结论。本轮删除该实例字段，每次 `_safe_head` 独立返回 `(remote, ok)` 不可共享结果；调用方只依据本次读取结论——`ok=True` 且 `remote=None` 确认不存在，`ok=True` 且对象存在则仍存在，`ok=False` 读取异常 / 超时 / 失败进入待核验；读取失败不得解释成对象不存在。
2. **SELECTED 对象明细与授权数量不一致**：原模型每个任务只有一个 `target_key` / 一个 `GrantObject`，但 `SELECTED` 可带入 `object_count>1`。本轮保守收口（不扩展多对象删除模型）：单对象模型下 `SINGLE` 与 `SELECTED` 都必须恰好 1 对象；`object_count` 必须为正整数（非 int / bool / 0 / 负 / 非整数阻断）；授权明细与 `target_key / book_id / file_id / 身份快照` 一一对应；多对象选择拆成多个独立删除任务，各自预览 / 授权 / 确认 / 审计 / 执行；不用一个授权对象、一个目标键或一张确认凭证代表多个对象。
3. **执行阶段审计服务必须强制存在**：原执行逻辑 `if self._audit is not None and not mark_started(...)`，审计为 `None` 时跳过检查继续执行，违反 fail-closed。本轮执行阶段先判 `_audit` 存在，再判 `intent_id` 非空有效；`mark_started` 经 `try` 包裹，返回 `False` 或抛异常均阻断；只有启动资格可靠持久化后才进入删除传输；不允许跳过审计检查继续执行。
4. **未知大小 None 与零字节 0 混淆**：原 `_grant_objects` 将 `remote_size=None` 转成 `0`，把未知大小伪造为零字节。本轮保留 `GrantObject.size` 的 D5 既有 `int` 契约（不改写）；授权门槛保证 `remote_size` 非 `None`，未知大小在 `request_authorization` 即 `size_unknown` fail-closed；`0` 直接保留为合法零字节；授权 / 确认 / 执行前复核使用同一身份表达，大小、哈希、版本快照逐项一致。

### 22.2 源码事实（改动仅限 `cloud/delete_service.py`，不改 ORM 表结构）

- **竞态收口**：删除 `self._head_ok = True` 与 `_last_head_ok` property；`_safe_head(transport, row) -> tuple[Optional[RemoteObject], bool]`，成功 `(remote, True)`、异常 `(None, False)`；`_recheck_remote`、`execute` 删除后复核段、`recover_pending` 全部改为解包本次 `(remote, ok)` 判断，不再读实例级共享状态。
- **数量 / 明细校验**：`request_authorization` 在 ALL 硬拒绝之后，先校验 `object_count` 为正整数（`isinstance(..., int)` 且非 `bool` 且 `≥1`，否则 `invalid_object_count`）；`SINGLE / SELECTED` 必须 `==1`（否则 `scope_forbidden`）；闸门核验、服务装配校验、未知大小校验依次在后。
- **审计强制**：执行段在删除传输前依次判 `self._audit is None → audit_unavailable`、`not row.intent_id → intent_missing`、`mark_started` 抛异常 → `audit_start_unavailable`、返回 `False` → `audit_start_unavailable`；任一不通过即 `_abort`，不触达删除传输。
- **None / 0 区分**：`request_authorization` 授权前 `row.remote_size is None → _abort(size_unknown)`；`_grant_objects` 的 `size=row.remote_size`（门槛保证非 None），保留真实大小，不再 `else 0` 归一。
- 未改动：删除任务模型 / 状态机 / 预览摘要 / 删除传输抽象 / 幂等键 / 恢复档位 / 授权绑定 / 凭证一次性消费 / 审计意图与结果记录；未新增第二条绕开既有授权、确认、审计的执行通道。

### 22.3 测试清单（`tests/test_d7_e3_delete_service.py`，既有 20 + R1 新增 20 = 40 例）

既有 20 例保留未删、未放宽断言（见 21.3）；R1 新增 20 例如下：

| # | 用例 | 断言对象 |
|---|---|---|
| 21 | `test_r1_concurrent_head_failure_isolated` | Barrier 强制真交错：A head 异常、B head 成功；A=`(None,False)` 落 uncertain 待核验、不得 COMPLETED，B 读取成功对象存在、复核 present；结论互不覆盖 |
| 22 | `test_r1_concurrent_head_reverse_interleave` | Event 编排反向交错：成功先进入、异常后进入；异常任务仍 uncertain，成功任务不被牵连 |
| 23 | `test_r1_selected_single_closed_loop` | `SELECTED + count=1` 单对象闭环可通过 |
| 24 | `test_r1_selected_multi_object_blocked_zero_delete` | `SELECTED + count=2` 阻断（`scope_forbidden`），delete 零调用 |
| 25 | `test_r1_selected_non_positive_count_blocked[0]` | `count=0` 阻断（`invalid_object_count`） |
| 26 | `test_r1_selected_non_positive_count_blocked[-1]` | 负数 `-1` 阻断（`invalid_object_count`） |
| 27 | `test_r1_selected_non_positive_count_blocked[-3]` | 负数 `-3` 阻断（`invalid_object_count`） |
| 28 | `test_r1_selected_non_integer_count_blocked` | 非整数非法数量阻断（`invalid_object_count`），delete 零调用 |
| 29 | `test_r1_cross_object_authorization_detail_blocked` | 把对象 A 授权明细用于对象 B：凭证拒绝消费，零删除 |
| 30 | `test_r1_split_tasks_authorization_summary_isolated` | 两独立任务授权对象 `book_id / hash / size` 摘要互不混淆 |
| 31 | `test_r1_audit_service_missing_at_execute_zero_delete` | 授权确认后 `audit` 依赖置 `None`：`ABORTED(audit_unavailable)`，零删除 |
| 32 | `test_r1_mark_started_false_zero_delete` | `mark_started` 返回 `False`：`audit_start_unavailable`，零删除 |
| 33 | `test_r1_mark_started_raises_zero_delete` | `mark_started` 抛异常：`audit_start_unavailable`，零删除 |
| 34 | `test_r1_invalid_intent_id_zero_delete` | `intent_id` 空 / 无效：`intent_missing`，零删除 |
| 35 | `test_r1_normal_audit_path_closed_loop` | 正常审计路径完整闭环仍可完成（未被强制收口误拦） |
| 36 | `test_r1_zero_byte_object_size_zero_in_grant` | 零字节对象授权对象 `size=0`，闭环完成 |
| 37 | `test_r1_unknown_size_not_coerced_to_zero` | `remote_size=None`：`size_unknown` 拒绝，不伪造 0，零删除 |
| 38 | `test_r1_sha_available_size_unknown_conservative_reject` | 有 SHA-256 但大小未知：保守拒绝，不进入授权 / 删除 |
| 39 | `test_r1_insufficient_identity_fail_closed` | 哈希与大小均不足：入队即 `identity_incomplete` |
| 40 | `test_r1_grant_confirm_execute_identity_summary_consistent` | 授权 / 确认 / 执行前复核对象身份表达逐项一致（大小、哈希、版本快照） |

### 22.4 双端实测结果（实际运行，非旧日志替代）

#### 22.4.1 Linux（vm，offscreen）

- 环境：Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`；取证时间 2026-12-23 13:51:07 +0800。
- E3 删除服务层全量：**40 passed**（9.01s，0 failed；既有 20 + R1 新增 20）。
- E1 / E2 云端既有回归：**64 passed**（11.98s，0 failed；E1 27 + E1-R1 11 + E2 26）。
- D 批次已验收机制定向回归：**40 passed**（7.90s，0 failed）。
- D4/D5/D6 授权 / 安全链路回归：**357 passed**（59.59s，0 failed）。
- 全量：**936 passed, 1 warning**（151.89s，0 真实失败）。时序观察：`test_scheduler.py::test_failed_task_does_not_block_later_tasks` 全量串行中偶发未在 3.0s 内进入 `failed`（调度器时序敏感），单独重跑通过、整套 `test_scheduler.py` 9 passed；与本轮改动无关，属既有时序 flaky，非断言失败。警告为既有 `test_ingest_archive.py` zipfile 重复名 UserWarning，非本轮引入。
- 编译 / 导入：`py_compile` OK；`ncm2.cloud` 包导入 OK，懒加载无循环导入。

#### 22.4.2 Windows（隔离副本 `%TEMP%\ncm2-win-check`，实际取证）

- 环境：Windows AMD64；Python 3.13.16；pytest 9.2.0；SQLAlchemy 2.1.10；git 2.56.1.windows.1；**PySide6 未安装**。取证时间 2026-12-23 13:56:38 +08:00；基线 `origin/main=ebbdd96`，checkout 后取证，副本内不提交。
- E3 隔离可跑子集：**39 passed, 1 failed**（8.79s，0 断言失败；1 例失败为 PySide6 环境阻断，非断言失败）；排除真实装配例复核 **39 passed, 1 deselected**（8.35s）。既有 19 纯服务层 + R1 新增 20 纯服务层在 Windows 实际通过。
- E1 / E2 排除真实装配链：**58 passed, 6 deselected**（6.07s，0 断言失败；6 例 deselected 为 PySide6 装配阻断）。
- D 三文件排除装配 / 启动链：**31 passed, 9 deselected**（5.32s，0 断言失败）。
- 授权纯服务层（grant / d6_audit / d6_confirm / d4_entry）：**159 passed, 7 failed**（24.63s；7 例失败为既有 C3 audit journal 目录句柄阻断，非本轮引入）。
- **未覆盖**：真实装配类用例经 `main.create_application` 实例化 `Ncm2Application`，导入链触发 `app.py:16` 的 `from PySide6.QtWidgets import QApplication`，副本未装 PySide6，运行即被 `ModuleNotFoundError: No module named 'PySide6'` 阻断；以 Linux offscreen 实测为准，**不以 Linux 结果冒充 Windows 通过**。
- 沿用既有平台限制（不在本轮销账）：C1/C2 PySide6 未装；C3 audit journal 目录句柄 Errno 13；C4 软链 WinError 1314。
- 完整取证见 Windows 日志 `stage2d-impl_D7-批次E3-R1_delete_service_windows_实测_result.txt`。

### 22.5 提交链与 Raw 核验

| 序 | 笔类型 | 完整 SHA | 父 SHA | numstat |
|---|---|---|---|---|
| 1 | 源码（`cloud/delete_service.py`） | `35b1d478f2f9d2d965aeeb9e943eee046da74e46` | `ffa3883bf3f35d8174639a8007f1aa944e03a20b` | 1 文件，+51 / −20 |
| 2 | 隔离测试（`tests/test_d7_e3_delete_service.py`） | `1d3ad3d30bd955dffe8465a36686950ca917402f` | `35b1d478f2f9d2d965aeeb9e943eee046da74e46` | 1 文件，+504 / −0 |
| 3 | Linux 日志 | `ebbdd961a649ecb5136a6576a7aaffaaffe1141e` | `1d3ad3d30bd955dffe8465a36686950ca917402f` | 1 文件，+127 / −0 |
| 4 | Windows 日志 | `7247f21dda1b1af073e6444dd22fe254846c9c75` | `ebbdd961a649ecb5136a6576a7aaffaaffe1141e` | 1 文件，+115 / −0 |
| 5 | 台账（二十二章，本笔） | 见提交后 `git show --numstat` | `7247f21dda1b1af073e6444dd22fe254846c9c75` | 1 文件，见提交后 numstat |

提交链连续：`ffa3883 → 35b1d47 → 1d3ad3d → ebbdd96 → 7247f21 → 台账笔`；祖先链未改写，远端 `main` 指针与本地 HEAD 一致后推送。

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；中文文件名路径段 `urllib.parse.quote(seg, safe="")` 分段编码；下列各笔固定 SHA 核验均为 HTTP 200，下载字节 = 本地字节，下载 SHA-256 = 本地 SHA-256。

#### 22.5.1 笔1 源码 Raw 核验（固定 `35b1d47`，相对 `ncm2/src/ncm2/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `cloud/delete_service.py` | 30746 | `7c61c30de7be13a2f0a4625502ec772f4392476b71a255aacfadaeb2a45a4479` |

#### 22.5.2 笔2 测试 Raw 核验（固定 `1d3ad3d`，相对 `ncm2/tests/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `test_d7_e3_delete_service.py` | 51077 | `fdad9858a87fbc7fdb71ac47a4cbc6a038364e0d85258c54be72a45b45b4760f` |

#### 22.5.3 笔3 Linux 日志 Raw 核验（固定 `ebbdd96`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次E3-R1_delete_service_result.txt` | 11209 | `f03c2cd61de131c943ce3bb7db8a8ccdf8775716f4f0c70de6d8059715c1a9c8` |

#### 22.5.4 笔4 Windows 日志 Raw 核验（固定 `7247f21`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次E3-R1_delete_service_windows_实测_result.txt` | 8542 | `f9ea0d729595c00f1f7248c699cc558eb5cf67a7ab50ae1b603bb28659a0512c` |

> 台账文件自身随台账笔更新；其 Raw 以最后一笔固定 SHA 为准，不在本表列历史快照哈希，避免台账内容与其自身哈希互相漂移。

### 22.6 边界与挂账沿用

- 仅使用隔离库、隔离目录与临时测试数据；未触碰约三万本正式资料；未连接真实小蓝云盘 / 缤纷云 / 小蓝 S4；无真实上传 / 下载 / 删除 / 覆盖 / 移动 / 复制 / 迁移；未使用真实云端凭据。
- 未改 E1 只读适配层 / 对账采集层；未改 ORM 既有表结构；未重写 D5/D6 授权 / 确认 / 审计已验收机制；生产 fail-closed 未改为默认放行；未开放 UI / 任务中心真实删除入口。
- 真实 HTTP 删除传输（Cloudreve v4 / S3 删除接口）未接入，归后续批次；本轮全部 mock transport。真实云端删除尚未在真实小蓝云盘 / 缤纷云 / 小蓝 S4 验证，隔离 mock 通过不代表真实链路可用。
- 既有平台限制挂账沿用不销：C1/C2 PySide6（Windows 未装，真实启动装配例阻断）、C3 audit journal 目录句柄 Errno 13、C4 软链 WinError 1314；跨进程 / 跨机器并发定序、多对象批量删除拆分编排、真实删除回执一致性与远端复核协调沿用历史挂账。
- 状态：待 ChatGPT 独立复核（2026-12-23）。本轮不宣布 E3 通过，不进入 E4/F；E3-R1 完成不代表允许真实云端操作，真实云盘删除尚未验证，未开放任何真实云端删除入口。

## 二十三、D7 批次 E3-R2：执行前未知大小身份复核收口（定向修复）

> 状态：待 ChatGPT 独立复核（2026-12-23）。修复基线 E3-R1 台账笔 `6339e0a03e5809e221845a479af8f44de79b08b6`；R1 四项修复保持不动、未回退。本轮只修复执行前远端身份复核不得让未知大小通过这一项漏洞，不重做 E3，不追加新功能，不进入 E4/F。
> 边界沿用：隔离库 / 临时数据 / 内存 Mock Transport；不连真实小蓝云盘 / 缤纷云 / 小蓝 S4，不用真实凭据，不碰正式资料；不改 E1、E2、D5、D6 已验收机制，不改 ORM 既有表结构，不重写授权 / 确认 / 审计机制，不扩大为新身份体系，不引入未经审计的远端指纹推断。

### 23.1 复核缺口与本轮目标

1. **执行前未知大小被误判匹配**：R1 已在授权前用 `remote_size=None → size_unknown` fail-closed，但执行前复核 `_compare_remote()` 的大小比较原为双向可选——`if snapshot.size is not None and remote.size is not None and snapshot.size != remote.size`。当预览快照大小已知、执行前重读远端 `remote.size is None`、且双方均无可比对 SHA-256 时，比较被跳过并返回匹配，身份不充分对象可能继续走向删除传输。
2. **本轮口径**：执行前复核与 R1 既定授权前 `None` fail-closed 同一身份口径。快照大小已知时，远端大小缺失即身份证据不足、拒绝匹配；`None` 全程不折算为 `0`；合法零字节 `0↔0` 正常匹配；对象键、ETag、`identity_confidence=high` 均不作为大小 / 哈希证据；只有执行前重读身份满足既有核验契约才继续；读取异常仍走 `remote_read_failed` fail-closed，不误判对象不存在。

### 23.2 源码事实（改动仅限 `cloud/delete_service.py`，不改 ORM 表结构）

- **大小段口径收紧**：`_compare_remote()` 在快照大小已知（`snapshot.size is not None`）时，先判远端 `remote.size is None` → 拒绝「远端大小缺失，身份证据不足」；再比对双方大小是否一致；快照大小未知（`snapshot.size is None`）时维持既有不比较大小的语义，不擅自扩大收紧范围。
- **哈希分支不变**：双方均有可比对 SHA-256 才比指纹；快照有哈希而远端无哈希 → 拒绝「远端缺少可比对 SHA-256」；ETag 不计为 SHA-256。
- **未改动**：R1 竞态收口（`_safe_head` 独立 `(remote, ok)`）、SELECTED 单对象校验、执行审计强制、授权前 None/0 区分；删除任务模型 / 状态机 / 预览摘要 / 删除传输抽象 / 幂等键 / 恢复档位 / 授权绑定 / 凭证一次性消费 / 审计意图与结果记录均未改动；未新增第二条绕开既有授权、确认、审计的执行通道。

### 23.3 测试清单（`tests/test_d7_e3_delete_service.py`，既有 40 + R2 新增 6 = 46 例）

既有 40 例保留未删、未放宽断言（见 22.3）；R2 新增 6 例均走 `execute()` 真实编排路径（非直接单测 `_compare_remote`）：

| # | 用例 | 断言对象 |
|---|---|---|
| 41 | `test_r2_preview_size_known_remote_size_none_no_sha_blocked` | 快照已知大小、执行前远端大小变 `None`、无 SHA：`ABORTED(identity_changed)`，delete 零调用 |
| 42 | `test_r2_same_etag_high_confidence_size_none_still_blocked` | ETag 相同、`identity_confidence=high`、键相同，远端大小仍缺失：仍 `identity_changed`，零删除 |
| 43 | `test_r2_sha_and_size_match_normal_execution` | 执行前远端大小与 SHA 均满足既有身份核验：正常闭环（completed / gone / delete 1） |
| 44 | `test_r2_zero_byte_snapshot_zero_byte_remote_match` | 合法零字节：快照 `0`、远端 `0` 正常匹配并删除，删除记录 `size=0` |
| 45 | `test_r2_zero_byte_snapshot_remote_size_none_blocked` | 快照 `0`、执行前远端大小变 `None`：`identity_changed`，零删除 |
| 46 | `test_r2_execute_head_read_failure_still_fail_closed` | 执行前读取异常仍 fail-closed：判 `remote_read_failed`，不误判对象不存在，零删除 |

### 23.4 双端实测结果（实际运行，非旧日志替代）

#### 23.4.1 Linux（vm，offscreen）

- 环境：Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`；取证时间 2026-12-23 14:08:57 +0800。
- E3 删除服务层全量：**46 passed**（11.39s，0 failed；既有 40 + R2 新增 6）。
- E1 / E2 云端既有回归：**64 passed**（8.16s，0 failed；E1 27 + E1-R1 11 + E2 26）。
- D 批次已验收机制定向回归：**40 passed**（9.28s，0 failed）。
- D4/D5/D6 授权 / 安全链路回归：**357 passed**（70.21s，0 failed）。
- 全量：**943 passed, 1 warning**（157.89s，0 真实失败）。警告为既有 `test_ingest_archive.py` zipfile 重复名 UserWarning，非本轮引入。
- 编译 / 导入：`py_compile` OK；`ncm2.cloud` 包导入 OK，懒加载无循环导入。

#### 23.4.2 Windows（隔离副本 `%TEMP%\ncm2-win-check`，实际取证）

- 环境：Windows AMD64；Python 3.13.16；pytest 9.2.0；SQLAlchemy 2.1.10；git 2.56.1.windows.1；**PySide6 未安装**。取证时间 2026-12-23 14:12:04 +08:00；基线 `origin/main=255aa36`，checkout 后取证，副本内不提交。
- E3 隔离可跑子集：**45 passed, 1 failed**（9.89s，0 断言失败；1 例失败为 PySide6 环境阻断，非断言失败）；排除真实装配例复核 **45 passed, 1 deselected**（9.74s）。既有 R1 服务层 39 + R2 新增 6 纯服务层在 Windows 实际通过。
- E1 / E2 排除真实装配链：**58 passed, 6 deselected**（5.98s，0 断言失败；6 例 deselected 为 PySide6 装配阻断）。
- D 三文件排除装配 / 启动链：**31 passed, 9 deselected**（4.65s，0 断言失败）。
- 授权纯服务层（grant / d6_audit / d6_confirm / d4_entry）：**159 passed, 7 failed**（24.72s；7 例失败为既有 C3 audit journal 目录句柄阻断，非本轮引入）。
- **未覆盖**：真实装配类用例经 `main.create_application` 实例化 `Ncm2Application`，导入链触发 `app.py:16` 的 `from PySide6.QtWidgets import QApplication`，副本未装 PySide6，运行即被 `ModuleNotFoundError: No module named 'PySide6'` 阻断；以 Linux offscreen 实测为准，**不以 Linux 结果冒充 Windows 通过**。
- 沿用既有平台限制（不在本轮销账）：C1/C2 PySide6 未装；C3 audit journal 目录句柄 Errno 13；C4 软链 WinError 1314。
- 完整取证见 Windows 日志 `stage2d-impl_D7-批次E3-R2_delete_service_windows_实测_result.txt`。

### 23.5 提交链与 Raw 核验

| 序 | 笔类型 | 完整 SHA | 父 SHA | numstat |
|---|---|---|---|---|
| 1 | 源码（`cloud/delete_service.py`） | `577c77608bda05a1a5a5ab8875f7ae93bf1d4078` | `6339e0a03e5809e221845a479af8f44de79b08b6` | 1 文件，+10 / −3 |
| 2 | 隔离测试（`tests/test_d7_e3_delete_service.py`） | `7d9ab3e4b6226bf5534be69db67a4c6fd5c03d7c` | `577c77608bda05a1a5a5ab8875f7ae93bf1d4078` | 1 文件，+148 / −0 |
| 3 | Linux 日志 | `255aa36c27a978c3a03c1d7f53441828f5cdddd2` | `7d9ab3e4b6226bf5534be69db67a4c6fd5c03d7c` | 1 文件，+127 / −0 |
| 4 | Windows 日志 | `b53e080ca6e54095208d93f6d4378145d9be6ad8` | `255aa36c27a978c3a03c1d7f53441828f5cdddd2` | 1 文件，+132 / −0 |
| 5 | 台账（二十三章，本笔） | 见提交后 `git show --numstat` | `b53e080ca6e54095208d93f6d4378145d9be6ad8` | 1 文件，见提交后 numstat |

提交链连续：`6339e0a → 577c776 → 7d9ab3e → 255aa36 → b53e080 → 台账笔`；祖先链未改写，远端 `main` 指针与本地 HEAD 一致后推送。

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；中文文件名路径段 `urllib.parse.quote(seg, safe="")` 分段编码；下列各笔固定 SHA 核验均为 HTTP 200，下载字节 = 本地字节，下载 SHA-256 = 本地 SHA-256。

#### 23.5.1 笔1 源码 Raw 核验（固定 `577c776`，相对 `ncm2/src/ncm2/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `cloud/delete_service.py` | 31005 | `2924c641e38d24acfc15453e72245517e5a3a03658593d0379d8ebe9531274f4` |

#### 23.5.2 笔2 测试 Raw 核验（固定 `7d9ab3e`，相对 `ncm2/tests/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `test_d7_e3_delete_service.py` | 57686 | `859fcc18dbb1a54e2d7ba8349e7610582cc410bb224b9ff09de2fa844ccb79f6` |

#### 23.5.3 笔3 Linux 日志 Raw 核验（固定 `255aa36`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次E3-R2_delete_service_result.txt` | 10954 | `6db13266b8b1e1e43cc93fe044bcfea7bd61d2379bee9444ee3805bd5e8b72b6` |

#### 23.5.4 笔4 Windows 日志 Raw 核验（固定 `b53e080`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次E3-R2_delete_service_windows_实测_result.txt` | 9947 | `92e2211043211efef1de3e7732939af8c8c36cc06ce699f8336c4f89bea920d8` |

> 台账文件自身随台账笔更新；其 Raw 以最后一笔固定 SHA 为准，不在本表列历史快照哈希，避免台账内容与其自身哈希互相漂移。

### 23.6 边界与挂账沿用

- 仅使用隔离库、隔离目录与临时测试数据；未触碰约三万本正式资料；未连接真实小蓝云盘 / 缤纷云 / 小蓝 S4；无真实上传 / 下载 / 删除 / 覆盖 / 移动 / 复制 / 迁移；未使用真实云端凭据。
- 未改 E1 只读适配层 / 对账采集层、E2 上传编排；未改 ORM 既有表结构；未重写 D5/D6 授权 / 确认 / 审计已验收机制；生产 fail-closed 未改为默认放行；未开放 UI / 任务中心真实删除入口。
- 真实 HTTP 删除传输（Cloudreve v4 / S3 删除接口）未接入，归后续批次；本轮全部 mock transport。真实云端删除尚未在真实小蓝云盘 / 缤纷云 / 小蓝 S4 验证，隔离 mock 通过不代表真实链路可用。
- 既有平台限制挂账沿用不销：C1/C2 PySide6（Windows 未装，真实启动装配例阻断）、C3 audit journal 目录句柄 Errno 13、C4 软链 WinError 1314；跨进程 / 跨机器并发定序、多对象批量删除拆分编排、真实删除回执一致性与远端复核协调沿用历史挂账。
- 状态：待 ChatGPT 独立复核（2026-12-23）。本轮不宣布 E3 通过，不进入 E4/F；E3-R2 完成不代表允许真实云端操作，真实云盘删除尚未验证，未开放任何真实云端删除入口。

## 二十四、D7 批次 E4：凭据 Vault / 完整五级身份 / A06·A07 清洗闭环 / 冲突停止与恢复核验

> 状态：待 ChatGPT 独立复核（2026-12-23）。开工基线 E3-R2 台账笔 `504d994bce775d462fc78fb7259c6703f8796c39`；E1、E2、E3、D5、D6 已验收机制未重写、未回退。本批仅隔离实现，不接真实云盘，不操作正式资料；五项方案已经独立复核拍板，直接执行。
> 边界沿用：隔离库 / 隔离目录 / 临时数据；不连真实小蓝云盘 / 缤纷云 / 小蓝 S4，不用真实云端凭据，不碰正式资料；不开放真实上传 / 下载 / 删除 / 覆盖 / 移动 / 复制 / 迁移 / 批量清洗入口；不借用 CLOUD_READ 写入；缺可信上下文 / 授权 / 审计 / 凭据 fail-closed；不为通过测试销 C1/C2/C3/C4 或 D5 历史挂账；不进入 F 集成发布。

### 24.1 范围与五项裁决落地

1. **凭据 Vault（PBKDF2-HMAC-SHA256 + Fernet）**：`core/crypto.py` 纯函数加解密；`DEFAULT_ITERATIONS=600_000`，随机 salt，Fernet 兼容 32 字节派生密钥；版本化密文包（`v`/`alg`/`it`/`salt`/`ct`，JSON urlsafe base64）；异常体系 `CryptoError/CryptoInvalidKeyError/CryptoCorruptError/CryptoLockedError`；`measure_unlock_seconds` 实测解锁耗时；`clear_buffer` 尽力清理并声明不承诺 Python 内所有内存副本物理清零。`security/vault.py` 提供创建 / 读取 / 更新 / 吊销 / 轮换 / 状态查询，按后端 / 账户 / 用途三维隔离；锁定态读写 fail-closed；终态不可经更新或异常重试复活；视图 / 异常不回显密钥。不硬编码主密钥、不持久化派生密钥、不降级明文或默认凭据。旧版 `core/crypto.py` 源码不在仓内，不声称旧版密文兼容（兼容性证据边界已在代码注释与日志记录）。
2. **脱敏扩展层归属**：未改 D6 已验收 `audit_service.redact`；`security/redact_ext.py` 独立扩展层，先调 D6 既有 redact，再补 Authorization Header、URL query 敏感参数、Token/Secret/Password/API Key/Signature 等字段；覆盖日志 / 异常 / 任务详情 / 审计 detail / 预览摘要；不改 D6 事件结构、授权判断或审计机制。
3. **远端对象身份关联**：本地清洗不联网、不触发远端读取；`library/identity.py` 仅建可选远端身份关联快照（后端标识 / 对象键 / 远端身份字段 / 对应本地版本身份 / 关联时间与快照版本）；无远端身份时 `present=False` 明确不存在，不伪造；A06 重传后必须重新核验远端对象，不把历史远端快照当当前事实。
4. **A07 人工复核服务层**：`library/review_service.py` 候选 → 待复核 → 逐项勾选 → 复核结论 → 隔离写回 → 旧本清单；结论落库，记录操作者 / 时间 / 对象身份 / 前后快照；逐项勾选可单独追溯；不自动替用户下人工结论；不把 `approved` 自动推断为 `confirmed`；非 confirmed 拒绝写回；旧本只记清单不自动删；写回只经隔离 Mock Adapter，不接 UI / 正式资料。
5. **plain→encrypted 迁移演练**：`security/vault_migration.py` 迁移前备份 → 逐条加密 → 逐条解密回读校验 → 检查点 → 模拟中断 → 从检查点恢复 → 已迁移 / 未迁移状态核验 → 模拟失败 → 回滚 → 备份与恢复结果一致性；在隔离数据库与临时文件上真实操作，非纯 mock 返回值；成功 / 失败 / 中断 / 恢复 / 回滚均留可追溯记录。

### 24.2 源码事实（新增 7 模块 + 修改 5 文件；ORM 追加 6 表，SCHEMA_VERSION 10→11）

**新增源码（`src/ncm2/`）**

| 模块 | 职责 |
|---|---|
| `core/crypto.py` | PBKDF2-HMAC-SHA256 + Fernet 加解密纯函数、版本化密文包、解锁耗时测量、异常体系 |
| `security/vault.py` | `VaultService` 凭据条目 CRUD / 吊销 / 轮换 / 状态查询 / 三维隔离 / 锁定 fail-closed；`CredentialView` 不回显密钥 |
| `security/vault_migration.py` | `VaultMigrationService` 备份 / 逐条迁移回读校验 / 检查点 / 中断恢复 / 回滚 / 一致性核验 |
| `security/redact_ext.py` | 独立脱敏扩展层（标量 `redact_extended` + 递归 `redact_structure`），先调 D6 既有 redact |
| `library/identity.py` | 五级身份 dataclass（资料 / 文件 / 版本 / 副本 / 远端对象）+ `IdentitySnapshot` + 一致性 / 完整性 / 冲突判定 |
| `library/clean_service.py` | A06 `CleanService` 候选发现 / 预览 / apply / 恢复；规则版本与摘要、前后指纹大小、幂等键、审计门禁；`CleanAdapter` 协议 |
| `library/review_service.py` | A07 `ReviewService` 复核任务 / 逐项勾选 / 结论 / 隔离写回 / 旧本清单；`ReviewAdapter` 协议（无 delete 方法） |

**修改文件**

- `library/orm.py`：末尾追加 `credential_entries`（唯一约束纳入 `version_no`）、`credential_migration_runs`、`remote_identity_links`、`clean_tasks`、`review_tasks`、`review_items` 六表及配套状态常量。
- `db/database.py`：`SCHEMA_VERSION` `"10" → "11"`。
- `context.py`：补 `vault_service/clean_service/review_service` 三槽位与三个 attach 方法（CRLF 保留）。
- `security/__init__.py`：仅导出 `redact_extended/redact_structure`；vault / migration 由测试子模块直接导入，避免包级 eager 导入环。
- `requirements.txt`：启用 `cryptography>=42`（隔离 venv 实测 51.0.1）；`requests` 仍注释（E4 不联网）。

**未改动**：E1 Cloudreve / S3 适配层、E2 上传编排、E3 删除编排、D5 `GrantService`/`GrantObject`、D6 `ConfirmService`/`AuditService`/既有 redact；既有 ORM 表结构与状态常量未改写；未新增第二条绕开授权 / 确认 / 审计的执行通道。

### 24.3 测试清单（`tests/test_d7_e4_*.py`，6 文件 80 例）

| 文件 | 例数 | 覆盖要点 |
|---|---:|---|
| `test_d7_e4_crypto_vault.py` | 21 | crypto 往返 / 错口令 / 损坏 / 空口令 / 版本化格式 / 不明文；Vault 锁定 fail-closed / 读写 / 无明文落库 / 同范围冲突 / 三维隔离 / 吊销 / 过期 / 轮换链 / 更新 / 终态不可复活 / 损坏解密 / 缺失 / 视图异常不回显 / lock 释放 |
| `test_d7_e4_vault_migration.py` | 5 | 成功加密回读校验 / 中断检查点恢复 / 回滚一致性 / 未解锁 fail-closed / 运行留痕 |
| `test_d7_e4_redact_ext.py` | 11 | Bearer/Basic 头 / URL query / api_key / 补充字段 / 异常消息 / 自由文本 / dict 递归 / JSON 串 / 标量类型保留 / D6 能力保留 |
| `test_d7_e4_identity.py` | 18 | 五级贯通 / 无远端合法 / 四类必需字段缺失 / 指纹大小不一致 / ETag 冒充哈希 / 副本缺 id / 副本指纹非法 / 远端缺后端键 / 远端指纹非法 / 同版 / 变化 / 不确定停止 / 首次登记 / 快照往返重核验 |
| `test_d7_e4_clean_service.py` | 14 | 闭环写一次 / 前后指纹大小 / 幂等 / 重复入队 / 身份不完整中止 / 身份变化中止 / 读取失败 / 核验不匹配零写入 / 无 adapter fail-closed / 原始对象不变 / 恢复重核验 / 恢复冲突 / 审计失败零写入 / 无云端传输 |
| `test_d7_e4_review_service.py` | 11 | 闭环写回旧本清单 / 逐项追溯 / 未勾选禁提交 / 不自动推断结论 / 非 confirmed 拒写回 / 无 adapter / 缺操作者 / 无效决策 / 无效结论 / 结论落库时间 / 旧本只记清单不删 |

### 24.4 双端实测结果（实际运行，非旧日志替代）

#### 24.4.1 Linux（vm，offscreen）

- 环境：Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；cryptography 51.0.1；`QT_QPA_PLATFORM=offscreen`；取证时间 2026-12-23 15:10:21 +0800。
- E4 新增六文件：**80 passed**（11.82s，0 failed）。
- E3 删除服务层回归：**46 passed**（14.35s，0 failed）。
- E1 / E2 云端既有回归：**64 passed**（12.45s，0 failed）。
- D 批次定向回归：**40 passed**（13.70s，0 failed）。
- D4/D5/D6 授权 / 安全链路（23 文件）：**370 passed**（96.77s，0 failed）。
- 数据库 / schema 迁移：**15 passed**（4.65s，0 failed；按常量比较，未硬编码旧版本号）。
- 全量：**1022 passed, 1 failed, 1 warning**（221.87s）。唯一 failed 为 `test_d5_three_paths_chain.py::test_meta_edit_object_set_drift_denied`，系全量并发负载下既有时序偶发；单独重跑该文件 **19 passed**（13.53s），判定既有 flaky，非 E4 引入，未删 / 未放宽断言。警告为既有 zipfile 重复名 UserWarning，非本轮引入。
- 编译 / 导入：`py_compile` 新 / 改源码 OK；`ncm2.security` 包入口懒加载无循环导入；context 懒加载三新服务槽位 OK。
- 基线对照：E3-R2 基线全量 943 passed；本轮新增 E4 80 例，全量通过 1022 例（943 + 80 − 1 例全量负载下偶发未过）。

#### 24.4.2 Windows（隔离副本 `%TEMP%\ncm2-win-check`，实际取证）

- 环境：Windows AMD64；Python 3.13.16；pytest 9.2.0；SQLAlchemy 2.1.10；git 2.56.1.windows.1；**PySide6 未安装；cryptography 未安装**。取证时间 2026-12-23 15:11:39 +08:00；基线 `origin/main=e1f6560`，checkout 后取证，副本内不提交。
- E4 服务层四文件（脱敏 / 身份 / 清洗 / 复核，不依赖 cryptography / PySide6）：**54 passed**（5.34s，0 failed；11 + 18 + 14 + 11）。
- E4 阻断组（`crypto_vault` 21 + `vault_migration` 5 = 26 例）：**2 errors during collection**，`ModuleNotFoundError: No module named 'cryptography'`，环境阻断未运行；该 26 例在 Linux（cryptography 51.0.1）实测通过，Windows 缺加密库未覆盖，不擅自安装依赖。
- E3 隔离可跑子集：**45 passed, 1 failed**（10.87s；1 例 PySide6 装配阻断，0 断言失败）。
- E1 / E2 既有回归：**58 passed, 6 failed**（7.23s；6 例 PySide6 装配阻断，0 断言失败）。
- D 批次定向：**31 passed, 9 failed**（6.09s；9 例 PySide6 启动 / 装配链阻断，0 断言失败）。
- D4/D5/D6 安全链路（19 文件纯服务层子集）：**305 passed, 11 failed**（46.89s；7 例既有 C3 audit journal 挂账，4 例 PySide6 装配阻断，0 断言失败）；另 4 文件 collection 阶段即需 PySide6，整体 ERROR（`test_d5_three_paths_chain.py`、`test_d6_d_privacy_leak_closure.py`、`test_d6_d_privacy_platform_search.py`、`test_d6_d_ui_presentation.py`）。
- 数据库 / schema 迁移：**15 passed**（3.41s，0 failed）。
- **结果分类**：实际运行通过（Windows 解释器实测）E4 服务层 54 / E3 45 / E1·E2 58 / D 31 / 安全链路 305 / 库表 15；环境阻断 · cryptography 未装 26 例；环境阻断 · PySide6 未装为真实装配链类用例；尚未实现归后续批次为真实 HTTP 云端链路；本轮远端 / 写回交互均为内存 Mock，仅 Mock 验证。
- 完整取证见 Windows 日志 `stage2d-impl_D7-批次E4_vault_identity_clean_windows_实测_result.txt`。

### 24.5 提交链与 Raw 核验

| 序 | 笔类型 | 完整 SHA | 父 SHA | numstat |
|---|---|---|---|---|
| 1 | 源码（7 新模块 + 5 修改） | `ccd70f3ff37abb135bd09b2f77aeade5a0a16f75` | `504d994bce775d462fc78fb7259c6703f8796c39` | 12 文件，+2310 / −2 |
| 2 | 隔离测试（6 文件） | `e1f656056356c122692ba159247555bf000c5bc3` | `ccd70f3ff37abb135bd09b2f77aeade5a0a16f75` | 6 文件，+1338 / −0 |
| 3 | Linux 日志 | `14d253aca158ffb2581e559a08a8a6183b9ecfbc` | `e1f656056356c122692ba159247555bf000c5bc3` | 1 文件，+197 / −0 |
| 4 | Windows 日志 | `ce93e3985567ccf17dbb289d8ddf0e3e758be001` | `14d253aca158ffb2581e559a08a8a6183b9ecfbc` | 1 文件，+182 / −0 |
| 5 | 台账（二十四章，本笔） | 见提交后 `git show --numstat` | `ce93e3985567ccf17dbb289d8ddf0e3e758be001` | 1 文件，见提交后 numstat |

提交链连续：`504d994 → ccd70f3 → e1f6560 → 14d253a → ce93e39 → 台账笔`；祖先链未改写，远端 `main` 指针与本地 HEAD 一致后推送。

源码笔 numstat 明细：`requirements.txt` +1/−1；`context.py` +37/−0；`core/crypto.py` +235/−0；`db/database.py` +1/−1；`clean_service.py` +365/−0；`identity.py` +231/−0；`orm.py` +252/−0；`review_service.py` +316/−0；`security/__init__.py` +3/−0；`redact_ext.py` +179/−0；`vault.py` +356/−0；`vault_migration.py` +334/−0。
测试笔 numstat 明细：`clean_service` +323/−0；`crypto_vault` +290/−0；`identity` +203/−0；`redact_ext` +120/−0；`review_service` +219/−0；`vault_migration` +183/−0。

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；中文文件名路径段 `urllib.parse.quote(seg, safe="")` 分段编码；下列各笔固定 SHA 核验均为 HTTP 200，下载字节 = 本地字节，下载 SHA-256 = 本地 SHA-256。

#### 24.5.1 笔1 源码 Raw 核验（固定 `ccd70f3`，相对 `ncm2/src/ncm2/`；`requirements.txt` 相对 `ncm2/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `requirements.txt` | 393 | `0a8a62da897546ecd1204af4a9d3e45535ad4a49c8f935fc30ccb9725d8947d2` |
| `src/ncm2/context.py` | 17855 | `0bc79f4f1fd56c7865aa2851f165c5c0bf9e58c4714fb604a0a452a76ed0ce57` |
| `src/ncm2/core/crypto.py` | 8444 | `f1336d655905286ddcbdb923d980ddeca1b8d0dd15b272fd82494681009c5760` |
| `src/ncm2/db/database.py` | 4023 | `5bef54926f120fea953d3d3f8117f011dc238421f4f8865ca92389a390c7ae40` |
| `src/ncm2/library/clean_service.py` | 14544 | `b23c7021c706e7523b27c7dd462e78c424727a0abbbd23856b63893884120852` |
| `src/ncm2/library/identity.py` | 8598 | `0681af7685de1e266a8ab9843e6834276116b39a80646fe961c57cdfaffeac57` |
| `src/ncm2/library/orm.py` | 45297 | `54599bbc73239155d81d4e284643eda9cedcf7830154c9f9d7f8e821a3d7d85c` |
| `src/ncm2/library/review_service.py` | 11347 | `3ba8178f26dd4b22c6333b01114a018145497b42b6bdee988a5e5c676f73cb44` |
| `src/ncm2/security/__init__.py` | 4166 | `c0afadbc7a22567b0645201b9b8532cfd1255e04289d1009dc721e0a8a0739e8` |
| `src/ncm2/security/redact_ext.py` | 6559 | `df5ffb2c3ad7ffe052d22ff2ba8f4b593085abbfaeb81852a22ee9b4dc82c213` |
| `src/ncm2/security/vault.py` | 13330 | `a5e12458212f2c1f8dc08fa43dade7a7146641a64a354c6b6d5fc9775ff8ea4c` |
| `src/ncm2/security/vault_migration.py` | 14130 | `65340ccbed216b3c988c4ccd0f92ef188feee50349fc7bd2878ae93bcf885817` |

#### 24.5.2 笔2 测试 Raw 核验（固定 `e1f6560`，相对 `ncm2/tests/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `test_d7_e4_clean_service.py` | 11778 | `8bca1b549fa27de48efa8f620926c756039646b02e89baa6b41a26316b9b5752` |
| `test_d7_e4_crypto_vault.py` | 11080 | `d66c9c91c7ad42229f7fc610632c3ab01dbd98b5f1a360f049820d99bfe1f3ee` |
| `test_d7_e4_identity.py` | 7685 | `f31389528a5c21a02b3507c849e51048e0b35c04a232794e620d55c038a01b64` |
| `test_d7_e4_redact_ext.py` | 4259 | `b4d4b1594a075896d19ee44298a996fbcfde3651be60628632117fd615bf093c` |
| `test_d7_e4_review_service.py` | 9086 | `bbc023a5db91201d0c883ef166638ebff8712712e9062482f918bdb57dbb4458` |
| `test_d7_e4_vault_migration.py` | 6955 | `6be4822419280de9aae3c8b02a3ed09c45ec60324a8a6ce88aa050099c90a4e2` |

#### 24.5.3 笔3 Linux 日志 Raw 核验（固定 `14d253a`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次E4_vault_identity_clean_result.txt` | 18227 | `caf88775808e87da714dd10870bc265591152b4c6399b07142114ff6b232bcd7` |

#### 24.5.4 笔4 Windows 日志 Raw 核验（固定 `ce93e39`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次E4_vault_identity_clean_windows_实测_result.txt` | 13108 | `39b2ef44c4721a3bd34045a12132095979f2f80c65cfc43682c797de8326e929` |

> 台账文件自身随台账笔更新；其 Raw 以最后一笔固定 SHA 为准，不在本表列历史快照哈希，避免台账内容与其自身哈希互相漂移。

### 24.6 边界与挂账沿用

- 仅使用隔离库、隔离目录与临时测试数据；隔离测试只用专门生成的假凭据；未触碰正式资料；未连接真实小蓝云盘 / 缤纷云 / 小蓝 S4；无真实上传 / 下载 / 删除 / 覆盖 / 移动 / 复制 / 迁移；未使用真实云端凭据。
- 未改 E1 只读适配层 / 对账采集层、E2 上传编排、E3 删除编排；未重写 D5 授权 / D6 确认 / 审计已验收机制；生产 fail-closed 未改为默认放行；未开放 UI / 任务中心真实云端写入口或批量清洗正式资料入口。
- 真实 HTTP 云端链路（Cloudreve v4 / S3 上传 / 删除 / 备份盘写入）与真实凭据 Vault 生产接入未实现，归后续批次；本轮全部内存 reader / Mock Adapter，隔离 Mock 通过不代表真实链路可用。
- 既有平台限制挂账沿用不销：C1/C2 PySide6（Windows 未装，真实启动装配例阻断）、C3 audit journal 目录句柄 Errno 13、C4 软链 WinError 1314；D5 历史挂账不销。Windows 隔离环境 cryptography 未装仅阻断 crypto/vault/迁移演练链，脱敏 / 身份 / 清洗 / 复核服务层不受影响。
- 旧版 `core/crypto.py` 源码不在仓内，本轮不声称与旧版密文格式兼容；PBKDF2 解锁耗时在 Linux 实测环境由 `measure_unlock_seconds` 提供测量口径，目标生产环境耗时待部署前实测复核。
- 状态：待 ChatGPT 独立复核（2026-12-23）。本轮不宣布 E4 通过，不进入 F；E4 完成不代表允许真实云端操作，真实云盘链路尚未验证，未开放任何真实云端写入口。



## 二十五、D7 批次 E4-R1：独立复核未通过后五项定向修复

> 状态：待 ChatGPT 独立复核（2026-12-23）。修复基线 E4 台账笔 `0dfcb15056d192eb7ce9a1b632da1b241c098a15`；E1、E2、E3、D5、D6 已验收机制未重写、未回退。本批仅修复独立复核确认的五项缺口，不扩大到其他批次，不进入 F；隔离实现，不接真实云盘，不操作正式资料。
> 边界沿用：隔离库 / 隔离目录 / 临时数据；不连真实小蓝云盘 / 缤纷云 / 小蓝 S4，不用真实云端凭据，不碰正式资料；不开放真实上传 / 下载 / 删除 / 覆盖 / 移动 / 复制 / 迁移 / 批量清洗入口；不借用 CLOUD_READ 写入；缺可信上下文 / 授权 / 审计 / 凭据 fail-closed；不为通过测试销 C1/C2/C3/C4 或 D5 历史挂账；不进入 F 集成发布。

### 25.1 五项缺口修复落地

1. **脱敏扩展层实际接线**：D6 既有 `audit_service.redact` 函数本体、事件结构、授权判断、审计机制均未改。E4 扩展层 `security/redact_ext.py`（`redact_extended` / `redact_structure`，内部先复用 D6 redact）本轮实际接入五个生产出口：
   - 审计内容：`AuditService.record_event` 标量字段（mode/actor/subject/target/scope_ref/reason）与结构化 `detail_json`（`redact_structure` 递归）；
   - 预览摘要 / 意图：`AuditService.begin_intent` 的 object_summary/detail/source/mode_snapshot；
   - 日志：`context.py` 服务关闭失败日志出口；
   - 任务详情 / 复核备注：`ReviewService` 创建 / 逐项勾选 / 提交结论的 note，以及 `_view`/`_item_view` 的 note/target_ref；
   - 任务详情 / 中止原因：`CleanService._abort` 的 fail_reason 与 `_view` fail_reason。
   接入均为生产业务模块直接调用，不在包级导出或测试中调用冒充完成；审计服务与扩展层之间为方法内延迟导入，避免模块循环。
2. **Vault 解锁口令验证与初始化流程**：新增单向口令验证材料（PBKDF2 派生 32 字节再取 SHA-256 摘要落 `vault_meta` 单例表），不存口令明文、不持久化派生密钥。`initialize()` 首次建立验证材料并进入解锁会话；`unlock()` 凭既有材料常量时间校验，错口令保持锁定、不登记会话口令、不据此新增凭据；`is_initialized` 区分空 Vault 与已初始化；材料缺失 / 损坏 fail-closed；lock 释放口令引用并尽力清理缓冲区，不承诺 Python 内所有内存副本物理清零；不声称与仓外旧版 `crypto.py` 兼容。
3. **A07 全明细完成才允许提交整体结论**：`submit_conclusion` 提交前查询全部明细——零明细拒绝；仍存在 `ITEM_PENDING` 拒绝；全部明细明确处理才允许人工显式提交；不自动推断 confirmed/rejected；逐项操作者 / 时间 / 决策记录保留；非 confirmed 不得写回；不自动删除旧本。
4. **A06 写回前后原始身份核验 + 写回结果回读**：`apply()` 写回前重读原始对象，重算原始 SHA-256 / 大小并与入队 / 预览快照比对（不一致记 `identity_changed` / `size_changed` 中止），再比对清洗后指纹；写回后经 Adapter `read_back()` 回读实际写入结果核对 SHA-256 / 大小（回读失败 `writeback_readback_failed`、不符 `writeback_mismatch`，均不标完成）；不以内存 cleaned_text 替代实际写入核验；被拒后原始对象不被覆盖 / 删除。
5. **远端身份关联边界如实标注**：本地清洗前后身份核验已实现；Mock 重传 / 写回后的远端身份关联快照本轮未实现（仅有 ORM 建模与快照结构，无服务层写入、无重传后重新核验并递增 snapshot_version 环节），待后续受控接入；真实云端适配未接入。不声称已完成重传后远端重新核验。

### 25.2 源码事实（修改 8 文件；ORM 追加 1 表，SCHEMA_VERSION 11→12）

**修改文件（`src/ncm2/`）**

| 文件 | 本轮改动 |
|---|---|
| `core/crypto.py` | 新增 `make_password_verifier` / `verify_password`；`hmac` 常量时间比较；验证材料 dict `salt`/`it`/`verifier`（base64）；派生值尽力清理 |
| `library/orm.py` | 追加 `VaultMetaRow`（`vault_meta` 单例，`meta_id="default"`，salt_b64/iterations/verifier_b64/created_at/updated_at） |
| `db/database.py` | `SCHEMA_VERSION` `"11" → "12"`（版本测试按常量比较，未硬编码旧号） |
| `security/vault.py` | `VaultNotInitializedError`；`initialize` / `unlock` 口令校验 / `is_initialized` / `_load_meta`；错口令不登记会话、不新增凭据 |
| `library/review_service.py` | `submit_conclusion` 全明细闸门；note/target_ref 出口脱敏 |
| `library/clean_service.py` | `CleanAdapter.read_back`；apply 原始身份核验 + 回读核验；fail_reason 出口脱敏 |
| `security/audit_service.py` | `record_event` / `begin_intent` 接扩展层（方法内延迟导入）；D6 `redact` 函数本体未改 |
| `context.py`（CRLF） | 关闭失败日志出口过 `redact_extended` |

**未改动**：E1 Cloudreve/S3 适配层、E2 上传编排、E3 删除编排、D5 `GrantService`/`GrantObject`、D6 `ConfirmService`/`AuditService` 既有 redact；既有 ORM 其他表结构与状态常量未改写；未新增第二条绕开授权 / 确认 / 审计的执行通道。

### 25.3 测试清单（`tests/`，新 4 文件 29 例 + 适配 3 文件）

| 文件 | 例数 | 覆盖要点 |
|---|---:|---|
| `test_d7_e4r1_vault_unlock.py`（新） | 13 | 验证材料往返 / 错误口令拒 / 损坏材料拒 / 首次初始化 / 未初始化解锁拒 / 重复初始化拒 / 重开正确口令 / 重开错口令锁定不登记 / 错口令不能新增凭据 / 材料损坏 fail-closed / 材料缺失 fail-closed / lock 后再读拒绝 / 空口令拒 / 落库不含口令明文 |
| `test_d7_e4r1_review_gate.py`（新） | 6 | 两项只勾一项拒提交 / 全部勾选才允许 / 零明细拒 / pending 夹杂 approved 仍阻断 / 全部处理后仍需人工显式结论 / 未 confirmed 不写回 |
| `test_d7_e4r1_clean_identity.py`（新） | 6 | 闭环回读通过 / 空白换行归一化改动致原始 SHA 变化被拒 / 原始大小变化被拒 / 回读失败不标完成 / 回读指纹大小不符不标完成 / 被拒后原始对象未覆盖删除 |
| `test_d7_e4r1_redact_wiring.py`（新） | 4 | 审计标量+结构化 detail 脱敏 / 意图摘要 detail source 脱敏 / 复核任务明细备注脱敏 / 非敏感正文结构标量保留未整体清空 |
| `test_d7_e4_clean_service.py`（改） | — | 隔离 Mock Adapter 补 `stored` dict 与 `read_back` 回读接口；既有 14 例断言保留 |
| `test_d7_e4_crypto_vault.py`（改） | — | 13 处首次建会话 `unlock("pw")` 适配为 `initialize("pw")`；既有 21 例断言保留 |
| `test_d7_e4_vault_migration.py`（改） | — | 4 处 `unlock("pw")` 适配为 `initialize("pw")`；既有 5 例断言保留 |

E4 既有 80 例全部保留，未删、未放宽、未改写断言；R1 新增 29 例均含反例。

### 25.4 双端实测结果

#### 25.4.1 Linux（vm，offscreen）

- 环境：Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；cryptography 51.0.1；`QT_QPA_PLATFORM=offscreen`；取证时间 2026-12-23 16:30:00 +0800。
- R1 定向四组：**29 passed**（8.77s，0 failed）。
- E4 既有六文件回归：**80 passed**（10.64s，0 failed）。
- D5/D6/E4 关键分组：**584 passed, 468 deselected**（110.90s，0 failed）。
- 全量：**1052 passed, 1 warning**（212.48s）。警告为既有 zipfile 重复名 UserWarning（`test_ingest_archive.py::test_duplicate_exact_name_rejected`），非本轮引入。
- 编译 / 导入：`py_compile` 改源码 OK；audit_service 与 redact_ext 方法内延迟导入无循环导入。

#### 25.4.2 Windows（隔离副本；本轮客户端未接入，未运行，不冒充通过）

- 本轮取证时段仅 Linux 云主机在线，Windows 客户端环境未接入（无 Windows 解释器 / 隔离副本目录 / 桌面通道）；R1 四组 29 例未在 Windows 实跑，不计 Windows 通过数。
- 预判阻断：`test_d7_e4r1_vault_unlock.py` 13 例经 `core.crypto → cryptography`，沿用既有 C2 缺包阻断口径（Windows 隔离环境未装 cryptography）。
- 待补跑：`review_gate` 6 / `clean_identity` 6 / `redact_wiring` 4 共 16 例纯服务层，导入链无 cryptography / PySide6，理论可运行，但本轮未在 Windows 实跑，待客户端在线后按既有隔离副本口径补跑。
- 既有 E4 Windows 54 例服务层结果属于历史提交（`ce93e39`）记录，不沿用作本轮 R1 的 Windows 通过证据。
- 完整取证见 Windows 日志 `stage2d-impl_D7-批次E4R1_定向修复_windows_实测_result.txt`。

### 25.5 提交链与 Raw 核验

| 序 | 笔类型 | 完整 SHA | 父 SHA | numstat |
|---|---|---|---|---|
| 1 | 源码（8 修改文件） | `5501877f1ef97188998f59dd5c77606aa7ea310a` | `0dfcb15056d192eb7ce9a1b632da1b241c098a15` | 8 文件，+226 / −40 |
| 2 | 隔离测试（7 文件：3 改 + 4 新） | `2f9d7096325a38e1e90d36ea4a8ef8765e49df93` | `5501877f1ef97188998f59dd5c77606aa7ea310a` | 7 文件，+659 / −17 |
| 3 | Linux 日志 | `96ab5db925186bf512046311657400b22c6b6361` | `2f9d7096325a38e1e90d36ea4a8ef8765e49df93` | 1 文件，+104 / −0 |
| 4 | Windows 日志 | `4f200e35672010805d2f020fb1accf358a89fb9f` | `96ab5db925186bf512046311657400b22c6b6361` | 1 文件，+70 / −0 |
| 5 | 台账（二十五章，本笔） | 见提交后 `git show --numstat` | `4f200e35672010805d2f020fb1accf358a89fb9f` | 1 文件，见提交后 numstat |

提交链连续：`0dfcb15 → 5501877 → 2f9d709 → 96ab5db → 4f200e3 → 台账笔`；祖先链未改写，远端 `main` 指针与本地 HEAD 一致后推送。

源码笔 numstat 明细：`context.py` +2/−1；`core/crypto.py` +50/−0；`db/database.py` +1/−1；`clean_service.py` +37/−3；`orm.py` +20/−0；`review_service.py` +19/−14；`audit_service.py` +28/−13；`vault.py` +69/−8。
测试笔 numstat 明细：`clean_service` +5/−0；`crypto_vault` +13/−13；`vault_migration` +4/−4；`r1_clean_identity` +175/−0；`r1_redact_wiring` +130/−0；`r1_review_gate` +123/−0；`r1_vault_unlock` +209/−0。

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；中文文件名路径段 `urllib.parse.quote(seg, safe="")` 分段编码；下列各笔固定 SHA 核验均为 HTTP 200（匿名无凭证），下载字节 = 本地字节，下载 SHA-256 = 本地 SHA-256。

#### 25.5.1 笔1 源码 Raw 核验（固定 `5501877`，相对 `ncm2/src/ncm2/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `context.py` | 17941 | `b15c6fcae2353de10c04bce2b6a13a242eeaf5178aaa8dae1de426ecd1ce055d` |
| `core/crypto.py` | 10345 | `e7080dd25c0bc02da55fba60b96bffd5bd9b41dcc5d440d99c807c62dbfd17bd` |
| `db/database.py` | 3975 | `51045ec0e7994cd0287b4f36486f6e479b0dcfd1b0384fd0b71d3d0c9bf303cc` |
| `library/clean_service.py` | 16650 | `24f124688f34b7540df0faa75bda313e237bd630cbae6d532e53d9a03bf693c9` |
| `library/orm.py` | 46225 | `1f331ca961c464173520d8de2d98dbbd153e3b3fed1c2b713b6fd40a119ad27f` |
| `library/review_service.py` | 11854 | `6bf88ce25b008525f49d25ac139949f6a284fe107eb55679e8abc84778fef097` |
| `security/audit_service.py` | 32915 | `253e699f81c12709f10903447d7b8fef54c92c073d6b5603eb87bb0f4560fbe1` |
| `security/vault.py` | 16132 | `617a9cdc0c6a0b423359da0ac2d102cb63d42d238620491380b0b937c251c359` |

#### 25.5.2 笔2 测试 Raw 核验（固定 `2f9d709`，相对 `ncm2/tests/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `test_d7_e4_clean_service.py` | 11992 | `83d98f5324c085100571bde2c84d434b8b8c9df17148fa65b8d2de58c0ed4c07` |
| `test_d7_e4_crypto_vault.py` | 11132 | `0d5f663ea37fd947a28dec3858f5225c7eb58dc0e01829c8ce57162ac2263bee` |
| `test_d7_e4_vault_migration.py` | 6971 | `7c993b41b65c5e2439876cae47f71fa587a3d023842964b351e17331154d2da6` |
| `test_d7_e4r1_clean_identity.py` | 6491 | `2d7cad43215be8428dbdc5837363169cba70a0e77779600cd2ddf5f5a1657365` |
| `test_d7_e4r1_redact_wiring.py` | 4834 | `6c800439b09ae3767112e9aed9af348e7bc7b37dd331aff5f151f66a16db63ca` |
| `test_d7_e4r1_review_gate.py` | 4932 | `1f555b2903d75a8971efa636e4c2ba1701eab09e581f83951b669932e1b72af5` |
| `test_d7_e4r1_vault_unlock.py` | 7509 | `843f324d5c016ade524c3d20a64696d7848c5a9d945f291b2b6199f654159bef` |

#### 25.5.3 笔3 Linux 日志 Raw 核验（固定 `96ab5db`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次E4R1_定向修复_result.txt` | 9617 | `9a47f0370d8af9c98461eaf018d96ee6cd325123a67d65a7881dec20cca6d1cf` |

#### 25.5.4 笔4 Windows 日志 Raw 核验（固定 `4f200e3`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次E4R1_定向修复_windows_实测_result.txt` | 5929 | `8a0aad3387a8199beb77059360a925d80b07454e3cb96b03300408e50946172f` |

> 台账文件自身随台账笔更新；其 Raw 以最后一笔固定 SHA 为准，不在本表列历史快照哈希，避免台账内容与其自身哈希互相漂移。

### 25.6 关键实现定位（供独立复核按图索骥）

| 项 | 源码文件 | 类 / 函数 | 关键调用入口 |
|---|---|---|---|
| Vault 加密 / 解锁 / 锁定 / 密钥生命周期 | `security/vault.py`；`core/crypto.py` | `VaultService.initialize` / `unlock` / `lock` / `is_initialized` / `unlocked` / `_load_meta` / `_release_password`；`make_password_verifier` / `verify_password` / `_derive` / `clear_buffer` | `initialize` 首建验证材料；`unlock` 常量时间校验后登记内存会话；`lock` 释放口令引用；会话口令仅存 `self._password`，不持久化派生密钥 |
| plain→encrypted 迁移 / 检查点 / 中断恢复 / 回滚 | `security/vault_migration.py` | `VaultMigrationService.start_run` / `migrate` / `recover` / `rollback` / `verify_consistency` / `_save_checkpoint` / `_fail_run` | 迁移前备份 → 逐条加密 → 逐条解密回读校验 → 检查点留痕 → 中断 `recover` → 失败 `rollback` → 一致性核验；隔离库与临时文件真实操作（E4 既有，本轮未改） |
| redact_ext 脱敏扩展层及接入出口 | `security/redact_ext.py`；`security/audit_service.py`；`library/review_service.py`；`library/clean_service.py`；`context.py` | `redact_extended` / `redact_structure`；`AuditService.record_event` / `begin_intent`；`ReviewService` note/target_ref；`CleanService._abort` fail_reason | 审计标量+结构化 detail；意图摘要/detail/source；关闭日志；复核备注/目标引用；清洗中止原因 |
| 五级身份关联快照及 A06 重传后重新核验 | `library/identity.py`；`library/orm.py`；`library/clean_service.py` | `BookIdentity` / `FileIdentity` / `VersionIdentity` / `CopyIdentity` / `RemoteLinkIdentity` / `IdentitySnapshot` / `verify_consistency`；`RemoteIdentityLinkRow`；`CleanService.apply` | 本地清洗前后身份核验在 `apply` 原始 SHA/大小 + 清洗后指纹 + 回读核验链；**重传后远端身份重新核验本轮未实现**（见 25.1 第 5 条边界） |
| A07 人工逐项复核 / 隔离写回 / 旧本清单 | `library/review_service.py` | `ReviewService.create_review` / `add_item` / `check_item` / `submit_conclusion` / `write_back`；`ReviewAdapter.write_back` / `record_old_copy` | 逐项勾选留痕；全明细完成才允许显式结论；仅 confirmed 经隔离 Adapter 写回；旧本只记清单，Adapter 无 delete 方法 |

### 25.7 边界与挂账沿用

- 仅使用隔离库、隔离目录与临时测试数据；隔离测试只用专门生成的假凭据；未触碰正式资料；未连接真实小蓝云盘 / 缤纷云 / 小蓝 S4；无真实上传 / 下载 / 删除 / 覆盖 / 移动 / 复制 / 迁移；未使用真实云端凭据。
- 未改 E1 只读适配层 / 对账采集层、E2 上传编排、E3 删除编排；未重写 D5 授权 / D6 确认 / 审计已验收机制；生产 fail-closed 未改为默认放行；未开放 UI / 任务中心真实云端写入口或批量清洗正式资料入口。
- 远端身份关联三态：(a) 本地清洗前后身份核验已实现；(b) Mock 重传 / 写回后的远端身份关联快照未实现，待后续受控接入；(c) 真实云端适配未接入。本轮全部内存 reader / Mock Adapter，隔离 Mock 通过不代表真实链路可用。
- 既有平台限制挂账沿用不销：C1/C2 PySide6（Windows 未装，真实启动装配例阻断）、C3 audit journal 目录句柄 Errno 13、C4 软链 WinError 1314；D5 历史挂账不销；全量并发下 `test_d5_three_paths_chain.py::test_meta_edit_object_set_drift_denied` 偶发 flaky，单独重跑通过，非本轮引入。
- 旧版 `core/crypto.py` 源码不在仓内，本轮不声称与旧版密文格式兼容；PBKDF2 解锁耗时在 Linux 实测环境由 `measure_unlock_seconds` 提供测量口径，目标生产环境耗时待部署前实测复核。
- 状态：待 ChatGPT 独立复核（2026-12-23）。本轮不宣布 E4 通过，不进入 F；E4-R1 完成不代表允许真实云端操作，真实云盘链路尚未验证，未开放任何真实云端写入口。

## 二十六、D7 批次 E4-R1.1：复核服务层持久化入口脱敏补齐（单点定向修复）

> 状态：待 ChatGPT 独立复核（2026-12-23）。修复基线 E4-R1 台账笔 `18a67612c2f5ec98404db911329a1222e3a6fc4a`；E1、E2、E3、D5、D6、E4 既有 80 例与 R1 29 例断言未删、未放宽、未改写。本批仅修 `library/review_service.py` 中未过 `redact_ext` 的持久化入口，不重做其他 E4 功能，不扩大到其他批次，不进入 F。
> 边界沿用：隔离库 / 隔离目录 / 临时数据；不连真实小蓝云盘 / 缤纷云 / 小蓝 S4，不用真实云端凭据，不碰正式资料；不开放真实上传 / 下载 / 删除 / 覆盖 / 移动 / 复制 / 迁移 / 批量清洗入口；不改写 D6 既有审计逻辑与人工复核业务规则；不为通过测试销 C1/C2/C3/C4 或 D5 历史挂账；不进入 F 集成发布。

### 26.1 缺口修复落地

R1 复核服务层部分字符串字段只在 `_view()` / `_item_view()` 视图返回时脱敏，数据库持久化入口漏脱敏。本轮在写库前接入扩展层：

1. **`create_review()` 前后快照**：`before_snapshot_json` / `after_snapshot_json` 先经 `redact_structure()` 递归脱敏（dict / list / tuple / JSON 串，敏感键命中置 `<redacted>`，非敏感标量与结构保留），再 `json.dumps` 序列化持久化；不再只在视图返回时处理。`note` 维持 R1 既有 `redact_extended`。
2. **`add_item()` 明细字段**：`target_ref` 与 `note` 在写入数据库前经 `redact_extended()` 脱敏；读取视图继续保留既有脱敏处理。
3. **`write_back()` 旧本清单与写回引用**：`old_copy_refs` 逐条 `redact_extended()` 后再写入 `old_copy_list_json`，`record_old_copy` 收到的也是脱敏后 ref；`written_ref` 脱敏后再追加进任务备注；非敏感对象标识与正常引用内容保留。
4. **其他直接写库字符串字段排查结论**：`actor`（操作者标识）必须保留原值——既有闭环 / 闸门断言按原值核对，脱敏会改坏；`book_id` / `file_id` / `source_sha256` 为非敏感业务标识与指纹，保留；`status` / `conclusion` / `decision` 为枚举；异常消息模板不含用户凭据且不写库，不在本轮扩大范围。D6 既有 `audit_service.redact` 函数本体、事件结构、授权判断与审计机制未改。

### 26.2 源码事实（修改 1 文件）

**修改文件（`src/ncm2/`）**

| 文件 | 本轮改动 |
|---|---|
| `library/review_service.py` | import 补 `redact_structure`；`create_review` 前后快照递归脱敏后序列化；`add_item` 的 `target_ref` / `note` 写库前 `redact_extended`；`write_back` 的 `old_refs_clean` / `written_ref_clean` 逐条脱敏后再持久化，`record_old_copy` 传脱敏后 ref |

**未改动**：`security/redact_ext.py`、`security/audit_service.py`、`library/clean_service.py`、`security/vault.py`、`core/crypto.py`、ORM 表结构与状态常量；未新增第二条绕开授权 / 确认 / 审计的执行通道；未改 E1/E2/E3/D5/D6 已验收机制。

### 26.3 测试清单（`tests/`，新 1 文件 7 例）

| 文件 | 例数 | 覆盖要点（直查 DB 原始字段，不只断言视图） |
|---|---:|---|
| `test_d7_e4r1_1_review_persist_redact.py`（新） | 7 | before_snapshot 嵌套 Authorization Bearer；after_snapshot URL query token（非敏感参数 page=2 保留）；add_item target_ref 含 api_key；add_item note 含 client_secret；write_back written_ref 含 signature（keep=yes 保留）；old_copy_refs 含 signature（普通旧本名保留）；正常标题 / 非敏感对象标识 / 普通备注 / 普通旧本名在 DB 与视图均保留 |

隔离假凭据样本（非真实凭据）：`BEARER_TOKEN=eyJ-R11-BEARER-SECRET-7788`、`URL_TOKEN=tok-1234567890`、`API_KEY=ak-9876543210`、`CLIENT_SECRET=cs-5555secret`、`WRITE_SIG=sig-9999xyz`、`OLD_SIG=sig-7777abc`。既有 R1 四项修复测试与 E4 既有 80 例断言全部保留，未删、未放宽、未改写。

### 26.4 双端实测结果

#### 26.4.1 Linux（vm，offscreen）

- 环境：Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；cryptography 51.0.1；`QT_QPA_PLATFORM=offscreen`；取证时间 2026-12-23 16:48:24 +0800。
- R1.1 定向新文件：**7 passed**（2.83s，0 failed）。
- E4 既有 80 例 + R1 29 例回归：**109 passed**（12.90s，0 failed）。
- D5/D6/E4 关键分组：**591 passed, 468 deselected**（105.64s，0 failed；R1 基线 584 + 本轮新增 7）。
- 全量：**1058 passed, 1 failed, 1 warning**（205.54s；R1 基线 1052 + 本轮新增 7）。唯一 failed 为既有全量并发负载下偶发 flaky `test_d5_three_paths_chain.py::test_meta_edit_object_set_drift_denied`，单独重跑通过（1 passed in 2.35s），非本轮引入，沿用既有挂账。
- 编译 / 导入：`py_compile` 改源码 OK；`review_service → redact_ext` 无模块循环导入。

#### 26.4.2 Windows（隔离副本；本轮客户端未接入，未运行，不冒充通过）

- 本轮取证时段仅 Linux 云主机在线，Windows 客户端环境未接入（无 Windows 解释器 / 隔离副本目录 / 桌面通道）；R1.1 新增 7 例未在 Windows 实跑，不计 Windows 通过数。
- 预判：新测试导入链为 `test → db.database → library.orm → library.review_service → security.redact_ext → security.audit_service`，顶层无 cryptography、无 PySide6（已逐文件核对 import 段），仅依赖 Python 标准库 + SQLAlchemy，理论可运行；待 Windows 在线后按既有隔离副本口径补跑。
- 既有 E4 / R1 Windows 记录属于历史提交记录，不沿用作本轮 R1.1 的 Windows 通过证据。
- 完整取证见 Windows 日志 `stage2d-impl_D7-批次E4R1_1_定向修复_windows_实测_result.txt`。

### 26.5 提交链与 Raw 核验

| 序 | 笔类型 | 完整 SHA | 父 SHA | numstat |
|---|---|---|---|---|
| 1 | 源码（1 修改文件） | `3edeac524bb59bb958cf3bc1e191a61b0d1ea01d` | `18a67612c2f5ec98404db911329a1222e3a6fc4a` | 1 文件，+22 / −11 |
| 2 | 隔离测试（1 新文件） | `f2361a5ed495d3cfee418e005f4ee7d3d9fc44b7` | `3edeac524bb59bb958cf3bc1e191a61b0d1ea01d` | 1 文件，+221 / −0 |
| 3 | Linux 日志 | `32604b342a5f804e0d7e4830641aae5d903a8a72` | `f2361a5ed495d3cfee418e005f4ee7d3d9fc44b7` | 1 文件，+75 / −0 |
| 4 | Windows 日志 | `fea9236cca082c4183f439b10d3e7e89e033a8ae` | `32604b342a5f804e0d7e4830641aae5d903a8a72` | 1 文件，+54 / −0 |
| 5 | 台账（二十六章，本笔） | 见提交后 `git show --numstat` | `fea9236cca082c4183f439b10d3e7e89e033a8ae` | 1 文件，见提交后 numstat |

提交链连续：`18a6761 → 3edeac5 → f2361a5 → 32604b3 → fea9236 → 台账笔`；祖先链未改写，远端 `main` 指针与本地 HEAD 一致后推送。

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；中文文件名路径段 `urllib.parse.quote(seg, safe="")` 分段编码；下列各笔固定 SHA 核验均为 HTTP 200（匿名无凭证），下载字节 = 本地字节，下载 SHA-256 = 本地 SHA-256。

#### 26.5.1 笔1 源码 Raw 核验（固定 `3edeac5`，相对 `ncm2/src/ncm2/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `library/review_service.py` | 12495 | `143bff2a96247b90ce65d7529c634eb7612317bb7fd5ffcd3b4edeed8a5ffd8c` |

#### 26.5.2 笔2 测试 Raw 核验（固定 `f2361a5`，相对 `ncm2/tests/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `test_d7_e4r1_1_review_persist_redact.py` | 7889 | `0d59d236bdb8ff8e4751153c0cebb86fbd29306554882836047320526c170f88` |

#### 26.5.3 笔3 Linux 日志 Raw 核验（固定 `32604b3`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次E4R1_1_定向修复_result.txt` | 7020 | `725f2e7fb5817ba089faf8989f1bf1253b686565f45ba6311abdb0bb781f830b` |

#### 26.5.4 笔4 Windows 日志 Raw 核验（固定 `fea9236`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次E4R1_1_定向修复_windows_实测_result.txt` | 4611 | `a4bca773b2a0ae9532ddcd4d6ce8ac5dfb269e903731c7bb9df332f5fe2ec1d0` |

> 台账文件自身随台账笔更新；其 Raw 以最后一笔固定 SHA 为准，不在本表列历史快照哈希，避免台账内容与其自身哈希互相漂移。

### 26.6 关键实现定位（供独立复核按图索骥）

| 项 | 源码文件 | 类 / 函数 | 关键调用入口 |
|---|---|---|---|
| A07 复核任务持久化入口脱敏 | `library/review_service.py` | `ReviewService.create_review` / `add_item` / `write_back` | `create_review`：`redact_structure` 处理前后快照后序列化；`add_item`：`redact_extended` 处理 `target_ref` / `note`；`write_back`：`redact_extended` 逐条处理 `old_copy_refs`、处理 `written_ref`，脱敏后清单 / 备注 / `record_old_copy` 落库 |
| 复核视图出口脱敏（R1 既有，本轮未改） | `library/review_service.py` | `_view` / `_item_view` | 视图返回时继续保留 note/target_ref 脱敏；与持久化入口双重处理 |
| Vault 加密 / 解锁 / 锁定 / 密钥生命周期 | `security/vault.py`；`core/crypto.py` | `VaultService.initialize` / `unlock` / `lock` / `is_initialized`；`make_password_verifier` / `verify_password` | R1 收口，本轮未改（见 25.6） |
| plain→encrypted 迁移 / 检查点 / 中断恢复 / 回滚 | `security/vault_migration.py` | `VaultMigrationService.start_run` / `migrate` / `recover` / `rollback` | E4 既有，本轮未改（见 25.6） |
| redact_ext 脱敏扩展层及接入出口 | `security/redact_ext.py`；`security/audit_service.py`；`library/review_service.py`；`library/clean_service.py`；`context.py` | `redact_extended` / `redact_structure` | R1 五出口 + 本轮复核持久化入口；D6 `audit_service.redact` 本体未改 |
| 五级身份关联快照及 A06 重传后重新核验 | `library/identity.py`；`library/orm.py`；`library/clean_service.py` | `CleanService.apply` | 本地清洗前后身份核验在 `apply` 原始 SHA/大小 + 清洗后指纹 + 回读核验链；**重传后远端身份重新核验本轮仍未实现**（见 25.1 第 5 条边界） |

### 26.7 边界与挂账沿用

- 仅使用隔离库、隔离目录与临时测试数据；隔离测试只用专门生成的假凭据；未触碰正式资料；未连接真实小蓝云盘 / 缤纷云 / 小蓝 S4；无真实上传 / 下载 / 删除 / 覆盖 / 移动 / 复制 / 迁移；未使用真实云端凭据。
- 未改 E1 只读适配层 / 对账采集层、E2 上传编排、E3 删除编排；未重写 D5 授权 / D6 确认 / 审计已验收机制；生产 fail-closed 未改为默认放行；未开放 UI / 任务中心真实云端写入口或批量清洗正式资料入口。
- 远端身份关联三态沿用 R1：(a) 本地清洗前后身份核验已实现；(b) Mock 重传 / 写回后的远端身份关联快照未实现，待后续受控接入；(c) 真实云端适配未接入。本轮全部内存 reader / Mock Adapter，隔离 Mock 通过不代表真实链路可用。
- 既有平台限制挂账沿用不销：C1/C2 PySide6（Windows 未装，真实启动装配例阻断）、C3 audit journal 目录句柄 Errno 13、C4 软链 WinError 1314；D5 历史挂账不销；全量并发下 `test_d5_three_paths_chain.py::test_meta_edit_object_set_drift_denied` 偶发 flaky，单独重跑通过，非本轮引入。
- 状态：待 ChatGPT 独立复核（2026-12-23）。本轮不宣布 E4 通过，不进入 F；E4-R1.1 完成不代表允许真实云端操作，真实云盘链路尚未验证，未开放任何真实云端写入口。

## 二十七、D7 批次 E4-R1.2：Mock 重传后远端身份关联快照重新核验（E4 原始裁决补齐）

> 状态：待 ChatGPT 独立复核（2026-12-23）。修复基线 E4-R1.1 台账笔 `a0ae9159334d9027bc9a1f54e40bfde93e9f6913`；E1、E2、E3、D5、D6、E4 既有 80 例、R1 29 例、R1.1 7 例断言未删、未放宽、未改写。本批为 E4 原始裁决剩余缺口的定向补齐，**不是新增开发阶段**；仅在隔离 Mock 环境实现，不扩大到真实云端生产接入。
> 边界沿用：隔离库 / 隔离目录 / 临时数据；不连真实小蓝云盘 / 缤纷云 / 小蓝 S4，不用真实云端凭据，不碰正式资料；不执行正式资料重传 / 覆盖 / 删除 / 迁移；不改写 D5/D6 已验收机制；不把 Mock 验证描述成真实云端验证；不进入 F 集成发布。

### 27.1 缺口修复落地

R1 台账标注的“Mock 重传 / 写回后的远端身份关联快照未实现”，本轮在隔离 Mock 内补齐：

1. **复用既有身份体系**：沿用 `RemoteLinkIdentity`、`IdentitySnapshot`、`RemoteIdentityLinkRow`，不另造一套身份表 / 字段。本地文件身份、本地版本身份、远端对象身份、本地版本 ↔ 远端对象关联快照四级在既有五级模型内区分。
2. **重传后从 Adapter 实际返回重读远端身份**：`CleanAdapter.read_remote_object(source_path)` 由 Mock 返回远端对象描述；新快照字段取自 Adapter 实际返回，不复制、不沿用旧快照。
3. **新快照字段齐全**：`backend` / `key`(object_key) / `fingerprint` / `fingerprint_algorithm` / `size` / `etag` / `identity_confidence` / `local_version_id` / `captured_at` / `snapshot_version`。
4. **远端不存在显式记录**：Adapter 返回 `None` 记 `present=False`，后端 / 键 / 指纹留空，不伪造远端身份。
5. **与本地当前版本一致性核验**：远端指纹须等于本地清洗后产物指纹；远端大小须等于本地清洗后大小；`local_version_id` 须指向本地当前版本；算法标记 sha256 时指纹须为合法 SHA-256。
6. **fail-closed**：远端读取异常、对象缺失、指纹不一致、大小不一致、版本标识不一致均不标记核验成功；失败结论不落“成功”快照，旧快照不被冒充为当前事实。
7. **版本号递增、历史保留**：新快照 `snapshot_version` 在同 book/file/version 历史上递增；旧快照保留可追溯，当前事实取最新版本行。
8. **异常 / 重复 / 并发**：未完成写回即核验被阻断；重复执行不产生虚假的 mismatch / missing / read_failed 当前身份；落库环节失败向上传播，库内不残留成功快照；会话由隔离库重入锁串行化。

### 27.2 源码事实（修改 3 文件；ORM 追加 1 列，SCHEMA_VERSION 12→13）

**修改文件（`src/ncm2/`）**

| 文件 | 本轮改动 |
|---|---|
| `db/database.py` | `SCHEMA_VERSION` `"12" → "13"`（版本测试按常量比较，未硬编码旧号） |
| `library/orm.py` | `remote_identity_links` 追加 `link_state` 列（`unverified/matched/mismatch/missing/read_failed/failed`）；追加对应状态常量 |
| `library/clean_service.py` | `CleanAdapter` 协议加 `read_remote_object`；`reverify_remote_link` 编排远端快照重读、一致性核验、fail-closed 落库；`list_remote_links` 读取历史快照；`_local_version` 解析本地当前版本；`_record_link` 递增版本号落库；`CleanTaskView` 透出 `remote_link_state` |

**未改动**：E1 Cloudreve/S3 适配层、E2 上传编排、E3 删除编排、D5 `GrantService`/`GrantObject`、D6 `ConfirmService`/`AuditService` 既有 redact；既有 ORM 其他表结构与状态常量未改写；未新增第二条绕开授权 / 确认 / 审计的执行通道。

### 27.3 测试清单（`tests/`，新 1 文件 12 例）

| 文件 | 例数 | 覆盖要点（断言 DB 实际持久化快照与状态） |
|---|---:|---|
| `test_d7_e4r1_2_remote_link_reverify.py`（新） | 12 | 首次重传生成 matched 快照字段齐全；再次重传递增版本号；重复执行无虚假身份；旧快照可追溯非当前事实；指纹变化拒绝；size 缺失拒绝；大小不符拒绝；远端不存在 present=False；读取异常 read_failed；陈旧 local_version_id 不沿用；落库失败不伪装成功；未完成写回阻断 |

隔离样本：远端指纹 / 大小取自闭环清洗后产物；`OTHER_SHA` = SHA-256("other-remote-body")；无真实凭据、无真实云盘地址。既有 E4 80 例、R1 29 例、R1.1 7 例断言全部保留，未删、未放宽、未改写。

### 27.4 双端实测结果

#### 27.4.1 Linux（vm，offscreen）

- 环境：Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；cryptography 51.0.1；`QT_QPA_PLATFORM=offscreen`；取证时间 2026-12-23 17:11:54 +0800。
- R1.2 定向新文件：**12 passed**（4.26s，0 failed）。
- E4 既有 80 + R1 29 + R1.1 7 回归：**116 passed**（19.57s，0 failed）。
- D5/D6/E4 关键分组：**592 passed, 479 deselected**（115.07s，0 failed）。
- 全量：**1071 passed, 1 warning**（227.74s，0 failed）。警告为既有 zipfile 重复名 UserWarning（`test_ingest_archive.py::test_duplicate_exact_name_rejected`），非本轮引入。
- 编译 / 导入：`py_compile` 改源码 OK；clean_service → orm / identity / redact_ext 无循环导入。

#### 27.4.2 Windows（隔离副本；本轮客户端未接入，未运行，不冒充通过）

- 本轮取证时段仅 Linux 云主机在线，Windows 客户端环境未接入（无 Windows 解释器 / 隔离副本目录 / 桌面通道）；R1.2 新增 12 例未在 Windows 实跑，不计 Windows 通过数。
- 预判：新测试导入链顶层无 cryptography / PySide6（已逐文件核对 import 段），仅依赖 Python 标准库 + hashlib + SQLAlchemy，理论可运行；待 Windows 在线后按既有隔离副本口径补跑。
- 既有 E4 / R1 / R1.1 Windows 记录属于历史提交记录，不沿用作本轮 R1.2 的 Windows 通过证据。
- 完整取证见 Windows 日志 `stage2d-impl_D7-批次E4R1_2_远端身份重核验_windows_实测_result.txt`。

### 27.5 提交链与 Raw 核验

| 序 | 笔类型 | 完整 SHA | 父 SHA | numstat |
|---|---|---|---|---|
| 1 | 源码（3 修改文件） | `60e7555b897e2a4e33b4e53bd9d6949a5fd9b6fc` | `a0ae9159334d9027bc9a1f54e40bfde93e9f6913` | 3 文件，+186 / −4 |
| 2 | 隔离测试（1 新文件） | `13538728fac128676b51c5760dd23bb1b3d0332c` | `60e7555b897e2a4e33b4e53bd9d6949a5fd9b6fc` | 1 文件，+325 / −0 |
| 3 | Linux 日志 | `f223ebafe7b4c7fd87a386a035e7d3ab99d450bf` | `13538728fac128676b51c5760dd23bb1b3d0332c` | 1 文件，+76 / −0 |
| 4 | Windows 日志 | `613e3008b82dfc2134701de68afd46aa2e24c003` | `f223ebafe7b4c7fd87a386a035e7d3ab99d450bf` | 1 文件，+53 / −0 |
| 5 | 台账（二十七章，本笔） | 见提交后 `git show --numstat` | `613e3008b82dfc2134701de68afd46aa2e24c003` | 1 文件，见提交后 numstat |

提交链连续：`a0ae915 → 60e7555 → 1353872 → f223eba → 613e300 → 台账笔`；祖先链未改写，远端 `main` 指针与本地 HEAD 一致后推送。

源码笔 numstat 明细：`db/database.py` +1/−1；`library/clean_service.py` +172/−3；`library/orm.py` +13/−0。

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；中文文件名路径段 `urllib.parse.quote(seg, safe="")` 分段编码；下列各笔固定 SHA 核验均为 HTTP 200（匿名无凭证），下载字节 = 本地字节，下载 SHA-256 = 本地 SHA-256。

#### 27.5.1 笔1 源码 Raw 核验（固定 `60e7555`，相对 `ncm2/src/ncm2/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `db/database.py` | 3987 | `7c22887c015ef42cc031032e8c0cc613b0e24782267e7a4de4bb5eafef7f913e` |
| `library/orm.py` | 46856 | `0ccd791dde698d0c682f89111652b853a0e415deef355e352ce071bf8c7aff07` |
| `library/clean_service.py` | 25086 | `bad4d74155f3148bf65534d2d5fb97952660a19a5aff192b05aa1a7b0fcbcca1` |

#### 27.5.2 笔2 测试 Raw 核验（固定 `1353872`，相对 `ncm2/tests/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `test_d7_e4r1_2_remote_link_reverify.py` | 12369 | `c4b9053053f4a7e8053352843a50de271ef71330a751ddc61ce08e85e19d7842` |

#### 27.5.3 笔3 Linux 日志 Raw 核验（固定 `f223eba`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次E4R1_2_远端身份重核验_result.txt` | 6761 | `f9c82dcf89e5cb55996450d43a8ca9f387eeea032cfe2cbddeb25e7708bec5eb` |

#### 27.5.4 笔4 Windows 日志 Raw 核验（固定 `613e300`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次E4R1_2_远端身份重核验_windows_实测_result.txt` | 4547 | `7d0f5094a69ab2f5a98a365a0799033fc27362da69783af1d00be8ea7bd8c785` |

> 台账文件自身随台账笔更新；其 Raw 以最后一笔固定 SHA 为准，不在本表列历史快照哈希，避免台账内容与其自身哈希互相漂移。

### 27.6 关键实现定位（供独立复核按图索骥）

| 项 | 源码文件 | 类 / 函数 | 关键调用入口 |
|---|---|---|---|
| Mock 重传后远端快照重核验 | `library/clean_service.py` | `CleanService.reverify_remote_link` / `list_remote_links` / `_local_version` / `_record_link`；`CleanAdapter.read_remote_object` | 已完成写回任务 → Adapter 实际返回重读远端身份 → 本地当前版本一致性核验 → 递增版本号落库；失败 fail-closed，旧快照不冒充当前事实 |
| 远端关联快照建模与状态 | `library/identity.py`；`library/orm.py` | `RemoteLinkIdentity` / `as_dict`；`RemoteIdentityLinkRow` / `link_state` 常量 | 复用既有五级身份模型；状态 `unverified/matched/mismatch/missing/read_failed/failed` |
| 本地清洗前后身份核验 | `library/clean_service.py` | `CleanService.apply` | 写回前原始 SHA/大小 + 清洗后指纹 + 回读核验链（R1 收口，本轮未改） |
| Vault 加密 / 解锁 / 锁定 / 密钥生命周期 | `security/vault.py`；`core/crypto.py` | `initialize`/`unlock`/`lock`/`is_initialized` | R1 收口，本轮未改 |
| plain→encrypted 迁移 / 检查点 / 中断恢复 / 回滚 | `security/vault_migration.py` | `start_run`/`migrate`/`recover`/`rollback` | E4 既有，本轮未改 |
| A07 人工逐项复核 / 隔离写回 / 旧本清单 | `library/review_service.py` | `create_review`/`add_item`/`check_item`/`submit_conclusion`/`write_back` | R1.1 持久化脱敏，本轮未改 |

### 27.7 边界与挂账沿用

- 仅使用隔离库、隔离目录与临时测试数据；隔离测试只用专门生成的假凭据；未触碰正式资料；未连接真实小蓝云盘 / 缤纷云 / 小蓝 S4；无真实上传 / 下载 / 删除 / 覆盖 / 移动 / 复制 / 迁移；未使用真实云端凭据。
- 未改 E1 只读适配层 / 对账采集层、E2 上传编排、E3 删除编排；未重写 D5 授权 / D6 确认 / 审计已验收机制；生产 fail-closed 未改为默认放行；未开放 UI / 任务中心真实云端写入口或批量清洗正式资料入口。
- 远端身份关联三态更新：(a) 本地清洗前后身份核验已实现；(b) **Mock 重传 / 写回后的远端身份关联快照本轮在隔离 Mock 内补齐**（重传后从 Mock Adapter 实际返回重读、一致性核验、版本递增、历史保留、失败 fail-closed）；此为隔离演练，不代表真实云端重传 / 对账链路已验证；(c) 真实云端适配仍未接入。
- 既有平台限制挂账沿用不销：C1/C2 PySide6（Windows 未装，真实启动装配例阻断）、C3 audit journal 目录句柄 Errno 13、C4 软链 WinError 1314；D5 历史挂账不销；全量并发下 `test_d5_three_paths_chain.py::test_meta_edit_object_set_drift_denied` 偶发 flaky，单独重跑通过，非本轮引入。
- 状态：待 ChatGPT 独立复核（2026-12-23）。本轮不宣布 E4 通过，不进入 F；E4-R1.2 为 E4 原始裁决补齐，不新增开发阶段；隔离 Mock 通过不代表真实云端操作被允许，真实云盘链路尚未验证，未开放任何真实云端写入口。

## 二十八、D7 批次 E4-R1.3：本地当前版本权威重读 + 远端指纹 / 版本 ID 强校验（R1.2 复核定点修复）

> 状态：待 ChatGPT 独立复核（2026-12-23）。修复基线 E4-R1.2 台账笔 `7255f9a5fa3715bbd3a01114b3c554ae69be87f3`；E1、E2、E3、D5、D6、E4 既有 80 例、R1 29 例、R1.1 7 例、R1.2 12 例断言未删、未放宽、未改写。本轮只补 R1.2 复核确认的三处源码缺口，不重做其他 E4 功能，不扩大到其他批次。
> 边界沿用：隔离库 / 隔离目录 / 临时数据；不连真实小蓝云盘 / 缤纷云 / 小蓝 S4，不用真实云端凭据，不碰正式资料；不执行正式资料重传 / 覆盖 / 删除 / 迁移；不改写 D5/D6 已验收机制；不把 Mock 验证描述成真实云端验证；不进入 F 集成发布。

### 28.1 三处缺口修复落地

R1.2 独立复核指出的三处缺口，本轮定点收口：

1. **本地当前版本权威重读**：核验时不再从 `before_snapshot_json` 入队快照解析版本身份，改为重读权威版本表 `book_versions` 的当前行（`status=current`，与入库侧 `versioning.get_current` 同口径）。无当前行 / 多条 current 无法唯一判定 / 版本标识·指纹·大小不可信，一律 fail-closed，不判 matched。权威当前版本内容必须与任务入队时原始身份（`source_sha256` / `source_size`）一致；入队后版本已被推进 / 替换则旧任务绑定的版本失效，拒绝沿用旧 `local_version_id`。
2. **远端指纹字段完整且可验证**：`fingerprint` 必须非空；`fingerprint_algorithm` 必须明确为 `sha256`（缺失 / 空值 / 不支持的算法一律拒绝）；指纹必须是合法 64 位十六进制 SHA-256；且与本地清洗产物 `cleaned_sha256` 完全一致。ETag / 大小 / `identity_confidence` 不得单独作为内容指纹替代品。
3. **远端 `local_version_id` 真实提供**：远端返回必须显式包含非空 `local_version_id`，且与重读的本地当前版本 ID 完全一致；缺键 / 空值 / 错误值 fail-closed。不通过默认值、回退值或复制本地版本 ID 伪造远端确认。

### 28.2 源码事实（修改 1 文件；未改表结构）

| 文件 | 本轮改动 |
|---|---|
| `library/clean_service.py` | 新增 `_current_version()` 重读权威版本表当前行；`reverify_remote_link()` 改用权威当前版本，落地指纹 / 算法 / 大小 / 远端版本 ID 强校验；远端版本 ID 缺键 / 空值不再回退本地值；导入 `BookVersionRow`、`VERSION_STATUS_CURRENT`；`_MISSING` 哨兵区分缺键与显式 None |

**未改动**：E1 适配层、E2 上传编排、E3 删除编排、D5 `GrantService`/`GrantObject`、D6 `ConfirmService`/`AuditService` 既有 redact；`book_versions` 表结构与既有状态常量未改写；未新增第二条绕开授权 / 确认 / 审计的执行通道。本轮未加列、未 bump `SCHEMA_VERSION`。

### 28.3 测试清单（`tests/`，新 1 文件 11 例；R1.2 夹具补播种权威当前版本行）

| 文件 | 例数 | 覆盖要点（断言 DB 实际持久化快照与状态） |
|---|---:|---|
| `test_d7_e4r1_3_remote_version_authority.py`（新） | 11 | 入队后当前版本变化拒绝旧版本；无 current 行 fail-closed；多条 current 多候选 fail-closed；远端 fingerprint 缺键 / 空值 / 格式非法拒绝；algorithm 缺键 / 不支持（md5）拒绝；远端 `local_version_id` 缺键 / 空值拒绝且不复制本地 ID；完整合法一致远端身份 matched，DB 字段齐全 |
| `test_d7_e4r1_2_remote_link_reverify.py`（既有） | 12 | 夹具补播种权威当前版本行（`BookRow` + `BookVersionRow`）以适配新权威来源；既有断言未删、未放宽、未改写 |

隔离样本：远端指纹 / 大小取自闭环清洗后产物；`OTHER_SHA` = SHA-256("other-remote-body")；无真实凭据、无真实云盘地址。

### 28.4 双端实测结果

#### 28.4.1 Linux（vm，offscreen）

- 环境：Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；cryptography 51.0.1；`QT_QPA_PLATFORM=offscreen`；取证时间 2026-12-23 17:33:38 +0800。
- R1.3 定向新文件：**11 passed**（3.18s，0 failed）。
- E4 既有 80 + R1 29 + R1.1 7 + R1.2 12 组回归：**139 passed**（24.82s，0 failed）。
- D5/D6/E4 关键分组（`-k "test_d5 or test_d6 or test_d7_e4"`）：**338 passed, 744 deselected**（82.03s，0 failed）。
- 全量：**1081 passed, 1 failed, 1 warning**（200.80s）；唯一失败为既有全量并发偶发 flaky `test_d5_three_paths_chain.py::test_meta_edit_object_set_drift_denied`，单独重跑 1 passed（2.48s），非本轮引入。警告为既有 zipfile 重复名 UserWarning，非本轮引入。
- 编译 / 导入：`py_compile` 改源码 OK；clean_service → orm / identity / redact_ext 无循环导入。

#### 28.4.2 Windows（隔离副本；本轮客户端未接入，未运行，不冒充通过）

- 本轮取证时段仅 Linux 云主机在线，Windows 客户端环境未接入（无 Windows 解释器 / 隔离副本目录 / 桌面通道）；R1.3 新增 11 例未在 Windows 实跑，不计 Windows 通过数。
- 预判：新测试导入链顶层无 cryptography / PySide6（已逐文件核对 import 段），仅依赖 Python 标准库 + hashlib + SQLAlchemy，理论可运行；待 Windows 在线后按既有隔离副本口径补跑。
- 既有 E4 / R1 / R1.1 / R1.2 Windows 记录属于历史提交记录，不沿用作本轮 R1.3 的 Windows 通过证据。
- 完整取证见 Windows 日志 `stage2d-impl_D7-批次E4R1_3_当前版本权威核验_windows_实测_result.txt`。

### 28.5 提交链与 Raw 核验

| 序 | 笔类型 | 完整 SHA | 父 SHA | numstat |
|---|---|---|---|---|
| 1 | 源码（1 修改文件） | `c02ad4f18da27158a5fce669920c2d028c97d00f` | `7255f9a5fa3715bbd3a01114b3c554ae69be87f3` | 1 文件，+71 / −23 |
| 2 | 测试（2 文件） | `a25c2ffad4e137eac85e48e8aa83cda05d3c5873` | `c02ad4f18da27158a5fce669920c2d028c97d00f` | 2 文件，+335 / −0（R1.2 测试 +17/−0；R1.3 测试 +318/−0） |
| 3 | Linux 日志 | `d46457919f0e4a829b9c097bc9f8b75938129f17` | `a25c2ffad4e137eac85e48e8aa83cda05d3c5873` | 1 文件，+74 / −0 |
| 4 | Windows 日志 | `d06810b58da944d82b8c685847446d871fc38dd9` | `d46457919f0e4a829b9c097bc9f8b75938129f17` | 1 文件，+53 / −0 |
| 5 | 台账（二十八章，本笔） | 见提交后 `git show --numstat` | `d06810b58da944d82b8c685847446d871fc38dd9` | 1 文件，见提交后 numstat |

提交链连续：`7255f9a → c02ad4f1 → a25c2ffa → d4645791 → d06810b5 → 台账笔`；祖先链未改写，远端 `main` 指针与本地 HEAD 一致后推送。

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；中文文件名路径段 `urllib.parse.quote(seg, safe="")` 分段编码；下列各笔固定 SHA 核验均为 HTTP 200（匿名无凭证），下载字节 = 本地字节，下载 SHA-256 = 本地 SHA-256。

#### 28.5.1 笔1 源码 Raw 核验（固定 `c02ad4f1`，相对 `ncm2/src/ncm2/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `library/clean_service.py` | 27750 | `cce2c6906cfdad6a94b56dd22901511914f90d8871a78e8b8886718f34e6c5eb` |

#### 28.5.2 笔2 测试 Raw 核验（固定 `a25c2ffa`，相对 `ncm2/tests/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `test_d7_e4r1_2_remote_link_reverify.py` | 13114 | `97f0799ce56bada93bb6dcb8e5534711d193c17d9dc68d18a81fe10c874f7a98` |
| `test_d7_e4r1_3_remote_version_authority.py` | 12758 | `04354183a1469f56b5cebe6133d88a124b8bc9ab6c1dada5f5d85748cf98eefd` |

#### 28.5.3 笔3 Linux 日志 Raw 核验（固定 `d4645791`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次E4R1_3_当前版本权威核验_result.txt` | 6765 | `eeface6a841f772c4eceaef98d2d24deec191c1cfac3b21062e4176d14760132` |

#### 28.5.4 笔4 Windows 日志 Raw 核验（固定 `d06810b5`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次E4R1_3_当前版本权威核验_windows_实测_result.txt` | 4549 | `4cd1f78ba391093b6fb6881dd4613180e9d41d85388c3234bf941b2cb5c178f7` |

> 台账文件自身随台账笔更新；其 Raw 以最后一笔固定 SHA 为准，不在本表列历史快照哈希，避免台账内容与其自身哈希互相漂移。

### 28.6 关键实现定位（供独立复核按图索骥）

| 项 | 源码文件 | 类 / 函数 | 关键调用入口 |
|---|---|---|---|
| 本地当前版本权威重读 | `library/clean_service.py` | `CleanService._current_version` | 会话内按 `book_id` + `status=current` 查 `BookVersionRow`；唯一行且标识 / 指纹 / 大小可信才返回；否则 `None` fail-closed |
| 远端指纹 / 算法 / 版本 ID 强校验 | `library/clean_service.py` | `CleanService.reverify_remote_link` | 算法必须 `sha256`；指纹非空 + 合法 SHA-256 + 等于清洗产物；远端 `local_version_id` 显式非空且等于当前版本 ID；缺键 / 空值 / 错误值记 mismatch，不回退本地值 |
| 远端关联快照建模与状态 | `library/identity.py`；`library/orm.py` | `RemoteLinkIdentity` / `as_dict`；`RemoteIdentityLinkRow` / `link_state` 常量 | 复用既有五级身份模型；状态 `unverified/matched/mismatch/missing/read_failed/failed` |
| 本地清洗前后身份核验 | `library/clean_service.py` | `CleanService.apply` | 写回前原始 SHA/大小 + 清洗后指纹 + 回读核验链（R1 收口，本轮未改） |
| Vault 加密 / 解锁 / 锁定 / 密钥生命周期 | `security/vault.py`；`core/crypto.py` | `initialize`/`unlock`/`lock`/`is_initialized` | R1 收口，本轮未改 |
| A07 人工逐项复核 / 隔离写回 / 旧本清单 | `library/review_service.py` | `create_review`/`add_item`/`check_item`/`submit_conclusion`/`write_back` | R1.1 持久化脱敏，本轮未改 |

### 28.7 边界与挂账沿用

- 仅使用隔离库、隔离目录与临时测试数据；隔离测试只用专门生成的假凭据；未触碰正式资料；未连接真实小蓝云盘 / 缤纷云 / 小蓝 S4；无真实上传 / 下载 / 删除 / 覆盖 / 移动 / 复制 / 迁移；未使用真实云端凭据。
- 未改 E1 只读适配层 / 对账采集层、E2 上传编排、E3 删除编排；未重写 D5 授权 / D6 确认 / 审计已验收机制；生产 fail-closed 未改为默认放行；未开放 UI / 任务中心真实云端写入口或批量清洗正式资料入口。
- 远端身份关联三态：(a) 本地清洗前后身份核验已实现；(b) Mock 重传 / 写回后的远端身份关联快照 R1.2 隔离演练补齐，R1.3 收口当前版本权威重读与远端指纹 / 版本 ID 强校验；此为隔离演练，不代表真实云端重传 / 对账链路已验证；(c) 真实云端适配仍未接入。
- 既有平台限制挂账沿用不销：C1/C2 PySide6（Windows 未装，真实启动装配例阻断）、C3 audit journal 目录句柄 Errno 13、C4 软链 WinError 1314；D5 历史挂账不销；全量并发下 `test_d5_three_paths_chain.py::test_meta_edit_object_set_drift_denied` 偶发 flaky，单独重跑通过，非本轮引入。
- 状态：待 ChatGPT 独立复核（2026-12-23）。本轮不宣布 E4 通过，不进入 F；E4-R1.3 为 R1.2 复核定点修复，不新增开发阶段；隔离 Mock 通过不代表真实云端操作被允许，真实云盘链路尚未验证，未开放任何真实云端写入口。

## 二十九、D7 批次 E4-R1.3.1：版本替换反例测试覆盖缺口修正（R1.3 复核定点）

> 状态：待 ChatGPT 独立复核（2026-12-23）。修复基线 E4-R1.3 台账笔 `ccdd5c0fb5adef940c618a364e6f72346a786874`；E1、E2、E3、D5、D6、E4 既有 80 例、R1 29 例、R1.1 7 例、R1.2 12 例、R1.3 11 例断言未删、未放宽、未改写。本轮只修测试覆盖缺口，不改动已通过复核的三处源码修复，不重做其他 E4 功能，不扩大到其他批次。
> 边界沿用：隔离库 / 隔离目录 / 临时数据；不连真实小蓝云盘 / 缤纷云 / 小蓝 S4，不用真实云端凭据，不碰正式资料；不执行正式资料重传 / 覆盖 / 删除 / 迁移；不改写 D5/D6 已验收机制；不把 Mock 验证描述成真实云端验证；不进入 F 集成发布。

### 29.1 测试缺口修正落地

`test_local_version_changed_after_enqueue_rejected` 原夹具只播种了替换后的 v2，未保留并转态原始 v1，未真正覆盖“`_current_version()` 成功读取唯一当前版本后，比较当前版本 SHA 与任务原始 SHA”的分支。本轮改为真正模拟唯一 current 版本被替换：

1. 按现有流程完成入队、预览、隔离 Mock 写回；
2. 先播种原始版本 v1（current），与任务入队原始身份一致；
3. v1 状态改为非 current（`historical`），新增 v2 成为唯一一条 current；
4. v2 的 SHA-256 与原任务 `source_sha256` 不同，大小设置为符合新版本身份的值；
5. Mock 远端身份明确返回 `local_version_id=v2`（避免仅因远端版本 ID 不匹配触发拒绝），远端指纹仍使用旧任务清洗产物指纹；
6. 调用 `reverify_remote_link()`，断言结果为 mismatch，数据库实际持久化的最新关联状态也是 mismatch，不产生 matched 快照；
7. 断言库内只有一条 `status=current` 版本记录（v2），v1 已转 historical。

`test_multiple_current_versions_fail_closed` 独立保留，继续单独验证多 current 拒绝；两个测试未合并。

### 29.2 源码事实（本轮未改源码）

| 文件 | 本轮改动 |
|---|---|
| `tests/test_d7_e4r1_3_remote_version_authority.py` | 版本替换夹具改为唯一 current 推进（v1→historical、v2→current）；补 `select`、`VERSION_STATUS_HISTORICAL`、`REL_CHANGED` 导入；新增库内 current 唯一性断言 |

**未改动**：R1.3 三处源码修复（`library/clean_service.py` 当前版本权威重读、远端指纹 / 算法 / 版本 ID 强校验、远端版本 ID 不回退本地值）；E1/E2/E3/D5/D6 已验收机制；表结构与既有状态常量。

### 29.3 测试清单（`tests/`，沿用 R1.3 11 例）

| 文件 | 例数 | 覆盖要点（断言 DB 实际持久化快照与状态） |
|---|---:|---|
| `test_d7_e4r1_3_remote_version_authority.py` | 11 | 唯一 current 被 v2 替换后拒绝旧版本；无 current / 多 current fail-closed；远端 fingerprint 缺键 / 空值 / 非法拒绝；algorithm 缺键 / 不支持拒绝；远端 `local_version_id` 缺键 / 空值拒绝；完整合法一致 matched |

隔离样本：远端指纹 / 大小取自闭环清洗后产物；`OTHER_SHA` = SHA-256("other-remote-body")；无真实凭据、无真实云盘地址。

### 29.4 双端实测结果

#### 29.4.1 Linux（vm，offscreen）

- 环境：Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；cryptography 51.0.1；`QT_QPA_PLATFORM=offscreen`；取证时间 2026-12-23 17:44:48 +0800。
- R1.3 定向文件：**11 passed**（4.50s，0 failed）；版本替换与多 current 两场景分别通过。
- E4 组回归（80 + R1 29 + R1.1 7 + R1.2 12 + R1.3 11）：**139 passed**（21.00s，0 failed）。
- D5/D6/E4 关键分组（`-k "test_d5 or test_d6 or test_d7_e4"`）：**338 passed, 744 deselected**（75.02s，0 failed）。
- 全量：**1082 passed, 1 warning**（183.78s，0 failed）。警告为既有 zipfile 重复名 UserWarning，非本轮引入。
- 编译 / 导入：`py_compile` 改动测试文件 OK；本轮未改源码。

#### 29.4.2 Windows（隔离副本；本轮客户端未接入，未运行，不冒充通过）

- 本轮取证时段仅 Linux 云主机在线，Windows 客户端环境未接入（无 Windows 解释器 / 隔离副本目录 / 桌面通道）；R1.3.1 11 例未在 Windows 实跑，不计 Windows 通过数。
- 预判：测试导入链顶层无 cryptography / PySide6（已逐文件核对 import 段），仅依赖 Python 标准库 + hashlib + SQLAlchemy，理论可运行；待 Windows 在线后按既有隔离副本口径补跑。
- 既有 E4 / R1 / R1.1 / R1.2 / R1.3 Windows 记录属于历史提交记录，不沿用作本轮 R1.3.1 的 Windows 通过证据。
- 完整取证见 Windows 日志 `stage2d-impl_D7-批次E4R1_3_1_版本替换测试修正_windows_实测_result.txt`。

### 29.5 提交链与 Raw 核验

| 序 | 笔类型 | 完整 SHA | 父 SHA | numstat |
|---|---|---|---|---|
| 1 | 测试修正（1 文件） | `423909d81f219fa096ec940f3ac2546aa2324a7d` | `ccdd5c0fb5adef940c618a364e6f72346a786874` | 1 文件，+28 / −3 |
| 2 | Linux 日志 | `ea110c6a6dc41cb96bca2f1ac52e8ac7bb3318fb` | `423909d81f219fa096ec940f3ac2546aa2324a7d` | 1 文件，+77 / −0 |
| 3 | Windows 日志 | `69ffc411cf43f54533959f6309454fdea305c6e8` | `ea110c6a6dc41cb96bca2f1ac52e8ac7bb3318fb` | 1 文件，+53 / −0 |
| 4 | 台账（二十九章，本笔） | 见提交后 `git show --numstat` | `69ffc411cf43f54533959f6309454fdea305c6e8` | 1 文件，见提交后 numstat |

提交链连续：`ccdd5c0 → 423909d8 → ea110c6a → 69ffc411 → 台账笔`；祖先链未改写，远端 `main` 指针与本地 HEAD 一致后推送。

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；中文文件名路径段 `urllib.parse.quote(seg, safe="")` 分段编码；下列各笔固定 SHA 核验均为 HTTP 200（匿名无凭证），下载字节 = 本地字节，下载 SHA-256 = 本地 SHA-256。

#### 29.5.1 笔1 测试修正 Raw 核验（固定 `423909d8`，相对 `ncm2/tests/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `test_d7_e4r1_3_remote_version_authority.py` | 13972 | `1923380d72339ad1f3ae52a1af51bb860ac8c3daa4227968e29d42c627541bfb` |

#### 29.5.2 笔2 Linux 日志 Raw 核验（固定 `ea110c6a`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次E4R1_3_1_版本替换测试修正_result.txt` | 7216 | `eb12c729b23051941d767917a54334812958359b1da52c42514f504a500c762b` |

#### 29.5.3 笔3 Windows 日志 Raw 核验（固定 `69ffc411`，相对 `ncm2/docs/`）

| 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次E4R1_3_1_版本替换测试修正_windows_实测_result.txt` | 4595 | `fe1b82822cec33df8d78eaf3e381594008ac2417c4ca7f0881d965e3dd0e7837` |

> 台账文件自身随台账笔更新；其 Raw 以最后一笔固定 SHA 为准，不在本表列历史快照哈希，避免台账内容与其自身哈希互相漂移。

### 29.6 关键实现定位（供独立复核按图索骥）

| 项 | 源码文件 | 类 / 函数 | 关键调用入口 |
|---|---|---|---|
| 唯一 current 版本替换夹具 | `tests/test_d7_e4r1_3_remote_version_authority.py` | `test_local_version_changed_after_enqueue_rejected` | v1 转 historical、v2 唯一 current；断言库内 current 唯一且最新关联 mismatch |
| 本地当前版本权威重读 | `library/clean_service.py` | `CleanService._current_version` | 会话内按 `book_id` + `status=current` 查 `BookVersionRow`；唯一行且标识 / 指纹 / 大小可信才返回；否则 `None` fail-closed（R1.3 收口，本轮未改） |
| 远端指纹 / 算法 / 版本 ID 强校验 | `library/clean_service.py` | `CleanService.reverify_remote_link` | 算法必须 `sha256`；指纹非空 + 合法 SHA-256 + 等于清洗产物；远端 `local_version_id` 显式非空且等于当前版本 ID（R1.3 收口，本轮未改） |

### 29.7 边界与挂账沿用

- 仅使用隔离库、隔离目录与临时测试数据；隔离测试只用专门生成的假凭据；未触碰正式资料；未连接真实小蓝云盘 / 缤纷云 / 小蓝 S4；无真实上传 / 下载 / 删除 / 覆盖 / 移动 / 复制 / 迁移；未使用真实云端凭据。
- 未改 E1 只读适配层 / 对账采集层、E2 上传编排、E3 删除编排；未重写 D5 授权 / D6 确认 / 审计已验收机制；生产 fail-closed 未改为默认放行；未开放 UI / 任务中心真实云端写入口或批量清洗正式资料入口。
- 远端身份关联三态：(a) 本地清洗前后身份核验已实现；(b) Mock 重传 / 写回后的远端身份关联快照 R1.2 隔离补齐，R1.3 收口当前版本权威重读与远端指纹 / 版本 ID 强校验，R1.3.1 修正版本替换场景夹具；此为隔离演练，不代表真实云端重传 / 对账链路已验证；(c) 真实云端适配仍未接入。
- 既有平台限制挂账沿用不销：C1/C2 PySide6（Windows 未装，真实启动装配例阻断）、C3 audit journal 目录句柄 Errno 13、C4 软链 WinError 1314；D5 历史挂账不销；全量并发下 `test_d5_three_paths_chain.py::test_meta_edit_object_set_drift_denied` 偶发 flaky，单独重跑通过，非本轮引入。
- 状态：E4-R1.3.1 已经 ChatGPT 独立复核给出通过结论，归档为已复核通过；不写成 E4 从未验收，也不据此推定 F 已验收，不重开 E4。E4 整体不宣布通过、不进入 F；E4-R1.3.1 为 R1.3 复核定点测试修正，不新增开发阶段；隔离 Mock 通过不代表真实云端操作被允许，真实云盘链路尚未验证，未开放任何真实云端写入口。

## 三十、D7 批次 F：集成测试与发布回滚验收（隔离环境补测；F5 定向修复，挂账不销）

> 状态：待 ChatGPT 独立复核（2026-12-23）。F1–F4 已由独立复核在隔离范围通过；F5 已有隔离实现和初步演练，经四轮独立复核后第五轮单点收口重开验证异常处理范围（关键表预检 / Database 构造 / 会话查询 / 摘要比对 / Library 核验纳入同一 try，普通异常统一转换 SnapshotError 并保留 cause，已建入口关闭），**F5 未通过，F 批次仍未通过**。第五轮修复基线 `f000299c470ba39e3addc10d3190e4d0ce88d011`；挂账①继续阻断生产可信路径，保持 fail-closed。
> 前置门禁事实（如实保留，不推定）：E4-R1.3.1 已经 ChatGPT 独立复核给出通过结论；本轮统一归档修正为已复核通过状态，不写成 E4 从未验收，也不据此推定 F 已验收。
> 边界沿用：隔离库 / 隔离目录 / 临时数据 / 内存 Mock Adapter；不连真实小蓝云盘 / 缤纷云 / 小蓝 S4，不用真实云端凭据，不碰正式资料，不做正式部署，不开放真实云端写入口；不改写 E1/E2/E3/E4/D5/D6 已验收机制；不借本轮销 C1–C4 / D5 / UV 历史挂账；单项补测通过不等于 F 批次通过。

### 30.1 范围与推进口径

| 批次项 | 本轮处置 | 状态口径 |
|---|---|---|
| F1 本地完整入库链 | 复用既有 IngestService / 编码 / 元数据 / 查重 / 版本留痕，补跨模块串联与 DB 最终态断言 | Linux 隔离补测通过（5 例）；Windows 未运行 |
| F2 跨模块权限与任务集成 | 复用既有 GrantService / GrantedTaskService / PolicyGate / AuditService / ConfirmService，补模式闸门、例外范围、授权链入队、失败不重放断言 | Linux 隔离补测通过（9 例）；Windows 未运行 |
| F3 云端隔离集成（仅 Mock） | 复用既有 E1 对账 / E2 上传 / E3 删除 / E4 身份快照编排，补同库闭环与拒绝路径断言 | Linux 隔离补测通过（3 例）；Windows 未运行；Mock 演练不代表真实云端验证 |
| F4 并发与幂等 | 复用既有任务调度 / 授权原子消费 / 恢复机制，补单行幂等、并发授权竞争、终态不重放断言 | Linux 隔离补测通过（3 例）；Windows 未运行；跨进程 / 跨机器线性化未验证 |
| F5 备份 / 恢复 / 发布回滚 | 见 §30.10：本地快照备份 / 受控恢复 / 发布单元回滚隔离实现；既有 `BackupStoragePlaceholder` 保留未删 | 已有隔离实现和初步演练，经五轮独立复核后第六轮补重开失败兜底审计闭环与审计持久化失败反例；27 例 Linux；Windows 未运行；程序文件版本回滚为架构边界阻断；F5 未通过，UV-5 销账留待独立复核 |

### 30.2 本轮新增文件

| 文件 | 类型 | 说明 |
|---|---|---|
| `docs/stage2d-impl_D7-F_集成验收_范围清单与能力映射.md` | 文档 | F1–F4 范围 / 既有实现入口 / 既有测试 / 补测点 / 四态初判；F5 占位事实表；挂账四态表 |
| `tests/test_d7_f1_local_ingest_chain.py` | 测试 | F1 入库链 5 例 |
| `tests/test_d7_f2_permission_task_chain.py` | 测试 | F2 权限任务链 9 例 |
| `tests/test_d7_f3_cloud_isolation_chain.py` | 测试 | F3 云端隔离链 3 例 |
| `tests/test_d7_f4_concurrency_idempotency.py` | 测试 | F4 并发幂等 3 例 |
| `docs/stage2d-impl_D7-批次F_集成验收_Linux_result.txt` | 日志 | Linux offscreen 定向 / D5D6 / E1–E4 / 全量实测记录 |
| `docs/stage2d-impl_D7-批次F_集成验收_windows_实测_result.txt` | 日志 | Windows 环境未接入状态记录（不冒充通过） |
| `docs/stage2d-impl_D7-批次F5_备份恢复回滚_占位登记.txt` | 登记 | F5 开工前占位事实、逐项阻断状态与未执行动作记录（历史快照，本轮实现以 §30.10 为准） |
| `src/ncm2/core/snapshot_backup.py` | 源码（§30.10） | 本地快照备份 / 受控恢复 / 发布单元回滚编排；独立新增类，未删既有 Placeholder |
| `tests/test_d7_f5_backup_restore_rollback.py` | 测试（§30.10） | F5 备份 / 恢复 / 回滚 27 例隔离集成测试 |
| `docs/stage2d-impl_D7-F5_备份恢复回滚_实现映射.md` | 文档（§30.10） | F5 只读盘点、已有 / 缺失 / 拟新增文件 / 数据范围 / 恢复边界 / 架构阻断结论 |
| `docs/stage2d-impl_D7-批次F5_备份恢复回滚_Linux_result.txt` | 日志（§30.10） | Linux offscreen F5 定向 + F1–F4 / D5D6 回归实测记录 |
| `docs/stage2d-impl_D7-批次F5_备份恢复回滚_windows_未运行记录.txt` | 日志（§30.10） | Windows 环境未接入状态记录（不冒充通过） |

**未改动**：既有 `src/ncm2/` 源码（F1–F4 阶段）；表结构；E1/E2/E3/E4/D5/D6 已验收机制；既有状态常量与既有测试断言。§30.10 的 F5 新增源码为独立编排类，未改动既有 D5/D6 机制与既有 Placeholder。

### 30.3 测试清单（`tests/`，新 4 文件 20 例）

| 文件 | 例数 | 覆盖要点（断言 DB 实际持久化任务状态 / 授权 / 身份 / 快照） |
|---|---:|---|
| `test_d7_f1_local_ingest_chain.py` | 5 | 入库落库身份一致且 current 唯一；重复提交去重；目录批量；未支持格式不落库；生产绑定缺失 fail-closed |
| `test_d7_f2_permission_task_chain.py` | 9 | OFFICE 云端写拒绝；HOME 上传准入；ro 拒写；上下文不可用拒绝；例外白名单 / 非白名单 / ALL 范围约束；授权链入队 DB 断言；失败任务重启不重放 |
| `test_d7_f3_cloud_isolation_chain.py` | 3 | 同库上传 MATCHED→删除 GONE；OFFICE 授权阶段拒绝且远端零调用；远端读取异常 fail-closed，不进 matched/completed |
| `test_d7_f4_concurrency_idempotency.py` | 3 | 重复入队单行幂等；同一授权并发原子消费；终态任务不自动重放 |

隔离样本：内存 Mock transport 共享对象字典；虚构书名 / 作者 / 路径；无真实凭据、无真实云盘地址。

### 30.4 双端实测结果

#### 30.4.1 Linux（vm，offscreen）

- 环境：Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；cryptography 51.0.1；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`；取证时间 2026-12-23 18:14:12 +0800。
- F1–F4 定向（4 文件）：**20 passed**（7.23s，0 failed）。
- D5/D6 分组（`tests/test_d5_*.py tests/test_d6_*.py`）：**199 passed**（61.48s，0 failed）。
- E1–E4 分组（`tests/test_d7_e1_*.py … test_d7_e4_*.py`）：**190 passed**（36.02s，0 failed）。
- 全量：**1102 passed, 1 warning**（196.29s，0 failed）；基线 1082 + 本轮新增 20，数量吻合。
- 警告：既有 zipfile 重复名 UserWarning，非本轮引入。
- 编译 / 导入：`py_compile` 4 个测试文件 OK；本轮未改源码。

#### 30.4.2 Windows（隔离副本；本轮客户端未接入，未运行，不冒充通过）

- 本轮取证时段仅 Linux 云主机在线，Windows 客户端环境未接入（无 Windows 解释器 / 隔离副本目录 / 桌面通道）；F1–F4 20 例未在 Windows 实跑，不计 Windows 通过数。
- 预判：四个测试文件顶层无 cryptography / PySide6 直接导入（已逐文件 grep 核对），调用链为服务层 + 隔离 SQLite + 临时目录 + 内存 Mock，理论可运行；待 Windows 在线后按既有隔离副本口径补跑。
- 既有 D5/D6/E1–E4 Windows 记录属于历史提交记录，不沿用作本轮 F 批次的 Windows 通过证据。
- 完整取证见 `docs/stage2d-impl_D7-批次F_集成验收_windows_实测_result.txt`。

### 30.5 历史挂账四态逐项登记（本轮不自动销账）

四态口径：已有证据支持 / 本轮补测通过 / 环境阻断未测 / 仍然阻断发布。

#### 30.5.1 C1 / C2 / C3 / C4

| 编号 | 事项 | 本轮状态 | 依据 |
|---|---|---|---|
| C1 | Windows 缺 PySide6，UI / 真实启动装配例 collection 即阻断 | 环境阻断未测 | 既有台账；本轮客户端未接入 |
| C2 | Windows 缺 cryptography / 依赖，真实装配例阻断 | 环境阻断未测 | 同上 |
| C3 | audit journal 目录句柄 Errno 13（PermissionError），落盘成功路径未在 Windows 验证 | 环境阻断未测；fail-closed 语义由既有隔离测试遵守 | `test_d6_audit_service.py` 既有证据 |
| C4 | 软链创建 WinError 1314（特权限制） | 环境阻断未测 | 既有基线 |

#### 30.5.2 D5 十项历史挂账（逐条沿用，不销）

| # | 挂账要点 | 本轮状态 |
|---|---|---|
| 1 | 生产统一上下文提供者未开放；组件齐备，生产链未接线（挂账①阻断） | 仍然阻断发布（UV-10） |
| 2 | 归档取源字节只读凭证业务层直签；只读性质可确认，直签路径待收口 | 仍然阻断发布（受限成立） |
| 3 | 多对象批量授权受 `max_uses=1` 限制；不得扩大授权次数绕过一次性语义 | 仍然阻断发布（设计边界沿用） |
| 4 | 跨进程 / 跨机器分布式调度并发；进程内定序不覆盖跨进程 / 跨机器线性化 | 仍然阻断发布（设计边界，UV-7） |
| 5 | 悬挂 `issued` 授权跨进程 / 重启后主动回收未实现 | 仍然阻断发布 |
| 6 | `preview_digest` 未按本次重建对象重新计算；对象漂移由集合比对兜底 | 仍然阻断发布（受限成立） |
| 7 | Qt/PySide6 与非 UI 同进程混跑 abort 根因未查明；现行分进程执行 | 技术债务保留 |
| 8 | 缺 D4→D5 逐行 diff；待基线补齐 | 文档缺口 |
| 9 | writer 空变更早退；空变更授权语义边界待专题收口 | 仍然阻断发布（生产缺绑定 fail-closed 已收口） |
| 10 | batch-metadata 等创建路径绕过入口待确认；隔离形态回退直提交可达 | 仍然阻断发布（受限成立） |
| 另 | 远端适配器未开放；云端真实远端副作用端到端用例待适配器开放后补 | 仍然阻断发布 |

#### 30.5.3 D3 遗留边界（OI-1～OI-11）

| 编号 | 事项 | 本轮状态 |
|---|---|---|
| OI-1 | 未知枚举独立负向用例 | 已有证据支持（D3.1d 补证关闭） |
| OI-2 | `confirm()` 路径篡改完整性负向用例 | 已有证据支持（关闭） |
| OI-3 | A 类载荷字段逐项篡改负向用例 | 已有证据支持（关闭） |
| OI-4 | 跨独立 Engine / 跨进程竞争未验证 | 仍然阻断发布（未验证） |
| OI-5 | 真实历史 Schema 5 结构一致性未验证 | 仍然阻断发布（未验证，UV-1） |
| OI-6a | 装配中途异常时 QApplication 单例 / engine 确定性回收 | 观察缺口 |
| OI-6b | 真实磁盘损坏 / 库锁定导致迁移或恢复中断端到端 | 仍然阻断发布（未验证） |
| OI-6c | 会话级事务异常回滚 | 已有证据支持（`test_database.py::test_session_rollback_on_error`） |
| OI-6d | closer 抛错后其余服务继续关闭的直接断言 | 观察缺口 |
| OI-7 | M5b/M6 执行层是否重新验证授权（挂账①阻断） | 仍然阻断发布（未接线） |
| OI-8 | 审计事件写入 / 脱敏 / 受控查看 | 已有证据支持（D6-A 已落地） |
| OI-9 | 进程内随机 secret 重启 / 跨进程边界 | 设计边界（沿用） |
| OI-10 | 对象摘要由明细行派生，未落独立 `object_digest` 列 | 设计边界（沿用） |
| OI-11 | 迁移工具链无版本化 ALTER / 回滚脚本 | 范围外（沿用） |

#### 30.5.4 UV-1～UV-10（证据未取得，保持未验证）

| 编号 | 未验证内容 | 本轮状态 |
|---|---|---|
| UV-1 | 真实历史 Schema 列 / 约束 / 索引与现行逐列一致；正式库只读读取与迁移 | 仍然阻断发布（未验证） |
| UV-2 | 云端连通、上传-回读-核验-补缺真实远端沙箱 | 仍然阻断发布；隔离 Mock 已有 E2 演练，真实远端未验证 |
| UV-3 | 删除工作流真实远端（移入→恢复→彻底删除、补偿、留痕） | 仍然阻断发布；隔离 Mock 已有 E3 演练 |
| UV-4 | 凭据 Vault 加密存取 / 锁定解锁 / 迁移真实演练 | 仍然阻断发布；隔离 Mock 已有 E4 演练 |
| UV-5 | 备份损坏可恢复性演练；备份 / 恢复 / 发布回滚 | 保留未销账；第六轮补重开失败兜底审计闭环（FAILED + EXEC_FAILURE 落库）与审计持久化本身失败 fail-closed 反例（§30.10.8，27 例）；销账留待 ChatGPT 独立复核，本轮不自行销账；Windows 未运行 |
| UV-6 | 后台九类入口行为（定时检查 / 失败重试 / 续跑 / 监控目录 / 拆分子任务 / 手动重跑等） | 仍然阻断发布（未验证） |
| UV-7 | 跨进程 / 跨机器分布式调度并发与线性化 | 仍然阻断发布（未验证） |
| UV-8 | FTS 搜索、百万级数据分页 / 排序 / 统计性能 | 仍然阻断发布（未验证） |
| UV-9 | 依赖边界静态检查与绕过路径自动化专项 | 仍然阻断发布（未验证） |
| UV-10 | 生产可信链端到端（真实 HOME/OFFICE 模式来源）验收 | 仍然阻断发布（挂账①未解决） |

#### 30.5.5 并发 flaky 与观察项

| 项 | 现状 | 本轮状态 |
|---|---|---|
| `test_d5_three_paths_chain.py::test_meta_edit_object_set_drift_denied` | 全量并发偶发 flaky；单独重跑通过，非本轮引入 | 观察项保留，不销账；本轮全量未触发 |
| `test_ingest_archive.py::test_duplicate_exact_name_rejected` zipfile 重复名 UserWarning | 既有观察警告，非本轮引入 | 观察项保留 |
| `UploadService.execute` / `recover_pending` 传输异常收敛（本轮补证最小改动） | 本轮对 `_put` / `head_object` 两段异常包 try/except，落 FAILED 可恢复态、授权草稿回收、审计失败闭环；异常仍向上抛出原异常，不吞异常、不伪造成功 | 本轮补测通过；异常时授权走 revoke（与既有 mismatch 路径一致），是否应保留 issued 待恢复属独立复核判定点 |

### 30.6 提交链与 Raw 核验

| 序 | 笔类型 | 完整 SHA | 父 SHA | numstat |
|---|---|---|---|---|
| 1 | 范围清单文档 | `fa9ed1ce60cde74bc12075716f7806efe89ff47b` | `e688c3ac2dc985e804fe0e8fd23455a99fe2f5b8` | 1 文件，+221 / −0 |
| 2 | 集成测试（4 文件） | `afda180c4ce0f4573aff7782d939be920fc19be6` | `fa9ed1ce60cde74bc12075716f7806efe89ff47b` | 4 文件，+917 / −0（f1 +185、f2 +213、f3 +295、f4 +224） |
| 3 | Linux 实测日志 | `3c31b942ca06ea1b620ffa5eec04aff52e6a0b84` | `afda180c4ce0f4573aff7782d939be920fc19be6` | 1 文件，+86 / −0 |
| 4 | Windows 实测记录 | `79ffe50e2994768ff8bbe2bfcf6d8427610e9e46` | `3c31b942ca06ea1b620ffa5eec04aff52e6a0b84` | 1 文件，+48 / −0 |
| 5 | F5 占位登记 | `01fe837ab1e0448c4cd113c844d3f6dce3a574e8` | `79ffe50e2994768ff8bbe2bfcf6d8427610e9e46` | 1 文件，+40 / −0 |
| 6 | 台账（三十章） | `da052802369492843878024f47c30f5b308ad76f` | `01fe837ab1e0448c4cd113c844d3f6dce3a574e8` | 1 文件，+162 / −0 |
| 7 | 台账回填笔 | `44308731810aabceee371b9ea804892f6a9cab06` | `da052802369492843878024f47c30f5b308ad76f` | 1 文件，+1 / −1 |

提交链连续、祖先不可改写；远端 `main` 指针与本地 HEAD 一致后推送。Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；中文文件名路径段 `urllib.parse.quote(seg, safe="")` 分段编码；固定 SHA 核验以 `curl -sL` 下载字节与 SHA-256 比对为准。

### 30.7 关键实现定位（供独立复核按图索骥）

| 项 | 源码 / 测试文件 | 入口 |
|---|---|---|
| 入库链编排 | `library/ingest/service.py`、`library/ingest/handler.py` | `IngestService.import_paths`；`build_import_handler` 生产绑定缺失 fail-closed 分支 |
| 权限闸门 / 授权链 | `security/policy_gate.py`、`security/grant_service.py`、`tasks/grant_task_service.py` | `PolicyGate`；`GrantService`；`register_request / confirm_and_enqueue` |
| 云端隔离编排 | `cloud/upload_service.py`、`cloud/delete_service.py` | E2 `build_plan→enqueue→prepare→request_authorization→confirm_task→execute`；E3 `enqueue→preview→request_authorization→confirm_task→execute` |
| 并发 / 幂等 | `tasks/task_repository.py`、`tasks/task_scheduler.py`、`tasks/recovery.py` | 幂等键查重；授权一次性消费；终态恢复不重放 |
| F5 占位（既有，保留未删） | `core/backup_storage.py` | `BackupStorage` Protocol；`BackupStoragePlaceholder.backup/restore` 抛 `NotImplementedError`；既有 `tests/test_archive.py` 占位边界断言保留 |
| F5 本地快照编排（§30.10 新增） | `core/snapshot_backup.py` | `LocalSnapshotBackup.backup / restore / list_backups / register_release / mark_release_failed / rollback_release`；一致性快照、清单校验、受控切换、保护副本回退、发布单元 fail-closed |

### 30.8 边界与停止条件

- 仅使用隔离库、隔离目录、临时测试数据与内存 Mock Adapter；未触碰正式资料；未连接真实小蓝云盘 / 缤纷云 / 小蓝 S4；无真实上传 / 下载 / 删除 / 覆盖 / 移动 / 复制 / 迁移；未使用真实云端凭据。
- 未改 E1 只读适配层 / 对账采集层、E2 上传编排、E3 删除编排、E4 Vault / 清洗 / 复核 / 身份快照；未重写 D5 授权 / D6 确认 / 审计已验收机制；生产 fail-closed 未改为默认放行；未开放 UI / 任务中心真实云端写入口或批量清洗正式资料入口。
- F5 本地快照备份 / 受控恢复 / 发布单元回滚已在隔离环境演练（§30.10）；程序文件版本回滚为架构边界阻断，挂账①及 UV 系列未解决前，不宣布 F 整体验收通过；本轮 F1–F5 单项隔离演练通过不等于 F 批次通过。
- 状态：待 ChatGPT 独立复核（2026-12-23）。本轮不宣布 E4 / F 通过，不进入 F 之外的新开发阶段，不新增 D8，不自行启动正式生产部署；隔离 Mock 通过不代表真实云端操作被允许。

### 30.9 本轮 F1–F4 定向补证（基线 `44308731810aabceee371b9ea804892f6a9cab06`）

> 状态：待 ChatGPT 独立复核。本轮只补独立复核指出的测试覆盖与异常状态缺口，不扩大业务范围、不新增 D8；F1–F4 单项补证通过不等于 F 批次通过。

#### 30.9.1 补测点与处置

| 批次项 | 复核指出缺口 | 本轮处置 | 状态口径 |
|---|---|---|---|
| F1 | ZIP 解压后完整进入正式入库链未证明；三层身份 / current 唯一未断言 | 新增虚构 ZIP 全链用例：受理→解压→路径安全→识别→查重→版本留痕→正式入库；断言 books/book_files/book_versions 身份一致、current 唯一、指纹对齐、重复提交不重复、穿越成员不逃逸 | Linux 隔离补测通过（F1 合计 8 例）；Windows 未运行 |
| F2 | 授权链只断言 ISSUED/QUEUED；无完整执行路径；审计事件未实际落库；缺审计持久化失败 fail-closed；复核指出失败用例直接调 writer 绕过 TaskScheduler | 成功路径：登记→确认入队→调度执行→授权 CONSUMED / 任务 SUCCEEDED / 目标写回 / EXEC_SUCCESS 落库 / 意图闭环（保留未删未放宽）。审计失败路径（本轮改造）：register_request→confirm_and_enqueue→注入 mark_started=False→启动真实 TaskScheduler 由注册 handler 实际执行→等待 FAILED 终态；DB 断言任务 failed 无 queued/running 残留、目标未改、授权 consumed/uses_remaining=0/consumed_at 已写/绑定 task_id、意图 failed、无 EXEC_SUCCESS、只落 EXEC_FAILURE/failed | Linux 隔离补测通过（F2 合计 11 例）；Windows 未运行 |
| F3 | head_object 异常直接上抛，任务可能遗留 UPLOADING 非终态 | 最小收敛 execute 与 recover_pending 传输异常：落 FAILED 可恢复态、verify_state unverified、授权草稿回收、审计失败闭环；异常仍上抛；新增 head/put 两异常用例，断言 DB 最终态、授权、审计、远端调用次数、恢复不重复上传 | Linux 隔离补测通过（F3 合计 4 例）；Windows 未运行 |
| F4 | 现有并发范围保留 | 保留既有 3 例；不实现跨进程 / 跨机器分布式锁，UV-7 继续未验证 | Linux 隔离补测通过（3 例）；Windows 未运行 |

#### 30.9.2 源码最小改动（仅 1 文件）

`src/ncm2/cloud/upload_service.py`：

- `execute` 中 `_put`（put_object）与 `head_object` 两段分别捕获 `errors.CloudError / OSError / TimeoutError`；捕获后经 `_transport_exception_failed` 收敛，然后 `raise` 原异常（不吞异常、不伪造成功、不降断言）。
- `_transport_exception_failed`：`verify_state=unverified`（不标 matched/mismatch）；有 `grant_id` 则 `revoke` 回收授权草稿；`_complete_audit(FAILED, reason=...)`；`_fail` 落 FAILED 可恢复态；不 consume 授权。
- `recover_pending`：head 读取异常单独捕获，落 `failed / retry_pending`，不中断整轮恢复、不盲目重放上传。
- 未改 E1/E2/E3/E4/D5/D6 已验收机制；未放宽既有断言。

#### 30.9.3 Linux 分组结果（本轮未重复全量 1102）

- 编译 / 导入：`py_compile` OK。
- F1–F4 定向回归组（4 文件）：**26 passed**（7.42s，0 failed）。
- D5/D6/E2 受影响分组：**43 passed**（12.12s，0 failed）。
- 既有压缩包受理回归：**41 passed, 1 warning**（5.46s，0 failed；zipfile 重复名 UserWarning 为既有观察警告）。
- E1/E2/E3 云端隔离分组：**99 passed**（21.45s，0 failed）。
- 本轮未跑：Linux 全量 1102（按任务书不要求重复）；E4 Vault / 迁移 / 脱敏 / 身份 / 清洗 / 复核分组未重跑（源码收敛仅涉及 upload_service.py）。
- 日志：`docs/stage2d-impl_D7-批次F_补证_Linux_result.txt`。

#### 30.9.4 Windows 口径

- 客户端环境未接入；本轮新增 / 改动用例未在 Windows 实跑，不计 Windows 通过数，不以 Linux 冒充。
- 预判：三个测试文件顶层无 cryptography / PySide6 直接导入，纯服务层 + 隔离 SQLite + 临时目录 + 内存 Mock，理论可运行；待 Windows 在线后补跑。
- 记录：`docs/stage2d-impl_D7-批次F_补证_windows_实测_result.txt`。

#### 30.9.5 保留阻断项（不销账）

- F5 备份 / 恢复 / 发布回滚：占位实现，未演练（历史时点快照；当前状态见 §30.10：已有隔离实现与初步演练，第五轮单点修复后 F5 未通过）；UV-5 保持未验证。
- 挂账①（生产统一上下文提供者未接线，UV-10）：生产可信路径继续 fail-closed，不绕过、不放开生产写入口。
- UV-7（跨进程 / 跨机器并发线性化）：未实现分布式锁，保持未验证。
- C1/C2/C3/C4、D5 十项、D3 OI、UV-1～10 沿用三十章 30.5 登记，本轮不自动销账。

#### 30.9.6 本轮补证提交链

| 序 | 笔类型 | 完整 SHA | 父 SHA | numstat |
|---|---|---|---|---|
| 1 | 源码最小收敛 | `168a6446daa54368270e677a0b3e9ba2e019ed7b` | `44308731810aabceee371b9ea804892f6a9cab06` | 1 文件，+44 / −4（`src/ncm2/cloud/upload_service.py`） |
| 2 | 测试（f1/f2/f3） | `d11046d0bf24c1123b7c8f44782a278716f7cc4e` | `168a6446daa54368270e677a0b3e9ba2e019ed7b` | 3 文件，+352 / −22（f1 +90/−1、f2 +170/−1、f3 +92/−20） |
| 3 | Linux 补证日志 | `60867f33e662613a766d5fd874987eb6a613456c` | `d11046d0bf24c1123b7c8f44782a278716f7cc4e` | 1 文件，+109 / −0 |
| 4 | Windows 补证记录 | `17b6746d84395308d1c70b71b0ed9d20a4ab7692` | `60867f33e662613a766d5fd874987eb6a613456c` | 1 文件，+45 / −0 |
| 5 | 台账补充（本章） | `a5b38df557704cf1d7e4e1f55f67caff2ae95ac3` | `17b6746d84395308d1c70b71b0ed9d20a4ab7692` | 1 文件，+58 / −2（台账主体；自身 SHA 经回填笔落定） |
| 6 | 台账回填笔 | `4fccd0936ef32aa328f7742809de36cc80b90160` | `a5b38df557704cf1d7e4e1f55f67caff2ae95ac3` | 1 文件，+1 / −1 |
| 7 | 台账链表补录 | `c03b8142b3136eb79c984a0ea192070d7389b4ed` | `4fccd0936ef32aa328f7742809de36cc80b90160` | 1 文件，+2 / −1 |

> 上表七笔父子链与 numstat 已逐笔按 `git show --numstat` 核实，与真实父子链一致；历史提交不改写。本轮（F2 调度器补证）新链见 §30.9.7。

#### 30.9.7 F2 审计失败路径定向补证（基线 `c03b8142b3136eb79c984a0ea192070d7389b4ed`）

> 状态：待 ChatGPT 独立复核。本轮只补 F2 审计失败路径缺口；F1 ZIP 入库、F3 put/head 异常收敛、F4 并发/幂等范围已由独立复核通过，不返工、不扩范围；不宣布 F2 或 F 批次通过，不进入 F5，不新增 D8。

**复核结论与本轮处置**

- 独立复核：F1 通过；F3 通过；F4 当前并发、幂等范围通过（UV-7 保留）；F2 成功执行路径通过；审计失败路径仍缺真实调度器执行与任务终态断言。
- 旧失败用例在 `audit.mark_started = lambda ...: False` 后直接执行 `writer.apply_edit()`，绕过 TaskScheduler。本轮改造为完整真实隔离执行链：`GrantedTaskService.register_request()` 登记 → `confirm_and_enqueue()` 确认入队 → 注入 `mark_started` 持久化失败 → 启动真实 `TaskScheduler`，由注册的 `meta-edit` handler 实际执行 → 等待明确终态。
- DB 持久化断言（非内存返回值）：任务 `failed` 终态、无 `queued`/`running` 残留；目标资料未被改写；授权按现有 ONCE 契约终态 `consumed`、`uses_remaining=0`、`consumed_at` 已写、绑定 `task_id`，不可复用；审计意图 `outcome=failed`；无 `EXEC_SUCCESS`；只落 `EXEC_FAILURE/failed`。
- 本轮无 `src/ncm2/` 源码改动：现有调度器 `_execute` 异常 → `_fail` 落 FAILED 的收敛机制、入口授权占用与审计 STARTED 顺序、授权 ONCE 占用不回滚语义即可满足上述断言；未重写 D5/D6，未删除或放宽成功路径断言。
- 生产可信上下文挂账①仍未接通，继续 fail-closed；本轮只在已有合法隔离测试形态下验证，未伪造生产上下文接通。

**Linux 定向 / 分组结果（本轮未重复全量 1102）**

- F2 定向：**11 passed**（3.14s，0 failed）。
- D5/D6/F1/F3/F4 受影响分组：**32 passed**（9.77s，0 failed）。
- 日志：`docs/stage2d-impl_D7-批次F_F2调度器补证_Linux_result.txt`。

**Windows 口径**

- 客户端环境未接入，F2 改造用例未在 Windows 实跑，不计 Windows 通过数，不以 Linux 冒充。
- 记录：`docs/stage2d-impl_D7-批次F_F2调度器补证_windows_实测_result.txt`。

**本轮提交链**

| 序 | 笔类型 | 完整 SHA | 父 SHA | numstat |
|---|---|---|---|---|
| 1 | 测试（F2 调度器版） | `41b1e4b7d804ee0d0b034960f80a214dc8f8c69d` | `c03b8142b3136eb79c984a0ea192070d7389b4ed` | 1 文件，+37 / −13（`tests/test_d7_f2_permission_task_chain.py`） |
| 2 | Linux 补证日志 | `420892ae4ceafc4f32851cb79d3112aee9bafb19` | `41b1e4b7d804ee0d0b034960f80a214dc8f8c69d` | 1 文件，+52 / −0 |
| 3 | Windows 补证记录 | `be5ee36c65b69a8fcd92df991393a40661d684bb` | `420892ae4ceafc4f32851cb79d3112aee9bafb19` | 1 文件，+39 / −0 |
| 4 | 台账主体（本章） | `1a3b417fd3576803260dd12999fe158da5ff3071` | `be5ee36c65b69a8fcd92df991393a40661d684bb` | 1 文件，+44 / −1（台账；自身 SHA 经回填笔落定） |
| 5 | 台账回填笔 | `6d2e0879415bd82e41113f0ee806ba03a8bdf4da` | `1a3b417fd3576803260dd12999fe158da5ff3071` | 1 文件，+2 / −2 |
| 6 | 台账链表补录 | `91a43fb8b5e91f0af6d214b555b9d42f98d265a1` | `6d2e0879415bd82e41113f0ee806ba03a8bdf4da` | 1 文件，+1 / −1 |

**保留阻断项（不销账）**

- F5 备份 / 恢复 / 发布回滚：占位实现，未演练（历史时点快照；当前状态见 §30.10：第五轮单点修复后 F5 未通过）；UV-5 保持未验证。
- 挂账①（生产统一上下文提供者未接线，UV-10）：生产可信路径继续 fail-closed，不绕过、不放开生产写入口。
- UV-7（跨进程 / 跨机器并发线性化）：未实现分布式锁，保持未验证。
- E4 归档口径：E4-R1.3.1 已经 ChatGPT 独立复核给出通过结论；归档状态已按 §30.10.8 统一修正为已复核通过，不写成 E4 从未验收，也不据此推定 F 已验收，不重开 E4。

### 30.10 D7 批次 F · F5 备份 / 恢复 / 发布回滚隔离实现与演练（首轮基线 `06e78ba65fa69a68ec19529adb8519b373055982`；第二轮定向修复基线 `a2a0f55c320ca410f1a69af1a6084c6871ceeae6`）

> 状态：待 ChatGPT 独立复核（2026-12-23）。前置：F1 本地入库完整链、F2 权限任务审计完整执行链、F3 云端 Mock 隔离与异常收敛、F4 当前并发 / 幂等范围已经独立复核在隔离范围通过；F5 首轮由占位落地为本地隔离实现并演练，经五轮复核后第六轮补 state==none 重开失败分支的兜底审计闭环（临时独立连接打开原库复用 D6 complete_intent 完成 FAILED + EXEC_FAILURE；临时库不可用则 fail-closed 不伪造成功，intent 留 STARTED / REPAIR_PENDING），并补审计持久化本身失败反例。**F5 未通过，F 批次仍未通过；不把 F1–F4 通过扩大解释为 F 批次整体通过；不宣布 F5 或 F 批次通过；不进入 F5 以外新功能，不新增 D8，不启动正式部署。**

#### 30.10.1 只读盘点与实现映射（先盘点后实施）

源码读取事实（非推测）：

- 既有 `core/backup_storage.py` 仅 `BackupStorage` Protocol + `BackupStoragePlaceholder`（两方法抛 `NotImplementedError`），全仓无其他调用方；既有 `tests/test_archive.py` 断言占位满足 Protocol 且抛错，**保留未删未改**；真实实现另立独立类 `LocalSnapshotBackup`。
- DB 为 SQLite WAL + `synchronous=FULL` + NullPool + 进程内 RLock；`SCHEMA_VERSION="13"`，`schema_meta` 表存结构版本；运行时不能直接复制主 `.db` 忽略 `-wal/-shm`，一致性快照经 `sqlite3.Connection.backup()` 合并 WAL，备份后 `wal_checkpoint(TRUNCATE)`。
- `config.Ncm2Paths` 含 root/Library/Archive/Temp/Database/logs；凭据 Vault 条目与业务数据同库，随 DB 快照一并保护；应用版本 `src/ncm2/__init__.py` `__version__="2.0.0a0"`。
- 盘点映射（已有能力 / 缺失能力 / 拟新增文件 / 数据范围 / 恢复边界）见 `docs/stage2d-impl_D7-F5_备份恢复回滚_实现映射.md`。

#### 30.10.2 实现要点（`core/snapshot_backup.py`，独立新增类）

- **备份**：SQLite backup API 一致性快照（合并 WAL）→ 收集 Library 资料文件（跳过符号链接，记相对路径 / 大小 / SHA-256）→ 采集关键表摘要（books 列表、book_files 计数）→ 签名清单（备份标识 / 创建时间 / 应用版本 / 结构版本 / 条目 / 摘要 / 清单自哈希）→ 暂存内完整校验 → `os.replace` 原子提交；已存在有效备份拒绝覆盖；跳过库内符号链接。
- **恢复**：解析清单（先做版本兼容判断）→ 清单自哈希 + 条目完整性复核 → 展开隔离暂存并逐项校验（大小 / 哈希 / 路径安全 / DB 可打开）→ 为当前数据建保护副本并记录切换前身份摘要 → 分阶段受控切换（关闭活动引擎 → 替换 DB → 替换 Library，阶段进度实时写回 state，不依赖方法是否返回）→ 重开核对关键表与身份摘要；损坏 / 缺文件 / 哈希不符 / 路径穿越 / 符号链接逃逸 / 结构版本不兼容 fail-closed。
- **阻断一（第二轮修复）**：一旦 DB 或 Library 任一部分发生变更，后续异常都尝试从已验证保护副本完整回退 DB + Library；回退成功后重开 DB，核对关键表与切换前身份摘要（books 按 book_id 排序同序比对），并重绑服务与审计服务；回退本身失败时保留保护副本供人工处理，不在 finally 中无条件删除唯一可用副本；恢复失败不包装成成功；隔离暂存目录无论成功 / 失败都清理，保护副本仅在成功或回退成功且校验通过后清理。
- **阻断一（第三轮修复）**：回退改为复制而非移动——DB 经 `copy2` 从保护副本复制回受控位置，保护目录内 DB 不被提前消耗；Library 回退逐文件核对相对路径集合 / 大小 / SHA-256（不只比对书籍数量）；保护副本创建中途失败整体清理，不留半成品；切换前失败（state=none）的临时保护副本安全清理；回退成功后服务与审计服务都绑定到重开的同一数据库入口。
- **阻断一（第四轮修复）**：补齐 DB 替换前失败窗口——`_switch_in_phase()` 关闭活动引擎后、DB 文件替换前（mkdir / `os.replace`）发生异常时，state 仍为 none，受控位置文件未变更，但活动连接可能已关闭。外层据此区分：state != none 走保护副本完整回退；state == none 用原 db_path 重开当前库，核对关键表、切换前书籍身份摘要（按 book_id 排序比对）与 Library 逐文件清单，核验成功才把服务与审计服务重绑到重开入口；核验失败关闭新建入口并抛 SnapshotError，保留保护副本 fail-closed，不伪装成功。重开构造纳入核对 try，构造失败不被当作恢复成功；保护副本仅在成功、回退成功或重开核验成功后清理。
- **阻断一（第五轮修复）**：收口 `_reopen_untouched_current()` 异常处理范围——`_open_key_tables` 关键表预检、`Database` 构造、SQLAlchemy 会话查询、书籍身份摘要比较、Library 逐文件核验全部纳入同一个 try。分两个 except 分支：`(RestoreVerificationError, SnapshotError)` 已是明确快照类错误，关闭已建入口后直接重抛、不重复包装；`except Exception` 将 `sqlite3.Error` / `SQLAlchemyError` / `OSError` / 其他普通运行异常一律包成 `SnapshotError`，以 `raise ... from exc` 保留原始异常作为 cause，已建入口必须关闭（`_close_entry` 静态辅助，close 自身异常吞掉、不掩盖原始失败原因）。核验口径：关键表可读、书籍身份摘要一致（book_id/title/author 逻辑摘要，非 DB 文件字节指纹）、Library 相对路径 / size / SHA-256 完全一致后才返回新入口并重绑 `self._db` 与 `AuditService._db`；任一环节失败即抛 SnapshotError，外层置 `protect_retained=True`，禁止 finally 清理唯一保护副本。
- **阻断一（第六轮修复）**：补齐 state==none 重开失败分支的审计闭环。既有 `except SnapshotError` 置 `protect_retained=True` 后直接 `raise`，跳过外层 `_complete_audit(success=False)`，失败意图不闭环、无 EXEC_FAILURE。新增 `_close_failed_audit_loop()`：保存进入前审计入口，新建临时独立入口打开原 `db_path` 并临时绑到 `AuditService._db`，复用 D6 既有 `complete_intent(FAILED)` 闭环（不绕过持久化判定，不把内存日志当作持久化成功）；事件落库成功则 intent 置 FAILED / RECORDED 并落 EXEC_FAILURE；临时库不可用或写入失败则不伪造成功，intent 保留 STARTED（或 D6 既有 REPAIR_PENDING）待人工核对。`finally` 关闭临时入口，恢复 `AuditService._db` 为进入前对象；服务入口 `self._db` 全程不重绑、不错绑到不可用连接。重开失败时保护副本继续保留，不在 finally 清理唯一副本。
- **发布单元（第二轮修复）**：`register_release(version_id, source_backup_id)` 从真实备份快照复制实体 DB + Library 到 `Releases/<version>`，清单版本标识改为 version_id 并重签自哈希，不再使用手写虚构 SHA / size；`rollback_release(previous_version_id)` 先 `require_files=True` 校验实体（DB + Library + 哈希）与结构版本兼容，再复用受控恢复链路真实恢复目标快照，重开 DB / Library 核对回到目标版本，记 `rolled_back_at`；缺失 / 损坏 / 哈希不符目标拒绝恢复，当前数据不被破坏。程序版本与数据版本分别记录。
- **审计（第三轮收口）**：复用既有 `AuditService`（begin_intent → mark_started → complete_intent / record_event），事件类型沿用既有 11 种，未新增事件类型；未改 D5/D6 既有机制。执行前审计未可靠持久化（`persisted=False`）fail-closed，拒绝进入破坏性操作；正式备份提交前、破坏性切换前推进 STARTED，STARTED 未持久化则拒绝提交 / 切换，不得先替换 DB 或 Library 再补审计；成功路径走完 stated → started → recorded 并落 EXEC_SUCCESS，失败路径闭环 FAILED 落 EXEC_FAILURE，不同时产生成功事件；intent 状态与事件直查数据库，不只断言返回值。发布失败事件留在失败时点的 v2 库，回滚后 v1 库只含回滚动作结果事件。

#### 30.10.3 四态结论（已实现 / 隔离演练通过 / 环境未测 / 仍阻断）

| 维度 | 结论 |
|---|---|
| 已实现（隔离形态） | 本地一致性快照备份；清单生成与自哈希校验；受控恢复与保护副本分阶段回退；发布单元从真实快照登记 / 失败留痕 / 真实回滚；失败与中断 fail-closed；STARTED 执行前审计阻断 |
| 隔离演练通过（Linux） | 27 例，覆盖任务书四 12 类 + 阻断一 / 二定向故障注入 + 第三轮保护副本完整性 / 真部分复制 / STARTED 生命周期 + 第四轮 DB 替换前失败窗口重开 / 双绑与重开失败副本保留 + 第五轮重开验证异常范围收口（预检连接失败 / SQLAlchemy 查询失败两例注入）+ 第六轮重开失败兜底审计闭环（FAILED + EXEC_FAILURE 落库）与审计持久化本身失败 fail-closed 反例；断言 DB 持久化结果与文件系统最终状态（详见 §30.10.4）；是否通过仍待独立复核 |
| 环境未测 | Windows 未接入，27 例未在 Windows 实跑，不计 Windows 通过；真实云端 / 正式库未接触 |
| 仍阻断发布 | 程序文件版本回滚（无分发包 / 可切换程序产物目录，架构边界阻断）；挂账① / UV-10；UV-7；UV-5 销账待独立复核；F5 第六轮单点修复后尚未通过复核 |

#### 30.10.4 Linux 定向 / 回归结果（本轮未重复全量 1102）

- 环境：Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；cryptography 51.0.1；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`；第六轮取证时间 2026-12-23 22:28:56 +0800。
- F5 定向（`tests/test_d7_f5_backup_restore_rollback.py`）：**27 passed**（13.01s，0 failed；前 24 例第三 / 四轮保留未删未放宽，第 25–26 例第五轮新增、本轮按审计闭环口径改造，第 27 例本轮新增审计持久化失败反例）。
- F1–F4 既有回归（4 文件）：**26 passed**（7.91s，0 failed）；F1/F3/F4 未返工，F2 成功路径断言保留未删未放宽。
- D5/D6 受影响回归（17 文件）：**199 passed**（59.07s，0 failed）。历史观察项：`test_d5_three_paths_chain.py::test_meta_edit_object_set_drift_denied` 为既有并发 flaky 单例（分组偶发失败、单跑通过），本轮分组未复现；历史口径继续保留，原始分组失败不以单例重跑成功覆盖。F5 源码为独立编排类，未改 D5 授权 / D6 审计既有机制。
- 口径说明：DB 替换前失败场景的身份比对为书籍身份摘要（book_id/title/author）与 Library 清单，不是 DB 文件字节级 / SHA 指纹核验。
- 本轮未跑：Linux 全量 1102（按任务书不要求重复）；E1–E4 分组未重跑（本轮未改其源码）。
- 日志：`docs/stage2d-impl_D7-批次F5_备份恢复回滚_Linux_result.txt`。

#### 30.10.5 Windows 口径

- 客户端环境未接入；F5 27 例未在 Windows 实跑，不计 Windows 通过数，不以 Linux 冒充；待 Windows 在线后按既有隔离副本口径补跑。
- 预判：修改源码 / 测试顶层无 cryptography / PySide6 直接导入，纯服务层 + SQLAlchemy + 标准库，理论可运行。
- 记录：`docs/stage2d-impl_D7-批次F5_备份恢复回滚_windows_未运行记录.txt`。

#### 30.10.6 架构边界与已知口径（如实记录，不伪成功）

- 本应用为纯桌面 Python 库管理工具，无安装包 / 分发包 / 程序产物目录；程序文件版本由 Git 管理，应用内不存在可切换程序文件的发布单元。可安全回滚的单元 = 数据快照（DB 一致性快照 + Library 资料文件 + 版本 / 结构标识）；程序文件版本回滚不在 F5 安全回滚范围，记为架构边界阻断，不用伪成功测试代替。
- 配置边界核对（第二轮，源码证据）：`config.py`（54 行）无 json / ini / yaml / yml / toml / env / cfg / conf 读写；隔离根目录仅由环境变量 `NCM2_DATA_DIR` 覆盖，否则取固定默认常量，路径全部由 frozen dataclass `Ncm2Paths` 派生；凭据 Vault 三张表均在 SQLite 库内，随 DB 快照保护；应用版本 / 结构版本为代码常量，清单记录其值作为版本标识，不等于“已备份全部配置”。当前不存在必须独立备份的外部配置对象，不凭空增加备份对象。观察项：`vault_migration.py` 落盘的 `vault-migration-<run_id>.json` 是 plain→encrypted 迁移流程的一次性明文备份中间产物，非常规运行配置，未纳入 F5 快照清单，留待后续裁定。
- 审计表与业务库同文件：恢复切换会把审计历史一并回退到备份时点；恢复动作结果事件在切换后重开的库上补记（action 显式透传，不依赖被回滚的意图行）。
- `vault_migration.rollback()` 仅限凭据条目回退，不计入 F5 发布回滚能力。
- SADeprecationWarning：SQLAlchemy 2.1 建议 `driver_connection` 替代 `_ConnectionFairy.connection`，非阻断，待后续统一清理。

#### 30.10.7 本轮提交链

| 序 | 笔类型 | 完整 SHA | 父 SHA | numstat |
|---|---|---|---|---|
| 1 | 只读盘点与实现映射文档 | `ea0a58a9bd998c25632a2d4809da44e935b18c82` | `06e78ba65fa69a68ec19529adb8519b373055982` | 1 文件，+82 / −0 |
| 2 | F5 源码（本地快照编排） | `d686912250fb5d7c98af8cbe12574784b4a61168` | `ea0a58a9bd998c25632a2d4809da44e935b18c82` | 1 文件，+778 / −0（`src/ncm2/core/snapshot_backup.py`） |
| 3 | F5 测试（14 例） | `5a375671c8f9da0ab5f3501e731ec4f09342225a` | `d686912250fb5d7c98af8cbe12574784b4a61168` | 1 文件，+447 / −0（`tests/test_d7_f5_backup_restore_rollback.py`） |
| 4 | Linux 实测日志 | `afe71f397dc7736054daf1b86370e70ed1583093` | `5a375671c8f9da0ab5f3501e731ec4f09342225a` | 1 文件，+68 / −0 |
| 5 | Windows 未运行记录 | `27962ea5ef619f2fe56fe67f2f9070475b326943` | `afe71f397dc7736054daf1b86370e70ed1583093` | 1 文件，+35 / −0 |
| 6 | 台账主体（本章） | `8889972268d4ee8a0ef7812d718d3a7be94b562e` | `27962ea5ef619f2fe56fe67f2f9070475b326943` | 1 文件，+87 / −7（台账；自身 SHA 经回填笔落定） |
| 7 | 台账回填笔 | `25fd54c1c84d1fa6cb9d5468cbcb94943c9544f1` | `8889972268d4ee8a0ef7812d718d3a7be94b562e` | 1 文件，+2 / −2 |
| 8 | 台账链表补录 | `1b1ee4b4bfdcd8dd1dba83620ebc464ab81d2edf` | `25fd54c1c84d1fa6cb9d5468cbcb94943c9544f1` | 1 文件，+1 / −1 |
| 9 | 第二轮 · F5 源码（阻断一/二定向修复） | `e852efa4209e9351e4a31b10350bd4049185bea4` | `a2a0f55c320ca410f1a69af1a6084c6871ceeae6` | 1 文件，+182 / −97（`src/ncm2/core/snapshot_backup.py`） |
| 10 | 第二轮 · F5 测试（16 例） | `832740f3c4030af5ae0d2a71df8dcfbcdc5d64ad` | `e852efa4209e9351e4a31b10350bd4049185bea4` | 1 文件，+161 / −26（`tests/test_d7_f5_backup_restore_rollback.py`） |
| 11 | 第二轮 · Linux 实测日志 | `c931026bf7d1dc032919e345ab669e216475f1e8` | `832740f3c4030af5ae0d2a71df8dcfbcdc5d64ad` | 1 文件，+63 / −31 |
| 12 | 第二轮 · Windows 未运行记录 | `73ffd04397c68470d2e3ab2760106035f6cc9a1a` | `c931026bf7d1dc032919e345ab669e216475f1e8` | 1 文件，+11 / −11 |
| 13 | 第二轮 · 台账主体（本章） | `f95597834aee6e7577a6749cee8d8f888f728b10` | `73ffd04397c68470d2e3ab2760106035f6cc9a1a` | 1 文件，+32 / −25（台账；自身 SHA 经回填笔落定） |
| 14 | 第二轮 · 台账回填笔 | `fdc472641b325493d30930a29ed5ff642d184153` | `f95597834aee6e7577a6749cee8d8f888f728b10` | 1 文件，+1 / −1 |
| 15 | 第二轮 · 台账链表补录 | `38228c4c87a3f3aaeb3dfa1e841c44a3b3c9fafa` | `fdc472641b325493d30930a29ed5ff642d184153` | 1 文件，+1 / −0 |
| 16 | 第二轮 · 台账链表补录 | `a4cf950ef8f5707581320403d7b0b7d48be524b6` | `38228c4c87a3f3aaeb3dfa1e841c44a3b3c9fafa` | 1 文件，+1 / −0（台账） |
| 17 | 第二轮 · 台账口径注记 | `1ff597a5d1776d7f5d8309c362fab81088f7df25` | `a4cf950ef8f5707581320403d7b0b7d48be524b6` | 1 文件，+3 / −3（台账） |
| 18 | 第三轮 · F5 源码（保护副本完整性 + STARTED 收口） | `eb6e7b270cdccefe6eb34b4a788add2416f20b35` | `1ff597a5d1776d7f5d8309c362fab81088f7df25` | 1 文件，+98 / −29（`src/ncm2/core/snapshot_backup.py`） |
| 19 | 第三轮 · F5 测试（22 例） | `3bb395ceb024c41dfc5346cb550f5783823d1694` | `eb6e7b270cdccefe6eb34b4a788add2416f20b35` | 1 文件，+254 / −21（`tests/test_d7_f5_backup_restore_rollback.py`） |
| 20 | 第三轮 · Linux 实测日志 | `4d2e3f9695efebefe2d3a50c19477e8c9fdf8a4d` | `3bb395ceb024c41dfc5346cb550f5783823d1694` | 1 文件，+65 / −55 |
| 21 | 第三轮 · Windows 未运行记录 | `67d4748af31562d1692b8d066dc0ae77dca8e40c` | `4d2e3f9695efebefe2d3a50c19477e8c9fdf8a4d` | 1 文件，+10 / −8 |
| 22 | 第三轮 · 台账主体（本章） | `64ea826d99cf4fdcb188ef0f52331b6a04a4afd6` | `67d4748af31562d1692b8d066dc0ae77dca8e40c` | 1 文件，+25 / −17（台账；自身 SHA 经回填笔落定） |
| 23 | 第三轮 · 台账回填笔 | `91e5496a014bed7dc8f66c77ec612a3a645bbd10` | `64ea826d99cf4fdcb188ef0f52331b6a04a4afd6` | 1 文件，+1 / −1（台账） |
| 24 | 第三轮 · 台账链表补录 | `522a5778f847d1b179880430673cd2a4d9c75b4c` | `91e5496a014bed7dc8f66c77ec612a3a645bbd10` | 1 文件，+2 / −1（台账） |
| 25 | 第三轮 · 台账链表补录 | `acf05b523378e1864e20d826a5c8c8261afa971d` | `522a5778f847d1b179880430673cd2a4d9c75b4c` | 1 文件，+2 / −1（台账） |
| 26 | 第三轮 · 台账链表补录 | `7c80d9db4287630f5b431a36b26df6980327f832` | `acf05b523378e1864e20d826a5c8c8261afa971d` | 1 文件，+2 / −1（台账） |
| 27 | 第三轮 · 台账口径收口 | `31b40d9c2e537e90c0ec97715bb928f9c95b5601` | `7c80d9db4287630f5b431a36b26df6980327f832` | 1 文件，+3 / −3（台账） |
| 28 | 第四轮 · F5 源码（DB 替换前失败窗口重开 / 双绑） | `263e46b80cb5e08cbbac0881721f538be73cb825` | `a631e7c75977832de175e86cbf9512b86a622e35` | 1 文件，+57 / −5（`src/ncm2/core/snapshot_backup.py`） |
| 29 | 第四轮 · F5 测试（24 例） | `6463d4357d5ad0590e377ad565a55ef0bfa39f0a` | `263e46b80cb5e08cbbac0881721f538be73cb825` | 1 文件，+101 / −0（`tests/test_d7_f5_backup_restore_rollback.py`） |
| 30 | 第四轮 · Linux 实测日志 | `f765fc7ed95c32bc4aea9c10955b55f4637ed520` | `6463d4357d5ad0590e377ad565a55ef0bfa39f0a` | 1 文件，+49 / −35 |
| 31 | 第四轮 · Windows 未运行记录 | `1f4f42d9a300b61256958e2afd5aeef76462bff9` | `f765fc7ed95c32bc4aea9c10955b55f4637ed520` | 1 文件，+9 / −8 |
| 32 | 第四轮 · 台账主体（本章） | `f2c65c433510924c604e6f373d088ad38cf637d5` | `1f4f42d9a300b61256958e2afd5aeef76462bff9` | 1 文件，+22 / −16（台账；自身 SHA 经回填笔落定） |
| 33 | 第四轮 · 台账回填笔 | `e802cd8f2a4f3338cd3ed13389dea0bb8c1a13b5` | `f2c65c433510924c604e6f373d088ad38cf637d5` | 1 文件，+1 / −1（台账） |
| 34 | 第五轮 · F5 源码（重开验证异常范围收口） | `83ddcabcf5a5c076d3932501b15c53db33180748` | `f000299c470ba39e3addc10d3190e4d0ce88d011` | 1 文件，+26 / −4（`src/ncm2/core/snapshot_backup.py`） |
| 35 | 第五轮 · F5 测试（26 例） | `7584fe4ec0a498c22d31143e5f46ddf0f89f376b` | `83ddcabcf5a5c076d3932501b15c53db33180748` | 1 文件，+119 / −1（`tests/test_d7_f5_backup_restore_rollback.py`） |
| 36 | 第五轮 · Linux 实测日志 | `30532270a873d6ed22f9eebac8bcd1f1d084ae8c` | `7584fe4ec0a498c22d31143e5f46ddf0f89f376b` | 1 文件，+45 / −26 |
| 37 | 第五轮 · Windows 未运行记录 | `529ccb1b7e06dbc9b74a49faf821479a2948d9e1` | `30532270a873d6ed22f9eebac8bcd1f1d084ae8c` | 1 文件，+10 / −8 |
| 38 | 第五轮 · 台账主体（本章） | `fc2aedbbe16374a0d67c4146e2bf635d371e8466` | `529ccb1b7e06dbc9b74a49faf821479a2948d9e1` | 1 文件，+22 / −15（台账；自身 SHA 经回填笔落定） |
| 39 | 第五轮 · 台账回填笔 | `a05918a0d68295daa80c13d7fda047216996c6d9` | `fc2aedbbe16374a0d67c4146e2bf635d371e8466` | 1 文件，+1 / −1（台账） |
| 40 | 第五轮 · 台账链表补录回填 | `8e88d328f4191f5fb7daa87c95e9af93b73cdd51` | `a05918a0d68295daa80c13d7fda047216996c6d9` | 1 文件，+2 / −1（台账；0d6872f 父提交，列在其前） |
| 41 | 第五轮 · 台账口径收口 | `0d6872f8b303fab82e2a067a2dc5d5f57b03cd6d` | `8e88d328f4191f5fb7daa87c95e9af93b73cdd51` | 1 文件，+2 / −2（台账） |
| 42 | 第五轮 · 台账链表补录收口 | `514f496e675e387d26f45f0d086df7cedfad89f4` | `0d6872f8b303fab82e2a067a2dc5d5f57b03cd6d` | 1 文件，+2 / −1（台账；链尾） |
| 43 | 第六轮 · F5 源码（重开失败兜底审计闭环） | `ff8a1d17717daa8dd74a3891b9a7c20ba293df0a` | `514f496e675e387d26f45f0d086df7cedfad89f4` | 1 文件，+40 / −0（`src/ncm2/core/snapshot_backup.py`） |
| 44 | 第六轮 · F5 测试（27 例） | `4764e3e220aa994979672c0e4b9513cb624475f8` | `ff8a1d17717daa8dd74a3891b9a7c20ba293df0a` | 1 文件，+131 / −9（`tests/test_d7_f5_backup_restore_rollback.py`） |
| 45 | 第六轮 · Linux 实测日志 | `827351594efe3163d49883575374018a90e82f74` | `4764e3e220aa994979672c0e4b9513cb624475f8` | 1 文件，+47 / −31 |
| 46 | 第六轮 · Windows 未运行记录 | `b69f4148991f70b602af74e3ea5f25016691327c` | `827351594efe3163d49883575374018a90e82f74` | 1 文件，+11 / −10 |
| 47 | 第六轮 · 台账主体（本章） | `21e1e05d7fdd68b2c0ed68079811fb04fe672d08` | `b69f4148991f70b602af74e3ea5f25016691327c` | 1 文件，+23 / −15（台账；自身 SHA 经回填笔落定） |
| 48 | 第六轮 · 台账回填笔 | `6d82d444d88391beb5f9805208bd7117b2d91289` | `21e1e05d7fdd68b2c0ed68079811fb04fe672d08` | 1 文件，+1 / −1（台账） |

> 上表笔 1–48 父子链与 numstat 已逐笔按 `git show --numstat` 核实，与真实父子链一致；笔 22、笔 32、笔 38、笔 47 自身 SHA 经回填笔落定；历史提交不改写。Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；中文文件名路径段 `urllib.parse.quote(seg, safe="")` 分段编码；固定 SHA 核验以 `curl -sL` 下载字节与 SHA-256 比对为准。

#### 30.10.8 保留阻断项（不销账）

- UV-5：备份损坏可恢复性演练；备份 / 恢复 / 发布回滚。本轮保留未销账，补充隔离证据：①备份文件损坏拒绝；②恢复前验证失败当前数据不变；③恢复切换中途失败保护副本完整回退；④保护副本回退失败时副本保留且目录内 DB + 全部 Library 文件完整；⑤正常恢复后 DB / Library / 身份关系一致，Library 逐文件 rel/size/SHA-256 核对；⑥真实 v1 数据快照回滚成功；⑦回滚目标损坏或缺失 fail-closed；⑧保护副本 DB 回退不被提前移动消耗；⑨Library 两个文件真部分复制后回退完整恢复；⑩STARTED 未持久化拒绝提交 / 切换；⑪保护副本创建失败不留半成品；⑫回退后服务与审计双绑；⑬恢复成功事件落在切换后重开库；⑭DB 替换前失败（os.replace 未真正替换）后服务经 svc._db 本身重开可用、审计服务重绑同一入口，原 DB / Library 身份与清单未变，核验成功后保护副本清理；⑮DB 替换前失败后重开数据库也失败：明确 fail-closed 不伪装成功，保护副本完整保留（DB 可独立打开、Library 逐文件齐全）；⑯关键表预检连接失败（sqlite3.connect 抛 sqlite3.Error）：异常统一转换为 SnapshotError，保护副本完整保留，服务 / 审计入口未错绑；⑰SQLAlchemy 会话查询阶段失败（抛 SQLAlchemyError）：异常统一转换为 SnapshotError，部分创建的新入口已关闭，保护副本完整保留；⑱重开失败兜底审计闭环：临时独立连接打开原库复用 D6 complete_intent，能可靠写入则 restore intent 闭环 FAILED / RECORDED 并落 EXEC_FAILURE，无 EXEC_SUCCESS，服务 / 审计入口未错绑；⑲审计持久化本身失败（complete_intent 抛异常）：fail-closed 不伪造 FAILED 已落库，intent 留 STARTED 未闭环，既无 EXEC_SUCCESS 也无伪造 EXEC_FAILURE，临时入口关闭，保护副本完整保留。是否销账由 ChatGPT 再独立决定，本轮不自行销账。
- 挂账①（生产统一上下文提供者未接线，UV-10）：生产可信路径继续 fail-closed，不绕过、不放开生产写入口；未伪造生产上下文接通。
- UV-7（跨进程 / 跨机器并发线性化）：未实现分布式锁，保持未验证。
- C1/C2/C3/C4、D5 十项、D3 OI、UV-1～4/6/8/9 沿用三十章 30.5 登记，本轮不自动销账。
- E4 归档口径：E4-R1.3.1 已经 ChatGPT 独立复核给出通过结论；本轮统一归档修正为已复核通过状态，不写成 E4 从未验收，也不据此推定 F 已验收；不重开 E4。


## 三十一、D7 批次 F · F 批次最终集成验收（跨模块隔离串联；基线 `baa9e2c104fb5d039fd23a4c768eab1ff1dc1cdf`）

### 31.1 只读集成盘点（先盘点后实施，不只引用台账摘要）

F1–F5 共用同一 `Database`（隔离 SQLite）与同一 ORM 表集合；服务按下列顺序装配，跨模块经同一库表与既有服务接口串联，本轮只读核对源码构造签名与既有测试夹具，未改装配顺序：

- **装配链**：`db` → `PathGuard / HashService / SecurityContext / PermitIssuer` → `AuditService / GrantService` → `ProtectedOperationEntry` → `TaskRepository / TaskScheduler / GrantedTaskService` → `IngestService / LibraryWriter / ArchiveService / UploadService / DeleteService / LocalSnapshotBackup` + 内存 Mock `transport / reader`。
- **数据对象**：`books / book_files / book_versions / book_archive_entries / auth_grants / auth_grant_objects / security_audit_events / audit_intents / upload_tasks / delete_tasks`（含候选、模式状态、确认凭证、远端身份关联等既有表）。
- **任务状态**：`QUEUED / RUNNING / SUCCEEDED / FAILED / INTERRUPTED / CANCELLED`；上传任务 `verify_state`：`matched / unverified / gone`，`error_kind`：`transport_error / retry_pending`。
- **审计事件**：`EXEC_SUCCESS / EXEC_FAILURE`；意图生命周期 `stated → started → recorded`（或 `repair_pending`）；业务 Outcome `SUCCESS / FAILED`。
- **真实入口**：F1 `IngestService.import_paths`；F2 `GrantedTaskService.register_request / confirm_and_enqueue` + `TaskScheduler` 执行；F3 `UploadService.build_plan / enqueue / prepare / request_authorization / confirm_task / execute / recover_pending`；F4 `TaskRepository / TaskScheduler` 幂等键与终态流转、`TaskRecovery.reconcile_on_start`；F5 `LocalSnapshotBackup.backup / restore`。

盘点结论：现有 F1–F5 既有测试均为单模块隔离演练，缺少跨模块串联用例；本轮在同一隔离夹具内补齐，无源码缺口，未为制造提交改动业务代码。

### 31.2 本轮跨模块测试清单（`tests/`，新增 1 文件 6 例）

| 文件 | 例数 | 跨模块串联路径与断言（DB 持久化 + 文件系统最终状态） |
|---|---:|---|
| `test_d7_f_batch_integration.py` | 6 | F1 入库 → F5 快照恢复身份一致；F2 授权/写回/审计成功 → F5 快照覆盖授权与审计；F3 上传 MATCHED → F4 幂等单行 → F5 快照覆盖 upload_tasks；F3 远端异常失败 → F4 不重放 → F5 保留失败态；F2 审计 STARTED 失败 → FAILED 零副作用 → F4 终态不重放；F1 重复入库幂等 + 失败任务不重放 |

隔离样本：内存 Mock transport 共享对象字典；虚构书名 / 作者 / 路径；隔离临时目录与临时 SQLite；无真实凭据、无真实云盘地址。

### 31.3 实测结果

#### 31.3.1 Linux（vm，offscreen）

- 环境：Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；cryptography 51.0.1；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`；取证时间 2026-12-23 23:26:42 +0800。
- 跨模块集成（1 文件）：**6 passed**（2.92s，0 failed）。
- F1–F5 既有定向（5 文件）：**53 passed**（13.70s，0 failed；断言未删、未放宽、未改写）。
- D5/D6 分组：**199 passed**（45.65s，0 failed）。
- 全量：**1141 passed**（183.55s，0 failed）；构成为本轮新增 6 例 + F1–F5 既有 53 例 + D5/D6 199 例 + E1–E4 及其余既有分组。
- 编译 / 导入：`py_compile` 新增测试文件 OK；本轮未改 `src/` 源码。
- 警告：`snapshot_backup.py` 两处 `raw.connection` SADeprecationWarning、zipfile 重复名 UserWarning，均为既有观察警告，非本轮引入。
- 完整取证见 `docs/stage2d-impl_D7-批次F_最终集成验收_Linux_result.txt`。

#### 31.3.2 Windows（环境未接入，未运行，不冒充通过）

- 本轮取证时段仅 Linux 云主机在线，Windows 客户端环境未接入（无 Windows 解释器 / 隔离副本目录 / 桌面通道）；集成 6 例未在 Windows 实跑，不计 Windows 通过数。
- 预判：新增测试文件顶层无 cryptography / PySide6 直接导入，调用链为服务层 + 隔离 SQLite + 临时目录 + 内存 Mock；待 Windows 在线后按既有隔离副本口径补跑。
- 完整取证见 `docs/stage2d-impl_D7-批次F_最终集成验收_windows_未运行记录.txt`。

### 31.4 生产阻断项（隔离测试不可销账，单独列账）

- **挂账① / UV-10**：生产统一可信上下文未接线，生产写路径继续 fail-closed，不绕过、不放开生产写入口，未伪造生产上下文接通。
- **UV-7**：跨进程 / 跨机器并发线性化未验证；未实现分布式锁，保持未验证。
- **C1–C4、D5 十项及其他历史挂账**：按原登记保留，本轮隔离测试不销账。
- **Windows**：未实跑，不计通过。
- **程序文件版本回滚**：架构边界阻断，本轮不解除。
- **真实云端 / 正式资料**：未授权操作；隔离 Mock 演练不代表真实云端链路已验证。

### 31.5 四态口径（逐项区分，不把单项通过扩大为 F 批次通过）

| 状态 | 项 |
|---|---|
| 已独立验收通过 | F1–F4 原有独立通过结论维持；F5 经 ChatGPT 独立复核通过（UV-5 Linux 隔离演练项通过） |
| 集成验证通过（隔离 Mock） | 本轮 6 例跨模块串联：F1→F5 快照接管；F2 授权/审计→F5 快照；F3 上传→F4 幂等→F5；F3 失败→F4 不重放→F5 失败态；F2 审计失败→F4 不重放；F1 重复入库幂等 + 失败任务不重放 |
| 环境未测 | Windows 全部分组未实跑；真实云端远端副作用端到端未测 |
| 生产阻断 | 挂账①/UV-10、UV-7、C1–C4、D5 十项、程序文件版本回滚、真实云端/正式资料操作未授权（见 §31.4） |

本轮不宣布 F5 或 F 批次整体通过；停在待 ChatGPT 独立复核状态；不新增 D8，不启动正式部署。

### 31.6 本轮提交链

| 序 | 笔类型 | 完整 SHA | 父 SHA | numstat |
|---|---|---|---|---|
| 1 | 跨模块集成测试（6 例） | `ec0e234d149dc2f8665686295974c90b20c17e01` | `baa9e2c104fb5d039fd23a4c768eab1ff1dc1cdf` | 1 文件，+657 / −0（`tests/test_d7_f_batch_integration.py`） |
| 2 | Linux 实测日志 | `525324764331c3a5aebdeca4e3c885f55afba352` | `ec0e234d149dc2f8665686295974c90b20c17e01` | 1 文件，+98 / −0 |
| 3 | Windows 未运行记录 | `9511e6ac67f86f9b1e2373b67b732f07d70f2afb` | `525324764331c3a5aebdeca4e3c885f55afba352` | 1 文件，+36 / −0 |
| 4 | 台账主体（本章） | `c3f0e6448184ac6efeb77b3da00081adb67c5873` | `9511e6ac67f86f9b1e2373b67b732f07d70f2afb` | 1 文件，+74 / −0（台账；自身 SHA 经回填笔落定） |
| 5 | 台账回填笔 | `4af9a146875d103a3193483a04a98179c5ba5ac7` | `c3f0e6448184ac6efeb77b3da00081adb67c5873` | 1 文件，+2 / −2（台账） |
| 6 | 台账补录笔 | `c479295e312e68a5fe8112640719755afaaa7e30` | `4af9a146875d103a3193483a04a98179c5ba5ac7` | 1 文件，+1 / −1（台账） |
| 7 | 台账链注记笔 | `7ca4d9cfed370201f8e9d123c5d3064d9084d06d` | `c479295e312e68a5fe8112640719755afaaa7e30` | 1 文件，+2 / −1（台账） |
| 8 | 台账链尾补录笔 | `11dc8d42b26d2d9e9df3466b15133243c937055b` | `7ca4d9cfed370201f8e9d123c5d3064d9084d06d` | 1 文件，+2 / −1（台账） |
| 9 | 台账链尾补录笔 | `582ceb185973d35e6b6df18726d6bd3149939f3b` | `11dc8d42b26d2d9e9df3466b15133243c937055b` | 1 文件，+2 / −1（台账） |
| 10 | 台账链尾落定笔 | `02dc800b6d52eacf8a7f338cd96f60b618e4c26a` | `582ceb185973d35e6b6df18726d6bd3149939f3b` | 1 文件，+2 / −1（台账） |
| 11 | 台账链对齐笔 | `9dd03bc44aa96645bc6eceb1d9b9e308a9b98e47` | `02dc800b6d52eacf8a7f338cd96f60b618e4c26a` | 1 文件，+2 / −1（台账） |
| 12 | 台账链尾落定笔 | `2e169e9d8820febfe7ef9c36dbfe09b46c0cd7d2` | `9dd03bc44aa96645bc6eceb1d9b9e308a9b98e47` | 1 文件，+2 / −1（台账） |
| 13 | 台账回填最终 HEAD 笔 | `b9e09c831962b604d9e436b1f438aa8d0e5ebd26` | `2e169e9d8820febfe7ef9c36dbfe09b46c0cd7d2` | 1 文件，+1 / −1（台账） |
| 14 | 台账链表对齐笔 | `a6f216b007636a906c1099487fb9824734a731b5` | `b9e09c831962b604d9e436b1f438aa8d0e5ebd26` | 1 文件，+6 / −4（台账） |
| 15 | 台账收尾补录笔 | `7349153f9bebf984fbf8969f072cbc2f15326e4a` | `a6f216b007636a906c1099487fb9824734a731b5` | 1 文件，+2 / −1（台账） |
| 16 | 台账收尾对齐笔 | `c407ba1c14ed997be8dcdebd6f63be2690180c4b` | `7349153f9bebf984fbf8969f072cbc2f15326e4a` | 1 文件，+2 / −1（台账） |
| 17 | 台账链表补齐笔 | `0046ff7e0cee47cb3d7060b12c34f5e32201dc0d` | `c407ba1c14ed997be8dcdebd6f63be2690180c4b` | 1 文件，+2 / −1（台账） |
| 18 | 台账链尾口径注记笔 | `7f72ca2ac43d8636078f9d2769528c95bc64957f` | `0046ff7e0cee47cb3d7060b12c34f5e32201dc0d` | 1 文件，+1 / −1（台账） |

> 基线提交链（`baa9e2c104fb5d039fd23a4c768eab1ff1dc1cdf..7f72ca2ac43d8636078f9d2769528c95bc64957f`）共 **18 笔**，上表笔 1–18 父子链与 numstat 已逐笔按 `git show --numstat` 核实，与真实父子链一致；笔 4 自身 SHA 经回填笔落定；历史提交不改写。基线链尾 HEAD 为笔 18 `7f72ca2ac43d8636078f9d2769528c95bc64957f`，父链依次衔接笔 17 `0046ff7e0cee47cb3d7060b12c34f5e32201dc0d` → 笔 16 `c407ba1c14ed997be8dcdebd6f63be2690180c4b`。本次归档补齐提交（表对齐笔）位于基线链之后，父 SHA 即笔 18 `7f72ca2ac43d8636078f9d2769528c95bc64957f`，其完整 SHA 与 numstat 以提交后 `git rev-parse HEAD` / `git show --numstat` 为准（与既有回填笔同口径）。Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；中文文件名路径段 `urllib.parse.quote(seg, safe="")` 分段编码；固定 SHA 核验以 `curl -sL` 下载字节与 SHA-256 比对为准。

