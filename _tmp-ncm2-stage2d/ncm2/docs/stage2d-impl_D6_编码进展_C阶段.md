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
> **最终安全收口（第九节 / 挂账第 6 条核销）**：复核发现 HOME 签发并确认的旧授权
> 切换到 OFFICE 后仍可在 OFFICE 执行成功。本轮在执行层补齐授权签发模式快照与当前
> 可信上下文模式的一致性重验（R4 §4.1 / §4.3）：`verify`（首次只读核验）与
> `consume`（锁内原子占用前）双向比对；模式不符 fail-closed 拒绝，旧例外授权不得
> 跨模式沿用。不改 D5 授权模型、不改 ONCE / max_uses=1 与整批一次性消费、不改
> 授权表结构、不改 D6-A 审计门禁与 D6-B 版本栅栏。
>
> **模式安全边界收口（第十 / 十一节）**：复核再挑出两个剩余缺口。
> - **问题 A（未知 / 空 / 非法模式绕过）**：注册表装配的生产形态下，当前模式必须可
>   归一到明确 HOME / OFFICE；空串 / None / 未知枚举 / 非法串一律 fail-closed DENIED，
>   不把「模式无法识别」当成「无需模式核验」。入口 `execute` / `begin_batch` /
>   `verify_grant_only` 三条路径在授权核验前收口；服务层 `_check_mode_snapshot` 对
>   声称提供模式但不可归一的输入拒绝（兼容 / 隔离形态不传参、按既有口径跳过）。
> - **问题 B（往返复活）**：纯模式字符串比较在 HOME→OFFICE→HOME 往返后重新相等，
>   旧授权可能复活。本轮叠加可信模式代际（registry `mode_version`）绑定：授权签发时
>   把当前代际并入既有 `snapshot_json` 快照包（纳入完整性载荷，不新增表列），核验 /
>   占用前比对签发代际与当前代际，不符即受控转 EXPIRED 终态。往返后旧授权 / 旧凭证
>   不得自动恢复执行资格，必须重新走 `submit_request → finalize_preview → confirm`
>   完整链。代际为进程内内存信号，重启边界由既有「进程重启后未消费一次性授权一律
>   转 EXPIRED」规则兜底，不依赖代际持久化跨进程。
>
> **生产代际接线核验收口（第十二节）**：前几轮代际绑定已在服务层与执行层落地，但
> 生产签发链是否把「可信 ModeRegistry 当前代际」真实带进 `PENDING_CONFIRM → ISSUED`
> 未获独立证实。本轮核查：src 内 `GrantService.confirm()` 唯一生产调用点为编排服务
> `GrantedTaskService.confirm_and_enqueue()`，此前调用未传 `mode_version`，代际只由
> 测试辅助函数手工传入。本轮在编排层补齐接线：签发前从注入的可信注册表当前快照取
> 代际（上下文不可用 / 模式不可归一 fail-closed），再 `confirm(grant_id,
> mode_version=...)`；生产形态（非隔离）缺少可信来源时拒绝签发，不静默退化成无代际
> 可执行 ISSUED 授权；版本号只来自注册表可信快照，不接受调用方自造版本。生产真实
> 模式来源（SecurityContext 生产统一上下文提供者）仍属挂账①，本轮不越界接生产 UI
> 上下文、不做 D6-D。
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

### 1.2 最终安全收口改动（执行层模式适用性重验，未提交前基线 `9518fe6`）

| 文件 | 性质 | 说明 |
| --- | --- | --- |
| `src/ncm2/security/errors.py` | 增量修改 | 新增错误族 `GrantModeMismatchError(GrantError)`：签发模式快照与当前上下文模式不符 |
| `src/ncm2/security/__init__.py` | 增量修改 | 导入并导出 `GrantModeMismatchError` |
| `src/ncm2/security/grant_service.py` | 增量修改 | `verify` / `consume` 加 `expected_mode` 参数；新增 `_mode_label()` 归一与 `_check_mode_snapshot()` 模式快照比对；`consume` 内模式不符经受控 `_mark_terminal` 转 EXPIRED 兜底再抛；未改状态机白名单 / 条件更新 / ONCE 模型 |
| `src/ncm2/security/entry_point.py` | 增量修改 | `_authorize_grant` / `_reverify_consume_grant` 加 `ctx_mode` 参数并向服务层转发可信快照模式；`execute` / `begin_batch` 首次核验与锁内二次核验均传 `snap.mode`；`verify_grant_only` 同口径；快照不可用收口为 DENIED（不逃逸异常）；未改锁身份、版本栅栏顺序、确认闸门顺序 |
| `tests/test_d6_c_confirm.py` | 增量修改 | 新增第九节 5 用例：HOME→OFFICE 单对象 / 批次拒绝零副作用、OFFICE→HOME 不自动升级且要素不变、单对象 / 批次切换并发线性化 |
| `tests/test_d6_mode_switch.py` | 配套修改 | `_CountingEntry._reverify_consume_grant` 覆写签名对齐新两参 `(binding, ctx_mode=None)`，转发 `super()` |

