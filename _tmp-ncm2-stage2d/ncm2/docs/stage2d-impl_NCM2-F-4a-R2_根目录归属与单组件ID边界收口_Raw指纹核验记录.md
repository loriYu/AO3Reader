# NCM2.0 F-4a R2 根目录归属与单组件 ID 边界收口 · Raw 指纹核验记录

- 复核基线（R1 提交）：`52f7cb272b5bf527ccdd0a1d29c8041b49f0cb54`。
- 本批功能提交：`e738a3df1770dbc3247bd31dc00b1d8a92866711`（main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 本轮范围：修复 Backup/Releases 根目录自身归属缺口（symlink/junction/reparse 重定向出 `paths.root` fail-closed）与外部 ID 单组件专用校验；补 38 例定向用例；未重写备份/恢复/回滚机制，未改审计时序与软件回滚保留正文行为；未改生产 `app.py`，未开新写入口。
- 核验口径：按功能提交 `e738a3d` 下载 Raw，与 Git blob 导出对象逐字节比对（HTTP 状态 / 字节数 / SHA256 / Git blob SHA）；中文路径按 RFC 3986 百分号编码；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验。
- 结论：4 个纳入核验文件 Raw 均 HTTP 200，字节数、SHA256、Git blob SHA 一致；`BAD 0`。

## 纳入核验文件（提交 `e738a3df`）

| 文件（项目内相对路径） | HTTP | 字节 | SHA256 | Git blob SHA | 比对 |
|---|---|---|---|---|---|
| `src/ncm2/core/snapshot_backup.py` | 200 | 83534 | `f9a31599819e77981c7fdad489c3ac11204cb8fde4cc6c7813a56907fb098e0e` | `fc4824697d3cf7f45093b0c76bf5cbbf3bb21b27` | OK |
| `tests/test_d7_f5_backup_restore_rollback.py` | 200 | 87450 | `7df6547562027d1ff0f3d63a2edda110f0ba37390173cbaeb999a8d201a79947` | `842618f06ace663cb43624972f6a6eb8abae7653` | OK |
| `docs/stage2d-impl_NCM2-F-4a-R2_根目录归属与单组件ID边界收口_交付说明.md` | 200 | 7780 | `c4ae3c3c765e84ae3b643dac5fe3bbc48e3fadc20ff1e71dfe295c0ed7053a74` | `093bd52b69a4a10fdac888ef9873c73aa3b078a6` | OK |
| `docs/stage2d-impl_NCM2-F-4a-R2_根目录归属与单组件ID边界收口_测试记录.txt` | 200 | 1819 | `c4ed797b327701ba75454c0c20b1104aeed4db4ebb4ec71fba018505c8934b87` | `1c42d7fd6516dccf233191cc52117f8b58f3f18b` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 固定 SHA Raw 链接

- 源码：`https://raw.githubusercontent.com/loriYu/AO3Reader/e738a3df1770dbc3247bd31dc00b1d8a92866711/_tmp-ncm2-stage2d/ncm2/src/ncm2/core/snapshot_backup.py`
- 测试：`https://raw.githubusercontent.com/loriYu/AO3Reader/e738a3df1770dbc3247bd31dc00b1d8a92866711/_tmp-ncm2-stage2d/ncm2/tests/test_d7_f5_backup_restore_rollback.py`

## 核验留痕（Linux 隔离）

- 4a 定向 f5：132 passed（原 94 + 新增 38，31.13s）。
- 相关回归（F 段 + D6 审计，9 文件）：188 passed, 2 skipped（41.01s）。
- 全量：2517 passed, 17 skipped, 0 failed（695.70s）；17 skipped 为平台分支用例，数量与基线一致。
- 被测文件行数：源码 1757 行，测试 2201 行。

## 边界与未决项（沿用挂账，不在本轮解除）

- Windows 实机：未运行；junction/重解析点、D-WIN 1C-R1 继续独立挂账；未运行环境不得标记通过。
- 真实后端：未执行；未连真实 Cloudreve/WebDAV/S3，未用真实凭据，未做真实写删/迁移/清理；缤纷 S3 既有对象未触碰，小蓝维持隔离。
- 现有结果均为隔离 Mock / tmp_path + 符号链接探测接缝，不构成真实磁盘事故恢复、Windows 实机或生产回滚验收。
- 4b 收尾验收报告不提前生成；4c 程序版本标记 / 程序文件回滚仍被挂账①/UV-10 与部署专题阻断。

## 待复核声明

- 本批为 R2 修复提交，等待 ChatGPT 第三轮独立源码复核；复核通过前不宣布 4a 销账、不宣布 F 阶段或 NCM2.0 验收通过。
