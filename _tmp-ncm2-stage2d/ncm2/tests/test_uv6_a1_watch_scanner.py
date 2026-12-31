"""UV-6 A1 监控目录扫描纯逻辑隔离测试。

覆盖任务书九项：正常扫描、未稳定不入队、稳定后生成记录、历史重复去重、
已有任务去重、不可读跳过、目录缺失 / 扫描失败 fail-closed、多次扫描结果一致、
不发生真实导入 / 正式库写入 / 云端操作。

R1 补充：历史指纹去重与活动路径去重拆分为两套独立机制；历史按完整
fingerprint 判定（查持久化记录），活动路径去重仅统计活动态 import-books；
已完成 / 已失败历史任务与其他任务类型不得按路径阻止新版本；目录枚举错误
fail-closed，不完整扫描不得报成功。

隔离环境：临时目录 + 隔离 SQLite；不连云端、不写 books / book_files 正式资料表；
扫描器只登记 ``import-books`` 候选任务记录，不 confirm、不入队、不执行 handler。
"""

from __future__ import annotations

import os
import zipfile
from pathlib import Path

import pytest

from ncm2.db.database import Database
from ncm2.library.ingest.watch_scanner import WatchScanner
from ncm2.library.orm import BookFileRow, BookRow
from ncm2.tasks import TaskRepository, TaskStatus
from sqlalchemy import select


