# NCM2.0 E4 凭据 Vault 与清洗闭环 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `494f4c4aec4d4764b784b0bdf0ff0bfa54d96028`（E3 关闭；E1/E2/E3 已关闭）。
- 本批提交：`f69e0f049bdd343511c7aca932fc502ff1fdd890`（短 SHA `f69e0f0`；main，已 push）。本批链路：`3d331cf` 收口台账 → `3ad0af1` 本 Raw 记录 → `f69e0f0` 台账回归口径更正；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 本轮性质：E4 服务层在主线由历史批次（D7/C2–C5）先期落地，本轮为只读主线收口核对，未新增、未改写源码与测试；本批纳入提交的新文件仅收口台账 result.txt。下列源码文件为沿用历史提交链、在当前 HEAD `f69e0f0` 下核验 Raw 一致性。
- 核验口径：按 HEAD `f69e0f0` 下载 Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / 字节数 / SHA256 / Git blob SHA）；中文路径按 RFC 3986 百分号编码请求；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验，仅确认工作区干净。
- 结论：11 个纳入核验文件 Raw 均 HTTP 200，字节数、SHA256、Git blob SHA 一致；`BAD 0`。

## 源码 / 台账文件（提交 `f69e0f0`）

| 文件（项目内相对路径） | HTTP | 字节 | SHA256 | Git blob SHA | 比对 |
|---|---|---|---|---|---|
| `src/ncm2/core/crypto.py` | 200 | 10345 | `e7080dd25c0bc02da55fba60b96bffd5bd9b41dcc5d440d99c807c62dbfd17bd` | `9bab8de39cafce0903618f6f3e04cbff62fc997f` | OK |
| `src/ncm2/security/vault.py` | 200 | 16132 | `617a9cdc0c6a0b423359da0ac2d102cb63d42d238620491380b0b937c251c359` | `d97df121a5bb9fe8cf2c79b2d895037ddcf828a4` | OK |
| `src/ncm2/security/vault_migration.py` | 200 | 14130 | `65340ccbed216b3c988c4ccd0f92ef188feee50349fc7bd2878ae93bcf885817` | `e0b27afb57ce8f91f717e504a9797631bcf48098` | OK |
| `src/ncm2/security/redact_ext.py` | 200 | 6559 | `df5ffb2c3ad7ffe052d22ff2ba8f4b593085abbfaeb81852a22ee9b4dc82c213` | `17b07543af6de048656f6583be56df503b2175ff` | OK |
| `src/ncm2/cloud/credentials.py` | 200 | 2997 | `de9e6c1a6dbad08212f2feaa57e51cfac61722b8351c9c02176aa88e5ebc83f0` | `cb40b38100fab25d67ef5a403c8d21298c6e51ef` | OK |
| `src/ncm2/library/identity.py` | 200 | 8598 | `0681af7685de1e266a8ab9843e6834276116b39a80646fe961c57cdfaffeac57` | `5329def52b0ca1e04f83a3073d895fd0efa0c256` | OK |
| `src/ncm2/library/clean_service.py` | 200 | 27750 | `cce2c6906cfdad6a94b56dd22901511914f90d8871a78e8b8886718f34e6c5eb` | `67464cfdb7240592568cf168db84aac20c45e88a` | OK |
| `src/ncm2/library/review_service.py` | 200 | 12495 | `143bff2a96247b90ce65d7529c634eb7612317bb7fd5ffcd3b4edeed8a5ffd8c` | `6783cdc75e47b2efba90efce1f88c1ad4e051e84` | OK |
| `src/ncm2/library/ad_clean_service.py` | 200 | 46553 | `c384e658e8f3e9a4adf7377aa1220206f8e7585701c9e18991e48c8dc6366568` | `1210857f120c1007d0f462e975ec5a63d1035a26` | OK |
| `src/ncm2/ui/pages/ad_clean_page.py` | 200 | 28057 | `eae166d0cfacc3e0f4ff05d0105605ea8c492acd079ff6d7c855e92f642a54c9` | `a2955141b6fd03d5719273bba0a0143c56303470` | OK |
| `docs/stage2d-impl_NCM2-E4_凭据与清洗闭环_主线收口核对_result.txt` | 200 | 16432 | `eb7c9c1416deb4f98e6a49f23c8b5307f9a068136157f202bb3231a9a7ceab6c` | `2a9eef6ce5ebcc24aed77b4db6f4380b72bcfef0` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 沿用历史提交链（E4 服务层，本轮未改动，供追溯）

- `ccd70f3ff37abb135bd09b2f77aeade5a0a16f75` E4 初版
- `5501877f1ef97188998f59dd5c77606aa7ea310a` E4-R1
- `3edeac524bb59bb958cf3bc1e191a61b0d1ea01d` E4-R1.1
- `60e7555b897e2a4e33b4e53bd9d6949a5fd9b6fc` E4-R1.2
- `c02ad4f18da27158a5fce669920c2d028c97d00f` E4-R1.3

## 核验留痕

- 测试结果（Linux offscreen，当前 HEAD 基线复跑，本轮未改源码/测试）：E4 定向 166 passed；E1/E2/E3 + D 批次回归 570 passed / 2 skipped（2 skipped 为 Windows 目录同步缺口专用路径，平台分支）；A25 UI 25 passed；全量 2416 passed / 17 skipped / 0 failed（17 skipped 均为平台分支 Windows-only / Linux-only 用例，非 E4 业务未覆盖）。
- 本批为隔离 Mock 复核收口；隔离测试通过不代表真实后端验收完成。
- 未接真实云端、未使用真实凭据、未执行任何上传 / 下载 / 删除 / 覆盖 / 迁移 / 清理；缤纷 S3 继续暂停，既有对象未触碰；小蓝 Cloudreve/WebDAV 维持现有隔离策略；未解除生产写门禁；未启动 F/G；未混入 D-WIN 1C-R1；未重开 E1/E2/E3。
- 挂账真实联调：真实 Cloudreve v4 / S3 链路、真实凭据与真实轮换、正式库 plain 凭据受控迁移（须隔离演练通过后单独批准）、Windows 本机实测、旧版 crypto.py 密文兼容性、规则误判回流 / 词典增删 / 导入导出 / 测试实验室（C1 遗留）继续挂账。
- 本轮收口结论仍待 ChatGPT 独立源码复核，复核通过前不宣布 E4 生产可用，不进入 F 集成发布。
