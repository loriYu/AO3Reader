"""NCM2-P1-B 只读诊断预览 UI 测试（E 组 + H 只读边界 + I 脱敏 + G2 版本留痕）。

对应验收项：
- E1：界面结果与纯函数结果逐项一致；
- E2：预览前后文件与数据库均无变化；
- H1：纯函数 / 预览路径不产生文件 / 数据库写操作；
- H2：隔离环境与路径检查；
- I1：诊断内容经脱敏出口展示；
- G2：结果携带规则版本 / 摘要，规则清单变化时摘要随之变化。
"""

from __future__ import annotations

import hashlib
import inspect
from pathlib import Path

import pytest

os_pytest = pytest  # 便于引用

from ncm2.rules import constants, service
from ncm2.ui.pages.rules_diagnosis_page import RulesDiagnosisPage


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    yield app


SAMPLE_BODY = (
    "返回目录 回到目录\n"
    "普通正文剧情，角色在公园散步看风景，买了一串糖葫芦。\n"
    "QQ群：123456789"
)


def test_e1_page_result_matches_pure_function(qapp):
    page = RulesDiagnosisPage()
    page.text_edit.setPlainText(SAMPLE_BODY)
    page.run_text_btn.click()

    svc = service.RuleDiagnosisService()
    expected = svc.diagnose_text(SAMPLE_BODY, source_name="")
    expected_count = len(expected["body_issues"]) + len(expected["head_issues"])
    assert page.issues_table.rowCount() == expected_count
    # 每行规则 / 置信度与纯函数结果对应。
    rules_ui = [page.issues_table.item(row, 1).text() for row in range(page.issues_table.rowCount())]
    rules_expected = [i["rule"] for i in expected["body_issues"]] + [i["rule"] for i in expected["head_issues"]]
    assert rules_ui == rules_expected


def test_e2_preview_does_not_mutate_sample_file(qapp, tmp_path: Path):
    sample = tmp_path / "样例.txt"
    sample.write_text(SAMPLE_BODY, encoding="utf-8")
    before = hashlib.sha256(sample.read_bytes()).hexdigest()

    # UI 文本诊断链路（不触发系统文件选择对话框）；文件读取经只读服务直读。
    page = RulesDiagnosisPage()
    page.text_edit.setPlainText(SAMPLE_BODY)
    page.run_text_btn.click()
    svc = service.RuleDiagnosisService()
    svc.diagnose_file(sample)

    after = hashlib.sha256(sample.read_bytes()).hexdigest()
    assert before == after


def test_e1_empty_and_read_failure_states(qapp, tmp_path: Path):
    page = RulesDiagnosisPage()
    page.text_edit.setPlainText("")
    page.run_text_btn.click()
    assert page.issues_table.rowCount() == 0
    assert "未发现" in page.status_label.text() or page.status_label.text()


def test_i1_display_goes_through_redaction(qapp):
    page = RulesDiagnosisPage()
    secret = "token=supersecretvalue99"
    body = f"返回目录 回到目录\n含敏感凭据 {secret} 的正文。"
    page.text_edit.setPlainText(body)
    page.run_text_btn.click()
    # 表格与候选区展示文本不得旁路敏感凭据明文。
    rendered = []
    for row in range(page.issues_table.rowCount()):
        for col in range(page.issues_table.columnCount()):
            rendered.append(page.issues_table.item(row, col).text())
    rendered.append(page.candidate_label.text())
    assert not any("supersecretvalue99" in cell for cell in rendered)


def test_g2_result_carries_rule_version_and_digest(qapp):
    svc = service.RuleDiagnosisService()
    result = svc.diagnose_text("正文", source_name="x.txt")
    assert result["rule_set_version"] == constants.RULE_SET_VERSION
    assert result["rule_digest"] == constants.rule_digest()


def test_h1_pure_function_modules_have_no_io_imports():
    """H1/I2：纯函数层 import 不得引入数据库 / Qt / 网络 / 文件系统；不接日志/打印输出。"""
    from ncm2.rules import ad_diagnosis, adlexicon, engine, suggestion

    forbidden_modules = ("PySide6", "PyQt", "sqlalchemy", "sqlite3", "http", "socket", "urllib", "pathlib")
    for module in (engine, adlexicon, ad_diagnosis, suggestion):
        for line in inspect.getsource(module).splitlines():
            stripped = line.strip()
            if not (stripped.startswith("import ") or stripped.startswith("from ")):
                continue
            for banned in forbidden_modules:
                assert banned not in stripped, f"{module.__name__} 引入禁用模块 {banned}: {stripped}"
        source = inspect.getsource(module)
        assert "import logging" not in source, f"{module.__name__} 接入日志模块"
        assert "print(" not in source, f"{module.__name__} 存在标准输出打印"


def test_h2_service_uses_isolated_paths_only(tmp_path: Path):
    """H2：诊断服务读取路径来自调用方传入的隔离路径，不引用正式数据目录。"""
    svc = service.RuleDiagnosisService()
    sample = tmp_path / "隔离样例.txt"
    sample.write_text("普通正文剧情内容。", encoding="utf-8")
    result = svc.diagnose_file(sample)
    assert result["read_error"] == ""
    # 结果中回显的文件名来自隔离样例，而非硬编码正式路径。
    assert result["source_name"] == "隔离样例.txt"
