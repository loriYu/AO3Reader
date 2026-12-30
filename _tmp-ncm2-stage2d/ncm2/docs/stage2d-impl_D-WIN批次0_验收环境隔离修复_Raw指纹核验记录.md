# NCM2.0 D-WIN 批次 0 · 验收环境隔离修复 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `e8944c8502a4defe58e27d793e0050851cf16d25`（本地与 origin/main 平齐，tracked 干净）；固定业务基线 `187313be4e2c7be64955b1cfcf20fa1ad0ad11e9`。
- 本批功能提交：`02089fad71776715ced3bc836faab5fffb102377`（main，已 push）；push 后 `origin/main` = `02089fad…`（本地 HEAD 与远端平齐，无未推送差异）。
- 核验口径：按提交后 main 分支下载 Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求；请求带 `Cache-Control: no-cache`。本记录自身 blob 不回填核验，仅确认 200 可达与工作区干净。
- 结论：4 个纳入核验文件 Raw 均 HTTP 200，字节数与 SHA256 一致；`BAD 0`。

## 脚本 / 文档文件（功能提交 `02089fa`）

| 文件（项目内相对路径） | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `scripts/Run-WindowsVerify.ps1` | 200 | 35308 | 35308 | 35308 | `0cc80d6294b6` | OK |
| `scripts/check_windows_script_static.py` | 200 | 22224 | 22224 | 22224 | `aadfad3345b2` | OK |
| `docs/stage2d-impl_D-WIN批次0_验收环境隔离修复_交付说明.md` | 200 | 8036 | 8036 | 8036 | `679354bfd0d6` | OK |
| `docs/stage2d-impl_D-WIN批次0_验收环境隔离修复_记录.txt` | 200 | 4321 | 4321 | 4321 | `cae28d546391` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。分支 `main` URL 在 push 后存在 CDN 缓存滞后（返回功能提交旧快照）；核验改用 commit SHA `511e37f…` 固定 URL 取同一提交内容，blob 与 `git cat-file` 逐字节一致。

## 核验留痕

- 本批只改验收工具链脚本（`scripts/`）与交付台账（`docs/`）；`src/`、`tests/` 未动，业务安全策略未改。
- 路径解析层探针（Linux VM，临时目录）：生产库 / 试用库 / 签名状态目录 / 无参回落目录均落在隔离根内；试用/生产重叠 fail-closed；解析路径不回退真实 HOME / 真实 LOCALAPPDATA。探针未开 SQLite、未触 DPAPI。
- 静态检查（`check_windows_script_static.py`）：文本/清单级断言 74 项 PASS；AST 解析（三脚本）与 PowerShell 行为回归因 VM 无 pwsh 标注未完成，不冒充语法 / 实测通过，需 Windows 本机复核。
- 未连真实云端、未使用真实凭据、未触碰 N1 正式库 / 正式资料、既有隔离库 `F:\NCM\data_ncm2` 与真实 trial 库；未打开/复制/覆盖/删除既有 `ncm2_signing.bin` 与 trial db；未执行上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理；未清理历史失败现场。
- R1 定位的 27 failed + 6 errors（symlink 1314、NTFS 权限位、审计 journal、file URL、签名 Store DID NOT RAISE）不在本批范围，留待后续批次按独立复核结论处理；DPAPI 后端 `IMPLEMENTED_LIVE_UNVERIFIED` 状态不变，未宣称实机验收通过；E3 / E4 未启动。
