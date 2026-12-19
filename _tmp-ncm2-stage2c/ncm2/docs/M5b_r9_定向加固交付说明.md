# M5b r9 定向加固 · 交付说明

> 审核基线：`993896a`（r8）
> 本轮新提交：`2875b81`（在基线之上独立提交，未覆盖 23b011f / 395228a / 993896a 原始提交）
> 分支：`feat/ncm2-base`。本轮只做 P0 装配凭证自造绕过与 P1 上下文双重读取竞态两项定向修补，不重写 M5b、不扩大成全项目重构、不提前开发 M6。
> 测试与启动全部走隔离临时目录；正式库、正式数据、旧版工程未触碰。

## 1. 修复结论对照

| 审核问题 | 级别 | 处置 |
| --- | --- | --- |
| `AssemblyCredential._new()` 类工厂方法可被普通调用方直接调用，无需工厂令牌即可自造合法类型凭证；随后自构适配器、自造秘密伪造 HMAC 票据、直调 delete / safe_replace 绕过入口（gateway 与 archive 同类风险） | P0 | 移除可被外部调用的 `_new` 工厂方法；凭证构造只接受模块级随机工厂令牌；适配器装配在类型校验之外再做**入口身份配对**（凭证 `entry_id` 必须等于适配器预期身份）；外部直接实例化的适配器预期身份为 `None`，任何凭证都无法配对；入口秘密封存于凭证内部不外露 |
| `covers()` 内部再次调用 `current()` 回读 provider，模式校验与授权校验可能落在不同时间点的快照上 | P1 | 一次执行只 `current()` 读取一次快照；`covers(required_authorization, current_authorization)` 改为必填快照授权参数，方法内不再调用 provider / `current()`；模式与授权比对基于同一份快照；上下文不可获取或读取异常仍默认拒绝 |

保留的既有能力：受控签发、许可 HMAC 完整性与不可变字段、单次消费与撤销、对象哈希复核（TOCTOU）、四级结果分级、远端 / 不可逆默认拒绝、适配器唯一装配、撤销×消费确定性并发语义、独立当前安全上下文及其生产接入边界标注。**未删除原有测试，未降低已有断言，未绕开真实执行路径。**

## 2. 修改文件清单（6 个，159 insertions / 26 deletions）

| 文件 | 本轮改动 |
| --- | --- |
| `src/ncm2/security/ticket.py` | 移除 `AssemblyCredential._new` 类工厂方法；凭证 `__slots__` 封存入口身份与秘密；保留模块级随机工厂令牌 `_FACTORY_TOKEN`（不导出、不可由命名约定推断）、`verify_ticket` 受控验签、`ExecutionTicket` 与 `new_entry_secret`；模块级公开 `sign_ticket` 在 r8 已移除，本轮确认不存在 |
| `src/ncm2/security/entry_point.py` | 凭证改为直接 `AssemblyCredential(entry_id, secret, factory_token=_FACTORY_TOKEN)`；构造适配器时把本入口身份作为 `expected_entry_id` 传入；执行内只读取一次上下文快照，`covers(permit.authorization, ctx_auth)` 与 `permit.check(..., mode=ctx_mode, authorization=ctx_auth)` 共用该快照 |
| `src/ncm2/core/local_gateway.py` | 构造函数新增 `expected_entry_id` 参数；`_assemble` 两道校验：`isinstance` + 凭证身份与预期身份配对，身份不符抛 `AdapterNotAssembledError`；外部直构适配器预期身份为 `None` |
| `src/ncm2/core/archive_storage.py` | 同构：构造函数新增 `expected_entry_id`，`_assemble` 类型校验 + 入口身份配对 |
| `src/ncm2/security/sec_context.py` | `covers(required_authorization, current_authorization)` 改为必填快照授权参数，方法内不再回读 provider；补注释说明单次快照一致性口径 |
| `tests/test_entry_point.py` | 新增 P0 完整攻击链两例（gateway / archive）、P1 单次快照计数一例、上下文切换后读新快照一例；既有 r8 攻击用例与并发用例全部保留 |

未改动：`permit.py`、`issuer.py`、`result.py`、`entry.py`、`hash_service.py`、`path_guard.py`、`db/*`、`backup_storage.py`、`test_gateway.py`、`test_archive.py`、`test_permit.py`。

## 3. 完整攻击链测试代码

完整代码见随包 `tests/test_entry_point.py`。本轮新增的两条完整攻击链均走通真实副作用路径，断言目标文件 / 旧归档未被删除或覆盖。

