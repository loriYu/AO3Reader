# NCM 2.0 · D7 批次 C-1 交付台账（本地最小版本留痕与同版识别·隔离库）

> 性质：本台账是 D7 原计划业务批次 C 的**本地最小版本留痕**记录；IN-next-A（含 R1fix / R1fix-R2）已通过独立复核，本批**不是新批次**，不新增 D8，不新增 E/F 阶段，不扩大 D7 总目标。
> 历史 R1/R2/R3/R4/R5/R6、首轮 IN-next-A、R1fix、R1fix-R2 台账与提交链保留，不覆盖、不改写。
> 本批**未自行宣布验收通过**，提交链与材料交 ChatGPT 独立复核。

## 一、本轮目标与边界

为同一本资料在不同时间、不同路径、不同内容版本建立可追溯的**本地**版本记录；在隔离库 / 隔离资料目录内实现保守同版跳过、历史版本保护、当前版本唯一与版本关系查询。

### 记录要素（`book_versions` 一行一次观测）

| 要素 | 字段 | 说明 |
|---|---|---|
| 内容指纹 | `sha256` | SHA-256 十六进制，复用既有 `HashService.hash_bytes` |
| 文件大小 | `size` | 辅助校验；与哈希共同作为同版判定依据 |
| 来源路径 | `source_path` | 本次观测到的来源路径 |
| 原始文件名 | `original_name` | 入档原始文件名，不改写 |
| 观测时间 | `created_at` | 入库 / 登记时间 |
| 当前 / 历史状态 | `status` | `current` / `historical`；同一本书至多一条 `current` |
| 与既有版本关系 | `relation` | `initial` / `same_content_other_path` / `same_path_changed` / `uncertain` |
| 判定依据 | `basis` | 文本说明同版 / 变化 / 待确认依据 |
| 父子链 | `parent_version_id` | 新版本指向上一当前版本；历史链可回溯 |
| 关联任务 | `task_id` | 可空；链路侧当前留空（见 R-C1-3） |

### 可区分的场景（任务书逐项对照）

| 场景 | 口径 |
|---|---|
| 同一内容、不同路径 | `record_other_path`：复用既有内容版本行，不重复造内容实体；多来源路径由 `book_files` 保留两条 |
| 同一路径、内容未变化 | 路径级幂等跳过；同内容（哈希+大小）不重复建行 |
| 同一路径、内容变化 | `record_change`：旧 `current` 转 `historical`，新内容置 `current`，父子链接旧版本 |
| 不同路径、内容变化 | 身份确认前不并入；按既有查重 / 候选链路处理，不凭路径或文件名合并 |
| 同一资料多个历史版本 | 旧版本只置 `historical`，不物理删除；指纹 / 路径 / 大小 / 时间保留 |
| 身份尚无法确认 | `record_uncertain`：记 `uncertain` 线索，**不切换当前版本**，交人工判断 |

### 明确不纳入本批（归后续专题，未提前塞入）

- 完整五级身份体系、清洗闭环、分布式版本锁定、云端版本管理；
- 版本比较 UI（本轮只提供列表 / 当前版本查询接口）；
- 入库链路对同路径哈希变化的**自动** changed 判定（首轮仅显式登记触发，缺口 R-C1-1；**R1 已接入真实入库链路，见第十节**）。

## 二、源码改动文件（源码 / 测试笔）

| 文件 | 增 / 删 | 说明 |
|---|---:|---|
| `src/ncm2/library/orm.py` | 49 / 0 | 新增 C-1 状态 / 关系常量与 `BookVersionRow`（`book_versions`）；唯一约束 `(book_id, sha256, size)`，外键 `books.book_id` |
| `src/ncm2/db/database.py` | 1 / 1 | `SCHEMA_VERSION` 9 → 10（C-1 新增 `book_versions`） |
| `src/ncm2/library/ingest/versioning.py` | 222 / 0 | 新建：同版判定纯函数 `is_same_content` 与会话内记录函数 `record_initial` / `record_other_path` / `record_change` / `record_uncertain` / `get_current` / `list_versions`；函数只在调用方会话内操作，不自行 commit |
| `src/ncm2/library/ingest/service.py` | 85 / 0 | `_persist` 同事务记首版 `initial/current`；`_register_source` 记其他路径同内容关联；新增 `list_versions` / `get_current_version` / `register_version_change` / `register_version_uncertain` 服务方法与 `_version_dict` 序列化 |
| `tests/test_schema_migration.py` | 24 / 1 | `C1_TABLES` 纳入建表 / 约束校验；新增 `test_upgrade_creates_c1_version_table_and_constraints`（表存在、唯一约束列、外键在位） |
| `tests/test_versions_c1.py` | 366 / 0 | 新建 13 组隔离服务层用例（见第四节） |

- 源码 / 测试笔完整 SHA：`2386705a003ed3604b92698f4772035969b85f68`
- 父 SHA：`ee8681488eacacd61f329d91a54ec190ca89e030`
- 合计 **6 文件，+747 / −2**（逐文件 numstat 见 `git show --numstat 2386705`）。

