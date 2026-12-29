# NCM2 批次 UV-7B-IMPL R6 · 封闭外部 AppContext 子类 / 方法覆盖绕过 · 交付说明

> 设计依据：《UV-7B R1 生产跨进程 HMAC 秘密可信分发 设计与威胁分析（已通过 ChatGPT 独立设计复核）》。
> 开工基线（R5）：功能提交 `15f96f75ce899226cd43be12212e0ea573ebfb8d`；Raw 留证 `4d3f2bb6420802e89c7ccf4645cee8f61d2c5093`（= 开工时 `origin/main` HEAD）。
> 更早固定基线：R4 功能 `b79e6ef5adbdec2ec37ff5275e756f69dcabb634`；R4 Raw `7de46e643f8b7eea4f3e61674821d0484002035e`；R3 功能 `00f2d0c18b85c9e31eee87911b96fd0c5b7b22fd`；R3 Raw `05a307ed16499b4c931446b68036b134d98db88e`；UV-7A R1 功能 `307cd9863d7414bd87e8b47941b66c6c9e1f1316`；UV-7A R1 Raw `d8aff059e11dc45693dd4bbc9a00d4adb8992aba`。
> N1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（对照快照，不回退）。
> 本批范围：封闭 R5 复核指出的残留向量——生产 `Ncm2Application` 仍接受外部 `context`，并经动态分派调用 `context.attach_production_signing_store()` / `context.require_persistent_signing()`，未校验外部 context 的实际类型与方法实现；自定义 `AppContext` 子类可覆盖这两个方法（或在实例级替换绑定方法），伪造 `_signing_trusted` 与材料，跳过真实平台 Store。**不重做** HMAC / `SigningMaterial` / `SigningKeySet` / 轮换模型 / DPAPI / Secret Service；不扩大到 macOS Keychain 专题。

## 一、开工前核对

- `git fetch origin main` 后 `local HEAD = origin/main = 4d3f2bb6420802e89c7ccf4645cee8f61d2c5093`，tracked 工作区干净（未跟踪项仅运行时 `__pycache__/`、`dev/`、`logs/` 与两份待复核设计稿，均不随提交）。
- 通读现状：生产 wiring 仅 `ui/app.py` 的 `Ncm2Application(argv, seed=seed)` 不传 context/store；外部 context 注入仅出现在测试；`trial_app.py` 走独立 `isolated_test=True` 隔离链路，不经生产入口门禁。
- R5 残留绕过：入口对外部 context 只判 `has_signing_material()`，方法分派落在外部对象可覆盖的实现上；子类 / 实例级替换 / 手工置内部可信标记均可绕过。

## 二、改动清单（生产源码 1 个；测试 1 个）

