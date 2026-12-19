# M5b 复审加固 · 交付说明（r7）

> 审核基线：`23b011fc2313714021421fb78fa8461558f0ab91`
> 本轮新提交：`395228a56d7e1c18fcf58b9a0a6914300ff19c28`（在基线之上独立提交，未覆盖原始审核基线）
> 分支：`feat/ncm2-base`。本轮只做定向安全加固，不重写 M5b、不提前开发 M6。
> 测试与启动全部走隔离临时目录 / 隔离库；正式库、正式数据、旧版工程未触碰。

## 1. 修复结论对照

| 审核问题 | 级别 | 处置 |
| --- | --- | --- |
| 可信许可可被伪造（公开字符串可信依据、可变字段、可填可信标记） | P0 | 许可完整性由签发器机内秘密 HMAC 绑定；权限字段不可变；签发身份与完整性只能由签发器复核 |
| 适配器装配标记可被伪造（外部可传 `assembled=True`、裸布尔/字符串放行） | P0 | 移除外部装配开关；入口内部装配并下发装配凭证；新增单次执行凭证 `ExecutionTicket`；适配器只认本入口签发、未复用、操作一致的凭证 |
| 当前模式/授权取自许可自身，缺独立校验 | P1 | 新增独立 `SecurityContext`；执行时从当前上下文读模式/授权独立核对；上下文缺失/异常默认拒绝 |
| 并发与异常安全验证不足 | P1 | 补跨入口并发、撤销×消费并发、消费后异常、部分完成异常、UNCERTAIN 不可重试、两许可同目标冲突用例与语义 |

保留的既有能力：受控签发、过期、撤销、单次消费、对象哈希复核（TOCTOU）、四级结果分级、远端/不可逆操作默认拒绝、适配器唯一装配、统一执行入口。未删除或弱化原有测试与断言。

## 2. 修改文件清单与职责

### 新增（2）

| 文件 | 职责 |
| --- | --- |
| `src/ncm2/security/sec_context.py` | 独立当前安全上下文：当前模式/授权范围读取、授权等级覆盖判断、可用性与提供者异常收敛 |
| `src/ncm2/security/ticket.py` | 单次执行凭证：绑定许可/操作/目标/入口身份，入口秘密 HMAC 签名，适配器侧校验与单次消费 |

### 修改（12）

| 文件 | 本轮改动 |
| --- | --- |
| `src/ncm2/security/permit.py` | 权限字段不可变（`FrozenPermitError`）；完整性载荷 `integrity_payload()`；签发凭证 `issuer_ref`/`integrity_tag`；未受信内部工厂 `_untrusted`；消费状态机保持锁内原子 |
| `src/ncm2/security/issuer.py` | 持进程内随机秘密与签发器 ID；从上下文取模式/授权；签发时算 HMAC；`verify()` 复核身份与完整性；撤销加锁 |
| `src/ncm2/security/entry_point.py` | 内部构造并装配适配器（不接收外部实例）；独立上下文核对；目标级串行锁；原子消费后签发票据再分发；异常分级 |
| `src/ncm2/security/errors.py` | 新增 `TamperedPermitError`、`FrozenPermitError`、`SecurityContextUnavailableError`、`TicketInvalidError` |
| `src/ncm2/security/__init__.py` | 导出新增类型；移除公开 `TRUSTED_ISSUER` 可信常量 |
| `src/ncm2/core/local_gateway.py` | 移除外部装配开关；内部 `_assemble`；受保护方法改接收票据；装配/票据/操作/目标四道校验 |
| `src/ncm2/core/archive_storage.py` | 同上，归档安全替换走票据校验 |
| `src/ncm2/context.py` | 装配顺序改为 上下文 → 签发器 → 入口（入口内部装配适配器） |
| `tests/test_permit.py` | 适配未受信许可构造口径，要素校验回归保留 |
| `tests/test_gateway.py` | 未装配直构造拒绝；装配后无票据直调拒绝；成功路径归入口测试 |
| `tests/test_archive.py` | 同上 |
| `tests/test_entry_point.py` | 补齐 P0/P1 专项与并发异常用例（见第 5 节） |

未改动：`result.py`（四级结果保留）、`entry.py`（M5a 契约占位）、`hash_service.py`、`path_guard.py`、`db/*`、`backup_storage.py`。

## 3. 新增测试代码位置

全部位于隔离工程 `tests/`：

- `tests/test_entry_point.py`：入口安全专项（伪造/篡改/绕过/上下文/并发/异常）。
- `tests/test_gateway.py`、`tests/test_archive.py`：适配器装配与直调拒绝边界。
- `tests/test_permit.py`：许可要素与消费状态机回归。

## 4. 全量 pytest 原始结果

- 命令：`python -m pytest tests/ -v`（Python 3.13.18，pytest 9.2.0）
- 结果：**100 passed, 1 skipped**（1 skipped 为符号链接创建受环境权限限制自动跳过，与本轮无关）。
- 原始逐条日志：`M5b_r7_pytest_result.txt`。
- 修复前基线：84 passed / 1 skipped；本轮净增 16 个安全用例（含参数化篡改 3 例）。

## 5. 六类专项测试结果（均 PASSED）

