# NCM2 批次 UV-7B-IMPL R6 · 封闭外部 AppContext 子类 / 方法覆盖绕过 · Raw 指纹核验记录

- 开工基线（R5）：功能提交 `15f96f75ce899226cd43be12212e0ea573ebfb8d`；Raw 留证 `4d3f2bb6420802e89c7ccf4645cee8f61d2c5093`（= 本批功能提交父提交，开工时 `origin/main` HEAD）。
- 更早固定基线：R4 功能 `b79e6ef5adbdec2ec37ff5275e756f69dcabb634`；R4 Raw `7de46e643f8b7eea4f3e61674821d0484002035e`；R3 功能 `00f2d0c18b85c9e31eee87911b96fd0c5b7b22fd`；R3 Raw `05a307ed16499b4c931446b68036b134d98db88e`；UV-7A R1 功能 `307cd9863d7414bd87e8b47941b66c6c9e1f1316`；UV-7A R1 Raw `d8aff059e11dc45693dd4bbc9a00d4adb8992aba`。
- N1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（对照快照，不回退）。
- 本批功能提交：`7beeec699dd2cae0c021e13c8cb6a47aaef7eb26`（main，已 push；`git fetch origin main` 后 local HEAD = origin/main）。
- 核验口径：按提交后 main 分支下载 Raw，与 `git show HEAD:<tracked>` 导出的 Git blob 逐字节比对（HTTP 状态 / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求，请求头 `Cache-Control: no-cache`。
- 远端跟踪路径前缀：`_tmp-ncm2-stage2d/ncm2/`（下表“文件”列为项目内相对路径，Raw URL 实际带此前缀）。
- 结论：下列 7 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填核验。
- 旁证：`git fetch origin main` 后本地 HEAD blob 与 `origin/main` blob 一致（`7beeec6`），无未推送差异。

## 生产源码（提交 `7beeec6`）

| 文件 | HTTP | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|
| `src/ncm2/ui/app.py` | 200 | 16076 | 16076 | `bb6f6ac0774f` | OK |

## 测试文件（提交 `7beeec6`）

| 文件 | HTTP | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|
| `tests/test_uv7b_signing.py` | 200 | 37785 | 37785 | `9c24d8198d06` | OK |

## 台账文档（提交 `7beeec6`）

| 文件 | HTTP | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-UV-7B-IMPL-R6_外部上下文装配收口_Linux定向_result.txt` | 200 | 110 | 110 | `23fcad57ea07` | OK |
| `docs/stage2d-impl_NCM2-UV-7B-IMPL-R6_外部上下文装配收口_交付说明.md` | 200 | 11947 | 11947 | `bea095d36bad` | OK |
| `docs/stage2d-impl_NCM2-UV-7B-IMPL-R6_外部上下文装配收口_全量回归.txt` | 200 | 249 | 249 | `2059cb412399` | OK |
| `docs/stage2d-impl_NCM2-UV-7B-IMPL-R6_外部上下文装配收口_测试记录.txt` | 200 | 5633 | 5633 | `272855d1f3f5` | OK |
| `docs/stage2d-impl_NCM2-UV-7B-IMPL-R6_外部上下文装配收口_相关回归_result.txt` | 200 | 134 | 134 | `0b14564b8ff5` | OK |

## 固定 SHA 源码链接（main 分支，提交 `7beeec6`）

- 远端仓库：`https://github.com/loriYu/AO3Reader`，分支 `main`。
- 源码 Raw 前缀：`https://raw.githubusercontent.com/loriYu/AO3Reader/main/_tmp-ncm2-stage2d/ncm2/`（中文文件名需百分号编码）。
- 关键源码：`src/ncm2/ui/app.py`。

## 改动范围与边界留痕

- `app.py`：新增 `_build_trusted_context(external)` 受控校验——外部 context 非 `None` 时校验 `type(external) is AppContext`（精确类型，拒绝子类）、两个关键方法绑定 `__func__` 为类原始函数（拒绝实例级覆盖）、内部 `_signing_material is None` 且 `_signing_trusted is False`（直接读属性，不经可覆盖方法）；校验通过后入口新建原始 `AppContext()` 装配，不采纳外部对象状态 / 可覆盖分派。构造器顺序：拒 `signing_store` → 自建上下文 → 受控工厂 `attach_production_signing_store()` → `require_persistent_signing()` 门禁 → `attach_database()`，门禁先于数据库与业务装配。
- `context.py` / `security/signing.py` / `security/__init__.py` 本批未改：R5 的内部可信标记 `_signing_trusted` 与受控工厂路径保持不变。
- 保留 HMAC-SHA256 + `compare_digest`，身份 / 完整性核验先于 CAS；未改授权签发 / 消费 / 撤销状态机、绑定核验、模式代际、审计前置、ONCE / max_uses=1；未削弱 D-α 至 D-δ；三服务 `grant_service.py` / `issuer.py` / `confirm_service.py` 未修改。
- 秘密不落普通数据库字段、配置、日志、argv；未新增生产共享秘密存储。
- 定向 47 passed, 2 skipped；相关回归 1047 passed, 4 skipped；全量 2338 passed, 4 skipped, 0 failed（vm Linux，Python 3.12.11，pytest 9.2.0，SQLite 3.49.1，SQLAlchemy 2.1.9，PySide6 6.12.1，offscreen）。首轮全量 1 例 `test_scheduler.py::test_concurrent_limit_one` 并发时序 flaky，隔离重跑 9 passed，复跑全量全绿，与本批改动无关。
- 未连 N1 正式库 / 正式目录 / 真实云端；未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理；缤纷 S3 继续暂停；未启动 E1–E4；未解除生产写门禁。
- 残余边界据实记录：Windows DPAPI 后端未在真实 Windows 实机验收；Linux Secret Service happy path 未在本无头环境验收；macOS Keychain 未实现未验收；兜底文件为 0o600 明文 JSON 信封、未做 OS 密封封装；不防御同用户同权限恶意程序，不解决跨机器 / 多端同步 / 网络分区一致性。
