# APP: PromptScribe

## 1. App Identity

PromptScribe is a fully-local voice-to-prompt forge. You speak a rough idea — "I want a landing page for a meditation app, hero, feature grid, pricing" or "cyberpunk samurai under neon rain, cinematic, low angle" — and the app converts it into a polished prompt ready to paste into Cursor, Midjourney, ChatGPT, or any other AI tool. You can re-roll, distill, or embellish the prompt without re-speaking.

**Target user**: builders, designers, writers, and researchers who think faster out loud than in writing and don't want to babysit a prompt-engineering doc each time they have an idea.

**Core job**: "Get the rough idea out of my mouth and into a prompt that actually works in the tool I'm about to use — without me re-typing it three times."

**Vibe**: workshop bench. Spoken thought goes in raw and comes out tightened, sharp, and labeled. Less notebook, more anvil. Same restraint as EchoScribe's UI, but the affordances skew toward iteration: re-roll, refine, embellish, copy, paste.

PromptScribe is a sibling of EchoScribe. Both run on the same Apple Silicon Mac, both use Whisper or Gemma 4 for transcription, both use Ollama for the cognitive layer. PromptScribe drops Piper (prompts are read, not heard).

---

## 2. Architecture Overview

Three local processes, identical to EchoScribe minus Piper:

1. **Ollama** (`localhost:11434`) — hosts the prompt-engineering LLM (default `gemma2:2b` on 16 GB Macs, `llama3.1:8b` on 24 GB+).
2. **PromptScribe FastAPI server** (`localhost:8001`) — runs the pipeline, exposes a WebSocket and a static frontend.
3. **The browser tab** — control surface only.

Audio I/O happens server-side via `sounddevice`. The browser just shows state and sends actions.

```
┌─────────────────────────────────────────────────────────┐
│  Browser (localhost:8001)                               │
│  ┌──────────┐ ┌──────────┐ ┌────────────┐ ┌──────────┐  │
│  │ Mode     │ │ Record   │ │ Transcript │ │ Prompt   │  │
│  │ chips    │ │ button   │ │ panel      │ │ panel    │  │
│  └──────────┘ └──────────┘ └────────────┘ └──────────┘  │
│         │ WebSocket (control + status + tokens)         │
└─────────┼───────────────────────────────────────────────┘
          │
┌─────────▼───────────────────────────────────────────────┐
│  FastAPI server (uvicorn, async)                        │
│  Audio → Silero VAD → Whisper or Gemma 4 ASR → Forger   │
│  Forger = mode-specific prompt template + Ollama stream │
└─────────┼───────────────────────────────────────────────┘
          │
┌─────────▼───────────────────────────────────────────────┐
│  Ollama (localhost:11434) — gemma2:2b / llama3.1:8b     │
└─────────────────────────────────────────────────────────┘
```

PromptScribe runs on **port 8001** so it can coexist with EchoScribe (port 8000) without conflict.

---

## 3. Prompt Modes

The defining feature. Each mode tunes the prompt-engineering system prompt for the target tool's expectations.

### `coding`
Target: Cursor, Claude Code, Copilot, Bolt, Lovable, Windsurf, Replit Agent.
Output: structured, concrete, scope-bounded build prompts. Lists files to create/modify, frameworks, acceptance criteria, constraints. Markdown formatting allowed.

### `image`
Target: Midjourney, DALL·E, SDXL, Flux, Imagen.
Output: dense comma-separated descriptors. Subject → composition → style → lighting → camera/lens → mood. No narrative prose. Aspect ratio and parameter hints at the end. Plain text only.

### `creative`
Target: ChatGPT, Claude, fiction-writing assistants.
Output: tone-rich, evocative briefs. Sets premise, voice, characters, conflict, constraints. Allowed prose paragraphs.

### `general`
Target: any LLM (ChatGPT, Claude, Gemini, local models).
Output: structured prompt with **Context**, **Task**, **Format** sections — the proven LLM prompt skeleton. Plain text or light markdown.

**Mode picker** is a row of four chips at the top of the UI. Defaults to `general`. Persists across sessions via localStorage.

---

## 4. Prompt Operations

Four buttons. All operate on the current prompt + the original transcript.

### `forge`
Initial prompt generation from the dictation. Auto-fires after a session is stopped (auto-summarize-on-stop pattern), or manually via button. Uses the mode's system prompt.

### `reroll`
Regenerate the prompt from the same dictation, ignoring the previous output. Higher temperature (0.7 vs 0.3) so the new version is genuinely different rather than a near-paraphrase. Useful when the first version misses the angle.

### `efficient`
Take the current prompt and tighten it: remove fluff, eliminate redundancy, drop hedge words. Targets a 30–50% length reduction. Does NOT change meaning or drop key constraints.

### `embellish`
Take the current prompt and enrich it: add specific descriptors, technical terms, examples, edge-case considerations. Targets a 50–100% length increase. Adds specifics, doesn't pad with adjectives.

---

## 5. Length Control

Three tiers, settable in the settings drawer:

- **`short`** — ~50–100 words for general/creative; ~6–12 lines for coding; ~15–25 descriptors for image.
- **`medium`** (default) — ~150–300 words; ~15–30 lines; ~30–50 descriptors.
- **`long`** — ~400–600 words; ~30–60 lines; ~50–80 descriptors.

Length is a soft target — the system prompt nudges the model toward it, but `efficient` and `embellish` operations override length on demand.

---

## 6. WebSocket Protocol

