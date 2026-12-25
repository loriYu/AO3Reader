"""NCM2-P1-B 诊断服务编排测试（E2 只读边界 + G1 幂等 + 版本留痕）。

对应验收项：
- 服务编排聚合规则引擎、广告诊断、候选建议，产出只读结果结构；
- 只读取选定本地资料，不修改原件；读取 / 解码失败返回 ``read_error`` 结构，不抛崩；
- 规则版本 / 摘要来自内建常量，重复计算一致；
- 纯函数层不访问数据库 / 文件系统 / Qt / 网络。
"""

from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor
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


def test_diagnose_text_generator_snapshot_consistent():
    """传入生成器时，正文 / 书头 / 简介复用同一份快照，不重复消费词表。"""
    svc = service.RuleDiagnosisService()
    body = (
        "专属暗号青龙上线通知\n"
        "这是一段超过三十个字的正常剧情内容描述，用来触发书头停止边界。\n"
        "专属暗号青龙再次出现"
    )
    summary = "专属暗号青龙，作者新文求预收收藏。"
    # 生成器只可迭代一次；若入口未固定快照，后续步骤会拿到空词表而漏判。
    result = svc.diagnose_text(
        body,
        source_name="x.txt",
        existing_summary=summary,
        extra_ad_keywords=iter(["专属暗号青龙"]),
    )

    body_hit = any(i["rule"] == "extra" and "青龙" in i["line"] for i in result["body_issues"])
    head_hit = any(i["rule"] == "extra" and "青龙" in i["line"] for i in result["head_issues"])
    summary_hit = result["summary_diagnosis"]["suspected_ad"]
    assert body_hit and head_hit and summary_hit

    # 摘要与直接传入同一词表的结果一致。
    direct = svc.diagnose_text(
        body,
        source_name="x.txt",
        existing_summary=summary,
        extra_ad_keywords=["专属暗号青龙"],
    )
    assert result["rule_digest"] == direct["rule_digest"]
    assert result["body_issues"] == direct["body_issues"]
    assert result["head_issues"] == direct["head_issues"]


def test_concurrent_diagnosis_isolated_context_and_digest():
    """并发诊断携带各自不同词表，命中结果与摘要互不污染。"""
    svc = service.RuleDiagnosisService()
    body_a = "暗号甲专属通道开放，请留意公告。"
    body_b = "暗号乙专属通道开放，请留意公告。"

    def run(body: str, keyword: str) -> dict:
        return svc.diagnose_text(body, source_name="x.txt", extra_ad_keywords=[keyword])

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(
            pool.map(
                lambda arg: run(*arg),
                [(body_a, "暗号甲"), (body_b, "暗号乙"), (body_a, "暗号乙"), (body_b, "暗号甲")],
            )
        )

    a_hit = any(i["rule"] == "extra" and "暗号甲" in i["line"] for i in results[0]["body_issues"])
    b_hit = any(i["rule"] == "extra" and "暗号乙" in i["line"] for i in results[1]["body_issues"])
    assert a_hit and b_hit
    # 交叉会话不命中对方词表。
    assert not any(i["rule"] == "extra" for i in results[2]["body_issues"])
    assert not any(i["rule"] == "extra" for i in results[3]["body_issues"])

    # 各自摘要反映各自词表：两两不同，且与单次直算一致。
    assert results[0]["rule_digest"] != results[1]["rule_digest"]
    expect_a = svc.diagnose_text(body_a, source_name="x.txt", extra_ad_keywords=["暗号甲"])
    expect_b = svc.diagnose_text(body_b, source_name="x.txt", extra_ad_keywords=["暗号乙"])
    assert results[0]["rule_digest"] == expect_a["rule_digest"]
    assert results[1]["rule_digest"] == expect_b["rule_digest"]
