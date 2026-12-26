# NCM2-P2 · 简介站点元信息前缀剥离迁入（独立复核回执）

> 基线：NCM2 `4dfc1c9394b80b4b6ab5b572312a9a3750c85f3c`（= origin/main；D8-7-R1-R1 最终收口）。
> NCM1 固定审计基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`。
> 性质：对已合入 `origin/main` 的 P2 迁入能力做独立复核与台账指针补齐。**不重做后端、不改生产业务源码、不扩大功能范围**。
> 状态：停在待 ChatGPT 独立复核。本回执通过只代表 P2 简介前缀剥离能力复核关闭，不代表 NCM 2.0 整体可用、不代表简介写回清洗已获授权；不启动 A26 后续批次、广告 C2、D11。

## 一、本批核对结论

开工先核对当前 HEAD 与 `origin/main` 一致（`4dfc1c9`），D8-7-R1-R1 最终提交已在远端。

逐条核对 NCM1 固定快照 `_tmp-ncm1-source-audit/source/novelcloud/modules/adclean.py`（L70–111）与 NCM2 `rules/ad_diagnosis.py`：

- `_PREFIX_PATTERNS`：**15/15 正则文本与 flags 一致**（顺序、匹配范围、大小写与空白处理对齐）。
- `strip_meta_prefix(text, rounds=30)`：去 `\r`、去 BOM、`max(1, rounds)` 轮、单轮按序 `sub("", count=1)`、无变化即停；在两条 NCM1 真实样例（晋江文头串、起点本书名称/作者串）及空串/纯空白/`None`/无匹配样例上，剥离输出与 NCM1 完全一致。
- 接入点：`diagnose_summary` 入口先 `prefix_stripped = strip_meta_prefix(stripped)`，句级拆分/广告句判定/夹心剥离/建议文本基于剥离后文本；`changed` 短路纳入前缀是否被剥。前缀剥离结果进入只读诊断建议与 `changed` 口径。

该迁入能力已在 P2 提交 `e5fda8e7c9c7fe8545c3a59105c783bb0470cd88` 落地并合入主线；本轮核对源码/测试自 `e5fda8e` 起零改动（`git diff e5fda8e HEAD` 对两文件均为空）。

## 二、本批实际改动（仅台账指针 + 复核记录）

### 2.1 已做

- 映射表 A25（clean_loop 广告清洗闭环）补「简介前缀站点元信息剥离（P2 已迁·只读诊断）」状态指针；专题矩阵 07 广告清洗闭环条目补同口径说明。
- 复核结果记录：Linux 定向、全量回归、Windows 未运行记录、本交付说明、Raw 指纹核验记录。

### 2.2 明确未改

- 不改生产业务源码：`rules/ad_diagnosis.py`、`adlexicon.py`、`engine.py`、`service.py` 等均未改动；不新增 ORM 表、不写规则库文件、不接 DB 写回。
- 不扩范围：未迁入书尾垃圾行清理、文件命名/byline 清理、广告词库持久化或规则扩展；未做简介重抽/重抓/历史回填；未触发任何归档、清洗、版本覆盖、云端上传/下载/迁移/对账/删除。
- 不连接正式数据库、正式资料目录或云端；缤纷 S3 继续暂停；未削弱既有授权、审计、锁与 fail-closed 约束；未重开 D8-1～D8-7、P1-B、A26 R1–R8。

### 2.3 边界事实（沿用 P2，本轮未改变）

- 本能力为只读识别/建议层纯函数；入库写路径 `library/ingest/clean.py:clean_summary` 当前只压缩空白截断，不剥前缀。简介写回清洗属广告清洗闭环 C2–C5 后置，不在本批改写回逻辑。
- 规则 #6 / #7 在 NCM1 既有贪婪口径下可能剥为空字符串，NCM2 原样对齐，未改动该既有行为。

## 三、测试与证据

### 3.1 覆盖对照任务书第四节

| # | 要求覆盖项 | 对应用例 | 结果 |
|---|---|---|---|
| 1 | 15 条规则逐条正向匹配 | `_PREFIX_POSITIVE_CASES` 参数化 15 条 | 37 前缀子集内通过 |
| 2 | 每条规则反向样例，避免误删普通简介 | `_PREFIX_NEGATIVE_CASES` 参数化 | 通过 |
| 3 | 仅剥开头前缀，不误删后续正文相同串 | 中间前缀不剥用例 | 通过 |
| 4 | 多个连续前缀处理与 NCM1 一致 | 连续重复前缀用例 | 通过 |
| 5 | 前缀之后正文完整保留 | 晋江/起点真实样例 + 误剥保护用例 | 通过 |
| 6 | 短简介/空简介/无匹配简介 | 空/短/纯文本用例 | 通过 |
| 7 | 诊断上下文并发隔离，不跨资料串扰 | 并发隔离用例 | 通过 |
| 8 | 与现有 P1-B 简介诊断链路回归兼容 | 规则定向 8 文件 + 全量套件 | 通过 |

### 3.2 真实测试结果（Linux）

- **Linux 定向**：156 passed（规则诊断/引擎/数据/服务/建议/C1 词库/范围/应用集成 8 文件；其中前缀子集 37 passed）。结果见 `stage2d-impl_NCM2-P2_简介前缀剥离_Linux定向_result.txt`。
- **Linux 全量**：1642 passed, 2 skipped, 0 failed（2 skipped 为既有 Windows 专用用例，Linux 按设计跳过；107 warnings 为既有告警）。结果见 `stage2d-impl_NCM2-P2_简介前缀剥离_full_regression.txt`。
- **Windows / NTFS**：**未运行**，如实记录于 `stage2d-impl_NCM2-P2_简介前缀剥离_windows_未运行记录.txt`；Linux 结果不替代 Windows 验证。

## 四、交付链记录

- 基线 HEAD：`4dfc1c9394b80b4b6ab5b572312a9a3750c85f3c`（= origin/main）。
- P2 源码/测试落地提交：`e5fda8e7c9c7fe8545c3a59105c783bb0470cd88`（父 `ea6d27aedf2276885c5123be80301b5d307a22e1`）。
- P2 文档落地提交：`41f8755340f9620e8e0a9f2f4c6d4a3f197093d6` → `2d3beb8ff425043a0db5c87754f516a5601d10eb` → `b32d08f` → `e625252`。
- 本轮台账/结果提交：`11988906a4c44671517dfbc57bffca95f0cf3898`（父 = 基线 `4dfc1c9`）。
- 本轮 Raw 核验记录提交：`3d636257e75fcacace5907cd37eb9fb49eec5035`（父 = 台账提交 `1198890`）。
- 收口笔：本说明回填交付链 SHA，无业务改动；最终 HEAD 以 `git rev-parse HEAD` / `git rev-parse origin/main` 为准。
- 父子关系：`4dfc1c9（基线）→ 1198890（台账/结果）→ 3d63625（Raw 记录）→ 收口笔（本说明回填）`；Raw 核验见 `stage2d-impl_NCM2-P2_简介前缀剥离_Raw指纹核验记录.md`。
