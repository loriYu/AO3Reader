# D8-7-R1 · 真实 TXT 导入 → 元数据编辑闭环贯通验收（复核补强）

> 基线：NCM2 `49179d5184545ac6e4c537dffbf25e1ca50dd39f`（= origin/main；P02-J.1-R1 已合入）。
> 性质：D8-7-R1 端到端贯通证据复核与断言补强。**不重做后端、不改生产业务源码、不扩大功能范围**。
> 状态：停在待 ChatGPT 最终复核。本批通过只代表 D8-7-R1 贯通验收关闭；D8-7 正式关闭以复核结论为准；不代表 NCM 2.0 整体可用、不代表历史标签已恢复、不代表正式回填已获授权；不销账 A26 挂账事项，不启动 R9 / C2 / D11。

## 一、复核背景

D8-7 既有 `test_ui_meta_edit_loop.py` 用 `seed_sample(db)` 预置资料，未真实经过 TXT 导入流程。历史 D8-7-R1 / R1-R1 已另建贯通用例 `test_ui_import_meta_edit_loop.py`，走真实导入链路与详情页信号 / 对话框按钮信号。本轮按任务书 11 点清单逐条核对该贯通用例，发现一处证据偏弱：保存后未显式「退出详情再经 UI 重进」，即直接重读服务层数据。本轮在**既有贯通用例**内补强退出 / 重进断言，不新增重复用例、不造冗余。

## 二、11 点清单核对（现状以 `tests/test_ui_import_meta_edit_loop.py` 为准）

| # | 任务书要求 | 落实位置 / 结论 |
|---:|---|---|
| 1 | 临时目录创建真实 TXT，记录原始字节 / 大小 / SHA | `paths.library` 下写真实 TXT，导入前记录 `original_bytes / original_size / original_sha` |
| 2 | 经现有真实 TXT 导入入口导入 | `window.import_page._submit_import([str(txt_path)])` → `import-books` 调度链路（`IngestService` / `build_import_handler`） |
| 3 | 不 mock ImportService、不直插 BookRow | 未 mock 导入服务；未直插 `BookRow`；落库由真实导入链路完成 |
| 4 | 从真实导入结果取真实 book_id | 任务终态后从 `result.detail.results` 取 `state=ingested` 的 `book_id` |
| 5 | 经正常详情入口打开刚导入资料 | `MainWindow._open_detail(book_id)` |
| 6 | `EditBookDialog` 修改 title/author/completion/tags/summary/rating | 对话框由 `_on_edit_detail` 真实创建，`_fill()` 改六字段 |
| 7 | MainWindow 回调 + LibraryWriter 保存 | 「预览」「保存」按钮 `clicked` 信号 → `_submit_meta_edit` → `LibraryWriter` 落库 |
| 8 | 隔离 SQLite 重读六字段全部正确 | `reader.get_detail` 六字段逐字段核对 |
| 9 | 刷新列表，列表与详情一致 | `library_page.refresh()` 后 `list_page()` 行与详情比对 |
| 10 | 退出详情再重进，修改仍在 | **本轮补强**：`_back_to_library()` 退出 → `_open_detail()` 经 UI 重进，核对详情页界面控件；二次退出重进后再读，修改仍在 |
| 11 | 原始 TXT 字节未变，无归档 / 清洗 / 覆盖 / 云端 | 重读磁盘字节、大小、SHA 与导入留痕一致；断言无新增版本 / 归档 / 清洗 / 上传 / 删除任务；写回留痕 1 条 ok |

## 三、本轮改动（仅测试 + 台账说明）

- 补强 `tests/test_ui_import_meta_edit_loop.py`：保存后先退出详情回列表，再经 UI 重新进入，核对详情页标题 / 作者 / 标签 / 简介控件已加载保存后新值；二次退出重进后复核标题 / 作者 / 完结 / 星级 / 简介仍在。
- 映射表 D13、专题矩阵 09 条目补本轮复核补强指针。
- 测试侧既有环境适配保持不变：`QMessageBox.warning/information` 直返（去阻塞弹窗）；`EditBookDialog.exec` 拦截为非阻塞 Accepted（去模态嵌套事件循环，规避全量 offscreen 下段错误）；信号链、对话框构造、按钮信号、`_submit_meta_edit`、`LibraryWriter` 落库均未被 mock。

