"""Custom OTel metric for the percentage of completions that hit the
model's max_tokens limit.

Neither OTel's GenAI semantic conventions nor OpenLIT's Bedrock instrumentor
expose `gen_ai.response.finish_reason` as a metric label -- finish_reason is
only ever recorded as a trace span attribute (`GrafanaTelemetry`/OpenLIT
traces) or as a log/event field, never on a counter or histogram. There is
no existing Prometheus series to compute a "% at limit" panel from, so this
module adds the one counter that's missing.

"max_tokens" is the exact `stopReason` value Bedrock's Converse API returns
when a response is truncated by the token limit -- confirmed against the
AWS Bedrock Converse API reference
(https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_ConverseResponse.html)
and against Strands' own `StopReason` type
(`strands.types.event_loop.StopReason`), which passes Bedrock's value
through unchanged.
"""

from opentelemetry import metrics

TOKEN_LIMIT_FINISH_REASON = "max_tokens"


class CompletionMetrics:
    """Emits one counter per Bedrock Converse completion, tagged by finish
    reason, so Grafana can compute the % of responses that hit the token
    limit."""

    def __init__(self):
        """Create the counter instrument on the process-wide meter provider
        (must be called after `GrafanaTelemetry` has registered it)."""
        meter = metrics.get_meter("research_assistant_agent.completions")
        self._counter = meter.create_counter(
            name="gen_ai.client.completions",
            description="Number of completed Bedrock Converse invocations, by finish reason",
            unit="{completion}",
        )

    def record(self, *, model_id: str, finish_reason: str) -> None:
        """Increment the counter for one completion.

        Grafana can then compute the % hitting the token limit with:

            sum(rate(gen_ai_client_completions_total{gen_ai_response_finish_reason="max_tokens"}[5m]))
              / sum(rate(gen_ai_client_completions_total[5m])) * 100
        """
        self._counter.add(
            1,
            {
                "gen_ai.request.model": model_id,
                "gen_ai.response.finish_reason": finish_reason,
            },
        )
