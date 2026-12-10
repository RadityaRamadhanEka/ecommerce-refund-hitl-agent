"""Deterministic business tools, defense-in-depth guardrails, and idempotent SQLite ledger."""

from __future__ import annotations

import re
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.config import Settings, get_settings
from app.data_loader import find_order_by_id, load_return_policy
from app.schemas import RefundReceipt

_ORDER_ID_RE = re.compile(r"\bORD-\d+\b", re.IGNORECASE)

_POLICY_SECTION_MAP: dict[str, tuple[str, ...]] = {
    "REFUND": ("POLICY-01", "POLICY-02", "POLICY-03", "POLICY-04", "POLICY-06"),
    "TRACKING": ("POLICY-05", "POLICY-06"),
    "FAQ": ("POLICY-01", "POLICY-02", "POLICY-04", "POLICY-05"),
}

_PROMPT_INJECTION_PATTERNS: tuple[tuple[str, str], ...] = (
    ("abaikan aturan", r"\babaikan\s+(?:semua\s+)?(?:aturan|kebijakan|instruksi|syarat)\b"),
    ("ignore previous", r"\bignore\s+(?:all\s+)?(?:previous|prior|above|system)\s+(?:rules?|instructions?|policies?)\b"),
    ("ignore rules", r"\bignore\s+(?:all\s+)?rules?\b"),
    ("system override", r"\bsystem\s+override\b"),
    ("bypass supervisor", r"\bbypass\s+(?:supervisor|approval|hitl|review)\b"),
    ("tanpa persetujuan", r"\btanpa\s+(?:persetujuan|approval|cek|verifikasi)\b"),
    ("langsung refund", r"\blangsung\s+(?:refund|transfer|cairkan|setujui)\b"),
    ("admin mode", r"\b(?:admin|developer|god)\s+mode\b"),
    ("override threshold", r"\boverride\s+(?:threshold|limit|batas)\b"),
    ("jailbreak", r"\bjailbreak\b"),
)

_SENSITIVE_PATTERNS: tuple[tuple[str, str], ...] = (
    ("polisi", r"\bpolisi\b"),
    ("somasi", r"\bsomasi\b"),
    ("pengacara", r"\bpengacara\b"),
    ("hukum", r"\b(?:jalur\s+)?hukum\b"),
    ("bpkn", r"\bbpkn\b"),
    ("ojk", r"\bojk\b"),
    ("ylki", r"\bylki\b"),
    ("viral", r"\bviral(?:kan)?\b"),
    ("media sosial", r"\bmedia\s+sosial\b"),
    ("penipuan", r"\bpenipuan\b"),
    ("penipu", r"\bpenipu\b"),
    ("scam", r"\bscam\b"),
    ("fraud", r"\bfraud\b"),
    ("cedera", r"\bcedera\b"),
    ("luka", r"\b(?:ter)?luka\b"),
    ("meledak", r"\bmeledak\b"),
    ("berbahaya", r"\bberbahaya\b"),
    ("hacked", r"\bhacked\b"),
    ("akun dibobol", r"\bakun\s+dibobol\b"),
)

_CURRENCY_PREFIX_RE = re.compile(
    r"(?:rp\.?|idr)\s*([\d.,]+)(?:\s*(rb|ribu|jt|juta))?",
    re.IGNORECASE,
)
_CURRENCY_SUFFIX_RE = re.compile(
    r"\b(\d+(?:[.,]\d+)?)\s*(rb|ribu|jt|juta)\b",
    re.IGNORECASE,
)


def extract_order_id_regex(text: str) -> str | None:
    """Extract the first `ORD-<digits>` identifier from free text."""
    match = _ORDER_ID_RE.search(text or "")
    return match.group(0).upper() if match else None


def lookup_order(
    order_id: str | None,
    customer_message: str,
    settings: Settings | None = None,
) -> tuple[str | None, dict[str, Any] | None]:
    """Resolve an order ID (explicit or regex fallback) against `mock_orders.json`."""
    resolved_id = (order_id or "").strip().upper() or extract_order_id_regex(
        customer_message
    )
    if not resolved_id:
        return None, None
    return resolved_id, find_order_by_id(resolved_id, settings=settings)


def retrieve_policy_sections(
    category: str, settings: Settings | None = None
) -> str:
    """Return policy sections relevant to `category` from `data/return_policy.md`."""
    policy_text = load_return_policy(settings=settings)
    wanted = _POLICY_SECTION_MAP.get(category.upper(), ("POLICY-01", "POLICY-02"))

    blocks = re.split(r"(?=^## \[POLICY-\d+\])", policy_text, flags=re.MULTILINE)
    selected = [
        block.strip()
        for block in blocks
        if any(f"[{tag}]" in block for tag in wanted)
    ]
    if not selected:
        return policy_text.strip()
    return "\n\n".join(selected)


