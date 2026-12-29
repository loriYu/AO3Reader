# NCM2 批次 UV-7B-IMPL R2 · 生产持久化 SigningSecretStore 接入 · 交付说明

> 设计依据：《UV-7B R1 生产跨进程 HMAC 秘密可信分发 设计与威胁分析（已通过 ChatGPT 独立设计复核）》。
> 开工基线（上一批 UV-7B-IMPL）：功能提交 `cb965bfed3ebdcf1ff99cf90d62e3f9b253d9467`；Raw 留证 `f829b22a15beec35603c8d2627420ac535844bfe`（= 开工时 `origin/main` HEAD）。
> 更早固定基线：UV-7A R1 功能提交 `307cd9863d7414bd87e8b47941b66c6c9e1f1316`；UV-7A R1 Raw `d8aff059e11dc45693dd4bbc9a00d4adb8992aba`。
> N1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（对照快照，不回退）。
> 本批范围：在上一批已落地的 `SigningMaterial` / `SigningKeySet` / Store 抽象与三服务统一注入基础上，把受信任持久化 `SigningSecretStore` 真正接入 AppContext 生产链；三平台后端按真实环境实现，不能实现 / 验收的明确标 `unsupported/unverified`，不冒充三平台完成。**不重做**已完成的材料模型、HMAC、三服务注入与 UV-7A。

## 一、开工前核对

- `git fetch origin main` 后 `local HEAD = origin/main = f829b22a15beec35603c8d2627420ac535844bfe`，tracked 工作区干净（未跟踪项仅运行时 `__pycache__/`、`dev/`、`logs/` 与两份待复核设计稿，均不随提交）。
- 复核上一批阻断三点：① 持久化平台 Store 未接入 AppContext 生产链；② `EphemeralBootstrapStore` 仍是过渡接缝；③ 三平台持久化后端均未实际实现。本批逐项收口（见第二、三、八节）。
- 通读现状装配路径：生产入口 `Ncm2Application`（`ui/app.py`）→ `AppContext`（`context.py`）→ `attach_database`；签发器 / `GrantService` / `ConfirmService` 经 `_resolve_signing()` 取材料。HMAC 为 `permit.compute_tag`（HMAC-SHA256）+ `hmac.compare_digest`，核验顺序固定：取行 → 身份 / 完整性核验 → 状态 / 过期 → 模式代际 → 绑定 → CAS 条件更新。

