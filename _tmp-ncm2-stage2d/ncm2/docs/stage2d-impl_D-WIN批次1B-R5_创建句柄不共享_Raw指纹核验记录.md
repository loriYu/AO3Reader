# NCM2.0 D-WIN 批次1B-R5 · 秘密文件创建句柄不共享 · Raw 指纹核验记录

- 开工基线：功能提交 `df2d581a47462d2335ba0a0b889fcbbe9059c3cf`，Raw 留证 `21f375de12fa9a63664e2e38706abd6c810d145d`；开工时 HEAD = origin/main = `21f375d…`。
- 本批功能提交：`3a342b11792ad86434fd9a40ba0700649f0ab51b`（main，已 push）；push 后 `origin/main` = `3a342b1…`（本地 HEAD 与远端平齐）。
- 核验口径：按 commit SHA 固定 URL 下载 Raw，与本地工作区文件逐字节比对（字节数 / SHA256 前 12 位 / blob SHA）；不按分支名取 URL。本记录自身 blob 不回填核验。
- 结论：2 个纳入核验文件 Raw 均 HTTP 200，字节数与 SHA256 一致，逐字节 IDENTICAL；`BAD 0`。

## 纳入核验文件（功能提交 `3a342b1`）

| 文件（项目内相对路径） | HTTP | blob 字节 | Raw 字节 | SHA256(前12) | blob SHA | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/security/win_acl.py` | 200 | 31236 | 31236 | `677c0b7a158d` | `0606176fec2cc50125a391140c4d4aba9c3ee598` | OK |
| `tests/test_windows_write_order.py` | 200 | 6359 | 6359 | `290f246b6e48` | `f48649063aa7aa82eb878f47c8607059bb3b7cd6` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 改动范围

- 最小修正：`open_exclusive_secret_file()` 的 `CreateFileW` 共享模式由 `FILE_SHARE_RWX`（读/写/删除全共享）改为 `FILE_SHARE_NONE = 0x00000000`（不共享）。在创建时受控 DACL 可能回退为父目录继承 ACL 的环境中，ACL 收紧与复核完成前，其他进程无法打开、修改或删除该空文件，收口创建期间的共享窗口。
- 未改动：CREATE_NEW 创建方式、创建句柄上的 ACL 收紧与二次复核、ACL 通过后才写入秘密的现有时序；ACL 完成后的文件权限策略；POSIX 0o600 路径。
- OpenExisting 夹具（`_open_existing`、`add_well_known_allowed_ace`、`unprotect_dacl`）仍使用 `FILE_SHARE_RWX`，不在本批范围。
- 新增 win32 接缝用例 `test_create_file_uses_no_share_mode`：拦截 `CreateFileW`，断言 CREATE_NEW 那次调用 share mode 为 0。

## 测试结果

- Windows（win32，Python 3.13.16 / pytest 9.2.0；`kefira\lori`，IsAdmin=False，Medium Level，Win11 10.0.22000；TEMP 新隔离目录）：
  - `test_windows_file_acl.py` 7 例：全部 PASSED。
  - `test_windows_write_order.py` 6 例（含新增 share mode 断言）：全部 PASSED。
  - 定向合计 **13 passed in 4.66s，退出码 0**。
  - 回归套件（`test_uv7b_signing.py` + `test_context.py` + `test_d4_grant_entry.py`）：**73 passed / 3 skipped / 5 failed**。5 个 FAILED 仍为 1C 既定 UNVERIFIED 装配门禁归因用例（DID NOT RAISE，不经 FileFallback ACL 复核），非本轮回归。
- Linux（Python 3.12 / pytest 9.2.0 / offscreen）：**79 passed / 8 skipped，退出码 0**（新增 share 用例在 Linux skip）。

## 隔离红线与未处理项

- 仅使用 TEMP 全新隔离目录与测试生成秘密文件；未触碰真实 signing.bin、trial DB、N1 正式库、既有隔离库与真实云端；未清理历史失败现场；未运行完整 G0-G5。
- 未改动 DPAPI、凭据适配器、`context.py`、`app.py`、UNVERIFIED 门禁；未增加第二用户测试，未扩展企业级安全要求。
- 仍 BLOCKED（未伪造通过）：标准干净普通用户桌面下创建时受控 DACL 直接落地复测；另一普通账户实际读 / 改 / 替换 / 删除实测。
- 未在本批处理：1C 平台 Store DID NOT RAISE / UNVERIFIED 守门口径、DPAPI 密封块 ACL、Windows 凭据适配器。
