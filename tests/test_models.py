"""Finding models on disk and reading [models] from the config."""

from aurora.models import (
    Model,
    args_for,
    catalog,
    default_dirs,
    discover,
    find,
    hf_cache,
    named_models,
    problems,
    size_label,
)


def hf_model(hub, repo, filename, data=b"gguf"):
    """A file laid out like the Hugging Face cache: a blob, linked from a snapshot."""
    base = hub / f"models--{repo.replace('/', '--')}"
    blob = base / "blobs" / f"{abs(hash(filename))}"
    blob.parent.mkdir(parents=True, exist_ok=True)
    blob.write_bytes(data)
    snap = base / "snapshots" / "abc123" / filename
    snap.parent.mkdir(parents=True, exist_ok=True)
    snap.symlink_to(blob)
    return snap


def test_finds_models_in_the_hugging_face_cache(tmp_path):
    hub = tmp_path / "hub"
    hf_model(hub, "unsloth/gemma-4-E4B-it-GGUF", "gemma-4-E4B-it-Q4_K_M.gguf")
    hf_model(hub, "unsloth/Qwen3.6-35B-A3B-GGUF", "Qwen3.6-35B-A3B-UD-Q4_K_M.gguf")
    hf_model(hub, "unsloth/Qwen3.6-35B-A3B-GGUF", "mmproj-BF16.gguf")  # vision add-on
    names = [m.name for m in discover([hub])]
    assert names == ["gemma-4-E4B-it-Q4_K_M", "Qwen3.6-35B-A3B-UD-Q4_K_M"]
    (qwen,) = [m for m in discover([hub]) if m.name.startswith("Qwen")]
    assert "/snapshots/" in qwen.path and qwen.args == () and not qwen.named


def test_split_models_show_once_and_missing_folders_are_fine(tmp_path):
    folder = tmp_path / "models"
    folder.mkdir()
    for i in (1, 2, 3):
        (folder / f"big-Q4-0000{i}-of-00003.gguf").write_bytes(b"x")
    (folder / "notes.txt").write_text("hi")
    (folder / ".hidden").mkdir()
    (folder / ".hidden" / "secret.gguf").write_bytes(b"x")
    found = discover([folder, tmp_path / "nowhere"])
    assert [m.name for m in found] == ["big-Q4"]
    assert found[0].path.endswith("big-Q4-00001-of-00003.gguf")


def test_same_file_in_two_places_is_listed_once(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    (a / "m.gguf").write_bytes(b"x")
    (b / "m.gguf").symlink_to(a / "m.gguf")
    (b / "other").mkdir()
    (b / "other" / "M.gguf").write_bytes(b"y")  # same name, different file
    assert sorted(m.name for m in discover([a, b])) == ["M (other)", "m"]


def test_named_models_take_a_path_or_a_table():
    table = {
        "small": "~/m/small.gguf",
        "qwen": {"path": "~/m/qwen.gguf", "args": ["--cpu-moe", "-fa", "on"]},
        "broken": {"args": ["-fa"]},
        "bad-args": {"path": "~/m/x.gguf", "args": "-fa on"},
    }
    assert named_models(table) == [
        Model("small", "~/m/small.gguf", named=True),
        Model("qwen", "~/m/qwen.gguf", ("--cpu-moe", "-fa", "on"), named=True),
    ]
    assert problems(table) == [
        "[models] broken needs a path",
        "[models] bad-args: args must be a list of strings",
    ]


def test_catalog_puts_named_first_and_does_not_repeat_them(tmp_path):
    folder = tmp_path / "models"
    folder.mkdir()
    (folder / "qwen-Q4.gguf").write_bytes(b"x")
    (folder / "gemma-Q4.gguf").write_bytes(b"x")
    table = {"qwen": {"path": str(folder / "qwen-Q4.gguf"), "args": ["--cpu-moe"]}}
    assert [m.name for m in catalog(table, [folder])] == ["qwen", "gemma-Q4"]


def test_find_by_name_any_case_or_by_path(tmp_path):
    folder = tmp_path / "models"
    folder.mkdir()
    (folder / "Qwen-Q4.gguf").write_bytes(b"x")
    models = catalog({}, [folder])
    assert find("qwen-q4", models).name == "Qwen-Q4"
    assert find(str(folder / "Qwen-Q4.gguf"), models).name == "Qwen-Q4"
    assert find("nope", models) is None


def test_args_follow_the_model_whatever_path_it_was_loaded_by(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "qwen.gguf").write_bytes(b"x")
    table = {"qwen": {"path": "~/qwen.gguf", "args": ["--cpu-moe"]}, "small": "~/s.gguf"}
    assert args_for(str(tmp_path / "qwen.gguf"), table) == ["--cpu-moe"]
    assert args_for("~/qwen.gguf", table) == ["--cpu-moe"]
    assert args_for("~/s.gguf", table) == []
    assert args_for("~/unknown.gguf", table) == []


def test_cache_folders_follow_the_environment(tmp_path, monkeypatch):
    for var in ("HF_HUB_CACHE", "HF_HOME", "XDG_CACHE_HOME", "LLAMA_CACHE"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert hf_cache() == tmp_path / ".cache" / "huggingface" / "hub"
    monkeypatch.setenv("HF_HOME", str(tmp_path / "hf"))
    assert hf_cache() == tmp_path / "hf" / "hub"
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))
    monkeypatch.setenv("LLAMA_CACHE", str(tmp_path / "llama"))
    assert default_dirs() == [tmp_path / "hub", tmp_path / "llama"]


def test_size_label_adds_up_split_models(tmp_path):
    (tmp_path / "one.gguf").write_bytes(b"x" * 3_000_000)
    for i in (1, 2):
        (tmp_path / f"big-0000{i}-of-00002.gguf").write_bytes(b"x" * 100_000_000)
    assert size_label(str(tmp_path / "one.gguf")) == "3 MB"
    assert size_label(str(tmp_path / "big-00001-of-00002.gguf")) == "0.2 GB"
    assert size_label(str(tmp_path / "missing.gguf")) == ""
