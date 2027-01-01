# NCM2 · S3-R1 修订版 导入链路闭环（编码误杀 / ZIP 密码解压 / 原因可见 / 历史回看 / 待复核池）设计与只读盘点（待独立复核，未编码）

> 状态：本稿为开工前**只读盘点 + 迁移映射 + 设计方案**，经独立复核拍板前不改生产源码、不开功能分支、不写库、不触云端、不使用真实凭据。
> 取证基线：main `bf6592473a4b28470d73022554d994e798c0c191`；NCM1 对照快照源码 `ncm1-stage/extracted/source/novelcloud/`（NCM1 v0.4.207 对照口径）。
> 目标：让导入形成「导入 → 待复核（必要时）→ 人工确认 → 正式书库」的完整可用闭环；最终验收标准——任何资料无论自动通过还是需要复核，都能在界面找到、看懂状态与原因、完成对应操作。

## 一、任务范围与明确不在范围

**本批做（A / B / C / D1 / E）**
- A：TXT 编码误判双门槛收口。
- B：ZIP 密码解压完整迁移（手动输入、密码库、多选按序、嵌套递归继承、错误分类、原包保护、密码不落日志）。
- C：导入 / 任务原因在界面直接可见，四类"未知"拆分。
- D1：历史多批次被挡条目常驻只读回看。
- E：待复核池真正落地（常驻入口、条目快照、人工结论、持久化、受控写闸入库、书库隔离）。

**明确不做（边界）**
- 不扩展 RAR / 7z 格式 / tar / gz / EPUB / MOBI / PDF / AZW；本批只扩展 ZIP（此处"7z"指 .7z 压缩格式；7-Zip 仅作为解压 ZIP/ZipCrypto/AES 的命令行工具，不在此限）。
- 不接分级打星扫描的 UI（R1-1 仍服务层 dry-run）；不动 F-4c；不重开已关闭批次。
- 不接真实云端、不使用真实凭据、不连正式库；开发与试用只使用独立试用库与试用目录。
- 不清空数据库、不覆盖真实资料；不做 apply 回填、不打包独立安装包。
- 待复核池通过后的入库动作必须走 NCM2 现有受控 Writer / 保护操作机制，不得绕过安全闸门。

## 二、NCM1.0 对照盘点（事实）

### 2.1 密码库（`modules/passwords.py` + `db/models.PasswordEntry` + `core/crypto.Vault`）

- 表 `password_entries`：`cipher`(Fernet 密文)、`note`、`source`、`success_count`、`try_count`、`sort_order`、`enabled`、时间戳。
- `PasswordManager(db, Vault)` 接口：
  - `candidates(limit)`：按 `sort_order` 返回 `enabled` 且非明文占位的密码，供解压按序尝试。
  - `add_or_merge / add`：新增；与既有明文重复则合并（不存双份）。
  - `merge_duplicates / reorder / update / remove / move_order`：去重、排序、改密改备注、删除、上下移。
  - `record_attempt(password, ok, archive)`：记录尝试次数；注意不能拿 `cipher == vault.encrypt(pw)` 比对（Fernet 每次密文不同），须解密后比明文。
  - `save_success_password(password, source)`：解压成功后询问/保存成功密码，已存在则不重复添加。
- 加密后端：`core/crypto.py` `Vault`（Fernet / PBKDF2 口径），明文不落库；审计经 `core.logs.audit` 留痕。

### 2.2 解压与密码尝试（`modules/archive.py` `ArchiveExtractor`）

- 候选密码顺序（`_extract_tree`，:299-306）：文件名 hint 提取 → 上一层成功密码（`inherited`）→ 用户选定列表 `passwords` → 临时密码；去重保序。
- 嵌套递归：`_extract_tree(child, …, inherited=used or inherited, level+1)`，深度上限 `_max_depth=5`；每层可不同密码，优先继承上层成功密码。
- 加密 ZIP 路线（`_extract_archive`，:368-418）：
  - 先 stdlib `_zip_python`（`zipfile` + `setpassword`）无密码试一次；
  - 判定加密且存在外部 7z 时，**优先外部 7-Zip CLI**（NCM1 注释：pure-python ZipCrypto 逐字节循环占 GIL，会白屏）；
  - 再按候选逐个 `_seven_zip` / `_zip_python`；成功返回所用密码。