## 四、范围与边界

### 4.1 已做（仅测试 + 必要台账 / 结果记录）

- 既有贯通用例退出 / 重进断言补强；映射表 / 矩阵验收记录更新；Linux 定向 / 全量结果记录、Windows 未运行记录、本交付说明、Raw 指纹核验记录。

### 4.2 明确未改

- 不改生产业务源码：Writer / ORM / Gateway / DB schema / Cloud / PreviewService / 导入流水线 / 对话框 / 主窗口装配均未改动。
- 不新增 ORM 列、不扩 `update_seq` 更号 schema；不开放来源平台 / 清洗标记 / 确认标记 / 云端状态编辑。
- 不连接正式数据库、正式资料目录或云端；不做归档 / 删除 / 覆盖 / 回收站清理 / 云端上传 / 迁移。
- 不重开 D8-1～D8-7、P1-B、P02-J.1、A26 R1–R8；不启动 A26 后续回填、广告 C2/C3/C4、D11、E1–E4、FTS、watcher、定时任务、产物发布、设备同步或导出。
- 不削弱既有授权、审计、锁、路径守卫、ZIP 安全校验与 fail-closed；缤纷 S3 继续暂停。

### 4.3 授权 / fail-closed 口径

- 隔离测试沿用既有 `isolated_test=True` 豁免形态；生产形态授权绑定未接通，继续 fail-closed。
- 未绕过授权闸门；未连正式库 / 正式资料目录 / 云端；未削弱既有审计、锁与 fail-closed 约束。

## 五、测试与证据（Linux）

- **Linux 定向**：151 passed, 0 failed（贯通用例 + 既有元数据 / 编辑闭环 + Writer 批量 / 作用域 + 导入归档 / 忽略规则 / 流水线 + D83 导入链路）。见 `stage2d-impl_D8-7-R1-贯通复核_Linux定向_result.txt`。
- **Linux 全量**：1658 passed, 2 skipped, 0 failed（2 skipped 为既有 Windows 专用用例；107 warnings 为既有告警）。见 `stage2d-impl_D8-7-R1-贯通复核_full_regression.txt`。用例数与基线一致，未新增用例。
- **Windows / NTFS**：**未运行**，如实记录于 `stage2d-impl_D8-7-R1-贯通复核_windows_未运行记录.txt`；Linux 结果不替代 Windows 验证。

## 六、边界事实（沿用 D8-7，本批未改变）

- 可编辑闭环字段：`title / author / completion / tags / summary / rating`；`chars / chapters / size / format / sync_status` 为文件 / 版本 / 云端派生，`created_at / body_cleaned / 确认 / 存疑 / 待补标记` 为身份 / 流程标记，均不可人工编辑。
- `update_seq` 更号编辑、来源平台表单、云端改名 / MOVE、正则批量改名（D10）列入后续缺口；本批未扩 schema、未伪造能力。
- R7 674 条 L5 记录仍为 unverified，本批未标记为可信，未形成稳定身份映射接入。

## 七、交付链记录

- 基线 HEAD：`49179d5184545ac6e4c537dffbf25e1ca50dd39f`（= origin/main）。
- 业务提交：`31c0764e19d9783d3a5b4848188211b0db2172fd`（贯通用例退出/重进断言补强；父 = 基线 `49179d5`）。
- 文档 / 结果提交：`7c499cbcfcaf51daa73798173db353b4694c831b`（映射表 / 矩阵 / 结果记录 / 交付说明首版；父 = 业务提交 `31c0764`）。
- Raw 核验记录：`8f356ec5e18bb5500717f5b49ad626726bd6d1fd`（7/7 PASS；父 = 文档提交 `7c499cb`）。
- 收口笔：本提交（交付说明回填交付链 SHA；无业务改动；父 = Raw 记录 `8f356ec`）。
- 父子关系：`49179d5 → 31c0764（业务）→ 7c499cb（文档/结果）→ 8f356ec（Raw 记录）→ 收口笔（说明回填）`。
- 最终 HEAD 以 `git rev-parse HEAD` / `git rev-parse origin/main` 为准；Raw 核验见 `stage2d-impl_D8-7-R1-贯通复核_Raw指纹核验记录.md`。
