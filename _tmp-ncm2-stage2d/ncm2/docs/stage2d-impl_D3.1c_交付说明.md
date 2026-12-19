# 批次 D 实施 · D3.1c 启动恢复接线 · 交付说明

> 阶段：批次 D 正式实施 · D3.1c（D3.1b 复核确认 P0-4 启动恢复尚未接线，ChatGPT 批准仅针对 P0-4 的最小生产修订）。
> 设计基线：`docs/stage2d_批次D设计说明.md`（D5 最终稿）§5.6.1、§7.4、扩展点表 `context.py` 行。
> 隔离：隔离库 + `tmp_path` 测试；不连真实云盘，不写正式库与正式资料目录，不改旧版 `app/`、`dev/`，不接 M5b 执行入口 / M6 任务执行复核，不进入 D4–D7。
> 状态：D3.1c 最小接线与装配路径测试完成，**暂停等待 ChatGPT 独立复核**；未自行宣布 D3 通过，未启动 D4，未关闭批次 D。

> 结论标注口径：【源码确认】= 直接读取源码 / 调用链确认；【实际测试】= 本轮 pytest 真实执行结果；【未验证】= 当前环境 / 阶段未覆盖或受阻；【设计边界】= 既定威胁模型与不防御范围。

## 1. 本轮范围与结论概览

| 复核项 | 本轮处理 | 结论标注 |
| --- | --- | --- |
| P0-4 授权服务启动恢复接线 | 数据库装配后实例化 `GrantService`，先 `recover_after_restart()` 再挂受控槽位；恢复失败失败关闭；恢复幂等 | 【源码确认】+【实际测试】 |
| 装配路径测试（非直接调方法） | 新增 5 例走完整 `create_application()` / `Ncm2Application` 装配链 | 【实际测试】 |
| 授权恢复与 M6 任务恢复职责分离 | 授权侧恢复在 `attach_grant_service`；M6 `TaskRecovery` 保持任务侧归位，互不替代 | 【源码确认】【设计边界】 |
| 全量 / 定向回归 | 定向 84 passed；全量 393 passed, 1 skipped | 【实际测试】 |

本轮生产改动仅限 D3.1c 授权接线所需的 `context.py`、`ui/app.py`；未改动 `grant_service.py` 状态机 / 原子消费 / 完整性逻辑，未触碰 M5b 入口、M6 调度与状态机。

## 2. 生产接线【源码确认】

### 2.1 装配顺序（`ui/app.py :: Ncm2Application.__init__`）

```
self.app  = QApplication.instance() or QApplication(...)
self.context = context or AppContext()
db = self.context.attach_database()              # 1. 数据层先装配
self.context.attach_grant_service(db)             # 2. 授权服务：先恢复，后开放
self.context.attach_protected_entry(db)          # 3. 再开放 M5b 执行入口
entry = self.context.get("entry")
… 读者 / 写回 / 归档 / 仓储 / 调度器 …
self.recovery = TaskRecovery(self.repo)         # M6 任务侧恢复（职责分离）
self.recovery.reconcile_on_start()
self.scheduler.restore_pending()
self.scheduler.start()
```

- 授权服务在 **数据库装配之后、M5b 执行入口与读者 / 写回 / 归档 / 调度器之前** 完成恢复；恢复动作完成前，授权槽位不可被任何业务入口取用（设计稿 §5.6.1「未消费授权在启动恢复动作完成前不得被新执行取用」）。
- `TaskRecovery.reconcile_on_start()` 为 M6 任务侧中断归位 / 待核验，与授权侧恢复**职责分离、互不替代**；本轮未把任务恢复当作授权恢复，也未在授权链路重放任务。

### 2.2 受控槽位与恢复方法（`context.py :: AppContext`）

- `_SLOTS` 受控注册元组新增 `"grant_service"`；未知槽位 `attach` / `get` 仍抛 `KeyError`（沿用既有受控注册口径，适配器不对外暴露）。
- 新增 `attach_grant_service(database=None)`：
  1. 取数据库入口（未装配数据库即抛 `RuntimeError`，拒绝在无库状态下装配授权服务）；
  2. 实例化 `GrantService(db)`；
  3. **先** `service.recover_after_restart()`，异常不吞、不降级、向上抛出 —— 恢复失败即失败关闭，应用不以可使用授权的状态继续启动；
  4. **恢复成功后**才 `self.attach("grant_service", service)`；恢复过程中槽位为空。
