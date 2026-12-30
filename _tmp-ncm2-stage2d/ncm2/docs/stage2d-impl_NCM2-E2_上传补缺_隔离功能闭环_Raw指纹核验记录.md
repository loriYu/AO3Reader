# NCM2.0 E2 上传补缺 · 隔离功能闭环 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `e335f12c9275885a433f4b7305549b22b8edca3b`（E2 只读定位盘点 Raw 留证提交）。
- 本批功能提交：`a89ea628e64f914c9da074ead401a044e77a33bb`（main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 核验口径：按提交后 main 分支下载 Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求；请求带 `Cache-Control: no-cache`。本记录自身 blob 不回填核验，仅确认 200 可达与工作区干净。
- 结论：13 个纳入核验文件 Raw 均 HTTP 200，字节数与 SHA256 一致；`BAD 0`。

## 台账与源码 / 测试文件（提交 `a89ea62`）

| 文件（项目内相对路径） | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/cloud/__init__.py` | 200 | 4429 | 4429 | 4429 | `091bd3b4132e` | OK |
| `src/ncm2/cloud/upload_model.py` | 200 | 9605 | 9605 | 9605 | `1e281e5c04a7` | OK |
| `src/ncm2/cloud/upload_service.py` | 200 | 38353 | 38353 | 38353 | `9d3d96be76c3` | OK |
| `src/ncm2/cloud/local_reader.py` | 200 | 2026 | 2026 | 2026 | `19339953df97` | OK |
| `src/ncm2/cloud/upload_handler.py` | 200 | 3270 | 3270 | 3270 | `0c6fa6a476d8` | OK |
| `src/ncm2/context.py` | 200 | 26018 | 26018 | 26018 | `0d6c12672173` | OK |
| `src/ncm2/library/orm.py` | 200 | 54901 | 54901 | 54901 | `ded513e10115` | OK |
| `src/ncm2/security/confirm_service.py` | 200 | 17956 | 17956 | 17956 | `aac84de40135` | OK |
| `src/ncm2/ui/app.py` | 200 | 16404 | 16404 | 16404 | `1f3228b51ae6` | OK |
| `tests/test_d7_e2_upload_service.py` | 200 | 38553 | 38553 | 38553 | `16aada1a8900` | OK |
| `tests/test_d7_e2_r2_overwrite_scheduler.py` | 200 | 18390 | 18390 | 18390 | `bd33a1c75029` | OK |
| `docs/stage2d-impl_NCM2-E2_上传补缺_隔离功能闭环.md` | 200 | 15488 | 15488 | 15488 | `58c1c3eb88d1` | OK |
| `docs/stage2d-impl_NCM2-E2_上传补缺_隔离功能闭环_记录.txt` | 200 | 6710 | 6710 | 6710 | `1a8cde3437a5` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 核验留痕

- 测试结果：E2 定向 42 passed / 0 failed；相关回归 560 passed / 2 skipped / 0 failed；全量 2395 passed / 4 skipped / 0 failed（4 skipped 为既有 Windows 专用用例）。
- 本批为隔离内存替身闭环；隔离测试通过不代表真实后端验收完成。
- 未接真实云端、未使用真实凭据、未执行任何上传 / 覆盖 / 删除 / 迁移 / 清理；缤纷 S3 继续暂停；小蓝 S4 暂停守卫保持生效；未解除生产写门禁；未启动 E3/E4。
- 挂账真实联调：真实 Cloudreve v4 / WebDAV / S3 上传协议、SigV4、分片 / 断点续传、真实 Vault 解锁与凭据解析、真实网络错误分类、真实远端哈希能力、平台实机验收继续挂账。
