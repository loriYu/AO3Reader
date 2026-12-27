# D8-9 · 待整理页本地正文只读预览接入 · 交付说明

> 基线：NCM2 `50fe165f3820819058dc4783aa97e5bd0196206b`（开工前本地与 `origin/main` 一致，工作区无跟踪改动）。
> NCM1 参考源码固定 SHA `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（`_tmp-ncm1-source-audit/`）。
> 性质：可用版冲刺本地只读延续批次。在既有详情页本地 TXT 首尾样例预览（D8-6 / D8-6-R1）基础上，把同一 `PreviewService` 接到待整理页（NCM1 `ConfirmBookDialog`「含原文档预览」链路），供人工核对候选 / 决议前查看正文样例。本批只读：不回写库、不动文件、不触发归档 / 清洗 / 版本覆盖 / 云端动作。
> 状态：停在待 ChatGPT 独立复核。本批通过只代表 D8-9 关闭，不代表 NCM 2.0 整体可用；不启动 B1 档 2、广告 C2–C5、A26 回填、D11、E1–E4、FTS、watcher、定时任务。

## 一、开工基线与定位

- 核对既有《业务实施顺序》《新旧功能映射表》《专题覆盖矩阵》：D8-8（区间筛选）及 R1 已复核关闭；候选 3「待整理 / 详情正文预览」中详情页本地 TXT 预览已落地（D8-6），待整理页预览入口尚未接入。
- NCM1 `ConfirmBookDialog`（`ui/dialogs.py:381`，标题「确认书籍信息（含原文档预览）」）在确认 / 决议前展示原文件开头样例；NCM2 既有 `PreviewService.preview(book_id)` 已提供本地当前版本 TXT 首尾样例、自动编码识别、隐私脱敏，详情页已接线。本批把该只读服务复用到待整理页，不另造平行预览逻辑。
- 授权边界：待整理页确认 / 候选决议仍走既有 `PendingService` + 审计门禁，本批未改其写回链路；预览本身只读。

## 二、落地位置

### 2.1 改动源码

| 文件 | 改动 |
|---|---|
| `src/ncm2/ui/pages/pending_page.py` | 构造函数新增可选 `preview_service`；`QSplitter` 内增只读 `QTextEdit` 预览面板（`PendingPreviewView`）；选中条目经 `_render_preview(book_id)` 渲染首尾样例；隐私模式沿用详情页隐藏口径；刷新时保留选中条目并重载预览；新增 `_pres_error_text` 兜底。 |
| `src/ncm2/ui/main_window.py` | 装配链把既有 `self._preview_service` 传入 `PendingPage`；`app.py` 既有预览服务装配未改。 |
| `tests/test_ui_pending.py` | 新增 5 例隔离用例（见 §3.1）。 |

### 2.2 预览口径（与详情页一致，复用 `PreviewService`）

- 优先当前版本登记本地路径，回退文件记录路径；路径经 `PathGuard` 限定在隔离资料 / 归档 / 临时根内。
- 只读受限字节：开头 `HEAD_BYTES`、结尾 `TAIL_BYTES`，不整本载入内存；自动编码识别，编码可信度不足给提示。
- 隐私模式：不取回、不渲染正文样例 / 路径 / 原始错误，统一显示「正文内容已隐藏」；隐私开关切换经 `refresh_presentation` 重载当前待整理页，先前已显示正文随之清除。
- 服务未接入：占位「正文预览未接入」；无本地记录 / 文件缺失 / 路径异常：显示对应失败提示，不臆造内容。

## 三、测试结果（隔离 SQLite + 临时目录，Linux offscreen）

环境：Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen，SQLAlchemy 2.1.9；`PYTHONPATH=src`，工作目录 `_tmp-ncm2-stage2d/ncm2`。

### 3.1 定向测试（51 passed）

`test_ui_pending.py`、`test_pending_service.py`、`test_preview_service.py`、`test_detail_preview_ui.py`、`test_ui_pending_scan_b1.py` 共 **51 passed**（`docs/…Linux定向_result.txt`）。

`test_ui_pending.py` 新增 5 例：

| 用例 | 覆盖点 |
|---|---|
| `test_pending_preview_renders_local_sample` | 真实隔离 TXT 选中后渲染开头 / 结尾样例与「—— 开头 ——」分区。 |
| `test_pending_preview_missing_file_shows_note` | 本地文件缺失显示失败提示，不出样例。 |
| `test_pending_preview_absent_service_placeholder` | 未接入预览服务时显示占位文案。 |
| `test_pending_preview_privacy_hides_sample` | 隐私模式隐藏样例 / 文件名，正文与路径均不泄漏。 |
| `test_pending_preview_privacy_toggle_clears_body` | 隐私由关切开后重载，先前正文随之清除。 |

### 3.2 全量回归

全量 **1717 passed, 2 skipped, 107 warnings, 0 failed**（`docs/…full_regression.txt`，305.79s）。基线 1712 passed + 本批新增 5 例；2 skipped 为既有 Windows 专用用例，107 warnings 为既有告警，未放宽既有断言。

### 3.3 只读无副作用核验

- 预览调用只读 `PreviewService.preview`；未新增任何写库、删文件、覆盖 / 替换、归档、清洗、云端任务入口。
- 测试全程 `tmp_path` 隔离库 + 隔离资料目录；不连正式库 / 正式资料目录 / 真实云端；样本文件字节未被改动。

## 四、明确边界（本批不做）

- 归档包内条目正文预览、手动编码切换、EPUB / MOBI / PDF / AZW 解析：继续后置。
- 待整理一键定版、整组拆书、跨书撞名判定、偏好旧版记忆、内联元数据编辑、原因码细分枚举写回：未迁，归后续授权批次。
- 不改 Writer、ORM、DB Schema、Gateway、Cloud、调度器、规则词库；不新增数据库字段；不解析自由文本猜测。
- 不重开已通过批次；不启动 B1 档 2（A08 分类回填、A17/D9 重识别对照、`apply_results`/`send_to_pending` 写回）、广告 C2–C5、A26 后续回填、D11、E1–E4、FTS、watcher、定时任务。
- 缤纷 S3 继续暂停：不上传、不分流、不迁移、不对账修复、不删既有对象。

## 五、未完成项与下一步

- 待整理页归档 ZIP 条目预览、多编码手动切换：待现有数据能力与后续批次评估。
- 任务中心分组视图、统计首页 / 仪表盘卡片、审计事件浏览页等其余缺口按既定蓝图顺序与授权状态推进，本批不插队。
- Windows / NTFS 未运行，见 `stage2d-impl_D8-9_待整理页只读预览_windows_未运行记录.txt`。

## 六、平台与留痕

- 运行平台：Linux x86_64 offscreen；Windows / NTFS 本轮未运行，不以 Linux 结果替代。
- 源码 / 测试 / 台账改动以提交链与 Raw 逐字节核验记录为准；提交后回填固定 SHA、父子链、Raw 链接与 HEAD=origin/main 一致性。
