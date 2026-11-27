"""StudyOps MCP server built with the official MCP Python SDK (mcp >= 2.3).

What it shows, in one small project:

* **Tools** for a student notes workspace (add, list, search, read).
* **Skills over MCP**: SKILL.md playbooks in ``skills/`` served as
  ``skill://`` resources plus ``skills/list`` / ``skills/get``.
* **Tasks**: ``start_study_report`` returns a task handle at once; the report is
  built in the background and fetched with ``tasks/get`` or ``get_task``.
* **Elicitation**: ``delete_note`` and ``clear_subject`` pause and show the user a
  confirmation form before anything is deleted, and every outcome is audited.
"""


from pathlib import Path
from typing import Annotated, Any

from mcp import types
from mcp.server.mcpserver import (
    AcceptedElicitation,
    Elicit,
    ElicitationResult,
    MCPServer,
    Resolve,
)
from pydantic import BaseModel, Field

from . import __version__
from .audit import AuditLog
from .report import build_report
from .skills import SkillsExtension, load_skills
from .store import NoteNotFound, NoteStore
from .tasks import TaskManager, TasksExtension

PACKAGE_SKILLS = Path(__file__).resolve().parent.parent / "skills"

INSTRUCTIONS = """StudyOps keeps a student's study notes. Read the skills first:
skill://safe-notes-cleanup/SKILL.md before deleting anything,
skill://weekly-study-report/SKILL.md before building a report,
skill://viva-prep/SKILL.md for viva practice. Deleting tools always ask the user to confirm."""


class ConfirmDelete(BaseModel):
    """Form shown to the user before one note is deleted."""

    type_title: str = Field(description="Type the exact title of the note to delete it")
    understood: bool = Field(default=False, description="I understand the note cannot be recovered")


class ConfirmClear(BaseModel):
    """Form shown to the user before a whole subject is deleted."""

    type_subject: str = Field(description="Type the subject name to delete all its notes")
    note_count: int = Field(description="Type how many notes will be deleted (shown in the message)")
    understood: bool = Field(default=False, description="I understand these notes cannot be recovered")


def _same(a: str, b: str) -> bool:
    return " ".join(a.split()).casefold() == " ".join(b.split()).casefold()


