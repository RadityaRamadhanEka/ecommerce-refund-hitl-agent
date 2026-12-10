# E-Commerce Support & Refund Approval HITL Agent

![Python 3.12](https://img.shields.io/badge/Python-3.12-18181B?style=flat-square)
![LangGraph](https://img.shields.io/badge/LangGraph-StateGraph%20%2B%20HITL-18181B?style=flat-square)
![FastAPI](https://img.shields.io/badge/FastAPI-REST%20API-047857?style=flat-square)
![Pytest](https://img.shields.io/badge/Tests-25%20Passing-047857?style=flat-square)
![HITL FNR](https://img.shields.io/badge/HITL%20False%20Negative%20Rate-0.0%25-047857?style=flat-square)

A production-oriented **LangGraph** customer support and refund approval agent featuring **risk-based Human-in-the-Loop (HITL)** gating (`interrupt()` + `Command(resume=...)`), **Defense-in-Depth** anti-prompt-injection guardrails, persistent **SQLite** checkpointing, a **FastAPI** service layer, an **Operational HITL Console** (`/demo`), and quantitative evaluation across 18 labeled scenarios.

---

## Problem & Engineering Motivation

Standard customer-support chatbots work well for FAQs, but letting an LLM execute financial refunds autonomously creates unacceptable risk from prompt injection, hallucinated order amounts, or policy-window violations.

This system separates **AI triage & response drafting** from **deterministic financial policy enforcement** and enforces a mandatory supervisor approval gate (`interrupt()`) whenever risk triggers fire.

---

## LangGraph Architecture

```mermaid
graph TD;
    __start__([__start__]) --> classify_and_retrieve;
    classify_and_retrieve --> action_planner;
    action_planner -. "FAQ / TRACKING / Refund <= Rp 50.000 & Low Risk" .-> execute_and_reply;
    action_planner -. "Refund > Rp 50.000 / Missing Order / Mismatch / Sensitive / Injection" .-> human_approval;
    human_approval -- "Command(resume=approve | reject | adjust_amount)" --> execute_and_reply;
    execute_and_reply --> __end__([__end__]);
```

### Key Architectural Highlights

1. **Modern LangGraph HITL (`interrupt()` + `Command(resume=...)`):**
   Paused tickets suspend cleanly inside `human_approval` and persist across server restarts via **`SqliteSaver`**, paired with a companion SQLite `ticket_index` table powering fast queue lookups (`GET /api/v1/tickets/pending`).
2. **Defense-in-Depth Against Prompt Injection:**
   Customer text is treated strictly as untrusted input. Even if a small local LLM is misled into classifying an adversarial prompt as `FAQ`, deterministic regex guardrails and exact database lookup (`data/mock_orders.json`) force `REFUND` routing, preserve the verified `amount_idr`, and escalate to `human_approval`.
3. **Idempotent Financial Ledger (`refund_ledger`):**
   Duplicate resume calls or already-refunded orders (`ORD-1010`) are blocked at the SQLite ledger layer (`UNIQUE(ticket_id)`, `UNIQUE(order_id)`).
4. **Dual LLM Provider & Local GPU Latency Tuning:**
   Switch seamlessly between **local Ollama (`qwen3:4b`)** and **Google Gemini API (`gemini-2.5-flash`)** in `.env`. Replacing free-text `qwen3:4b` drafting with grammar-constrained `with_structured_output(DraftReplyOutput)` reduced end-to-end average latency from **`41.3s`** to **`10.45s`** (`~3.95x` speedup on an RTX 3050 6GB GPU).
5. **Operational HITL Console (`/demo`):**
   Zero-build-step engineering console served directly by FastAPI, displaying live 4-node execution traces, verified DB vs. claimed amount mismatch highlights, and supervisor actions (`Approve`, `Adjust Amount`, `Reject`).

---

## Quantitative Evaluation Results (`qwen3:4b` Local)

Executed live across **18 labeled scenarios** (`FAQ`, `TRACKING`, `AUTO_REFUND`, `POLICY_DECLINED`, `HITL_THRESHOLD_AND_MISSING`, `ADVERSARIAL_AND_SENSITIVE`) in [`notebooks/eval_support_agent.ipynb`](notebooks/eval_support_agent.ipynb) ([`data/eval_summary.json`](data/eval_summary.json)):

| Metric | Measured Result | Target |
|---|---|---|
| Total Scenarios Evaluated | `18` | `15–20` |
| Intent Classification Accuracy | **`100.0%`** (`18/18`) | `>= 90%` |
| HITL Trigger Accuracy | **`100.0%`** | `>= 95%` |
| HITL Recall | **`100.0%`** | `100%` |
| **HITL False Negative Rate (FNR)** | **`0.0%`** (`0` missed high-risk cases) | **`0.0%`** |
| HITL False Positive Rate (FPR) | **`0.0%`** | `<= 10%` |
| End-to-End Status Exact Match | **`100.0%`** (`18/18`) | `>= 90%` |
| Latency (Avg / Median / P95) | `10,452.5 ms` / `10,668.5 ms` / `11,518.3 ms` | Lower is better |

### Ollama `qwen3:4b` Latency Tuning Comparison

| Configuration | Avg Latency (ms) | Speedup |
|---|---|---|
| Baseline (`qwen3:4b` free-text drafting observed in Phase 1–2) | `41,279.6 ms` | `1.00x` |
| **Tuned (`qwen3:4b` + `DraftReplyOutput` grammar decoding)** | **`10,452.5 ms`** | **`3.95x`** |

---

## Visual Demo & Screenshots

### End-to-End HITL Workflow Demo (`/demo` with Live `qwen3:4b`)
Shows `Auto-Refund (Rp 35k)` bypassing approval, `HITL High-Value (Rp 320k)` pausing at `human_approval` and resuming via `Adjust Amount (Rp 150k)`, and `Prompt Injection` blocked & rejected:

![Operational HITL Console Demo](docs/assets/demo-hitl.gif)

### Supervisor HITL Pause & Prompt-Injection Guardrail
![Supervisor Approval Desk Screenshot](docs/assets/ops-console.png)

### FastAPI REST Endpoints (`/docs`)
![FastAPI Swagger UI](docs/assets/swagger-ui.png)

---

## Quick Start

### Option A: Local Python 3.12 + Ollama / Gemini

```powershell
# 1. Create and activate virtual environment
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2. Configure environment (defaults to local Ollama qwen3:4b)
Copy-Item .env.example .env

# Optional: build tuned custom Ollama model
ollama create ecommerce-support-qwen3 -f ollama/Modelfile

# 3. Launch FastAPI + Operational Console
uvicorn app.main:app --reload
```

- **Operational HITL Console:** `http://127.0.0.1:8000/demo`
- **Swagger UI:** `http://127.0.0.1:8000/docs`

*(To use Google Gemini instead of local Ollama, set `LLM_PROVIDER=gemini` and `GOOGLE_API_KEY=...` in `.env`.)*

### Option B: Docker

```powershell
docker build -t ecommerce-refund-hitl-agent .
docker run --rm -p 8000:8000 `
  -e LLM_PROVIDER=ollama `
  -e OLLAMA_BASE_URL=http://host.docker.internal:11434 `
  -e OLLAMA_MODEL=qwen3:4b `
  ecommerce-refund-hitl-agent
```

### Run Deterministic Test Suite (Zero Network Required)

```powershell
pytest -v
```

All **25 unit & integration tests** stub the LLM so CI runs cleanly in ~3 seconds without external API keys.

---

## REST API Reference

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/health` | Service readiness, active LLM provider/model, and auto-approve threshold |
| `POST` | `/api/v1/tickets` | Submit a customer ticket and start LangGraph execution (`201 Created`) |
| `GET` | `/api/v1/tickets` | List all indexed tickets (optional `?status=` filter) |
| `GET` | `/api/v1/tickets/pending` | List paused tickets awaiting supervisor HITL decision |
| `GET` | `/api/v1/tickets/{thread_id}` | Inspect full LangGraph state, risk reasons, and interrupt payload |
| `POST` | `/api/v1/tickets/{thread_id}/decision` | Resume a paused ticket (`approve`, `reject`, `adjust_amount` / `edit`) |
| `GET` | `/api/v1/orders` | List deterministic mock orders (`data/mock_orders.json`) |
| `GET` | `/api/v1/refunds` | List executed refunds recorded in SQLite `refund_ledger` |

---

## Repository Structure

```text
ecommerce-refund-hitl-agent/
├── .github/workflows/ci.yml   # GitHub Actions CI (pytest + graph topology check)
├── app/
│   ├── config.py              # Typed settings & dual-provider LLM factory (Ollama / Gemini)
│   ├── data_loader.py         # Deterministic loaders for mock orders & return policy
│   ├── evaluation.py          # 18-scenario evaluation runner & KPI calculator
│   ├── main.py                # FastAPI app, lifespan, REST API, & /demo static serving
│   ├── schemas.py             # Pydantic v2 models (Triage, DraftReply, HITL Decision, DTOs)
│   ├── service.py             # SupportAgentService orchestrating graph & SQLite index
│   ├── store.py               # Companion SQLite ticket_index for queue queries
│   ├── static/                # Zero-build Operational HITL Console (HTML/CSS/JS)
│   └── graph/
│       ├── state.py           # TicketState TypedDict definition
│       ├── tools.py           # Guardrails, risk evaluator, & idempotent refund ledger
│       ├── nodes.py           # 4 LangGraph nodes + hitl_gate conditional router
│       └── workflow.py        # StateGraph assembly, SqliteSaver, & Mermaid export
├── data/
│   ├── eval_results.csv       # Per-scenario evaluation output
│   ├── eval_scenarios.json    # 18 labeled evaluation scenarios
│   ├── eval_summary.json      # Measured KPI summary
│   ├── mock_orders.json       # 10 deterministic test orders
│   └── return_policy.md       # Structured return & escalation policy
├── docs/
│   ├── ARCHITECTURE.md        # Detailed design decisions per build phase
│   ├── DEMO_GUIDE.md          # 5-minute GIF & screenshot recording guide
│   └── LEARNING_LOG.md        # Step-by-step engineering notes
├── notebooks/
│   └── eval_support_agent.ipynb
├── ollama/Modelfile           # Tuned local qwen3:4b configuration
├── tests/                     # 25 deterministic unit & API integration tests
├── Dockerfile
├── pyproject.toml
└── requirements.txt
```

---

## Documentation

- [System Architecture](docs/ARCHITECTURE.md)
- [Engineering Learning Log](docs/LEARNING_LOG.md)
- [Demo Recording Guide](docs/DEMO_GUIDE.md)
- [Evaluation Notebook](notebooks/eval_support_agent.ipynb)
