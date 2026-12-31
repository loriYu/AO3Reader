# NCM2.0 F-5b · Raw 指纹核验记录

> 功能提交：`87d059697a520293df94aceb0b0051fd59a2800f`（F-5b 绕过路径测试验收对照 + 测试记录；源码/测试零改动）。
> 开工基线：`ef6874ab670e4d317e35ef1d27287975863697ff`（= origin/main，F-5a R1.2 留证提交）。
> 核验环境：vm Linux；urllib + `Cache-Control: no-cache`；Raw 前缀 `https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/<完整相对路径>`；路径前缀 `_tmp-ncm2-stage2d/ncm2/`，中文路径按 RFC3986 百分号编码。
> 口径：本轮仅新增两份台账，核验这两份 Raw 指纹；既有源码/测试本轮未改动，列当前 HEAD blob SHA 作证据索引，不重复下载核验；本留证 md 自身 blob 不回填本记录。

## 一、本轮新增台账核验（HTTP / 字节 / 行数 / SHA256 / Git blob SHA）

| 文件（完整相对路径） | HTTP | 字节 | 行数 | SHA256 | Git blob SHA | Raw 匹配 |
| --- | --- | --- | --- | --- | --- | --- |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-F-5b_绕过路径测试_验收对照.md` | 200 | 13522 | 115 | `b34690c41c530e63cd48bd9868e3dc681f646639caced1c05deb034c8336c264` | `26a21f8ce986997bf7823a90c377b81a87b21bf8` | True |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-F-5b_绕过路径测试_测试记录.txt` | 200 | 4617 | 77 | `09918e32071bf15bfc08600f704c42befe57dba32edbcd85a343daf72aed01f4` | `33d05f0cf87190b5937b33e27567518d696a950b` | True |

Raw 链接（编码后）：

- 验收对照：`https://raw.githubusercontent.com/loriYu/AO3Reader/87d059697a520293df94aceb0b0051fd59a2800f/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-F-5b_%E7%BB%95%E8%BF%87%E8%B7%AF%E5%BE%84%E6%B5%8B%E8%AF%95_%E9%AA%8C%E6%94%B6%E5%AF%B9%E7%85%A7.md`
- 测试记录：`https://raw.githubusercontent.com/loriYu/AO3Reader/87d059697a520293df94aceb0b0051fd59a2800f/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-F-5b_%E7%BB%95%E8%BF%87%E8%B7%AF%E5%BE%84%E6%B5%8B%E8%AF%95_%E6%B5%8B%E8%AF%95%E8%AE%B0%E5%BD%95.txt`

核验方法：`git cat-file blob <sha>:<path>` 取本地 blob 算字节 / SHA256 / 行数 / `sha1("blob <size>\0"+body)`；下载 Raw 比对 HTTP 状态、字节数、SHA256、blob SHA，四项一致记 True。

## 二、既有相关源码 / 测试当前 HEAD blob（本轮未改，证据索引）

| 文件（完整相对路径） | Git blob SHA |
| --- | --- |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/security/entry_point.py` | `93511963d724493597aa5bcd6f3195af9f274d15` |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/core/metadata_gateway.py` | `29a58875aa8ea217aaa662bdf0419cca18f39039` |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/core/local_gateway.py` | `06a1699c3ddcbd6dbbdc4e10c1fa51fe9bb7ea06` |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/core/archive_storage.py` | `a855a17407b060a69e6674d337261bedd3dd91ea` |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/library/writer.py` | `88048c3107e590101eea1450208db22c9f24a3f2` |
| `_tmp-ncm2-stage2d/ncm2/tests/test_g0_d5_10_write_bypass_four_check.py` | `2386b24501e5f81137d374bd5c1cb3ac7f782313` |
| `_tmp-ncm2-stage2d/ncm2/tests/test_entry_point.py` | `f955bbfc94e98c9be862240e6f93d831d1cd6c98` |
| `_tmp-ncm2-stage2d/ncm2/tests/test_gateway.py` | `88de5320b466a634e571d1db811fe2e63c864a03` |
| `_tmp-ncm2-stage2d/ncm2/tests/test_permit.py` | `35db670d10e9f41728ea65b2745bde1085ce7929` |
| `_tmp-ncm2-stage2d/ncm2/tests/test_d7_e2_upload_service.py` | `f45c64c2c62958d7989875c515635f1997c7a150` |
| `_tmp-ncm2-stage2d/ncm2/tests/test_d7_e3_delete_service.py` | `265431f2b2ac8a198666483720cc7ca71896d26d` |
| `_tmp-ncm2-stage2d/ncm2/tests/test_g0_d5_6_delete_identity_recheck.py` | `e513107cf641b3e78f74c4a530589ae2a0eab7b1` |
| `_tmp-ncm2-stage2d/ncm2/tests/test_g0_d5_9_empty_change_audit_events.py` | `38709d096c8b93b4bdfa3b3b3a9300a6ac2d108f` |
| `_tmp-ncm2-stage2d/ncm2/tests/test_g0_d5_9_grant_only_deny_audit.py` | `ced7fbeeadf961843c5eead67ec73dc14a5af259` |

## 三、测试读数（Linux 隔离实测，非真实后端）

| 套件 | 结果 |
| --- | --- |
| 5b 定向（d5_10） | 5 passed, 0 failed（1.86s） |
| 绕过链路相关回归（9 文件） | 165 passed, 0 failed（23.60s） |
| 云端旁路点名（5 例） | 5 passed（1.93s） |
| 全量 | 2536 passed, 17 skipped, 0 failed（655.51s，195 warnings 既有弃用/重名提示） |

## 四、环境区分与边界

- **Linux 隔离**：上述读数在 Linux offscreen 隔离环境（SQLite + tmp_path + 内存 Mock）取得。
- **Windows 实机**：未运行，继续挂账；junction / reparse point 实机覆盖沿用 D-WIN 挂账，Linux 结果不替代。
- **真实后端**：未连接，无真实云端 / 远端验收；缤纷 S3 暂停不碰既有对象；小蓝 Cloudreve / WebDAV 维持冻结边界。
- 未改 F-5a、F-4a；未进入 5c / 4b / 4c；未新增第三方库；未连接真实凭据，未对正式数据执行写删迁移。
- 5b 最终销账以 ChatGPT 独立源码复核结论为准；本轮不自行宣布 5b 通过。
