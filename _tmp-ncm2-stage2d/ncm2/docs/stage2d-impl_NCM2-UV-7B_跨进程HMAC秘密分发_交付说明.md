# NCM2 批次 UV-7B-IMPL · 生产跨进程 HMAC SigningMaterial 可信分发 · 交付说明

> 设计依据：《UV-7B R1 生产跨进程 HMAC 秘密可信分发 设计与威胁分析（已通过 ChatGPT 独立设计复核）》。
> 开工基线：UV-7A R1 功能提交 `307cd9863d7414bd87e8b47941b66c6c9e1f1316`；UV-7A R1 Raw 留证 `d8aff059e11dc45693dd4bbc9a00d4adb8992aba`（= 开工时 `origin/main` HEAD）。
> N1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`。
> 本批范围：在已通过复核的设计内做最小可运行实现——落地 `SigningMaterial` 模型、`SigningSecretStore` 端口、统一受信任装配入口，使 `GrantService` / `PermitIssuer` / `ConfirmService` 取得同一份材料。不连正式库 / 正式目录 / 真实云端，不启动 E1–E4，不宣称 UV-7 整体解决。

## 一、开工前核对

- `git fetch origin main` 后 `local HEAD = origin/main = d8aff059…`，tracked 工作区干净（仅运行时 `__pycache__/`、`dev/`、`logs/` 与两份待复核设计稿未跟踪）。
- 开工前通读三服务现状：`GrantService`、`PermitIssuer`、`ConfirmService` 原先各自在构造时 `secrets.token_bytes(32)` + 随机 `issuer_ref`，进程间互不共享；HMAC 为 `permit.compute_tag`（HMAC-SHA256）+ `hmac.compare_digest`；核验顺序固定为取行 → 身份 / 完整性核验 → 状态 / 过期 → 模式代际 → 绑定 → CAS 条件更新。ORM 授权 / 确认行只存公开 `issuer_ref` 与 `integrity_tag`，无秘密字段。

## 二、改动清单（生产源码 5 个 + 新增 1 个；测试 1 个）

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/security/signing.py`（新增） | 不可变 `SigningMaterial(secret / issuer_ref / key_id / format_version)`；轮换窗口 `SigningKeySet(current, previous=None)`，按 `issuer_ref` 定位材料；fail-closed 错误三件套 `SigningError(PermitError)` / `SigningMaterialError` / `SigningStoreUnavailableError`。Store 端口 `SigningSecretStore`；内置 `StaticSigningStore`（注入接缝）、`EphemeralBootstrapStore`（进程内临时，非持久、非生产分发）、`FileFallbackSigningStore`（显式启用的受限文件兜底）。平台适配隔离：`WindowsCredentialStoreAdapter` / `KeychainStoreAdapter`（本环境未实现未验收，`load()` 抛 unavailable）、`LinuxSecretServiceStore`（首选钥匙环不可用，仅显式启用兜底才退文件）、`build_platform_store()` 按 `sys.platform` 分发。 |
| `src/ncm2/security/grant_service.py` | 构造函数新增可选 `material` / `previous_material`；经 `_resolve_grant_signing()` 解析统一材料，多来源秘密 / 身份不一致抛 `SigningMaterialError`；`_check_integrity` 改由 `SigningKeySet.match(issuer_ref)` 定位材料并用其秘密算摘要，身份不符在 CAS 前拒绝。未注入材料时保留原进程内随机接缝（隔离 / 测试用）。 |
| `src/ncm2/security/issuer.py` | `PermitIssuer` 构造函数新增可选 `material`；注入材料时以材料的 `secret` / `issuer_ref` 为准，否则保留原随机接缝；`issuer_id` 属性对外只读暴露。 |
| `src/ncm2/security/confirm_service.py` | `ConfirmService` 构造函数新增可选 `material`；口径同签发器：注入以材料为准，未注入保留随机接缝。 |
| `src/ncm2/context.py` | `AppContext` 私有缓存一份签名材料；新增 `attach_signing_material()` / `attach_signing_store()` / `_resolve_signing()`；`attach_protected_entry`（签发器）、`attach_grant_service`、`attach_confirm_service` 经同一 `_resolve_signing()` 注入**同一实例**。未接入持久 Store 时落到进程内临时 Bootstrap 接缝。 |
| `src/ncm2/security/__init__.py` | 导出新类型与异常。 |
| `tests/test_uv7b_signing.py`（新增） | 20 例定向测试（见第五节）。 |

## 三、四项决策落地口径

1. **平台 SecretStore 选型与降级**：`build_platform_store()` 按 `sys.platform` 分 win32 / darwin / linux 三分支，互不影响；首选凭据不可用**不静默降级**到文件；文件兜底仅在 `fallback_enabled=True` 且提供兜底目录时允许，默认关闭。Windows / macOS 适配在本 Linux 环境为未实现占位，`load()` 直接抛 `SigningStoreUnavailableError`，不伪造其他平台通过。
2. **`issuer_ref` 与 `SigningMaterial`**：`issuer_ref` 为安装级稳定公开身份，与秘密、`key_id`、`format_version` 由同一 `SigningMaterial` 承载；三服务不得各自生成生产秘密或身份。材料缺项 / 类型 / 长度 / 取值非法、多来源不一致，一律 fail-closed，不拼接部分材料、不缺省随机补身份或秘密。
3. **备份 / 恢复**：本批未实施秘密落库与备份恢复链路；普通 ORM 行仍只存公开 `issuer_ref`，秘密、`key_id` 不落普通 DB 字段。跨设备 / 跨用户显式 re-pair、重绑后旧身份未终结授权不复活的口径沿用设计稿，属后续生产接入步骤。
4. **密钥轮换**：`SigningKeySet(current, previous)` 有限窗口；`current` 用于新签发 / 当前核验，`previous` 仅在窗口内核验既有授权；退役 `previous` 后旧身份不再被 `match` 命中。轮换写入失败时维持原窗口、fail-closed 待重试，不随机生成新秘密放行。