## 三、版本留痕调用路径（实际经过的代码路径）

- 入库编排：`IngestService.import_paths` → `_ingest_file` → `_process_one`（路径守卫 → 读字节 → 指纹 → 编码回收 → `extract_meta` → 完结 / 章节线索 → 查重 `dedupe.lookup` → `_persist` / `_register_source` / `_record_candidate`）。
- 首版留痕（新建资料）：`_persist` 在同一 `self._db.session()` 内写入 `BookRow` + `BookFileRow`，随后调 `versioning.record_initial(...)` → 新增 `current` / `initial` 版本行；与书、文件身份**同事务**落库，事务失败整体回滚。
- 其他路径同内容（既有书补来源）：`_register_source` 写入第二条 `BookFileRow` 后调 `versioning.record_other_path(...)`；同内容已有版本则复用既有版本行，不重复制造内容实体。
- 版本查询 / 显式登记（服务层）：
  - `list_versions(book_id)` → `versioning.list_versions`（按 `created_at, version_id` 升序，含历史）；
  - `get_current_version(book_id)` → `versioning.get_current`；
  - `register_version_change(...)` → 书不存在或指纹为空返回 `""`（保守不建版本）；否则 `versioning.record_change`；
  - `register_version_uncertain(...)` → `versioning.record_uncertain`（不切换当前版本）。
- 同版判定：`versioning.is_same_content(sha_a, size_a, sha_b, size_b)` —— 两侧哈希非空且相等、大小一致才判同内容；**不凭文件名、标题、扩展名或 mtime 认定同版**。
- 历史保护：`record_change` 先把既有 `current` 置 `historical`（不改其指纹 / 路径 / 时间），再插入新 `current`；旧版本行不物理删除、不被新版本覆盖内容。

## 四、新增测试清单（13 例服务层链路 + 1 例迁移约束）

### `tests/test_versions_c1.py`（经真实 `IngestService` 入库链路，非纯函数单测）

1. `test_first_ingest_creates_initial_version`：首次入库生成 `current` / `initial` 版本；指纹 / 大小 / 路径 / 时间在位；`get_current_version` 命中该行。
2. `test_same_content_same_path_skipped_no_new_version`：同路径同内容再入库按路径幂等跳过，不新增版本行。
3. `test_same_content_other_path_associated`：不同路径同内容关联既有书；版本表同内容只一条，`book_files` 保留两条路径，`BookRow` 仍一本。
4. `test_same_path_change_creates_new_version_old_historical`：同路径内容变化产生新版本；旧版 `historical`、新版 `current`；父子链指向旧版；旧版指纹 / 路径 / 时间未被覆盖。
5. `test_multiple_versions_keep_history_chain`：三版历史链 v3→v2→v1，父子链完整；仅最后一条 `current`。
6. `test_current_version_unique`：变更后该书 `current` 计数 = 1。
7. `test_two_sequential_changes_single_current`：连续两次版本登记（竞争序）后仍只有一条 `current`，当前版本为最后登记内容。
8. `test_failed_transaction_rolls_back_versions`：会话内模拟中途异常回滚，失败的新版本未落库，无半成品；既有版本仍 `current`。
9. `test_missing_and_zero_byte_conservative`：零字节文件判 `failed`、缺失路径判 `unsupported`、空哈希 / 空书号登记返回空串，均不建版本。
10. `test_same_filename_different_content_not_merged`：同名不同内容两本不合并；各自保留自己的 `current` 版本。
11. `test_uncertain_relation_recorded`：登记 `uncertain` 线索；既有 `current` 不被切换。
12. `test_old_version_preserved_after_change`：变更后旧版本 `version_id` / 哈希 / 大小 / 路径 / 时间原样保留。
13. `test_is_same_content_pure_function`：纯函数边界 —— 同哈希同大小判同；大小不符 / 哈希不符 / 空哈希均保守判不同。

### `tests/test_schema_migration.py`

14. `test_upgrade_creates_c1_version_table_and_constraints`：升级后 `book_versions` 建表；唯一约束列 `[book_id, sha256, size]` 在位；外键指向 `books`。

> 既有 IN-next-A 41 例、IN-1 / IN-2 相关、pipeline / archive、base / Qt / UI / D6-D 全部保留并复跑（见第五节）。

## 五、测试结果（实际运行）

### Linux（vm）Python 3.12.11，pytest 9.2.0，SQLAlchemy 2.1.9，PySide6 6.12.1

| 分组 | 结果 |
|---|---|
| ingest 定向（versions_c1 + innext_a + pipeline + archive + migration + database） | **138 passed**, 0 failed, 1 warning |
| base（排除 7 个独立进程文件） | **677 passed**, 0 failed, 1 warning |
| Qt / D5 三路径链（`test_d5_three_paths_chain.py`，独立进程） | **19 passed** |
| UI 三文件（`test_ui_app` 8 / `test_ui_b5` 5 / `test_ui_preview_consistency` 12） | **25 passed** |
| D6-D 三文件（`privacy_leak_closure` 15 / `platform_search` 7 / `ui_presentation` 13） | **35 passed** |
| 编译 / 导入（`pkgutil.walk_packages` 枚举全包子模块） | **IMPORT_OK 77 modules**，0 失败（基线 76 + 新增 `versioning` 1） |

