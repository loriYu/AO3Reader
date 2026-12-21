# NCM 2.0 · D6-C 编码进展记录（待独立复核，未交付验收）

> 状态：**D6-C 首轮编码 + 本轮定向收口（确认闸门按 HOME 模式收窄）完成，待 ChatGPT
> 独立复核**。本记录不代表 D6-C 实现验收通过；在独立代码 / 测试验收前，不进入
> D6-D 编码与测试。设计基线为 R4 修订稿 §5.2 / §5.3 / §5.4 / §5.5 / §8.4；
> D6-B 已由 ChatGPT 正式批准。
>
> 本轮定向收口（第八节）：复核指出首轮闸门只判动作、不判模式，导致 OFFICE 下
> `LOCAL_DESTRUCTIVE` 也被索要 HOME 确认凭证，属自行扩大受控集合。本轮把确认闸门
> 收窄为「HOME 模式 + 高风险动作」双条件；生产仅改 `entry_point.py` / `policy.py`
> 判定与注释，不改 `ConfirmService`、不改数据库条件更新、不改 D5 授权模型、不改
> D6-A / D6-B 已通过实现。
>
> 红线遵守：不接真实云盘、不写正式库、不触碰缤纷云；不执行正式迁移 / 上传 / 删除 /
> 覆盖；不改 D5 ONCE / max_uses=1 与整批授权消费模型；不重做 D5 授权模型；不修改
> D6-A / D6-B 已通过实现；不提前实现 D6-D 的 UI 三态接线；不新增阶段、不加设计轮次。

## 一、本轮改动文件清单

| 文件 | 性质 | 说明 |
| --- | --- | --- |
| `src/ncm2/security/policy.py` | 增量修改 | 新增 `HIGH_RISK_ACTIONS` 与 `is_high_risk_action()` 高风险不可逆动作集合 |
| `src/ncm2/security/errors.py` | 增量修改 | 新增确认凭证错误族 `ConfirmError(PermitError)` 及 5 个子类 |
| `src/ncm2/security/orm.py` | 增量修改 | 新增 `ConfirmCredentialRow`（表 `confirm_credentials`）与 ISSUED / CONSUMED 状态常量 |
| `src/ncm2/db/database.py` | 增量修改 | `SCHEMA_VERSION` 7 → 8（新增确认凭证表） |
| `src/ncm2/security/confirm_service.py` | 新增模块 | `ConfirmService` + 不可变快照 `ConfirmCredential`：签发 / 核验 / 一次性原子消费 / 留痕 |
| `src/ncm2/security/entry_point.py` | 增量修改 | 单对象与批次两条路径在资格登记临界区内接入确认闸门；`execute` / `begin_batch` 加 `confirm` 入参 |
| `src/ncm2/security/__init__.py` | 增量修改 | 导出确认服务 / 凭证 / 错误族 / 高风险集合与判定函数 |
| `tests/test_d6_c_confirm.py` | 新增 | D6-C 独立专项测试（21 用例，生产形态全链路 fixture，隔离临时库） |
| `tests/test_d4_grant_entry.py` | 配套修改 | `wired` fixture 装配 `ConfirmService`（复用同一 `AuditService` 实例）；唯一走 LOCAL_DESTRUCTIVE 的失败用例补传确认凭证 |
| `tests/test_schema_migration.py` | 配套修改 | `D6_TABLES` 纳入 `confirm_credentials`，迁移幂等 / 建表断言覆盖新表 |

未改动：`grant_service.py`（D5 授权模型）、`mode_registry.py`（D6-B 版本栅栏）、
`audit_service.py`（D6-A 审计落库）；D6-A / D6-B 既有持久化、阻断、并发线性化逻辑零改动。

### 1.1 本轮定向收口改动（闸门按 HOME 收窄，未提交前基线 `184f99b`）

