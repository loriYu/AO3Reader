# NCM2 批次 UV-7B-IMPL R2 · 生产持久化 SigningSecretStore 接入 · Raw 指纹核验记录

- 开工基线（上一批 UV-7B-IMPL）：功能提交 `cb965bfed3ebdcf1ff99cf90d62e3f9b253d9467`；Raw 留证 `f829b22a15beec35603c8d2627420ac535844bfe`（= 开工时 `origin/main` HEAD）。
- 更早固定基线：UV-7A R1 功能提交 `307cd9863d7414bd87e8b47941b66c6c9e1f1316`；UV-7A R1 Raw `d8aff059e11dc45693dd4bbc9a00d4adb8992aba`。
- N1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（对照快照，不回退）。
- 本批功能提交：`c1671873838e6e5b063f4a20ff683350bf56d6fd`（main，已 push；`git fetch origin main` 后 local HEAD = origin/main）。
- 核验口径：按提交后 main 分支下载 Raw，与 `git show HEAD:<tracked>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求，请求头 `Cache-Control: no-cache`。
- 远端跟踪路径前缀：`_tmp-ncm2-stage2d/ncm2/`（下表“文件”列为项目内相对路径，Raw URL 实际带此前缀）。
- 结论：下列 20 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填核验。
- 旁证：`git fetch origin main` 后本地 HEAD blob 与 `origin/main` blob 一致（`c167187`），无未推送差异。

## 生产源码（提交 `c167187`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `main.py` | 200 | 2187 | 2187 | 2187 | `62fc7695deee` | OK |
| `src/ncm2/context.py` | 200 | 21539 | 21539 | 21539 | `dad1e49101a4` | OK |
| `src/ncm2/security/signing.py` | 200 | 18316 | 18316 | 18316 | `9e077a3452ea` | OK |
| `src/ncm2/ui/app.py` | 200 | 13356 | 13356 | 13356 | `b5660617e41a` | OK |
| `src/ncm2/ui/trial_app.py` | 200 | 7621 | 7621 | 7621 | `efd822c719a0` | OK |

## 测试文件（提交 `c167187`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_context.py` | 200 | 3925 | 3925 | 3925 | `639c47b53c28` | OK |
| `tests/test_d7_batch_d_r2_application_boot.py` | 200 | 10254 | 10254 | 10254 | `bd1d104ddd42` | OK |
| `tests/test_d7_e1_r1_cloud_read_assembly.py` | 200 | 11986 | 11986 | 11986 | `05317bd6f94f` | OK |
| `tests/test_d7_e2_upload_service.py` | 200 | 38477 | 38477 | 38477 | `bc6729d289ea` | OK |
| `tests/test_d7_e3_delete_service.py` | 200 | 57949 | 57949 | 57949 | `c52757e620b2` | OK |
| `tests/test_grant_startup_resilience.py` | 200 | 4467 | 4467 | 4467 | `0a5c18c05ff2` | OK |
| `tests/test_ncm2_c1_app_integration.py` | 200 | 5562 | 5562 | 5562 | `9efc8cf75003` | OK |
| `tests/test_ncm2_d85_r2_rules_catalog.py` | 200 | 5763 | 5763 | 5763 | `50d7c5b1872f` | OK |
| `tests/test_uv7b_signing.py` | 200 | 17992 | 17992 | 17992 | `12b50d46038c` | OK |
| `tests/test_zzz_grant_startup_wiring.py` | 200 | 7659 | 7659 | 7659 | `fc05466cdd75` | OK |

## 台账文档（提交 `c167187`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-UV-7B-IMPL-R2_生产持久化签名Store接入_交付说明.md` | 200 | 11628 | 11628 | 11628 | `02b9dc65654c` | OK |
| `docs/stage2d-impl_NCM2-UV-7B-IMPL-R2_生产持久化签名Store接入_测试记录.txt` | 200 | 5782 | 5782 | 5782 | `242421b71676` | OK |
| `docs/stage2d-impl_NCM2-UV-7B-IMPL-R2_生产持久化签名Store接入_Linux定向_result.txt` | 200 | 552 | 552 | 552 | `6337d22b7d71` | OK |
| `docs/stage2d-impl_NCM2-UV-7B-IMPL-R2_生产持久化签名Store接入_相关回归_result.txt` | 200 | 512 | 512 | 512 | `cf13853a3f82` | OK |
| `docs/stage2d-impl_NCM2-UV-7B-IMPL-R2_生产持久化签名Store接入_全量回归.txt` | 200 | 4467 | 4467 | 4467 | `7afb5f435dc7` | OK |

## 固定 SHA 源码链接（main 分支，提交 `c167187`）

- 远端仓库：`https://github.com/loriYu/AO3Reader`，分支 `main`。
- 源码 Raw 前缀：`https://raw.githubusercontent.com/loriYu/AO3Reader/main/_tmp-ncm2-stage2d/ncm2/`（中文文件名需百分号编码）。
- 关键源码：`src/ncm2/security/signing.py`、`src/ncm2/context.py`、`src/ncm2/ui/app.py`、`main.py`、`src/ncm2/ui/trial_app.py`。

## 改动范围与边界留痕

- 生产入口 `Ncm2Application` 在挂库前经 `attach_production_signing_store` 装配平台持久 Store；文件兜底由 `NCM2_SIGNING_FILE_FALLBACK` / `NCM2_SIGNING_DIR` 显式开启，默认关闭；首选不可用 fail-closed。
- Linux `LinuxSecretServiceStore` 基于 `secretstorage` 公开 API（状态 `IMPLEMENTED_LIVE_UNVERIFIED`）；Win/mac 适配器为诚实占位（`UNVERIFIED_NOT_IMPLEMENTED`），load() 抛 unavailable，不冒充实现。
- 保留 HMAC-SHA256 + `compare_digest`，身份 / 完整性核验先于 CAS；未改授权签发 / 消费 / 撤销状态机、绑定核验、模式代际、审计前置、ONCE / max_uses=1；未削弱 D-α 至 D-δ。
- 秘密不落普通数据库字段、配置、日志、argv；未新增生产共享秘密存储。
- 定向 32 passed；相关回归 380 passed, 2 skipped；全量 2316 passed, 2 skipped, 0 failed（vm Linux，Python 3.12.11，pytest 9.2.0，SQLite 3.49.1，SQLAlchemy 2.1.9，PySide6 6.12.1，offscreen）。
- 未连 N1 正式库 / 正式目录 / 真实云端；未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理；缤纷 S3 继续暂停；未启动 E1–E4。
- 残余边界据实记录：容器层 ephemeral 回退是否允许保留为隔离接缝，待独立复核判断；Linux Secret Service happy path 未在本无头环境验收；Win/mac 后端未实现未验收；兜底文件为 0o600 明文 JSON 信封、未做 OS 密封封装；不防御同用户同权限恶意程序，不解决跨机器 / 多端同步 / 网络分区一致性。
