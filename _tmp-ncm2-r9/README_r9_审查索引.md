# NCM2 基础层 M5b r9 · 审查索引（定向修补）

> 用途：供技术督导 / ChatGPT 复核 r8 复审指出的 P0 装配凭证可经公开工厂方法自造绕过、P1 上下文双重读取竞态是否彻底修复，是否满足进入 M6 条件。
> 审核基线提交：`993896a`（r8）；本轮新提交：`2875b81`（在基线之上独立提交，未覆盖 23b011f / 395228a / 993896a）。
> 本目录只整理现有实现与证据，未为本轮审查临时修改业务代码；正式库、正式数据、旧版工程未触碰。

## 1. 结论速览

- 测试：`python -m pytest tests/ -v`（Python 3.13.18，pytest 9.2.0）→ **111 passed, 1 skipped**；r8 为 107 passed / 1 skipped，净增 4 个用例。
- 提交规模：6 files changed, 159 insertions(+), 26 deletions(-)，全部位于 `ncm2/`。
- 隔离：测试走 pytest `tmp_path`；正式库 `library.db`（919,183,360 字节，LastWriteTime 2026/12/18 15:54:33）未变；未连真实云端。

## 2. 目录结构与材料用途

```
_tmp-ncm2-r9/
├── README_r9_审查索引.md                 # 本文件：导航、入口、测试方式、修复要点
├── M5b_r9_定向加固交付说明.md            # 正式交付说明：清单、装配信任链、快照一致性、并发语义、隔离边界
├── M5b_r9_fix_full.diff                 # 993896a..2875b81 完整修复 patch
├── M5b_r9_pytest_result.txt             # 全量 pytest 逐条原始结果
├── M5b_r9_attack_and_snapshot_result.txt # 攻击链 / 单次快照定向用例结果
├── src/ncm2/
│   ├── context.py                        # AppContext 装配（未改，隔离上下文标注）
│   ├── core/
│   │   ├── local_gateway.py              # 【关键】类型校验 + 入口身份配对装配 + 受控验签
│   │   ├── archive_storage.py           # 同构身份配对装配 + 受控验签
│   │   ├── hash_service.py               # SHA256（未改）
│   │   ├── path_guard.py                 # 路径守卫（未改）
│   │   └── backup_storage.py
│   ├── security/
│   │   ├── __init__.py
│   │   ├── entry_point.py                # 【关键入口】身份与秘密自建、凭证经工厂令牌构造、身份下传适配器、单次快照核对、私有签票、分发
│   │   ├── issuer.py                    # 受控签发器（未改）
│   │   ├── permit.py                    # 许可不可变字段 / 完整性 / 状态机（未改）
│   │   ├── sec_context.py               # 【关键】单次快照；covers 不再回读 provider
│   │   ├── ticket.py                     # 【关键】AssemblyCredential 无公开工厂方法、封存身份秘密；ExecutionTicket 单次凭证
│   │   ├── result.py                    # 四级结果（未改）
│   │   ├── entry.py                      # M5a 契约占位（未改）
│   │   └── errors.py
│   ├── db/  tasks/  config.py
└── tests/
    ├── test_entry_point.py              # 【关键测试】完整攻击链 gateway/archive、单次快照计数、切换快照、既有并发与边界用例
    ├── test_gateway.py  test_archive.py  test_permit.py  test_context.py  等回归
```

## 3. 建议阅读顺序

1. `security/ticket.py` → `AssemblyCredential` 为何没有可被普通调用方调用的工厂方法、身份与秘密如何封存、`verify_ticket` 受控验签。
2. `security/entry_point.py` → 入口自建身份 / 秘密、经工厂令牌构造凭证、把身份下传适配器、执行内单次读取上下文快照、私有 `_sign_ticket`。
3. `core/local_gateway.py` / `core/archive_storage.py` → `_assemble` 类型校验 + 入口身份配对两道闸门。
4. `security/sec_context.py` → `covers(required, current_auth)` 使用传入快照，不再回读 provider。
5. `tests/test_entry_point.py` → 两条完整攻击链与快照计数用例，与闸门一一对应。

## 4. 本轮修复对应复审意见

| 复审问题 | 级别 | 落点 |
| --- | --- | --- |
| `AssemblyCredential._new()` 可被普通调用方直接调用，自造合法凭证后自构适配器、自造秘密伪造 HMAC 票据直调 delete / safe_replace | P0 | 移除 `_new` 工厂方法；构造只认模块级随机工厂令牌；适配器装配在类型之外再做身份配对；外部直构适配器预期身份为 `None`，无法配对；两条完整攻击链走真实路径，断言文件未删 / 旧归档未变 |
| `covers()` 内部再次 `current()` 回读 provider，模式与授权可能落在不同快照 | P1 | 一次执行只读一次快照；`covers` 与 `permit.check` 共用同一 `ctx_mode/ctx_auth`；`covers` 不再调用 provider；计数用例断言执行阶段只读一次；切换后下次执行读新快照拒绝旧许可 |

## 5. 测试运行方式

```bash
# 解释器：Python 3.13.18，pytest 9.2.0，工作目录 ncm2 隔离工程根
python -m pytest tests/ -v
# 定向：攻击链 / 快照
pytest tests/test_entry_point.py -v -k "attack_chain or snapshot_once or new_snapshot or self_assemble or forged or no_public_ticket"
```

全部用例使用隔离临时目录，不接触正式库、正式资料目录与真实云端。

## 6. 审查重点（是否满足进入 M6）

1. 外部能否直接调工厂方法自造合法装配凭证；自构适配器能否装配成功；
2. 适配器装配是否不只检查类型，还校验凭证归属本入口；身份不符是否拒绝；
3. 自造身份 / 秘密 / 伪造标签的票据能否在自构适配器上执行；真实副作用是否被阻止；
4. 一次执行内模式校验与授权校验是否基于同一份上下文快照，是否存在二次回读；
5. 上下文切换后旧许可是否失效，新执行是否读取新快照；
6. 原有功能是否全部回归通过；正式数据与旧版工程是否保持隔离。

## 7. 诚实边界（勿夸大为加密级凭证）

- HMAC 秘密 / 工厂令牌为进程内随机值，属进程内凭证，不是跨进程加密签名。
- 不可共享跨进程装配令牌、跨进程来源签名、调用栈来源校验归 04 专题；本批不宣称以上跨进程能力已实现。
- 远端下载、云端写入 / 删除 / 覆盖 / MOVE、不可逆操作本批仍未开放。

## 8. 仓库使用说明

本仓库为借用临时区，用完待清理；除 `_tmp-ncm2*` 目录外未改动仓库其他文件。
