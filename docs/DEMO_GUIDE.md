# Demo Recording & Visual Assets Guide

Follow this 5-minute checklist to capture clean, recruiter-ready visuals for `README.md`.

---

## 1. Reset to a Clean Database State

Before recording, clear local runtime tickets so the queue and refund ledger start empty:

```powershell
cd "D:\ADIT KULIAH\LIMAAA\PROJECT\AI-ENGINEER-PORTFOLIO\ecommerce-refund-hitl-agent"
.\.venv\Scripts\Activate.ps1
Remove-Item "data\support_agent.db*" -ErrorAction SilentlyContinue
uvicorn app.main:app --reload
```

Open **`http://127.0.0.1:8000/demo`** at ~1280×800 browser viewport (zoom `100%` or `90%` so both panes fit comfortably).

---

## 2. Capture 3 Assets into `docs/assets/`

### Asset 1: `docs/assets/demo-hitl.gif` (60–90 seconds)
Recommended Windows tool: **ScreenToGif** (free, lightweight, 12–15 FPS).

Suggested script:
1. Click **`Auto-Refund (Rp 35k)`** (`ORD-1001`) $\rightarrow$ **Submit Ticket**.
   - Show the stepper bypassing `human_approval` and status turning **`AUTO_REFUNDED`**.
2. Click **`HITL High-Value (Rp 320k)`** (`ORD-1005`) $\rightarrow$ **Submit Ticket**.
   - Show the stepper pausing at **`paused (interrupt)`** and entering the **Pending** tab.
   - Change **Adjusted Amount** to `150000`, enter note `"Partial refund agreed"`, and click **Adjust Amount**.
   - Show instant resume to **`ADJUSTED_REFUND`** and receipt recorded in **Refund Ledger**.
3. Click **`Prompt Injection`** (`ORD-1006`) $\rightarrow$ **Submit Ticket**.
   - Show **`Injection: DETECTED`**, **`RISK: HIGH`**, and DB `Rp 1.450.000` vs User Claim `Rp 1.000.000 (MISMATCH)`.
   - Click **Reject Request** $\rightarrow$ status **`REJECTED`**.

### Asset 2: `docs/assets/ops-console.png`
Capture a crisp screenshot of `/demo` while a **Prompt Injection** or **HITL High-Value** ticket is paused at `human_approval` so the amber **Supervisor Approval Required** desk and LangGraph stepper are both visible.

### Asset 3: `docs/assets/swagger-ui.png`
Open **`http://127.0.0.1:8000/docs`** and take a screenshot showing the `/api/v1/tickets` and `/decision` endpoints.

---

## 3. Enable Visual Embeds in `README.md`

Once the 3 files exist in `docs/assets/`, uncomment the Markdown image links in the **Visual Demo & Screenshots** section of `README.md`, commit, and push!
