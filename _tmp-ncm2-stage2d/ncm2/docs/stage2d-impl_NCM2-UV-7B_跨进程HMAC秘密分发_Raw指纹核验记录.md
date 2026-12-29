# NCM2 批次 UV-7B-IMPL · 跨进程 HMAC SigningMaterial 可信分发 · Raw 指纹核验记录

- 开工基线：UV-7A R1 功能提交 `307cd9863d7414bd87e8b47941b66c6c9e1f1316`；UV-7A R1 Raw 留证 `d8aff059e11dc45693dd4bbc9a00d4adb8992aba`（= 开工时 `origin/main` HEAD）。
- N1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`。
- 本批功能提交：`cb965bfed3ebdcf1ff99cf90d62e3f9b253d9467`（main，已 push；`git fetch origin main` 后 local HEAD = origin/main）。
- 核验口径：按提交后 main 分支下载 Raw，与 `git show HEAD:<tracked>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求，请求头 `Cache-Control: no-cache`。
- 远端跟踪路径前缀：`_tmp-ncm2-stage2d/ncm2/`（下表“文件”列为项目内相对路径，Raw URL 实际带此前缀）。
- 结论：下列 12 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填核验。
- 旁证：`git fetch origin main` 后本地 HEAD blob 与 `origin/main` blob 一致（`cb965bf`），无未推送差异。

## 生产源码（提交 `cb965bf`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/security/signing.py` | 200 | 14261 | 14261 | 14261 | `053938538adf` | OK |
| `src/ncm2/security/grant_service.py` | 200 | 47497 | 47497 | 47497 | `bd062b827c5c` | OK |
| `src/ncm2/security/issuer.py` | 200 | 5388 | 5388 | 5388 | `e037d0461ba3` | OK |
| `src/ncm2/security/confirm_service.py` | 200 | 16557 | 16557 | 16557 | `8343dbbecb6c` | OK |
| `src/ncm2/security/__init__.py` | 200 | 5024 | 5024 | 5024 | `38e7ae480e8a` | OK |
| `src/ncm2/context.py` | 200 | 20047 | 20047 | 20047 | `b21b402a86fa` | OK |

## 测试文件（提交 `cb965bf`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_uv7b_signing.py` | 200 | 13457 | 13457 | 13457 | `8730e2d0f607` | OK |

## 台账文档（提交 `cb965bf`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-UV-7B_跨进程HMAC秘密分发_交付说明.md` | 200 | 9473 | 9473 | 9473 | `58b8a9ab3dc0` | OK |
| `docs/stage2d-impl_NCM2-UV-7B_跨进程HMAC秘密分发_测试记录.txt` | 200 | 4651 | 4651 | 4651 | `fb55a2aedfb7` | OK |
| `docs/stage2d-impl_NCM2-UV-7B_跨进程HMAC秘密分发_Linux定向_result.txt` | 200 | 99 | 99 | 99 | `7217ac72648c` | OK |
| `docs/stage2d-impl_NCM2-UV-7B_跨进程HMAC秘密分发_相关回归_result.txt` | 200 | 133 | 133 | 133 | `7d63e7e4335c` | OK |
| `docs/stage2d-impl_NCM2-UV-7B_跨进程HMAC秘密分发_全量回归.txt` | 200 | 131 | 131 | 131 | `0c30980e3a51` | OK |

## 固定 SHA 源码链接（main 分支，提交 `cb965bf`）

- 远端仓库：`https://github.com/loriYu/AO3Reader`，分支 `main`。
- 源码 Raw 前缀：`https://raw.githubusercontent.com/loriYu/AO3Reader/main/_tmp-ncm2-stage2d/ncm2/`（中文文件名需百分号编码）。
- 关键源码：`src/ncm2/security/signing.py`、`src/ncm2/security/grant_service.py`、`src/ncm2/security/issuer.py`、`src/ncm2/security/confirm_service.py`、`src/ncm2/context.py`。

## 改动范围与边界留痕

- 新增 `SigningMaterial` / `SigningKeySet` / `SigningSecretStore` 端口及三类内置 Store、平台适配隔离；三服务经 `AppContext._resolve_signing()` 注入同一材料；注入材料时以材料为准，多来源不一致 fail-closed；未注入材料保留进程内随机接缝。
- 保留 HMAC-SHA256 + `compare_digest`，身份 / 完整性核验先于 CAS；未改授权签发 / 消费 / 撤销状态机、绑定核验、模式代际、审计前置、ONCE / max_uses=1；未削弱 D-α 至 D-δ。
- 秘密不落普通数据库字段、配置、日志、argv；未新增生产共享秘密存储。
- 定向 20 passed；相关回归 554 passed；全量 2311 passed, 2 skipped, 0 failed（vm Linux，Python 3.12.11，pytest 9.2.0，SQLite 3.49.1，SQLAlchemy 2.1.9，PySide6 6.12.1，offscreen）。
- 未连 N1 正式库 / 正式目录 / 真实云端；未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理；缤纷 S3 继续暂停；未启动 E1–E4。
- 残余边界据实记录：持久平台 Store 生产接入未落地（EphemeralBootstrap 为过渡接缝）；兜底文件为 0o600 明文 JSON 信封、未做 OS 密封封装；Win/macOS 适配器未实机验收；不防御同用户同权限恶意程序，不解决跨机器 / 多端同步 / 网络分区一致性。
