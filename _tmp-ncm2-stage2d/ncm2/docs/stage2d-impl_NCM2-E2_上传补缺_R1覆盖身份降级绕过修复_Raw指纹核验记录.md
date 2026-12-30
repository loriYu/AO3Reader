# NCM2.0 E2 上传补缺 · R1 覆盖身份降级绕过修复 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `390db232dbb1824708eedeb9a11b00e0c7db3280`（E2 隔离闭环 Raw 留证提交）；基线功能提交 `a89ea628e64f914c9da074ead401a044e77a33bb`。
- 本批功能提交：`44215a80166f779882a311a834ec1eb40301519f`（main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 核验口径：按提交后 main 分支下载 Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求；请求带 `Cache-Control: no-cache`。本记录自身 blob 不回填核验，仅确认 200 可达与工作区干净。
- 结论：4 个纳入核验文件 Raw 均 HTTP 200，字节数与 SHA256 一致；`BAD 0`。

## 台账与源码 / 测试文件（提交 `44215a8`）

| 文件（项目内相对路径） | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/cloud/upload_service.py` | 200 | 39603 | 39603 | 39603 | `b5e9b0844662` | OK |
| `tests/test_d7_e2_r2_overwrite_scheduler.py` | 200 | 23867 | 23867 | 23867 | `4092baf02cbf` | OK |
| `docs/stage2d-impl_NCM2-E2_上传补缺_R1覆盖身份降级绕过修复.md` | 200 | 7476 | 7476 | 7476 | `6bac88398d4d` | OK |
| `docs/stage2d-impl_NCM2-E2_上传补缺_R1覆盖身份降级绕过修复_记录.txt` | 200 | 4489 | 4489 | 4489 | `3adb5820b759` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 核验留痕

- 测试结果：E2 定向 47 passed / 0 failed；相关回归 565 passed / 2 skipped / 0 failed；全量 2400 passed / 4 skipped / 0 failed（4 skipped 为既有 Windows 专用用例）。
- 本批为隔离内存替身反例修正；隔离测试通过不代表真实后端验收完成；Linux 隔离测试不代替 Windows / NTFS 实机验收。
- 未接真实云端、未使用真实凭据、未执行任何上传 / 覆盖 / 删除 / 迁移 / 清理；缤纷 S3 继续暂停；小蓝 S4 暂停守卫保持生效；未解除生产写门禁；未启动 E3/E4。
- 挂账真实联调：真实 Cloudreve v4 / WebDAV / S3 上传协议、SigV4、分片 / 断点续传、真实 Vault 与凭据解析、真实网络错误分类、平台实机验收继续挂账。
