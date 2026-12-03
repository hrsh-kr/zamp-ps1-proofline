"""Typed settings, read once from the environment (see .env.example)."""

from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="PROOFLINE_", extra="ignore")

    # Fail closed: anything not explicitly local or test is treated as production.
    env: Literal["local", "test", "prod"] = "prod"
    database_url: str = "postgresql+psycopg://proofline:proofline@localhost:5432/proofline"
    data_dir: str = "./data"

    # The company whose invoices these are (the buyer). Invoices addressed elsewhere are held.
    company_name: str = "Northline Components Pvt Ltd"
    company_gstin: str = "06AAKCN4821M1Z5"

    # AWS: credentials come from the standard chain (profile locally, instance role in prod).
    aws_region: str = "us-east-1"
    aws_profile: str | None = None

    # Readers (doc 02 §5, updated 30 Nov): Claude is unavailable on Bedrock for this account.
    reader_a_model: str = "qwen.qwen3-vl-235b-a22b"
    reader_a_max_pages: int = 4
    reader_a_prompt: Literal["v1", "v2"] = "v2"  # v2: -30% output tokens, same accuracy (30 Nov)
    aux_model: str = "us.amazon.nova-2-lite-v1:0"

    # Prices (USD per 1M tokens / per page). Third-party trackers, 30 Nov 2026; verify on the
    # Bedrock pricing page for your region. Used for the cost shown per run and the spend guard.
    reader_a_usd_per_m_input: Decimal = Decimal("0.53")
    reader_a_usd_per_m_output: Decimal = Decimal("2.66")
    textract_usd_per_page: Decimal = Decimal("0.01")

    # Admin routes (demo reset) answer only when env=local or this token is sent as X-Admin-Token.
    # The same token also stands in for a signed-in session (scripts and evals).
    admin_token: str | None = None

    # Sign-in (app/auth.py): one shared demo login. No hash outside prod means sign-in is off.
    login_user: str = ""
    login_hash: str = ""  # bcrypt, plain or base64-encoded
    session_secret: str = ""
    session_hours: int = Field(default=12, ge=1, le=168)

    # Spend guard: every billed model/OCR call is checked against this daily cap.
    daily_spend_cap_usd: Decimal = Field(default=Decimal("5.00"), ge=0)


@lru_cache
def get_settings() -> Settings:
    return Settings()