- 错误分类：密码错误（Bad password / password）、ZIP 损坏（`BadZipFile`）、不支持的加密/压缩方式（`NotImplementedError`）、解压后体积超预算；返回 `(ok, used_pw, error, need_password)`。
- 原包保护：解压失败 / 不完整时不删原包；原包删除由 `core.safety.check_archive_delete_conditions` 单独判定（pipeline finish 阶段，:403-415）。
- `PasswordRequired`：需要密码时中断任务，把待试候选与目标包挂到任务 payload，等待人工选择密码后续跑。

### 2.3 流水线阶段（`modules/pipeline.py`）

- `extract → parse → finish` 三阶段；`extract_errors` 非空即视为解压未成功，原包不进入删除/移动；成功密码经 `archive_passwords` 字典按包留存继承。

## 三、NCM2.0 现状盘点（事实，路径 / 行号）

### 3.1 导入链路

- `library/ingest/service.py::_process_one`：路径守卫 → 读字节 → 哈希 → 路径幂等 → `decode_bytes` → `reliable` 判定 → 落库分流。
  - 不可靠分支（:335-342）：返回 `STATE_UNRELIABLE`，不写 `books / book_files`，仅任务结果留痕。
  - 读取被拒 / 异常：`_failed` 记 `REJECT_ACCESS_DENIED / REJECT_CORRUPT`。
- `library/ingest/handler.py:68`：`asdict(IngestItemResult)` 全字段进 `detail_json.results`；`detail_json = {summary, results, counts, ad_diagnosis}`。
- 结果模型 `library/ingest/models.py:84-114`：`source_path / original_name / state / book_id / sha256 / size / encoding / title / author / completion / reason / reject_kind / encoding_resolved / encoding_reliable / needs_confirm / completion_signal / completion_reason / chapter_count` 等。
- 状态常量：`ingested / candidate / duplicate / skipped / unsupported / unreliable / failed / archive`。

### 3.2 归档解压（`library/ingest/archive/`）

- `zip_extractor.py`：纯 Python 分块流式解压（64KiB 块、限额、路径穿越/软链/去重/大小写折叠校验）；加密条目 :177-179 直接 `skipped("加密条目：本批不解密解压")`。
- `safety.py`：`is_encrypted_member`（flag bit 0x1）、`is_symlink_member`、目录判定、条目名校验、目标解析。
- `rar.py`：RAR 维持 unsupported；**无外部 7z / subprocess 解压封装**（全 src 无 7z 调用）。
- 密码：当前链路无任何密码输入 / 保存 / 尝试路径。

### 3.3 加密库与受控写闸（可复用）

- `security/vault.py::VaultService`：PBKDF2+Fernet，`credential_entries` 表；`add_credential / read_secret / list_credentials / revoke / rotate / update_credential`；明文只在 `read_secret` 瞬间解密返回。
- `library/writer.py::LibraryWriter`：`apply_edit / apply_batch / undo / preview_*`，经 `entry_point.verify_grant_only` 与 `grant_service` 受控闸；隔离测试形态有兼容旧凭证链兜底。
- `security/audit_service.py`：审计前置与留痕；`redact_ext` 脱敏。

### 3.4 待整理 / 复核 / 任务历史

- `pending_service.py::PendingService.list_pending`：只列**已入库** `books.needs_confirm=True`；被挡未入库条目不在其中。
- `review_service.py::ReviewService`：E4 正文疑点复核，绑定已入库 `book_id/file_id`，结论 `pending/confirmed/rejected/written`；**不是**导入被挡条目池，不可直接充当待复核池。
- `tasks/models.py`：`tasks`（status/stage/message/error_code/error_message/result_summary/params_json/context_json）、`task_events`、`task_logs`、`task_results.detail_json`。
- `tasks_reader.py::TaskReader`：`list_tasks / get / get_result`，可跨批次读历史任务结果（D1 数据源成立）。

