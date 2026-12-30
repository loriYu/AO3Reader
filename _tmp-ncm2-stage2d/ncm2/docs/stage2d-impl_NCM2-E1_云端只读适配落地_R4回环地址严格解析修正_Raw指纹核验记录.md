# NCM2.0 E1 云端只读适配落地 · R4 回环地址严格解析修正 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `58c09cb088e66cf8aa6a9fdcc6d6b402c5ee53fb`（E1 R3 Raw 指纹核验记录提交）。
- 本批功能提交：`905247abd20696973d550088126b30df910c9b14`（main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 核验口径：按提交后 main 分支下载 Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求；请求带 `Cache-Control: no-cache`。本记录自身 blob 不回填核验，仅确认 200 可达与工作区干净。
- 结论：4 个纳入核验文件 Raw 均 HTTP 200，字节数与 SHA256 一致；`ALL OK: True`，BAD 0。

## 台账与源码 / 测试文件（提交 `905247a`）

| 文件（项目内相对路径） | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/cloud/base.py` | 200 | 8769 | 8769 | 8769 | `9699650324c0` | OK |
| `tests/test_d7_e1_r4_loopback_host.py` | 200 | 2941 | 2941 | 2941 | `bcc0d12c402e` | OK |
| `docs/stage2d-impl_NCM2-E1_云端只读适配落地_R4回环地址严格解析修正.md` | 200 | 4164 | 4164 | 4164 | `5e7340158b79` | OK |
| `docs/stage2d-impl_NCM2-E1_云端只读适配落地_R4回环地址严格解析修正_记录.txt` | 200 | 4024 | 4024 | 4024 | `e0ea33ad73fd` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 核验留痕

- 测试结果：E1 定向 87 passed / 0 failed；相关回归 399 passed / 0 skipped / 0 failed；全量 2383 passed / 4 skipped / 0 failed（4 skipped 为既有 Windows 专用用例）。
- 本批为隔离单元反例修正；R3 的 14 个反例测试保留通过。隔离测试通过不代表真实后端验收完成。
- 未接真实云端、未使用真实凭据、未执行任何写操作；缤纷 S3 继续暂停；小蓝 S4 暂停守卫保持生效；未解除生产写门禁；未启动 E2/E3/E4。
- 挂账真实联调：S3 SigV4 签名、真实 Cloudreve 端点 / 字段 / 鉴权头、真实 Vault 解锁凭据、真实网络连通验收；Windows DPAPI / Linux Secret Service / macOS Keychain / D-WIN 实机验收继续挂账。
