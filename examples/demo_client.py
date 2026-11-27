"""Walk through every feature of the StudyOps MCP server from a real MCP client.

Run:  python examples/demo_client.py            (in-process, newest protocol)
      python examples/demo_client.py --legacy   (2025-11-25 handshake)

The "user" answering the elicitation forms is simulated so the demo runs
without a UI; in Claude, VS Code or Antigravity a real form is shown instead.
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mcp import Client, types  # noqa: E402

from studyops_mcp.server import build_server  # noqa: E402
from studyops_mcp.skills import SkillParams, SkillsResult  # noqa: E402
from studyops_mcp.tasks import TaskParams, TaskResult  # noqa: E402

B, G, Y, R, C, D, X = "\x1b[1m", "\x1b[1;32m", "\x1b[1;33m", "\x1b[1;31m", "\x1b[1;36m", "\x1b[2m", "\x1b[0m"
NOTES = [
    ("Normalization 1NF to BCNF", "DBMS", "Normalization removes redundancy: 1NF atomic values, 2NF no partial dependency, 3NF no transitive dependency, BCNF every determinant is a candidate key.", ["exam"]),
    ("ACID properties", "DBMS", "Atomicity, consistency, isolation and durability keep database transactions safe.", []),
    ("Deadlock conditions", "Operating Systems", "Mutual exclusion, hold and wait, no preemption and circular wait. Banker's algorithm avoids deadlock.", ["unit-3"]),
    ("Paging vs segmentation", "Operating Systems", "Paging uses fixed size pages and frames; segmentation uses variable size logical segments.", []),
    ("TCP three-way handshake", "Computer Networks", "SYN, SYN-ACK and ACK establish a TCP connection before data transfer.", ["tcp"]),
]
ANSWERS = iter([
    ("accept", {"type_title": "ACID", "understood": True}),             # typo -> blocked
    ("accept", {"type_title": "ACID properties", "understood": True}),  # correct -> deleted
    ("decline", None),                                                  # user says no
])


async def on_elicit(context, params):
    action, content = next(ANSWERS)
    fields = ", ".join(params.requested_schema["properties"])
    print(f"  {Y}[form shown to user]{X} {params.message}")
    print(f"  {D}fields: {fields}{X}")
    print(f"  {Y}[user]{X} {action} {json.dumps(content) if content else ''}")
    return types.ElicitResult(action=action, content=content) if content else types.ElicitResult(action=action)


def out(result):
    sc = result.structured_content or {}
    return sc.get("result", sc)


async def main(legacy: bool) -> None:
    server = build_server(None, report_step_delay=0.4)
    async with Client(server, mode="legacy" if legacy else "auto", elicitation_callback=on_elicit) as c:
        print(f"{B}$ connected to studyops{X} protocol {C}{c.protocol_version}{X}")
        tools = (await c.list_tools()).tools
        print(f"{B}tools ({len(tools)}):{X} " + ", ".join(t.name + (f" {R}[destructive]{X}" if t.annotations and t.annotations.destructive_hint else "") for t in tools))

        print(f"\n{C}== 1. Skills over MCP =={X}")
        skills = await c.session.send_request(types.Request[SkillParams, str](method="skills/list", params=SkillParams()), SkillsResult)
        for s in skills.skills:
            print(f"  {G}{s['uri']}{X}  {D}{s['resources'][0]['digest'][:19]}…{X}\n    {s['frontmatter']['description']}")
        body = (await c.read_resource("skill://safe-notes-cleanup/SKILL.md")).contents[0].text
        print(f"  {D}read skill://safe-notes-cleanup/SKILL.md -> {len(body.splitlines())} lines{X}")

        print(f"\n{C}== 2. Tools =={X}")
        for t, s, b, tags in NOTES:
            await c.call_tool("add_note", {"title": t, "subject": s, "body": b, "tags": tags})
        print("  add_note x5  ->", json.dumps(out(await c.call_tool("list_notes", {}))["subjects"]))
        hit = out(await c.call_tool("search_notes", {"query": "deadlock"}))["hits"][0]
        print(f"  search_notes('deadlock') -> {hit['title']} ({hit['subject']})")

        print(f"\n{C}== 3. Tasks: start_study_report runs in the background =={X}")
        task = out(await c.call_tool("start_study_report", {}))["task"]
        print(f"  returned at once: taskId={task['taskId']} status={Y}{task['status']}{X}")
        while True:
            await asyncio.sleep(0.45)
            t = (await c.session.send_request(types.Request[TaskParams, str](method="tasks/get", params=TaskParams(taskId=task["taskId"])), TaskResult)).task
            print(f"  tasks/get -> {t['status']:9} {t['progress']:.0f}/{t['total']:.0f}  {t['statusMessage']}")
            if t["status"] in ("completed", "failed", "cancelled"):
                break
        res = t["result"]
        print(f"  {G}report:{X} {res['total_notes']} notes, {res['total_minutes']} min. Plan: " + " | ".join(res["plan"]))

        print(f"\n{C}== 4. Elicitation before destructive tools =={X}")
        for title in ("ACID properties", "ACID properties", "Deadlock conditions"):
            r = out(await c.call_tool("delete_note", {"title": title}))
            colour = G if r.get("deleted") else R
            print(f"  delete_note -> {colour}{json.dumps(r)}{X}")
        print(f"\n{C}== audit_log =={X}")
        for e in out(await c.call_tool("audit_log", {}))["entries"]:
            print(f"  {D}{e['ts']}{X} {e['action']} {B}{e['outcome']}{X} {e.get('title', '')}")
    server.studyops["tasks"].shutdown()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--legacy", action="store_true")
    asyncio.run(main(ap.parse_args().legacy))
