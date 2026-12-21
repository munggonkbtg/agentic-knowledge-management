"""The files of one run under output/<run_id>/: the contract between the stages.

Every stage reads its inputs and writes its outputs through these names, so a file is renamed in one place and
a stage that reads a file another stage no longer writes fails at type-check time, not by finding nothing.
The corpus files inside `corpus/` belong to `depgraph.ingest`, which writes them to any folder.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RunLayout:
    root: Path  # output/<run_id>

    def rel(self, path: Path) -> str:
        """`path` relative to the run folder, with forward slashes (the file names written into the stats)."""
        return path.relative_to(self.root).as_posix()

    def stats(self, name: str) -> Path:
        """stats/<name>.json, written by every stage."""
        return self.root / "stats" / f"{name}.json"

    def running(self, stage: str) -> Path:
        """<stage>.running: G3 / G4 create it before their first call and remove it when the step ends (its files
        then replaced, or kept as they were after a stop); left behind, G5 refuses the run (QA-016)."""
        return self.root / f"{stage}.running"

    # ---- G0 -> G1
    @property
    def corpus(self) -> Path:
        """Folder: documents/units/edges.jsonl + manifest.json (written by G0 or `depgraph ingest`)."""
        return self.root / "corpus"

    # ---- G1 -> G2, G3, G4, G5
    @property
    def nodes(self) -> Path:
        return self.root / "nodes.jsonl"

    @property
    def edges_structural(self) -> Path:
        """CONTAINS and REFERENCES (G1 -> G5)."""
        return self.root / "edges_structural.jsonl"

    @property
    def passages(self) -> Path:
        """Passage nodes (G1 -> G5); kept out of nodes.jsonl so G2-G4 fingerprints do not change."""
        return self.root / "passages.jsonl"

    @property
    def edges_passage(self) -> Path:
        """CONTAINS Section -> Passage and NEXT_PASSAGE (G1 -> G5)."""
        return self.root / "edges_passage.jsonl"

    @property
    def versions(self) -> Path:
        """Version nodes (G1 -> G5), from the dataset's versions.jsonl; absent when the dataset has none."""
        return self.root / "versions.jsonl"

    @property
    def edges_version(self) -> Path:
        """HAS_VERSION and SUPERSEDES (G1 -> G5)."""
        return self.root / "edges_version.jsonl"

    @property
    def edges_out_of_scope(self) -> Path:
        """Links whose target lies outside the scope; kept out of the graph (G1 only)."""
        return self.root / "edges_out_of_scope.jsonl"

    # ---- G2 -> G4, G5
    @property
    def embeddings(self) -> Path:
        """Section vectors (G2 -> G4), rows in the order of `embedding_ids`."""
        return self.root / "embeddings.npy"

    @property
    def embedding_ids(self) -> Path:
        return self.root / "embeddings_ids.json"

    @property
    def edges_related(self) -> Path:
        """Every stored RELATED pair (G2 -> G5, filtered there by `related.load_criterion`)."""
        return self.root / "edges_related.jsonl"

    @property
    def related_sample(self) -> Path:
        """Pairs per cosine / rank band for human review (G2 only)."""
        return self.root / "review" / "related_sample.csv"

    # ---- G3 -> G5
    @property
    def edges_depends_within(self) -> Path:
        return self.root / "edges_depends_within.jsonl"

    @property
    def depends_within_judgements(self) -> Path:
        return self.root / "depends_within_judgements.jsonl"

    @property
    def depends_within_unsure(self) -> Path:
        return self.root / "depends_within_unsure.jsonl"

    @property
    def depends_within_partial(self) -> Path:
        """G3's judgements so far, appended while it runs; removed when G3 ends without a stop. A stopped or crashed
        G3 leaves it for reading; nothing loads it (G5 reads only the files above, written at G3's end)."""
        return self.root / "depends_within_judgements.partial.jsonl"

    @property
    def depends_compare(self) -> Path:
        """Folder of `depgraph depends-compare` (report.json, disagreements.jsonl); read by people only."""
        return self.root / "review" / "depends_compare"

    # ---- G4 -> G5
    @property
    def def_use(self) -> Path:
        return self.root / "def_use.jsonl"

    @property
    def candidates(self) -> Path:
        return self.root / "candidates.jsonl"

    @property
    def edges_depends_cross(self) -> Path:
        return self.root / "edges_depends_cross.jsonl"

    @property
    def depends_cross_judgements(self) -> Path:
        return self.root / "depends_cross_judgements.jsonl"

    @property
    def depends_cross_unsure(self) -> Path:
        return self.root / "depends_cross_unsure.jsonl"
