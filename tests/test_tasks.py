import threading
import time

import pytest
from mcp import types

from conftest import client, data
from studyops_mcp.report import keywords, revision_minutes
from studyops_mcp.server import build_server
from studyops_mcp.store import Note
from studyops_mcp.tasks import TaskManager, TaskParams, TaskResult


def test_manager_completes_and_reports_progress():
    m = TaskManager()
    def job(rep):
        for i in range(3):
            rep.progress(i + 1, 3, f"step {i + 1}")
        return {"ok": True}
    t = m.wait(m.submit("demo", job).task_id)
    assert t.status == "completed" and t.result == {"ok": True} and t.progress == 3
    assert t.to_wire()["result"] == {"ok": True}
    assert "result" not in t.to_wire(include_result=False)
    m.shutdown()


def test_manager_failure_and_cancel():
    m = TaskManager()
    bad = m.wait(m.submit("bad", lambda rep: 1 / 0).task_id)
    assert bad.status == "failed" and "ZeroDivisionError" in bad.error
    started = threading.Event()
    def slow(rep):
        started.set()
        rep.sleep(30)
    rec = m.submit("slow", slow)
    started.wait(2)
    m.cancel(rec.task_id)
    assert m.wait(rec.task_id, 2).status == "cancelled"
    with pytest.raises(KeyError):
        m.get("missing")
    m.shutdown()


def test_report_helpers():
    notes = [Note("Deadlock", "OS", "deadlock deadlock circular wait"), Note("Paging", "OS", "paging frames")]
    assert keywords(notes, 1) == ["deadlock"]
    assert revision_minutes(0) == 5 and revision_minutes(1200) == 15


async def test_study_report_task_over_mcp(server, mode):
    async with client(server, mode) as c:
        start = data(await c.call_tool("start_study_report", {}))
        tid = start["task"]["taskId"]
        assert start["task"]["status"] in ("working", "completed")
        server.studyops["tasks"].wait(tid)
        res = await c.session.send_request(types.Request[TaskParams, str](method="tasks/get", params=TaskParams(taskId=tid)), TaskResult)
        task = res.task
        assert task["status"] == "completed"
        assert task["result"]["total_notes"] == 5
        assert [r["subject"] for r in task["result"]["subjects"]][0] in {"DBMS", "Operating Systems", "Computer Networks"}
        assert "# Weekly study report" in task["result"]["markdown"]
        via_tool = data(await c.call_tool("get_task", {"task_id": tid}))
        assert via_tool["task"]["status"] == "completed"
        listed = data(await c.call_tool("list_tasks", {}))
        assert listed["tasks"][0]["taskId"] == tid and "result" not in listed["tasks"][0]


async def test_report_returns_immediately_and_can_be_cancelled():
    srv = build_server(None, report_step_delay=5)
    srv.studyops["store"].add("A", "OS", "x")
    async with client(srv) as c:
        t0 = time.monotonic()
        start = data(await c.call_tool("start_study_report", {}))
        assert time.monotonic() - t0 < 2
        tid = start["task"]["taskId"]
        res = await c.session.send_request(types.Request[TaskParams, str](method="tasks/cancel", params=TaskParams(taskId=tid)), TaskResult)
        assert res.task["status"] == "cancelled"
    assert srv.studyops["tasks"].wait(tid, 3).status == "cancelled"
    srv.studyops["tasks"].shutdown()


async def test_report_unknown_subject_fails(server):
    async with client(server) as c:
        tid = data(await c.call_tool("start_study_report", {"subject": "Physics"}))["task"]["taskId"]
        t = server.studyops["tasks"].wait(tid)
        assert t.status == "failed" and "Physics" in t.error


async def test_unknown_task_is_error(server):
    async with client(server) as c:
        r = await c.call_tool("get_task", {"task_id": "nope"})
        assert r.is_error
        with pytest.raises(Exception):
            await c.session.send_request(types.Request[TaskParams, str](method="tasks/get", params=TaskParams(taskId="nope")), TaskResult)
