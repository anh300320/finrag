from collections.abc import AsyncIterator

import anthropic
from finrag_core.config import Settings

# Server-side refusal fallback: if the primary model declines (safety
# classifier), the API re-runs the request on a fallback model in the same call.
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLMRefusalError(Exception):
    pass


class LLMClient:
    def __init__(self, settings: Settings):
        # Credentials: ANTHROPIC_API_KEY, or a profile from `ant auth login`.
        self.client = anthropic.AsyncAnthropic()
        self.settings = settings

    async def stream_answer(self, system: str, user_message: str) -> AsyncIterator[str]:
        s = self.settings
        async with self.client.beta.messages.stream(
            model=s.llm_model,
            max_tokens=s.llm_max_tokens,
            thinking={"type": "adaptive"},
            output_config={"effort": s.llm_effort},
            betas=[FALLBACK_BETA],
            fallbacks="default",
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": user_message}],
        ) as stream:
            async for text in stream.text_stream:
                yield text
            final = await stream.get_final_message()

        if final.stop_reason == "refusal":
            raise LLMRefusalError("The model declined to answer this request.")
        if final.stop_reason == "max_tokens":
            yield "\n\n[Answer truncated: reached max_tokens]"