## 四、保留不变量（未改动）

- HMAC-SHA256 + `compare_digest`；身份 / 完整性核验继续先于 CAS，绝不把 CAS 成功当作 HMAC 验证成功。
- 授权签发 / 消费 / 撤销状态机、绑定核验、模式 / 代际复核、审计前置、副作用前锁、ONCE / max_uses=1 全部不变。
- 保留 UV-7A 多进程 CAS 行为与既有跨进程回归；未削弱 D-α 至 D-δ 已通过机制。
- 秘密不进普通数据库字段、普通配置、日志、命令行参数；未新增生产共享秘密存储。

## 五、测试覆盖（`tests/test_uv7b_signing.py`，20 例）

- 材料模型：秘密长度非法、身份为空拒绝；`from_parts` 往返；注入秘密与材料不一致拒绝。
- Store 端口：静态 Store 返回材料；文件兜底默认关闭；兜底往返同一份材料；权限过宽（0o644）拒绝；损坏信封拒绝；格式版本不支持拒绝；Linux 首选不可用且未启用兜底时 fail-closed；Windows / macOS 未实现适配器 fail-closed。
- 多进程：真实 `spawn` 双进程经显式启用的文件兜底读取同一份材料（同 secret / issuer_ref / key_id），同步走 Queue，不 sleep 猜竞态。
- 统一装配：`AppContext` 向 grant / confirm 注入同一材料；`PermitIssuer` 使用注入材料。
- 不一致拒绝（CAS 前）：不同安装身份、同身份不同秘密，`consume` 在 CAS 前抛 `GrantIntegrityError`，授权仍 ISSUED/1。
- 轮换：窗口内 previous 可核验，退役后旧身份拒绝；`SigningKeySet.match` 按身份定位。
- 秘密不落普通库：DB blob 不含秘密 hex 与秘密字节；`key_id` 不落普通字段；`issuer_ref` 为公开身份允许落库。

## 六、测试结果（详见同前缀结果文件）

- UV-7B 定向：**20 passed**（0 failed）。
- 安全 / 授权 / 签发 / 上下文 / 模式等相关回归：**554 passed**（1759 deselected，0 failed）。
- 全量回归：**2311 passed, 2 skipped, 0 failed**（264.93s，107 warnings）。

## 七、Linux 环境与平台适配说明（据实，不冒充实机）

- 本批在 vm Linux 执行：Python 3.12.11，pytest 9.2.0，SQLite 3.49.1，SQLAlchemy 2.1.9，PySide6 6.12.1，`QT_QPA_PLATFORM=offscreen`。
- 未在 Windows DPAPI / 凭据管理器、macOS Keychain 实机验收；对应适配器为未实现占位，本环境结果不代表这些平台已支持。Linux Secret Service（DBus 钥匙环）后端本批未接入 secretstorage / keyring 依赖，首选路径在当前环境不可用。

## 八、已知接缝与剩余风险（据实记录，不销账）

- **持久平台 Store 的生产接入尚未在 AppContext 生产链落地**：当前生产装配在未注入材料时由 `EphemeralBootstrapStore` 在本进程内存生成临时材料，是过渡接缝，不构成跨进程分发；生产形态必须经持久 `SigningSecretStore` 取得同一材料。
- **兜底文件为受限权限明文信封**：`FileFallbackSigningStore` 信封内 `secret_hex` 以明文 JSON 存储、权限收紧到 `0o600`、`O_EXCL` 创建；尚未按设计稿进一步做 OS 上下文密封封装。该兜底是设计内弱兜底，不隔离同用户恶意程序。
- 实现层待定项（不改变设计结论）：`previous` 保留窗口时长、兜底开关配置位置与默认值、公开元数据（`key_id` 等）落库形态，留待生产接入批次定稿。
- 本方案不防御同一 OS 用户、相同权限的恶意程序；不防御已进入 NCM2 进程内存的执行体读取秘密；不解决跨机器 / 多端同步 / 网络分区一致性。
- 跨机器分布式线性化、多端授权同步、网络分区全局一致性、悬挂 issued 授权自动回收、生产跨进程模式状态实时刷新：仍未解决，未宣称解决。
- 未连 N1 正式库 / 正式目录 / 真实云端；未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理；缤纷 S3 继续暂停；未启动 E1–E4。

## 九、交付物

- 功能代码 + 测试 + 本交付说明 + 测试记录 + 定向 / 相关回归 / 全量结果留存。
- Raw 指纹核验记录见同前缀 `_Raw指纹核验记录.md`（push 后按 main 分支取 Raw 比对）。
