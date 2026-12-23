"""Config loading and validation."""

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import REPO
from depgraph.core.config import ENV_VAR, load_config
from depgraph.core.errors import DepgraphError, SetupError


@pytest.mark.parametrize("name", sorted(p.name for p in (REPO / "config").glob("*.yaml")))
def test_every_repo_config_validates(name: str):
    cfg = load_config(REPO / "config" / name)
    assert cfg.paths.output.is_absolute() and cfg.paths.output.parent == REPO
    assert cfg.out_dir == cfg.paths.output / cfg.run_id and cfg.run_dir == cfg.paths.runs / cfg.run_id


def test_relative_paths_resolve_against_the_repo_root(cfg, tmp_path: Path):
    assert cfg.paths.cache == (tmp_path / "cache").resolve()
    assert cfg.config_file == (tmp_path / "config" / "test.yaml").resolve()


@pytest.mark.parametrize(
    "override",
    [
        {"run_idd": "typo"},
        {"llm": {"temprature": 0.1}},
        {"depends": {"windw": 3}},
        {"paths": {"outptu": "x"}},
        {"llm": {"api": "openai"}},  # Ollama keys, removed with the Ollama backend
        {"llm": {"num_ctx": 8192}},
    ],
)
def test_misspelled_and_removed_keys_are_rejected(make_config, override: dict):
    with pytest.raises(SetupError, match="Extra inputs are not permitted"):
        make_config(**override)


@pytest.mark.parametrize(
    "override",
    [
        {"paths": {"cache": None}},  # was a TypeError traceback from Path(None)
        {"related": {"thresholds": [0.875, 0.88]}},  # both would be named cosine:0.88
    ],
)
def test_bad_values_are_setup_errors_not_tracebacks(make_config, override: dict):
    with pytest.raises(SetupError):
        make_config(**override)