def build_server(
    data_dir: str | Path | None = None,
    skills_dir: str | Path | None = None,
    report_step_delay: float = 0.6,
) -> MCPServer:
    """Create the server. ``data_dir=None`` keeps everything in memory (handy for tests)."""
    data_dir = Path(data_dir) if data_dir else None
    store = NoteStore(data_dir / "notes.json" if data_dir else None)
    audit = AuditLog(data_dir / "audit.jsonl" if data_dir else None)
    tasks = TaskManager()
    skills_ext = SkillsExtension(load_skills(skills_dir or PACKAGE_SKILLS))

    mcp = MCPServer(
        "studyops",
        title="StudyOps MCP Server",
        version=__version__,
        instructions=INSTRUCTIONS,
        extensions=[skills_ext, TasksExtension(tasks)],
    )
    for resource in skills_ext.resources_to_register():
        mcp.add_resource(resource)
    # handy handles for tests and the demo client
    mcp.studyops = {"store": store, "audit": audit, "tasks": tasks, "skills": skills_ext}  # type: ignore[attr-defined]

    # ------------------------------------------------------------------ read-only tools
    ro = types.ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)

    @mcp.tool(annotations=types.ToolAnnotations(destructive_hint=False, open_world_hint=False))
    def add_note(title: str, subject: str, body: str, tags: list[str] | None = None) -> dict[str, Any]:
        """Save a study note under a subject (for example 'DBMS' or 'Operating Systems')."""
        note = store.add(title, subject, body, tags)
        return {"saved": note.title, "subject": note.subject, "tags": note.tags}

    @mcp.tool(annotations=ro)
    def list_notes(subject: str | None = None) -> dict[str, Any]:
        """List note titles, optionally for one subject, with per-subject counts."""
        notes = store.list(subject)
        return {"count": len(notes), "subjects": store.subjects(), "notes": [{"title": n.title, "subject": n.subject, "tags": n.tags} for n in notes]}

    @mcp.tool(annotations=ro)
    def search_notes(query: str, limit: int = 5) -> dict[str, Any]:
        """Keyword search over titles, subjects, tags and note text."""
        hits = store.search(query, max(1, min(limit, 20)))
        return {"query": query, "hits": [{"title": n.title, "subject": n.subject, "snippet": n.body[:160]} for n in hits]}

    @mcp.tool(annotations=ro)
    def read_note(title: str) -> dict[str, Any]:
        """Read one note in full."""
        try:
            return store.get(title).to_dict()
        except NoteNotFound:
            raise ValueError(f"no note called {title!r}") from None

    @mcp.tool(annotations=ro)
    def skills_catalog() -> dict[str, Any]:
        """List the SKILL.md playbooks this server ships (fallback for clients without Skills over MCP)."""
        return {"skills": [{"name": s.name, "description": s.frontmatter["description"], "uri": s.uri} for s in skills_ext.skills.values()]}

    # ------------------------------------------------------------------ elicitation-guarded tools
    def ask_delete(title: str) -> Elicit[ConfirmDelete] | None:
        if not store.exists(title):
            return None  # nothing to confirm; the tool reports "not found"
        note = store.get(title)
        return Elicit(
            f"Delete the note '{note.title}' ({note.subject}, {len(note.body.split())} words)? "
            "This cannot be undone. Type the title to confirm.",
            ConfirmDelete,
        )

    @mcp.tool(annotations=types.ToolAnnotations(destructive_hint=True, idempotent_hint=False, open_world_hint=False))
    def delete_note(
        title: str,
        confirmation: Annotated[ElicitationResult[ConfirmDelete], Resolve(ask_delete)],
    ) -> dict[str, Any]:
        """Delete one note. The user must confirm through an elicitation form first."""
        # A resolver that returns a plain value (here None: no such note) arrives as "accepted" with that data.
        if isinstance(confirmation, AcceptedElicitation) and confirmation.data is None:
            audit.record("delete_note", "not_found", title=title)
            return {"deleted": False, "reason": f"no note called {title!r}"}
        if not isinstance(confirmation, AcceptedElicitation):
            audit.record("delete_note", confirmation.action, title=title)
            return {"deleted": False, "reason": f"user chose {confirmation.action}"}
        form = confirmation.data
        if not _same(form.type_title, title) or not form.understood:
            audit.record("delete_note", "confirmation_mismatch", title=title, typed=form.type_title, understood=form.understood)
            return {"deleted": False, "reason": "confirmation did not match: type the exact title and tick 'understood'"}
        note = store.delete(title)
        audit.record("delete_note", "deleted", title=note.title, subject=note.subject)
        return {"deleted": True, "title": note.title}

    def ask_clear(subject: str) -> Elicit[ConfirmClear] | None:
        count = len(store.list(subject))
        if count == 0:
            return None
        return Elicit(
            f"Delete ALL {count} notes in '{subject}'? This cannot be undone. "
            f"Type the subject name and the number {count} to confirm.",
            ConfirmClear,
        )

    @mcp.tool(annotations=types.ToolAnnotations(destructive_hint=True, idempotent_hint=False, open_world_hint=False))
    def clear_subject(
        subject: str,
        confirmation: Annotated[ElicitationResult[ConfirmClear], Resolve(ask_clear)],
    ) -> dict[str, Any]:
        """Delete every note of one subject. Needs a typed confirmation (subject + count)."""
        if isinstance(confirmation, AcceptedElicitation) and confirmation.data is None:
            audit.record("clear_subject", "not_found", subject=subject)
            return {"deleted": 0, "reason": f"no notes for subject {subject!r}"}
        if not isinstance(confirmation, AcceptedElicitation):
            audit.record("clear_subject", confirmation.action, subject=subject)
            return {"deleted": 0, "reason": f"user chose {confirmation.action}"}
        form, expected = confirmation.data, len(store.list(subject))
        if not _same(form.type_subject, subject) or form.note_count != expected or not form.understood:
            audit.record("clear_subject", "confirmation_mismatch", subject=subject, typed=form.type_subject, typed_count=form.note_count, expected=expected)
            return {"deleted": 0, "reason": "confirmation did not match: type the subject, the exact count and tick 'understood'"}
        gone = store.delete_subject(subject)
        audit.record("clear_subject", "deleted", subject=subject, count=len(gone))
        return {"deleted": len(gone), "titles": [n.title for n in gone]}

    @mcp.tool(annotations=ro)
    def audit_log(limit: int = 10) -> dict[str, Any]:
        """Show the latest audited destructive actions (accepted, declined, mismatched)."""
        return {"entries": audit.tail(max(1, min(limit, 100)))}

    # ------------------------------------------------------------------ background tasks
    @mcp.tool(annotations=types.ToolAnnotations(read_only_hint=True, open_world_hint=False))
    def start_study_report(subject: str | None = None) -> dict[str, Any]:
        """Start building a weekly study report in the background. Returns a task handle immediately."""
        record = tasks.submit("study_report", lambda rep: build_report(store, rep, subject, report_step_delay))
        return {"task": record.to_wire(), "next": "poll with tasks/get or the get_task tool"}

    @mcp.tool(annotations=ro)
    def get_task(task_id: str) -> dict[str, Any]:
        """Get a background task's status, progress and (when completed) its result."""
        try:
            return {"task": tasks.get(task_id).to_wire()}
        except KeyError as exc:
            raise ValueError(str(exc.args[0])) from None

    @mcp.tool(annotations=types.ToolAnnotations(destructive_hint=False, open_world_hint=False))
    def cancel_task(task_id: str) -> dict[str, Any]:
        """Cancel a running background task."""
        try:
            return {"task": tasks.cancel(task_id).to_wire()}
        except KeyError as exc:
            raise ValueError(str(exc.args[0])) from None

    @mcp.tool(annotations=ro)
    def list_tasks() -> dict[str, Any]:
        """List background tasks (newest first) without their results."""
        return {"tasks": [t.to_wire(include_result=False) for t in tasks.list()]}

    return mcp
