from maia.config import load_config


def test_models_table_with_args_loads_from_toml(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(
        "[models.qwen]\npath = \"~/m/qwen.gguf\"\n"
        "args = [\"-ot\", '\\.ffn_.*_exps\\.=CPU', \"-fa\", \"on\"]\n"
    )
    cfg = load_config(path)
    assert cfg.models == {
        "qwen": {"path": "~/m/qwen.gguf", "args": ["-ot", r"\.ffn_.*_exps\.=CPU", "-fa", "on"]}
    }


def test_models_table_loads_from_toml(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("[models]\nsmall = \"~/m/small.gguf\"\n")
    assert load_config(path).models == {"small": "~/m/small.gguf"}


def test_what_aurora_saved_moves_to_maia_once(tmp_path):
    from maia.config import move_old_folders

    old, new = tmp_path / ".local/share/aurora", tmp_path / ".local/share/maia"
    old.mkdir(parents=True)
    (old / "memories.md").write_text("- likes tea\n")
    move_old_folders(tmp_path)
    assert (new / "memories.md").read_text() == "- likes tea\n" and not old.exists()
    old.mkdir()
    (old / "memories.md").write_text("older\n")
    move_old_folders(tmp_path)  # never over what is there
    assert (new / "memories.md").read_text() == "- likes tea\n" and old.exists()
