"""Gemma 4 ASR backend (via Ollama).

Gemma 4 E2B/E4B ship with a built-in audio encoder. Ollama's chat API
exposes media via the `images` field — empirically (verified on
gemma4:e2b, May 2026) it accepts both image and audio bytes and routes
them through the appropriate encoder based on content sniffing.

This module wraps that capability behind the same async interface as
Transcriber so the orchestrator can swap engines without caring which
one is loaded.
"""
from __future__ import annotations

import asyncio
import base64
import io
import uuid
import wave
from dataclasses import dataclass

import numpy as np
import ollama

from app.asr import Segment


# Minimal transcription prompt — empirically the bare prompt produces the
# most accurate transcripts. Longer prompts with examples or extra constraints
# dilute attention on small (4B-class) multimodal models and can prime
# hallucinations. Punctuation/casing is left to the optional cleanup pass.
ASR_PROMPT = "Transcribe this audio verbatim. Output only the transcription."

# Optional second-pass cleanup — runs in a separate, text-only call if enabled.
# Kept simple. Doesn't see the audio, so it can't hallucinate words that
# weren't transcribed; it can only fix surface formatting.
CLEANUP_PROMPT = (
    "You will receive a verbatim speech transcription that may lack "
    "punctuation, capitalization, or contain minor mis-spellings of proper "
    "nouns. Add proper sentence punctuation and capitalization. Do NOT "
    "add or remove any words or change meaning. Output only the cleaned "
    "transcription with no commentary."
)


@dataclass
class GemmaASRConfig:
    model: str = "gemma4:e2b"
    host: str = "http://localhost:11434"
    sample_rate: int = 16000


class GemmaTranscriber:
    """Transcribe audio via Gemma 4's built-in audio encoder over Ollama.

    Drop-in replacement for Transcriber: same async transcribe(audio) -> [Segment].
    """

    def __init__(
        self,
        model: str = "gemma4:e2b",
        host: str = "http://localhost:11434",
        cleanup_pass: bool = False,
        # keep_alive=0 → Ollama unloads the model immediately after the call.
        # On 16 GB Macs running a separate summarizer model (e.g. gemma2:2b),
        # this prevents stacking two Gemmas in memory at once.
        # Pass -1 to keep the model loaded indefinitely (faster, more memory).
        keep_alive: int = 0,
    ) -> None:
        self.model = model
        self.client = ollama.AsyncClient(host=host)
        self.sample_rate = 16000
        self.cleanup_pass = cleanup_pass
        self.keep_alive = keep_alive

    async def warmup(self) -> None:
        return None

    async def transcribe(self, audio: np.ndarray) -> list[Segment]:
        wav_b64 = _audio_to_wav_b64(audio, self.sample_rate)
        try:
            r = await self.client.chat(
                model=self.model,
                messages=[{
                    "role": "user",
                    "content": ASR_PROMPT,
                    "images": [wav_b64],  # Ollama uses `images` as media field
                }],
                # Slightly above zero — pure 0.0 can cause greedy-decoding
                # artifacts on multimodal models. Stays deterministic enough.
                options={"temperature": 0.1},
                keep_alive=self.keep_alive,
            )
            text = (r.get("message", {}).get("content") or "").strip()
            text = _strip_wrapping(text)
            if not text:
                return []

            if self.cleanup_pass:
                text = await self._cleanup(text)

            duration = float(len(audio)) / self.sample_rate
            return [Segment(
                id=uuid.uuid4().hex,
                text=text,
                start_ts=0.0,
                end_ts=duration,
                avg_logprob=0.0,
            )]
        except Exception as e:
            err_msg = str(e)
            # Friendlier message for the well-known OOM symptom
            if "model runner" in err_msg or "status code: 500" in err_msg:
                err_msg = (
                    "Gemma 4 ran out of memory. Try a shorter utterance, close "
                    "other apps, or switch ASR engine back to Whisper in Settings."
                )
            return [Segment(
                id=uuid.uuid4().hex,
                text=f"[Gemma ASR failed: {err_msg}]",
                start_ts=0.0,
                end_ts=0.0,
                avg_logprob=-99.0,
            )]

    async def _cleanup(self, raw_text: str) -> str:
        """Optional second pass: text-only call to fix punctuation + casing.
        Doesn't see the audio so it cannot hallucinate new words."""
        try:
            r = await self.client.chat(
                model=self.model,
                messages=[
                    {"role": "system", "content": CLEANUP_PROMPT},
                    {"role": "user", "content": raw_text},
                ],
                options={"temperature": 0.1, "num_predict": 256},
            )
            cleaned = (r.get("message", {}).get("content") or "").strip()
            cleaned = _strip_wrapping(cleaned)
            return cleaned or raw_text
        except Exception:
            return raw_text


def _audio_to_wav_b64(audio: np.ndarray, sample_rate: int = 16000) -> str:
    """Convert a float32 mono [-1, 1] array to base64-encoded PCM WAV bytes."""
    if audio.dtype != np.float32:
        audio = audio.astype(np.float32)
    # clip just in case
    audio = np.clip(audio, -1.0, 1.0)
    int16 = (audio * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)  # int16 = 2 bytes
        w.setframerate(sample_rate)
        w.writeframes(int16.tobytes())
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _strip_wrapping(text: str) -> str:
    """Remove leading/trailing quotes or label prefixes the model sometimes adds."""
    text = text.strip()
    # Strip enclosing quotes
    if len(text) >= 2 and text[0] in ('"', "'") and text[-1] == text[0]:
        text = text[1:-1].strip()
    # Strip leading "Transcription:" / "Transcript:" labels
    for prefix in ("transcription:", "transcript:", "audio:"):
        if text.lower().startswith(prefix):
            text = text[len(prefix):].strip()
            break
    return text
