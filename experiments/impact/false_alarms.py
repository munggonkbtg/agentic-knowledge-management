"""False alarms next to recall (D4, docs/false_alarm_metric.md, decision 114).

A method ranks; a cut-off decides what it flags. Cut-offs are chosen on `dev` only, so that the mean recall over the
scorable events reaches a target R, then frozen in `cutoffs.json`; a later run may only apply them.

Rules (a rule is a dict, as written to cutoffs.json):
- `score` {tau}: flag every section scoring >= tau. Only for `embed`, whose cosine means the same in every event.
- `rank` {k}: flag the top k (option A). Every other method's scores are rank-based or normalised per event, so
  only their order can be compared; such a method can never flag nothing.
- `gate` {k, tau}: flag a section of the top k whose `embed` cosine is >= tau (option B): the one absolute score
  lets the other methods say "nothing".

Reported per rule: on the scorable events recall, precision and sections flagged at the cut-off; on the events with
no gold (`must_flag_units` empty), sections and documents flagged per event and the share with none flagged, split
like the recall summary into all / human_checked / by type.
"""

from __future__ import annotations

import statistics
from collections.abc import Mapping, Sequence
from typing import Any

from impact.harness import HUMAN_CHECKED, Case, bootstrap_interval, group_key

Ranked = Mapping[str, Sequence[tuple[str, float]]]  # event id -> (section, score), best first
Gates = Mapping[str, Mapping[str, float]]  # event id -> section -> `embed` cosine
Rule = dict[str, Any]

COMPARABLE = frozenset({"embed"})  # methods whose scores can take one threshold over all events
GATE_KS = (10, 20, 50)
GATE_TAUS = tuple(round(i / 100, 2) for i in range(101))
SENSITIVITY = (0.6, 0.9)


def flagged(rule: Rule, ranked: Sequence[tuple[str, float]], gate: Mapping[str, float] | None = None) -> list[str]:
    if rule["kind"] == "score":
        return [s for s, v in ranked if v >= rule["tau"]]
    if rule["kind"] == "rank":
        return [s for s, _ in ranked[: rule["k"]]]
    if rule["kind"] == "gate":
        g = gate or {}
        return [s for s, _ in ranked[: rule["k"]] if g.get(s, float("-inf")) >= rule["tau"]]
    raise ValueError(f"unknown cut-off rule {rule!r}")


def _recall(gold: frozenset[str], flags: Sequence[str]) -> float:
    return len(gold & set(flags)) / len(gold)


def gates_of(ranked: Ranked) -> dict[str, dict[str, float]]:
    """`embed`'s ranking as the lookup a gate rule reads."""
    return {e: dict(r) for e, r in ranked.items()}


def mean_recall(rule: Rule, cases: Sequence[Case], ranked: Ranked, gates: Gates | None = None) -> float:
    scorable = [c for c in cases if c.gold]
    return sum(_recall(c.gold, flagged(rule, ranked[c.event.event_id], _gate(gates, c))) for c in scorable) / len(
        scorable
    )


def _gate(gates: Gates | None, c: Case) -> Mapping[str, float] | None:
    return None if gates is None else gates[c.event.event_id]


