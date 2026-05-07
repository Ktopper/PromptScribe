# PromptScribe

A fully-local voice-to-prompt forge for Apple Silicon Macs. Talk a rough idea, get a polished prompt back. Re-roll, distill, or embellish without re-speaking.

Sibling project to [EchoScribe](../EchoScribe/). Shares the same audio + ASR pipeline, swaps Piper TTS for prompt-engineering ops.

## Quickstart

```bash
# 1. System deps (skip if you've already set up EchoScribe)
brew install portaudio ffmpeg

# 2. Ollama model — same one as EchoScribe; reuses memory
ollama pull gemma2:2b   # or llama3.1:8b for 24 GB+ Macs

# 3. Python env
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt

# 4. Run on port 8001 (EchoScribe owns 8000)
uvicorn app.main:app --port 8001
```

Open <http://localhost:8001>, pick a mode, click record, talk.

## Modes

- **Coding** — structured build prompts for Cursor / Claude Code / Bolt.
- **Image** — comma-separated descriptors for Midjourney / SDXL / DALL·E.
- **Creative** — tone-rich briefs for fiction and creative writing.
- **General** — Context / Task / Format prompts for any LLM.

## Operations

- **Forge** — initial prompt from your dictation.
- **Re-roll** — different angle on the same idea (high temperature).
- **Efficient** — distill the current prompt 30–50%.
- **Embellish** — enrich the current prompt with specifics 50–100%.

## Documentation

- [spec.md](spec.md) — architecture and protocol.
- [build-prompts.md](build-prompts.md) — phased prompts for IDE agents.

## Privacy

Same as EchoScribe — exactly one outbound connection, to `localhost:11434`. Verify with:
```bash
lsof -i -nP | grep python
```
