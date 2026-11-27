"""A tiny JSON-file note store for students (subjects, notes, tags).

It is deliberately simple so the MCP parts of the project stay easy to read.
All public methods are thread-safe because background tasks read the store
from worker threads.
"""

from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Note:
    title: str
    subject: str
    body: str
    tags: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=_now)

    def to_dict(self) -> dict:
        return asdict(self)


class NoteNotFound(KeyError):
    """Raised when a note title does not exist."""


class NoteStore:
    """Notes keyed by a case-insensitive title, persisted to one JSON file."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else None
        self._lock = threading.RLock()
        self._notes: dict[str, Note] = {}
        if self.path and self.path.exists():
            raw = json.loads(self.path.read_text(encoding="utf-8") or "[]")
            for item in raw:
                note = Note(**item)
                self._notes[self._key(note.title)] = note

    @staticmethod
    def _key(title: str) -> str:
        return " ".join(title.split()).casefold()

    def _save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps([n.to_dict() for n in self._notes.values()], indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def add(self, title: str, subject: str, body: str, tags: list[str] | None = None) -> Note:
        title, subject = " ".join(title.split()), " ".join(subject.split())
        if not title:
            raise ValueError("title must not be empty")
        if not subject:
            raise ValueError("subject must not be empty")
        if len(body) > 20_000:
            raise ValueError("body is too long (max 20,000 characters)")
        with self._lock:
            if self._key(title) in self._notes:
                raise ValueError(f"a note called {title!r} already exists")
            note = Note(title=title, subject=subject, body=body.strip(), tags=sorted({t.strip().lower() for t in tags or [] if t.strip()}))
            self._notes[self._key(title)] = note
            self._save()
            return note

    def get(self, title: str) -> Note:
        with self._lock:
            try:
                return self._notes[self._key(title)]
            except KeyError:
                raise NoteNotFound(title) from None

    def exists(self, title: str) -> bool:
        with self._lock:
            return self._key(title) in self._notes

    def list(self, subject: str | None = None) -> list[Note]:
        with self._lock:
            notes = list(self._notes.values())
        if subject:
            notes = [n for n in notes if n.subject.casefold() == subject.strip().casefold()]
        return sorted(notes, key=lambda n: (n.subject.casefold(), n.title.casefold()))

    def subjects(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for n in self.list():
            counts[n.subject] = counts.get(n.subject, 0) + 1
        return counts

    def search(self, query: str, limit: int = 10) -> list[Note]:
        words = [w for w in query.casefold().split() if w]
        if not words:
            return []
        scored = []
        for n in self.list():
            hay = f"{n.title} {n.subject} {' '.join(n.tags)} {n.body}".casefold()
            score = sum(hay.count(w) for w in words) + sum(3 for w in words if w in n.title.casefold())
            if score:
                scored.append((score, n))
        scored.sort(key=lambda x: (-x[0], x[1].title.casefold()))
        return [n for _, n in scored[:limit]]

    def delete(self, title: str) -> Note:
        with self._lock:
            try:
                note = self._notes.pop(self._key(title))
            except KeyError:
                raise NoteNotFound(title) from None
            self._save()
            return note

    def delete_subject(self, subject: str) -> list[Note]:
        with self._lock:
            gone = [n for n in self._notes.values() if n.subject.casefold() == subject.strip().casefold()]
            for n in gone:
                del self._notes[self._key(n.title)]
            self._save()
            return gone
