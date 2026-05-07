"""On-disk session persistence for PromptScribe.

Each session: ~/.promptscribe/sessions/<id>.json containing the dictation
transcript plus an ordered list of generated prompts (forge / reroll /
efficient / embellish operations). The most recent entry in `prompts` is
the "current" prompt shown in the UI.
"""
from __future__ import annotations

import json
import os
import tempfile
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

SESSIONS_DIR = Path.home() / ".promptscribe" / "sessions"


def _ensure_dir() -> None:
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)


@dataclass
class StoredPrompt:
    text: str
    operation: str   # "forge" | "reroll" | "efficient" | "embellish"
    mode: str        # "coding" | "image" | "creative" | "general"
    length: str      # "short" | "medium" | "long"
    ts: str          # ISO8601


@dataclass
class StoredSession:
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    started_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    ended_at: str | None = None
    title: str = "Untitled session"
    mode: str = "general"
    length: str = "medium"
    settings: dict[str, Any] = field(default_factory=dict)
    transcript: list[dict[str, Any]] = field(default_factory=list)
    prompts: list[StoredPrompt] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        d = asdict(self)
        d["prompts"] = [asdict(p) for p in self.prompts]
        return d

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "StoredSession":
        ps = [StoredPrompt(**p) for p in data.get("prompts", [])]
        return cls(
            id=data["id"],
            started_at=data["started_at"],
            ended_at=data.get("ended_at"),
            title=data.get("title", "Untitled session"),
            mode=data.get("mode", "general"),
            length=data.get("length", "medium"),
            settings=data.get("settings", {}),
            transcript=data.get("transcript", []),
            prompts=ps,
        )


def _path_for(session_id: str) -> Path:
    return SESSIONS_DIR / f"{session_id}.json"


def save(session: StoredSession) -> Path:
    _ensure_dir()
    path = _path_for(session.id)
    fd, tmp = tempfile.mkstemp(prefix=".tmp_", dir=str(SESSIONS_DIR))
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(session.to_json(), f, indent=2)
        os.replace(tmp, path)
    except Exception:
        Path(tmp).unlink(missing_ok=True)
        raise
    return path


def load(session_id: str) -> StoredSession | None:
    path = _path_for(session_id)
    if not path.exists():
        return None
    with path.open() as f:
        return StoredSession.from_json(json.load(f))


def delete(session_id: str) -> bool:
    path = _path_for(session_id)
    if not path.exists():
        return False
    path.unlink()
    return True


def list_summaries() -> list[dict[str, Any]]:
    """Lightweight metadata for the history sidebar."""
    _ensure_dir()
    entries: list[dict[str, Any]] = []
    for p in SESSIONS_DIR.glob("*.json"):
        try:
            with p.open() as f:
                data = json.load(f)
            preview = ""
            if data.get("prompts"):
                preview = data["prompts"][-1].get("text", "")[:140]
            entries.append({
                "id": data["id"],
                "title": data.get("title", "Untitled session"),
                "mode": data.get("mode", "general"),
                "length": data.get("length", "medium"),
                "started_at": data.get("started_at"),
                "ended_at": data.get("ended_at"),
                "segment_count": len(data.get("transcript", [])),
                "prompt_count": len(data.get("prompts", [])),
                "preview": preview,
            })
        except (json.JSONDecodeError, KeyError):
            continue
    entries.sort(key=lambda e: e.get("started_at") or "", reverse=True)
    return entries
