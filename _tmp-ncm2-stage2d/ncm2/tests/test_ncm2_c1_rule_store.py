"""C1 · 动态广告规则词库持久化与管理定向测试（隔离环境，不连正式库 / 云端）。

覆盖口径：
- 规则新增 / 查看 / 修改 / 启用 / 停用 / 删除；
- 持久化重启有效（新 Database 实例同库复读）；
- 类型（关键词 / 正则）、来源 / 版本 / 适用范围 / 反馈等元数据留痕；
- 入参合法性与 ReDoS 校验；
- 诊断快照装配（启用入快照、停用不入、关键词 / 正则分流）；
- 服务层接入：规则即时参与新资料诊断并进入规则摘要；
- 库损坏 / 字段越界 fail-closed，不静默回退空表；
- 并发 / 跨调用隔离：不缓存跨会话可变词表。

全部使用 ``tmp_path`` 隔离库，不写正式库、不读正式资料目录、不触发云端动作。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ncm2.db.database import Database
from ncm2.library import orm
from ncm2.rules.rule_store import AdRuleStore, RuleStoreError
from ncm2.rules.service import RuleDiagnosisService


@pytest.fixture
def db(tmp_path: Path):
    database = Database(tmp_path / "ncm2.db")
    database.create_all()
    yield database
    database.close()


@pytest.fixture
def store(db):
    return AdRuleStore(db)


# ---- CRUD 与元数据 ----


def test_create_and_read_rule(store: AdRuleStore) -> None:
    rid = store.upsert_rule(
        rule_type="keyword", pattern="加微信", name="引流词",
        source="manual", target="all", feedback="疑似误判",
    )
    view = store.get_rule(rid)
    assert view is not None
    assert view.id == rid
    assert view.name == "引流词"
    assert view.rule_type == orm.AD_RULE_TYPE_KEYWORD
    assert view.pattern == "加微信"
    assert view.target == orm.AD_RULE_TARGET_ALL
    assert view.enabled is True
    assert view.priority == 100
    assert view.source == "manual"
    assert view.version == 1
    assert view.feedback == "疑似误判"
    assert view.created_at is not None
    assert view.updated_at is not None


def test_list_rules_stable_order(store: AdRuleStore) -> None:
    store.upsert_rule(rule_type="keyword", pattern="甲", priority=200)
    store.upsert_rule(rule_type="keyword", pattern="乙", priority=10)
    store.upsert_rule(rule_type="keyword", pattern="丙", priority=10)
    views = store.list_rules()
    priorities = [v.priority for v in views]
    assert priorities == sorted(priorities)
    assert {v.pattern for v in views} == {"甲", "乙", "丙"}


def test_update_rule_bumps_version_keeps_created_at(store: AdRuleStore) -> None:
    rid = store.upsert_rule(rule_type="keyword", pattern="旧词")
    first = store.get_rule(rid)
    assert first.version == 1

    store.upsert_rule(rule_id=rid, rule_type="keyword", pattern="新词", name="改后")
    second = store.get_rule(rid)
    assert second.pattern == "新词"
    assert second.name == "改后"
    assert second.version == 2
    assert second.created_at == first.created_at


def test_upsert_unknown_id_creates_new(store: AdRuleStore) -> None:
    rid = store.upsert_rule(rule_id="no-such", rule_type="keyword", pattern="新词")
    assert rid != "no-such"
    assert store.get_rule(rid) is not None


def test_set_enabled(store: AdRuleStore) -> None:
    rid = store.upsert_rule(rule_type="keyword", pattern="可停用")
    assert store.set_enabled(rid, False) is True
    assert store.get_rule(rid).enabled is False
    assert store.set_enabled("missing", True) is False


def test_delete_rule(store: AdRuleStore) -> None:
    rid = store.upsert_rule(rule_type="keyword", pattern="待删")
    assert store.delete_rule(rid) is True
    assert store.get_rule(rid) is None
    assert store.delete_rule(rid) is False


def test_persists_across_restart(db: Database, tmp_path: Path) -> None:
    """新实例同库复读：重启软件后用户规则仍然有效。"""
    first = AdRuleStore(db)
    first.upsert_rule(rule_type="regex", pattern=r"QQ\s*\d+", name="QQ号")
    db.close()

    reopened = Database(tmp_path / "ncm2.db")
    reopened.create_all()
    try:
        store = AdRuleStore(reopened)
        views = store.list_rules()
        assert len(views) == 1
        assert views[0].rule_type == orm.AD_RULE_TYPE_REGEX
        assert views[0].pattern == r"QQ\s*\d+"
    finally:
        reopened.close()


# ---- 入参校验 ----


def test_rejects_empty_pattern(store: AdRuleStore) -> None:
    with pytest.raises(RuleStoreError, match="不能为空"):
        store.upsert_rule(rule_type="keyword", pattern="   ")


def test_rejects_bad_type(store: AdRuleStore) -> None:
    with pytest.raises(RuleStoreError, match="规则类型"):
        store.upsert_rule(rule_type="phrase", pattern="x")


def test_rejects_bad_target(store: AdRuleStore) -> None:
    with pytest.raises(RuleStoreError, match="适用范围"):
        store.upsert_rule(rule_type="keyword", pattern="x", target="sidebar")


def test_rejects_bad_regex(store: AdRuleStore) -> None:
    with pytest.raises(RuleStoreError):
        store.upsert_rule(rule_type="regex", pattern="([未闭合")


def test_rejects_redos_regex(store: AdRuleStore) -> None:
    with pytest.raises(RuleStoreError, match="回溯"):
        store.upsert_rule(rule_type="regex", pattern="(a+)+")


def test_rejects_overlong_pattern(store: AdRuleStore) -> None:
    with pytest.raises(RuleStoreError, match="过长"):
        store.upsert_rule(rule_type="keyword", pattern="x" * 301)


# ---- 诊断快照装配 ----


def test_diagnosis_context_splits_keywords_and_regex(store: AdRuleStore) -> None:
    store.upsert_rule(rule_type="keyword", pattern="加微信")
    store.upsert_rule(rule_type="keyword", pattern="福利群")
    store.upsert_rule(rule_type="regex", pattern=r"QQ\s*\d+")
    ctx = store.diagnosis_context()
    # 排序按 (priority, id)，id 为 uuid，关键词次序不固定，按集合断言。
    assert set(ctx.keywords) == {"加微信", "福利群"}
    assert len(ctx.patterns) == 1
    assert ctx.patterns[0].pattern == r"QQ\s*\d+"


def test_disabled_rule_excluded_from_context(store: AdRuleStore) -> None:
    rid = store.upsert_rule(rule_type="keyword", pattern="停用词")
    store.set_enabled(rid, False)
    ctx = store.diagnosis_context()
    assert ctx.keywords == ()
    assert ctx.patterns == ()


def test_context_is_fresh_each_call_no_cache(db: Database) -> None:
    """两次取快照之间新增规则，后一次必须能取到（不缓存跨会话词表）。"""
    store = AdRuleStore(db)
    assert store.diagnosis_context().keywords == ()
    store.upsert_rule(rule_type="keyword", pattern="新词")
    assert store.diagnosis_context().keywords == ("新词",)


# ---- 服务层接入 ----


def test_service_ingests_store_rules_into_diagnosis(store: AdRuleStore) -> None:
    svc = RuleDiagnosisService(rule_store=store)
    baseline = svc.diagnose_text("", existing_summary="普通的作品简介")
    baseline_digest = baseline["rule_digest"]

    store.upsert_rule(rule_type="keyword", pattern="公众号福利")
    result = svc.diagnose_text("", existing_summary="关注公众号福利领取资源")
    assert result["summary_diagnosis"].get("suspected_ad") is True
    assert result["rule_digest"] != baseline_digest

    # 停用后不再命中，摘要回退到基线口径。
    rid = [v.id for v in store.list_rules()][0]
    store.set_enabled(rid, False)
    cleared = svc.diagnose_text("", existing_summary="关注公众号福利领取资源")
    assert cleared["rule_digest"] == baseline_digest


def test_service_without_store_keeps_p1b_behavior(db: Database) -> None:
    """未注入 store 时行为与 P1-B 一致：不访问词库表。"""
    svc = RuleDiagnosisService()
    result = svc.diagnose_text("", existing_summary="普通简介")
    assert result["rule_digest"]  # 仍有内建规则摘要


def test_store_rules_combine_with_explicit_extra(store: AdRuleStore) -> None:
    store.upsert_rule(rule_type="keyword", pattern="词库词")
    svc = RuleDiagnosisService(rule_store=store)
    result = svc.diagnose_text(
        "", existing_summary="简介", extra_ad_keywords=["显式词"],
    )
    # 词库词与显式词都进入本次摘要（摘要纳入全部额外词）。
    digest = result["rule_digest"]
    assert digest
    # 空快照对照：未注入 store 且无显式词时摘要不同。
    plain = RuleDiagnosisService().diagnose_text("", existing_summary="简介")
    assert digest != plain["rule_digest"]


# ---- 损坏 fail-closed ----


def test_corrupt_row_type_fails_closed(store: AdRuleStore, db: Database) -> None:
    store.upsert_rule(rule_type="keyword", pattern="正常词")
    # 直接写库把类型改成越界值，模拟库内损坏。
    with db.session() as s:
        row = s.get(orm.AdRuleRow, store.list_rules()[0].id)
        row.rule_type = "broken"
    with pytest.raises(RuleStoreError, match="损坏"):
        store.list_rules()


def test_missing_store_raises_on_read(store: AdRuleStore) -> None:
    # 删除表后读取应抛 RuleStoreError，而不是静默返回空表。
    from sqlalchemy import text

    with store._db.session() as s:
        s.execute(text("DROP TABLE ad_rules"))
    with pytest.raises(RuleStoreError):
        store.list_rules()