| 文件 | 性质 | 说明 |
| --- | --- | --- |
| `src/ncm2/security/entry_point.py` | 增量修改 | `_is_high_risk` 加模式维度（`(mode, binding)` 双条件：HOME + 高风险动作）；新增 `_is_home_mode()` 归一化枚举 / 字符串；`execute` 闸门传 `ctx_mode`，`begin_batch` 提前解析快照并传 `snap.mode` |
| `src/ncm2/security/policy.py` | 注释澄清 | `HIGH_RISK_ACTIONS` 动作集合取值不变（仍 `CLOUD_DELETE` + `LOCAL_DESTRUCTIVE`）；注释明确集合承载「动作」维度，模式维度由入口结合上下文快照判定 |
| `tests/test_d6_c_confirm.py` | 增量修改 | `_grant()` 辅助加 `mode` 参数；新增模式边界 3 用例（判定表 / OFFICE 不要求凭证 / 切换后凭证不跨模式复用）；判定表补 R4 §2.3 矩阵四格断言 |

| 文件 | sha256 前 12 | 字节 | 说明 |
| --- | --- | --- | --- |
| `src/ncm2/security/entry_point.py` | `00d219814bc5` | 52612 | 闸门模式维度判定 |
| `src/ncm2/security/policy.py` | `cad535b7d449` | 10595 | 集合注释澄清（动作集合未变） |
| `tests/test_d6_c_confirm.py` | `8475d386c1d6` | 31620 | 24 用例专项测试（首轮 21 + 本轮 3） |

| 文件 | sha256 前 12 | 字节 | 说明 |
| --- | --- | --- | --- |
| `src/ncm2/security/confirm_service.py` | `cd25a27e3871` | 16082 | 新增确认服务 / 凭证快照 |
| `src/ncm2/security/entry_point.py` | `41d139de61e5` | 51499 | 单对象 / 批次确认闸门接线 |
| `src/ncm2/security/policy.py` | `f427a135e08c` | 10184 | 高风险动作集合 |
| `src/ncm2/security/errors.py` | `7949cf846c08` | 4993 | 确认凭证错误族 |
| `src/ncm2/library/orm.py` | `b35a4c5d7215` | 17008 | `ConfirmCredentialRow` |
| `src/ncm2/db/database.py` | `00d78d7dae53` | 3994 | schema 7→8 |
| `src/ncm2/security/__init__.py` | `809e8f8ff89e` | 3998 | 导出 |
| `tests/test_d6_c_confirm.py` | `76b4625277b0` | 27219 | 21 用例专项测试 |
| `tests/test_d4_grant_entry.py` | `0451934b0d14` | 19372 | fixture 配套装配 |
| `tests/test_schema_migration.py` | `1f88e6a51d02` | 9491 | 迁移表清单纳入新表 |

## 二、确认凭证生命周期与消费边界（R4 §5.2 / §5.3 / §5.5 / §8.4）

### 2.1 不凭枚举值认定确认（§5.1）

调用方传入 `Source.CONFIRMED` 枚举值**不构成已确认**。确认状态以受信任 `ConfirmService`
生成、入库留痕的一次性凭证为准，执行入口重新核验。准入闸门 `PolicyGate.decide` 对
RESTRICTED 受控动作仍返回受控不放行，本轮不放宽闸门判定；确认通道落在执行入口层，
UI 三态接线归 D6-D。

### 2.2 凭证绑定要素（`ConfirmCredential` / `ConfirmCredentialRow`）

凭证签发时绑定：`credential_id`（服务内 `uuid4().hex` 唯一标识）、`task_id`、`grant_id`、
`action`、`scope_kind`、`object_digest`（对象集合摘要）、`preview_digest`、`target_drive`、
`target_path`、`confirmed_at`、`expires_at`、一次性状态 `status` / `uses_remaining=1`、
`issuer_ref`、`integrity_tag`。对象摘要口径与授权服务一致：`book_id|file_id|object_hash|
size|version_snapshot` 排序后以 `\u001f` 拼接，`sha256` 归一。

- 非高风险动作不在此通道签发；对象集合为空 / 范围非法 → 拒绝签发。
- 凭证不替代执行层当场授权核验：确认占用与授权占用分别记账、分别核验（§5.5）。

### 2.3 签发、完整性签名与留痕（`issue`，confirm_service.py L139）

