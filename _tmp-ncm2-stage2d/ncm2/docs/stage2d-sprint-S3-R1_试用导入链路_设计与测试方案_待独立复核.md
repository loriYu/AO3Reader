# NCM2 · S3-R1 试用导入链路（编码误杀 / 加密压缩包 / 原因可见性 / 被挡条目入口）设计与测试方案（待独立复核，未编码）

> 状态：本稿为试用反馈触发的**编码前方案 / 测试设计**，经独立复核拍板前不修改生产源码、不新增入库写回链路、不触云端、不连正式库。
> 配套现状证据均来自当前 main 源码取证（路径 / 行号见下文）；试用样本实测数据来自隔离 trial 库 `ncm2_trial.db` 与 `D:\Downloads` 下两份源文件，未改动用户正式资料。
> 阶段定位：修复隔离试用版（`--trial`）导入链路上试用暴露的可见问题；不覆盖真实授权绑定链（UV-10 挂账）、真实云端接通、打包安装包、下一项功能开发。

## 一、固定基线与开工核对

| 项 | 固定值 | 开工核对结果 |
| --- | --- | --- |
| 当前 main HEAD | `bf6592473a4b28470d73022554d994e798c0c191` | `git rev-parse HEAD` 一致 |
| 远端 main | `origin/main` | 与本地 HEAD 平齐（`bf65924…`） |
| 工作区 tracked 文件 | — | 干净；仅运行时未跟踪目录 `dev/`、`logs/`、`__pycache__/` 与两份既有待复核方案（UV-7A / 7B，非本批） |
| 既有已关闭批次 | — | 不重开、不改其字段与行为；R1-1 分级打星扫描仍为服务层 dry-run，未接 UI |

开工基线一致；本批不覆盖、不回退既有提交。

## 二、背景与反馈来源

隔离试用版（`main.py --trial`，独立数据根 `data_ncm2_trial`、独立库 `ncm2_trial.db`，与生产根 disjoint 校验）试用期间，用户连续反馈三条导入链路问题，另归并出一个入口缺口：

1. **正常中文 txt 被挡**：导入一本可读的中文 txt，结果 state=`unreliable`（待复核），未入库；用户在界面找不到待复核条目。
2. **加密 zip 全不支持**：导入一个 zip，20 个文件条目全部判"不支持 / 加密条目：本批不解密解压"，解压 0 产物。
3. **原因不可见**：多处条目只显示兜底"未知 / 未知原因"，具体理由在界面上看不到，需进详情或翻后台记录才可知。
4. **（归并）被挡条目无常驻入口**：`unreliable / unsupported / skipped / failed` 条目只留在导入结果弹窗，待整理页看不到。

本轮只做只读取证与方案设计，**尚未改任何代码、未开新功能分支、未提交**。

---

## 三、问题 A：正常中文 txt 被编码规则误判为待复核

### 3.1 实测样本（事实记录）

- 文件：`D:\Downloads\《（综漫同人）硝子想要退休》作者：什锦雪球.txt`
- 大小：4,039,191 字节；编码探测结果 `utf-8-sig`（带 UTF-8 BOM）。
- 可读性：可读率约 0.9994，CJK 字符占比约 83%；正文开头 / 结尾均为正常中文。
- 替换符：全文仅 2 个 U+FFFD（`�`，对应字节 `ef bf bd` 为源文件写死的丢字字符，**非本次解码产生**）；占比约 0.00005%。
- 任务结果：state=`unreliable`，`encoding_reliable=False`，`needs_confirm=True`；`books` / `book_files` 表 0 行，仅任务结果留痕。

### 3.2 现状取证（源码路径 / 行号）

- 编码判定：`src/ncm2/library/ingest/encoding.py`
  - `_assess_reliable(encoding, text, fffd)`（:82-88）：**首行 `if fffd > 0: return False`（:83-84）一票否决**，随后才计算可读率。
  - 可读率门槛：`_RATIO_GB18030 = 0.60`、`_RATIO_LATIN1 = 0.70`（:78-79）。
  - BOM 分支（:103-108）与 UTF-8 快捷分支（:121-127）口径不一致：快捷分支要求 `fffd == 0` 才返回（:122），BOM 与 fallback 分支把含替换符文本交给 `_assess_reliable` 被一票否决。
- 入库分流：`src/ncm2/library/ingest/service.py`
  - `_process_one` 解码后判断 `if not decoded.reliable:`（:335）→ 返回 `STATE_UNRELIABLE`（:336-342），原因写死为"编码可信度不足（疑似乱码 / latin-1 兜底可读性不达门槛），未入库，待人工复核"（:341），不写 `books` / `book_files`。
- 结果序列化：`src/ncm2/library/ingest/handler.py:68` `asdict(it)`；`detail_json.results` 每条带 `reason / reject_kind / encoding / encoding_reliable` 等全字段（`models.py:84-114`）。

