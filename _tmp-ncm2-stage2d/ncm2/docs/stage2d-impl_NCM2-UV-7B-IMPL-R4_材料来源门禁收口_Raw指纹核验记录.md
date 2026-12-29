# NCM2 批次 UV-7B-IMPL R4 · 签名材料来源标记与生产来源门禁 · Raw 指纹核验记录

- 开工基线（R3）：功能提交 `00f2d0c18b85c9e31eee87911b96fd0c5b7b22fd`；Raw 留证 `05a307ed16499b4c931446b68036b134d98db88e`（= 开工时 `origin/main` HEAD）。
- 更早固定基线：UV-7A R1 功能提交 `307cd9863d7414bd87e8b47941b66c6c9e1f1316`；UV-7A R1 Raw `d8aff059e11dc45693dd4bbc9a00d4adb8992aba`。
- N1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（对照快照，不回退）。
- 本批功能提交：`b79e6ef5adbdec2ec37ff5275e756f69dcabb634`（main，已 push；`git fetch origin main` 后 local HEAD = origin/main）。
- 核验口径：按提交后 main 分支下载 Raw，与 `git show HEAD:<tracked>` 导出的 Git blob 逐字节比对（HTTP 状态 / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求，请求头 `Cache-Control: no-cache`。
- 远端跟踪路径前缀：`_tmp-ncm2-stage2d/ncm2/`（下表“文件”列为项目内相对路径，Raw URL 实际带此前缀）。
- 结论：下列 14 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填核验。
- 旁证：`git fetch origin main` 后本地 HEAD blob 与 `origin/main` blob 一致（`b79e6ef`），无未推送差异。

## 生产源码（提交 `b79e6ef`）

| 文件 | HTTP | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|
| `src/ncm2/context.py` | 200 | 24114 | 24114 | `a3b845184293` | OK |
| `src/ncm2/security/__init__.py` | 200 | 5134 | 5134 | `c9609a3a71c5` | OK |
| `src/ncm2/security/signing.py` | 200 | 25768 | 25768 | `8a88876fda5c` | OK |
| `src/ncm2/ui/app.py` | 200 | 13916 | 13916 | `d987a0a9c7bc` | OK |

## 测试文件（提交 `b79e6ef`）

| 文件 | HTTP | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|
| `tests/test_d7_batch_d_production_gate.py` | 200 | 16291 | 16291 | `3a1a22496fa1` | OK |
| `tests/test_d7_batch_d_r2_trusted_mode.py` | 200 | 14330 | 14330 | `3fb42092e031` | OK |
| `tests/test_d_delta_authoritative_context.py` | 200 | 12673 | 12673 | `dab5da851fc9` | OK |
| `tests/test_d_delta_r1_batch_lock_race.py` | 200 | 11357 | 11357 | `f38e0340df0f` | OK |
| `tests/test_uv7b_signing.py` | 200 | 28554 | 28554 | `b62229038618` | OK |

## 台账文档（提交 `b79e6ef`）

| 文件 | HTTP | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-UV-7B-IMPL-R4_材料来源门禁收口_Linux定向_result.txt` | 200 | 111 | 111 | `22ffe03d9427` | OK |
| `docs/stage2d-impl_NCM2-UV-7B-IMPL-R4_材料来源门禁收口_交付说明.md` | 200 | 10389 | 10389 | `931318d88110` | OK |
| `docs/stage2d-impl_NCM2-UV-7B-IMPL-R4_材料来源门禁收口_全量回归.txt` | 200 | 4467 | 4467 | `2b0f64d7d7e9` | OK |
| `docs/stage2d-impl_NCM2-UV-7B-IMPL-R4_材料来源门禁收口_测试记录.txt` | 200 | 6081 | 6081 | `eebb7c404a47` | OK |
| `docs/stage2d-impl_NCM2-UV-7B-IMPL-R4_材料来源门禁收口_相关回归_result.txt` | 200 | 181 | 181 | `9ed05205f179` | OK |

## 固定 SHA 源码链接（main 分支，提交 `b79e6ef`）

- 远端仓库：`https://github.com/loriYu/AO3Reader`，分支 `main`。
- 源码 Raw 前缀：`https://raw.githubusercontent.com/loriYu/AO3Reader/main/_tmp-ncm2-stage2d/ncm2/`（中文文件名需百分号编码）。
- 关键源码：`src/ncm2/context.py`、`src/ncm2/security/signing.py`、`src/ncm2/security/__init__.py`、`src/ncm2/ui/app.py`。

## 改动范围与边界留痕

- `signing.py`：新增 `SigningSource` 枚举；Store 端口带 `SOURCE` 标记；新增 `TestPersistentSigningStore`（`__test__=False`，测试夹具专用，非生产 API）。
- `context.py`：容器并行持有 `_signing_source`；`require_persistent_signing()` 生产来源门禁；生产态 `_resolve_signing()` 拒绝 `TEST_INJECTED` / `EPHEMERAL_TEST`，隔离态放行。
- `app.py`：生产入口在 `attach_database()` 前调用来源门禁，来源不合规即 fail-closed，数据库与业务服务不继续装配。
- 保留 HMAC-SHA256 + `compare_digest`，身份 / 完整性核验先于 CAS；未改授权签发 / 消费 / 撤销状态机、绑定核验、模式代际、审计前置、ONCE / max_uses=1；未削弱 D-α 至 D-δ；三服务 `grant_service.py` / `issuer.py` / `confirm_service.py` 未修改。
- 秘密不落普通数据库字段、配置、日志、argv；未新增生产共享秘密存储。
- 定向 43 passed, 2 skipped；相关回归 106 passed；全量 2327 passed, 4 skipped, 0 failed（vm Linux，Python 3.12.11，pytest 9.2.0，SQLite 3.49.1，SQLAlchemy 2.1.9，PySide6 6.12.1，offscreen）。
- 未连 N1 正式库 / 正式目录 / 真实云端；未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理；缤纷 S3 继续暂停；未启动 E1–E4。
- 残余边界据实记录：Windows DPAPI 后端未在真实 Windows 实机验收；Linux Secret Service happy path 未在本无头环境验收；macOS Keychain 未实现未验收；兜底文件为 0o600 明文 JSON 信封、未做 OS 密封封装；不防御同用户同权限恶意程序，不解决跨机器 / 多端同步 / 网络分区一致性。
