# NCM2 基础层 M5b r12 · 审查索引（锚点自选配对绕过收口）

> 用途：供技术督导 / ChatGPT 复核 r11 复审指出的 P0——适配器构造、凭证构造都收外部 `anchor` 参数，`_assemble` 只比对两端锚点是否同一对象、不验证锚点真实来源；普通调用方可自造一个 `object()` 同时传给自构适配器与自造凭证完成配对——是否闭环，是否满足进入 M6 条件。
> 审核基线提交：`dec1747`（r11）；本轮在基线之上独立提交，未覆盖 23b011f / 395228a / 993896a / 2875b81 / 070ffd7 / dec1747。
> 本目录只整理现有实现与证据，未为本轮审查临时修改业务代码；正式库、正式数据、旧版工程未触碰。

## 1. 结论速览

- 测试：`python -m pytest tests/ -v`（Python 3.13.18，pytest 9.2.0）→ **118 passed, 1 skipped**；r11 为 116 passed / 1 skipped，净增 2 个用例（网关 / 归档自选相同锚点攻击链）。
- 提交规模：4 files changed，78 insertions(+), 13 deletions(-)，全部位于 `ncm2/`。
- 隔离：测试走 pytest `tmp_path`；正式库 `library.db`（919,183,360 字节，2026/12/18 15:54:33）未变；未连真实云端。
- 上下文单次快照为 r9 已通过项，本轮未改 `sec_context.py`。

## 2. 目录结构与材料用途

```
_tmp-ncm2-r12/
├── README_r12_审查索引.md                  # 本文件：导航、入口、测试方式、修复要点
├── M5b_r12_装配来源收口交付说明.md         # 正式交付说明：信任链、公开 API 边界、Python 同进程边界、隔离
├── M5b_r12_fix_full.diff                  # dec1747..HEAD 完整修复 patch
├── M5b_r12_pytest_result.txt               # 全量 pytest 逐条原始结果
├── M5b_r12_attack_and_boundary_result.txt  # 攻击链 / 公开边界定向结果（test_entry_point.py 51 passed）
├── src/ncm2/
│   ├── context.py  config.py
│   ├── core/
│   │   ├── local_gateway.py               # 【关键】构造不接收锚点；锚点初始 None；_assemble 先确认已绑定入口锚点再比对同一引用
│   │   ├── archive_storage.py              # 同构
│   │   ├── hash_service.py  path_guard.py  backup_storage.py
│   ├── security/
│   │   ├── entry_point.py                 # 【关键入口】内部建私有锚点/凭证；内部构造适配器（不传锚点），入口内部闭环写入锚点再装配
│   │   ├── sec_context.py                 # 单次快照（本轮未改）
│   │   ├── ticket.py                      # AssemblyCredential 绑入口私有锚点；ExecutionTicket（本轮未改主体）
│   │   ├── issuer.py  permit.py  result.py  entry.py  errors.py
│   └── db/  tasks/
└── tests/
    ├── test_entry_point.py                 # 【关键测试】自选相同锚点攻击链 A/B/D / 既有自装配与真实类型攻击链 / 公开 API 边界 / 正常成功执行 / 并发与撤销消费
    ├── test_gateway.py  test_archive.py  test_permit.py  test_context.py  等回归
```

## 3. 建议阅读顺序

1. `core/local_gateway.py` / `core/archive_storage.py` → 适配器构造为何不再接收外部锚点；裸适配器 `_anchor is None`；`_assemble` 三道校验（已绑定锚点 → 凭证类型 → 锚点同一引用）。
2. `security/entry_point.py` → 私有锚点与凭证内部闭环；适配器入口内部构造（不传锚点），入口内部闭环把锚点写入适配器字段后装配；公开面仅 `issue_permit` / `execute`。
3. `security/ticket.py` → 凭证锚点为入口私有对象引用；凭证不自证合法，接受与否由适配器侧锚点比对决定。
4. `tests/test_entry_point.py` → 自选相同锚点攻击链、既有攻击链、公开边界与闸门一一对应。

## 4. 本轮修复对应复审意见

| 复审问题 | 级别 | 落点 |
| --- | --- | --- |
| 适配器构造 / 凭证构造都收外部 `anchor`；`_assemble` 仅凭两端锚点同一对象即认定装配授权，不验证锚点真实来源；普通调用方可自造 `object()` 同时传给自构适配器与自造凭证完成配对（属常规构造路径，非任意代码执行） | P0 | 适配器构造函数移除 `anchor` 参数，内部锚点初始 `None`；锚点不由适配器构造参数接收，仅由入口在内部闭环写入；`_assemble` 先确认适配器已绑定入口锚点（`_anchor is not None`），再校验类型、比对锚点同一引用；外部自构适配器 `_anchor` 恒为 `None`，两端使用完全相同自造对象也无法配对；入口是适配器合法装配关系的唯一建立者；`LocalFileGateway` / `ArchiveStorage` 一致收口；新增网关 / 归档两条自选相同锚点攻击链用例 |

## 5. 测试运行方式

```bash
# 解释器：Python 3.13.18，pytest 9.2.0，工作目录 ncm2 隔离工程根
python -m pytest tests/ -v
# 定向：攻击链 / 公开边界（entry_point 专项文件）
pytest tests/test_entry_point.py -v
```

全部用例使用隔离临时目录，不接触正式库、正式资料目录与真实云端。

## 6. 审查重点（是否满足进入 M6）

1. 适配器公开构造参数是否还能接收锚点 / 入口身份 / 对象引用；
2. 业务层公开接口能否取得适配器、凭证、锚点或装配 / 签票能力；
3. 自构适配器、自造身份秘密、两端使用完全相同自造锚点对象、伪造票据，能否在自构适配器上执行；真实副作用是否被阻止（文件未删、旧归档未变）；
4. 合法入口装配后的正常删除 / 归档替换是否仍然成功（不靠全面拒绝假装安全）；
5. 上下文单次快照是否保持；原有功能是否全部回归通过；正式数据与旧版工程是否隔离。

## 7. 诚实边界（勿夸大为加密级 / 抗内省）

- 本模块防业务层经**正常公开接口**及可直接调用的常规内部构造路径绕过入口；Python 同进程内省 / 任意代码执行 / 直接改写实例属性（如 `_anchor` / `_assembly` 字段）不在本批抵御范围。
- 纯 Python 无法阻止外部调用凭证 `__init__` 生成实例；能否被适配器接受取决于适配器是否已绑定入口私有锚点、凭证锚点是否为同一引用，比对在适配器侧完成，凭证不自证合法。
- HMAC 秘密、锚点为进程内 / 实例内凭证，不是跨进程加密签名；跨进程装配令牌、来源签名、调用栈校验、模块依赖边界强制校验归 04 专题。
- 远端下载、云端写入 / 删除 / 覆盖 / MOVE、不可逆操作本批仍未开放。

## 8. 仓库使用说明

本仓库为借用临时区，用完待清理；除 `_tmp-ncm2*` 目录外未改动仓库其他文件。
