"""规则变更后的手机脚本同步：有界面时交给界面弹窗，没界面才静默导出。"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.app import AppContext  # noqa: E402


class _Mobile:
    def __init__(self):
        self.calls = 0

    def export_async(self):
        self.calls += 1


def test_rules_changed_uses_ui_notifier_when_available():
    events = []
    mobile = _Mobile()
    ctx = SimpleNamespace(
        mobile_script=mobile,
        rules_ui_notifier=lambda: events.append("ui"),
    )
    AppContext._rules_changed(ctx)
    assert events == ["ui"]
    assert mobile.calls == 0


def test_rules_changed_falls_back_to_export_without_ui():
    mobile = _Mobile()
    ctx = SimpleNamespace(mobile_script=mobile)
    AppContext._rules_changed(ctx)
    assert mobile.calls == 1


def test_rules_changed_falls_back_if_ui_hook_raises():
    mobile = _Mobile()

    def broken():
        raise RuntimeError("no window")

    ctx = SimpleNamespace(mobile_script=mobile, rules_ui_notifier=broken)
    AppContext._rules_changed(ctx)
    assert mobile.calls == 1