## 二、改动清单（生产源码 5 个；测试迁移 8 个；定向测试 1 个）

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/security/signing.py` | ① 平台状态常量 `STATUS_LIVE_UNVERIFIED="IMPLEMENTED_LIVE_UNVERIFIED"`、`STATUS_NOT_IMPLEMENTED="UNVERIFIED_NOT_IMPLEMENTED"`；② 信封序列化辅助 `_envelope_dict()`（公开身份 + 版本 + 秘密 hex）；③ `LinuxSecretServiceStore` 改为基于 `secretstorage` 公开 API 的真实后端：`dbus_init()` → 默认 collection → 按固定属性 `application=ncm2-signing` `search_items`，存在则解封信封，缺失则 CSPRNG 生成并 `create_item` 落库；后端缺失 / DBus 不可达 / 钥匙环缺失或锁定返回 `None`（首选不可用，交兜底判定），材料损坏 / 解封失败 / 读写异常直接 fail-closed；④ Win / macOS 适配器为诚实占位，`IMPLEMENTATION_STATUS = STATUS_NOT_IMPLEMENTED`，`load()` 抛 `SigningStoreUnavailableError`，不占位冒充 DPAPI / Keychain 调用。 |
| `src/ncm2/context.py` | 构造函数新增可选 `isolated_test` / `signing_store` / `signing_material`；新增 `attach_production_signing_store(*, fallback_enabled=False, fallback_dir=None)` 经 `build_platform_store` 装配持久 Store；`_resolve_signing()` 回退 ephemeral 的边界在 docstring 明确标注为隔离 / 测试便利接缝（见第八节待复核判断点）。CRLF 行尾，字节级补丁，无整文件 churn。 |
| `src/ncm2/ui/app.py` | `Ncm2Application` 新增 `signing_store` 参数；全新生产上下文在 `attach_database()` **之前**调用 `attach_production_signing_store`；文件兜底由环境变量 `NCM2_SIGNING_FILE_FALLBACK`（truthy：`1/true/yes/on`）显式开启、`NCM2_SIGNING_DIR` 指定目录，**默认关闭**；未显式启用时首选不可用即 fail-closed。 |
| `main.py` | `create_application` 透传 `signing_store` 受控装配注入接缝。 |
| `src/ncm2/ui/trial_app.py` | 试用形态构造 `AppContext(..., isolated_test=True)`，隔离试用与生产链区分。 |
| `tests/test_uv7b_signing.py` | 定向 25 例（上一批 20 + 本批新增 5，见第五节）。 |
| 启动测试 env 迁移（8 个） | 9 个经 `create_application` / `Ncm2Application` 的启动测试，在辅助函数 / 用例内 `monkeypatch.setenv` 显式开启文件兜底（`NCM2_SIGNING_DIR=tmp_path`、`NCM2_SIGNING_FILE_FALLBACK=1`）；直连 `AppContext` 的隔离测试无需改动。涉及 `test_context.py`、`test_ncm2_c1_app_integration.py`、`test_grant_startup_resilience.py`、`test_zzz_grant_startup_wiring.py`、`test_d7_batch_d_r2_application_boot.py`、`test_ncm2_d85_r2_rules_catalog.py`、`test_d7_e2_upload_service.py`、`test_d7_e3_delete_service.py`、`test_d7_e1_r1_cloud_read_assembly.py`。 |

## 三、生产链落地口径（对照阻断三点）

1. **持久 Store 接入生产链**：生产入口 `Ncm2Application` 在挂库前经 `attach_production_signing_store` 装配平台持久 Store；同一 OS 用户、同一安装实例的多个进程从同一受信任持久来源取得一致材料；`issuer_ref` 稳定，不在每次进程启动重新生成。
2. **EphemeralBootstrap 收口**：容器层 ephemeral 回退保留为"直连容器的隔离 / 测试便利接缝"；持久可信 Store 仅由生产入口显式装配。首选凭据不可用即由 Store 层 fail-closed，不在生产链落到临时秘密。**该折中是否满足"AppContext 生产装配不得默认使用 EphemeralBootstrap"，列为待 ChatGPT 独立复核判断点**（见第八节）。
3. **平台后端真实实现边界**：
   - Linux：`secretstorage` 公开 API 后端，`IMPLEMENTATION_STATUS = IMPLEMENTED_LIVE_UNVERIFIED`；本无头环境无 DBus 会话总线，仅能验证"不可用即 fail-closed"，真实读写钥匙环 happy path 未在本环境验收。
   - Windows DPAPI / 凭据管理器：`UNVERIFIED_NOT_IMPLEMENTED`，未实现未验收，不冒充。
   - macOS Keychain：`UNVERIFIED_NOT_IMPLEMENTED`，未实现未验收，不冒充。
   - 平台适配隔离，任一平台不可用不破坏其他平台 fail-closed 行为。

## 四、保留不变量（未改动，不可削弱）

- HMAC-SHA256 + `compare_digest`；身份 / 完整性核验继续先于 CAS，绝不把 CAS 成功当作 HMAC 验证成功。
- 授权签发 / 消费 / 撤销状态机、绑定核验、模式 / 代际复核、审计前置、副作用前锁、ONCE / max_uses=1 全部不变。
- 保留 UV-7A 多进程 CAS 行为与既有跨进程回归；未削弱 D-α 至 D-δ 已通过机制。
- 轮换保持 `current + previous` 有限窗口；材料丢失或轮换失败不生成新秘密放行，旧身份未终结授权不因重绑复活。
- 秘密不进普通 SQLite 字段、普通配置、日志、命令行参数；未新增生产共享秘密存储。

## 五、测试覆盖（`tests/test_uv7b_signing.py`，25 例）

上一批 20 例保留：材料模型校验、静态 Store、文件兜底默认关闭 / 往返 / 权限过宽 / 损坏信封 / 版本不支持、Linux 首选不可用 fail-closed、Win/mac 适配器 fail-closed、spawn 双进程共享材料、Context 向 grant/confirm 注入同材料、Issuer 用注入材料、不同身份 / 同身份不同秘密 CAS 前拒绝、轮换窗口 previous 接受 → 退役拒绝、`keyset.match` 定位、秘密不落普通库。

本批新增 5 例：

- `test_platform_adapters_declare_honest_status`：平台状态标记与诚实声明一致（Linux 为 LIVE_UNVERIFIED，Win/mac 为 NOT_IMPLEMENTED）。
- `test_production_store_fails_closed_without_fallback`：生产 Store 未启用兜底时 fail-closed，且不残留临时材料、不自动生成秘密放行。
- `test_fresh_store_reload_returns_same_material`：全新 Store 实例重启后读回同一材料（同 secret / issuer_ref / key_id / format_version）。
- `test_secret_not_in_public_config_or_argv`：秘密不进公开配置与 `argv`。
- `test_two_processes_share_material_and_hmac_verify`：两个独立 spawn 进程共享材料，跨进程 `compare_digest` HMAC 互验成功。

既有回归保留：HMAC 失败不进入 CAS 成功路径；current/previous 轮换与退役；进程崩溃恢复（UV-7A E-A/E-B）；ONCE/max_uses=1；UV-7A 多进程竞争与崩溃恢复。

## 六、测试结果（详见同前缀结果文件）

- UV-7B 定向 + UV-7A 跨进程：**32 passed**（0 failed，12.14s）。
- 安全 / 授权 / 签发 / 上下文 / 模式 / D 链相关回归：**380 passed, 2 skipped, 0 failed**（39.00s）。
- 全量回归：**2316 passed, 2 skipped, 0 failed**（277.15s，107 warnings；基线 2311 + 本批定向新增 5 例）。

## 七、Linux 环境与平台适配说明（据实，不冒充实机）

- 本批在 vm Linux 执行：Python 3.12.11，pytest 9.2.0，SQLite 3.49.1，SQLAlchemy 2.1.9，PySide6 6.12.1，`QT_QPA_PLATFORM=offscreen`；`secretstorage`/`keyring`/`jeepney` 已装，`dbus` Python 模块缺失，`DBUS_SESSION_BUS_ADDRESS` 未设置，`secretstorage.dbus_init()` 抛 `SecretServiceNotAvailableException`。
- 未在 Windows DPAPI / 凭据管理器、macOS Keychain 实机验收；对应适配器为未实现占位，本环境结果不代表这些平台已支持。Linux 结果不代表 Win/mac 实机。
- 运行环境事实已据实记录，未冒充 Windows 实测。

## 八、已知接缝、待复核判断点与剩余风险（据实记录，不销账）

- **待复核判断点（容器层 ephemeral 接缝）**：容器 `AppContext` 层保留 ephemeral 回退作为直连容器的隔离 / 测试便利接缝；持久 Store 仅由生产入口 `Ncm2Application` 显式装配。若独立复核判定容器层仍须严格 fail-closed（即未注入持久材料即在容器层抛错），需再评估既有 24 个文件、47 处直连 `AppContext(...)` 隔离 / 集成测试的迁移成本；本批未擅自放宽断言或删除测试制造全绿。
- **Linux Secret Service happy path 未验收**：后端代码基于 `secretstorage` 公开 API，但本无头环境无 DBus 会话总线，真实生成 / 取回 / 解信封 / `create_item` 落库路径未实测，需在具备 gnome-keyring / kwallet 的实机复测。
- **Win/mac 后端未实现**：DPAPI（`CryptProtectData`/`CredWrite`）、Keychain（`SecKeychainAddGenericPassword`）尚未落地，对应适配分支仅保留隔离与 fail-closed。
- **兜底文件为受限权限明文信封**：`FileFallbackSigningStore` 信封内 `secret_hex` 以明文 JSON 存储、权限收紧 `0o600`、`O_EXCL` 创建；尚未按设计稿进一步做 OS 上下文密封封装。该兜底是设计内弱兜底，不隔离同用户恶意程序。
- **后续批次未定项**：崩溃中断轮换的持久化恢复、跨设备 / 跨用户 re-pair 后旧身份未终结授权不复活的持久化核验、`previous` 保留窗口时长定稿、公开元数据（`key_id` 等）落库形态。
- 本方案不防御同一 OS 用户、相同权限的恶意程序；不防御已进入 NCM2 进程内存的执行体读取秘密；不解决跨机器 / 多端同步 / 网络分区一致性。
- 未连 N1 正式库 / 正式目录 / 真实云端；未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理；缤纷 S3 继续暂停；未启动 E1–E4；未解除生产写门禁。

## 九、交付物

- 功能代码 + 测试 + 本交付说明 + 测试记录 + 定向 / 相关回归 / 全量结果留存。
- Raw 指纹核验记录见同前缀 `_Raw指纹核验记录.md`（push 后按 main 分支取 Raw 逐字节比对）。
- 本批停在待 ChatGPT 独立复核状态；**未自行宣布 UV-7B 或 UV-7 整体关闭**。