- 计数对照：基线 ingest 124 + 本批 C-1 13 + 迁移约束 1 = 138；基线 base 663 + 13 + 1 = 677。
- 1 个 warning 为 `test_duplicate_exact_name_rejected` 的 zipfile 重名夹具告警，历史遗留，非回归。

### Windows（隔离副本 `%TEMP%\ncm2-win-check`，固定 `2386705`；Win NT 10.0.22000.0 AMD64 / Python 3.13.16 MSC v.1944 64bit / pytest 9.2.0 / SQLAlchemy 2.1.10 / PySide6 未安装）

| 分组 | 结果 |
|---|---|
| `test_versions_c1.py`（本批新增 13 例） | **13 passed** in 6.95s |
| `test_ingest_innext_a.py`（41 例回归） | **41 passed** in 11.55s |
| `test_schema_migration.py` + `test_database.py` | **15 passed** in 5.94s（基线 14 + 新增 1） |
| 归档定向（ingest_archive + archive + archive_service + archive_task） | **86 passed**, 1 warning in 18.06s |
| `test_ingest_pipeline.py` + `test_ingest_archive.py` | **67 passed, 2 failed**, 1 warning in 13.99s |

- 2 个 failed 为软链夹具用例（`test_symlink_file_to_outside_root_rejected` / `test_symlink_dir_to_outside_not_recursed`），setup 阶段建链失败：`OSError [WinError 1314] 客户端没有所需的特权`（HRESULT 80070005，无 `SeCreateSymbolicLinkPrivilege`，需管理员 / 开发者模式）。环境权限限制，非本批代码回归；拒绝逃逸 / 不递归逻辑在 Linux 验证，沿用 R6 / R1fix / R1fix-R2 同一口径。
- **Windows 未覆盖（不冒充跨平台通过）**：Qt / UI / D6-D 独立进程组、base 全量（副本未装 PySide6）。本轮不要求重装 PySide6，未覆盖项继续标注 R-WIN-1。

## 六、安全边界与未触碰项

- 全部在隔离库 / 隔离资料目录实施；未写正式库、未操作约三万本正式资料。
- 未连小蓝云盘、未恢复 S4、未碰缤纷云；无真实上传 / 下载 / 删除 / 覆盖 / 迁移。
- 未绕 `GrantedTaskService`，未新增生产直写回退；生产可信链继续 fail-closed。
- 版本记录只增不删：旧版本转历史、不物理删除；未自动合并、删除或覆盖原始资料 / 原始元数据；章节 / 完结线索只读，不回写正式完结状态。
- 未修改已验收的 D5 / D6 安全机制；未新增 RAR / 7z / tar / gz 解压后端。
- D5 十项挂账、D3 未验证项、D7 UV-1～10 继续保留，本轮不销账。

## 七、风险台账与未决项（沿用历史挂账 + 本批新增边界，未销账）

| 编号 | 风险 / 边界 | 现状与处置 |
|---|---|---|
| R-A3-1 | 旧版完整标题 / 作者 / 平台词库未对齐（仓库无旧版规则词库源码） | 归一仅落地现有规则可复核的最小口径；完整词库对齐待后续专题，未臆造规则 |
| R-A3-2 | 别名冲突（一个别名命中多标准名）裁决规则未实现 | 待后续专题 |
| R-MIG-1 | 无真实降级脚本；伪旧库范式 | 真实历史 Schema 逐列一致与降级回滚属未验证 / 设计边界 |
| R-WIN-1 | Windows 覆盖不全：Qt / UI / D6-D / base 全量未跑；软链夹具受特权限制 | Windows 日志已明确标注，不冒充跨平台通过；PySide6 未装，未覆盖 |
| R-G2-1 | 题名 FTS / 百万级索引未做；候选对照 UI 未做 | 本批隔离库内遍历 + 指纹比对；百万级索引 / UI 归后续专题 |
| R1fix-R2-NOTE | 展示归一（压单空格、不 lower）与匹配归一（去全部空白、lower）为两套出口 | 括号集合同源；差异仅在展示可读性与匹配严格度，沿用 R1fix-R2 台账说明 |
| R-C1-1 | ~~入库链路对同路径哈希变化的自动 changed 判定未接线~~ **R1 已修复（见第十节）** | **修复前缺口**：首轮 C-1 的 changed 切换仅经显式 `register_version_change` 触发，同一路径内容改写后再经正常 `import_paths` 入库不会自动留版本链。**R1 修复后**：`_process_one` 路径既有身份优先判定——身份可靠时同事务更新文件指纹并调 `record_change` 自动登记版本变更；查重归属冲突时保守记 `uncertain`，不切当前版本、不误合并。证据见第十节调用路径与 5 例真实链路测试。 |
| R-C1-2 | 多线程 / 分布式版本锁定未纳入 | 本批 `current` 唯一性由入库服务会话串行 + 数据库唯一约束 / 会话内顺序保证；分布式并发版本锁归后续专题 |
| R-C1-3 | 版本行 `task_id` 在 `_persist` / `_register_source` 链路留空 | 现有 `_persist` 签名无 `task_id` 透传；最小改动下留空，后续按需把 `_process_one` 的 `task_id` 透传到版本行 |
| R-C1-4 | 版本比较 / 历史对照 UI 未做 | 任务书明确本轮不要求；仅提供 `list_versions` / `get_current_version` 只读接口 |

