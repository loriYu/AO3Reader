# R-merge1 Raw 指纹核验记录

- 核验 HEAD：`5e79d3b20af84d61951e203dff1eb4ed3f534fb0`（父 `47beaef9531f6304e549b3451ddef4dbd6e27ea0`）；origin/main 同 HEAD。
- 核验方式：`git show <HEAD>:<path>` 取本地 blob，与 `https://raw.githubusercontent.com/loriYu/AO3Reader/<HEAD>/<path>` 远端 Raw 逐字节比对；HTTP 状态、Content-Length、字节数、SHA-256 一致。

| 文件 | 字节 | SHA-256 | HTTP / 一致性 |
|---|---|---|---|
| `.gitignore` | 249 | `dad35d80c2accdfd39118975bf936d6a82459950cad628c4d5e7037386515675` | 200 / 逐字节一致 |
| `_tmp-ncm2-stage2d/ncm2/README.md` | 2072 | `ef1e354f97a29481bc7c0486321616690a45bc805c68331c53a0e5bb3a9be2a9` | 200 / 逐字节一致 |
| `_tmp-ncm2-stage2d/ncm2/scripts/run_trial.sh` | 1308 | `da70fd04b604d44a9b34d17194bdc0b5eaed5a854e478037f352f584542076e2` | 200 / 逐字节一致 |
| `_tmp-ncm2-stage2d/ncm2/scripts/run_trial.ps1` | 1431 | `77af6a01fccab5c6c8161794b7d2f8e647a6fe6a58a372d75a063eaf4f8b8a22` | 200 / 逐字节一致 |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_R-merge1_第一版隔离试用交付说明.md` | 10109 | `962234f2683e62f17a9b861e5d418a698fbee76a020ef3630324f0610221e3e5` | 200 / 逐字节一致 |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_R-merge1_测试记录.txt` | 2870 | `4dd1248045d238398a41209a591b8be704ce917f0b1ff7a7798c82fa97422a50` | 200 / 逐字节一致 |

## 提交链

- `26fab4e35a2c6286b5ee06f50efeffeb6ccb0a29` → `4e0c06c05204864e540e662aba81778f8ade3363`（confirm_books 分流）→ `5f1608d65f6cc28df94a3c84598a26ad9ce0f960`（R-merge1 盘点）→ `3a4c162ed3ff0f14da9233251061638933398bf4`（启动脚本与交付说明）→ `47beaef9531f6304e549b3451ddef4dbd6e27ea0`（文档回填）→ `5e79d3b20af84d61951e203dff1eb4ed3f534fb0`（最终 HEAD）。

## 备注

- 本记录文件自身 blob 的 SHA-256 在提交后由 `git show HEAD:<本文件>` / 远端 Raw 复核；记录内其余五项均为 HEAD blob 实测值。
- 本轮未改业务源码；未连正式库 / 正式资料目录 / 真实云端；缤纷 S3 暂停。
