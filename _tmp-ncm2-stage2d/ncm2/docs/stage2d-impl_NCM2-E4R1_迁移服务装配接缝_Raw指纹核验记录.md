# NCM2.0 E4-R1.1 迁移服务装配接缝 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `fe2d927ec6765297e4da85100752c5e99e0bf970`（E4-R1 装配接缝首版；E1/E2/E3 已关闭）。
- 本批功能提交：`de6d167380ef812bbacce630ab2b9da10f7886a3`（短 SHA `de6d167`；main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 本轮范围：仅修复装配接缝两个复核问题——备份目录隔离边界校验、数据库实例一致性校验；未改 Vault、VaultMigrationService、A06/A07、A25 业务逻辑与既有测试。
- 核验口径：按 HEAD `de6d167` 下载 Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / 字节数 / SHA256 / Git blob SHA）；中文路径按 RFC 3986 百分号编码请求；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验，仅确认工作区干净。
- 结论：3 个纳入核验文件 Raw 均 HTTP 200，字节数、SHA256、Git blob SHA 一致；`BAD 0`。

## 源码 / 测试 / 台账文件（提交 `de6d167`）

| 文件（项目内相对路径） | HTTP | 字节 | SHA256 | Git blob SHA | 比对 |
|---|---|---|---|---|---|
| `src/ncm2/context.py` | 200 | 32820 | `b590ffa76b985335a5d99261699ca4c3861d1dc0a47d1fa3bf53f93c9c4660eb` | `14957ec6c7db58fac118c24324a1667b2f5ca229` | OK |
| `tests/test_d7_e4r1_vault_migration_assembly.py` | 200 | 8827 | `45ee9f689c3fb4cac4daa35da32254b95621103db262c2622804e9999620bd39` | `9f10fd0e6af2229df0d66f3298be3ac29575dd46` | OK |
| `docs/stage2d-impl_NCM2-E4R1_迁移服务装配接缝_result.txt` | 200 | 5872 | `6ecc09d0679644d49bc2937c0d3a12e9867dd6a28b3f9340fac62d840354df61` | `311c29fb825af686d1790bd7fef82afb2fbb0cbd` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 核验留痕

- 测试结果（Linux offscreen，本批提交后复跑）：E4 定向 179 passed（原服务层 166 + 装配接缝 13）；E1/E2/E3 + D 批次回归 570 passed / 2 skipped（2 skipped 为 Windows 目录同步缺口专用路径，平台分支）；A25 UI 25 passed；全量 2429 passed / 17 skipped / 0 failed（17 skipped 均为平台分支 Windows-only / Linux-only 用例）。
- 备份目录经 PathGuard 归一解析，仅允许隔离临时目录内部子目录；拒绝 temp 本身 / 外部 / 父目录穿越 / 符号链接逃逸，失败路径不建目录、不写文件、不挂载。迁移所用库必须与既有 Vault 库及 context db_session 为同一实例；缺库 / 不一致 / Vault 缺失即在装配期 fail-closed，不留部分装配状态。
- 装配不解锁 Vault、不执行迁移；生产装配链未挂本接缝，未解除生产写门禁。
- 未接真实云端、未使用真实凭据、未执行任何上传 / 下载 / 删除 / 覆盖 / 迁移 / 清理；缤纷 S3 继续暂停，既有对象未触碰；小蓝 Cloudreve/WebDAV 维持隔离；未启动 F/G；未混入 D-WIN 批次；未重开 E1/E2/E3。
- 挂账真实联调：真实 Cloudreve v4 / S3 链路、真实凭据与轮换、正式库 plain 凭据受控迁移（须隔离演练通过后单独批准）、Windows 本机实测、旧版 crypto.py 密文兼容性继续挂账。
- 本批装配接缝收口结论仍待 ChatGPT 独立源码复核，复核通过前不宣布 E4 生产可用，不进入 F 集成发布。
