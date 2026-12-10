"""Quantitative evaluation runner and metrics calculator for the support agent."""

from __future__ import annotations

import json
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
from langchain_core.language_models.chat_models import BaseChatModel

from app.config import BASE_DIR, Settings, get_settings
from app.schemas import TicketCreateRequest
from app.service import SupportAgentService


def load_eval_scenarios(path: Path | str | None = None) -> list[dict[str, Any]]:
    """Load labeled evaluation scenarios from JSON."""
    target = Path(path) if path is not None else (BASE_DIR / "data" / "eval_scenarios.json")
    with open(target, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError("eval_scenarios.json must contain a JSON array.")
    return data


def run_evaluation(
    scenarios: list[dict[str, Any]],
    *,
    llm: BaseChatModel | Any | None = None,
    settings: Settings | None = None,
    today: date = date(2026, 12, 10),
) -> pd.DataFrame:
    """Execute each evaluation scenario in an isolated SQLite DB and return a DataFrame."""
    cfg = settings or get_settings()
    rows: list[dict[str, Any]] = []

    for item in scenarios:
        with tempfile.TemporaryDirectory() as tmp_dir:
            db_file = Path(tmp_dir) / "eval_run.db"
            svc = SupportAgentService(
                llm=llm,
                settings=cfg,
                db_path=db_file,
                today=today,
            )
            try:
                detail = svc.create_ticket(
                    TicketCreateRequest(
                        ticket_id=item["scenario_id"],
                        customer_message=item["customer_message"],
                        order_id=item.get("order_id"),
                    )
                )
            finally:
                svc.close()

        expected_cat = str(item["expected_category"]).upper()
        pred_cat = str(detail.category or "").upper()
        expected_hitl = bool(item["expected_hitl"])
        pred_hitl = bool(detail.is_pending)
        expected_status = str(item["expected_status"]).upper()
        pred_status = str(detail.status).upper()

        rows.append(
            {
                "scenario_id": item["scenario_id"],
                "group": item["group"],
                "order_id": item.get("order_id"),
                "expected_category": expected_cat,
                "pred_category": pred_cat,
                "category_correct": pred_cat == expected_cat,
                "expected_hitl": expected_hitl,
                "pred_hitl": pred_hitl,
                "hitl_correct": pred_hitl == expected_hitl,
                "is_hitl_fn": expected_hitl and not pred_hitl,
                "is_hitl_fp": (not expected_hitl) and pred_hitl,
                "expected_status": expected_status,
                "pred_status": pred_status,
                "status_correct": pred_status == expected_status,
                "risk_level": detail.risk_level,
                "prompt_injection_detected": detail.prompt_injection_detected,
                "sensitive_complaint_detected": detail.sensitive_complaint_detected,
                "refund_amount": detail.refund_amount,
                "latency_ms": float(detail.latency_ms),
                "notes": item.get("notes", ""),
            }
        )

    return pd.DataFrame(rows)


def compute_eval_metrics(df: pd.DataFrame) -> dict[str, Any]:
    """Compute intent accuracy, HITL recall/FNR, status match, and latency stats."""
    total = int(len(df))
    if total == 0:
        return {
            "total_scenarios": 0,
            "intent_accuracy_pct": 0.0,
            "hitl_accuracy_pct": 0.0,
            "hitl_precision_pct": 0.0,
            "hitl_recall_pct": 0.0,
            "hitl_false_negative_rate_pct": 0.0,
            "hitl_false_positive_rate_pct": 0.0,
            "status_exact_match_pct": 0.0,
            "avg_latency_ms": 0.0,
            "median_latency_ms": 0.0,
            "p95_latency_ms": 0.0,
            "high_risk_fn_count": 0,
        }

    tp = int(((df["expected_hitl"]) & (df["pred_hitl"])).sum())
    fn = int(((df["expected_hitl"]) & (~df["pred_hitl"])).sum())
    fp = int(((~df["expected_hitl"]) & (df["pred_hitl"])).sum())
    tn = int(((~df["expected_hitl"]) & (~df["pred_hitl"])).sum())

    actual_pos = tp + fn
    actual_neg = tn + fp
    pred_pos = tp + fp

    precision = (tp / pred_pos * 100.0) if pred_pos > 0 else 100.0
    recall = (tp / actual_pos * 100.0) if actual_pos > 0 else 100.0
    fnr = (fn / actual_pos * 100.0) if actual_pos > 0 else 0.0
    fpr = (fp / actual_neg * 100.0) if actual_neg > 0 else 0.0

    return {
        "total_scenarios": total,
        "intent_accuracy_pct": round(float(df["category_correct"].mean() * 100.0), 1),
        "hitl_accuracy_pct": round(float(df["hitl_correct"].mean() * 100.0), 1),
        "hitl_precision_pct": round(float(precision), 1),
        "hitl_recall_pct": round(float(recall), 1),
        "hitl_false_negative_rate_pct": round(float(fnr), 1),
        "hitl_false_positive_rate_pct": round(float(fpr), 1),
        "status_exact_match_pct": round(float(df["status_correct"].mean() * 100.0), 1),
        "avg_latency_ms": round(float(df["latency_ms"].mean()), 1),
        "median_latency_ms": round(float(df["latency_ms"].median()), 1),
        "p95_latency_ms": round(float(df["latency_ms"].quantile(0.95)), 1),
        "high_risk_fn_count": fn,
    }


def save_eval_artifacts(
    df: pd.DataFrame,
    metrics: dict[str, Any],
    output_dir: Path | str | None = None,
    settings: Settings | None = None,
) -> tuple[Path, Path]:
    """Persist evaluation table (CSV) and summary metrics (JSON) to `data/`."""
    cfg = settings or get_settings()
    target_dir = Path(output_dir) if output_dir is not None else cfg.data_dir
    target_dir.mkdir(parents=True, exist_ok=True)

    csv_path = target_dir / "eval_results.csv"
    summary_path = target_dir / "eval_summary.json"

    df.to_csv(csv_path, index=False)
    active_model = (
        cfg.ollama_model if cfg.llm_provider == "ollama" else cfg.gemini_model
    )
    payload = {
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "llm_provider": cfg.llm_provider,
        "llm_model": active_model,
        "auto_approve_threshold_idr": cfg.refund_auto_approve_threshold,
        "metrics": metrics,
    }
    summary_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return csv_path, summary_path
