# NCM2.0 F-5c R1 · Raw 指纹核验记录

> R1 功能提交：`b4f28cb203fccea8237461b14bbe035f3a06f51b`（F-5c 定点补测：归档/元数据已装配适配器 None 凭证 / 伪造票据直调拒绝用例 + 网关既有 None 用例副作用断言；源码 `src/` 零改动）。
> 上游基线：`c2057136c5d3645f4b95def7dfb28f2cd2a0a737`（F-5c 首轮 Raw 留证提交）。
> 核验环境：vm Linux；urllib + `Cache-Control: no-cache`；Raw 前缀 `https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/<完整相对路径>`；路径前缀 `_tmp-ncm2-stage2d/ncm2/`，中文路径按 RFC3986 百分号编码。
> 口径：本批核验两份台账；生产源码本轮零改动，测试文件仅补用例；既有源码 / 测试 blob 列当前 HEAD 作证据索引，不重复下载核验；本留证 md 自身 blob 不回填本记录。

## 一、本批台账核验（HTTP / 字节 / 行数 / SHA256 / Git blob SHA）

| 文件（完整相对路径） | HTTP | 字节 | 行数 | SHA256 | Git blob SHA | Raw 匹配 |
| --- | --- | --- | --- | --- | --- | --- |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-F-5c_适配器拒绝测试_验收对照.md` | 200 | 17245 | 125 | `fac57cf40846ad41558ebf68d00d5eb697c44271a496eedfc8b79ed4ef91fe10` | `86296d4f66d342e016813b756724b0fc762302a1` | True |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-F-5c_适配器拒绝测试_测试记录.txt` | 200 | 5896 | 98 | `2324565297f8a355eaaae98fab4bfccb46dd075c0bcf432508c01b2d17c09337` | `21848270aa1617fe12fc4acdf4e54d2aa59f724c` | True |

Raw 链接（编码后）：

- 验收对照：`https://raw.githubusercontent.com/loriYu/AO3Reader/b4f28cb203fccea8237461b14bbe035f3a06f51b/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-F-5c_%E9%80%82%E9%85%8C%E5%99%A8%E6%8B%92%E7%BB%9D%E6%B5%8B%E8%AF%95_%E9%AA%8C%E6%94%B6%E5%AF%B9%E7%85%A7.md`
- 测试记录：`https://raw.githubusercontent.com/loriYu/AO3Reader/b4f28cb203fccea8237461b14bbe035f3a06f51b/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-F-5c_%E9%80%82%E9%85%8C%E5%99%A8%E6%8B%92%E7%BB%9D%E6%B5%8B%E8%AF%95_%E6%B5%8B%E8%AF%95%E8%AE%B0%E5%BD%95.txt`

核验方法：`git cat-file blob <sha>:<path>` 取本地 blob 算字节 / SHA256 / 行数 / `sha1("blob <size>\0"+body)`；下载 Raw 比对 HTTP 状态、字节数、SHA256、blob SHA，四项一致记 True。BAD 0。

## 二、R1 新增用例（仅测试，源码零改动）

| 测试文件 | 用例 | 覆盖点 |
| --- | --- | --- |
| `tests/test_entry_point.py` | `test_assembled_archive_none_ticket_rejected` | 入口已装配归档适配器直调 `safe_replace`，ticket=None → `NoPermitError`；归档旧副本字节不变 |
| `tests/test_entry_point.py` | `test_assembled_archive_forged_ticket_rejected` | 已装配归档适配器直调 `safe_replace`，伪造票据（操作/目标正确、入口身份/签名无效）→ `TicketInvalidError`；旧副本不变 |
| `tests/test_writer_metadata.py` | `test_assembled_metadata_none_ticket_rejected` | 入口已装配元数据适配器直调 `update_book`，ticket=None → `NoPermitError`；标题原值不变、无新增成功操作记录 |
| `tests/test_writer_metadata.py` | `test_assembled_metadata_forged_ticket_rejected` | 已装配元数据适配器直调 `update_book`，伪造票据（操作/目标正确、入口身份/签名无效）→ `TicketInvalidError`；标题原值不变、无新增成功记录 |
| `tests/test_entry_point.py` | `test_bypass_entry_adapter_call_rejected`（既有，补断言） | 网关 None 凭证直调拒绝后补 `assert target.exists()`，断言副作用未发生 |