## 八、提交链与 Raw

- 源码 / 测试笔：`2386705a003ed3604b92698f4772035969b85f68`（父 `ee8681488eacacd61f329d91a54ec190ca89e030`，6 文件 +747 / −2）。
- 日志笔：`20d6e45ac7cbe59dfd34bf13a0cda1d7a295b51b`（父 `2386705a003ed3604b92698f4772035969b85f68`，7 文件 +105 / −0）。
- 本台账：在日志笔之后独立提交；SHA / 父 SHA / numstat 以 `git log` / `git ls-remote origin main` 为准；不自行宣布验收通过。
- Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；源码 / 测试固定 `2386705`；中文文件名 Raw 需 percent-encode。

### 源码 / 测试 Raw 核验（固定 `2386705`，HTTP 200，Content-Length = 下载字节 = 本地字节，SHA-256 逐一一致）

| 文件（相对 `ncm2/`） | 字节数 | SHA-256 |
|---|---:|---|
| `src/ncm2/db/database.py` | 3997 | `d1a18d76aa50d4cb4b87306a4190bd2a24111b67ea1b5a1e60c7fc255620e479` |
| `src/ncm2/library/orm.py` | 23042 | `ac551ef82cfacdc333919f9790f955385e48d7777457d00bbd58ebf60e6beb4f` |
| `src/ncm2/library/ingest/versioning.py` | 7233 | `f9a1b2e9c3fd666e6b1c2fdf26a84b3a4abf79b7c066a2502cce1bee844fdc83` |
| `src/ncm2/library/ingest/service.py` | 33827 | `0c3407e296ab0e1d3a2cf9c82312d5093483208915b654be4d2cbde81bd3bb85` |
| `tests/test_schema_migration.py` | 11632 | `e60db40c28d3e76d0d7ada8c907ac1adf92792b2b828393bbafd489464bea3e0` |
| `tests/test_versions_c1.py` | 14067 | `906a74d1f80f35ab249591352e19a4916a25efa5cc605972760ef8dbc410aae6` |

- 核验命令：`curl -sS -D - -o /tmp/rawdl.bin "<基址>/<rel>"`，取 `HTTP/` 状态、`Content-Length`、下载字节与 `sha256sum`；与本地 `sha256sum` / `stat -c %s` 比对，六文件全部一致。
- 日志笔 / 台账笔的中文文件名 Raw 核验在两笔推送后按固定 SHA 补录；Raw 不可达时改用 GitHub API Contents 接口并区分 Raw 可达与 API 可取。

### 日志笔（`20d6e45`）中文文件名 Raw 核验

路径段中文已 percent-encode（`批次`→`%E6%89%B9%E6%AC%A1`，`实测`→`%E5%AE%9E%E6%B5%8B`）。全部 HTTP 200，`Content-Length` = 下载字节 = 本地字节，SHA-256 逐一一致；Raw 可达，未使用 API Contents 回退。

| 固定 SHA | 文件（相对 `ncm2/docs/`） | 字节数 | SHA-256 |
|---|---|---:|---|
| `20d6e45` | `stage2d-impl_D7-批次C-1_base_result.txt` | 1620 | `15ffc0a04dc53c2f6eb59f78050d9bc09c2957c63e3c28e02430df13e833b191` |
| `20d6e45` | `stage2d-impl_D7-批次C-1_compile_import_result.txt` | 162 | `b7f9506f5b75f8cbb6918f847434f8edb03f2fd30aa7578c512cc796d2a4db72` |
| `20d6e45` | `stage2d-impl_D7-批次C-1_d6d_result.txt` | 599 | `534dda93c326a521e6df79f9d19e198550ceb5b6bfdbe5595d7a06585280bf30` |
| `20d6e45` | `stage2d-impl_D7-批次C-1_ingest_result.txt` | 969 | `34885a2e20252be1e6197b0f7eaf32a47134703f387ec2ca457989c24da6ce2a` |
| `20d6e45` | `stage2d-impl_D7-批次C-1_qt_result.txt` | 282 | `d670e15b518a9d7a3a6a50defa4eac01fde3ccbcfa73aeee5fdee7ea98daf5ba` |
| `20d6e45` | `stage2d-impl_D7-批次C-1_ui_result.txt` | 555 | `4df6c9519b5dcac00a16ade322cfb88f61052e5c12a9f2845d7e3759dd350e6c` |
| `20d6e45` | `stage2d-impl_D7-批次C-1_windows_实测_result.txt` | 2649 | `c54a8c3f3c0450f1a83e45194c6b5e5d61caf6117b77bc68729fe1ad415ff8fd` |

