"""Skills over MCP (SEP-2640) for the official Python SDK.

A skill is a folder with a SKILL.md file (YAML frontmatter + Markdown playbook)
and optional supporting files. Every file is served as an ordinary MCP resource
under ``skill://<skill-name>/<path>``. Two extra request methods let a client
discover skills without reading every file:

* ``skills/list`` -> ``{"skills": [Skill, ...]}``
* ``skills/get``  -> ``{"skill": Skill}`` for one ``skill://.../SKILL.md`` URI

Each Skill carries its frontmatter and a manifest of files with a SHA-256
digest and byte size, so a client can cache files and detect changes.

mcp 2.3.0 gives us the Extension framework (SEP-2133) but no Skills helper,
so this module implements the convention on top of ``mcp.server.extension``.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mcp import types
from mcp.server.extension import Extension, MethodBinding
from mcp.server.mcpserver.resources import TextResource
from mcp.shared.exceptions import MCPError
from pydantic import ConfigDict

SKILLS_EXTENSION_ID = "io.modelcontextprotocol/skills"
NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
MIME = {".md": "text/markdown", ".txt": "text/plain", ".json": "application/json", ".csv": "text/csv"}


class SkillError(ValueError):
    """A skill folder is malformed."""


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """Parse the small YAML subset used by SKILL.md (``key: value`` lines)."""
    if not text.startswith("---"):
        raise SkillError("SKILL.md must start with a '---' frontmatter block")
    parts = text.split("\n---", 1)
    if len(parts) != 2:
        raise SkillError("SKILL.md frontmatter is not closed with '---'")
    head, body = parts[0][3:], parts[1].lstrip("-").lstrip("\n")
    meta: dict[str, str] = {}
    for line in head.strip().splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if ":" not in line:
            raise SkillError(f"bad frontmatter line: {line!r}")
        key, value = line.split(":", 1)
        meta[key.strip()] = value.strip().strip('"').strip("'")
    for required in ("name", "description"):
        if not meta.get(required):
            raise SkillError(f"frontmatter is missing {required!r}")
    if not NAME_RE.match(meta["name"]) or len(meta["name"]) > 64:
        raise SkillError(f"invalid skill name {meta['name']!r} (use lowercase-hyphen-case, max 64 chars)")
    if len(meta["description"]) > 1024:
        raise SkillError("description must be at most 1024 characters")
    return meta, body


@dataclass(frozen=True)
class SkillFile:
    uri: str
    rel_path: str
    text: str

    @property
    def digest(self) -> str:
        return "sha256:" + hashlib.sha256(self.text.encode("utf-8")).hexdigest()

    @property
    def size(self) -> int:
        return len(self.text.encode("utf-8"))

    @property
    def mime_type(self) -> str:
        return MIME.get(Path(self.rel_path).suffix.lower(), "text/plain")


@dataclass(frozen=True)
class Skill:
    name: str
    frontmatter: dict[str, str]
    body: str
    files: tuple[SkillFile, ...]

    @property
    def uri(self) -> str:
        return f"skill://{self.name}/SKILL.md"

    def to_wire(self) -> dict[str, Any]:
        return {
            "uri": self.uri,
            "frontmatter": dict(self.frontmatter),
            "resources": [{"uri": f.uri, "digest": f.digest, "size": f.size, "mimeType": f.mime_type} for f in self.files],
        }


def load_skill(folder: Path) -> Skill:
    skill_md = folder / "SKILL.md"
    if not skill_md.is_file():
        raise SkillError(f"{folder.name}: SKILL.md not found")
    meta, body = parse_frontmatter(skill_md.read_text(encoding="utf-8"))
    if meta["name"] != folder.name:
        raise SkillError(f"{folder.name}: frontmatter name {meta['name']!r} must match the folder name")
    files = []
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        rel = path.relative_to(folder).as_posix()
        if any(part.startswith(".") for part in Path(rel).parts):
            continue  # never serve hidden files
        files.append(SkillFile(uri=f"skill://{folder.name}/{rel}", rel_path=rel, text=path.read_text(encoding="utf-8")))
    files.sort(key=lambda f: (f.rel_path != "SKILL.md", f.rel_path))
    return Skill(name=meta["name"], frontmatter=meta, body=body, files=tuple(files))


def load_skills(root: str | Path) -> list[Skill]:
    root = Path(root)
    if not root.is_dir():
        return []
    return [load_skill(d) for d in sorted(root.iterdir()) if d.is_dir() and not d.name.startswith(".")]


class SkillParams(types.RequestParams):
    uri: str | None = None


class SkillsResult(types.Result):
    model_config = ConfigDict(extra="allow")


class SkillsExtension(Extension):
    """Advertise ``io.modelcontextprotocol/skills`` and serve skills/list + skills/get."""

    identifier = SKILLS_EXTENSION_ID

    def __init__(self, skills: list[Skill]) -> None:
        names = [s.name for s in skills]
        if len(names) != len(set(names)):
            raise SkillError("duplicate skill names")
        self.skills = {s.uri: s for s in skills}

    def resources_to_register(self) -> list[TextResource]:
        return [
            TextResource(uri=f.uri, name=f"{s.name}/{f.rel_path}", mime_type=f.mime_type, text=f.text,
                         description=s.frontmatter["description"] if f.rel_path == "SKILL.md" else None)
            for s in self.skills.values() for f in s.files
        ]

    def methods(self) -> list[MethodBinding]:
        async def list_skills(ctx: Any, params: SkillParams) -> SkillsResult:
            return SkillsResult(skills=[s.to_wire() for s in self.skills.values()])

        async def get_skill(ctx: Any, params: SkillParams) -> SkillsResult:
            skill = self.skills.get(params.uri or "")
            if skill is None:
                raise MCPError(code=types.INVALID_PARAMS, message=f"unknown skill: {params.uri}")
            return SkillsResult(skill=skill.to_wire())

        return [
            MethodBinding(method="skills/list", params_type=SkillParams, handler=list_skills),
            MethodBinding(method="skills/get", params_type=SkillParams, handler=get_skill),
        ]
