import hashlib

import pytest
from mcp import types

from conftest import client
from studyops_mcp.skills import SkillError, SkillParams, SkillsExtension, SkillsResult, load_skill, load_skills, parse_frontmatter
from studyops_mcp.server import PACKAGE_SKILLS


def test_bundled_skills_load():
    skills = load_skills(PACKAGE_SKILLS)
    assert {s.name for s in skills} == {"safe-notes-cleanup", "weekly-study-report", "viva-prep"}
    report = next(s for s in skills if s.name == "weekly-study-report")
    assert [f.rel_path for f in report.files] == ["SKILL.md", "references/report-format.md"]
    f = report.files[0]
    assert f.digest == "sha256:" + hashlib.sha256(f.text.encode()).hexdigest() and f.size == len(f.text.encode())


@pytest.mark.parametrize("text", ["no frontmatter", "---\nname: x\n", "---\nname: x\n---\n", "---\nname: Bad_Name\ndescription: d\n---\n", "---\nname x\n---\n"])
def test_bad_frontmatter(text):
    with pytest.raises(SkillError):
        parse_frontmatter(text)


def test_folder_name_must_match(tmp_path):
    d = tmp_path / "my-skill"
    d.mkdir()
    (d / "SKILL.md").write_text("---\nname: other-skill\ndescription: d\n---\nbody")
    with pytest.raises(SkillError):
        load_skill(d)
    (tmp_path / "empty").mkdir()
    with pytest.raises(SkillError):
        load_skill(tmp_path / "empty")


def test_hidden_files_not_served(tmp_path):
    d = tmp_path / "s1"
    d.mkdir()
    (d / "SKILL.md").write_text("---\nname: s1\ndescription: d\n---\nbody")
    (d / ".secret").write_text("token")
    assert [f.rel_path for f in load_skill(d).files] == ["SKILL.md"]


def test_duplicate_names_rejected():
    s = load_skills(PACKAGE_SKILLS)[0]
    with pytest.raises(SkillError):
        SkillsExtension([s, s])


def _req(method, **params):
    return types.Request[SkillParams, str](method=method, params=SkillParams(**params))


async def test_skills_list_get_and_read(server, mode):
    async with client(server, mode) as c:
        listed = await c.session.send_request(_req("skills/list"), SkillsResult)
        uris = sorted(s["uri"] for s in listed.skills)
        assert uris == ["skill://safe-notes-cleanup/SKILL.md", "skill://viva-prep/SKILL.md", "skill://weekly-study-report/SKILL.md"]
        got = await c.session.send_request(_req("skills/get", uri="skill://safe-notes-cleanup/SKILL.md"), SkillsResult)
        assert got.skill["frontmatter"]["name"] == "safe-notes-cleanup"
        body = await c.read_resource("skill://safe-notes-cleanup/SKILL.md")
        text = body.contents[0].text
        assert "delete_note" in text
        digest = got.skill["resources"][0]["digest"]
        assert digest == "sha256:" + hashlib.sha256(text.encode()).hexdigest()
        ref = await c.read_resource("skill://weekly-study-report/references/report-format.md")
        assert "Revision plan" in ref.contents[0].text or "revision plan" in ref.contents[0].text


async def test_unknown_skill_errors(server):
    async with client(server, "legacy") as c:
        with pytest.raises(Exception):
            await c.session.send_request(_req("skills/get", uri="skill://nope/SKILL.md"), SkillsResult)


async def test_extension_advertised_on_modern_protocol(server):
    async with client(server, "auto") as c:
        caps = c.server_capabilities.model_dump(exclude_none=True)
        assert "io.modelcontextprotocol/skills" in caps["extensions"]
        assert "io.modelcontextprotocol/tasks" in caps["extensions"]


async def test_skills_listed_as_resources_and_catalog_tool(server):
    async with client(server) as c:
        res = await c.list_resources()
        assert sum(str(r.uri).startswith("skill://") for r in res.resources) == 4
        from conftest import data
        cat = data(await c.call_tool("skills_catalog", {}))
        assert len(cat["skills"]) == 3
