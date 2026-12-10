"""Dataset loaders for mock orders and return policy documents."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from app.config import Settings, get_settings


@lru_cache
def _load_orders_cached(path_str: str) -> list[dict[str, Any]]:
    with open(path_str, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError("mock_orders.json must contain a JSON array of orders.")
    return data


def load_mock_orders(settings: Settings | None = None) -> list[dict[str, Any]]:
    """Load the mock order catalog from JSON."""
    cfg = settings or get_settings()
    return _load_orders_cached(str(cfg.mock_orders_path))


def find_order_by_id(
    order_id: str, settings: Settings | None = None
) -> dict[str, Any] | None:
    """Perform an exact case-insensitive lookup of an order in mock_orders.json."""
    normalized = order_id.strip().upper()
    for order in load_mock_orders(settings=settings):
        if str(order.get("order_id", "")).upper() == normalized:
            return dict(order)
    return None


@lru_cache
def _load_policy_cached(path_str: str) -> str:
    with open(path_str, "r", encoding="utf-8") as f:
        return f.read()


def load_return_policy(settings: Settings | None = None) -> str:
    """Load the markdown return policy document."""
    cfg = settings or get_settings()
    return _load_policy_cached(str(cfg.return_policy_path))
