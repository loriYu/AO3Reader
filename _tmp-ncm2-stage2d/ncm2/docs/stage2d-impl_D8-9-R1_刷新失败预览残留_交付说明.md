# D8-9-R1 · 刷新失败清除旧正文预览残留 · 交付说明

> 基线：NCM2 `2cfab61a2716209c2390ebb3732484b061db1e20`（开工前本地与 `origin/main` 一致，工作区无跟踪改动）。
> NCM1 参考源码固定 SHA `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（`_tmp-ncm1-source-audit/`）。
> 性质：D8-9（待整理页本地正文只读预览接入）复核缺陷的**最小整改**，不扩展功能、不改变 D8-9 只读边界。
> 状态：停在待 ChatGPT 独立复核。本批通过只代表 D8-9-R1 关闭；不启动 B1 档 2、广告 C2–C5、A26 回填、D11、E1–E4、FTS、watcher、定时任务。

## 一、复核缺陷与开工定位

ChatGPT 独立复核在 D8-9 首版发现：`PendingPage.refresh()` 的异常分支在 `list_pending()` 读取失败后，只清空了列表 / 版本区域，**没有清空 `preview_view`，也没有清除旧的选中 `book_id`**；隐私模式下刷新失败会残留上一次选择的正文、文件名与路径。

- 问题文件：`src/ncm2/ui/pages/pending_page.py`、`tests/test_ui_pending.py`。
- 整改范围：仅 `refresh()` 异常分支与失败态预览渲染，必要测试与交付记录；不改 `PreviewService`、Writer、ORM、Schema、Gateway、Cloud、调度器。

## 二、落地位置

### 2.1 源码改动

| 文件 | 改动 |
|---|---|
| `src/ncm2/ui/pages/pending_page.py` | `refresh()` 异常分支：清空 `list_widget` / `version_widget` / `scan_widget` / `preview_view`；置空 `self._selected_book_id`；失败详情经既有 `_pres_error_text` 脱敏（隐私模式回退通用提示，不泄漏原始异常串 / 路径 / 书名）；新增 `_render_preview_failure(note)`：预览服务未接入给占位；隐私开启显示统一 `preview_hidden()` 隐藏提示；非隐私显示明确失败状态，旧预览内容不保留。 |

### 2.2 行为口径

- 读取待整理列表失败：立即清除旧正文预览，不留存上一次选择的正文、文件名、路径。
- 隐私模式：预览区域只显示统一隐私隐藏提示，不显示正文、路径、原始错误详情；状态栏同样经脱敏，不带秘密串。
- 非隐私模式：预览与状态栏显示明确读取失败状态，旧正文 / 路径被清除，诊断信息保留。
- 失效的选中 `book_id` 被清除，避免后续刷新或交互继续使用旧选择。
- 正常刷新成功时「保留选中条目并重载预览」的既有行为**未改**（`prior = self._selected_book_id` 重选逻辑保留）。

## 三、测试结果（隔离 SQLite + 临时目录，Linux offscreen）

环境：Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen，SQLAlchemy 2.1.9；`PYTHONPATH=src`，工作目录 `_tmp-ncm2-stage2d/ncm2`。

### 3.1 定向测试（53 passed）

`test_ui_pending.py`、`test_pending_service.py`、`test_preview_service.py`、`test_detail_preview_ui.py`、`test_ui_pending_scan_b1.py` 共 **53 passed**（`docs/…Linux定向_result.txt`）。

`test_ui_pending.py` 新增 2 例，均走真实 `refresh_presentation() → refresh()` 路径（不直接调用 `_render_preview()` 模拟隐私切换）：

| 用例 | 覆盖点 |
|---|---|
| `test_pending_privacy_refresh_failure_clears_body` | 先正常选中见正文 / 文件名；切隐私后令 `list_pending` 抛带秘密串异常；经 `refresh_presentation()` 刷新，断言预览等于统一隐藏提示，正文、书名、路径、秘密串均不可见，状态栏也不含秘密串。 |
| `test_pending_nonprivacy_refresh_failure_clears_old_preview` | 非隐私刷新失败；旧正文 / 文件名 / 路径被清除，预览保留诊断秘密串，状态栏含「读取待整理失败」。 |

### 3.2 全量回归

全量 **1719 passed, 2 skipped, 107 warnings, 0 failed**（`docs/…full_regression.txt`，304.44s）。D8-9 首版基线 1717 passed + 本批新增 2 例；2 skipped 为既有 Windows 专用用例，107 warnings 为既有告警，未放宽既有断言。

### 3.3 只读无副作用核验

- 整改仅影响界面刷新失败兜底路径；未新增任何写库、删文件、覆盖 / 替换、归档、清洗、云端任务入口。
- 测试全程 `tmp_path` 隔离库 + 隔离资料目录；不连正式库 / 正式资料目录 / 真实云端；样本文件字节未被改动。

## 四、明确边界（本批不做）

- 不改变 D8-9 只读功能边界：预览仍只读，不回写元数据。
- 不改 `PreviewService`、Writer、ORM、DB Schema、Gateway、Cloud、调度器、规则词库；不新增数据库字段；不解析自由文本猜测。
- 归档包内条目正文预览、手动编码切换、EPUB / MOBI / PDF / AZW 解析继续后置。
- 不重开已通过批次；不启动 B1 档 2、广告 C2–C5、A26 后续回填、D11、E1–E4、FTS、watcher、定时任务。
- 缤纷 S3 继续暂停：不上传、不分流、不迁移、不对账修复、不删既有对象。

## 五、未完成项与下一步

- 待整理页归档 ZIP 条目预览、多编码手动切换：待现有数据能力与后续批次评估。
- Windows / NTFS 未运行，见 `stage2d-impl_D8-9-R1_刷新失败预览残留_windows_未运行记录.txt`。
- 本批停手等待 ChatGPT 独立复核；复核通过后再按既定蓝图顺序推进下一项。

## 六、平台与留痕

- 运行平台：Linux x86_64 offscreen；Windows / NTFS 本轮未运行，不以 Linux 结果替代。
- 提交父子链、固定 SHA、Raw 逐字节核验记录见 `stage2d-impl_D8-9-R1_刷新失败预览残留_Raw指纹核验记录.md`；HEAD 与 `origin/main` 一致性在收口笔回填。
