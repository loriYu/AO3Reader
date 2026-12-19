# 批次 D 实施 · D3 例外授权模型与持久化 · 交付说明

> 阶段：批次 D 正式实施 · D3（例外授权模型：授权记录 / 对象明细绑定、状态机、预览与快照摘要、一次性原子消费、完整性验证、失效与撤销、重启失效、并发拒绝）。
> 设计基线：批次 D D5 最终设计稿 `stage2d_批次D设计说明.md`；上一阶段 D2.1 本地主体 `e7f4e38…`、回填 `52c38e8…`，归档 `c6b44a7…`。
> 隔离：隔离库 + `tmp_path` 测试；不连真实云盘，不写正式库与正式资料目录，不改旧版 `app/`、`dev/`。
> 状态：D3 完成，**暂停等待 ChatGPT 独立复核**；未自行宣布批次 D 通过，未进入 D4–D7。

## 1. 本轮实现范围与边界

D3 只落地授权模型与持久化（设计稿 §4 状态机、§5 持久化模型、§7.2 绑定项），**不越界** D4–D7：

- 授权记录是"授权意图与范围"的留痕与核验依据；当场执行许可（`Permit`）仍由签发器在执行前核验通过后签发，授权记录**不替代**许可凭证（§5.5）。
- M5b 执行入口要素复核归 D4；M6 任务重验 / 恢复挂钩归 D5；审计事件落库、脱敏与受控视图归 D6；UI 接线归 D6；真实云端适配器归批次 E。
- `Source.EXCEPTION` 仍是准入层可传入的意向标签；本批建立的是真实授权记录、对象明细、状态机与一次性消费机制。业务调用方**不能**仅靠传入 `Source.EXCEPTION` 获得真实云端执行权限；准入 `ALLOWED` 不等于执行许可，未经授权服务核验的例外请求在执行层必须拒绝（执行层兜底归 D4）。

### 状态机（§4.3）

`REQUESTED → PENDING_CONFIRM → ISSUED → CONSUMED`；`REJECTED / REVOKED / EXPIRED / MISMATCH` 为终态；**状态集合不含 `EXECUTED`**。占用成功只记授权侧 `CONSUMED`，不回写"授权已成功"；执行成功 / 失败 / 不确定属于任务结果态（`SUCCESS / FAILED / UNCERTAIN`），由任务记录与审计经 `grant_id`、`task_id` 关联，授权侧不产生成功态。

### 持久化表（§5.2 / §5.3 / §5.4）

- `auth_grants`：授权记录主表（模式 / 类别 / 动作 / 范围 / 来源 / 生命周期 / 目标盘 / 路径 / 状态 / 任务 ID / 签发·确认·占用时间 / 有效期 / 次数 / 预览摘要 / 参数摘要 / 快照 JSON / 签发身份 / 完整性标签 / 拒绝原因 / 创建时间）。
- `auth_grant_objects`：授权绑定对象明细（一对多，book_id / file_id / 对象哈希 / 大小 / 版本快照）。
- `security_audit_events`：审计表按 §5.4 字段**仅建表结构**；写入、脱敏、受控审计视图归 D6，本批不提供任何审计事件写入路径。

## 2. 文件清单

### 修改源码

| 路径 | 改动 | 兼容约束 |
| --- | --- | --- |
| `src/ncm2/library/orm.py` | 新增 `AuthGrantRow` / `AuthGrantObjectRow` 映射与 `GRANT_STATUS_*` / `GRANT_LIFECYCLE_ONCE` / `GRANT_TERMINAL_STATUSES` 常量；新增 `SecurityAuditEventRow` 空表映射 | 既有 books / book_files / 归档条目映射语义未改；未建 DB 级外键（沿用既有普通 String 索引口径） |
| `src/ncm2/db/database.py` | `SCHEMA_VERSION` 5 → 6；`create_all()` 经 `library.orm` 建表 | 仅隔离库 `create_all` 建表，不迁移正式库；既有建表 / 会话口径未改 |
| `src/ncm2/security/errors.py` | 新增授权错误族 `GrantError` 基类与 `GrantNotFoundError / GrantInvalidStateError / GrantConsumedError / GrantRevokedError / GrantExpiredError / GrantMismatchError / GrantScopeForbiddenError / GrantObjectLimitError / GrantObjectsEmptyError / GrantActionNotAllowedError / GrantIntegrityError` | 既有 `PermitError` 族未改；授权错误继承 `PermitError` 以纳入既有安全异常体系 |
| `src/ncm2/security/__init__.py` | 导出 `GrantService / GrantRecord / GrantObject` 与上述授权错误 | 既有导出与 M5b 构件未改 |

### 新增源码

| 路径 | 职责 |
| --- | --- |
| `src/ncm2/security/grant_service.py` | 授权服务：请求登记 → 预览固化 → 确认签发 → 只读核验 → 原子占用；失效 / 撤销 / 漂移 / 拒绝；重启恢复；完整性 HMAC；绑定要素逐项核验；并发锁；对象明细与摘要计算 |

