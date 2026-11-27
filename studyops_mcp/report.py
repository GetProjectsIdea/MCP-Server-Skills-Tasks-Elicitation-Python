"""The long-running job: build a weekly study report from the notes."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from .store import Note, NoteStore
from .tasks import TaskReporter

STOP = set("""a an and are as at be by for from has have in is it its of on or that the this to was were will with
which what when where who why how not but can do does into than then there these those their they them you your
we our i me my so if else also use used using one two each per may might should would could""".split())
WORD = re.compile(r"[a-zA-Z][a-zA-Z0-9+#\-]{2,}")


def keywords(notes: list[Note], k: int = 5) -> list[str]:
    counts = Counter(w.lower() for n in notes for w in WORD.findall(f"{n.title} {n.body}") if w.lower() not in STOP)
    return [w for w, _ in counts.most_common(k)]


def revision_minutes(words: int) -> int:
    """About 120 words a minute when reading carefully, plus 5 minutes of self-testing per subject."""
    return max(5, round(words / 120) + 5)


def build_report(store: NoteStore, reporter: TaskReporter, subject: str | None = None, step_delay: float = 0.6) -> dict[str, Any]:
    subjects = store.subjects()
    if subject:
        subjects = {s: c for s, c in subjects.items() if s.casefold() == subject.casefold()}
        if not subjects:
            raise ValueError(f"no notes for subject {subject!r}")
    total = len(subjects)
    reporter.progress(0, total, f"found {total} subject(s)")
    rows = []
    for i, name in enumerate(sorted(subjects, key=str.casefold), start=1):
        reporter.sleep(step_delay)  # stands in for slow work (LLM calls, PDF parsing, ...)
        notes = store.list(name)
        words = sum(len(n.body.split()) for n in notes)
        rows.append({
            "subject": name,
            "notes": len(notes),
            "words": words,
            "keywords": keywords(notes),
            "revision_minutes": revision_minutes(words),
            "titles": [n.title for n in notes],
        })
        reporter.progress(i, total, f"analysed {name} ({i}/{total})")
    rows.sort(key=lambda r: -r["revision_minutes"])
    lines = ["# Weekly study report", ""]
    for r in rows:
        lines.append(f"## {r['subject']} ({r['notes']} notes, {r['words']} words, ~{r['revision_minutes']} min)")
        lines.append("Key terms: " + (", ".join(r["keywords"]) or "-"))
        lines.append("")
    plan = [f"Day {d + 1}: {r['subject']} ({r['revision_minutes']} min)" for d, r in enumerate(rows)]
    return {
        "subjects": rows,
        "total_notes": sum(r["notes"] for r in rows),
        "total_minutes": sum(r["revision_minutes"] for r in rows),
        "plan": plan,
        "markdown": "\n".join(lines + ["## Revision plan", *[f"- {p}" for p in plan]]),
    }