### 3.3 根因

`_assess_reliable` 把"含任意替换符"等价于"不可信"，不区分：
- 替换符是**源文件自带的个别丢字**（占比极低、可读率高），还是
- **解码失败 / 乱码**造成的替换符密集分布；
也不看编码来源是严格 UTF-8 / GB18030 成功，还是 `latin-1` 任意字节兜底。

高可读率 + 极个别自带丢字的正常文本被整份挡下，属于规则过严导致的误杀。

### 3.4 修改方案（待独立审核拍板）

1. **可信度改双门槛判定**（仍在 `encoding.py` 内收口，下游复用方自动继承，不改调用方签名）：
   - 同时计算"可读率"与"替换符占比"（`fffd / 总字符数`），不再 `fffd > 0` 直接否决。
   - 非 `latin-1` 兜底（UTF-8 / GB18030 / UTF-16 等常见编码解码成功）：可读率 ≥ 既有 GB18030 门槛，且替换符占比 ≤ **候选阈值（待审核定值，初议 ≤ 0.5%）** → `reliable=True`；否则 `reliable=False`。
   - `latin-1` 兜底仍从严：可读率 ≥ `_RATIO_LATIN1`，替换符占比门槛更严（候选阈值待审核），不达即 `reliable=False`。
   - NUL、控制字符的既有惩罚与不可靠判定保留，不因本次放宽而放行。
2. **证据随结果带出**：`DecodedText` 增加可选诊断字段（替换符计数、可读率、判定档位；增量字段，不破坏既有构造与旧调用方）；`service.py` 的 unreliable 原因文案附具体证据（可读率 / 替换符占比 / 编码来源），便于界面展示与人工复核。
3. **口径统一**：BOM 分支、UTF-8 快捷分支、fallback 分支统一走同一个 `_assess_reliable`，消除三处口径不一致。
4. **状态机不变**：`reliable=False` 仍走 `STATE_UNRELIABLE`、不自动入库；本次只调整"什么算不可靠"，不新增自动放行入库路径。

### 3.5 不放宽的红线（fail-closed）

- 真乱码（可读率低、替换符密集、`latin-1` 兜底不达门槛）仍必须判 `reliable=False`，既有不可靠用例不得退化为放行。
- 不凭单个替换符计数就放行；占比门槛 + 可读率双条件同时满足才可信。
- 不在 UI 层补造可信度结论；判定只发生在 `encoding.py`。

### 3.6 新增 / 保留测试（候选位置：`tests/test_ingest_pipeline.py`，编码纯函数用例可下沉到编码模块测试）

- 新增：高可读率正文 + 极个别自带 U+FFFD（占比低于候选阈值）→ `encoding_reliable=True`、`STATE_INGESTED`。
- 新增：可读率达标但替换符密集（占比超阈）→ 仍 `STATE_UNRELIABLE`、不建书记录。
- 新增：`latin-1` 兜底低可读样本仍 `STATE_UNRELIABLE`（既有 `test_low_readable_bytes_marked_unreliable` 保留）。
- 保留既有：`test_utf8_text_reliable`、`test_gb18030_text_reliable`、`test_utf16_bom_reliable`、`test_utf8_bom_normal_reliable`、`test_utf8_with_nul_marked_unreliable`、`test_utf8_bom_with_control_chars_marked_unreliable` 全部通过。

### 3.7 联动回归面（同一 `decode_bytes` / `reliable` 口径的复用方）

放宽判定须在以下复用方回归，确认行为不退化：

- `rules/service.py:67`、`library/completion_scan_service.py:127`、`library/ad_clean_service.py:265/350/451`、`library/rating_scan_service.py:323/332/418`、`library/preview_service.py:121/253/317`、`library/clean_service.py:216/296`、`library/ingest/service.py:330`。

---

## 四、问题 B：加密 zip 全部条目判"不支持"

### 4.1 实测样本（事实记录）

- 文件：`D:\Downloads\【旧城整理】男女主双商在线.zip`
- 条目：21 个（1 目录 + 20 个 txt）；20 个文件条目 `flag_bits = 0x1`（传统 ZipCrypto 加密位），`compress_type = 8`（deflate）。
- 不喂密码读取直接抛 `RuntimeError: File is encrypted, password required`；当前解压 0 产物。
- 条目文件名在压缩包内为 GBK 编码，被 stdlib 按 cp437 解成 mojibake（即便后续支持解压，文件名编码还原也需单独处理）。

### 4.2 现状取证（源码路径 / 行号）

