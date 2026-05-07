"""Faster-Whisper wrapper, configured for Apple Silicon CPU + INT8.

On Apple Silicon, device="cpu" with compute_type="int8" is the sweet spot:
CTranslate2's Metal support exists but adds latency for short utterances.
"""
from __future__ import annotations

import asyncio
import os
import uuid
from dataclasses import dataclass

import numpy as np
from faster_whisper import WhisperModel


@dataclass
class Segment:
    id: str
    text: str
    start_ts: float
    end_ts: float
    avg_logprob: float


class Transcriber:
    def __init__(self, model_name: str = "distil-medium.en") -> None:
        self.model = WhisperModel(
            model_name,
            device="cpu",
            compute_type="int8",
            cpu_threads=os.cpu_count() or 8,
            num_workers=1,
        )

    async def warmup(self) -> None:
        """Run a 1-second dummy through the model so the first real
        utterance isn't slow."""
        dummy = np.zeros(16_000, dtype=np.float32)
        await asyncio.to_thread(self._sync_transcribe, dummy)

    async def transcribe(self, audio: np.ndarray) -> list[Segment]:
        return await asyncio.to_thread(self._sync_transcribe, audio)

    def _sync_transcribe(self, audio: np.ndarray) -> list[Segment]:
        segments_iter, _info = self.model.transcribe(
            audio,
            beam_size=5,
            vad_filter=False,                  # already gated upstream by Silero
            condition_on_previous_text=False,  # avoid hallucinated continuations
            language="en",
            word_timestamps=False,
        )
        out: list[Segment] = []
        for s in segments_iter:
            out.append(Segment(
                id=uuid.uuid4().hex,
                text=s.text.strip(),
                start_ts=s.start,
                end_ts=s.end,
                avg_logprob=s.avg_logprob,
            ))
        return out
