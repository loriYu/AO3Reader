# D8-5-R2 内置规则与词典只读浏览 · 交付说明

> 基线：NCM2 `fe7a32ff9174ff9f4f7652f6c2a977f55197b618`（= `origin/main`，开工前工作区干净，仅既有未跟踪 `dev/`、`logs/`、`__pycache__`）。
> NCM1 固定审计基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207）。
> 性质：批次 B「规则与词库本地只读浏览（P12 浏览先行）」的内置规则只读展示部分。**纯常量只读**：不读数据库、不读文件、不触发清洗任务、不发云端请求；不提供规则增删改 / 启停 / 导入导出 / 测试实验室入口。
> 状态：停在待 ChatGPT 独立复核。未连正式库 / 正式资料目录 / 真实云端，缤纷 S3 继续暂停。

## 一、开工基线与依据

- 开工前 `HEAD = origin/main = fe7a32f`，工作区干净；未回退旧基线，未覆盖 D8-7-R1、B1、B1-R1、P02-J.1 等已合入内容。
- 定位依据：《NCM2.0_第二阶段业务实施顺序.md》批次 B「规则与词库本地只读浏览（P12 浏览先行；编辑后置）」；《NCM2.0_新旧功能映射表.md》P12；《stage2d-impl_D8-5_下一批只读视图范围与依赖拆分.md》§3 / §5.2 / §6.3（R2 范围与 R2-T1～T5 验收口径）。R1（归档浏览只读视图）已由 D8-5 R1 落地并复核通过，R2 为同批拆分的第二项。
- 直接对照 NCM1 固定快照 `_tmp-ncm1-source-audit/source/novelcloud/`：`modules/rules.py`（`DEFAULT_RULES` / `DEFAULT_LEXICON` / `RuleStore`）、`ui/pages.py:7359 RulesPage`（左词典分区、右正则表、广告关键词区、正则测试实验室）。

## 二、落地位置

### 2.1 新增 / 改动源码

- 新增 `src/ncm2/ui/pages/rules_catalog_page.py`：`RulesCatalogPage` 只读目录页。
  - `_build_catalog()` 从代码内建常量组装目录，不构造 Mock 规则表；规则 / 词典条目保留常量原始声明顺序；摘要由对应常量侧实际计算，不重排规则名再生成或展示摘要。
  - 两个互不混淆的规则集分区：
    - **诊断规则集**（`rules/constants.py`）：规则集版本 `RULE_SET_VERSION`、正则规则表（名称 / ID / 作用对象 / 启用 / 优先级 / 表达式，`DEFAULT_RULES` 原序）、版本标记词典（`DEFAULT_LEXICON` version/status/quality 原序）、规则集摘要 `rule_digest()`。
    - **正文清洗规则集**（`library/clean_service.py`）：规则集版本 `RULE_SET_VERSION`、规则名清单（`RULE_SET_RULES` 原序）、规则集摘要 `rule_digest()`；动作简述对应 `library/ingest/clean.py` 既有行为（换行归一 / 行尾空白裁剪 / 连续空行压缩 / 简介空白压缩截断）。
  - 常量读取 / 组装异常时展示“读取内置规则失败”兜底，不补造默认规则；未收录的清洗规则名标“未知”。
- `src/ncm2/ui/pages/__init__.py`：导出 `RulesCatalogPage`。
- `src/ncm2/ui/main_window.py`：导航追加「内置规则」项、栈注册 `rules_catalog_page`、纳入隐私脱敏刷新遍历；页面为纯常量只读，无仓储 / 服务注入条件，始终挂接。

### 2.2 NCM1 RulesPage ↔ NCM2 只读目录分区对照

| NCM1 `RulesPage` 分区 / 能力 | NCM2 落地口径 | 映射决策 |
|---|---|---|
| 左「版本标记词库」lexicon（version / status / quality） | 诊断规则集词典区（`DEFAULT_LEXICON`） | 直接只读展示，类别与条目保序 |
| 右「文件名 / 章节清理正则」表（名称 / 作用对象 / 启用 / 表达式） | 诊断规则集正则表（`DEFAULT_RULES`） | 直接只读展示，原始声明顺序，不按字母重排 |
| 广告关键词区（`ad_keywords`） | `DEFAULT_AD_KEYWORDS = ()` 为空 | 内建广告词表为空，页面不渲染广告词分区，不补造用户词表 |
| 规则增删改 / 启停 / 优先级 / 导入导出 | 本页不提供入口 | 后置批次（规则持久化编辑、词典增删、`export/import_from` 未迁，S4） |
| 正则测试实验室（样本试跑） | 本页不提供入口 | 后置批次（S4） |
| 规则变更联动手机脚本 / 云端 | 本页不触发 | 后置，本批无任何云端 / 脚本联动 |
| 入库排版规整规则名清单（NCM1 RulesPage 无对应分区） | 正文清洗规则集（`clean_service.RULE_SET_RULES`） | NCM2 既有留痕规则清单只读展示；动作简述来自 `ingest/clean.py`，不新增规则 |

