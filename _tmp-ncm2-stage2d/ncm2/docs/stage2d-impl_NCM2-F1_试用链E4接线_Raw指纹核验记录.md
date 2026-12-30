# NCM2.0 F-1 隔离试用链 E4 服务接线 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `1aa30e698a3011621aa89894e72529daaa171958`（E4-R1.2 已关闭；E1/E2/E3/E4 经独立复核关闭）。
- 本批功能提交：`eaea7d9683c97967cabdc415728de7e223c6e119`（短 SHA `eaea7d9`；main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 本轮范围：E4 已验收服务（Vault / 迁移演练编排 / 本地清洗 / 人工复核）经既有 context 接缝接入隔离试用链 `build_trial_application`；生产装配链 `ui/app.py` 未改动；未改 E4 服务层业务逻辑与既有测试。
- 核验口径：按 HEAD `eaea7d9` 下载 Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / 字节数 / SHA256 / Git blob SHA）；中文路径按 RFC 3986 百分号编码请求；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验，仅确认工作区干净。
- 结论：3 个纳入核验文件 Raw 均 HTTP 200，字节数、SHA256、Git blob SHA 一致；`BAD 0`。

## 源码 / 测试 / 台账文件（提交 `eaea7d9`）

| 文件（项目内相对路径） | HTTP | 字节 | SHA256 | Git blob SHA | 比对 |
|---|---|---|---|---|---|
| `src/ncm2/ui/trial_app.py` | 200 | 8230 | `36be3b88eb35dc33592602f5086bb5d1741972154ae1a62a1a06dd651697007a` | `87b185a8843bca87073ea85b2626aa25f32d9a09` | OK |
| `tests/test_d7_f_trial_e4_assembly.py` | 200 | 5038 | `7f87b881689a734eb936de60df1f045abc7de81405e772fdc2efc02562866aaf` | `40ca6745f51782af9d9e448ba539d04eb1134254` | OK |
| `docs/stage2d-impl_NCM2-F1_试用链E4接线_result.txt` | 200 | 5853 | `3835f27cac60271bbebd0739dadf405963f8bd0ad9b984de44ecbdc86cfc6554` | `3436d0d94f0ac1349c36f49dec8ec18390e0e6bb` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 核验留痕

- 测试结果（Linux offscreen，本批提交后复跑）：E4 定向 153 passed；A25 广告清洗 UI 27 passed；本批新 F 装配验证 6 passed；E/E2/E3 定向 179 passed；D5/D6/D7 批次回归 241 passed / 2 skipped；全量 2436 passed / 17 skipped / 0 failed（17 skipped 均为平台分支 Windows-only / Linux-only 用例）。
- 试用链装配后 Vault / 迁移 / 清洗 / 复核四槽位就位；迁移复用同一 Vault 实例与同一隔离库；清洗 / 复核复用既有审计；Vault 保持未解锁，未解锁取用凭据 fail-closed；装配阶段不留迁移备份；试用链 context 不挂云端读 / 写编排。
- 生产装配链 `ui/app.py` 未出现在 diff，未调整生产 resolver 顺序，未解除生产写门禁。
- 未接真实云端、未使用真实凭据、未执行任何上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账修复 / 清理；缤纷 S3 继续暂停，既有对象未触碰；小蓝 Cloudreve/WebDAV 维持隔离；未启动 F/G 后续发布回滚验收；未混入 D-WIN 批次；未重开 E1/E2/E3/E4。
- 挂账真实联调：真实 Cloudreve v4 / S3 链路、真实凭据与轮换、正式库 plain 凭据受控迁移（须隔离演练通过后单独批准）、Windows 本机实测（含 junction / 重解析点实机覆盖）、旧版 crypto.py 密文兼容性、后台定时 / 监控目录 / 拆分子任务入口、跨进程线性化继续挂账。
- 本批试用链接线收口结论仍待 ChatGPT 独立源码复核；复核通过前不宣布 NCM 2.0 生产可用，不进入 F 发布与回滚验收后续项。