### 3.5 UI 装配

- `ui/trial_app.py`：装配 reader / task_reader / writer / preview / pending / ad_clean / ingest / vault / review / rule_store；`MainWindow` 注入上述服务；trial 实际可见 8 页（资料、导入、待整理、规则诊断、内置规则、广告清洗、任务中心、操作记录）。
- `ui/pages/import_page.py`：导入任务表 + `ImportResultDialog`（仅"看上一批结果"可回看）；`_item_line` 已取 `reason`。
- `ui/pages/tasks_page.py`：任务中心列表 + 详情对话框；列表单条 `results[*].reason` 未接出。
- `ui/presentation.py:49`：`_FALLBACK_REASON="未知原因"`；`error_text` 空值兜底。

### 3.6 数据库

- `db/database.py` `SCHEMA_VERSION="18"`；新表 / 新列须走既有补列 / 建表迁移惯例，升级 schema 版本号。

## 四、缺口与迁移映射（逐项）

### A. 编码误判收口

| 项 | 现状 | 目标 | 落点 |
| --- | --- | --- | --- |
| 可信度判定 | `encoding.py::_assess_reliable` 首行 `fffd>0 → False` 一票否决 | 双门槛：可读率达标 **且** 替换符占比 ≤ 0.5%（非 latin-1）才可信 | `encoding.py` |
| latin-1 | 同口径 | 仍只按严格可读率，**不**用替换符占比作安全保证 | `encoding.py` |
| 拒绝规则 | NUL / 控制字符惩罚保留 | 保留，不因放宽放行 NUL / 异常控制字符 | `encoding.py` |
| 替换符来源 | 不区分自带 vs 解码产生 | 区分源文件自带 U+FFFD 与解码产生；证据（计数 / 占比 / 可读率 / 编码来源）随结果带出 | `encoding.py` + `IngestItemResult` |
| 分流 | 不可靠即待复核 | 高可读率 + 极个别自带丢字不再误杀；真乱码 / 密集替换符 / 低可读仍待复核 | `ingest/service.py` |

- 复用面（同一 `decode_bytes / reliable` 口径回归）：`rules/service.py`、`completion_scan_service.py`、`ad_clean_service.py`、`rating_scan_service.py`、`preview_service.py`、`clean_service.py`、`ingest/service.py`。

### B. ZIP 密码解压

| 能力 | NCM1 实现 | NCM2 迁移落点 |
| --- | --- | --- |
| 解密引擎 | 加密包优先外部 7-Zip CLI | **7-Zip CLI 主方案**；ZipCrypto 与 AES(method 99) 均由 7z 解压；7z 缺失明确提示且不误报密码错误；stdlib 只解非加密包，不作加密包兜底 |
| 密码存储 | `password_entries` + Vault | 新建专用密码条目表（见 §六.1）；加密复用 NCM2 crypto / Vault 加解密原语；明文不落库、不进日志 |
| 手动输入 | 任务中断等待密码 | 导入遇加密包 → 界面弹密码输入；支持本次临时密码（不保存） |
| 成功保存询问 | `save_success_password` | 解压成功后询问是否存入密码库 |
| 多选按序 | `candidates` 顺序 + 用户选定 | 用户从密码库勾选多个密码，**严格按勾选顺序**尝试；不得未经选择自动遍历全库 |
| 嵌套递归 | `_extract_tree` 深度 5 | 嵌套 ZIP 递归到最终小说文件；优先继承上层成功密码；失败可人工再选；每层可不同密码 |
| 错误分类 | 密码错误 / 损坏 / 不支持 / 不完整 | 四类原因明确区分并落到条目 `reason / reject_kind` |
| 原包保护 | 失败不删原包 | 解压失败 / 不完整保留原压缩包；原包删除必须用户单独确认（本批不做自动删包） |
| 密码保密 | audit 不含明文 | 密码不出现在任务日志、操作记录、错误提示、任务结果明细；尝试记录只存计数 |
| 格式边界 | RAR/7z 走 7z | 本批仅 ZIP；RAR/7z 维持 unsupported |