> 台账文件自身随修订笔更新；其 Raw 以最后一笔固定 SHA 为准，不在本表列历史快照哈希，避免台账内容与其自身哈希互相漂移。

## 九、本地与远端状态

### 本批提交链（父 → 子）

| 序 | 笔类型 | 完整 SHA | 父 SHA | 文件 / numstat |
|---|---|---|---|---|
| 1 | 源码 / 测试 | `2386705a003ed3604b92698f4772035969b85f68` | `ee8681488eacacd61f329d91a54ec190ca89e030` | 6 文件，+747 / −2 |
| 2 | 日志（Linux 6 + Windows 1） | `20d6e45ac7cbe59dfd34bf13a0cda1d7a295b51b` | `2386705a003ed3604b92698f4772035969b85f68` | 7 文件，+105 / −0 |
| 3 | 台账初版 | `d6e8de0e734bb5cd57271b117c62be784db945df` | `20d6e45ac7cbe59dfd34bf13a0cda1d7a295b51b` | 1 文件，+173 / −0 |
| 4 | 台账修订（补录日志笔 Raw 核验表） | `739b2e6a30160571737b7bf1c496f6df5e2a470e` | `d6e8de0e734bb5cd57271b117c62be784db945df` | 1 文件，+16 / −0 |

- 远端 `main` HEAD 以本轮 R1 收口台账笔为准（见第十节链表；首轮 C-1 五笔链 `2386705`→`20d6e45`→`d6e8de0`→`739b2e6`→`e4510bf` 作为历史保留，未回退）。
- 工作区已跟踪改动清空；未跟踪项仅 `__pycache__/`、`dev/`（本地调试 / 缓存，不入库）。
- 历史 R1/R2/R3/R4/R5/R6、首轮 IN-next-A、R1fix、R1fix-R2 提交链保留，未回退。
- 本批完成后停止，等待 ChatGPT 独立复核；不进入异常数据核查、云端适配、删除工作流、凭据 Vault 或生产迁移。

## 十、R1 定向补修：同路径内容变化接入真实入库链路

> 性质：本节是 C-1 独立复核指出的缺口 **R-C1-1** 的定向补修记录；不是新批次，不新增 D8，不新增 E/F 阶段，不扩大 D7 总目标。A（免查重对接入链路）、C（章节顺序检测）已通过复核，本轮不重做；R-C1-2 / R-C1-3 / R-C1-4 未销账，继续挂账。

### 10.1 修复前缺口（复核证据）

首轮 C-1 远端已具备 `book_versions`、首次入库留痕、其他路径同内容关联、历史版本保护与显式版本登记接口，但**同一路径内容变化没有接入日常入库链路**：
- `_process_one` 查重 `dedupe.lookup(self_book_id=...)` 跳过自身；同路径哈希变化后若不命中其他书，会走新建分支误建新本；
- `_register_source` 按 `book_id + source_path` 查到同路径旧行直接返回，不更新 `BookFileRow` 指纹、不记版本变更；
- changed 切换只能靠显式 `register_version_change`，正常 `import_paths` 入口不会触发。

### 10.2 修复后源码改动（源码 / 测试笔 `a82ecbe`）

| 文件 | 增 / 删 | 说明 |
|---|---:|---|
| `src/ncm2/library/ingest/service.py` | 94 / 0 | `_process_one` 查重会话内取 `existing_file`（按 `source_path` 查到的既有文件行）；`existing_file` 非空时路径既有身份优先：查重指向另一本（DUPLICATE / CANDIDATE 且 `existing_book_id != self_book_id`）→ `_register_path_uncertain` 记 uncertain、不更新指纹、不切 current；身份可靠 → `_apply_path_update` 同事务更新指纹并登记版本变更。新增 `_apply_path_update`（同 session 取 `BookFileRow` 更新 `sha256/size/original_name/updated_at` 后调 `versioning.record_change`）与 `_register_path_uncertain`（同 session 调 `record_uncertain`）。 |
| `src/ncm2/library/ingest/versioning.py` | 9 / 0 | `record_change` 补历史指纹回归分支：新指纹命中该书既有历史版本时，复用既有历史行并恢复为 current，旧 current 转 historical；不新增行、不删除历史记录，既有行父子链与指纹不变。 |
| `tests/test_versions_c1.py` | 170 / 1 | 新增 5 例经真实 `import_paths` 入口的服务层链路测试（见 10.3）。 |

### 10.3 统一归一 / 版本登记调用路径（R1 实际经过）

