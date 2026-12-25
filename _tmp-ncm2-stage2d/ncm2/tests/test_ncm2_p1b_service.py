"""NCM2-P1-B 诊断服务编排测试（E2 只读边界 + G1 幂等 + 版本留痕）。

对应验收项：
- 服务编排聚合规则引擎、广告诊断、候选建议，产出只读结果结构；
- 只读取选定本地资料，不修改原件；读取 / 解码失败返回 ``read_error`` 结构，不抛崩；
- 规则版本 / 摘要来自内建常量，重复计算一致；
- 纯函数层不访问数据库 / 文件系统 / Qt / 网络。
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from ncm2.rules import constants, service


def test_diagnose_text_result_structure():
    svc = service.RuleDiagnosisService()
    result = svc.diagnose_text("返回目录 回到目录\n一段普通正文剧情。", source_name="样例.txt")
    expected_keys = {
        "rule_set_version", "rule_digest", "source_name", "read_error",
        "body_issues", "head_issues", "summary_diagnosis", "suggestion", "completion",
    }
    assert expected_keys <= set(result)
    assert result["rule_set_version"] == constants.RULE_SET_VERSION
    assert result["rule_digest"] == constants.rule_digest()
    assert result["source_name"] == "样例.txt"
    assert result["read_error"] == ""


def test_diagnose_file_reads_sample_without_mutating(tmp_path: Path):
    sample = tmp_path / "样例.txt"
    body = "返回目录 回到目录\n一段普通正文剧情，角色在街边散步看风景。"
    sample.write_text(body, encoding="utf-8")
    before = hashlib.sha256(sample.read_bytes()).hexdigest()

    svc = service.RuleDiagnosisService()
    result = svc.diagnose_file(sample)
    after = hashlib.sha256(sample.read_bytes()).hexdigest()

    assert result["read_error"] == ""
    assert before == after  # 原件未被修改


def test_diagnose_file_missing_returns_read_error():
    svc = service.RuleDiagnosisService()
    result = svc.diagnose_file(Path("/nonexistent/ncm2_p1b_missing.txt"))
    assert result["read_error"]
    assert result["body_issues"] == []


def test_g1_service_diagnosis_idempotent():
    svc = service.RuleDiagnosisService()
    text = "QQ群：123456789\n普通正文剧情内容。"
    first = svc.diagnose_text(text, source_name="x.txt")
    for _ in range(3):
        assert svc.diagnose_text(text, source_name="x.txt") == first


def test_rule_digest_matches_constant():
    svc = service.RuleDiagnosisService()
    result = svc.diagnose_text("正文", source_name="x.txt")
    assert result["rule_digest"] == constants.rule_digest()
