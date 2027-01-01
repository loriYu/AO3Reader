# NCM2.0 D-WIN 批次1C-R1 · Windows 实机定向验收报告（隔离测试层）

> 本轮范围：仅在 Windows 实机独立 TEMP 工作副本内执行定向 pytest 取证，**不改源码、不改测试、不改配置、不新增功能、不提交代码改动**。本报告为隔离自测口径，结果不构成生产可用结论，也不自行宣布 D-WIN 1C 关闭；完成后等待 ChatGPT 独立复核。

## 1. 固定基线与验收对象

| 项 | 值 |
|---|---|
| 功能提交（被验隔离代码与测试变更） | `66d4b39245d3e555da91ff700dbd05dc2a6f518e` |
| 上一轮 Raw 指纹核验留证 | `b67fecb4497bc96d96828343fbf0fa0eea2bc340` |
| 台账（1C-R1 条目） | `ae5ec2272ccb533817bf18c291949f278b7960af` |
| 本轮验收基线树 | 功能提交 `66d4b39` 对应快照（main 祖先，距 main 93 提交） |
| 验收起点 VM HEAD / origin/main | `f4d0467e8919ba4cd7e2c2e830797c5d0c5db3fc`（平齐） |
| 远端仓库 | `https://github.com/loriYu/AO3Reader.git` |

验收对象范围限定为 `66d4b39` 基线树中的下列测试文件及其被测源码（指纹见 §7）；本轮不对照 main 后续提交的新增内容。

## 2. 实机环境（本轮实测，不沿用旧报告数值）

| 项 | 值 |
|---|---|
| 操作系统 | Windows 11 专业版 10.0.22000（`win32`） |
| 运行用户 | `kefira\lori`，非管理员 |
| Shell / 版本 | PowerShell 7.6.4；git 2.56.1.windows.1 |
| Python | 3.13.16（解释器路径见 §3 日志首行） |
| pytest | 9.2.0（pluggy 1.7.0） |
| 关键依赖 | sqlalchemy 2.1.10、cryptography 51.0.1、PySide6 6.12.1 |
| 界面渲染 | `QT_QPA_PLATFORM=offscreen`（隔离用例不弹真实窗口） |

### 2.1 隔离工作副本

- 副本根：`C:\Users\123\AppData\Local\Temp\ncm2-win-verify-20270101-140625\repo`
- 检出方式：浅克隆 `--no-checkout --depth 100 --single-branch`，仅检出 `66d4b39` 的 `_tmp-ncm2-stage2d/ncm2/` 子树；三基线提交对象在浅克隆中 `cat-file` 可达。副本 HEAD 指针为克隆基线 `f4d0467`（main 最新），工作区被测 `src/`、`tests/` 以 `66d4b39` 子树为准。
- 基线一致性判据：被测源码与测试逐文件 `git diff --exit-code 66d4b39 -- <file>` 退出码均为 0（git 规范化口径）；工作区因 `core.autocrlf=true`、无 `.gitattributes`，部分文件落地为 CRLF，字节数与本地 SHA256 与基线 LF blob 不同，属行尾差异，内容零改动，以基线 commit 口径为准（见 §7）。
- 仓库内相对前缀：`_tmp-ncm2-stage2d/ncm2/`
- 秘密材料全部由测试在 `tmp_path`（TEMP 隔离目录）内生成；未使用任何真实凭据。

## 3. 测试分组与原始结果

原始 pytest 输出见同目录三份结果日志（LF 副本）：