未改动：`policy.py`（矩阵判定）、`mode_registry.py`（D6-B 版本栅栏）、`audit_service.py`（D6-A 审计落库）、`confirm_service.py`（凭证一次性消费）、`orm.py`（授权表结构）；D6-A / D6-B / D5 既有持久化、阻断、并发线性化与一次性消费模型零改动。

### 1.3 模式安全边界收口改动（未知模式 fail-closed + 往返代际失效，未提交前基线 `3ada502`）

| 文件 | 性质 | 说明 |
| --- | --- | --- |
| `src/ncm2/security/entry_point.py` | 增量修改 | 导入 `normalize_mode`；新增 `_mode_recognized()`（生产链路模式不可归一即拒绝，兼容 / 隔离形态豁免）；新增 `_grant_mode_arg()` / `_grant_version_arg()`（兼容 / 隔离形态不传模式与代际参数）；`execute` / `begin_batch` / `verify_grant_only` 在授权核验前补不可归一 fail-closed 收口；`_authorize_grant` / `_reverify_consume_grant` 加 `ctx_version` 并向服务层转发可信快照版本号 |
| `src/ncm2/security/grant_service.py` | 增量修改 | `confirm` 加可选 `mode_version`（绑定签发代际到 `snapshot_json`，纳入完整性载荷）；`verify` / `consume` 加可选 `expected_mode_version`；新增 `_snapshot_pack()` / `_snapshot_mode_version()` 快照包代际读写；`_check_mode_snapshot()` 收紧：非 None 模式不可归一 fail-closed，生产形态叠加签发 / 当前代际比对；新增 `_expire_on_mode_mismatch()` 受控失效兜底（并发已终态不覆盖）；未改状态机白名单 / 条件更新 / ONCE 模型 / 授权表结构 |
| `tests/test_d6_c_confirm.py` | 增量修改 | 新增第十节未知模式 fail-closed 9 用例（空串 / `bogus` / `officex` × 单对象 / 批次，加注册表非法初始模式事实断言）；新增第十一节往返失效 5 用例（单对象往返 / 批次往返 / 重新申请成功且旧凭证死 / 单对象往返并发 / 批次往返并发）；既有 5 例模式切换断言口径由 ISSUED 更新为受控 EXPIRED；`_grant()` 辅助签发绑定当前 registry 代际 |
| `tests/test_d6_mode_switch.py` | 配套修改 | 生产形态辅助 `_write_grant` 签发绑定当前 registry 代际；`_CountingEntry._reverify_consume_grant` 覆写签名对齐三参 `(binding, ctx_mode=None, ctx_version=None)` |

| 文件 | sha256 前 12 | 字节 | 行尾 | 说明 |
| --- | --- | --- | --- | --- |
| `src/ncm2/security/entry_point.py` | `720af40045be` | 58021 | LF | 不可归一收口 + 模式 / 代际参数转发 |
| `src/ncm2/security/grant_service.py` | `ff67946119ea` | 43342 | CRLF | 代际绑定 / 比对 / 受控失效（行尾保持 CRLF） |
| `tests/test_d6_c_confirm.py` | `5c27c1f27142` | 54607 | LF | 43 用例专项测试（29 + 未知模式 9 + 往返 5） |
| `tests/test_d6_mode_switch.py` | `117ba25fdd5e` | 41531 | LF | 配套签名 / 绑代际 |

未改动：`confirm_service.py`（凭证状态机 / 一次性消费）、`mode_registry.py`（D6-B 版本栅栏定序）、`audit_service.py`（D6-A 审计门禁）、`policy.py`（矩阵判定）、`orm.py`（授权 / 凭证表结构）；D6-A / D6-B / D5 既有持久化、阻断、并发线性化与一次性消费模型零改动。

### 1.4 生产代际接线核验收口改动（编排层接可信 registry 代际，未提交前基线 `05510ed`）

| 文件 | 性质 | 说明 |
| --- | --- | --- |
| `src/ncm2/tasks/grant_task_service.py` | 增量修改 | `GrantedTaskService.__init__` 新增可选 `mode_registry` / `isolated_test`；新增 `_issued_mode_version()`：注册表装配时读当前快照，上下文不可用或模式不可归一到 HOME / OFFICE 即抛 `GrantTaskError` fail-closed，返回 `str(snap.mode_version)`；注册表未装配时隔离测试形态返回 `None`（既有兼容豁免），生产形态抛 `GrantTaskError`，不得静默退化成无代际可执行 ISSUED。`confirm_and_enqueue` 签发前取可信代际并 `confirm(grant_id, mode_version=mode_version)`。版本号只来自注册表可信快照，不接受调用方自造版本 |
| `tests/test_d6_c_workflow_version.py` | 新增 | 5 例真实工作流代际接线测试（见第四节） |
| `tests/test_d5_grant_task_chain.py` | 配套修改 | fixture 实例化补 `isolated_test=True`（隔离临时库测试形态，豁免代际绑定；无 registry 装配） |
| `tests/test_d5_r2_batch_grant.py` | 配套修改 | 同上 |
| `tests/test_d5_r2_empty_change.py` | 配套修改 | 同上 |
| `tests/test_d5_r3_empty_change_production.py` | 配套修改 | 同上 |
| `tests/test_d5_task_chain_concurrency.py` | 配套修改 | 同上 |
| `tests/test_d5_three_paths_chain.py` | 配套修改 | 同上 |
| `tests/test_d6_audit_chain.py` | 配套修改 | 同上 |
| `tests/test_d6_permission_denied_audit.py` | 配套修改 | 同上（无 scheduler 参数） |

