# System Architecture — E-Commerce Support & Refund HITL Agent

> Living technical reference updated after each build phase.

---

## 1. System Overview

This service automates e-commerce customer support triage (`FAQ`, `TRACKING`, `REFUND`) using **LangGraph** while enforcing a **risk-based Human-in-the-Loop (HITL) approval gate** before executing financial refunds.

### Compiled LangGraph Execution Flow (`get_mermaid_diagram()`)

```mermaid
graph TD;
	__start__([__start__])
	classify_and_retrieve(classify_and_retrieve)
	action_planner(action_planner)
	human_approval(human_approval)
	execute_and_reply(execute_and_reply)
	__end__([__end__])
	__start__ --> classify_and_retrieve;
	classify_and_retrieve --> action_planner;
	action_planner -.-> execute_and_reply;
	action_planner -.-> human_approval;
	human_approval --> execute_and_reply;
	execute_and_reply --> __end__;
```

---

## 2. Repository Structure

```text
ecommerce-refund-hitl-agent/
├── app/
│   ├── __init__.py
│   ├── config.py          # Typed settings & dual-provider LLM factory (Ollama / Gemini)
│   ├── data_loader.py     # Deterministic loaders for mock orders & return policy
│   ├── evaluation.py      # 18-scenario evaluation runner, metrics, & artifact writer
│   ├── main.py            # FastAPI application, lifespan, & REST endpoints
│   ├── schemas.py         # Pydantic v2 models (Triage, HITL Decision, REST DTOs)
│   ├── service.py         # SupportAgentService orchestrating graph & SQLite index
│   ├── store.py           # Companion SQLite ticket_index for queue/status queries
│   ├── static/            # Operational HITL Console UI (index.html, styles.css, app.js)
│   └── graph/
│       ├── state.py       # TicketState TypedDict definition
│       ├── tools.py       # Guardrails, deterministic risk evaluator, & SQLite refund ledger
│       ├── nodes.py       # 4 LangGraph nodes + hitl_gate conditional router
│       └── workflow.py    # StateGraph assembly, SqliteSaver checkpointer, & Mermaid export
├── data/
│   ├── eval_results.csv   # Saved per-scenario evaluation outputs
│   ├── eval_scenarios.json# 18 labeled evaluation scenarios across 6 categories
│   ├── eval_summary.json  # Summary KPI metrics JSON
│   ├── mock_orders.json   # 10 test orders covering boundaries, tracking, & edge cases
│   └── return_policy.md   # Structured return & escalation policy ([POLICY-01..06])
├── docs/
│   ├── assets/            # Demo GIF & screenshots directory (see DEMO_GUIDE.md)
│   ├── ARCHITECTURE.md    # Technical design & phase decisions
│   ├── DEMO_GUIDE.md      # 5-minute recording checklist for portfolio visuals
│   └── LEARNING_LOG.md    # Engineering study notes per phase
├── notebooks/
│   └── eval_support_agent.ipynb  # Executed quantitative evaluation & tuning notebook
├── ollama/
│   └── Modelfile          # Tuned local qwen3:4b configuration
├── tests/
│   ├── test_api.py        # FastAPI integration tests (404/409/422, HITL, persistence)
│   ├── test_config.py     # Config, LLM factory, & dataset unit tests
│   ├── test_evaluation.py # Evaluation runner & metrics unit tests
│   └── test_workflow.py   # LangGraph HITL, defense-in-depth, idempotency, & restart tests
├── .github/workflows/ci.yml  # GitHub Actions CI (pytest + topology sanity check)
├── .dockerignore
├── .env.example
├── Dockerfile
├── pyproject.toml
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

## 4. Phase 1 Design Decisions (LangGraph HITL Core)

### A. `TicketState` Contract (`app/graph/state.py`)
| Field | Producer Node | Purpose |
|---|---|---|
| `ticket_id`, `customer_message` | Caller | Initial ticket identifier and untrusted customer message |
| `order_id`, `order_data`, `retrieved_policy` | `classify_and_retrieve` | Verified order record from JSON DB + relevant policy sections |
| `category`, `claimed_refund_amount` | `classify_and_retrieve` | Structured triage intent + regex-assisted amount extraction |
| `prompt_injection_detected`, `sensitive_complaint_detected` | `classify_and_retrieve` | Union of LLM classification + deterministic regex guardrails |
| `refund_amount`, `risk_level`, `risk_reasons`, `requires_hitl`, `policy_eligible`, `policy_decline_reason`, `draft_response` | `action_planner` | Deterministic risk & policy evaluation + drafted customer reply |
| `human_decision` | `human_approval` | Validated `HumanDecision` returned via `Command(resume=...)` |
| `refund_receipt`, `final_status`, `final_response`, `node_trace` | `execute_and_reply` | Idempotent refund ledger receipt, status, reply, and execution trace |

### B. Deterministic `hitl_gate` Matrix
`hitl_gate` routes to **`human_approval`** (triggering `interrupt()`) whenever ANY of these hold:
1. `prompt_injection_detected == True` (`HIGH` risk)
2. `sensitive_complaint_detected == True` (`HIGH` risk)
3. `category == "REFUND"` and `order_data is None` (`MEDIUM` risk — unverified order)
4. `category == "REFUND"` and `claimed_refund_amount != verified_amount` (`HIGH` risk)
5. `category == "REFUND"` and `policy_eligible` and `verified_amount > 50000` (`HIGH` risk)

Otherwise, `hitl_gate` routes directly to **`execute_and_reply`** (`AUTO_REFUNDED`, `POLICY_DECLINED`, or `AUTO_RESOLVED`).

### C. Defense-in-Depth & Idempotent Ledger
- Even if an LLM is misled by prompt injection (e.g., classifying an attack as `FAQ` with `is_prompt_injection=False`), deterministic heuristics + DB verification in `classify_and_retrieve` and `action_planner` force `category = "REFUND"`, `requires_hitl = True`, and preserve the true DB `amount_idr`.
- `execute_mock_refund()` stores every executed refund in SQLite table `refund_ledger` (`ticket_id UNIQUE`, `order_id UNIQUE`), returning an idempotent replay receipt instead of double-refunding on duplicate resumes.

---

## 5. Phase 2 Design Decisions (REST API & Persistence Layer)

### A. Layered Backend Separation
- **`app/main.py`:** HTTP routing, Swagger/OpenAPI schemas, `lifespan` resource cleanup, and HTTP error mapping (`404`, `409`, `422`).
- **`app/service.py` (`SupportAgentService`):** Coordinates LangGraph `invoke` / `get_state` / `Command(resume=...)` with latency timing and SQLite indexing.
- **`app/store.py` (`ticket_index`):** Companion SQLite table enabling fast queue queries (`GET /api/v1/tickets/pending`) that `SqliteSaver` alone does not index by status.

### B. REST API Specification
| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/health` | Service readiness & active LLM config |
| `POST` | `/api/v1/tickets` | Submit complaint and start graph (`201 Created`) |
| `GET` | `/api/v1/tickets` | List all tickets (optional `?status=` filter) |
| `GET` | `/api/v1/tickets/pending` | List paused tickets awaiting supervisor approval |
| `GET` | `/api/v1/tickets/{thread_id}` | Inspect full state, risk reasons, & interrupt payload |
| `POST` | `/api/v1/tickets/{thread_id}/decision` | Resume paused ticket (`approve` / `reject` / `adjust_amount` or `edit`) |
| `GET` | `/api/v1/orders` | List deterministic mock orders |
| `GET` | `/api/v1/refunds` | List executed refunds from `refund_ledger` |

