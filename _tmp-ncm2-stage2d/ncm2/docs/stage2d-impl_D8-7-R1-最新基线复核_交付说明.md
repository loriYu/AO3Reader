# D8-7-R1 · 真实 TXT 导入 → 元数据持久化端到端验收（最新基线复核）

> 基线：NCM2 `d7a5ba534ff47a4116a73f2a7d6660c5a5307852`（= `origin/main`；已含 B1 档 1、B1-R1、P02-J.1-R1）。
> 性质：D8-7-R1 既有贯通证据在最新基线上的复核。**不重做后端、不改生产业务源码、不新增/修改用例、不扩大功能范围**。
> 状态：停在待 ChatGPT 独立复核。本批通过只代表既有贯通用例在最新基线上复跑通过；不代表 NCM 2.0 整体可用、不代表历史标签已恢复、不代表正式回填已获授权；不销账 A26 挂账事项，不启动 R9 / C2 / D11。

## 一、复核背景与前提核对

历史批次 D8-7-R1 / R1-R1 / 贯通复核已补「真实 TXT 经既有导入链路落库 → 取真实 `book_id` → 详情入口 → 对话框 → 主窗口回调 + Writer 保存 → 重读一致」的端到端贯通用例 `tests/test_ui_import_meta_edit_loop.py`（用例 `test_import_then_metadata_edit_loop`）。本次任务书所述「UI 测试使用 seed_sample 预置资料、缺少真实 TXT 导入贯通验证」的缺口，在该历史批次已闭合。

本轮在最新基线 `d7a5ba5` 上逐条复核既有贯通用例是否仍覆盖任务书 8 点清单，复跑定向与全量回归；**未发现需要新增或改写用例的缺口**，生产业务源码、Writer、ORM、Gateway、DB Schema、Cloud 均未改动。

## 二、8 点清单核对（现状以 `tests/test_ui_import_meta_edit_loop.py` @ `d7a5ba5` 为准）

| # | 任务书要求 | 落实位置 / 结论 |
|---:|---|---|
| 1 | pytest 临时目录创建真实 TXT，记录原始字节 / 大小 / SHA | `paths.library` 下写真实 TXT，导入前记录 `original_bytes / original_size / original_sha` |
| 2 | 经现有真实 TXT 导入入口导入；不 mock ImportService、不直插 BookRow | `window.import_page._submit_import([str(txt_path)])` → `import-books` 调度链路（`IngestService` / `build_import_handler`）；导入前断言 `BookRow == 0`；导入服务未被 mock，未直插 `BookRow` |
| 3 | 取得真实 `book_id`，经正常详情入口打开 | 任务终态后从 `result.detail.results` 取 `state=ingested` 的 `book_id`；`MainWindow._open_detail(book_id)` 打开 |
| 4 | `EditBookDialog` 修改 title/author/completion/tags/summary/rating | 对话框由 `_on_edit_detail` 真实创建；`_fill()` 改六字段（书名/作者/完结/标签/星级/简介） |
| 5 | MainWindow 回调 + LibraryWriter 保存 | 「预览」「保存」按钮 `clicked` 信号 → `_submit_meta_edit` → `LibraryWriter` 落库；留痕 1 条 `ok` |
| 6 | 隔离 SQLite 重读，六字段全部正确 | `reader.get_detail` 与列表行逐字段比对 title/author/completion/rating/tags/summary |
| 7 | 刷新列表，退出再重进，数据一致且持久 | `library_page.refresh()`；`_back_to_library()` 退出 → `_open_detail()` 经 UI 重进，核对详情页控件；二次退出重进后再读，修改仍在 |
| 8 | 原始 TXT 存在、字节未变；无归档 / 清洗 / 覆盖 / 云端操作 | 重读磁盘字节 / 大小 / SHA 与导入留痕一致；断言无新增版本 / 归档 / 清洗 / 上传 / 删除任务 |

## 三、本轮改动（仅复核台账 / 结果记录）

- 未新增/修改任何生产源码与测试用例；既有贯通用例在最新基线上复跑通过。
- 本批新增 5 份复核台账：本交付说明、Linux 定向结果、全量结果、Windows 未运行记录、Raw 指纹核验记录。
- 测试侧既有环境适配保持不变：`QMessageBox.warning/information` 直返（去阻塞弹窗）；`EditBookDialog.exec` 拦截为非阻塞 Accepted（去模态嵌套事件循环，规避全量 offscreen 下段错误）；信号链、对话框构造、按钮信号、`_submit_meta_edit`、`LibraryWriter` 落库均未被 mock。

