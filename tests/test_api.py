"""Integration tests for FastAPI REST endpoints and SQLite HITL persistence."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from app.main import create_app
from app.schemas import DraftReplyOutput, TriageOutput
from app.service import SupportAgentService


class _StubStructuredRunner:
    def __init__(self, result: Any) -> None:
        self._result = result

    def invoke(self, _messages: Any) -> Any:
        return self._result


class _StubLLM:
    def __init__(self, triage: TriageOutput, draft: str = "Balasan stub API.") -> None:
        self._triage = triage
        self._draft = draft

    def with_structured_output(self, schema: Any) -> _StubStructuredRunner:
        if schema is DraftReplyOutput:
            return _StubStructuredRunner(DraftReplyOutput(draft_response=self._draft))
        return _StubStructuredRunner(self._triage)

    def invoke(self, _messages: Any) -> AIMessage:
        return AIMessage(content=self._draft)


def _build_service(
    db_path: Path, triage: TriageOutput, draft: str = "Balasan stub API."
) -> SupportAgentService:
    return SupportAgentService(
        llm=_StubLLM(triage=triage, draft=draft),
        db_path=db_path,
        today=date(2026, 12, 10),
    )


def test_health_and_orders_endpoints(tmp_path: Path) -> None:
    svc = _build_service(
        tmp_path / "api_health.db",
        TriageOutput(category="FAQ"),
    )
    try:
        with TestClient(create_app(svc)) as client:
            health = client.get("/health")
            assert health.status_code == 200
            body = health.json()
            assert body["status"] == "ok"
            assert body["auto_approve_threshold"] == 50000

            orders = client.get("/api/v1/orders")
            assert orders.status_code == 200
            assert len(orders.json()) == 10
    finally:
        svc.close()


def test_create_ticket_auto_refund_flow(tmp_path: Path) -> None:
    svc = _build_service(
        tmp_path / "api_auto.db",
        TriageOutput(category="REFUND", extracted_order_id="ORD-1001"),
    )
    try:
        with TestClient(create_app(svc)) as client:
            res = client.post(
                "/api/v1/tickets",
                json={"customer_message": "Kabel ORD-1001 putus, minta refund."},
            )
            assert res.status_code == 201
            data = res.json()
            assert data["status"] == "AUTO_REFUNDED"
            assert data["is_pending"] is False
            assert data["refund_amount"] == 35000
            assert data["refund_receipt"]["executed"] is True

            pending = client.get("/api/v1/tickets/pending")
            assert pending.status_code == 200
            assert pending.json()["count"] == 0

            refunds = client.get("/api/v1/refunds")
            assert refunds.status_code == 200
            assert len(refunds.json()) == 1
            assert refunds.json()[0]["order_id"] == "ORD-1001"
    finally:
        svc.close()


def test_hitl_pending_inspect_and_approve_flow(tmp_path: Path) -> None:
    svc = _build_service(
        tmp_path / "api_hitl.db",
        TriageOutput(category="REFUND", extracted_order_id="ORD-1005"),
    )
    try:
        with TestClient(create_app(svc)) as client:
            created = client.post(
                "/api/v1/tickets",
                json={"customer_message": "Keycaps ORD-1005 kurang lengkap, mohon refund."},
            )
            assert created.status_code == 201
            ticket = created.json()
            thread_id = ticket["thread_id"]
            assert ticket["status"] == "PENDING_APPROVAL"
            assert ticket["is_pending"] is True
            assert ticket["interrupt_payload"] is not None
            assert ticket["interrupt_payload"]["verified_refund_amount"] == 320000

            pending = client.get("/api/v1/tickets/pending")
            assert pending.status_code == 200
            assert pending.json()["count"] == 1
            assert pending.json()["tickets"][0]["thread_id"] == thread_id

            detail = client.get(f"/api/v1/tickets/{thread_id}")
            assert detail.status_code == 200
            assert detail.json()["is_pending"] is True

            decided = client.post(
                f"/api/v1/tickets/{thread_id}/decision",
                json={
                    "action": "approve",
                    "supervisor_notes": "Unboxing video verified.",
                    "reviewer_id": "ops-lead",
                },
            )
            assert decided.status_code == 200
            resumed = decided.json()
            assert resumed["status"] == "APPROVED_REFUND"
            assert resumed["is_pending"] is False
            assert resumed["refund_receipt"]["amount_idr"] == 320000
            assert resumed["refund_receipt"]["approved_by"] == "ops-lead"

            pending_after = client.get("/api/v1/tickets/pending")
            assert pending_after.status_code == 200
            assert pending_after.json()["count"] == 0
    finally:
        svc.close()


def test_decision_edit_alias_adjust_amount(tmp_path: Path) -> None:
    svc = _build_service(
        tmp_path / "api_edit.db",
        TriageOutput(category="REFUND", extracted_order_id="ORD-1005"),
    )
    try:
        with TestClient(create_app(svc)) as client:
            created = client.post(
                "/api/v1/tickets",
                json={"customer_message": "Minta refund untuk ORD-1005."},
            )
            thread_id = created.json()["thread_id"]

            decided = client.post(
                f"/api/v1/tickets/{thread_id}/decision",
                json={
                    "action": "edit",
                    "adjusted_amount": 125000,
                    "supervisor_notes": "Partial refund agreed.",
                },
            )
            assert decided.status_code == 200
            body = decided.json()
            assert body["status"] == "ADJUSTED_REFUND"
            assert body["refund_amount"] == 125000
            assert body["refund_receipt"]["amount_idr"] == 125000
    finally:
        svc.close()


def test_api_error_codes_404_409_422(tmp_path: Path) -> None:
    svc = _build_service(
        tmp_path / "api_errors.db",
        TriageOutput(category="FAQ"),
    )
    try:
        with TestClient(create_app(svc)) as client:
            # 404 on unknown thread
            assert client.get("/api/v1/tickets/thr-missing").status_code == 404
            assert (
                client.post(
                    "/api/v1/tickets/thr-missing/decision",
                    json={"action": "approve"},
                ).status_code
                == 404
            )

            # 409 Conflict when trying to decide an already-resolved ticket
            faq_res = client.post(
                "/api/v1/tickets",
                json={"customer_message": "Berapa lama batas retur?"},
            )
            faq_thread = faq_res.json()["thread_id"]
            conflict = client.post(
                f"/api/v1/tickets/{faq_thread}/decision",
                json={"action": "approve"},
            )
            assert conflict.status_code == 409

            # 422 when adjust_amount misses adjusted_amount
            invalid = client.post(
                f"/api/v1/tickets/{faq_thread}/decision",
                json={"action": "adjust_amount"},
            )
            assert invalid.status_code == 422
    finally:
        svc.close()


def test_api_persists_pending_ticket_across_app_restart(tmp_path: Path) -> None:
    db_file = tmp_path / "api_restart.db"
    triage = TriageOutput(category="REFUND", extracted_order_id="ORD-1004")

    svc1 = _build_service(db_file, triage)
    try:
        with TestClient(create_app(svc1)) as client1:
            created = client1.post(
                "/api/v1/tickets",
                json={"customer_message": "Mouse ORD-1004 klik kanan macet."},
            )
            assert created.status_code == 201
            thread_id = created.json()["thread_id"]
    finally:
        svc1.close()

    svc2 = _build_service(db_file, triage)
    try:
        with TestClient(create_app(svc2)) as client2:
            pending = client2.get("/api/v1/tickets/pending")
            assert pending.status_code == 200
            assert pending.json()["count"] == 1
            assert pending.json()["tickets"][0]["thread_id"] == thread_id

            detail = client2.get(f"/api/v1/tickets/{thread_id}")
            assert detail.status_code == 200
            assert detail.json()["interrupt_payload"] is not None

            rejected = client2.post(
                f"/api/v1/tickets/{thread_id}/decision",
                json={"action": "reject", "supervisor_notes": "Outside warranty scope."},
            )
            assert rejected.status_code == 200
            assert rejected.json()["status"] == "REJECTED"
            assert rejected.json()["is_pending"] is False
    finally:
        svc2.close()


def test_demo_console_and_static_assets(tmp_path: Path) -> None:
    svc = _build_service(tmp_path / "api_demo.db", TriageOutput(category="FAQ"))
    try:
        with TestClient(create_app(svc)) as client:
            root = client.get("/", follow_redirects=False)
            assert root.status_code == 307
            assert root.headers["location"] == "/demo"

            demo = client.get("/demo")
            assert demo.status_code == 200
            assert "text/html" in demo.headers["content-type"]
            assert "Refund HITL Ops Console" in demo.text
            assert "/static/styles.css" in demo.text
            assert "/static/app.js" in demo.text

            css = client.get("/static/styles.css")
            assert css.status_code == 200
            assert "linear-gradient" not in css.text
            assert "#6366f1" not in css.text.lower()

            js = client.get("/static/app.js")
            assert js.status_code == 200
            assert "/api/v1/tickets" in js.text
            assert "/decision" in js.text
    finally:
        svc.close()

