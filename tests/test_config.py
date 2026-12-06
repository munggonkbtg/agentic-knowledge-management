"""Config loading and validation."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from depgraph.config import ENV_VAR, load_config
from depgraph.errors import DepgraphError, SetupError

REPO = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("name", sorted(p.name for p in (REPO / "config").glob("*.yaml")))
def test_every_repo_config_validates(name: str):
    cfg = load_config(REPO / "config" / name)
    assert cfg.paths.output.is_absolute() and cfg.paths.output.parent == REPO
    assert cfg.out_dir == cfg.paths.output / cfg.run_id and cfg.run_dir == cfg.paths.runs / cfg.run_id
    for variant in cfg.model_check.variants.values():
        cfg.with_llm(**variant)  # every model-check variant is a valid llm override


def test_relative_paths_resolve_against_the_repo_root(cfg, tmp_path: Path):
    assert cfg.paths.cache == (tmp_path / "cache").resolve()
    assert cfg.config_file == (tmp_path / "config" / "test.yaml").resolve()


@pytest.mark.parametrize(
    "override",
    [{"run_idd": "typo"}, {"llm": {"temprature": 0.1}}, {"depends": {"windw": 3}}, {"paths": {"outptu": "x"}}],
)
def test_misspelled_keys_are_rejected(make_config, override: dict):
    with pytest.raises(SetupError, match="Extra inputs are not permitted"):
        make_config(**override)


def test_variant_with_unknown_llm_key_is_rejected(cfg):
    with pytest.raises(ValidationError):
        cfg.with_llm(thinkng=True)


def test_with_llm_overrides_only_the_llm_section(cfg):
    v = cfg.with_llm(model="other:7b", thinking=True)
    assert v.llm.model == "other:7b" and v.llm.thinking and v.llm.top_k == cfg.llm.top_k
    assert cfg.llm.model == "test-model:q4" and v.run_id == cfg.run_id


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
    cfg = make_config()  # a leftover LLM_API (removed in decision 59) is ignored
    assert (cfg.llm.base_url, cfg.llm.model) == ("http://10.8.0.5:8000/v1", "qwen-27b")
    assert cfg.env_overrides == ["LLM_BASE_URL", "LLM_MODEL"]
    assert cfg.llm.top_k == 20  # everything else still comes from the yaml
    assert "10.8.0.5" not in str(cfg.env_overrides)  # only names are recorded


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


def test_model_check_variant_still_overrides_the_env_model(make_config, tmp_path: Path):
    (tmp_path / ".env").write_text("LLM_MODEL=from-env\n", encoding="utf-8")
    cfg = make_config()
    assert cfg.with_llm(model="variant:7b").llm.model == "variant:7b"
    assert cfg.with_llm(thinking=True).llm.model == "from-env"
