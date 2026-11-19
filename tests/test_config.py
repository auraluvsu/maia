import pytest

from aurora.config import (
    load_config,
    model_label,
    parse_reasoning,
    parse_temperature,
    resolve_model,
)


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


def test_resolve_model_by_alias_or_path(tmp_path):
    gguf = tmp_path / "small.gguf"
    gguf.write_text("x")
    other = tmp_path / "notes.txt"
    other.write_text("x")
    aliases = {"small": str(gguf)}
    assert resolve_model("small", aliases) == str(gguf)
    assert resolve_model(str(gguf), {}) == str(gguf)
    with pytest.raises(ValueError, match="no such model file.*aliases: small"):
        resolve_model("big", aliases)
    with pytest.raises(ValueError, match="not a .gguf"):
        resolve_model(str(other), aliases)
    with pytest.raises(ValueError):
        resolve_model(str(tmp_path), aliases)  # a directory


def test_model_label(tmp_path):
    assert model_label("/m/gemma-4-E4B-it-Q4_K_M.gguf", {}) == "gemma-4-E4B-it-Q4_K_M"
    assert model_label("/m/a.gguf", {"fast": "/m/a.gguf"}) == "fast"


def test_models_table_loads_from_toml(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("[models]\nsmall = \"~/m/small.gguf\"\n")
    assert load_config(path).models == {"small": "~/m/small.gguf"}
