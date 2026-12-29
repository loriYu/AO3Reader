# NCM2 批次 UV-7A · 同机跨进程授权线性化 · 交付说明

> 开工基线：NCM2 HEAD `00267852aa54e0157e7ab64c5dd5803b7859e3ba`（= `origin/main`，D-δ R1 Raw 留证提交；其上功能提交 `fe1b10afc9f88634d602e081b92979222a950480`）。
> UV-7A 功能提交 `d55976e3ef55678865a3854179b0675d448699d5`，Raw 留证 `ee481e8d93f2bbc588a918e5a01307dcda1f3181`。
> N1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`。
> R1：仅补齐复核指出的 D / E-A / E-B 三项多进程测试缺口，未改生产源码；不另造并行授权机制，不启动下一批。

## 一、复核范围

开工前已核对 `local HEAD = origin/main = 00267852…`，tracked 工作区干净（仅运行时 `__pycache__/`、`dev/`、`logs/` 未跟踪）。

先核对既有：
- `GrantService` 签发 / 占用 / 消费 / 撤销状态机；
- `ProtectedOperationEntry` 三条执行路径；
- SQLite 事务、连接管理与库锁策略（WAL、`synchronous=FULL`、`foreign_keys=ON`、`busy_timeout=30000`、NullPool）；
- ONCE / max_uses=1；审计前置与副作用前锁；D-δ 权威快照与执行前重验。

## 二、服务层最小加固

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/security/errors.py` | 新增 `GrantPersistenceUnavailableError(GrantError)`：持久层不可用 / 事务失败 fail-closed，与业务终态拒绝区分。 |
| `src/ncm2/security/grant_service.py` | `verify()` / `consume()` 会话主体包 `GrantError` 透传 + `SQLAlchemyError → GrantPersistenceUnavailableError`；注释写明进程内 RLock 不构成跨进程互斥，跨进程线性化以持久层 CAS 为准。 |
| `src/ncm2/security/__init__.py` | 导出新异常。 |
| `tests/test_uv7a_cross_process.py` | 7 例真实 spawn 子进程定向用例（A 双进程、B 三进程、C 持久层异常、D 持锁写锁等待 / 超时拒绝、E-A 真实 consume 提交前崩溃、E-B 提交后崩溃独立子进程重试拒绝、HMAC 不符）。R1 仅重写 D / E-A / E-B 三处测试，未改生产源码。 |

## 三、原子性口径（未改既有状态机）

- 消费资格判定、剩余次数检查、条件更新处于 `consume()` 单一会话事务内；条件更新 `WHERE status='issued' AND uses_remaining>0`，`rowcount != 1` 判并发竞争 / 已占用并回滚，不留半完成消费。
- 跨进程竞争由 SQLite 写锁串行化 + 条件更新 CAS 保证至多一个成功；进程内 `self._lock` 仅同实例多线程串行，不构成跨进程互斥。
- 持久层失败（锁超时、连接异常、磁盘 I/O、事务中断、状态不一致）一律 fail-closed 拒绝，不伪造消费成功。
- 先提交成功后才返回记录；不存在先放行再异步补记消费。

## 四、测试秘密传递（按开工许可）

- 父进程生成一次性随机 32B，写权限 0o600 临时文件；两个 spawn 子进程分别读取；不进 argv、不打印、不写普通日志；文件权限过宽 / 读取失败直接判 `setup_error`；结束清理。
- 子进程各自新建 `Database` / `GrantService`，不共享父进程实例、不依赖继承内存。
- 生产装配保持每进程随机秘密、不落库、不跨进程；本批不新增生产共享秘密存储。

## 五、保留的既有语义（未改动）

- 授权签发、撤销、消费状态机与业务语义；HMAC 校验规则；绑定核验；模式 / 代际复核；审计前置；副作用前锁；ONCE / max_uses=1。
- 未削弱 D-α AST 边界扫描器、D-β 事件总线、D-γ 状态页、D-δ 权威来源校验与执行前重验。
- 未放宽 PathGuard、审计要求或任何 fail-closed 门禁；未扩展 TASK/TTL、多次 / 多对象授权；未连 N1 正式库 / 正式目录 / 真实云端；未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理；缤纷 S3 继续暂停；未启动 E1–E4。

## 六、测试结果（详见测试记录）

- UV-7A 定向：7 passed（0 failed）。
- 安全 / 授权 / D 链相关回归：223 passed（0 failed）。
- 全量回归：2291 passed, 2 skipped, 0 failed（276.27s，107 warnings）。

## 七、Linux / Windows 实测边界

- 本批在 vm Linux（Python 3.12.11，`QT_QPA_PLATFORM=offscreen`，SQLite 3.49.1，SQLAlchemy 2.1.9，PySide6 6.12.1）执行；无 Windows 实机，未在 Windows 跑 pytest。
- D 用例的 SQLite 写锁等待 / busy_timeout 超时拒绝已在本 Linux offscreen 环境确定性复现；Linux offscreen 结果不冒充 Windows 验收，Windows C1–C4 实机锁竞争 / 超时拒绝行为仍待 D-WIN 实测。

## 八、仍未关闭的边界（据实记录，不销账）

- 跨机器分布式线性化、多端授权同步、网络分区全局一致性、悬挂 issued 授权自动回收：未解决，未宣称解决。
- 生产跨进程秘密可信分发链未接通；跨进程模式状态实时刷新待后续。
- Windows C1–C4 实机验收未做；本批结果不冒充 Windows 实测。

## 九、交付物

- 功能代码 + 测试 + 本交付说明 + 测试记录 + 定向 / 相关回归 / 全量结果留存。
- Raw 指纹核验记录见同前缀 `_Raw指纹核验记录.md`（push 后按 main 分支取 Raw 比对）。