| 组 | 目标测试文件 | 日志 | collected | passed | skipped | failed | 耗时 |
|---|---|---|---|---|---|---|---|
| A | `tests/test_uv7b_signing.py` | `stage2d-impl_D-WIN批次1C-R1_Windows验收_A_signing结果.txt` | 58 | 54 | 4 | 0 | 7.31s |
| B | `tests/test_context.py`、`tests/test_windows_file_acl.py`、`tests/test_windows_write_order.py` | `stage2d-impl_D-WIN批次1C-R1_Windows验收_B_context与1B专项结果.txt` | 21 | 21 | 0 | 0 | 2.28s |
| C | `tests/test_d7_batch_d_r2_application_boot.py`、`tests/test_ncm2_c1_app_integration.py`、`tests/test_ui_app.py` | `stage2d-impl_D-WIN批次1C-R1_Windows验收_C_boot邻近集成结果.txt` | 22 | 22 | 0 | 0 | 26.18s |
| 合计 | — | — | 101 | 97 | 4 | 0 | — |

### 3.1 4 个 skipped 归属（符合口径，非失败）

- `test_file_fallback_rejects_overwide_permissions`：POSIX 0o600/0o077 专属，Windows 不适用。
- `test_file_fallback_rejects_corrupt_envelope`：POSIX 信封解析专属，Windows 不适用。
- `test_file_fallback_rejects_unsupported_format`：POSIX 信封格式专属，Windows 不适用。
- `test_linux_platform_store_unavailable_without_fallback`：Linux Secret Service 专属，Windows 不适用。

## 4. 重点实际行为逐项核对

下列结论均对应 §3 日志中列出的 PASSED 用例；用例在 Windows 实机隔离目录内执行，不代表生产环境已验收。

### 4.1 Windows DPAPI 真实生产 happy path（首次生成、密封、重读、解封一致）

- 真实实现：`src/ncm2/security/signing.py` 的 `_win32_dpapi_protect` / `_win32_dpapi_unprotect` 通过 `ctypes.WinDLL("crypt32")` 直调 `CryptProtectData` / `CryptUnprotectData`，失败抛 `SigningStoreUnavailableError`，`LocalFree` 释放；非 mock、非接口占位。
- 本轮实机通过用例：
  - `test_windows_adapter_persists_same_material_across_restart`：新实例重读既有密封块，解封材料与首次生成一致。
  - `test_windows_two_processes_share_material`：`spawn` 两进程，worker `_worker_windows_read` 读取并 HMAC 校验同一材料。
- 两组用例均以 `fallback_dir=tmp_path`，密封块落在 TEMP，不落真实 `%LOCALAPPDATA%/NCM2`。

### 4.2 未验收后端装配拒绝前不产生持久化副作用

- 门禁口径（`context.attach_production_signing_store`，R1 时序）：先读**类上** `IMPLEMENTATION_STATUS`（不采信实例覆写）→ `read_existing()` 只读探测（非 `load()`）→ 未验收且未启用兜底即拒绝；遗留未验收材料存在也拒绝；兜底须构造 `FileFallbackSigningStore` 并校验 `LIVE_VERIFIED` 后才 `load()`。
- 本轮实机通过用例：`test_gate_rejects_unverified_backend`、`test_gate_rejects_not_implemented_backend`、`test_gate_rejects_unrecognized_status`、`test_gate_ignores_instance_status_overwrite`、`test_gate_rejects_preferred_with_existing_material`、`test_gate_propagates_existing_probe_failure`、`test_production_store_fails_closed_without_fallback`、`test_gate_fallback_enabled_without_dir_fails_closed` 等；既有拒用例含 `load_calls==0` 断言，拒绝路径未产生 DPAPI 自建密封块 / Secret Service 首次落库等持久化副作用。

### 4.3 既有密封块损坏 / 身份 / 上下文不符时 fail-closed

- 本轮实机通过：`test_different_installation_identity_rejected`、`test_secret_mismatch_rejected_before_cas`、`test_gate_propagates_existing_probe_failure`、`test_production_store_failure_does_not_mount_database`。
- 既有密封块解封失败不退化为兜底；`read_existing()` 探测损坏 / 身份不符 / 读取异常 fail-closed 透传。

### 4.4 标准干净普通用户桌面下，受控 DACL 在文件创建时直接生效

