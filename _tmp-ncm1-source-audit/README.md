# NCM 1.0 v0.4.207 源码独立审计交付包

> 本目录是 NCM 1.0 当前使用版本的**脱敏源码快照**，供独立源码审核使用。本轮只做源码收集、脱敏、上传与功能盘点，**未开发、未修改** NCM 1.0 / NCM 2.0 任何功能逻辑、规则或断言。
>
> 审核完成前，不宣布源码审核通过，不开始 1.0 与 2.0 整合开发。

## 1. 实际采用版本

- 程序版本：**v0.4.207**（`source/novelcloud/constants.py` 中 `APP_VERSION = "0.4.207"`）。
- 以真机当前运行工作区的文件字节为准；本地 `F:\NCM` 为无远端的本地 git 仓库，工作区存在未提交改动，交付不以其 git 已提交快照为准。

## 2. 源码来源目录（真机 Windows）

| 目录 | 角色 |
|---|---|
| `F:\NCM\app` | 当前运行工作区（主取源） |
| `F:\NCM\release\NCM-0.4.207\app` | 发布快照（对照比对） |
| `F:\NCM\release\NCM-0.4.207\docs` | 发布过程文档（对照，仅纳入说明性文档） |
| `F:\NCM\release\NCM-0.4.207\交付清单与启动说明.md` | 启动说明（已纳入 `docs/`） |

来源比对结论、纳入/排除明细、脱敏记录见 `evidence/diff-report.md` 与两份分类 CSV。

## 3. 目录结构

```
_tmp-ncm1-source-audit/
├─ README.md                         本交付说明
├─ MANIFEST.sha256                  全量文件清单：相对路径 | 字节数 | SHA-256
├─ source/                          完整程序源码
│  ├─ main.py                        程序入口
│  ├─ requirements.txt               依赖清单
│  ├─ 启动脚本（.bat）
│  ├─ scripts/                       开发/运维辅助脚本（32 个，见盘点 §3.10）
│  └─ novelcloud/
│     ├─ app.py / config.py / constants.py / __init__.py
│     ├─ core/                       安全、启动、加密、任务、日志、工具
│     ├─ db/                         ORM 模型与会话迁移
│     ├─ modules/                    业务域模块（51 个）+ parsers/ 解析器
│     ├─ ui/                         界面（窗口、页面、对话框、主题、组件）
│     └─ assets/                     内嵌 HTML/JS 资源
├─ tests/                            原有测试代码（89 个 .py）
├─ docs/                             原有说明文档（5 份）
├─ config-template/                 脱敏配置模板（config.example.json）
├─ database-schema/                 表结构说明 + db 源码副本（models/session）
├─ inventory/
│  └─ NCM1_FEATURE_INVENTORY.md     功能盘点与模块对应关系
└─ evidence/
   ├─ diff-report.md                 来源、差异、纳入/排除、脱敏报告
   ├─ app_classified.csv             运行工作区文件分类清单
   └─ release_classified.csv        发布快照文件分类清单
```

## 4. 文件规模与完整性清单

- 文件总数、总字节数、逐文件字节数与 SHA-256 以 `MANIFEST.sha256` 为准（清单由目录全量遍历生成，MANIFEST 自身不列入）。
- 复核方式：在本目录按 `相对路径` 计算 SHA-256 与字节数，逐项比对 MANIFEST 第三、第二列。
- 纳入文件后缀：`.py / .bat / .html / .js / .ps1 / .png / .md / .txt`。

## 5. 已知缺失 / 未纳入文件（不宣称完整的部分）

按任务书安全边界，下列内容**刻意未上传**，不属于"可上传而遗漏"：

- 真实数据库（`.db`）、WAL/SHM、书库正文、归档 ZIP、密码库内容、真实账号/密码/Token/密钥、个人隐私配置。
- 运行/编译缓存（`__pycache__`、`.pyc`、`.pytest_cache`）、运行日志、界面预览截图、真实取样 CSV、历史 `.bak` 备份副本、0 字节垃圾文件。
- 发布目录下 26 份过程验收/测试报告/配置差异/台账记录（含生产库规模与历史测试结果），逐项清单与理由见 `evidence/diff-report.md` §5.2。
- 便携 Python 运行时（`rt/`）、运行期数据目录 `data/`：非源码，未纳入。
- 除上述类别外，未发现因过大或格式特殊而无法获取的源码文件；若复核发现遗漏，须在台账登记，不得宣称完整交付。

## 6. 功能盘点文档

- 位置：[`inventory/NCM1_FEATURE_INVENTORY.md`](inventory/NCM1_FEATURE_INVENTORY.md)
- 覆盖：界面页面与源码对应；待整理、重复识别、重复处理、版本比较、版本差异、定版等重点链路详盘；导入解压、元数据识别、命名/广告/标签清洗、书库与本地归档、云端上传下载同步对账、任务中心、设置规则密码库、安全授权审计日志、索引 OPDS 发布；数据库与迁移；测试覆盖；已知问题与挂账。

## 7. 安全与脱敏口径

- 源码内无硬编码真实凭据；内嵌 JS 的 S3 密钥/端点/桶为 `__S3_*__` 占位符；探针脚本凭据来自环境变量；密码/令牌入库为 Fernet 密文，主密码不入库。
- 仅对 3 个源码文件 + 1 个文档做了身份/域名泛化（真实盘域名 → `pan.example.cn`、真实邮箱 → `*@example.com`），明细见 `evidence/diff-report.md` §6.2。
- 未为上传而改动任何程序功能、规则、逻辑或断言。

## 8. GitHub 提交链