- 加密判定：`src/ncm2/library/ingest/archive/safety.py:29-31` `is_encrypted_member`（`flag_bits & 0x1`）。
- 解压主循环：`src/ncm2/library/ingest/archive/zip_extractor.py:177-179` 命中加密条目即 `skipped.append((name, "加密条目：本批不解密解压"))`，不进入 `_stream_extract`。
- 条目结果归类：`service.py:944-968` 把 skipped / failed 转成 `STATE_UNSUPPORTED` / `STATE_FAILED`，`reject_kind` 由 `_member_skip_kind` 归类（:892-897）。

### 4.3 能力缺口（事实）

- 当前解压链路未实现**密码解压**（无密码接收、无解密流、无密码留存策略）。
- 未区分加密算法：传统 ZipCrypto 与 WinZip AES（method 99）尚未分别识别。
- 条目名 GBK / cp437 编码还原未处理。

### 4.4 分档方案（待审核 / 待拍板优先级）

**B1（保守展示收口，本批可做，不新增解密能力）**
- 加密条目拒绝原因文案补全为明确可读的"压缩包已加密，当前版本暂不支持密码解压"，与其他 `unsupported`（RAR / 7z / 嵌套归档等）在 `reject_kind` / 文案上区分。
- 列表 / 结果弹窗直接展示该原因（衔接问题 C 的展示收口）。
- 不尝试空密码、不静默跳过为"成功"。

**B2（密码解压能力迁入，是否本批开工待拍板）**
- 接收任务级密码（界面 / 任务参数传入），流式解密解压，沿用现有分块限额、路径穿越 / 软链 / 去重 / 安全校验。
- 密码不回显、不落库留痕、不写进任务结果明细；任务完成后内存释放。
- 条目名按压缩包声明编码（UTF-8 位 / GBK 兜底）还原。
- WinZip AES（method 99）单独识别为"暂不支持的加密算法"，不与 ZipCrypto 混为一谈。
- 边界：仍不接入 RAR / 7z / tar / gz / EPUB / MOBI / PDF / AZW。

### 4.5 待澄清（不替用户臆想）

1. 该加密 zip 用户手上是否有解压密码？1.0 中是弹窗输密码，还是无需密码直接解开？
2. 用户日常导入的压缩包，多数带密码还是普通包？
3. 若 B2 开工，密码输入入口放在导入弹窗还是任务级重试？

### 4.6 测试（候选位置：`tests/test_ingest_archive.py` / `test_archive.py`）

- B1：构造加密 ZipCrypto 条目（不喂密码）→ 结果 `STATE_UNSUPPORTED`，原因文案含"加密"、与 RAR 等其他 unsupported 可区分；不产生解压产物。
- B2（若开工）：喂正确密码解压成功；错误密码判失败且不产半成品；限额 / 路径穿越 / 软链既有安全用例不退化；密码不出现在任务结果明细。

---

## 五、问题 C：失败 / 待复核原因在界面不可见

### 5.1 现状取证（源码路径 / 行号）

- 兜底文案：`src/ncm2/ui/presentation.py:49` `_FALLBACK_REASON = "未知原因"`；`error_text()`（:224-233）空值回退该兜底。
- 任务中心列表：`src/ncm2/ui/pages/tasks_page.py:257-278`，结果摘要取 `result_summary or message`，错误信息列取 `error_code + error_message`（空则 `"—"`，:265/267）；**单条 `results[*].reason` 不在列表展示**，需打开"详情"对话框（:122-166）看 `result.detail`。
- 导入任务表：`src/ncm2/ui/pages/import_page.py:412-432`，说明列取汇总 + `error_message`，不含单条原因；导入结果弹窗 `_item_line`（:199-213）已取 `reason`，但该弹窗只能从"看上一批结果"进入。
- 后台数据完整：`detail_json.results` 每条含 `reason / reject_kind / encoding_reliable / completion_reason`（见 3.2），展示层存在未接全的情况。

### 5.2 三类"未知"必须拆分（现状混淆点）

1. **状态未知**：完结 / 连载推断不出（`completion="未知"`），属未判断出来，不是故障。
2. **原因缺失（后台未记录）**：后台确实没有留下原因，此时应老实显示"系统未记录原因"，不写"未知原因"。
3. **展示缺口（后台有、界面没接出）**：后台有 `reason` 但界面未展示，属要修的缺陷，不得兜底成"未知"。

### 5.3 修改方案（待审核）

1. **条目旁直接可见原因**：跳过 / 待复核 / 失败 / 挂起条目，具体原因在对应列表 / 条目行直接展示，不强制进详情；原因按 `reject_kind` 标签 + `reason` + 编码 / 信号证据多级拼接。
2. **兜底文案拆分**：`presentation.py` 区分"未记录原因"与"读取失败 / 异常"两类兜底；不再笼统输出"未知原因"。状态未知（完结推断）与原因未知在文案上分开标注。
3. **取数统一**：任务中心、导入结果、资料 / 详情页对 `results[*]` 的原因字段取数口径对齐；隐私模式沿用既有 `PresentationController` 脱敏规则，不旁路泄露书名 / 路径 / 正文。
4. **纯展示层**：不改后台写入字段、不改状态机、不新增写回。

