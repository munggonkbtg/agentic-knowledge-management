"""QA-023 (decision 113): a number in a stats file can be traced to the code, dataset, labels and config bytes."""

from __future__ import annotations

import subprocess

import pytest

from depgraph.shared.common import stats_header
from depgraph.shared.files import sha256_file
from depgraph.shared.runrecord import REPO, rel_path

FIELDS = ("code_commit", "dataset_commit", "labels_sha256", "config_sha256")


@pytest.mark.real_git
def test_stats_header_names_the_commits_and_hashes(make_config, tmp_path):  # type: ignore[no-untyped-def]
    holdout = tmp_path / "holdout.jsonl"
    holdout.write_text('{"source": "a", "target": "b"}\n', encoding="utf-8")
    cfg = make_config(dataset={"holdout": str(holdout)})
    head = stats_header(cfg, "G0", "m")
    assert list(head)[: 4 + len(FIELDS)] == ["stage", "run_id", "created_at", "measured", *FIELDS]
    commit = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True).stdout
    assert head["code_commit"].split("+")[0] == commit.strip()
    assert head["dataset_commit"] is None  # the test dataset is not in a git repository
    assert head["labels_sha256"] == sha256_file(holdout)
    assert head["config_sha256"] == sha256_file(cfg.config_file)


def test_without_git_the_commits_are_none_not_guessed(cfg):  # type: ignore[no-untyped-def]
    head = stats_header(cfg, "G1", "m", fingerprint="f")
    assert head["code_commit"] is None and head["dataset_commit"] is None and head["labels_sha256"] is None


def test_paths_are_written_relative_to_the_repository():  # type: ignore[no-untyped-def]
    assert rel_path(REPO / "output" / "exp-impact-01" / "corpus") == "output/exp-impact-01/corpus"
    assert rel_path(REPO.parent / "kms-dataset" / "kubernetes") == "../kms-dataset/kubernetes"
    assert rel_path(None) is None