## 三、相关源码 / 测试当前 HEAD blob（证据索引）

| 文件（完整相对路径） | Git blob SHA | R1 改动 |
| --- | --- | --- |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/security/entry_point.py` | `93511963d724493597aa5bcd6f3195af9f274d15` | 未改 |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/core/metadata_gateway.py` | `29a58875aa8ea217aaa662bdf0419cca18f39039` | 未改 |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/core/local_gateway.py` | `06a1699c3ddcbd6dbbdc4e10c1fa51fe9bb7ea06` | 未改 |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/core/archive_storage.py` | `a855a17407b060a69e6674d337261bedd3dd91ea` | 未改 |
| `_tmp-ncm2-stage2d/ncm2/tests/test_entry_point.py` | `825d40dbab4dfa5435513b299dd4f1037975e6e9` | R1 补 2 用例 + 1 断言 |
| `_tmp-ncm2-stage2d/ncm2/tests/test_writer_metadata.py` | `2d7261e458b92d8b629e918bac7205c9ff35f06f` | R1 补 2 用例 |
| `_tmp-ncm2-stage2d/ncm2/tests/test_gateway.py` | `88de5320b466a634e571d1db811fe2e63c864a03` | 未改 |
| `_tmp-ncm2-stage2d/ncm2/tests/test_permit.py` | `35db670d10e9f41728ea65b2745bde1085ce7929` | 未改 |
| `_tmp-ncm2-stage2d/ncm2/tests/test_d4_grant_entry.py` | `6e29e82c0051c4b4c722d1699e7c6ebf5919bca0` | 未改 |
| `_tmp-ncm2-stage2d/ncm2/tests/test_grant_service.py` | `2e90e15021f8bd2f13d1f4785446c0586734320d` | 未改 |
| `_tmp-ncm2-stage2d/ncm2/tests/test_d5_grant_task_chain.py` | `a746dcd24cb3706571da098bbd1e01ff2aeeb780` | 未改 |
| `_tmp-ncm2-stage2d/ncm2/tests/test_d5_r2_batch_grant.py` | `89a8b8ee2083fde4ae10a44ccda0583fe7a01904` | 未改 |
| `_tmp-ncm2-stage2d/ncm2/tests/test_task_entry_integration.py` | `4917f3598aa50b5d6447f19fcc2af955bb99b447` | 未改 |
| `_tmp-ncm2-stage2d/ncm2/tests/test_d6_entry_audit_gate.py` | `1efa2b399982e41defb689060d17ad641aa5c394` | 未改 |
| `_tmp-ncm2-stage2d/ncm2/tests/test_entry_contract.py` | `e4de695184ca2fe034bee525b78264c256af010e` | 未改 |
| `_tmp-ncm2-stage2d/ncm2/tests/test_grant_startup_resilience.py` | `e0004d54005ada64e0d60d5cf24cb5e947182d7b` | 未改 |

## 四、测试读数（Linux 隔离实测，非真实后端）

| 套件 | 结果 |
| --- | --- |
| 5c 定向（entry/gateway/permit，3 文件） | 75 passed, 0 failed（0.68s） |
| 5c 相关回归（授权核验 + 元数据 + 绕过/旁路，11 文件） | 210 passed, 0 failed（35.60s） |
| 5c 补充回归（授权任务/批量/服务/契约/集成/审计闸门，8 文件） | 125 passed, 0 failed（31.90s） |
| 全量 | 2540 passed, 17 skipped, 0 failed（577.38s，195 warnings 既有弃用/重名提示） |

## 五、环境区分与边界

- **Linux 隔离**：上述读数在 Linux offscreen 隔离环境（SQLite + tmp_path + 内存 Mock）取得。
- **Windows 实机**：未运行，继续挂账；junction / reparse point 实机覆盖沿用 D-WIN 挂账，Linux 结果不替代。
- **真实后端**：未连接，无真实云端 / 远端验收；缤纷 S3 暂停不碰既有对象；小蓝 Cloudreve / WebDAV 维持冻结边界。
- 未改 F-5a、F-5b、F-4a；未进入 4b / 4c；未新增第三方库；未连接真实凭据，未对正式数据执行写删迁移。
- 5c 最终销账以 ChatGPT 独立源码复核结论为准；本轮不自行宣布 5c 通过。
