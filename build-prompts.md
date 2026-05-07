# PromptScribe — Phased Build Prompts

Use these prompts sequentially with your IDE agent. PromptScribe is forked from EchoScribe — many modules are direct copies, so these prompts focus on what's different.

---

## Pre-Flight Setup Prompt

```
Read @spec.md completely. Read EchoScribe/spec.md and EchoScribe/app/ for
context — PromptScribe shares 60% of its code with EchoScribe.

You are a senior Python developer building "PromptScribe" — a fully-local
voice-to-prompt forge for Apple Silicon Macs. Differences from EchoScribe:
- Port 8001, not 8000
- No Piper TTS (drop the dependency entirely)
- Four prompt modes (coding | image | creative | general) with distinct
  system prompts in app/prompts.py
- Four operations (forge | reroll | efficient | embellish) instead of
  summarize/refine
- Sessions persist to ~/.promptscribe/sessions/

Same engineering rules as EchoScribe: Python 3.11+, async/await, pydantic v2,
pathlib, no globals beyond singletons, FastAPI + uvicorn.
```

---

## Phase 1: Project skeleton + ported modules

```
Create the directory tree from spec.md Section 7.

Copy these files VERBATIM from EchoScribe/app/ into PromptScribe/app/:
  audio.py
  asr.py
  asr_gemma.py

Copy EchoScribe/app/sessions.py to PromptScribe/app/sessions.py and adapt:
  - SESSIONS_DIR points to ~/.promptscribe/sessions
  - StoredSession.summaries → StoredSession.prompts
  - StoredPrompt dataclass replaces StoredSummary, with extra fields:
      operation: str   # "forge" | "reroll" | "efficient" | "embellish"
      mode: str        # "coding" | "image" | "creative" | "general"
      length: str      # "short" | "medium" | "long"
  - StoredSession also gains top-level `mode` and `length` fields.
  - list_summaries() now returns mode + last prompt preview.

Create requirements.txt — copy from EchoScribe but REMOVE piper-tts and
onnxruntime entries.

Create .gitignore (copy from EchoScribe, change voices/ entry to —
PromptScribe has no voices/ directory).
```

---

## Phase 2: Domain prompt templates

```
Read spec.md Section 3 and 4.

Create app/prompts.py:

- A FORGE_TEMPLATES dict mapping mode → system prompt template. Each
  template includes {length_instruction} placeholder.
- LENGTH_GUIDANCE dict mapping (mode, length) → concrete word/line targets
  per spec.md Section 5.
- REFINE_TEMPLATES dict mapping ("efficient" | "embellish") → system prompt.
- A `build_forge_prompt(mode, length)` function that returns the fully
  composed system prompt string.
- A `build_refine_prompt(operation, mode, length)` function for refine ops.

Each template should be 4-12 lines, written like the SUMMARIZATION_SYSTEM_PROMPT
in EchoScribe/app/llm.py — strict, deterministic, no markdown unless the
mode allows it (coding does, image doesn't, creative does, general lightly).

CODING template emphasizes: scoped goals, file paths, frameworks, acceptance
criteria. Allow markdown.
IMAGE template emphasizes: comma-separated descriptors, no narrative,
order subject → composition → style → lighting → camera → mood, end with
parameters. NO markdown.
CREATIVE template emphasizes: tone, voice, character, conflict, sensory
detail. Allow short prose.
GENERAL template emphasizes: Context / Task / Format three-section structure.
Allow light markdown headers.

Write tests/test_prompts.py asserting build_forge_prompt returns non-empty
strings for each (mode, length) combination and contains the length target.
```

---

## Phase 3: PromptForge LLM module

```
Read spec.md Section 4.

Create app/llm.py with class `PromptForge`:

  __init__(model="gemma2:2b", host="http://localhost:11434"):
    self.client = ollama.AsyncClient(host)

  async warmup() — like EchoScribe's Summarizer.warmup

  async forge(transcript, mode, length) -> AsyncIterator[str]:
    Build system prompt via prompts.build_forge_prompt(mode, length).
    User content = transcript.
    temperature=0.3, stream=True.

  async reroll(transcript, mode, length) -> AsyncIterator[str]:
    Same as forge but temperature=0.7 and prepends an instruction in the
    user message: "Generate a DIFFERENT version of the prompt for this
    idea — try a different angle, structure, or emphasis."

  async refine(prompt, operation, mode, length) -> AsyncIterator[str]:
    Build system prompt via prompts.build_refine_prompt.
    User content includes both the existing prompt and the original
    transcript: "ORIGINAL DICTATION: ... CURRENT PROMPT: ... Apply the
    {operation} operation."
    temperature=0.3.

All three return raw token streams. Use the same sentence_aggregator
pattern from EchoScribe if you want chunked emission, but for prompts
it's also fine to stream raw tokens straight to the client (no Piper
boundary requirement).

Add a strip_markdown helper for image mode where markdown leaks would
be especially ugly in pasted output.
```

