# NCM2.0 E1 云端只读适配落地 · R3 凭据与协议边界修正 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `a9e884a57a13a7242861b15ce6045397ece1f2b5`（E1 R2 Raw 指纹核验记录提交）。
- 本批功能提交：`79f43644ffd9dbba337f8520d0032d87bc0fb780`（main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 核验口径：按提交后 main 分支下载 Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求；请求带 `Cache-Control: no-cache`。本记录自身 blob 不回填核验，仅确认 200 可达与工作区干净。
- 结论：6 个纳入核验文件 Raw 均 HTTP 200，字节数与 SHA256 一致；`ALL OK: True`，BAD 0。

## 台账与源码 / 测试文件（提交 `79f4364`）

| 文件（项目内相对路径） | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/cloud/base.py` | 200 | 8155 | 8155 | 8155 | `affcf972a22e` | OK |
| `src/ncm2/cloud/config_source.py` | 200 | 6639 | 6639 | 6639 | `8ed4f27b36fd` | OK |
| `src/ncm2/cloud/http_transport.py` | 200 | 6910 | 6910 | 6910 | `12e9e773193f` | OK |
| `tests/test_d7_e1_r3_credential_scheme.py` | 200 | 10309 | 10309 | 10309 | `a41eebdf0950` | OK |
| `docs/stage2d-impl_NCM2-E1_云端只读适配落地_R3凭据与协议边界修正.md` | 200 | 6520 | 6520 | 6520 | `756ab3095a13` | OK |
| `docs/stage2d-impl_NCM2-E1_云端只读适配落地_R3凭据与协议边界修正_记录.txt` | 200 | 3858 | 3858 | 3858 | `13a7dd0a8b8f` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 核验留痕

- 测试结果：E1 定向 67 passed / 0 failed；相关回归 379 passed / 0 skipped / 0 failed；全量 2363 passed / 4 skipped / 0 failed（4 skipped 为既有 Windows 专用用例）。
- 本批为隔离 HTTP / 单元反例修正；既有 mock 回归保留通过。隔离 HTTP 测试通过不代表真实后端验收完成。
- 未接真实云端、未接触 N1 正式库、正式资料目录或真实备份；缤纷 S3 继续暂停；小蓝 S4 暂停守卫保持生效；未解除生产写门禁；未启动 E2/E3/E4。
- 挂账真实联调：S3 SigV4 签名、真实 Cloudreve 端点 / 字段 / 鉴权头、真实 Vault 解锁凭据、真实网络连通验收；Windows DPAPI / Linux Secret Service / macOS Keychain / D-WIN 实机验收继续挂账。
