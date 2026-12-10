"""Phase 0 tests for configuration, LLM factory validation, and mock datasets."""

from __future__ import annotations

import pytest
from langchain_ollama import ChatOllama

from app.config import Settings, get_llm, strip_thinking_text
from app.data_loader import find_order_by_id, load_mock_orders, load_return_policy


def test_settings_defaults() -> None:
    cfg = Settings(_env_file=None)
    assert cfg.llm_provider == "ollama"
    assert cfg.ollama_model == "qwen3:4b"
    assert cfg.refund_auto_approve_threshold == 50000
    assert cfg.mock_orders_path.exists()
    assert cfg.return_policy_path.exists()


def test_get_llm_ollama_instantiation() -> None:
    cfg = Settings(_env_file=None, llm_provider="ollama")
    llm = get_llm(settings=cfg)
    assert isinstance(llm, ChatOllama)
    assert llm.model == "qwen3:4b"
    assert llm.temperature == 0.0


def test_get_llm_gemini_requires_api_key() -> None:
    cfg = Settings(_env_file=None, llm_provider="gemini", google_api_key="")
    with pytest.raises(ValueError, match="GOOGLE_API_KEY"):
        get_llm(settings=cfg)


def test_mock_orders_dataset_coverage() -> None:
    orders = load_mock_orders()
    assert len(orders) == 10

    required_keys = {
        "order_id",
        "customer_name",
        "item_name",
        "category",
        "amount_idr",
        "status",
        "order_date",
        "delivered_date",
        "tracking_number",
        "courier",
        "is_refundable_category",
    }
    for order in orders:
        assert required_keys.issubset(order.keys())

    # Boundary & scenario coverage checks
    assert find_order_by_id("ord-1001")["amount_idr"] == 35000
    assert find_order_by_id("ORD-1003")["amount_idr"] == 50000
    assert find_order_by_id("ORD-1004")["amount_idr"] == 55000
    assert find_order_by_id("ORD-1006")["amount_idr"] == 1450000
    assert find_order_by_id("ORD-1007")["status"] == "IN_TRANSIT"
    assert find_order_by_id("ORD-1010")["status"] == "REFUNDED"
    assert find_order_by_id("ORD-9999") is None


def test_return_policy_sections_present() -> None:
    policy = load_return_policy()
    assert "[POLICY-01]" in policy
    assert "[POLICY-02]" in policy
    assert "[POLICY-03]" in policy
    assert "[POLICY-06]" in policy
    assert "50000" in policy or "50.000" in policy


def test_strip_thinking_text() -> None:
    assert strip_thinking_text("<think>internal</think>\n\nREADY") == "READY"
    assert strip_thinking_text("internal reasoning\n</think>\n\nHello!") == "Hello!"
    assert strip_thinking_text("  Plain response  ") == "Plain response"

