# D8-7-R1 · 导入→元数据编辑贯通验收（补真实导入链路证据）

> 基线：NCM2 `4278efed5372ddb7df0a9b2a988af4a7d424ef20`（= origin/main；D8-7 已通过 ChatGPT 独立复核并冻结）。
> 性质：D8-7 补证据批次。D8-7 核心元数据持久化测试已通过复核，**不重做后端、不扩大功能范围**；本批唯一待补的是：既有 UI 测试用 `seed_sample(db)` 预置资料，未贯通实际 TXT 导入链路。
> 状态：停在待 ChatGPT 最终复核。本批通过只代表 D8-7-R1 关闭，不代表 NCM 2.0 整体可用、不代表历史标签已恢复、不代表正式回填已获授权；不销账挂账①，不启动 R9 / C2 / D11。

## 一、本批补什么

D8-7 既有 UI 用例（`test_ui_meta_edit_loop.py`）以 `seed_sample` 预置资料；服务层 / UI 落库链路虽已闭环，但缺少一条「**真实 TXT 经既有导入链路落库 → 取得真实 `book_id` → 详情入口 → 编辑保存 → 重读一致**」的端到贯通证据。

本批新增 1 例隔离环境 E2E，全程走既有真实业务入口，不 mock `ImportService`、不直接向数据库插入 `BookRow` 冒充导入：

1. pytest 临时目录内创建一份真实 TXT 测试资料，记录原始字节 / 大小 / SHA256。
2. 经既有 `import-books` 调度链路（`IngestService` + `build_import_handler`）受理落库，不绕调度器 / handler。
3. 从真实导入终态结果取 `state=ingested` 条目的真实 `book_id`。
4. 经既有详情入口 `MainWindow._open_detail(book_id)` 打开资料。
5. 既有 `EditBookDialog` 修改 `title / author / completion / tags / summary / rating` 六字段。
6. 经既有 `MainWindow._submit_meta_edit` 回调 + `LibraryWriter` 保存。
7. 重新从隔离 SQLite 读取，六字段与列表行一致；退出详情再读一次，修改仍在。
8. 原始导入文件仍存在，字节 / SHA256 / 大小与导入留痕一致；未触发归档、清洗、版本覆盖或云端任务。

## 二、范围与边界

### 2.1 已做（仅测试 + 必要测试说明 / 台账）

- 新增测试 `tests/test_ui_import_meta_edit_loop.py`（1 例隔离库 E2E）。
- 映射表 D13 / P02、专题矩阵 09 条目补本批贯通证据指针。
- Linux 定向 / 全量结果记录、Windows 未运行记录、本交付说明、Raw 指纹核验记录。

### 2.2 明确未改

- 不改生产业务源码：`Writer` / `ORM` / `Gateway` / `DB schema` / `Cloud` / `PreviewService` / 导入流水线 / 对话框 / 主窗口装配均未改动。
- 不新增 ORM 列、不扩 `update_seq` 更号 schema；不开放来源平台 / 清洗标记 / 确认标记 / 云端状态编辑。
- 不连接正式数据库、正式资料目录或云端；不做归档 / 删除 / 覆盖 / 回收站清理 / 云端上传 / 迁移。
- 不重开 D8-1～D8-7、P1-B、A26 R1–R8；不启动 A26 后续批次、广告 C2、D11。
- 本地优先、离线优先；不增加自动云同步；缤纷 S3 继续暂停。

### 2.3 授权 / fail-closed 口径

- 隔离测试装配沿用既有 `isolated_test=True` 豁免形态；生产形态授权绑定未接通，继续 fail-closed。
- 导入 handler 生产可信绑定受挂账①阻断；本批不绕过授权闸门、不接正式库 / 正式资料目录 / 云端。
- 未削弱既有审计、锁与 fail-closed 约束。

## 三、测试与证据

### 3.1 新增用例

| 用例 | 覆盖点 |
|---|---|
| `test_import_then_metadata_edit_loop` | 真实隔离 TXT → 既有导入链路落库取真实 `book_id` → 详情入口 → 六字段编辑 → 主窗口回调 + Writer 保存 → 重读与列表一致 → 重进仍在；原文件字节 / 指纹 / 大小未变；无新增归档 / 清洗 / 版本覆盖 / 云端任务；留痕 1 条成功。 |

### 3.2 真实测试结果（Linux）

- **Linux 定向**：50 passed（本批新增 1 + D8-7 既有元数据 / 编辑 / 导入相关回归 49）。结果见 `stage2d-impl_D8-7-R1_导入编辑贯通_Linux定向_result.txt`。
- **Linux 全量**：1642 passed, 2 skipped, 0 failed（2 skipped 为既有 Windows 专用用例，Linux 按设计跳过；107 warnings 为既有告警）。结果见 `stage2d-impl_D8-7-R1_导入编辑贯通_full_regression.txt`。基线 D8-7 全量 1641 passed，本批 +1 例。
- **Windows / NTFS**：**未运行**，如实记录于 `stage2d-impl_D8-7-R1_导入编辑贯通_windows_未运行记录.txt`；Linux 结果不替代 Windows 验证。

### 3.3 边界事实（沿用 D8-7，未在本批改变）

- 可编辑闭环字段：`title / author / completion / tags / summary / rating`；`chars / chapters / size / format / sync_status` 为文件 / 版本 / 云端派生，`created_at / body_cleaned / 确认 / 存疑 / 待补标记` 为身份 / 流程标记，均不可人工编辑。
- `update_seq` 更号编辑、来源平台表单、云端改名 / MOVE、正则批量改名（D10）列入后续缺口；本批未扩 schema、未伪造能力。
- R7 674 条 L5 记录仍为 unverified，本批未标记为可信，未形成稳定身份映射接入。

## 四、交付链记录

- 基线 HEAD：`4278efed5372ddb7df0a9b2a988af4a7d424ef20`（= origin/main）。
- 业务提交：`f7aded060a212460b8aea699964277440bb327f8`（新增贯通测试；父 = 基线 `4278efe`）。
- 文档 / 结果提交：`1543723040308e2b26a18511f5a022e91c0638c1`（映射表 / 矩阵 / 结果记录 / 本交付说明；父 = 业务提交 `f7aded0`）。
- 收口笔：`c2cfd8f4ae69b296e2dc5a70dcf75d064636e100`（交付链 SHA 回填；父 = 文档提交 `1543723`）；Raw 核验记录 `6ef6ff2afc26ba1f37e8eff7919ac5026f8b8a96`（父 = 收口笔 `c2cfd8f`）。
- 父子关系：`4278efe → f7aded0（业务）→ 1543723（文档/结果）→ c2cfd8f（收口笔）→ 6ef6ff2（Raw 记录）`；最终 HEAD 以 `git rev-parse HEAD` / `git rev-parse origin/main` 为准；Raw 核验见 `stage2d-impl_D8-7-R1_Raw指纹核验记录.md`。