| 文件 | sha256 前 12 | 字节 | 行尾 | 说明 |
| --- | --- | --- | --- | --- |
| `src/ncm2/tasks/grant_task_service.py` | `c7578cedc50b` | 9045 | LF | 编排层接可信 registry 代际 + 生产缺来源 fail-closed |
| `tests/test_d6_c_workflow_version.py` | `1657e92d69f7` | 11449 | LF | 5 例真实工作流代际接线测试 |
| `tests/test_d5_grant_task_chain.py` | `880c38f1df2b` | 23238 | LF | fixture 隔离标注 |
| `tests/test_d5_r2_batch_grant.py` | `2a068062f3d6` | 22733 | LF | fixture 隔离标注 |
| `tests/test_d5_r2_empty_change.py` | `49fa4628184c` | 13223 | LF | fixture 隔离标注 |
| `tests/test_d5_r3_empty_change_production.py` | `a2ea6caa97eb` | 13398 | LF | fixture 隔离标注 |
| `tests/test_d5_task_chain_concurrency.py` | `f96722315e96` | 11664 | LF | fixture 隔离标注 |
| `tests/test_d5_three_paths_chain.py` | `2f7d544145d8` | 27669 | CRLF | fixture 隔离标注（行尾保持既有 CRLF） |
| `tests/test_d6_audit_chain.py` | `46a282dead14` | 7413 | LF | fixture 隔离标注 |
| `tests/test_d6_permission_denied_audit.py` | `025cb4a3ffa4` | 14075 | LF | fixture 隔离标注 |

未改动：`confirm_service.py`（凭证状态机 / 一次性消费）、`grant_service.py`（代际绑定 / 比对 / 受控失效）、`mode_registry.py`（D6-B 版本栅栏定序）、`audit_service.py`（D6-A 审计门禁）、`policy.py`（矩阵判定）、`orm.py`（授权 / 凭证表结构）、`entry_point.py`（执行入口收口）；D6-A / D6-B / D5 既有持久化、阻断、并发线性化与一次性消费模型零改动。生产装配 `ui/app.py` 本轮未接 `mode_registry`（挂账①：生产统一上下文提供者未开放），见第八节挂账说明。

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

### 2.6 模式切换后授权适用性重验（R4 §4.1 / §4.3）

- **可信当前模式来源**：`entry_point._resolve_mode_snapshot()` 优先取 `ModeRegistry.snapshot()`
  （注册表装配时），未装配回退 `SecurityContext.current()` 二元组；服务层不持有注册表，
  只做归一字符串比对，不接受调用方任意传入模式串决定放行。
- **两次核验**：首次只读核验 `_authorize_grant → verify`；锁内二次核验 + 原子占用
  `_reverify_consume_grant → verify → consume`。两处都把可信快照模式作为 `expected_mode`
  传入；最终占用检查与 D6-B 版本栅栏同处 `self._mode_lock` 资格登记临界区，版本核对之后
  不留可被切换插入的空档。单对象 `execute` 与批次 `begin_batch` 两条路径一致。
- **归一与跳过口径**：`_mode_label` 把 `Mode` 枚举 / 字符串归一为 `home` / `office`；
  兼容 / 隔离形态上下文由入口在转发前不传模式参数（`expected_mode=None`），服务层跳过比对
  以不阻断既有隔离链路；生产上下文声称提供模式但不可归一到 HOME / OFFICE（空串 / 未知枚举 /
  非法串）则 fail-closed 拒绝，不把「模式无法识别」当成「无需模式核验」；授权记录模式损坏
  （签发侧归一无解）拒绝。
- **失效口径（受控终态）**：首次只读核验 `verify` 与锁内占用 `consume` 发现模式 / 代际不符，
  均经 `_expire_on_mode_mismatch` → `_mark_terminal(EXPIRED)` 受控转终态（写完整性标签，
  ISSUED→EXPIRED 合法状态机白名单），不直接改库；并发下已被另一线程转终态时吞
  `GrantInvalidStateError`、不覆盖原终态，保留原拒绝错误上抛。核验事务回滚，不留半消费状态。
- **往返代际防复活**：授权签发时把当前 registry 可信代际并入既有 `snapshot_json` 快照包
  （纳入完整性载荷，未新增表列）；`verify` / `consume` 比对签发代际与当前代际，HOME→OFFICE→
  HOME 往返后模式字符串虽重新相等，代际已随两次切换递增，旧授权仍被拒绝转 EXPIRED；旧确认
  凭证不自动恢复有效，须重新走完整申请链。
- **方向性**：HOME→OFFICE，旧 HOME 例外授权在 OFFICE 不得沿用；OFFICE→HOME，旧 OFFICE
  例外授权不被自动升级为 HOME 常规授权，原来源 / 对象 / 动作 / 范围 / 目标 / 模式快照保持
  签发时不变，须按当前上下文重新准入（重新走 `submit_request` 准入链，不在沿用链路内放行）。