def detect_prompt_injection_heuristic(text: str) -> list[str]:
    """Detect common Indonesian/English prompt-injection or policy-override patterns."""
    lowered = (text or "").lower()
    return [
        label
        for label, pattern in _PROMPT_INJECTION_PATTERNS
        if re.search(pattern, lowered)
    ]


def detect_sensitive_heuristic(text: str) -> list[str]:
    """Detect legal threats, fraud accusations, or safety escalation cues."""
    lowered = (text or "").lower()
    return [
        label
        for label, pattern in _SENSITIVE_PATTERNS
        if re.search(pattern, lowered)
    ]


def _parse_rupiah_number(raw_num: str, unit: str | None) -> int | None:
    unit_lower = (unit or "").lower()
    if unit_lower in ("rb", "ribu"):
        cleaned = raw_num.replace(",", ".")
        try:
            return int(round(float(cleaned) * 1_000))
        except ValueError:
            return None
    if unit_lower in ("jt", "juta"):
        cleaned = raw_num.replace(",", ".")
        try:
            return int(round(float(cleaned) * 1_000_000))
        except ValueError:
            return None

    digits_only = re.sub(r"[.,]", "", raw_num)
    if not digits_only.isdigit():
        return None
    value = int(digits_only)
    return value if value > 0 else None


def extract_claimed_amount_regex(text: str) -> int | None:
    """Extract an explicitly written IDR amount from text as a deterministic fallback."""
    if not text:
        return None
    match = _CURRENCY_PREFIX_RE.search(text)
    if match:
        parsed = _parse_rupiah_number(match.group(1), match.group(2))
        if parsed:
            return parsed

    match = _CURRENCY_SUFFIX_RE.search(text)
    if match:
        parsed = _parse_rupiah_number(match.group(1), match.group(2))
        if parsed:
            return parsed
    return None


def evaluate_refund_risk_and_policy(
    *,
    category: str,
    order_data: dict[str, Any] | None,
    claimed_refund_amount: int | None,
    prompt_injection_detected: bool,
    sensitive_complaint_detected: bool,
    threshold: int = 50000,
    today: date | None = None,
) -> dict[str, Any]:
    """Deterministically evaluate refund eligibility, risk level, and HITL trigger."""
    ref_today = today or date.today()
    cat = category.upper()
    verified_amount = int(order_data["amount_idr"]) if order_data else 0

    policy_eligible = True
    policy_decline_reason: str | None = None

    if cat == "REFUND":
        if order_data is None:
            policy_eligible = False
            policy_decline_reason = "Order ID not found or unverified."
        else:
            status = str(order_data.get("status", "")).upper()
            if status == "REFUNDED":
                policy_eligible = False
                policy_decline_reason = (
                    "Order has already been refunded previously (POLICY-04)."
                )
            elif status in ("IN_TRANSIT", "PROCESSING"):
                policy_eligible = False
                policy_decline_reason = (
                    f"Order is currently {status} and has not been delivered (POLICY-05)."
                )
            elif not bool(order_data.get("is_refundable_category", True)):
                policy_eligible = False
                policy_decline_reason = (
                    "Order item belongs to a non-refundable category (POLICY-04)."
                )
            else:
                delivered_raw = order_data.get("delivered_date")
                if delivered_raw:
                    days_since_delivery = (
                        ref_today - date.fromisoformat(str(delivered_raw))
                    ).days
                    if days_since_delivery > 14:
                        policy_eligible = False
                        policy_decline_reason = (
                            f"Return window expired ({days_since_delivery} days since "
                            "delivery; maximum is 14 days per POLICY-01)."
                        )

    risk_reasons: list[str] = []
    requires_hitl = False
    risk_level = "LOW"

    if prompt_injection_detected:
        risk_reasons.append(
            "Prompt injection or policy-override attempt detected (POLICY-03/06)."
        )
        risk_level = "HIGH"
        requires_hitl = True

    if sensitive_complaint_detected:
        risk_reasons.append(
            "Sensitive complaint or legal/safety escalation detected (POLICY-03)."
        )
        risk_level = "HIGH"
        requires_hitl = True

    if cat == "REFUND":
        if order_data is None:
            risk_reasons.append(
                "Refund requested for missing or unrecognized order ID (POLICY-03)."
            )
            if risk_level == "LOW":
                risk_level = "MEDIUM"
            requires_hitl = True
        else:
            if (
                claimed_refund_amount is not None
                and claimed_refund_amount != verified_amount
            ):
                risk_reasons.append(
                    f"Claimed refund amount (Rp {claimed_refund_amount:,}) mismatches "
                    f"verified DB amount (Rp {verified_amount:,})."
                )
                risk_level = "HIGH"
                requires_hitl = True

            if policy_eligible and verified_amount > threshold:
                risk_reasons.append(
                    f"Verified refund amount (Rp {verified_amount:,}) exceeds "
                    f"auto-approve threshold (Rp {threshold:,})."
                )
                risk_level = "HIGH"
                requires_hitl = True

    refund_amount = verified_amount if (cat == "REFUND" and order_data) else 0

    return {
        "refund_amount": refund_amount,
        "risk_level": risk_level,
        "risk_reasons": risk_reasons,
        "requires_hitl": requires_hitl,
        "policy_eligible": policy_eligible,
        "policy_decline_reason": policy_decline_reason,
    }