### C. 原因可见性

- 任务中心 / 导入结果 / 待复核池直接展示后台已有具体原因；`results[*].reason / reject_kind / encoding_reliable / completion_reason` 多级拼接。
- 四类拆分：①完结状态未知（推断不出）；②后台确实未记录原因；③后台有原因但界面未接出（缺陷，应接出）；④原因读取 / 展示异常。不再一律"未知原因"。
- 隐私模式沿用 `PresentationController` 脱敏，不泄露路径 / 正文 / 不必要个人资料。

### D1. 历史被挡条目常驻回看

- 常驻入口（不依赖"上一批结果"弹窗）；跨所有历史任务读取 `task_results.detail_json.results` 中 `unreliable / unsupported / skipped / failed` 条目。
- 保留每条目的具体原因与所属任务；新批次不覆盖旧批次回看结果。
- 数据源：`TaskReader.get_result` 遍历历史 `import-books` 任务；纯只读，不写 `books`。

### E. 待复核池（重点补充）

| 子项 | 设计 |
| --- | --- |
| 入口 | 主界面固定、常驻、易找的"待复核"入口；不在弹窗里、不需从任务中心层层钻取 |
| 条目字段 | 书名/原始名、来源、导入时间、格式、复核状态、具体原因、可查看正文/资料详情、所属导入任务 |
| 人工结论 | 复核通过（用户明确确认）/ 暂缓（留池）/ 不通过（入明确拒绝状态并记原因）/ 需重新处理（显示原因与允许操作，不自动入库） |
| 通过边界 | 打开过、看过正文、重新扫描都不构成自动通过；必须用户明确操作 |
| 书库隔离 | 通过前不得冒充正式书库；待复核池与正式书库的查询 / 统计 / 列表 / 状态分开；通过后才入库，不产生重复记录 |
| 持久化 | 关闭重开后条目仍在；多批次互不覆盖；通过 / 暂缓 / 不通过状态持久化，处理记录可查 |
| 入库写闸 | 通过后的入库经受控 Writer / 保护操作机制；绕过闸门的直接写库拒绝 |
| 快照来源 | 被挡条目快照（名/来源/时间/格式/指纹/大小/原因/所属任务/正文样本）在导入收尾落待复核池 |

## 五、关键设计决策（待独立复核拍板）

### 5.1 加密 ZIP 解密路线（B，已定：7-Zip CLI 主方案）

> 审核结论（已定）：**加密 ZIP 采用外部 7-Zip CLI 作为主解密方案**，不采用纯 Python stdlib 作为主解密方案；**ZipCrypto 与 AES（method 99）两类加密 ZIP 均纳入本批支持范围**。

- **主路线：外部 7-Zip CLI**（对齐 NCM1 `modules/archive.py` `_seven_zip` 路线）：
  - 通过可执行文件调用 7z / NanaZip 列出条目、按候选密码逐个解压；ZipCrypto 与 AES 均由 7z 处理。
  - 运行环境须能定位 7z 可执行文件（配置路径 / 常见安装位置探测）；隔离 Linux VM 与 Windows 实机分别准备可用 7z 可执行文件，打包随附或检测路径。
- **7-Zip 缺失（关键边界）**：当本机未找到 7z 可执行文件时，必须明确提示"未找到 7-Zip，无法解压加密压缩包"，**不得误报为密码错误**；该条目归类为工具缺失类拒绝，不进入密码尝试计数。
- **纯 Python stdlib**：仅作非加密 ZIP 的既有流式解压路径保留；**不作为加密包的主解密兜底**。加密包在 7z 不可用时直接走"工具缺失"提示，不再回退 stdlib 试解加密条目。
- 错误分类区分：密码错误、7z 工具缺失、压缩包损坏、不支持的压缩方式、解压不完整。

### 5.2 密码库存储（B）

