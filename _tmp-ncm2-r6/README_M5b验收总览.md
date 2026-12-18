# NCM2 基础层 M5b 验收材料 · 总览（批次 r6）

> 基线：r5b 第一批架构方案。本目录为 M5b「统一副作用执行入口及许可机制」的技术督导验收材料。
> 仅提供已有实现与证据；未为本轮临时改动业务代码。正式库、正式数据、旧版工程未触碰。

## 1. 提交与范围证明

- 仓库（本地隔离工程，分支 `feat/ncm2-base`）提交：`23b011f`
- 提交信息：`M5b: 统一副作用执行入口与许可机制`
- 规模：`15 files changed, 973 insertions(+), 108 deletions(-)`
- 提交涉及路径（全部位于 `ncm2/` 内，无旧版 `app/`、`dev/` 工程混入）：

```
ncm2/docs/M5b_执行入口与许可机制_交付说明.md
ncm2/main.py
ncm2/src/ncm2/context.py
ncm2/src/ncm2/core/archive_storage.py
ncm2/src/ncm2/core/local_gateway.py
ncm2/src/ncm2/security/__init__.py
ncm2/src/ncm2/security/entry_point.py
ncm2/src/ncm2/security/errors.py
ncm2/src/ncm2/security/issuer.py
ncm2/src/ncm2/security/permit.py
ncm2/src/ncm2/security/result.py
ncm2/tests/test_archive.py
ncm2/tests/test_context.py
ncm2/tests/test_entry_point.py
ncm2/tests/test_gateway.py
```

- 完整 patch：`M5b_23b011f_full.diff`（本地无远程仓库，故提供提交 diff 而非链接）。
- 隔离核验：测试与启动使用隔离目录 `data_ncm2/` 与 pytest 临时目录；正式库 `library.db`（919,183,360 字节）LastWriteTime 未被本轮更新；未连接真实云端。

## 2. 测试结果

- 命令：`python -m pytest tests/ -v`（Python 3.13.18，pytest 9.2.0）
- 结果：**84 passed, 1 skipped**（1 skipped 为符号链接创建受环境权限限制自动跳过，与 M5b 无关）。
- M5b 新增入口专项 16 例；基线 68 passed / 1 skipped。
- 逐条结果见 `pytest_result.txt`。

## 3. 材料导航

| 文件 | 内容 |
| --- | --- |
| `M5b_执行入口与许可机制_交付说明.md` | 文件清单与职责、调用链、依赖关系图、许可生命周期、用例与结果、绕过路径审查、隔离兼容说明 |
| `M5b_23b011f_full.diff` | 23b011f 完整提交 diff |
| `pytest_result.txt` | 全量 pytest 逐条结果 |
| `src/ncm2/security/entry_point.py` | 统一执行入口 `ProtectedOperationEntry` |
| `src/ncm2/security/issuer.py` | 受控签发器 `PermitIssuer`（签发/撤销） |
| `src/ncm2/security/permit.py` | 许可结构、要素校验、原子消费、状态机、可信签发标记 |
| `src/ncm2/security/result.py` | 四级结果 `Outcome` / `ExecutionResult` |
| `src/ncm2/security/errors.py` | 许可拒绝错误类型（含 `AdapterNotAssembledError`） |
| `src/ncm2/security/__init__.py` | 安全层导出清单 |
| `src/ncm2/core/local_gateway.py` | 本地文件网关：装配标记 + 适配器侧二次验证 |
| `src/ncm2/core/archive_storage.py` | 归档存储：装配标记 + 适配器侧二次验证 |
| `src/ncm2/context.py` | AppContext 依赖装配；适配器不对外暴露 |
| `tests/test_entry_point.py` | 16 个入口专项测试（无许可/伪造/对象不符/操作不符/过期/撤销/复用/并发/不可获取/直实例化/绕过/对象变化/未装配/异常中断） |
| `tests/test_gateway.py` / `test_archive.py` / `test_context.py` | 适配器与装配收口相关回归测试 |

## 4. 重点技术问题：适配器侧二次验证的保证边界

### 4.1 两道闸门

**主闸门（统一入口 `execute()`）** 顺序完成：许可非空 → `is_trusted()` 可信签发 → 要素校验（对象/操作/目标/模式/授权/哈希）→ PathGuard + 对象哈希执行前复核（TOCTOU）→ 入口锁内原子消费 → 分发内部适配器。

**第二道（适配器）**：`_require_assembled()` 装配标记 + 许可非空 + `is_trusted()` + 操作类型一致。

### 4.2 为何适配器不重复要素 check

许可在入口已被原子消费（单次许可置 CONSUMED）。适配器若再 `check()` 会命中「已消费」分支把合法执行误判为拒绝。故适配器只做来源/装配/操作类型确认，要素复核与消费状态判定留在入口闭环。

### 4.3 诚实的保证边界（不夸大为加密级凭证）

- `_assembled` 是进程内布尔，`issued_by` 是可复制字符串；二者都不是不可伪造的授权凭证。当前实现**未**引入入口→适配器的来源签名、不可共享装配令牌或调用栈来源校验。
- 本批内存最小实现下，不可绕过的保证主要来自架构事实：
  1. 适配器实例由入口私有持有，`AppContext` 对外槽位不含适配器，`get(适配器槽位)` 抛 `KeyError`；业务层拿不到适配器引用，就没有闸门之外的调用目标。
  2. 许可只能由 `PermitIssuer` 产生；业务层不能构造合法许可（伪造用例已证：手工 `new Permit` 因 `is_trusted()` 为假被拒）。
  3. 要素、TOCTOU 复核、单次原子消费全部在入口闭环，适配器不持有旁路放行路径。
- 专项测试验证的是「拿不到实例 / 直实例化被拒 / 无许可或不可信许可被适配器拒 / 对象变化被拒 / 未装配被拒」，即在常规调用路径下上述架构约束成立；不等同于抵御持有进程内对象的攻击者仿制标记。

### 4.4 归后续专题的强化项（本轮未做）

- 04 专题：许可持久化与授权上下文；入口与适配器之间引入不可共享装配令牌 / 来源签名，使适配器侧可校验调用是否来自合法入口。
- 02 专题：正式库迁移；03 专题：任务并发上限。

## 5. 未决边界（不在本轮拍板）

- 许可表结构 / 字段 / 持久化归 04；正式库迁移归 02；任务并发上限归 03。
- 本轮未开放任何云端删除、覆盖、MOVE 或不可逆操作；远端写入及不可逆副作用调用即拒绝。
