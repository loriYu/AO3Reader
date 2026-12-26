"""C1 复核修复 · 规则适用范围（target）过滤定向测试（隔离环境，不连正式库 / 云端）。

覆盖口径：
- ``body`` / ``head`` / ``summary`` 规则只对对应部位生效，不误伤其他部位；
- ``all`` 规则对正文、书头、简介三处都生效；
- 规则启停、改范围、改内容后，诊断结果与规则摘要即时同步；
- 规则摘要只纳入本次实际参与诊断的词库规则，被范围排除的规则不混入对应分组；
- 仓储分组快照口径与 P1-B 不可变快照、并发隔离保持兼容。

全部使用 ``tmp_path`` 隔离库，不写正式库、不读正式资料目录、不触发云端动作。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ncm2.db.database import Database
from ncm2.rules.rule_store import AdRuleStore
from ncm2.rules.service import RuleDiagnosisService


@pytest.fixture
def db(tmp_path: Path):
    database = Database(tmp_path / "ncm2.db")
    database.create_all()
    yield database
    database.close()


@pytest.fixture
def store(db: Database) -> AdRuleStore:
    return AdRuleStore(db)


def _extra_lines(issues: list[dict]) -> list[str]:
    return [i["line"] for i in issues if i["rule"] == "extra"]


def _diagnose(store: AdRuleStore, body: str, summary: str) -> dict:
    return RuleDiagnosisService(rule_store=store).diagnose_text(
        body, existing_summary=summary,
    )


# ---- 部位隔离 ----


def test_body_rule_hits_only_body(store: AdRuleStore) -> None:
    store.upsert_rule(rule_type="keyword", pattern="正文暗号甲", target="body")
    body = "书头占位乙\n正文暗号甲\n这是一段超过三十个字的正常剧情用来避开整行广告判定保护。"
    summary = "普通简介内容，介绍作品大致情节走向与人物关系设定。"
    result = _diagnose(store, body, summary)

    body_extra = _extra_lines(result["body_issues"])
    assert any("正文暗号甲" in line for line in body_extra)
    # 正文规则不得出现在书头 / 简介诊断。
    assert not _extra_lines(result["head_issues"])
    assert result["summary_diagnosis"]["suspected_ad"] is False


def test_head_rule_hits_only_head(store: AdRuleStore) -> None:
    store.upsert_rule(rule_type="keyword", pattern="书头暗号乙", target="head")
    body = "书头暗号乙\n正文占位甲\n这是一段超过三十个字的正常剧情用来避开整行广告判定保护。"
    summary = "普通简介内容，介绍作品大致情节走向与人物关系设定。"
    result = _diagnose(store, body, summary)

    head_extra = _extra_lines(result["head_issues"])
    assert any("书头暗号乙" in line for line in head_extra)
    assert not _extra_lines(result["body_issues"])
    assert result["summary_diagnosis"]["suspected_ad"] is False


def test_summary_rule_hits_only_summary(store: AdRuleStore) -> None:
    store.upsert_rule(rule_type="keyword", pattern="简介暗号丙", target="summary")
    body = "书头占位乙\n正文占位甲\n这是一段超过三十个字的正常剧情用来避开整行广告判定保护。"
    summary = "简介暗号丙，一段普通介绍文字用于补足简介长度避免短简介边界。"
    result = _diagnose(store, body, summary)

    assert result["summary_diagnosis"]["suspected_ad"] is True
    assert any(
        "简介暗号丙" in s["line"] for s in result["summary_diagnosis"]["ad_sentences"]
        if s["rule"] == "extra"
    )
    assert not _extra_lines(result["body_issues"])
    assert not _extra_lines(result["head_issues"])


def test_all_rule_hits_everywhere(store: AdRuleStore) -> None:
    store.upsert_rule(rule_type="keyword", pattern="全局暗号丁", target="all")
    body = "全局暗号丁\n正文继续全局暗号丁出现，这是一段超过三十个字的正常剧情内容描述。"
    summary = "全局暗号丁，一段普通介绍文字用于补足简介长度避免短简介边界。"
    result = _diagnose(store, body, summary)

    assert any("全局暗号丁" in line for line in _extra_lines(result["body_issues"]))
    assert any("全局暗号丁" in line for line in _extra_lines(result["head_issues"]))
    assert result["summary_diagnosis"]["suspected_ad"] is True


# ---- 仓储分组快照 ----


def test_target_contexts_partition_by_scope(store: AdRuleStore) -> None:
    store.upsert_rule(rule_type="keyword", pattern="词正文", target="body")
    store.upsert_rule(rule_type="keyword", pattern="词书头", target="head")
    store.upsert_rule(rule_type="keyword", pattern="词简介", target="summary")
    store.upsert_rule(rule_type="keyword", pattern="词全部", target="all")

    ctxs = store.diagnosis_target_contexts()
    assert set(ctxs["body"].keywords) == {"词正文", "词全部"}
    assert set(ctxs["head"].keywords) == {"词书头", "词全部"}
    assert set(ctxs["summary"].keywords) == {"词简介", "词全部"}


def test_disabled_rule_absent_from_all_groups(store: AdRuleStore) -> None:
    rid = store.upsert_rule(rule_type="keyword", pattern="停用词", target="body")
    store.set_enabled(rid, False)
    ctxs = store.diagnosis_target_contexts()
    for ctx in ctxs.values():
        assert ctx.keywords == ()
        assert ctx.patterns == ()


# ---- 启停 / 修改即时生效 ----


def test_rule_edit_and_toggle_reflect_immediately(store: AdRuleStore) -> None:
    rid = store.upsert_rule(rule_type="keyword", pattern="旧词甲", target="body")
    body = "旧词甲\n这是一段超过三十个字的正常剧情用来避开整行广告判定保护。"
    summary = "普通简介内容，介绍作品大致情节走向与人物关系设定。"

    first = _diagnose(store, body, summary)
    assert any("旧词甲" in line for line in _extra_lines(first["body_issues"]))

    # 改范围为简介：正文不再命中，简介命中。
    store.upsert_rule(rule_id=rid, rule_type="keyword", pattern="旧词甲", target="summary")
    body_changed = _diagnose(store, body, summary)
    assert not _extra_lines(body_changed["body_issues"])

    summary_changed = _diagnose(store, "普通正文剧情内容在此展开成句。", "旧词甲 一段普通介绍文字补足长度。")
    assert summary_changed["summary_diagnosis"]["suspected_ad"] is True

    # 停用后不再命中。
    store.set_enabled(rid, False)
    cleared = _diagnose(store, body, "旧词甲 一段普通介绍文字补足长度。")
    assert not _extra_lines(cleared["body_issues"])
    assert cleared["summary_diagnosis"]["suspected_ad"] is False


# ---- 摘要口径 ----


def test_digest_falls_back_to_baseline_when_store_empty(store: AdRuleStore) -> None:
    baseline = RuleDiagnosisService().diagnose_text("正文", existing_summary="普通简介")
    assert store.diagnosis_target_contexts()  # 仓储可装配，但无规则
    result = _diagnose(store, "正文", "普通简介")
    assert result["rule_digest"] == baseline["rule_digest"]


def test_digest_changes_with_active_store_rules(store: AdRuleStore) -> None:
    baseline = RuleDiagnosisService().diagnose_text("正文", existing_summary="普通简介")
    store.upsert_rule(rule_type="keyword", pattern="摘要词甲", target="summary")
    with_rule = _diagnose(store, "正文", "普通简介")
    assert with_rule["rule_digest"] != baseline["rule_digest"]

    rid = [v.id for v in store.list_rules()][0]
    store.set_enabled(rid, False)
    cleared = _diagnose(store, "正文", "普通简介")
    assert cleared["rule_digest"] == baseline["rule_digest"]


def test_store_rules_do_not_collide_with_explicit_extra(store: AdRuleStore) -> None:
    store.upsert_rule(rule_type="keyword", pattern="词库词", target="body")
    svc = RuleDiagnosisService(rule_store=store)
    result = svc.diagnose_text("正文", existing_summary="简介", extra_ad_keywords=["显式词"])
    plain = RuleDiagnosisService().diagnose_text(
        "正文", existing_summary="简介", extra_ad_keywords=["显式词"],
    )
    # 词库规则进入摘要，与仅显式 extra 的基线可区分。
    assert result["rule_digest"] != plain["rule_digest"]
