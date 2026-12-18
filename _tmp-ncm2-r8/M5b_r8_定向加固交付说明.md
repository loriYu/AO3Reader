# M5b r8 定向加固 · 交付说明（最后一轮安全入口修补）

> 审核基线：`395228a56d7e1c18fcf58b9a0a6914300ff19c28`
> 本轮新提交：`993896a`（在基线之上独立提交，未覆盖 23b011f / 395228a 原始提交）
> 分支：`feat/ncm2-base`。本轮只做定向修补，不重写 M5b、不提前开发 M6。
> 测试与启动全部走隔离临时目录；正式库、正式数据、旧版工程未触碰。

## 1. 修复结论对照

| 审核问题 | 级别 | 处置 |
| --- | --- | --- |
| 适配器可自行装配：`_assemble(entry_id, secret)` 仅设字段；模块级 `sign_ticket` 可被外部用来签匹配票据，绕过入口直调 delete / safe_replace | P0 | 引入受控装配凭证 `AssemblyCredential`；`_assemble` 只接受该类型，拒绝裸身份 / 秘密 / 自造对象；票据签发收归入口私有方法；适配器经受控凭证方法验签，不持有入口秘密字段 |
| 上下文生产接入边界不清：固定 `local/rw`，未区分隔离实现与生产接入 | P1 | 保留独立读取设计；明确未来由 04 专题上下文提供者接口接入；上下文每次读取当前值、不缓存启动快照；隔离实现与生产前置条件在代码注释与本文档标注，不宣称生产联动已验收 |
| 撤销×消费并发测试断言宽松，掩盖多次成功 | P1 | 用 Barrier / 顺序编排拆分三条确定语义用例；严格断言先后语义与副作用结果；每组结束后许可不可再次消费 |

保留的既有能力：受控签发、过期、撤销、单次消费、对象哈希复核（TOCTOU）、四级结果分级、远端 / 不可逆默认拒绝、适配器唯一装配、统一执行入口。未删除原有测试，未降低已有断言。

## 2. 修改文件清单（7 个，296 insertions / 74 deletions）

| 文件 | 本轮改动 |
| --- | --- |
| `src/ncm2/security/ticket.py` | 新增 `AssemblyCredential`（受控装配凭证：封装入口身份与秘密，`_new` 内部工厂，`verify_ticket` 受控验签）；移除模块级通用签名函数 `sign_ticket`；保留 `ExecutionTicket` 单次凭证与 `new_entry_secret` |
| `src/ncm2/security/entry_point.py` | 内部构造 `AssemblyCredential` 并下发适配器；新增私有 `_sign_ticket`（入口秘密签票据，不对外暴露）；不再导入公开签名函数 |
| `src/ncm2/core/local_gateway.py` | `_assemble` 改为只接受 `AssemblyCredential` 类型；移除 `_entry_id` / `_entry_secret` 字段；验签经 `self._assembly.verify_ticket(ticket)` |
| `src/ncm2/core/archive_storage.py` | 同构：受控凭证类型装配、受控验签，移除裸身份 / 秘密字段 |
| `src/ncm2/security/sec_context.py` | 模块说明补齐生产接入边界：隔离内存实现 / provider 回调、04 专题提供者接口前置条件、动态不缓存 |
| `src/ncm2/context.py` | 固定 `local/rw` 处标注隔离最小实现与生产接入前置条件 |
| `tests/test_entry_point.py` | 新增 P0 自行装配攻击 4 例、上下文动态快照 1 例；重写撤销×消费并发为 3 条确定语义用例 |

未改动：`permit.py`、`issuer.py`、`result.py`、`entry.py`、`hash_service.py`、`path_guard.py`、`db/*`、`backup_storage.py`、`test_gateway.py`、`test_archive.py`、`test_permit.py`。

## 3. 新增 / 重写测试完整代码

完整代码见随包 `tests/test_entry_point.py`。本轮新增与重写用例：

### P0 自行装配 / 自签票据绕过攻击（必须被拒绝，且目标文件未被删 / 换）

- `test_self_assemble_gateway_rejects_delete`：自构网关，裸参数 `_assemble("attacker-entry", random_secret)` 类型不符拒绝；自造对象冒充凭证拒绝；直调 `delete` 仍 `AdapterNotAssembledError`；文件保留。
- `test_self_assemble_archive_rejects_replace`：自构归档适配器同构攻击；`safe_replace` 拒绝；旧副本 `b"old"` 保留。
- `test_forged_assembly_credential_rejected`：凭随机工厂令牌直接构造 `AssemblyCredential` → `AdapterNotAssembledError`。
- `test_no_public_ticket_signature_interface`：票据模块无公开 `sign_ticket`；入口无公开签名方法；外部拿不到入口秘密自行签票。

### P1-1 上下文动态快照

- `test_context_provider_dynamic_not_cached`：provider 可变状态，签发后切换 `office/ro`，旧许可 DENIED；新许可快照为 `office/ro`，不沿用启动 `local/rw`。

### P1-2 撤销 × 消费确定性语义

- `test_revoke_before_consume_denied`：撤销先完成 → DENIED，文件保留。
- `test_consume_before_revoke_allows_inflight_then_no_reuse`：消费先完成 → SUCCESS 副作用落地；随后撤销，再次提交 DENIED，不可重放。
- `test_revoke_race_deterministic`：12 组独立许可 / 文件，Barrier(2) 对齐撤销与消费；严格断言结果 ∈ {SUCCESS, DENIED}、无 FAILED/UNCERTAIN、SUCCESS 组文件已删 / DENIED 组文件保留、每组结束后再提交 DENIED。

