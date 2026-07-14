"""AgentCore entrypoint. Expects {'prompt': '<user text>'}."""

from bedrock_agentcore import BedrockAgentCoreApp

from agent_core.config import Settings
from agent_core.logging_events import log_gen_ai_request
from agent_core.researcher import ResearchAssistant
from agent_core.telemetry.completion_metrics import CompletionMetrics
from agent_core.telemetry.grafana_telemetry import GrafanaTelemetry
from agent_core.telemetry.openlit_telemetry import OpenLITTelemetry

settings = Settings.from_env()

grafana_telemetry = GrafanaTelemetry(settings)
openlit_telemetry = OpenLITTelemetry(settings, service_name=grafana_telemetry.service_name)
completion_metrics = CompletionMetrics()
researcher = ResearchAssistant(settings)

app = BedrockAgentCoreApp()


@app.entrypoint
def invoke(payload: dict):
    """Run one research query and report telemetry for it.

    Args:
        payload: Request body. Uses the ``prompt`` key as the user's
            question; defaults to a greeting if absent.

    Returns:
        A dict with the assistant's reply under ``result``.
    """
    user_message = payload.get("prompt", "Hello!")
    result = researcher.ask(user_message)

    completion_metrics.record(model_id=researcher.model_id, finish_reason=result.stop_reason)
    log_gen_ai_request(
        grafana_telemetry.genai_logger,
        model_id=researcher.model_id,
        result=result,
    )

    grafana_telemetry.force_flush()
    openlit_telemetry.force_flush()

    return {"result": str(result)}


if __name__ == "__main__":
    app.run()
