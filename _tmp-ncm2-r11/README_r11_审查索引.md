# NCM2 基础层 M5b r11 · 审查索引（装配凭证真实来源收口）

> 用途：供技术督导 / ChatGPT 复核 r10 复审指出的 P0——`_AssemblyHandle` 仍可被外部直接导入并 `__init__` 构造真实类型句柄，进而自造凭证绕过统一入口——是否闭环，是否满足进入 M6 条件。
> 审核基线提交：`070ffd7`（r10）；本轮新提交：`dec1747`（在基线之上独立提交，未覆盖 23b011f / 395228a / 993896a / 2875b81 / 070ffd7）。
> 本目录只整理现有实现与证据，未为本轮审查临时修改业务代码；正式库、正式数据、旧版工程未触碰。

## 1. 结论速览

- 测试：`python -m pytest tests/ -v`（Python 3.13.18，pytest 9.2.0）→ **116 passed, 1 skipped**；r10 为 113 passed / 1 skipped，净增 3 个用例（真实类型句柄网关 / 归档攻击链、锚点不一致分支覆盖）。
- 提交规模：5 files changed, 229 insertions(+), 84 deletions(-)，全部位于 `ncm2/`。
- 隔离：测试走 pytest `tmp_path`；正式库 `library.db`（919,183,360 字节，2026/12/18 15:54:33）未变；未连真实云端。
- 上下文单次快照为 r9 已通过项，本轮未改 `sec_context.py`。

## 2. 目录结构与材料用途

```
_tmp-ncm2-r11/
├── README_r11_审查索引.md                 # 本文件：导航、入口、测试方式、修复要点
├── M5b_r11_装配凭证真实来源交付说明.md    # 正式交付说明：信任链、公开 API 边界、Python 同进程边界、隔离
├── M5b_r11_fix_full.diff                 # 070ffd7..dec1747 完整修复 patch
├── M5b_r11_pytest_result.txt             # 全量 pytest 逐条原始结果
├── M5b_r11_attack_and_boundary_result.txt # 攻击链 / 句柄探针 / 公开边界定向结果（test_entry_point.py 49 passed）
├── src/ncm2/
│   ├── context.py  config.py
│   ├── core/
│   │   ├── local_gateway.py              # 【关键】构造收入口私有锚点；_assemble 锚点同一引用比对
│   │   ├── archive_storage.py             # 同构
│   │   ├── hash_service.py  path_guard.py  backup_storage.py
│   ├── security/
│   │   ├── entry_point.py                # 【关键入口】内部建私有锚点/凭证、内部构造适配器并绑锚点、私有签票、单次快照核对
│   │   ├── sec_context.py                # 单次快照（本轮未改）
│   │   ├── ticket.py                     # 【关键】删除可独立构造的句柄类；AssemblyCredential 绑入口私有锚点；ExecutionTicket
│   │   ├── issuer.py  permit.py  result.py  entry.py  errors.py
│   └── db/  tasks/
└── tests/
    ├── test_entry_point.py               # 【关键测试】句柄类不可导入探针 / 真实类型攻击链 A/B / 锚点不一致分支 / 公开 API 边界 / 正常成功执行 / 并发与撤销消费
    ├── test_gateway.py  test_archive.py  test_permit.py  test_context.py  等回归
```

## 3. 建议阅读顺序

1. `security/ticket.py` → 句柄类为何删除；凭证锚点如何成为入口私有对象引用；凭证为何不能经公开途径配对。
2. `security/entry_point.py` → 私有锚点与凭证内部闭环、适配器内部构造并绑锚点、公开面仅 `issue_permit` / `execute`。
3. `core/local_gateway.py` / `core/archive_storage.py` → 适配器锚点同一引用比对；裸适配器未绑锚点拒绝装配。
4. `tests/test_entry_point.py` → 句柄探针、真实类型攻击链 A/B、锚点不一致分支与闸门一一对应。

## 4. 本轮修复对应复审意见

| 复审问题 | 级别 | 落点 |
| --- | --- | --- |
| `_AssemblyHandle.__init__` 是普通可调用构造函数；外部可导入真实类型句柄造凭证，适配器只校验类型与 entry_id 一致，自造凭证可能通过装配绕过入口 | P0 | 删除可独立导入 / 可 `__init__` 构造的句柄类；装配授权改为入口实例私有锚点（局部 `object()`，无可独立构造类型、不可导入）；凭证内部闭环构造；适配器装配比对凭证锚点与入口锚点为同一对象引用；`LocalFileGateway` / `ArchiveStorage` 同构收口；新增真实类型句柄网关 / 归档两条完整攻击链与锚点不一致分支覆盖 |

## 5. 测试运行方式

```bash
# 解释器：Python 3.13.18，pytest 9.2.0，工作目录 ncm2 隔离工程根
python -m pytest tests/ -v
# 定向：攻击链 / 句柄探针 / 公开边界（entry_point 专项文件）
pytest tests/test_entry_point.py -v
```

全部用例使用隔离临时目录，不接触正式库、正式资料目录与真实云端。

## 6. 审查重点（是否满足进入 M6）

1. 是否还存在可被外部直接 import 的装配授权常量 / 句柄类 / 秘密；
2. 业务层公开接口能否取得适配器、凭证、锚点或装配 / 签票能力；
3. 自构适配器、自造身份秘密锚点、伪造票据能否在自构适配器上执行；真实副作用是否被阻止（文件未删、旧归档未变）；
4. 合法入口装配后的正常删除 / 归档替换是否仍然成功（不靠全面拒绝假装安全）；
5. 上下文单次快照是否保持；原有功能是否全部回归通过；正式数据与旧版工程是否隔离。

## 7. 诚实边界（勿夸大为加密级 / 抗内省）

- 本模块防业务层经**正常公开接口**及可直接调用的常规内部构造路径绕过入口；Python 同进程内省 / 任意代码执行 / 直接改写实例属性不在本批抵御范围。
- 纯 Python 无法阻止外部调用凭证 `__init__` 生成实例；能否被适配器接受取决于锚点同一引用比对，比对在适配器侧完成，凭证不自证合法。
- HMAC 秘密、锚点为进程内 / 实例内凭证，不是跨进程加密签名；跨进程装配令牌、来源签名、调用栈校验、模块依赖边界强制校验归 04 专题。
- 远端下载、云端写入 / 删除 / 覆盖 / MOVE、不可逆操作本批仍未开放。

## 8. 仓库使用说明

本仓库为借用临时区，用完待清理；除 `_tmp-ncm2*` 目录外未改动仓库其他文件。
