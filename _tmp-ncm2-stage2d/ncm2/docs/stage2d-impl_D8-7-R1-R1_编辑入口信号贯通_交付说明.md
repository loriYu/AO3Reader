# D8-7-R1-R1 · 详情页编辑入口与对话框按钮真实信号测试（接线证据补强）

> 基线：NCM2 `1eacea1892019b2db77c796bb85fade30ec18bc6`（= origin/main；D8-7-R1 已通过 ChatGPT 独立复核并冻结）。
> 性质：D8-7-R1 测试接线证据补强。D8-7 核心元数据持久化与 D8-7-R1 真实导入贯通均已通过复核，**不重做后端、不改生产业务源码、不扩大功能范围**。
> 状态：停在待 ChatGPT 最终复核。本批通过只代表 D8-7-R1-R1 关闭，不代表 NCM 2.0 整体可用、不代表历史标签已恢复、不代表正式回填已获授权；不销账挂账①，不启动 R9 / C2 / D11。

## 一、本批补什么

D8-7-R1 新增的贯通用例 `test_ui_import_meta_edit_loop.py` 已覆盖「真实 TXT 导入 → 终态 → 真实 `book_id` → 详情数据 → 对话框 → `MainWindow._submit_meta_edit` → `LibraryWriter` → SQLite 重读」，但复核指出一处接线证据缺口：原测试直接构造 `EditBookDialog`，并直接调用 `_on_preview()` / `_on_save()`，绕过了 `MainWindow` 实际装配的 `detail_page.edit_requested.connect(self._on_edit_detail)` 信号链。

本批把该用例改写为真实 Qt 信号链路：

1. 导入成功后经 `MainWindow._open_detail(book_id)` 正常打开详情；
2. 点击详情页「编辑信息」按钮，触发 `detail_page.edit_requested` 信号（测试另挂观察槽记录信号是否触发）；
3. 经 `MainWindow._on_edit_detail` 真实创建 `EditBookDialog`（断言对话框父级为 `MainWindow`、类型为 `EditBookDialog`，测试不自构）；
4. 对话框内填写六字段，经「预览」按钮 `clicked` 信号触发 `_on_preview`，再经「保存」按钮 `clicked` 信号触发 `_on_save`；
5. 真实调用 `MainWindow._submit_meta_edit` + 既有 `LibraryWriter` 落库；
6. 重新从隔离 SQLite 读取，核对六字段与列表 / 详情一致；保留原始文件字节 / 大小 / SHA256 不变与无新增归档 / 清洗 / 版本覆盖 / 云端任务的断言。

## 二、测试侧唯一的环境适配（未改生产链路）

- 本会话在 offscreen 平台复用同一 `QApplication`，全量套件下前序 UI 测试残留对象与后台调度线程叠加，进入 `QDialog.exec()` 阻塞式嵌套事件循环会触发段错误 / 中止（单用例、定向套件均通过，全量复现）。
- 为此测试侧拦截 `EditBookDialog.exec()`，使其非阻塞返回 Accepted，**不进入嵌套模态局部事件循环**。信号链、对话框构造、按钮 `clicked` 信号、`_submit_meta_edit`、`LibraryWriter` 落库链路均保持真实，未被 mock；预览 / 保存处理器仍同步真实执行，三道闸门（先预览、草稿一致、固化草稿 + 并发快照）未绕过。
- 该拦截仅作用于本用例夹具内，`monkeypatch` 用例结束即自动还原，不影响其他测试与生产形态。

## 三、范围与边界

### 3.1 已做（仅测试 + 必要测试说明 / 台账）

- 改写测试 `tests/test_ui_import_meta_edit_loop.py`（1 例隔离库 E2E，信号驱动）。
- 映射表 D13 / P02、专题矩阵 09 条目补 R1-R1 接线证据指针。
- Linux 定向 / 全量结果记录、Windows 未运行记录、本交付说明、Raw 指纹核验记录。

### 3.2 明确未改

- 不改生产业务源码：`Writer` / `ORM` / `Gateway` / `DB schema` / `Cloud` / `PreviewService` / 导入流水线 / 对话框 / 主窗口装配均未改动。
- 不新增 ORM 列、不扩 `update_seq` 更号 schema；不开放来源平台 / 清洗标记 / 确认标记 / 云端状态编辑。
- 不连接正式数据库、正式资料目录或云端；不做归档 / 删除 / 覆盖 / 回收站清理 / 云端上传 / 迁移。
- 不重开 D8-1～D8-7、P1-B、A26 R1–R8；不启动 A26 后续批次、广告 C2、D11。
- 不削弱既有授权、审计、锁与 fail-closed 约束；缤纷 S3 继续暂停。