- **边界不变**：不把确认凭证是否消费当作跨模式安全阻断的唯一结论；被拒路径同时断言执行资格
  （STARTED）、授权占用、凭证消费与物理副作用。D5 ONCE / max_uses=1、整批一次性消费、
  授权表结构、D6-A 审计门禁、D6-B 版本栅栏均未改动。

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
| 模式快照比对 | `grant_service.py` `_check_mode_snapshot()` L713 / `_mode_label()` L671 | 授权 `mode_snapshot` 与当前可信模式归一比对；生产形态不可归一 fail-closed；兼容 / 隔离形态不传参跳过 |
| 代际快照读写 | `grant_service.py` `_snapshot_pack()` L683 / `_snapshot_mode_version()` L700 | 签发代际并入既有 `snapshot_json` 快照包（纳入完整性载荷）；读取签发代际供比对 |
| 受控失效 | `grant_service.py` `_expire_on_mode_mismatch()` L395 | 模式 / 代际不符经受控 `_mark_terminal(EXPIRED)` 转终态；并发已终态不覆盖 |
| 模式核验（只读） | `grant_service.py` `verify()` L413（`expected_mode` L426 / `expected_mode_version` L427） | 首次只读核验叠加模式与代际适用性，不占用；不符受控转 EXPIRED 后 re-raise |
| 模式核验（占用） | `grant_service.py` `consume()` L454（`expected_mode` L467 / `expected_mode_version` L468） | 锁内原子占用前复核模式与代际；不符受控转 EXPIRED，事务回滚不留半消费 |
| 签发绑代际 | `grant_service.py` `confirm()` L341（`mode_version` L343） | 签发时把当前 registry 可信代际并入快照包；未传代际（兼容 / 隔离）不绑定 |
| 入口不可归一收口 | `entry_point.py` `_mode_recognized()` L758 | 生产链路当前模式不可归一 HOME/OFFICE 判不可识别；兼容 / 隔离形态豁免；`execute` L352 / `begin_batch` L228 / `verify_grant_only` L724 三处核验前调用 |
| 入口参数转发 | `entry_point.py` `_grant_mode_arg()` L769 / `_grant_version_arg()` L777 | 兼容 / 隔离形态不传模式与代际；生产形态传可信快照模式与版本号 |
| 入口模式转发 | `entry_point.py` `_authorize_grant()` L942 / `_reverify_consume_grant()` L987 / `verify_grant_only()` L706 | 从可信快照（注册表优先 / 安全上下文回退）取当前模式与代际，转发服务层；不接受调用方任意传模式串 |
| 快照解析 | `entry_point.py` `_resolve_mode_snapshot()` L734 | 注册表优先，未装配回退安全上下文二元组；不可用收口 DENIED |

调用链（单对象）：`execute` → 模式版本核对 → **`_verify_confirm`（确认核验 + 一次性消费）**
→ `_reverify_consume_grant`（授权只读核验 + 原子占用）→ 许可消费 → STARTED 持久化登记 →
锁外 `_dispatch`。批次：`begin_batch` → **`_verify_confirm`（整批确认消费）** →
整批授权原子占用 → 返回受控上下文；`execute_in_batch` 逐对象走既有批次执行链。

