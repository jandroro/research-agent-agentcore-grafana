"""The research assistant itself: a single Strands Agent backed by a Bedrock
model."""

from strands import Agent
from strands.models import BedrockModel

from .config import Settings

SYSTEM_PROMPT = (
    "You are a knowledgeable research assistant who answers clearly and "
    "cites facts when relevant. Provide helpful, accurate answers, with "
    "concise summaries."
)


class ResearchAssistant:
    """A single Strands `Agent`, configured as a research assistant, backed
    by a Bedrock model."""

    def __init__(self, settings: Settings):
        """Build the underlying Bedrock model and Strands Agent from
        `settings`."""
        model = BedrockModel(
            model_id=settings.model_id,
            streaming=False,
            max_tokens=settings.max_tokens,
        )
        self.model_id = settings.model_id
        self._agent = Agent(model=model, system_prompt=SYSTEM_PROMPT)

    def ask(self, prompt: str):
        """Send `prompt` to the agent and return its result."""
        return self._agent(prompt)
