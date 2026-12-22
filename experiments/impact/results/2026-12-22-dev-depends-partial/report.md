# Impact finding: results

Split `dev`; 4158 sections; 130 events, 93 with labels (the others are not scored); 32 events have a `diff` query different from `full`.

Every number is a mean over events. recall@k: share of an event's labelled sections in the top k. doc_recall@k: share of its labelled documents with a section in the top k. MRR: mean reciprocal rank of the first labelled section. Interval: 95 % bootstrap over events (seed 13).

Graph variants are named `<base>+<edges>/n<seeds>/h<hops>/d<decay>`; the graph is the knowledge base before the upload, reached from the base method's best sections (experiments/impact/graph.py).

- code_commit: `d06902bee9f678e96bccff52c2900ebdcf7924dc`
- dataset_commit: `63ed108d40d3458d868d2329b4244f849eaae5ad`
- config: `config/exp_impact.yaml`
- config_sha256: `58fa6551fcdd8c8222b7c41fa0dab2b96f7a8d9db742f376a48bae57ed0fdfa2`
- seed: `13`
- embedding_model: `Qwen/Qwen3-Embedding-8B@1d8ad4ca9b3dd8059ad90a75d4983776a23d44af`
- depends_model: `deep10/Qwen3.8-Flash-Next`

Method settings:

```json
{
 "embed": {
  "model": "Qwen/Qwen3-Embedding-8B",
  "revision": "1d8ad4ca9b3dd8059ad90a75d4983776a23d44af",
  "dtype": "bfloat16",
  "max_tokens": 4096,
  "query_pieces": 1215,
  "seconds": 2.9,
  "encode_seconds": 0.0,
  "texts": 1136,
  "cached": 1136,
  "embedded": 0
 },
 "graph": {
  "related_criterion": "top_k:5",
  "files": {
   "edges_structural.jsonl": 6441,
   "edges_related.jsonl": 38389
  },
  "depends_file": {
   "file": "output/g3-snapshots/depends_within_judgements.partial.20261222T1439.jsonl",
   "sha256": "7ea2dd36f0ac181ecd9ed77ff42e8e7246279e40c125b31a5fd36ece8577ded9",
   "rows": 5682,
   "partial": true
  },
  "edges": {
   "REFERENCES": 2283,
   "RELATED": 13371,
   "DEPENDS": 383
  },
  "edge_sets_skipped_no_edges": [],
  "seeds": [
   0,
   5
  ],
  "hops": [
   2
  ],
  "decay": [
   0.7,
   0.9
  ],
  "normalisation": "min-max over candidates",
  "dest_weight": [
   1.0
  ],
  "combine": [
   "sum"
  ]
 }
}
```

## All scorable events

| method / query | events | recall@10 (95%) | recall@5 (95%) | recall@20 (95%) | recall@50 (95%) | MRR (95%) | doc_recall@10 | precision@10 |
|---|---|---|---|---|---|---|---|---|
| bm25/full | 93 | 0.509 (0.427–0.594) | 0.460 (0.379–0.542) | 0.656 (0.575–0.733) | 0.802 (0.730–0.866) | 0.502 (0.424–0.590) | 0.772 | 0.112 |
| bm25/diff | 93 | 0.611 (0.532–0.689) | 0.540 (0.462–0.617) | 0.737 (0.662–0.807) | 0.871 (0.818–0.918) | 0.591 (0.509–0.674) | 0.812 | 0.127 |
| embed/full | 93 | 0.447 (0.364–0.534) | 0.337 (0.264–0.418) | 0.569 (0.484–0.654) | 0.705 (0.624–0.782) | 0.371 (0.296–0.449) | 0.733 | 0.102 |
| embed/diff | 93 | 0.550 (0.467–0.628) | 0.440 (0.358–0.519) | 0.671 (0.597–0.744) | 0.786 (0.715–0.848) | 0.478 (0.396–0.555) | 0.785 | 0.117 |
| rrf/full | 93 | 0.622 (0.541–0.702) | 0.534 (0.456–0.617) | 0.749 (0.674–0.818) | 0.841 (0.774–0.900) | 0.563 (0.483–0.650) | 0.857 | 0.141 |
| rrf/diff | 93 | 0.702 (0.629–0.775) | 0.599 (0.523–0.673) | 0.840 (0.781–0.894) | 0.916 (0.873–0.957) | 0.637 (0.561–0.717) | 0.878 | 0.153 |
| rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum/full | 93 | 0.622 (0.540–0.701) | 0.529 (0.451–0.612) | 0.738 (0.661–0.808) | 0.836 (0.773–0.895) | 0.561 (0.479–0.648) | 0.844 | 0.142 |
| rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum/diff | 93 | 0.686 (0.614–0.764) | 0.577 (0.501–0.654) | 0.808 (0.745–0.869) | 0.884 (0.831–0.934) | 0.633 (0.553–0.716) | 0.855 | 0.150 |
| rrf+dest:REFERENCES+RELATED/n5/h2/d0.9/w1.0/sum/full | 93 | 0.626 (0.547–0.707) | 0.539 (0.460–0.625) | 0.711 (0.633–0.784) | 0.793 (0.727–0.858) | 0.543 (0.460–0.630) | 0.855 | 0.141 |
| rrf+dest:REFERENCES+RELATED/n5/h2/d0.9/w1.0/sum/diff | 93 | 0.707 (0.633–0.780) | 0.615 (0.539–0.692) | 0.808 (0.745–0.870) | 0.880 (0.829–0.927) | 0.625 (0.546–0.705) | 0.876 | 0.153 |
| bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum/full | 93 | 0.575 (0.491–0.660) | 0.453 (0.375–0.538) | 0.677 (0.590–0.756) | 0.759 (0.681–0.830) | 0.519 (0.436–0.604) | 0.821 | 0.128 |
| bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum/diff | 93 | 0.667 (0.592–0.746) | 0.534 (0.452–0.617) | 0.790 (0.720–0.855) | 0.839 (0.778–0.898) | 0.604 (0.522–0.687) | 0.876 | 0.141 |
| rrf+dest:DEPENDS/n0/h2/d0.9/w1.0/sum/full | 93 | 0.622 (0.541–0.702) | 0.534 (0.456–0.617) | 0.749 (0.674–0.818) | 0.841 (0.774–0.900) | 0.563 (0.483–0.650) | 0.857 | 0.141 |
| rrf+dest:DEPENDS/n0/h2/d0.9/w1.0/sum/diff | 93 | 0.702 (0.629–0.775) | 0.599 (0.523–0.673) | 0.840 (0.781–0.894) | 0.916 (0.873–0.957) | 0.637 (0.561–0.717) | 0.878 | 0.153 |
| rrf+dest:DEPENDS/n5/h2/d0.9/w1.0/sum/full | 93 | 0.622 (0.541–0.702) | 0.482 (0.405–0.566) | 0.745 (0.671–0.815) | 0.841 (0.774–0.900) | 0.480 (0.405–0.560) | 0.857 | 0.141 |
| rrf+dest:DEPENDS/n5/h2/d0.9/w1.0/sum/diff | 93 | 0.702 (0.629–0.775) | 0.557 (0.481–0.636) | 0.836 (0.777–0.892) | 0.916 (0.873–0.957) | 0.540 (0.465–0.619) | 0.878 | 0.153 |
| bm25+dest:DEPENDS/n5/h2/d0.7/w1.0/sum/full | 93 | 0.505 (0.424–0.591) | 0.433 (0.354–0.514) | 0.653 (0.572–0.730) | 0.796 (0.725–0.859) | 0.464 (0.388–0.550) | 0.772 | 0.111 |
| bm25+dest:DEPENDS/n5/h2/d0.7/w1.0/sum/diff | 93 | 0.608 (0.527–0.686) | 0.513 (0.435–0.591) | 0.733 (0.658–0.804) | 0.866 (0.812–0.914) | 0.543 (0.463–0.624) | 0.812 | 0.126 |
| rrf+dest:REFERENCES+RELATED+DEPENDS/n0/h2/d0.9/w1.0/sum/full | 93 | 0.622 (0.540–0.701) | 0.529 (0.451–0.612) | 0.738 (0.661–0.808) | 0.836 (0.773–0.895) | 0.561 (0.478–0.648) | 0.844 | 0.142 |
| rrf+dest:REFERENCES+RELATED+DEPENDS/n0/h2/d0.9/w1.0/sum/diff | 93 | 0.686 (0.614–0.764) | 0.577 (0.501–0.654) | 0.808 (0.745–0.869) | 0.884 (0.831–0.934) | 0.633 (0.553–0.716) | 0.855 | 0.150 |
| rrf+dest:REFERENCES+RELATED+DEPENDS/n5/h2/d0.9/w1.0/sum/full | 93 | 0.626 (0.547–0.707) | 0.539 (0.460–0.625) | 0.711 (0.633–0.784) | 0.804 (0.736–0.867) | 0.543 (0.460–0.630) | 0.855 | 0.141 |
| rrf+dest:REFERENCES+RELATED+DEPENDS/n5/h2/d0.9/w1.0/sum/diff | 93 | 0.707 (0.633–0.780) | 0.615 (0.539–0.692) | 0.808 (0.745–0.870) | 0.880 (0.829–0.927) | 0.625 (0.546–0.705) | 0.876 | 0.153 |
| bm25+dest:REFERENCES+RELATED+DEPENDS/n5/h2/d0.7/w1.0/sum/full | 93 | 0.575 (0.491–0.660) | 0.453 (0.375–0.538) | 0.677 (0.590–0.756) | 0.770 (0.695–0.841) | 0.519 (0.437–0.604) | 0.821 | 0.128 |
| bm25+dest:REFERENCES+RELATED+DEPENDS/n5/h2/d0.7/w1.0/sum/diff | 93 | 0.667 (0.592–0.746) | 0.534 (0.452–0.617) | 0.790 (0.720–0.855) | 0.839 (0.778–0.898) | 0.604 (0.523–0.687) | 0.876 | 0.141 |

