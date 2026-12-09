"""The phase-8 experiment runner (docs/upload_experiment_plan.md sections 4-7, decision 83).

Mode A goes through `UploadService` exactly as a user's upload would (upload round, then the DEPENDS round; a G4
exit code 4 is answered with `load`). Mode B is `local_update.run_local_update`. Mode C is estimated from A's
calls. Per event the runner checks A against a continuous g0-g4 run with A's cache, runs B, measures, rolls A
back through the service and checks that the knowledge base is as before (independent events), or goes on to the
next event (the cumulative sequence).

The working folder is the parent of the config's `dataset.root` (`<work>/dataset` is a copy of the source
dataset, never the source itself): `<work>/base/` holds the base snapshot, `<work>/check/` the continuous run,
`<work>/b/` B's files. Results go to their own folder: `results.jsonl` (one row per event) and `report.md`.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import random
import shutil
import subprocess
import sys
import time
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

from depgraph.core.config import Config, load_config, repo_root
from depgraph.core.layout import RunLayout
from depgraph.shared.files import read_jsonl, sha256_file, write_json
from depgraph.shared.ingest.dataset import matches
from depgraph.shared.related import criteria
from depgraph_upload.jobs import Job
from depgraph_upload.runner import RunStage, StageRun
from depgraph_upload.service import NeedsDecision, UploadService
from depgraph_upload.store import docs_sha256
from upload_modes.local_update import run_local_update

UNREACHABLE_LLM = "http://127.0.0.1:9/v1"  # an uncached request fails at once instead of reaching a server
EDGE_FILES = ("edges_related", "edges_depends_within", "edges_depends_cross")
COMPARED = ("related", "depends_within", "depends_cross")
KB_PREFIX = "kubernetes/docs/"  # document_path_in_kb is relative to the dataset repository root
STAGES_G0_G4 = ("g0", "g1", "g2", "g3", "g4")
SAMPLE_PER_TYPE = 10

# (config file, stage, args) -> exit code. The real one is a `depgraph` subprocess; tests run the CLI in-process.
StageFn = Callable[[Path, str, list[str]], int]


def subprocess_stage(config_file: Path, stage: str, args: list[str]) -> int:
    cmd = [sys.executable, "-m", "depgraph.cli", "--config", str(config_file), stage, *args]
    return subprocess.run(cmd, cwd=repo_root(config_file), check=False).returncode


def service_runner(stage_fn: StageFn, config_file: Path) -> RunStage:
    """A RunStage for UploadService on top of a StageFn (the tests' in-process stages)."""

    def run(stage: str, args: list[str], log_path: Path, on_progress: Any) -> StageRun:
        t0 = time.perf_counter()
        code = stage_fn(config_file, stage, args)
        return StageRun(exit_code=code, seconds=round(time.perf_counter() - t0, 2), stderr_tail=f"{stage} exit {code}")

    return run


# ---------------------------------------------------------------- events


@dataclass(frozen=True)
class Event:
    event_id: str
    upload_as: str
    expected_classification: str | None
    label_quality: str | None
    document: Path
    dest_path: str
    must_flag_units: tuple[str, ...] = ()


def select_events(incoming: Path, split: str, include: list[str]) -> list[Event]:
    """Events of `split` whose destination is inside the run's scope, by event_id (plan section 4)."""
    out = []
    for row in read_jsonl(incoming / "index.jsonl"):
        if row["split"] != split:
            continue
        folder = incoming / Path(*row["folder"].split("/")[1:])  # "incoming_documents/<...>" -> <incoming>/<...>
        exp = json.loads((folder / "expected.json").read_text(encoding="utf-8"))
        path = exp["document_path_in_kb"]
        if not path.startswith(KB_PREFIX):
            continue
        dest = path[len(KB_PREFIX) :]
        if matches(dest, include) is None:
            continue
        out.append(
            Event(
                event_id=row["event_id"],
                upload_as=row["upload_as"],
                expected_classification=row.get("expected_classification"),
                label_quality=row.get("label_quality"),
                document=folder / "document.md",
                dest_path=dest,
                must_flag_units=tuple(exp.get("must_flag_units") or ()),
            )
        )
    return sorted(out, key=lambda e: e.event_id)


def cumulative_sequence(events: list[Event]) -> list[Event]:
    """The first event of each destination: several events rewrite the same page from T0 (plan section 4)."""
    seen: set[str] = set()
    out = []
    for e in events:
        if e.dest_path not in seen:
            seen.add(e.dest_path)
            out.append(e)
    return out


# ---------------------------------------------------------------- the working folder


@dataclass(frozen=True)
class Work:
    cfg: Config

    @property
    def root(self) -> Path:
        return self.cfg.dataset.root.parent

    @property
    def base(self) -> Path:
        return self.root / "base"

    @property
    def check(self) -> Path:
        return self.root / "check"

    def b(self, label: str) -> Path:
        return self.root / "b" / label

    def live(self) -> dict[str, Path]:
        """What an event changes and the base snapshot restores."""
        c = self.cfg
        return {"dataset": c.dataset.root, "output": c.out_dir, "runs": c.run_dir, "cache": c.paths.cache}


def _replace_tree(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    if src.exists():
        shutil.copytree(src, dst)


def snapshot_base(work: Work) -> None:
    for name, path in work.live().items():
        _replace_tree(path, work.base / name)


def restore_base(work: Work) -> None:
    for name, path in work.live().items():
        _replace_tree(work.base / name, path)


def kb_fingerprint(cfg: Config, kb_docs: Path) -> dict[str, str]:
    """docs/, the versions file and the G1 nodes as hashes: equal before an event and after its rollback (8.)."""
    docs = hashlib.sha256(json.dumps(docs_sha256(kb_docs), sort_keys=True).encode()).hexdigest()
    versions = cfg.dataset.versions
    return {
        "docs": docs,
        "versions": sha256_file(versions) if versions and versions.exists() else "",
        "nodes": sha256_file(cfg.layout.nodes) if cfg.layout.nodes.exists() else "",
    }


# ---------------------------------------------------------------- prepare (plan 5.1)


def prepare(cfg: Config, source: Path, stage_fn: StageFn, seed_cache: Path | None = None) -> dict[str, Any]:
    """Copy the source dataset into the working folder, build the base run (g0-g4), init the versions, snapshot."""
    work = Work(cfg)
    if source.resolve() == cfg.dataset.root.resolve():
        raise SystemExit("STOP: dataset.root must be a copy in the working folder, not the source dataset")
    _replace_tree(source / "docs", cfg.dataset.root / "docs")
    if (source / "dataset.yaml").exists():
        shutil.copy2(source / "dataset.yaml", cfg.dataset.root / "dataset.yaml")
    for p in (cfg.out_dir, cfg.run_dir, cfg.dataset.root / "_kb"):
        if p.exists():
            shutil.rmtree(p)
    cfg.paths.cache.mkdir(parents=True, exist_ok=True)
    if seed_cache is not None:
        for name in ("llm.sqlite", "embeddings.sqlite"):
            if (seed_cache / name).exists():
                shutil.copy2(seed_cache / name, cfg.paths.cache / name)
    seconds: dict[str, float] = {}
    for stage in STAGES_G0_G4:
        t0 = time.perf_counter()
        code = stage_fn(cfg.config_file, stage, ["--no-env"] if stage == "g0" else [])
        seconds[stage] = round(time.perf_counter() - t0, 2)
        if code not in (0, 4 if stage == "g4" else 0):
            raise SystemExit(f"STOP: base run: {stage} exited with code {code}")
        if stage == "g1":
            UploadService(cfg, neo4j_check=lambda c: {"ok": True}, llm_check=lambda c: {"ok": True}).init()
    snapshot_base(work)
    base = {"seconds": seconds, **_stage_costs(cfg.layout)}
    write_json(work.base / "base_stats.json", base)
    return base


def _stats(lay: RunLayout, name: str) -> dict[str, Any]:
    p = lay.stats(name)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _stage_costs(lay: RunLayout) -> dict[str, Any]:
    """LLM calls and embedded texts as G2-G4 recorded them in their stats."""
    g2, g3, g4 = _stats(lay, "g2_related"), _stats(lay, "g3_depends_within"), _stats(lay, "g4_depends_cross")
    keys = ("calls", "cache_hits", "new_calls", "seconds_per_call_mean")
    steps = {"g3": g3, "g4_def_use": g4.get("def_use") or {}, "g4_counterfactual": g4.get("counterfactual") or {}}
    emb, terms = g2.get("embedding") or {}, g4.get("term_matching") or {}
    return {
        "llm": {k: {x: v.get(x) for x in keys} for k, v in steps.items()},
        "embedding": {
            "g2_sections": {"texts": emb.get("texts", g2.get("sections")), "embedded": emb.get("embedded")},
            "g4_terms": {
                "texts": (terms.get("used_terms") or 0) + (terms.get("defined_terms") or 0),
                "embedded": terms.get("terms_embedded"),
            },
            "encode_seconds": (emb.get("encode_seconds") or 0.0) + (terms.get("encode_seconds") or 0.0),
        },
        "sections": g2.get("sections"),
        "g4_edges_per_section": g4.get("edges_per_section"),
    }


# ---------------------------------------------------------------- mode A through the service


def run_a(svc: UploadService, event: Event) -> dict[str, Any]:
    job = svc.create()
    f = svc.add_file(job.job_id, event.document.name, event.document.read_bytes())
    svc.update_file(job.job_id, f.file_id, upload_as=event.upload_as, dest_path=event.dest_path)  # type: ignore[arg-type]
    planned = svc.plan(job.job_id)
    item = (planned.plan or {})["files"][0]
    if not item.get("in_scope", True):
        raise SystemExit(f"STOP: {event.event_id}: {event.dest_path} is outside the run's scope")
    svc.commit(job.job_id)
    upload = svc.run(job.job_id)
    dep = svc.create_depends()
    exit4 = False
    try:
        depends = svc.run(dep.job_id)
    except NeedsDecision:
        exit4 = True
        depends = svc.decide(dep.job_id, "load")
    return {"upload": upload, "depends": depends, "doc_id": item["doc_id"], "exit4": exit4}


def _job_seconds(job: Job) -> float:
    return round(sum(s.seconds or 0.0 for s in job.stages), 2)


def rollback_a(svc: UploadService, jobs: dict[str, Any]) -> None:
    """The DEPENDS job first (a later job with a snapshot blocks the earlier one's rollback)."""
    svc.rollback(jobs["depends"].job_id)
    svc.rollback(jobs["upload"].job_id)


# ---------------------------------------------------------------- check A against a continuous run (plan 5.2.3)


def check_config(cfg: Config, work: Work) -> Path:
    """A copy of the experiment config writing to <work>/check/, with A's cache and an unreachable LLM."""
    raw = yaml.safe_load(cfg.config_file.read_text(encoding="utf-8"))
    root = repo_root(cfg.config_file)

    def absolute(v: str | None) -> str | None:
        return None if v is None else str((root / v).resolve()) if not Path(v).is_absolute() else v

    for k in ("root", "holdout", "versions"):
        if k in raw.get("dataset", {}):
            raw["dataset"][k] = absolute(raw["dataset"][k])
    raw["paths"] = {k: absolute(v) for k, v in raw["paths"].items()}
    raw["paths"]["output"] = str(work.check / "output")
    raw["paths"]["runs"] = str(work.check / "runs")
    raw["llm"]["base_url"] = UNREACHABLE_LLM
    raw.setdefault("upload", {})["enabled"] = False
    path = work.check / "config" / "check.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    return path


def check_a(cfg: Config, work: Work, stage_fn: StageFn) -> dict[str, Any]:
    """Run g0-g4 on A's docs/ with A's cache; every edge file must equal A's byte for byte (criterion 7)."""
    for old in (work.check / "output", work.check / "runs"):
        if old.exists():
            shutil.rmtree(old)
    path = check_config(cfg, work)
    for stage in STAGES_G0_G4:
        code = stage_fn(path, stage, ["--no-env"] if stage == "g0" else [])
        if code not in (0, 4 if stage == "g4" else 0):
            return {"ok": False, "failed_stage": stage, "exit_code": code}
    check = load_config(path).layout
    lay = cfg.layout
    files = {f: sha256_file(getattr(lay, f)) == sha256_file(getattr(check, f)) for f in EDGE_FILES}
    return {"ok": all(files.values()), "files": files}


# ---------------------------------------------------------------- mode B


def b_config(cfg: Config) -> Config:
    """A's config with the LLM pointed nowhere, in memory (`.env` would win over a yaml base_url)."""
    return cfg.model_copy(update={"llm": cfg.llm.model_copy(update={"base_url": UNREACHABLE_LLM})})


# ---------------------------------------------------------------- measures (plan section 6)


def _edges(lay: RunLayout, cfg: Config) -> dict[str, dict[str, dict]]:
    rule = criteria(cfg.related.thresholds, cfg.related.top_k)[
        cfg.related.load_criterion or f"top_k:{min(cfg.related.top_k)}"
    ]
    related = {
        e["edge_id"]: e
        for e in read_jsonl(lay.edges_related)
        if rule(
            {
                "cosine": e["attrs"]["cosine"],
                "rank_source": e["attrs"]["rank_source"],
                "rank_target": e["attrs"]["rank_target"],
            }
        )
    }
    return {
        "related": related,
        "depends_within": {e["edge_id"]: e for e in read_jsonl(lay.edges_depends_within)},
        "depends_cross": {e["edge_id"]: e for e in read_jsonl(lay.edges_depends_cross)},
    }


def precision_recall(a: Iterable[str], b: Iterable[str]) -> dict[str, Any]:
    sa, sb = set(a), set(b)
    tp = len(sa & sb)
    return {
        "a": len(sa),
        "b": len(sb),
        "both": tp,
        "precision": round(tp / len(sb), 4) if sb else None,
        "recall": round(tp / len(sa), 4) if sa else None,
    }


def _adjacency(edges: dict[str, dict[str, dict]]) -> dict[str, set[str]]:
    adj: dict[str, set[str]] = defaultdict(set)
    for kind in COMPARED:
        for e in edges[kind].values():
            adj[e["source"]].add(e["target"])
            adj[e["target"]].add(e["source"])
    return adj


def within_hops(adj: dict[str, set[str]], start: set[str], hops: int) -> set[str]:
    seen, frontier = set(start), set(start)
    for _ in range(hops):
        frontier = {n for x in frontier for n in adj.get(x, ())} - seen
        seen |= frontier
    return seen


def unit_sections(units_file: Path, unit_ids: Iterable[str]) -> dict[str, str | None]:
    """unit_id -> the id of the section holding it (None when the unit is not in the corpus)."""
    want = set(unit_ids)
    if not want:
        return {}
    units = {u["unit_id"]: u for u in read_jsonl(units_file)}

    def section_of(uid: str) -> str | None:
        u = units.get(uid)
        while u is not None and u["unit_type"] not in ("section", "document"):
            u = units.get(u.get("parent_id") or "")
        return u["unit_id"] if u is not None and u["unit_type"] == "section" else None

    return {uid: section_of(uid) for uid in sorted(want)}


def measure(cfg: Config, b_dir: Path, doc_id: str, must_flag_units: tuple[str, ...]) -> dict[str, Any]:
    a, b = _edges(cfg.layout, cfg), _edges(RunLayout(b_dir), cfg)
    nodes = {n["node_id"]: n for n in read_jsonl(cfg.layout.nodes)}
    upload = {n for n, x in nodes.items() if x["node_type"] == "Section" and x["doc_id"] == doc_id}
    adj_a, adj_b = _adjacency(a), _adjacency(b)
    near = within_hops(adj_a, upload, 1) - upload
    out: dict[str, Any] = {"upload_sections": len(upload), "compare": {}, "differences": {}}
    for kind in COMPARED:
        out["compare"][kind] = precision_recall(a[kind], b[kind])
        where: dict[str, int] = defaultdict(int)
        for eid in set(a[kind]) ^ set(b[kind]):
            e = a[kind].get(eid) or b[kind][eid]
            ends = {e["source"], e["target"]}
            where["touches_upload" if ends & upload else "one_hop" if ends & near else "elsewhere"] += 1
        out["differences"][kind] = dict(where)
    sections = unit_sections(cfg.layout.corpus / "units.jsonl", must_flag_units)
    flagged = {s for s in sections.values() if s is not None and s in nodes}
    reach_a, reach_b = within_hops(adj_a, upload, 2), within_hops(adj_b, upload, 2)
    out["must_flag"] = {
        "units": len(sections),
        "sections_in_graph": len(flagged),
        "units_left_out": sum(1 for s in sections.values() if s is None or s not in nodes),
        "reached_a": len(flagged & reach_a),
        "reached_b": len(flagged & reach_b),
    }
    return out


def diff_sample(cfg: Config, b_dir: Path, seed: int, label: str) -> dict[str, list[dict]]:
    """Up to SAMPLE_PER_TYPE differing edges per type, seeded per event and type, for the report."""
    a, b = _edges(cfg.layout, cfg), _edges(RunLayout(b_dir), cfg)
    out = {}
    for kind in COMPARED:
        rows = [{"edge_id": e, "in": "a_only"} for e in sorted(set(a[kind]) - set(b[kind]))]
        rows += [{"edge_id": e, "in": "b_only"} for e in sorted(set(b[kind]) - set(a[kind]))]
        rng = random.Random(f"{seed}|{label}|{kind}")
        out[kind] = sorted(rng.sample(rows, min(SAMPLE_PER_TYPE, len(rows))), key=lambda r: r["edge_id"])
    return out


# ---------------------------------------------------------------- costs (A measured; B and C estimated)


def _spc(costs: dict[str, Any], base: dict[str, Any], step: str) -> float:
    for src in (costs, base):
        v = ((src.get("llm") or {}).get(step) or {}).get("seconds_per_call_mean")
        if v:
            return float(v)
    return 0.0


def _seconds_per_text(costs: dict[str, Any], base: dict[str, Any]) -> float:
    for src in (costs, base):
        emb = src.get("embedding") or {}
        n = sum((emb.get(k) or {}).get("embedded") or 0 for k in ("g2_sections", "g4_terms"))
        if n:
            return float(emb.get("encode_seconds") or 0.0) / n
    return 0.0


def costs(a: dict[str, Any], a_costs: dict[str, Any], b_stats: dict[str, Any], base: dict[str, Any]) -> dict[str, Any]:
    steps = ("g3", "g4_def_use", "g4_counterfactual")
    spt = _seconds_per_text(a_costs, base)
    a_llm = {s: (a_costs["llm"].get(s) or {}).get("new_calls") or 0 for s in steps}
    b_llm = {s: (b_stats["cost"]["llm"].get(s) or {}).get("not_in_base_cache", 0) for s in steps}
    b_emb = sum(v["not_in_base_cache"] for v in b_stats["cost"]["embedding"].values())
    c_llm = {s: (a_costs["llm"].get(s) or {}).get("calls") or 0 for s in steps}
    c_emb = sum((a_costs["embedding"].get(k) or {}).get("texts") or 0 for k in ("g2_sections", "g4_terms"))
    return {
        "a": {
            "llm_new": a_llm,
            "embedded": {k: (a_costs["embedding"].get(k) or {}).get("embedded") for k in ("g2_sections", "g4_terms")},
            "seconds_upload_round": _job_seconds(a["upload"]),
            "seconds_depends_round": _job_seconds(a["depends"]),
            "exit4": a["exit4"],
        },
        "b": {
            "llm_new": b_llm,
            "embedded": b_emb,
            "seconds_estimate": round(sum(b_llm[s] * _spc(a_costs, base, s) for s in steps) + b_emb * spt, 1),
            "seconds_measured_from_cache": b_stats["wall_seconds"],
        },
        "c": {
            "llm": c_llm,
            "embedded": c_emb,
            "seconds_estimate": round(sum(c_llm[s] * _spc(a_costs, base, s) for s in steps) + c_emb * spt, 1),
        },
        "estimates": "B and C seconds = requests x A's seconds per call per step + texts x seconds per embedded text",
    }


# ---------------------------------------------------------------- the loop


@dataclass
class Runner:
    cfg: Config
    stage_fn: StageFn = subprocess_stage
    service_kwargs: dict[str, Any] = field(default_factory=dict)

    @property
    def work(self) -> Work:
        return Work(self.cfg)

    def service(self) -> UploadService:
        kw = dict(self.service_kwargs)
        if self.stage_fn is not subprocess_stage:
            kw.setdefault("run_stage", service_runner(self.stage_fn, self.cfg.config_file))
        return UploadService(self.cfg, **kw)

    def base_stats(self) -> dict[str, Any]:
        return json.loads((self.work.base / "base_stats.json").read_text(encoding="utf-8"))

    def event(self, e: Event, mode: str, step: int, b_base: Path, known: frozenset[str]) -> dict[str, Any]:
        svc = self.service()
        before = kb_fingerprint(self.cfg, svc.kb.docs)
        t0 = time.perf_counter()
        a = run_a(svc, e)
        a_seconds = round(time.perf_counter() - t0, 1)
        a_costs = _stage_costs(self.cfg.layout)
        check = check_a(self.cfg, self.work, self.stage_fn)
        b_dir = self.work.b(f"{mode}-{step:03d}-{e.event_id}")
        b_stats = run_local_update(b_config(self.cfg), b_base, b_dir, self.work.base / "cache", known)
        row: dict[str, Any] = {
            "event_id": e.event_id,
            "mode": mode,
            "step": step,
            "upload_as": e.upload_as,
            "expected_classification": e.expected_classification,
            "label_quality": e.label_quality,
            "dest_path": e.dest_path,
            "doc_id": a["doc_id"],
            "a_check": check,
            "a_seconds_total": a_seconds,
            "b_change": {k: b_stats[k] for k in ("sections_changed", "sections_removed", "documents_changed")},
            **measure(self.cfg, b_dir, a["doc_id"], e.must_flag_units),
            "costs": costs(a, a_costs, b_stats, self.base_stats()),
            "sample": diff_sample(self.cfg, b_dir, self.cfg.seed, e.event_id),
            "b_dir": str(b_dir),
            "b_new_keys": b_stats["cost"]["new_keys"],
        }
        if mode == "independent":
            rollback_a(svc, a)
            after = kb_fingerprint(self.cfg, svc.kb.docs)
            row["rollback_ok"] = after == before
        return row

    def run(self, events: list[Event], mode: str, results: Path, stop_after: int | None = None) -> list[dict[str, Any]]:
        """Independent: every event from the base; cumulative: one sequence without going back."""
        results.mkdir(parents=True, exist_ok=True)
        rows: list[dict[str, Any]] = []
        known: frozenset[str] = frozenset()
        b_base = self.work.base / "output"
        restore_base(self.work)
        for step, e in enumerate(events, 1):
            if mode == "independent":
                restore_base(self.work)
                b_base = self.work.base / "output"
            row = self.event(e, mode, step, b_base, known)
            if mode == "cumulative":
                b_base = Path(row["b_dir"])
                known = known | frozenset(row["b_new_keys"])
            row.pop("b_new_keys")
            rows.append(row)
            with (results / "results.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            if not row["a_check"]["ok"] or row.get("rollback_ok") is False:
                raise SystemExit(f"STOP: {e.event_id}: A check {row['a_check']} rollback_ok {row.get('rollback_ok')}")
            if stop_after is not None and step >= stop_after:
                break
        restore_base(self.work)
        return rows


# ---------------------------------------------------------------- report (plan section 7)


def _mean(xs: list[float | None]) -> float | None:
    v = [x for x in xs if x is not None]
    return round(sum(v) / len(v), 4) if v else None


def report(rows: list[dict[str, Any]], base: dict[str, Any]) -> str:
    lines = ["# Upload experiment: memoized rebuild (A) vs local update (B)", ""]
    lines += [
        "Generated by `experiments/upload_modes/experiment.py` (docs/upload_experiment_plan.md). A is the reference;",
        "B and C seconds are estimates (requests x A's seconds per call).",
        "",
        f"Base run: {base.get('sections')} sections; stage seconds {base.get('seconds')}.",
        "",
    ]
    for mode in ("independent", "cumulative"):
        rs = [r for r in rows if r["mode"] == mode]
        if not rs:
            continue
        lines += [f"## {mode.capitalize()} ({len(rs)} events)", ""]
        lines += ["| type | precision mean | recall mean | edges A total | edges B total |", "|---|---|---|---|---|"]
        for kind in COMPARED:
            cs = [r["compare"][kind] for r in rs]
            lines.append(
                f"| {kind} | {_mean([c['precision'] for c in cs])} | {_mean([c['recall'] for c in cs])} "
                f"| {sum(c['a'] for c in cs)} | {sum(c['b'] for c in cs)} |"
            )
        lines += ["", "| mode | LLM requests | texts embedded | seconds |", "|---|---|---|---|"]
        a_llm = sum(sum(r["costs"]["a"]["llm_new"].values()) for r in rs)
        a_emb = sum(sum(v or 0 for v in r["costs"]["a"]["embedded"].values()) for r in rs)
        a_sec = sum(r["costs"]["a"]["seconds_upload_round"] + r["costs"]["a"]["seconds_depends_round"] for r in rs)
        lines.append(f"| A (measured) | {a_llm} | {a_emb} | {round(a_sec, 1)} |")
        for m in ("b", "c"):
            llm = sum(sum((r["costs"][m].get("llm_new") or r["costs"][m].get("llm")).values()) for r in rs)
            emb = sum(r["costs"][m]["embedded"] for r in rs)
            sec = sum(r["costs"][m]["seconds_estimate"] for r in rs)
            lines.append(f"| {m.upper()} (estimate) | {llm} | {emb} | {round(sec, 1)} |")
        exit4 = sum(r["costs"]["a"]["exit4"] for r in rs)
        lines += ["", f"G4 exit code 4 in A: {exit4} of {len(rs)} events.", ""]
        lines += [
            "| step | event | upload_as | P/R related | P/R within | P/R cross | must_flag reached A/B (in graph) |",
            "|---|---|---|---|---|---|---|",
        ]
        for r in rs:
            pr = " | ".join(f"{r['compare'][k]['precision']}/{r['compare'][k]['recall']}" for k in COMPARED)
            mf = r["must_flag"]
            lines.append(
                f"| {r['step']} | {r['event_id']} | {r['upload_as']} | {pr} "
                f"| {mf['reached_a']}/{mf['reached_b']} ({mf['sections_in_graph']}) |"
            )
        lines.append("")
    return "\n".join(lines) + "\n"


def write_report(results: Path, base: dict[str, Any]) -> Path:
    rows = read_jsonl(results / "results.jsonl")
    path = results / "report.md"
    path.write_text(report(rows, base), encoding="utf-8")
    return path


def event_dicts(events: list[Event]) -> list[dict[str, Any]]:
    return [asdict(e) | {"document": str(e.document)} for e in events]


def in_process_stage(config_file: Path, stage: str, args: list[str]) -> int:
    """For tests: the depgraph CLI in this process, its stdout kept off the caller's."""
    from depgraph.cli import main

    with contextlib.redirect_stdout(io.StringIO()):
        return main(["--config", str(config_file), stage, *args])