- NCM2 `credential_entries` 语义为云盘凭据（backend/account/purpose 唯一），不建议复用塞 ZIP 密码。
- 候选建议：新建专用 `zip_password_entries`（结构对齐 NCM1 `password_entries`），加解密复用 NCM2 crypto / Vault 原语；是否直接挂 `VaultService` 解锁态由复核定。

### 5.2.1 B 开工阻断点（待 ChatGPT 裁决，施工前必须澄清）

> 只读核对 7-Zip 命令行能力后发现，补充施工约束第 1 条（"密码不进 `-pPASSWORD` 参数、裸 `-p` 经标准输入传递"）与原生 7-Zip CLI 的实际能力存在张力，需裁决后再落码。

- **事实（已核对）**：原生 7-Zip / NanaZip CLI 的密码只能经 `-p<PASSWORD>` 参数传入；留空 `-p` 时由**交互式终端提示**读取（非 stdin 管道）。7-Zip 没有 stdin 管道读密码通道，也没有环境变量密码选项、`--password-file` / `--password-fd` 之类入参。
- **因此**：在 7-Zip CLI 主路线下，"密码完全不出现在进程 argv" 无法由 7z 本身满足；进程短暂可见（`ps` / 进程列表）是该路线下无法消除的面。
- **待裁决选项**：
  1. 接受密码经 argv 传给 7z，改为在其余面隔离——口令不落任务日志 / 任务结果 / 操作记录 / 审计事件 / 错误提示，尝试记录只存计数与成功标记（即约束其余部分照旧，仅放宽"不进 argv"这一条）；
  2. 改用支持 fd/stdin/密码文件的解压后端承载解密，重新评估与"不用纯 Python stdlib 作主解密"的边界；
  3. 其他审核方认可的隔离形式。
- **在裁决前不写 B 功能代码**：避免产出无法满足约束、或把 7z 不支持的 stdin 管道误写成已实现。

### 5.2.2 B 子批次分解（便于逐项独立审核）

- **B-1 7-Zip 解压适配器**：可执行文件定位（配置路径 / 常见位置 / `PATH`）、加密条目识别、候选密码按序、失败分类（密码错误 / 工具缺失 / 损坏 / 不支持算法 / 不完整 / 超时）、口令不进日志与结果；隔离测试用 mock 子进程，不依赖本机真实 7z。
- **B-2 ZIP 密码库持久化**：`zip_password_entries` 新表 + 加密存取；手动新增 / 列表 / 按序 / 停用 / 删除；成功密码可选保存；隔离 SQLite 测试。
- **B-3 嵌套递归与密码继承**：ZIP 递归到最终小说文件；深度上限；优先继承上层成功密码；失败转人工选择；每层可不同密码；复用既有穿越 / 软链 / 限额 / 去重复核。
- **B-4 链路接线与用户入口**：导入链路接线加密包分支；密码输入对话框、保存询问、密码库多选按序、密码库管理页；Windows 实机真实 7z 解压验证。未到 B-4 真实可操作状态，不报告 B 完成。


### 5.3 待复核池模型与入库动作（E）

- 新建待复核条目表（快照 + 复核状态 + 结论 + 审计记录）。
- "通过"按条目来源分流重新走既有入库链路：`unreliable` → 重新解码 / 查重 / 落库；`unsupported`（加密包等）→ 重新解压后入库；重复入库由既有幂等 / 查重兜底，不产生重复记录。
- 源文件后续被移动 / 删除时，条目标"来源不可用"，允许重新处理或拒绝，不伪成功。
- **开工前核对结论（已只读核对 `library/writer.py`）**：现有 `LibraryWriter` 只具备对**已存在 BookRow** 改元数据的能力（`preview_edit / apply_edit / apply_batch / undo`，均 `s.get(BookRow, book_id)` 要求行已存在），**没有新增 BookRow / BookFileRow 的受控创建入口**。待复核通过后的"新建资料"必须在受控入口侧补一个受控创建操作（挂既有 `METADATA_WRITE` 可逆写闸或新增对等操作类型），经 `entry_point.execute` 的模式锁 → 权威快照重读 → 审计前置 intent → 分发链；**不得绕过保护机制直接写数据库**。授权、审计、锁内复核、fail-closed 全部保留。

