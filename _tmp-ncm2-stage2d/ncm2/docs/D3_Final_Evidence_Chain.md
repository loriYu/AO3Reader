# D3 证据链与提交追溯（D3-Final-Evidence-Chain）

> 远端归档仓库：`loriYu/AO3Reader`，分支 `main`，归档目录 `_tmp-ncm2-stage2d/ncm2/`。
> 本地仓库：`F:\NCM`，分支 `feat/ncm2-base`。
> 口径：本地"主体提交"为生产代码 + 测试 + 材料；"回填提交"仅回填本地文档中的 SHA/Blob 追溯记录，**不二次推归档**。归档副本内的交付说明 §8 为归档时点占位版本。

## 一、归档提交链（远端 GitHub main）【源码确认 / 实际测试：gh api 与 git log 核对】

| 轮次 | 归档提交 SHA | 父归档 SHA | 归档统计 |
| --- | --- | --- | --- |
| D3 首版 | `2909c94e3dea37bf97c840c19be3f2bad5087297` | `c6b44a7f13d75701390157bda997b07e8ebb562d`（D2.1 归档） | 定向 40 passed；全量 349 passed, 1 skipped |
| D3.1 | `82ef5055b11c732328ab13719dd2e11122d32dae` | `2909c94e3dea37bf97c840c19be3f2bad5087297` | 定向 78 passed；全量 387 passed, 1 skipped |
| D3.1b | `52de8915f385da170a9d75ebf36b4501af825d7d` | `82ef5055b11c732328ab13719dd2e11122d32dae` | 定向 79 passed；全量 388 passed, 1 skipped |
| D3.1c | `54a903daf375713754032cce59dd6c33daa78e61` | `52de8915f385da170a9d75ebf36b4501af825d7d` | 定向 84 passed；全量 393 passed, 1 skipped |

归档 HEAD = `54a903daf375713754032cce59dd6c33daa78e61`；远端 `main` 与本地归档仓库 HEAD 一致（已核对）。

## 二、本地提交链（feat/ncm2-base）【源码确认：git rev-parse 核对】

| 轮次 | 本地主体提交 | 主体父提交 | 本地回填提交 | 回填父提交 |
| --- | --- | --- | --- | --- |
| D3 首版 | `1d97b0933d7de074225a450dc9f277800863c438` | `52c38e84a9a9ca826419b7abad7d40bf22f416bb` | `68d066b4d30d10f8884d0ca7990f5a70565e1446` | `1d97b0933d7de074225a450dc9f277800863c438` |
| D3.1 | `5cf0ef668cbb0374eee5937152006bf79ae2ce6f` | `68d066b4d30d10f8884d0ca7990f5a70565e1446` | `262f441db2f4ae9ea456dc7bb74f9a84de4f2fb2` | `5cf0ef668cbb0374eee5937152006bf79ae2ce6f` |
| D3.1b | `37f98fd70b41ea344483a4abf24443cf23b55f80` | `262f441db2f4ae9ea456dc7bb74f9a84de4f2fb2` | `9d83ee19f4b44495791afc14064f1900bf846ce0` | `37f98fd70b41ea344483a4abf24443cf23b55f80` |
| D3.1c | `348d5a0329633f0913265f509af6a3792f620eb2` | `9d83ee19f4b44495791afc14064f1900bf846ce0` | `def1fbbb7773e678c2b09c78810b0c92e8c7c48a` | `348d5a0329633f0913265f509af6a3792f620eb2` |

## 三、各轮修改文件清单（本地主体提交 `git show --stat`）【源码确认】

### D3 首版 `1d97b09`（9 文件，1565 insertions / 1 deletion）
- `ncm2/src/ncm2/db/database.py`（SCHEMA_VERSION / 建表）
- `ncm2/src/ncm2/library/orm.py`（授权三表 ORM）
- `ncm2/src/ncm2/security/__init__.py`
- `ncm2/src/ncm2/security/errors.py`
- `ncm2/src/ncm2/security/grant_service.py`（新增）
- `ncm2/tests/test_grant_service.py`（新增）
- `ncm2/docs/stage2d-impl_D3_grant_service_pytest.txt`
- `ncm2/docs/stage2d-impl_D3_full_pytest.txt`
- `ncm2/docs/stage2d-impl_D3_授权模型与持久化交付说明.md`

### D3.1 `5cf0ef6`（9 文件，1454 insertions / 22 deletions）
- `ncm2/src/ncm2/security/__init__.py`
- `ncm2/src/ncm2/security/errors.py`
- `ncm2/src/ncm2/security/grant_service.py`（硬约束 / 条件更新 / 完整性载荷 / 重启矩阵）
- `ncm2/tests/test_grant_service.py`
- `ncm2/tests/test_schema_migration.py`（新增）
- `ncm2/docs/stage2d-impl_D3.1_grant_service_pytest.txt`
- `ncm2/docs/stage2d-impl_D3.1_full_pytest.txt`
- `ncm2/docs/stage2d-impl_D3.1_rectify.diff`
- `ncm2/docs/stage2d-impl_D3.1_授权模型定向整改交付说明.md`

