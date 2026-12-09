# upload_modes: the phase-8 experiment

Code for [`docs/upload_experiment_plan.md`](../../docs/upload_experiment_plan.md) (decision 83). It lives outside
`src/` because it calls internals of G2 and G4, which `depgraph_upload` may not import; it is not installed, and
nothing in `src/` imports it (`tests/test_architecture.py`).

| File | What |
|---|---|
| `local_update.py` | Mode B, the local update: recomputes only what touches the sections that changed since a base run (plan section 3) |

Tests: `tests/test_local_update.py` (part of `uv run pytest`; pyproject puts `experiments/` on the test path).
mypy checks the package as `upload_modes`.

```python
from upload_modes.local_update import run_local_update

stats = run_local_update(cfg_after_upload, base_run_dir, out_dir, base_cache_dir)
```

`cfg_after_upload.paths.cache` must hold mode A's caches after the same upload, and `llm.base_url` should point at
an unreachable port (`http://127.0.0.1:9`) so a request missing from that cache fails instead of reaching a server.
`stats["cost"]` counts the LLM requests and texts to embed that were not in `base_cache_dir`.
