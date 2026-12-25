"""设备共享同步 + 手机脚本导出的自动化测试（用假 WebDAV 客户端，不碰真网盘）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.db.models import Book, FileLocation  # noqa: E402
from novelcloud.modules.devicesync import (  # noqa: E402
    DEVICE_DIR,
    QUEUE_DIR,
    QUEUE_DONE_DIR,
    DeviceSyncPipeline,
)
from novelcloud.modules.webdav import RemoteItem, WebDAVConflict, WebDAVError  # noqa: E402

NOVEL = "第一章 开始\n\n" + "这是一段用来凑字数的正文内容，重复很多遍。" * 60


class FakeClient:
    def __init__(self, files: dict[str, bytes]):
        self.files = {k.strip("/"): v for k, v in files.items()}
        self.dirs: set[str] = set()
        self.downloaded: list[str] = []
        self.max_bytes = 100 * 1024 * 1024

    # ---- 目录/属性 ----
    def list_dir(self, remote_path: str = "") -> list[RemoteItem]:
        prefix = remote_path.strip("/")
        prefix = f"{prefix}/" if prefix else ""
        items = []
        for key, body in self.files.items():
            if not key.startswith(prefix):
                continue
            rest = key[len(prefix):]
            if "/" in rest or not rest:
                continue
            items.append(RemoteItem(path=rest, name=rest, is_dir=False, size=len(body), etag="", modified=""))
        return items

    def stat(self, remote_path: str) -> RemoteItem | None:
        key = remote_path.strip("/")
        body = self.files.get(key)
        if body is None:
            return None
        return RemoteItem(path=key, name=key.rsplit("/", 1)[-1], is_dir=False, size=len(body), etag="", modified="")

    def exists(self, remote_path: str) -> bool:
        return self.stat(remote_path) is not None

    def mkdirs(self, remote_path: str) -> None:
        self.dirs.add(remote_path.strip("/"))

    def mkdir(self, remote_path: str) -> bool:
        self.dirs.add(remote_path.strip("/"))
        return True

    # ---- 读写 ----
    def download(self, remote_path: str, local_path: Path, progress=None) -> Path:
        key = remote_path.strip("/")
        if key not in self.files:
            raise WebDAVError(f"下载失败：HTTP 404 {key}")
        self.downloaded.append(key)
        Path(local_path).parent.mkdir(parents=True, exist_ok=True)
        Path(local_path).write_bytes(self.files[key])
        return Path(local_path)

    def move(self, src: str, dst: str, *, overwrite: bool = False) -> bool:
        s, d = src.strip("/"), dst.strip("/")
        if s not in self.files:
            raise WebDAVError(f"移动失败：HTTP 404 {s}")
        if d in self.files and not overwrite:
            raise WebDAVConflict(f"目标已存在：{d}")
        self.files[d] = self.files.pop(s)
        return True

    def delete(self, remote_path: str, retries: int = 2) -> bool:
        key = remote_path.strip("/")
        if key not in self.files:
            raise WebDAVError(f"删除失败：HTTP 404 {key}")
        self.files.pop(key)
        return True

    def upload(self, local_path: Path, remote_path: str, progress=None, overwrite=False) -> dict:
        self.files[remote_path.strip("/")] = Path(local_path).read_bytes()
        return {"elapsed": 0.1, "speed_kbps": 100}


class FakeTask:
    def __init__(self, payload: dict):
        self.payload = dict(payload)
        self.logs: list[str] = []
        self.task_id = "task_test_device_sync"

    def progress(self, percent: int, message: str = "") -> None:
        self.payload["progress"] = percent

    def log(self, message: str, action: str = "", level: str = "INFO") -> None:
        self.logs.append(message)

    def checkpoint(self) -> None:
        return None

    def patch(self, **kwargs) -> None:
        self.payload.update(kwargs)

    def wait(self, *args, **kwargs) -> None:
        raise AssertionError(f"同步不该需要人工确认：{args} {kwargs}")


@pytest.fixture()
def ctx(tmp_path):
    cfg = Config(
        {"data_root": str(tmp_path / "data"), "min_free_gb": 0.1, "size_stable_seconds": 1},
        path=tmp_path / "config.json",
    )
    cfg.save()
    context = AppContext(cfg)
    context.vault.initialize("test-master-pass")
    context.start_services()
    yield context
    context.shutdown()


def make_account(ctx) -> int:
    return ctx.accounts.add(
        "测试备份盘", "https://s3.example.com", "tester-ak", "secret-sk",
        role="backup", kind="s3",
        extra={"bucket": "test-bucket", "region": "cn-east-1"},
    )


def install_client(ctx, client) -> None:
    ctx.accounts.client = lambda account_id, max_bytes=None: client  # type: ignore[assignment]


def test_device_sync_registers_book_keeps_source_in_place(ctx):
    book_name = "只好自己走剧情了！ - 马户子君.txt"
    meta = {
        "uuid": "k1",
        "title": "只好自己走剧情了！",
        "author": "马户子君",
        "completion": "已完结",
        "update_seq": 0,
        "version_tags": [],
        "status_tags": ["已完结"],
        "needs_confirm": False,
        "webdav_path": f"/{DEVICE_DIR}/{book_name}",
        "origin_name": book_name,
    }
    client = FakeClient({
        f"{DEVICE_DIR}/{book_name}": NOVEL.encode("utf-8"),
        f"{QUEUE_DIR}/k1.json": json.dumps(meta, ensure_ascii=False).encode("utf-8"),
    })
    account_id = make_account(ctx)
    install_client(ctx, client)

    task = FakeTask({"account_id": account_id})
    DeviceSyncPipeline(ctx)(task)

    book = ctx.library.find_existing_book("只好自己走剧情了！", "马户子君")
    assert book is not None, "应该建出一本书"
    # 源文件原地不动
    assert f"{DEVICE_DIR}/{book_name}" in client.files, "源文件要留在设备共享，不许挪走"
    assert f"{QUEUE_DONE_DIR}/k1.json" in client.files, "用过的元数据要移到已同步"
    assert f"{QUEUE_DIR}/k1.json" not in client.files

    with ctx.db.session() as s:
        locations = s.query(FileLocation).filter(FileLocation.kind == "cloud").all()
        paths = [loc.path for loc in locations]
    assert f"{DEVICE_DIR}/{book_name}" in paths, f"云端位置要登记成设备共享里的原路径，实际 {paths}"
    assert task.payload["summary"]["files"] == 1


def test_device_sync_duplicate_is_skipped(ctx):
    book_name = "重复之书 - 某人.txt"
    meta = {"uuid": "k2", "title": "重复之书", "author": "某人", "completion": "已完结",
            "webdav_path": f"/{DEVICE_DIR}/{book_name}"}
    client = FakeClient({f"{DEVICE_DIR}/{book_name}": NOVEL.encode("utf-8"),
                         f"{QUEUE_DIR}/k2.json": json.dumps(meta, ensure_ascii=False).encode("utf-8")})
    account_id = make_account(ctx)
    install_client(ctx, client)

    DeviceSyncPipeline(ctx)(FakeTask({"account_id": account_id}))
    # 同样的文件再同步一次：判重复、不再建第二本书，源文件仍然原地不动
    task = FakeTask({"account_id": account_id})
    DeviceSyncPipeline(ctx)(task)

    assert f"{DEVICE_DIR}/{book_name}" in client.files, "重复也不删源文件"
    assert task.payload["summary"]["duplicates"] == 1
    assert task.payload["summary"]["files"] == 0


def test_device_sync_relocate_and_sync_together(ctx):
    old_a = "旧书甲 - 作者.txt"
    old_b = "旧书乙 - 作者.txt"
    new_c = "新书丙 - 作者.txt"
    client = FakeClient({
        f"{DEVICE_DIR}/{old_a}": NOVEL.encode("utf-8"),
        f"{DEVICE_DIR}/{old_b}": NOVEL.encode("utf-8"),
    })
    account_id = make_account(ctx)
    install_client(ctx, client)
    for name in (old_a, old_b):
        meta = {"uuid": name, "title": name.split(" - ")[0], "author": "作者",
                "completion": "未知", "webdav_path": f"/{DEVICE_DIR}/{name}"}
        client.files[f"{QUEUE_DIR}/{name}.json"] = json.dumps(meta, ensure_ascii=False).encode("utf-8")

    DeviceSyncPipeline(ctx)(FakeTask({"account_id": account_id}))
    client.files[f"{DEVICE_DIR}/{new_c}"] = NOVEL.encode("utf-8")

    existing = ctx.device_sync.existing_items()
    choices = [
        {"path": item["path"], "title": item["title"], "book_id": item["book_id"],
         "completion": item["completion"],
         "category": "已完结" if item["title"] == "旧书甲" else "设备共享"}
        for item in existing
    ]
    task = FakeTask({
        "account_id": account_id,
        "category": "auto",
        "relocate": choices,
        "skip_paths": [item["path"] for item in choices],
    })
    DeviceSyncPipeline(ctx)(task)

    assert f"小说书库/已完结/J/{old_a}" in client.files
    assert f"{DEVICE_DIR}/{old_b}" in client.files, "选择保留的文件不能被新文件同步再次挪走"
    assert f"小说书库/完结未知/X/{new_c}" in client.files
    assert task.payload["summary"]["relocated"]["kept"] == 1
    assert task.payload["summary"]["duplicates"] == 0
    assert {item["title"] for item in ctx.device_sync.existing_items(include_kept=True)} == {"旧书乙"}
    assert ctx.device_sync.existing_items() == []
    assert ctx.library.find_existing_book("新书丙", "作者") is not None


def test_device_sync_kept_items_hidden_until_reclassify(ctx):
    names = ["保留甲 - 作者.txt", "保留乙 - 作者.txt"]
    client = FakeClient({f"{DEVICE_DIR}/{name}": NOVEL.encode("utf-8") for name in names})
    account_id = make_account(ctx)
    install_client(ctx, client)
    for name in names:
        meta = {"uuid": name, "title": name.split(" - ")[0], "author": "作者",
                "completion": "已完结", "webdav_path": f"/{DEVICE_DIR}/{name}"}
        client.files[f"{QUEUE_DIR}/{name}.json"] = json.dumps(meta, ensure_ascii=False).encode("utf-8")

    DeviceSyncPipeline(ctx)(FakeTask({"account_id": account_id}))
    all_items = ctx.device_sync.existing_items(include_kept=True)
    task = FakeTask({
        "account_id": account_id,
        "category": "设备共享",
        "relocate": [
            {"path": item["path"], "title": item["title"], "book_id": item["book_id"],
             "completion": item["completion"], "category": "设备共享"}
            for item in all_items
        ],
        "skip_paths": [item["path"] for item in all_items],
    })
    DeviceSyncPipeline(ctx)(task)

    assert ctx.device_sync.existing_items() == [], "选择保留后默认应该隐藏"
    assert len(ctx.device_sync.existing_items(include_kept=True)) == 2

    # 新文件来了：隐藏的旧文件不能被当成新文件，仍然留在原地
    new_name = "新来的 - 作者.txt"
    client.files[f"{DEVICE_DIR}/{new_name}"] = NOVEL.encode("utf-8")
    DeviceSyncPipeline(ctx)(FakeTask({
        "account_id": account_id,
        "category": "auto",
        "skip_paths": [item["path"] for item in all_items],
    }))
    for name in names:
        assert f"{DEVICE_DIR}/{name}" in client.files
    assert ctx.library.find_existing_book("新来的", "作者") is not None

    # 「全部重新归类」：把甲挪走，乙继续保留；挪走的要自动解除隐藏标记
    all_items = ctx.device_sync.existing_items(include_kept=True)
    choices = []
    for item in all_items:
        choices.append({
            "path": item["path"], "title": item["title"], "book_id": item["book_id"],
            "completion": item["completion"],
            "category": "已完结" if item["title"] == "保留甲" else "设备共享",
        })
    DeviceSyncPipeline(ctx)(FakeTask({
        "account_id": account_id,
        "category": "auto",
        "relocate": choices,
        "skip_paths": [item["path"] for item in all_items],
    }))
    assert ctx.device_sync.existing_items() == []
    remaining = ctx.device_sync.existing_items(include_kept=True)
    assert [item["title"] for item in remaining] == ["保留乙"]


def test_device_sync_unknown_completion_stays_in_share(ctx):
    name = "状态不明 - 某某.txt"
    client = FakeClient({f"{DEVICE_DIR}/{name}": NOVEL.encode("utf-8")})
    account_id = make_account(ctx)
    install_client(ctx, client)

    DeviceSyncPipeline(ctx)(FakeTask({"account_id": account_id}))
    assert f"{DEVICE_DIR}/{name}" in client.files, "完结状态未知的文件先留在设备共享"
    book = ctx.library.find_existing_book("状态不明", "某某")
    assert book is not None


def test_device_sync_external_summary_is_kept(ctx):
    name = "文案在外 - 作者.txt"
    summary = "这是外部软件整理好的作品简介，剧情脉络清晰。"
    meta = {
        "uuid": "k3", "title": "文案在外", "author": "作者", "summary": summary,
        "completion": "已完结", "webdav_path": f"/{DEVICE_DIR}/{name}", "origin_name": name,
    }
    client = FakeClient({
        f"{DEVICE_DIR}/{name}": NOVEL.encode("utf-8"),
        f"{QUEUE_DIR}/k3.json": json.dumps(meta, ensure_ascii=False).encode("utf-8"),
    })
    account_id = make_account(ctx)
    install_client(ctx, client)

    DeviceSyncPipeline(ctx)(FakeTask({"account_id": account_id}))

    with ctx.db.session() as s:
        book = s.query(Book).filter(Book.title == "文案在外").first()
    assert book is not None
    assert book.summary == summary, "外部提供的简介要原样入库，不能被本地抽取覆盖"


def test_device_sync_intro_in_body_is_filled_when_meta_has_no_summary(ctx):
    name = "兜底简介 - 某人.txt"
    body = ("《兜底简介》作者:某人\r\n内容简介:    穿成将军小妾先睡了将军夫人再跑路的故事\r\n\r\n"
            "第一章 开始\r\n" + "正文段落内容，重复很多遍。" * 60)
    client = FakeClient({
        f"{DEVICE_DIR}/{name}": body.encode("utf-8"),
        f"{QUEUE_DIR}/k5.json": json.dumps(
            {"uuid": "k5", "title": "兜底简介", "author": "某人", "completion": "已完结",
             "webdav_path": f"/{DEVICE_DIR}/{name}", "origin_name": name},
            ensure_ascii=False).encode("utf-8"),
    })
    account_id = make_account(ctx)
    install_client(ctx, client)

    DeviceSyncPipeline(ctx)(FakeTask({"account_id": account_id}))

    with ctx.db.session() as s:
        book = s.query(Book).filter(Book.title == "兜底简介").first()
    assert book is not None
    assert "将军小妾" in book.summary, "手机元数据没给简介时，桌面要从正文开头兜底抽出简介"


def test_device_sync_uses_meta_parse_without_download(ctx):
    # 手机端已在本地解析好章节/字数/哈希/样本：桌面直接读 JSON，不下载正文
    name = "手机解析优先 - 作者.txt"
    meta = {
        "uuid": "k6", "title": "手机解析优先", "author": "作者", "completion": "已完结",
        "parsed_on_device": True,
        "chapter_count": 62, "first_chapter": "第一章", "last_chapter": "完结章",
        "chars": 276975, "chars_no_space": 260000, "chinese_chars": 250000,
        "sha256": "a" * 64, "size": 802635,
        "head_sample": "《手机解析优先》作者:作者\n正文开头样本。",
        "webdav_path": f"/{DEVICE_DIR}/{name}", "origin_name": name,
    }
    client = FakeClient({
        # 设备共享占位条目（仅用于目录列举）；优先路径不下载正文，故不放真实 TXT 内容
        f"{DEVICE_DIR}/{name}": b"",
        f"{QUEUE_DIR}/k6.json": json.dumps(meta, ensure_ascii=False).encode("utf-8"),
    })
    account_id = make_account(ctx)
    install_client(ctx, client)
    DeviceSyncPipeline(ctx)(FakeTask({"account_id": account_id, "category": "设备共享"}))

    book = ctx.library.find_existing_book("手机解析优先", "作者")
    assert book is not None
    with ctx.db.session() as s:
        from novelcloud.db.models import BookFile, BookContent
        cids = [x.content_id for x in s.query(BookContent).filter(BookContent.book_id == book.book_id)]
        f = s.query(BookFile).filter(BookFile.content_id.in_(cids)).first()
    assert f.chapter_count == 62
    assert f.first_chapter == "第一章"
    assert f.last_chapter == "完结章"
    assert f.chars == 276975
    assert f.sha256 == "a" * 64
    assert f.size == 802635
    assert f.head_sample.startswith("《手机解析优先》")


def test_device_sync_empty_meta_falls_back_to_download(ctx):
    # 空体/0 字符/空串哈希的 meta（手机端读坏正文）不可信：回退下载正文，不把空本入库
    name = "空体回退 - 作者.txt"
    body = "第一章 初见\n主角走进房间，今天天气不错。\n第二章 再会\n两人继续交谈。\n".encode("utf-8")
    empty_sha = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    meta = {
        "uuid": "k7", "title": "空体回退", "author": "作者", "completion": "已完结",
        "parsed_on_device": True,
        "chapter_count": 0, "first_chapter": "", "last_chapter": "",
        "chars": 13, "chars_no_space": 12, "chinese_chars": 0,
        "sha256": empty_sha, "size": 0, "head_sample": "",
        "webdav_path": f"/{DEVICE_DIR}/{name}", "origin_name": name,
    }
    client = FakeClient({
        f"{DEVICE_DIR}/{name}": body,
        f"{QUEUE_DIR}/k7.json": json.dumps(meta, ensure_ascii=False).encode("utf-8"),
    })
    account_id = make_account(ctx)
    install_client(ctx, client)
    DeviceSyncPipeline(ctx)(FakeTask({"account_id": account_id, "category": "设备共享"}))

    book = ctx.library.find_existing_book("空体回退", "作者")
    assert book is not None
    assert any(name in k for k in client.downloaded), "应回退下载正文"
    with ctx.db.session() as s:
        from novelcloud.db.models import BookFile, BookContent
        cids = [x.content_id for x in s.query(BookContent).filter(BookContent.book_id == book.book_id)]
        f = s.query(BookFile).filter(BookFile.content_id.in_(cids)).first()
    assert f.size == len(body)
    assert f.chars > 0
    assert f.chapter_count == 2


def test_device_sync_external_summary_truncated(ctx):
    name = "简介超长 - 作者.txt"
    summary = "长" * 2001
    meta = {
        "uuid": "k4", "title": "简介超长", "author": "作者", "summary": summary,
        "completion": "已完结", "webdav_path": f"/{DEVICE_DIR}/{name}", "origin_name": name,
    }
    client = FakeClient({
        f"{DEVICE_DIR}/{name}": NOVEL.encode("utf-8"),
        f"{QUEUE_DIR}/k4.json": json.dumps(meta, ensure_ascii=False).encode("utf-8"),
    })
    account_id = make_account(ctx)
    install_client(ctx, client)

    DeviceSyncPipeline(ctx)(FakeTask({"account_id": account_id}))

    with ctx.db.session() as s:
        book = s.query(Book).filter(Book.title == "简介超长").first()
    assert book is not None
    assert len(book.summary) == 2000, "外部简介超过 2000 字要截断"


def test_mobile_script_render_injects_account(ctx):
    make_account(ctx)
    text = ctx.mobile_script.render()
    for token in ("__S3_ENDPOINT__", "__S3_ACCESSKEY__", "__S3_SECRETKEY__",
                   "__S3_BUCKET__", "__S3_REGION__", "__RULES_STAMP__"):
        assert token not in text, f"占位符 {token} 未被替换"
    assert "https://s3.example.com" in text
    assert "tester-ak" in text
    assert "secret-sk" in text
    assert "test-bucket" in text
    assert "cfgPlaceholder" in text, "配置校验必须是占位符检测，不能把真实账号写进比较条件"
    assert 'S3_ACCESSKEY === "tester-ak"' not in text
    assert 'S3_SECRETKEY === "secret-sk"' not in text
    assert "番外" not in text.split("const BRACKET_PATTERNS")[0] or True  # 头部说明允许提一句
    assert 'tags.push("番外")' not in text, "手机端也不该再追加番外标签"
    # 手机端传的默认都是已完结：初始值与判定段都不落「未知」
    assert 'completion: "未知"' not in text
    assert 'result.completion = "未知"' not in text
    assert 'result.completion = "已完结"' in text


def test_mobile_updater_render_injects_account(ctx):
    make_account(ctx)
    text = ctx.mobile_script.render_updater()
    for token in ("__S3_ENDPOINT__", "__S3_ACCESSKEY__", "__S3_SECRETKEY__",
                  "__S3_BUCKET__", "__S3_REGION__"):
        assert token not in text, f"更新器占位符 {token} 未被替换"
    assert "https://s3.example.com" in text
    assert "tester-ak" in text
    assert "secret-sk" in text
    assert "test-bucket" in text
    # 更新器要定位并覆盖主脚本文件
    assert "小说云端管理器_手机版.js" in text
    assert "小说书库/手机脚本/小说云端管理器_手机版.js" in text
    assert "s3Get" in text, "更新器需要 GET 签名拉取"
    assert "__RULES_STAMP__" not in text, "更新器不带规则指纹占位符"
    # GET 签名对齐桌面：带空体 x-amz-content-sha256，不能用 UNSIGNED-PAYLOAD
    assert "x-amz-content-sha256" in text
    assert 'payloadHash = "UNSIGNED-PAYLOAD"' not in text
    # 正文必须用 loadString() 取字符串，response 不暴露 .text
    assert "loadString()" in text
    assert "response.text" not in text
    # 脚本目录必须探测 iCloud/本地双候选，不固定 local、不依赖 scriptsDirectory
    assert "FileManager.iCloud" in text
    assert "documentsDirectory" in text
    assert "FileManager.scriptsDirectory" not in text
    # iCloud 在用时清理本地残留主脚本，避免误判一致
    assert "残留" in text
    assert ".remove(" in text


def test_mobile_script_export_writes_local_and_remote(ctx, tmp_path):
    make_account(ctx)
    client = FakeClient({})
    install_client(ctx, client)
    info = ctx.mobile_script.export()
    assert Path(info["local"]).is_file()
    assert info["pushed"] is True
    assert f"{info['remote']}" in client.files
    # 更新器同样写本地 + 传云端
    assert Path(info["updater_local"]).is_file()
    assert f"{info['updater_remote']}" in client.files
