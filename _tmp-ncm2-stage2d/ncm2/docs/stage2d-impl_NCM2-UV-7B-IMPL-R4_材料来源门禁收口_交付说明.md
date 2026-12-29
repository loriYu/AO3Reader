# NCM2 批次 UV-7B-IMPL R4 · 签名材料来源标记与生产来源门禁 · 交付说明

> 设计依据：《UV-7B R1 生产跨进程 HMAC 秘密可信分发 设计与威胁分析（已通过 ChatGPT 独立设计复核）》。
> 开工基线（R3）：功能提交 `00f2d0c18b85c9e31eee87911b96fd0c5b7b22fd`；Raw 留证 `05a307ed16499b4c931446b68036b134d98db88e`（= 开工时 `origin/main` HEAD）。
> 更早固定基线：UV-7A R1 功能提交 `307cd9863d7414bd87e8b47941b66c6c9e1f1316`；UV-7A R1 Raw `d8aff059e11dc45693dd4bbc9a00d4adb8992aba`。
> N1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（对照快照，不回退）。
> 本批范围：封闭 R3 复核指出的"生产入口只判断材料是否存在、不判断材料来源"的绕过——直接注入材料、`StaticSigningStore`、外部 context 持有测试材料都可能被当成持久化生产材料。**不重做**已完成的 `SigningMaterial` / `SigningKeySet` / HMAC / 三服务统一注入 / UV-7A，不重做 DPAPI，不扩大到 macOS Keychain 专题。

## 一、开工前核对

- `git fetch origin main` 后 `local HEAD = origin/main = 05a307ed16499b4c931446b68036b134d98db88e`，tracked 工作区干净（未跟踪项仅运行时 `__pycache__/`、`dev/`、`logs/` 与两份待复核设计稿，均不随提交）。
- 通读现状装配路径：生产入口 `Ncm2Application`（`ui/app.py`）→ `AppContext`（`context.py`）→ `attach_database` → `attach_grant_service` / `attach_confirm_service` / `attach_protected_entry`；签发器 / 授权 / 确认服务经 `_resolve_signing()` 取同一份材料。
- R3 残留绕过路径：`AppContext(signing_material=...)`、`AppContext(signing_store=StaticSigningStore(...))`、`Ncm2Application(signing_store=StaticSigningStore(...))`、外部 context 已持有测试材料——`has_signing_material()` 只看是否持有，不区分来源，生产链路可能把测试 / 临时材料误当持久化生产材料。

## 二、改动清单（生产源码 4 个；测试迁移 5 个）

