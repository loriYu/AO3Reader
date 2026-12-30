# NCM2.0 D-WIN 批次 0 · R1 最小修正 · 隔离子目录身份校验与重解析点防护 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `7a1f76d9507bac56bf0630ae8ef240da908b15c4`（本地与 origin/main 平齐，tracked 仅本批 4 个脚本改动）；固定业务基线 `187313be4e2c7be64955b1cfcf20fa1ad0ad11e9`（commit 对象存在）。
- 本批功能提交：`74023f740b68ae10763e4573b2f56a976de934e8`（main，已 push）；push 后 `origin/main` = `74023f7…`（本地 HEAD 与远端平齐，无未推送差异）。
- 核验口径：按 commit SHA 固定 URL 下载 Raw，与本地工作区文件 `cmp` 逐字节比对（实际字节 / SHA256 前 12 位）；分支 `main` URL 存在 CDN 缓存滞后，故不按分支名取，直接用提交 SHA 固定 URL 取同一提交内容。本记录自身 blob 不回填核验，仅确认 200 可达与工作区干净。
- 结论：4 个纳入核验文件 Raw 均 HTTP 200，字节数与 SHA256 一致，`cmp` 逐字节 IDENTICAL；`BAD 0`。

## 脚本文件（功能提交 `74023f7`）

| 文件（项目内相对路径） | HTTP | blob 字节 | Raw 字节 | SHA256(前12) | blob SHA | 比对 |
|---|---|---|---|---|---|---|
| `scripts/verify_common.ps1` | 200 | 34884 | 34884 | `823154c14717` | `31d1e7e9c0ef3ff310f4d16e917d5cc8dce312be` | OK |
| `scripts/Run-WindowsVerify.ps1` | 200 | 35846 | 35846 | `477639d6ba59` | `b5ca6dd0392ebd9790e90f0b7a0f0c4bfa9966ee` | OK |
| `scripts/check_windows_script_static.py` | 200 | 23256 | 23256 | `2a022b5080d3` | `a81ea0549eef63532b0465abc3cea938755cba64` | OK |
| `scripts/test_windows_verify_isolation.ps1` | 200 | 126049 | 126049 | `1344666b93da` | `d05dcaecee4b0dfe44f9733d3faa11b7b6ee9ca8` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 本批改动范围与留痕

- 只改验收工具链脚本（`scripts/`）；`src/`、`tests/` 未动，业务安全策略未改，未跳过 SHA 校验或工作区检查。
- 公共模块 `verify_common.ps1` 新增 `Test-IsolatedChildDir`：复用既有 `Test-AncestorPathLinks`（祖先链重解析点四态扫描，不跟随链接）、`Test-AncestorPathPresence`（条目身份四态）、`Test-ReparseEntry`（属性 / 链接类型异常保守阻断），不另造弱化版。
- 主脚本 `Run-WindowsVerify.ps1` 删除旧弱前缀校验函数 `Assert-PathUnderWorkRoot`；生产根 / trial 根 / signing 目录 / appdata 目录四个隔离目录在**创建前**先做身份与祖先链校验，`Ensure-Dir` 建目录后再**二次复核**（缩小 TOCTOU 窗口）；任一失败退出码 6，不回退真实用户目录 / 生产根。
- 回归脚本新增 C11 隔离子目录身份校验反例组（空路径 / 相等根 / 越界 / 待创建叶子 Missing 放行 / 普通目录 Present 通过 / trial 与 appdata Junction 替换 / signing 符号链接替换 / 条目无权读取 / 身份 null / 属性读取异常）。
- 静态检查（`check_windows_script_static.py`）：文本 / 清单级断言 78 项 PASS；4 项 FAIL 均为 VM 无 pwsh（三脚本 AST 解析 + PowerShell 行为回归），属既有环境限制、非本批改动引入，不冒充语法 / 实测通过，需 Windows 本机复核。
- 未连真实云端、未使用真实凭据、未触碰 N1 正式库 / 正式资料、既有隔离库 `F:\NCM\data_ncm2` 与真实 trial 库；未打开 / 读取 / 复制 / 覆盖 / 删除既有 `ncm2_signing.bin` 与 trial db；未执行上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理；未清理历史失败现场。
- R1 定位的 27 failed + 6 errors（symlink 1314、NTFS 权限位、审计 journal、file URL、签名 Store DID NOT RAISE）不在本批范围；DPAPI 后端 `IMPLEMENTED_LIVE_UNVERIFIED` 状态不变，未宣称实机验收通过；E3 / E4 未启动。
