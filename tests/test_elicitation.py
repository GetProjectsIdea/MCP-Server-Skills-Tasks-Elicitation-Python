import pytest

from conftest import FormBot, client, data


async def test_delete_accepted(server, mode):
    bot = FormBot("accept", {"type_title": "acid properties", "understood": True})
    async with client(server, mode, bot) as c:
        out = data(await c.call_tool("delete_note", {"title": "ACID properties"}))
    assert out == {"deleted": True, "title": "ACID properties"}
    assert not server.studyops["store"].exists("ACID properties")
    msg = bot.seen[0].message
    assert "ACID properties" in msg and "cannot be undone" in msg
    props = bot.seen[0].requested_schema["properties"]
    assert set(props) == {"type_title", "understood"}
    assert server.studyops["audit"].tail(1)[0]["outcome"] == "deleted"


@pytest.mark.parametrize("action", ["decline", "cancel"])
async def test_delete_declined_or_cancelled_keeps_note(server, mode, action):
    async with client(server, mode, FormBot(action)) as c:
        out = data(await c.call_tool("delete_note", {"title": "ACID properties"}))
    assert out["deleted"] is False and action in out["reason"]
    assert server.studyops["store"].exists("ACID properties")
    assert server.studyops["audit"].tail(1)[0]["outcome"] == action


@pytest.mark.parametrize("content", [
    {"type_title": "ACID", "understood": True},          # wrong title
    {"type_title": "ACID properties", "understood": False},  # box not ticked
])
async def test_delete_mismatch_keeps_note(server, content):
    async with client(server, "auto", FormBot("accept", content)) as c:
        out = data(await c.call_tool("delete_note", {"title": "ACID properties"}))
    assert out["deleted"] is False and "did not match" in out["reason"]
    assert server.studyops["store"].exists("ACID properties")


async def test_delete_missing_note_does_not_ask(server, mode):
    bot = FormBot("accept", {"type_title": "x", "understood": True})
    async with client(server, mode, bot) as c:
        out = data(await c.call_tool("delete_note", {"title": "Nope"}))
    assert out["deleted"] is False and bot.seen == []


async def test_clear_subject_requires_count(server, mode):
    wrong = FormBot("accept", {"type_subject": "dbms", "note_count": 5, "understood": True})
    async with client(server, mode, wrong) as c:
        out = data(await c.call_tool("clear_subject", {"subject": "DBMS"}))
    assert out["deleted"] == 0 and len(server.studyops["store"].list("DBMS")) == 2
    assert "ALL 2 notes" in wrong.seen[0].message
    right = FormBot("accept", {"type_subject": "dbms", "note_count": 2, "understood": True})
    async with client(server, mode, right) as c:
        out = data(await c.call_tool("clear_subject", {"subject": "DBMS"}))
    assert out["deleted"] == 2 and server.studyops["store"].list("DBMS") == []


async def test_clear_unknown_subject(server):
    bot = FormBot("accept", {})
    async with client(server, "auto", bot) as c:
        out = data(await c.call_tool("clear_subject", {"subject": "Physics"}))
    assert out["deleted"] == 0 and bot.seen == []


async def test_audit_log_tool(server):
    async with client(server, "auto", FormBot("decline")) as c:
        await c.call_tool("delete_note", {"title": "ACID properties"})
        log = data(await c.call_tool("audit_log", {"limit": 5}))
    assert log["entries"][-1]["action"] == "delete_note" and log["entries"][-1]["outcome"] == "decline"


async def test_destructive_tools_are_annotated(server):
    async with client(server) as c:
        tools = {t.name: t for t in (await c.list_tools()).tools}
    for name in ("delete_note", "clear_subject"):
        assert tools[name].annotations.destructive_hint is True
        assert "confirmation" not in tools[name].input_schema["properties"]
    assert tools["list_notes"].annotations.read_only_hint is True


async def test_client_without_elicitation_deletes_nothing(server, mode):
    from mcp import Client
    from mcp import MCPError
    async with Client(server, mode=mode) as c:
        with pytest.raises(MCPError, match="elicitation capability"):
            await c.call_tool("delete_note", {"title": "ACID properties"})
    assert server.studyops["store"].exists("ACID properties")
