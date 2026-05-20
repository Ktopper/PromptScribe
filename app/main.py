"""PromptScribe FastAPI server: WS pipeline, session API, static UI.

Default port: 8001 (so it can run alongside EchoScribe on 8000).
"""
from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import sessions
from app.asr import Transcriber
from app.asr_gemma import GemmaTranscriber
from app.audio import VadConfig
from app.llm import PromptForge
from app.pipeline import PromptForgeOrchestrator
from app.prompts import VALID_LENGTHS, VALID_MODES

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"

logger = logging.getLogger("promptscribe")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s | %(message)s")

# Module-level singletons populated at startup.
_TRANSCRIBER: Transcriber | None = None
_GEMMA_ASR: GemmaTranscriber | None = None
_FORGER: PromptForge | None = None

DEFAULT_WHISPER = "distil-medium.en"
DEFAULT_OLLAMA = "gemma4:e2b"

# Cache PromptForge instances per model so we don't reinit on every session.
_FORGE_CACHE: dict[str, PromptForge] = {}


def _get_forger(model: str) -> PromptForge:
    if model not in _FORGE_CACHE:
        _FORGE_CACHE[model] = PromptForge(model)
    return _FORGE_CACHE[model]


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _TRANSCRIBER, _GEMMA_ASR, _FORGER
    logger.info("Loading Whisper (%s)…", DEFAULT_WHISPER)
    _TRANSCRIBER = Transcriber(DEFAULT_WHISPER)
    await _TRANSCRIBER.warmup()
    logger.info("Whisper ready.")

    logger.info("Pinging Ollama (%s)…", DEFAULT_OLLAMA)
    _FORGER = PromptForge(DEFAULT_OLLAMA)
    _FORGE_CACHE[DEFAULT_OLLAMA] = _FORGER
    await _FORGER.warmup()
    logger.info("PromptForge warm.")

    _GEMMA_ASR = GemmaTranscriber("gemma4:e2b")
    logger.info("Gemma 4 ASR backend ready (loads on demand).")

    logger.info("PromptScribe ready on http://localhost:8001")
    yield
    logger.info("Shutting down.")