1. 解析动作 / 范围枚举，校验动作属高风险集合、范围合法、对象非空；
2. 计算对象摘要，落 `ConfirmCredentialRow`（ISSUED / uses_remaining=1）；
3. `integrity_tag` 由既有 `compute_tag`（HMAC-SHA256，进程内 32B 密钥 + `issuer_id`）
   对绑定要素载荷计算；载荷含 `status` / `uses_remaining` / 时间戳；
4. 审计写入 `EXCEPTION_CONFIRM` 事件（授权 / 任务 / 对象摘要 / 预览摘要 / 目标 / 结果）；
   审计失败不阻断凭证签发（审计两维分离，R4 §3.3）。

### 2.4 核验 + 一次性原子消费（`verify_and_consume`，confirm_service.py L213）

核验顺序（任一不符 fail-closed 抛对应错误，事务回滚、不留半消费状态）：

1. 凭证非空；入库存在；
2. **签发身份**：`issuer_ref` 与当前服务 `issuer_id` 一致 → 防跨签发器复用；
3. **完整性**：`compare_digest` 重算 `integrity_tag` 与行内标签一致 → 防自造 / 防字段篡改；
4. **状态 / 过期**：未消费、`uses_remaining > 0`、状态合法、未过 `expires_at`；
5. **绑定逐项比对**：任务 / 授权 / 操作类型 / 范围 / 目标云盘 / 目标路径 / 预览摘要 /
   对象集合摘要，任一不符拒绝；不跨任务、跨授权、跨对象、跨范围、跨目标、不随预览漂移复用；
6. **条件更新原子占用**：`UPDATE ... WHERE credential_id=? AND status='issued' AND
   uses_remaining>0`，置 CONSUMED / uses_remaining=0；`rowcount != 1` 判定并发竞争或
   已被消费，抛 `ConfirmConsumedError`。并发正确性以数据库条件更新 + 影响行数为准，
   不只依赖进程内 RLock。

### 2.5 执行入口接线边界（entry_point.py）

- 单对象 `execute`：在 `self._mode_lock` 临界区内、模式版本核对通过之后、
  `_reverify_consume_grant` 授权占用之前，接入确认闸门；确认失败记录 PERMISSION_DENIED、
  关闭审计意图为 DENIED，返回拒绝结果，不进入授权占用 / 许可消费 / STARTED 登记 / `_dispatch`。
- 批次 `begin_batch`：在 `self._lock` 临界区内、整批授权占用之前接入整批一次性确认核验；
  `execute_in_batch` 逐对象不再要求、也不允许重复消费凭证（与整批授权占用模型一致）。
- 未装配确认服务且动作属高风险集合 → fail-closed 拒绝；低风险常规写路径不要求凭证。
- 确认消费与后续执行资格登记在同一临界区内、先于授权占用；确认失败 / 凭证不匹配 / 已消费 /
  重复提交均零业务副作用。确认消费成功后若 STARTED 登记失败，阻断分发；已消费的授权与
  凭证不回滚 D5 ONCE / max_uses=1 契约（测试 `test_confirm_consumed_then_started_failure_blocks`）。

## 三、关键函数与调用链位置

| 层 | 位置 | 职责 |
| --- | --- | --- |
| 动作集合 | `policy.py` `HIGH_RISK_ACTIONS` / `is_high_risk_action()` | 高风险不可逆动作判定（`CLOUD_DELETE`、`LOCAL_DESTRUCTIVE`） |
| 错误族 | `errors.py` L147 `ConfirmError`；L150 `ConfirmMissingError` / L153 `ConfirmMismatchError` / L156 `ConfirmConsumedError` / L159 `ConfirmExpiredError` / L162 `ConfirmTamperedError` | 凭证缺失 / 绑定不符 / 已消费 / 过期 / 篡改 |
| ORM | `orm.py` `ConfirmCredentialRow`（`confirm_credentials`） | 凭证持久化行模型 |
| 签发 | `confirm_service.py` `ConfirmService.issue()` L139 | 要素校验 + 落行 + HMAC 标签 + 审计留痕 |
| 核验消费 | `confirm_service.py` `ConfirmService.verify_and_consume()` L213 | 身份 / 完整性 / 状态 / 过期 / 绑定比对 + 条件更新原子占用 |
| 只读查询 | `confirm_service.py` `ConfirmService.get()` L357 | 凭证快照只读（核验 / 测试留痕） |
| 高风险判定 | `entry_point.py` `_is_high_risk()`（`# ---- 内部 ----` 段） | 绑定动作是否属高风险集合 |
| 闸门辅助 | `entry_point.py` `_verify_confirm()` | 服务未装配 / 凭证缺失 / 核验消费异常 → 拒绝结果；通过返回 `None` |
| 单对象闸门 | `entry_point.py` `execute()` 临界区（版本核对后、授权占用前） | 确认核验消费，失败阻断 |
| 批次闸门 | `entry_point.py` `begin_batch()` 临界区（整批授权占用前） | 整批一次性确认核验消费 |

