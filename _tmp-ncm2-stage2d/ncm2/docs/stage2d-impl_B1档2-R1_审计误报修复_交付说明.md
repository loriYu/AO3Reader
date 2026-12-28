# B1 档 2-R1 · 完结回写审计结果误报修复 交付说明

> 基线：`919debbb31a47da3fe0f475aa9103d6fa645fbd8`（= `origin/main`，B1 档 2 收口）。
> NCM1 固定审计基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207）。
> 性质：ChatGPT 独立复核发现的一项实质缺陷最小整改——`PendingService.confirm_completion()` 在资料不存在、未产生任何写入时，仍无条件把审计意图闭环为 SUCCESS，留下成功审计记录。本批只修这一项及其回归测试。
> 状态：停在待 ChatGPT 独立复核。未连正式库 / 正式资料目录 / 真实云端，缤纷 S3 继续暂停；生产授权挂账①未解除。

## 一、缺陷定位

- 文件：`src/ncm2/library/pending_service.py`，方法 `PendingService.confirm_completion()`。
- 原实现：会话内 `s.get(BookRow, book_id)` 返回 None 时，业务结果置 `ok=False / reason="资料不存在"`；但退出会话块后仍无条件 `_close_intent(intent_id, Outcome.SUCCESS, reason="完结状态确认完成")`。资料缺失、实际未完成任何写入，却登记了成功审计意图与成功事件。
- 既有事务异常分支已闭环 FAILED 并上抛；正常写入路径记 SUCCESS；问题仅出在「缺失资料」分支。

## 二、最小修复

1. 方法内引入 `wrote` 标志：会话块内缺失资料保持失败结果、不置 `wrote`；命中既有资料并完成字段写入后置 `wrote=True`。
2. 会话块结束后按 `wrote` 分流：`wrote=True` 才闭环 `Outcome.SUCCESS`（reason「完结状态确认完成」）；`wrote=False`（资料不存在、零写入）闭环 `Outcome.FAILED`（reason「资料不存在，未写入」）。
3. 业务失败返回口径不变：缺失资料仍返回 `ok=False / reason="资料不存在"`，不抛、不造记录。
4. 审计闭环本身失败时，`_close_intent` 按既有 fail-closed 约定返回 `pending_repair`，不谎报闭环成功；闭环异常不得被伪报为审计成功。
5. 既有正常完结回写、剩余原因重算、事务异常处理、UI 成功/失败提示口径未改；非法取值仍在打开审计意图前经 `validate_field("completion", ...)` 拒绝；审计前置闸门（审计缺失 / 意图未持久化 / STARTED 未持久化）阻断逻辑未动。

## 三、回归测试

文件：`tests/test_pending_completion_grouping_b1.py`

- 扩充 `test_confirm_completion_missing_book_reports_fail`：不存在的 book_id 返回失败；库内无新增资料记录（条数与写入前一致）；对应审计意图终态 `outcome=FAILED`、`status=recorded`；不存在 `EXEC_SUCCESS` 事件，存在一条 `EXEC_FAILURE` 事件。
- 新增 `test_confirm_completion_audit_close_exception_not_faked`：把 `audit.complete_intent` 打桩抛异常；断言业务写入真实落地（`ok=True`、行已更新为目标完结值），但 `audit_state=STATE_PENDING_REPAIR`，意图 outcome 不等于 SUCCESS，闭环异常不伪报成功。
- 既有正常回写用例补强断言：资料确实回写后审计意图 outcome 为 SUCCESS。
- 服务层 15 例 + 待整理完结贯通 E2E 1 例，定向 16 例。

测试夹具可移植性适配（提交 `27ba53c`，仅测试）：`tests/test_ui_pending_completion_e2e_b1.py` 夹具由 `write_text(BODY, encoding="utf-8")` 改为 `write_bytes(BODY.encode("utf-8"))`，消除 Windows 文本模式把 LF 翻译成 CRLF 导致的源文件字节比对失败；未改产品导入链路、断言意图与其他用例。

## 四、测试结果

### 4.1 Linux（隔离试用数据库 + 独立测试资料）

- 定向：16 passed，EXIT=0。见 `stage2d-impl_B1档2-R1_审计误报修复_Linux定向_result.txt`。
- 全量：1766 passed, 2 skipped, 107 warnings，0 failed，EXIT=0。见 `stage2d-impl_B1档2-R1_审计误报修复_full_regression.txt`。

### 4.2 Windows / NTFS（本机 KEFIRA 实跑，非提权用户态）

- 环境：Windows 11 22H2（10.0.22000，NTFS）/ PowerShell 7.6.4 / Python 3.13.16 / pytest 9.2.0 / SQLAlchemy 2.1.10 / PySide6 6.12.1 / cryptography 51.0.1 / git 2.56.1。
- 定向：16 passed，EXIT=0。见 `stage2d-impl_B1档2-R1_审计误报修复_windows_定向_result.txt`。
- 全量：14 failed, 1752 passed, 2 skipped, 107 warnings。14 例均为既有批次遗留的环境 / 跨平台测试夹具问题，不在本批 R1 改动链路内，分类见 `stage2d-impl_B1档2-R1_审计误报修复_windows_full_regression.txt`：
  - 分类 A（8 例）：软链接创建权限不足 WinError 1314，夹具 setup 阶段即失败，产品守卫尚未执行；环境非提权、未开开发者模式。
  - 分类 B（5 例）：审计 journal 目录项持久化在非提权 Windows 按既有 fail-closed 判不可用（`_fsync_dir_windows`），测试假定 journal 可靠落盘，仅在目录 fsync 受支持环境（Linux）成立。
  - 分类 C（1 例）：测试断言 URL 期望值未适配 Windows QUrl 归一化（`file:///C:/...` vs `file://C:\...`），openUrl 已被调用且返回 True；夹具期望值问题，非产品链路缺陷。
