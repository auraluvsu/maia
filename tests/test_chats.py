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
