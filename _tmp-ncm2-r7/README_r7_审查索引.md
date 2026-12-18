# NCM2 基础层 M5b 复审加固 · 审查索引（批次 r7）

> 用途：供技术督导 / ChatGPT 核验 M5b 三项 P0/P1 问题是否修复、是否满足进入 M6 的条件。
> 审核基线提交：`23b011fc2313714021421fb78fa8461558f0ab91`；本轮新提交：`395228a56d7e1c18fcf58b9a0a6914300ff19c28`（在基线之上独立提交，未覆盖原基线）。
> 本目录只整理现有实现与证据，未为本轮审查临时修改业务代码；正式库、正式数据、旧版工程未触碰。

## 1. 结论速览

- 测试：`python -m pytest tests/ -v`（Python 3.13.18，pytest 9.2.0）→ **100 passed, 1 skipped**；基线 84 passed / 1 skipped，本轮净增 16 个安全用例。
- 提交规模：14 files changed, 1039 insertions(+), 280 deletions(-)，全部位于 `ncm2/` 内。
- 隔离：测试走 pytest `tmp_path`；正式库 `library.db`（919,183,360 字节）LastWriteTime 未变；未连真实云端。

## 2. 目录结构与材料用途

```
_tmp-ncm2-r7/
├── README_r7_审查索引.md                 # 本文件：导航、入口、测试方式、修复要点
├── M5b_r7_复审加固交付说明.md             # 正式交付说明：清单、调用链、二次验证、UNCERTAIN、隔离边界
├── M5b_r7_fix_full.diff                 # 23b011f..395228a 完整修复 patch
├── M5b_r7_pytest_result.txt              # 全量 pytest 逐条结果
├── src/ncm2/
│   ├── context.py                        # AppContext 装配：上下文 → 签发器 → 入口（适配器内部装配）
│   ├── core/
│   │   ├── local_gateway.py             # 本地网关：内部装配 + 单次票据校验
│   │   ├── archive_storage.py            # 归档存储：内部装配 + 单次票据校验
│   │   ├── hash_service.py               # 原始字节 SHA256（未改，供上下文）
│   │   └── path_guard.py                # 路径守卫（未改，供 TOCTOU 复核）
│   └── security/
│       ├── __init__.py                  # 安全层导出
│       ├── entry_point.py               # 【关键入口】统一执行入口：真伪/完整性 → 上下文 → 要素 → TOCTOU → 消费 → 签票据 → 分发
│       ├── issuer.py                    # 受控签发器：机内秘密 HMAC、verify 复核、撤销
│       ├── permit.py                    # 许可：不可变权限字段、完整性载荷、状态机、原子消费
│       ├── sec_context.py                # 【新增】独立当前安全上下文：模式/授权/可用性
│       ├── ticket.py                     # 【新增】单次执行凭证：入口签名、归属校验、单次消费
│       ├── result.py                    # 四级结果 SUCCESS/DENIED/FAILED/UNCERTAIN（未改）
│       ├── entry.py                      # M5a 契约占位（未改）
│       └── errors.py                    # 拒绝错误类型（含本轮新增 4 类）
└── tests/
    ├── test_entry_point.py              # 【关键测试】伪造/篡改/绕过/上下文/并发/异常专项
    ├── test_gateway.py                  # 未装配直构造拒绝、无票据直调拒绝
    ├── test_archive.py                  # 归档未装配拒绝、无票据直调拒绝
    ├── test_permit.py                   # 要素校验与消费状态机回归
    └── test_context.py                  # 装配容器与隔离路径回归
```

## 3. 建议阅读顺序

1. `security/sec_context.py` → 独立上下文如何提供当前模式/授权。
2. `security/permit.py` → 权限字段不可变与完整性载荷。
3. `security/issuer.py` → 签发器秘密、HMAC 签发与 `verify` 复核。
4. `security/ticket.py` → 单次执行凭证结构与签名。
5. `security/entry_point.py` → 主闸门完整顺序与票据分发。
6. `core/local_gateway.py` / `core/archive_storage.py` → 适配器侧装配与票据二次验证。
7. `tests/test_entry_point.py` → 用例与闸门一一对应。

## 4. 本轮修复对应审核意见

| 审核问题 | 落点 |
| --- | --- |
| P0 许可可伪造 / 字段可改 | `permit.py` 不可变字段 + 完整性载荷；`issuer.py` HMAC `verify`；伪造标记/篡改/跨签发器用例拒绝 |
| P0 适配器装配可伪造 / 可绕过 | 移除外部装配开关；`ticket.py` 单次凭证；适配器只认本入口票据；直构造/绕过/伪造票据/自构实例用例拒绝 |
| P1 模式/授权缺独立校验 | `sec_context.py`；执行从当前上下文读取，上下文缺失/异常默认拒绝；切换/缩小/不可用/提供者异常用例 |
| P1 并发与异常 | 跨入口并发、撤销×消费、UNCERTAIN 不可重试、两许可同目标串行用例 |

## 5. 测试运行方式

```bash
# 解释器：Python 3.13.18，pytest 9.2.0，工作目录 ncm2 隔离工程根
python -m pytest tests/ -v
```

- 全部用例使用隔离临时目录，不接触正式库、正式资料目录与真实云端。

## 6. 审查重点（是否满足进入 M6）

1. 许可是否不可伪造、不可篡改、不可跨签发器复用；
2. 适配器是否无法被业务层绕过入口直调；装配与票据是否不能被复制/伪造；
3. 当前模式与授权是否经独立上下文核对，上下文异常是否保守拒绝；
4. 并发消费、撤销、异常中断是否有明确拒绝或安全恢复；UNCERTAIN 是否不可自动重试；
5. 原有功能是否全部回归通过；正式数据与旧版工程是否保持隔离。

## 7. 诚实边界（勿夸大为加密级凭证）

- HMAC 秘密 / 入口秘密为进程内随机值，属进程内凭证，不是跨进程加密签名；强隔离依赖签发器/入口实例不流出业务层。
- 不可共享装配令牌、跨进程来源签名、调用栈来源校验归 04 专题；本轮未提前引入。
- 远端写入、云端删除/覆盖/MOVE、不可逆操作本批仍未开放。

## 8. 仓库使用说明

本仓库为借用临时区，用完待清理；除 `_tmp-ncm2*` 目录外未改动仓库其他文件。
