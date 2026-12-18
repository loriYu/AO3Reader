# NCM2 基础层 M5b r8 · 审查索引（最后一轮定向修补）

> 用途：供技术督导 / ChatGPT 复核 r7 复审指出的 P0 适配器自行装配绕过、P1 上下文生产边界、P1 撤销×消费并发语义是否修复，是否满足进入 M6 条件。
> 审核基线提交：`395228a56d7e1c18fcf58b9a0a6914300ff19c28`；本轮新提交：`993896a`（在基线之上独立提交，未覆盖 23b011f / 395228a）。
> 本目录只整理现有实现与证据，未为本轮审查临时修改业务代码；正式库、正式数据、旧版工程未触碰。

## 1. 结论速览

- 测试：`python -m pytest tests/ -v`（Python 3.13.18，pytest 9.2.0）→ **107 passed, 1 skipped**；r7 为 100 passed / 1 skipped，净增 7 个用例。
- 提交规模：7 files changed, 296 insertions(+), 74 deletions(-)，全部位于 `ncm2/`。
- 隔离：测试走 pytest `tmp_path`；正式库 `library.db`（919,183,360 字节）LastWriteTime 未变；未连真实云端。

## 2. 目录结构与材料用途

```
_tmp-ncm2-r8/
├── README_r8_审查索引.md                 # 本文件：导航、入口、测试方式、修复要点
├── M5b_r8_定向加固交付说明.md            # 正式交付说明：清单、调用链、二次验证、并发语义、隔离边界
├── M5b_r8_fix_full.diff                 # 395228a..993896a 完整修复 patch
├── M5b_r8_pytest_result.txt             # 全量 pytest 逐条原始结果
├── src/ncm2/
│   ├── context.py                        # AppContext 装配：隔离上下文标注、入口内部装配适配器
│   ├── core/
│   │   ├── local_gateway.py             # 受控凭证装配 + 受控验签
│   │   ├── archive_storage.py            # 同构受控凭证装配 + 受控验签
│   │   ├── hash_service.py               # SHA256（未改，供上下文）
│   │   └── path_guard.py                # 路径守卫（未改，供 TOCTOU 复核）
│   └── security/
│       ├── __init__.py
│       ├── entry_point.py               # 【关键入口】受控装配 + 私有票据签发 + 上下文核对 + 原子消费 + 分发
│       ├── issuer.py                    # 受控签发器（未改）
│       ├── permit.py                    # 许可不可变字段 / 完整性 / 状态机（未改）
│       ├── sec_context.py                # 独立上下文 + 生产接入边界标注
│       ├── ticket.py                     # 【关键】AssemblyCredential 受控装配凭证 + ExecutionTicket 单次凭证
│       ├── result.py                    # 四级结果（未改）
│       ├── entry.py                      # M5a 契约占位（未改）
│       └── errors.py
└── tests/
    ├── test_entry_point.py              # 【关键测试】自行装配攻击 / 伪造凭证 / 无公开签票接口 / 动态快照 / 确定性并发
    ├── test_gateway.py                  # 未装配 / 无凭证直调拒绝边界
    ├── test_archive.py                  # 归档未装配 / 无凭证直调拒绝边界
    ├── test_permit.py                   # 要素校验与消费状态机回归
    └── test_context.py                  # 装配容器与隔离路径回归
```

## 3. 建议阅读顺序

1. `security/ticket.py` → `AssemblyCredential` 受控装配凭证如何封闭构造、`verify_ticket` 受控验签。
2. `security/entry_point.py` → 内部装配、私有 `_sign_ticket`、主闸门顺序。
3. `core/local_gateway.py` / `core/archive_storage.py` → 装配类型校验与受控验签。
4. `security/sec_context.py` → 上下文动态读取与生产接入边界标注。
5. `tests/test_entry_point.py` → 攻击与并发用例与闸门一一对应。

## 4. 本轮修复对应复审意见

| 复审问题 | 落点 |
| --- | --- |
| P0 适配器可自行装配、自签票据绕过入口 | `AssemblyCredential` 类型封闭；`_assemble` 拒绝裸身份 / 秘密 / 自造对象；签名收归入口私有；适配器经受控凭证验签；4 个攻击用例拒绝并断言文件未被删 / 换 |
| P1 上下文生产接入边界不清 | 隔离实现 / provider 回调标注；04 专题提供者接口前置条件；动态不缓存；旧许可随上下文变化失效；不宣称生产联动已验收 |
| P1 撤销×消费并发断言宽松 | Barrier 确定性编排；撤销先→DENIED；消费先→可完成但不可复用；严格断言副作用对应关系，无 FAILED/UNCERTAIN 混入 |

## 5. 测试运行方式

```bash
# 解释器：Python 3.13.18，pytest 9.2.0，工作目录 ncm2 隔离工程根
python -m pytest tests/ -v
```

全部用例使用隔离临时目录，不接触正式库、正式资料目录与真实云端。

## 6. 审查重点（是否满足进入 M6）

1. 自构适配器能否通过自行装配 / 自签票据执行受保护操作（应被拒绝，目标文件保留）；
2. 装配凭证是否不可由普通调用方自行创建，适配器是否不持有可伪造的秘密字段；
3. 票据签发是否不对外暴露通用接口；
4. 上下文是否独立、动态、不缓存启动快照；生产接入边界是否清楚标注；
5. 撤销 / 消费先后语义是否明确，并发断言是否严格；
6. 原有功能是否全部回归通过；正式数据与旧版工程是否保持隔离。

## 7. 诚实边界（勿夸大为加密级凭证）

- HMAC 秘密 / 工厂令牌为进程内随机值，属进程内凭证，不是跨进程加密签名；进程内深内省不在本批显式攻击面之内。
- 不可共享跨进程装配令牌、跨进程来源签名、调用栈来源校验归 04 专题。
- 远端写入、云端删除 / 覆盖 / MOVE、不可逆操作本批仍未开放。

## 8. 仓库使用说明

本仓库为借用临时区，用完待清理；除 `_tmp-ncm2*` 目录外未改动仓库其他文件。
