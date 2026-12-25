# 本轮核查日志与调用链证据（NCM2-ROADMAP-P1-SCOPE）

> 任务编号：NCM2-ROADMAP-P1-SCOPE（实施前范围核实，不是编码授权）
> 本轮性质：源码核查、矩阵对照、范围与验收规划；**未修改业务源码、未修改测试代码、未修改数据库结构、未执行真实资料处理**。

## 1. 基线与环境

| 项 | 值 |
| --- | --- |
| 本轮基线 HEAD | `58942f85e4ac0b1db1dc8b52f4fe7525f1e8b6cd` |
| NCM1 参考源码固定版本 | `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（脱敏快照 `_tmp-ncm1-source-audit/source/novelcloud/`） |
| NCM2 源码根 | `_tmp-ncm2-stage2d/ncm2/src/ncm2/` |
| 仓库远端 | `https://github.com/loriYu/AO3Reader.git`，分支 `main` |
| 环境 | Linux vm；Python 3.12；`QT_QPA_PLATFORM=offscreen`；隔离临时库/临时归档目录 |
| 既有回归基线 | 1285 passed, 2 skipped（2 skipped 为 Windows 专用用例；本轮纯文档/核查，未重跑业务回归） |

## 2. 核查步骤记录

1. 定位 NCM1 规则相关模块清单：`rules.py`、`adlexicon.py`、`adclean.py`、`body_clean.py`、`intro_clean.py`、`tagging.py`、`titleclean.py`、`byline.py`、`naming.py`、`ad_gen.py`、`mojibake.py`、`completion_scan.py`。
2. 逐模块读取常量、类、函数定义与行号；追踪从 UI / 服务层到执行函数的完整调用链，不只按函数名搜索下结论。
3. 核对 NCM2 现状：`library/clean_service.py`、`library/ingest/clean.py`、`library/ingest/metadata.py`、`library/ingest/normalize.py`、`library/tags.py`、`library/ingest/completion.py`、`library/review_service.py`。
4. 全局检索 NCM2 缺口关键词：`RuleStore/rules.json/ad_keywords/adlexicon/lexicon/ad_gen/byline/titleclean/build_name/sanitize/strip_version_tags/chapter_title_patterns/diagnose_body/extract_tags/TAXONOMY/clean_and_sync/IntroCleaner/BodyCleanService/generate_ad_rule/check_pattern`。检索命中仅为注释、隐私脱敏规则与既有结构处理，未发现规则引擎/词库/广告规则族实现。
5. 核对 NCM1 自带测试：`tests/` 下规则相关用例（`test_adclean.py`、`test_ad_lexicon.py`、`test_body_clean.py`、`test_intro_clean.py`、`test_tagging.py`、`test_genre_rule.py`、`test_chapter_rules.py`、`test_name_rule.py`、`test_byline.py` 等）作为功能存在性证据。
6. 交叉核对既有规划文档（D8-4 矩阵、D8-5 R2 拆分、第二阶段顺序）既定口径，确保本轮范围不与"只读浏览先行、编辑后置、清洗闭环归 E4 后置"冲突。

## 3. 关键调用链证据

### 3.1 NCM1 规则引擎注入与使用

- **RuleStore 实例化**：`app.py` 启动时构造 `RuleStore`；`_sync_ad_lexicon` 在启动与规则变更时把 `ad_keywords` 与启用的 `ad` 规则注入 `adlexicon`。
- **导入管线**：`modules/pipeline.py`
  - 章节标题正则：`chapter_title_patterns()`；
  - 文件名识别：`identify(filename, parse, rules, …)`；
  - 规范命名：`naming.build_name(…)`。
- **文件名规则应用**：`modules/identify.py` 内 `rules.apply(stem, target="filename")`。
- **标签/简介回填**：`modules/library.py` `apply_tags` 与批量重整理阶段调 `tagging.extract_tags` / `summary_of`；不在识别 `identify` 内生成。
- **完结扫描消费广告口径**：`modules/completion_scan.py:is_junk_line` → `hit_extra_ad` + 延迟导入 `adclean` 规则族 + `normalize_digits`（延迟导入避免与 `adclean` 反向成环）。
- **规则管理 UI**：`ui/pages.py` `RulesPage`（词库增删、规则增删/启停/删除、正则测试实验室、广告词增删、广告规则生成预览 `AdRulePreviewDialog`）、`RuleDialog`。

