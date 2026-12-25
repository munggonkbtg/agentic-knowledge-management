"""Load a YAML config. Every tunable value lives in config/*.yaml, never in code.

Values that differ per machine may be set without a config edit: LLM_BASE_URL and LLM_MODEL (from the repo's `.env`,
else the shell) override the yaml `llm` section, and the EMBEDDING_* variables in EMBEDDING_ENV_KEYS the `embedding`
section. LLM_API_KEY and EMBEDDING_API_KEY are read the same way but never enter the Config, so they are never dumped
into runs/.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal

import yaml
from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from depgraph.core.errors import DepgraphError, SetupError
from depgraph.core.layout import RunLayout

ENV_VAR = "DEPGRAPH_CONFIG"
# environment variable -> llm config key; `.env` wins over the shell, as for the Neo4j credentials
LLM_ENV_KEYS = {
    "LLM_BASE_URL": "base_url",
    "LLM_MODEL": "model",
    "LLM_API_KEY_HEADER": "api_key_header",
}
# the same for the embedding model, so the run machine's GPU needs no config edit
EMBEDDING_ENV_KEYS = {
    "EMBEDDING_DEVICE": "device",
    "EMBEDDING_DTYPE": "dtype",
    "EMBEDDING_BATCH_SIZE": "batch_size",
    "EMBEDDING_PROVIDER": "provider",
    "EMBEDDING_MODEL": "model",
    "EMBEDDING_REVISION": "revision",
    "EMBEDDING_BASE_URL": "base_url",
    "EMBEDDING_TOKENIZER": "tokenizer",
}
LLM_KEY_VAR = "LLM_API_KEY"  # secret: read on demand by llm_api_key(), never stored in Config
EMBEDDING_KEY_VAR = "EMBEDDING_API_KEY"  # secret, as LLM_API_KEY: read on demand by embedding_api_key()
# shared by the `depgraph` CLI and depgraph-upload (which must not import each other)
UPLOAD_LOCK = ("_kb", "LOCK")  # depgraph-upload's write lock in the dataset folder
UPLOAD_JOB_ENV = "DEPGRAPH_UPLOAD_JOB"  # set for the stages depgraph-upload runs: the CLI knows the lock is ours
CHECKPOINT_MIN_EDGES_PER_SECTION = 0.1  # post-G4 checkpoint from the plan (G4 exits 4 below it)


class _Section(BaseModel):
    # a misspelled key is an error, not a silently ignored setting (every config/*.yaml validates)
    model_config = ConfigDict(extra="forbid")


class LLMConfig(_Section):
    base_url: str  # an OpenAI-compatible server (vLLM, llama.cpp server, LM Studio), ending in /v1
    model: str
    # header carrying LLM_API_KEY when it is set: "Authorization" sends "Bearer <key>", any other header the bare key
    api_key_header: str = "Authorization"
    revision: str | None = None
    thinking: bool = False
    reasoning_effort: str | None = None
    temperature: float
    top_p: float
    top_k: int
    max_tokens: int
    timeout_s: float = 600  # whole request, including generation
    connect_timeout_s: float = 10  # TCP connect only: an unreachable host (VPN down) fails fast
    concurrency: int = Field(default=4, ge=1)  # G3 / G4 calls sent at once; 1 = one after another
    max_attempts: int = Field(default=3, ge=1)  # transport errors, HTTP 429 and 5xx are retried; other 4xx is not
    retry_backoff_s: float = 5  # pause after attempt k is k * retry_backoff_s
    # at most this many HTTP requests (retries included) start in any 60 s; None = no pacing. Not in the cache key
    max_requests_per_minute: int | None = Field(default=None, ge=1)
    # for servers that reject fields outside the OpenAI spec: body keys not to send (top_k, seed,
    # chat_template_kwargs, reasoning_effort, ...) and keys to add (e.g. max_completion_tokens). Both are in the
    # cache key when set; empty (the default) leaves the request and the key as they were
    omit_params: list[str] = []
    extra_body: dict[str, Any] = {}

    @field_validator("base_url")
    @classmethod
    def _http_url(cls, v: str) -> str:
        v = v.strip().rstrip("/")
        if not v.startswith(("http://", "https://")):
            raise ValueError(f"llm.base_url / LLM_BASE_URL must start with http:// or https://, got {v!r}")
        return v


class EmbeddingConfig(_Section):
    # local: sentence-transformers on this machine. openai: POST <base_url>/embeddings (OpenAI, vLLM, TEI, Ollama /v1)
    provider: Literal["local", "openai"] = "local"
    base_url: str | None = None  # provider openai only, ending in /v1
    model: str
    revision: str | None = None
    # Hugging Face repo of the tokenizer that counts tokens; None = `model`. Set it when `model` is an API model name
    tokenizer: str | None = None
    prefix: str = ""
    device: str | None = None  # None: sentence-transformers picks cuda, then mps, then cpu
    dtype: Literal["auto", "bfloat16", "float16", "float32"] = "auto"  # weights; the 8B model needs bf16 / fp16
    max_tokens: int = 512
    batch_size: int = 8

    @field_validator("device")
    @classmethod
    def _auto_device(cls, v: str | None) -> str | None:
        # an environment variable is always text: EMBEDDING_DEVICE=auto / null must not reach torch as a device name
        return None if v is None or v.strip().lower() in ("", "auto", "null", "none") else v.strip()

    @model_validator(mode="after")
    def _api_needs_url(self) -> EmbeddingConfig:
        if self.base_url is not None:
            self.base_url = self.base_url.strip().rstrip("/")
        if self.provider == "openai" and not (self.base_url or "").startswith(("http://", "https://")):
            raise ValueError(
                "embedding.provider openai needs embedding.base_url / EMBEDDING_BASE_URL (http[s]://.../v1)"
            )
        return self


class DatasetConfig(_Section):
    """The dataset this run builds on: a folder of raw markdown (see ingest/dataset.py), read-only."""

    root: Path
    holdout: Path | None = None  # JSONL of links hidden from the graph (kms-dataset link_masks.jsonl format)
    # document versions written by depgraph-upload; None or a missing file = no Version nodes. Not an
    # error when missing (unlike holdout): config/data.yaml names it before `depgraph-upload init` creates it
    versions: Path | None = None


class UploadConfig(_Section):
    """Document upload (`depgraph.upload`); refused unless `enabled`."""

    enabled: bool = False
    max_file_mb: float = Field(default=5, gt=0)
    max_files: int = Field(default=50, gt=0)
    max_job_mb: float = Field(default=50, gt=0)
    keep_snapshots: int = Field(default=5, ge=1)  # jobs whose snapshot/ and backup/ are kept


class ScopeConfig(_Section):
    """Which corpus documents this run uses: globs on the path relative to the dataset's docs/ folder."""

    include: list[str] = ["**"]
    limit_docs: int | None = None  # first N doc_ids (sorted) after include; None = all


