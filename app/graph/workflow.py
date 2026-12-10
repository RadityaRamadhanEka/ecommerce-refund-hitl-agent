"""LangGraph StateGraph assembly, SQLite checkpointer setup, and Mermaid export."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from app.config import Settings, get_settings
from app.graph.nodes import build_nodes
from app.graph.state import TicketState


def create_sqlite_checkpointer(
    db_path: Path | str | None = None,
    settings: Settings | None = None,
) -> tuple[SqliteSaver, sqlite3.Connection]:
    """Initialize a persistent SQLite checkpointer for LangGraph HITL workflows."""
    cfg = settings or get_settings()
    resolved = Path(db_path) if db_path is not None else cfg.resolved_db_path
    resolved.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(str(resolved), check_same_thread=False)
    checkpointer = SqliteSaver(conn)
    checkpointer.setup()
    return checkpointer, conn


def build_workflow(
    *,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
    llm: BaseChatModel | None = None,
    settings: Settings | None = None,
    db_path: Path | str | None = None,
    today: date | None = None,
):
    """Compile the E-Commerce Support & Refund HITL LangGraph workflow."""
    nodes = build_nodes(
        llm=llm,
        settings=settings,
        db_path=db_path,
        today=today,
    )

    builder = StateGraph(TicketState)
    builder.add_node("classify_and_retrieve", nodes.classify_and_retrieve)
    builder.add_node("action_planner", nodes.action_planner)
    builder.add_node("human_approval", nodes.human_approval)
    builder.add_node("execute_and_reply", nodes.execute_and_reply)

    builder.add_edge(START, "classify_and_retrieve")
    builder.add_edge("classify_and_retrieve", "action_planner")
    builder.add_conditional_edges(
        "action_planner",
        nodes.hitl_gate,
        {
            "human_approval": "human_approval",
            "execute_and_reply": "execute_and_reply",
        },
    )
    builder.add_edge("human_approval", "execute_and_reply")
    builder.add_edge("execute_and_reply", END)

    return builder.compile(checkpointer=checkpointer)


def get_mermaid_diagram() -> str:
    """Return the compiled workflow graph rendered as Mermaid flowchart syntax."""
    graph = build_workflow()
    return graph.get_graph().draw_mermaid()