- 恢复口径沿用 `grant_service.recover_after_restart()` 既有实现：`REQUESTED` / `PENDING_CONFIRM` / `ISSUED`（未消费，`lifecycle=ONCE`）→ `EXPIRED`，`uses_remaining=0`；`CONSUMED` 及 `REJECTED` / `REVOKED` / `EXPIRED` / `MISMATCH` 终态保持不变；不自动重放关联任务。

### 2.3 QApplication 单例复用

- `QApplication.instance() or QApplication(...)`：复用既有 Qt 单例，避免测试重复装配时二次构造 `QApplication`。未改变 Qt 事件循环 / 窗口装配口径。

## 3. 新增装配路径测试【实际测试】

文件：`tests/test_zzz_grant_startup_wiring.py`（5 例，全部走装配链，未直接以 `recover_after_restart()` 代替装配路径）。

| 用例 | 装配路径 | 断言要点 | 对应复核要求 |
| --- | --- | --- | --- |
| `test_full_assembly_expires_unconsumed_and_keeps_terminal` | `create_application([])` | 预置 1 条 `ISSUED` + 1 条 `CONSUMED`；装配后 `ISSUED`→`EXPIRED`、`uses_remaining=0`；`CONSUMED` 终态保持、`uses_remaining=0`、`consumed_at` 非空 | 完整装配路径；装配前未消费授权、装配后失效；终态保持 |
| `test_grant_slot_not_published_before_recovery` | `AppContext` → `attach_database()` → `attach_grant_service(db)` | spy 包裹 `recover_after_restart`：恢复执行期间槽位为空；`attach` 前为空；恢复成功后槽位就位 | 授权入口不能在恢复之前被调用 |
| `test_recovery_failure_fails_closed` | `create_application([])` + 干净 `AppContext` 复刻 | monkeypatch `recover_after_restart` 抛 `RuntimeError`：`create_application` 失败关闭抛出；复刻装配同样抛错；槽位未挂载、不留可用授权服务 | 恢复失败失败关闭 |
| `test_second_assembly_is_idempotent` | 两次 `create_application`（first.close → second） | 二次装配不报错；`ISSUED` 仍 `EXPIRED`、`CONSUMED` 仍终态，不回退、不产生错误状态变化 | 重复启动恢复幂等 |
| `test_grant_slot_is_controlled_registration` | `AppContext` | `"grant_service"` 在受控槽位集合；未知槽位 `attach` / `get` 抛 `KeyError` | 受控槽位注册 |

- 前置播种经独立 `Database` + 同一 `GrantService` 实例签发 / 消费，保证签发与消费完整性身份一致；用例库全部落在 `tmp_path` 隔离目录。
- 测试文件不在模块级导入业务包（收集期局部化），不新增全局 `QApplication` fixture，避免改变既有测试的 fixture / 调度时序。
- 既有 `test_context.py :: test_entrypoint_builds_isolated_app` 等装配用例保留未改；既有 D3 授权测试（`test_grant_service.py`、`test_schema_migration.py`）未删除、未降低断言。

## 4. 启动调用链对照【源码确认】

| 层 | 文件 / 函数 | 本轮状态 |
| --- | --- | --- |
| 顶层入口 | `main.py :: main()` → `create_application()` | 未改；`create_application` 返回 `Ncm2Application` |
| 应用装配 | `ui/app.py :: Ncm2Application.__init__` | 已在 `attach_database()` 之后插入 `attach_grant_service(db)`，先于 `attach_protected_entry(db)` |
| 数据层 | `context.py :: attach_database()` | 未改 |
| 授权服务 | `context.py :: attach_grant_service()` | 新增；实例化 → 恢复 → 挂槽位，失败向上抛 |
| 安全入口 | `context.py :: attach_protected_entry()` | 未改；授权恢复先于其开放 |
| 任务侧恢复 | `ui/app.py :: TaskRecovery.reconcile_on_start()` / `restore_pending()` | 保持 M6 任务侧恢复，与授权恢复分离 |

D3.1b 缺口（启动链未实例化 `GrantService`、未调用恢复）本轮已在装配链接通；装配路径由 §3 用例经 `create_application()` 实证，而非直接调用恢复方法。

## 5. 测试统计【实际测试】

| 套件 | 结果 | 说明 |
| --- | --- | --- |
| 定向（grant + migration + startup） | **84 passed**（grant 73 + migration 6 + startup 5），0 failed / 0 skipped | 日志：`stage2d-impl_D3.1c_grant_service_pytest.txt` |
| 全量 `tests/` | **393 passed, 1 skipped**（基线 388 + 新增 5） | 日志：`stage2d-impl_D3.1c_full_pytest.txt`；`1 skipped` 为符号链接权限自动跳过，原状保留 |

