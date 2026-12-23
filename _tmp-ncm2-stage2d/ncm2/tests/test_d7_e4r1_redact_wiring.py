"""D7 批次 E4-R1：脱敏扩展层真实出口接线集成测试（隔离库）。

覆盖任务书一：扩展层已实际接入生产敏感信息出口，而非只在包级导出 / 测试里调用。
- 审计内容：``AuditService.record_event`` 标量字段与结构化 detail；
- 预览摘要 / 意图详情：``begin_intent`` 的 object_summary 与 detail；
- 任务详情 / 复核备注：clean / review 服务层视图出口；
- 异常路径与结构化数据路径均覆盖；非敏感信息必须保留，不得整体清空文本。

注入假 Authorization Bearer、URL query token、api_key、client_secret、signature
（均以扩展层规则可识别的头 / 键值 / URL 形式给出）；断言最终落库 / 回读输出中
不存在原始凭据。不连真实云盘、不使用真实凭据。
"""

from __future__ import annotations

import json
from pathlib import Path

from ncm2.db.database import Database  # noqa: E402
from ncm2.library.review_service import ReviewService  # noqa: E402
from ncm2.security.audit_service import AuditService  # noqa: E402

BEARER_TOKEN = "eyJhbGciOi-fake-bearer-7788"
HEADER_BEARER = f"Authorization: Bearer {BEARER_TOKEN}"
URL_TOKEN = "https://pan.example.com/f/novel?token=tok-qq1&limit=5"
API_KEY_PAIR = "api_key=ak-9981234567"
API_KEY_VAL = "ak-9981234567"
CLIENT_SECRET_PAIR = "client_secret=cs-secret-5566"
CLIENT_SECRET_VAL = "cs-secret-5566"
SIGNATURE_PAIR = "signature=sig-abcdef99"
SIGNATURE_VAL = "sig-abcdef99"
KEEP = "book-title-keep-001"

ALL_SECRETS = (BEARER_TOKEN, URL_TOKEN, API_KEY_VAL, CLIENT_SECRET_VAL, SIGNATURE_VAL)


def _audit(db: Database) -> AuditService:
    return AuditService(database=db, isolated_test=True)


def _assert_no_secret(text: str) -> None:
    for secret in ALL_SECRETS:
        assert secret not in text, secret


def test_record_event_fields_and_detail_redacted(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    audit = _audit(db)
    audit.record_event(
        "EXEC_FAILURE",
        mode=f"mode {HEADER_BEARER}",
        actor=f"actor {API_KEY_PAIR}",
        subject=f"subject {URL_TOKEN}",
        target=f"target {CLIENT_SECRET_PAIR}",
        scope_ref=f"scope {SIGNATURE_PAIR}",
        reason=f"reason {KEEP}",
        detail={
            "headers": {"Authorization": HEADER_BEARER},
            "nested": {"api_key": API_KEY_VAL, "client_secret": CLIENT_SECRET_VAL, "name": KEEP},
            "items": [{"signature": SIGNATURE_VAL, "limit": 5}],
        },
    )
    events = audit.list_events()
    assert len(events) == 1
    blob = json.dumps(events[0], ensure_ascii=False, default=str)
    _assert_no_secret(blob)
    # 非敏感信息保留。
    assert KEEP in blob
    assert "limit" in blob
    db.close()


def test_begin_intent_summary_and_detail_redacted(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    audit = _audit(db)
    handle = audit.begin_intent(
        task_id="t1",
        source=f"source {HEADER_BEARER}",
        action="LOCAL_WRITE",
        object_summary={"url": URL_TOKEN, "title": KEEP},
        detail={"api_key": API_KEY_VAL, "client_secret": CLIENT_SECRET_VAL},
        mode_snapshot=f"snap {SIGNATURE_PAIR}",
    )
    assert handle.persisted is True
    intents = audit.list_unfinished_intents()
    assert len(intents) == 1
    blob = json.dumps(intents[0], ensure_ascii=False, default=str)
    _assert_no_secret(blob)
    assert KEEP in blob
    db.close()


def test_review_view_note_redacted(tmp_path: Path) -> None:
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    svc = ReviewService(db)
    rv = svc.create_review(
        book_id="b1", file_id="f1", source_sha256="abc", source_size=10,
        note=f"复核备注 {API_KEY_PAIR} {KEEP}",
    )
    i1 = svc.add_item(rv.review_id, "para-1")
    svc.check_item(
        rv.review_id, i1.item_id, decision="approved", actor="op1",
        note=f"明细 {CLIENT_SECRET_PAIR} {HEADER_BEARER}",
    )
    view = svc.get_review(rv.review_id)
    blob = json.dumps({"note": view.note, "items": [i.note for i in svc.list_items(rv.review_id)]},
                       ensure_ascii=False, default=str)
    _assert_no_secret(blob)
    assert KEEP in blob
    db.close()


def test_redacted_output_is_not_blanked_out(tmp_path: Path) -> None:
    # 不得用整体清空文本的方式通过测试：非敏感正文与结构仍在。
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    audit = _audit(db)
    audit.record_event(
        "EXEC_SUCCESS",
        subject=f"章节正文 {KEEP} 续接",
        detail={"title": KEEP, "chapter": 12, "ok": True},
    )
    events = audit.list_events()
    blob = json.dumps(events[0], ensure_ascii=False, default=str)
    assert KEEP in blob
    assert "12" in blob
    db.close()
