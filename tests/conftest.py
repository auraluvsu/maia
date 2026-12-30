import pytest

from maia.abilities import desktop
from maia import chats, config, embed, memory, models, permissions


@pytest.fixture(autouse=True)
def _private_memory_file(tmp_path_factory, monkeypatch):
    """Tests must never read or write the real ~/.local/share/maia/memories.md."""
    folder = tmp_path_factory.mktemp("mem")
    monkeypatch.setattr(memory, "DEFAULT_PATH", folder / "memories.md")
    monkeypatch.setattr(memory, "ABOUT_PATH", folder / "about-me.md")


@pytest.fixture(autouse=True)
def _private_config_file(tmp_path_factory, monkeypatch):
    """Tests must never read or write the real ~/.config/maia/config.toml."""
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path_factory.mktemp("cfg") / "config.toml")


@pytest.fixture(autouse=True)
def _private_permissions_file(tmp_path_factory, monkeypatch):
    """Tests must never read or write the real ~/.local/share/maia/permissions.json."""
    monkeypatch.setattr(permissions, "DEFAULT_PATH", tmp_path_factory.mktemp("perm") / "permissions.json")


@pytest.fixture(autouse=True)
def _no_real_model_caches(monkeypatch):
    """Tests must never list the models really downloaded on this machine."""
    monkeypatch.setattr(models, "default_dirs", lambda: [])


@pytest.fixture(autouse=True)
def _private_chats_dir(tmp_path_factory, monkeypatch):
    """Tests must never read or write the real ~/.local/share/maia/chats."""
    monkeypatch.setattr(chats, "DEFAULT_DIR", tmp_path_factory.mktemp("chats"))


@pytest.fixture(autouse=True)
def _no_embedding_model(tmp_path_factory, monkeypatch):
    """Tests must never download the embedding model, nor depend on whether it is here."""
    monkeypatch.setattr(embed, "FOLDER", tmp_path_factory.mktemp("embed"))
    monkeypatch.setattr(embed.Embedder, "load", lambda self: None)


@pytest.fixture(autouse=True)
def _no_real_windows(monkeypatch):
    """Tests must not depend on the windows that happen to be open."""
    async def none(): return None
    monkeypatch.setattr(desktop, "active_window", none)