## 四、范围与边界

### 4.1 已做（仅复核台账 / 结果记录）

- 既有贯通用例最新基线复跑；定向 / 全量回归记录；Raw 指纹核验；映射表 / 矩阵补本批复核指针。

### 4.2 明确未改

- 不改生产业务源码：`Writer` / `ORM` / `Gateway` / `DB schema` / `Cloud` / `PreviewService` / 导入流水线 / 对话框 / 主窗口装配均未改动。
- 不新增 ORM 列、不扩 `update_seq` 更号 schema；不开放来源平台 / 清洗标记 / 确认标记 / 云端状态编辑。
- 不连接正式数据库、正式资料目录或云端；不做归档 / 删除 / 覆盖 / 回收站清理 / 云端上传 / 迁移。
- 不重开 D8-1～D8-7、P1-B、P02-J.1、A26 R1–R8；不启动 A26 后续回填、广告 C2/C3/C4/C5、D11、E1–E4、FTS、watcher、定时任务。
- 不削弱既有授权、审计、锁、路径守卫、ZIP 安全校验与 fail-closed；缤纷 S3 继续暂停。

### 4.3 授权 / fail-closed 口径

- 隔离测试沿用既有 `isolated_test=True` 豁免形态；生产形态授权绑定未接通，继续 fail-closed。
- 未绕过授权闸门；未连正式库 / 正式资料目录 / 云端；未削弱既有审计、锁与 fail-closed 约束。

## 五、测试与证据（Linux）

- **Linux 定向**：125 passed, 0 failed（贯通用例 + 既有元数据 / 编辑闭环 + Writer 批量 / 作用域 / 预览一致性 + 导入归档 / 忽略规则 / 流水线 + D83 导入链路 + D7 F1/F2/F4）。见 `stage2d-impl_D8-7-R1-最新基线复核_Linux定向_result.txt`。
- **Linux 全量**：1687 passed, 2 skipped, 0 failed（2 skipped 为既有 Windows 专用用例；107 warnings 为既有 SQLAlchemy / zipfile 告警）。见 `stage2d-impl_D8-7-R1-最新基线复核_full_regression.txt`。
- **Windows / NTFS**：**未运行**，如实记录于 `stage2d-impl_D8-7-R1-最新基线复核_windows_未运行记录.txt`；Linux 结果不替代 Windows 验证。

## 六、边界事实（沿用 D8-7，本批未改变）

- 可编辑闭环字段：`title / author / completion / tags / summary / rating`；`chars / chapters / size / format / sync_status` 为文件 / 版本 / 云端派生，`created_at / body_cleaned / 确认 / 存疑 / 待补标记` 为身份 / 流程标记，均不可人工编辑。
- `update_seq` 更号编辑、来源平台表单、云端改名 / MOVE、正则批量改名（D10）列入后续缺口；本批未扩 schema、未伪造能力。

## 七、历史交付链（既有提交，均为 `d7a5ba5` 祖先）

- 原始贯通：`4278efe → f7aded0（业务：贯通 E2E）→ 1543723（文档/结果）→ c2cfd8f（收口笔）→ 6ef6ff2（Raw 记录）`。
- R1-R1 信号接线：`f254ca1（贯通用例改走详情页编辑信号与对话框按钮信号）` → 文档/结果收口笔链。
- 贯通复核补强：`49179d5 → 31c0764（退出/重进断言补强）→ 7c499cb（文档/结果）→ 8f356ec（Raw 记录）→ 收口笔`。
- 上述提交均已 `git merge-base --is-ancestor` 核验为 `d7a5ba5` 祖先；本批复核未改动其业务内容。
- 本批复核提交链：`d7a5ba5（复核基线 = origin/main）→ bd70560（文档/结果/矩阵指针）→ 12408b0（Raw 核验记录）→ 收口笔（本说明回填 SHA）`。
- Raw 核验：7/7 PASS（提交 `bd70560`），见 `stage2d-impl_D8-7-R1-最新基线复核_Raw指纹核验记录.md`；收口笔终版说明按收口提交 Git blob 另行核验。
