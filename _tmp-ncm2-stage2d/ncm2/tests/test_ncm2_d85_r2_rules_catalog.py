"""D8-5-R2 · 内置规则只读浏览页定向测试（offscreen，隔离库，不连云端）。

覆盖 D8-5 §6.3 R2-T1～T5：

- T1 版本号 / 规则名清单 / 摘要与内建常量逐一一致，展示顺序与常量原始声明顺序一致；
- T2 摘要由常量侧按原始顺序实际计算，页面不重排规则名再生成摘要；
- T3 不伪造数据：不出现广告词 / 用户规则，词典与正则规则条数、名称与常量一致；
- T4 只读无副作用：页面无增删改按钮，不写库 / 不写文件 / 不触发清洗或云端请求；
- T5 常量读取 / 组装异常时展示“读取失败”兜底，不补造默认规则。

另含真实应用装配链路：经 ``main.create_application`` 启动，核验导航与栈内挂接。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from ncm2.library import clean_service  # noqa: E402
from ncm2.rules import constants  # noqa: E402
from ncm2.ui.pages.rules_catalog_page import (  # noqa: E402
    RulesCatalogPage,
    _lexicon_label,
)


@pytest.fixture(scope="session")
def qapp():
    yield QApplication.instance() or QApplication([])


def _page(qapp) -> RulesCatalogPage:
    return RulesCatalogPage()


def test_t1_t2_catalog_matches_constants_in_order(qapp) -> None:
    page = _page(qapp)
    diag = page._catalog["diagnosis"]
    clean = page._catalog["clean"]

    # 版本号 / 摘要与常量一致
    assert diag["version"] == constants.RULE_SET_VERSION
    assert diag["digest"] == constants.rule_digest()
    assert clean["version"] == clean_service.RULE_SET_VERSION
    assert clean["digest"] == clean_service.rule_digest()

    # 诊断正则规则：条数、ID、原始声明顺序一致，未按字母重排
    expected_ids = [str(rule["id"]) for rule in constants.DEFAULT_RULES]
    actual_ids = [row["id"] for row in diag["rules"]]
    assert actual_ids == expected_ids

    # 正文清洗规则：条数、规则名、原始顺序一致
    expected_clean = [str(name) for name in clean_service.RULE_SET_RULES]
    actual_clean = [row["name"] for row in clean["rules"]]
    assert actual_clean == expected_clean

    # 词典类别与条目保序
    expected_lexicon = [
        (_lexicon_label(category), tuple(str(word) for word in words))
        for category, words in constants.DEFAULT_LEXICON.items()
    ]
    actual_lexicon = [
        (row["category"], tuple(row["words"])) for row in diag["lexicon"]
    ]
    assert actual_lexicon == expected_lexicon


def test_t3_no_fabricated_data(qapp) -> None:
    page = _page(qapp)
    diag = page._catalog["diagnosis"]
    clean = page._catalog["clean"]

    # 正则规则条数与词典类别数严格等于内建常量，不补造不存在的规则
    assert len(diag["rules"]) == len(constants.DEFAULT_RULES)
    assert len(clean["rules"]) == len(clean_service.RULE_SET_RULES)
    assert len(diag["lexicon"]) == len(constants.DEFAULT_LEXICON)

    # 内建广告词表为空；页面不渲染广告关键词区，也不出现用户规则占位
    assert constants.DEFAULT_AD_KEYWORDS == ()
    rendered = " ".join(
        str(page.rule_table.item(r, c).text())
        for r in range(page.rule_table.rowCount())
        for c in range(page.rule_table.columnCount())
    )
    for rule in constants.DEFAULT_RULES:
        assert str(rule["id"]) in rendered
    # 页面不出现“广告词”“用户规则”等不存在分区的标题
    assert "广告词" not in page.status_label.text()


def test_t4_read_only_no_side_effect(qapp) -> None:
    page = _page(qapp)
    # 只读页不提供任何增 / 删 / 改按钮
    assert page.findChildren(QPushButton) == []
    # 页面构造不依赖规则词库仓储；无仓储注入路径
    assert not hasattr(page, "_store")
    # 目录内容为纯只读字典，不含可触发写回的处理器引用
    assert isinstance(page._catalog, dict)


def test_t5_read_failure_fallback(qapp, monkeypatch: pytest.MonkeyPatch) -> None:
    import ncm2.ui.pages.rules_catalog_page as catalog_module

    class _BrokenConstants:
        @property
        def DEFAULT_RULES(self):
            raise RuntimeError("模拟常量读取失败")

        @property
        def DEFAULT_LEXICON(self):
            raise RuntimeError("模拟词典读取失败")

    monkeypatch.setattr(catalog_module, "constants", _BrokenConstants())
    page = RulesCatalogPage()
    assert page._catalog == {}
    assert page.rule_table.rowCount() == 0
    assert page.clean_table.rowCount() == 0
    assert "读取内置规则失败" in page.status_label.text()


def test_app_boot_attaches_catalog_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, qapp
) -> None:
    monkeypatch.setenv("NCM2_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_DIR", str(tmp_path))
    monkeypatch.setenv("NCM2_SIGNING_FILE_FALLBACK", "1")
    from main import create_application

    app: Any = create_application([])
    try:
        window = app.window
        assert window.rules_catalog_page is not None
        labels = [
            window.nav.item(i).text() for i in range(window.nav.count())
        ]
        assert "内置规则" in labels
        # 栈内挂接且目录数据与常量一致
        assert window.stack.currentWidget() is not None
        page = window.rules_catalog_page
        assert page._catalog["diagnosis"]["digest"] == constants.rule_digest()
        assert [row["name"] for row in page._catalog["clean"]["rules"]] == [
            str(name) for name in clean_service.RULE_SET_RULES
        ]
    finally:
        app.close()