app = FastAPI(title="PromptScribe", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/health")
async def health():
    import ollama
    try:
        ollama.Client().list()
        ollama_ok = True
    except Exception:
        ollama_ok = False
    return {
        "ollama": ollama_ok,
        "whisper_loaded": _TRANSCRIBER is not None,
        "gemma_asr_loaded": _GEMMA_ASR is not None,
        "forger_loaded": _FORGER is not None,
    }


# ─── Sessions API ───────────────────────────────────────────────────────

@app.get("/api/sessions")
async def list_sessions():
    return JSONResponse(sessions.list_summaries())


@app.get("/api/sessions/{session_id}")
async def get_session(session_id: str):
    s = sessions.load(session_id)
    if s is None:
        raise HTTPException(404, "Session not found")
    return s.to_json()


@app.delete("/api/sessions/{session_id}")
async def delete_session(session_id: str):
    if not sessions.delete(session_id):
        raise HTTPException(404, "Session not found")
    return {"deleted": session_id}


# ─── WebSocket pipeline ────────────────────────────────────────────────

@app.websocket("/ws")
async def ws(websocket: WebSocket) -> None:
    await websocket.accept()
    orchestrator: PromptForgeOrchestrator | None = None

    async def send(msg: dict) -> None:
        try:
            await websocket.send_text(json.dumps(msg))
        except Exception:
            pass

    async def need_orch() -> bool:
        if orchestrator is None:
            await send({
                "type": "error",
                "code": "NO_ACTIVE_SESSION",
                "message": "Click record to start a session first.",
            })
            return False
        return True

    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                await send({"type": "error", "code": "BAD_JSON", "message": raw[:200]})
                continue
            mtype = msg.get("type")

            if mtype == "start_session":
                client_settings = msg.get("settings", {}) or {}
                if _TRANSCRIBER is None or _FORGER is None:
                    await send({
                        "type": "error",
                        "code": "NOT_READY",
                        "message": "Models not loaded. Check server logs and /api/health.",
                    })
                    continue
                if orchestrator is not None:
                    try:
                        await orchestrator.stop()
                    except Exception:
                        logger.exception("error stopping previous orchestrator")
                    orchestrator = None
                try:
                    asr_engine = client_settings.get("asr_engine", "whisper")
                    transcriber = _GEMMA_ASR if asr_engine == "gemma4" else _TRANSCRIBER
                    forge_model = client_settings.get("ollama_model", DEFAULT_OLLAMA)
                    forger = _get_forger(forge_model)
                    orchestrator = PromptForgeOrchestrator(
                        send=send,
                        transcriber=transcriber,
                        forge=forger,
                        mode=client_settings.get("mode", "general"),
                        length=client_settings.get("length", "medium"),
                        auto_forge_on_stop=client_settings.get("auto_forge_on_stop", True),
                        vad_cfg=VadConfig(
                            silence_ms=int(client_settings.get("silence_ms", 800)),
                            threshold=float(client_settings.get("vad_threshold", 0.5)),
                        ),
                        client_settings=client_settings,
                    )
                    await orchestrator.start()
                except Exception as e:
                    logger.exception("start_session failed")
                    await send({"type": "error", "code": "START_FAILED", "message": str(e)})
                    orchestrator = None

            elif mtype == "stop_session":
                if not await need_orch(): continue
                await orchestrator.stop()
                await send({"type": "session_stopped"})

            elif mtype == "forge_prompt":
                if not await need_orch(): continue
                await orchestrator.forge_now()

            elif mtype == "reroll_prompt":
                if not await need_orch(): continue
                await orchestrator.reroll_now()

            elif mtype == "refine_prompt":
                if not await need_orch(): continue
                op = msg.get("operation", "")
                await orchestrator.refine_now(op)

            elif mtype == "set_mode":
                if not await need_orch(): continue
                m = msg.get("mode", "")
                if m in VALID_MODES:
                    orchestrator.set_mode(m)
                    await send({"type": "mode_changed", "mode": m})

            elif mtype == "set_length":
                if not await need_orch(): continue
                ln = msg.get("length", "")
                if ln in VALID_LENGTHS:
                    orchestrator.set_length(ln)
                    await send({"type": "length_changed", "length": ln})

            elif mtype == "clear_transcript":
                if not await need_orch(): continue
                await orchestrator.clear_transcript()

            elif mtype == "update_settings" and orchestrator is not None:
                s = msg.get("settings", {}) or {}
                if "silence_ms" in s or "vad_threshold" in s:
                    orchestrator.update_vad(
                        silence_ms=s.get("silence_ms"),
                        threshold=s.get("vad_threshold"),
                    )
                if "mode" in s:
                    orchestrator.set_mode(s["mode"])
                if "length" in s:
                    orchestrator.set_length(s["length"])
                if "auto_forge_on_stop" in s:
                    orchestrator.auto_forge_on_stop = bool(s["auto_forge_on_stop"])
                if "asr_engine" in s:
                    new_engine = s["asr_engine"]
                    if new_engine == "gemma4" and _GEMMA_ASR is not None:
                        orchestrator.transcriber = _GEMMA_ASR
                    elif new_engine == "whisper" and _TRANSCRIBER is not None:
                        orchestrator.transcriber = _TRANSCRIBER
                if "ollama_model" in s:
                    orchestrator.forger = _get_forger(s["ollama_model"])
                await send({"type": "settings_updated"})

            else:
                await send({"type": "error", "code": "BAD_MESSAGE", "message": str(msg)})

    except WebSocketDisconnect:
        pass
    finally:
        if orchestrator is not None:
            await orchestrator.stop()
