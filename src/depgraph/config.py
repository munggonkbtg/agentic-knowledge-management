"""Load a YAML config. Every tunable value lives in config/*.yaml, never in code."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict

ENV_VAR = "DEPGRAPH_CONFIG"


class _Section(BaseModel):
    # a misspelled key is an error, not a silently ignored setting (every config/*.yaml validates)
    model_config = ConfigDict(extra="forbid")


class LLMConfig(_Section):
    api: str = "ollama"
    base_url: str
    model: str
    revision: str | None = None
    thinking: bool = False
    reasoning_effort: str | None = None
    temperature: float
    top_p: float
    top_k: int
    num_ctx: int
    max_tokens: int
    timeout_s: float = 600


class EmbeddingConfig(_Section):
    model: str
    revision: str | None = None
    prefix: str = "query: "
    device: str
    max_tokens: int = 512
    batch_size: int = 8


class ScopeConfig(_Section):
    doc_prefix: str
    limit_docs: int | None = None


class RelatedConfig(_Section):
    thresholds: list[float]
    top_k: list[int]
    load_criterion: str | None = None
    sample_per_band: int = 20
    histogram_step: float = 0.05


class DependsConfig(_Section):
    window: int
    candidates_per_section: int
    max_terms: int = 10
    term_match_min_cosine: float = 0.90
    stop_check_calls: int = 100
    stop_max_rate: float = 0.10


class Neo4jConfig(_Section):
    batch_size: int = 500


class ModelCheckConfig(_Section):
    per_group: int = 10
    min_tokens: int = 20
    repeats: int = 3
    min_precision: float = 0.6
    max_hours: float = 72
    extra: dict[str, int] = {}  # batch 2: more pairs for these groups (g4_candidate, g3_window)
    variants: dict[str, dict[str, Any]] = {}


class PathsConfig(_Section):
    dataset: Path
    output: Path
    cache: Path
    runs: Path
    prompts: Path
    model_check: Path = Path("model_check")


class Config(_Section):
    run_id: str
    seed: int
    llm: LLMConfig
    embedding: EmbeddingConfig
    scope: ScopeConfig
    related: RelatedConfig
    depends: DependsConfig
    neo4j: Neo4jConfig
    model_check: ModelCheckConfig = ModelCheckConfig()
    paths: PathsConfig
    config_file: Path

    # ---- derived locations -------------------------------------------------
    @property
    def dataset_processed(self) -> Path:
        return self.paths.dataset / "data" / "processed"

    @property
    def k8s_dir(self) -> Path:
        return self.dataset_processed / "k8s"

    @property
    def out_dir(self) -> Path:
        return self.paths.output / self.run_id

    @property
    def run_dir(self) -> Path:
        return self.paths.runs / self.run_id

    def dump(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    def with_llm(self, **overrides: Any) -> Config:
        """A copy whose llm settings are overridden (used for model-check variants)."""
        # validate the merged dict: model_copy(update=...) would silently drop a misspelled variant key
        llm = LLMConfig.model_validate({**self.llm.model_dump(), **overrides})
        return self.model_copy(update={"llm": llm})


def repo_root(config_file: Path) -> Path:
    """Relative paths in a config resolve against the repo root (parent of config/)."""
    return config_file.resolve().parent.parent


def load_config(path: str | Path | None = None) -> Config:
    if path is None:
        path = os.environ.get(ENV_VAR)
    if not path:
        raise SystemExit(f"no config given: pass --config or set {ENV_VAR}")
    cfg_path = Path(path).resolve()
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    root = repo_root(cfg_path)
    for key, value in raw["paths"].items():
        p = Path(value)
        raw["paths"][key] = p if p.is_absolute() else (root / p).resolve()
    raw["config_file"] = cfg_path
    return Config.model_validate(raw)