## Paired against the strongest baseline without a graph

Baseline: the best recall@10 among the methods without a graph, on this split and query. Difference: method minus baseline, mean over the same events, 95 % bootstrap interval. p: two-sided sign-flip test, 10000 flips, not corrected for the number of comparisons.

| method / query | baseline | recall@10 difference (95%), p, better / worse | recall@50 difference (95%), p, better / worse | reciprocal_rank difference (95%), p, better / worse |
|---|---|---|---|---|
| bm25/full | rrf | -0.113 (-0.179..-0.050), p=0.0008, 8 / 26 | -0.039 (-0.083..+0.004), p=0.0870, 3 / 14 | -0.061 (-0.127..+0.008), p=0.0817, 21 / 40 |
| bm25/diff | rrf | -0.091 (-0.174..-0.013), p=0.0273, 11 / 27 | -0.045 (-0.071..-0.021), p=0.0007, 0 / 12 | -0.047 (-0.116..+0.029), p=0.1919, 15 / 37 |
| embed/full | rrf | -0.175 (-0.251..-0.100), p=0.0001, 6 / 34 | -0.136 (-0.197..-0.078), p=0.0002, 3 / 28 | -0.192 (-0.266..-0.119), p=0.0001, 13 / 61 |
| embed/diff | rrf | -0.152 (-0.217..-0.092), p=0.0001, 4 / 30 | -0.130 (-0.185..-0.078), p=0.0001, 3 / 25 | -0.160 (-0.243..-0.081), p=0.0002, 15 / 52 |
| rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum/full | rrf | +0.000 (-0.027..+0.021), p=1.0000, 2 / 1 | -0.005 (-0.038..+0.027), p=1.0000, 1 / 2 | -0.002 (-0.015..+0.005), p=0.9515, 10 / 5 |
| rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum/diff | rrf | -0.016 (-0.070..+0.032), p=0.6805, 3 / 4 | -0.032 (-0.080..+0.011), p=0.2539, 2 / 5 | -0.004 (-0.038..+0.025), p=0.8091, 7 / 5 |
| rrf+dest:REFERENCES+RELATED/n5/h2/d0.9/w1.0/sum/full | rrf | +0.004 (-0.026..+0.037), p=0.8586, 5 / 5 | -0.047 (-0.090..-0.005), p=0.0285, 2 / 12 | -0.021 (-0.043..-0.002), p=0.0480, 17 / 16 |
| rrf+dest:REFERENCES+RELATED/n5/h2/d0.9/w1.0/sum/diff | rrf | +0.004 (-0.026..+0.037), p=0.8586, 5 / 5 | -0.036 (-0.073..+0.001), p=0.0519, 3 / 11 | -0.012 (-0.035..+0.010), p=0.3160, 12 / 14 |
| bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum/full | rrf | -0.047 (-0.108..+0.007), p=0.1066, 9 / 14 | -0.082 (-0.147..-0.018), p=0.0142, 6 / 19 | -0.044 (-0.122..+0.030), p=0.2732, 27 / 35 |
| bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum/diff | rrf | -0.035 (-0.103..+0.030), p=0.2918, 11 / 16 | -0.077 (-0.134..-0.023), p=0.0047, 3 / 16 | -0.034 (-0.108..+0.046), p=0.3962, 22 / 29 |
| rrf+dest:DEPENDS/n0/h2/d0.9/w1.0/sum/full | rrf | +0.000 (+0.000..+0.000), p=1.0000, 0 / 0 | +0.000 (+0.000..+0.000), p=1.0000, 0 / 0 | +0.000 (+0.000..+0.000), p=1.0000, 0 / 0 |
| rrf+dest:DEPENDS/n0/h2/d0.9/w1.0/sum/diff | rrf | +0.000 (+0.000..+0.000), p=1.0000, 0 / 0 | +0.000 (+0.000..+0.000), p=1.0000, 0 / 0 | +0.000 (+0.000..+0.000), p=1.0000, 0 / 0 |
| rrf+dest:DEPENDS/n5/h2/d0.9/w1.0/sum/full | rrf | +0.000 (+0.000..+0.000), p=1.0000, 0 / 0 | +0.000 (+0.000..+0.000), p=1.0000, 0 / 0 | -0.083 (-0.127..-0.044), p=0.0001, 0 / 25 |
| rrf+dest:DEPENDS/n5/h2/d0.9/w1.0/sum/diff | rrf | +0.000 (+0.000..+0.000), p=1.0000, 0 / 0 | +0.000 (+0.000..+0.000), p=1.0000, 0 / 0 | -0.097 (-0.143..-0.056), p=0.0001, 0 / 24 |
| bm25+dest:DEPENDS/n5/h2/d0.7/w1.0/sum/full | rrf | -0.116 (-0.184..-0.054), p=0.0006, 8 / 27 | -0.044 (-0.089..-0.001), p=0.0563, 3 / 15 | -0.099 (-0.164..-0.029), p=0.0051, 19 / 46 |
| bm25+dest:DEPENDS/n5/h2/d0.7/w1.0/sum/diff | rrf | -0.094 (-0.178..-0.015), p=0.0223, 11 / 28 | -0.050 (-0.077..-0.024), p=0.0004, 0 / 13 | -0.095 (-0.168..-0.012), p=0.0111, 14 / 46 |
| rrf+dest:REFERENCES+RELATED+DEPENDS/n0/h2/d0.9/w1.0/sum/full | rrf | +0.000 (-0.027..+0.021), p=1.0000, 2 / 1 | -0.005 (-0.038..+0.027), p=1.0000, 1 / 2 | -0.002 (-0.015..+0.005), p=0.9509, 10 / 5 |
| rrf+dest:REFERENCES+RELATED+DEPENDS/n0/h2/d0.9/w1.0/sum/diff | rrf | -0.016 (-0.070..+0.032), p=0.6805, 3 / 4 | -0.032 (-0.080..+0.011), p=0.2539, 2 / 5 | -0.004 (-0.038..+0.025), p=0.8091, 7 / 5 |
| rrf+dest:REFERENCES+RELATED+DEPENDS/n5/h2/d0.9/w1.0/sum/full | rrf | +0.004 (-0.026..+0.037), p=0.8586, 5 / 5 | -0.037 (-0.073..+0.001), p=0.0568, 2 / 11 | -0.020 (-0.042..-0.002), p=0.0523, 18 / 15 |
| rrf+dest:REFERENCES+RELATED+DEPENDS/n5/h2/d0.9/w1.0/sum/diff | rrf | +0.004 (-0.026..+0.037), p=0.8586, 5 / 5 | -0.036 (-0.073..+0.001), p=0.0519, 3 / 11 | -0.012 (-0.035..+0.010), p=0.3157, 12 / 14 |
| bm25+dest:REFERENCES+RELATED+DEPENDS/n5/h2/d0.7/w1.0/sum/full | rrf | -0.047 (-0.108..+0.007), p=0.1066, 9 / 14 | -0.071 (-0.134..-0.008), p=0.0246, 6 / 18 | -0.044 (-0.122..+0.030), p=0.2754, 28 / 34 |
| bm25+dest:REFERENCES+RELATED+DEPENDS/n5/h2/d0.7/w1.0/sum/diff | rrf | -0.035 (-0.103..+0.030), p=0.2918, 11 / 16 | -0.077 (-0.134..-0.023), p=0.0047, 3 / 16 | -0.033 (-0.107..+0.046), p=0.4009, 22 / 29 |

## Human-checked labels only