### 新增测试

| 路径 | 覆盖 |
| --- | --- |
| `tests/test_grant_service.py` | 状态机正常路径、一次性占用与终态二次拒绝、verify 非 ISSUED 拒绝、例外硬约束、绑定要素漂移、过期 / 撤销 / 漂移 / 拒绝终态、完整性篡改 / 跨签发器、重启失效与不复用、并发至多一次成功、无 EXECUTED 态、HOME 常规通道、预览摘要随对象变化刷新 |

### 未改动（红线核对）

- `entry_point.py`、`issuer.py`、`permit.py`、`ticket.py`、`result.py`、`policy.py`、`policy_gate.py`、`context_provider.py`、`sec_context.py`：M5b / D2 / D2.1 已验收核心未改；
- `tasks/`、`library/`（除 orm 映射扩展）、`ui/`、`writer.py`、`adapter`：未改；
- 旧版 `app/`、`dev/`；正式库 `library.db`；正式资料目录；真实云端适配器。

## 3. 与 D5 设计条款对应

| 设计条款 | D3 落点 |
| --- | --- |
| §4.3 状态枚举与转移白名单 | `_ALLOWED_TRANSITIONS` 白名单；终态不可静默改写；非法转换抛 `GrantInvalidStateError`；不含 `EXECUTED` |
| §5.2 授权记录主表字段 | `AuthGrantRow` 字段与服务读写一一对应 |
| §5.3 对象明细一对多 | `AuthGrantObjectRow`；`SINGLE / SELECTED` 必须非空，`ALL` 不展开明细 |
| §4.1 例外硬约束 | OFFICE 例外仅 `SINGLE / SELECTED`；禁止 `ALL`；动作仅 `CLOUD_UPLOAD`；`SINGLE` 恰好 1 个；`SELECTED` ≤ 上限（默认 20，待拍板） |
| §7.2 完整绑定项 | `_check_bindings` 逐项核验 `task_id` / 对象集合 / 动作 / 范围 / 目标盘 / 目标路径 / `param_digest` / `preview_digest` / 对象哈希·版本·大小；任一不符抛 `GrantMismatchError` |
| §5.6.1 / §7.4 重启失效 | `recover_after_restart()`：未消费 `ISSUED` 与 `PENDING_CONFIRM` 的 ONCE 授权转 `EXPIRED`；已 `CONSUMED` 保持终态；不复用、不自动重放 |
| §5.6 进程内完整性 | 随机 32B secret + `issuer_ref`（进程内，不落库、不跨进程）；HMAC-SHA256 标签，恒定时间比对；篡改 / 跨签发器复用抛 `GrantIntegrityError` |
| §4.3 原子占用 | `consume` 在服务锁内完成"校验通过 → 置 `CONSUMED` → 写 `consumed_at` / `uses_remaining=0`"；`CONSUMED` 永久终态 |
| §5.5 授权记录不替代许可 | 服务只落授权意图 / 范围 / 占用；`Permit` 仍由签发器在执行前核验通过后签发；未接入执行入口（归 D4） |

## 4. 测试结果

### 执行命令

```
cd F:\NCM\ncm2
$env:QT_QPA_PLATFORM='offscreen'
F:\NCM\rt\venv\Scripts\python.exe -m pytest tests/test_grant_service.py -q
F:\NCM\rt\venv\Scripts\python.exe -m pytest tests/ -q
```

### 统计

- 定向（授权服务）：**40 passed**，0 failed，0 skipped。
- 全量回归：**349 passed, 1 skipped**（D2.1 基线 309 passed / 1 skipped + 净增 40；既有 1 skipped 为符号链接权限自动跳过，保持原状）。

### 原始日志

- `docs/stage2d-impl_D3_grant_service_pytest.txt`（定向 40 passed）
- `docs/stage2d-impl_D3_full_pytest.txt`（全量 349 passed / 1 skipped）

### 覆盖的场景（对应任务书 D3 验收点）

1. 正常签发链路：`REQUESTED → PENDING_CONFIRM → ISSUED`，对象明细与摘要落库。
2. 一次性占用：`CONSUMED`、`uses_remaining=0`、写 `consumed_at`；无 `EXECUTED` 态。
3. 重复消费：`CONSUMED` 后第二次占用拒绝，终态不被改写。
4. 只读核验：`verify` 未占用 `ISSUED` 通过，不扣减；非 `ISSUED`（REQUESTED / PENDING_CONFIRM）拒绝。
5. 例外越权：OFFICE 例外 `ALL` 拒绝；非上传动作拒绝；超上限拒绝；空明细拒绝；`SINGLE` 绑定 2 个拒绝。
6. 绑定漂移：对象集合 / 哈希 / 版本 / 动作 / 范围 / 目标盘 / 路径 / 参数摘要 / 预览摘要 / 任务 ID 任一不符 → `MISMATCH`。
7. 失效：过期、撤销、漂移、拒绝分别落终态；终态不可再转换。
8. 完整性：改库明细后标签不符拒绝；跨签发器（不同 secret / issuer_ref）拒绝。
9. 重启失效：未消费授权转 `EXPIRED` 且不可再消费；已消费保持 `CONSUMED` 不复用。
10. 并发重复消费：两线程并发，至多一个占用成功，另一个拒绝。
11. HOME 常规通道：HOME + DEFAULT 上传可走完签发；`ALL` 不强制对象明细。
12. 预览摘要：对象集合变化后 `preview_digest` 随之刷新，不在确认时沿用旧预览。