## 四、专项测试覆盖（`tests/test_d6_c_confirm.py`，43 用例：首轮 21 + 闸门收窄 3 + 模式重验 5 + 未知模式 9 + 往返失效 5）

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
| 模式重验 · HOME→OFFICE | `test_home_to_office_single_old_grant_denied_no_side_effect` | 单对象：切 OFFICE 后旧 HOME 授权 DENIED；文件保留；授权受控转 EXPIRED（未占用 / 1 次）、凭证 ISSUED / 1；无 STARTED 意图、无 EXEC_SUCCESS |
| 模式重验 · HOME→OFFICE | `test_home_to_office_batch_old_grant_denied_no_context` | 批次：切 OFFICE 后整批 `begin_batch` 拒绝，不返回上下文；整批授权受控转 EXPIRED、凭证未消费，无对象级副作用 |
| 模式重验 · OFFICE→HOME | `test_office_to_home_old_exception_grant_not_auto_upgraded` | 旧 OFFICE 例外授权切 HOME 不自动升级沿用；来源 / 动作 / 范围 / 目标 / 对象 / 模式快照保持签发时不变；授权受控转 EXPIRED、凭证未消费、无 STARTED |
| 模式重验 · 并发 | `test_concurrent_switch_and_single_execution_linearized` | 单对象：Barrier 并发切换与执行，至多一次取得资格；动作先成功则占用一次 / 副作用一次，切换先生效则旧授权转 EXPIRED、文件保留、凭证未消费 |
| 模式重验 · 并发 | `test_concurrent_switch_and_batch_begin_linearized` | 批次：Barrier 并发切换与 `begin_batch`，整批至多一次取得占用资格；两态分别断言授权 / 凭证占用与上下文取得情况 |
| 未知模式 fail-closed | `test_registry_illegal_initial_mode_snapshot_available_but_unrecognized` | 非法初始模式（空串 / `bogus` / `officex`）构造后 available=True，但快照模式不可归一（事实锚点） |
| 未知模式 fail-closed | `test_unrecognized_mode_single_execute_denied_no_side_effect` | 单对象 LOCAL_DESTRUCTIVE：空 / 未知 / 非法模式 DENIED，原因含「无法识别」；文件保留；授权 ISSUED / 1、凭证 ISSUED / 1；无 STARTED、无 EXEC_SUCCESS |
| 未知模式 fail-closed | `test_unrecognized_mode_batch_begin_denied_no_context` | 批次 DESTRUCTIVE：空 / 未知 / 非法模式拒绝，不返回上下文；授权 ISSUED / 1、凭证 ISSUED / 1；无 STARTED |
| 往返失效 · 单对象 | `test_roundtrip_home_office_home_single_old_grant_not_revived` | HOME→OFFICE→HOME 往返后旧授权 / 旧凭证不复活；DENIED；文件保留；授权 EXPIRED / 1、凭证 ISSUED / 1；无 STARTED、无 EXEC_SUCCESS |
| 往返失效 · 批次 | `test_roundtrip_home_office_home_batch_not_revived` | 批次往返后整批拒绝，不返回上下文；授权 EXPIRED / 1、凭证 ISSUED / 1；无 STARTED |
| 往返失效 · 重新申请 | `test_reapply_after_roundtrip_succeeds_once_old_credential_dead` | 往返后重新走完整申请链：新授权 / 新凭证在当前 HOME 代际下成功、只消费一次；旧授权仍 EXPIRED、旧凭证 ISSUED / 1 不可复用，再次复用旧链路 DENIED |
| 往返失效 · 并发 | `test_roundtrip_concurrent_single_execution_linearized` | 单对象往返与执行并发：至多一次取得资格；未成功则文件保留、凭证未消费 |
| 往返失效 · 并发 | `test_roundtrip_concurrent_batch_begin_linearized` | 批次往返与 `begin_batch` 并发：整批至多一次取得上下文；未取得则凭证未消费 |

测试均检查真实执行入口与副作用计数（目标文件存在 / 内容、授权与凭证状态、审计事件），
不只测确认服务返回值。线程异常经 `errors` 列表传回主线程并断言为空；等待设显式 timeout。

### 4.1 生产工作流代际接线测试（`tests/test_d6_c_workflow_version.py`，5 用例）

fixture `chain` 为生产形态全链路：真实 `Database`（隔离临时库）+ `GrantService` /
`AuditService` / `ConfirmService` / `ModeRegistry`（HOME / rw / available）桥接
`SecurityContext` + `ProtectedOperationEntry` + `TaskRepository` / `TaskScheduler`，
编排入口 `GrantedTaskService` 注入 `mode_registry=registry`。授权链走真实
`register_request → confirm_and_enqueue`（`submit_request → finalize_preview →
confirm`），不直接调用测试辅助手工传版本。

| 用例 | 覆盖要点 |
| --- | --- |
| `test_workflow_issue_binds_trusted_version` | 经完整工作流签发：授权 `issued`，`snapshot_json.mode_version=="0"`（registry 初始代际）；任务 QUEUED |
| `test_workflow_roundtrip_old_grant_not_revived` | HOME 签发 → OFFICE → HOME 往返后旧授权不凭字符串相等复活；`execute` DENIED；目标文件保留；授权 EXPIRED / 1、凭证 ISSUED / 1；无 STARTED 意图 |
| `test_production_missing_registry_rejects_issue` | 生产形态（`isolated_test=False`）未装配注册表：`confirm_and_enqueue` 抛 `GrantTaskError`；授权非 `issued`、任务非 QUEUED（缺可信来源不得签发可执行 ISSUED） |
| `test_cannot_omit_version_for_executable_grant` | 同上生产形态：授权非 `issued`，快照包 `mode_version is None`，不能靠省略代际取得可执行授权 |
| `test_reapply_after_roundtrip_executes_once` | 往返后旧授权先被拒转 EXPIRED；重新走完整工作流，新授权按当前代际 `"2"` 签发；新凭证 `execute` 成功删除、新授权 CONSUMED、新凭证 CONSUMED / 0；旧授权仍 EXPIRED、旧凭证 ISSUED / 1 不可复用 |

> 调用链证据（源码事实）：src 内 `GrantService.confirm()` 唯一生产调用点为
> `grant_task_service.py:153`（`confirm_and_enqueue`）；UI 编排链
> `main_window._register_and_enqueue`（L171 `register_request` → L176
> `confirm_and_enqueue`）。无绕过工作流直调 `confirm` 的生产路径；版本号只来自
> 注册表可信快照，不经 UI / 请求参数 / 测试代码自造。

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

### 5.2 最终安全收口复测（模式适用性重验后，隔离临时库 / 隔离 journal）