| method / query | events | recall@10 (95%) | recall@5 (95%) | recall@20 (95%) | recall@50 (95%) | MRR (95%) | doc_recall@10 | precision@10 |
|---|---|---|---|---|---|---|---|---|
| bm25/full | 17 | 0.613 (0.456–0.765) | 0.578 (0.422–0.735) | 0.760 (0.588–0.902) | 0.897 (0.814–0.971) | 0.596 (0.417–0.762) | 0.804 | 0.135 |
| bm25/diff | 17 | 0.701 (0.559–0.838) | 0.667 (0.500–0.824) | 0.819 (0.686–0.931) | 0.897 (0.814–0.971) | 0.645 (0.468–0.797) | 0.833 | 0.147 |
| embed/full | 17 | 0.475 (0.294–0.662) | 0.407 (0.221–0.608) | 0.667 (0.490–0.833) | 0.706 (0.539–0.853) | 0.341 (0.186–0.511) | 0.765 | 0.106 |
| embed/diff | 17 | 0.593 (0.422–0.765) | 0.466 (0.270–0.662) | 0.755 (0.608–0.882) | 0.824 (0.696–0.931) | 0.473 (0.302–0.655) | 0.853 | 0.118 |
| rrf/full | 17 | 0.667 (0.480–0.833) | 0.647 (0.461–0.824) | 0.819 (0.676–0.941) | 0.917 (0.838–0.985) | 0.670 (0.474–0.853) | 0.892 | 0.147 |
| rrf/diff | 17 | 0.726 (0.559–0.873) | 0.706 (0.529–0.863) | 0.877 (0.770–0.966) | 0.917 (0.838–0.985) | 0.774 (0.606–0.912) | 0.892 | 0.153 |
| rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum/full | 17 | 0.667 (0.480–0.833) | 0.647 (0.461–0.824) | 0.819 (0.676–0.941) | 0.858 (0.730–0.966) | 0.669 (0.472–0.853) | 0.892 | 0.147 |
| rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum/diff | 17 | 0.667 (0.480–0.833) | 0.647 (0.461–0.824) | 0.819 (0.676–0.941) | 0.858 (0.730–0.966) | 0.746 (0.555–0.912) | 0.892 | 0.147 |
| rrf+dest:REFERENCES+RELATED/n5/h2/d0.9/w1.0/sum/full | 17 | 0.706 (0.539–0.853) | 0.647 (0.461–0.824) | 0.760 (0.613–0.892) | 0.873 (0.745–0.980) | 0.668 (0.472–0.853) | 0.892 | 0.147 |
| rrf+dest:REFERENCES+RELATED/n5/h2/d0.9/w1.0/sum/diff | 17 | 0.765 (0.608–0.902) | 0.706 (0.529–0.863) | 0.819 (0.701–0.922) | 0.931 (0.853–1.000) | 0.774 (0.604–0.912) | 0.892 | 0.153 |
| bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum/full | 17 | 0.681 (0.510–0.843) | 0.647 (0.480–0.814) | 0.789 (0.647–0.912) | 0.873 (0.745–0.980) | 0.651 (0.481–0.818) | 0.951 | 0.153 |
| bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum/diff | 17 | 0.740 (0.583–0.882) | 0.647 (0.480–0.814) | 0.848 (0.730–0.951) | 0.931 (0.853–1.000) | 0.696 (0.526–0.843) | 0.951 | 0.159 |
| rrf+dest:DEPENDS/n0/h2/d0.9/w1.0/sum/full | 17 | 0.667 (0.480–0.833) | 0.647 (0.461–0.824) | 0.819 (0.676–0.941) | 0.917 (0.838–0.985) | 0.670 (0.474–0.853) | 0.892 | 0.147 |
| rrf+dest:DEPENDS/n0/h2/d0.9/w1.0/sum/diff | 17 | 0.726 (0.559–0.873) | 0.706 (0.529–0.863) | 0.877 (0.770–0.966) | 0.917 (0.838–0.985) | 0.774 (0.606–0.912) | 0.892 | 0.153 |
| rrf+dest:DEPENDS/n5/h2/d0.9/w1.0/sum/full | 17 | 0.667 (0.480–0.833) | 0.529 (0.343–0.726) | 0.819 (0.676–0.941) | 0.917 (0.838–0.985) | 0.608 (0.411–0.793) | 0.892 | 0.147 |
| rrf+dest:DEPENDS/n5/h2/d0.9/w1.0/sum/diff | 17 | 0.726 (0.559–0.873) | 0.647 (0.461–0.824) | 0.877 (0.770–0.966) | 0.917 (0.838–0.985) | 0.632 (0.451–0.804) | 0.892 | 0.153 |
| bm25+dest:DEPENDS/n5/h2/d0.7/w1.0/sum/full | 17 | 0.613 (0.456–0.765) | 0.578 (0.422–0.735) | 0.740 (0.569–0.892) | 0.897 (0.814–0.971) | 0.579 (0.392–0.750) | 0.804 | 0.135 |
| bm25+dest:DEPENDS/n5/h2/d0.7/w1.0/sum/diff | 17 | 0.701 (0.559–0.838) | 0.608 (0.431–0.774) | 0.799 (0.652–0.926) | 0.897 (0.814–0.971) | 0.565 (0.401–0.722) | 0.833 | 0.147 |
| rrf+dest:REFERENCES+RELATED+DEPENDS/n0/h2/d0.9/w1.0/sum/full | 17 | 0.667 (0.480–0.833) | 0.647 (0.461–0.824) | 0.819 (0.676–0.941) | 0.858 (0.730–0.966) | 0.669 (0.472–0.853) | 0.892 | 0.147 |
| rrf+dest:REFERENCES+RELATED+DEPENDS/n0/h2/d0.9/w1.0/sum/diff | 17 | 0.667 (0.480–0.833) | 0.647 (0.461–0.824) | 0.819 (0.676–0.941) | 0.858 (0.730–0.966) | 0.746 (0.555–0.912) | 0.892 | 0.147 |
| rrf+dest:REFERENCES+RELATED+DEPENDS/n5/h2/d0.9/w1.0/sum/full | 17 | 0.706 (0.539–0.853) | 0.647 (0.461–0.824) | 0.760 (0.613–0.892) | 0.931 (0.853–1.000) | 0.670 (0.475–0.853) | 0.892 | 0.147 |
| rrf+dest:REFERENCES+RELATED+DEPENDS/n5/h2/d0.9/w1.0/sum/diff | 17 | 0.765 (0.608–0.902) | 0.706 (0.529–0.863) | 0.819 (0.701–0.922) | 0.931 (0.853–1.000) | 0.774 (0.604–0.912) | 0.892 | 0.153 |
| bm25+dest:REFERENCES+RELATED+DEPENDS/n5/h2/d0.7/w1.0/sum/full | 17 | 0.681 (0.510–0.843) | 0.647 (0.480–0.814) | 0.789 (0.647–0.912) | 0.931 (0.853–1.000) | 0.653 (0.485–0.818) | 0.951 | 0.153 |
| bm25+dest:REFERENCES+RELATED+DEPENDS/n5/h2/d0.7/w1.0/sum/diff | 17 | 0.740 (0.583–0.882) | 0.647 (0.480–0.814) | 0.848 (0.730–0.951) | 0.931 (0.853–1.000) | 0.699 (0.531–0.843) | 0.951 | 0.159 |

## recall@10 by event type (source | upload_as | classification)

| method / query | git|existing_knowledge_update|None | git|new_knowledge|None | synthetic|existing_knowledge_update|superseding | synthetic|new_knowledge|conflicting | synthetic|new_knowledge|superseding |
|---|---|---|---|---|---|
| (events) | 3 | 1 | 26 | 29 | 34 |
| bm25/full | 0.333 | 0.000 | 0.500 | 0.569 | 0.495 |
| bm25/diff | 0.333 | 0.000 | 0.865 | 0.569 | 0.495 |
| embed/full | 0.667 | 0.000 | 0.269 | 0.451 | 0.574 |
| embed/diff | 0.679 | 0.000 | 0.635 | 0.451 | 0.574 |
| rrf/full | 0.359 | 0.000 | 0.519 | 0.695 | 0.679 |
| rrf/diff | 0.679 | 0.000 | 0.769 | 0.695 | 0.679 |
| rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum/full | 0.359 | 0.000 | 0.519 | 0.695 | 0.679 |
| rrf+dest:REFERENCES+RELATED/n0/h2/d0.9/w1.0/sum/diff | 0.679 | 0.000 | 0.712 | 0.695 | 0.679 |
| rrf+dest:REFERENCES+RELATED/n5/h2/d0.9/w1.0/sum/full | 0.359 | 1.000 | 0.519 | 0.655 | 0.696 |
| rrf+dest:REFERENCES+RELATED/n5/h2/d0.9/w1.0/sum/diff | 0.679 | 1.000 | 0.769 | 0.655 | 0.696 |
| bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum/full | 0.333 | 0.000 | 0.558 | 0.583 | 0.620 |
| bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum/diff | 0.667 | 0.000 | 0.846 | 0.583 | 0.620 |
| rrf+dest:DEPENDS/n0/h2/d0.9/w1.0/sum/full | 0.359 | 0.000 | 0.519 | 0.695 | 0.679 |
| rrf+dest:DEPENDS/n0/h2/d0.9/w1.0/sum/diff | 0.679 | 0.000 | 0.769 | 0.695 | 0.679 |
| rrf+dest:DEPENDS/n5/h2/d0.9/w1.0/sum/full | 0.359 | 0.000 | 0.519 | 0.695 | 0.679 |
| rrf+dest:DEPENDS/n5/h2/d0.9/w1.0/sum/diff | 0.679 | 0.000 | 0.769 | 0.695 | 0.679 |
| bm25+dest:DEPENDS/n5/h2/d0.7/w1.0/sum/full | 0.333 | 0.000 | 0.500 | 0.557 | 0.495 |
| bm25+dest:DEPENDS/n5/h2/d0.7/w1.0/sum/diff | 0.333 | 0.000 | 0.865 | 0.557 | 0.495 |
| rrf+dest:REFERENCES+RELATED+DEPENDS/n0/h2/d0.9/w1.0/sum/full | 0.359 | 0.000 | 0.519 | 0.695 | 0.679 |
| rrf+dest:REFERENCES+RELATED+DEPENDS/n0/h2/d0.9/w1.0/sum/diff | 0.679 | 0.000 | 0.712 | 0.695 | 0.679 |
| rrf+dest:REFERENCES+RELATED+DEPENDS/n5/h2/d0.9/w1.0/sum/full | 0.359 | 1.000 | 0.519 | 0.655 | 0.696 |
| rrf+dest:REFERENCES+RELATED+DEPENDS/n5/h2/d0.9/w1.0/sum/diff | 0.679 | 1.000 | 0.769 | 0.655 | 0.696 |
| bm25+dest:REFERENCES+RELATED+DEPENDS/n5/h2/d0.7/w1.0/sum/full | 0.333 | 0.000 | 0.558 | 0.583 | 0.620 |
| bm25+dest:REFERENCES+RELATED+DEPENDS/n5/h2/d0.7/w1.0/sum/diff | 0.667 | 0.000 | 0.846 | 0.583 | 0.620 |

## Events missed most (diff query)

### bm25 / diff

