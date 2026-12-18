# NCM2 基础层 M5b r10 · 审查索引（装配信任边界收口）

> 用途：供技术督导 / ChatGPT 复核 r9 复审指出的 P0 装配凭证真实来源问题——可导入工厂令牌、外部可指定适配器身份——是否闭环，是否满足进入 M6 条件。
> 审核基线提交：`2875b81`（r9）；本轮新提交：`070ffd7`（在基线之上独立提交，未覆盖 23b011f / 395228a / 993896a / 2875b81）。
> 本目录只整理现有实现与证据，未为本轮审查临时修改业务代码；正式库、正式数据、旧版工程未触碰。

## 1. 结论速览

- 测试：`python -m pytest tests/ -v`（Python 3.13.18，pytest 9.2.0）→ **113 passed, 1 skipped**；r9 为 111 passed / 1 skipped，净增 2 个用例。
- 提交规模：5 files changed, 101 insertions(+), 53 deletions(-)，全部位于 `ncm2/`。
- 隔离：测试走 pytest `tmp_path`；正式库 `library.db`（919,183,360 字节，2026/12/18 15:54:33）未变；未连真实云端。
- 上下文单次快照为 r9 已通过项，本轮未改 `sec_context.py`。

## 2. 目录结构与材料用途

```
_tmp-ncm2-r10/
├── README_r10_审查索引.md                 # 本文件：导航、入口、测试方式、修复要点
├── M5b_r10_装配信任边界交付说明.md        # 正式交付说明：信任链、公开 API 边界、Python 同进程边界、隔离
├── M5b_r10_fix_full.diff                 # 2875b81..070ffd7 完整修复 patch
├── M5b_r10_pytest_result.txt             # 全量 pytest 逐条原始结果
├── M5b_r10_attack_and_boundary_result.txt # 攻击链 / 令牌探针 / 公开边界定向结果
├── src/ncm2/
│   ├── context.py  config.py
│   ├── core/
│   │   ├── local_gateway.py              # 【关键】适配器不接受外部身份参数；装配只接受入口内部受控凭证
│   │   ├── archive_storage.py             # 同构
│   │   ├── hash_service.py  path_guard.py  backup_storage.py
│   ├── security/
│   │   ├── entry_point.py                # 【关键入口】内部建句柄/凭证、内部构造适配器、私有签票、单次快照核对
│   │   ├── sec_context.py                # 单次快照（本轮未改）
│   │   ├── ticket.py                     # 【关键】移除可导入工厂令牌；AssemblyCredential 持入口私有句柄；ExecutionTicket
│   │   ├── issuer.py  permit.py  result.py  entry.py  errors.py
│   └── db/  tasks/
└── tests/
    ├── test_entry_point.py               # 【关键测试】令牌不可导入探针 / 公开 API 边界 / 两条完整攻击链 / 正常成功执行 / 并发与撤销消费
    ├── test_gateway.py  test_archive.py  test_permit.py  test_context.py  等回归
```

## 3. 建议阅读顺序

1. `security/ticket.py` → 工厂令牌常量如何移除；`_AssemblyHandle` 如何由入口私有创建；凭证为何不能经公开途径构造。
2. `security/entry_point.py` → 句柄与凭证内部闭环、适配器内部构造、公开面仅 `issue_permit` / `execute`。
3. `core/local_gateway.py` / `core/archive_storage.py` → 适配器不再接收外部身份参数。
4. `tests/test_entry_point.py` → 令牌探针、公开边界、两条攻击链与闸门一一对应。

## 4. 本轮修复对应复审意见

| 复审问题 | 级别 | 落点 |
| --- | --- | --- |
| 模块级 `_FACTORY_TOKEN` 可直接导入；外部自选身份构造凭证；适配器 `expected_entry_id` 可自控；自造秘密签票直调受保护操作 | P0 | 移除可导入工厂令牌；装配授权改为入口实例私有句柄；凭证构造收进入口内部闭环；适配器去掉外部身份参数；新增令牌不可导入探针与公开 API 边界测试；两条完整攻击链走真实路径，断言文件未删 / 旧归档未变 |

## 5. 测试运行方式

```bash
# 解释器：Python 3.13.18，pytest 9.2.0，工作目录 ncm2 隔离工程根
python -m pytest tests/ -v
# 定向：攻击链 / 令牌探针 / 公开边界
pytest tests/test_entry_point.py -v -k "attack_chain or no_importable or public_api or self_assemble or forged or no_public"
```

全部用例使用隔离临时目录，不接触正式库、正式资料目录与真实云端。

## 6. 审查重点（是否满足进入 M6）

1. 是否还存在可被外部直接 import 的装配授权常量 / 秘密；
2. 业务层公开接口能否取得适配器、凭证、句柄或装配 / 签票能力；
3. 自构适配器、自造身份秘密、伪造票据能否在自构适配器上执行；真实副作用是否被阻止；
4. 合法入口装配后的正常删除 / 归档替换是否仍然成功（不靠全面拒绝假装安全）；
5. 上下文单次快照是否保持；原有功能是否全部回归通过；正式数据与旧版工程是否隔离。

## 7. 诚实边界（勿夸大为加密级 / 抗内省）

- 本模块防业务层经**正常公开接口**绕过入口；Python 同进程内省 / 任意代码执行不在本批抵御范围。
- HMAC 秘密、句柄为进程内 / 实例内凭证，不是跨进程加密签名；跨进程装配令牌、来源签名、调用栈校验归 04 专题。
- 远端下载、云端写入 / 删除 / 覆盖 / MOVE、不可逆操作本批仍未开放。

## 8. 仓库使用说明

本仓库为借用临时区，用完待清理；除 `_tmp-ncm2*` 目录外未改动仓库其他文件。