---

## 6. Phase 3 Design Decisions (Operational HITL Console at `/demo`)

- **Same-Origin Serving:** FastAPI serves `app/static/index.html`, `styles.css`, and `app.js` directly from `/demo` and `/static` (with `/` redirecting to `/demo`), eliminating separate Node build pipelines or CORS friction.
- **Zero-Slop Operational UI:** Designed with neutral architectural surfaces (`#FAFAFA` / `#FFFFFF`), `1px` hairline borders, `Inter` + `JetBrains Mono` (`tabular-nums`), semantic Emerald/Amber/Crimson badges, and live wiring to `/health`, `/api/v1/orders`, `/api/v1/tickets`, `/api/v1/tickets/pending`, `/decision`, and `/api/v1/refunds`.
- **Live Graph Observability:** Displays the 4-node LangGraph execution trace (`completed`, `paused (interrupt)`, `bypassed`), DB order vs. customer claim mismatch highlights, risk triggers, and raw checkpoint JSON.

---

## 7. Phase 4 Design Decisions (Evaluation & Qwen3 Latency Tuning)

- **Grammar-Constrained Drafting (`DraftReplyOutput`):** Switching `action_planner` from free-text `llm.invoke()` (baseline mean `41,279.6 ms` across Phase 1/2 runs due to Qwen3 reasoning tokens) to `with_structured_output(DraftReplyOutput)` cut end-to-end average latency to **`10,452.5 ms`** (~`3.95x` speedup) on local RTX 3050 6GB (`qwen3:4b`).
- **18-Scenario Quantitative Evaluation (`notebooks/eval_support_agent.ipynb`):** Achieved **`100.0%` Intent Accuracy**, **`100.0%` HITL Recall**, **`0.0%` HITL False Negative Rate** (`0` missed high-risk/injection tickets), and **`100.0%` End-to-End Status Exact Match**.

---

## 8. Phase Roadmap

- [x] **Phase 0:** Repo bootstrap, Python 3.12 env, dual-provider LLM factory, Ollama Modelfile, & mock datasets
- [x] **Phase 1:** LangGraph `TicketState`, 4 nodes, `interrupt()` + `Command(resume=...)`, `SqliteSaver`, & idempotency (`feat/langgraph-workflow`)
- [x] **Phase 2:** FastAPI REST endpoints, SQLite pending-ticket index, & API tests (`feat/fastapi-endpoints`)
- [x] **Phase 3:** Operational HITL Console UI at `/demo` (`feat/hitl-ops-console`)
- [x] **Phase 4:** Jupyter evaluation notebook (18 scenarios, 0.0% HITL FNR, ~3.95x latency tuning) (`feat/eval-notebook`)
- [x] **Phase 5:** Portfolio README, demo recording guide, Dockerfile, & GitHub Actions CI (`docs/portfolio-packaging`)
