# E-Commerce Support & Refund Approval HITL Agent

A production-style **LangGraph** agentic workflow with **risk-based Human-in-the-Loop (HITL)** approval gates, **FastAPI** REST endpoints, **SQLite** checkpoint persistence, and quantitative evaluation.

> **Build Status:** Phase 3 complete (LangGraph HITL workflow + FastAPI REST API + Operational HITL Console at `/demo` + 22 passing tests).

---

## Tech Stack

- **Orchestration:** LangGraph (`StateGraph`, `interrupt()`, `Command(resume=...)`, `SqliteSaver`)
- **Validation:** Pydantic v2 & `pydantic-settings`
- **LLM Providers:** Local Ollama (`qwen3:4b`) and Google Gemini API (`gemini-2.5-flash`)
- **Backend API:** FastAPI + Uvicorn (Swagger UI)
- **Evaluation & Testing:** Jupyter Notebook + Pandas, Pytest

---

## Local Setup (Windows / Python 3.12)

1. **Create and activate the virtual environment**
   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. **Configure environment variables**
   ```powershell
   Copy-Item .env.example .env
   ```
   - Default runs locally on **Ollama** (`qwen3:4b`).
   - Optionally build the tuned Modelfile:
     ```powershell
     ollama create ecommerce-support-qwen3 -f ollama/Modelfile
     ```
     and set `OLLAMA_MODEL=ecommerce-support-qwen3` in `.env`.
   - Or switch to **Google Gemini** by setting `LLM_PROVIDER=gemini` and providing `GOOGLE_API_KEY` in `.env`.

3. **Run the FastAPI server & Operational Console**
   ```powershell
   uvicorn app.main:app --reload
   ```
   - Open the **Operational HITL Console** at `http://127.0.0.1:8000/demo`
   - Open interactive **Swagger UI** at `http://127.0.0.1:8000/docs`

4. **Run unit & API integration tests**
   ```powershell
   pytest -v
   ```

---

## REST API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/health` | Service readiness and active LLM configuration |
| `POST` | `/api/v1/tickets` | Submit a customer ticket and start LangGraph execution |
| `GET` | `/api/v1/tickets` | List all tickets (optional `?status=` filter) |
| `GET` | `/api/v1/tickets/pending` | List paused tickets awaiting supervisor HITL decision |
| `GET` | `/api/v1/tickets/{thread_id}` | Inspect full LangGraph state & interrupt payload |
| `POST` | `/api/v1/tickets/{thread_id}/decision` | Resume a paused ticket (`approve`, `reject`, `adjust_amount`/`edit`) |
| `GET` | `/api/v1/orders` | List deterministic mock orders |
| `GET` | `/api/v1/refunds` | List executed refunds in SQLite `refund_ledger` |

---

## Documentation

- [System Architecture](docs/ARCHITECTURE.md)
- [Engineering Learning Log](docs/LEARNING_LOG.md)