### 3.1 网关完整攻击链（`test_full_attack_chain_self_built_gateway_rejected`）

1. 直接 `LocalFileGateway(guard, hs)` 自构适配器，不写入预期入口身份；写入目标文件 `rogue.bin = b"x"`。
2. 断言 `AssemblyCredential` 不存在 `_new` 工厂方法（`not hasattr(..., "_new")`）。
3. 自行生成随机身份 `attacker-entry` 与随机秘密，凭随机工厂令牌直接构造凭证 → `AdapterNotAssembledError`（工厂令牌不符）。
4. 用自造身份与伪造标签 `"0"*64` 经 `ExecutionTicket._signed(...)` 伪造一张“匹配”票据。
5. 绕过入口直调 `rogue.delete(target, forged)` → `AdapterNotAssembledError`。
6. 断言 `target.exists()`，文件未被删除。

### 3.2 归档完整攻击链（`test_full_attack_chain_self_built_archive_rejected`）

1. 直接 `ArchiveStorage(guard, hs, stage_dir)` 自构适配器；暂存 `s.bin = b"new"`；目标归档 `pkg.zip = b"old"`。
2. 断言无 `_new`；随机令牌构造凭证被拒。
3. 伪造票据后直调 `rogue.safe_replace(target, staged, forged)` → `AdapterNotAssembledError`。
4. 断言 `target.read_bytes() == b"old"`，旧归档内容未改变。

### 3.3 单次快照与切换快照用例

- `test_execution_reads_context_snapshot_once`：可控 provider 计数；签发后记录读数，执行后断言执行阶段 provider 只被调用 **1 次**；结果 `SUCCESS`，目标文件已删。证明一次执行只读取一次上下文，模式与授权同快照。
- `test_context_change_next_execution_reads_new_snapshot`：切换前签发绑定 `local/rw` 快照的许可；上下文切到 `office/ro` 后执行，读取新快照，旧许可模式不符 → `DENIED`，文件保留。

既有保留的攻击用例：`test_self_assemble_gateway_rejects_delete`、`test_self_assemble_archive_rejects_replace`、`test_forged_assembly_credential_rejected`、`test_no_public_ticket_signature_interface`（本轮补充 `_new` 不存在断言）。

## 4. 全量 pytest 原始结果

- 命令：`python -m pytest tests/ -v`（Python 3.13.18，pytest 9.2.0，SQLAlchemy 2.1.9）
- 结果：**111 passed, 1 skipped**（1 skipped 为符号链接创建受环境权限限制自动跳过，与本轮无关）。
- 原始逐条日志：`M5b_r9_pytest_result.txt`。
- 基线 r8：107 passed / 1 skipped；本轮净增 4 个用例（2 攻击链 + 1 单次快照 + 1 切换快照）。

### 4.1 自行装配适配器攻击 / 快照定向结果

命令：`pytest tests/test_entry_point.py -v -k "attack_chain or snapshot_once or new_snapshot or self_assemble or forged or no_public_ticket"`

```
tests/test_entry_point.py::test_forged_permit_rejected PASSED
tests/test_entry_point.py::test_forged_trusted_marker_rejected PASSED
tests/test_entry_point.py::test_forged_ticket_rejected PASSED
tests/test_entry_point.py::test_self_assemble_gateway_rejects_delete PASSED
tests/test_entry_point.py::test_self_assemble_archive_rejects_replace PASSED
tests/test_entry_point.py::test_forged_assembly_credential_rejected PASSED
tests/test_entry_point.py::test_no_public_ticket_signature_interface PASSED
tests/test_entry_point.py::test_full_attack_chain_self_built_gateway_rejected PASSED
tests/test_entry_point.py::test_full_attack_chain_self_built_archive_rejected PASSED
tests/test_entry_point.py::test_execution_reads_context_snapshot_once PASSED
tests/test_entry_point.py::test_context_change_next_execution_reads_new_snapshot PASSED
====================== 11 passed, 33 deselected in 0.22s ======================
```

### 4.2 撤销与消费确定性并发测试结果（沿用 r8，本轮保留未改）

