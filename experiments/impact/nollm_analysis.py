import json, re, random, sys, statistics as st
from collections import defaultdict

R = "experiments/impact/results/"


def load(d, q="diff"):
    out = defaultdict(dict)
    for l in open(R + d + "/rows.jsonl"):
        r = json.loads(l)
        if r["query"] == q:
            out[r["method"]][r["event_id"]] = r
    return out


def mean(v):
    return sum(v) / len(v)


def signflip(d, n=20000, seed=13):
    rng = random.Random(seed)
    obs = abs(mean(d))
    c = 0
    for _ in range(n):
        c += abs(mean([x if rng.random() < 0.5 else -x for x in d])) >= obs - 1e-12
    return (c + 1) / (n + 1)


def boot(d, n=5000, seed=13):
    rng = random.Random(seed)
    m = sorted(mean(rng.choices(d, k=len(d))) for _ in range(n))
    return m[int(0.025 * n)], m[int(0.975 * n) - 1]


A = load("2026-12-24-nollm-R2-R4")
ev = sorted(A["rrf"])
S = json.load(open(R + "2026-12-24-nollm-R2-R4/summary.json"))
print("events", len(ev), "embedded", S["methods"]["embed"].get("embedded"), "edges", S["methods"]["graph"]["edges"])


def col(m, k):
    return [A[m][e][k] for e in ev]


def randavg(prefix, suffix, k):  # per-event mean over the 5 random graphs
    ms = [m for m in A if re.fullmatch(re.escape(prefix) + r"~rand\d+" + re.escape(suffix), m)]
    return [mean([A[m][e][k] for m in ms]) for e in ev], len(ms)


T = "/n5/h2/d0.9"
print(f"\n{'method':52s} R@10  R@50   MRR  docR@10 | dR@10 vs rrf [95% CI]  p")
rows = [
    "bm25",
    "embed",
    "rrf",
    "rm3",
    "rrf3:rm3",
    "rrf+ppr:REFERENCES+RELATED/n5",
    "rrf+ledger/n5",
    "rrf+dest:REFERENCES+RELATED/n5/h2/d0.9/w1.0/sum",
    "graphrank:COCHANGE" + T,
    "graphrank:TERM" + T,
    "grrf:COCHANGE" + T,
    "grrf:TERM" + T,
    "grrf:REFERENCES+RELATED" + T,
    "grrf:REFERENCES+RELATED,TERM,COCHANGE" + T,
    "grrf:REFERENCES+RELATED,TERM" + T,
    "grrf:REFERENCES+RELATED,COCHANGE" + T,
    "grrf:TERM,COCHANGE" + T,
    "rrf+dest:TERM/n5/h2/d0.9/w1.0/sum",
    "rrf+dest:REFERENCES+RELATED+TERM/n5/h2/d0.9/w1.0/sum",
]
P = {}
for m in rows:
    if m not in A:
        print("missing", m)
        continue
    d = [a - b for a, b in zip(col(m, "recall@10"), col("rrf", "recall@10"))]
    lo, hi = boot(d) if any(d) else (0, 0)
    p = signflip(d) if any(d) else 1.0
    P[m] = p
    print(
        f"{m:52s} {mean(col(m, 'recall@10')):.3f} {mean(col(m, 'recall@50')):.3f} {mean(col(m, 'reciprocal_rank')):.3f} {mean(col(m, 'doc_recall@10')):.3f}  | {mean(d):+.3f} [{lo:+.3f},{hi:+.3f}] {p:.3f}"
    )
print("\nvs own random graph (recall@10, per-event mean of 5 shuffles):")
for spec in ("COCHANGE", "TERM", "REFERENCES+RELATED", "REFERENCES+RELATED,TERM,COCHANGE"):
    for kind in ("grrf", "graphrank"):
        m = f"{kind}:{spec}{T}"
        if m not in A:
            continue
        rv, n = randavg(f"{kind}:{spec}", T, "recall@10")
        d = [a - b for a, b in zip(col(m, "recall@10"), rv)]
        print(
            f"  {m:50s} real {mean(col(m, 'recall@10')):.3f} random {mean(rv):.3f} (n={n}) diff {mean(d):+.3f} p {signflip(d) if any(d) else 1:.3f}"
        )
