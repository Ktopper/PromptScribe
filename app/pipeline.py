"""PromptScribe orchestrator.

Captures audio, transcribes utterances into a session transcript, and runs
prompt-engineering operations on demand. Sessions persist to disk.

Behavior model: identical to EchoScribe v2 — transcription happens per
utterance into self.transcript; "forge" / "reroll" / "refine" run only on
explicit user request OR auto-forge-on-stop.
"""
from __future__ import annotations

import asyncio
from dataclasses import asdict
from datetime import datetime
from typing import Awaitable, Callable

import numpy as np

from app import sessions
from app.asr import Segment, Transcriber
from app.audio import AudioIngestor, VadConfig
from app.llm import PromptForge, strip_markdown
from app.prompts import VALID_LENGTHS, VALID_MODES


SendFn = Callable[[dict], Awaitable[None]]


class PromptForgeOrchestrator:
    def __init__(
        self,
        send: SendFn,
        *,
        transcriber: Transcriber,
        forge: PromptForge,
        mode: str = "general",
        length: str = "medium",
        auto_forge_on_stop: bool = True,
        vad_cfg: VadConfig | None = None,
        client_settings: dict | None = None,
    ) -> None:
        self.send = send
        self.mode = mode if mode in VALID_MODES else "general"
        self.length = length if length in VALID_LENGTHS else "medium"
        self.auto_forge_on_stop = auto_forge_on_stop
        self.vad_cfg = vad_cfg or VadConfig()
        self.transcriber = transcriber
        self.forger = forge

        self.utterance_q: asyncio.Queue[np.ndarray] = asyncio.Queue()
        self._tasks: list[asyncio.Task] = []
        self._ingestor: AudioIngestor | None = None
        self._is_forging = False
        self._stopped = False

        self.session = sessions.StoredSession(
            mode=self.mode,
            length=self.length,
            settings=client_settings or {},
        )

    @property
    def transcript_text(self) -> str:
        return " ".join(s.get("text", "") for s in self.session.transcript).strip()

    @property
    def last_prompt(self) -> str:
        return self.session.prompts[-1].text if self.session.prompts else ""

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        self._ingestor = AudioIngestor(
            on_utterance=self._on_utterance,
            on_vad_level=self._on_vad,
            loop=loop,
            cfg=self.vad_cfg,
        )
        self._ingestor.start()
        self._tasks = [asyncio.create_task(self._cognitive_loop())]
        await self.send({
            "type": "session_started",
            "session_id": self.session.id,
            "mode": self.mode,
            "length": self.length,
        })

    async def stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True

        if self.auto_forge_on_stop and self.transcript_text and not self._is_forging:
            try:
                await self.forge_now()
            except Exception as e:
                await self.send({
                    "type": "error",
                    "code": "AUTOFORGE_FAILED",
                    "message": str(e),
                })

        if self._ingestor is not None:
            self._ingestor.stop()
            self._ingestor = None
        for t in self._tasks:
            t.cancel()
        for t in self._tasks:
            try:
                await t
            except asyncio.CancelledError:
                pass
        self._tasks = []

        self.session.ended_at = datetime.now().isoformat(timespec="seconds")
        if self.session.transcript:
            try:
                sessions.save(self.session)
                await self.send({
                    "type": "session_saved",
                    "session_id": self.session.id,
                })
            except Exception as e:
                await self.send({
                    "type": "error",
                    "code": "SAVE_FAILED",
                    "message": str(e),
                })

    def update_vad(self, silence_ms: int | None = None, threshold: float | None = None) -> None:
        if silence_ms is not None:
            self.vad_cfg.silence_ms = max(100, min(5000, silence_ms))
        if threshold is not None:
            self.vad_cfg.threshold = max(0.1, min(0.95, threshold))
        if self._ingestor is not None:
            self._ingestor.cfg = self.vad_cfg

    def set_mode(self, mode: str) -> None:
        if mode in VALID_MODES:
            self.mode = mode
            self.session.mode = mode

    def set_length(self, length: str) -> None:
        if length in VALID_LENGTHS:
            self.length = length
            self.session.length = length

    async def clear_transcript(self) -> None:
        self.session.transcript.clear()
        self.session.prompts.clear()
        await self.send({"type": "transcript_cleared"})

    # ─── Operations ─────────────────────────────────────────────────────

    async def forge_now(self) -> None:
        await self._run_operation("forge")

    async def reroll_now(self) -> None:
        await self._run_operation("reroll")

    async def refine_now(self, operation: str) -> None:
        if operation not in ("efficient", "embellish"):
            await self.send({
                "type": "error",
                "code": "BAD_OPERATION",
                "message": f"Unknown refine operation: {operation}",
            })
            return
        if not self.last_prompt:
            await self.send({
                "type": "error",
                "code": "NO_PROMPT",
                "message": "Forge a prompt first before refining it.",
            })
            return
        await self._run_operation(operation)

    async def _run_operation(self, operation: str) -> None:
        if self._is_forging:
            return
        transcript = self.transcript_text
        if not transcript:
            await self.send({
                "type": "error",
                "code": "EMPTY_TRANSCRIPT",
                "message": "Nothing to forge yet — say something first.",
            })
            return

        self._is_forging = True
        try:
            if operation == "forge":
                token_iter = self.forger.forge(transcript, self.mode, self.length)
            elif operation == "reroll":
                token_iter = self.forger.reroll(transcript, self.mode, self.length)
            else:  # efficient | embellish
                token_iter = self.forger.refine(
                    self.last_prompt, operation, transcript, self.mode, self.length
                )

            text = await self._stream_tokens(token_iter)
            text = self._post_process(text)
            self._record_prompt(text, operation)
            await self.send({
                "type": "prompt_complete",
                "text": text,
                "operation": operation,
                "mode": self.mode,
                "length": self.length,
            })
        except Exception as e:
            await self.send({
                "type": "error",
                "code": "FORGE_FAILED",
                "message": str(e),
            })
        finally:
            self._is_forging = False

    async def _stream_tokens(self, token_iter) -> str:
        pieces: list[str] = []
        async for tok in token_iter:
            pieces.append(tok)
            await self.send({"type": "prompt_token", "delta": tok})
        return "".join(pieces).strip()

    def _post_process(self, text: str) -> str:
        # In image mode, strip any markdown that leaked through.
        if self.mode == "image":
            return strip_markdown(text)
        return text

    def _record_prompt(self, text: str, operation: str) -> None:
        if not text.strip():
            return
        stored = sessions.StoredPrompt(
            text=text,
            operation=operation,
            mode=self.mode,
            length=self.length,
            ts=datetime.now().isoformat(timespec="seconds"),
        )
        self.session.prompts.append(stored)
        if self.session.transcript:
            try:
                sessions.save(self.session)
            except Exception:
                pass

    # ─── Ingestor callbacks ─────────────────────────────────────────────

    async def _on_utterance(self, audio: np.ndarray) -> None:
        await self.utterance_q.put(audio)

    async def _on_vad(self, prob: float, is_voice: bool) -> None:
        await self.send({"type": "vad", "level": prob, "speaking": is_voice})

    async def _cognitive_loop(self) -> None:
        while True:
            audio = await self.utterance_q.get()
            try:
                segments = await self.transcriber.transcribe(audio)
            except Exception as e:
                await self.send({
                    "type": "error",
                    "code": "WHISPER_FAILED",
                    "message": str(e),
                })
                continue
            for seg in segments:
                self.session.transcript.append(asdict(seg))
                await self.send({
                    "type": "segment",
                    "id": seg.id,
                    "text": seg.text,
                    "start_ts": seg.start_ts,
                    "end_ts": seg.end_ts,
                    "avg_logprob": seg.avg_logprob,
                })
