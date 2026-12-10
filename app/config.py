"""Application settings and dual-provider LLM factory (Ollama / Gemini)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from langchain_core.language_models.chat_models import BaseChatModel
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Typed application settings loaded from environment variables or `.env`."""

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    llm_provider: Literal["ollama", "gemini"] = "ollama"

    # Local Ollama settings
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3:4b"
    ollama_temperature: float = 0.0
    ollama_num_ctx: int = 4096
    ollama_disable_thinking: bool = True

    # Google Gemini API settings
    google_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"

    # Business policy & persistence
    refund_auto_approve_threshold: int = 50000
    sqlite_db_path: str = "data/support_agent.db"

    @property
    def data_dir(self) -> Path:
        """Directory containing mock orders and return policy datasets."""
        return BASE_DIR / "data"

    @property
    def mock_orders_path(self) -> Path:
        """Path to the deterministic mock order database."""
        return self.data_dir / "mock_orders.json"

    @property
    def return_policy_path(self) -> Path:
        """Path to the markdown return policy document."""
        return self.data_dir / "return_policy.md"

    @property
    def resolved_db_path(self) -> Path:
        """Resolved absolute path for the SQLite checkpoint & index database."""
        candidate = Path(self.sqlite_db_path)
        if candidate.is_absolute():
            return candidate
        return BASE_DIR / candidate


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()


def get_llm(
    temperature: float | None = None,
    disable_thinking: bool | None = None,
    settings: Settings | None = None,
) -> BaseChatModel:
    """Build a chat model instance for the configured LLM provider.

    Args:
        temperature: Optional override for sampling temperature.
        disable_thinking: When True on Qwen3/Ollama, disables chain-of-thought
            `<think>` overhead if supported by the installed `ChatOllama` class.
        settings: Optional injected Settings instance (useful for testing).
    """
    cfg = settings or get_settings()

    if cfg.llm_provider == "ollama":
        from langchain_ollama import ChatOllama

        temp = cfg.ollama_temperature if temperature is None else temperature
        no_think = (
            cfg.ollama_disable_thinking
            if disable_thinking is None
            else disable_thinking
        )
        kwargs: dict[str, Any] = {
            "model": cfg.ollama_model,
            "base_url": cfg.ollama_base_url,
            "temperature": temp,
            "num_ctx": cfg.ollama_num_ctx,
        }
        if no_think and "reasoning" in ChatOllama.model_fields:
            kwargs["reasoning"] = False
        return ChatOllama(**kwargs)

    if cfg.llm_provider == "gemini":
        if not cfg.google_api_key.strip():
            raise ValueError(
                "GOOGLE_API_KEY must be set in .env when LLM_PROVIDER='gemini'."
            )
        from langchain_google_genai import ChatGoogleGenerativeAI

        temp = 0.0 if temperature is None else temperature
        return ChatGoogleGenerativeAI(
            model=cfg.gemini_model,
            google_api_key=cfg.google_api_key,
            temperature=temp,
        )

    raise ValueError(f"Unsupported LLM_PROVIDER: {cfg.llm_provider}")


def strip_thinking_text(text: str) -> str:
    """Remove Qwen3 `<think>...</think>` or template-prefixed `...</think>` blocks.

    Ollama's `qwen3:4b` template may emit reasoning followed by `</think>` even when
    `think=False` is requested. Stripping up to the last `</think>` guarantees clean
    user-facing text while structured output nodes use `with_structured_output()`.
    """
    if "</think>" in text:
        return text.split("</think>")[-1].strip()
    return text.strip()