# Holm over the 4 pre-registered comparisons
d_rm3 = [
    a - b for a, b in zip(col("grrf:REFERENCES+RELATED,TERM,COCHANGE" + T, "recall@10"), col("rrf3:rm3", "recall@10"))
]
pre = {
    "grrf:COCHANGE vs rrf": P["grrf:COCHANGE" + T],
    "grrf:TERM vs rrf": P["grrf:TERM" + T],
    "grrf:all vs rrf": P["grrf:REFERENCES+RELATED,TERM,COCHANGE" + T],
    "grrf:all vs rrf3:rm3": signflip(d_rm3),
}
print("\nHolm:")
k = len(pre)
run = 0
for i, (n, p) in enumerate(sorted(pre.items(), key=lambda x: x[1])):
    run = max(run, min(1, p * (k - i)))
    print(f"  {n:24s} raw p {p:.3f} adjusted {run:.3f}")
print("grrf:all vs rrf3:rm3 mean diff", round(mean(d_rm3), 3))
# minimum detectable effect (two-sided 5%, power 80%) from the paired differences of the combined method
d = [a - b for a, b in zip(col("grrf:REFERENCES+RELATED,TERM,COCHANGE" + T, "recall@10"), col("rrf", "recall@10"))]
print("sd of paired diff", round(st.stdev(d), 3), "-> MDE ~", round(2.8 * st.stdev(d) / len(d) ** 0.5, 3))
# R5 subsets
best = "grrf:REFERENCES+RELATED,TERM,COCHANGE" + T


def sub(name, keep):
    es = [e for e in ev if keep(A["rrf"][e])]
    if not es:
        print(f"  {name:34s} n=0")
        return
    line = f"  {name:34s} n={len(es):3d}"
    for m in ("rrf", best, "grrf:TERM" + T, "grrf:COCHANGE" + T, "rrf3:rm3"):
        line += f" | {mean([A[m][e]['recall@10'] for e in es]):.3f}/{mean([A[m][e]['recall@50'] for e in es]):.3f}"
    print(line)


print("\nR5 subsets: recall@10/recall@50 for rrf | grrf:all | grrf:TERM | grrf:COCHANGE | rrf3:rm3")
sub("all", lambda r: True)
for key in sorted({f"{r['source']}|{r['upload_as']}|{r['classification']}" for r in A["rrf"].values()}):
    sub(key, lambda r, key=key: f"{r['source']}|{r['upload_as']}|{r['classification']}" == key)
sub("git events", lambda r: r["source"] == "git")
sub("new page", lambda r: r["upload_as"] == "new_knowledge")
sub("replaces a page", lambda r: r["upload_as"] != "new_knowledge")
sub("hard: rrf recall@10 < 1", lambda r: r["recall@10"] < 1)
sub("hard: rrf recall@10 == 0", lambda r: r["recall@10"] == 0)
# full query
F = load("2026-12-24-nollm-R2-R4", "full")
evf = sorted(F["rrf"])
print(
    "\nfull query recall@10:",
    {
        m.split("/")[0]: round(mean([F[m][e]["recall@10"] for e in evf]), 3)
        for m in ("rrf", best, "grrf:TERM" + T, "grrf:COCHANGE" + T, "rrf3:rm3")
    },
)
# grouped 5-fold CV over the 6 settings, for grrf:all
G = {f"c{c}_d{d}": load(f"2026-12-24-nollm-grid/c{c}_d{d}") for c in (2, 3) for d in (5, 10, 20)}
fact = {e: (A["rrf"][e].get("fact") or e) for e in ev}
groups = sorted(set(fact.values()))
random.Random(13).shuffle(groups)
fold = {g: i % 5 for i, g in enumerate(groups)}
print(
    "\ngrid (recall@10 on all dev):",
    {
        k: (
            round(mean([v[best][e]["recall@10"] for e in ev]), 3),
            round(mean([v["grrf:TERM" + T][e]["recall@10"] for e in ev]), 3),
            round(mean([v["grrf:COCHANGE" + T][e]["recall@10"] for e in ev]), 3),
        )
        for k, v in G.items()
    },
    "(all, TERM, COCHANGE)",
)
held = []
chosen = []
for f in range(5):
    tr = [e for e in ev if fold[fact[e]] != f]
    te = [e for e in ev if fold[fact[e]] == f]
    k = max(sorted(G), key=lambda k: mean([G[k][best][e]["recall@10"] for e in tr]))
    chosen.append(k)
    held += [(G[k][best][e]["recall@10"], A["rrf"][e]["recall@10"]) for e in te]
d = [a - b for a, b in held]
print(
    "CV: chosen per fold",
    chosen,
    "| held-out recall@10 grrf:all",
    round(mean([a for a, _ in held]), 3),
    "rrf",
    round(mean([b for _, b in held]), 3),
    "diff",
    round(mean(d), 3),
    "p",
    round(signflip(d), 3),
)