def test_config_from_environment_variable(cfg, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv(ENV_VAR, str(cfg.config_file))
    assert load_config().run_id == "test-run"


def test_no_config_stops(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv(ENV_VAR, raising=False)
    with pytest.raises(DepgraphError, match="no config given"):
        load_config()


# ---------------------------------------------------------------- LLM endpoint from .env / environment


def test_without_env_the_yaml_endpoint_is_used(cfg):
    assert cfg.llm.base_url == "http://llm.invalid:8000/v1"
    assert cfg.env_overrides == []


def test_dotenv_overrides_the_yaml_llm_section(make_config, tmp_path: Path):
    (tmp_path / ".env").write_text(
        "NEO4J_URI=\nLLM_API=openai\nLLM_BASE_URL=http://10.8.0.5:8000/v1/\nLLM_MODEL=qwen-27b\n", encoding="utf-8"
    )
    cfg = make_config()  # a leftover LLM_API (removed with the Ollama backend) is ignored
    assert (cfg.llm.base_url, cfg.llm.model) == ("http://10.8.0.5:8000/v1", "qwen-27b")
    assert cfg.env_overrides == ["LLM_BASE_URL", "LLM_MODEL"]
    assert cfg.llm.top_k == 20  # everything else still comes from the yaml
    assert "10.8.0.5" not in str(cfg.env_overrides)  # only names are recorded


def test_embedding_env_overrides_device_dtype_and_batch(make_config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    (tmp_path / ".env").write_text("EMBEDDING_DEVICE=cuda:1\nEMBEDDING_DTYPE=float16\n", encoding="utf-8")
    monkeypatch.setenv("EMBEDDING_BATCH_SIZE", "32")
    cfg = make_config()
    assert (cfg.embedding.device, cfg.embedding.dtype, cfg.embedding.batch_size) == ("cuda:1", "float16", 32)
    assert cfg.env_overrides == ["EMBEDDING_DEVICE", "EMBEDDING_DTYPE", "EMBEDDING_BATCH_SIZE"]


def test_embedding_device_defaults_to_auto(make_config, monkeypatch: pytest.MonkeyPatch):
    cfg = make_config(embedding={"device": None})
    assert cfg.embedding.device is None and cfg.embedding.dtype == "auto"
    for text in ("auto", "null", " Auto "):  # what someone writes in .env for "pick it yourself"
        monkeypatch.setenv("EMBEDDING_DEVICE", text)
        assert make_config().embedding.device is None
    assert make_config(embedding={"device": "auto"}).embedding.device is None


def test_shell_environment_is_used_when_dotenv_lacks_the_key(make_config, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LLM_BASE_URL", "http://llm.vpn.invalid:8000/v1")
    cfg = make_config()
    assert cfg.llm.base_url == "http://llm.vpn.invalid:8000/v1" and cfg.env_overrides == ["LLM_BASE_URL"]


def test_dotenv_wins_over_the_shell(make_config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LLM_MODEL", "from-shell")
    (tmp_path / ".env").write_text("LLM_MODEL=from-dotenv\n", encoding="utf-8")
    assert make_config().llm.model == "from-dotenv"


def test_empty_env_values_are_ignored(make_config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LLM_MODEL", "  ")
    (tmp_path / ".env").write_text("LLM_BASE_URL=\n", encoding="utf-8")
    cfg = make_config()
    assert cfg.llm.base_url == "http://llm.invalid:8000/v1" and cfg.env_overrides == []


@pytest.mark.parametrize("url", ["10.8.0.5:8000/v1", "ftp://host", "localhost"])
def test_bad_base_url_names_the_variable(make_config, tmp_path: Path, url: str):
    (tmp_path / ".env").write_text(f"LLM_BASE_URL={url}\n", encoding="utf-8")
    with pytest.raises(SetupError, match="LLM_BASE_URL must start with http:// or https://"):
        make_config()


@pytest.mark.parametrize(
    ("text", "phrase"),
    [
        (None, "not found"),
        ("run_id: [unclosed\n", "cannot be read"),
        ("", "expected a YAML mapping, got NoneType"),
        ("- a\n- b\n", "expected a YAML mapping, got list"),
        ("run_id: x\n", "paths"),
        ("run_id: x\npaths: [a]\n", "paths"),
        ("run_id: x\npaths: {}\nllm: 3\n", "llm: must be a mapping"),
    ],
)
def test_unusable_config_files_are_setup_errors(tmp_path: Path, text: str | None, phrase: str):
    path = tmp_path / "config" / "bad.yaml"
    path.parent.mkdir()
    if text is not None:
        path.write_text(text, encoding="utf-8")
    with pytest.raises(SetupError, match=phrase) as e:
        load_config(path)
    assert e.value.exit_code == 2


def test_versions_path_resolves_and_upload_is_off_by_default(make_config, tmp_path: Path):
    cfg = make_config(dataset={"root": "dataset", "versions": "data/_kb/versions.jsonl"})
    assert cfg.dataset.versions == (tmp_path / "data" / "_kb" / "versions.jsonl").resolve()
    assert cfg.upload.enabled is False and cfg.upload.max_file_mb == 5 and cfg.upload.max_files == 50
    assert make_config().dataset.versions is None  # a missing versions file is not an error
    with pytest.raises(SetupError, match="upload.max_files"):
        make_config(upload={"max_files": 0})


def test_only_data_yaml_enables_upload():
    from depgraph.core.config import load_config

    configs = sorted((REPO / "config").glob("*.yaml"))
    enabled = {p.name for p in configs if load_config(p).upload.enabled}
    assert enabled <= {"data.yaml"}  # kms-dataset is never written
    for name in enabled:
        root = load_config(REPO / "config" / name).dataset.root.resolve()
        assert "kms-dataset" not in root.parts, (name, root)


def test_min_tokens_default_off_and_never_negative(make_config):
    cfg = make_config()
    assert cfg.related.min_tokens == 0 and cfg.depends.min_tokens == 0  # old configs keep their results
    assert cfg.depends.min_term_idf == 0.0
    with pytest.raises(SetupError, match="depends.min_term_idf"):
        make_config(depends={"min_term_idf": -0.1})
    for section in ("related", "depends"):
        with pytest.raises(SetupError, match=f"{section}.min_tokens"):
            make_config(**{section: {"min_tokens": -1}})


def test_embedding_env_selects_provider_model_and_tokenizer_and_the_key_stays_out(make_config, tmp_path: Path):
    (tmp_path / ".env").write_text(
        "EMBEDDING_PROVIDER=openai\nEMBEDDING_BASE_URL=http://emb.invalid:9000/v1/\nEMBEDDING_MODEL=my-embedder\n"
        "EMBEDDING_TOKENIZER=org/some-tokenizer\nEMBEDDING_API_KEY=sekret-value\n",
        encoding="utf-8",
    )
    cfg = make_config()
    e = cfg.embedding
    assert (e.provider, e.base_url, e.model, e.tokenizer) == (
        "openai",
        "http://emb.invalid:9000/v1",
        "my-embedder",
        "org/some-tokenizer",
    )
    from depgraph.core.config import embedding_api_key

    assert embedding_api_key(cfg.config_file) == "sekret-value"
    assert "sekret-value" not in str(cfg.dump())  # the key never enters the Config, so never runs/
    assert "EMBEDDING_API_KEY" not in cfg.env_overrides


def test_embedding_api_provider_needs_a_base_url(make_config):
    with pytest.raises(SetupError, match="EMBEDDING_BASE_URL"):
        make_config(embedding={"provider": "openai"})