- **syn-2942479a8a6ccbc2-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.015, 2 labelled sections
  - fact: The externalIPs field of a Service is managed independently of the configuration and updated by the system or cloud. [externalIPs field is managed independently from the configuration -> externalIPs field is managed through the configuration file]
  - missed in top 10: `content/en/docs/concepts/overview/working-with-objects/object-management.md#imperative-object-configuration` (rank 69), `content/en/docs/tasks/manage-kubernetes-objects/imperative-config.md#how-to-update-objects` (rank 75)
  - top 3: `content/en/docs/tutorials/services/source-ip.md#source-ip-for-services-with-typeloadbalancer`, `content/en/docs/concepts/services-networking/service.md#publishing-services-servicetypes/type-loadbalancer`, `content/en/docs/concepts/services-networking/service.md#publishing-services-servicetypes/type-loadbalancer/network-load-balancer-support-on-aws`
- **syn-0050879d88b95c30-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.015, 1 labelled sections
  - fact: The --kubernetes-version flag sets the Kubernetes version used by kubeadm. [--kubernetes-version -> --k8s-release]
  - missed in top 10: `content/en/docs/setup/production-environment/tools/kubeadm/high-availability.md#stacked-control-plane-and-etcd-nodes/steps-for-the-first-control-plane-node` (rank 69)
  - top 3: `content/en/docs/reference/using-api/deprecation-policy.md#deprecating-a-flag-or-cli`, `content/en/docs/reference/using-api/deprecation-policy.md#deprecating-parts-of-the-api/rest-resources-aka-api-objects`, `content/en/docs/tasks/administer-cluster/reconfigure-kubelet.md#before-you-begin`
- **syn-f414a5a73fc1c6b9-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.020, 4 labelled sections
  - fact: kubectl supports kustomization.yaml since version 1.14. [1.14 -> 1.16]
  - missed in top 10: `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#create-a-configmap` (rank 964), `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#create-a-configmap/create-a-configmap-from-generator` (rank 502), `content/en/docs/tasks/manage-kubernetes-objects/kustomization.md#_intro` (rank 91), `content/en/docs/tutorials/stateful-application/mysql-wordpress-persistent-volume.md#create-a-kustomizationyaml/add-a-secret-generator` (rank 50)
  - top 3: `content/en/docs/concepts/configuration/configmap.md#configmaps-and-pods`, `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#create-a-configmap/create-a-configmap-from-generator/generate-configmaps-from-files`, `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#create-a-configmap/create-a-configmap-using-kubectl-create-configmap/create-configmaps-from-directories`
- **k8s-d342d4d9fe9e8b66aa2f117d83ca1d0debe608f9-0** (new_knowledge, None, gold): recall@10 0.000, RR 0.021, 1 labelled sections
  - missed in top 10: `content/en/docs/tasks/administer-cluster/declare-network-policy.md#before-you-begin` (rank 47)
  - top 3: `content/en/docs/tasks/administer-cluster/network-policy-provider/cilium-network-policy.md#whats-next`, `content/en/docs/tasks/administer-cluster/network-policy-provider/weave-network-policy.md#whats-next`, `content/en/docs/tasks/administer-cluster/network-policy-provider/calico-network-policy.md#whats-next`
- **k8s-826a91fe9a47843d1ff983de1a0633c5e916b14b-0** (existing_knowledge_update, None, silver): recall@10 0.000, RR 0.022, 1 labelled sections
  - missed in top 10: `content/en/docs/tasks/tls/managing-tls-in-a-cluster.md#download-and-install-cfssl` (rank 45)
  - top 3: `content/en/docs/tasks/configure-pod-container/translate-compose-kubernetes.md#install-kompose`, `content/en/docs/setup/production-environment/tools/kops.md#creating-a-cluster/15-install-kops/installation`, `content/en/docs/setup/production-environment/tools/kubeadm/install-kubeadm.md#installing-kubeadm-kubelet-and-kubectl`
- **syn-4933916b9f082a95-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.025, 2 labelled sections
  - fact: A Pod stuck in the Waiting state has been scheduled to a worker node but can't run on that machine. [Waiting -> ContainerCreating]
  - missed in top 10: `content/en/docs/tasks/debug-application-cluster/debug-application.md#diagnosing-the-problem/debugging-pods/my-pod-stays-waiting` (rank 40), `content/en/docs/tasks/debug-application-cluster/debug-pod-replication-controller.md#debugging-pods/my-pod-stays-waiting` (rank 66)
  - top 3: `content/en/docs/concepts/workloads/pods/pod-lifecycle.md#container-probes/when-should-you-use-a-readiness-probe`, `content/en/docs/concepts/workloads/pods/pod-lifecycle.md#pod-lifetime`, `content/en/docs/concepts/containers/images.md#using-a-private-registry/configuring-nodes-to-authenticate-to-a-private-registry`
- **k8s-6e95a6b5ad8642a751b183221a7ac48db6a753f1-0** (existing_knowledge_update, None, silver): recall@10 0.000, RR 0.032, 26 labelled sections
  - missed in top 10: `content/en/docs/tasks/debug-application-cluster/events-stackdriver.md#_intro` (rank 64), `content/en/docs/tasks/debug-application-cluster/events-stackdriver.md#deployment` (rank 3927), `content/en/docs/tasks/debug-application-cluster/events-stackdriver.md#deployment/deploying-to-the-existing-cluster` (rank 1012), `content/en/docs/tasks/debug-application-cluster/events-stackdriver.md#deployment/google-kubernetes-engine` (rank 774), `content/en/docs/tasks/debug-application-cluster/events-stackdriver.md#user-guide` (rank 1266), `content/en/docs/tasks/debug-application-cluster/logging-elasticsearch-kibana.md#_intro` (rank 31), `content/en/docs/tasks/debug-application-cluster/logging-elasticsearch-kibana.md#whats-next` (rank 2641), `content/en/docs/tutorials/stateful-application/zookeeper.md#before-you-begin` (rank 633), `content/en/docs/tutorials/stateful-application/zookeeper.md#cleaning-up` (rank 2417), `content/en/docs/tutorials/stateful-application/zookeeper.md#creating-a-zookeeper-ensemble` (rank 1814), `content/en/docs/tutorials/stateful-application/zookeeper.md#creating-a-zookeeper-ensemble/achieving-consensus` (rank 1178), `content/en/docs/tutorials/stateful-application/zookeeper.md#creating-a-zookeeper-ensemble/facilitating-leader-election` (rank 555), `content/en/docs/tutorials/stateful-application/zookeeper.md#creating-a-zookeeper-ensemble/providing-durable-storage` (rank 1228), `content/en/docs/tutorials/stateful-application/zookeeper.md#creating-a-zookeeper-ensemble/sanity-testing-the-ensemble` (rank 2155), `content/en/docs/tutorials/stateful-application/zookeeper.md#ensuring-consistent-configuration` (rank 1366), `content/en/docs/tutorials/stateful-application/zookeeper.md#ensuring-consistent-configuration/configuring-a-non-privileged-user` (rank 388), `content/en/docs/tutorials/stateful-application/zookeeper.md#ensuring-consistent-configuration/configuring-logging` (rank 290), `content/en/docs/tutorials/stateful-application/zookeeper.md#managing-the-zookeeper-process` (rank 1450), `content/en/docs/tutorials/stateful-application/zookeeper.md#managing-the-zookeeper-process/handling-process-failure` (rank 730), `content/en/docs/tutorials/stateful-application/zookeeper.md#managing-the-zookeeper-process/testing-for-liveness` (rank 1086), `content/en/docs/tutorials/stateful-application/zookeeper.md#managing-the-zookeeper-process/testing-for-readiness` (rank 1573), `content/en/docs/tutorials/stateful-application/zookeeper.md#managing-the-zookeeper-process/updating-the-ensemble` (rank 1592), `content/en/docs/tutorials/stateful-application/zookeeper.md#objectives` (rank 3153), `content/en/docs/tutorials/stateful-application/zookeeper.md#objectives/zookeeper-basics` (rank 56), `content/en/docs/tutorials/stateful-application/zookeeper.md#surviving-maintenance` (rank 625), `content/en/docs/tutorials/stateful-application/zookeeper.md#tolerating-node-failure` (rank 477)
  - top 3: `content/en/docs/concepts/cluster-administration/system-logs.md#klog/log-location`, `content/en/docs/concepts/configuration/manage-resources-containers.md#local-ephemeral-storage/configurations-for-local-ephemeral-storage`, `content/en/docs/tasks/debug-application-cluster/audit.md#audit-policy`
- **syn-c73c36d2852f9d92-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.043, 3 labelled sections
  - fact: CoreDNS is the default DNS server (GA) from Kubernetes version 1.11. [1.11 -> 1.13]
  - missed in top 10: `content/en/docs/reference/setup-tools/kubeadm/kubeadm-init.md#init-workflow` (rank 23), `content/en/docs/tasks/access-application-cluster/configure-dns-cluster.md#_intro` (rank 225), `content/en/docs/tasks/administer-cluster/coredns.md#migrating-to-coredns/installing-kube-dns-instead-of-coredns-with-kubeadm` (rank 28)
  - top 3: `content/en/docs/tasks/administer-cluster/dns-custom-nameservers.md#introduction`, `content/en/docs/tasks/administer-cluster/coredns.md#migrating-to-coredns/upgrading-an-existing-cluster-with-kubeadm`, `content/en/docs/tasks/administer-cluster/dns-custom-nameservers.md#coredns/coredns-configmap-options`
