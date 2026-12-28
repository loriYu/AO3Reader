# B2-a 任务中心动作闭环 + B2-b 资料多选 · Raw 指纹核验记录

- 核验提交：`eb06fae6af8e11da09aca11e85b6f662ae0ec76d`（已 push `origin/main`）。
- 核验环境：vm Linux（Python 3.12.11，pytest 9.2.0，SQLAlchemy 2.1.9）；网络直连 `raw.githubusercontent.com`。
- 核验方法：按固定提交下载 Raw；记录 HTTP 状态码、`Content-Length`、实际下载字节；下载内容与 `git show <sha>:<文件>` 的 Git blob 逐字节比对并计算 SHA-256（表内取前 12 位指纹）；不一致项单独报告，不改写预期值。
- Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/eb06fae6af8e11da09aca11e85b6f662ae0ec76d/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码。

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 SHA-256(前12) | Git blob SHA-256(前12) | 下载 == Git blob |
|---|------|------|-----------------|----------|---------------|--------------------|------------------------|------------------|
| 1 | src/ncm2/db/database.py | 200 | 7589 | 7589 | 7589 | 00ef4cbaeb7a | 00ef4cbaeb7a | 一致 |
| 2 | src/ncm2/library/models.py | 200 | 21007 | 21007 | 21007 | a19ecfa25a74 | a19ecfa25a74 | 一致 |
| 3 | src/ncm2/library/tasks_reader.py | 200 | 3109 | 3109 | 3109 | 7d1081327cb1 | 7d1081327cb1 | 一致 |
| 4 | src/ncm2/tasks/__init__.py | 200 | 2303 | 2303 | 2303 | 5de7146541a6 | 5de7146541a6 | 一致 |
| 5 | src/ncm2/tasks/action_service.py | 200 | 11300 | 11300 | 11300 | f6ffec361212 | f6ffec361212 | 一致 |
| 6 | src/ncm2/tasks/models.py | 200 | 4674 | 4674 | 4674 | 5ce0e19a912f | 5ce0e19a912f | 一致 |
| 7 | src/ncm2/tasks/repository.py | 200 | 19878 | 19878 | 19878 | cfb5ad5cdfc0 | cfb5ad5cdfc0 | 一致 |
| 8 | src/ncm2/tasks/scheduler.py | 200 | 11642 | 11642 | 11642 | 084ca6228640 | 084ca6228640 | 一致 |
| 9 | src/ncm2/ui/main_window.py | 200 | 23948 | 23948 | 23948 | df48f2dfd4b3 | df48f2dfd4b3 | 一致 |
| 10 | src/ncm2/ui/pages/library_page.py | 200 | 26275 | 26275 | 26275 | 35475f89f3dc | 35475f89f3dc | 一致 |
| 11 | src/ncm2/ui/pages/tasks_page.py | 200 | 12290 | 12290 | 12290 | 5353de85a8f7 | 5353de85a8f7 | 一致 |
| 12 | src/ncm2/ui/trial_app.py | 200 | 7601 | 7601 | 7601 | 78dcd91221bd | 78dcd91221bd | 一致 |
| 13 | tests/test_b2_library_multiselect.py | 200 | 2885 | 2885 | 2885 | b2ab31303ac2 | b2ab31303ac2 | 一致 |
| 14 | tests/test_b2_task_action.py | 200 | 5646 | 5646 | 5646 | c395a87d1b18 | c395a87d1b18 | 一致 |
| 15 | tests/test_schema_migration.py | 200 | 20105 | 20105 | 20105 | 40122e50128a | 40122e50128a | 一致 |

## 结论

- 15 个文件：HTTP 200，`Content-Length` 与实际下载字节、Git blob 字节三者一致；下载 SHA-256 与 Git blob SHA-256 一致；逐字节一致。
- 本记录自身 blob 指纹按口径不回填本记录；记录文件随文档提交后由复核流程另行核验。
