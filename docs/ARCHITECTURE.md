# System Architecture — E-Commerce Support & Refund HITL Agent

> Living technical reference updated after each build phase.

---

## 1. System Overview

This service automates e-commerce customer support triage (`FAQ`, `TRACKING`, `REFUND`) using **LangGraph** while enforcing a **risk-based Human-in-the-Loop (HITL) approval gate** before executing financial refunds.

### Planned LangGraph Execution Flow (Implemented in Phase 1)

```mermaid
flowchart LR
    START([Customer Ticket]) --> N1[classify_and_retrieve]
    N1 --> N2[action_planner]
    N2 --> GATE{hitl_gate}
    GATE -- "FAQ / TRACKING / Refund <= Rp50k & Low Risk" --> N4[execute_and_reply]
    GATE -- "Refund > Rp50k / Sensitive / Injection" --> PAUSE([interrupt: Supervisor Review])
    PAUSE -- "Command(resume=decision)" --> N4
    N4 --> END([Final Response & Audit])
```

---

## 2. Repository Structure

```text
ecommerce-refund-hitl-agent/
├── app/
│   ├── __init__.py
│   ├── config.py          # Typed settings & dual-provider LLM factory (Ollama / Gemini)
│   ├── data_loader.py     # Deterministic loaders for mock orders & return policy
│   └── graph/             # LangGraph State, Nodes, Tools, Workflow (Phase 1)
├── data/
│   ├── mock_orders.json   # 10 test orders covering boundaries, tracking, & edge cases
│   └── return_policy.md   # Structured return & escalation policy ([POLICY-01..06])
├── docs/
│   ├── ARCHITECTURE.md    # Technical design & phase decisions
│   └── LEARNING_LOG.md    # Engineering study notes per phase
├── notebooks/             # Quantitative evaluation & tuning notebooks (Phase 4)
├── ollama/
│   └── Modelfile          # Tuned local qwen3:4b configuration
├── tests/
│   └── test_config.py     # Deterministic unit tests (mocked / zero network)
├── .env.example
├── requirements.txt
└── README.md
```

---

## 3. Phase 0 Design Decisions

### A. Dual-Provider LLM Factory (`app/config.py`)
- Uses `pydantic-settings` to load typed environment configuration cleanly.
- Supports local GPU inference via **`ChatOllama` (`qwen3:4b`)** and cloud fallback via **`ChatGoogleGenerativeAI` (`gemini-2.5-flash`)** behind a single `get_llm()` factory.
- Disables Qwen3 chain-of-thought `<think>` overhead (`reasoning=False` when supported) for deterministic triage/structured-output nodes so latency stays low on 6GB VRAM GPUs.

### B. Deterministic Source-of-Truth Security Model
- Customer messages are treated strictly as **untrusted input**.
- Refund eligibility, order status, and `amount_idr` are resolved deterministically from `data/mock_orders.json` (never trusted from user text), preventing prompt injection attempts from altering the `Rp 50.000` auto-approve threshold.

---

## 4. Phase Roadmap

- [x] **Phase 0:** Repo bootstrap, Python 3.12 env, dual-provider LLM factory, Ollama Modelfile, & mock datasets
- [ ] **Phase 1:** LangGraph `TicketState`, 4 nodes, `interrupt()` + `Command(resume=...)`, `SqliteSaver`, & idempotency (`feat/langgraph-workflow`)
- [ ] **Phase 2:** FastAPI REST endpoints, SQLite pending-ticket index, & API tests (`feat/fastapi-endpoints`)
- [ ] **Phase 3:** Operational HITL Console UI at `/demo` (`feat/hitl-ops-console`)
- [ ] **Phase 4:** Jupyter evaluation notebook (18–20 scenarios, 0% HITL FNR target) (`feat/eval-notebook`)
- [ ] **Phase 5:** Portfolio README, demo recording guide, Dockerfile, & GitHub Actions CI (`docs/portfolio-packaging`)