调用链（单对象）：`execute` → 模式版本核对 → **`_verify_confirm`（确认核验 + 一次性消费）**
→ `_reverify_consume_grant`（授权只读核验 + 原子占用）→ 许可消费 → STARTED 持久化登记 →
锁外 `_dispatch`。批次：`begin_batch` → **`_verify_confirm`（整批确认消费）** →
整批授权原子占用 → 返回受控上下文；`execute_in_batch` 逐对象走既有批次执行链。

## 四、专项测试覆盖（`tests/test_d6_c_confirm.py`，24 用例：首轮 21 + 本轮 3）

fixture `env` 为生产形态全链路：真实 `Database`（隔离临时库）+ `GrantService` +
`AuditService` + `ConfirmService` + `ModeRegistry`（HOME / rw / available）桥接
`SecurityContext` + `ProtectedOperationEntry`；授权链走真实
`submit_request → finalize_preview → confirm`，不 Mock 授权记录。

| 分组 | 用例 | 覆盖要点 |
| --- | --- | --- |
| 未确认零副作用 | `test_delete_without_confirm_denied_no_side_effect` | 删除形态无凭证拒绝，文件保留，授权仍 ISSUED |
| 未确认零副作用 | `test_overwrite_without_confirm_denied_no_side_effect` | 覆盖替换形态无凭证拒绝，旧内容未变 |
| 未确认零副作用 | `test_archive_replace_without_confirm_denied_no_side_effect` | 归档安全替换形态无凭证拒绝，旧副本保留 |
| 持凭证成功 | `test_confirmed_delete_succeeds_once` | 删除成功；授权 CONSUMED、凭证 CONSUMED、`EXCEPTION_CONFIRM` 落审计 |
| 持凭证成功 | `test_confirmed_overwrite_succeeds` | 覆盖替换成功；授权 / 凭证各占用一次 |
| 绑定不符 | `test_confirm_action_mismatch_denied` | 凭证动作与绑定动作不符 |
| 绑定不符 | `test_confirm_object_mismatch_denied` | 对象集合摘要不符 |
| 绑定不符 | `test_confirm_scope_mismatch_denied` | 授权范围不符 |
| 绑定不符 | `test_confirm_task_mismatch_denied` | 任务不符（跨任务复用拒绝） |
| 绑定不符 | `test_confirm_target_mismatch_denied` | 目标云盘 / 路径不符 |
| 绑定不符 | `test_confirm_preview_digest_drift_denied` | 预览摘要漂移，确认不随预览漂移复用 |
| 绑定不符 | `test_confirm_grant_mismatch_denied` | 授权不符（跨授权复用，服务级直测凭证绑定分支） |
| 生命周期 | `test_confirm_expired_denied` | 过期凭证拒绝 |
| 生命周期 | `test_confirm_foreign_issuer_denied` | 跨签发器伪造身份拒绝 |
| 生命周期 | `test_confirm_tampered_tag_denied` | 标签 / 字段篡改拒绝 |
| 生命周期 | `test_confirm_reuse_after_consume_denied` | 消费后再次提交拒绝，无第二次副作用 |
| 并发防重放 | `test_concurrent_same_confirm_only_one_wins` | 两线程 Barrier 并发同一凭证，恰好一次 SUCCESS、一次 DENIED，副作用只一次 |
| 失败边界 | `test_confirm_consumed_then_started_failure_blocks` | 确认 / 授权已消费后 STARTED 登记失败 → FAILED 阻断、文件未删；已消费不回滚 |
| 低风险不误伤 | `test_low_risk_local_write_does_not_require_confirm` | `LOCAL_WRITE` 可逆写不要求凭证，无凭证成功 |
| 批次 | `test_batch_without_confirm_denied` | 高风险批次无凭证整批 `begin_batch` 拒绝，授权 ISSUED |
| 批次 | `test_batch_confirmed_consumed_once_no_repeat_per_object` | 持凭证整批消费一次；逐对象不重复消费；上下文归属 / 动作一致 |
| 模式边界（本轮） | `test_high_risk_mode_action_matrix` | 判定表：仅 HOME + 高风险动作进闸门；OFFICE / 未知模式不扩大 CONFIRMED 要求；表内锁定 §2.3 矩阵四格取值 |
| 模式边界（本轮） | `test_office_local_destructive_does_not_require_confirm` | OFFICE 下 `LOCAL_DESTRUCTIVE` 不被确认闸门索要凭证（拒绝原因不含「确认凭证」）；矩阵 RESTRICTED 不放行归准入闸门层 |
| 模式边界（本轮） | `test_confirm_issued_before_switch_not_reused_after_switch` | HOME 签发凭证切 OFFICE 后不被跨模式消费，仍 ISSUED / 剩余 1 次；凭证维度闭环，不替代授权模式快照重验（见挂账） |

