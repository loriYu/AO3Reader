# NCM2 批次 UV-7B-IMPL R5 · 取消可伪造 SOURCE 信任、收口生产装配入口 · Raw 指纹核验记录

- 开工基线（R4）：功能提交 `b79e6ef5adbdec2ec37ff5275e756f69dcabb634`；Raw 留证 `7de46e643f8b7eea4f3e61674821d0484002035e`（= 本批功能提交父提交，开工时 `origin/main` HEAD）。
- 更早固定基线：R3 功能 `00f2d0c18b85c9e31eee87911b96fd0c5b7b22fd`；R3 Raw `05a307ed16499b4c931446b68036b134d98db88e`；UV-7A R1 功能 `307cd9863d7414bd87e8b47941b66c6c9e1f1316`；UV-7A R1 Raw `d8aff059e11dc45693dd4bbc9a00d4adb8992aba`。
- N1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（对照快照，不回退）。
- 本批功能提交：`15f96f75ce899226cd43be12212e0ea573ebfb8d`（main，已 push；`git fetch origin main` 后 local HEAD = origin/main）。
- 核验口径：按提交后 main 分支下载 Raw，与 `git show HEAD:<tracked>` 导出的 Git blob 逐字节比对（HTTP 状态 / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求，请求头 `Cache-Control: no-cache`。
- 远端跟踪路径前缀：`_tmp-ncm2-stage2d/ncm2/`（下表“文件”列为项目内相对路径，Raw URL 实际带此前缀）。
- 结论：下列 16 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填核验。
- 旁证：`git fetch origin main` 后本地 HEAD blob 与 `origin/main` blob 一致（`15f96f7`），无未推送差异。

## 生产源码（提交 `15f96f7`）

| 文件 | HTTP | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|
| `src/ncm2/context.py` | 200 | 24986 | 24986 | `27296b11c5ac` | OK |
| `src/ncm2/security/__init__.py` | 200 | 5066 | 5066 | `fbe5e22cab3c` | OK |
| `src/ncm2/security/signing.py` | 200 | 25008 | 25008 | `3bd2fb72520d` | OK |
| `src/ncm2/ui/app.py` | 200 | 14351 | 14351 | `8b941b01e9a3` | OK |

## 测试文件（提交 `15f96f7`）

| 文件 | HTTP | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|
| `tests/conftest.py` | 200 | 343 | 343 | `ea71639ece30` | OK |
| `tests/signing_seam.py` | 200 | 2277 | 2277 | `8697fad11088` | OK |
| `tests/test_d7_batch_d_production_gate.py` | 200 | 16028 | 16028 | `690897f0a613` | OK |
| `tests/test_d7_batch_d_r2_trusted_mode.py` | 200 | 14167 | 14167 | `5752ebe7bf84` | OK |
| `tests/test_d_delta_authoritative_context.py` | 200 | 12566 | 12566 | `8b994aed0f2d` | OK |
| `tests/test_d_delta_r1_batch_lock_race.py` | 200 | 11302 | 11302 | `56f6bca51bb4` | OK |
| `tests/test_uv7b_signing.py` | 200 | 31979 | 31979 | `f74f59453c66` | OK |

## 台账文档（提交 `15f96f7`）

| 文件 | HTTP | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-UV-7B-IMPL-R5_生产信任边界收口_Linux定向_result.txt` | 200 | 110 | 110 | `21b5c0b0b234` | OK |
| `docs/stage2d-impl_NCM2-UV-7B-IMPL-R5_生产信任边界收口_交付说明.md` | 200 | 12185 | 12185 | `bbeac99ccb4b` | OK |
| `docs/stage2d-impl_NCM2-UV-7B-IMPL-R5_生产信任边界收口_全量回归.txt` | 200 | 4467 | 4467 | `141fc0b4cdd5` | OK |
| `docs/stage2d-impl_NCM2-UV-7B-IMPL-R5_生产信任边界收口_测试记录.txt` | 200 | 5633 | 5633 | `a7d830a277f8` | OK |
| `docs/stage2d-impl_NCM2-UV-7B-IMPL-R5_生产信任边界收口_相关回归_result.txt` | 200 | 683 | 683 | `764c16bc914e` | OK |

## 固定 SHA 源码链接（main 分支，提交 `15f96f7`）

- 远端仓库：`https://github.com/loriYu/AO3Reader`，分支 `main`。
- 源码 Raw 前缀：`https://raw.githubusercontent.com/loriYu/AO3Reader/main/_tmp-ncm2-stage2d/ncm2/`（中文文件名需百分号编码）。
- 关键源码：`src/ncm2/context.py`、`src/ncm2/security/signing.py`、`src/ncm2/security/__init__.py`、`src/ncm2/ui/app.py`。

## 改动范围与边界留痕

- `signing.py`：移除 Store 基类与各内置实现上的可伪造 `SOURCE` 类属性；删除生产模块内的 `TestPersistentSigningStore`；`SigningSource` 枚举仅作上下文可观测标签，不作信任判据。
- `context.py`：新增内部受控可信标记 `_signing_trusted` 与工厂产物类型 `_signing_store_type`；通用接缝置 `False`，唯一受控工厂路径 `attach_production_signing_store()` 置 `True`；门禁只判 `_signing_trusted`，不再等值比较 Store 自报来源。
- `app.py`：生产入口拒绝非 `None` 的 `signing_store`，拒绝 context 已预置材料；之后由受控工厂装配 + 门禁，再 `attach_database()`，门禁先于数据库与业务装配。
- `__init__.py`：导入与 `__all__` 撤下 `TestPersistentSigningStore`；测试专用 Store 仅存在于 `tests/signing_seam.py`。
- 保留 HMAC-SHA256 + `compare_digest`，身份 / 完整性核验先于 CAS；未改授权签发 / 消费 / 撤销状态机、绑定核验、模式代际、审计前置、ONCE / max_uses=1；未削弱 D-α 至 D-δ；三服务 `grant_service.py` / `issuer.py` / `confirm_service.py` 未修改。
- 秘密不落普通数据库字段、配置、日志、argv；未新增生产共享秘密存储。
- 定向 40 passed, 2 skipped；相关回归 523 passed, 4 skipped；全量 2331 passed, 4 skipped, 0 failed（vm Linux，Python 3.12.11，pytest 9.2.0，SQLite 3.49.1，SQLAlchemy 2.1.9，PySide6 6.12.1，offscreen）。
- 未连 N1 正式库 / 正式目录 / 真实云端；未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理；缤纷 S3 继续暂停；未启动 E1–E4；未解除生产写门禁。
- 残余边界据实记录：Windows DPAPI 后端未在真实 Windows 实机验收；Linux Secret Service happy path 未在本无头环境验收；macOS Keychain 未实现未验收；兜底文件为 0o600 明文 JSON 信封、未做 OS 密封封装；不防御同用户同权限恶意程序，不解决跨机器 / 多端同步 / 网络分区一致性。
