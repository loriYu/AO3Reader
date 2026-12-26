# D8-7 · 可用版冲刺第二批：资料核心元数据编辑与持久化闭环

> 基线：NCM2 `a13814d7cfe1e52c03591a75c35b39294f658e22`（推送前本地与 origin/main 一致；D8-6-R1 已冻结）。
> NCM1 参考源码固定 SHA `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（`_tmp-ncm1-source-audit/`）。
> 性质：可用版冲刺第二批。目标是核对既有元数据编辑持久化链路是否真实闭环，补齐隔离库端到端证据；**不重复实现已真实可用的能力，不另造一套写入 / 并发机制**。
> 状态：停在待 ChatGPT 独立复核。本批通过只代表 D8-7 关闭，不代表 NCM 2.0 整体可用、不代表历史标签已恢复、不代表正式回填已获授权；不销账挂账①，不启动 R9 / C2 / D11。

## 一、开工前字段级现状盘点（对照 NCM1 v0.4.207 真实源码）

> 结论先行：NCM2 元数据写回链路在本批开工前**已经真实存在且落库**（`EditBookDialog` → `LibraryWriter` → 统一执行入口 → `MetadataGateway` 事务内更新 + `MetadataOpRecord` 留痕），既有服务层测试 `test_writer_metadata.py` 已覆盖预览 / 写回 / 并发 / 撤销 / 留痕。本批核对后未发现需要新增的后端持久化能力，主要补齐闭环验收所需的隔离库端到端证据。

### 1.1 字段归属与可编辑性

| 任务书字段 | NCM1 归属 / 口径（源码事实） | NCM2 现状 | 本批结论 |
|---|---|---|---|
| `title` 书名 | `update_book_info` 非空、截断 255；`books.title` | 白名单可编辑，网关事务内回写 `sort_title` | **可编辑·闭环已验证** |
| `author` 作者 | `clean_author` 去首尾分隔符 / 空白，可空，255；`books.author` | 白名单可编辑，回写 `sort_author` | **可编辑·闭环已验证** |
| `completion` 完结状态 | 取值 `已完结/未完结/未知`；`books.completion` | 白名单可编辑 | **可编辑·闭环已验证** |
| `tag` 分类标签 | `tags` JSON `[{"g","t"}]`；`books.tags` | 白名单可编辑，`tags.py` 解析归一 | **可编辑·闭环已验证** |
| `summary` 简介 | strip 后截断 2000；`books.summary` | 白名单可编辑 | **可编辑·闭环已验证** |
| `rating` 星级 | 人工只可 `0/2/3`；`1=待删候选` 程序判定，`books.rating` | 白名单可编辑，`1/4/非整数` 拒绝 | **可编辑·闭环已验证** |
| `chars` 字符数 | `files.chars` / 版本行统计派生 | `BookSummary.chars` 由 `BookVersionRow/BookFileRow` 聚合 | **系统派生·不可编辑**；编辑其他字段时保持不动，不伪造默认值 |
| `chapters` 条目数 | `files.chapter_count` 统计派生 | `BookSummary.chapters` 聚合派生 | **系统派生·不可编辑** |
| `size` 文件大小 | `files.size` 统计派生 | `BookSummary.size` 聚合派生 | **系统派生·不可编辑** |
| `format` 格式 | 文件扩展名派生 | `BookSummary.file_format` 聚合派生 | **系统派生·不可编辑** |
| `created_at` 导入日期 | 入库时间戳，身份 / 时间字段 | `BookRow.created_at` | **身份 / 时间字段·禁改** |
| `body_cleaned` 已清理 | 清洗流程标记 | `BookRow.body_cleaned` | **清洗专题·本批不开放** |
| `sync_status` 同步状态 | 云端身份关联派生 | `BookSummary.sync_status` 由 `RemoteIdentityLinkRow` 聚合 | **云端派生·不可编辑** |
| `seq` 版本 | NCM1 `books.update_seq`（连载更号）可由 `update_book_info` 写入；列表另有文件版本条数统计 | **`BookRow` 无 `update_seq/update_source` 列**；NCM2 列表 `seq` 为版本条数聚合（`len(vlist)`），非更号 | **schema 缺口·本批不扩列**；更号编辑归后续专题，不在本批伪造 |

### 1.2 既有链路（开工前已存在，本批未改后端）

- 表单回填：`EditBookDialog._fill_form()` 从 `BookDetail` 取当前库值；`_draft()` 收集六字段。
- 预览闸门：`writer.preview_edit()` 只读不落库，出字段差异与乐观并发快照；仅 `CHANGE_OK/CHANGE_SKIPPED` 固化预览草稿。
- 保存三道闸门：必须先预览；保存时表单与上次预览草稿一致；写回只使用已确认预览草稿 + `expected_updated_at` 并发快照。
- 持久化：`writer.apply_edit()` → 准入 / 校验 / 乐观并发 → `entry.execute` → `MetadataGateway.update_book`，**同一事务**内更新 `books` 行并落 `MetadataOpRecord`（before/after 快照、field_changes）；撤销走 `apply_undo`，现状仍等于记录 after 才恢复。
- 白名单兜底：`validation.EDITABLE_FIELDS` 与网关侧二次过滤双重剥离身份 / 标记 / 系统字段。

### 1.3 本批核对出的缺口（证据侧，非后端能力缺失）

既有服务层测试已覆盖：预览不落库、非法书名拒绝、不存在、无变化 skipped、非白名单剥离、六字段联合写回后回读、候选分级拒绝、并发冲突拒绝、无凭证拒绝、留痕 / 撤销 / 撤销阻断 / 重复撤销。

对照任务书验收点，缺口集中在**闭环证据**：
1. 六字段逐字段独立保存并回读（既有联合写回未逐字段断言 author/summary 等）。
2. 多字段同改后，系统 / 派生 / 身份字段（series、source_platform、body_cleaned、flags、created_at、未改 tags、chars/size/seq/chapters）保持原值。
3. 空值 / 非法值 / 越界值 / 类型错误整份草稿拒绝，不部分写入、不留痕、不伪报成功。
4. 保存后退出详情重新读取、列表行与详情一致。
5. 连续保存成功；过期乐观快照被拒且不覆盖现状。
6. UI 端到端：真实详情页 / 对话框 → 主窗口回调 → 隔离库 → 重进详情一致。

## 二、本批施工范围

### 2.1 已做（测试与证据，未改后端源码 / schema）

- 服务层隔离库 E2E 测试：六字段逐字段回读、多字段同改保留系统字段、非法越界拒绝且原值保留、无变更 skipped 不留痕、列表详情一致、连续保存 + 过期快照拒绝、非白名单字段剥离。
- UI 端到端测试：真实 `EditBookDialog` 经 `MainWindow._submit_meta_edit` 回调落库，保存后详情与列表行一致，重进详情仍正确；非法书名预览失败时保存禁用、不受理写回。
- 映射表 / 专题矩阵更新字段级现状与证据指针。

### 2.2 明确不做（本批排除）

- 不新增 ORM 列、不扩 `update_seq` 更号 schema；不开放来源平台 / 清洗标记 / 确认标记 / 云端状态编辑。
- 不改 PreviewService / Writer / ORM / Gateway / DB / Cloud；不做云端改名 / MOVE；不做正则批量改名（D10）。
- 不连接正式数据库、正式资料目录或云端；不做归档 / 删除 / 覆盖 / 回收站清理 / 云端上传 / 迁移。

### 2.3 变更文件清单

**测试（新增）**

| 文件 | 用例 |
|---|---|
| `tests/test_writer_metadata_edit_loop.py` | 15 例服务层隔离库 E2E（见 §3.1）。 |
| `tests/test_ui_meta_edit_loop.py` | 2 例 UI 端到端（见 §3.1）。 |

**文档（修改）**

| 文件 | 说明 |
|---|---|
| `docs/NCM2.0_新旧功能映射表.md` | D13 / H01 行更新字段级现状与 D8-7 证据指针。 |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 09 条目“资料编辑表单”标注本地元数据闭环已落地并经隔离库 E2E 验证。 |
| 本交付说明；Linux 定向 / 全量结果；Windows 未运行记录；Raw 指纹核验记录。 |

## 三、测试与证据

### 3.1 新增测试名称与调用路径

服务层（`LibraryWriter` → `ProtectedOperationEntry` → `MetadataGateway` 真实落库，隔离 SQLite，非 mock Writer / Repository）：

| 用例 | 覆盖点 |
|---|---|
| `test_roundtrip_title` | 标题保存后从库回读，排序键同步。 |
| `test_roundtrip_author_normalized` | 作者归一化（首尾分隔符 / 空白剥除）后回读，排序键同步。 |
| `test_roundtrip_completion` | 完结状态保存回读。 |
| `test_roundtrip_tags` | 标签归一解析后回读。 |
| `test_roundtrip_summary` | 简介保存回读。 |
| `test_roundtrip_rating` | 候选档 1 可人工改为普通 2 并回读。 |
| `test_multi_field_edit_preserves_system_and_derived` | 多字段同改；series / 平台 / 清洗 / 确认 / 存疑 / 待补标记 / created_at / 未改 tags 保持原值；派生 chars/size/seq/chapters 不被伪造。 |
| `test_invalid_title_rejected_original_preserved` | 空白书名拒绝，原值不动、不留痕。 |
| `test_invalid_completion_rejected` | 非法完结状态拒绝，原值不动、不留痕。 |
| `test_rating_candidate_and_out_of_range_rejected` | 分级 1 / 4 / 非整数拒绝，原值不动、不留痕。 |
| `test_invalid_draft_does_not_partial_write` | 混入非法分级的草稿整份拒绝，合法字段也不部分写入。 |
| `test_unchanged_bookmark_is_skipped_without_record` | 与现状一致 → `changed=False`，不落操作记录。 |
| `test_list_and_detail_consistent_after_save` | 保存后列表行与详情标题 / 作者 / 完结 / 星级 / 标签 / 简介一致。 |
| `test_sequential_saves_then_stale_snapshot_rejected` | 连续两次保存成功；复用第一次过期快照第三次被乐观并发拒绝，现状不被覆盖。 |
| `test_non_whitelist_fields_stripped_and_not_written` | series / 平台 / 清洗 / 确认 / 存疑 / 待补 / created_at / book_id 等越权字段不写入。 |

UI 端到端（`MainWindow` 装配真实 `LibraryWriter` + 隔离 SQLite，offscreen，不弹模态消息框）：

| 用例 | 覆盖点 |
|---|---|
| `test_edit_save_then_list_and_detail_consistent` | 真实对话框预览 → 保存 → 主窗口回调落库；详情与列表行一致；退出重进详情修改仍在；留痕 1 条成功。 |
| `test_invalid_edit_does_not_save` | 空白书名预览失败，保存按钮禁用；不受理写回，原值不动、不留痕。 |

### 3.2 真实测试结果

- **Linux 定向**：47 passed（D8-7 新增 17 + 既有元数据 / 编辑对话框 / 批量回归 30）。结果见 `stage2d-impl_D8-7_元数据编辑持久化闭环_Linux定向_result.txt`。
- **Linux 全量**：1641 passed, 2 skipped, 0 failed（2 skipped 为既有 Windows 专用用例，Linux 按设计跳过；107 warnings 为既有告警）。结果见 `stage2d-impl_D8-7_元数据编辑持久化闭环_full_regression.txt`。
- **Windows / NTFS**：**未运行**，如实记录于 `stage2d-impl_D8-7_元数据编辑持久化闭环_windows_未运行记录.txt`；Linux 结果不替代 Windows 验证。

## 四、边界与未销账事项

- 本地优先、离线优先；不增加自动云同步；缤纷 S3 继续暂停，既有对象保持原样。
- 不绕过既有授权、审计、锁和 fail-closed 机制；生产形态授权绑定未接通，继续 fail-closed。
- 不连接正式数据库、正式资料目录或云端；不进行真实资料批量修改；不执行归档 / 删除 / 覆盖 / 回收站清理 / 云端上传 / 迁移。
- 不修改 D4–D7 安全机制，不削弱审计与 fail-closed 约束；不重开 D8-1～D8-6、P1-B、A26 R1–R8；不启动 A26 后续批次、广告 C2、D11。
- `update_seq` 更号编辑、来源平台表单、云端改名 / MOVE 列入后续缺口；本批未扩 schema、未伪造能力。
- R7 674 条 L5 记录仍为 unverified，本轮未标记为可信，未形成稳定身份映射接入。
- 本批为隔离 SQLite + 隔离目录验证；真实库 / 归档 / 备份本轮不可达，真实资料上的编辑表现未实测。
- 状态：待 ChatGPT 独立复核；下一候选须经明确授权后再开工。

## 五、交付链记录

- 基线 HEAD：`a13814d7cfe1e52c03591a75c35b39294f658e22`（= origin/main）。
- 业务提交：`f5dfaf6d74a35cd2e4f51f3ad7d2927781be0cc1`（隔离库 E2E 测试，父 = 基线 `a13814d`）。
- 文档 / 结果提交：`d4dcbeaece9b7393514adaaa37f3dfead4d4ca37`（映射表 / 矩阵 / 结果记录 / 本交付说明，父 = 业务提交 `f5dfaf6`）。
- 收口笔：`见 git log`（Raw 指纹核验记录 + 本说明交付链回填，无业务改动；父 = `d4dcbea`）。
- 父子关系：`a13814d → f5dfaf6（业务）→ d4dcbea（文档/结果）→ 收口笔`；最终 HEAD 以 `git rev-parse HEAD` 为准。
- Raw 核验：8/8 通过，逐文件 HTTP / 字节数 / SHA-256 / Git blob 比对见 `stage2d-impl_D8-7_Raw指纹核验记录.md`；该记录自身 blob 指纹按口径不回填本说明。
