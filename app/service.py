"""Application service layer orchestrating LangGraph runs and SQLite ticket indexing."""

from __future__ import annotations

import time
from datetime import date
from pathlib import Path
from typing import Any
from uuid import uuid4

from langchain_core.language_models.chat_models import BaseChatModel
from langgraph.types import Command

from app.config import Settings, get_settings
from app.data_loader import load_mock_orders
from app.graph.tools import init_refund_ledger, list_refund_ledger
from app.graph.workflow import build_workflow, create_sqlite_checkpointer
from app.schemas import (
    DecisionRequest,
    HealthResponse,
    TicketCreateRequest,
    TicketDetailResponse,
    TicketListResponse,
    TicketSummary,
)
from app.store import (
    get_ticket_record,
    init_ticket_index,
    list_ticket_records,
    upsert_ticket_record,
)


class TicketNotFoundError(Exception):
    """Raised when a requested `thread_id` does not exist in `ticket_index`."""


class TicketNotPendingError(Exception):
    """Raised when a HITL decision is submitted for a non-pending ticket."""


class SupportAgentService:
    """Facade connecting FastAPI endpoints with LangGraph checkpoints and SQLite stores."""

    def __init__(
        self,
        *,
        llm: BaseChatModel | None = None,
        settings: Settings | None = None,
        db_path: Path | str | None = None,
        today: date | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.db_path = (
            Path(db_path) if db_path is not None else self.settings.resolved_db_path
        )
        init_ticket_index(db_path=self.db_path, settings=self.settings)
        init_refund_ledger(db_path=self.db_path, settings=self.settings)

        self._checkpointer, self._conn = create_sqlite_checkpointer(
            db_path=self.db_path, settings=self.settings
        )
        self.graph = build_workflow(
            checkpointer=self._checkpointer,
            llm=llm,
            settings=self.settings,
            db_path=self.db_path,
            today=today,
        )

    def close(self) -> None:
        """Close the underlying SQLite checkpointer connection."""
        self._conn.close()

    def health(self) -> HealthResponse:
        """Return service readiness and active LLM configuration."""
        active_model = (
            self.settings.ollama_model
            if self.settings.llm_provider == "ollama"
            else self.settings.gemini_model
        )
        return HealthResponse(
            status="ok",
            llm_provider=self.settings.llm_provider,
            llm_model=active_model,
            auto_approve_threshold=self.settings.refund_auto_approve_threshold,
            database_path=str(self.db_path),
        )

    @staticmethod
    def _extract_interrupt_payload(snapshot: Any) -> dict[str, Any] | None:
        """Extract the active HITL interrupt payload from a LangGraph StateSnapshot."""
        interrupts = getattr(snapshot, "interrupts", None) or ()
        if interrupts:
            val = getattr(interrupts[0], "value", interrupts[0])
            return val if isinstance(val, dict) else {"value": val}

        for task in getattr(snapshot, "tasks", None) or ():
            task_interrupts = getattr(task, "interrupts", None) or ()
            if task_interrupts:
                val = getattr(task_interrupts[0], "value", task_interrupts[0])
                return val if isinstance(val, dict) else {"value": val}
        return None

    @staticmethod
    def _build_detail_response(
        *,
        thread_id: str,
        index_row: dict[str, Any],
        values: dict[str, Any],
        interrupt_payload: dict[str, Any] | None,
    ) -> TicketDetailResponse:
        status = str(index_row["status"])
        is_pending = status == "PENDING_APPROVAL"
        return TicketDetailResponse(
            thread_id=thread_id,
            ticket_id=str(index_row["ticket_id"]),
            status=status,
            is_pending=is_pending,
            category=values.get("category") or index_row.get("category"),
            order_id=values.get("order_id") or index_row.get("order_id"),
            order_data=values.get("order_data"),
            claimed_refund_amount=values.get("claimed_refund_amount"),
            refund_amount=int(
                values.get("refund_amount", index_row.get("refund_amount", 0)) or 0
            ),
            risk_level=values.get("risk_level") or index_row.get("risk_level"),
            risk_reasons=list(
                values.get("risk_reasons") or index_row.get("risk_reasons") or []
            ),
            prompt_injection_detected=bool(
                values.get("prompt_injection_detected", False)
            ),
            sensitive_complaint_detected=bool(
                values.get("sensitive_complaint_detected", False)
            ),
            policy_eligible=bool(values.get("policy_eligible", False)),
            policy_decline_reason=values.get("policy_decline_reason"),
            triage_reasoning=str(values.get("triage_reasoning") or ""),
            draft_response=str(values.get("draft_response") or ""),
            final_response=str(values.get("final_response") or ""),
            human_decision=values.get("human_decision"),
            refund_receipt=values.get("refund_receipt"),
            interrupt_payload=interrupt_payload,
            node_trace=list(values.get("node_trace") or []),
            latency_ms=float(index_row.get("latency_ms", 0.0)),
            created_at=str(index_row["created_at"]),
            updated_at=str(index_row["updated_at"]),
        )

    def create_ticket(self, req: TicketCreateRequest) -> TicketDetailResponse:
        """Create a new ticket thread, run the LangGraph workflow, and index state."""
        thread_id = f"thr-{uuid4().hex[:10]}"
        ticket_id = req.ticket_id or f"TKT-{uuid4().hex[:8].upper()}"
        config = {"configurable": {"thread_id": thread_id}}

        initial_state: dict[str, Any] = {
            "ticket_id": ticket_id,
            "customer_message": req.customer_message,
        }
        if req.order_id:
            initial_state["order_id"] = req.order_id.strip().upper()

        t0 = time.perf_counter()
        result = self.graph.invoke(initial_state, config=config)
        latency_ms = round((time.perf_counter() - t0) * 1000, 1)

        interrupts = result.get("__interrupt__")
        interrupt_payload: dict[str, Any] | None = None
        if interrupts:
            status = "PENDING_APPROVAL"
            raw_val = getattr(interrupts[0], "value", interrupts[0])
            interrupt_payload = (
                raw_val if isinstance(raw_val, dict) else {"value": raw_val}
            )
        else:
            status = str(result.get("final_status") or "AUTO_RESOLVED")

        index_row = upsert_ticket_record(
            thread_id=thread_id,
            ticket_id=ticket_id,
            order_id=result.get("order_id"),
            customer_message=req.customer_message,
            category=result.get("category"),
            status=status,
            risk_level=result.get("risk_level"),
            refund_amount=int(result.get("refund_amount") or 0),
            risk_reasons=list(result.get("risk_reasons") or []),
            latency_ms=latency_ms,
            db_path=self.db_path,
            settings=self.settings,
        )

        return self._build_detail_response(
            thread_id=thread_id,
            index_row=index_row,
            values=result,
            interrupt_payload=interrupt_payload,
        )

    def get_ticket(self, thread_id: str) -> TicketDetailResponse:
        """Fetch full checkpoint + index state for one ticket thread."""
        index_row = get_ticket_record(
            thread_id, db_path=self.db_path, settings=self.settings
        )
        if index_row is None:
            raise TicketNotFoundError(f"Ticket thread '{thread_id}' not found.")

        config = {"configurable": {"thread_id": thread_id}}
        snapshot = self.graph.get_state(config)
        values = dict(snapshot.values or {})
        interrupt_payload = self._extract_interrupt_payload(snapshot)
        return self._build_detail_response(
            thread_id=thread_id,
            index_row=index_row,
            values=values,
            interrupt_payload=interrupt_payload,
        )

    def list_tickets(self, status: str | None = None) -> TicketListResponse:
        """List all tickets or filter by status (e.g., `PENDING_APPROVAL`)."""
        rows = list_ticket_records(
            status=status, db_path=self.db_path, settings=self.settings
        )
        summaries = [TicketSummary(**row) for row in rows]
        return TicketListResponse(count=len(summaries), tickets=summaries)

    def list_pending_tickets(self) -> TicketListResponse:
        """Return all tickets currently paused awaiting supervisor HITL decision."""
        return self.list_tickets(status="PENDING_APPROVAL")

    def submit_decision(
        self, thread_id: str, req: DecisionRequest
    ) -> TicketDetailResponse:
        """Resume a paused HITL ticket thread with the supervisor's decision."""
        index_row = get_ticket_record(
            thread_id, db_path=self.db_path, settings=self.settings
        )
        if index_row is None:
            raise TicketNotFoundError(f"Ticket thread '{thread_id}' not found.")

        config = {"configurable": {"thread_id": thread_id}}
        snapshot = self.graph.get_state(config)
        if index_row["status"] != "PENDING_APPROVAL" or not getattr(
            snapshot, "next", ()
        ):
            raise TicketNotPendingError(
                f"Ticket '{thread_id}' is not awaiting supervisor approval "
                f"(current status: {index_row['status']})."
            )

        t0 = time.perf_counter()
        result = self.graph.invoke(Command(resume=req.model_dump()), config=config)
        resume_ms = (time.perf_counter() - t0) * 1000
        total_latency_ms = round(float(index_row.get("latency_ms", 0.0)) + resume_ms, 1)

        final_status = str(result.get("final_status") or "AUTO_RESOLVED")
        updated_row = upsert_ticket_record(
            thread_id=thread_id,
            ticket_id=str(index_row["ticket_id"]),
            order_id=result.get("order_id"),
            customer_message=str(index_row["customer_message"]),
            category=result.get("category"),
            status=final_status,
            risk_level=result.get("risk_level"),
            refund_amount=int(result.get("refund_amount") or 0),
            risk_reasons=list(result.get("risk_reasons") or []),
            latency_ms=total_latency_ms,
            db_path=self.db_path,
            settings=self.settings,
        )

        return self._build_detail_response(
            thread_id=thread_id,
            index_row=updated_row,
            values=result,
            interrupt_payload=None,
        )

    def list_orders(self) -> list[dict[str, Any]]:
        """Return deterministic mock orders for inspection or simulator dropdowns."""
        return load_mock_orders(settings=self.settings)

    def list_refunds(self) -> list[dict[str, Any]]:
        """Return all executed refund receipts recorded in SQLite `refund_ledger`."""
        return list_refund_ledger(db_path=self.db_path, settings=self.settings)
