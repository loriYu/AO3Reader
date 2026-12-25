# NCM 1.0 v0.4.207 源码来源与差异核对报告

> 本报告只记录"收了什么、没收什么、为什么、从哪来"，不含运行结果承诺。配套清单见 `app_classified.csv`、`release_classified.csv`。

## 1. 实际采用版本

- 程序版本号：`APP_VERSION = "0.4.207"`（`source/novelcloud/constants.py`）。
- 以真机当前**运行工作区**为准，而不是发布快照；`F:\NCM` 本身是无远端的本地 git 仓库，工作区存在未提交改动，交付以工作区当前文件字节为准。

## 2. 源码来源目录（真机，Windows）

| 目录 | 角色 | 说明 |
|---|---|---|
| `F:\NCM\app` | 当前运行工作区（主取源） | 实际使用的 app 源码、脚本、测试、说明文档。 |
| `F:\NCM\release\NCM-0.4.207\app` | 发布快照（对照源） | 打版时的 app 快照，用于比对哪些文件是后续在工作区改动/新增。 |
| `F:\NCM\release\NCM-0.4.207\docs` | 发布过程文档（对照源） | 过程验收、测试报告、台账记录；仅挑选说明性文档纳入，过程记录排除。 |
| `F:\NCM\release\NCM-0.4.207\交付清单与启动说明.md` | 发布说明（对照源） | 已纳入 `docs/`。 |

## 3. 运行工作区 vs 发布快照比对结论

对比口径：两侧标记 `include` 的文件按相对路径集合与字节数比对（明细见两份 CSV）。

- `F:\NCM\app` 纳入 216 个文件；发布快照 `app` 纳入 195 个文件。
- **发布快照没有任何独有文件**：release 集合 ⊂ app 集合。
- **app 工作区独有 21 个文件**（release 快照里没有，属打版后新增/补强）：

  | 类别 | 文件 |
  |---|---|
  | core 安全/启动片段 | `novelcloud/core/audit.py`、`bootstrap.py`、`guards.py`、`single_instance.py` |
  | 脚本（运维/探针） | `scripts/account_snapshot_rollback.py`、`batch_upload_release.py`、`batch_upload_sample.py`、`real_account_rollback_e2e.py`、`real_account_v4_login_check.py`、`real_cloudreve_idx_probe.py`、`real_cloudreve_multipart_test.py`、`real_cloudreve_test.py`、`real_cloudreve_unknown_test.py`、`title_clean_batch.py`、`verify_batch_sample.py` |
  | 测试 | `tests/_stage0_mutex_holder.py`、`test_account_switch.py`、`test_router_kind_routing.py`、`test_stage0_bootstrap_app.py`、`test_stage0_guards.py` |
  | 启动脚本 | `启动软件_强制.bat` |

- **7 个共有文件在工作区侧已更新**（字节数与快照不同，以 app 工作区为准纳入）：

  | 文件 | app 字节 | release 字节 |
  |---|---:|---:|
  | `novelcloud/db/models.py` | 19749 | 19589 |
  | `novelcloud/modules/accounts.py` | 19020 | 12399 |
  | `novelcloud/modules/cloudreve_api.py` | 29555 | 24934 |
  | `novelcloud/modules/upload.py` | 95849 | 76074 |
  | `novelcloud/ui/pages.py` | 478365 | 471364 |
  | `tests/test_cloudreve_api.py` | 25765 | 14892 |
  | `tests/test_upload_state.py` | 23594 | 6001 |

## 4. 纳入范围（运行工作区）

`source/`、`tests/`、`docs/` 合计 218 个文件，后缀分布：

| 后缀 | 数量 | 说明 |
|---|---:|---|
| `.py` | 202 | 程序源码 + 测试 |
| `.bat` | 3 | 启动脚本（正常/强制/调试） |
| `.html` | 1 | 书库索引模板资源 |
| `.js` | 2 | 手机端/更新器内嵌脚本（凭据为占位符） |
| `.ps1` | 2 | 运维监控 PowerShell 脚本 |
| `.png` | 2 | 界面 chevron 图标资源 |
| `.md` | 5 | 说明文档（`docs/`） |
| `.txt` | 1 | `requirements.txt` 依赖清单 |

> `source/scripts/` 下 32 个 `.py/.ps1` 为开发/运维辅助脚本：含 `real_*` 真机探针、`shot_*` 界面截图、`smoke_*` 冒烟、`monitor_*` 监控、批量整理/投递/对账脚本。凭据一律来自环境变量或占位，不在本环境运行；交付清单中已标注其辅助性质。

## 5. 明确排除项（不混入源码）

### 5.1 运行工作区排除（`F:\NCM\app`）

| 类别 | 数量 | 内容 | 排除理由 |
|---|---:|---|---|
| `exclude:backup` | 23 | 各 `.bak-*`、`*.bak-cross` 历史备份副本 | 旧版本回退副本，非当前源码。 |
| `exclude:cache` | 78 | `.pytest_cache/`、各 `__pycache__/`、`.pyc` | 运行/编译缓存，可重建。 |
| `exclude:log` | 7 | 运行日志 `.log` | 运行期产物，非源码。 |
| `exclude:preview-dir` | 45 | `界面预览/` 下界面预览截图与取样图 | 人工预览产物，非程序资源。 |
| `exclude:realdata-csv` | 3 | 真实取样/导出 CSV | 含真实书库取样数据，属用户资料。 |
| `exclude:garbage` | 1 | 0 字节、文件名为 `=` 的损坏文件 | 无效垃圾文件。 |

