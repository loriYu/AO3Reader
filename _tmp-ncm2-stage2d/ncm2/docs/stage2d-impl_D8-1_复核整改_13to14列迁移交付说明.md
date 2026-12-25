# D8-1 复核整改 · Schema 13 → 14 真实列迁移（待独立复核）

> 基线：`dcddc241d6a2edc03972b27549244b56bb8561a3`（推送前本地与 origin/main 一致）。
> 性质：D8-1 第一轮独立复核指出的缺口——`create_all()` 仅 `Base.metadata.create_all()` 补表、回写版本号，不给既有表加列；schema 测试只验证新建库，未验证真实缺列的旧 Schema 13 库。本轮补齐幂等、可重试的缺列 ALTER 迁移。
> 状态：停在待 ChatGPT 独立复核。本轮不宣布本批 / D8 整体通过，不销账 UV-5，不进入 D8-2。

## 一、复核指出的缺口与本轮整改

**缺口**：`book_files / book_versions` 新增 `chars / chapter_count / last_chapter` 六列，但 `Database.create_all()` 只调用 `Base.metadata.create_all()`（建表不加列），随后无条件把 `schema_version` 写成 14；既有项目老库升级时六列不会出现，读路径会缺列报错。

**本轮整改（仅 `src/ncm2/db/database.py`）**：

1. 新增 `_COLUMN_ADDITIONS`：表名 → {列名: ADD COLUMN DDL 定义}，列定义与 ORM 兼容——`chars / chapter_count` 为 `INTEGER DEFAULT 0 NOT NULL`，`last_chapter` 为 `VARCHAR(400) DEFAULT '' NOT NULL`。
2. `create_all()` 流程调整为：先 `Base.metadata.create_all()` 补建尚不存在的新表 → `_migrate_column_additions()` 对既有表按 inspector 实际列结构逐条 ALTER 缺列 → 二次校验六列全部存在后，才把 `schema_version` 推进到 `SCHEMA_VERSION`（14）。
3. 缺列才加：已存在的列跳过；重复执行幂等，不重复加列、不改旧数据。
4. 迁移只补列：不重建表、不清空数据、不覆盖旧记录；文件指纹、大小、版本关系及其余字段原样保留。
5. 失败不谎报：任何 ALTER 抛异常或二次校验发现缺列，直接抛 `RuntimeError`，此时版本号尚未推进，库保持 Schema 13；再次启动可安全重试，已存在的列被跳过。

## 二、新增测试（`tests/test_schema_migration.py`）

既有 10 例全部保留、未删、未降断言；本轮新增 4 例：

| 用例 | 覆盖 |
|---|---|
| `test_migrate_13_to_14_preserves_data_and_adds_columns` | 构造缺六列的 Schema 13 旧库（现行 ORM 建表 → 写入样例旧数据 → DROP 六列 → 回写版本 13）；迁移后六列出现，旧书 / 指纹 / 大小 / 版本关系完整保留，新列默认值 `0 / 0 / ""`，版本号为 14。 |
| `test_migrate_13_to_14_is_idempotent` | 连续三次 `create_all()`：不重复加列、列集合无重复同名列、旧数据不变、版本保持 14。 |
| `test_migrate_failure_keeps_version_and_retry_succeeds` | patch 迁移方法模拟失败：`create_all()` 抛错后版本号仍为 13、旧数据在；解除故障后重试成功，版本推进到 14、六列就位。 |
| `test_migrated_db_pending_service_listing_works` | 迁移后的库实际调用 `PendingService.list_pending()` 与 `list_versions_for()`，返回样例条目与版本，不再出现缺列错误。 |

**证据边界（沿用既有 schema 测试口径）**：旧库由现行 ORM 建表后 DROP 六列、回写版本号构造，属“伪旧库”，不是从真实历史 Schema 13 库导出的结构快照；可证明的是缺列升级路径补列、数据保留、默认值、幂等与失败不推进，历史真实 DDL / 约束 / 索引逐列一致性不在本用例覆盖范围。

## 三、测试与结果

### 3.1 环境（Linux offscreen）

vm Ubuntu 22.04.5；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`。隔离 SQLite、临时目录、虚构数据；未连真实云盘、未碰正式库 / 正式资料。

### 3.2 定向日志

- Schema 迁移定向：`pytest tests/test_schema_migration.py -v` → **14 passed / 0 failed**（2.42s），见 `stage2d-impl_D8-1_复核整改_13to14迁移_result.txt`。
- D8-1 定向（pending 服务 + UI + schema）：**41 passed / 0 failed**（5.89s），见 `stage2d-impl_D8-1_待整理迁移_Linux_result.txt`。

### 3.3 全量回归

- 命令：`pytest tests/ -q` → **1225 passed / 2 skipped / 0 failed**（135.11s），见 `stage2d-impl_D8-1_待整理迁移_full_regression.txt`。
- 对比上一轮 1221 passed / 2 skipped，本轮新增 4 例迁移用例；2 个 skipped 为既有 Windows 专用用例（`test_d6_audit_service.py:391/396`），非本轮引入。

## 四、边界与未决项

- 未改 D4–D7 安全机制；未放宽授权、审计、一次性许可或 fail-closed；未连接正式数据库或真实资料目录；未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移。
- 迁移只覆盖本批新增的六列；其他历史批次的表结构差异沿用既有 create_all + DROP 旧表补建口径。
- **Windows 未运行**：本轮证据全部来自 Linux offscreen，不以 Linux 结果替代；既有 Windows 未运行记录继续保留。
- 高级动作（一键定版 / 拆书 / 同名跨书判定 / 本地记忆 / 页内联编辑 / 破坏性更多操作）仍在映射表待后续整合，本轮未实现。
- 状态：待 ChatGPT 独立复核；不自行销账 UV-5，不进入 D8-2。
