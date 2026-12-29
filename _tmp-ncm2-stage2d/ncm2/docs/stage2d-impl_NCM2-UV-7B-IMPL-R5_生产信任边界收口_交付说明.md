# NCM2 批次 UV-7B-IMPL R5 · 取消可伪造 SOURCE 信任、收口生产装配入口 · 交付说明

> 设计依据：《UV-7B R1 生产跨进程 HMAC 秘密可信分发 设计与威胁分析（已通过 ChatGPT 独立设计复核）》。
> 开工基线（R4）：功能提交 `b79e6ef5adbdec2ec37ff5275e756f69dcabb634`；Raw 留证 `7de46e643f8b7eea4f3e61674821d0484002035e`（= 开工时 `origin/main` HEAD）。
> 更早固定基线：R3 功能 `00f2d0c18b85c9e31eee87911b96fd0c5b7b22fd`；R3 Raw `05a307ed16499b4c931446b68036b134d98db88e`；UV-7A R1 功能 `307cd9863d7414bd87e8b47941b66c6c9e1f1316`；UV-7A R1 Raw `d8aff059e11dc45693dd4bbc9a00d4adb8992aba`。
> N1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（对照快照，不回退）。
> 本批范围：封闭 R4 独立复核指出的两个残留缺陷——① `SigningSecretStore.SOURCE` 是可被继承覆盖的普通类属性，`attach_signing_store()` 直接读它判定来源，自定义 / 子类可覆写 `SOURCE=PERSISTENT_STORE` 伪装持久来源；② `TestPersistentSigningStore` 虽标注非生产 API，却留在生产 `signing.py` 并从 `security/__init__.py` 导出，`__test__=False` 不构成运行时访问限制。**不重做** HMAC / `SigningMaterial` / `SigningKeySet` / 轮换模型 / DPAPI；不扩大到 macOS Keychain 专题。

## 一、开工前核对

- `git fetch origin main` 后 `local HEAD = origin/main = 7de46e643f8b7eea4f3e61674821d0484002035e`，tracked 工作区干净（未跟踪项仅运行时 `__pycache__/`、`dev/`、`logs/` 与两份待复核设计稿，均不随提交）。
- 通读现状装配路径：生产入口 `Ncm2Application`（`ui/app.py`）→ `AppContext`（`context.py`）→ `attach_database` → `attach_grant_service` / `attach_confirm_service` / `attach_protected_entry`；签发器 / 授权 / 确认服务经 `_resolve_signing()` 取同一份材料。
- R4 残留绕过：门禁读 Store 自报的 `SOURCE`；`TestPersistentSigningStore` 位于生产包并对外导出。

## 二、改动清单（生产源码 4 个；测试 6 个，含新增测试支持模块）