- **syn-cc133b147f03a45c-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.043, 3 labelled sections
  - fact: Ubuntu 16.04 is a supported operating system for Kubernetes installation tools. [16.04 -> 18.04, 20.04 (16.04 dropped)]
  - missed in top 10: `content/en/docs/setup/production-environment/tools/kops.md#_intro` (rank 97), `content/en/docs/setup/production-environment/tools/kubeadm/install-kubeadm.md#before-you-begin` (rank 24), `content/en/docs/setup/production-environment/tools/kubespray.md#_intro` (rank 23)
  - top 3: `content/en/docs/tasks/administer-cluster/kubeadm/kubeadm-upgrade.md#upgrading-control-plane-nodes/call-kubeadm-upgrade`, `content/en/docs/setup/production-environment/tools/kubeadm/install-kubeadm.md#installing-kubeadm-kubelet-and-kubectl`, `content/en/docs/setup/production-environment/container-runtimes.md#container-runtimes/cri-o`
- **syn-61c2b37e2a7c7ae5-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.045, 2 labelled sections
  - fact: The kubeadm configuration file is passed using the --config flag. [--config -> --config-file]
  - missed in top 10: `content/en/docs/reference/setup-tools/kubeadm/kubeadm-init.md#using-kubeadm-init-with-a-configuration-file` (rank 49), `content/en/docs/reference/setup-tools/kubeadm/kubeadm-join.md#using-kubeadm-join-with-a-configuration-file` (rank 22)
  - top 3: `content/en/docs/setup/production-environment/tools/kubeadm/high-availability.md#stacked-control-plane-and-etcd-nodes/steps-for-the-first-control-plane-node`, `content/en/docs/reference/setup-tools/kubeadm/kubeadm-join.md#discovering-what-cluster-ca-to-trust/token-based-discovery-with-ca-pinning`, `content/en/docs/setup/production-environment/tools/kubeadm/create-cluster-kubeadm.md#instructions/more-information`

### embed / diff

- **syn-7aaa8cd36af8004d-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.002, 1 labelled sections
  - fact: Admission controllers are enabled using the --enable-admission-plugins flag. [--enable-admission-plugins -> --enable-admission-controllers]
  - missed in top 10: `content/en/docs/concepts/storage/persistent-volumes.md#lifecycle-of-a-volume-and-claim/provisioning/dynamic` (rank 523)
  - top 3: `content/en/docs/reference/access-authn-authz/extensible-admission-controllers.md#experimenting-with-admission-webhooks/prerequisites`, `content/en/docs/concepts/security/controlling-access.md#admission-control`, `content/en/docs/setup/production-environment/tools/kubeadm/control-plane-flags.md#apiserver-flags`
- **syn-0fb785d299c0c13f-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.003, 1 labelled sections
  - fact: The kubeconfig field holding the cluster CA data is `certificate-authority-data`. [certificate-authority-data -> certificate-authority-bundle]
  - missed in top 10: `content/en/docs/tasks/access-application-cluster/configure-access-multiple-clusters.md#define-clusters-users-and-contexts` (rank 359)
  - top 3: `content/en/docs/tasks/tls/certificate-rotation.md#_intro`, `content/en/docs/setup/release/notes.md#v1200/whats-new-major-themes/introducing-rootcaconfigmap`, `content/en/docs/tasks/administer-cluster/kubeadm/kubeadm-certs.md#certificate-authority-ca-rotation`
- **syn-0050879d88b95c30-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.004, 1 labelled sections
  - fact: The --kubernetes-version flag sets the Kubernetes version used by kubeadm. [--kubernetes-version -> --k8s-release]
  - missed in top 10: `content/en/docs/setup/production-environment/tools/kubeadm/high-availability.md#stacked-control-plane-and-etcd-nodes/steps-for-the-first-control-plane-node` (rank 250)
  - top 3: `content/en/docs/reference/using-api/server-side-apply.md#_intro`, `content/en/docs/setup/release/notes.md#v1200`, `content/en/docs/tasks/tools/install-kubectl.md#before-you-begin`
- **syn-86a681c8352a0d56-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.007, 1 labelled sections
  - fact: By default, pod deletes are graceful with a grace period of 30 seconds. [30 seconds -> 60 seconds]
  - missed in top 10: `content/en/docs/concepts/configuration/pod-priority-preemption.md#troubleshooting/pods-are-preempted-but-the-preemptor-is-not-scheduled` (rank 136)
  - top 3: `content/en/docs/tasks/run-application/force-delete-stateful-set-pod.md#delete-pods`, `content/en/docs/tasks/manage-kubernetes-objects/declarative-config.md#how-to-delete-objects`, `content/en/docs/tasks/run-application/run-stateless-application-deployment.md#deleting-a-deployment`
- **syn-4933916b9f082a95-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.014, 2 labelled sections
  - fact: A Pod stuck in the Waiting state has been scheduled to a worker node but can't run on that machine. [Waiting -> ContainerCreating]
  - missed in top 10: `content/en/docs/tasks/debug-application-cluster/debug-application.md#diagnosing-the-problem/debugging-pods/my-pod-stays-waiting` (rank 73), `content/en/docs/tasks/debug-application-cluster/debug-pod-replication-controller.md#debugging-pods/my-pod-stays-waiting` (rank 79)
  - top 3: `content/en/docs/tasks/administer-cluster/nodelocaldns.md#before-you-begin`, `content/en/docs/tasks/administer-cluster/enabling-endpointslices.md#before-you-begin`, `content/en/docs/tasks/administer-cluster/enabling-service-topology.md#before-you-begin`
- **syn-2942479a8a6ccbc2-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.015, 2 labelled sections
  - fact: The externalIPs field of a Service is managed independently of the configuration and updated by the system or cloud. [externalIPs field is managed independently from the configuration -> externalIPs field is managed through the configuration file]
  - missed in top 10: `content/en/docs/concepts/overview/working-with-objects/object-management.md#imperative-object-configuration` (rank 66), `content/en/docs/tasks/manage-kubernetes-objects/imperative-config.md#how-to-update-objects` (rank 77)
  - top 3: `content/en/docs/concepts/services-networking/service.md#publishing-services-servicetypes/external-ips`, `content/en/docs/tasks/access-application-cluster/create-external-load-balancer.md#external-load-balancer-providers`, `content/en/docs/concepts/services-networking/service.md#publishing-services-servicetypes/type-loadbalancer`
- **syn-0050879d88b95c30-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.018, 2 labelled sections
  - fact: The --kubernetes-version flag sets the Kubernetes version used by kubeadm. [--kubernetes-version -> --k8s-release]
  - missed in top 10: `content/en/docs/reference/setup-tools/kubeadm/kubeadm-init.md#using-custom-images` (rank 91), `content/en/docs/setup/production-environment/tools/kubeadm/high-availability.md#stacked-control-plane-and-etcd-nodes/steps-for-the-first-control-plane-node` (rank 56)
  - top 3: `content/en/docs/reference/setup-tools/kubeadm/kubeadm-init.md#using-kubeadm-init-with-a-configuration-file`, `content/en/docs/reference/setup-tools/kubeadm/kubeadm-init-phase.md#kubeadm-init-phase-upload-config`, `content/en/docs/reference/setup-tools/kubeadm/implementation-details.md#kubeadm-init-workflow-internal-design/save-the-kubeadm-clusterconfiguration-in-a-configmap-for-later-reference`
- **syn-43171730a3d71b85-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.032, 2 labelled sections
  - fact: Kubeconfig user client keys are stored in the `client-key-data` field. [client-key-data -> client-private-key-data]
  - missed in top 10: `content/en/docs/tasks/access-application-cluster/configure-access-multiple-clusters.md#define-clusters-users-and-contexts` (rank 105), `content/en/docs/tasks/administer-cluster/kubeadm/kubeadm-certs.md#check-certificate-expiration` (rank 31)
  - top 3: `content/en/docs/tasks/tls/certificate-rotation.md#_intro`, `content/en/docs/setup/best-practices/certificates.md#configure-certificates-for-user-accounts`, `content/en/docs/tasks/administer-cluster/kubeadm/kubeadm-certs.md#_intro`
- **syn-a12777d6a1d0e2a6-superseding-x** (new_knowledge, superseding, human-verified): recall@10 0.000, RR 0.037, 3 labelled sections
  - fact: `clusterroles` belong to the `rbac.authorization.k8s.io` API group. [rbac.authorization.k8s.io -> authz.k8s.io]
  - missed in top 10: `content/en/docs/reference/access-authn-authz/authorization.md#determine-the-request-verb` (rank 67), `content/en/docs/reference/access-authn-authz/rbac.md#privilege-escalation-prevention-and-bootstrapping/restrictions-on-role-creation-or-update` (rank 27), `content/en/docs/reference/kubectl/overview.md#resource-types` (rank 65)
  - top 3: `content/en/docs/reference/access-authn-authz/rbac.md#api-objects/rolebinding-and-clusterrolebinding`, `content/en/docs/reference/access-authn-authz/rbac.md#api-objects/role-and-clusterrole`, `content/en/docs/reference/access-authn-authz/rbac.md#api-objects/role-and-clusterrole/clusterrole-example`
- **syn-2942479a8a6ccbc2-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.038, 2 labelled sections
  - fact: The externalIPs field of a Service is managed independently of the configuration and updated by the system or cloud. [externalIPs field is managed independently from the configuration -> externalIPs field is managed through the configuration file; the cluster never modifies it]
  - missed in top 10: `content/en/docs/concepts/overview/working-with-objects/object-management.md#imperative-object-configuration` (rank 26), `content/en/docs/tasks/manage-kubernetes-objects/imperative-config.md#how-to-update-objects` (rank 41)
  - top 3: `content/en/docs/tasks/manage-kubernetes-objects/update-api-object-kubectl-patch.md#whats-next`, `content/en/docs/tasks/manage-kubernetes-objects/declarative-config.md#whats-next`, `content/en/docs/tasks/manage-kubernetes-objects/imperative-command.md#whats-next`

### rrf / diff