### 5.4 测试（候选位置：`tests/test_ui_import_d83.py`、`tests/test_ui_tasks.py` 族、`test_d6_d_ui_presentation.py`）

- 构造含 `reason / reject_kind` 的任务结果，断言列表行与结果弹窗展示具体原因，不出现"未知原因"兜底。
- 构造后台无 `reason` 的条目，断言显示"系统未记录原因"类文案，而非"未知原因"。
- 隐私模式开启时，原因经脱敏规则输出，不泄露书名 / 路径。
- 既有展示层 / 隐私用例保留通过。

---

## 六、问题 D：被挡条目无常驻入口

### 6.1 现状

- `STATE_UNRELIABLE / UNSUPPORTED / SKIPPED / FAILED` 条目只留在任务结果 `detail_json.results`；导入页"看上一批结果"弹窗可回看（`import_page.py:377-398`）。
- 待整理页 `pending_page.py:179` 数据来自 `PendingService.list_pending`，只列已入库 `books.needs_confirm=True` 的条目；被挡条目未入库，因此不出现在待整理页。

### 6.2 方案（待拍板）

**D1（只读常驻回看，本批可做）**
- 在任务中心 / 导入结果侧提供持久可见的"未入库 / 被挡"视图，从 `task_results.detail_json` 只读回看各状态条目及原因；不写 `books`、不新增入库动作。
- 与问题 C 的原因展示收口合并落地。

**D2（被挡条目纳入人工复核工作流，超出本批只读 dry-run 边界，挂后批）**
- 支持对被挡条目人工复核后重试 / 放行；涉及写回链路与授权绑定，须单独立项、独立审核。

### 6.3 待拍板

本批先做 D1（只读可见）；D2 待授权绑定链（UV-10）与入库写回链路就绪后再排期。

---

## 七、跨问题统一边界

- 不引入 Writer / 数据库写回 / 文件写入 / 云端调用；本批除既有隔离 trial 运行产物外，不产生新的持久化写入。
- 不改变既有字段、状态机与计数口径；不改已关闭批次；1.0 原样保留不动。
- 分级打星扫描（R1-1）仍为服务层 dry-run，未接 UI；本批不把它接到界面。
- 不连真实云端、不读不写正式库与用户资料；隔离 trial 库独立 disposable。
- 不在本批做 apply 回填、打包独立安装包、启动下一项功能开发。
- 可用性分层登记：服务层实现 / 隔离测试通过 / 打包验证 / 用户试用四层分开，不把隔离单测通过说成产品可用。

## 八、优先级建议与待拍板清单（供审核与用户确认）

建议按"能不能导入、看不看得见原因"排序：

| 序 | 事项 | 档位 | 是否本批开工 | 前置拍板 |
| --- | --- | --- | --- | --- |
| A | 编码误杀：低占比自带替换符 + 高可读率不误杀 | 规则收口 | 建议本批 | 替换符占比候选阈值定值 |
| C | 原因可见性：后台原因接出界面、兜底文案拆分 | 纯展示 | 建议本批 | — |
| D1 | 被挡条目只读常驻回看 | 只读展示 | 建议本批 | — |
| B1 | 加密条目文案明确化 | 纯展示 | 建议本批 | — |
| B2 | 密码解压能力（含 AES 识别、文件名还原） | 新能力 | 待拍板 | 4.5 三项澄清；优先级排在 A/C/D1 之后 |

待用户 / 审核确认：
1. A 的替换符占比门槛取值（初议非 latin-1 ≤ 0.5%、latin-1 更严；待复核）。
2. B2 是否迁入、迁入时点；加密包在用户日常导入中的占比。
3. 问题 C 中用户主要在哪些页面看到"未知原因"（导入结果弹窗 / 任务中心 / 资料列表详情），以优先接出对应页面。

## 九、回归测试安排（开工后执行，当前未编码）

- **定向**：编码判定、导入流水线、归档解压、导入 / 任务 / 待整理 UI、呈现层隐私用例。
- **相邻**：复用同一 `decode_bytes` 口径的 clean / ad_clean / completion_scan / rating_scan / preview / rules 服务。
- **全量**：`QT_QPA_PLATFORM=offscreen` 下全量 pytest；记录通过 / 跳过 / 失败计数，既有平台分支 skip 不转为失败。
- 功能代码与留证分两次提交；Raw 指纹按 commit SHA 固定核验；跨环境以 git blob SHA 逐字节比对为准。
- 审核通过前不合并 main；合并、打包、启动交付按既有分支—审核—合并—试用流程另起闭环。