class _Clock:
    """可推进的注入时钟。"""

    def __init__(self, t: float = 1000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


def _env(tmp_path: Path):
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    repo = TaskRepository(db)
    return db, repo


def _touch(d: Path, name: str, body: str = "正文内容，铺陈情节展开。") -> Path:
    p = d / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(body.encode("utf-8"))
    return p


def _count(db: Database, model: type) -> int:
    with db.session() as s:
        return len(s.scalars(select(model)).all())


def _make_zip(path: Path) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("甲-山中来信.txt", "合集内正文内容。".encode("utf-8"))


# ------------------------------------------------------------------ 正向

def test_normal_file_scanned_and_registered(tmp_path: Path):
    """正常可受理文件：稳定后登记一条 import-books 候选记录。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    _touch(watch, "林晚照-河上月色.txt")

    scanner = WatchScanner(repo, stable_seconds=0)
    report = scanner.scan([str(watch)])

    assert report.ok is True
    assert len(report.discovered) == 1
    assert report.skipped == ()
    records = repo.list()
    assert len(records) == 1
    rec = records[0]
    assert rec.task_type == "import-books"
    assert rec.source == "watch"
    assert Path(rec.params_json)  # params 持久化
    params = TaskRepository.params(rec)
    assert params["source_kind"] == "watch"
    assert Path(params["paths"][0]).name == "林晚照-河上月色.txt"
    # 候选记录未入队：仍为 PENDING。
    assert rec.status == "pending"


def test_stable_file_registers_record(tmp_path: Path):
    """大小稳定满阈值后放行并生成任务记录。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    _touch(watch, "顾清让-青峦旧闻.txt")

    clock = _Clock(1000.0)
    scanner = WatchScanner(repo, stable_seconds=30, time_func=clock)

    # 首次见：未稳定，不入队。
    first = scanner.scan([str(watch)])
    assert first.discovered == ()
    assert all(i.reason == "stabilizing" for i in first.skipped)
    assert len(repo.list()) == 0

    # 时钟推进满阈值：放行。
    clock.t = 1031.0
    second = scanner.scan([str(watch)])
    assert len(second.discovered) == 1
    assert len(repo.list()) == 1


# ------------------------------------------------------------------ 稳定性

def test_unstable_file_not_enqueued(tmp_path: Path):
    """大小未稳定期间不入队、不产生任务记录。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    _touch(watch, "待稳定-一本.txt")

    clock = _Clock(1000.0)
    scanner = WatchScanner(repo, stable_seconds=30, time_func=clock)

    first = scanner.scan([str(watch)])
    assert first.discovered == ()
    assert first.skipped[0].reason == "stabilizing"

    clock.t = 1010.0  # 仍未满 30 秒
    second = scanner.scan([str(watch)])
    assert second.discovered == ()
    assert second.skipped[0].reason == "stabilizing"
    assert len(repo.list()) == 0


# ------------------------------------------------------------------ 去重

def test_repeat_scan_history_no_duplicate(tmp_path: Path):
    """同一文件多次扫描：历史指纹去重，不重复入队。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    _touch(watch, "重复-一本.txt")

    scanner = WatchScanner(repo, stable_seconds=0)
    first = scanner.scan([str(watch)])
    assert len(first.discovered) == 1

    second = scanner.scan([str(watch)])
    assert second.discovered == ()
    assert any(i.reason == "already" for i in second.skipped)
    assert len(repo.list()) == 1


def test_existing_task_source_not_repeated(tmp_path: Path):
    """已有任务记录登记过的源路径，不重复生成候选。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    p = _touch(watch, "已有任务-一本.txt")

    # 先登记一条既有任务记录（模拟此前已入队 / 在表中的记录）。
    repo.create(
        task_type="import-books",
        name="既有任务",
        params={"paths": [str(p)], "source_kind": "manual"},
    )

    scanner = WatchScanner(repo, stable_seconds=0)
    report = scanner.scan([str(watch)])

    assert report.discovered == ()
    assert any(i.reason == "active" for i in report.skipped)
    # 未新增候选记录。
    assert len(repo.list()) == 1


# ------------------------------------------------------------------ 可读 / 格式

def test_inaccessible_file_skipped(tmp_path: Path):
    """不可读文件安全跳过，不生成记录；测试结束恢复权限。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    p = _touch(watch, "被占用-一本.txt")
    os.chmod(p, 0o000)
    try:
        scanner = WatchScanner(repo, stable_seconds=0)
        report = scanner.scan([str(watch)])
        assert report.discovered == ()
        assert any(i.reason == "busy" for i in report.skipped)
        assert len(repo.list()) == 0
    finally:
        os.chmod(p, 0o644)


def test_unsupported_and_sidecar_and_ignored_skipped(tmp_path: Path):
    """未支持格式、sidecar、忽略目录均跳过，不生成候选。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    _touch(watch, "读物.rar")
    _touch(watch, "打包.7z")
    _touch(watch, "林晚照-河上月色.json")  # sidecar
    nested = watch / "__macosx"
    _touch(nested, "忽略目录里.txt")
    _touch(watch, "正常-一本.txt")

    scanner = WatchScanner(repo, stable_seconds=0)
    report = scanner.scan([str(watch)])

    reasons = {i.original_name: i.reason for i in report.skipped}
    assert reasons["读物.rar"] == "unsupported"
    assert reasons["打包.7z"] == "unsupported"
    assert reasons["林晚照-河上月色.json"] == "sidecar"
    assert reasons["忽略目录里.txt"] == "ignored"
    assert len(report.discovered) == 1
    assert report.discovered[0].original_name == "正常-一本.txt"


def test_zip_accepted(tmp_path: Path):
    """ZIP 属当前受理格式，进入候选。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    archive = watch / "合集.zip"
    _make_zip(archive)

    scanner = WatchScanner(repo, stable_seconds=0)
    report = scanner.scan([str(watch)])

    assert len(report.discovered) == 1
    assert report.discovered[0].original_name == "合集.zip"


# ------------------------------------------------------------------ 失败闭环

def test_missing_directory_reports_failure(tmp_path: Path):
    """监控目录不存在：明确返回失败，不伪装成扫描成功。"""
    db, repo = _env(tmp_path)
    scanner = WatchScanner(repo, stable_seconds=0)

    report = scanner.scan([str(tmp_path / "no_such_dir")])

    assert report.ok is False
    assert report.errors
    assert report.discovered == ()
    assert len(repo.list()) == 0


def test_repeat_scan_results_consistent(tmp_path: Path):
    """多次扫描结果一致：候选不重复，跳过分类稳定。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    _touch(watch, "甲-一本.txt")
    _make_zip(watch / "乙-合集.zip")
    _touch(watch, "丙-跳过.rar")

    scanner = WatchScanner(repo, stable_seconds=0)
    first = scanner.scan([str(watch)])
    assert len(first.discovered) == 2

    second = scanner.scan([str(watch)])
    assert second.discovered == ()
    assert len(repo.list()) == 2
    reasons = {i.original_name: i.reason for i in second.skipped}
    assert reasons["甲-一本.txt"] == "already"
    assert reasons["乙-合集.zip"] == "already"
    assert reasons["丙-跳过.rar"] == "unsupported"


# ------------------------------------------------------------------ 不触碰正式资料

def test_no_real_ingest_no_formal_db_write(tmp_path: Path):
    """扫描只登记候选任务记录，不产生正式资料入库、不连云端。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    _touch(watch, "未入库-一本.txt")

    scanner = WatchScanner(repo, stable_seconds=0)
    report = scanner.scan([str(watch)])
    assert len(report.discovered) == 1

    # 正式资料表无写入。
    assert _count(db, BookRow) == 0
    assert _count(db, BookFileRow) == 0
    # 任务表仅候选记录，类型与来源受控。
    records = repo.list()
    assert all(r.task_type == "import-books" and r.source == "watch" for r in records)


# ------------------------------------------------------------------ R1 去重语义

def test_history_same_fingerprint_not_reregistered(tmp_path: Path):
    """同路径、相同 fingerprint 的历史任务（已失败）：不重复登记。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    _touch(watch, "历史同指纹-一本.txt")

    scanner = WatchScanner(repo, stable_seconds=0)
    first = scanner.scan([str(watch)])
    assert len(first.discovered) == 1
    old = repo.get(first.discovered[0].task_id)
    # 落为历史失败任务，脱离活动集合。
    repo.record_failure(old.task_id, code="Boom", message="历史失败记录")

    second = scanner.scan([str(watch)])
    assert second.discovered == ()
    assert any(i.reason == "already" for i in second.skipped)
    assert len(repo.list()) == 1


def test_new_version_new_fingerprint_rediscovered(tmp_path: Path):
    """同路径大小 / 修改时间变化产生新 fingerprint：旧历史不挡新版本。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    p = _touch(watch, "更新版本-一本.txt", "v1 旧版正文。")

    scanner = WatchScanner(repo, stable_seconds=0)
    first = scanner.scan([str(watch)])
    assert len(first.discovered) == 1
    old = repo.get(first.discovered[0].task_id)
    repo.record_failure(old.task_id, code="Boom", message="旧版历史失败")

    # 覆盖成新版本：内容长度与 mtime 均变化，fingerprint 不同。
    p.write_bytes("v2 全新正文，内容更长，与旧版不同。".encode("utf-8"))
    second = scanner.scan([str(watch)])

    assert len(second.discovered) == 1
    assert len(repo.list()) == 2
    # 旧历史记录不产生 active 拦截。
    assert not any(i.reason == "active" for i in second.skipped)


def test_active_import_task_blocks_path(tmp_path: Path):
    """活动态 import-books 任务占用同路径：跳过，不重复登记。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    p = _touch(watch, "活动占用-一本.txt")

    record = repo.create(
        task_type="import-books",
        name="既有活动任务",
        params={"paths": [str(p)], "source_kind": "manual"},
    )
    repo.transition(record.task_id, TaskStatus.QUEUED)

    scanner = WatchScanner(repo, stable_seconds=0)
    report = scanner.scan([str(watch)])

    assert report.discovered == ()
    assert any(i.reason == "active" for i in report.skipped)
    assert len(repo.list()) == 1


def test_finished_import_history_does_not_block_new_version(tmp_path: Path):
    """只有已完成（终态）import-books 历史任务：新版本仍可被发现。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    p = _touch(watch, "终态历史-一本.txt", "旧版本正文内容。")

    scanner = WatchScanner(repo, stable_seconds=0)
    first = scanner.scan([str(watch)])
    old = repo.get(first.discovered[0].task_id)
    repo.transition(old.task_id, TaskStatus.QUEUED)
    repo.transition(old.task_id, TaskStatus.RUNNING)
    repo.finalize(old.task_id, TaskStatus.SUCCEEDED, "success", "已完成")

    # 新版本覆盖：新 fingerprint。
    p.write_bytes("新版本正文内容，长度不同。".encode("utf-8"))
    second = scanner.scan([str(watch)])

    assert len(second.discovered) == 1
    assert len(repo.list()) == 2
    assert not any(i.reason == "active" for i in second.skipped)


def test_other_task_type_does_not_block(tmp_path: Path):
    """其他任务类型即使登记过同路径，也不得阻止导入扫描。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    p = _touch(watch, "他类任务-一本.txt")

    repo.create(
        task_type="meta-edit",
        name="其他类型任务",
        params={"paths": [str(p)], "source_kind": "manual"},
    )

    scanner = WatchScanner(repo, stable_seconds=0)
    report = scanner.scan([str(watch)])

    assert len(report.discovered) == 1
    # 候选 import-books 记录 + 既有其他类型记录，共两条。
    assert len(repo.list()) == 2
    assert not any(i.reason == "active" for i in report.skipped)


# ------------------------------------------------------------------ R1 枚举 fail-closed

def test_subdir_enum_failure_closed_with_partial_discovery(tmp_path: Path):
    """子目录枚举失败：整轮 ok=False；已发现文件保留，错误信息不静默丢失。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    _touch(watch, "根目录正常-一本.txt")
    blocked = watch / "受限子目录"
    blocked.mkdir()
    _touch(blocked, "子目录内文件.txt")
    os.chmod(blocked, 0o000)
    try:
        scanner = WatchScanner(repo, stable_seconds=0)
        report = scanner.scan([str(watch)])

        # 枚举存在错误即整轮失败，不把不完整扫描报成功。
        assert report.ok is False
        assert report.errors
        assert any("受限子目录" in e for e in report.errors)
        # 根目录正常文件仍被发现。
        assert len(report.discovered) == 1
        assert report.discovered[0].original_name == "根目录正常-一本.txt"
        # 受限目录内文件未被枚举，不产生记录。
        assert len(repo.list()) == 1
    finally:
        os.chmod(blocked, 0o644)


def test_enum_error_message_preserved(tmp_path: Path):
    """目录枚举错误写入报告且携带目录与异常信息，不因异常被静默丢弃。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    blocked = watch / "无法列举"
    blocked.mkdir()
    os.chmod(blocked, 0o000)
    try:
        scanner = WatchScanner(repo, stable_seconds=0)
        report = scanner.scan([str(watch)])
        assert report.ok is False
        assert len(report.errors) == 1
        message = report.errors[0]
        assert "无法列举" in message
        assert "PermissionError" in message
    finally:
        os.chmod(blocked, 0o644)


# ------------------------------------------------------------------ R1.1 精度 / 类型 / 链接

def _symlink_or_skip(src: Path, dst: Path) -> None:
    """创建符号链接；平台不支持时明确 skip，不伪造通过。"""
    try:
        os.symlink(src, dst)
    except (OSError, NotImplementedError, AttributeError) as exc:
        pytest.skip(f"当前环境不支持创建符号链接: {exc}")


def test_same_size_same_second_new_mtime_ns_discovered(tmp_path: Path):
    """同路径、相同大小、同一秒内改动：纳秒 mtime 不同，允许新版本被发现。

    不依赖文件系统自然写入恰好落在同一秒：显式把新 mtime_ns 落在旧值同一
    整数秒内、不同纳秒值，并显式断言大小相同、整数秒相同、纳秒不同。
    """
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    p = _touch(watch, "同秒改动-一本.txt", "长短相同的内容甲。")

    scanner = WatchScanner(repo, stable_seconds=0)
    first = scanner.scan([str(watch)])
    assert len(first.discovered) == 1
    old = repo.get(first.discovered[0].task_id)
    repo.record_failure(old.task_id, code="Boom", message="历史旧版")

    old_st = p.stat()
    old_size = old_st.st_size
    old_ns = old_st.st_mtime_ns

    # 覆盖写：两段内容字节长度完全相同。
    p.write_bytes("长短相同的内容乙。".encode("utf-8"))
    new_st = p.stat()
    assert new_st.st_size == old_size

    # 显式设置新 mtime_ns：与旧值不同，但落在同一整数秒内。
    same_second = old_ns // 1_000_000_000
    new_ns = (
        same_second * 1_000_000_000
        + (old_ns % 1_000_000_000 + 1000) % 1_000_000_000
    )
    if new_ns == old_ns:
        new_ns += 1
    os.utime(p, ns=(new_st.st_atime_ns, new_ns))

    new_st = p.stat()
    assert new_st.st_size == old_size  # 新旧大小相同
    assert new_st.st_mtime_ns != old_ns  # 纳秒时间不同
    assert new_st.st_mtime_ns // 1_000_000_000 == old_ns // 1_000_000_000  # 同秒

    second = scanner.scan([str(watch)])
    assert len(second.discovered) == 1
    assert len(repo.list()) == 2
    assert not any(i.reason == "already" for i in second.skipped)


def test_other_task_type_same_fingerprint_does_not_block(tmp_path: Path):
    """其他任务类型即使带相同 fingerprint，也不能阻止导入扫描。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    p = _touch(watch, "跨类型同指纹-一本.txt")
    st = p.stat()
    fp = WatchScanner._fingerprint(p.resolve(), st.st_size, st.st_mtime_ns)

    repo.create(
        task_type="meta-edit",
        name="其他类型任务",
        params={"paths": [str(p)]},
        fingerprint=fp,
    )

    scanner = WatchScanner(repo, stable_seconds=0)
    report = scanner.scan([str(watch)])
    assert len(report.discovered) == 1
    assert len(repo.list()) == 2
    assert not any(i.reason == "already" for i in report.skipped)


def test_root_symlink_to_external_dir_not_accepted(tmp_path: Path):
    """监控根目录本身是指向外部目录的符号链接：不跟随，外部文件不入队。"""
    db, repo = _env(tmp_path)
    external = tmp_path / "external"
    external.mkdir()
    _touch(external, "外部根目录文件.txt")
    watch_link = tmp_path / "watch_link"
    _symlink_or_skip(external, watch_link)

    scanner = WatchScanner(repo, stable_seconds=0)
    report = scanner.scan([str(watch_link)])

    # 根链接被拒绝：整轮失败，不伪装成普通成功扫描。
    assert report.ok is False
    assert report.discovered == ()
    assert len(repo.list()) == 0
    assert any(
        "符号链接" in e and "拒绝跟随" in e for e in report.errors
    )


def test_symlink_to_external_dir_not_followed(tmp_path: Path):
    """指向监控目录之外的符号链接目录：不跟随，外部文件不被扫入。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    external = tmp_path / "external"
    external.mkdir()
    _touch(external, "外部目录文件.txt")
    _symlink_or_skip(external, watch / "ext_link")

    scanner = WatchScanner(repo, stable_seconds=0)
    report = scanner.scan([str(watch)])

    assert report.ok is True
    assert report.discovered == ()
    assert len(repo.list()) == 0
    assert any(
        i.original_name == "ext_link" and i.reason == "ignored"
        for i in report.skipped
    )


def test_symlink_to_ancestor_not_infinite(tmp_path: Path):
    """指回祖先目录的循环链接：不递归跟随，扫描不挂死。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    a = watch / "a"
    a.mkdir()
    _touch(a, "a内正文.txt")
    _symlink_or_skip(watch, a / "back_to_watch")

    scanner = WatchScanner(repo, stable_seconds=0)
    report = scanner.scan([str(watch)])  # 不挂死、不重复入栈即通过

    assert report.ok is True
    assert len(report.discovered) == 1
    assert report.discovered[0].original_name == "a内正文.txt"
    assert len(repo.list()) == 1


# ------------------------------------------------------------------ R1.3 空目录项

@pytest.mark.parametrize("bad", ["", None, "   "])
def test_empty_or_blank_watch_dir_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad: object
):
    """None / 空串 / 纯空白：不退化为扫描当前工作目录，不产生候选，整轮失败。

    将当前工作目录切到隔离临时目录，并在其中放一个可受理 TXT；若扫描器错误
    把空目录项当成 cwd 扫描，该文件必然被发现。spy 同时断言无效参数没有触发
    ``_walk``。
    """
    db, repo = _env(tmp_path)
    # 当前工作目录切换到隔离目录，并在其中放置可受理文件。
    monkeypatch.chdir(tmp_path)
    _touch(tmp_path, "当前工作目录可发现.txt")

    scanner = WatchScanner(repo, stable_seconds=0)
    # 用 spy 包装 _walk，确认无效目录项根本没有进入枚举。
    walked: list[tuple[object, ...]] = []
    orig_walk = scanner._walk

    def spy_walk(*args: object, **kwargs: object) -> None:
        walked.append(args)
        return orig_walk(*args, **kwargs)  # type: ignore[arg-type]

    scanner._walk = spy_walk  # type: ignore[method-assign]

    report = scanner.scan([bad])  # type: ignore[list-item]

    assert report.ok is False
    assert report.discovered == ()
    assert len(repo.list()) == 0
    assert any("监控目录为空或纯空白，拒绝作为扫描目录" in e for e in report.errors)
    # 无效参数未触发 _walk，当前工作目录中的文件未被扫到。
    assert walked == []


def test_invalid_dir_does_not_block_legal_dir(tmp_path: Path):
    """无效目录项不阻断合法目录扫描，但整轮保留失败状态与错误原因。"""
    db, repo = _env(tmp_path)
    watch = tmp_path / "watch"
    watch.mkdir()
    _touch(watch, "合法目录内.txt")

    scanner = WatchScanner(repo, stable_seconds=0)
    report = scanner.scan(["", str(watch)])

    # 合法目录仍正常扫描出候选。
    assert len(report.discovered) == 1
    assert report.discovered[0].original_name == "合法目录内.txt"
    assert len(repo.list()) == 1
    # 整轮保留失败状态，错误保留无效项原因。
    assert report.ok is False
    assert any("空或纯空白" in e for e in report.errors)