### 失败与处理记录

- 开发期全量回归曾暴露 `security → library` 包级循环导入（`library/writer → security.entry_point → security 包初始化 → grant_service 顶层 import library.orm`）。处理：`grant_service` 模块级移除 `from ..library import orm`，状态 / 生命周期 / 终态常量改为本地副本，ORM 行类在方法内经 `_ORM()` 延迟导入并缓存；改后定向 40 passed、全量 349 passed / 1 skipped，循环解除。
- 时区：SQLite 读回 naive datetime，经 `_as_aware()` 归一化为 UTC aware 后再比较 `expires_at`，避免 naive / aware 比较 `TypeError`。
- 核验发现过期只**只读拒绝**，不在核验事务内回写终态（避免异常回滚撤回落库状态）；显式 `expire()` / 重启恢复才落 `EXPIRED` 终态。
- 未通过修改 / 删除既有安全测试换取通过；既有 D2 / D2.1 用例全部保持通过。

## 5. 安全边界与诚实口径

- 本批授权服务为**授权层**构件；尚未接入 M5b 执行入口，接入与执行层当场复核归 D4。授权记录的存在不代表副作用已被允许执行。
- 进程内 HMAC 仅防进程内业务层自造 / 篡改授权记录；**不防御直接改库**（§5.6.3 诚实边界）。
- 密钥为进程启动随机生成、内存持有、进程结束即销毁；不落库、不进任务参数 / 日志 / 审计；重启后旧 `integrity_tag` 不做跨进程验真（与一次性授权重启失效一致）。
- 待拍板项（不得擅自当最终决策）：OFFICE 例外对象数量上限（默认建议 20）、审计留存周期、字段级脱敏清单、百度分享下载独立入口形态、模式配置存储及防篡改方案、长期授权密钥方案。未拍板前保守默认拒绝；本批 `max_exception_objects` 取默认 20 为可配置边界，非拍板终值。
- T01–T38 仍为实施阶段待落地测试；本批 40 项为 D3 授权服务单元测试，**不代表 T01–T38 已执行通过**。

## 6. 遗留与下一阶段边界

- D4：M5b 执行入口强制集成——执行前复核真实授权 / 对象 / 动作 / 范围 / 当前模式 / ro-rw 等级；对象集合核验、参数与目标路径核验、快照与摘要核验、授权原子消费、执行结果独立记录；入口为不可绕过的最终强制执行点。
- D5：M6 任务中心集成——任务创建关联授权、执行时再次核验、逐副作用重验、中途切 OFFICE 停止后续动作、部分完成结果记 SUCCESS / FAILED / UNCERTAIN、崩溃恢复不自动重放已消费授权关联任务。
- D6：模式切换与并发控制、审计事件落库与脱敏、UI 接线；D7：审计 / 异常恢复 / 完整回归与权限边界核验。

## 7. 隔离与提交

- 测试全部 `tmp_path` 隔离 SQLite；隔离库 `data_ncm2` 未被本轮写脏（184,320 B / 2026-12-19 13:15:32 未变）。
- 正式库 `library.db` 保持 919,183,360 B / 2026-12-18 15:54:33，未变。
- `git add` 限定本批 `ncm2/src/ncm2/db/database.py`、`ncm2/src/ncm2/library/orm.py`、`ncm2/src/ncm2/security/`、`ncm2/tests/test_grant_service.py` 与本批 docs；旧版 `app/`、`dev/` 与历史遗留未跟踪件不纳入。

### 提交信息（待回填）

- 本地主体提交：`<PENDING_LOCAL_SHA>`（父提交 `52c38e84a9a9ca826419b7abad7d40bf22f416bb`）。
- GitHub 归档提交：`<PENDING_ARCHIVE_SHA>`（父归档 `c6b44a7f13d75701390157bda997b07e8ebb562d`；归档目录 `_tmp-ncm2-stage2d/ncm2/`）。

> 按既有归档流程：远端归档为归档时点版本，交付说明在归档后回填本提交链 SHA；本地回填再出一个本地提交，不二次推归档。归档 blob 表中交付说明对应归档时点占位版本，回填后本地 blob 以本地提交为准。
