# NCM2 批次 UV-7B-IMPL R3 · isolated_test 严格门禁收口 + Windows 持久化签名 Store · 交付说明

> 设计依据：《UV-7B R1 生产跨进程 HMAC 秘密可信分发 设计与威胁分析（已通过 ChatGPT 独立设计复核）》。
> 开工基线（R2）：功能提交 `c1671873838e6e5b063f4a20ff683350bf56d6fd`；Raw 留证 `b174bffeb8a41854d8f3d1f151acdb3c3093725b`（= 开工时 `origin/main` HEAD）。
> 更早固定基线：UV-7A R1 功能提交 `307cd9863d7414bd87e8b47941b66c6c9e1f1316`；UV-7A R1 Raw `d8aff059e11dc45693dd4bbc9a00d4adb8992aba`。
> N1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（对照快照，不回退）。
> 本批范围：修复 R2 复核确认的两处装配缺陷——① `AppContext._resolve_signing()` 未真正按 `isolated_test` 门禁；② `Ncm2Application` 传入外部 `context` 时跳过持久签名 Store 门禁；并把 Windows 后端从诚实占位改为按真实 DPAPI API 落地的实现（本环境未实机验收）。**不重做**已完成的 `SigningMaterial` / `SigningKeySet` / HMAC / 三服务统一注入 / UV-7A。

## 一、开工前核对

- `git fetch origin main` 后 `local HEAD = origin/main = b174bffeb8a41854d8f3d1f151acdb3c3093725b`，tracked 工作区干净（未跟踪项仅运行时 `__pycache__/`、`dev/`、`logs/` 与两份待复核设计稿，均不随提交）。
- 复核 R2 阻断结论：持久化平台 Store 未接入 AppContext 生产链、`EphemeralBootstrap` 仍是过渡接缝、三平台后端未实际实现；本批在 R2 已接入生产链的基础上收口运行时边界缺陷，并补 Windows 后端。
- 通读现状装配路径：生产入口 `Ncm2Application`（`ui/app.py`）→ `AppContext`（`context.py`）→ `attach_database` → `attach_grant_service` / `attach_confirm_service` / `attach_protected_entry`；签发器 / 授权 / 确认服务经 `_resolve_signing()` 取同一份材料。HMAC 为 HMAC-SHA256 + `hmac.compare_digest`，身份 / 完整性核验先于 CAS。

## 二、改动清单（生产源码 3 个；测试迁移 16 个；定向测试 1 个）

