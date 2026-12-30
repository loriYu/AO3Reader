# NCM2.0 E4-R1 迁移服务装配接缝 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `eb665c5558897c0b3ed02530987a7e4132271e07`（E4 主线收口核对已关闭）。
- 本批功能提交：`fe2d927ec6765297e4da85100752c5e99e0bf970`（短 SHA `fe2d927`；main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 本轮范围：仅补齐 VaultMigrationService 的 context 槽位与 attach 装配方法；未改已通过的 Vault、A06/A07、A25 业务逻辑与既有测试。
- 核验口径：按 HEAD `fe2d927` 下载 Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / 字节数 / SHA256 / Git blob SHA）；中文路径按 RFC 3986 百分号编码请求；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验，仅确认工作区干净。
- 结论：3 个纳入核验文件 Raw 均 HTTP 200，字节数、SHA256、Git blob SHA 一致；`BAD 0`。

## 源码 / 测试 / 台账文件（提交 `fe2d927`）

| 文件（项目内相对路径） | HTTP | 字节 | SHA256 | Git blob SHA | 比对 |
|---|---|---|---|---|---|
| `src/ncm2/context.py` | 200 | 31071 | `85ae0e712f23ab791edf580116b867997a6a724688758d60669cc995b62ef8a1` | `4fc0376d524a04a0ddc2490b5e7fd222eb1b409e` | OK |
| `tests/test_d7_e4r1_vault_migration_assembly.py` | 200 | 5263 | `c710c0dde82b598028172cf4be1d515ca6ea8ee99d8a5d2f74281a759a4fd279` | `63456773ada88367dcb2fc07c57e1370820b7e44` | OK |
| `docs/stage2d-impl_NCM2-E4R1_迁移服务装配接缝_result.txt` | 200 | 5381 | `c2568faf15bb9174aa82982abcb586ffbc467983b7d64a29dc7a05db088ed7ed` | `ad01b0730e8317eca78f8c55c57a955f9742034a` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 核验留痕

- 测试结果（Linux offscreen，本批提交后复跑）：E4 定向 173 passed（原服务层 166 + 新增装配 7）；E1/E2/E3 + D 批次回归 570 passed / 2 skipped（2 skipped 为 Windows 目录同步缺口专用路径，平台分支）；A25 UI 25 passed；全量 2423 passed / 17 skipped / 0 failed（17 skipped 均为平台分支 Windows-only / Linux-only 用例）。
- 装配接缝复用既有 VaultService 与隔离数据库；缺数据库 / 缺 Vault 即在装配期 fail-closed；装配不解锁 Vault、不执行迁移；生产装配链未挂本接缝，未解除生产写门禁。
- 未接真实云端、未使用真实凭据、未执行任何上传 / 下载 / 删除 / 覆盖 / 迁移 / 清理；缤纷 S3 继续暂停，既有对象未触碰；小蓝 Cloudreve/WebDAV 维持隔离；未启动 F/G；未混入 D-WIN 批次；未重开 E1/E2/E3。
- 挂账真实联调：真实 Cloudreve v4 / S3 链路、真实凭据与轮换、正式库 plain 凭据受控迁移（须隔离演练通过后单独批准）、Windows 本机实测、旧版 crypto.py 密文兼容性继续挂账。
- 本批装配接缝收口结论仍待 ChatGPT 独立源码复核，复核通过前不宣布 E4 生产可用，不进入 F 集成发布。
