# NCM2 批次 UV-7B-IMPL R3 · isolated_test 严格门禁收口 + Windows 持久化签名 Store · Raw 指纹核验记录

- 开工基线（R2）：功能提交 `c1671873838e6e5b063f4a20ff683350bf56d6fd`；Raw 留证 `b174bffeb8a41854d8f3d1f151acdb3c3093725b`（= 开工时 `origin/main` HEAD）。
- 更早固定基线：UV-7A R1 功能提交 `307cd9863d7414bd87e8b47941b66c6c9e1f1316`；UV-7A R1 Raw `d8aff059e11dc45693dd4bbc9a00d4adb8992aba`。
- N1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（对照快照，不回退）。
- 本批功能提交：`00f2d0c18b85c9e31eee87911b96fd0c5b7b22fd`（main，已 push；`git fetch origin main` 后 local HEAD = origin/main）。
- 核验口径：按提交后 main 分支下载 Raw，与 `git show HEAD:<tracked>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求，请求头 `Cache-Control: no-cache`。
- 远端跟踪路径前缀：`_tmp-ncm2-stage2d/ncm2/`（下表“文件”列为项目内相对路径，Raw URL 实际带此前缀）。
- 结论：下列 25 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填核验。
- 旁证：`git fetch origin main` 后本地 HEAD blob 与 `origin/main` blob 一致（`00f2d0c`），无未推送差异。

## 生产源码（提交 `00f2d0c`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/context.py` | 200 | 22209 | 22209 | 22209 | `2b8a7684c9d1` | OK |
| `src/ncm2/security/signing.py` | 200 | 23751 | 23751 | 23751 | `9593be32cbf5` | OK |
| `src/ncm2/ui/app.py` | 200 | 13566 | 13566 | 13566 | `0f5a198fdb24` | OK |

## 测试文件（提交 `00f2d0c`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_context.py` | 200 | 3943 | 3943 | 3943 | `b5e0bb979901` | OK |
| `tests/test_d4_grant_entry.py` | 200 | 19390 | 19390 | 19390 | `3f0adfa27e07` | OK |
| `tests/test_d6_d_privacy_leak_closure.py` | 200 | 19686 | 19686 | 19686 | `79fea6c3e1d8` | OK |
| `tests/test_d6_d_privacy_platform_search.py` | 200 | 9552 | 9552 | 9552 | `069d53ca582d` | OK |
| `tests/test_d6_d_ui_presentation.py` | 200 | 14156 | 14156 | 14156 | `3e70a4d79759` | OK |
| `tests/test_d7_batch_d_production_gate.py` | 200 | 16134 | 16134 | 16134 | `bb9b49f2b673` | OK |
| `tests/test_d7_batch_d_r2_trusted_mode.py` | 200 | 14223 | 14223 | 14223 | `5e3e54e4c288` | OK |
| `tests/test_d_delta_authoritative_context.py` | 200 | 12591 | 12591 | 12591 | `780ba12072ea` | OK |
| `tests/test_d_delta_r1_batch_lock_race.py` | 200 | 11300 | 11300 | 11300 | `7155f76e8eb6` | OK |
| `tests/test_grant_startup_resilience.py` | 200 | 4485 | 4485 | 4485 | `fb57b8a1acbd` | OK |
| `tests/test_ui_b5.py` | 200 | 5535 | 5535 | 5535 | `bc5d28082309` | OK |
| `tests/test_ui_import_meta_edit_loop.py` | 200 | 12511 | 12511 | 12511 | `8a07cf7a36d8` | OK |
| `tests/test_ui_meta_edit_loop.py` | 200 | 5172 | 5172 | 5172 | `a1d7a6501199` | OK |
| `tests/test_ui_preview_consistency.py` | 200 | 11464 | 11464 | 11464 | `dda667d29bc6` | OK |
| `tests/test_ui_trial_import_loop.py` | 200 | 15057 | 15057 | 15057 | `7f3b55c659ff` | OK |
| `tests/test_uv7b_signing.py` | 200 | 24525 | 24525 | 24525 | `186123bc8837` | OK |
| `tests/test_zzz_grant_startup_wiring.py` | 200 | 7695 | 7695 | 7695 | `6ae01dd997ad` | OK |

