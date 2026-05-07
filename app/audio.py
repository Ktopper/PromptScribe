"""Microphone capture + Silero VAD + ring buffer.

Captures 16 kHz mono int16 audio in 32 ms blocks, runs each block through
Silero-VAD, and emits complete utterances to an async callback. A pre-roll
deque captures the ~128 ms preceding the first voiced block so leading
consonants are not clipped.
"""
from __future__ import annotations

import asyncio
import queue
import threading
from collections import deque
from dataclasses import dataclass
from typing import Awaitable, Callable

import numpy as np
import sounddevice as sd
import torch

SAMPLE_RATE = 16_000
BLOCK_SAMPLES = 512  # 32 ms at 16 kHz
PREROLL_BLOCKS = 4   # ~128 ms captured before VAD trips


@dataclass
class VadConfig:
    threshold: float = 0.5
    silence_ms: int = 800
    min_utterance_ms: int = 1500


def load_silero_vad() -> torch.nn.Module:
    """Load Silero-VAD via torch.hub. First call downloads ~2 MB to ~/.cache/torch."""
    model, _utils = torch.hub.load(
        "snakers4/silero-vad",
        "silero_vad",
        trust_repo=True,
        verbose=False,
    )
    model.eval()
    return model


class AudioIngestor:
    """Drives the mic, runs VAD, emits utterances and per-block VAD levels."""

    def __init__(
        self,
        on_utterance: Callable[[np.ndarray], Awaitable[None]],
        on_vad_level: Callable[[float, bool], Awaitable[None]],
        loop: asyncio.AbstractEventLoop,
        cfg: VadConfig | None = None,
    ) -> None:
        self.on_utterance = on_utterance
        self.on_vad_level = on_vad_level
        self.loop = loop
        self.cfg = cfg or VadConfig()
        self.vad = load_silero_vad()

        self._raw_q: queue.Queue[np.ndarray] = queue.Queue(maxsize=64)
        self._stream: sd.InputStream | None = None
        self._worker: threading.Thread | None = None
        self._running = False
        self._muted = False  # half-duplex flag set by orchestrator during TTS

    def mute(self, muted: bool) -> None:
        """Suspend or resume mic ingestion. Called by the orchestrator
        around TTS playback to prevent feedback loops."""
        self._muted = muted

    def start(self) -> None:
        self._running = True
        self._stream = sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="int16",
            blocksize=BLOCK_SAMPLES,
            callback=self._sd_callback,
        )
        self._stream.start()
        self._worker = threading.Thread(target=self._consume, daemon=True)
        self._worker.start()

    def stop(self) -> None:
        self._running = False
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        if self._worker is not None:
            self._worker.join(timeout=2.0)
            self._worker = None

    # PortAudio thread — must be lightweight. Just enqueue raw blocks.
    def _sd_callback(self, indata, frames, time_info, status):  # noqa: D401
        if status:
            print(f"[audio] PortAudio status: {status}")
        if self._muted:
            return
        block = indata[:, 0].copy()  # (frames, 1) int16 -> (frames,) int16
        try:
            self._raw_q.put_nowait(block)
        except queue.Full:
            pass  # drop block under pressure

    def _consume(self) -> None:
        preroll: deque[np.ndarray] = deque(maxlen=PREROLL_BLOCKS)
        active: list[np.ndarray] = []
        speaking = False
        silence_blocks = 0
        silence_block_threshold = max(
            1, self.cfg.silence_ms * SAMPLE_RATE // 1000 // BLOCK_SAMPLES
        )

        while self._running:
            try:
                block = self._raw_q.get(timeout=0.5)
            except queue.Empty:
                continue

            f32 = block.astype(np.float32) / 32768.0
            with torch.no_grad():
                prob = float(self.vad(torch.from_numpy(f32), SAMPLE_RATE).item())
            is_voice = prob >= self.cfg.threshold

            asyncio.run_coroutine_threadsafe(
                self.on_vad_level(prob, is_voice), self.loop
            )

            if not speaking:
                preroll.append(block)
                if is_voice:
                    speaking = True
                    silence_blocks = 0
                    active = list(preroll) + [block]
                    preroll.clear()
            else:
                active.append(block)
                if is_voice:
                    silence_blocks = 0
                else:
                    silence_blocks += 1
                    if silence_blocks >= silence_block_threshold:
                        utterance_int16 = np.concatenate(active)
                        utterance = utterance_int16.astype(np.float32) / 32768.0
                        active = []
                        speaking = False
                        silence_blocks = 0
                        duration_ms = len(utterance) / SAMPLE_RATE * 1000
                        if duration_ms >= self.cfg.min_utterance_ms:
                            asyncio.run_coroutine_threadsafe(
                                self.on_utterance(utterance), self.loop
                            )
