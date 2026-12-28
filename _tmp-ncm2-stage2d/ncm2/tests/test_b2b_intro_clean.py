"""B2-b/3 简介重抽判定纯函数隔离测试（对齐 NCM1 intro_clean.py 判定口径）。

纯函数：不访问数据库 / 文件系统 / Qt / 网络；不回填简介。
"""

from __future__ import annotations

from ncm2.library.ingest import intro_clean


def test_has_ad_detects_group_and_site():
    assert intro_clean.has_ad("QQ群 123456 欢迎加群")
    assert intro_clean.has_ad("总书评数：123 当前被收藏数：40")
    assert not intro_clean.has_ad("一段正常的剧情简介，讲主角成长与抉择。")


def test_judge_empty_when_new_blank():
    assert intro_clean.judge("旧简介", "") == intro_clean.JUDGE_EMPTY
    assert intro_clean.judge("旧简介", "   ") == intro_clean.JUDGE_EMPTY


def test_judge_same():
    assert intro_clean.judge("一段简介", "一段简介") == intro_clean.JUDGE_SAME


def test_judge_still_ad():
    assert intro_clean.judge("旧简介", "QQ群 999 新简介") == intro_clean.JUDGE_STILL_AD


def test_judge_changed():
    assert intro_clean.judge("旧的广告简介 QQ群 1", "新的干净剧情简介") == intro_clean.JUDGE_CHANGED