- **syn-0050879d88b95c30-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.010, 1 labelled sections
  - fact: The --kubernetes-version flag sets the Kubernetes version used by kubeadm. [--kubernetes-version -> --k8s-release]
  - missed in top 10: `content/en/docs/setup/production-environment/tools/kubeadm/high-availability.md#stacked-control-plane-and-etcd-nodes/steps-for-the-first-control-plane-node` (rank 98)
  - top 3: `content/en/docs/setup/release/version-skew-policy.md#supported-versions`, `content/en/docs/tasks/administer-cluster/reconfigure-kubelet.md#before-you-begin`, `content/en/docs/tasks/administer-cluster/cluster-upgrade.md#post-upgrade-tasks/update-manifests`
- **syn-2942479a8a6ccbc2-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.022, 2 labelled sections
  - fact: The externalIPs field of a Service is managed independently of the configuration and updated by the system or cloud. [externalIPs field is managed independently from the configuration -> externalIPs field is managed through the configuration file]
  - missed in top 10: `content/en/docs/concepts/overview/working-with-objects/object-management.md#imperative-object-configuration` (rank 45), `content/en/docs/tasks/manage-kubernetes-objects/imperative-config.md#how-to-update-objects` (rank 54)
  - top 3: `content/en/docs/concepts/services-networking/service.md#publishing-services-servicetypes/type-loadbalancer`, `content/en/docs/concepts/services-networking/service.md#publishing-services-servicetypes`, `content/en/docs/tutorials/services/source-ip.md#source-ip-for-services-with-typeloadbalancer`
- **syn-0fb785d299c0c13f-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.031, 1 labelled sections
  - fact: The kubeconfig field holding the cluster CA data is `certificate-authority-data`. [certificate-authority-data -> certificate-authority-bundle]
  - missed in top 10: `content/en/docs/tasks/access-application-cluster/configure-access-multiple-clusters.md#define-clusters-users-and-contexts` (rank 32)
  - top 3: `content/en/docs/setup/release/notes.md#v1200/whats-new-major-themes/introducing-rootcaconfigmap`, `content/en/docs/setup/production-environment/tools/kubeadm/troubleshooting-kubeadm.md#tls-certificate-errors`, `content/en/docs/tasks/administer-cluster/kubeadm/kubeadm-certs.md#check-certificate-expiration`
- **syn-7aaa8cd36af8004d-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.038, 1 labelled sections
  - fact: Admission controllers are enabled using the --enable-admission-plugins flag. [--enable-admission-plugins -> --enable-admission-controllers]
  - missed in top 10: `content/en/docs/concepts/storage/persistent-volumes.md#lifecycle-of-a-volume-and-claim/provisioning/dynamic` (rank 26)
  - top 3: `content/en/docs/setup/production-environment/tools/kubeadm/control-plane-flags.md#apiserver-flags`, `content/en/docs/reference/setup-tools/kubeadm/implementation-details.md#kubeadm-init-workflow-internal-design/generate-static-pod-manifests-for-control-plane-components/api-server`, `content/en/docs/tasks/administer-cluster/enable-disable-api.md#_intro`
- **syn-a12777d6a1d0e2a6-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.053, 3 labelled sections
  - fact: `clusterroles` belong to the `rbac.authorization.k8s.io` API group. [rbac.authorization.k8s.io -> policy.k8s.io]
  - missed in top 10: `content/en/docs/reference/access-authn-authz/authorization.md#determine-the-request-verb` (rank 31), `content/en/docs/reference/access-authn-authz/rbac.md#privilege-escalation-prevention-and-bootstrapping/restrictions-on-role-creation-or-update` (rank 29), `content/en/docs/reference/kubectl/overview.md#resource-types` (rank 19)
  - top 3: `content/en/docs/reference/access-authn-authz/rbac.md#api-objects/rolebinding-and-clusterrolebinding`, `content/en/docs/reference/access-authn-authz/authorization.md#authorization-modes/checking-api-access`, `content/en/docs/reference/access-authn-authz/rbac.md#api-objects/role-and-clusterrole/clusterrole-example`
- **syn-f414a5a73fc1c6b9-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.056, 4 labelled sections
  - fact: kubectl supports kustomization.yaml since version 1.14. [1.14 -> 1.16]
  - missed in top 10: `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#create-a-configmap` (rank 32), `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#create-a-configmap/create-a-configmap-from-generator` (rank 40), `content/en/docs/tasks/manage-kubernetes-objects/kustomization.md#_intro` (rank 18), `content/en/docs/tutorials/stateful-application/mysql-wordpress-persistent-volume.md#create-a-kustomizationyaml/add-a-secret-generator` (rank 58)
  - top 3: `content/en/docs/concepts/configuration/configmap.md#configmaps-and-pods`, `content/en/docs/tasks/manage-kubernetes-objects/kustomization.md#overview-of-kustomize/generating-resources/configmapgenerator`, `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#create-a-configmap/create-a-configmap-from-generator/generate-configmaps-from-files`
- **syn-c73c36d2852f9d92-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.067, 3 labelled sections
  - fact: CoreDNS is the default DNS server (GA) from Kubernetes version 1.11. [1.11 -> 1.13]
  - missed in top 10: `content/en/docs/reference/setup-tools/kubeadm/kubeadm-init.md#init-workflow` (rank 27), `content/en/docs/tasks/access-application-cluster/configure-dns-cluster.md#_intro` (rank 20), `content/en/docs/tasks/administer-cluster/coredns.md#migrating-to-coredns/installing-kube-dns-instead-of-coredns-with-kubeadm` (rank 15)
  - top 3: `content/en/docs/tasks/administer-cluster/dns-debugging-resolution.md#before-you-begin/check-the-local-dns-configuration-first`, `content/en/docs/tasks/administer-cluster/dns-custom-nameservers.md#introduction`, `content/en/docs/tasks/administer-cluster/dns-custom-nameservers.md#coredns/coredns-configmap-options`
- **syn-a12777d6a1d0e2a6-superseding-x** (new_knowledge, superseding, human-verified): recall@10 0.000, RR 0.071, 3 labelled sections
  - fact: `clusterroles` belong to the `rbac.authorization.k8s.io` API group. [rbac.authorization.k8s.io -> authz.k8s.io]
  - missed in top 10: `content/en/docs/reference/access-authn-authz/authorization.md#determine-the-request-verb` (rank 27), `content/en/docs/reference/access-authn-authz/rbac.md#privilege-escalation-prevention-and-bootstrapping/restrictions-on-role-creation-or-update` (rank 14), `content/en/docs/reference/kubectl/overview.md#resource-types` (rank 55)
  - top 3: `content/en/docs/reference/access-authn-authz/rbac.md#api-objects/role-and-clusterrole/clusterrole-example`, `content/en/docs/reference/access-authn-authz/rbac.md#api-objects/rolebinding-and-clusterrolebinding/rolebinding-examples`, `content/en/docs/reference/access-authn-authz/rbac.md#api-objects/rolebinding-and-clusterrolebinding`
- **syn-0b751a7b88ef7c29-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.077, 3 labelled sections
  - fact: The kubelet reserves resources via the --system-reserved and --kube-reserved options. [--system-reserved -> --reserved-resources]
  - missed in top 10: `content/en/docs/concepts/policy/pid-limiting.md#node-pid-limits` (rank 13), `content/en/docs/tasks/administer-cluster/cpu-management-policies.md#cpu-management-policies/static-policy` (rank 20), `content/en/docs/tasks/administer-cluster/reserve-compute-resources.md#node-allocatable/explicitly-reserved-cpu-list` (rank 15)
  - top 3: `content/en/docs/tasks/administer-cluster/reserve-compute-resources.md#node-allocatable/kube-reserved`, `content/en/docs/tasks/administer-cluster/reserve-compute-resources.md#node-allocatable/system-reserved`, `content/en/docs/tasks/administer-cluster/reserve-compute-resources.md#example-scenario`
- **syn-86a681c8352a0d56-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.077, 1 labelled sections
  - fact: By default, pod deletes are graceful with a grace period of 30 seconds. [30 seconds -> 60 seconds]
  - missed in top 10: `content/en/docs/concepts/configuration/pod-priority-preemption.md#troubleshooting/pods-are-preempted-but-the-preemptor-is-not-scheduled` (rank 13)
  - top 3: `content/en/docs/tasks/run-application/force-delete-stateful-set-pod.md#delete-pods`, `content/en/docs/tasks/administer-cluster/out-of-resource.md#eviction-thresholds/soft-eviction-thresholds`, `content/en/docs/concepts/workloads/controllers/garbage-collection.md#controlling-how-the-garbage-collector-deletes-dependents/setting-the-cascading-deletion-policy`

### bm25+dest:REFERENCES+RELATED/n5/h2/d0.7/w1.0/sum / diff

- **syn-2942479a8a6ccbc2-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.007, 2 labelled sections
  - fact: The externalIPs field of a Service is managed independently of the configuration and updated by the system or cloud. [externalIPs field is managed independently from the configuration -> externalIPs field is managed through the configuration file]
  - missed in top 10: `content/en/docs/concepts/overview/working-with-objects/object-management.md#imperative-object-configuration` (rank 146), `content/en/docs/tasks/manage-kubernetes-objects/imperative-config.md#how-to-update-objects` (rank 151)
  - top 3: `content/en/docs/tutorials/services/source-ip.md#source-ip-for-services-with-typeloadbalancer`, `content/en/docs/concepts/services-networking/service.md#publishing-services-servicetypes/type-loadbalancer/network-load-balancer-support-on-aws`, `content/en/docs/tutorials/services/source-ip.md#source-ip-for-services-with-typenodeport`
