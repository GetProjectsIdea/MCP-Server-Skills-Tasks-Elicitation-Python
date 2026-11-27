from __future__ import annotations

import json
from typing import Any

import pytest
from mcp import Client, types

from studyops_mcp.server import build_server

SAMPLE = [
    ("Normalization 1NF to BCNF", "DBMS", "Normalization removes redundancy. 1NF atomic values, 2NF no partial dependency, 3NF no transitive dependency, BCNF every determinant is a candidate key.", ["normalization", "exam"]),
    ("ACID properties", "DBMS", "Atomicity, consistency, isolation and durability keep transactions safe.", ["transactions"]),
    ("Deadlock conditions", "Operating Systems", "Mutual exclusion, hold and wait, no preemption and circular wait. Banker's algorithm avoids deadlock.", ["deadlock"]),
    ("Paging vs segmentation", "Operating Systems", "Paging uses fixed size pages, segmentation uses variable size logical segments.", []),
    ("TCP three-way handshake", "Computer Networks", "SYN, SYN-ACK, ACK establish a TCP connection.", ["tcp"]),
]


def seed(server) -> None:
    store = server.studyops["store"]
    for title, subject, body, tags in SAMPLE:
        store.add(title, subject, body, tags)


@pytest.fixture
def server():
    srv = build_server(None, report_step_delay=0)
    seed(srv)
    yield srv
    srv.studyops["tasks"].shutdown()


class FormBot:
    """Fake user that answers elicitation forms; records what it was shown."""

    def __init__(self, action: str = "accept", content: dict[str, Any] | None = None) -> None:
        self.action, self.content, self.seen = action, content or {}, []

    async def __call__(self, context, params):
        self.seen.append(params)
        if self.action != "accept":
            return types.ElicitResult(action=self.action)
        return types.ElicitResult(action="accept", content=self.content)


def data(result) -> dict[str, Any]:
    """Structured tool output (falls back to parsing the text block)."""
    if getattr(result, "structured_content", None):
        sc = result.structured_content
        return sc.get("result", sc) if isinstance(sc, dict) and set(sc) == {"result"} else sc
    return json.loads(result.content[0].text)


@pytest.fixture(params=["legacy", "auto"], ids=["proto-2025-11-25", "proto-2026-07-28"])
def mode(request):
    return request.param


def client(server, mode="auto", bot=None):
    return Client(server, mode=mode, elicitation_callback=bot or FormBot("decline"))