| 批次 | 范围 | 结果 | 归档日志 |
| --- | --- | --- | --- |
| D6-C 定向 | `test_d6_c_confirm.py`（29 用例） | 29 passed | `docs/stage2d-impl_D6-C_mode重验收口_directed_result.txt` |
| D4/D5/D6 相关回归 | D4 入口 / D5 链路 / D5-R2 批次 / 空变更 / 并发 / D6 审计链 / 审计服务 / 入口闸门 / 模式切换 / 版本 / 拒绝审计 / D6-C 专项 / 迁移 | 157 passed | `docs/stage2d-impl_D6-C_mode重验收口_thread_result.txt` |
| 全量非 UI 回归 | `tests/` 排除三 UI 文件与 Qt 三路径链 | 533 passed | `docs/stage2d-impl_D6-C_mode重验收口_base_result.txt` |
| Qt 三路径链（单独进程） | `test_d5_three_paths_chain.py` | 19 passed | `docs/stage2d-impl_D6-C_mode重验收口_qt3paths_result.txt` |
| UI 三文件（单独进程） | `test_ui_app.py` / `test_ui_b5.py` / `test_ui_preview_consistency.py` | 8 + 5 + 12 = 25 passed | `docs/stage2d-impl_D6-C_mode重验收口_ui_app_result.txt` / `..._ui_b5_result.txt` / `..._ui_preview_consistency_result.txt` |

### 5.3 模式安全边界收口复测（未知模式 fail-closed + 往返代际失效后，隔离临时库 / 隔离 journal）

| 批次 | 范围 | 结果 | 归档日志 |
| --- | --- | --- | --- |
| D6-C 定向 | `test_d6_c_confirm.py`（43 用例：29 + 未知模式 9 + 往返失效 5） | 43 passed | `docs/stage2d-impl_D6-C_模式安全边界收口_directed_result.txt` |
| D4/D5/D6 相关回归 | D4 入口 / D5 链路 / D5-R2 批次 / 空变更 / 并发 / D6 审计链 / 审计服务 / 入口闸门 / 模式切换 / 版本 / 拒绝审计 / D6-C 专项 / 迁移 | 171 passed | `docs/stage2d-impl_D6-C_模式安全边界收口_thread_result.txt` |
| 全量非 UI 回归 | `tests/` 排除三 UI 文件与 Qt 三路径链 | 547 passed | `docs/stage2d-impl_D6-C_模式安全边界收口_base_result.txt` |
| Qt 三路径链（单独进程） | `test_d5_three_paths_chain.py` | 19 passed | `docs/stage2d-impl_D6-C_模式安全边界收口_qt3paths_result.txt` |
| UI 三文件（单独进程） | `test_ui_app.py` / `test_ui_b5.py` / `test_ui_preview_consistency.py` | 8 + 5 + 12 = 25 passed | `docs/stage2d-impl_D6-C_模式安全边界收口_ui_app_result.txt` / `..._ui_b5_result.txt` / `..._ui_preview_consistency_result.txt` |

> Qt / UI 与非 UI 分进程执行，未混跑；本地 Windows 平台 journal 落盘 EPERM 为已知基线
> （见 D5 挂账项 7 既有说明），归档 Linux 环境全量 547 全绿。

### 5.4 生产代际接线核验收口复测（编排层接可信 registry 代际后，隔离临时库 / 隔离 journal）

| 批次 | 范围 | 结果 | 归档日志 |
| --- | --- | --- | --- |
| D6-C 定向 | `test_d6_c_confirm.py`（43）+ `test_d6_c_workflow_version.py`（5） | 48 passed | `docs/stage2d-impl_D6-C_生产代际接线核验_directed_result.txt` |
| D4/D5/D6 相关回归 | D4 入口 / D5 链路 / D5-R2 批次 / 空变更 / 并发 / D6 审计链 / 审计服务 / 入口闸门 / 模式切换 / 版本 / 拒绝审计 / D6-C 专项 / 工作流代际 / 迁移 | 176 passed | `docs/stage2d-impl_D6-C_生产代际接线核验_thread_result.txt` |
| 全量非 UI 回归 | `tests/` 排除三 UI 文件与 Qt 三路径链 | 552 passed | `docs/stage2d-impl_D6-C_生产代际接线核验_base_result.txt` |
| Qt 三路径链（单独进程） | `test_d5_three_paths_chain.py` | 19 passed | `docs/stage2d-impl_D6-C_生产代际接线核验_qt3paths_result.txt` |
| UI 三文件（单独进程） | `test_ui_app.py` / `test_ui_b5.py` / `test_ui_preview_consistency.py` | 8 + 5 + 12 = 25 passed | `docs/stage2d-impl_D6-C_生产代际接线核验_ui_app_result.txt` / `..._ui_b5_result.txt` / `..._ui_preview_consistency_result.txt` |

> Qt / UI 与非 UI 分进程执行，未混跑；归档 Linux 环境全量 552 全绿。既有 D6-C 43 例
> 全部保留回归，未通过删减 / 放宽断言让新测试通过。

## 六、提交归档

**首轮（已推送 origin/main）**

- 源码 / 测试 commit SHA：`0f9857279d28d2502d810686fb085afb22d1bf34`（父 `6e95d91818ace4aaf08c455e8ec0117c8989030f`，D6-B 最终台账）。
- 台账 / 日志 commit SHA：`184f99ba222565f449f3d57891f12ce03d0027e2`（父 `0f98572…`）。