def choose(kind: str, cases: Sequence[Case], ranked: Ranked, target: float, gates: Gates | None = None) -> Rule | None:
    """The strictest rule of `kind` whose mean recall over the scorable cases is >= `target`; None if none is.

    score: the highest tau; rank: the smallest k; gate: over GATE_KS x GATE_TAUS, the fewest sections flagged over
    all cases (scorable and not), ties to the higher tau, then the smaller k."""
    scorable = [c for c in cases if c.gold]
    if not scorable:
        return None
    if kind in ("score", "rank"):
        # recall only changes at a labelled section's score / rank: read those once, not the whole rankings
        at: list[tuple[int, list[float]]] = []  # (labelled sections, score or -rank of each one ranked)
        for c in scorable:
            got = [v if kind == "score" else -i for i, (s, v) in enumerate(ranked[c.event.event_id], 1) if s in c.gold]
            at.append((len(c.gold), got))
        for t in sorted({v for _, got in at for v in got}, reverse=True):
            if statistics.fmean(sum(v >= t for v in got) / n for n, got in at) >= target:
                return {"kind": "score", "tau": t} if kind == "score" else {"kind": "rank", "k": int(-t)}
        return None
    if kind == "gate":
        if gates is None:
            return None
        best: tuple[int, float, int] | None = None
        for k in GATE_KS:
            for tau in GATE_TAUS:
                rule = {"kind": "gate", "k": k, "tau": tau}
                if mean_recall(rule, cases, ranked, gates) < target:
                    break  # a higher tau flags fewer sections: recall only goes down
                n = sum(len(flagged(rule, ranked[c.event.event_id], _gate(gates, c))) for c in cases)
                key = (n, -tau, k)
                if best is None or key < best:
                    best = key
        return None if best is None else {"kind": "gate", "k": best[2], "tau": -best[1]}
    raise ValueError(f"unknown cut-off kind {kind!r}")


def kinds_for(method: str, has_gate: bool) -> list[str]:
    if method in COMPARABLE:
        return ["score"]
    return ["rank", "gate"] if has_gate else ["rank"]


def _no_gold_stats(counts: Sequence[tuple[int, int]], seed: int) -> dict[str, Any]:
    if not counts:
        return {"events": 0}
    sections = [float(s) for s, _ in counts]
    return {
        "events": len(counts),
        "flagged_mean": round(statistics.fmean(sections), 4),
        "flagged_mean_ci95": bootstrap_interval(sections, seed),
        "flagged_median": statistics.median(sections),
        "none_flagged_share": round(sum(s == 0 for s in sections) / len(sections), 4),
        "docs_flagged_mean": round(statistics.fmean(d for _, d in counts), 4),
    }


def measure(
    rule: Rule | None,
    cases: Sequence[Case],
    ranked: Ranked,
    doc_of: Mapping[str, str],
    gates: Gates | None = None,
    seed: int = 13,
) -> dict[str, Any]:
    """What `rule` flags: recall, precision and flags on the scorable cases; flags on the cases with no gold."""
    if rule is None:  # the target was not reached: what flagging everything ranked would give
        best = sum(_recall(c.gold, [s for s, _ in ranked[c.event.event_id]]) for c in cases if c.gold)
        n = sum(1 for c in cases if c.gold)
        return {"cutoff": None, "note": "target recall not reached", "recall_all_ranked": round(best / n, 4)}
    scorable, recalls, precisions, flags = [c for c in cases if c.gold], [], [], []
    for c in scorable:
        f = flagged(rule, ranked[c.event.event_id], _gate(gates, c))
        recalls.append(_recall(c.gold, f))
        flags.append(len(f))
        if f:
            precisions.append(len(c.gold & set(f)) / len(f))
    groups: dict[str, list[tuple[int, int]]] = {}
    checked: list[tuple[int, int]] = []
    every: list[tuple[int, int]] = []
    for c in cases:
        if c.gold:
            continue
        f = flagged(rule, ranked[c.event.event_id], _gate(gates, c))
        got = (len(f), len({doc_of[s] for s in f}))
        every.append(got)
        if c.event.label_quality in HUMAN_CHECKED:
            checked.append(got)
        e = c.event
        key = group_key({"source": e.source, "upload_as": e.upload_as, "classification": e.classification})
        groups.setdefault(key, []).append(got)
    return {
        "cutoff": rule,
        "scorable": {
            "events": len(scorable),
            "recall": round(statistics.fmean(recalls), 4),
            "precision": round(statistics.fmean(precisions), 4) if precisions else None,
            "flagged_mean": round(statistics.fmean(flags), 4),
        },
        "no_gold": {
            "all": _no_gold_stats(every, seed),
            "human_checked": _no_gold_stats(checked, seed),
            "by_type": {k: _no_gold_stats(v, seed) for k, v in sorted(groups.items())},
        },
    }