| 用例 | 语义 | 结果 |
| --- | --- | --- |
| `test_revoke_before_consume_denied` | 撤销先完成 → DENIED，文件保留 | PASSED |
| `test_consume_before_revoke_allows_inflight_then_no_reuse` | 消费先完成 → 已进入执行阶段可完成；之后撤销不可再次消费 | PASSED |
| `test_revoke_race_deterministic` | Barrier 对齐撤销与消费竞态；严格断言结果 ∈ {SUCCESS, DENIED}、无 FAILED/UNCERTAIN、副作用与文件状态一致、结束后再提交 DENIED | PASSED |
| `test_concurrent_consume_at_most_one_success` | 并发消费至多一次成功 | PASSED |
| `test_cross_entry_concurrent_same_permit` | 跨入口并发同一许可不得重复成功 | PASSED |

## 5. 修复后的装配信任链

1. **入口实例自建身份与秘密**：`ProtectedOperationEntry.__init__` 生成 `_entry_id`（uuid4）与 `_entry_secret`（进程内随机 32 字节），二者不暴露为可枚举字段。
2. **受控凭证只能由入口经模块级工厂令牌构造**：`AssemblyCredential` 没有可被普通调用方直接调用的工厂类方法；构造必须传入与模块级随机 `_FACTORY_TOKEN` 常量比对一致的令牌，外部随机令牌直接拒绝。凭证封存身份与秘密，仅经 `verify_ticket` 受控验签。
3. **适配器绑定入口身份**：入口内部构造 `LocalFileGateway` / `ArchiveStorage` 时把本入口身份写入适配器的 `expected_entry_id`；`_assemble(credential)` 先校验类型，再校验 `credential.entry_id == self._expected_entry_id`。外部直接实例化的适配器 `expected_entry_id is None`，类型再合法、身份也无法配对，装配被拒。
4. **票据签发保持入口私有**：单次 `ExecutionTicket` 由入口私有 `_sign_ticket` 用封存秘密 HMAC 签发；模块不导出通用签名函数。自构适配器既无法合法装配，也无法通过自造身份 / 秘密 / 伪造标签的票据进入执行。
5. **适配器受控验签**：已装配适配器经凭证 `verify_ticket` 复核归属本入口 + 完整性未篡改，再比对操作类型与目标，最后锁内单次消费。

### 威胁边界与诚实保证

- 本批防线不依赖方法名下划线约定作为访问控制：`_new` 已移除；外部自构适配器在**身份配对**这一道即被拒，而不是只靠类型 `isinstance`。
- HMAC 秘密、工厂令牌为进程内随机值，属进程内凭证，不是跨进程加密签名。不可共享的跨进程装配令牌、跨进程来源签名、调用栈来源校验归 04 专题；本批不宣称以上跨进程能力已实现。

## 6. 上下文快照如何保证一致

- 一次执行内，`execute` 先调用一次 `self._context.current()` 得到 `(ctx_mode, ctx_auth)`，本次执行后续所有模式 / 授权判断都使用这两个值。
- `covers(required_authorization, current_authorization)` 不再内部调用 provider 或 `current()`，只对传入的 `current_authorization` 做等级比较；`permit.check(..., mode=ctx_mode, authorization=ctx_auth)` 也使用同一快照。模式校验与授权校验不会落在不同时间点。
- provider 不可用、抛异常或状态不确定时，`current()` 收敛为 `SecurityContextUnavailableError`，执行默认拒绝。
- 快照不被签发器 / 入口永久缓存：上下文动态变化后，下一次执行重新读取新快照；绑定旧快照的许可在要素复核时即被拒绝（见 `test_context_change_next_execution_reads_new_snapshot`）。

## 7. 隔离与未触碰说明

- 正式库 `F:\NCM\data\Database\library.db`：919,183,360 字节，LastWriteTime 2026/12/18 15:54:33，本轮未写入。
- 正式数据根 `F:\NCM\data` 只读；旧版 `app/`、`dev/` 工程既有改动保持未暂存，未纳入本次提交。
- 测试全部使用 pytest `tmp_path` 隔离目录；未连真实云端。
- 本次提交 `git add` 仅限 `ncm2/src`、`ncm2/tests`；提交内无旧版工程文件、无正式数据混入。
- 历史提交 `23b011f`、`395228a`、`993896a` 原样保留，本轮未覆盖、未变基。

## 8. 归后续专题（本轮未做）

- 04：上下文提供者接口（运行模式 / 授权来源、撤销 / 变更事件订阅）、许可 / 授权持久化、不可共享跨进程装配令牌、跨进程来源签名、调用栈来源校验。
- 02：正式库迁移；03：任务并发上限；07：归档校验粒度。
- 远端下载、云端写入 / 删除 / 覆盖 / MOVE、不可逆操作本批仍未开放。