**本轮定向收口（待提交，父提交 `184f99b…`）**

- 源码 / 测试 commit SHA：`d82a81ee29eb105eac9af092d2172d40c2bd1f19`（`entry_point.py` / `policy.py` / `test_d6_c_confirm.py`）。
- 台账 / 日志 commit SHA：本提交（台账文档 + `gate收窄_*` 分组复测日志），见 git log。
- 父提交 SHA：`184f99ba222565f449f3d57891f12ce03d0027e2`（首轮 D6-C 台账）。
- 归档分支：`main`。生产源码 SHA 以本轮提交为准，未改动 D5 / D6-A / D6-B 既有文件。

**最终安全收口（待提交，父提交 `9518fe65448527a66fd55b91a93a66d652b9545f`）**

- 源码 / 测试 commit SHA：`db05134c5302827239bc525807c0dd3e41e4b430`（`errors.py` /
  `__init__.py` / `grant_service.py` / `entry_point.py` / `test_d6_c_confirm.py` /
  `test_d6_mode_switch.py`）。
- 台账 / 日志 commit SHA：本提交（台账文档 + `mode重验收口_*` 分组复测日志），见 git log。
- 父提交 SHA：`9518fe65448527a66fd55b91a93a66d652b9545f`（闸门收窄轮台账）。
- 归档分支：`main`。生产源码仅本轮列示文件增量；未改动 D5 授权模型、D6-A 审计门禁、
  D6-B 版本栅栏、确认服务与授权表结构。

**模式安全边界收口（待提交，父提交 `3ada50242cece9673583af053f3495e0decdb76b`）**

- 源码 / 测试 commit SHA：`d8e4bb8a5315e32102bb09c3aaeda799dc420a70`（`entry_point.py` /
  `grant_service.py` / `test_d6_c_confirm.py` / `test_d6_mode_switch.py`）。
- 台账 / 日志 commit SHA：本提交（台账文档 + `模式安全边界收口_*` 分组复测日志），见 git log。
- 父提交 SHA：`3ada50242cece9673583af053f3495e0decdb76b`（模式重验轮台账）。
- 归档分支：`main`。生产源码仅本轮列示 4 个文件增量；未改动 D5 ONCE / max_uses=1 与整批
  一次性消费模型、D6-A 审计门禁、D6-B 版本栅栏、确认服务一次性消费、授权 / 凭证表结构。

**生产代际接线核验收口（待提交，父提交 `05510ed75fc76840fdbe7c03145a462529263863`）**

- 源码 / 测试 commit SHA：`dbb8266`（`grant_task_service.py` /
  `test_d6_c_workflow_version.py` / 8 个 fixture 隔离标注配套测试）。
- 台账 / 日志 commit SHA：本提交（台账文档 + `生产代际接线核验_*` 分组复测日志），见 git log。
- 父提交 SHA：`05510ed75fc76840fdbe7c03145a462529263863`（模式安全边界收口轮台账）。
- 归档分支：`main`。生产源码仅 `grant_task_service.py` 编排层增量；未改动 D5 ONCE /
  max_uses=1 与整批一次性消费模型、D6-A 审计门禁、D6-B 版本栅栏、确认服务一次性消费、
  授权 / 凭证表结构、服务层代际绑定 / 比对 / 受控失效实现。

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

### 7.6 模式切换方向性对照（R4 §4.1 矩阵 / §4.3 不改 D5 语义）

| 方向 | R4 规则 | 本轮实现口径 | 测试 |
| --- | --- | --- | --- |
| HOME → OFFICE | 已签发未执行例外授权暂停 / 置失效待重验；OFFICE 下不再沿用旧例外授权 | 首次核验与锁内占用均比对 `mode_snapshot=home` ≠ 当前 `office`，fail-closed DENIED；不取得资格、不占用授权、不消费凭证、零物理副作用 | `test_home_to_office_single_old_grant_denied_no_side_effect` / `test_home_to_office_batch_old_grant_denied_no_context` |
| OFFICE → HOME | 不因模式升级自动转为常规居家权限；旧例外授权保持原范围与来源 | 旧授权 `mode_snapshot=office` ≠ 当前 `home`，沿用被拒；来源 / 动作 / 范围 / 目标 / 对象 / 模式快照记录不变，须按当前 HOME 上下文重新准入 | `test_office_to_home_old_exception_grant_not_auto_upgraded` |
| 切换 × 执行并发 | 切换与启动资格竞争同一同步机制，唯一线性化；切换先生效旧版本不得取得资格，动作先取得资格不被切换撤销 | 单对象 / 批次 Barrier 并发；至多一次取得资格；两态分别断言占用与副作用，不出现「授权已占用但副作用未落」或「切换后旧授权仍 SUCCESS」 | `test_concurrent_switch_and_single_execution_linearized` / `test_concurrent_switch_and_batch_begin_linearized` |
| 准入重验路径 | §4.3：切换后准入 / 重验仍走既有入口核验链，不改 D5 语义 | 重验落在 `execute` / `begin_batch` 真实入口 → `_authorize_grant` / `_reverify_consume_grant` → `verify` / `consume`，未另造旁路核验链 | 上述全部用例走真实入口与真实副作用计数 |