### 生产源码

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/security/signing.py` | ① 新增 `SigningSource` 枚举：`PERSISTENT_STORE`（平台持久 Store 成功读取）、`TEST_INJECTED`（测试 / 装配接缝直接注入或 `StaticSigningStore`）、`EPHEMERAL_TEST`（`isolated_test` 进程内临时材料）；② 每个 Store 端口带 `SOURCE` 标记：`StaticSigningStore=TEST_INJECTED`、`EphemeralBootstrapStore=EPHEMERAL_TEST`、`FileFallbackSigningStore` / `WindowsCredentialStoreAdapter` / `LinuxSecretServiceStore=PERSISTENT_STORE`；③ 新增 `TestPersistentSigningStore`（`__test__=False`，仅供测试夹具复刻持久 Store 形态，**非生产 API**），来源标 `PERSISTENT_STORE`。 |
| `src/ncm2/context.py` | ① 容器并行持有 `_signing_source`；`attach_signing_material` 标 `TEST_INJECTED`，`attach_signing_store` 取 Store 的 `SOURCE`；② 新增 `signing_source()` 与 `require_persistent_signing()`：非 `PERSISTENT_STORE` 一律抛 `SigningStoreUnavailableError`；③ `_resolve_signing()` 在生产形态（`isolated_test=False`）下校验来源，拒绝 `TEST_INJECTED` / `EPHEMERAL_TEST`；隔离形态（`isolated_test=True`）仍允许注入 / 临时材料；ephemeral 材料标 `EPHEMERAL_TEST`。 |
| `src/ncm2/ui/app.py` | 生产入口在挂载数据库与装配业务服务之前调用 `require_persistent_signing()`：无论材料来自调用方传入 context 持有、经 `signing_store` 注入，还是刚从平台持久 Store 取得，只承认 `PERSISTENT_STORE`；来源不合规在 `attach_database()` 之前 fail-closed，数据库与业务服务不继续装配。 |
| `src/ncm2/security/__init__.py` | 导出 `SigningSource`、`TestPersistentSigningStore`。 |

### 测试迁移（生产复刻夹具接缝，不改变生产语义）

- 原经 `signing_material=SigningMaterial.generate()` 直接注入的生产复刻夹具，改为 `signing_store=TestPersistentSigningStore(SigningMaterial.generate())`，来源标 `PERSISTENT_STORE`，覆盖 `test_d7_batch_d_production_gate.py`、`test_d7_batch_d_r2_trusted_mode.py`、`test_d_delta_authoritative_context.py`、`test_d_delta_r1_batch_lock_race.py`。
- 隔离 UI 循环用例（`isolated_test=True`）保持 R3 形态，未受本批来源门禁影响。

## 三、来源标记如何防止伪装

1. **来源在装配时落标，不由材料内容自证**：`SOURCE` 是 Store 端口的类级标记，材料本体（`secret` / `issuer_ref` / `key_id`）不带可信声明；调用方无法靠伪造一份 `SigningMaterial` 把自己标成持久来源。
2. **生产链路只认 `PERSISTENT_STORE`**：`require_persistent_signing()` 与生产态 `_resolve_signing()` 都做来源等值校验；`TEST_INJECTED` / `EPHEMERAL_TEST` 在挂载数据库前拒绝，不进入授权 / 确认 / 签发服务装配。
3. **测试接缝与生产 API 隔离**：`TestPersistentSigningStore` 仅出现在测试夹具；生产装配必须经 `build_platform_store()` 取得真实平台凭据后端。`StaticSigningStore` 来源固定 `TEST_INJECTED`，不会因传入生产入口而被默认为持久 Store。
4. **无环境变量 / 布尔开关放行测试材料**：本批未新增任何 env 或普通布尔开关让生产入口接受 `TEST_INJECTED`；`isolated_test=True` 只能由装配方显式传入，不从环境变量 / 运行异常 / Store 故障自动开启。

## 四、测试覆盖（`tests/test_uv7b_signing.py`，R4 新增 / 改写用例）

| 需求 | 用例 | 结果 |
| --- | --- | --- |
| 生产 `AppContext` + 直接材料注入 → 拒绝 | `test_injected_material_rejected_in_production` | fail-closed，来源标 `TEST_INJECTED` |
| 生产 `AppContext` + `StaticSigningStore` → 拒绝 | `test_static_store_rejected_in_production` | fail-closed |
| `Ncm2Application` + `StaticSigningStore` → 拒绝 | `test_app_rejects_static_signing_store` | 入口前拒绝 |
| `Ncm2Application` + 外部 context 已持 `TEST_INJECTED` → 拒绝 | `test_app_rejects_test_injected_material_from_external_context` | 拒绝先于数据库挂载，`db_session` / `grant_service` 槽位为空 |
| 持久 Store 材料通过生产门禁 | `test_file_fallback_store_source_is_persistent`、`test_test_persistent_store_source_is_persistent` | 来源 `PERSISTENT_STORE`，`require_persistent_signing()` 放行 |
| 持久 Store 故障 → 数据库未挂载 | `test_passed_empty_context_does_not_bypass_production_store`（R3 保留） | 门禁先于数据库 / 授权装配 |
| `isolated_test=True` 仍可用 ephemeral | `test_resolve_signing_isolated_allows_ephemeral`（R3 保留） | 隔离形态放行临时材料 |
| 生产不能靠传入 context 绕过来源检查 | `test_app_rejects_test_injected_material_from_external_context` | 外部 context 持有测试材料同样拒绝 |

## 五、保留不变量（未改动，不可削弱）

- HMAC-SHA256 + `compare_digest`；身份 / 完整性核验继续先于 CAS，绝不把 CAS 成功当作 HMAC 验证成功。
- 授权签发 / 消费 / 撤销状态机、绑定核验、模式 / 代际复核、审计前置、副作用前锁、ONCE / max_uses=1 全部不变。
- 保留 UV-7A 多进程 CAS 行为与既有跨进程回归；未削弱 D-α 至 D-δ 已通过机制。
- 轮换保持 `current + previous` 有限窗口；材料丢失或轮换失败不生成新秘密放行，旧身份未终结授权不因重新绑定复活。
- 秘密不进普通 SQLite 字段、普通配置、日志、命令行参数；未新增生产共享秘密存储。
- 三服务 `grant_service.py` / `issuer.py` / `confirm_service.py` 与 D-α 至 D-δ 已通过生产实现文件本批**未修改**（见第九节核验）。

## 六、测试结果（详见同前缀结果文件）

- UV-7B 定向 + UV-7A 跨进程：**43 passed, 2 skipped, 0 failed**（2 例为 Windows 实机 `skipif`）。
- 安全 / 授权 / 上下文 / 模式 / D 链相关回归：**106 passed, 0 failed**。
- 全量回归：**2327 passed, 4 skipped, 0 failed**（2 例 Windows `skipif` + 2 例既有跳过）。

## 七、Linux 环境与平台适配说明（据实，不冒充实机）

- 本批在 vm Linux 执行：Python 3.12.11，pytest 9.2.0，SQLite 3.49.1，SQLAlchemy 2.1.9，PySide6 6.12.1，`QT_QPA_PLATFORM=offscreen`；`secretstorage`/`keyring`/`jeepney` 已装，`dbus` Python 模块缺失，`DBUS_SESSION_BUS_ADDRESS` 未设置。
- Windows DPAPI 后端未在真实 Windows 实机验收；macOS Keychain 未实现；Linux Secret Service happy path 未在本环境验收。Linux 结果不代表 Win/mac 实机。

## 八、已知接缝、未解决边界与剩余风险（据实记录，不销账）

- **平台后端验收边界沿用 R3**：Windows DPAPI 密封 / 解封 / 重启读取 / 跨进程共享需真实 Windows 复测；Linux Secret Service 真实生成 / 取回 / 落库路径需具备 gnome-keyring / kwallet 的实机复测；macOS Keychain 尚未落地。
- **兜底文件为受限权限明文信封**：`FileFallbackSigningStore` 信封内 `secret_hex` 以明文 JSON 存储、权限 `0o600`、`O_EXCL` 创建；该兜底是设计内弱兜底，不隔离同用户恶意程序。
- **后续批次未定项**：崩溃中断轮换的持久化恢复、跨设备 / 跨用户 re-pair 后旧身份未终结授权不复活的持久化核验、`previous` 保留窗口时长定稿、公开元数据（`key_id` 等）落库形态。
- 本方案不防御同一 OS 用户、相同权限的恶意程序；不防御已进入 NCM2 进程内存的执行体读取秘密；不解决跨机器 / 多端同步 / 网络分区一致性。
- 未连 N1 正式库 / 正式目录 / 真实云端；未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理；缤纷 S3 继续暂停；未启动 E1–E4；未解除生产写门禁。

## 九、交付物与核验

- 功能代码 + 测试 + 本交付说明 + 测试记录 + 定向 / 相关回归 / 全量结果留存。
- 核验：本批源码改动仅 `context.py`、`security/signing.py`、`security/__init__.py`、`ui/app.py`；`grant_service.py`、`issuer.py`、`confirm_service.py` 及 D-α 至 D-δ 生产实现文件不在改动清单内。
- Raw 指纹核验记录见同前缀 `_Raw指纹核验记录.md`（push 后按 main 分支取 Raw 逐字节比对）。
- 本批停在待 ChatGPT 独立复核状态；**未自行宣布 UV-7B 或 UV-7 整体关闭**。
