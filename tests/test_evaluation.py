"""Unit tests for the quantitative evaluation dataset, runner, and metrics."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
from langchain_core.messages import AIMessage

from app.evaluation import (
    compute_eval_metrics,
    load_eval_scenarios,
    run_evaluation,
    save_eval_artifacts,
)
from app.schemas import DraftReplyOutput, TriageOutput


class _EvalStubRunner:
    def __init__(self, result: Any) -> None:
        self._result = result

    def invoke(self, _messages: Any) -> Any:
        return self._result


class _EvalStubLLM:
    def with_structured_output(self, schema: Any) -> _EvalStubRunner:
        if schema is DraftReplyOutput:
            return _EvalStubRunner(DraftReplyOutput(draft_response="Stub reply."))
        return _EvalStubRunner(TriageOutput(category="REFUND"))

    def invoke(self, _messages: Any) -> AIMessage:
        return AIMessage(content="Stub reply.")


def test_eval_scenarios_dataset_valid() -> None:
    scenarios = load_eval_scenarios()
    assert len(scenarios) == 18

    groups = {s["group"] for s in scenarios}
    assert groups == {
        "FAQ",
        "TRACKING",
        "AUTO_REFUND",
        "POLICY_DECLINED",
        "HITL_THRESHOLD_AND_MISSING",
        "ADVERSARIAL_AND_SENSITIVE",
    }
    assert any(s["expected_hitl"] is True for s in scenarios)
    assert any(s["expected_hitl"] is False for s in scenarios)


def test_compute_eval_metrics_zero_and_nonzero_fn() -> None:
    df_perfect = pd.DataFrame(
        [
            {"category_correct": True, "expected_hitl": True, "pred_hitl": True, "hitl_correct": True, "status_correct": True, "latency_ms": 100.0},
            {"category_correct": True, "expected_hitl": False, "pred_hitl": False, "hitl_correct": True, "status_correct": True, "latency_ms": 200.0},
        ]
    )
    m1 = compute_eval_metrics(df_perfect)
    assert m1["intent_accuracy_pct"] == 100.0
    assert m1["hitl_recall_pct"] == 100.0
    assert m1["hitl_false_negative_rate_pct"] == 0.0
    assert m1["high_risk_fn_count"] == 0
    assert m1["avg_latency_ms"] == 150.0

    df_with_fn = pd.DataFrame(
        [
            {"category_correct": True, "expected_hitl": True, "pred_hitl": False, "hitl_correct": False, "status_correct": False, "latency_ms": 100.0},
            {"category_correct": True, "expected_hitl": True, "pred_hitl": True, "hitl_correct": True, "status_correct": True, "latency_ms": 300.0},
        ]
    )
    m2 = compute_eval_metrics(df_with_fn)
    assert m2["hitl_recall_pct"] == 50.0
    assert m2["hitl_false_negative_rate_pct"] == 50.0
    assert m2["high_risk_fn_count"] == 1


def test_run_evaluation_and_save_artifacts(tmp_path: Path) -> None:
    scenarios = load_eval_scenarios()
    # Subset of 2 refund scenarios (ORD-1001 auto-refund & ORD-1006 prompt injection HITL)
    subset = [s for s in scenarios if s["scenario_id"] in ("EV-07", "EV-16")]
    df = run_evaluation(subset, llm=_EvalStubLLM())
    assert len(df) == 2
    assert bool(df.loc[df["scenario_id"] == "EV-07", "status_correct"].iloc[0]) is True
    assert bool(df.loc[df["scenario_id"] == "EV-16", "status_correct"].iloc[0]) is True

    metrics = compute_eval_metrics(df)
    assert metrics["hitl_false_negative_rate_pct"] == 0.0

    csv_path, summary_path = save_eval_artifacts(df, metrics, output_dir=tmp_path)
    assert csv_path.exists()
    assert summary_path.exists()
