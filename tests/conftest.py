import pytest

from aurora import chats, config, memory


@pytest.fixture(autouse=True)
def _private_memory_file(tmp_path_factory, monkeypatch):
    """Tests must never read or write the real ~/.local/share/aurora/memories.md."""
    folder = tmp_path_factory.mktemp("mem")
    monkeypatch.setattr(memory, "DEFAULT_PATH", folder / "memories.md")
    monkeypatch.setattr(memory, "ABOUT_PATH", folder / "about-me.md")


@pytest.fixture(autouse=True)
def _private_config_file(tmp_path_factory, monkeypatch):
    """Tests must never read or write the real ~/.config/aurora/config.toml."""
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path_factory.mktemp("cfg") / "config.toml")


@pytest.fixture(autouse=True)
def _private_chats_dir(tmp_path_factory, monkeypatch):
    """Tests must never read or write the real ~/.local/share/aurora/chats."""
    monkeypatch.setattr(chats, "DEFAULT_DIR", tmp_path_factory.mktemp("chats"))
