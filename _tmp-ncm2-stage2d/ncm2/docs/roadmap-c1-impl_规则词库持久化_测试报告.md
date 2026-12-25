# NCM2 C1 动态广告规则词库持久化与管理 —— 测试报告

> 批次编号：NCM2-C1-IMPL
> 环境：Debian/Ubuntu Linux x86_64（内核 6.6.95-amd64），Python 3.12.11，pytest 9.2.0，`QT_QPA_PLATFORM=offscreen`，`PYTHONPATH=src`

## 1. 测试范围

- 仓储 CRUD 与元数据留痕；
- 持久化重启复读；
- 规则入参校验（空 / 类型 / 范围 / 正则语法 / ReDoS / 超长）；
- 诊断快照装配（关键词 / 正则分流、停用排除、新鲜取数无缓存）；
- 服务层接入（规则并入诊断快照与摘要、与显式 extra 叠加、未注入 store 保持 P1-B 行为）；
- 损坏 / 缺表 fail-closed；
- 页面渲染、启停 / 删除落库、主窗口条件挂载；
- 既有 P1-B / P2 规则测试与全量回归。

## 2. 隔离条件

- 全部用例使用 `tmp_path` 隔离 SQLite 库；不连接正式资料库、正式资料目录、真实云端；
- 不执行真实资料写回、云端上传 / 下载 / 删除 / 覆盖；
- 页面测试 offscreen 构造控件，不启动真实事件循环；删除确认弹窗在测试内 patch 为 `Yes`。

## 3. 定向结果

| 套件 | 用例数 | 结果 |
| --- | --- | --- |
| `tests/test_ncm2_c1_rule_store.py` | 21 | 21 passed |
| `tests/test_ncm2_c1_rule_ui.py` | 3 | 3 passed |
| **C1 定向合计** | **24** | **24 passed** |

### 3.1 仓储用例清单（`test_ncm2_c1_rule_store.py`）

1. `test_create_and_read_rule`：新增并复读，字段 / 元数据留痕正确。
2. `test_list_rules_stable_order`：按 `(priority, id)` 稳定排序。
3. `test_update_rule_bumps_version_keeps_created_at`：更新版本递增、创建时间保留。
4. `test_upsert_unknown_id_creates_new`：未知 ID upsert 新建，不沿用坏 ID。
5. `test_set_enabled`：启用 / 停用；不存在返回 False。
6. `test_delete_rule`：删除；不存在返回 False。
7. `test_persists_across_restart`：新 `Database` 实例同库复读规则（重启有效）。
8. `test_rejects_empty_pattern`：空内容拒绝。
9. `test_rejects_bad_type`：非法类型拒绝。
10. `test_rejects_bad_target`：非法范围拒绝。
11. `test_rejects_bad_regex`：非法正则拒绝。
12. `test_rejects_redos_regex`：嵌套量词回溯风险拒绝。
13. `test_rejects_overlong_pattern`：超长内容拒绝。
14. `test_diagnosis_context_splits_keywords_and_regex`：关键词入 `keywords`，正则入 `patterns`。
15. `test_disabled_rule_excluded_from_context`：停用规则不进入快照。
16. `test_context_is_fresh_each_call_no_cache`：两次取数之间新增规则，后一次可取到（无跨会话缓存）。
17. `test_service_ingests_store_rules_into_diagnosis`：启用规则命中简介诊断，摘要变化；停用后摘要回退基线。
18. `test_service_without_store_keeps_p1b_behavior`：未注入 store 行为同 P1-B。
19. `test_store_rules_combine_with_explicit_extra`：词库规则与显式 extra 同时进入摘要。
20. `test_corrupt_row_type_fails_closed`：行类型越界抛 `RuleStoreError`，不静默返回空表。
21. `test_missing_store_raises_on_read`：表被删后读取抛 `RuleStoreError`。

### 3.2 页面用例清单（`test_ncm2_c1_rule_ui.py`）

1. `test_page_renders_rules`：列表渲染两条规则，状态计数正确。
2. `test_page_toggle_and_delete`：启停 / 删除经仓储落库并刷新。
3. `test_main_window_attaches_library_page`：注入 store 挂载规则词库页与导航；未注入时不挂载。

## 4. 全量回归

| 项 | 结果 |
| --- | --- |
| 全量 `pytest tests/ -q` | **1436 passed, 2 skipped** |
| 失败 | 0 |
| 2 skipped | Windows 专用用例，Linux 如实跳过 |
| 基线对照 | P2 关闭时全量 1411 passed / 1 failed（归档并发偶发，复跑通过）/ 2 skipped；本批新增 C1 24 例，全量无回归 |

## 5. Windows 测试

**本批未运行 Windows 测试。** 当前环境为 Linux x86_64；Linux 结果不冒充 Windows。Windows / NTFS 下的路径、文件锁与 SQLite 行为待 Windows 专项实测。

## 6. 复现命令

```bash
cd _tmp-ncm2-stage2d/ncm2
PYTHONPATH=src QT_QPA_PLATFORM=offscreen pytest tests/test_ncm2_c1_rule_store.py tests/test_ncm2_c1_rule_ui.py -q
PYTHONPATH=src QT_QPA_PLATFORM=offscreen pytest tests/ -q
```
