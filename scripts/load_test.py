#!/usr/bin/env python3
"""Invoke the deployed AgentCore agent repeatedly to generate sample
traffic, populating Grafana traces/metrics/logs for testing.

Usage:
    python scripts/load_test.py -n 20
    python scripts/load_test.py -n 50 --delay 2 --session shared
    python scripts/load_test.py -n 10 --prompts-file my_prompts.txt -v
"""

import argparse
import json
import random
import time
import uuid
from pathlib import Path

import boto3
import yaml

CONFIG_PATH = Path(__file__).resolve().parent.parent / ".bedrock_agentcore.yaml"

DEFAULT_PROMPTS = [
    "Dame un dato curioso sobre el espacio.",
    "¿Cuál es la diferencia entre machine learning supervisado y no supervisado?",
    "Dame un dato curioso sobre los océanos.",
    "Explica brevemente qué es la fotosíntesis.",
    "Dame 3 tips para mejorar la productividad trabajando desde casa.",
    "¿Cuáles son los planetas del sistema solar?",
    "Dame un dato curioso sobre los volcanes.",
    "¿Qué son los agujeros negros?",
    "Dame un dato curioso sobre las abejas.",
    "Explica brevemente cómo funciona la energía solar.",
    "Dame un dato curioso sobre los pulpos.",
    "¿Cuál es la diferencia entre TCP y UDP?",
    "Dame un dato curioso sobre los dinosaurios.",
    "¿Cómo funciona la fotosíntesis en plantas acuáticas?",
    "Dame un dato curioso sobre el cerebro humano.",
]


def load_agent_arn(qualifier_override: str | None) -> tuple[str, str]:
    """Read the deployed agent's ARN and AWS region from
    `.bedrock_agentcore.yaml`. Exits with an error if the agent hasn't been
    deployed yet."""
    config = yaml.safe_load(CONFIG_PATH.read_text())
    default_agent = config["default_agent"]
    agent_config = config["agents"][default_agent]
    region = agent_config["aws"]["region"]
    arn = agent_config["bedrock_agentcore"]["agent_arn"]
    if not arn:
        raise SystemExit(
            f"No agent_arn found for '{default_agent}' in {CONFIG_PATH}. "
            "Deploy the agent first with: agentcore launch"
        )
    return arn, region


def load_prompts(prompts_file: str | None) -> list[str]:
    """Return the prompts to use: one per line from `prompts_file` if given,
    otherwise the built-in default list."""
    if not prompts_file:
        return DEFAULT_PROMPTS
    lines = Path(prompts_file).read_text().splitlines()
    prompts = [line.strip() for line in lines if line.strip()]
    if not prompts:
        raise SystemExit(f"No prompts found in {prompts_file}")
    return prompts


def invoke_once(client, agent_arn: str, session_id: str, prompt: str) -> tuple[bool, float, str]:
    """Invoke the deployed agent once with `prompt`. Returns
    (success, elapsed_seconds, response_body_or_error_message)."""
    payload = json.dumps({"prompt": prompt}).encode("utf-8")
    start = time.monotonic()
    try:
        result = client.invoke_agent_runtime(
            agentRuntimeArn=agent_arn,
            runtimeSessionId=session_id,
            payload=payload,
        )
        elapsed = time.monotonic() - start
        body = result["response"].read().decode("utf-8")
        return True, elapsed, body
    except Exception as exc:  # noqa: BLE001 - report any failure and keep going
        elapsed = time.monotonic() - start
        return False, elapsed, str(exc)


def main() -> None:
    """Parse CLI args and run the configured number of load-test
    invocations against the deployed agent, printing a summary at the end."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("-n", "--count", type=int, default=10, help="Number of invocations to make (default: 10)")
    parser.add_argument("--delay", type=float, default=0.5, help="Seconds to wait between invocations (default: 0.5)")
    parser.add_argument(
        "--session",
        choices=["new", "shared"],
        default="new",
        help="'new' uses a fresh session per call (default), 'shared' reuses one session for all calls",
    )
    parser.add_argument("--prompts-file", help="Path to a text file with one prompt per line (default: built-in list)")
    parser.add_argument("--shuffle", action="store_true", help="Shuffle the prompt order")
    parser.add_argument("-v", "--verbose", action="store_true", help="Print each response body")
    args = parser.parse_args()

    agent_arn, region = load_agent_arn(None)
    prompts = load_prompts(args.prompts_file)
    if args.shuffle:
        random.shuffle(prompts)

    client = boto3.client("bedrock-agentcore", region_name=region)
    shared_session_id = str(uuid.uuid4())

    print(f"Agent ARN: {agent_arn}")
    print(f"Region: {region}")
    print(f"Invocations: {args.count} | delay: {args.delay}s | session mode: {args.session}")
    print("-" * 70)

    successes = 0
    failures = 0
    latencies: list[float] = []

    for i in range(args.count):
        prompt = prompts[i % len(prompts)]
        session_id = shared_session_id if args.session == "shared" else str(uuid.uuid4())

        ok, elapsed, body = invoke_once(client, agent_arn, session_id, prompt)
        latencies.append(elapsed)

        status = "OK  " if ok else "FAIL"
        print(f"[{i + 1}/{args.count}] {status} ({elapsed:.2f}s) prompt={prompt[:60]!r}")
        if ok:
            successes += 1
            if args.verbose:
                print(f"    -> {body[:300]}")
        else:
            failures += 1
            print(f"    -> error: {body[:300]}")

        if i < args.count - 1:
            time.sleep(args.delay)

    print("-" * 70)
    avg_latency = sum(latencies) / len(latencies) if latencies else 0
    print(f"Done. {successes} succeeded, {failures} failed. Avg latency: {avg_latency:.2f}s")


if __name__ == "__main__":
    main()