映射口径：
- 页面展示项与 `RULE_SET_VERSION` / `DEFAULT_RULES` / `DEFAULT_LEXICON` / `RULE_SET_RULES` / 两个 `rule_digest()` 一一对应；条数、名称不增删。
- 不列出或伪造 NCM1 广告词、用户规则或本版本不存在的规则表达式 / 描述。
- 展示文本经既有 `redact_extended` 脱敏；隐私模式经 `PresentationController` 占位，脱敏只在展示层。

## 三、测试结果（隔离 SQLite + 临时目录，Linux offscreen）

### 3.1 定向测试（78 passed）

覆盖 R2-T1～T5 与既有规则 / 导航链路回归：

- `tests/test_ncm2_d85_r2_rules_catalog.py`（5 例）：
  - T1 版本号 / 规则名清单 / 摘要与常量逐一一致，诊断正则与清洗规则、词典条目均按常量原始顺序展示；
  - T2 摘要等于常量侧 `rule_digest()` 实际计算值，规则名未被重排；
  - T3 无伪造数据：正则 / 词典条数与常量一致，不渲染广告词分区，不出现用户规则占位；
  - T4 只读无副作用：页面无增删改按钮、无规则词库仓储引用，目录为纯只读字典；
  - T5 常量读取 / 组装异常兜底：表清空、状态“读取内置规则失败”，不补造规则；
  - 真实装配链路：经 `main.create_application` 启动，导航含「内置规则」、栈内挂接，目录数据与常量一致。
- 回归：`test_ncm2_p1b_rules_data.py`、`test_ncm2_c1_rule_store.py`、`test_ncm2_c1_rule_ui.py`、`test_ncm2_c1_target_scope.py`、`test_ncm2_c1_app_integration.py`、`test_ui_app.py`、`test_ui_b5.py`、`test_ui_pending.py`。

结果：`78 passed in 13.01s`（见 `…_Linux定向_result.txt`）。

### 3.2 全量回归

结果：`1692 passed, 2 skipped, 107 warnings in 207.14s`（见 `…_full_regression.txt`）。
- 2 skipped 为既有 Windows 专用用例；107 warnings 为既有 SQLAlchemy / zipfile 告警，与本批无关。
- 基线全量为 1687 passed / 2 skipped；本批新增 5 例，合计 1692 passed，无失败、无新增告警类别。

### 3.3 只读无副作用核验

- 目录页不构造仓储 / 服务实例，不调用 Writer、ORM 写路径、MetadataGateway、Cloud 适配器；无规则增删改 handler。
- 真实应用装配启动后，目录页仅读取内建常量；未触发清洗任务、归档写回、云端上传 / 下载 / 对账。
- 既有测试不删除、不放宽安全断言；仅两处导航精确列表断言随新增「内置规则」常驻入口同步更新（`test_ui_app.py`、`test_ui_b5.py`），属界面顺序反映，非安全断言放宽。

## 四、明确边界（本批不做）

- 不做规则增删改、启停、优先级调整、导入导出、规则入库；不接规则变更回调或手机脚本联动。
- 不做广告规则生成候选、正则 ReDoS / 测试实验室、夹心片段判定规则编辑器。
- 不新建规则持久化表 / rules.json；不把 NCM1 用户规则、词典、广告词迁入展示。
- 不触发清洗任务、不回写任务记录、不触发云端重传或备份盘写入；不写回书目元数据。
- 不连正式库、正式资料目录或真实云端；缤纷 S3 继续暂停，既有对象不动。
- 未启动 B1 档2（分类回填 / 重识别对照 / 勾选回写）、广告 C2/C3/C4/C5、A26 后续回填、D11、E1–E4、FTS、watcher、定时任务；未重开已通过批次。

## 五、未完成项与下一步

- 本批只完成内建规则 / 词典的**只读浏览**；规则编辑、词典增删、导入导出、测试实验室仍为 S4，待后续批次按准入条件处理。
- 资料列表区间筛选控件、统计卡片穿透等浏览补齐项与 FTS 全文检索不在本批；导入流水线自动广告诊断仍未接入（后续批次）。
- 下一步：等待 ChatGPT 独立复核；复核通过前不自行宣布完成、不启动下一批。

## 六、平台与留痕

- Windows / NTFS：本轮未运行，详见 `…_windows_未运行记录.txt`；Linux offscreen 结果不替代 Windows 验证。
- 既有 `dev/`、`logs/` 目录保留，未擅自删除；`__pycache__` 为本地缓存，未入库。
- 提交父子关系、固定 SHA 与 Raw 逐字节指纹见 `…_Raw指纹核验记录.md`。
