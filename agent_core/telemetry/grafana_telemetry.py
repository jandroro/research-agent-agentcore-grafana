"""OpenTelemetry wiring that exports traces, metrics, and logs to Grafana
Cloud.

The managed AgentCore runtime sets its own per-signal OTEL_EXPORTER_OTLP_*
env vars (e.g. routing logs to its CloudWatch collector) which, per OTel
spec, take priority over the generic OTEL_EXPORTER_OTLP_HEADERS we set for
Grafana -- silently swapping out our Grafana auth. Settings reads our own
values once and every exporter below is given them explicitly instead of
relying on env-based resolution.

Two other telemetry sources piggyback on the providers this class registers
globally, rather than being handed a reference directly:
  - Strands' own `MetricsClient` (event loop cycle counts, tool call
    counts, token histograms, model time-to-first-token) lazily attaches to
    whichever `MeterProvider` is globally registered the first time an
    agent runs -- see `strands.telemetry.metrics.MetricsClient`.
  - `OpenLITTelemetry`'s Bedrock instrumentor reads
    `trace.get_tracer_provider()` for its spans, even though it exports its
    own metrics through a separate, dedicated `MeterProvider` (see that
    module's docstring for why).
"""

import logging

from opentelemetry import metrics, trace
from opentelemetry._logs import set_logger_provider
from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from strands.telemetry import StrandsTelemetry
from strands.telemetry.config import get_otel_resource

from ..config import Settings


class GrafanaTelemetry:
    """Bootstraps the trace, metric, and log pipelines that export to
    Grafana Cloud, and registers them as the process-wide OTel providers.

    Attributes:
        trace_provider: The process-wide `TracerProvider`, also registered
            globally via `trace.set_tracer_provider()` so every OTel-aware
            library in the process (Strands, OpenLIT) picks it up.
        logger_provider: The `LoggerProvider` backing `genai_logger`.
        genai_logger: A `logging.Logger` ("genai.requests") wired to emit
            OTel log records with `gen_ai.*` attributes to Grafana. Pass it
            to `log_gen_ai_request()` after each invocation.
    """

    def __init__(self, settings: Settings):
        """Build and globally register the trace, metric, and log
        pipelines, all tagged with the same OTel resource.

        Args:
            settings: Runtime configuration -- provides the OTLP endpoint,
                headers, and deployment environment used by every exporter
                below.
        """
        self._settings = settings
        # Built once and reused by both providers set up below: they must
        # share identical resource attributes (service.name,
        # deployment.environment, ...) for Grafana dashboard panels to
        # correlate traces and logs emitted by the same process.
        self._resource = self._build_resource()

        self._setup_tracing_and_metrics()
        self._setup_logging()

    def _build_resource(self) -> Resource:
        """Build the OTel resource shared by the trace and log providers."""
        # get_otel_resource() only sets service.name/version and
        # telemetry.sdk.*; it does NOT read OTEL_DEPLOYMENT_ENVIRONMENT
        # (that's an openlit-specific env var, not a standard OTel one --
        # the standard mechanism is OTEL_RESOURCE_ATTRIBUTES, which we don't
        # set). Without explicitly merging in deployment.environment,
        # dashboard panels that filter logs/traces on
        # deployment_environment=~"$deployment_environment" never match
        # anything.
        return get_otel_resource().merge(
            Resource.create({"deployment.environment": self._settings.deployment_environment})
        )

    def _setup_tracing_and_metrics(self) -> None:
        """Register the global TracerProvider and MeterProvider via
        StrandsTelemetry.

        Both providers are consumed beyond this class: Strands' own
        `MetricsClient` and OpenLIT's trace instrumentation read them back
        from the global OTel registry (`trace.get_tracer_provider()` /
        `metrics.get_meter_provider()`) rather than being passed a reference
        directly -- see this module's docstring.
        """
        # Pass our own TracerProvider (built with deployment.environment
        # already merged in, see _build_resource() above) so trace-based
        # dashboard panels that filter on deployment_environment also
        # match. StrandsTelemetry only registers a tracer_provider globally
        # when it creates its own (i.e. when none is passed in), so we have
        # to register ours explicitly too -- otherwise
        # trace.get_tracer_provider() elsewhere (force_flush() below,
        # openlit's BedrockInstrumentor) would still see the no-op default
        # provider.
        self.trace_provider = TracerProvider(resource=self._resource)
        trace.set_tracer_provider(self.trace_provider)

        strands_telemetry = StrandsTelemetry(tracer_provider=self.trace_provider)
        strands_telemetry.setup_otlp_exporter()
        # enable_otlp_exporter=True registers a global MeterProvider whose
        # OTLPMetricExporter reads OTEL_EXPORTER_OTLP_ENDPOINT/_HEADERS
        # straight from the environment (Settings.from_env() requires both,
        # so they're guaranteed to be set by the time this runs). This is
        # also the MeterProvider that Strands' own MetricsClient (event
        # loop/tool/token metrics) lazily attaches to on first use.
        strands_telemetry.setup_meter(enable_otlp_exporter=True)

    def _setup_logging(self) -> None:
        """Wire an OTel LoggingHandler so structured gen_ai.* request logs
        reach Grafana too."""
        # StrandsTelemetry has no logs signal, but Grafana's GenAI
        # Observability dashboard reads from Logs as well as Metrics.
        self.logger_provider = LoggerProvider(resource=self._resource)
        self.logger_provider.add_log_record_processor(
            BatchLogRecordProcessor(
                OTLPLogExporter(
                    endpoint=f"{self._settings.otlp_endpoint}/v1/logs",
                    headers=self._settings.otlp_headers,
                )
            )
        )
        set_logger_provider(self.logger_provider)

        self.genai_logger = logging.getLogger("genai.requests")
        self.genai_logger.setLevel(logging.INFO)
        self.genai_logger.addHandler(LoggingHandler(logger_provider=self.logger_provider))

    @property
    def service_name(self) -> str:
        """The service name attached to this process's OTel resource."""
        return self._resource.attributes["service.name"]

    def force_flush(self) -> None:
        """Flush all pending spans, metrics, and logs immediately.

        The span/metric/log exporters all batch and export on a background
        timer, which the managed AgentCore runtime may not outlive -- call
        this right before returning a response so nothing queued is lost
        when the container freezes.
        """
        trace.get_tracer_provider().force_flush()
        metrics.get_meter_provider().force_flush()
        self.logger_provider.force_flush()
