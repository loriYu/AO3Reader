"""端到端自检脚本：在临时目录里生成小说与多层压缩包，跑完整导入流水线。

用法:
    D:\\ncm\\venv\\Scripts\\python.exe scripts\\selftest.py
    可用环境变量 NCM_SELFTEST_DIR 指定工作目录（默认 D:\\ncm\\selftest，避免占用 C 盘）
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402

import os

WORK = Path(os.environ.get("NCM_SELFTEST_DIR") or r"F:\NCM\dev\selftest")

NOVEL_A = """书名：斗破苍穹
作者：天蚕土豆

第一章 陨落的天才
"斗之力，三段！"望着测验魔石碑上面闪亮得甚至有些刺眼的五个大字，
少年面无表情，唇角有着一抹自嘲。正文正文正文。

第二章 斗气大陆
这里是属于斗气的世界，没有花俏艳丽的魔法，有的，仅仅是繁衍到巅峰的斗气！

第三章 客人
萧炎抬起头，望着那扇门，心里想着一些事情。
"""

NOVEL_B = """作者：忘语
《凡人修仙传》

第一回 山边小村
二愣子坐在田埂上，看着远处的山。

第二回 青牛镇
韩立这一年七岁，跟着三叔去镇上。

第三回 七玄门
墨大夫是个瘦削的老人，眼神却亮得吓人。

第四回 铁奴
韩立在天上飞，心里却很平静。

第五回 试药
这一章写了很多很多字，用来测试章节识别和字数统计。
"""


def make_samples(folder: Path) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    a = folder / "斗破苍穹 - 天蚕土豆.txt"
    a.write_text(NOVEL_A, encoding="utf-8")

    b = folder / "凡人修仙传.txt"
    b.write_bytes(NOVEL_B.encode("gb18030"))

    # 多层嵌套：outer.zip → inner.zip → 小说
    inner_dir = folder / "_build_inner"
    inner_dir.mkdir(exist_ok=True)
    inner_txt = inner_dir / "test小说 - 测试作者（精校版）.txt"
    inner_txt.write_text(
        "第一章 开始\n这是嵌套压缩包里的测试小说正文。\n第二章 继续\n还有更多内容。\n",
        encoding="utf-8",
    )
    inner_zip = folder / "inner.zip"
    with zipfile.ZipFile(inner_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(inner_txt, arcname=inner_txt.name)
    outer_zip = folder / "小说合集.zip"
    with zipfile.ZipFile(outer_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(inner_zip, arcname="合集A/inner.zip")
        zf.writestr("合集A/说明.txt", "这是合集说明，不是小说。")

    # 加密 zip（AES，需 7-Zip 解压）与加密 7z
    seven = shutil.which("7z") or shutil.which("7z.exe")
    if seven:
        secret_txt = folder / "_build_inner" / "加密小说 - 某人.txt"
        secret_txt.write_text("第一章 秘密\n这是一本需要密码才能打开的小说。\n", encoding="utf-8")
        subprocess.run([seven, "a", "-tzip", "-psecret123", "-mem=AES256",
                        str(folder / "加密合集.zip"), str(secret_txt)], check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run([seven, "a", "-t7z", "-psecret123",
                        str(folder / "加密合集.7z"), str(secret_txt)], check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    for temp in (inner_dir, inner_zip):
        if temp.exists() and temp.name == "_build_inner":
            shutil.rmtree(temp, ignore_errors=True)
        elif temp.exists():
            temp.unlink()
    return [a, b, folder / "小说合集.zip", folder / "加密合集.zip", folder / "加密合集.7z"]


def main() -> int:
    if WORK.exists():
        shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)
    samples_dir = WORK / "samples"
    samples = make_samples(samples_dir)

    config = Config({"data_root": str(WORK / "data"), "min_free_gb": 0.5}, path=WORK / "config.json")
    config.save()
    ctx = AppContext(config)
    ctx.vault.initialize("master123")
    ctx.passwords.add("secret123", note="测试密码")

    print(f"7z: {shutil.which('7z')}")
    print(f"samples: {[p.name for p in samples if p.exists()]}")

    ctx.start_services()
    for path in samples:
        if path.suffix.lower() in (".zip", ".7z", ".rar"):
            ctx.importer.enqueue(path, source_kind="archive")
        elif path.is_file():
            ctx.importer.enqueue(path)

    deadline = time.time() + 180
    last = ""
    while time.time() < deadline:
        tasks = ctx.task_center.list_tasks()
        line = " | ".join(f"{t['type']}:{t['status']}:{t['message'][:40]}" for t in tasks)
        if line != last:
            print("TASKS>", line)
            last = line
        if tasks and all(t["status"] in ("success", "failed", "cancelled") for t in tasks):
            break
        time.sleep(1.5)

    print("\n=== 任务结果 ===")
    for task in ctx.task_center.list_tasks():
        print(f"- {task['type']} {task['status']} ({task['progress']}%) {task['message']}")
        if task["error"]:
            print(f"  error: {task['error'][:400]}")
        print(f"  payload: { {k: v for k, v in task['payload'].items() if k in ('phase','summary','failed','duplicates','confirm_book_ids')} }")

    print("\n=== 书库 ===")
    for row in ctx.library.list_books():
        print(f"- {row['title']} / {row['author']} / {row['formats']} / {row['chars']}字 / 待确认={row['needs_confirm']}")

    print("\n=== 待删除区 ===")
    for item in ctx.safety.pending_delete_items():
        print(f"- {item['rel']} ({item['size']} bytes) 存在={item['exists']}")

    print("\n=== 数据库 ===")
    print(ctx.stats())

    ctx.shutdown()
    print("\nSELFTEST DONE ->", WORK)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
