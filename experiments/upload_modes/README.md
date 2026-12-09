# upload_modes: the phase-8 experiment

Code for [`docs/upload_experiment_plan.md`](../../docs/upload_experiment_plan.md) (decision 83). It lives outside
`src/` because it calls internals of G2 and G4, which `depgraph_upload` may not import; it is not installed, and
nothing in `src/` imports it (`tests/test_architecture.py`).

| File | What |
|---|---|
| `local_update.py` | Mode B, the local update: recomputes only what touches the sections that changed since a base run (plan section 3) |
| `experiment.py` | The runner: base build, mode A through `UploadService`, the check of A, mode B, measures, rollback, report (plan sections 4-7) |
| `../run_upload_modes.py` | Its command line |

## Running it

The config is `config/exp_upload_modes.yaml` (in `config/` so `.env` with the Neo4j credentials is found). Its
`dataset.root` is a copy in `experiments/upload_modes/work/` (git-ignored); `kms-dataset` is only read.

```powershell
uv run python experiments/run_upload_modes.py prepare --config config/exp_upload_modes.yaml --source ../kms-dataset/kubernetes --seed-cache cache
uv run python experiments/run_upload_modes.py run --config config/exp_upload_modes.yaml --incoming ../kms-dataset/kubernetes/eval/incoming_documents --results experiments/upload_modes/results/2026-12-xx --list
uv run python experiments/run_upload_modes.py run --config config/exp_upload_modes.yaml --incoming ../kms-dataset/kubernetes/eval/incoming_documents --results experiments/upload_modes/results/2026-12-xx --mode independent --stop-after 1
```

`prepare` copies `docs/` and `dataset.yaml`, runs g0-g4 (the LLM server must be on), writes version 1 of every
page and snapshots everything to `work/base/`. `run` needs the LLM server (A's DEPENDS round) and Neo4j (A's G5
loads `exp-upload-a` into Aura; delete that run there when the experiment ends). `--stop-after 1` is the
first-event check of plan 8.3. Each event appends a row to `results.jsonl`; `report.md` is written at the end
(`report` writes it again from the rows).

Tests: `tests/test_local_update.py` (part of `uv run pytest`; pyproject puts `experiments/` on the test path).
mypy checks the package as `upload_modes`.

```python
from upload_modes.local_update import run_local_update

stats = run_local_update(cfg_after_upload, base_run_dir, out_dir, base_cache_dir)
```

`cfg_after_upload.paths.cache` must hold mode A's caches after the same upload, and `llm.base_url` should point at
an unreachable port (`http://127.0.0.1:9`) so a request missing from that cache fails instead of reaching a server.
`stats["cost"]` counts the LLM requests and texts to embed that were not in `base_cache_dir`.