- Linux 结果不替代 Windows 验证；上述 14 例未为本批放宽任何守卫或 fail-closed 口径。

## 五、改动清单

### 5.1 源码

- `src/ncm2/library/pending_service.py`：`confirm_completion` 引入 `wrote` 分流，缺失资料闭环 FAILED、仅真实写入记 SUCCESS。

### 5.2 测试

- `tests/test_pending_completion_grouping_b1.py`：缺失书 FAILED / 无 SUCCESS 事件断言补强；闭环异常不伪报用例；正常回写 SUCCESS 断言。
- `tests/test_ui_pending_completion_e2e_b1.py`：夹具二进制写入跨平台适配（仅测试）。

### 5.3 台账 / 记录

- `docs/NCM2.0_新旧功能映射表.md` P04 行、`docs/NCM2.0_第二阶段专题覆盖矩阵.md` B1 档 2 条目补 R1 审计误报整改说明。
- Linux 定向 / 全量、Windows 定向 / 全量结果记录各一份。

### 5.4 明确未改

- 不改 Writer、ORM、Schema、Gateway、Cloud、调度器、生产授权模型；不改既有不同书免查重对逻辑；不重做 UI 与 E2E 业务链路。
- 不解除生产授权挂账①；不连正式库、正式资料目录或真实云端；缤纷 S3 不上传 / 下载 / 对账 / 删除。
- 不重开已通过的 D8、S-1、S-2、B1 档 2 批次；不启动下一批功能迁移或广告 C2。

## 六、交付链记录

- 基线 HEAD：`919debbb31a47da3fe0f475aa9103d6fa645fbd8`（= `origin/main`）。
- 源码 / 测试 / 台账提交：`c4ccfe6e9641f6d1243cc6701e02b4c5fef240d2`（父 = 基线 `919debb`）。
- E2E 夹具二进制写入提交：`27ba53ca97315c9a4776e999a20e7c9d47d5a71c`（父 = `c4ccfe6`）。
- 文档 / 结果记录提交：`003c9a860fe90fe41b8a062336b06ee1a43e837c`（父 = `27ba53c`，无业务改动）。
- Raw 指纹核验记录提交：`cfc0b9dda5e736f6771a5581683da9998269ce65`（父 = `003c9a8`）。
- Raw 指纹核验记录：`stage2d-impl_B1档2-R1_审计误报修复_Raw指纹核验记录.md`。
- 父子关系：`919debb（基线）→ c4ccfe6（源码/测试/台账）→ 27ba53c（E2E 夹具适配）→ 003c9a8（文档/记录）→ cfc0b9d（Raw 记录）→ 收口笔（本说明回填，无业务改动）`。
- 最终 HEAD 以 `git rev-parse HEAD` / `git rev-parse origin/main` 为准；本说明通过只代表 R1 审计误报整改完成，不代表 B1 档 2 整体或 NCM 2.0 可用版放行。

## 七、复核补强记录（本轮 `0393528`）

- 复核基线：`ec9d47420637c093047a75fc9d9f165c3f096124`（= `origin/main`）；本轮提交 `0393528044dd778deb74a53b2fe64c99220909b8`（父 = `ec9d474`）。
- 复核结论：`confirm_completion` 产品修复沿用 `c4ccfe6`——仅事务内确实完成写入才记 SUCCESS；资料不存在（零写入）闭环 FAILED；事务异常闭环 FAILED 并上抛；审计闭环自身失败返回 `pending_repair`，不谎报成功。本轮未改产品写回 / 备份 / 恢复 / 闸门逻辑。
- 本轮仅补强测试断言：`test_confirm_completion_transaction_failure_not_faked` 增加审计库断言——意图终态 `FAILED`、无 `EXEC_SUCCESS` 事件、存在一条 `EXEC_FAILURE` 事件、正本无部分写入。
- 回归（Linux 隔离 tmp_path）：待整理关联 51 passed（pending_service 19 / grouping_b1 15 / 完结 E2E 1 / ui_pending 15 / scan_b1 1）；全量 **1818 passed, 2 skipped, 0 failed**。记录：`stage2d-impl_B1档2-R1_审计误报复核补强_Linux定向_result.txt`、`stage2d-impl_B1档2-R1_审计误报复核补强_full_regression.txt`。
- Windows / NTFS 本轮未复测；既有 14 例平台遗留分类沿用 §4.2。
- 边界：未连正式库 / 正式资料目录 / 真实云端；缤纷 S3 暂停；生产授权挂账①未解除；未重开 D8、S-1、S-2、B1 档 1。