- 入口：`IngestService.import_paths` → `_ingest_file` → `_process_one`（守卫 → 读字节 → 哈希 → 编码回收 → `extract_meta` → 完结 / 章节线索 → 查重 `dedupe.lookup`）。
- 路径身份判定：查重会话内按 `source_path` 取既有 `BookFileRow`，得 `self_book_id` / `existing_file_id`；查重 `self_book_id` 跳过自身。
- 可靠分支：`_apply_path_update` 在**同一** `self._db.session()` 内更新既有文件指纹 + `versioning.record_change`；指纹更新与版本记录同事务，中途异常整体回滚（session 上下文 `commit` / `rollback` 边界）。
- 冲突分支：`_register_path_uncertain` 同事务记 uncertain 线索；不更新文件指纹、不切换当前版本、不并入另一本。
- 版本规则复用既有 `versioning`：`record_change`（旧 current 转历史、新 current、父子链）、历史回归复用、`record_uncertain`；未新增第二套规则。

### 10.4 新增真实链路测试（`tests/test_versions_c1.py`，隔离临时目录 + 隔离 SQLite，经 `import_paths` 入口）

| # | 用例 | 验证点 |
|---:|---|---|
| R1-1 | `test_r1_same_path_rewrite_auto_change_version` | 原路径覆盖改写后再入库自动生成 `same_path_changed`；旧版 `historical`、新版唯一 `current`；新版 `parent_version_id` 指向旧版；旧版哈希 / 大小 / 路径 / 原始文件名 / 时间 / 版本 ID 全部保留；新指纹与本次文件一致。 |
| R1-2 | `test_r1_two_rewrites_full_chain_single_current` | 连续两次真实改写 + 重导入形成 v3→v2→v1 完整父子链；全程仅一条 `current`。 |
| R1-3 | `test_r1_revert_to_history_no_second_current` | 内容变回历史指纹：复用既有历史行恢复 current，不新增第三行、不留两个 current；中间版转历史，历史记录未被删除 / 覆盖。 |
| R1-4 | `test_r1_identity_conflict_uncertain_no_merge` | 路径身份与查重归属冲突：结果仍归原书、`needs_confirm`、当前版本未被切换；不误建 / 合并，仍两本；uncertain 线索登记到原书。 |
| R1-5 | `test_r1_path_update_failure_rolls_back_partial` | 模拟版本登记中途抛错：整事务回滚，文件指纹未更新、版本表无新增、旧版仍 `current`，无半成品。 |

> 首轮 13 例保留：首版留痕、同路径同内容幂等跳过、不同路径同内容关联、同名不同内容不误合并、不确定关系留痕、旧版保护、并发唯一 current、失败回滚、缺失 / 零字节保守处理、纯函数边界等；另 `test_schema_migration.py` 迁移约束用例保留。

### 10.5 R1 测试结果（实际运行）

**Linux（vm）** Python 3.12.11，pytest 9.2.0，SQLAlchemy 2.1.9，PySide6 6.12.1

| 分组 | 结果 |
|---|---|
| ingest 定向（versions_c1 18 + innext_a 41 + pipeline + ingest_archive + migration + database） | **143 passed**, 0 failed, 1 warning（首轮 138 + R1 新增 5） |
| 归档定向（archive + archive_service + archive_task） | **45 passed** |
| base（排除 7 个独立进程文件） | **682 passed**, 0 failed, 1 warning（首轮 677 + R1 新增 5） |
| Qt / D5 三路径链（独立进程） | **19 passed** |
| UI 三文件（app 8 / b5 5 / preview 12） | **25 passed** |
| D6-D 三文件（closure 15 / search 7 / presentation 13） | **35 passed** |
| 编译 / 导入（`pkgutil.walk_packages` 枚举） | **IMPORT_OK 77 modules**，0 失败 |

**Windows（隔离副本 `%TEMP%\ncm2-win-check`，固定 `a82ecbe`；Win NT 10.0.22000.0 AMD64 / Python 3.13.16 MSC v.1944 64bit / pytest 9.2.0 / SQLAlchemy 2.1.10 / PySide6 未安装）**

| 分组 | 结果 |
|---|---|
| `test_versions_c1.py`（13 原 + R1 新增 5） | **18 passed** in 7.47s |
| `test_ingest_innext_a.py`（41 例回归） | **41 passed** in 10.29s |
| `test_schema_migration.py` + `test_database.py` | **15 passed** in 4.55s |
| 归档定向（archive + archive_service + archive_task） | **45 passed** in 12.59s |
| `test_ingest_pipeline.py` + `test_ingest_archive.py` | **67 passed, 2 failed**, 1 warning in 13.68s |

- Windows 2 个 failed 仍为软链夹具用例（`test_symlink_file_to_outside_root_rejected` / `test_symlink_dir_to_outside_not_recursed`），setup 阶段 `OSError [WinError 1314]`（无 `SeCreateSymbolicLinkPrivilege`，HRESULT 80070005）；环境权限限制，非本批代码回归，沿用历史同一口径。
- Windows 未覆盖（不冒充跨平台通过）：Qt / UI / D6-D 独立进程组、base 全量（副本未装 PySide6），继续挂账 R-WIN-1；本轮不要求重装 PySide6。

