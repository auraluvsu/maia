import json
from datetime import datetime

import pytest

from aurora.chats import ChatStore, slug, title_for

T0 = datetime(2026, 11, 19, 14, 22, 33)
T1 = datetime(2026, 11, 19, 15, 0, 0)


def test_slug_and_title():
    assert slug("How do I bake bread? Quickly, please!") == "how-do-i-bake-bread-quickly"
    assert slug("¿¡!!") == "chat"
    assert slug("../../etc/passwd") == "etc-passwd"
    assert title_for("  many   spaces ") == "many spaces"
    assert title_for("x" * 80).endswith("…") and len(title_for("x" * 80)) == 60


def test_save_load_round_trip(tmp_path):
    store = ChatStore(tmp_path / "chats")
    chat = store.new("How do I bake bread?", model="gemma", now=T0)
    assert chat.id == "20261119-142233_how-do-i-bake-bread"
    store.save(chat, [("user", "How do I bake bread?"), ("assistant", "**Knead** it."),
                      ("assistant", "  ")], now=T1)
    again = store.load(chat.id)
    assert again.messages == [("user", "How do I bake bread?"), ("assistant", "**Knead** it.")]
    assert (again.title, again.model) == ("How do I bake bread?", "gemma")
    assert (again.created, again.updated) == ("2026-11-19T14:22:33", "2026-11-19T15:00:00")
    data = json.loads((tmp_path / "chats" / f"{chat.id}.json").read_text())
    assert data["version"] == 1
    assert [p.name for p in (tmp_path / "chats").iterdir()] == [f"{chat.id}.json"]  # no temp left


def test_same_second_gets_a_distinct_id(tmp_path):
    store = ChatStore(tmp_path)
    a = store.new("hi", now=T0)
    store.save(a, [("user", "hi")])
    b = store.new("hi", now=T0)
    assert b.id != a.id and b.id.startswith("20261119-142233-2_")


def test_all_is_newest_first_and_skips_broken_files(tmp_path):
    store = ChatStore(tmp_path)
    old = store.new("old one", now=T0)
    store.save(old, [("user", "old one")], now=T0)
    new = store.new("new one", now=T1)
    store.save(new, [("user", "new one")], now=T1)
    (tmp_path / "20260101-000000_broken.json").write_text("{not json")
    (tmp_path / "notes.txt").write_text("ignored")
    assert [c.title for c in store.all()] == ["new one", "old one"]
    assert ChatStore(tmp_path / "missing").all() == []


def test_delete_and_ids_cannot_escape_the_directory(tmp_path):
    store = ChatStore(tmp_path)
    chat = store.new("bye", now=T0)
    store.save(chat, [("user", "bye")])
    assert store.delete(chat.id) is True
    assert store.delete(chat.id) is False
    for bad in ("../secret", "20261119-142233_x/../../y", "", "a b"):
        with pytest.raises(ValueError):
            store.load(bad)
        with pytest.raises(ValueError):
            store.delete(bad)


def test_summaries_are_stored_and_tracked(tmp_path):
    store = ChatStore(tmp_path)
    chat = store.new("bread", now=T0)
    store.save(chat, [("user", "bread")])
    assert not store.load(chat.id).needs_summary  # one message: nothing to sum up
    store.save(chat, [("user", "bread"), ("assistant", "knead")], now=T0)
    assert store.load(chat.id).needs_summary
    store.set_summary(chat.id, "The user asked about bread.", 2)
    again = store.load(chat.id)
    assert (again.summary, again.summary_of, again.needs_summary) == ("The user asked about bread.", 2, False)
    assert again.updated == "2026-11-19T14:22:33"  # a summary is not activity
    store.save(again, [*again.messages, ("user", "rye?"), ("assistant", "yes")])
    assert store.load(chat.id).needs_summary  # grew since
    assert store.load(chat.id).summary == "The user asked about bread."  # kept until replaced
    assert store.set_summary("20260101-000000_gone", "x", 1) is None


def test_files_without_summary_fields_still_load(tmp_path):
    (tmp_path / "20261119-142233_old.json").write_text(
        '{"id": "20261119-142233_old", "messages": [{"role": "user", "text": "hi"}]}')
    chat = ChatStore(tmp_path).load("20261119-142233_old")
    assert (chat.summary, chat.summary_of) == ("", 0)


def test_tool_lines_are_saved_with_their_reply(tmp_path):
    from aurora.chats import ChatStore

    store = ChatStore(tmp_path)
    chat = store.new("look at my files")
    log = [{"summary": "ran ls (2 lines)", "output": "a\nb", "ok": True}]
    store.save(chat, [("user", "look"), ("assistant", ""), ("user", "and?"), ("assistant", "done")],
               tools={1: log})
    loaded = store.load(chat.id)
    assert loaded.messages == [("user", "look"), ("assistant", ""), ("user", "and?"), ("assistant", "done")]
    assert loaded.tools == {1: log}  # an empty reply that used tools is kept


def test_chats_without_tools_load_as_before(tmp_path):
    from aurora.chats import ChatStore

    store = ChatStore(tmp_path)
    chat = store.new("hi")
    store.save(chat, [("user", "hi"), ("assistant", ""), ("assistant", "yo")])
    loaded = store.load(chat.id)
    assert loaded.messages == [("user", "hi"), ("assistant", "yo")] and loaded.tools == {}
