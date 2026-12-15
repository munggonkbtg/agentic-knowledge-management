"""C7: the same dataset gives byte-identical corpus records whatever the Python hash seed (set and dict order)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from qa.harness import FIXTURES

SCRIPT = """
import hashlib, json, sys
from pathlib import Path
from depgraph.shared.ingest import build_corpus
from depgraph.shared.ingest.dataset import open_source
docs, units, edges, det = build_corpus(open_source(Path(sys.argv[1])))
blob = json.dumps([docs, units, edges, det.get("unresolved")], sort_keys=False, ensure_ascii=False, default=str)
print(hashlib.sha256(blob.encode()).hexdigest())
"""


@pytest.mark.parametrize("name", sorted(p.name for p in FIXTURES.iterdir() if (p / "docs").is_dir()))
def test_corpus_is_the_same_under_two_hash_seeds(name: str, tmp_path: Path) -> None:
    out = []
    for seed in ("1", "4242"):
        env = {**os.environ, "PYTHONHASHSEED": seed, "PYTHONIOENCODING": "utf-8"}
        r = subprocess.run([sys.executable, "-c", SCRIPT, str(FIXTURES / name)], capture_output=True, text=True,
                           env=env, cwd=tmp_path, timeout=120)  # fmt: skip
        assert r.returncode == 0, r.stderr[-2000:]
        out.append(r.stdout.strip())
    assert out[0] == out[1]