### 生产源码

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/ui/app.py` | ① 新增静态校验 `_build_trusted_context(external)`：外部 context 为 `None` 时入口自建原始 `AppContext()`；非 `None` 时逐项校验，任一不满足 `SigningStoreUnavailableError` fail-closed。② 校验口径：`type(external) is AppContext`（精确类型，拒绝子类，不用 `isinstance` 放行）；`attach_production_signing_store` / `require_persistent_signing` 绑定方法的 `__func__` 必须仍是 `AppContext` 原始函数（拒绝实例级替换 / 覆盖）；直接读内部属性 `_signing_material is None` 且 `_signing_trusted is False`（不经可覆盖方法）。③ 校验通过后仍由入口返回新建的原始 `AppContext()`，不采纳外部对象的状态或可覆盖分派。④ 构造器顺序：先拒绝非 `None` 的 `signing_store` → 经校验自建上下文 → 受控工厂 `attach_production_signing_store()` → `require_persistent_signing()` 门禁 → 才 `attach_database()`。 |

### 测试

| 文件 | 改动 |
| --- | --- |
| `tests/test_uv7b_signing.py` | 新增 R6 反例与放行 / 故障用例：子类覆盖工厂装配方法、子类覆盖门禁方法、原始实例实例级替换工厂方法、原始实例实例级替换门禁方法、精确类型实例手工置 `_signing_trusted=True`、入口自建上下文经真实工厂放行、平台 Store 故障数据库不挂载；保留 R5 伪造 SOURCE 反例、生产包不导出测试 Store、受控工厂兜底放行等既有用例。 |

> 本批未改 `context.py`、`security/signing.py`、`security/__init__.py`：R5 的内部可信标记 `_signing_trusted` 与受控工厂路径保持不变；入口侧在分派前完成类型 / 方法 / 状态校验，信任仍只由受控装配路径建立。

## 三、生产信任判断代码路径（防伪装依据）

1. **入口掌握上下文装配控制权**：`Ncm2Application` 不把外部传入的 context 对象当作可信容器；非 `None` 的外部 context 必须通过严格校验，且最终装配用的是入口新建的原始 `AppContext()`，外部对象的字段、方法、状态一律不被采纳。
2. **精确类型，拒绝子类**：`type(external) is not AppContext` 即拒绝；`isinstance` 对子类的放行被显式排除，覆盖任一方法的 `FakeContext(AppContext)` 子类在类型步即被拒。
3. **关键方法不得被实例级覆盖**：对 `attach_production_signing_store`、`require_persistent_signing` 取绑定方法 `__func__`，与 `AppContext` 上的原始函数比较；实例上被替换为 lambda / 闭包（无 `__func__` 或指向别的函数）即拒绝。
4. **不读可覆盖方法判断预置状态**：材料 / 可信标记直接读内部属性 `_signing_material`、`_signing_trusted`；子类或实例不能靠覆写 `has_signing_material()` 隐藏预置材料，也不能靠覆写门禁方法放行。
5. **信任不依赖外部对象可覆盖的方法**：入口自建上下文上分派的两个方法都是类原始实现；`require_persistent_signing()` 内部只判内部 `_signing_trusted`，不在其中再加一个可被覆盖的布尔判断。
6. **内部属性不得手工取得信任**：精确类型实例被手工置 `_signing_trusted=True`、预置材料，校验步直接读属性拒绝；外部无法通过设置 `_signing_trusted` / `_signing_source` 或其他内部属性获得生产信任。
7. **测试接缝不进生产入口**：测试专用 `TestPersistentSigningStore` 仍仅存在于 `tests/signing_seam.py`，生产包不导出；隔离测试形态走 `isolated_test=True` 独立链路，不由生产入口自动开启。

## 四、测试覆盖（R6 任务书二、1–10）

| 任务书编号 | 场景 | 用例 | 结果 |
| --- | --- | --- | --- |
| 1 | 子类覆盖 `attach_production_signing_store`，伪造材料 + 可信标记 | `test_app_rejects_context_subclass_overriding_production_attach` | 类型步拒绝 |
| 2 | 子类覆盖 `require_persistent_signing` 直接放行 | `test_app_rejects_context_subclass_overriding_require_persistent` | 类型步拒绝 |
| 3 | 原始实例实例级替换 `attach_production_signing_store` | `test_app_rejects_instance_rebound_production_attach` | 方法绑定校验拒绝 |
| 4 | 原始实例实例级替换 `require_persistent_signing` | `test_app_rejects_instance_rebound_require_persistent` | 方法绑定校验拒绝 |
| 5 | 外部 context 预置材料仍拒绝 | `test_app_rejects_test_injected_material_from_external_context`（R5 保留） | 预置材料校验拒绝 |
| 6 | 外部 `signing_store` 注入仍拒绝 | `test_app_rejects_static_signing_store` / `test_app_rejects_test_persistent_seam_store` / `test_app_rejects_custom_forged_persistent_store`（R5 保留） | 构造阶段拒绝 |
| 7 | 正常生产入口自建 `AppContext`，经真实受控平台工厂取得材料 | `test_app_self_builds_context_via_real_platform_factory`（显式文件兜底，本环境可达持久后端） | `type(app.context) is AppContext`，材料来源 `PERSISTENT_STORE`，数据库 / 授权服务已挂载 |
| 8 | 平台 Store 故障 → 数据库不得挂载 | `test_production_store_failure_does_not_mount_database`（spy 观测 `attach_database` 未被调用） | 故障先于数据库挂载与业务装配 |
| 9 | `isolated_test=True` 隔离形态继续正常 | `test_resolve_signing_isolated_allows_ephemeral`（R3/R5 保留） | 隔离形态放行进程内临时材料 |
| 10 | R5 伪造 SOURCE 反例、生产包不导出测试 Store、UV-7A 多进程 / CAS / 崩溃恢复 / ONCE·max_uses=1、D 链回归 | `test_custom_subclass_forging_persistent_source_rejected`、`test_static_subclass_forging_persistent_source_rejected`、`test_production_package_does_not_export_test_store`、`test_uv7a_cross_process.py`、相关回归集 | 全部保留并通过，无回退 |

## 五、保留不变量（未改动，不可削弱）

- HMAC-SHA256 + `compare_digest`；身份 / 完整性核验继续先于 CAS，绝不把 CAS 成功当作 HMAC 验证成功。
- 授权签发 / 消费 / 撤销状态机、绑定核验、模式 / 代际复核、审计前置、副作用前锁、ONCE / max_uses=1 全部不变。
- 轮换保持 `current + previous` 有限窗口；材料丢失或轮换失败不生成新秘密放行，旧身份未终结授权不因重新绑定复活。
- 秘密不进普通 SQLite 字段、普通配置、日志、命令行参数；未新增生产共享秘密存储。
- `isolated_test=True` 只能由装配方显式传入；不从环境变量、运行异常或 Store 故障自动开启。
- 显式文件兜底仍默认关闭，仅用户 / 装配方显式启用才使用；保留其弱安全边界（同用户恶意程序不隔离）。
- 三服务 `grant_service.py` / `issuer.py` / `confirm_service.py` 与 D-α 至 D-δ 已通过生产实现文件本批**未修改**（见第九节核验）。

## 六、测试结果（详见同前缀结果文件）

- UV-7B 定向（`tests/test_uv7b_signing.py`）：**47 passed, 2 skipped, 0 failed**（2 例为 Windows 实机 `skipif`）。
- 安全 / 授权 / 上下文 / 模式 / D 链 / 任务 / UV-7A 跨进程相关回归：**1047 passed, 4 skipped, 0 failed**。
- 全量回归：**2338 passed, 4 skipped, 0 failed**（2 例 Windows `skipif` + 2 例既有跳过）。
- 备注：首轮全量曾出现 1 例 `test_scheduler.py::test_concurrent_limit_one` 并发时序 flaky，隔离重跑 9 passed；复跑全量全绿。该用例属任务调度并发时序，与本批签名 / 上下文装配改动无关。

## 七、Linux 环境与平台适配说明（据实，不冒充实机）

- 本批在 vm Linux 执行：Python 3.12.11，pytest 9.2.0，SQLite 3.49.1，SQLAlchemy 2.1.9，PySide6 6.12.1，`QT_QPA_PLATFORM=offscreen`；`secretstorage`/`keyring`/`jeepney` 已装，`dbus` Python 模块缺失，`DBUS_SESSION_BUS_ADDRESS` 未设置。
- Windows DPAPI 后端未在真实 Windows 实机验收；macOS Keychain 未实现；Linux Secret Service happy path 未在本环境验收。Linux 结果不代表 Win/mac 实机。

## 八、已知接缝、未解决边界与剩余风险（据实记录，不销账）

- **平台后端验收边界沿用 R3/R5**：Windows DPAPI 密封 / 解封 / 重启读取 / 跨进程共享需真实 Windows 复测；Linux Secret Service 真实生成 / 取回 / 落库路径需具备 gnome-keyring / kwallet 的实机复测；macOS Keychain 尚未落地。
- **兜底文件为受限权限明文信封**：`FileFallbackSigningStore` 信封内 `secret_hex` 以明文 JSON 存储、权限 `0o600`、`O_EXCL` 创建；该兜底是设计内弱兜底，不隔离同用户恶意程序。
- 本方案不防御同一 OS 用户、相同权限的恶意程序；不防御已进入 NCM2 进程内存的执行体读取秘密；不解决跨机器 / 多端同步 / 网络分区一致性。
- 未连 N1 正式库 / 正式目录 / 真实云端；未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理；缤纷 S3 继续暂停；未启动 E1–E4；未解除生产写门禁。

## 九、交付物与核验

- 功能代码 + 测试 + 本交付说明 + 测试记录 + 定向 / 相关回归 / 全量结果留存。
- 核验：本批源码改动仅 `ui/app.py` 与 `tests/test_uv7b_signing.py`；`grant_service.py`、`issuer.py`、`confirm_service.py` 及 `mode_registry` / `mode_state_store` / `audit_service` / `policy_gate` / `sec_context` / `authoritative_source` / `entry_point` 等 D-α 至 D-δ 生产实现文件不在改动清单内。
- Raw 指纹核验记录见同前缀 `_Raw指纹核验记录.md`（push 后按 main 分支取 Raw 逐字节比对）。
- 本批停在待 ChatGPT 独立复核状态；**未自行宣布 UV-7B 或 UV-7 整体关闭**。