class RelatedConfig(_Section):
    thresholds: list[float]
    top_k: list[int]
    load_criterion: str | None = None
    min_tokens: int = Field(default=0, ge=0)  # shorter sections (heading-only) get no RELATED edge
    sample_per_band: int = 20
    histogram_step: float = 0.05

    @field_validator("thresholds")
    @classmethod
    def _distinct_names(cls, v: list[float]) -> list[float]:
        # criteria and band labels name a threshold with 2 decimals: 0.875 and 0.88 would both be cosine:0.88
        names = [f"{t:.2f}" for t in v]
        if len(set(names)) != len(names):
            raise ValueError(f"thresholds {v} are not distinct at 2 decimals ({names})")
        return v


class DependsConfig(_Section):
    window: int
    candidates_per_section: int
    max_terms: int = 10
    term_match_min_cosine: float = 0.90
    min_tokens: int = Field(default=0, ge=0)  # G3 skips pairs with a shorter section, G4 the section (88, 89)
    # sections whose own heading is one of these (case and surrounding spaces ignored) are left out of G3 and G4
    skip_headings: list[str] = []
    min_term_idf: float = Field(default=0.0, ge=0.0)  # G4 never matches a term this common
    prompt: str = "depends_counterfactual"  # prompts/<name>.md the G3 / G4 judge uses
    # "pair": one judge call per directed pair (the reference method). "grouped": experimental, not yet shown to give
    # the same edges (see `depgraph depends-compare`): one call per section A with its candidates
    mode: Literal["pair", "grouped"] = "pair"
    grouped_prompt: str = "depends_grouped"  # prompts/<name>.md of the grouped judge
    max_group_tokens: int = Field(default=6000, gt=0)  # A plus its B sections per grouped call; larger groups split
    grouped_max_tokens: int = Field(default=8192, gt=0)  # answer budget of a grouped call (llm.max_tokens: per pair)
    grouped_reask: bool = True  # re-ask unsure / quote-not-found / parse-error grouped answers one pair at a time
    stop_check_calls: int = 100
    stop_max_rate: float = 0.10


class PassageConfig(_Section):
    """Passage nodes: each section's blocks packed into embedding-sized pieces."""

    enabled: bool = True
    target_tokens: int = Field(default=256, gt=0)  # packing budget, embedding-model tokens
    max_tokens: int | None = Field(default=None, gt=0)  # hard cap; None = embedding.max_tokens
    min_tokens: int = Field(default=40, ge=0)  # a shorter last passage is merged into the one before
    heading_prefix: bool = True  # heading path counted in the budget (and embedded); never stored in `text`


class Neo4jConfig(_Section):
    batch_size: int = 500


class PathsConfig(_Section):
    output: Path
    cache: Path
    runs: Path
    prompts: Path


