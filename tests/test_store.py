import json

import pytest

from studyops_mcp.store import NoteNotFound, NoteStore


def test_add_get_case_insensitive(tmp_path):
    s = NoteStore(tmp_path / "n.json")
    s.add("  ACID   properties ", "DBMS", "atomicity", ["Exam", "exam", " "])
    n = s.get("acid PROPERTIES")
    assert n.title == "ACID properties" and n.tags == ["exam"]


def test_persistence_roundtrip(tmp_path):
    p = tmp_path / "n.json"
    NoteStore(p).add("T1", "OS", "body text")
    assert json.loads(p.read_text())[0]["title"] == "T1"
    assert NoteStore(p).get("t1").subject == "OS"


@pytest.mark.parametrize("title,subject,body", [("", "OS", "x"), ("t", " ", "x"), ("t", "OS", "x" * 20001)])
def test_validation(title, subject, body):
    with pytest.raises(ValueError):
        NoteStore().add(title, subject, body)


def test_duplicate_rejected():
    s = NoteStore()
    s.add("A", "OS", "x")
    with pytest.raises(ValueError):
        s.add("a", "DBMS", "y")


def test_list_subjects_search_delete():
    s = NoteStore()
    s.add("Deadlock", "OS", "circular wait hold and wait")
    s.add("Paging", "OS", "pages frames")
    s.add("ACID", "DBMS", "atomicity")
    assert [n.title for n in s.list("os")] == ["Deadlock", "Paging"]
    assert s.subjects() == {"DBMS": 1, "OS": 2}
    assert s.search("wait")[0].title == "Deadlock"
    assert s.search("   ") == []
    assert s.delete("paging").title == "Paging"
    with pytest.raises(NoteNotFound):
        s.delete("paging")
    assert [n.title for n in s.delete_subject("OS")] == ["Deadlock"]
    assert s.subjects() == {"DBMS": 1}
