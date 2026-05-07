"""PromptForge — streaming prompt-engineering operations via Ollama.

Four operations:
- forge:     dictation → polished prompt (low temperature)
- reroll:    same dictation → DIFFERENT prompt (high temperature, explicit
             instruction to take a different angle)
- refine:    current prompt + operation (efficient | embellish) → new prompt
"""
from __future__ import annotations

import re
from typing import AsyncIterator

import ollama

from app.prompts import build_forge_prompt, build_refine_prompt


# Strip markdown that should never appear in prompts (especially image mode).
_MARKDOWN_RE = re.compile(r"(\*\*|__|^[#\-*]\s+)", re.MULTILINE)


def strip_markdown(text: str) -> str:
    return _MARKDOWN_RE.sub("", text)


REROLL_USER_PREAMBLE = (
    "Generate a DIFFERENT version of the prompt for this idea. Take a "
    "different angle, structure, or emphasis from the obvious reading. "
    "The user has already seen one prompt and wants a fresh perspective.\n\n"
    "DICTATION:\n{transcript}"
)


REFINE_USER_TEMPLATE = (
    "ORIGINAL DICTATION:\n{transcript}\n\n"
    "CURRENT PROMPT:\n{prompt}\n\n"
    "Apply the operation now. Output only the new prompt."
)


class PromptForge:
    def __init__(
        self,
        model: str = "gemma2:2b",
        host: str = "http://localhost:11434",
    ) -> None:
        self.model = model
        self.client = ollama.AsyncClient(host=host)

    async def warmup(self) -> None:
        try:
            async for _ in await self.client.chat(
                model=self.model,
                messages=[{"role": "user", "content": "ok"}],
                stream=True,
                options={"temperature": 0.1, "num_predict": 1},
            ):
                pass
        except Exception:
            pass

    async def forge(
        self,
        transcript: str,
        mode: str,
        length: str,
    ) -> AsyncIterator[str]:
        system = build_forge_prompt(mode, length)
        async for chunk in await self.client.chat(
            model=self.model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": transcript},
            ],
            stream=True,
            options={"temperature": 0.3},
        ):
            content = chunk["message"]["content"]
            if content:
                yield content

    async def reroll(
        self,
        transcript: str,
        mode: str,
        length: str,
    ) -> AsyncIterator[str]:
        system = build_forge_prompt(mode, length)
        user = REROLL_USER_PREAMBLE.format(transcript=transcript)
        async for chunk in await self.client.chat(
            model=self.model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            stream=True,
            options={"temperature": 0.7, "top_p": 0.9},
        ):
            content = chunk["message"]["content"]
            if content:
                yield content

    async def refine(
        self,
        prompt: str,
        operation: str,
        transcript: str,
        mode: str,
        length: str,
    ) -> AsyncIterator[str]:
        system = build_refine_prompt(operation, mode, length)
        user = REFINE_USER_TEMPLATE.format(transcript=transcript, prompt=prompt)
        async for chunk in await self.client.chat(
            model=self.model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            stream=True,
            options={"temperature": 0.3},
        ):
            content = chunk["message"]["content"]
            if content:
                yield content
