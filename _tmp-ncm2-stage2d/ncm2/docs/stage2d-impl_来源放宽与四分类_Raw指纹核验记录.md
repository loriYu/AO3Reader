# 试用来源放宽 + 四分类 · Raw 指纹核验记录

- 核验 HEAD：`265ec410e0e2825b8e84d05ad71bd80700332d9c`（父 `e64090debd1ba78e808a1adcedc1cb2cd89e764d`）；origin/main 同 HEAD。本记录文件自身 blob 在提交后复核（见备注）。
- 核验方式：`git show HEAD:<path>` 取本地 blob，与 `https://raw.githubusercontent.com/loriYu/AO3Reader/<HEAD>/<path>` 远端 Raw 逐字节比对；HTTP 状态 200、Content-Length、字节数、SHA-256 一致。
- 核验结果：13 个入库源码 / 文档 / 测试 blob 全部 **200 / 逐字节一致（BAD 0）**。

## 1. 本批入库 blob 核验（HEAD `265ec41`）

| 文件 | 字节 | SHA-256 | HTTP / 一致性 |
|---|---|---|---|
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_来源放宽与四分类_交付说明.md` | 11,981 | `cf0fb49222b4c1ee706c68888997383930b1898056fa906d9a6ecca9cc4ee06e` | 200 / 逐字节一致 |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_来源放宽与四分类_测试记录.txt` | 4,422 | `635e7eb9fb68f12255214ef55e39a7ada2a15e0fa7e4714fcef54c0c41f4aa3f` | 200 / 逐字节一致 |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/config.py` | 6,837 | `6b50534b68aa738ca3aaff32369d41b2dd5d5b7f33bfbe546e8789e90f892ca0` | 200 / 逐字节一致 |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/core/path_guard.py` | 5,006 | `a32b649d828a7e7a40c520310498a4edadd5942b18eec30a95dc06a6ab735086` | 200 / 逐字节一致 |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/library/completion_scan_service.py` | 11,692 | `688771f7d2c3ab348fb79f1e94624b3d9e3c7410ec0d727130b05d12f1bfd7e5` | 200 / 逐字节一致 |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/models.py` | 5,819 | `1a9afc6d90aaae43e7b1245b70b87e6827e1a2f4575c06e1037ab31348c0ebf6` | 200 / 逐字节一致 |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/service.py` | 44,521 | `890444d41fac5d0bf48fa3e9eededa2c47a0d56a5af1ee9cb23110bba1001a05` | 200 / 逐字节一致 |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/source_policy.py` | 8,504 | `fc1e6faca7012087585b3c7ba42c3cef08c5dc25c356e0d10615034810e9147b` | 200 / 逐字节一致 |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/library/preview_service.py` | 7,443 | `0908c98c43e2545bd43b57e698467e5f3f6ef55d6094b7377c2760391e93d31e` | 200 / 逐字节一致 |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/ui/pages/import_page.py` | 16,826 | `cb36ce4235ce66c70572bf7d9513b0948d5fd3ddea732bf465466f1e3f47e98a` | 200 / 逐字节一致 |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/ui/trial_app.py` | 7,431 | `3e0409fa54af83e9c75b96796e55d4e8900eae10763d0f199d3bc08d02d980b7` | 200 / 逐字节一致 |
| `_tmp-ncm2-stage2d/ncm2/tests/test_source_policy_wide.py` | 7,713 | `679d738fc75e6f62466e8598eb8e8214bfbef15d5fe3737929837d4e62e687b5` | 200 / 逐字节一致 |
| `_tmp-ncm2-stage2d/ncm2/tests/test_ui_trial_import_loop.py` | 15,037 | `e5bdde507abe608ffed04f17db50575d645cc983f7ce6965cd5039d06170c1e1` | 200 / 逐字节一致 |

## 2. 测试结果（Linux offscreen，tmp_path 隔离）

- 定向套件：**64 passed**。
- 全量回归：**1833 passed, 2 skipped, 0 failed, 107 warnings**（405.92s）；原始输出见 `stage2d-impl_来源放宽与四分类_测试记录.txt`。
- 环境：Python 3.12.11 / pytest 9.2.0 / SQLAlchemy 2.1.9 / PySide6 6.12.1 / cryptography 51.0.1。

## 3. 提交链

基线链（旧→新）：`26fab4e3` → `4e0c06c` → `5f1608d` → `3a4c162` → `47beaef` → `5e79d3b` → `cd9fea9` → `a77d0d1` → `ccd3a35` → `be60fe6` → `1b15cc0` → `638281e` → `87d2c79` → `e64090d`。

本批：`e64090debd1ba78e808a1adcedc1cb2cd89e764d` → **`265ec410e0e2825b8e84d05ad71bd80700332d9c`**（试用来源放宽 + 四分类）。

## 备注

- 本记录文件自身 blob 的 SHA-256 在提交后由 `git show HEAD:<本文件>` / 远端 Raw 复核；记录内其余条目均为 HEAD blob 实测值。
- 本轮未连正式库 / 正式资料目录 / 真实云端；缤纷 S3 暂停；生产授权挂账①未解除；未改生产装配 `app.py`。
- Windows 真实打包版端到端验收待 Windows 设备在线后补做；既有 14 项 Windows 遗留如实记录，未判通过。
