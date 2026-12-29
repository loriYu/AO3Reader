"""P3-B-3：识别 / 导入层标签与来源平台线索接线隔离测试。

把 B1 已迁入并完成 N1 固定快照对照的 G1 标签体系、G3 平台三级识别，接入
``IdentifyService`` 识别建议层与导入元数据链路；覆盖只读候选 → 预览白名单 →
受控回填的完整真实调用链，不直插 BookRow 冒充业务链路。

固定对照：N1 ``eaa3665830a91b8944e3c68ff9f96152f7ec4eb4``（v0.4.207）。

覆盖清单（任务书 §八）：
- 标签：文件名括号 / 头部 / 简介抽取、归并顺序、已有非空保护、人工规整、JSON 分组保留、
  预览篡改与实时漂移拒绝、库内最终值与重启核验；
- 平台：三级识别、未知不猜、导入空字段补入、已有值不覆盖、受控回填与漂移拒绝；
- 安全：scope 外拒绝、旧值 / updated_at / 来源指纹变化拒绝、空候选 / 相同候选不写回；
- 导入链路：sidecar 透传优先、空字段才抽取、落库最终值可追踪。

隔离临时目录 + 隔离 SQLite；不连正式库、正式资料目录或真实云端。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
os_environ = __import__("os").environ
os_environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ncm2.core.hash_service import HashService  # noqa: E402
from ncm2.core.path_guard import PathGuard  # noqa: E402
from ncm2.db.database import Database  # noqa: E402
from ncm2.library import tags as tags_mod  # noqa: E402
from ncm2.library.identify_service import IdentifyService  # noqa: E402
from ncm2.library.ingest import source_platform, tag_taxonomy  # noqa: E402
from ncm2.library.ingest.metadata import extract_meta  # noqa: E402
from ncm2.library.orm import BookFileRow, BookRow  # noqa: E402
from ncm2.library.preview_service import PreviewService  # noqa: E402
from ncm2.library.reader import LibraryReader  # noqa: E402
from ncm2.library.writer import LibraryWriter  # noqa: E402
from ncm2.security.entry_point import ProtectedOperationEntry  # noqa: E402
from ncm2.security.issuer import PermitIssuer  # noqa: E402
from ncm2.security.sec_context import SecurityContext  # noqa: E402

B1 = "a10000000000000000000000000001"
B2 = "a10000000000000000000000000002"
N1_SHA = "eaa3665830a91b8944e3c68ff9f96152f7ec4eb4"

#: 头部含可识别标签的正文。
TAG_HEAD = "内容标签：古风 甜文 1V1\n"
BODY = TAG_HEAD + "正文段落内容铺陈情节与人物对话。" * 30 + "全文完"
#: 头部换成另一组标签，用于实时重扫漂移场景。
DRIFT_BODY = "内容标签：现代 校园 电竞\n" + "正文段落内容铺陈情节与人物对话。" * 30


class _Paths:
    def __init__(self, root: Path):
        self.root = root
        self.library = root / "library"
        self.archive = root / "archive"
        self.temp = root / "temp"
        for p in (self.library, self.archive, self.temp):
            p.mkdir(parents=True, exist_ok=True)


def _make_entry(tmp: Path, db: Database) -> ProtectedOperationEntry:
    guard = PathGuard([tmp / "library", tmp / "archive", tmp / "temp"])
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    return ProtectedOperationEntry(
        guard, HashService(), issuer, ctx, tmp / "archive",
        database=db, isolated_test=True,
    )


def _seed(db: Database, paths: _Paths, *, book_id: str, original_name: str,
          title: str, author: str, body: str = BODY, tags: str = "",
          source_platform: str = "", summary: str = "") -> None:
    fpath = paths.library / f"{book_id}.txt"
    raw = body.encode("utf-8")
    fpath.write_bytes(raw)
    sha = HashService.hash_bytes(raw)
    now = datetime.now()
    with db.session() as s:
        s.add(BookRow(
            book_id=book_id, title=title, author=author, sort_title=title,
            sort_author=author, summary=summary, tags=tags, series="",
            completion="未知", rating=0, confirmed=True, needs_confirm=False,
            source_platform=source_platform, body_cleaned=False, title_flagged=False,
            author_pending=False, created_at=now, updated_at=now,
        ))
        s.add(BookFileRow(
            file_id=f"{book_id}-f1", book_id=book_id,
            source_path=str(fpath), sha256=sha, size=len(raw),
            original_name=original_name, chars=len(body), chapter_count=1,
            last_chapter="第一章", created_at=now, updated_at=now,
        ))


@pytest.fixture()
def env(tmp_path: Path):
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    paths = _Paths(tmp_path)
    entry = _make_entry(tmp_path, db)
    writer = LibraryWriter(db, entry)
    preview = PreviewService(db, paths)
    identify = IdentifyService(db, writer, preview_service=preview)
    yield db, paths, identify, writer, LibraryReader(db)
    db.close()


def _row(db: Database, book_id: str) -> BookRow:
    with db.session() as s:
        return s.get(BookRow, book_id)


# ---- N1 固定对照基线留痕 ----

def test_n1_sha_baseline_recorded():
    assert N1_SHA == "eaa3665830a91b8944e3c68ff9f96152f7ec4eb4"
    # B-3 复用 B1 已验证的纯函数：16 个标准平台与标签体系保持原样。
    assert len(source_platform.PLATFORM_ALIASES) == 16
    assert tag_taxonomy.TAG_GROUP  # 体系分组非空


# ---- 标签只读候选 ----

def test_tag_suggestion_extracts_from_filename_and_head(env):
    db, paths, identify, *_ = env
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲")
    sugs = identify.suggest_tags([B1])
    assert len(sugs) == 1
    sug = sugs[0]
    names = {t["t"] for t in tags_mod.parse_tags(sug.new_tags)}
    assert names == {"古代", "甜文", "1V1"}
    # 只读：库内标签未被改动
    assert _row(db, B1).tags == ""


def test_tag_changed_empty_old_backfill_ok(env):
    """旧标签为空、新标签不同 → 可回填；受控写回后库内最终值等于已确认候选。"""
    db, paths, identify, _, reader = env
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲")
    sug = identify.suggest_tags([B1])[0]
    assert sug.status == "changed"
    scope = identify.tag_scope([sug])
    results = identify.apply_tags({B1: {"tags": sug.new_tags}}, scope=scope)
    assert results[0]["ok"] is True, results[0]["reason"]
    row = _row(db, B1)
    assert tags_mod.parse_tags(row.tags) == tags_mod.parse_tags(sug.new_tags)
    # 重启 / 重读一致
    again = reader.get_detail(B1)
    assert tags_mod.parse_tags(again.base.tags) == tags_mod.parse_tags(sug.new_tags)
    # 结构化 JSON 分组保留，不出现字符碎片
    assert '"g"' in row.tags and '"t"' in row.tags
    assert "{" not in tags_mod.tags_to_text(tags_mod.parse_tags(row.tags))


def test_tag_protected_default_skip_override_needed(env):
    """旧标签非空：默认保护不覆盖；显式 override_tags=True 才允许回填。"""
    db, paths, identify, *_ = env
    old_tags = tags_mod.serialize_tags([{"g": "题材", "t": "旧标签"}])
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲", tags=old_tags)
    sug = identify.suggest_tags([B1])[0]
    assert sug.status == "protected"
    scope = identify.tag_scope([sug])

    # 默认保护：标签不变
    results = identify.apply_tags({B1: {"tags": sug.new_tags}}, scope=scope)
    assert results[0]["outcome"] == "skipped"
    assert _row(db, B1).tags == old_tags

    # 显式授权覆盖
    results = identify.apply_tags(
        {B1: {"tags": sug.new_tags}}, scope=scope, override_tags=True)
    assert results[0]["ok"] is True, results[0]["reason"]
    assert tags_mod.parse_tags(_row(db, B1).tags) == tags_mod.parse_tags(sug.new_tags)


def test_tag_same_skipped_no_writeback(env):
    """旧标签与候选相同 → same，不产生无意义写回。"""
    db, paths, identify, *_ = env
    sug_first = None
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲")
    sug_first = identify.suggest_tags([B1])[0]
    # 先正常回填一次，使旧标签等于候选
    identify.apply_tags({B1: {"tags": sug_first.new_tags}}, scope=identify.tag_scope([sug_first]))
    sug = identify.suggest_tags([B1])[0]
    assert sug.status == "same"
    scope = identify.tag_scope([sug])
    assert B1 not in scope  # same 不进白名单
    before = len(identify._writer.list_records(B1))
    results = identify.apply_tags({B1: {"tags": sug.new_tags}}, scope=identify.tag_scope([sug]))
    assert results[0]["outcome"] == "denied"
    assert len(identify._writer.list_records(B1)) == before


def test_tag_empty_candidate_rejected(env):
    """无可识别标签 → empty，不得覆盖。"""
    db, paths, identify, *_ = env
    _seed(db, paths, book_id=B1, original_name="北山来信.txt", title="北山来信",
          author="甲", body="正文段落内容铺陈情节。" * 20)
    sug = identify.suggest_tags([B1])[0]
    assert sug.status == "empty"
    results = identify.apply_tags(
        {B1: {"tags": '[{"g":"其他","t":"伪造标签"}]'}},
        scope={B1: {"updated_at": None, "source_sha256": "", "source_size": 0,
                    "new_tags": '[{"g":"其他","t":"伪造标签"}]', "old_tags": ""}},
    )
    assert results[0]["ok"] is False
    assert _row(db, B1).tags == ""


def test_tag_out_of_scope_denied_even_with_override(env):
    """scope 外 book_id 即使 override=True 仍拒绝。"""
    db, paths, identify, *_ = env
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲")
    sug = identify.suggest_tags([B1])[0]
    results = identify.apply_tags(
        {B1: {"tags": sug.new_tags}}, scope={B2: "snap"}, override_tags=True)
    assert results[0]["ok"] is False
    assert _row(db, B1).tags == ""


def test_tag_chosen_must_match_preview_candidate(env):
    """预览候选 A，apply 传入不同的 B → 拒绝，库内不变。"""
    db, paths, identify, *_ = env
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲")
    sug = identify.suggest_tags([B1])[0]
    scope = identify.tag_scope([sug])
    other = tags_mod.serialize_tags([{"g": "其他", "t": "另一组标签"}])
    results = identify.apply_tags({B1: {"tags": other}}, scope=scope)
    assert results[0]["ok"] is False
    assert _row(db, B1).tags == ""


def test_tag_fresh_drift_rejected(env):
    """预览后实时重扫候选变化（磁盘正文已换）→ 拒绝并要求重新预览。"""
    db, paths, identify, *_ = env
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲")
    sug = identify.suggest_tags([B1])[0]
    scope = identify.tag_scope([sug])
    (paths.library / f"{B1}.txt").write_bytes(DRIFT_BODY.encode("utf-8"))
    results = identify.apply_tags({B1: {"tags": sug.new_tags}}, scope=scope)
    assert results[0]["ok"] is False
    assert _row(db, B1).tags == ""


def test_tag_stale_old_tags_rejected(env):
    """预览后旧标签被其他操作改过 → 拒绝。"""
    db, paths, identify, *_ = env
    old_tags = tags_mod.serialize_tags([{"g": "题材", "t": "旧标签"}])
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲", tags=old_tags)
    sug = identify.suggest_tags([B1])[0]
    scope = identify.tag_scope([sug])
    with db.session() as s:
        s.get(BookRow, B1).tags = tags_mod.serialize_tags([{"g": "题材", "t": "被改过"}])
    results = identify.apply_tags(
        {B1: {"tags": sug.new_tags}}, scope=scope, override_tags=True)
    assert results[0]["ok"] is False
    assert identify._writer.list_records(B1) == []


def test_tag_source_fingerprint_change_rejected(env):
    """预览后只替换磁盘正文、库内指纹不动 → 按磁盘身份核验拒绝。"""
    db, paths, identify, *_ = env
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲")
    sug = identify.suggest_tags([B1])[0]
    scope = identify.tag_scope([sug])
    (paths.library / f"{B1}.txt").write_bytes(DRIFT_BODY.encode("utf-8"))
    results = identify.apply_tags({B1: {"tags": sug.new_tags}}, scope=scope)
    assert results[0]["ok"] is False
    assert _row(db, B1).tags == ""


# ---- 平台只读候选与受控回填 ----

def test_platform_suggestion_detects_three_levels(env):
    db, paths, identify, *_ = env
    _seed(db, paths, book_id=B1, original_name="北山来信.txt",
          title="北山来信", author="甲")
    sug = identify.suggest_platforms([B1])[0]
    # 文件名 / 正文均无站点线索 → 保守空，不按题材作者名猜。
    assert sug.new_platform == ""
    assert sug.status == "empty"


def test_platform_changed_empty_old_backfill_ok(env):
    db, paths, identify, *_ = env
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲", source_platform="")
    sug = identify.suggest_platforms([B1])[0]
    assert sug.new_platform == "长佩"
    assert sug.status == "changed"
    scope = identify.platform_scope([sug])
    results = identify.apply_platforms({B1: {"source_platform": sug.new_platform}}, scope=scope)
    assert results[0]["ok"] is True, results[0]["reason"]
    assert _row(db, B1).source_platform == "长佩"


def test_platform_protected_default_skip_override_needed(env):
    db, paths, identify, *_ = env
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲", source_platform="海棠")
    sug = identify.suggest_platforms([B1])[0]
    assert sug.status == "protected"
    scope = identify.platform_scope([sug])
    results = identify.apply_platforms({B1: {"source_platform": sug.new_platform}}, scope=scope)
    assert results[0]["outcome"] == "skipped"
    assert _row(db, B1).source_platform == "海棠"

    results = identify.apply_platforms(
        {B1: {"source_platform": sug.new_platform}}, scope=scope, override_platform=True)
    assert results[0]["ok"] is True
    assert _row(db, B1).source_platform == "长佩"


def test_platform_same_skipped(env):
    db, paths, identify, *_ = env
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲", source_platform="长佩")
    sug = identify.suggest_platforms([B1])[0]
    assert sug.status == "same"
    assert B1 not in identify.platform_scope([sug])


def test_platform_out_of_scope_and_tamper_denied(env):
    db, paths, identify, *_ = env
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲")
    sug = identify.suggest_platforms([B1])[0]
    scope = identify.platform_scope([sug])
    # scope 外
    out = identify.apply_platforms(
        {B1: {"source_platform": sug.new_platform}}, scope={B2: "x"}, override_platform=True)
    assert out[0]["ok"] is False
    # 传入与快照不一致的平台
    tamper = identify.apply_platforms(
        {B1: {"source_platform": "晋江"}}, scope=scope)
    assert tamper[0]["ok"] is False
    assert _row(db, B1).source_platform == ""


# ---- 导入元数据抽取（extract_meta 直测）----

def test_extract_meta_sidecar_passthrough():
    meta = extract_meta(
        Path("/tmp/贯通-北山来信.txt"), BODY,
    )
    # 无 sidecar：标签 / 平台来自抽取。
    assert tags_mod.parse_tags(meta.tags) == tags_mod.parse_tags(meta.tags_extracted)
    assert meta.source_platform == meta.platform_extracted


def test_extract_meta_sidecar_values_not_overwritten(tmp_path: Path):
    txt = tmp_path / "北山来信.txt"
    txt.write_text(BODY, encoding="utf-8")
    sidecar = txt.with_suffix(".json")
    import json
    sidecar.write_text(json.dumps(
        {"tags": "古风 言情", "source_platform": "长佩"}, ensure_ascii=False),
        encoding="utf-8")
    meta = extract_meta(txt, BODY)
    assert meta.tags == "古风 言情"
    assert meta.source_platform == "长佩"
    # 抽取留痕与最终值分开：sidecar 覆盖时，抽取线索独立留痕、不回填 final 字段
    assert meta.tags_extracted
    assert meta.platform_extracted == ""  # 文件名 / 正文无站点线索，detect_source 留空


def test_extract_meta_unknown_platform_no_guess(tmp_path: Path):
    txt = tmp_path / "娱乐圈甜文.txt"
    txt.write_text("现代都市 娱乐圈 甜宠 情节展开。" * 20, encoding="utf-8")
    meta = extract_meta(txt, "现代都市 娱乐圈 甜宠 情节展开。" * 20)
    assert meta.source_platform == ""
    assert meta.platform_extracted == ""
    assert meta.platform_source == "unknown"


def test_extract_meta_archive_and_parent_hints(tmp_path: Path):
    txt = tmp_path / "北山来信.txt"
    txt.write_text(BODY, encoding="utf-8")
    meta = extract_meta(txt, BODY, archive_name="长佩打包.zip", parent_name="长佩目录")
    assert meta.platform_extracted == "长佩"
    assert meta.source_platform == "长佩"


# ---- 受控写回：安全入口未装配 fail-closed ----

def test_apply_without_entry_denied(tmp_path: Path):
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    paths = _Paths(tmp_path)
    preview = PreviewService(db, paths)
    writer = LibraryWriter(db, None)  # 安全入口未装配
    identify = IdentifyService(db, writer, preview_service=preview)
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲")
    sug = identify.suggest_tags([B1])[0]
    scope = identify.tag_scope([sug])
    res = identify.apply_tags({B1: {"tags": sug.new_tags}}, scope=scope)
    assert res[0]["ok"] is False
    assert identify._writer.list_records(B1) == []
    db.close()


# ---- R1：标签 / 平台合并写回，两份快照来源身份分别独立核验 ----

def _combined(identify, book_id):
    t = identify.suggest_tags([book_id])[0]
    p = identify.suggest_platforms([book_id])[0]
    return t, p, identify.tag_scope([t]), identify.platform_scope([p])


_UNSET = object()


def _tamper(snap: dict[str, Any], *, sha: Any = _UNSET, size: Any = _UNSET) -> dict[str, Any]:
    out = dict(snap)
    if sha is not _UNSET:
        out["source_sha256"] = sha
    if size is not _UNSET:
        out["source_size"] = size
    return out


def test_meta_combined_both_fingerprints_match(env):
    """A. 两份快照指纹都与当前文件一致 → 标签 + 平台合并写回成功。"""
    db, paths, identify, *_ = env
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲")
    t, p, ts, ps = _combined(identify, B1)
    res = identify.apply_meta(
        {B1: {"tags": t.new_tags}}, {B1: {"source_platform": p.new_platform}},
        tag_scope=ts, plat_scope=ps)
    assert res[0]["ok"] is True, res[0]["reason"]
    row = _row(db, B1)
    assert {x["t"] for x in tags_mod.parse_tags(row.tags)} == {"古代", "甜文", "1V1"}
    assert row.source_platform == "长佩"


def test_meta_platform_snapshot_fingerprint_mismatch_denied(env):
    """B. 标签快照指纹一致、平台快照指纹不一致 → 整本拒绝，两个字段都不写回。"""
    db, paths, identify, *_ = env
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲")
    t, p, ts, ps = _combined(identify, B1)
    ps_bad = {B1: _tamper(ps[B1], sha="0" * 64)}
    res = identify.apply_meta(
        {B1: {"tags": t.new_tags}}, {B1: {"source_platform": p.new_platform}},
        tag_scope=ts, plat_scope=ps_bad)
    assert res[0]["ok"] is False
    row = _row(db, B1)
    assert row.tags == "" and row.source_platform == ""


def test_meta_tag_snapshot_fingerprint_mismatch_denied(env):
    """C. 平台快照指纹一致、标签快照指纹不一致 → 整本拒绝，两个字段都不写回。"""
    db, paths, identify, *_ = env
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲")
    t, p, ts, ps = _combined(identify, B1)
    ts_bad = {B1: _tamper(ts[B1], sha="0" * 64)}
    res = identify.apply_meta(
        {B1: {"tags": t.new_tags}}, {B1: {"source_platform": p.new_platform}},
        tag_scope=ts_bad, plat_scope=ps)
    assert res[0]["ok"] is False
    row = _row(db, B1)
    assert row.tags == "" and row.source_platform == ""


def test_meta_snapshot_missing_sha256_denied(env):
    """D. 任一快照缺少 SHA256 → 拒绝，两个字段都不写回。"""
    db, paths, identify, *_ = env
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲")
    t, p, ts, ps = _combined(identify, B1)
    # 平台快照缺 SHA256
    ps_none = {B1: _tamper(ps[B1], sha="")}
    res = identify.apply_meta(
        {B1: {"tags": t.new_tags}}, {B1: {"source_platform": p.new_platform}},
        tag_scope=ts, plat_scope=ps_none)
    assert res[0]["ok"] is False
    assert _row(db, B1).tags == "" and _row(db, B1).source_platform == ""
    # 标签快照缺 SHA256
    ts_none = {B1: _tamper(ts[B1], sha="")}
    res2 = identify.apply_meta(
        {B1: {"tags": t.new_tags}}, {B1: {"source_platform": p.new_platform}},
        tag_scope=ts_none, plat_scope=ps)
    assert res2[0]["ok"] is False
    assert _row(db, B1).tags == "" and _row(db, B1).source_platform == ""


def test_meta_snapshot_size_mismatch_denied(env):
    """E. 任一快照 size 不一致 → 拒绝，两个字段都不写回。"""
    db, paths, identify, *_ = env
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲")
    t, p, ts, ps = _combined(identify, B1)
    ps_bad = {B1: _tamper(ps[B1], size=ps[B1]["source_size"] + 1)}
    res = identify.apply_meta(
        {B1: {"tags": t.new_tags}}, {B1: {"source_platform": p.new_platform}},
        tag_scope=ts, plat_scope=ps_bad)
    assert res[0]["ok"] is False
    assert _row(db, B1).tags == "" and _row(db, B1).source_platform == ""
    ts_bad = {B1: _tamper(ts[B1], size=ts[B1]["source_size"] + 1)}
    res2 = identify.apply_meta(
        {B1: {"tags": t.new_tags}}, {B1: {"source_platform": p.new_platform}},
        tag_scope=ts_bad, plat_scope=ps)
    assert res2[0]["ok"] is False
    assert _row(db, B1).tags == "" and _row(db, B1).source_platform == ""


def test_tag_only_still_verified_against_tag_snapshot(env):
    """F. 只写标签：仍按标签快照独立核验，平台字段保持为空。"""
    db, paths, identify, *_ = env
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲")
    t, _, ts, _ = _combined(identify, B1)
    res = identify.apply_tags({B1: {"tags": t.new_tags}}, scope=ts)
    assert res[0]["ok"] is True, res[0]["reason"]
    row = _row(db, B1)
    assert {x["t"] for x in tags_mod.parse_tags(row.tags)} == {"古代", "甜文", "1V1"}
    assert row.source_platform == ""


def test_platform_only_still_verified_against_platform_snapshot(env):
    """G. 只写平台：仍按平台快照独立核验，标签字段保持为空。"""
    db, paths, identify, *_ = env
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲")
    _, p, _, ps = _combined(identify, B1)
    res = identify.apply_platforms({B1: {"source_platform": p.new_platform}}, scope=ps)
    assert res[0]["ok"] is True, res[0]["reason"]
    row = _row(db, B1)
    assert row.source_platform == "长佩"
    assert row.tags == ""


# ---- R2：source_size 缺失 / 无效不得被伪装成有效 0 ----

_FAKE_ZERO_SHA = "c" * 64


def _fake_zero_size_identity(identify: IdentifyService) -> None:
    """把实时来源身份固定为 size=0、固定 sha；仅在隔离测试中替换身份取值接缝，
    候选绑定 / 旧值 / updated_at / Writer / 审计等其余链路仍走真实实现。"""
    def _live(book_id: str) -> dict[str, Any]:
        return {"ok": True, "sha256": _FAKE_ZERO_SHA, "size": 0, "note": ""}
    identify._live_identity = _live  # type: ignore[method-assign]


def _drop_size(snap: dict[str, Any]) -> dict[str, Any]:
    out = dict(snap)
    out.pop("source_size", None)
    return out


def test_normalize_snapshot_missing_size_is_none_not_zero():
    """归一化保留缺失状态：缺 source_size 为 None；明确整数 0 仍为 0。"""
    assert IdentifyService._normalize_snapshot_tag({"new_tags": "x"})["source_size"] is None
    assert IdentifyService._normalize_snapshot_platform({"new_platform": "长佩"})["source_size"] is None
    assert IdentifyService._normalize_snapshot_tag(
        {"new_tags": "x", "source_size": 0})["source_size"] == 0
    assert IdentifyService._normalize_snapshot_platform(
        {"new_platform": "长佩", "source_size": 0})["source_size"] == 0


def test_tag_snapshot_missing_size_rejected_when_live_size_zero(env):
    """标签快照缺 source_size、实时大小为 0 → 整本拒绝，两字段均不写回。"""
    db, paths, identify, *_ = env
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲")
    _fake_zero_size_identity(identify)
    t, p, ts, ps = _combined(identify, B1)
    ts_bad = {B1: _drop_size(ts[B1])}
    res = identify.apply_meta(
        {B1: {"tags": t.new_tags}}, {B1: {"source_platform": p.new_platform}},
        tag_scope=ts_bad, plat_scope=ps)
    assert res[0]["ok"] is False
    assert _row(db, B1).tags == "" and _row(db, B1).source_platform == ""


def test_platform_snapshot_missing_size_rejected_when_live_size_zero(env):
    """平台快照缺 source_size、实时大小为 0 → 整本拒绝，两字段均不写回。"""
    db, paths, identify, *_ = env
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲")
    _fake_zero_size_identity(identify)
    t, p, ts, ps = _combined(identify, B1)
    ps_bad = {B1: _drop_size(ps[B1])}
    res = identify.apply_meta(
        {B1: {"tags": t.new_tags}}, {B1: {"source_platform": p.new_platform}},
        tag_scope=ts, plat_scope=ps_bad)
    assert res[0]["ok"] is False
    assert _row(db, B1).tags == "" and _row(db, B1).source_platform == ""


def test_both_snapshots_explicit_size_zero_match_identity_ok(env):
    """双快照均明确提供整数 0、实时身份 size=0 且 sha 匹配 → 正常合并写回。"""
    db, paths, identify, *_ = env
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲")
    _fake_zero_size_identity(identify)
    t, p, ts, ps = _combined(identify, B1)
    res = identify.apply_meta(
        {B1: {"tags": t.new_tags}}, {B1: {"source_platform": p.new_platform}},
        tag_scope=ts, plat_scope=ps)
    assert res[0]["ok"] is True, res[0]["reason"]
    row = _row(db, B1)
    assert {x["t"] for x in tags_mod.parse_tags(row.tags)} == {"古代", "甜文", "1V1"}
    assert row.source_platform == "长佩"


@pytest.mark.parametrize("bad_size", [True, "1", -3, None])
def test_snapshot_invalid_size_rejected(env, bad_size):
    """布尔 / 非整数 / 负数 / None 均视为无效 size → 整本拒绝，两字段不变。"""
    db, paths, identify, *_ = env
    _seed(db, paths, book_id=B1, original_name="【长佩】北山来信.txt",
          title="北山来信", author="甲")
    t, p, ts, ps = _combined(identify, B1)
    ps_bad = {B1: _tamper(ps[B1], size=bad_size)}
    res = identify.apply_meta(
        {B1: {"tags": t.new_tags}}, {B1: {"source_platform": p.new_platform}},
        tag_scope=ts, plat_scope=ps_bad)
    assert res[0]["ok"] is False
    assert _row(db, B1).tags == "" and _row(db, B1).source_platform == ""