### 5.4 Schema 迁移

- 新增表与必要列走既有迁移惯例；`SCHEMA_VERSION` 升级；试用库与生产库迁移路径一致，不破坏既有 18 版数据。

## 六、数据模型草案（施工时细化，待复核）

### 6.1 `zip_password_entries`（候选）

`entry_id`(pk)、`cipher`(加密密文)、`note`、`source`、`success_count`、`try_count`、`sort_order`、`enabled`、`created_at`、`updated_at`。不存明文、不存明文占位之外的可读口令。

### 6.2 `review_queue_entries`（待复核池，候选）

`entry_id`(pk)、`task_id`(所属导入任务)、`source_path`、`original_name`、`format`(txt/zip/…)、`sha256`、`size`、`state`(原被挡状态 unreliable/unsupported/skipped/failed)、`reason`、`reject_kind`、`encoding`、`encoding_reliable`、`body_sample`(头尾样本，脱敏后留存)、`review_status`(pending/deferred/rejected/approved)、`conclusion`、`conclusion_note`、`actor`、`book_id`(通过后回填)、`created_at`、`updated_at`、`resolved_at`。

### 6.3 复核处理记录（候选）

`review_log`：`entry_id`、`action`(open/defer/reject/approve/reprocess)、`note`、`actor`、`created_at`；与审计事件互补，留人工处理轨迹。

## 七、UI 与交互草案（施工时细化）

- 主导航新增"待复核"常驻项；密码库管理入口（新增 / 勾选 / 排序 / 改备注 / 停用 / 删除）。
- 加密包导入：密码输入对话框（本次临时密码 / 从密码库多选按序 / 询问保存）；错误分类提示（密码错误、损坏、不支持方式、不完整）。
- 待复核池列表：筛选（状态 / 原因 / 所属任务）；条目详情（正文首尾样本、来源、原因、任务）；操作按钮（通过 / 暂缓 / 不通过 / 重新处理）。
- 历史回看视图：跨批次被挡条目列表 + 所属任务 + 原因。
- 隐私模式：上述视图经脱敏规则，隐藏路径 / 正文 / 标识。

## 八、安全边界（硬约束）

- 密码 / 口令不得明文写入任务日志、操作记录、错误提示、任务结果明细、审计事件；尝试记录仅存计数。
- 所有入库 / 元数据写回经受控 Writer 与保护操作闸；审计前置不可用时阻断写操作。
- 开发 / 测试使用隔离临时目录与隔离试用库；不读取正式库与用户资料；不连真实云端。
- 路径安全：解压条目沿用既有穿越 / 软链 / 去重 / 边界校验；新增嵌套递归不放宽这些校验。

## 九、测试矩阵（对照任务书第六节，施工后逐项落地）

1. 高可读率 + 极少自带 U+FFFD 中文 TXT：不再误杀，正常入库。
2. 真乱码 / 密集替换符 / latin-1 低可读：仍待复核，不自动放行。
3. 普通 ZIP 正常解压。
4. 加密 ZIP（ZipCrypto）手动输入正确密码成功解压。
5. 加密 ZIP（AES / method 99）手动输入正确密码成功解压。
6. 错误密码明确提示"密码错误"，不产生错误解压产物。
7. 未找到 7-Zip 可执行文件时明确提示工具缺失，**不误报密码错误**、不进入密码尝试计数、不产生解压产物。
8. 密码库多选按选择顺序尝试。
9. 嵌套 ZIP 同密码 / 不同密码均可处理。
10. 嵌套层密码错误可继续人工选择密码。
11. 解压失败 / 不完整时原压缩包保留。
12. 密码不出现在日志与操作记录中。
13. 待复核池显示实际被挡资料及具体原因。
14. 待复核资料重启软件后仍存在。
15. 复核通过后才进入正式书库。
16. 暂缓 / 不通过不进入正式书库。
17. 正式书库不重复入库。
18. 历史多批次被挡资料可回看。
19. 隐私模式不泄露路径与正文。
20. 任务中心 / 导入结果显示真实原因。

