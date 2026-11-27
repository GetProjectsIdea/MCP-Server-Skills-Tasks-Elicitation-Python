import sys

from mcp import Client, StdioServerParameters

from conftest import client, data


async def test_tools_listed(server):
    async with client(server) as c:
        names = {t.name for t in (await c.list_tools()).tools}
    assert names == {"add_note", "list_notes", "search_notes", "read_note", "skills_catalog", "delete_note",
                     "clear_subject", "audit_log", "start_study_report", "get_task", "cancel_task", "list_tasks"}


async def test_add_list_search_read(server, mode):
    async with client(server, mode) as c:
        assert data(await c.call_tool("add_note", {"title": "Dijkstra", "subject": "DAA", "body": "shortest path greedy", "tags": ["Graphs"]}))["tags"] == ["graphs"]
        listed = data(await c.call_tool("list_notes", {"subject": "daa"}))
        assert listed["count"] == 1 and listed["subjects"]["DAA"] == 1
        hits = data(await c.call_tool("search_notes", {"query": "deadlock"}))["hits"]
        assert hits[0]["title"] == "Deadlock conditions"
        note = data(await c.call_tool("read_note", {"title": "dijkstra"}))
        assert note["body"] == "shortest path greedy"
        dup = await c.call_tool("add_note", {"title": "dijkstra", "subject": "DAA", "body": "x"})
        assert dup.is_error
        missing = await c.call_tool("read_note", {"title": "nope"})
        assert missing.is_error


async def test_instructions_point_to_skills(server):
    async with client(server, "legacy") as c:
        assert "skill://safe-notes-cleanup/SKILL.md" in (c.instructions or "")


async def test_stdio_end_to_end(tmp_path):
    params = StdioServerParameters(command=sys.executable, args=["-m", "studyops_mcp", "--data-dir", str(tmp_path)])
    async with Client(params) as c:
        await c.call_tool("add_note", {"title": "Stdio note", "subject": "OS", "body": "works over stdio"})
        assert data(await c.call_tool("list_notes", {}))["count"] == 1
    assert (tmp_path / "notes.json").exists()


async def test_streamable_http_elicitation_end_to_end(tmp_path):
    import socket
    import subprocess

    import anyio
    from mcp import types

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen([sys.executable, "-m", "studyops_mcp", "--transport", "streamable-http", "--port", str(port), "--data-dir", str(tmp_path)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    async def ok(ctx, params):
        return types.ElicitResult(action="accept", content={"type_title": "Web note", "understood": True})

    try:
        for _ in range(100):
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    break
            except OSError:
                await anyio.sleep(0.1)
        async with Client(f"http://127.0.0.1:{port}/mcp", elicitation_callback=ok) as c:
            await c.call_tool("add_note", {"title": "Web note", "subject": "OS", "body": "over http"})
            assert data(await c.call_tool("delete_note", {"title": "Web note"}))["deleted"] is True
    finally:
        proc.terminate()
        proc.wait(5)
