# False alarms next to recall (D4): design

Status: **approved 2026-12-15 as written** (R = 0.8 as a per-event mean; A and B both reported; every no-gold
event counted). Built in `experiments/impact/false_alarms.py` (decision 114). Nothing is run on `test`.

## The problem

Every impact method ranks sections; none decides which to flag. Recall@k answers "is the right section near the
top", but a method that always lists 50 sections looks as good on an event with nothing to flag as one that lists
none. To count false alarms a method needs a **cut-off**: a rule that turns its scores into "flag / don't flag".
The cut-off is chosen on `dev` only, then frozen.

## Which scores can be compared between events

A score cut-off (one number τ for all events) only makes sense when a score means the same thing in every event.

| Method | Score | Comparable between events? |
|---|---|---|
| `e5` (embed) | cosine of the section with its nearest query piece, one model | **yes** |
| `bm25` | raw BM25; grows with the query's length and the rarity of its words | no |
| `rrf` | Σ 1 / (60 + rank): fixed by ranks alone, the top section always gets ≥ 1/61 | no (rank only) |
| graph variants, `dest` variants | base scores min-max normalised per event, so the best section is always 1 | no |

For methods that aren't comparable there are two options, and I propose reporting both:

- **A. Rank cut-off.** Flag the top k. This is honest but shows the weakness: on a no-gold event the method flags
  k sections (fewer only when it scores fewer). It can never say "nothing is affected".
- **B. Gate by the embed score.** Flag a section when it is in the method's top k **and** its `e5` cosine is ≥
  τ_gate. The one absolute score in the set lets `rrf` and the graph variants say "nothing". `e5` scores are
  already computed and memoised, so the gate costs nothing to run. k and τ_gate are chosen together on dev.

I'd leave a BM25 normalisation (dividing by the query's own score) as a later option, not part of this round.

## Choosing the cut-off (dev only)

- Target: **mean recall over the scorable dev events ≥ R, with R = 0.8**, the same per-event mean that `report.md`
  already shows. For reference, on dev `rrf`/diff reaches 0.81 at k = 20 and `e5`/full reaches 0.68 at k = 50, so
  R = 0.8 separates the methods without being out of reach.
- Score cut-off: the **highest** τ that reaches R. Rank cut-off: the **smallest** k. Gate: over a small grid of k
  (10, 20, 50) and τ_gate (every 0.01), the pair with the fewest sections flagged over all dev events that still
  reaches R.
- A method that never reaches R is reported as "R not reached", with its recall when every ranked section is
  flagged.
- Sensitivity: also report R = 0.6 and 0.9. These are not used to pick a method.
- The cut-offs are written to `cutoffs.json` in the dev results folder. A later test run may only read that file;
  it never chooses its own.

## What is reported (per method and query, next to recall)

On the **scorable** events (93 on dev):
- the cut-off;
- recall at the cut-off;
- precision at the cut-off;
- mean sections flagged.

On the **events with no gold** (`must_flag_units` empty; 37 on dev):
- **mean sections flagged per event**, with a 95 % bootstrap interval (seed 13);
- the median;
- **share of events with none flagged**;
- mean documents flagged.

Both are split as today into `all`, `human_checked` and by type. The no-gold events by type matter most: an
additive page should flag nothing, but a no-gold label can also mean "not labelled", so `human_checked` is the
group to trust.

Summary fields that exist today stay unchanged; a new key `false_alarms` is added. In `report.md`, the table gets
two columns, "flagged per no-gold event" and "none flagged (%)", after recall@k.

## Changes (when approved)

- `harness.evaluate` also runs the no-gold cases. Today it skips them; that is the only behaviour change. Their
  rows carry the scores needed, not new labels.
- Add `harness.choose_cutoff(...)` and `harness.false_alarms(...)`.
- In `run_impact.py`:
  - `--target-recall 0.8` chooses the cut-offs on dev and writes `cutoffs.json`;
  - `--cutoffs <file>` applies frozen cut-offs and is refused together with `--target-recall`;
  - `--split test --target-recall` is refused.
- `report.py` gets the two new columns.
- Tests use fake methods and events: a hand-checked cut-off, a no-gold event with no flags, the refusal on
  `test`, and the gate.

## Questions for the owner

1. Is R = 0.8 (mean per-event recall) the right target, or should it be pooled over gold sections?
2. Report the gate (B) next to the rank cut-off (A), or A only?
3. Count every no-gold event, or only those whose expected classification says "no impact"?