### 3.3 授权 / fail-closed 口径

- 隔离测试装配沿用既有 `isolated_test=True` 豁免形态；生产形态授权绑定未接通，继续 fail-closed。
- 未绕过授权闸门、未接正式库 / 正式资料目录 / 云端；未削弱既有审计、锁与 fail-closed 约束。

## 四、测试与证据

### 4.1 新增 / 改写用例

| 用例 | 覆盖点 |
|---|---|
| `test_import_then_metadata_edit_loop` | 真实隔离 TXT → 既有导入链路落库取真实 `book_id` → 详情入口 → 点击编辑按钮触发 `edit_requested` → `_on_edit_detail` 真实建对话框 → 预览 / 保存按钮信号触发写回 → 重读与列表一致 → 重进仍在；原文件字节 / 指纹 / 大小未变；无新增归档 / 清洗 / 版本覆盖 / 云端任务；留痕 1 条成功。 |

### 4.2 真实测试结果（Linux）

- **Linux 定向**：50 passed（本批改写 1 例 + D8-7 / D8-7-R1 既有元数据 / 编辑 / 导入相关回归 49）。结果见 `stage2d-impl_D8-7-R1-R1_编辑入口信号贯通_Linux定向_result.txt`。
- **Linux 全量**：1642 passed, 2 skipped, 0 failed（2 skipped 为既有 Windows 专用用例，Linux 按设计跳过；107 warnings 为既有告警）。结果见 `stage2d-impl_D8-7-R1-R1_编辑入口信号贯通_full_regression.txt`。基线 D8-7-R1 全量 1642 passed，用例数不变。
- **Windows / NTFS**：**未运行**，如实记录于 `stage2d-impl_D8-7-R1-R1_编辑入口信号贯通_windows_未运行记录.txt`；Linux 结果不替代 Windows 验证。

### 4.3 边界事实（沿用 D8-7，未在本批改变）

- 可编辑闭环字段：`title / author / completion / tags / summary / rating`；`chars / chapters / size / format / sync_status` 为文件 / 版本 / 云端派生，`created_at / body_cleaned / 确认 / 存疑 / 待补标记` 为身份 / 流程标记，均不可人工编辑。
- `update_seq` 更号编辑、来源平台表单、云端改名 / MOVE、正则批量改名（D10）列入后续缺口；本批未扩 schema、未伪造能力。
- R7 674 条 L5 记录仍为 unverified，本批未标记为可信，未形成稳定身份映射接入。

## 五、交付链记录

- 基线 HEAD：`1eacea1892019b2db77c796bb85fade30ec18bc6`（= origin/main）。
- 业务提交：`f254ca1f22803ef8e3d6b5ba595d27c4115f84af`（改写信号驱动贯通测试；父 = 基线 `1eacea1`）。
- 文档 / 结果提交：`bca3678326885d7bbd1731d72408d144de3f4d13`（映射表 / 矩阵 / 结果记录 / 交付说明首版；父 = 业务提交 `f254ca1`）。
- Raw 核验记录：`e437a0448d4fd97288e763ddec6844e4e74a270f`（父 = 文档提交 `bca3678`）；收口回填 `f64ed56147a8a22232e7f2a40b2c9671f33fbab5`（父 = `ef8af17e34840a7539326d202525210557370c9b`）；记录终版 `925614e979179805926ce89aaa9823fd5df307c2`（父 = `56e053c2d1c57b7ed40ff5e3ba39a9372d6fa711`）。
- 收口笔：本提交（交付说明回填最终交付链 SHA；父 = Raw 记录终版 `925614e`）。
- 父子关系：`1eacea1 → f254ca1（业务）→ bca3678（文档/结果）→ e437a04（Raw 记录）→ ef8af17（收口笔）→ f64ed56（Raw 回填）→ 56e053c（收口笔）→ 925614e（Raw 记录终版）→ 收口笔（交付说明回填）`；最终 HEAD 以 `git rev-parse HEAD` / `git rev-parse origin/main` 为准；Raw 核验见 `stage2d-impl_D8-7-R1-R1_Raw指纹核验记录.md`。