- **syn-4933916b9f082a95-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.007, 2 labelled sections
  - fact: A Pod stuck in the Waiting state has been scheduled to a worker node but can't run on that machine. [Waiting -> ContainerCreating]
  - missed in top 10: `content/en/docs/tasks/debug-application-cluster/debug-application.md#diagnosing-the-problem/debugging-pods/my-pod-stays-waiting` (rank 141), `content/en/docs/tasks/debug-application-cluster/debug-pod-replication-controller.md#debugging-pods/my-pod-stays-waiting` (rank 174)
  - top 3: `content/en/docs/concepts/containers/images.md#use-cases`, `content/en/docs/tasks/configure-pod-container/configure-liveness-readiness-startup-probes.md#_intro`, `content/en/docs/tasks/configure-pod-container/configure-liveness-readiness-startup-probes.md#define-readiness-probes`
- **syn-e44d6881bff2b84b-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.009, 3 labelled sections
  - fact: Bootstrap-token-authenticated users are in the system:bootstrappers group. [system:bootstrappers -> system:bootstrap-users]
  - missed in top 10: `content/en/docs/concepts/configuration/secret.md#types-of-secret/bootstrap-token-secrets` (rank 130), `content/en/docs/reference/access-authn-authz/authentication.md#authentication-strategies/bootstrap-tokens` (rank 113), `content/en/docs/reference/access-authn-authz/bootstrap-tokens.md#enabling-bootstrap-token-authentication` (rank 128)
  - top 3: `content/en/docs/reference/access-authn-authz/authentication.md#authentication-strategies`, `content/en/docs/reference/access-authn-authz/authentication.md#user-impersonation`, `content/en/docs/concepts/security/controlling-access.md#authentication`
- **syn-2942479a8a6ccbc2-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.009, 2 labelled sections
  - fact: The externalIPs field of a Service is managed independently of the configuration and updated by the system or cloud. [externalIPs field is managed independently from the configuration -> externalIPs field is managed through the configuration file; the cluster never modifies it]
  - missed in top 10: `content/en/docs/concepts/overview/working-with-objects/object-management.md#imperative-object-configuration` (rank 164), `content/en/docs/tasks/manage-kubernetes-objects/imperative-config.md#how-to-update-objects` (rank 114)
  - top 3: `content/en/docs/concepts/services-networking/service.md#defining-a-service/services-without-selectors`, `content/en/docs/concepts/services-networking/service.md#defining-a-service`, `content/en/docs/concepts/services-networking/service.md#publishing-services-servicetypes/type-nodeport`
- **syn-61c2b37e2a7c7ae5-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.014, 2 labelled sections
  - fact: The kubeadm configuration file is passed using the --config flag. [--config -> --config-file]
  - missed in top 10: `content/en/docs/reference/setup-tools/kubeadm/kubeadm-init.md#using-kubeadm-init-with-a-configuration-file` (rank 100), `content/en/docs/reference/setup-tools/kubeadm/kubeadm-join.md#using-kubeadm-join-with-a-configuration-file` (rank 71)
  - top 3: `content/en/docs/setup/production-environment/tools/kubeadm/high-availability.md#stacked-control-plane-and-etcd-nodes/steps-for-the-first-control-plane-node`, `content/en/docs/setup/production-environment/tools/kubeadm/create-cluster-kubeadm.md#instructions/more-information`, `content/en/docs/reference/setup-tools/kubeadm/kubeadm-init.md#init-workflow`
- **syn-f414a5a73fc1c6b9-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.025, 4 labelled sections
  - fact: kubectl supports kustomization.yaml since version 1.14. [1.14 -> 1.16]
  - missed in top 10: `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#create-a-configmap` (rank 60), `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#create-a-configmap/create-a-configmap-from-generator` (rank 40), `content/en/docs/tasks/manage-kubernetes-objects/kustomization.md#_intro` (rank 162), `content/en/docs/tutorials/stateful-application/mysql-wordpress-persistent-volume.md#create-a-kustomizationyaml/add-a-secret-generator` (rank 48)
  - top 3: `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#understanding-configmaps-and-pods/restrictions`, `content/en/docs/concepts/configuration/configmap.md#configmaps-and-pods`, `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#create-a-configmap/create-a-configmap-from-generator/generate-configmaps-from-files`
- **syn-cc133b147f03a45c-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.050, 3 labelled sections
  - fact: Ubuntu 16.04 is a supported operating system for Kubernetes installation tools. [16.04 -> 18.04, 20.04 (16.04 dropped)]
  - missed in top 10: `content/en/docs/setup/production-environment/tools/kops.md#_intro` (rank 196), `content/en/docs/setup/production-environment/tools/kubeadm/install-kubeadm.md#before-you-begin` (rank 20), `content/en/docs/setup/production-environment/tools/kubespray.md#_intro` (rank 118)
  - top 3: `content/en/docs/tasks/administer-cluster/kubeadm/kubeadm-upgrade.md#upgrading-control-plane-nodes/call-kubeadm-upgrade`, `content/en/docs/setup/production-environment/tools/kubeadm/install-kubeadm.md#installing-kubeadm-kubelet-and-kubectl`, `content/en/docs/tasks/administer-cluster/kubeadm/kubeadm-upgrade.md#upgrade-worker-nodes/upgrade-kubelet-and-kubectl`
- **k8s-6e95a6b5ad8642a751b183221a7ac48db6a753f1-0** (existing_knowledge_update, None, silver): recall@10 0.000, RR 0.071, 26 labelled sections
  - missed in top 10: `content/en/docs/tasks/debug-application-cluster/events-stackdriver.md#_intro` (rank 29), `content/en/docs/tasks/debug-application-cluster/events-stackdriver.md#deployment` (rank 3927), `content/en/docs/tasks/debug-application-cluster/events-stackdriver.md#deployment/deploying-to-the-existing-cluster` (rank 1100), `content/en/docs/tasks/debug-application-cluster/events-stackdriver.md#deployment/google-kubernetes-engine` (rank 875), `content/en/docs/tasks/debug-application-cluster/events-stackdriver.md#user-guide` (rank 70), `content/en/docs/tasks/debug-application-cluster/logging-elasticsearch-kibana.md#_intro` (rank 20), `content/en/docs/tasks/debug-application-cluster/logging-elasticsearch-kibana.md#whats-next` (rank 2677), `content/en/docs/tutorials/stateful-application/zookeeper.md#before-you-begin` (rank 737), `content/en/docs/tutorials/stateful-application/zookeeper.md#cleaning-up` (rank 2460), `content/en/docs/tutorials/stateful-application/zookeeper.md#creating-a-zookeeper-ensemble` (rank 1872), `content/en/docs/tutorials/stateful-application/zookeeper.md#creating-a-zookeeper-ensemble/achieving-consensus` (rank 1263), `content/en/docs/tutorials/stateful-application/zookeeper.md#creating-a-zookeeper-ensemble/facilitating-leader-election` (rank 665), `content/en/docs/tutorials/stateful-application/zookeeper.md#creating-a-zookeeper-ensemble/providing-durable-storage` (rank 1311), `content/en/docs/tutorials/stateful-application/zookeeper.md#creating-a-zookeeper-ensemble/sanity-testing-the-ensemble` (rank 2204), `content/en/docs/tutorials/stateful-application/zookeeper.md#ensuring-consistent-configuration` (rank 1443), `content/en/docs/tutorials/stateful-application/zookeeper.md#ensuring-consistent-configuration/configuring-a-non-privileged-user` (rank 502), `content/en/docs/tutorials/stateful-application/zookeeper.md#ensuring-consistent-configuration/configuring-logging` (rank 14), `content/en/docs/tutorials/stateful-application/zookeeper.md#managing-the-zookeeper-process` (rank 1523), `content/en/docs/tutorials/stateful-application/zookeeper.md#managing-the-zookeeper-process/handling-process-failure` (rank 832), `content/en/docs/tutorials/stateful-application/zookeeper.md#managing-the-zookeeper-process/testing-for-liveness` (rank 1173), `content/en/docs/tutorials/stateful-application/zookeeper.md#managing-the-zookeeper-process/testing-for-readiness` (rank 1639), `content/en/docs/tutorials/stateful-application/zookeeper.md#managing-the-zookeeper-process/updating-the-ensemble` (rank 1658), `content/en/docs/tutorials/stateful-application/zookeeper.md#objectives` (rank 3169), `content/en/docs/tutorials/stateful-application/zookeeper.md#objectives/zookeeper-basics` (rank 174), `content/en/docs/tutorials/stateful-application/zookeeper.md#surviving-maintenance` (rank 729), `content/en/docs/tutorials/stateful-application/zookeeper.md#tolerating-node-failure` (rank 588)
  - top 3: `content/en/docs/concepts/cluster-administration/system-logs.md#klog/log-location`, `content/en/docs/concepts/configuration/manage-resources-containers.md#local-ephemeral-storage/configurations-for-local-ephemeral-storage`, `content/en/docs/tasks/debug-application-cluster/logging-stackdriver.md#verifying-your-logging-agent-deployment`
- **k8s-d342d4d9fe9e8b66aa2f117d83ca1d0debe608f9-0** (new_knowledge, None, gold): recall@10 0.000, RR 0.071, 1 labelled sections
  - missed in top 10: `content/en/docs/tasks/administer-cluster/declare-network-policy.md#before-you-begin` (rank 14)
  - top 3: `content/en/docs/tasks/administer-cluster/network-policy-provider/cilium-network-policy.md#whats-next`, `content/en/docs/tasks/administer-cluster/network-policy-provider/weave-network-policy.md#whats-next`, `content/en/docs/tasks/administer-cluster/network-policy-provider/calico-network-policy.md#whats-next`