---

## Phase 4: Pipeline orchestrator

```
Read spec.md Section 6 and 8.

Create app/pipeline.py with `PromptForgeOrchestrator`:

  Constructor accepts: send, transcriber, forge (PromptForge), mode,
  length, auto_forge_on_stop, vad_cfg, client_settings.

  Holds: utterance_q, current StoredSession (with prompts list), is_forging
  flag, _stopped flag.

  start() — same audio ingestor + cognitive_loop pattern as EchoScribe.

  cognitive_loop — transcribe per utterance, append to session.transcript,
  send `segment` messages. NO auto-forge per utterance (forge only on
  explicit action or stop_session).

  forge_now() — calls forge.forge(transcript, mode, length), streams
  prompt_token messages, records final prompt with operation="forge",
  emits prompt_complete.

  reroll_now() — calls forge.reroll(...), records with operation="reroll".

  refine_now(operation: "efficient" | "embellish") — operates on
  self.last_prompt, records with that operation name.

  set_mode(new_mode) / set_length(new_length) — updates internal state.
  Optionally auto-re-forges if there's a current prompt and the mode
  changed materially.

  stop() — same idempotent pattern as EchoScribe. If auto_forge_on_stop
  and transcript exists, forge_now() before clearing ingestor.

  Reuse the half-duplex mute pattern from EchoScribe even though there's
  no TTS — it costs nothing and prepares for a future "speak prompt" toggle.
```

---

## Phase 5: FastAPI server

```
Read spec.md Section 6 and 9.

Create app/main.py based on EchoScribe/app/main.py but:

- Lifespan loads only Transcriber + GemmaTranscriber + PromptForge. NO Speaker.
- DEFAULT_OLLAMA = "gemma2:2b" (smaller for 16 GB Macs).
- Port-relevant: keep the FastAPI definition itself port-agnostic; document
  port 8001 in README and the `uvicorn` invocation.
- Health endpoint: { ollama, whisper_loaded, gemma_asr_loaded } (no piper).
- WS handler: dispatch the new message types from spec.md Section 6:
    forge_prompt → orchestrator.forge_now()
    reroll_prompt → orchestrator.reroll_now()
    refine_prompt → orchestrator.refine_now(operation)
    set_mode → orchestrator.set_mode(...)
    set_length → orchestrator.set_length(...)
- Sessions API: GET/DELETE /api/sessions, GET /api/sessions/{id} —
  identical to EchoScribe.
- Keep the post-session orchestrator-stays-alive pattern from EchoScribe —
  user can refine after stopping.
```

---

## Phase 6: Browser UI

```
Read spec.md Section 9.

Create static/index.html, app.js, style.css.

Layout:
- Header with sidebar toggle, "PromptScribe" wordmark, status pill.
- Main column: mode chip row (Coding / Image / Creative / General) →
  record button → VU bar → transcript (collapsed by default in image
  mode) → prompt panel → action row → settings drawer.

Mode chips:
  <button class="mode-chip" data-mode="coding">Coding</button>
  Active chip gets .active class with terracotta border.
  Clicking a chip sends set_mode and updates the prompt panel font
  (mono for coding/image, serif for creative/general).

Action row buttons: Forge (primary), Re-roll, Efficient, Embellish, Copy,
Export, Clear. All except Forge disabled until first prompt arrives.
After first prompt all enabled.

Settings drawer additions vs EchoScribe:
  - Length: 3-button radio group (Short / Medium / Long)
  - Auto-forge on stop toggle (replaces auto-summarize)
  - No "speak summary" toggle (no TTS)

Export.md format:
  # PromptScribe — {mode} prompt — {timestamp}
  ## Final prompt
  {current_prompt}
  ## Original dictation
  {transcript}

History sidebar entries show: mode badge, first 80 chars of last prompt,
date.

Reuse the localStorage settings persistence pattern. Key:
"promptscribe.settings.v1".
```

---

## Verification Prompt

```
Verify against spec.md Section 12:
1. Boot uvicorn on port 8001 alongside EchoScribe on 8000.
2. Open localhost:8001, pick "image" mode, say "cyberpunk samurai under
   neon rain, low angle, cinematic". Confirm output is comma-separated
   descriptors with no narrative.
3. Click Re-roll. Output should be visibly different (different angle/
   adjectives), not a paraphrase.
4. Click Efficient. Output is 30-50% shorter and still meaningful.
5. Click Embellish. Output is longer with more specifics.
6. Switch to "coding" mode. The same dictation should now produce a
   structured build prompt with goals/files/criteria — not image
   descriptors.
7. Reload the tab. Sidebar shows the saved session. Click it — last
   prompt is restored.

Report any criterion that doesn't pass.
```