## 十、回归与交付流程

- 开工：独立功能分支 `feature/<scope>-import-review-loop`；先实现服务层与隔离测试，再接 UI。
- 提交：功能提交与留证提交分开；提供固定 SHA、Raw 源码链接、字节 / 行数 / SHA256 / blob SHA、测试逐项对应与实际结果。
- 测试：定向（编码 / 解压 / 密码库 / 待复核池 / 相关 UI）→ 相邻（复用口径服务）→ 全量 `QT_QPA_PLATFORM=offscreen`；既有平台分支 skip 不转失败。
- 审核闸：等待 ChatGPT 独立审核；通过前不合并 main；不连续堆叠未审核功能。
- 交付：审核合并后在 Windows 本机真实启动，由用户实际完成 TXT / ZIP 导入、待复核、人工确认入库的操作闭环验证。
- 现状分层：服务层实现 / 隔离测试通过 / 打包验证 / 用户试用四层分别登记，不把隔离单测通过说成产品可用。

## 十一、未决项（需复核 / 用户确认）

1. ~~加密 ZIP 解密路线~~（§5.1 已定：7-Zip CLI 主方案，ZipCrypto + AES 均支持）。
2. 密码库存储是否新建专用表（§5.2）：候选建议新建 `zip_password_entries`，待复核确认。
3. 7-Zip 可执行文件的定位策略（配置路径 / 常见安装位置探测 / 打包随附）在 Linux VM 与 Windows 实机分别如何落地。
4. 待复核条目"重新处理"在源文件缺失时的允许操作边界。
5. 密码库管理入口放在设置页还是导入相关页（UI 信息架构）。

## 十二、施工约束（正式审核补充意见，纳入实施约束，不可放宽）

> 主体方案审核通过；以下为开工前补充的硬约束，施工与测试必须逐条满足。

### 12.1 7-Zip 密码安全

- **禁止**把密码拼进 `-pPASSWORD` 命令行参数（避免出现在进程命令行 / 进程列表 / 进程快照）。
- 优先使用裸 `-p`，通过**标准输入（stdin）**安全传递密码；命令行参数只保留非敏感项。
- Windows 与 Linux 均须验证：密码不出现在进程参数、进程列表、任务日志、任务结果、操作记录、错误提示、审计事件中；对外异常原因复用既有 `redact` 脱敏。
- 每个候选密码**独立尝试**，严格按用户选择顺序执行；一次只试一个密码，不批量拼接、不在命令行留痕。
- 尝试记录只存计数与成功标记，不存明文口令。

### 12.2 外部解压安全

- 每个 ZIP 使用**独立隔离暂存目录**（任务级唯一临时目录，条目间不共享）。
- 解压后必须复核：路径穿越、真实路径（resolve 后落在暂存目录内）、符号链接、文件数量、总大小、嵌套深度；任一不过即拒绝该条目。
- 安全复核通过后才允许进入后续导入流程；**不得直接解压到正式书库目录**。
- 解压失败、不完整、超限均**保留原压缩包**；本批不做自动删包，原包删除须用户单独确认。

### 12.3 待复核入库与样本留存

- 受控创建入口见 §5.3 核对结论；不绕过保护机制直接写库，保留授权 / 审计 / 锁内复核 / fail-closed。
- **不将正文样本长期明文存入待复核数据库**：待复核条目只存必要的元数据 / 指纹 / 原因 / 所属任务；正文预览在打开时从隔离来源临时读取，不落待复核表明文长样本。
- 待复核池与正式书库在查询、统计、列表、状态上严格隔离；未通过前不得冒充正式资料。

### 12.4 约束验收

- 上述约束在定向测试中逐条对应用例（进程参数不含密码、stdin 传密、暂存目录隔离、路径 / 链接 / 数量 / 大小 / 深度复核、原包保留、样本不明文落库、受控创建走闸门）。
- 隔离 Linux VM 无头环境与 Windows 实机分别验证 7z 调用链路与口令不落痕。
