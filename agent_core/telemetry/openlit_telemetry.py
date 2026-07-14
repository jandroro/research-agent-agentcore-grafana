"""OpenLIT wiring: a dedicated meter provider plus a directly-instrumented
Bedrock client.

Grafana's pre-built "GenAI Observability" dashboard expects OpenLIT's
specific gen_ai_client_* / gen_ai_usage_cost metric names (with cost
calculated from a pricing table), which StrandsTelemetry doesn't produce.
openlit's Bedrock instrumentor patches boto3 directly, independent of the
agent framework on top, so it works alongside Strands.

This bypasses openlit.init()'s instrumentor auto-discovery (which crashes on
a known broken module -- openlit/instrumentation/agno/async_agno.py has
invalid syntax, and that crash isn't caught because it's a SyntaxError, not
the ImportError the surrounding code guards against) by wiring up
BedrockInstrumentor directly instead.
"""

import uuid
from pathlib import Path

from openlit._config import OpenlitConfig
from openlit.__helpers import fetch_pricing_info
from openlit.instrumentation.bedrock import BedrockInstrumentor
from openlit.otel.metrics import setup_meter as setup_openlit_meter
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource

from ..config import Settings

_PRICING_FILE = Path(__file__).resolve().parent.parent.parent / "pricing.json"


class OpenLITTelemetry:
    """Dedicated OpenLIT meter provider + Bedrock instrumentor, with
    per-token cost pricing.

    Attributes:
        meter_provider: OpenLIT's own `MeterProvider`, kept separate from
            Strands'/Grafana's -- see `_build_meter_provider()` for why.
    """

    def __init__(self, settings: Settings, service_name: str):
        """Configure OpenLIT's metrics pipeline and instrument Bedrock calls
        for `service_name`.

        Args:
            settings: Runtime configuration -- provides the OTLP endpoint,
                headers, and deployment environment.
            service_name: The resource `service.name` to tag OpenLIT's
                metrics and spans with. Passed in explicitly (from
                `GrafanaTelemetry.service_name`) rather than each telemetry
                class resolving it independently, so both pipelines always
                agree on the same name.
        """
        self.meter_provider = self._build_meter_provider(settings, service_name)

        metrics_dict, metrics_err = setup_openlit_meter(
            application_name=service_name,
            environment=settings.deployment_environment,
            meter=self.meter_provider.get_meter("openlit"),
            otlp_endpoint=None,
            otlp_headers=None,
        )
        # setup_openlit_meter() returns (None, exception) instead of raising
        # if instrument creation fails, so a telemetry-only problem (e.g. a
        # duplicate instrument registration) can't crash agent startup.
        # Both OpenlitConfig and BedrockInstrumentor below need to be told
        # to stand down in that case, or they'd try to record metrics
        # through a meter that was never actually set up.
        metrics_disabled = metrics_err is not None

        pricing_info = self._load_pricing_info()
        self._instrument_bedrock(settings, service_name, metrics_dict, metrics_disabled, pricing_info)

    def _build_meter_provider(self, settings: Settings, service_name: str) -> MeterProvider:
        """Build OpenLIT's dedicated MeterProvider, exporting straight to
        Grafana's OTLP metrics endpoint."""
        # It gets its own dedicated MeterProvider (rather than reusing
        # Strands') so its metrics carry telemetry.sdk.name="openlit" -- the
        # label Grafana's dashboard filters on. Sharing Strands' provider
        # would have these metrics inherit telemetry.sdk.name="opentelemetry"
        # instead, so the dashboard's queries would never match them even
        # though the data exists.
        #
        # service.instance.id is set explicitly because every invocation runs
        # in a fresh container with its own brand-new cumulative counter
        # (reset to 0, then incremented once). Without a unique instance id,
        # every invocation produces the exact same label set, so Prometheus
        # treats them all as one continuous series -- and since the counter's
        # final value ("1") is identical every time, increase()/rate() see no
        # change between samples and report zero, even though real
        # invocations are happening. A unique instance id gives each
        # invocation its own series, so sum() across them is correct.
        resource = Resource.create(
            {
                "service.name": service_name,
                "service.instance.id": str(uuid.uuid4()),
                "deployment.environment": settings.deployment_environment,
                "telemetry.sdk.name": "openlit",
            }
        )
        return MeterProvider(
            resource=resource,
            metric_readers=[
                PeriodicExportingMetricReader(
                    OTLPMetricExporter(
                        endpoint=f"{settings.otlp_endpoint}/v1/metrics",
                        headers=settings.otlp_headers,
                    )
                )
            ],
        )

    def _load_pricing_info(self) -> dict:
        """Load the per-token pricing table OpenLIT uses to compute
        `gen_ai.usage.cost`."""
        # openlit's bundled pricing table keys models by their bare name
        # (e.g. "claude-haiku-4-5") and looks them up using Bedrock's full
        # modelId verbatim (e.g.
        # "us.anthropic.claude-haiku-4-5-20251001-v1:0"), which never
        # matches -- silently pricing every model at $0. pricing.json is the
        # same upstream table with entries added under our exact modelIds.
        return fetch_pricing_info(str(_PRICING_FILE))

    def _instrument_bedrock(
        self,
        settings: Settings,
        service_name: str,
        metrics_dict: dict | None,
        metrics_disabled: bool,
        pricing_info: dict,
    ) -> None:
        """Apply the global OpenlitConfig and instrument Bedrock's boto3
        client so every `converse` call is traced and metered."""
        OpenlitConfig.update_config(
            environment=settings.deployment_environment,
            application_name=service_name,
            otlp_endpoint=None,
            otlp_headers=None,
            disable_batch=True,
            capture_message_content=True,
            metrics_dict=metrics_dict,
            disable_metrics=metrics_disabled,
            pricing_info=pricing_info,
        )
        # BedrockInstrumentor reads pricing_info from these kwargs directly
        # (unlike metrics_dict, which it reads from OpenlitConfig above) --
        # it must be passed here too, or it silently defaults to an empty
        # pricing table.
        BedrockInstrumentor().instrument(
            environment=settings.deployment_environment,
            application_name=service_name,
            capture_message_content=True,
            disable_metrics=metrics_disabled,
            pricing_info=pricing_info,
        )

    def force_flush(self) -> None:
        """Flush all pending OpenLIT metrics immediately."""
        self.meter_provider.force_flush()
