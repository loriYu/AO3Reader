# NCM2 C 阶段第一项定位与依赖 · 只读盘点（方案丙）

## 1. 基线与环境

| 项 | 值 |
|---|---|
| NCM2 HEAD（本批开工基线） | `446ea22187b61dddbb227096543255cd216769f4`（P3-B-3-R2 Raw 留证提交） |
| 远端 `origin/main` | `446ea22187b61dddbb227096543255cd216769f4`（`git fetch origin main` 后逐位一致） |
| 上一功能提交 | `be61e483c48b931603e98b78052ce1ca76ff5279`（R2：快照来源大小缺失/无效值核验，已在主线） |
| 远端仓库 | `https://github.com/loriYu/AO3Reader.git`，分支 `main` |
| N1 固定对照 | `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207）；快照 `_tmp-ncm1-source-audit/source/novelcloud/` |
| N2 源码根 | `_tmp-ncm2-stage2d/ncm2/src/ncm2/`；文档目录 `_tmp-ncm2-stage2d/ncm2/docs/` |
| 运行环境 | vm Linux；Python 3.12.11；pytest 9.2.0；PySide6 6.12.1；SQLAlchemy 2.1.9；`QT_QPA_PLATFORM=offscreen` |

> 本轮为**只读定位取证 + 文档留证**：未改业务源码、未改测试、未新增数据库字段、未执行 Schema 迁移、未提交功能代码。

## 2. 本轮决策记录（方案丙）

- 方向决策：**采用方案丙**。本轮暂停 C 阶段功能施工，只读取证并更新 C 阶段定位/依赖记录；不修改业务源码、不新增 DB 字段、不做 Schema 迁移、不提交功能代码。
- 已闭环项目保持关闭，不重开；未闭环任务不标记为完成。
- 回刷条目预览受上游模型前置约束，随后续打包编排专题按蓝图既定顺序启动；本地归档暂存清理只读清单保留蓝图原定位置，不提前跳序。
- 本轮结论为定位与依赖登记，**不代表**任一未闭环任务已迁移完成。

## 3. 蓝图原文对应项

《NCM2.0_第二阶段业务实施顺序.md》§2 **批次 C：本地归档浏览与版本留痕**（行 63–73）原文：

> - 07 最小版本身份：文件版本标识、原始版本留痕（哈希/大小/路径/时间）、当前版本状态字段。
> - 09·归档管理（P05）：归档包列表、条目明细、完整性校验展示、回刷条目预览。
> - 接入 M4 ArchiveStorage 的暂存/回读/校验/安全替换；归档条目索引镜像（book_archive_marks）只读。
> - 本地归档暂存清理（`.tmp.zip`/`_tmp`）的只读清单先行。
> - 前置依赖：批次 B 台账；M3 哈希、M4 归档；02 文件/副本模型。
> - 风险：重要；正式数据：否（隔离归档目录）。
> - 验收：隔离归档包可浏览、条目可校验、版本留痕可追溯；归档替换走暂存+回读+原子替换；归档页不触达网盘；校验失败保留原始正文。
> - 不做：归档后原始正文自动删除、备份盘跟随、云端归档。

## 4. 逐项状态对照

| 蓝图子项 | N1 实际功能 | N2 当前缺口 | 本批状态 |
|---|---|---|---|
| 07 最小版本身份 | 文件版本标识；原始版本留痕（哈希/大小/路径/时间）；当前版本状态字段 | 无缺口：`BookVersionRow`（version_id/sha256/size/source_path/created_at/status/relation/parent/original_name）就位；`ingest/versioning.py` 提供 record_initial/record_other_path/record_change/record_uncertain；`HistoryReader` 只读出口；版本套件 17 例。完整五级身份/并发锁定/条目级内容校验按蓝图归 E4 后置，不在本批 | **已闭环，保持关闭** |
| 09 归档包列表 / 条目明细 / 完整性校验展示 | 归档包分页列表、选中条目版本历史与归档明细、单条/单书按需异步只读核验、未核验不标 verified | 无缺口：跨书归档条目 DB 分页列表、条目版本历史/归档明细只读、`archive_probe` 按需只读核验、观察结果仅存会话不落库（D8-5 R1 复核通过） | **已闭环，保持关闭** |
| 09 回刷条目预览 | `archiver.py` `_entry_diff`（1483）+ `refresh_entries(dry_run=True)`（1495）：读取归档包内索引存的归档时点元数据，与当前库重新生成的行比对，先报差异（dry_run 预览），不写包 | **未闭环，且存在上游模型前置缺口**（见 §5）：N2 当前归档产物为单书纯 TXT 副本，无成包 ZIP、无包内/全局索引写入；归档条目行不存归档时点元数据快照，无可比对的归档侧旧值 | **未闭环；列为后续打包编排专题的前置依赖** |
| M4 ArchiveStorage 接入 | 暂存/回读/校验/安全替换；归档条目索引镜像只读 | 无缺口：`core/archive_storage.py` 提供 stage_bytes/read_back/verify/safe_replace；`book_archive_entries` 只读镜像；归档页不提供写/删/覆盖/回刷/云端触发入口 | **已闭环，保持关闭** |
| 本地归档暂存清理（`.tmp.zip`/`_tmp`）只读清单 | `archiver.py:cleanup_tmp`（510）按 6h 陈旧阈值清理残留；本轮对应蓝图要求“只读清单先行” | **未施工**：N2 暂无 `.tmp.zip`/`_tmp` 暂存残留的只读清单；蓝图原定位置在后，不提前跳序 | **未施工，保留蓝图原定位置** |

## 5. 回刷条目预览：缺口与模型前置依赖（核心取证）

### 5.1 N1 回刷预览实际比对对象

N1 回刷的可比对旧值来自**归档包内索引**，不是当前库记录：

- 索引条目行结构（`archiver.py` 行 607–618）：`book_id / title / author / completion / category / letter / group / archive / files / size`。
- `_entry_diff(old, row)`（行 1483–1493）逐字段比对 `title / author / completion / category / letter / archive`，并比对文件名 stem（`name`）；任一不一致返回差异字段名。
- `refresh_entries(dry_run=True)`（行 1495–1548）先 `read_index()` 取归档侧旧条目，再用当前库 `_book_archive_row(book)` 生成新行；dry_run 只汇总 `in_sync / changed / samples`，不写包；非 dry_run 才走 `replace_book_entries`。
- UI 入口：`ui/pages.py` 归档页刷新按钮与 `_refresh_entries`/`_render_refresh`，先 dry_run 预览差异。

### 5.2 N2 现状证据

- 归档产物：`archive_service.py:_target_path`（行 469–476）落单书纯 TXT 副本 `<Archive>/<book_id>/vN_sha8.txt`；生产源码无任何成包 ZIP 写出（`ZipFile(..., "w")` / `writestr` / 全局索引写出）。
  - 现存 `ZipFile` 仅为解包/只读入口：`ingest/archive/zip_extractor.py`（导入解包）、`library/legacy_sources.py`（流式只读外部备份包内索引，不落库）。
- 归档条目行 `orm.py:162–178` `ArchiveEntryRow` 字段：`entry_id / book_id / file_id / version_id / version_no / archive_path / source_sha256 / archive_sha256 / size / kind / status / parent_entry_id / task_id / note / created_at`；**不存**归档时点标题/作者/完结/分类/字母/包路径/文件名等元数据快照，也无包内索引模型。
- `core/archive_storage.py` 模块注释已载明：ZIP 分组、分片、全局索引等旧版归档业务归后续专题。

### 5.3 判定

忠实复刻 N1 回刷预览，必须先有**与 N1 归档包索引兼容的归档时点元数据快照模型**（包内/全局索引写出 + 条目元数据快照落库或可回读），否则归档侧旧值无从比对。当前缺这一上游模型，属**模型前置缺口**，非安全门禁阻断。

- 前置依赖解除顺序（按蓝图既定）：先建立归档包索引/元数据快照模型 → 再实现回刷条目只读漂移预览 → 之后才轮到暂存清理清单与任何写回/删除动作。
- 回刷写回、清理删除本身仍按既有边界后置，本轮不实现。

## 6. 本轮禁止事项（方案丙固定约束）

- 不得为完成回刷预览直接给 `ArchiveEntryRow` 增加一组未经论证的替代字段。
- 不得把普通单书归档记录冒充 N1 的归档包索引。
- 不得提前施工蓝图后续的暂存清理任务。
- 不得改变总体实施蓝图既定顺序；不得把未闭环任务标记为完成。
- 已闭环项（07 最小身份、09 列表明细校验、M4 ArchiveStorage）不重开。
- 本轮不连 N1 正式库/正式资料目录/真实云端；不做真实上传/下载/删除/覆盖/迁移/对账/修复；缤纷 S3 继续暂停，既有对象保持原样；RAR/7z/EPUB/MOBI/PDF/AZW 继续 unsupported；不解除生产授权、审计、PathGuard 等既有门禁。

## 7. 测试基线（只读回归，未改源码/测试）

| 套件 | 命令 | 结果 |
|---|---|---|
| 定向（归档/版本/历史/归档页 7 套件） | `PYTHONPATH=src QT_QPA_PLATFORM=offscreen python3 -m pytest -q tests/test_archive.py tests/test_archive_service.py tests/test_archive_task.py tests/test_archive_probe_c2r1.py tests/test_versions_c1.py tests/test_history_reader_c2.py tests/test_ui_archive_d85.py` | **93 passed in 23.26s**（0 failed） |
| 全量回归 | 清陈旧 `__pycache__` 后 `PYTHONPATH=src QT_QPA_PLATFORM=offscreen python3 -m pytest -q` | **2212 passed, 2 skipped, 0 failed in 430.04s**（107 warnings）；2 skipped 为既有 Windows 专用用例，Linux 按设计跳过 |

- 全量两次运行间曾出现既有 `test_scheduler.py::test_concurrent_limit_one` 调度并发时序 flaky（单次失败、单独复跑通过）；本轮全量收尾运行 0 failed，未把该 flaky 计为代码回归。
- **Windows 未实测**：offscreen 结果不冒充 Windows 验收。

## 8. 证据索引

- N2 归档服务：`src/ncm2/library/archive_service.py`（`_target_path` 469–476；`list_entries_page` 398–420；`verify_book` 424；`reconcile_pending` 446；`_probe_copy` 478–511）
- N2 归档条目表：`src/ncm2/library/orm.py:162–178` `ArchiveEntryRow`；版本留痕表 `orm.py:475–508` `BookVersionRow`
- N2 版本落痕：`src/ncm2/library/ingest/versioning.py`；五级身份建模 `src/ncm2/library/identity.py`（完整五级随 E4）
- N2 归档存储：`src/ncm2/core/archive_storage.py`；只读探针 `src/ncm2/library/archive_probe.py`；归档页 `src/ncm2/ui/pages/archive_page.py`
- N1 回刷：`modules/archiver.py` `_entry_diff` 1483、`refresh_entries` 1495、索引行 607–618、`cleanup_tmp` 510、常量 `STAGE_DIR_NAME="_tmp"` / `STALE_TMP_SECONDS=6*3600`（42–43）；N1 UI `ui/pages.py` 归档页刷新分支
- 既有台账：D8-4 §2/§3/§4、D8-5 范围拆分 §2.4、P3 收口 §4.6/§160 已一致把回刷/清理/打包/分包/自动删除归入打包编排后置簇

## 9. 未改动声明

- 本轮未改业务源码、未改测试、未改数据库/配置；无生产源码或测试文件纳入本批提交。
- 未接云端、未接触 N1 正式库、正式资料目录或真实备份；缤纷 S3 继续暂停；RAR/7z/EPUB/MOBI/PDF/AZW 继续 unsupported；生产授权挂账状态不变。
- 后续：暂停 C 阶段功能施工，等待总体蓝图中打包编排专题按既定顺序启动；届时先建与 N1 归档包索引兼容的模型，再实现回刷条目预览；依赖解除后继续完成暂存清单。本轮停在待 ChatGPT 独立复核，不自行宣布通过。
