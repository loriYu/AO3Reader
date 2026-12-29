# NCM2 批次 D-δ R1 · begin_batch 资格临界区共享锁竞态修复 · 交付说明

> 开工基线：NCM2 HEAD `62233fb38653a6a2c15322ded2fc39c5ecf8cb82`（= `origin/main`，D-δ Raw 留证提交；其上功能提交 `e38edd8984b7cb06ab3b50bb53405dd888a0d3ca`）。
> N1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207 快照）。
> 本批仅修复 begin_batch() 权威快照读取与授权占用之间的模式切换并发竞态；不启动下一批。

## 一、复核发现的问题

- `ProtectedOperationEntry.__init__` 中：`self._mode_lock = mode_registry.lock`（与 `ModeRegistry.switch_to` 同一把定序锁），`self._lock = threading.RLock()` 为另一把入口私有锁，两把不是同一把。
- D-δ 首版 `begin_batch()` 的资格登记临界区（权威快照重读 → 代际/模式/等级复核 → 确认闸门 → 持久化授权占用）整段包在 `self._lock` 内，未与模式切换竞争同一把 `self._mode_lock`。
- 后果：切换可在 begin_batch 资格登记空档插入；持旧版本快照的批次可能在新模式生效后占用授权。

## 二、修复内容

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/security/entry_point.py` | begin_batch() 资格登记临界区由 `self._lock` 改为 `self._mode_lock`（= `registry.lock`）；从权威快照重读、代际/模式/等级复核、确认闸门核验、持久化授权占用整段处于同一把共享定序锁内。补充锁职责与获取顺序注释。 |
| `tests/test_d_delta_r1_batch_lock_race.py` | 新增 4 例确定性并发用例（锁身份、切换先占锁拒绝、begin 先占锁阻塞切换、不可用 fail-closed）。 |

### 锁职责与顺序（明确口径，避免死锁）

- `self._mode_lock`：资格登记共享定序锁，就是 `ModeRegistry.lock` 同一对象；`switch_to`、`begin_batch`、`execute`、`execute_in_batch` 竞争同一把。
- `self._lock`：入口私有锁，仅保护许可单次消费（`permit.consume`）与目标锁字典 `_target_locks` 懒建表。
- 获取顺序固定：先 `self._mode_lock`（资格临界区），再 `self._lock`；禁止持有 `self._lock` 时反向获取 `self._mode_lock`。

## 三、保留的既有语义（未改动）

- 授权占用原子性、ONCE / max_uses=1、确认凭证一次性消费顺序、审计前置、fail-closed 语义保持不变。
- `execute()` / `execute_in_batch()` 既有 `self._mode_lock` 资格复核未削弱。
- 未改 D-α AST 边界扫描器、D-β ContextEventBus、D-γ 状态页、权威来源校验规则、授权签发/消费/撤销状态机、对外调用契约、PathGuard、副作用前锁、HMAC。
- 未仅增加一次 `snapshot()` 调用掩盖问题；未只在授权占用之后补检查；未锁住控件或在发布线程直接刷新。

## 四、仍未关闭的边界（据实记录，不销账）

- **UV-7 未解决**：跨进程/跨机器分布式并发线性化、多端授权同步、悬挂 issued 回收仍未关闭，首版限单实例。
- **挂账①/UV-10 残余**：真实设备/系统/受控标识外部来源端到端可信链未接通；本批只收口进程内共享锁定序。
- **Windows C1–C4 未实测**：全部结果来自 Linux offscreen，不冒充 Windows 实机验收。
- 未解除 UV-7/UV-10；未连 N1 正式库/正式目录/真实云端；未执行真实上传/下载/删除/覆盖/迁移/对账/清理；缤纷 S3 继续暂停；未启动 E1–E4。

## 五、测试结果（详见测试记录）

- R1 定向（含 D-δ 既有）：15 passed（0 failed）。
- 安全相关回归：352 passed（0 failed）。
- 全量回归：2284 passed, 2 skipped, 0 failed（269.30s，107 warnings）。

## 六、Linux / Windows 实测边界

- 本批在 vm Linux（Python 3.12.11，`QT_QPA_PLATFORM=offscreen`）执行；无 Windows 实机，未在 Windows 跑 pytest。锁竞争为进程内 `threading.RLock`，无新增平台相关 API；Windows 差异留待后续实机回归。

## 七、交付物

- 功能代码 + 测试 + 本交付说明 + 测试记录 + 定向/相关回归/全量结果留存。
- Raw 指纹核验记录见同前缀 `_Raw指纹核验记录.md`（push 后按 main 分支取 Raw 比对）。
