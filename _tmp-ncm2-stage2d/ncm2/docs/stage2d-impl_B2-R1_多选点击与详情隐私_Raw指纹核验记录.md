# B2-R1 多选点击冲突 + 任务详情隐私脱敏 · Raw 指纹核验记录

- 核验提交：`0119c4840ef9109b854c55d6eb004b15480eff5b`（已 push `origin/main`）。
- 核验环境：vm Linux（Python 3.12.11，pytest 9.2.0，SQLAlchemy 2.1.9）；网络直连 `raw.githubusercontent.com`。
- 核验方法：按固定提交下载 Raw；记录 HTTP 状态码、`Content-Length`、实际下载字节；下载内容与 `git show <sha>:<文件>` 的 Git blob 逐字节比对并计算 SHA-256（表内取前 12 位指纹）；不一致项单独报告，不改写预期值。
- Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/0119c4840ef9109b854c55d6eb004b15480eff5b/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码。

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 SHA-256(前12) | Git blob SHA-256(前12) | 下载 == Git blob |
|---|------|------|-----------------|----------|---------------|--------------------|------------------------|------------------|
| 1 | src/ncm2/tasks/action_service.py | 200 | 11948 | 11948 | 11948 | 9014ce32985d | 9014ce32985d | 一致 |
| 2 | src/ncm2/ui/pages/library_page.py | 200 | 26583 | 26583 | 26583 | 0d9926f8ebbf | 0d9926f8ebbf | 一致 |
| 3 | src/ncm2/ui/pages/tasks_page.py | 200 | 14158 | 14158 | 14158 | 5b44789ffa40 | 5b44789ffa40 | 一致 |
| 4 | tests/test_b2_library_multiselect.py | 200 | 4867 | 4867 | 4867 | 040386f8b709 | 040386f8b709 | 一致 |
| 5 | tests/test_b2_r1_detail_privacy.py | 200 | 4401 | 4401 | 4401 | e142043521a5 | e142043521a5 | 一致 |

## 结论

- 5 个文件：HTTP 200，`Content-Length` 与实际下载字节、Git blob 字节三者一致；下载 SHA-256 与 Git blob SHA-256 一致；逐字节一致。
- 本记录自身 blob 指纹按口径不回填本记录；记录文件随文档提交后由复核流程另行核验。
