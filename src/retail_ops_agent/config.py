"""Application settings, loaded from environment variables and the project-root .env file.

Paths are resolved against the project root (not the current working directory) because MCP
clients such as Claude Desktop launch the server from an arbitrary directory.
"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    # Database
    database_url: str = f"sqlite:///{(PROJECT_ROOT / 'data' / 'pos.db').as_posix()}"
    seed_demo_data: bool = True
    currency: str = "USD"

    # OpenAI (used by the agent, not by the MCP server itself)
    openai_api_key: str | None = None
    openai_model: str = "gpt-5.4-nano"
    # Reasoning effort for gpt-5 / o-series models. Leave empty for non-reasoning models like gpt-4o-mini.
    openai_reasoning_effort: str = "low"
    agent_max_tool_rounds: int = 8
    # Model for reading invoices; empty means use OPENAI_MODEL.
    invoice_model: str = ""
    # Optional: your model's prices in USD per 1M tokens, to show estimated cost per answer in the UI.
    openai_input_usd_per_mtok: float | None = None
    openai_output_usd_per_mtok: float | None = None

    def estimate_cost_usd(self, input_tokens: int, output_tokens: int) -> float | None:
        if self.openai_input_usd_per_mtok is None or self.openai_output_usd_per_mtok is None:
            return None
        cost = input_tokens * self.openai_input_usd_per_mtok + output_tokens * self.openai_output_usd_per_mtok
        return round(cost / 1_000_000, 6)


@lru_cache
def get_settings() -> Settings:
    return Settings()
