# NCM2 基础层 M5b · 审查索引（批次 r6）

> 用途：供 ChatGPT / 技术督导按本索引逐份核验 M5b「统一副作用执行入口及许可机制」是否真正成立，以及是否满足进入 M6 的条件。
> 基线：r5b 第一批架构方案。本包只整理现有材料，未为本轮审查临时修改业务代码；正式库、正式数据、旧版工程未触碰。

## 1. 本包结论速览

- 本地隔离工程提交：`23b011f`（分支 `feat/ncm2-base`，本地无远程仓库，故以完整 diff 提供）。
- 提交规模：15 files changed, 973 insertions(+), 108 deletions(-)，全部位于 `ncm2/` 内，无旧版 `app/`、`dev/` 混入。
- 测试：`python -m pytest tests/ -v`（Python 3.13.18，pytest 9.2.0）→ **84 passed, 1 skipped**；M5b 新增入口专项 16 例，基线 68 passed / 1 skipped。1 skipped 为符号链接创建受环境权限限制自动跳过，与 M5b 无关。
- 隔离：测试与启动使用隔离目录 `data_ncm2/` 与 pytest 临时目录；正式库 `library.db` LastWriteTime 本轮未更新；未连接真实云端。

## 2. 目录结构与材料用途

```
_tmp-ncm2-r6/
├── README_审查索引.md                # 本文件：目录导航、入口文件、测试方式、审查重点
├── README_M5b验收总览.md            # 总览：提交/范围证明、测试结果、材料导航、二次验证保证边界
├── M5b_执行入口与许可机制_交付说明.md  # 正式交付说明：文件清单与职责、调用链、依赖关系图、许可生命周期、用例与结果、绕过路径审查、隔离兼容
├── M5b_23b011f_full.diff             # 提交 23b011f 完整 patch（r5b→r6 实现变化，见第 5 节）
├── pytest_result.txt                 # 全量 pytest 逐条结果日志（含 84 passed / 1 skipped 汇总行）
├── src/
│   └── ncm2/
│       ├── context.py               # AppContext 依赖装配；对外槽位仅 db_session / entry / task_center，适配器不流出
│       ├── core/
│       │   ├── local_gateway.py      # 本地文件网关：装配标记 + 适配器侧二次验证
│       │   └── archive_storage.py    # 归档存储：装配标记 + 适配器侧二次验证
│       └── security/
│           ├── __init__.py          # 安全层导出清单（entry_point/issuer 不在包初始化期导入，避免层间循环）
│           ├── entry_point.py        # 【关键入口】ProtectedOperationEntry：统一策略/许可/对象/TOCTOU 检查 → 锁内原子消费 → 分发内部适配器
│           ├── issuer.py             # PermitIssuer：受控签发 / 撤销 / 撤销登记（内存最小实现）
│           ├── permit.py             # 许可结构、要素校验、状态机、原子消费、可信签发标记
│           ├── result.py             # 四级结果 Outcome / ExecutionResult（SUCCESS / DENIED / FAILED / UNCERTAIN）
│           └── errors.py             # 许可拒绝错误类型（含 AdapterNotAssembledError）
└── tests/
    ├── test_entry_point.py           # 【关键测试】16 个入口专项用例（见第 4 节）
    ├── test_gateway.py               # 网关适配器与装配收口回归
    ├── test_archive.py               # 归档适配器与装配收口回归
    └── test_context.py               # AppContext 装配 / 槽位不可外泄回归
```

## 3. 关键入口文件与阅读顺序

建议按以下顺序审查调用链：

1. `src/ncm2/context.py` —— 看适配器是否真的不对外暴露（`_SLOTS`、`get(适配器槽位)` 抛 `KeyError`）。
2. `src/ncm2/security/entry_point.py` —— 主闸门：许可非空 → `is_trusted()` 可信签发 → 要素校验（对象/操作/目标/模式/授权/哈希）→ PathGuard + 对象哈希执行前复核（TOCTOU）→ 入口锁内原子消费 → 分发内部适配器。
3. `src/ncm2/security/issuer.py` —— 许可只能由此受控签发；业务层无法自行构造合法许可。
4. `src/ncm2/security/permit.py` —— 许可绑定要素、状态机（ISSUED / CONSUMED / REVOKED / EXPIRED / EXHAUSTED）、单次原子消费、可信签发标记 `is_trusted()`。
5. `src/ncm2/core/local_gateway.py` 与 `src/ncm2/core/archive_storage.py` —— 适配器侧第二道闸门：`_require_assembled()` 装配标记 + 许可非空 + `is_trusted()` + 操作类型一致。
6. `src/ncm2/security/result.py`、`errors.py` —— 结果四级区分与拒绝错误分类。
7. `tests/test_entry_point.py` —— 用例对应用例验证上述闸门。

## 4. 专项测试覆盖（16 个入口用例，见 test_entry_point.py）

无许可直接执行；伪造许可；许可绑定对象不一致；许可绑定操作不一致；许可过期；许可撤销；同一许可重复使用（第二次拒绝）；并发重复消费（最多一次成功）；业务模块直接获取适配器不可行；业务模块直接实例化适配器执行受保护操作被拒；绕过统一入口调用底层方法被拒；授权后目标路径变化被拒；适配器未经过合法装配被拒/拒绝启动；异常中断后许可状态与实际结果不一致可识别并安全处理。

其余回归：`test_gateway.py` / `test_archive.py` / `test_context.py`；`test_permit.py` 等基线用例在 `pytest_result.txt` 中逐条列出。

## 5. r5b → r6 变化说明

- r5b：第一批架构方案冻结（只读基线文档，不在本包内）。
- r6：M5b 编码与专项测试完成，对应本地提交 `23b011f`。
- 完整逐文件 patch 见 `M5b_23b011f_full.diff`；新增/修改文件清单与职责见交付说明第 1 节。
- 本地隔离工程无远程仓库，因此无法提供 GitHub commit 链接，以该 diff 作为提交记录证据；提交信息、规模、路径范围已在第 1 节与总览中列明。

## 6. 测试运行方式

```bash
# 解释器：Python 3.13.18，pytest 9.2.0，SQLAlchemy 2.1.9
# 工作目录：ncm2 隔离工程根
python -m pytest tests/ -v
```

- 全部用例使用独立临时目录（`tmp_path`）与隔离库 `data_ncm2/`，不接触正式库、正式资料目录与真实云端。
- 复现入口（隔离环境）：`main.py` 构造 AppContext → `attach_database` → `attach_protected_entry`。

## 7. 审查重点（是否满足进入 M6）

请重点核验：

1. 唯一执行入口是否成立：Gateway / ArchiveStorage 是否由入口内部私有持有，业务模块、AppContext、任务模块是否拿不到适配器引用。
2. 许可是否不可伪造、不可越权、不可跨对象/跨操作复用、不可重复消费；并发与异常场景是否有明确拒绝或安全恢复。
3. 适配器侧二次验证口径（装配合法 + 许可可信 + 操作类型一致）是否足以拦住绕过入口的调用；其保证边界与遗留强化项见总览第 4 节、交付说明对应章节。
4. 云端删除 / 覆盖 / MOVE / 不可逆操作是否仍未开放。

## 8. 大文件与外链说明

- 本包全部材料合计约 196K，无超出版本控制的大文件，无需单独下载链接。
- 包内不含凭据、密钥、token；出现的本地工程路径仅为隔离工程目录标识，供定位使用。
- 本仓库为借用临时区，用完待清理；除 `_tmp-ncm2*` 目录外未改动仓库其他文件。