## 台账文档（提交 `00f2d0c`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-UV-7B-IMPL-R3_隔离门禁收口与Windows持久化Store_交付说明.md` | 200 | 11933 | 11933 | 11933 | `239e1796d87e` | OK |
| `docs/stage2d-impl_NCM2-UV-7B-IMPL-R3_隔离门禁收口与Windows持久化Store_测试记录.txt` | 200 | 6059 | 6059 | 6059 | `ccccce5843e92` | OK |
| `docs/stage2d-impl_NCM2-UV-7B-IMPL-R3_隔离门禁收口与Windows持久化Store_Linux定向_result.txt` | 200 | 111 | 111 | 111 | `2a1935ef2386` | OK |
| `docs/stage2d-impl_NCM2-UV-7B-IMPL-R3_隔离门禁收口与Windows持久化Store_相关回归_result.txt` | 200 | 181 | 181 | 181 | `e03c55eccf10` | OK |
| `docs/stage2d-impl_NCM2-UV-7B-IMPL-R3_隔离门禁收口与Windows持久化Store_全量回归.txt` | 200 | 4467 | 4467 | 4467 | `9d5dcb01627b` | OK |

## 固定 SHA 源码链接（main 分支，提交 `00f2d0c`）

- 远端仓库：`https://github.com/loriYu/AO3Reader`，分支 `main`。
- 源码 Raw 前缀：`https://raw.githubusercontent.com/loriYu/AO3Reader/main/_tmp-ncm2-stage2d/ncm2/`（中文文件名需百分号编码）。
- 关键源码：`src/ncm2/context.py`、`src/ncm2/security/signing.py`、`src/ncm2/ui/app.py`。

## 改动范围与边界留痕

- `context.py`：`has_signing_material()` 判定；`_resolve_signing()` 严格门禁——已注入 / 持久材料直接返回；`isolated_test=True` 才允许 ephemeral；`isolated_test=False` 无材料 fail-closed；`isolated_test` 默认 False，不从环境变量 / 异常 / Store 故障自动开启。
- `app.py`：外部传入空 `AppContext` 不绕过持久 Store；未持有材料即走生产 Store 装配，失败即停止；文件兜底由 env 显式开启，默认关闭。
- `signing.py`：Windows DPAPI 后端经 `CryptProtectData` / `CryptUnprotectData` 密封当前用户上下文，落盘仅 base64 密文，状态 `IMPLEMENTED_LIVE_UNVERIFIED`；macOS Keychain 保持 `UNVERIFIED_NOT_IMPLEMENTED` 占位；Linux Secret Service 沿用 R2。
- 保留 HMAC-SHA256 + `compare_digest`，身份 / 完整性核验先于 CAS；未改授权签发 / 消费 / 撤销状态机、绑定核验、模式代际、审计前置、ONCE / max_uses=1；未削弱 D-α 至 D-δ；三服务 `grant_service.py` / `issuer.py` / `confirm_service.py` 未修改。
- 秘密不落普通数据库字段、配置、日志、argv；未新增生产共享秘密存储。
- 定向 37 passed, 2 skipped；相关回归 121 passed；全量 2321 passed, 4 skipped, 0 failed（vm Linux，Python 3.12.11，pytest 9.2.0，SQLite 3.49.1，SQLAlchemy 2.1.9，PySide6 6.12.1，offscreen）。
- 未连 N1 正式库 / 正式目录 / 真实云端；未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理；缤纷 S3 继续暂停；未启动 E1–E4。
- 残余边界据实记录：Windows DPAPI 后端未在真实 Windows 实机验收；Linux Secret Service happy path 未在本无头环境验收；macOS Keychain 未实现未验收；兜底文件为 0o600 明文 JSON 信封、未做 OS 密封封装；不防御同用户同权限恶意程序，不解决跨机器 / 多端同步 / 网络分区一致性。