| 类别 | 用例 | 结果 |
| --- | --- | --- |
| 伪造许可 | `test_forged_permit_rejected`、`test_forged_trusted_marker_rejected`、`test_foreign_issuer_permit_rejected` | PASSED |
| 许可篡改/复用 | `test_tampered_permit_field_rejected[operation]`、`[target]`、`[authorization]`、`test_copied_permit_reuse_rejected` | PASSED |
| 直调适配器/绕过 | `test_direct_instantiated_gateway_rejects_delete`、`test_direct_instantiated_archive_rejects_replace`、`test_bypass_entry_adapter_call_rejected`、`test_forged_ticket_rejected`、`test_external_self_built_adapter_cannot_enter_entry` | PASSED |
| 模式切换 | `test_mode_switch_invalidates_permit` | PASSED |
| 授权撤销/缩小/上下文异常 | `test_revoked_permit_rejected`、`test_authorization_shrunk_invalidates_permit`、`test_context_unavailable_rejected`、`test_context_provider_exception_rejected` | PASSED |
| 跨入口/并发 | `test_concurrent_consume_at_most_one_success`、`test_cross_entry_concurrent_same_permit`、`test_revoke_race_with_consume`、`test_two_permits_same_target_serially_applied` | PASSED |
| 异常与 UNCERTAIN | `test_unexpected_exception_is_uncertain`、`test_uncertain_permit_cannot_be_retried` | PASSED |

## 6. 修复前后安全调用链

### 修复前（r6 基线）

业务 → 入口 `execute(permit)` → 字符串比对 `issued_by == 公开常量` → 要素 check → 消费 → 分发适配器；适配器仅查 `_assembled` 布尔 + `is_trusted()` + 操作类型。
缺口：可信标记可手填；许可字段可改；适配器可被外部 `assembled=True` 构造；模式/授权取自许可自身。

### 修复后（r7）

```
业务服务 / 任务处理器
   │  只持有入口接口，不持有适配器、不持有签发器秘密
   ▼
ProtectedOperationEntry.execute(permit, operation, target, payload)
   1. 许可存在性
   2. Issuer.verify(permit)：签发器身份匹配 + HMAC 完整性重算一致（防伪造/篡改/跨签发器复用）
   3. SecurityContext.current()：独立读取当前模式 / 授权；covers() 核对授权等级；不可用/异常 → DENIED
   4. 要素 check：操作 / 目标 / 对象 / 模式 / 哈希（授权等级已在上一步独立核对）
   5. PathGuard 解析 + 对象哈希复核（TOCTOU）
   6. 目标级串行锁 → 许可锁内原子消费（第二次拒绝）
   7. sign_ticket：为本此执行签发单次 ExecutionTicket（绑定 permit/操作/目标/入口，HMAC 签名）
   ▼
内部适配器（入口私有构造、内部装配，不对外暴露）
   8. 装配凭证校验（入口身份 + 入口秘密派生）
   9. 票据 verify：归属本入口、完整未篡改、目标一致、操作一致 → 单次 consume
   10. 执行副作用 → 四级结果返回
```

## 7. 适配器二次验证：如何确认来自本次合法入口执行

适配器**不再接收裸许可**，也不以普通布尔或可复制字符串作为放行依据。每一次受保护副作用都必须出示入口在原子消费许可之后签发的 `ExecutionTicket`：

1. **装配层**：适配器构造函数不提供装配开关；未装配状态（无入口身份与入口秘密派生凭证）直接拒绝 `AdapterNotAssembledError`。适配器实例由入口内部构造，入口不接收外部传入的适配器实例。
2. **票据归属**：票据 `entry_id` 必须等于装配时登记的入口身份，HMAC 必须用入口秘密重算通过；伪造入口身份、伪造标签、跨入口票据均拒绝 `TicketInvalidError`。
3. **绑定本次执行**：票据绑定 `permit_id`、操作类型、目标路径；适配器比对操作类型与目标，不符即拒。
4. **单次使用**：票据在适配器侧锁内一次性消费，第二次出示拒绝；与许可的单次消费形成双保险。
5. **要素闭环留在入口**：对象/目标/模式/授权/哈希复核与许可原子消费由入口闭环，适配器不重复要素 check，避免与已消费许可状态冲突。

### 诚实的保证边界

HMAC 秘密与入口秘密是**进程内随机值**，属于进程内凭证，不是跨进程加密签名；本批强隔离依赖签发器/入口实例不流出到业务层。不可共享的装配令牌、跨进程来源签名、调用栈来源校验归 04 专题，本轮未提前引入。

## 8. UNCERTAIN 如何阻止重复执行

- 许可在副作用前已在入口锁内原子消费；执行抛异常且结果无法确认时，结果判为 `UNCERTAIN`，许可状态已是已消费/次数用尽。
- 再次提交同一许可：要素复核命中已消费态 → `DENIED`，不会被当作 `FAILED` 允许自动重试。
- 用例 `test_uncertain_permit_cannot_be_retried` 验证：首次 `UNCERTAIN`，第二次 `DENIED`。
- 语义约定：`UNCERTAIN` 必须人工复核后另行处置，不得由程序自动重放不可逆操作；`FAILED` 与 `UNCERTAIN` 严格区分。

## 9. 隔离与未触碰说明

- 正式库 `F:\NCM\data\Database\library.db`：919,183,360 字节，LastWriteTime 仍为 2026/12/18 15:54:33，本轮未写入。
- 正式数据根 `F:\NCM\data` 只读；旧版 `app/`、`dev/` 工程改动保持未暂存，未纳入本次提交。
- 测试全部使用 pytest `tmp_path` 隔离目录；隔离启动冒烟使用临时 `NCM2_DATA_DIR`，退出后已清理。
- 本次提交 `git add` 仅限 `ncm2/src` 与 `ncm2/tests`；提交内无旧版工程文件混入。

## 10. 归后续专题（本轮未做）

- 04：许可持久化表结构、授权上下文、不可共享装配令牌 / 跨进程来源签名。
- 02：正式库迁移；03：任务并发上限；07：归档校验粒度。
- 远端写入、云端删除/覆盖/MOVE、不可逆操作本批仍未开放。