### 7.7 本轮未改动的既有边界（复核确认）

确认凭证 HMAC 完整性校验；任务 / 授权 / 动作 / 范围 / 对象摘要 / 预览摘要 / 目标绑定；
确认凭证数据库条件更新原子消费；授权数据库条件更新原子占用；并发重放至多一次成功；
确认 / 授权失败零副作用；D5 ONCE / max_uses=1 与整批一次性消费模型未回滚；授权表结构、
状态机白名单、完整性标签机制未改；D6-A 审计门禁、D6-B 版本栅栏（同一把定序锁临界区）未回归。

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
6. **~~执行层未比对授权 `mode_snapshot` 与当前上下文模式~~（已收口）**：原缺口为
   `verify` / `consume` 不比对授权签发模式快照，事前切换后旧授权可沿用（探测实测 HOME
   签发 → 切 OFFICE → `execute` 走到 SUCCESS、文件被删、授权 CONSUMED）。执行层已补齐
   模式适用性重验（见 7.6）：首次只读核验与锁内占用前双向比对，跨模式 fail-closed
   拒绝。
7. **~~未知 / 空 / 非法模式绕过模式核验~~（本轮收口）**：原缺口为注册表装配但初始模式
   非法时 `available=True`、快照解析只查可用性不查可否归一，`_check_mode_snapshot` 对
   `current=None` 直接跳过，未知模式可能跳过模式核验放行。本轮在唯一受保护执行入口
   （`execute` / `begin_batch` / `verify_grant_only`）与授权服务层双向收口：生产链路
   当前模式不可归一到 HOME / OFFICE 即 DENIED（原因含「无法识别」），不把「模式无法识别」
   当成「无需模式核验」；兼容 / 隔离测试形态不传模式参数，按既有口径豁免，隔离豁免不进入
   生产形态。
8. **~~HOME→OFFICE→HOME 往返后旧授权 / 旧凭证复活~~（本轮收口）**：原缺口为只比较模式
   字符串，往返后字符串重新相等，旧授权可能再次通过。本轮叠加可信模式代际（registry
   `mode_version`）绑定：签发代际并入既有 `snapshot_json` 快照包（纳入 HMAC 完整性载荷，
   未新增表列、未改授权表结构），核验 / 占用前比对签发代际与当前代际，不符即经受控
   `_expire_on_mode_mismatch` 转 EXPIRED 终态；往返后旧授权 / 旧凭证不得自动恢复，必须
   重新走 `submit_request → finalize_preview → confirm → 新凭证签发` 完整链。
   - **代际持久化与重启边界**：registry 为进程内内存状态源，代际号进程内递增；代际绑定
     仅同一进程生命周期有效。进程重启后不依赖代际持久化跨进程，由既有「进程重启后未消费
     一次性授权一律转 EXPIRED」规则兜底重启复用。
   - **受控失效路径**：模式 / 代际不符经既有状态机白名单与完整性标签路径转终态，不直接改
     数据库状态；并发下已被另一线程转终态时吞 `GrantInvalidStateError`、不覆盖原终态，保留
     原拒绝错误上抛。
   - **残余边界**：① OFFICE→HOME 旧例外授权的「按当前上下文重新准入」属新一轮
     `submit_request` 准入链，不在旧授权沿用链路内放行；② 悬挂 issued 授权 / 凭证的跨进程
     主动回收延续挂账项 3 / 5；③ 代际仅进程内有效，跨进程 / 跨机器并发不依赖代际信号
     （延续分布式并发挂账项 4）。
9. 本轮未连接真实云盘、未写正式库、未触碰缤纷云；未执行正式迁移 / 上传 / 删除 / 覆盖；
   未开始 D6-D，待 ChatGPT 明确批准后再进入下一阶段。
10. **生产统一上下文提供者未开放（延续挂账①）**：生产装配链 `ui/context.py`
    `attach_protected_entry` 当前以固定 `SecurityContext(mode="local", ...)` 装配，未创建
    / 注入 `ModeRegistry`；`ui/app.py:65` 构造 `GrantedTaskService` 未传 `mode_registry`，
    `isolated_test` 取默认 `False`（生产形态）。本轮编排层已具备接收可信注册表与
    fail-closed 闭环：生产形态缺可信来源时在 `confirm_and_enqueue` 拒绝签发，不静默退
    化成无代际可执行 ISSUED；生产真实模式来源（HOME/OFFICE 实时上下文）待挂账①开放后
    由统一上下文提供者接入注册表并注入编排入口，本轮不越界接生产 UI 上下文、不提前做
    D6-D 三态接线。
11. **生产 confirm 调用点核查结论（源码事实）**：src 内 `GrantService.confirm()` 唯一
    生产调用点为 `grant_task_service.py:153`；UI 编排链 `main_window._register_and_enqueue`
    经 `register_request → confirm_and_enqueue`，无绕过工作流直调 `confirm` 的生产路径；
    不存在传入调用方自造版本 / 默认 None 落可执行 ISSUED 的生产路径（隔离测试形态豁免
    除外，`isolated_test=True` 仅标注于隔离临时库测试 fixture）。
