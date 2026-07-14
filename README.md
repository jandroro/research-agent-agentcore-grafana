# Research Assistant Agent

A research assistant agent built with the [Strands Agents SDK](https://strandsagents.com/), running on [Amazon Bedrock AgentCore Runtime](https://docs.aws.amazon.com/bedrock-agentcore/), with observability (traces, metrics, and logs) exported to Grafana Cloud.

## Architecture

- **Agent framework:** [Strands Agents](https://strandsagents.com/) — a single `Agent` backed by an AWS Bedrock model (`BedrockModel`), wrapped by [`ResearchAssistant`](agent_core/researcher.py).
- **Model:** Amazon Nova 2 Lite (`global.amazon.nova-2-lite-v1:0`) via a cross-region inference profile. Swappable via the `MODEL_ID` environment variable (see [Configuration](#configuration)).
- **Runtime:** [Bedrock AgentCore Runtime](https://docs.aws.amazon.com/bedrock-agentcore/) — a managed, containerized runtime for agents, deployed via the `agentcore` CLI.
- **Observability:** OpenTelemetry traces, metrics, and logs exported to Grafana Cloud (OTLP), wired up by [`GrafanaTelemetry`](agent_core/telemetry/grafana_telemetry.py). Metrics are also emitted in the `gen_ai_*` naming convention used by [OpenLIT](https://openlit.io/) (via [`OpenLITTelemetry`](agent_core/telemetry/openlit_telemetry.py) and its Bedrock instrumentor) so they populate Grafana's pre-built "GenAI Observability" dashboard, including token usage and per-request cost.

## Project structure

```
.
├── agent.py                        # AgentCore entrypoint: wires config, telemetry, and the assistant together
├── agent_core/
│   ├── config.py                    # Settings — all configuration read from environment variables
│   ├── researcher.py                 # ResearchAssistant — the Strands Agent wrapper
│   ├── logging_events.py             # Structured gen_ai.* request logging
│   └── telemetry/
│       ├── grafana_telemetry.py       # GrafanaTelemetry — OTel traces/metrics/logs export to Grafana Cloud
│       ├── openlit_telemetry.py       # OpenLITTelemetry — OpenLIT's Bedrock cost/usage metrics
│       └── completion_metrics.py      # CompletionMetrics — gen_ai.client.completions counter (finish_reason, incl. max_tokens)
├── requirements.txt                 # Python dependencies
├── pricing.json                     # Per-token pricing table (OpenLIT's base table + this project's exact Bedrock model IDs)
├── .env.example                     # Template for local configuration — copy to .env (gitignored)
├── .bedrock_agentcore.yaml           # AgentCore CLI project config (created by `agentcore configure`)
├── .bedrock_agentcore/
│   └── research_assistant_agent/
│       └── Dockerfile                # Container build definition (created by `agentcore configure`)
└── scripts/
    └── load_test.py                 # Invokes the deployed agent N times to generate sample traffic
```

## Prerequisites

- Python 3.12+
- An AWS account with access to Amazon Bedrock (model access enabled for the model(s) you intend to use) and Bedrock AgentCore.
- AWS credentials configured locally (`aws configure` or equivalent), with permissions to create IAM roles, ECR repositories, and AgentCore runtimes.
- Docker, Finch, or Podman installed, for local container builds (`agentcore launch --local-build`). Without one of these, `agentcore launch` falls back to building remotely via AWS CodeBuild.
- A Grafana Cloud account with an OTLP-enabled stack (if you want observability data to actually go somewhere).

## Local setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install bedrock-agentcore-starter-toolkit  # provides the `agentcore` CLI

cp .env.example .env    # then fill in your own Grafana Cloud OTLP values
```

`agent_core/config.py` loads `.env` automatically (via `python-dotenv`) for local runs. `.env` is gitignored — never commit real values to it.

## Configuration

Every configurable value is read from an environment variable — **nothing sensitive is hardcoded anywhere in the project** (not in `agent.py`, not in the Dockerfile). See [`Settings`](agent_core/config.py) for the loading logic.

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `MODEL_ID` | No | `global.amazon.nova-2-lite-v1:0` | Bedrock model used by the agent |
| `MODEL_MAX_TOKENS` | No | `4096` | Max output tokens per response |
| `OTEL_SERVICE_NAME` | No | resolved by the Strands/OTel SDK | Service name attached to all traces/metrics/logs |
| `OTEL_DEPLOYMENT_ENVIRONMENT` | No | `production` | Deployment environment label |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | **Yes** | — | Grafana Cloud OTLP gateway base URL |
| `OTEL_EXPORTER_OTLP_HEADERS` | **Yes** | — | `Authorization=Basic%20<base64 of stackID:token>` — get this from Grafana Cloud → Connections → Add new connection → OpenTelemetry (OTLP). **Secret** — never hardcode it. |

Missing a required variable raises a clear error at startup (`Settings.from_env()`) instead of failing deep inside the telemetry setup.

**Local development:** set these in `.env` (copied from `.env.example`).

**Deployed container:** these are injected at deploy time via AgentCore's native `environmentVariables`, using `agentcore launch --env KEY=VALUE` (see [step 3](#3-build-and-deploy) below) — **not** baked into the Dockerfile. `OTEL_SERVICE_NAME` and `OTEL_DEPLOYMENT_ENVIRONMENT` do ship as non-sensitive defaults in the [Dockerfile](.bedrock_agentcore/research_assistant_agent/Dockerfile), since they're plain labels rather than credentials; override them with `--env` too if needed.

### Why Grafana's pre-built dashboard needs PromQL adjustments

Every AgentCore invocation runs in a fresh, short-lived container. Each process's counters reset to zero and are exported exactly once before the container is torn down — there's no continuously-running counter for Prometheus's `rate()`/`increase()` to compute a delta from. Dashboard panels that use `rate()` or `increase()` will show **no data** or **0** even though the underlying data exists. Replace them with `last_over_time(...)` (using `$__interval` for time-series panels, `$__range` for single-value/ranking panels), summed across all per-invocation series.

### Metrics exported to Grafana

Three independent sources feed metrics into the same Grafana Cloud OTLP endpoint. [`GrafanaTelemetry`](agent_core/telemetry/grafana_telemetry.py) registers the process-wide `MeterProvider` that Strands attaches to; [`OpenLITTelemetry`](agent_core/telemetry/openlit_telemetry.py) uses its own, separate one (see that module's docstring for why); [`CompletionMetrics`](agent_core/telemetry/completion_metrics.py) is this project's own addition, layered on top of Strands' provider.

**Strands** (native to the `Agent` event loop — [`strands.telemetry.metrics.MetricsClient`](https://strandsagents.com/)):

| Metric | Type | Notes |
|---|---|---|
| `strands_event_loop_cycle_count` / `_start_cycle` / `_end_cycle` | Counter | One event-loop cycle per model turn |
| `strands_event_loop_cycle_duration` | Histogram (s) | Duration of one cycle |
| `strands_event_loop_latency` | Histogram (ms) | Bedrock's own reported `latencyMs` |
| `strands_event_loop_input_tokens` / `_output_tokens` | Histogram (token) | Per-cycle token usage |
| `strands_event_loop_cache_read_input_tokens` / `_cache_write_input_tokens` | Histogram (token) | Bedrock prompt-cache usage — not configured in this agent, so expect empty series |
| `strands_model_time_to_first_token` | Histogram (ms) | **Not a true TTFT here**: `streaming=False` means Bedrock's whole response is converted into a single synthetic "chunk" internally (`BedrockModel.convert_non_streaming_to_streaming`), so this equals total request latency |
| `strands_tool_call_count` / `_success_count` / `_error_count` | Counter | **Inert**: `ResearchAssistant` doesn't configure any tools, so these never increment |
| `strands_tool_duration` | Histogram (s) | Inert, same reason |

**OpenLIT** (Bedrock-specific, incl. per-token cost):

| Metric | Type | Notes |
|---|---|---|
| `gen_ai_client_token_usage` | Histogram | Input/output tokens, labeled by `gen_ai.token.type` |
| `gen_ai_client_operation_duration` | Histogram | Request latency; its Prometheus `_count` suffix doubles as an invocation count |
| `gen_ai_server_request_duration` | Histogram | Total server-side processing time; for a non-streaming call this also reduces to total latency |
| `gen_ai_server_time_to_first_token` | Histogram | Same non-streaming caveat as Strands' equivalent above — equals total latency, not true TTFT |
| `gen_ai_usage_cost` | Histogram (USD) | Per-request cost, computed from [`pricing.json`](pricing.json) |

**This project** (custom, since neither of the above expose `finish_reason` as a metric label):

| Metric | Type | Notes |
|---|---|---|
| `gen_ai_client_completions` | Counter | One increment per completion, labeled by `gen_ai.response.finish_reason` (`end_turn`, `max_tokens`, `stop_sequence`, ...) |

To chart the % of responses truncated by the model's `max_tokens` limit (Bedrock's Converse API `stopReason` value, confirmed in the [AWS API reference](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_ConverseResponse.html)):

```promql
sum(rate(gen_ai_client_completions_total{gen_ai_response_finish_reason="max_tokens"}[5m]))
  / sum(rate(gen_ai_client_completions_total[5m])) * 100
```

(Per the note above, swap `rate()` for `last_over_time()`/`sum()` if querying AgentCore's per-invocation series directly instead of a continuously-running scrape target.)

## Deploying to Bedrock AgentCore Runtime (CLI)

### 1. Install the AgentCore CLI

```bash
pip install bedrock-agentcore-starter-toolkit
```

### 2. Configure the AgentCore deployment

```bash
agentcore configure \
  --deployment-type container \
  --entrypoint agent.py \
  --name research_assistant_agent \
  --non-interactive
```

This generates:
- `.bedrock_agentcore.yaml` (project root) — deployment metadata: agent name, entrypoint, AWS account/region, ECR repository, execution role, memory configuration, etc.
- `.bedrock_agentcore/research_assistant_agent/Dockerfile` — the container build definition.

### 3. Build and deploy

Pass the required (and any overridden) [configuration](#configuration) variables with `--env` — they're injected into the running AgentCore Runtime, never baked into the image:

```bash
agentcore launch --local-build \
  --env OTEL_EXPORTER_OTLP_ENDPOINT="https://otlp-gateway-prod-<region>.grafana.net/otlp" \
  --env OTEL_EXPORTER_OTLP_HEADERS="Authorization=Basic%20<base64 of stackID:token>"
```

This:
1. Builds the Docker image locally with all dependencies.
2. Pushes the image to Amazon ECR.
3. Deploys the agent to Bedrock AgentCore Runtime, with the `--env` variables set as the runtime's `environmentVariables`.
4. Creates/updates the IAM execution role (Bedrock model invocation, memory, observability permissions).
5. Configures the runtime environment and CloudWatch/X-Ray observability integration.

Omit `--local-build` (just `agentcore launch`) to build remotely via AWS CodeBuild instead — useful if you don't have a local container engine installed. The `--env` flags apply either way.

### 4. Invoke the agent

```bash
# Simple test
agentcore invoke '{"prompt": "hi"}'

# Research query
agentcore invoke '{"prompt": "Explain AI Observability"}'

# Complex request
agentcore invoke '{"prompt": "Compare supervised and unsupervised learning with examples"}'
```

Response:

```json
{
  "result": "Quantum computing is a revolutionary approach to computation that..."
}
```

### 5. Generate sample traffic

To populate Grafana with traces, metrics, and logs without manually invoking the agent over and over, use the included load-test script (calls the deployed AgentCore runtime directly via `boto3`):

```bash
python scripts/load_test.py -n 20                              # 20 invocations, 0.5s apart
python scripts/load_test.py -n 50 --delay 2 --session shared   # 50 invocations sharing one session
python scripts/load_test.py -n 10 --prompts-file my_prompts.txt -v  # custom prompts, verbose output
```

The script reads the agent's ARN and region automatically from `.bedrock_agentcore.yaml`, so it always targets whatever is currently deployed.

### Redeploying after code changes

Re-run `agentcore launch --local-build` (with the same `--env` flags) any time you change `agent.py`, `agent_core/`, `requirements.txt`, `pricing.json`, or the Dockerfile. It rebuilds the image and updates the existing runtime in place.

## Tearing down the deployment

`agentcore destroy` removes the AWS resources created for an agent:

- Bedrock AgentCore endpoint and agent runtime
- ECR images in the agent's repository (the repository itself is kept unless `--delete-ecr-repo` is passed)
- The CodeBuild project
- The Bedrock AgentCore Memory resource
- The IAM execution role (only if no other agent is using it)

This is destructive and cannot be undone. Always preview first:

```bash
agentcore destroy --agent research_assistant_agent --dry-run
```

Once you've confirmed the preview looks right, run it for real:

```bash
agentcore destroy --agent research_assistant_agent
```

Useful flags:

| Flag | Effect |
|---|---|
| `--dry-run` | Show what would be destroyed without deleting anything |
| `--force` | Skip the confirmation prompt |
| `--delete-ecr-repo` | Also delete the ECR repository itself, not just the images in it |

This does **not** remove local files (`.bedrock_agentcore.yaml`, the Dockerfile, `pricing.json`, etc.) or the Grafana Cloud configuration — only the AWS-side resources.
