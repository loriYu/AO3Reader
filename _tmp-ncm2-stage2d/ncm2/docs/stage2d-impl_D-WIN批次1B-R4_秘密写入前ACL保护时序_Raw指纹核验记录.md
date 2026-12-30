# NCM2.0 D-WIN 批次1B-R4 · FileFallback 秘密写入前 ACL 保护时序 · Raw 指纹核验记录

- 开工基线：远端 HEAD = `ca73a04efcb6702761d09988d33c7c01d4ea2514`（本地与 origin/main 平齐，R1 基线）。
- 本批功能提交：`df2d581a47462d2335ba0a0b889fcbbe9059c3cf`（main，已 push）；push 后 `origin/main` = `df2d581…`（本地 HEAD 与远端平齐，无未推送差异）。
- 核验口径：按 commit SHA 固定 URL 下载 Raw，与本地工作区文件逐字节比对（字节数 / SHA256 前 12 位 / blob SHA）；不按分支名取 URL（规避 CDN 缓存滞后）。本记录自身 blob 不回填核验，仅确认 200 可达与工作区干净。
- 结论：5 个纳入核验文件 Raw 均 HTTP 200，字节数与 SHA256 一致，逐字节 IDENTICAL；`BAD 0`。

## 纳入核验文件（功能提交 `df2d581`）

| 文件（项目内相对路径） | HTTP | blob 字节 | Raw 字节 | SHA256(前12) | blob SHA | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/security/signing.py` | 200 | 28338 | 28338 | `a27cf41e5da3` | `8dc777ff729659e104f8ae0366e58d6bd8415e98` | OK |
| `src/ncm2/security/win_acl.py` | 200 | 31093 | 31093 | `fdb8f72d613b` | `41c482c945d42ed4380e5041a5ed359e838b6016` | OK |
| `tests/test_uv7b_signing.py` | 200 | 38267 | 38267 | `27880800e594` | `55522f963e15aeb6b0b1c8a4fe97f5b4b1eb7f89` | OK |
| `tests/test_windows_file_acl.py` | 200 | 4401 | 4401 | `1fbf4cb58d70` | `4e4382d165e4b8072cbe1c45b608f7d7cccb6a19` | OK |
| `tests/test_windows_write_order.py` | 200 | 5056 | 5056 | `5549caa4f106` | `fadb8a3ffe06d692b7c1281dc2205c31e2451e6f` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 时序与改动范围

- 核心修复：Windows `FileFallbackSigningStore._write_windows` 时序由"先写秘密、后收紧 ACL"改为"创建句柄存活期内先完成 ACL 复核 + 收紧兜底，复核通过后才写秘密信封"。
- 调用顺序（win32 路径）：`open_exclusive_secret_file(path)`（CREATE_NEW 空文件，句柄存活）→ `verify_or_restrict_exclusive_acl_handle(handle)`（句柄上复核；不满足则句柄收紧兜底后二次复核）→ `write_secret_file(handle, payload)`（仅在复核通过后写入秘密字节）→ `close_secret_file(handle)`。
- ACL 收紧 / 复核全部基于已打开的创建句柄（`_assert_exclusive_on_handle` / `_restrict_on_handle` / `_read_sd_from_handle`），未 close 后按路径重开，规避 TOCTOU；路径版 `verify_or_restrict_exclusive_acl` 仅保留给 `load()` 读取既有文件与测试使用。
- 失败 fail-closed：ACL 阶段失败或写入失败即关闭句柄、`discard_partial_file` 清除半成品并抛 `SigningStoreUnavailableError`，不返回可信 `SigningMaterial`；外层 `SigningStoreUnavailableError` / `BaseException` 仅在句柄仍存活时再关闭，不重复 close。
- POSIX 路径未改动：`os.open(..., 0o600)` → `json.dump` → close → `_check_permissions`（0o600/0o077 独占判定）原样保留；POSIX 0o600 断言在非 Windows 平台生效。
- 新增 win32 时序接缝测试 `tests/test_windows_write_order.py`（5 例，非 Windows skip）：ACL 通过后才写、ACL 拒绝时写入调用 0 次、兜底后仍失败拒绝、写入失败不返材料、ACL 失败句柄被释放。真实 NTFS ACL 边界由 `tests/test_windows_file_acl.py`（7 例真实创建文件 + 反例篡改）提供最终证据；接缝测试仅用 monkeypatch 替换 win_acl 接缝计数顺序，不作为 ACL 最终证据。

## 定向测试结果

- Windows（win32，Python 3.13.16 / pytest 9.2.0；whoami `kefira\lori`，IsAdmin=False，Medium Mandatory Level，Win11 10.0.22000；隔离 TEMP 新目录）：
  - `test_windows_file_acl.py` 7 例：全部 PASSED（正常创建通过；Everyone 读 / Users 写 / 解除继承 / 缺路径 / 身份不匹配 / 外部篡改后拒绝）。
  - `test_windows_write_order.py` 5 例：全部 PASSED。
  - 定向合计 **12 passed in 4.60s，退出码 0**。
  - 回归套件（`test_uv7b_signing.py` + `test_context.py` + `test_d4_grant_entry.py`）：**73 passed / 3 skipped / 5 failed**。5 个 FAILED 均为 1C 既定 UNVERIFIED 装配门禁归因用例（`test_linux_platform_store_unavailable_without_fallback`、`test_unimplemented_platform_adapters_fail_closed`、`test_production_store_fails_closed_without_fallback`、`test_passed_empty_context_does_not_bypass_production_store`、`test_production_store_failure_does_not_mount_database`，DID NOT RAISE，不经 FileFallback ACL 复核），留 1C 处理，非本轮回归。
- Linux（Python 3.12 / pytest 9.2.0 / offscreen）：`test_uv7b_signing.py` + `test_context.py` + `test_d4_grant_entry.py` + `test_windows_write_order.py` **79 passed / 7 skipped，退出码 0**；POSIX 0o600 路径回归通过，win32 接缝用例在 Linux skip。

## 隔离红线与未处理项

- 仅使用 TEMP 全新隔离目录与测试生成的秘密文件；未打开 / 读取 / 复制 / 覆盖 / 删除真实 `ncm2_signing.bin`、trial DB、N1 正式库、既有隔离库与真实云端；未清理历史失败现场；未运行完整 G0-G5。
- 未改动 DPAPI 密封块 ACL、`WindowsCredentialStoreAdapter`、`context.py`、`app.py`、signing Store UNVERIFIED 装配门禁（均留 1C）。
- 未引入第二用户 / 多用户 / 企业级威胁模型。
- 仍 BLOCKED（未在本批伪造通过）：标准干净普通用户桌面下创建时受控 DACL 直接落地复测；另一普通 Windows 账户实际 open 读 / 改 / 替换 / 删除秘密文件实测（本机仅 `lori` 启用，Guest 为内置来宾 S-1-5-32-546 拒绝本地登录）。
- 未在本批处理：1C 平台 Store DID NOT RAISE / UNVERIFIED 守门口径、DPAPI 密封块 ACL、Windows 凭据适配器。
