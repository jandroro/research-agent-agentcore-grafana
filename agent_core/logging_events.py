"""Structured gen_ai.* request logging, consumed by Grafana's GenAI
Observability dashboard (via Logs, in addition to Metrics)."""

import logging


def log_gen_ai_request(logger: logging.Logger, *, model_id: str, result) -> None:
    """Emit a structured `gen_ai request completed` log record for `result`
    (a Strands `AgentResult`), with `gen_ai.*` attributes populated from its
    usage and latency metrics."""
    usage = result.metrics.accumulated_usage
    latency_ms = result.metrics.accumulated_metrics.get("latencyMs")
    logger.info(
        "gen_ai request completed",
        extra={
            "gen_ai.system": "aws.bedrock",
            "gen_ai.request.model": model_id,
            "gen_ai.response.finish_reason": result.stop_reason,
            "gen_ai.usage.input_tokens": usage.get("inputTokens"),
            "gen_ai.usage.output_tokens": usage.get("outputTokens"),
            "gen_ai.usage.total_tokens": usage.get("totalTokens"),
            "gen_ai.server.latency_ms": latency_ms,
        },
    )