## 4. 全量 pytest 原始结果

- 命令：`python -m pytest tests/ -v`（Python 3.13.18，pytest 9.2.0）
- 结果：**107 passed, 1 skipped**（1 skipped 为符号链接创建受环境权限限制自动跳过，与本轮无关）。
- 原始逐条日志：`M5b_r8_pytest_result.txt`。
- 基线 r7：100 passed / 1 skipped；本轮净增 7 个用例。

### 专项结果

| 类别 | 用例 | 结果 |
| --- | --- | --- |
| 自行装配网关删除 | `test_self_assemble_gateway_rejects_delete` | PASSED |
| 自行装配归档替换 | `test_self_assemble_archive_rejects_replace` | PASSED |
| 伪造装配凭证 | `test_forged_assembly_credential_rejected` | PASSED |
| 无公开票据签名接口 | `test_no_public_ticket_signature_interface` | PASSED |
| 上下文动态不缓存 | `test_context_provider_dynamic_not_cached` | PASSED |
| 撤销先于消费 | `test_revoke_before_consume_denied` | PASSED |
| 消费先于撤销后不可复用 | `test_consume_before_revoke_allows_inflight_then_no_reuse` | PASSED |
| 撤销×消费确定性并发 | `test_revoke_race_deterministic` | PASSED |

## 5. 适配器二次验证：如何只接受本次合法入口执行

适配器不再接收裸许可，也不以普通布尔 / 可复制字符串作为放行依据。调用链：

1. **受控装配凭证**：入口在 `__init__` 生成入口身份与进程内秘密，封装为 `AssemblyCredential._new(...)`；适配器 `_assemble(credential)` 先用 `isinstance` 校验类型，裸 `(entry_id, secret)`、自造对象、伪造令牌均拒绝。入口秘密只存在于受控凭证内部，不落到适配器可枚举的字段。
2. **本次执行票据**：许可在入口锁内原子消费后，入口私有 `_sign_ticket` 用入口秘密签发单次 `ExecutionTicket`，绑定许可 ID / 操作 / 目标 / 入口身份。该签名方法不对外暴露，外部无通用签票接口。
3. **适配器受控验签**：适配器通过 `self._assembly.verify_ticket(ticket)` 验签——归属本入口 + HMAC 完整未篡改；再比对操作类型与目标，最后锁内单次消费。伪造入口身份、伪造标签、跨入口票据、二次出示均拒绝。
4. **唯一装配**：适配器由入口内部构造，入口不接收外部实例；自构适配器无法获得合法凭证，不能接入入口替换内部适配器。

### 诚实的保证边界

以上 HMAC 秘密、工厂令牌为进程内随机值，属进程内凭证，不是跨进程加密签名；进程内深内省（直接访问下划线工厂 / 复制内部对象）不在本批显式攻击面之内。不可共享的跨进程装配令牌、跨进程来源签名、调用栈来源校验归 04 专题。

## 6. 撤销与消费的并发语义

- 许可 `consume()` 与 `mark_revoked()` 串行化在同一把许可锁内：先 check（撤销 / 已消费 / 过期 / 次数用尽）再扣减。
- **撤销先完成**：许可置撤销态，随后消费 check 抛 `RevokedError` → `DENIED`，未产生副作用。
- **消费先完成**：check 通过、扣减并置已消费，已进入执行阶段的操作按既定语义完成；之后撤销不改变"不可再次消费"的事实，再次提交 → `DENIED`。
- 并发用例按上述语义逐条断言，不用宽松布尔表达式掩盖多次成功；`UNCERTAIN` 仍须人工复核，不得当失败自动重试。

## 7. 上下文生产接入边界（未验收项）

- 当前 `SecurityContext` 为隔离内存最小实现：模式 / 授权来自快照或可选 `provider` 回调；每次读取当前值，签发器 / 入口不缓存启动快照。
- 生产接入前置条件（04 专题）：定义统一上下文提供者接口（运行模式来源、授权范围来源、授权撤销 / 变更事件订阅），由 AppContext 装配注入；落地前不宣称生产模式 / 授权实时联动已验收。
- 上下文不可获取、提供者抛异常或状态不确定 → 保守拒绝受保护操作。
- 本批不提前引入上下文持久化、多端授权同步。

## 8. 隔离与未触碰说明

- 正式库 `F:\NCM\data\Database\library.db`：919,183,360 字节，LastWriteTime 2026/12/18 15:54:33，本轮未写入。
- 正式数据根 `F:\NCM\data` 只读；旧版 `app/`、`dev/` 工程改动保持未暂存，未纳入本次提交。
- 测试全部使用 pytest `tmp_path` 隔离目录；未连真实云端。
- 本次提交 `git add` 仅限 `ncm2/src`、`ncm2/tests`；提交内无旧版工程文件混入。

## 9. 归后续专题（本轮未做）

- 04：上下文提供者接口、许可 / 授权持久化、不可共享跨进程装配令牌、跨进程来源签名、调用栈来源校验。
- 02：正式库迁移；03：任务并发上限；07：归档校验粒度。
- 远端写入、云端删除 / 覆盖 / MOVE、不可逆操作本批仍未开放。