- 本轮实机通过：`test_windows_file_acl.py` 7 例真实 NTFS DACL + advapi32——happy path `test_file_fallback_writes_and_passes_acl`，及 6 反例：Everyone 读、Users 写、继承放开、路径缺失、身份不符 System、外部改 ACL，全部在 `tmp_path` 内。
- 1B 已通过的创建时序 / share mode 专项回归：`tests/test_windows_write_order.py` 6 例（open→acl→write→close；ACL 拒绝前 write=0；`FILE_SHARE_NONE=0`），本轮在 Windows 实机复跑全绿（§3 B 组）。

### 4.5 创建句柄不允许不符合要求的共享访问

- `test_create_file_uses_no_share_mode`：fake kernel 包裹真实 `CreateFileW` 捕获 share 参数，确认创建句柄 share mode 为 `FILE_SHARE_NONE=0`。

### 4.6 显式文件兜底使用 FileFallback，来源标记不混淆

- `test_file_fallback_via_production_factory_passes_gate` 校验兜底后端类型；装配结果 `_signing_store_type=type(effective).__name__`，来源按实际后端标记，不把 SS 材料标成 FileFallback（反之亦然）。
- 状态常量：`FileFallbackSigningStore.IMPLEMENTATION_STATUS=STATUS_LIVE_VERIFIED`；`WindowsCredentialStoreAdapter.IMPLEMENTATION_STATUS=STATUS_LIVE_UNVERIFIED`；`LinuxSecretServiceStore` 为 UNVERIFIED；`KeychainStoreAdapter` 为 NOT_IMPLEMENTED。

## 5. 污染核查（TEMP 外写入）

| 核查对象 | 结果 |
|---|---|
| 真实 `signing.bin`（`C:\Users\123\AppData\Local\NCM2\ncm2_signing.bin`） | 本轮前后均为 603B、时间戳 2026/12/30 11:09:34，未变；NCM2 目录仅此文件、无新增 |
| `C:\Users\123\data_ncm2_trial`、`F:\NCM\data_ncm2`、`F:\NCM\data`、`F:\NCM\books`、`F:\NCM\app` | 今日（2027-01-01）零改动 |
| `AppData/Local` 下 ncm2 / signing 新文件 | 除 TEMP 本副本外无今日新增 |
| 真实 trial DB / N1 正式库 / 既有隔离库 / 云端 | 未连接、未读写 |
| 源码 / 测试 / 配置改动 | `git diff --exit-code 66d4b39 -- src tests` 退出码 0（规范化口径零改动） |

## 6. 诚实边界（不得伪报）

1. **DPAPI happy path 仅在 TEMP 隔离密封块、当前用户上下文下通过**；适配器状态仍为 `LIVE_UNVERIFIED`。沙箱 TEMP 内跨重启 / 跨进程通过 ≠ 真机 DPAPI 生产验收。
2. **本轮无人工篡改密封块的 `CryptUnprotectData` 失败实锤用例**：DPAPI 密封块损坏 / 身份不符拒绝，由 FileFallback corrupt envelope（POSIX 用例，本轮 skip）与门禁 fake 接缝用例覆盖；真实 DPAPI 解封失败抛错路径见 `signing.py` 485–490 行源码，未在本轮以真实篡改样本复现。
3. 未测试第二普通账户、企业级 / 多用户 / 跨机器场景（1B 口径不要求）。
4. **分层口径**：本轮结论属于「隔离测试层」——在 Windows 实机上运行隔离用例并取证。不等同于「实际打包验证」（未出真实安装包 / 未做安装卸载），也不等同于「用户试用验收」（未做真实打包版本的 TXT/ZIP 导入与主要 UI 功能试用）。服务层存在、单元测试通过，均不得写成实际产品可用。
5. 本轮未把隔离测试 / 单测通过写成生产可用；不宣布 D-WIN 1C 关闭；不进入 1C 后续专题、UV-10、部署专题、F-4c、G。

