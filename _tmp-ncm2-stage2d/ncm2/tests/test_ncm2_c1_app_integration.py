"""C1 复核修复 · 真实应用装配链路集成测试（offscreen，隔离库，不连云端）。

复核要点：不能只在测试里手工构造 ``RuleDiagnosisService(rule_store=...)`` 就宣称
应用已接通。本批经真实入口 ``main.create_application`` 构造 ``Ncm2Application``，
在真实装配链上核验：

1. 诊断预览页持有的诊断服务与应用装配的是**同一个** ``AdRuleStore`` 实例；
2. 经真实词库入口新增规则后，真实诊断入口实际命中；
3. 修改 / 停用规则后，再次经真实诊断入口诊断，结果即时变化；
4. 关闭后二次启动（同一隔离库），规则仍被读取并参与诊断；
5. 规则表缺失 / 库读取异常时 fail-closed，不伪装空表、不静默丢规则。

口径：不进入事件循环、不写正式库 / 正式资料目录、不触发上传 / 下载 / 删除 / 覆盖。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

os_environ = __import__("os").environ
os_environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ncm2.rules.rule_store import RuleStoreError  # noqa: E402


def _boot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    # 隔离集成测试：显式启用受限文件兜底作为持久签名材料来源（默认关闭，仅本测试 opt-in）。
    monkeypatch.setenv("NCM2_SIGNING_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_FILE_FALLBACK", "1")
    from main import create_application

    return create_application([])


def _svc(app: Any):
    return app.window.rules_diagnosis_page._svc


def _extra_lines(issues: list[dict]) -> list[str]:
    return [i["line"] for i in issues if i["rule"] == "extra"]


def test_app_diagnosis_uses_injected_store_instance(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """真实装配链：诊断页服务与应用词库仓储为同一实例。"""
    app = _boot(tmp_path, monkeypatch)
    try:
        assert _svc(app)._rule_store is app.rule_store
    finally:
        app.close()


def test_real_entry_add_rule_then_diagnose_hits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """经真实词库入口录入规则，真实诊断入口实际命中简介部位。"""
    app = _boot(tmp_path, monkeypatch)
    try:
        app.rule_store.upsert_rule(
            rule_type="keyword", pattern="装配暗号甲", target="summary",
        )
        result = _svc(app).diagnose_text(
            "", existing_summary="装配暗号甲 一段普通介绍文字补足简介长度。",
        )
        assert result["summary_diagnosis"]["suspected_ad"] is True
        assert any(
            "装配暗号甲" in s["line"]
            for s in result["summary_diagnosis"]["ad_sentences"]
            if s["rule"] == "extra"
        )
    finally:
        app.close()


def test_real_entry_toggle_and_edit_reflect_immediately(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """停用 / 改内容后，再次经真实诊断入口诊断，结果即时同步。"""
    app = _boot(tmp_path, monkeypatch)
    try:
        rid = app.rule_store.upsert_rule(
            rule_type="keyword", pattern="旧暗号", target="summary",
        )
        hit = _svc(app).diagnose_text("", existing_summary="旧暗号 一段普通介绍文字补足长度。")
        assert hit["summary_diagnosis"]["suspected_ad"] is True

        app.rule_store.set_enabled(rid, False)
        stopped = _svc(app).diagnose_text("", existing_summary="旧暗号 一段普通介绍文字补足长度。")
        assert stopped["summary_diagnosis"]["suspected_ad"] is False

        app.rule_store.upsert_rule(
            rule_id=rid, rule_type="keyword", pattern="新暗号", target="summary",
        )
        changed = _svc(app).diagnose_text("", existing_summary="新暗号 一段普通介绍文字补足长度。")
        assert changed["summary_diagnosis"]["suspected_ad"] is True
        back = _svc(app).diagnose_text("", existing_summary="旧暗号 一段普通介绍文字补足长度。")
        assert back["summary_diagnosis"]["suspected_ad"] is False
    finally:
        app.close()


def test_restart_reloads_rules_from_same_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """二次启动从同一隔离库复读规则，新应用诊断服务仍能命中。"""
    first = _boot(tmp_path, monkeypatch)
    first.rule_store.upsert_rule(
        rule_type="keyword", pattern="重启暗号", target="summary",
    )
    first.close()

    second = _boot(tmp_path, monkeypatch)
    try:
        # 二次启动是新仓储实例，但读同一隔离库。
        assert second.rule_store is not first.rule_store
        result = _svc(second).diagnose_text(
            "", existing_summary="重启暗号 一段普通介绍文字补足长度。",
        )
        assert result["summary_diagnosis"]["suspected_ad"] is True
        assert len(second.rule_store.list_rules()) == 1
    finally:
        second.close()


def test_missing_rule_table_fails_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """规则表缺失：仓储读取 fail-closed 抛错，不伪装空表。"""
    from sqlalchemy import text

    app = _boot(tmp_path, monkeypatch)
    try:
        with app.rule_store._db.session() as s:
            s.execute(text("DROP TABLE ad_rules"))
        with pytest.raises(RuleStoreError):
            app.rule_store.list_rules()
    finally:
        app.close()
