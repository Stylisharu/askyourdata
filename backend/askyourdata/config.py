from __future__ import annotations

import os
from dataclasses import dataclass, field


def env(name: str, default: str | None = None) -> str | None:
    v = os.environ.get(name)
    return v if v not in (None, "") else default


def env_bool(name: str, default: bool) -> bool:
    v = env(name)
    return default if v is None else v.lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class PromptConfig:
    name: str
    schema: str = "public"
    descriptions: bool = False
    sample_rows: int = 0
    few_shot: int = 0
    max_retries: int = 0


CONFIGS: dict[str, PromptConfig] = {
    "schema_only": PromptConfig("schema_only"),
    "schema_plus": PromptConfig("schema_plus", descriptions=True, sample_rows=3),
    "few_shot": PromptConfig("few_shot", descriptions=True, sample_rows=3, few_shot=4),
    "self_correct": PromptConfig("self_correct", descriptions=True, sample_rows=3, few_shot=4, max_retries=2),
    "raw_schema": PromptConfig("raw_schema", schema="raw"),
}


@dataclass
class Settings:
    llm_provider: str = field(default_factory=lambda: env("LLM_PROVIDER", "bedrock"))
    llm_model: str | None = field(default_factory=lambda: env("LLM_MODEL"))
    aws_region: str = field(default_factory=lambda: env("AWS_REGION", env("AWS_DEFAULT_REGION", "us-east-1")))
    anthropic_api_key: str | None = field(default_factory=lambda: env("ANTHROPIC_API_KEY"))
    openai_api_key: str | None = field(default_factory=lambda: env("OPENAI_API_KEY"))
    openai_base_url: str = field(default_factory=lambda: env("OPENAI_BASE_URL", "https://api.openai.com/v1"))
    price_in_per_mtok: float = field(default_factory=lambda: float(env("LLM_PRICE_IN_PER_MTOK", "0")))
    price_out_per_mtok: float = field(default_factory=lambda: float(env("LLM_PRICE_OUT_PER_MTOK", "0")))

    database_url: str | None = field(default_factory=lambda: env("DATABASE_URL"))
    db_host: str = field(default_factory=lambda: env("DB_HOST", "localhost"))
    db_port: str = field(default_factory=lambda: env("DB_PORT", "5432"))
    db_name: str = field(default_factory=lambda: env("DB_NAME", "askyourdata"))
    db_user: str = field(default_factory=lambda: env("DB_USER", "app_readonly"))
    db_password: str | None = field(default_factory=lambda: env("DB_PASSWORD"))
    db_sslmode: str = field(default_factory=lambda: env("DB_SSLMODE", "prefer"))
    db_upload_user: str = field(default_factory=lambda: env("DB_UPLOAD_USER", "app_uploader"))
    db_upload_password: str | None = field(default_factory=lambda: env("DB_UPLOAD_PASSWORD"))
    upload_dsn_override: str | None = field(default_factory=lambda: env("UPLOAD_DATABASE_URL"))

    default_config: str = field(default_factory=lambda: env("DEFAULT_CONFIG", "self_correct"))
    reference_date: str = field(default_factory=lambda: env("REFERENCE_DATE", "2018-09-01"))
    max_rows: int = field(default_factory=lambda: int(env("MAX_ROWS", "1000")))
    statement_timeout_ms: int = field(default_factory=lambda: int(env("STATEMENT_TIMEOUT_MS", "5000")))
    explain: bool = field(default_factory=lambda: env_bool("EXPLAIN_RESULTS", True))
    max_question_chars: int = field(default_factory=lambda: int(env("MAX_QUESTION_CHARS", "500")))

    square_env: str = field(default_factory=lambda: env("SQUARE_ENV", "sandbox"))
    square_app_id: str | None = field(default_factory=lambda: env("SQUARE_APP_ID"))
    square_app_secret: str | None = field(default_factory=lambda: env("SQUARE_APP_SECRET"))
    square_access_token: str | None = field(default_factory=lambda: env("SQUARE_ACCESS_TOKEN"))
    square_redirect_url: str = field(default_factory=lambda: env("SQUARE_REDIRECT_URL", "http://localhost:8000/connect/square/callback"))
    square_version: str = field(default_factory=lambda: env("SQUARE_VERSION", "2026-01-22"))
    square_base_url: str | None = field(default_factory=lambda: env("SQUARE_BASE_URL"))
    token_key: str = field(default_factory=lambda: env("TOKEN_KEY", "dev-only-change-me"))
    app_url: str = field(default_factory=lambda: env("APP_URL", "/"))
    sync_hour: int = field(default_factory=lambda: int(env("SYNC_HOUR", "2")))

    def upload_dsn(self) -> str:
        if self.upload_dsn_override:
            return self.upload_dsn_override
        parts = [f"host={self.db_host}", f"port={self.db_port}", f"dbname={self.db_name}",
                 f"user={self.db_upload_user}", f"sslmode={self.db_sslmode}", "connect_timeout=5",
                 "application_name=askyourdata-upload"]
        if self.db_upload_password:
            parts.append(f"password={self.db_upload_password}")
        return " ".join(parts)

    def dsn(self) -> str:
        if self.database_url:
            return self.database_url
        parts = [f"host={self.db_host}", f"port={self.db_port}", f"dbname={self.db_name}",
                 f"user={self.db_user}", f"sslmode={self.db_sslmode}", "connect_timeout=5",
                 "application_name=askyourdata"]
        if self.db_password:
            parts.append(f"password={self.db_password}")
        return " ".join(parts)


def get_settings() -> Settings:
    return Settings()
