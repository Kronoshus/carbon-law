"""Which model answers the characters: AI_PROVIDER=anthropic uses the Anthropic key, with Beam as the fallback when that
call fails; anything else (the default) uses Beam alone. Drafting stays on Beam (aprende/drafts.py)."""

import os

from ai import ModelError


class FallbackClient:
    def __init__(self, primary, fallback):
        self.primary, self.fallback = primary, fallback

    @property
    def model(self):
        return self.primary.model

    async def complete(self, system, messages, max_tokens, *, purpose, temperature=None):
        try:
            return await self.primary.complete(system, messages, max_tokens, purpose=purpose, temperature=temperature)
        except ModelError:
            return await self.fallback.complete(system, messages, max_tokens, purpose=purpose, temperature=temperature)


def chat_client():
    from ai.beam import BeamClient
    if os.environ.get("AI_PROVIDER") == "anthropic":
        from ai.claude import AnthropicClient
        return FallbackClient(AnthropicClient(), BeamClient())
    return BeamClient()
