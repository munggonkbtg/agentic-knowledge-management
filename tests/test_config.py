"""Config loading and validation."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from depgraph.config import ENV_VAR, load_config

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
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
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
    with pytest.raises(SystemExit, match="no config given"):
        load_config()
