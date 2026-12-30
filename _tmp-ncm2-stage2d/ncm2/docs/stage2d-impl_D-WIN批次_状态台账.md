# NCM2.0 D-WIN 批次 · 状态台账

> 本台账登记 D-WIN（Windows 实机加固）各批次的关闭状态、提交链与未验证项。
> 口径：只登记已落地并经独立复核的结论；未实际执行的验证一律如实标记 BLOCKED / 未验证，不伪报通过。
> 源码基线：HEAD = origin/main = `db62863b43b6978bff0083e8e431ca7d10125bb1`（本台账写入时 tracked 工作区干净，无未推送差异）。

## 一、批次状态总表

| 批次 | 范围 | 状态 | 功能提交 | Raw 留证 | 独立复核 |
|---|---|---|---|---|---|
| 批次0 | 验收隔离：隔离子目录身份校验 fail-closed、重解析点防护（仅脚本/环境） | 已关闭 | `74023f7…` | `6ae260c…` | 已通过 |
| 批次1A | Windows 测试平台分支修正：symlink 能力探测 SKIP、NTFS POSIX 位分支、审计 fail-closed 降级断言、file URL 规范化比较 | 已关闭 | `7a5f872ade1c2606407cd825a412a440f7aacdff` | `ca73a04efcb6702761d09988d33c7c01d4ea2514` | 已通过 |
| 批次1B | FileFallbackSigningStore Windows NTFS ACL/DACL 独占保护（时序收口 + 创建句柄不共享） | **已关闭** | R4 `df2d581a47462d2335ba0a0b889fcbbe9059c3cf`；R5 `3a342b11792ad86434fd9a40ba0700649f0ab51b` | R4 `21f375de12fa9a63664e2e38706abd6c810d145d`；R5 `db62863b43b6978bff0083e8e431ca7d10125bb1` | **PASS，正式关闭** |
| 批次1C | DPAPI 密封块 ACL、WindowsCredentialStoreAdapter、装配层 UNVERIFIED 状态 fail-closed 门禁 | 待开工 | — | — | 未开始 |

## 二、批次1B 关闭依据（ChatGPT 独立复核结论：PASS）

关闭范围仅限 FileFallbackSigningStore 的 Windows NTFS 独占保护；不重开 R1–R5，不做顺手重构。

1. **R4 · 秘密写入前 ACL 收紧与复核时序**
   - 创建句柄在存活期内先完成 ACL 收紧（verify/restrict）与二次复核，复核通过后才写入秘密信封内容；收紧或复核失败立即 fail-closed，不写入秘密。
   - ACL 操作基于同一创建句柄，消除 close 后按路径重开的 TOCTOU 窗口。
   - POSIX 0o600 / 0o077 原有路径与判定保持不变。

2. **R5 · 创建句柄不共享**
   - `open_exclusive_secret_file()` 的 `CreateFileW` 共享模式由 `FILE_SHARE_RWX` 改为 `FILE_SHARE_NONE = 0x00000000`。
   - 在创建时受控 DACL 可能回退为父目录继承 ACL 的环境中，ACL 收紧与复核完成前，其他进程无法打开、修改或删除该空文件。
   - CREATE_NEW、句柄上 ACL 收紧与二次复核、ACL 通过后才写秘密的现有时序保持不变。

3. **独立复核确认**：R4/R5 固定提交源码修改范围准确；新增 share mode 测试符合目标；未发现安全门禁被攻破。

### 2.1 1B 测试留档（交付时记录，非本轮独立复测）

- Windows 定向（`test_windows_file_acl.py` 7 例 + `test_windows_write_order.py` 6 例）：**13 passed in 4.66s，退出码 0**。
- Windows 回归（`test_uv7b_signing.py` + `test_context.py` + `test_d4_grant_entry.py`）：**73 passed / 3 skipped / 5 failed**；5 个 FAILED 为 1C 既定 UNVERIFIED 装配门禁归因用例（DID NOT RAISE），不经 FileFallback ACL 复核，非 1B 回归。
- Linux 回归：**79 passed / 8 skipped，退出码 0**（新增 share 用例在 Linux skip）。

### 2.2 1B 仍 BLOCKED / 未验证项（保留历史现场，不覆盖不删除）

- 标准干净普通用户桌面下，创建时受控 DACL 直接落地复测：**未验证**。
- 另一普通 Windows 账户实际 open 读 / 改 / 替换 / 删除秘密文件实测：**BLOCKED**（本机仅 lori 启用，Guest 为内置来宾 S-1-5-32-546 拒绝本地登录）。
- 口径：不要求第二普通账户实测，不扩展企业级 / 多用户安全模型；ACL 无法收紧时必须 fail-closed，不得伪装成通过。

## 三、批次1C 待开工范围（独立施工、独立测试、独立交付）

归属：D-WIN 批次1C，不改动已通过的 1B FileFallback 时序 / 共享代码。

1. **DPAPI 密封块 ACL**：WindowsCredentialStoreAdapter 落盘密封块（`ncm2_signing.bin`）的 ACL / 权限收口。
2. **WindowsCredentialStoreAdapter**：DPAPI 后端读写、解封、材料校验的 fail-closed 路径收口。
3. **装配层 UNVERIFIED 门禁**：`context.py` / `ui/app.py` 对 UNVERIFIED / 未持久来源状态的 fail-closed 门禁。

### 3.1 1C 归因用例（Windows 回归 5 例 FAILED，DID NOT RAISE）

- `test_linux_platform_store_unavailable_without_fallback`
- `test_unimplemented_platform_adapters_fail_closed`
- `test_production_store_fails_closed_without_fallback`
- `test_passed_empty_context_does_not_bypass_production_store`
- `test_production_store_failure_does_not_mount_database`

> 这 5 例在 Linux 回归被条件 skip / 未触发；其 fail-closed 行为须在 Windows 实机隔离副本定向复测定位。

## 四、边界与红线（1B / 1C 继续生效）

- 不连接 / 不触碰真实 signing.bin、trial DB、N1 正式库、既有隔离库、真实云端。
- 不执行真实上传、下载、删除、覆盖、迁移、对账、清理；缤纷 S3 暂停，既有对象原样保留。
- 不降低 D 链安全要求；不绕过授权、审计、锁定、PathGuard 与 fail-closed。
- 1C 不顺手重构 1B；不扩大到第二用户或企业级安全模型；完成后停止，等待 ChatGPT 独立复核。