class Config(_Section):
    run_id: str
    seed: int
    llm: LLMConfig
    embedding: EmbeddingConfig
    dataset: DatasetConfig
    scope: ScopeConfig
    related: RelatedConfig
    depends: DependsConfig
    passage: PassageConfig = PassageConfig()
    neo4j: Neo4jConfig
    upload: UploadConfig = UploadConfig()
    paths: PathsConfig
    config_file: Path
    env_overrides: list[str] = []  # names of the LLM_* / EMBEDDING_* variables used (never their values)

    # ---- derived locations -------------------------------------------------
    @property
    def out_dir(self) -> Path:
        return self.paths.output / self.run_id

    @property
    def layout(self) -> RunLayout:
        """Every file of this run under out_dir, by name (core/layout.py)."""
        return RunLayout(self.out_dir)

    @property
    def corpus_dir(self) -> Path:
        """Ingest output: documents/units/edges.jsonl + manifest.json (written by g0 or `ingest`)."""
        return self.layout.corpus

    @property
    def run_dir(self) -> Path:
        return self.paths.runs / self.run_id

    @property
    def passage_max_tokens(self) -> int:
        """The passage hard cap: `passage.max_tokens`, else the embedding model's input limit."""
        return self.passage.max_tokens or self.embedding.max_tokens

    @model_validator(mode="after")
    def _passage_budget(self) -> Config:
        if self.passage.target_tokens > self.passage_max_tokens:
            raise ValueError("passage.target_tokens must not exceed passage.max_tokens (or embedding.max_tokens)")
        return self

    def dump(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


def repo_root(config_file: Path) -> Path:
    """Relative paths in a config resolve against the repo root (parent of config/)."""
    return config_file.resolve().parent.parent


def _read_yaml(cfg_path: Path) -> dict[str, Any]:
    """The config file as a mapping; SetupError when it is missing, not YAML or not a mapping."""
    try:
        raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SetupError(f"STOP: config {cfg_path} not found") from None
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
        raise SetupError(f"STOP: config {cfg_path.name} cannot be read ({type(e).__name__}: {e})") from None
    if not isinstance(raw, dict):
        raise SetupError(f"STOP: config {cfg_path.name} is invalid (expected a YAML mapping, got {type(raw).__name__})")
    return raw


def load_config(path: str | Path | None = None) -> Config:
    if path is None:
        path = os.environ.get(ENV_VAR)
    if not path:
        raise DepgraphError(f"no config given: pass --config or set {ENV_VAR}")
    cfg_path = Path(path).resolve()
    raw = _read_yaml(cfg_path)
    root = repo_root(cfg_path)

    def resolve(value: str) -> Path:
        p = Path(value)
        return p if p.is_absolute() else (root / p).resolve()

    if isinstance(raw.get("paths"), dict):  # a missing or wrong `paths` is reported by the validation below
        for key, value in raw["paths"].items():
            if isinstance(value, str):  # anything else is reported by the validation below
                raw["paths"][key] = resolve(value)
    if isinstance(raw.get("dataset"), dict):
        for key in ("root", "holdout", "versions"):
            if isinstance(raw["dataset"].get(key), str) and raw["dataset"][key]:
                raw["dataset"][key] = resolve(raw["dataset"][key])
    if not isinstance(raw.setdefault("llm", {}), dict):
        raise SetupError(f"STOP: config {cfg_path.name} is invalid (llm: must be a mapping)")
    raw["config_file"] = cfg_path
    if not isinstance(raw.get("embedding", {}), dict):
        raise SetupError(f"STOP: config {cfg_path.name} is invalid (embedding: must be a mapping)")
    raw["env_overrides"] = apply_llm_env(raw["llm"], root / ".env")
    if "embedding" in raw:  # a missing section is reported by the validation below
        raw["env_overrides"] += apply_llm_env(raw["embedding"], root / ".env", EMBEDDING_ENV_KEYS)
    try:
        return Config.model_validate(raw)
    except ValidationError as e:
        problems = "; ".join(f"{'.'.join(map(str, x['loc'])) or '(top level)'}: {x['msg']}" for x in e.errors())
        raise SetupError(f"STOP: config {cfg_path.name} is invalid ({problems})") from e


def apply_llm_env(section: dict[str, Any], env_file: Path, keys: dict[str, str] = LLM_ENV_KEYS) -> list[str]:
    """Override `section` keys from the variables in `keys` (`.env` first, then the shell); returns the names used."""
    from_file = dotenv_values(env_file) if env_file.is_file() else {}
    used = []
    for name, key in keys.items():
        value = (from_file.get(name) or os.environ.get(name) or "").strip()
        if value:
            section[key] = value
            used.append(name)
    return used


def llm_api_key(config_file: Path, var: str = LLM_KEY_VAR) -> str | None:
    """LLM_API_KEY from the repo's `.env`, else the shell; None when unset or blank. Never logged or stored."""
    env_file = repo_root(config_file) / ".env"
    from_file = dotenv_values(env_file) if env_file.is_file() else {}
    return (from_file.get(var) or os.environ.get(var) or "").strip() or None


def embedding_api_key(config_file: Path) -> str | None:
    """EMBEDDING_API_KEY, read like LLM_API_KEY."""
    return llm_api_key(config_file, EMBEDDING_KEY_VAR)