测试均检查真实执行入口与副作用计数（目标文件存在 / 内容、授权与凭证状态、审计事件），
不只测确认服务返回值。线程异常经 `errors` 列表传回主线程并断言为空；等待设显式 timeout。

## 五、归档 Linux 复测（隔离临时库 / 隔离 journal，Python 3.12.11 / pytest 9.2.0）

| 批次 | 范围 | 结果 | 归档日志 |
| --- | --- | --- | --- |
| D6-C 定向 | `test_d6_c_confirm.py`（21 用例） | 21 passed | `docs/stage2d-impl_D6-C_directed_result.txt` |
| D4/D5/D6 相关回归 | D4 入口 / D5 链路 / D5-R2 批次 / 空变更 / 并发 / D6 审计链 / 审计服务 / 入口闸门 / 模式切换 / 版本 / 拒绝审计 / D6-C 专项 / 迁移 | 149 passed | `docs/stage2d-impl_D6-C_thread_result.txt` |
| 全量非 UI 回归 | `tests/` 排除三 UI 文件与 Qt 三路径链 | 525 passed | `docs/stage2d-impl_D6-C_base_result.txt` |
| Qt 三路径链（单独进程） | `test_d5_three_paths_chain.py` | 19 passed | `docs/stage2d-impl_D6-C_qt3paths_result.txt` |
| UI 三文件（单独进程） | `test_ui_app.py` / `test_ui_b5.py` / `test_ui_preview_consistency.py` | 8 + 5 + 12 = 25 passed | `docs/stage2d-impl_D6-C_ui_app_result.txt` / `..._ui_b5_result.txt` / `..._ui_preview_result.txt` |

### 5.1 本轮定向收口复测（闸门 HOME 收窄后，隔离临时库 / 隔离 journal）

| 批次 | 范围 | 结果 | 归档日志 |
| --- | --- | --- | --- |
| D6-C 定向 | `test_d6_c_confirm.py`（24 用例） | 24 passed | `docs/stage2d-impl_D6-C_gate收窄_directed_result.txt` |
| D4/D5/D6 相关回归 | D4 入口 / D5 链路 / D5-R2 批次 / 空变更 / 并发 / D6 审计链 / 审计服务 / 入口闸门 / 模式切换 / 版本 / 拒绝审计 / D6-C 专项 / 迁移 | 152 passed | `docs/stage2d-impl_D6-C_gate收窄_thread_result.txt` |
| 全量非 UI 回归 | `tests/` 排除三 UI 文件与 Qt 三路径链 | 528 passed | `docs/stage2d-impl_D6-C_gate收窄_base_result.txt` |
| Qt 三路径链（单独进程） | `test_d5_three_paths_chain.py` | 19 passed | `docs/stage2d-impl_D6-C_gate收窄_qt3paths_result.txt` |
| UI 三文件（单独进程） | `test_ui_app.py` / `test_ui_b5.py` / `test_ui_preview_consistency.py` | 8 + 5 + 12 = 25 passed | `docs/stage2d-impl_D6-C_gate收窄_ui_app_result.txt` / `..._ui_b5_result.txt` / `..._ui_preview_consistency_result.txt` |

