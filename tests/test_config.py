import pytest

from maia.config import (
    Config,
    load_config,
    model_catalog,
    model_label,
    parse_reasoning,
    parse_temperature,
    resolve_model,
)
from maia.models import Model, named_models


def test_parse_temperature():
    assert parse_temperature("0.7") == 0.7
    assert parse_temperature(" 0 ") == 0.0
    assert parse_temperature("2") == 2.0
    for bad in ("hot", "", "-0.1", "2.5", "nan", "inf", "default"):
        with pytest.raises(ValueError):
            parse_temperature(bad)


def test_parse_reasoning():
    assert parse_reasoning(" ON ") == "on"
    assert [parse_reasoning(m) for m in ("auto", "off")] == ["auto", "off"]
    with pytest.raises(ValueError, match="auto, on, off"):
        parse_reasoning("maybe")


def test_resolve_model_by_name_or_path(tmp_path):
    gguf = tmp_path / "small.gguf"
    gguf.write_text("x")
    other = tmp_path / "notes.txt"
    other.write_text("x")
    known = named_models({"small": str(gguf)})
    assert resolve_model("small", known).path == str(gguf)
    assert resolve_model("SMALL", known).name == "small"
    assert resolve_model(str(gguf), []) == Model("small", str(gguf))
    with pytest.raises(ValueError, match="no model called 'big'"):
        resolve_model("big", known)
    with pytest.raises(ValueError, match="not a .gguf"):
        resolve_model(str(other), known)
    with pytest.raises(ValueError):
        resolve_model(str(tmp_path), known)  # a directory


def test_model_catalog_includes_model_dirs(tmp_path):
    (tmp_path / "found-Q4.gguf").write_text("x")
    cfg = Config(models={"named": "/m/named.gguf"}, model_dirs=[str(tmp_path)])
    assert [m.name for m in model_catalog(cfg)] == ["named", "found-Q4"]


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


def test_model_label(tmp_path):
    assert model_label("/m/gemma-4-E4B-it-Q4_K_M.gguf", {}) == "gemma-4-E4B-it-Q4_K_M"
    assert model_label("/m/a.gguf", {"fast": "/m/a.gguf"}) == "fast"
    assert model_label("/m/q.gguf", {"qwen": {"path": "/m/q.gguf", "args": []}}) == "qwen"


def test_models_table_loads_from_toml(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("[models]\nsmall = \"~/m/small.gguf\"\n")
    assert load_config(path).models == {"small": "~/m/small.gguf"}


from maia.config import toml_value, update_config_file  # noqa: E402

EXISTING = '''\
# My Maia settings
temperature = 0.8   # a bit creative
system_prompt = """
Be brief.
Use metric units.
"""
cli_args = ["-c", "8192",
            "-ngl", "99"]

[models]
small = "~/m/small.gguf"
'''


def test_toml_value():
    assert toml_value(True) == "true" and toml_value(3) == "3" and toml_value(0.7) == "0.7"
    assert toml_value('say "hi"\nnow') == '"say \\"hi\\"\\nnow"'
    with pytest.raises(TypeError):
        toml_value([1])


def test_update_keeps_comments_tables_and_other_keys(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(EXISTING)
    update_config_file(path, {
        "temperature": 0.3,
        "system_prompt": 'Answer like a "pirate".\nAlways.',
        "reasoning": "off",
        "max_tokens": None,
    })
    text = path.read_text()
    assert text.startswith("# My Maia settings\ntemperature = 0.3\n")
    assert 'system_prompt = "Answer like a \\"pirate\\".\\nAlways."' in text
    assert "Use metric units" not in text  # the whole old multi-line string went
    assert 'reasoning = "off"\n\n[models]' in text  # new keys go above the first table
    assert text.endswith('[models]\nsmall = "~/m/small.gguf"\n')
    cfg = load_config(path)
    assert cfg.temperature == 0.3 and cfg.reasoning == "off"
    assert cfg.system_prompt == 'Answer like a "pirate".\nAlways.'
    assert cfg.cli_args == ["-c", "8192", "-ngl", "99"]
    assert cfg.models == {"small": "~/m/small.gguf"}


def test_none_removes_a_key_and_a_new_file_is_created(tmp_path):
    path = tmp_path / "sub" / "config.toml"
    update_config_file(path, {"temperature": 0.5, "show_stats": False})
    assert path.read_text() == "temperature = 0.5\nshow_stats = false\n"
    update_config_file(path, {"temperature": None})
    assert path.read_text() == "show_stats = false\n"
    assert load_config(path).temperature is None


def test_a_file_it_cannot_edit_safely_is_left_alone(tmp_path):
    path = tmp_path / "config.toml"
    for odd in ('temperature = """0.8\nmodel_path = "x"\n', "temperature = 0.8\n[models\n"):
        path.write_text(odd)  # already broken: never rewritten
        with pytest.raises(ValueError, match="not valid TOML"):
            update_config_file(path, {"temperature": 0.3})
        assert path.read_text() == odd
    assert [p.name for p in tmp_path.iterdir()] == ["config.toml"]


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