## 7. 被验对象基线指纹（commit `66d4b39`，blob LF 口径）

| 文件（项目内相对路径） | 字节 | 行数 | Git blob SHA | SHA256 |
|---|---|---|---|---|
| `tests/test_uv7b_signing.py` | 45782 | 1182 | `96b4e4b11e9b670d727a6eabe8c124d5ed0af8d8` | `497abe9dc460f9fd4488cf260072e28d9ee55d623e96186062ee88a9e16029b8` |
| `tests/test_context.py` | 3943 | 120 | `0f6e33d43898b4d0b46364bd6c6b6ba68bde2e69` | `b5e0bb979901a2e91c188fa5990e6bfc108e33518bdc6e07b00ec919e050d376` |
| `tests/test_windows_file_acl.py` | 4401 | 110 | `4e4382d165e4b8072cbe1c45b608f7d7cccb6a19` | `1fbf4cb58d70d28b2e64fe53f85696ca9f65ae38bbaa3b6c5241f68c67f4ebbb` |
| `tests/test_windows_write_order.py` | 6359 | 159 | `f48649063aa7aa82eb878f47c8607059bb3b7cd6` | `290f246b6e4802139e5087824f3d9857851366db7fe3152c8709957efea28610` |
| `tests/test_d7_batch_d_r2_application_boot.py` | 10254 | 257 | `b100ca7886bd75baa650ea6f6901a9b9c9c8d0ec` | `bd1d104ddd42ccd81e6aa6b4403586e2ac586c42b63e10e9c0f8034314f461fb` |
| `tests/test_ncm2_c1_app_integration.py` | 5562 | 133 | `2790127bb7f14b7fab345eb177cdce13cee00c2f` | `9efc8cf750031a53b644246bc7f74317dcc9e739eadc36e8d8edaa2c72275512` |
| `tests/test_ui_app.py` | 4192 | 127 | `84e04ea14d364a0d04e0809f9d8088c230142450` | `6bc21c391558b4dc4ea2e1c9293ead29bcc694dd88e36e98730470eef8125d51` |
| `src/ncm2/context.py` | 29414 | 582 | `37b313bb166b328f0d30209e098ea37ddf74456b` | `395f3fa9709173829b2f32841bcec2c72b1aa172b4c9a7617fcafff64bd1dd8f` |
| `src/ncm2/security/signing.py` | 34839 | 791 | `50785cbad1c83861c9778fcd51d8d9e3e1c6a593` | `261436c81c9bf3fc27594815aef7d61ab0e86879ebe1c829ccc8d2364fe2de41` |
| `src/ncm2/security/win_acl.py` | 31236 | 806 | `0606176fec2cc50125a391140c4d4aba9c3ee598` | `677c0b7a158d38bdd1a9de000638974084ca6f8fc678692027987620facfd572` |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。blob / 字节 / 行数 / SHA256 均取自基线 commit 存储的 LF 内容；Windows 工作区因 `core.autocrlf=true`、无 `.gitattributes`，落地为 CRLF，字节与本地 hash-object 值可能不同，以本表基线 commit 口径为准。

## 8. 本轮状态与后续

- 本轮 Windows 定向隔离验收：**隔离自测完成，0 failed；等待 ChatGPT 独立复核**。
- 不重开已关闭批次（F-1、F-2、F-4a、F-5a/b/c、F-4b、审计 8.2、UV-6 A1/A2、UV-7B-IMPL、D-WIN 批次0/1A/1B）。
- 仍挂账（不属本轮解除范围）：Windows DPAPI 生产 happy path 真机验收、标准干净普通用户桌面创建时受控 DACL 落地复测；`WindowsCredentialStoreAdapter` / `LinuxSecretServiceStore` 状态仍 `LIVE_UNVERIFIED`，须对应平台真机验收后才允许作为可信生产凭据装配。
- 本报告与 Raw 指纹核验留证分开提交；留证记录自身 blob 不回填核验。