Same shape as EchoScribe; different actions.

### Client → Server
```json
{ "type": "start_session", "settings": { "mode": "...", "length": "...", ...} }
{ "type": "stop_session" }
{ "type": "forge_prompt" }
{ "type": "reroll_prompt" }
{ "type": "refine_prompt", "operation": "efficient" | "embellish" }
{ "type": "set_mode", "mode": "coding" | "image" | "creative" | "general" }
{ "type": "set_length", "length": "short" | "medium" | "long" }
{ "type": "clear_transcript" }
{ "type": "update_settings", "settings": { ... } }
```

### Server → Client
```json
{ "type": "session_started", "session_id": "..." }
{ "type": "session_stopped" }
{ "type": "session_saved", "session_id": "..." }
{ "type": "vad", "level": 0.0-1.0, "speaking": true|false }
{ "type": "segment", "id": "...", "text": "...", "avg_logprob": -0.5 }
{ "type": "prompt_token", "delta": "..." }
{ "type": "prompt_complete", "text": "...", "operation": "forge" | "reroll" | "efficient" | "embellish", "mode": "...", "length": "..." }
{ "type": "transcript_cleared" }
{ "type": "error", "code": "...", "message": "..." }
```

Note: no TTS messages in this protocol.

---

## 7. Module Layout

```
PromptScribe/
├── spec.md                       # this file
├── build-prompts.md              # phased prompts for IDE agents
├── TUTORIAL.md                   # abbreviated build guide (EchoScribe is the long version)
├── README.md
├── requirements.txt              # no piper-tts, no onnxruntime
├── .gitignore
├── app/
│   ├── __init__.py
│   ├── main.py                   # FastAPI + WS, port 8001
│   ├── pipeline.py               # PromptForgeOrchestrator
│   ├── audio.py                  # ← copied verbatim from EchoScribe
│   ├── asr.py                    # ← copied verbatim
│   ├── asr_gemma.py              # ← copied verbatim
│   ├── llm.py                    # PromptForge class + ops
│   ├── prompts.py                # mode-specific system prompts
│   └── sessions.py               # adapted: stores prompts not summaries
├── static/
│   ├── index.html
│   ├── app.js
│   └── style.css
└── tests/
    └── test_prompts.py
```

---

## 8. Data Models

### `Session` (persisted to `~/.promptscribe/sessions/<id>.json`)
```python
{
  "id": "...",
  "started_at": "ISO8601",
  "ended_at":   "ISO8601 | null",
  "mode":       "coding" | "image" | "creative" | "general",
  "length":     "short" | "medium" | "long",
  "transcript": [ { "id": "...", "text": "...", ... } ],
  "prompts":    [ { "text": "...", "operation": "forge|reroll|efficient|embellish",
                    "mode": "...", "length": "...", "ts": "..." } ]
}
```

The most recent entry in `prompts` is the "current" prompt shown in the panel.

---

## 9. Browser UI Spec

Single-page vanilla JS. Layout top-to-bottom:

1. **Mode chips** — four pills (Coding · Image · Creative · General) at top of main column. Active mode in accent color.
2. **Record button + VU meter** — same as EchoScribe.
3. **Transcript panel** — same as EchoScribe; collapsible (off by default in `image` mode where the user usually doesn't care to see their own dictation).
4. **Prompt panel** — large, monospaced for `coding` and `image` modes, serif for `creative` and `general`. Streams in token by token.
5. **Action row** — Forge, Re-roll, Efficient, Embellish, Copy, Export. All disabled until first prompt exists.
6. **Settings drawer** — Length (short/med/long), ASR engine (Whisper/Gemma 4), Ollama model, VAD slider, auto-forge-on-stop toggle.
7. **History sidebar** — same as EchoScribe but each entry shows mode + first 80 chars of prompt.

Color tokens unchanged from EchoScribe except for an additional `--accent2: #2a6f9b` (slate-blue) used to color-code modes in the history sidebar.

---

## 10. Performance Targets

On 16 GB M4 with `gemma2:2b` summarizer:

| Stage                      | Target  | Hard ceiling |
| -------------------------- | ------- | ------------ |
| Whisper transcribe (5s)    | <500 ms | 1 s          |
| Forge first token          | <300 ms | 800 ms       |
| Forge full prompt (medium) | <3 s    | 6 s          |
| Reroll                     | <3 s    | 6 s          |
| Efficient/embellish        | <2 s    | 5 s          |

These are aggressive because `gemma2:2b` is fast on M4. With `llama3.1:8b` the totals roughly double.

---

## 11. Out of Scope (v1)

- TTS playback (prompts are typed, not spoken).
- Image preview or model probe ("send this prompt to my SD instance and show me the result").
- Cloud-based prompt enhancement (would defeat the privacy point).
- Multi-prompt chaining (compose A, feed into B).
- Team / shared prompt library.
- Mobile UI.

---

## 12. Success Criteria

PromptScribe v1 ships when:

1. A user can install, run `uvicorn app.main:app --port 8001`, open the browser, pick a mode, talk for 20 seconds, and see a polished prompt streamed back in under 5 seconds total.
2. All four operations (Forge, Re-roll, Efficient, Embellish) produce visibly different outputs from each other on the same input.
3. Switching modes mid-session re-forges the current transcript with the new mode's template.
4. Sessions persist; a closed tab can be reopened and the most recent prompt restored from disk.
5. Runs cleanly on the same Mac as EchoScribe without port collision or memory thrash.