> Qt / UI 与非 UI 分进程执行，未混跑；本地 Windows 平台 journal 落盘 EPERM 为已知基线
> （见 D5 挂账项 7 既有说明），归档 Linux 环境全量 528 全绿。

## 六、提交归档

**首轮（已推送 origin/main）**

- 源码 / 测试 commit SHA：`0f9857279d28d2502d810686fb085afb22d1bf34`（父 `6e95d91818ace4aaf08c455e8ec0117c8989030f`，D6-B 最终台账）。
- 台账 / 日志 commit SHA：`184f99ba222565f449f3d57891f12ce03d0027e2`（父 `0f98572…`）。

**本轮定向收口（待提交，父提交 `184f99b…`）**

- 源码 / 测试 commit SHA：`d82a81ee29eb105eac9af092d2172d40c2bd1f19`（`entry_point.py` / `policy.py` / `test_d6_c_confirm.py`）。
- 台账 / 日志 commit SHA：本提交（台账文档 + `gate收窄_*` 分组复测日志），见 git log。
- 父提交 SHA：`184f99ba222565f449f3d57891f12ce03d0027e2`（首轮 D6-C 台账）。
- 归档分支：`main`。生产源码 SHA 以本轮提交为准，未改动 D5 / D6-A / D6-B 既有文件。

## 七、R4 模式矩阵逐项对照与本轮收口（定向核对）

### 7.1 R4 原文依据

- R4 修订稿 §1-C（L19）：「**HOME** 下云端删除 / 批量清理 / 覆盖：闸门通过外另需可信确认
  凭证；未确认不执行」；确认来源接通既有 `Source.CONFIRMED`。
- R4 §5.4（L218）标题即「**HOME** 高风险动作集合（对齐 T22）」；§8.4 第 1 条（L343）：
  「**HOME** 高风险动作未持有效凭证 → 拒绝 / 受控，不执行、零副作用」。
- 批次 D 设计说明 §2.3（L122–136）模式 × 动作矩阵：二次确认通道语境为 HOME 下
  `CLOUD_DELETE`（居家集中执行 + 高风险二次确认）；§2.3 末注「高风险动作另需明确确认」
  承接 HOME 语境。
- R4 L380：「不自行扩大受控动作集合」；高风险动作集合以默认矩阵与 §5.4 对齐。

### 7.2 模式 × 动作矩阵四格（`policy.matrix_status`，测试判定表锁定取值）

| 动作 | OFFICE 默认 | HOME 默认 | 确认闸门（本轮收口后） |
| --- | --- | --- | --- |
| `LOCAL_DESTRUCTIVE` | RESTRICTED（受限允许，准入层不放行） | ALLOWED（允许） | 仅 HOME 下进确认闸门；OFFICE 不索要 CONFIRMED 凭证 |
| `CLOUD_DELETE` | DENIED（无入口） | RESTRICTED（居家集中执行 + 二次确认） | 仅 HOME 下进确认闸门；OFFICE 无入口，不索要凭证 |
| `LOCAL_WRITE`（低风险可逆写） | ALLOWED | ALLOWED | 不在高风险集合，不要求确认凭证 |

### 7.3 修正前后行为对照

| 场景 | 首轮（收口前） | 本轮（收口后） | 依据 |
| --- | --- | --- | --- |
| HOME + `CLOUD_DELETE` | 进确认闸门，须持有效一次性凭证 | 不变：进确认闸门，须持凭证 | R4 §5.4 / §8.4 |
| HOME + `LOCAL_DESTRUCTIVE` | 进确认闸门 | 不变：进确认闸门 | §2.3 HOME 允许 + 高风险集合 |
| OFFICE + `LOCAL_DESTRUCTIVE` | **被确认闸门索要 CONFIRMED 凭证**（越界扩大受控集合） | 不进确认闸门，不索要凭证；RESTRICTED 不放行由准入闸门 `PolicyGate` 判定 | R4 L380 不扩大集合；§2.3 矩阵 |
| OFFICE + `CLOUD_DELETE` | 被确认闸门索要凭证 | 不进确认闸门；DENIED 无入口由准入闸门兜底 | §2.3 矩阵 |
| 未知 / 空模式 | 按动作落入闸门 | 保守不进确认闸门（放行与否由既有授权 / 矩阵核验兜底） | 不自行扩大 |

