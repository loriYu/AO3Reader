# NCM2.0 E4-R1.2 迁移服务装配接缝 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `de6d167380ef812bbacce630ab2b9da10f7886a3`（E4-R1.1 路径边界 + 库一致性整改；E1/E2/E3 已关闭）。
- 本批功能提交：`2854dd7f1fc16115bdda6e74586797fcd2c98dae`（短 SHA `2854dd7`；main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 本轮范围：定点修复默认备份路径未走隔离校验的遗漏——默认路径与显式 `backup_dir` 统一经 PathGuard 解析与边界校验；未改 Vault、VaultMigrationService、A06/A07、A25 业务逻辑与既有测试。
- 核验口径：按 HEAD `2854dd7` 下载 Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / 字节数 / SHA256 / Git blob SHA）；中文路径按 RFC 3986 百分号编码请求；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验，仅确认工作区干净。
- 结论：3 个纳入核验文件 Raw 均 HTTP 200，字节数、SHA256、Git blob SHA 一致；`BAD 0`。

## 源码 / 测试 / 台账文件（提交 `2854dd7`）

| 文件（项目内相对路径） | HTTP | 字节 | SHA256 | Git blob SHA | 比对 |
|---|---|---|---|---|---|
| `src/ncm2/context.py` | 200 | 33029 | `7d2fd786e3b136103898f413bc7446b50fa1afc7a29363a21544ff084946939c` | `f6eae8a15489710f0a1c210a26efe27af993a11e` | OK |
| `tests/test_d7_e4r1_vault_migration_assembly.py` | 200 | 9810 | `85ac4894fbc4316052e924063bcf17dab59f16462c44f48769c4e5310c3f60fb` | `5058275bff40c2b0eea388d53a3182ae49c7c09e` | OK |
| `docs/stage2d-impl_NCM2-E4R1_迁移服务装配接缝_result.txt` | 200 | 5937 | `36967ea42988caaa7616a980d2e1057d0e04f203d40d5c51aad94dfda4eeda7a` | `d02dd8d5d04502ce98d2e19d6333902e9c40827c` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 核验留痕

- 测试结果（Linux offscreen，本批提交后复跑）：E4 定向 180 passed（原服务层 166 + 装配接缝 14）；E1/E2/E3 + D 批次回归 570 passed / 2 skipped（2 skipped 为 Windows 目录同步缺口专用路径，平台分支）；A25 UI 25 passed；全量 2430 passed / 17 skipped / 0 failed（17 skipped 均为平台分支 Windows-only / Linux-only 用例）。
- 默认路径 `paths.temp/vault-migration-backup` 与显式 `backup_dir` 统一经 PathGuard 归一解析，仅允许隔离临时目录内部子目录；默认目录已存在且指向 temp 外部的链接 / junction / 重解析点同样 fail-closed；失败路径不建目录、不写文件、不挂载。数据库实例一致性校验保持不变。
- 装配不解锁 Vault、不执行迁移；生产装配链未挂本接缝，未解除生产写门禁。
- 未接真实云端、未使用真实凭据、未执行任何上传 / 下载 / 删除 / 覆盖 / 迁移 / 清理；缤纷 S3 继续暂停，既有对象未触碰；小蓝 Cloudreve/WebDAV 维持隔离；未启动 F/G；未混入 D-WIN 批次；未重开 E1/E2/E3。
- 挂账真实联调：真实 Cloudreve v4 / S3 链路、真实凭据与轮换、正式库 plain 凭据受控迁移（须隔离演练通过后单独批准）、Windows 本机实测（含 junction / 重解析点实机覆盖）、旧版 crypto.py 密文兼容性继续挂账。
- 本批装配接缝收口结论仍待 ChatGPT 独立源码复核，复核通过前不宣布 E4 生产可用，不进入 F 集成发布。
