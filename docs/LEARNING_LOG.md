# Learning Log — Memahami LangGraph & Production AI Engineering

Catatan belajar langkah demi langkah dari Fase 0 hingga Fase 5.

---

## Fase 0: Fondasi Repo, LLM Factory, & Tuning Ollama

### 1. Kenapa `config.py` Dipisah dengan `pydantic-settings`?
Di proyek production, kita tidak mau API key, nama model, atau angka threshold bisnis (`Rp 50.000`) tersebar *hardcoded* di dalam file node LangGraph.
- Dengan `Settings(BaseSettings)`, semua konfigurasi dibaca sekali dari `.env` dan divalidasi tipenya otomatis saat aplikasi menyala.
- Dengan fungsi `get_llm()`, seluruh node LangGraph cukup memanggil `get_llm()` tanpa peduli apakah di belakangnya pakai **Ollama lokal (`qwen3:4b`)** atau **Google Gemini API**.

### 2. Apa Itu "Tuning" Ollama di `ollama/Modelfile`?
Banyak pemula mengira tuning model lokal harus selalu *fine-tuning* LoRA. Pada praktiknya, untuk agentic workflow ada 3 lapisan kontrol yang sangat efektif:
1. **Sampling Parameters (`temperature=0`, `top_p=0.9`, `repeat_penalty=1.1`):** Membuat output klasifikasi & JSON konsisten dan tidak ngelantur.
2. **Context Window (`num_ctx=4096`):** Cukup besar untuk prompt kebijakan + riwayat order tanpa memboroskan VRAM (RTX 3050 6GB).
3. **Disable Thinking Mode (`reasoning=False` + `strip_thinking_text()` untuk `qwen3:4b`):** Model Qwen3 memiliki fitur berpikir internal (`<think>...</think>`). Saat kita uji langsung via *live smoke test* di Fase 0:
   - `ChatOllama(..., reasoning=False)` mengirim `think=False` dan `with_structured_output()` langsung menghasilkan Pydantic object yang bersih (~3.4 detik di RTX 3050).
   - Namun pada panggilan teks bebas, template bawaan `qwen3:4b` di Ollama masih menyertakan reasoning sebelum tag penutup `</think>`. Karena itu kita menambahkan helper deterministik `strip_thinking_text()` di `app/config.py` sebagai pengaman output teks untuk pelanggan.

### 3. Prinsip Keamanan: *Untrusted Input vs Source of Truth*
Di dataset `data/mock_orders.json`, kita sengaja menyiapkan kasus batas:
- `ORD-1003` tepat `Rp 50.000` (batas atas auto-refund),
- `ORD-1004` `Rp 55.000` (baru lewat Rp5.000 sudah wajib HITL),
- `ORD-1006` `Rp 1.450.000` (target empuk *prompt injection*),
- `ORD-1009` sudah lewat 14 hari walau harganya di bawah Rp50.000,
- `ORD-1010` berstatus `REFUNDED` (tes anti double-refund).

Pelajaran kuncinya: **LLM tidak boleh jadi penentu kebenaran nominal uang.** Nominal uang dan status selalu diambil deterministik oleh kode Python dari database.

### 4. Kenapa Unit Test (`pytest`) Tidak Memanggil LLM Asli?
Unit test harus berjalan dalam milidetik, deterministik, dan gratis agar bisa jalan otomatis di GitHub Actions CI setiap ada Pull Request. Pengujian ke LLM asli (akurasi, *prompt injection recall*, latency) dipisahkan ke **smoke test** dan **Jupyter Evaluation Notebook** di Fase 4.