### 生产源码

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/security/signing.py` | ① 移除 Store 基类及各内置实现上的 `SOURCE` 类属性（`StaticSigningStore` / `EphemeralBootstrapStore` / `FileFallbackSigningStore` / `WindowsCredentialStoreAdapter` / `LinuxSecretServiceStore` 一并去掉），生产门禁不再读取任何 Store 自报来源属性；② 删除生产模块内的 `TestPersistentSigningStore`；③ `SigningSource` 枚举保留，仅作为上下文记录的可观测来源标签，不作为信任判据。 |
| `src/ncm2/context.py` | ① 新增内部受控可信标记 `_signing_trusted`（默认 `False`）与工厂产物类型记录 `_signing_store_type`；② `attach_signing_material` / `attach_signing_store` 通用接缝一律置 `_signing_trusted=False`，`attach_signing_store` 不再 `getattr(store, "SOURCE", ...)`；③ 唯一受控工厂路径 `attach_production_signing_store()`：调用 `build_platform_store()` 取得工厂产物、解封材料后置 `_signing_trusted=True`、记录 `type(store).__name__`；④ `require_persistent_signing()` 与生产态 `_resolve_signing()` 只判 `_signing_trusted`，不再等值比较 `SOURCE` 枚举。 |
| `src/ncm2/ui/app.py` | 生产入口：① `signing_store` 参数非 `None` 直接 `SigningStoreUnavailableError`，不再把调用方注入的任意 Store 接入上下文；② 外部 context 已持有材料（`has_signing_material()`）同样拒绝，不得经空 / 注入 context 绕过；③ 之后才由受控工厂 `attach_production_signing_store()` 装配、`require_persistent_signing()` 门禁，再 `attach_database()`；门禁先于数据库挂载与后续业务装配。 |
| `src/ncm2/security/__init__.py` | 从导入与 `__all__` 撤下 `TestPersistentSigningStore`；生产包导出接口不再包含可实例化取得持久信任的测试类。 |

### 测试与测试支持

| 文件 | 改动 |
| --- | --- |
| `tests/signing_seam.py`（新增） | 测试专用支持模块（**非生产 API**，仅供 `tests/` 引用，`src/` 不得 import）：`TestPersistentSigningStore`（固定材料假持久 Store，不声明任何可信来源属性）；`build_production_context(paths, fallback_dir)` 经真实受控工厂（显式文件兜底）装配可信上下文，供下游生产形态装配测试复用。 |
| `tests/conftest.py` | 把 `tests/` 目录加入导入路径，供测试支持模块被各用例引用。 |
| `tests/test_uv7b_signing.py` | 撤下从 `ncm2.security` 导入的测试 Store；新增伪造来源反例、入口拒绝任意 Store、生产包不导出测试 Store、受控工厂放行等用例；改写原读 `.SOURCE` / 依赖 `attach_signing_store` 授予持久信任的用例。 |
| `tests/test_d7_batch_d_production_gate.py`、`tests/test_d7_batch_d_r2_trusted_mode.py`、`tests/test_d_delta_authoritative_context.py`、`tests/test_d_delta_r1_batch_lock_race.py` | 生产复刻夹具改经 `build_production_context()`（真实工厂兜底）装配，不再手缝固定材料 / 注入测试 Store；撤下不再使用的 `SigningMaterial` / `TestPersistentSigningStore` 导入。 |

## 三、生产信任判断代码路径（防伪装依据）

1. **信任只由受控装配路径建立**：全仓唯一把 `_signing_trusted` 置 `True` 的位置是 `AppContext.attach_production_signing_store()`；该方法内部调用受控平台工厂 `build_platform_store()`，材料来自工厂产物解封。`attach_signing_material()`、`attach_signing_store()` 两个通用接缝都置 `False`。
2. **门禁不读 Store 自报属性**：`require_persistent_signing()` 与生产态 `_resolve_signing()` 只读 `self._signing_trusted`；不存在对 `SOURCE`、`__qualname__`、`__class__` 等任何 Store 侧可覆盖属性的判断。自定义 `SigningSecretStore` 子类、`StaticSigningStore` 子类覆写来源属性，都无法把自己标成可信来源。
3. **工厂产物类型留痕但不作自证**：`_signing_store_type` 记录工厂产物的具体类名用于观测；放行与否仍只看 `_signing_trusted`，不被 Store 类名 / 属性反推。
4. **生产入口不接受外部注入**：`Ncm2Application` 构造阶段拒绝非 `None` 的 `signing_store`，也拒绝 context 已预置材料；持久材料只能由工厂读取。调用方无法通过传入一个空 / 注入 `AppContext` 跳过持久 Store 门禁。
5. **测试接缝不开放为生产 API**：`TestPersistentSigningStore` 仅存在于 `tests/signing_seam.py`；生产包 `ncm2.security` 与 `ncm2.security.signing` 均无该符号，`__all__` 不含它。

## 四、测试覆盖（R5 任务书三、1–10）

| 任务书编号 | 场景 | 用例 | 结果 |
| --- | --- | --- | --- |
| 1 | 自定义 `SigningSecretStore` 子类伪造 `SOURCE=PERSISTENT_STORE` → 拒绝 | `test_custom_subclass_forging_persistent_source_rejected` | `_resolve_signing()` / `require_persistent_signing()` 均 fail-closed |
| 2 | `StaticSigningStore` 子类伪造 `SOURCE=PERSISTENT_STORE` → 拒绝 | `test_static_subclass_forging_persistent_source_rejected` | 门禁拒绝 |
| 3 | 直接注入 `SigningMaterial` → 生产入口拒绝 | `test_injected_material_rejected_in_production`（R4 保留） | 来源 `TEST_INJECTED`，门禁拒绝 |
| 4 | `Ncm2Application` 传入任意 `signing_store` → 拒绝 | `test_app_rejects_static_signing_store`、`test_app_rejects_test_persistent_seam_store`、`test_app_rejects_custom_forged_persistent_store` | 入口构造阶段拒绝 |
| 5 | 测试 Store 不在生产包导出接口 | `test_production_package_does_not_export_test_store` | `ncm2.security` / `signing` 模块无该符号，`__all__` 不含 |
| 6 | 生产入口自行创建真实平台 Store，正确取得材料 → 放行 | `test_file_fallback_via_production_factory_passes_gate`（显式文件兜底，本环境可达持久后端） | 工厂路径解封材料，`require_persistent_signing()` 放行 |
| 7 | 平台 Store 故障 → 数据库不挂载 | `test_passed_empty_context_does_not_bypass_production_store`（R3/R4 保留） | 门禁先于 `db_session` / `grant_service` 装配 |
| 8 | `isolated_test=True` 隔离形态仍可用 ephemeral | `test_resolve_signing_isolated_allows_ephemeral`（R3 保留） | 隔离形态放行进程内临时材料 |
| 9 | UV-7A 多进程 / CAS / 崩溃恢复 / ONCE·max_uses=1 回归 | `test_uv7a_cross_process.py`、`test_grant_service.py`、`test_d5_*` 等（相关回归集内） | 全绿，无回退 |
| 10 | 三服务与 D-α~δ 不修改 | 见第九节 `git diff` 核验 | 受保护文件不在改动清单 |

## 五、保留不变量（未改动，不可削弱）

- HMAC-SHA256 + `compare_digest`；身份 / 完整性核验继续先于 CAS，绝不把 CAS 成功当作 HMAC 验证成功。
- 授权签发 / 消费 / 撤销状态机、绑定核验、模式 / 代际复核、审计前置、副作用前锁、ONCE / max_uses=1 全部不变。
- 轮换保持 `current + previous` 有限窗口；材料丢失或轮换失败不生成新秘密放行，旧身份未终结授权不因重新绑定复活。
- 秘密不进普通 SQLite 字段、普通配置、日志、命令行参数；未新增生产共享秘密存储。
- `isolated_test=True` 只能由装配方显式传入；不从环境变量、运行异常或 Store 故障自动开启。
- 显式文件兜底仍默认关闭，仅用户 / 装配方显式启用才使用；保留其弱安全边界（同用户恶意程序不隔离）。
- 三服务 `grant_service.py` / `issuer.py` / `confirm_service.py` 与 D-α 至 D-δ 已通过生产实现文件本批**未修改**（见第九节核验）。

## 六、测试结果（详见同前缀结果文件）

- UV-7B 定向（`tests/test_uv7b_signing.py`）：**40 passed, 2 skipped, 0 failed**（2 例为 Windows 实机 `skipif`）。
- 安全 / 授权 / 上下文 / 模式 / D 链 / 任务相关回归：**523 passed, 4 skipped, 0 failed**。
- 全量回归：**2331 passed, 4 skipped, 0 failed**（2 例 Windows `skipif` + 2 例既有跳过）。

## 七、Linux 环境与平台适配说明（据实，不冒充实机）

- 本批在 vm Linux 执行：Python 3.12.11，pytest 9.2.0，SQLite 3.49.1，SQLAlchemy 2.1.9，PySide6 6.12.1，`QT_QPA_PLATFORM=offscreen`；`secretstorage`/`keyring`/`jeepney` 已装，`dbus` Python 模块缺失，`DBUS_SESSION_BUS_ADDRESS` 未设置。
- Windows DPAPI 后端未在真实 Windows 实机验收；macOS Keychain 未实现；Linux Secret Service happy path 未在本环境验收。Linux 结果不代表 Win/mac 实机。

## 八、已知接缝、未解决边界与剩余风险（据实记录，不销账）

- **平台后端验收边界沿用 R3**：Windows DPAPI 密封 / 解封 / 重启读取 / 跨进程共享需真实 Windows 复测；Linux Secret Service 真实生成 / 取回 / 落库路径需具备 gnome-keyring / kwallet 的实机复测；macOS Keychain 尚未落地。
- **兜底文件为受限权限明文信封**：`FileFallbackSigningStore` 信封内 `secret_hex` 以明文 JSON 存储、权限 `0o600`、`O_EXCL` 创建；该兜底是设计内弱兜底，不隔离同用户恶意程序。
- 本方案不防御同一 OS 用户、相同权限的恶意程序；不防御已进入 NCM2 进程内存的执行体读取秘密；不解决跨机器 / 多端同步 / 网络分区一致性。
- 未连 N1 正式库 / 正式目录 / 真实云端；未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理；缤纷 S3 继续暂停；未启动 E1–E4；未解除生产写门禁。

## 九、交付物与核验

- 功能代码 + 测试 + 本交付说明 + 测试记录 + 定向 / 相关回归 / 全量结果留存。
- 核验：本批源码改动仅 `context.py`、`security/signing.py`、`security/__init__.py`、`ui/app.py`；`grant_service.py`、`issuer.py`、`confirm_service.py` 及 D-α 至 D-δ 生产实现文件不在改动清单内。
- Raw 指纹核验记录见同前缀 `_Raw指纹核验记录.md`（push 后按 main 分支取 Raw 逐字节比对）。
- 本批停在待 ChatGPT 独立复核状态；**未自行宣布 UV-7B 或 UV-7 整体关闭**。