### 3.2 NCM1 正文清洗编排链路

- 入口：`BodyCleanService.run`（批量，默认 dry_run）→ `_clean_one`（人工裁决优先 → 机器 `clean_body` → 留存护栏 → 备份双校验 → 临时文件原子替换 → 哈希回刷失败还原）。
- 预览：`review_preview`（只读，本地正本 → 归档 ZIP 临时提取对照）；裁决：`apply_review(text, decisions)` 按 1-based 行号 `drop/keep/{edit}` 重建。
- 闭环：`clean_and_sync`（取回 → 清洗 → 重传云端 → 替换归档 → 删旧云）→ `clean_and_sync_many` 逐本隔离。

### 3.3 NCM2 现有规则相关链路（真实存在部分）

- 规则留痕常量：`library/clean_service.py:58 RULE_SET_VERSION`、`:61 RULE_SET_RULES`、`:80 rule_digest()`。
- 入库清洗骨架：`library/ingest/service.py:287-289` 调 `extract_meta` → `clean_body` → `clean_summary`；`completion.detect_completion` 保守三值。
- 复核骨架：`library/review_service.py` `create_review` / `add_item`（`target_ref` 调用方传入）/ `check_item` / `submit_conclusion` / `write_back`，经 `redact_extended` 脱敏。
- 标签结构：`library/tags.py` 解析/容错/去重/序列化；人工标签归 `其他`。

## 4. 未接线 / 遗留模块判定证据

| 模块 | 判定依据 |
| --- | --- |
| `byline.py` | `source/` 内除模块自身外无 import；仅 `tests/test_byline.py` 覆盖；主链路未接线 |
| `titleclean.py` | 主程序无 import；仅 `scripts/title_clean_batch.py` 脚本入口调用；无独立测试 |
| `rules.export/import_from` | 后端方法存在；`ui/pages.py` 规则页无导入导出按钮，无调用点 |

## 5. 本轮改动面声明

- **业务源码**：未修改（`src/ncm2/` 下无源码改动）。
- **测试代码**：未修改（`tests/` 下无改动）。
- **数据库结构**：未修改；未连接正式数据库。
- **真实资料/云盘**：未连接正式资料目录、未执行真实上传/下载/删除/覆盖/迁移/清理；缤纷 S3 继续暂停。
- **文档**：新增本轮四份核查/对照/范围/验收材料；随附提交上一轮 D8-4 盘点遗留的两份规划文档更新（仅台账/矩阵口径，非业务实现）。
- **未启动** R2、C2、C3、D11；未修改已关闭批次实现。

## 6. 未决事项（保留待拍板，本轮不代决）

- 规则持久化口径：本地 `rules.json` vs 入库全局；
- 批量选择作用域；LocalMode 例外；watcher/定时检查是否夹带云端触发；任务续跑授权继承；`changes` 采集是否启用；FTS 检索思路；
- byline / titleclean 是否接入主链路；
- 挂账① fail-closed、Windows/NTFS 待实测、缤纷 S3 暂停均继续保留，不销账。

## 7. 交付材料清单

| 材料 | 文件 |
| --- | --- |
| A 源码核查报告 | `roadmap-p1-scope_NCM1规则处理能力源码核查报告.md` |
| B 迁移对照表 | `roadmap-p1-scope_NCM1与NCM2规则处理能力迁移对照表.md` |
| C 第一阶段实施范围 | `roadmap-p1-scope_第一阶段规则处理实施范围.md` |
| D 验收标准与测试方案 | `roadmap-p1-scope_第一阶段验收标准与测试方案.md` |
| E 本日志与调用链证据 | `roadmap-p1-scope_本轮核查日志与调用链证据.md` |