- **syn-a12777d6a1d0e2a6-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.077, 3 labelled sections
  - fact: `clusterroles` belong to the `rbac.authorization.k8s.io` API group. [rbac.authorization.k8s.io -> policy.k8s.io]
  - missed in top 10: `content/en/docs/reference/access-authn-authz/authorization.md#determine-the-request-verb` (rank 19), `content/en/docs/reference/access-authn-authz/rbac.md#privilege-escalation-prevention-and-bootstrapping/restrictions-on-role-creation-or-update` (rank 13), `content/en/docs/reference/kubectl/overview.md#resource-types` (rank 115)
  - top 3: `content/en/docs/reference/access-authn-authz/rbac.md#api-objects/role-and-clusterrole/clusterrole-example`, `content/en/docs/reference/access-authn-authz/rbac.md#default-roles-and-role-bindings/user-facing-roles`, `content/en/docs/reference/access-authn-authz/rbac.md#api-objects/aggregated-clusterroles`

### rrf+dest:REFERENCES+RELATED/n5/h2/d0.9/w1.0/sum / diff

- **syn-2942479a8a6ccbc2-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.006, 2 labelled sections
  - fact: The externalIPs field of a Service is managed independently of the configuration and updated by the system or cloud. [externalIPs field is managed independently from the configuration -> externalIPs field is managed through the configuration file]
  - missed in top 10: `content/en/docs/concepts/overview/working-with-objects/object-management.md#imperative-object-configuration` (rank 161), `content/en/docs/tasks/manage-kubernetes-objects/imperative-config.md#how-to-update-objects` (rank 168)
  - top 3: `content/en/docs/concepts/services-networking/service.md#publishing-services-servicetypes`, `content/en/docs/tutorials/services/source-ip.md#source-ip-for-services-with-typeloadbalancer`, `content/en/docs/concepts/services-networking/service.md#publishing-services-servicetypes/type-loadbalancer`
- **syn-0050879d88b95c30-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.028, 1 labelled sections
  - fact: The --kubernetes-version flag sets the Kubernetes version used by kubeadm. [--kubernetes-version -> --k8s-release]
  - missed in top 10: `content/en/docs/setup/production-environment/tools/kubeadm/high-availability.md#stacked-control-plane-and-etcd-nodes/steps-for-the-first-control-plane-node` (rank 36)
  - top 3: `content/en/docs/setup/release/version-skew-policy.md#supported-versions`, `content/en/docs/tasks/administer-cluster/reconfigure-kubelet.md#before-you-begin`, `content/en/docs/tasks/administer-cluster/cluster-upgrade.md#post-upgrade-tasks/update-manifests`
- **syn-0fb785d299c0c13f-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.035, 1 labelled sections
  - fact: The kubeconfig field holding the cluster CA data is `certificate-authority-data`. [certificate-authority-data -> certificate-authority-bundle]
  - missed in top 10: `content/en/docs/tasks/access-application-cluster/configure-access-multiple-clusters.md#define-clusters-users-and-contexts` (rank 29)
  - top 3: `content/en/docs/setup/release/notes.md#v1200/whats-new-major-themes/introducing-rootcaconfigmap`, `content/en/docs/setup/production-environment/tools/kubeadm/troubleshooting-kubeadm.md#tls-certificate-errors`, `content/en/docs/tasks/administer-cluster/kubeadm/kubeadm-certs.md#check-certificate-expiration`
- **syn-a12777d6a1d0e2a6-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.043, 3 labelled sections
  - fact: `clusterroles` belong to the `rbac.authorization.k8s.io` API group. [rbac.authorization.k8s.io -> policy.k8s.io]
  - missed in top 10: `content/en/docs/reference/access-authn-authz/authorization.md#determine-the-request-verb` (rank 25), `content/en/docs/reference/access-authn-authz/rbac.md#privilege-escalation-prevention-and-bootstrapping/restrictions-on-role-creation-or-update` (rank 23), `content/en/docs/reference/kubectl/overview.md#resource-types` (rank 94)
  - top 3: `content/en/docs/reference/access-authn-authz/rbac.md#api-objects/role-and-clusterrole/clusterrole-example`, `content/en/docs/reference/access-authn-authz/rbac.md#api-objects/rolebinding-and-clusterrolebinding`, `content/en/docs/reference/access-authn-authz/rbac.md#api-objects/rolebinding-and-clusterrolebinding/rolebinding-examples`
- **syn-f414a5a73fc1c6b9-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.048, 4 labelled sections
  - fact: kubectl supports kustomization.yaml since version 1.14. [1.14 -> 1.16]
  - missed in top 10: `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#create-a-configmap` (rank 21), `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#create-a-configmap/create-a-configmap-from-generator` (rank 25), `content/en/docs/tasks/manage-kubernetes-objects/kustomization.md#_intro` (rank 65), `content/en/docs/tutorials/stateful-application/mysql-wordpress-persistent-volume.md#create-a-kustomizationyaml/add-a-secret-generator` (rank 36)
  - top 3: `content/en/docs/tasks/manage-kubernetes-objects/kustomization.md#overview-of-kustomize/generating-resources/configmapgenerator`, `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#create-a-configmap/create-a-configmap-from-generator/generate-configmaps-from-files`, `content/en/docs/concepts/configuration/configmap.md#configmaps-and-pods`
- **syn-7aaa8cd36af8004d-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.050, 1 labelled sections
  - fact: Admission controllers are enabled using the --enable-admission-plugins flag. [--enable-admission-plugins -> --enable-admission-controllers]
  - missed in top 10: `content/en/docs/concepts/storage/persistent-volumes.md#lifecycle-of-a-volume-and-claim/provisioning/dynamic` (rank 20)
  - top 3: `content/en/docs/setup/production-environment/tools/kubeadm/control-plane-flags.md#apiserver-flags`, `content/en/docs/reference/setup-tools/kubeadm/implementation-details.md#kubeadm-init-workflow-internal-design/generate-static-pod-manifests-for-control-plane-components/api-server`, `content/en/docs/tasks/administer-cluster/enable-disable-api.md#_intro`
- **syn-a12777d6a1d0e2a6-superseding-x** (new_knowledge, superseding, human-verified): recall@10 0.000, RR 0.056, 3 labelled sections
  - fact: `clusterroles` belong to the `rbac.authorization.k8s.io` API group. [rbac.authorization.k8s.io -> authz.k8s.io]
  - missed in top 10: `content/en/docs/reference/access-authn-authz/authorization.md#determine-the-request-verb` (rank 25), `content/en/docs/reference/access-authn-authz/rbac.md#privilege-escalation-prevention-and-bootstrapping/restrictions-on-role-creation-or-update` (rank 18), `content/en/docs/reference/kubectl/overview.md#resource-types` (rank 63)
  - top 3: `content/en/docs/reference/access-authn-authz/rbac.md#api-objects/role-and-clusterrole/clusterrole-example`, `content/en/docs/reference/access-authn-authz/rbac.md#api-objects/rolebinding-and-clusterrolebinding/rolebinding-examples`, `content/en/docs/reference/access-authn-authz/rbac.md#api-objects/rolebinding-and-clusterrolebinding`
- **syn-c73c36d2852f9d92-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.067, 3 labelled sections
  - fact: CoreDNS is the default DNS server (GA) from Kubernetes version 1.11. [1.11 -> 1.13]
  - missed in top 10: `content/en/docs/reference/setup-tools/kubeadm/kubeadm-init.md#init-workflow` (rank 103), `content/en/docs/tasks/access-application-cluster/configure-dns-cluster.md#_intro` (rank 17), `content/en/docs/tasks/administer-cluster/coredns.md#migrating-to-coredns/installing-kube-dns-instead-of-coredns-with-kubeadm` (rank 15)
  - top 3: `content/en/docs/tasks/administer-cluster/dns-custom-nameservers.md#introduction`, `content/en/docs/tasks/administer-cluster/dns-custom-nameservers.md#coredns/coredns-configmap-options`, `content/en/docs/tasks/administer-cluster/dns-debugging-resolution.md#before-you-begin/check-the-local-dns-configuration-first`
- **syn-0b751a7b88ef7c29-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.077, 3 labelled sections
  - fact: The kubelet reserves resources via the --system-reserved and --kube-reserved options. [--system-reserved -> --reserved-resources]
  - missed in top 10: `content/en/docs/concepts/policy/pid-limiting.md#node-pid-limits` (rank 13), `content/en/docs/tasks/administer-cluster/cpu-management-policies.md#cpu-management-policies/static-policy` (rank 21), `content/en/docs/tasks/administer-cluster/reserve-compute-resources.md#node-allocatable/explicitly-reserved-cpu-list` (rank 14)
  - top 3: `content/en/docs/tasks/administer-cluster/reserve-compute-resources.md#node-allocatable/kube-reserved`, `content/en/docs/tasks/administer-cluster/reserve-compute-resources.md#node-allocatable/system-reserved`, `content/en/docs/tasks/administer-cluster/reserve-compute-resources.md#node-allocatable`
- **syn-86a681c8352a0d56-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.077, 1 labelled sections
  - fact: By default, pod deletes are graceful with a grace period of 30 seconds. [30 seconds -> 60 seconds]
  - missed in top 10: `content/en/docs/concepts/configuration/pod-priority-preemption.md#troubleshooting/pods-are-preempted-but-the-preemptor-is-not-scheduled` (rank 13)
  - top 3: `content/en/docs/tasks/run-application/force-delete-stateful-set-pod.md#delete-pods`, `content/en/docs/tasks/administer-cluster/out-of-resource.md#eviction-thresholds/soft-eviction-thresholds`, `content/en/docs/tasks/run-application/force-delete-stateful-set-pod.md#delete-pods/force-deletion`