### 7.4 分层口径（避免跨层误读）

- **准入闸门层**（`PolicyGate.decide` / `policy.matrix_status`）：按模式 × 动作判定
  ALLOWED / RESTRICTED / DENIED；RESTRICTED 不放行、DENIED 无入口。既有 `test_policy_gate.py`
  覆盖 OFFICE 上传 / 云端下载 / 云端删除等拒绝格。
- **执行入口层**（`ProtectedOperationEntry`）：做授权 / 许可 / 版本 / 确认凭证核验，不重复
  跑准入矩阵判定。本轮收口只调整确认闸门的模式维度，不把矩阵判定下沉进执行入口。
- **确认凭证通道**（`ConfirmService`）：仅在 HOME 高风险动作的执行入口临界区内核验消费；
  不成为全局 / 长期 / 跨任务授权，不替代 D5 授权占用。

### 7.5 本轮未改动的既有边界（核对确认）

HMAC 完整性校验；任务 / 授权 / 动作 / 范围 / 对象摘要 / 预览摘要 / 目标绑定；数据库条件
更新原子消费；并发重放至多一次成功；确认失败零副作用；D5 ONCE / max_uses=1 与整批授权
消费模型未回滚；D6-A 审计门禁、D6-B 版本栅栏未回归。远端适配器尚未开放，未接真实云盘、
未构造真实远端副作用测试（延续挂账）。

## 八、未解决问题与挂账

延续 D5 / D6-A / D6-B 十项挂账全部保留，不自动销账；本轮新增 / 延续边界如下：

1. **远端高风险动作适配器未开放**：`CLOUD_DELETE` / `CLOUD_UPLOAD` 等在 `ACTION_TO_KIND`
   映射 `None`，远端适配器本批未开放；专项测试以本地 `DESTRUCTIVE` 三形态（删除 / 覆盖
   替换 / 归档安全替换）验证确认机制，云端删除 / 云端覆盖的真实远端副作用链路待远端适配器
   开放后补端到端用例。
2. **批次 DESTRUCTIVE 文件副作用边界**：批次对象为 book_id 集合，文件路径由 handler 决定；
   本轮批次高风险测试覆盖到 `begin_batch` 闸门 + 整批一次性确认消费 + 上下文归属，逐对象
   DESTRUCTIVE 文件副作用未强行构造。
3. **悬挂 issued 凭证主动回收**：未消费凭证跨进程 / 重启后的失效回收延续挂账（同授权悬挂
   回收挂账项 5）；本轮不实现跨进程分布式并发。
4. **`preview_digest` 未按重建对象重算**：延续既有挂账项 6。
5. **Qt/PySide6 混跑 EXIT=3**：延续挂账项 7，根因未查明，继续分进程执行。
6. **执行层未比对授权 `mode_snapshot` 与当前上下文模式**：`GrantService.verify` 只读核验
   任务 / 对象 / 动作 / 范围 / 目标 / 摘要，不接收也不比对授权记录签发时的模式快照；事前
   模式切换后旧授权在执行层可沿用。探测实测：HOME 签发授权 + 凭证 → 切 OFFICE →
   `execute` 走到 SUCCESS。该一致性重验属既有 D5 授权核验 / D6-B 版本栅栏边界，本轮按
   范围不补（避免越界改 D5 授权模型或串 D6-B 职责）；切换用例只断言确认凭证未跨模式消费，
   不对授权占用状态 / 副作用做断言。是否在后续阶段收口，待复核方裁定。
7. 本轮未连接真实云盘、未写正式库、未触碰缤纷云；未执行正式迁移 / 上传 / 删除 / 覆盖；
   未开始 D6-D，待 ChatGPT 明确批准后再进入下一阶段。