- 全量 `-q` 连跑 10 次均 `393 passed, 1 skipped`，退出码 0；定向 `84 passed`。
- 新增用例真实调用 `GrantService` 与数据库层；关键安全逻辑未 mock，未跳过测试、未放宽断言。
- T01–T38 仍按实际落地记录，**未提前标记通过**；本轮新增测试不代表 T 系列通过。

## 6. 修改文件清单

| 文件 | 变更 | 原因 |
| --- | --- | --- |
| `src/ncm2/context.py` | `_SLOTS` 新增 `"grant_service"`；新增 `attach_grant_service(database=None)`：先恢复后挂槽位、失败关闭、数据库前置校验 | P0-4 授权服务受控装配与启动恢复接线 |
| `src/ncm2/ui/app.py` | `attach_database()` 后插入 `attach_grant_service(db)`（先于执行入口）；`QApplication` 复用既有单例 | 恢复先于授权入口开放；重复装配避免二次构造 Qt 单例 |
| `tests/test_zzz_grant_startup_wiring.py` | 新增 5 例装配路径测试（失效 / 终态保持 / 恢复前不可取用 / 失败关闭 / 幂等 / 受控槽位） | D3.1c 装配路径证据 |
| `docs/stage2d-impl_D3.1c_grant_service_pytest.txt` | 新增 | 定向 84 passed 原始日志 |
| `docs/stage2d-impl_D3.1c_full_pytest.txt` | 新增 | 全量 393 passed 1 skipped 原始日志 |
| `docs/stage2d-impl_D3.1c_rectify.diff` | 新增 | 本轮生产 + 测试逐文件变更证据 |
| `docs/stage2d-impl_D3.1c_交付说明.md` | 新增（本文件） | 本轮整改报告 |

`grant_service.py`、`entry_point.py`、`tasks/*`、`library/*`、`core/*` 本轮零改动；`app/`、`dev/` 历史遗留未跟踪 / 既有改动一律未纳入提交。

## 7. 隔离与未变更证据

- 未连接真实云盘；未上传 / 下载 / MOVE / DELETE / 覆盖任何真实资料；未执行云端写操作。
- 未接入 M5b 执行链、M6 任务执行复核；未启动 D4 / D5 / D6 / D7。
- 未修改正式数据库、正式资料目录、旧版 `app/`、`dev/`；危险开关保持 `False`。
- 隔离库 `data_ncm2/Database/ncm2.db`：184,320 B / 2026-12-19 13:15:32，未变【源码确认】。
- 正式库 `data/Database/library.db`：919,183,360 B / 2026-12-18 15:54:33，未变，只读未写【源码确认】。
- 测试库均为 `tmp_path` 隔离 SQLite；未触碰正式 `library.db`。

## 8. 提交与归档

- 本地主体提交：`<待回填>`（父提交 `9d83ee19f4b44495791afc14064f1900bf846ce0`，D3.1b 本地回填）。
- GitHub 归档提交：`<待回填>`（父归档 `52de8915f385da170a9d75ebf36b4501af825d7d`，D3.1b 归档），远端 `loriYu/AO3Reader` main。
- 归档时点远端 blob SHA（`gh api` 核对，归档目录 `_tmp-ncm2-stage2d/ncm2/`）：`<归档后回填>`。
- 说明：归档副本中的本说明为归档时点版本；本地回填 §8 SHA 后另出本地回填提交，不二次推归档（沿用历史归档链路口径）。

## 9. 未决与边界

- 授权恢复仅做启动侧失效；M5b/M6 执行层的授权重验（执行前 / 恢复 / 重试挂钩）归 D4/D5，本轮未接入。
- 跨独立引擎 / 跨进程竞争：受既有线程模型与进程内随机 secret 限制，本轮【未验证】，归数据库层 / 08 凭据专题。
- 真实历史 Schema 5 结构一致性：待取得旧库 DDL / 结构快照后补验（沿用 D3.1b 边界）。
- `security_audit_events` 维持仅建结构；写入 / 脱敏 / 受控视图归 D6。
- HMAC 秘密为进程内凭证，重启即失效、不落库；不防直接改库，跨进程 / 跨重启长期授权需独立受保护密钥方案（§5.6、§838），本轮不宣称已实现。
