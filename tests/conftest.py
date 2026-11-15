import pytest

from aurora import memory


@pytest.fixture(autouse=True)
def _private_memory_file(tmp_path_factory, monkeypatch):
    """Tests must never read or write the real ~/.local/share/aurora/memories.md."""
    monkeypatch.setattr(memory, "DEFAULT_PATH", tmp_path_factory.mktemp("mem") / "memories.md")
