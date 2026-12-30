# NCM2.0 D-WIN 批次1C · 后端可信状态门禁 + DPAPI 密封块 ACL · Raw 指纹核验记录

- 开工基线：HEAD = origin/main = `56ef3dec08a25f38cd243c568d8da6e3e4d89b38`（1B 台账 Raw 回填后平齐）；开工时 1C 改动仅在本地工作区，未提交、未推送。
- 本批功能提交：`b2f836bd3ce331981e3e4ff030d89de9679030d0`（main，已 push）；push 后 `origin/main` = `b2f836b…`（本地 HEAD 与远端平齐）。
- 核验口径：按 commit SHA 固定 URL 下载 Raw，与本地工作区文件逐字节比对（字节数 / SHA256 前 12 位 / blob SHA / `cmp` IDENTICAL）；不按分支名取 URL。本记录自身 blob 不回填核验。
- 结论：3 个纳入核验文件 Raw 均 HTTP 200，字节数与 SHA256 一致，`cmp` 逐字节 IDENTICAL，blob SHA 一致；`BAD 0`。

## 纳入核验文件（功能提交 `b2f836b`）

| 文件（项目内相对路径） | HTTP | blob 字节 | Raw 字节 | SHA256(前12) | blob SHA | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/context.py` | 200 | 28054 | 28054 | `a246df457596` | `e2932d373b960836b08277ff78e307bd48af7f31` | OK |
| `src/ncm2/security/signing.py` | 200 | 32773 | 32773 | `59974139b60e` | `f75cb2f72aa3a71d631e1690b088e58377e40a10` | OK |
| `tests/test_uv7b_signing.py` | 200 | 42255 | 42255 | `61e84a357567` | `e7471225842eeff0e692c2484ab5de2b516ab066` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 改动范围

- **装配层门禁（口径 B）**：`AppContext.attach_production_signing_store` 在 `load()` 后取生效后端 `getattr(store, "_effective_store", store)`，按其类上 `IMPLEMENTATION_STATUS` 判定：`NOT_IMPLEMENTED` 拒、`LIVE_UNVERIFIED` 拒、非 `LIVE_VERIFIED`（未识别 / 异常）保守拒；放行后才挂 `_signing_material`，来源标 `PERSISTENT_STORE`、可信置 True、类型标生效后端类名。门禁不采信实例上覆写的状态属性。
- **signing 状态模型**：三态常量 `STATUS_NOT_IMPLEMENTED` / `STATUS_LIVE_UNVERIFIED` / `STATUS_LIVE_VERIFIED` 前移到 FileFallback 之前；`FileFallbackSigningStore` 标 `LIVE_VERIFIED`；`WindowsCredentialStoreAdapter` / `LinuxSecretServiceStore` 加 `_effective_store`；首选后端无既有密封块且显式启用兜底时退化 FileFallback 并把 `_effective_store` 指向兜底；既有密封块解封失败 / 损坏不退化。
- **DPAPI 密封块 ACL**：`_write_sealed` 拆出 `_write_sealed_windows`，复用 1B 句柄时序——`open_exclusive_secret_file`（CREATE_NEW / FILE_SHARE_NONE 独占句柄）→ `verify_or_restrict_exclusive_acl_handle` → 通过后 `write_secret_file` → `close_secret_file`；ACL / 写入阶段不写秘密字节；任一异常关闭句柄、`discard_partial_file` 清半成品并 fail-closed。非 win32 保留 0o600 兜底。
- **测试**：#29 加 Linux-only skipif；#30 拆分 Keychain 恒 fail-closed 与 Windows 适配器平台分支；#34 补 FileFallback VERIFIED 断言；新增假后端类族（`_FakeSigningBackend` / `_NotImplFake` / `_VerifiedFake` / `_UnknownStatusFake`）与 5 例门禁用例；兜底放行例补 `FileFallbackSigningStore` 类型断言。

## 测试结果

- **Linux**（Python 3.12 / pytest 9.2.0 / offscreen）：
  - signing + context：**60 passed / 2 skipped**。
  - 邻近 D 链（D4 / D5 / D7 boot / D-β / D-δ / permit / grant service / zzz wiring / startup resilience）：**187 passed**。
  - app 集成 + ui app + G0 审计：**16 passed**。
  - 全量：**2405 passed / 17 skipped / 0 failed（504.92s）**。
- **Windows**（win32，Python 3.13.16 / pytest 9.2.0；`kefira` 普通 Medium 非管理员，Win11 10.0.22000；TEMP 全新隔离目录）：
  - `test_uv7b_signing.py`：**50 passed / 4 skipped / 0 failed（7.93s）**。4 skipped 为 3 例 POSIX file fallback 专属 + 1 例 Linux Secret Service 专属；5 个门禁专项用例（拒 UNVERIFIED / 拒 NOT_IMPL / 拒未识别 / 放行 VERIFIED / 实例覆写不采信）全部 PASSED。
  - `test_context.py` + `test_windows_file_acl.py` + `test_windows_write_order.py`：**21 passed（2.54s）**。
  - `test_d7_batch_d_r2_application_boot.py` + `test_ncm2_c1_app_integration.py` + `test_ui_app.py`：**22 passed（38.40s）**。
- 既有 1B FileFallback ACL / 时序 / share mode 用例在 Windows 回归保持通过，未被 1C 改动破坏。

## 隔离红线与未处理项

- 仅使用 TEMP 全新隔离目录与测试生成秘密文件；未触碰真实 signing.bin（`C:\Users\123\AppData\Local\NCM2\ncm2_signing.bin`，603B / 11:09:34 时间戳未变）、trial DB、N1 正式库、既有隔离库与真实云端；未清理历史失败现场；未运行完整 G0-G5。
- 未改 DPAPI 之外适配器、`context.py` 既有 D4-D7 授权 / 审计 / 执行前复核门禁、`ui/app.py` 源码；未增加第二用户测试，未扩展企业级 / 多用户 / 跨机器安全模型。
- 仍 BLOCKED（未伪造通过）：Windows DPAPI 真实生产 happy path 真机验收；标准干净普通用户桌面创建时受控 DACL 直接落地复测。Windows adapter / Linux SS 状态仍标 `LIVE_UNVERIFIED`，须对应平台真机验收后才允许作为可信生产凭据装配。
- 未在本批处理：1B 已关闭项不重开；DPAPI 密封块在真实干净桌面的 ACL 落地复测；第二普通账户实测。
