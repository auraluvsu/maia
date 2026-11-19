import pytest

from aurora import chats, memory


@pytest.fixture(autouse=True)
def _private_memory_file(tmp_path_factory, monkeypatch):
    """Tests must never read or write the real ~/.local/share/aurora/memories.md."""
    monkeypatch.setattr(memory, "DEFAULT_PATH", tmp_path_factory.mktemp("mem") / "memories.md")


@pytest.fixture(autouse=True)
def _private_chats_dir(tmp_path_factory, monkeypatch):
    """Tests must never read or write the real ~/.local/share/aurora/chats."""
    monkeypatch.setattr(chats, "DEFAULT_DIR", tmp_path_factory.mktemp("chats"))
