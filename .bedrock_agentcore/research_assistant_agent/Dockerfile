FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim
WORKDIR /app

# All environment variables in one layer
ENV UV_SYSTEM_PYTHON=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_NO_PROGRESS=1 \
    PYTHONUNBUFFERED=1 \
    DOCKER_CONTAINER=1 \
    AWS_REGION=us-east-1 \
    AWS_DEFAULT_REGION=us-east-1

COPY requirements.txt requirements.txt

# Install from requirements file
RUN uv pip install -r requirements.txt

# Signal that this is running in Docker for host binding logic
ENV DOCKER_CONTAINER=1

# Create non-root user
RUN useradd -m -u 1000 bedrock_agentcore
USER bedrock_agentcore

# Disable AWS ADOT observability auto-instrumentation; the agent configures
# its own OpenTelemetry pipeline explicitly via StrandsTelemetry.
ENV DISABLE_ADOT_OBSERVABILITY="true"

# Non-sensitive OpenTelemetry defaults; overridable at deploy time via --env.
ENV OTEL_SERVICE_NAME="research_assistant_agent"
ENV OTEL_DEPLOYMENT_ENVIRONMENT="production"

# OTEL_EXPORTER_OTLP_ENDPOINT and OTEL_EXPORTER_OTLP_HEADERS (the Grafana
# Cloud auth token) are stack-specific credentials and must NOT be baked into
# the image. Pass them at deploy time instead, e.g.:
#   agentcore launch --local-build \
#     --env OTEL_EXPORTER_OTLP_ENDPOINT="https://otlp-gateway-<region>.grafana.net/otlp" \
#     --env OTEL_EXPORTER_OTLP_HEADERS="Authorization=Basic%20<base64 of stackID:token>"
# See README.md > Configuration for the full list of environment variables.

EXPOSE 9000
EXPOSE 8000
EXPOSE 8080

# Copy entire project (respecting .dockerignore)
COPY . .

CMD ["python", "-m", "agent"]