### 10.6 R1 提交链与 Raw 核验

| 序 | 笔类型 | 完整 SHA | 父 SHA | 文件 / numstat |
|---|---|---|---|---|
| R1-1 | 源码 / 测试 | `a82ecbe6dfb4f8a3001235eb68976466b97a7529` | `e4510bfa9062357926a60935ca906300f82567a6` | 3 文件，+273 / −1 |
| R1-2 | 日志（Linux 7 + Windows 1） | `e98145d523d589127ef7f2704426239269ef34e9` | `a82ecbe6dfb4f8a3001235eb68976466b97a7529` | 8 文件，+109 / −0 |
| R1-3 | 台账（本节修订） | `e301608f3d69539ca8e1784d0b0b76ba3358236c` | `e98145d523d589127ef7f2704426239269ef34e9` | 1 文件，+101 / −3 |
| R1-4 | 台账链表回填（R1-3 SHA / numstat） | `3aa1a20ba229e00fa1f1a5a3de192a14661c3ad9` | `e301608f3d69539ca8e1784d0b0b76ba3358236c` | 1 文件，+3 / −2 |
| R1-5 | 复核补证（R1-2 numstat 修正 + Windows 副本取证，仅文档） | 以 `git log` / `git ls-remote origin main` 为准 | `3aa1a20ba229e00fa1f1a5a3de192a14661c3ad9` | 1 文件，见 `git show --numstat` |

**R1-1 源码 / 测试 Raw 核验（固定 `a82ecbe`，HTTP 200，Content-Length = 下载字节 = 本地字节，SHA-256 逐一一致）**

| 文件（相对 `ncm2/`） | 字节数 | SHA-256 |
|---|---:|---|
| `src/ncm2/library/ingest/service.py` | 38504 | `613712ad7cd22ca601f501cd00fd680383ea4484844524a33d2b41931fe0a2d5` |
| `src/ncm2/library/ingest/versioning.py` | 7802 | `c7fe18cc233e7b2349d681d31e895d2475783d6898f177d05d170fe88590d92f` |
| `tests/test_versions_c1.py` | 21414 | `76411a383edf2d875ccb41d84d86052581626881c401e541f489435b081d5e87` |

**R1-2 日志 Raw 核验（固定 `e98145d`，中文文件名 percent-encode；HTTP 200，CL = 下载字节 = 本地字节，SHA-256 逐一一致；Raw 可达，未使用 API Contents 回退）**

| 文件（相对 `ncm2/docs/`） | 字节数 | SHA-256 |
|---|---:|---|
| `stage2d-impl_D7-批次C-1-R1_archive_result.txt` | 406 | `62f2111bdb7d1acf6175171d3b99bf9a306d54a06dd19582fc3008c37ee9f4da` |
| `stage2d-impl_D7-批次C-1-R1_base_result.txt` | 1686 | `7d4cc185de02aeffd521a34b437907390495f94cd3bebe03c56aa7ab657ecf3c` |
| `stage2d-impl_D7-批次C-1-R1_compile_import_result.txt` | 178 | `92d0330dac601f7a4f7d5419482eee0a2bd34a127a2b9e618b14df941b386d4d` |
| `stage2d-impl_D7-批次C-1-R1_d6d_result.txt` | 615 | `b4c5e2ce9ffd3b40b6e9c7e205658fc45696c923bf5e96a55f73040ecbef656e` |
| `stage2d-impl_D7-批次C-1-R1_ingest_result.txt` | 996 | `2830a7026890dafc3f44d2140b3f1dba5bc0d38af593751be260403bff646799` |
| `stage2d-impl_D7-批次C-1-R1_qt_result.txt` | 298 | `091b19fa2c825151718b88245aeadbc34695cfbf5acba5766ac0d0d031ec4f0a` |
| `stage2d-impl_D7-批次C-1-R1_ui_result.txt` | 571 | `48fc711e51dafd97c40257e3fb8199e2cb94ea497c0d971c327fe377eb53dede` |
| `stage2d-impl_D7-批次C-1-R1_windows_实测_result.txt` | 2533 | `9ad1efd79ec6abf3f7c07f64092ed814b06d70a9ad0be017cbbc0790f412ed09` |

- 核验命令：Python `urllib.request` 取固定 SHA Raw URL（路径段 `urllib.parse.quote(seg, safe="")` 分段编码），记录 HTTP 状态、最终响应 URL、`Content-Length`、实际下载字节与 `hashlib.sha256`；与本地 `read_bytes` 字节数 / SHA-256 比对，全部一致。
- 台账文件自身随 R1-4 链表回填笔更新；其 Raw 以 R1-4 固定 SHA 为准，不在本表列历史快照哈希，避免台账内容与其自身哈希互相漂移。

## 十一、R1 复核补证：R1-2 numstat 修正 + Windows 隔离副本状态取证