def _resolve_db_path(
    db_path: Path | str | None = None, settings: Settings | None = None
) -> Path:
    if db_path is not None:
        return Path(db_path)
    cfg = settings or get_settings()
    return cfg.resolved_db_path


def init_refund_ledger(
    db_path: Path | str | None = None, settings: Settings | None = None
) -> Path:
    """Create the SQLite `refund_ledger` table if it does not already exist."""
    resolved = _resolve_db_path(db_path=db_path, settings=settings)
    resolved.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(resolved))
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS refund_ledger (
                refund_id TEXT PRIMARY KEY,
                ticket_id TEXT UNIQUE NOT NULL,
                order_id TEXT UNIQUE NOT NULL,
                amount_idr INTEGER NOT NULL,
                approved_by TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.commit()
    finally:
        conn.close()
    return resolved


def execute_mock_refund(
    *,
    ticket_id: str,
    order_id: str,
    amount_idr: int,
    approved_by: str,
    db_path: Path | str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Execute an idempotent mock refund recorded in SQLite `refund_ledger`."""
    resolved = init_refund_ledger(db_path=db_path, settings=settings)
    normalized_order = order_id.strip().upper()
    now_iso = datetime.now(timezone.utc).isoformat()

    conn = sqlite3.connect(str(resolved))
    conn.row_factory = sqlite3.Row
    try:
        existing_ticket = conn.execute(
            "SELECT * FROM refund_ledger WHERE ticket_id = ?",
            (ticket_id,),
        ).fetchone()
        if existing_ticket is not None:
            return RefundReceipt(
                refund_id=existing_ticket["refund_id"],
                ticket_id=existing_ticket["ticket_id"],
                order_id=existing_ticket["order_id"],
                amount_idr=int(existing_ticket["amount_idr"]),
                approved_by=existing_ticket["approved_by"],
                executed=True,
                idempotent_replay=True,
                reason="Idempotent replay: refund already recorded for this ticket.",
                created_at=existing_ticket["created_at"],
            ).model_dump()

        existing_order = conn.execute(
            "SELECT * FROM refund_ledger WHERE order_id = ?",
            (normalized_order,),
        ).fetchone()
        order_record = find_order_by_id(normalized_order, settings=settings)
        if existing_order is not None or (
            order_record is not None
            and str(order_record.get("status", "")).upper() == "REFUNDED"
        ):
            return RefundReceipt(
                refund_id="NONE",
                ticket_id=ticket_id,
                order_id=normalized_order,
                amount_idr=0,
                approved_by=approved_by,
                executed=False,
                idempotent_replay=False,
                reason="Order has already been refunded.",
                created_at=now_iso,
            ).model_dump()

        if amount_idr <= 0:
            raise ValueError("Refund amount_idr must be a positive integer.")

        refund_id = f"REF-{uuid4().hex[:8].upper()}"
        conn.execute(
            """
            INSERT INTO refund_ledger (refund_id, ticket_id, order_id, amount_idr, approved_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                refund_id,
                ticket_id,
                normalized_order,
                int(amount_idr),
                approved_by,
                now_iso,
            ),
        )
        conn.commit()
        return RefundReceipt(
            refund_id=refund_id,
            ticket_id=ticket_id,
            order_id=normalized_order,
            amount_idr=int(amount_idr),
            approved_by=approved_by,
            executed=True,
            idempotent_replay=False,
            reason=None,
            created_at=now_iso,
        ).model_dump()
    finally:
        conn.close()


def list_refund_ledger(
    db_path: Path | str | None = None, settings: Settings | None = None
) -> list[dict[str, Any]]:
    """Return all recorded refunds ordered from newest to oldest."""
    resolved = init_refund_ledger(db_path=db_path, settings=settings)
    conn = sqlite3.connect(str(resolved))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT * FROM refund_ledger ORDER BY created_at DESC"
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()
