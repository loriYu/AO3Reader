# D8-6 · 可用版冲刺第一批：本地正文只读预览（含差距盘点 / 最短路径 / 验收标准）

> 基线：NCM2 `8ddc968c235e9fe9c52fd7a6cab267e326df8bd8`（推送前本地与 origin/main 一致；A26 R8-R2-R1-R1-R1 已冻结）。
> NCM1 参考源码固定 SHA `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（`_tmp-ncm1-source-audit/`）。
> 性质：可用版冲刺第一批。先做 NCM1→NCM2 真实功能差距盘点（四档），给出最短可用路径与第一版验收标准；再选当前最能推进可用版的本地只读低风险项直接施工——**本地当前版本 TXT 正文首尾样例只读预览**。本批不写库、不动文件、不触发归档/清洗/云端动作。
> 状态：停在待 ChatGPT 独立复核。本批通过只代表 D8-6 关闭，不代表 NCM 2.0 整体可用、不代表历史标签已恢复、不代表正式回填已获授权；不销账挂账①，不启动 R9 / C2 / D11。

## 一、NCM1→NCM2 真实功能差距盘点（四档口径）

> 对照依据：NCM1 功能库存 `_tmp-ncm1-source-audit/inventory/NCM1_FEATURE_INVENTORY.md`；NCM2 现状与六档口径沿用 `stage2d-impl_D8-4_全量迁移矩阵核对_缺口与下一批规划.md` §1.2、§2。未在隔离环境实测的能力不标“已真实可用”；占位 / Mock 不标已迁入。下表为本冲刺视角的归并，逐条缺口细节以 D8-4 §2 与映射表为准。

### 1.1 已真实实现，可实际使用（S1，隔离库 + 隔离目录有证据）

| 业务链路 | NCM2 落点 | 证据 |
|---|---|---|
| 资料列表 / 筛选 / 排序 / 分页 / 列显隐·列序·列宽持久化 / 关键字搜索 | `library/reader.py`、`ui/pages/library_page.py` | `test_library_reader_d82.py`、`test_ui_library_d82.py`、`test_library_reader.py` |
| 详情只读汇总（字段 / 简介 / 标签 / 状态） | `ui/pages/detail_page.py`、`LibraryReader.get_detail` | `test_library_reader.py`、`test_ui_library_d82.py` |
| 待整理确认与决议（候选对照、同书/不同书决议、授权审计门禁） | `library/pending_service.py`、`ui/pages/pending_page.py` | `test_pending_service.py`、`test_ui_pending.py` |
| 本地导入 TXT / ZIP（递归枚举、批次结果回看、最近任务确定性） | `library/ingest/` | `test_ui_import_d83.py`、`test_ingest_pipeline.py`、`test_d7_f1_local_ingest_chain.py` |
| 元数据写回（书名 / 作者 / 完结 / 标签 / 简介 / 星级） | `library/writer.py`、`core/metadata_gateway.py` | `test_writer_metadata.py`、`test_writer_*` |
| 任务中心只读观察（状态 / 进度 / 结果回看） | `library/tasks_reader.py`、`ui/pages/tasks_page.py`、`tasks/` | `test_tasks.py`、`test_scheduler.py`、`test_task_entry_integration.py` |
| 归档条目只读浏览 + 版本历史 + 按需异步只读核验 | `library/archive_service.py`、`library/archive_probe.py`、`ui/pages/archive_page.py` | `test_ui_archive_d85.py`、`test_archive_service.py`、`test_archive_probe_c2r1.py` |
| Vault 加密条目、本地快照备份 / 回滚 | `security/vault.py`、`core/snapshot_backup.py` | `test_d7_e4_crypto_vault.py`、`test_d7_f5_backup_restore_rollback.py` |
| 基础安全与任务机制（入口 / 许可 / 审计 / 状态机 / 恢复） | `security/`、`tasks/` | 见 D8-4 §5.2 证据索引 |
| 规则诊断页 + 规则词库管理页（用户规则持久化 / 范围过滤 / 装配接通） | `rules/rule_store.py`、`ui/pages/rules_diagnosis_page.py`、`rules_library_page.py` | `test_ncm2_c1_rule_*.py` |

### 1.2 部分实现，尚缺关键业务链路（S2 骨架 / Mock，未闭环）

- 归档写入 / 校验 / 替换留痕、清洗闭环编排（内存 Mock）、精洗复核服务持久化；云端只读对账引擎、上传 / 删除编排（Mock）；身份 / 版本留痕；标签解析 / 完结入库探测 / 归一；任务恢复与重试机制；审计事件留痕；待整理原因基础标记（细分枚举未迁）；内置清洗规则元数据常量。
- 云端传输当前均为内存 Mock：`CLOUD_UPLOAD / SYNC / DELETE` 未开放，无真实 HTTP 分片 / 回读核验 / 对账页 / 账户管理。

### 1.3 完全未迁入（S4，后置或待授权）

- 回收站 / 待删区 / 待删队列（高风险，闸门 D 前置）；FTS 全文检索（现 SQL `LIKE`）；区间筛选控件；统计首页 / 仪表盘卡片；查重分组对照（D11）；四项高级版本动作；多卷 / 番外合并；整库大批量投递；旧版遗留名修正；CSV / JSON 导出；设备同步；索引 / OPDS / 发布产物；设置页；密码库 / 账户 / 规则表单 UI；云端真实传输 / 对账 / 账户；EPUB / MOBI / PDF / AZW 解析；RAR / 7z 等压缩后端。

### 1.4 因安全 / 数据 / 环境条件暂不能启用（S5 / S6）

- **S5 暂缓**：监控目录 watcher、启动定时检查、任务续跑（待核实是否夹带云端触发 / 授权继承）。
- **S6 明确不支持**：百度分享导入 / 百度账号；RAR / 7z / iso / tar / gz / bz2 / xz 解压；EPUB / MOBI / PDF / AZW / AZW3 解析（安全校验未通过前维持 unsupported）。

### 1.5 阻止承担日常书库管理的关键缺口（按日常链路排序）

1. 详情页看不到正文，无法在整理 / 核对时判断书名 / 简介 / 版本是否与内容相符——本批补齐本地 TXT 首尾样例只读预览。
2. 待整理识别归组对照、原因细分归类、完结扫描后台化（本地写回，须走授权 + 审计 + 可回退）——下一候选。
3. FTS 检索、区间筛选、统计卡片（浏览效率项）。
4. 回收站 / 待删队列、查重对照、高级版本动作（高风险 / 后置，闸门前置满足后再排）。
5. 云端真实传输与对账（挂账①闸门生产接入前置，本轮不接通）。

## 二、最短可用路径（本地 / 离线优先，不扩云端）

> 原则：先打通“导入 → 浏览 → 详情核对 → 待整理确认 → 本地写回留痕”的本地闭环；高风险删除、云端、正式库写入后置；每块经隔离库 + 隔离目录验证，不连正式资料。

1. **D8-6（本批）**：本地当前版本 TXT 正文首尾样例只读预览，详情页核对可用。
2. **下一候选（本地写回，需门禁）**：待整理识别归组对照 + 原因细分枚举对齐 NCM1 `reasons.py` + 完结扫描本地任务化；写回经统一入口 + `METADATA_WRITE` 许可 + 审计，预览先行、可回退。
3. **浏览效率余项（本地只读）**：区间筛选控件、统计卡片穿透挂载、FTS 检索（性能项，依赖台账模型与百万级实测）。
4. **整理闭环后置**：查重分组对照（D11）、四项高级版本动作、多卷合并、精洗复核 UI 与清洗实写闭环。
5. **高风险 / 云端最后**：闸门生产接入（挂账①）→ 云端上传 / 核验 / 补缺 → 删除工作流与回收站 → 对账与账户；前置未满足前维持 fail-closed。

## 三、第一版可用版验收标准（本地闭环视角）

- **导入**：本地 TXT / ZIP 可导入隔离库，批次结果可回看，未知真实状态原样展示（已 S1）。
- **浏览**：列表可搜索 / 筛选 / 排序 / 分页 / 配列；详情可看字段、简介、标签与正文首尾样例（本批补齐正文样例）。
- **核对**：待整理候选对照可看，确认 / 决议经授权 + 审计；不确定项不标已确认。
- **写回**：元数据写回可预览、可留痕、可撤销；失败不回写；审计不可用 fail-closed。
- **边界**：全程本地离线；不自动云同步；缤纷 S3 暂停；不绕授权 / 审计 / 锁 / fail-closed；不连正式库 / 正式资料目录 / 云端。
- **测试口径**：Linux 定向 + 全量回归真实通过；Windows / NTFS 未跑则如实标注，不以 Linux 冒充。

## 四、本批施工范围（D8-6 本地正文只读预览）

### 4.1 已做

- 按资料标识定位**当前版本**登记的本地路径（`BookVersionRow` status=current，回退 `BookFileRow`）；路径先经 `PathGuard` 限定在 library / archive / temp 根内复核。
- 只读受限字节：开头 `HEAD_BYTES`（64 KiB）、结尾 `TAIL_BYTES`（16 KiB）；不把整本载入内存；开头截 `HEAD_CHARS`（800）、结尾保留最后 `TAIL_CHARS`（400）字符。
- 复用既有 `ingest/encoding.py` `decode_bytes` 自动识别编码；`ok`（样例是否读出）与 `reliable`（解码可信度）分开表达。
- 详情页新增“正文预览”只读区块；装配真实 `PreviewService`；无服务 / 无资料 / 文件缺失 / 越界 / 目录 / 读取失败分别给占位或错误文案；路径脱敏沿用既有 `PresentationController`（未装配时回落原路径）。
- 不可用情形一律 `ok=False` 带原因，不写库、不动文件、不触发归档 / 清洗 / 云端。

### 4.2 明确不做（本批排除，列入后续缺口）

- 归档包内条目正文预览；EPUB / MOBI / PDF / AZW 等解析后端；手动编码切换下拉；正文编辑；整本载入；云端预览；FTS 检索；任何写回 / 删除 / 覆盖动作。

### 4.3 变更文件清单

**源码（新增）**

| 文件 | 说明 |
|---|---|
| `src/ncm2/library/preview_service.py` | `PreviewService.preview(book_id) -> BookPreview`：本地路径解析 → 守卫复核 → 受限首尾字节读取 → 编码识别 → 结构化结果；失败 / 越界 / 缺失 / 目录一律 `ok=False`。 |

**源码（修改）**

| 文件 | 逐项 diff 说明 |
|---|---|
| `src/ncm2/library/models.py` | 新增 frozen dataclass `BookPreview`（ok / book_id / path / encoding / size / head / tail / note / reliable）。 |
| `src/ncm2/ui/pages/detail_page.py` | 构造新增可选 `preview_service`；`load_detail` 后 `_render_preview(book_id)` 渲染只读预览区块；失败文案经 `_pres_error_text` 回落。 |
| `src/ncm2/ui/main_window.py` | 构造新增 `preview_service=None` 并透传 `DetailPage`。 |
| `src/ncm2/ui/app.py` | 装配 `PreviewService(db, self.context.paths)` 并传入 `MainWindow`；保留原 CRLF 行尾。 |

**测试（新增）**

| 文件 | 用例 |
|---|---|
| `tests/test_preview_service.py` | 9 例（见 §5.1）。 |
| `tests/test_detail_preview_ui.py` | 3 例（见 §5.1）。 |

**文档**：本交付说明；映射表 D3 / D4 行、专题矩阵 09 条目更新；Linux 定向 / 全量结果与 Windows 未运行记录。

## 五、测试与证据

### 5.1 新增测试名称与调用路径

服务层（`PreviewService.preview` → `_resolve_local_path` → `PathGuard.resolve` → `_read_bounded` → `decode_bytes` → `BookPreview`）：

| 用例 | 覆盖点 |
|---|---|
| `test_preview_service.py::test_utf8_small_file_head_readable` | UTF-8 小文件开头样例可读、编码 utf-8、reliable=True、尾样例为空。 |
| `test_preview_service.py::test_utf8_large_file_tail_present` | 大于开头预算的文件，结尾样例保留最后章节。 |
| `test_preview_service.py::test_gbk_content_decoded_readable` | GB18030 中文自动解码可读、编码 gb18030、reliable=True。 |
| `test_preview_service.py::test_missing_local_file_not_ok` | 本地文件缺失 → `ok=False`，原因“本地文件缺失”。 |
| `test_preview_service.py::test_path_outside_guard_rejected` | 越出守卫根 → `ok=False`，原因“路径复核拒绝”。 |
| `test_preview_service.py::test_no_record_not_ok` | 无版本 / 文件记录 → `ok=False`，原因“无本地文件记录”。 |
| `test_preview_service.py::test_empty_file_served_empty` | 空文件 → `ok=True`，首尾为空、不抛编码错误。 |
| `test_preview_service.py::test_fallback_to_file_record_path` | 无当前版本时回退文件记录路径。 |
| `test_preview_service.py::test_blank_book_id_not_ok` | 空 book_id → `ok=False`，原因“缺少资料标识”。 |

UI 接线（`MainWindow` → `DetailPage.load_detail(BookDetail)` → `_render_preview(book_id)` → `PreviewService.preview`，真实隔离库 + 隔离目录，offscreen）：

| 用例 | 覆盖点 |
|---|---|
| `test_detail_preview_ui.py::test_preview_rendered_into_detail_page` | 真实服务装配后，开头样例进入详情页预览区块（含“—— 开头 ——”）。 |
| `test_detail_preview_ui.py::test_missing_file_shown_in_detail_page` | 文件缺失时预览区块显示“本地文件缺失”。 |
| `test_detail_preview_ui.py::test_preview_service_absent_shows_placeholder` | 未装配服务时显示“正文预览未接入”占位。 |

> 上述 UI 用例走真实 `DetailPage.load_detail` 最终准入渲染链路，不是只测 `_hash_file_stream` / 辅助函数；服务层用例直接调真实 `PreviewService` + 隔离 `Database`，非测试模拟函数。

### 5.2 真实测试结果

- **Linux 定向**：70 passed（预览服务 9 + 预览 UI 3 + 既有详情 / 列表 / 待整理 / 应用装配回归 58）。结果见 `stage2d-impl_D8-6_本地正文预览_Linux定向_result.txt`。
- **Linux 全量**：1618 passed, 2 skipped, 0 failed（2 skipped 为既有 Windows 专用用例，Linux 按设计跳过；107 warnings 为既有告警）。结果见 `stage2d-impl_D8-6_本地正文预览_full_regression.txt`。
- **Windows / NTFS**：**未运行**，如实记录于 `stage2d-impl_D8-6_本地正文预览_windows_未运行记录.txt`；Linux 结果不替代 Windows 验证。

## 六、边界与未销账事项

- 只读：不回填、不撤销、不写数据库；不修改 Writer / ORM / 正式 DB / Cloud；不连 NCM1 / NCM2 正式库、正式资料目录或云端；不接触缤纷 S3，不上传 / 删除 / 迁移 / 覆盖任何文件。
- 不重开 D8、P1-B、A26 R1–R8 等已通过批次；不启动 A26 下一批、不启动广告 C2、不启动 D11。
- 挂账①生产授权绑定未接通：生产形态继续 fail-closed；本批不接通生产可信上下文、不解除 fail-closed。
- R7 674 条 L5 记录仍为 unverified，本轮未标记为可信，未形成稳定身份映射接入。
- 本批为隔离 SQLite + 隔离目录验证；真实库 / 归档 / 备份本轮不可达，真实使用率与编码覆盖未在真实资料上实测。
- 状态：待 ChatGPT 独立复核；下一候选须经明确授权后再开工。

## 七、交付链记录（收口笔回填）

- 基线 HEAD：`8ddc968c235e9fe9c52fd7a6cab267e326df8bd8`（= origin/main）。
- 业务提交：`67fa5cf2a80119c5d7d24d5b40d768a5f78dc8a3`，父提交 = 基线 `8ddc968`。
- 收口提交：`0c292b0393eda40ef0176009142b4ae46863daec`（收口笔，父 = 业务提交 `67fa5cf`）；其后为文档自指回填 / 定稿笔（均无业务改动，SHA 见 `git log`）。
- 父子关系：`8ddc968 → 67fa5cf（业务）→ 0c292b0（收口）→ 文档定稿笔`；最终 HEAD 以 `git rev-parse HEAD` 为准。
- Raw 核验：13/13 通过，逐文件 HTTP / 字节数 / SHA-256 / Git blob 比对见 `stage2d-impl_D8-6_Raw指纹核验记录.md`；该记录自身 blob 指纹按口径不回填本说明。

## 八、D8-6-R1 复核整改：详情页正文预览隐私脱敏

> 基线：`6539e9a172bdfb04fe65ac2b53d823b75f79a088`（D8-6 最终 HEAD = origin/main）。
> 缺陷（ChatGPT 独立复核指出）：`DetailPage._render_preview()` 在隐私模式下仍把原始 `head` / `tail` 正文样例、路径与 `note` 直接渲染进预览区块，绕过 `PresentationController` 隐私规则；失败场景亦可能回显含路径 / 异常的原始错误。

### 8.1 整改内容

- 隐私分支：当 `self._pres is not None and self._pres.privacy_enabled` 时，预览区块直接显示 `PresentationController.preview_hidden()`（`PRIVACY_PREVIEW = "正文内容已隐藏"`），**不再调用 `PreviewService.preview` 取回正文样例**，首尾样例、路径、`note` 均不进入页面。
- 失败脱敏：隐私模式下不在取回正文前分支返回隐藏提示，避免把 `本地文件缺失` / 路径 / 原始异常文案透出；预览失败的隐私展示沿用既有 `_pres_error_text` 通用兜底。
- 切换即时刷新：复用既有 `DetailPage.refresh_presentation()` → `load_detail` → `_render_preview` 链路；每次渲染实时读取 `privacy_enabled`，关→开清除先前已展示正文，开→关重新展示当前资料样例。主窗 `set_privacy_mode` 遍历各页刷新的既有链路未改。
- 无旁路泄露：预览区块未设 tooltip；正文样例不写入状态栏、日志或其他 UI 旁路。`PreviewService` 只读实现、Writer、ORM、DB、Cloud 均未改动。

### 8.2 变更文件

| 文件 | 逐项 diff 说明 |
|---|---|
| `src/ncm2/ui/presentation.py` | 新增占位常量 `PRIVACY_PREVIEW = "正文内容已隐藏"` 与转发方法 `preview_hidden()`；既有脱敏接口未改。 |
| `src/ncm2/ui/pages/detail_page.py` | `_render_preview` 增加隐私分支：隐私开启隐藏提示并跳过取回正文；隐私关闭恢复既有首尾样例渲染。 |
| `tests/test_detail_preview_ui.py` | 新增 6 例真实 UI 隐私反向用例（见 §8.3）。 |

### 8.3 新增测试名称与调用路径

走真实 `DetailPage` + `PresentationController.set_privacy_mode` + `refresh_presentation()` 刷新链路（offscreen，隔离库 + 隔离目录），非只测字符串辅助函数：

| 用例 | 覆盖点 |
|---|---|
| `test_detail_preview_ui.py::test_privacy_off_shows_sample` | 隐私关闭：开头 / 结尾样例与文件名正常展示。 |
| `test_detail_preview_ui.py::test_privacy_on_hides_sample` | 隐私开启：首尾样例、文件名、路径均不出现，仅显示隐藏提示。 |
| `test_detail_preview_ui.py::test_toggle_off_to_on_clears_body` | 关→开：切换后即时清除先前已展示正文，仅留隐藏提示。 |
| `test_detail_preview_ui.py::test_toggle_on_to_off_restores_body` | 开→关：切换后重新展示当前资料首尾样例。 |
| `test_detail_preview_ui.py::test_privacy_on_no_leak_via_tooltip_or_text` | 隐私开启：`toolTip()` 为空，文本 / 路径 / 样例均不泄露。 |
| `test_detail_preview_ui.py::test_privacy_on_failure_hides_without_raw_error` | 文件缺失 + 隐私开启：仅显示隐藏提示，不回显文件名 / 路径 / “本地文件缺失”原始错误。 |

### 8.4 真实测试结果

- **Linux 定向**：46 passed（预览 UI 9 + 预览服务 9 + 既有隐私 / 呈现回归 28）。结果见 `stage2d-impl_D8-6-R1_本地正文预览隐私脱敏_Linux定向_result.txt`。
- **Linux 全量**：1624 passed, 2 skipped, 0 failed（2 skipped 为既有 Windows 专用用例；107 warnings 为既有告警）。结果见 `stage2d-impl_D8-6-R1_本地正文预览隐私脱敏_full_regression.txt`。
- **Windows / NTFS**：**未运行**，如实记录于 `stage2d-impl_D8-6-R1_本地正文预览隐私脱敏_windows_未运行记录.txt`；Linux 结果不替代 Windows 验证。

### 8.5 边界

- 未修改 PreviewService / Writer / ORM / DB / Cloud；未改变 D8-6 预览功能范围；未重开 D8-1～D8-5、P1-B、A26 R1–R8；未启动 A26 下一批 / 广告 C2 / D11；未连正式库 / 正式资料目录 / 云端；未改历史资料与业务文件。
- 状态：待 ChatGPT 独立复核。

### 8.6 交付链记录

- 基线 HEAD：`6539e9a172bdfb04fe65ac2b53d823b75f79a088`（= origin/main，D8-6 最终 HEAD）。
- 业务提交：`e9e54964bfcb93f7b1b9e8dda8ac4fafab5afedf`，父 = 基线 `6539e9a`。
- 文档 / 结果提交：`c4ed19fbdc0d87f9116fc1c91ec1c479562e5511`，父 = 业务提交 `e9e5496`。
- 父子关系：`6539e9a → e9e5496（业务）→ c4ed19f（文档/结果）`；最终 HEAD 以 `git rev-parse HEAD` 为准。
- Raw 核验记录见本轮 `stage2d-impl_D8-6-R1_Raw指纹核验记录.md`；该记录自身 blob 指纹按口径不回填本说明。