### 生产源码

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/context.py` | ① 新增 `has_signing_material()` 公开判定；② `_resolve_signing()` 改为严格门禁：已注入 / 已从持久 Store 读取的材料直接返回（不受 `isolated_test` 影响）；未持有材料且 `isolated_test=True` 才允许 `EphemeralBootstrapStore`；未持有材料且 `isolated_test=False` 抛 `SigningStoreUnavailableError`（"生产容器未取得持久签名材料；拒绝自动生成进程内临时秘密放行"）；③ `isolated_test` 只能由装配方显式传入，默认 `False`，不从环境变量 / 运行异常 / Store 故障自动开启。CRLF 行尾，字节级补丁，无整文件 churn。 |
| `src/ncm2/ui/app.py` | 修复 context 注入绕过：原逻辑为 `signing_store` 注入否则 `elif context is None` 才挂生产 Store，传入空 `AppContext` 即跳过门禁；改为 `elif not self.context.has_signing_material()`——无论 context 是否由调用方传入，只要未持有持久材料就经 `attach_production_signing_store` 装配；兜底仍由 env `NCM2_SIGNING_FILE_FALLBACK`（`1/true/yes/on`）+ `NCM2_SIGNING_DIR` 显式开启，默认关闭。 |
| `src/ncm2/security/signing.py` | ① 顶部补 `import base64`；② `WindowsCredentialStoreAdapter` 从占位改为 DPAPI 后端：私有助手 `_win32_dpapi_protect` / `_win32_dpapi_unprotect` 仅在 win32 调用 `crypt32.CryptProtectData` / `CryptUnprotectData`（`DATA_BLOB` 结构、`kernel32.LocalFree` 释放）；密封块落盘记录为 JSON `{format_version, sealed_b64}`（base64 密文），明文秘密不写普通 JSON / SQLite / 配置 / 日志 / argv；状态标 `STATUS_LIVE_UNVERIFIED`；非 win32 直接抛 `SigningStoreUnavailableError`；③ `build_platform_store` win32 分支向后端透传 `fallback_enabled` / `fallback_dir`；④ macOS `KeychainStoreAdapter` 保持 `_UnverifiedPlatformAdapter` 占位、`STATUS_NOT_IMPLEMENTED`，不冒充。 |

### 测试迁移（隔离 / 生产夹具接缝，不改变生产语义）

- **隔离 UI 循环用例**（entry 显式 `isolated_test=True`、无生产 grant 链）：构造改为 `AppContext(isolated_test=True)`，覆盖 `test_ui_b5.py`、`test_ui_import_meta_edit_loop.py`、`test_ui_meta_edit_loop.py`、`test_ui_preview_consistency.py`、`test_ui_trial_import_loop.py`、`test_context.py`、`test_d4_grant_entry.py`、`test_d6_d_privacy_leak_closure.py`、`test_d6_d_privacy_platform_search.py`、`test_d6_d_ui_presentation.py`、`test_grant_startup_resilience.py`、`test_zzz_grant_startup_wiring.py`。
- **生产复刻夹具**（attach grant/entry/confirm、`GrantedTaskService(..., isolated_test=False)`）：保持生产语义，构造时经受控接缝注入 `signing_material=SigningMaterial.generate()`（ sanctioned 测试接缝，不误认为生产持久存储），覆盖 `test_d7_batch_d_production_gate.py`、`test_d7_batch_d_r2_trusted_mode.py`、`test_d_delta_authoritative_context.py`、`test_d_delta_r1_batch_lock_race.py`。

## 三、生产链落地口径（对照 R3 任务书）

1. **严格门禁**：生产容器（`isolated_test=False`，默认）未取得持久材料即 fail-closed，不自动生成进程内临时秘密；只有明确隔离 / 测试形态（`isolated_test=True`）才允许 ephemeral。
2. **外部 context 不能绕过**：`Ncm2Application` 不因调用方传入一个空 `AppContext` 跳过持久 Store；未持有材料即走生产 Store 装配，失败即停止，数据库挂载与后续业务装配不继续。
3. **受控注入保留**：`StaticSigningStore` / `SigningMaterial` 直接注入接缝保留，仅供隔离 / 测试装配，不被误认为生产持久存储。
4. **平台后端边界**：
   - Windows DPAPI：代码按 win32 `CryptProtectData` / `CryptUnprotectData` 落地，`STATUS_LIVE_UNVERIFIED`；当前无头 Linux 未执行读写 / 重启读取 / 跨进程共享，需真实 Windows 复测。
   - macOS Keychain：`STATUS_NOT_IMPLEMENTED`，未实现未验收，不冒充。
   - Linux Secret Service：沿用 R2 `secretstorage` 后端，`STATUS_LIVE_UNVERIFIED`；本环境无 DBus 会话总线，仅验证"不可用即 fail-closed"。
   - 平台适配隔离，任一平台不可用不破坏其他平台 fail-closed 行为。

## 四、保留不变量（未改动，不可削弱）

- HMAC-SHA256 + `compare_digest`；身份 / 完整性核验继续先于 CAS，绝不把 CAS 成功当作 HMAC 验证成功。
- 授权签发 / 消费 / 撤销状态机、绑定核验、模式 / 代际复核、审计前置、副作用前锁、ONCE / max_uses=1 全部不变。
- 保留 UV-7A 多进程 CAS 行为与既有跨进程回归；未削弱 D-α 至 D-δ 已通过机制。
- 轮换保持 `current + previous` 有限窗口；材料丢失或轮换失败不生成新秘密放行，旧身份未终结授权不因重新绑定复活。
- 秘密不进普通 SQLite 字段、普通配置、日志、命令行参数；未新增生产共享秘密存储。
- 三服务 `grant_service.py` / `issuer.py` / `confirm_service.py` 与 D-α 至 D-δ 已通过生产实现文件本批**未修改**（见第九节核验）。

## 五、测试覆盖（`tests/test_uv7b_signing.py`）

### R3 新增确定性用例

- `test_resolve_signing_production_without_material_fails_closed`：`isolated_test=False` 无材料 → `_resolve_signing()` 拒绝，且不残留临时材料。
- `test_resolve_signing_isolated_allows_ephemeral`：`isolated_test=True` 无材料 → 允许 ephemeral，同进程缓存同一份。
- `test_injected_material_ignores_isolated_flag`：已注入材料在 `isolated_test` 两种取值下都直接返回注入实例。
- `test_passed_empty_context_does_not_bypass_production_store`：生产 `Ncm2Application(context=空 ctx)` 兜底关闭时于持久 Store 门禁处 fail-closed；未留材料、未挂授权 / 数据库槽位。
- `test_secret_not_emitted_to_log`：材料秘密不进入日志；公开身份 / key_id 可留痕。
- `test_windows_adapter_persists_same_material_across_restart`（`skipif` 非 win32）：重启后全新 Store 实例读回一致材料。
- `test_windows_two_processes_share_material`（`skipif` 非 win32）：同机两独立进程经 DPAPI 密封块读取同一材料。

### 既有覆盖保留

材料模型校验、静态 Store、文件兜底默认关闭 / 往返 / 权限过宽 / 损坏信封 / 版本不支持、Linux 首选不可用 fail-closed、mac 占位 fail-closed、spawn 双进程共享材料与 HMAC 互验、Context 向 grant/confirm 注入同材料、Issuer 用注入材料、不同身份 / 同身份不同秘密 CAS 前拒绝、轮换窗口 previous 接受 → 退役拒绝、`keyset.match` 定位、秘密不落普通库 / 配置 / argv、平台状态诚实声明。

## 六、测试结果（详见同前缀结果文件）

- UV-7B 定向 + UV-7A 跨进程：**37 passed, 2 skipped, 0 failed**（2 例为 Windows 实机 `skipif`）。
- 安全 / 授权 / 签发 / 上下文 / 模式 / D 链相关回归：**121 passed, 0 failed**。
- 全量回归：**2321 passed, 4 skipped, 0 failed**（2 例 Windows `skipif` + 2 例既有跳过）。

## 七、Linux 环境与平台适配说明（据实，不冒充实机）

- 本批在 vm Linux 执行：Python 3.12.11，pytest 9.2.0，SQLite 3.49.1，SQLAlchemy 2.1.9，PySide6 6.12.1，`QT_QPA_PLATFORM=offscreen`；`secretstorage`/`keyring`/`jeepney` 已装，`dbus` Python 模块缺失，`DBUS_SESSION_BUS_ADDRESS` 未设置。
- Windows 后端未在真实 Windows DPAPI / 凭据管理器实机验收；macOS Keychain 未实现；Linux Secret Service happy path 未在本环境验收。Linux 结果不代表 Win/mac 实机。
- 运行环境事实据实记录，未冒充 Windows 实测。

## 八、已知接缝、未解决边界与剩余风险（据实记录，不销账）

- **Windows 后端未实机验收**：DPAPI 密封 / 解封、密封块落盘、重启读取、跨进程共享均需在真实 Windows（当前 OS 用户上下文）复测；非 win32 路径确定性抛 `SigningStoreUnavailableError` 已在本环境验证。
- **Linux Secret Service happy path 未验收**：后端基于 `secretstorage` 公开 API，但本无头环境无 DBus 会话总线，真实生成 / 取回 / 解信封 / `create_item` 落库路径未实测。
- **macOS Keychain 未实现**：`SecKeychainAddGenericPassword` / 读取尚未落地，适配分支仅保留隔离与 fail-closed。
- **兜底文件为受限权限明文信封**：`FileFallbackSigningStore` 信封内 `secret_hex` 以明文 JSON 存储、权限 `0o600`、`O_EXCL` 创建；该兜底是设计内弱兜底，不隔离同用户恶意程序。
- **后续批次未定项**：崩溃中断轮换的持久化恢复、跨设备 / 跨用户 re-pair 后旧身份未终结授权不复活的持久化核验、`previous` 保留窗口时长定稿、公开元数据（`key_id` 等）落库形态。
- 本方案不防御同一 OS 用户、相同权限的恶意程序；不防御已进入 NCM2 进程内存的执行体读取秘密；不解决跨机器 / 多端同步 / 网络分区一致性。
- 未连 N1 正式库 / 正式目录 / 真实云端；未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理；缤纷 S3 继续暂停；未启动 E1–E4；未解除生产写门禁。

## 九、交付物与核验

- 功能代码 + 测试 + 本交付说明 + 测试记录 + 定向 / 相关回归 / 全量结果留存。
- 核验：本批源码改动仅 `context.py`、`security/signing.py`、`ui/app.py`；`grant_service.py`、`issuer.py`、`confirm_service.py` 及 D-α 至 D-δ 生产实现文件未在改动清单内。
- Raw 指纹核验记录见同前缀 `_Raw指纹核验记录.md`（push 后按 main 分支取 Raw 逐字节比对）。
- 本批停在待 ChatGPT 独立复核状态；**未自行宣布 UV-7B 或 UV-7 整体关闭**。