### 5.2 发布过程文档排除（`F:\NCM\release\NCM-0.4.207\docs`）

下列 26 份为过程验收/测试结果/配置差异/台账记录，含生产库规模、历史测试结果与台账口径，按"不混入真实用户数据与过程日志"排除，未上传到本目录：

**根目录（5 份 P0 过程记录）**
- 第一版交付说明_P0收尾_2026-12-18.md
- 第一批P0补充修订记录_2026-12-18.md
- 第一批P0第三轮定向补修记录_2026-12-18.md
- 第一批P0第四轮S3_TOCTOU补修记录_2026-12-18.md
- 第一批P0实施记录_2026-12-18.md

**`本轮稳定性收尾_2026-12-18/`（6 份）**
- 1_第一版桌面运行验收报告.md
- 2_原版功能保留核对表.md
- 3_已知遗留问题定向处理报告.md
- 4_本轮代码修改文件清单.md
- 5_测试命令与完整结果.md
- 6_仍未完成事项及风险说明.md
- NCM第一版稳定性收尾_整合报告_2026-12-18.md

**`本轮稳定性收尾_2026-12-18/定向收尾_2026-12-18/`（15 份）**
- 1_双进程关系调查报告.md
- 2_长任务退出与恢复测试报告.md
- 3_历史测试失败修正报告.md
- 4_正式配置差异核对表.md
- 5_修改文件与哈希对照清单.md
- 6_测试命令完整结果及未覆盖项.md
- 7_远端破坏性操作边界复核.md
- 8_配置恢复与防污染报告.md
- 9_运行状态只读核查报告.md
- 10_正常退出与正式数据冷备报告.md
- 11_阶段冻结与数据安全基线记录.md
- NCM定向收尾_整合报告_2026-12-18.md
- 以及 `定向收尾/` 目录内其余编号报告（以真机目录为准）。

> 说明：纳入的 `docs/功能保留与恢复清单_2026-12-18.md` 为功能口径清单，不含测试结果与生产规模；根目录 `交付清单与启动说明.md` 为启动说明，已纳入。

## 6. 脱敏记录

### 6.1 扫描结论

- 源码内**无硬编码真实账号密码、Token、密钥、主密钥**；凭据字段入库为 Fernet 密文，主密码不入库，盐值与迭代次数在 `vault_meta`。
- 两个内嵌 JS（`mobile_script.js`、`updater_script.js`）的 S3 访问密钥/端点/桶均为 `__S3_ACCESSKEY__ / __S3_SECRETKEY__ / __S3_ENDPOINT__ / __S3_BUCKET__` 占位符，运行时由配置注入。
- `real_*` 探针脚本的凭据全部来自环境变量，不写死。
- `config.py` 为模板默认值（主账号 id 空、目录空）；真实配置位于本机数据目录，未上传。

### 6.2 交付副本中做的身份/域名泛化（仅 3 个源码文件 + 1 个文档）

| 文件 | 原文（真机） | 交付副本 |
|---|---|---|
| `source/novelcloud/modules/cloudreve_api.py`（docstring） | 真实盘域名 | `https://pan.example.cn` |
| `source/scripts/seed_demo.py` | 真实盘域名 / 邮箱 | `https://pan.example.cn/dav`、`demo@example.com` |
| `tests/test_webdav_auth.py` | 真实邮箱 | `user@example.com`（期望值由运行时 base64 计算，无硬编码 base64 字面量） |
| `docs/资料管理器项目交接.md` | 真实盘域名 | `https://pan.example.cn/home?...` |

除上述文件外，纳入文件经 SHA-256 比对与真机字节级一致；未为上传而改动任何程序功能、规则、逻辑或断言。

### 6.3 保留未改的环境事实

- 真机本地绝对路径（如 `F:\NCM\...`）属环境路径、非凭据，按既定口径保留原貌。
- `docs/README.md` 中出现的 `my.microsoftpersonalcontent.com` 是微软 OneDrive 消费者内容的公开服务端点（非站长私有域名，不含账号/路径/凭据，无法据此识别私人身份），按既定口径作为公开服务名保留；与已泛化的站长私有前端域名 `pan.lansod.cn` 不同。
- 文档中历史处理计数、历史备份库文件名、历史库规模数字为过程记录引用，不含书库正文内容与凭据；未据此上传任何 `.db`、`.db-wal/.db-shm`、归档 ZIP 或真实书库文件。
- 测试夹具中出现的构造书名样例与 fsid 为解析测试构造数据，已在盘点文档注明。

## 7. 未获取 / 无法上传项

- 真实数据库、WAL/SHM、归档 ZIP、书库正文、密码库内容：按任务书严禁上传，本轮未获取、未上传。
- 便携 Python 运行时（`rt/`，约数百 MB）、运行期数据目录 `data/`：非源码，未纳入。
- 除第 5 节列明的排除类别外，未发现"因过大/格式特殊而无法获取"的源码文件；如后续复核发现遗漏，须在台账明确登记，不得宣称完整。