基线 HEAD（推送前）：`ac918b34ae03c0d121c5dbbbf5c2b47cf1e02b2d`（本地与 origin/main 一致）。
本轮交付位于 main 分支，各笔提交 SHA、完整父 SHA 与父子关系见下表。**最终源码目录内容以固定 SHA `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4` 查看**；其中归属"仓库外部台账"的笔次只更新 NCM 2.0 台账，未修改本 NCM 1.0 源码目录内任何文件。
仓库目录：https://github.com/loriYu/AO3Reader/tree/eaa3665830a91b8944e3c68ff9f96152f7ec4eb4/_tmp-ncm1-source-audit
Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<commit-sha>/_tmp-ncm1-source-audit/`（`<commit-sha>` 取上表对应提交 SHA；复核源码目录内容用 `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`）。

| 笔号 | 提交 SHA | 父 SHA | 归属 | 文件范围 | 文件数 |
|---|---|---|---|---|---:|
| 基线 | `ac918b34ae03c0d121c5dbbbf5c2b47cf1e02b2d` | — | 推送前 origin/main | 上一轮遗留状态 | — |
| 1 | `1b383795aa93a4e02d7064ae0b5bb7b30d076bed` | `ac918b34ae03c0d121c5dbbbf5c2b47cf1e02b2d` | NCM1 目录 | `source/`（程序源码、脚本、资源） | 124 |
| 2 | `6b53debe30d9efa9f077f442bf9c627bbaa88c3c` | `1b383795aa93a4e02d7064ae0b5bb7b30d076bed` | NCM1 目录 | `tests/`（原有测试） | 89 |
| 3 | `dc6f143911c5c031712d4f068a93e89a050ce7ba` | `6b53debe30d9efa9f077f442bf9c627bbaa88c3c` | NCM1 目录 | `docs/`（说明文档） | 5 |
| 4 | `7e97eb1281ab8865b7c7542d76e691860d994fb9` | `dc6f143911c5c031712d4f068a93e89a050ce7ba` | NCM1 目录 | `config-template/`、`database-schema/` | 4 |
| 5 | `7cb04295d847e7b4d9a9e146c57254c641ec7a3d` | `7e97eb1281ab8865b7c7542d76e691860d994fb9` | NCM1 目录 | `inventory/`、`evidence/`、`README.md`、`MANIFEST.sha256` | 6 |
| 6 | `e5b413095cbb3d7847def5a169bec2f908c1960e` | `7cb04295d847e7b4d9a9e146c57254c641ec7a3d` | NCM1 目录 | `README.md`、`MANIFEST.sha256`（提交链与核验记录回填） | 2 |
| 7 | `8ee54a114da49261246817e5b88b21df95ef65d6` | `e5b413095cbb3d7847def5a169bec2f908c1960e` | 仓库外部台账 | NCM 2.0 台账 §6.27（**未改 NCM1 目录**） | 1 |
| 8 | `a70c200964f6c75bb0049e56767a618695e98ea3` | `8ee54a114da49261246817e5b88b21df95ef65d6` | NCM1 目录 | `evidence/diff-report.md`、`MANIFEST.sha256`（保留口径说明补充） | 2 |
| 9 | `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4` | `a70c200964f6c75bb0049e56767a618695e98ea3` | 仓库外部台账 | NCM 2.0 台账回填（**未改 NCM1 目录**） | 1 |

> 注：NCM1 目录内跟踪文件总数 228（含 `MANIFEST.sha256` 自身）；MANIFEST 清单内 227 条（不含自身）。第 7、9 笔仅触碰仓库外部台账文件，不计入 NCM1 目录文件数。

### 远端核验结果

- 推送为 fast-forward，未改写历史；推送后 `origin/main` 与本地 HEAD 一致。
- 全量 227 个纳入文件经 Raw 链接逐一下载核验：HTTP 200，字节数与 SHA-256 与本地 `MANIFEST.sha256` 记录一致（227/227，失败 0）。
- 代表性 Raw 链接示例（以固定 SHA `eaa36658…` 访问）：
  - README：`https://raw.githubusercontent.com/loriYu/AO3Reader/eaa3665830a91b8944e3c68ff9f96152f7ec4eb4/_tmp-ncm1-source-audit/README.md`
  - 盘点：`https://raw.githubusercontent.com/loriYu/AO3Reader/eaa3665830a91b8944e3c68ff9f96152f7ec4eb4/_tmp-ncm1-source-audit/inventory/NCM1_FEATURE_INVENTORY.md`
  - 清单：`https://raw.githubusercontent.com/loriYu/AO3Reader/eaa3665830a91b8944e3c68ff9f96152f7ec4eb4/_tmp-ncm1-source-audit/MANIFEST.sha256`

## 9. 尚未解决的问题与边界

- 审计 journal 在 Windows 普通用户态维持 fail-closed；目录项刷新无可靠契约，未采用未证明的目录句柄 FlushFileBuffers 方案。
- 远端旧对象删除护栏 `GUARDRAIL_CLOUD_DELETE_ENABLED=False`，fencing 落地前云端旧对象保留待人工核对。
- 识别/查重/完结/标签均为启发式规则，歧义条目送人工；百度分享下载受非官方接口与网盘风控影响。
- `audit/bootstrap/guards/single_instance` 为阶段 0 隔离骨架，业务闭环未在本环境接通。
- 本目录不含真实库规模数据；超大数据量下的表现需后续结合真实规模评估。

## 10. 复核入口

- 清单：`MANIFEST.sha256`
- 差异与脱敏：`evidence/diff-report.md`
- 功能盘点：`inventory/NCM1_FEATURE_INVENTORY.md`
- 表结构：`database-schema/SCHEMA.md`
