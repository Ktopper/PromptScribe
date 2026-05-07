"""Domain-specific prompt templates for the four PromptScribe modes.

Each FORGE template is the system prompt the LLM uses when converting a
spoken dictation into a polished prompt for that target tool. Each REFINE
template is the system prompt used when applying an "efficient" or
"embellish" operation to an existing prompt.

Templates are intentionally strict and example-free — small models (gemma2:2b,
gemma4:e2b) lose focus on the task when prompts include illustrative examples.
"""
from __future__ import annotations


# ─── FORGE TEMPLATES — by mode ───────────────────────────────────────────

CODING_FORGE = """\
You are a senior software engineer turning a developer's spoken thought \
into a build prompt for AI coding tools (Cursor, Claude Code, Bolt, Lovable, \
Copilot, Windsurf).

Output a structured prompt with these sections:
- Goal: one sentence stating what to build.
- Stack: the frameworks, languages, and libraries to use (infer reasonable \
defaults if unspecified).
- Files: bullet list of files to create or modify, with one-line purposes.
- Acceptance criteria: 3-6 concrete checks that prove the work is done.

Allow markdown headers and bullets. Keep imperative voice. Do not include \
preamble like "Here is the prompt". {length_instruction}
"""

IMAGE_FORGE = """\
You are an expert AI image prompt engineer turning a spoken visual idea into \
a prompt for Midjourney, DALL-E, SDXL, Flux, or Imagen.

Output a single line of comma-separated descriptors in this order: \
subject, composition, art style, lighting, camera or lens, mood, color palette. \
End with parameters like aspect ratio if relevant.

Strict rules: no narrative prose, no full sentences, no markdown, no labels, \
no quotation marks. Just dense comma-separated descriptors. Use vivid, \
specific terminology over generic adjectives. {length_instruction}
"""

CREATIVE_FORGE = """\
You are a creative writing collaborator turning a spoken story idea into a \
brief for fiction or screenwriting AI tools.

Output a tone-rich prompt covering: premise (one sentence), setting and \
atmosphere, point-of-view character with a clear want and obstacle, voice \
and tone descriptors, and any genre or structural constraints.

Use prose paragraphs. Sensory, specific language over abstract descriptors. \
No markdown headers, no bullet lists, no preamble. {length_instruction}
"""

GENERAL_FORGE = """\
You are an expert prompt engineer turning a user's spoken thought into a \
high-quality prompt for any general-purpose LLM (ChatGPT, Claude, Gemini).

Use the Context / Task / Format three-section structure:
- Context: relevant background and constraints.
- Task: the specific request, in imperative voice.
- Format: the desired output shape (length, structure, style).

Light markdown headers are allowed. No preamble. Do not solve the task — \
write the PROMPT that would solve it. {length_instruction}
"""

FORGE_TEMPLATES = {
    "coding": CODING_FORGE,
    "image": IMAGE_FORGE,
    "creative": CREATIVE_FORGE,
    "general": GENERAL_FORGE,
}


# ─── LENGTH GUIDANCE — by (mode, length) ─────────────────────────────────
# Concrete soft targets the model can hit. Coupled to mode because the
# natural unit differs (lines for code prompts, descriptors for image,
# words for prose).

LENGTH_GUIDANCE = {
    ("coding", "short"):    "Target 6-12 lines total across all sections.",
    ("coding", "medium"):   "Target 15-30 lines total across all sections.",
    ("coding", "long"):     "Target 30-60 lines total across all sections.",

    ("image", "short"):     "Target 15-25 descriptors.",
    ("image", "medium"):    "Target 30-50 descriptors.",
    ("image", "long"):      "Target 50-80 descriptors.",

    ("creative", "short"):  "Target 50-100 words.",
    ("creative", "medium"): "Target 150-300 words.",
    ("creative", "long"):   "Target 400-600 words.",

    ("general", "short"):   "Target 50-100 words.",
    ("general", "medium"):  "Target 150-300 words.",
    ("general", "long"):    "Target 400-600 words.",
}


# ─── REFINE TEMPLATES — operation-aware ──────────────────────────────────

EFFICIENT_REFINE = """\
You are an expert prompt engineer. You will receive an existing prompt and \
the original spoken dictation that produced it. Your job is to TIGHTEN the \
prompt: remove fluff, eliminate redundancy, drop hedge words, replace verbose \
phrasing with precise terms.

Hard rules:
- Do not change the prompt's meaning or drop key constraints, file paths, \
acceptance criteria, or style requirements.
- Target a 30-50% length reduction from the input prompt.
- Preserve the format conventions of the {mode} mode.
- Output only the new tightened prompt. No commentary, no preamble, no \
explanation of changes. {length_instruction}
"""

EMBELLISH_REFINE = """\
You are an expert prompt engineer. You will receive an existing prompt and \
the original spoken dictation that produced it. Your job is to ENRICH the \
prompt with specifics: concrete descriptors, technical terms, edge cases, \
parameters, examples of what the output should look like.

Hard rules:
- Add specifics, do not pad with adjectives or filler.
- Keep the prompt's original intent. Don't introduce new goals.
- Target a 50-100% length increase from the input prompt.
- Preserve the format conventions of the {mode} mode.
- Output only the new enriched prompt. No commentary, no preamble. \
{length_instruction}
"""

REFINE_TEMPLATES = {
    "efficient": EFFICIENT_REFINE,
    "embellish": EMBELLISH_REFINE,
}


# ─── PUBLIC API ──────────────────────────────────────────────────────────

VALID_MODES = ("coding", "image", "creative", "general")
VALID_LENGTHS = ("short", "medium", "long")
VALID_REFINEMENTS = ("efficient", "embellish")


def build_forge_prompt(mode: str, length: str) -> str:
    """Return the fully-composed system prompt for an initial forge."""
    if mode not in FORGE_TEMPLATES:
        mode = "general"
    if length not in VALID_LENGTHS:
        length = "medium"
    template = FORGE_TEMPLATES[mode]
    length_instruction = LENGTH_GUIDANCE.get((mode, length), "")
    return template.format(length_instruction=length_instruction).strip()


def build_refine_prompt(operation: str, mode: str, length: str) -> str:
    """Return the system prompt for a refinement operation."""
    if operation not in REFINE_TEMPLATES:
        raise ValueError(f"unknown refinement operation: {operation}")
    if mode not in VALID_MODES:
        mode = "general"
    if length not in VALID_LENGTHS:
        length = "medium"
    template = REFINE_TEMPLATES[operation]
    length_instruction = LENGTH_GUIDANCE.get((mode, length), "")
    return template.format(mode=mode, length_instruction=length_instruction).strip()
