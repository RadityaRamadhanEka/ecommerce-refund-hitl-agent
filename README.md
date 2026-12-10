# E-Commerce Support & Refund Approval HITL Agent

A production-style **LangGraph** agentic workflow with **risk-based Human-in-the-Loop (HITL)** approval gates, **FastAPI** REST endpoints, **SQLite** checkpoint persistence, and quantitative evaluation.

> **Build Status:** Phase 0 complete (Repository bootstrap, dual-provider LLM factory, Ollama tuning Modelfile, and deterministic mock datasets).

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

3. **Run unit tests**
   ```powershell
   pytest -v
   ```

---

## Documentation

- [System Architecture](docs/ARCHITECTURE.md)
- [Engineering Learning Log](docs/LEARNING_LOG.md)
