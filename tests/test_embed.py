"""Choosing by meaning, with a made-up model: it knows which words are about the same thing."""

import numpy as np
import pytest

from maia.chats import Chat
from maia.embed import QUESTION, Embedder
from maia.memory import HEADER, SUMMARIES_HEADER, ChatSummarySource, FactsSource, MemoryStore
from maia.relevance import pick, relevance

TOPICS = [{"cat", "pet", "miso"}, {"bread", "bake", "dough"}, {"code", "python", "editor"}]


class Session:
    """In place of onnxruntime. A text's vector says how often each topic comes up in it."""

    asked = 0

    def run(self, _, given):
        Session.asked += len(given["input_ids"])
        return [given["input_ids"][:, None, :].astype(float) + 0.01]


class Tokenizer:
    def encode_batch(self, texts):
        class Read:
            def __init__(self, text):
                words = text.removeprefix(QUESTION).lower().strip("?.").split()
                self.ids = [sum(w in t for w in words) for t in TOPICS]
                self.attention_mask = [1] * len(TOPICS)
        return [Read(t) for t in texts]


@pytest.fixture
def meaning():
    e = Embedder()
    e._session, e._tokenizer = Session(), Tokenizer()
    Session.asked = 0
    return e


FACTS = ["Has a cat called Miso", "Likes to bake", "Uses Python", "Lives in Oslo"]


def test_a_text_is_found_without_a_shared_word(meaning):
    cost = lambda t: len(t)
    assert pick(FACTS, "what does my pet eat", 21, cost, meaning.closeness) == [0]
    assert pick(FACTS, "what does my pet eat", 21, cost) != [0]  # by words alone
    close = meaning.closeness(FACTS, "pet")
    assert max(close) == close[0] == pytest.approx(1, abs=0.02)


def test_shared_words_settle_a_tie(meaning):
    scores = relevance(["code one", "code zebra"], "python zebra", meaning.closeness)
    assert scores[1] > scores[0]


def test_each_text_is_embedded_once(meaning):
    meaning.closeness(FACTS, "pet")
    meaning.closeness(FACTS, "bread")
    assert Session.asked == len(FACTS) + 2


def test_without_the_model_words_decide():
    e = Embedder()
    assert e.closeness(FACTS, "pet") is None
    assert relevance(FACTS, "Miso", e.closeness) == relevance(FACTS, "Miso")
    assert np.argmax(relevance(FACTS, "Miso", e.closeness)) == 0


def chat(n, summary):
    return Chat(f"c{n}", "t", "2026-12-01", f"2026-12-{n:02}", summary=summary)


def test_past_chats_about_the_same_thing_come_back(meaning):
    saved = [chat(9, "Asked for news"), chat(8, "Asked for jokes"), chat(7, "Asked for maths"), chat(2, "Their cat was ill")]
    lines = lambda query: ChatSummarySource(lambda: saved, query=lambda: query, closeness=meaning.closeness).prompt_block(
        len(SUMMARIES_HEADER) + 65).splitlines()[1:]
    assert lines("my pet again") == ["- 2026-12-09: Asked for news", "- 2026-12-02: Their cat was ill"]
    assert lines("") == lines("something else") == ["- 2026-12-09: Asked for news", "- 2026-12-08: Asked for jokes"]


def test_facts_are_chosen_by_meaning(meaning, tmp_path):
    store = MemoryStore(tmp_path / "m.md")
    for fact in FACTS:
        store.add(fact)
    block = lambda query: FactsSource(store, lambda: query, meaning.closeness).prompt_block(len(HEADER) + 30)
    assert "Miso" in block("my pet") and "Oslo" not in block("my pet")