### D3.1b `37f98fd`（6 文件，368 insertions / 7 deletions）
- `ncm2/tests/test_grant_service.py`（双实例真并发）
- `ncm2/tests/test_schema_migration.py`（证据边界标注）
- `ncm2/docs/stage2d-impl_D3.1b_grant_service_pytest.txt`
- `ncm2/docs/stage2d-impl_D3.1b_full_pytest.txt`
- `ncm2/docs/stage2d-impl_D3.1b_rectify.diff`
- `ncm2/docs/stage2d-impl_D3.1b_补证说明.md`
- 注：本轮未改 `grant_service.py` 生产实现。

### D3.1c `348d5a0`（7 文件，729 insertions / 2 deletions）
- `ncm2/src/ncm2/context.py`（`grant_service` 受控槽位 + `attach_grant_service`）
- `ncm2/src/ncm2/ui/app.py`（装配顺序：DB → 授权恢复 → protected entry）
- `ncm2/tests/test_zzz_grant_startup_wiring.py`（新增，5 例装配路径）
- `ncm2/docs/stage2d-impl_D3.1c_grant_service_pytest.txt`
- `ncm2/docs/stage2d-impl_D3.1c_full_pytest.txt`
- `ncm2/docs/stage2d-impl_D3.1c_rectify.diff`
- `ncm2/docs/stage2d-impl_D3.1c_交付说明.md`
- 注：本轮未改 `grant_service.py` 授权服务实现。

## 四、归档 HEAD 关键文件 Blob SHA 与大小【源码确认：git ls-tree / cat-file 核对】

归档目录 `_tmp-ncm2-stage2d/ncm2/`，HEAD `54a903d`：

| 文件 | Blob SHA | 大小 |
| --- | --- | --- |
| `src/ncm2/security/grant_service.py` | `54e4569c0dc10bb5267ad63bc280f62538ff195f` | 37414 B |
| `src/ncm2/context.py` | `2dbb93781acf4f76bc5500cd4686fc9b4dd9fb88` | 6280 B |
| `src/ncm2/ui/app.py` | `ba7a8a6c995671b22e2f9220422e342334b41699` | 3743 B |
| `src/ncm2/library/orm.py` | `28b4dde5bbc125e20e407f97e44b940f82843446` | 11767 B |
| `src/ncm2/security/errors.py` | `f8f5d136897b8285984ee75cacf4252afcca9401` | 4091 B |
| `src/ncm2/security/__init__.py` | `03990b6ace6246acd75865ba878abe68395647fd` | 3196 B |
| `tests/test_grant_service.py` | `d84320e0fc44eafe63bc90b7ec3180af90145213` | 34946 B |
| `tests/test_schema_migration.py` | `94c2969e55644e5e20bf35ccb5f78f00843be805` | 8459 B |
| `tests/test_zzz_grant_startup_wiring.py` | `bdeb8f87cc2c2966d59de94f62b3456ee845ffd8` | 7079 B |

## 五、归档副本与本地回填版本差异（必须明确）【源码确认】

1. **交付说明 §8 占位问题**：归档推送时点，各轮交付说明的"本地主体 / 归档提交 / Blob 清单"为 `<待回填>` 占位；归档副本保留该占位版本。
2. **本地回填**：回填提交（`68d066b` / `262f441` / `9d83ee1` / `def1fbb`）在本地 `docs/` 回填上述 SHA 与 Blob 表；按历史归档链路口径，**回填内容不二次推归档**。
3. **Blob 差异**：因此归档远端的交付说明 blob（如 D3.1c `bba99b9e36716726466fcebc70f296694af69d9c`）为占位版；本地回填版 blob 与远端不同，属预期，不代表远端已包含回填内容。
4. **生产代码一致性**：除交付说明文档外，归档 HEAD 生产源码与本地主体提交一致；本地回填提交未改动任何生产代码。
5. 本次最终验收文档（`D3_Final_*`）为独立验收材料，不修改已归档生产代码；其归档提交 SHA 见本轮收尾回填记录。

## 六、既有回归基线（未在本批放宽）【源码确认】

- M5b 既有攻击链测试（自构网关 / 自造凭证 / 伪造票据 / 公开 API 边界 / 无工厂令牌）保持通过；D3 四轮归档文件清单均未触碰 `entry_point.py` / `issuer.py` / `permit.py` / `policy_gate.py`。
- M6 既有状态机 / 调度 / 异常恢复核心未改；授权恢复与任务恢复职责分离（见 Matrix #21）。
