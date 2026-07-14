"""Application configuration, sourced entirely from environment variables.

No sensitive value (e.g. the Grafana OTLP auth token) is ever hardcoded here
or anywhere else in the project. Deployed containers get these from
AgentCore's native `environmentVariables` (set via
`agentcore launch --env KEY=VALUE`); local runs get them from a gitignored
`.env` file (see `.env.example`).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from urllib.parse import unquote

from dotenv import load_dotenv


def _require(name: str) -> str:
    """Return the value of environment variable `name`, or raise a
    `RuntimeError` with setup instructions if it's unset or empty."""
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(
            f"Missing required environment variable '{name}'. Set it locally "
            f"in a .env file (copy .env.example) or pass it at deploy time "
            f"with `agentcore launch --env {name}=...`."
        )
    return value


def _parse_otlp_headers(raw: str) -> dict[str, str]:
    """Parse a comma-separated `key=url-encoded-value` OTLP headers string
    (the `OTEL_EXPORTER_OTLP_HEADERS` format) into a plain dict."""
    return {
        key: unquote(value)
        for key, value in (pair.split("=", 1) for pair in raw.split(","))
    }


@dataclass(frozen=True)
class Settings:
    """Runtime configuration for the agent and its telemetry pipeline."""

    model_id: str
    max_tokens: int
    deployment_environment: str
    otlp_endpoint: str
    otlp_headers: dict[str, str]

    @classmethod
    def from_env(cls) -> "Settings":
        """Build Settings from environment variables (loading a local `.env`
        first, if present). Raises `RuntimeError` if a required variable is
        missing."""
        # override=False: never clobber real values already set in the
        # process environment (e.g. injected by the AgentCore runtime) with
        # whatever happens to be in a local .env file.
        load_dotenv(override=False)

        return cls(
            model_id=os.environ.get("MODEL_ID", "global.amazon.nova-2-lite-v1:0"),
            max_tokens=int(os.environ.get("MODEL_MAX_TOKENS", "4096")),
            deployment_environment=os.environ.get("OTEL_DEPLOYMENT_ENVIRONMENT", "production"),
            otlp_endpoint=_require("OTEL_EXPORTER_OTLP_ENDPOINT"),
            otlp_headers=_parse_otlp_headers(_require("OTEL_EXPORTER_OTLP_HEADERS")),
        )
