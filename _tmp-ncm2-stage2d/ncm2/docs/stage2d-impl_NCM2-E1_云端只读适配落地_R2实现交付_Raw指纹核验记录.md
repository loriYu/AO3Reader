# NCM2.0 E1 云端只读适配落地 · R2 实现交付 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `6060e34f34dfef857e38771c29416f7ebe6cbe6e`（E1 只读定位盘点 Raw 留证提交）。
- 本批功能提交：`cde1b24a70d5dce6a87fe5f14c1880b811033bae`（main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 核验口径：按提交后 main 分支下载 Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求；请求带 `Cache-Control: no-cache`。本记录自身 blob 不回填核验，仅确认 200 可达与工作区干净。
- 结论：10 个纳入核验文件 Raw 均 HTTP 200，字节数与 SHA256 一致；`ALL OK: True`，BAD 0。

## 台账与源码 / 测试文件（提交 `cde1b24`）

| 文件（项目内相对路径） | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/cloud/__init__.py` | 200 | 4215 | 4215 | 4215 | `fb7ea2dc18ff` | OK |
| `src/ncm2/cloud/base.py` | 200 | 7522 | 7522 | 7522 | `329add70b4f7` | OK |
| `src/ncm2/cloud/read_service.py` | 200 | 6579 | 6579 | 6579 | `05e7a6764206` | OK |
| `src/ncm2/context.py` | 200 | 25567 | 25567 | 25567 | `187d623d1443` | OK |
| `src/ncm2/cloud/config_source.py` | 200 | 6324 | 6324 | 6324 | `2e3ae913f9ef` | OK |
| `src/ncm2/cloud/credentials.py` | 200 | 2997 | 2997 | 2997 | `de9e6c1a6dba` | OK |
| `src/ncm2/cloud/http_transport.py` | 200 | 5271 | 5271 | 5271 | `0121be1350f1` | OK |
| `tests/test_d7_e1_r2_http_readonly.py` | 200 | 15587 | 15587 | 15587 | `dfd23af99192` | OK |
| `docs/stage2d-impl_NCM2-E1_云端只读适配落地_R2实现交付.md` | 200 | 13512 | 13512 | 13512 | `746d42b18426` | OK |
| `docs/stage2d-impl_NCM2-E1_云端只读适配落地_R2实现交付_记录.txt` | 200 | 4091 | 4091 | 4091 | `b45ce576b5a7` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 核验留痕

- 测试结果：E1 定向 53 passed / 0 failed；相关回归 365 passed / 0 skipped / 0 failed；全量 2349 passed / 4 skipped / 0 failed（4 skipped 为既有 Windows 专用用例）。
- 本批为隔离 HTTP 链路落地；既有 mock 回归保留通过。隔离 HTTP 测试通过不代表真实后端验收完成。
- 未接真实云端、未接触 N1 正式库、正式资料目录或真实备份；缤纷 S3 继续暂停；小蓝 S4 暂停守卫保持生效；未解除生产写门禁；未启动 E2/E3/E4。
- 挂账真实联调：S3 SigV4 签名、真实 Cloudreve 端点 / 字段 / 鉴权头、真实 Vault 解锁凭据、真实网络连通验收；Windows DPAPI / Linux Secret Service / macOS Keychain / D-WIN 实机验收继续挂账。
