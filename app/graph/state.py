"""LangGraph state definition for the E-Commerce Support & Refund Agent."""

from __future__ import annotations

from typing import Any, TypedDict


class TicketState(TypedDict, total=False):
    """Shared state passed across all nodes in the support & refund graph."""

    ticket_id: str
    customer_message: str
    order_id: str | None
    order_data: dict[str, Any] | None
    retrieved_policy: str
    category: str
    claimed_refund_amount: int | None
    refund_amount: int
    risk_level: str
    risk_reasons: list[str]
    requires_hitl: bool
    policy_eligible: bool
    policy_decline_reason: str | None
    prompt_injection_detected: bool
    sensitive_complaint_detected: bool
    triage_reasoning: str
    draft_response: str
    human_decision: dict[str, Any] | None
    refund_receipt: dict[str, Any] | None
    final_response: str
    final_status: str
    node_trace: list[str]