> 性质：本节为远端独立复核后的**文档补证**，不改源码、不改测试、不改写历史提交，不在 Windows 隔离副本内提交。

### 11.1 R1-2 numstat 修正（以远端补丁统计为准）

远端提交 `e98145d523d589127ef7f2704426239269ef34e9` 的真实 `git show --numstat` 合计为 **8 文件，+109 / −0**；台账前版误记为 +118 / −0，已在上表 R1-2 行更正。逐文件 numstat（远端补丁，未按台账自述改写）：

| 文件（相对 `ncm2/docs/`） | 增 / 删 |
|---|---:|
| `stage2d-impl_D7-批次C-1-R1_archive_result.txt` | 5 / 0 |
| `stage2d-impl_D7-批次C-1-R1_base_result.txt` | 20 / 0 |
| `stage2d-impl_D7-批次C-1-R1_compile_import_result.txt` | 4 / 0 |
| `stage2d-impl_D7-批次C-1-R1_d6d_result.txt` | 12 / 0 |
| `stage2d-impl_D7-批次C-1-R1_ingest_result.txt` | 12 / 0 |
| `stage2d-impl_D7-批次C-1-R1_qt_result.txt` | 5 / 0 |
| `stage2d-impl_D7-批次C-1-R1_ui_result.txt` | 12 / 0 |
| `stage2d-impl_D7-批次C-1-R1_windows_实测_result.txt` | 39 / 0 |
| **合计** | **109 / 0** |

### 11.2 Windows 隔离副本状态取证（只读命令，未做 add / commit / reset / clean / checkout）

- 副本路径：`%TEMP%\ncm2-win-check\_tmp-ncm2-stage2d\ncm2`；git 仓库根：`C:/Users/123/AppData/Local/Temp/ncm2-win-check`。
- 固定检出提交：`a82ecbe6dfb4f8a3001235eb68976466b97a7529`（detached HEAD）。
- 取证时间：`2026-12-22T16:05:54+08:00`（UTC `2026-12-22T08:05:54Z`）；平台 Windows NT 10.0.22000.0 AMD64，PowerShell 7.6.4。

**命令与原始输出**

```
$repo = Join-Path $env:TEMP "ncm2-win-check\_tmp-ncm2-stage2d\ncm2"

# 1) git -C $repo rev-parse HEAD
a82ecbe6dfb4f8a3001235eb68976466b97a7529

# 2) git -C $repo log -1 --format="%H%n%P%n%s"
a82ecbe6dfb4f8a3001235eb68976466b97a7529
e4510bfa9062357926a60935ca906300f82567a6
fix(ncm2-stage2d-d7): D7 批次 C-1 R1 同路径内容变化接入真实入库链路——_process_one 路径既有身份优先判定，可靠同事务更新指纹并登记版本变更，冲突保守记 uncertain；补历史指纹回归复用分支与 12 项真实链路测试（隔离库·待独立复核，未验收）

# 3) git -C $repo status --short --branch
## HEAD (no branch)

# 4) git -C $repo status --porcelain=v1 --untracked-files=all
（空，无输出）

# 5) git -C $repo diff --stat
（空，无输出：工作区相对索引无跟踪文件修改）

# 6) git -C $repo diff --cached --stat
（空，无输出：暂存区相对 HEAD 无已暂存修改）

# 7) git -C $repo log --oneline a82ecbe6dfb4f8a3001235eb68976466b97a7529..HEAD
（空，无输出：固定 SHA 之后无新提交）
```

**状态结论（区分“源码未污染”与“存在未跟踪缓存”）**

| 类别 | 结果 |
|---|---|
| HEAD 固定提交 | `a82ecbe6dfb4f8a3001235eb68976466b97a7529`，与固定检出一致；detached HEAD，无本地分支 |
| 固定 SHA 之后的额外提交 | 无（`a82ecbe..HEAD` 区间为空） |
| 跟踪文件未提交修改 | 无（`diff --stat` 空） |
| 暂存区已暂存源码修改 | 无（`diff --cached --stat` 空） |
| 未跟踪且未被忽略的文件 | 无（`status --porcelain=v1 --untracked-files=all` 空） |
| 被忽略的测试缓存 | 仅 `.pytest_cache/`（5 个文件：`.gitignore`、`CACHEDIR.TAG`、`README.md`、`v/cache/lastfailed`、`v/cache/nodeids`）；该目录由 pytest 生成、内部自带 `.gitignore` 忽略自身，`!!` 标记，不进入主状态 |
| `__pycache__/` | 0 个（递归计数为 0） |
| `dev/` | 不存在 |
| 源码工作区是否被改动 | **否**：跟踪与暂存区均无改动；测试产生的 `.pytest_cache` 属未跟踪忽略缓存，与源码污染区分，本轮未清理、未删除 |

> 本副本仅用于检出与测试，未在副本内执行任何提交；主仓台账修订在主开发仓库单独一笔完成（见下节链表）。
