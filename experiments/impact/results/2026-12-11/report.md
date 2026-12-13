# Impact finding: results

Split `dev`; 4158 sections; 130 events, 93 with labels (the others are not scored); 32 events have a `diff` query different from `full`.

Every number is a mean over events. recall@k: share of an event's labelled sections in the top k. doc_recall@k: share of its labelled documents with a section in the top k. MRR: mean reciprocal rank of the first labelled section. Interval: 95 % bootstrap over events (seed 13).

Graph variants are named `<base>+<edges>/n<seeds>/h<hops>/d<decay>`; the graph is the knowledge base before the upload, reached from the base method's best sections (experiments/impact/graph.py).

Method settings:

```json
{
 "e5": {
  "model": "intfloat/multilingual-e5-large",
  "revision": "3d7cfbdacd47fdda877c5cd8a79fbcc4f2a574f3",
  "max_tokens": 512,
  "query_pieces": 916,
  "seconds": 800.8,
  "device": "cpu",
  "encode_seconds": 734.74,
  "texts": 842,
  "cached": 120,
  "embedded": 722
 },
 "graph": {
  "related_criterion": "top_k:5",
  "files": {
   "edges_structural.jsonl": 6430,
   "edges_related.jsonl": 292421,
   "edges_depends_within.jsonl": null,
   "edges_depends_cross.jsonl": null
  },
  "edges": {
   "REFERENCES": 2272,
   "RELATED": 15996,
   "DEPENDS": 0
  },
  "edge_sets_skipped_no_edges": [
   "DEPENDS",
   "REFERENCES+RELATED+DEPENDS"
  ],
  "seeds": [
   10
  ],
  "hops": [
   1,
   2
  ],
  "decay": [
   0.5
  ],
  "normalisation": "min-max over candidates"
 }
}
```

## All scorable events

| method / query | events | recall@10 (95%) | recall@5 | recall@20 | recall@50 | MRR | doc_recall@10 | precision@10 |
|---|---|---|---|---|---|---|---|---|
| bm25/full | 93 | 0.509 (0.427–0.594) | 0.460 | 0.656 | 0.802 | 0.502 | 0.772 | 0.112 |
| bm25/diff | 93 | 0.611 (0.532–0.689) | 0.540 | 0.737 | 0.871 | 0.591 | 0.812 | 0.127 |
| e5/full | 93 | 0.447 (0.361–0.534) | 0.366 | 0.568 | 0.680 | 0.402 | 0.694 | 0.105 |
| e5/diff | 93 | 0.527 (0.440–0.615) | 0.431 | 0.616 | 0.723 | 0.457 | 0.694 | 0.118 |
| rrf/full | 93 | 0.604 (0.528–0.682) | 0.500 | 0.718 | 0.848 | 0.527 | 0.823 | 0.134 |
| rrf/diff | 93 | 0.641 (0.559–0.719) | 0.532 | 0.809 | 0.917 | 0.605 | 0.808 | 0.141 |
| bm25+REFERENCES/n10/h1/d0.5/full | 93 | 0.509 (0.427–0.594) | 0.460 | 0.656 | 0.802 | 0.502 | 0.772 | 0.112 |
| bm25+REFERENCES/n10/h1/d0.5/diff | 93 | 0.611 (0.532–0.689) | 0.540 | 0.737 | 0.871 | 0.591 | 0.812 | 0.127 |
| bm25+REFERENCES/n10/h2/d0.5/full | 93 | 0.509 (0.427–0.594) | 0.460 | 0.656 | 0.802 | 0.502 | 0.772 | 0.112 |
| bm25+REFERENCES/n10/h2/d0.5/diff | 93 | 0.611 (0.532–0.689) | 0.540 | 0.737 | 0.871 | 0.591 | 0.812 | 0.127 |
| e5+REFERENCES/n10/h1/d0.5/full | 93 | 0.447 (0.361–0.534) | 0.366 | 0.568 | 0.680 | 0.402 | 0.694 | 0.105 |
| e5+REFERENCES/n10/h1/d0.5/diff | 93 | 0.527 (0.440–0.615) | 0.431 | 0.616 | 0.723 | 0.457 | 0.694 | 0.118 |
| e5+REFERENCES/n10/h2/d0.5/full | 93 | 0.447 (0.361–0.534) | 0.366 | 0.568 | 0.680 | 0.402 | 0.694 | 0.105 |
| e5+REFERENCES/n10/h2/d0.5/diff | 93 | 0.527 (0.440–0.615) | 0.431 | 0.616 | 0.723 | 0.457 | 0.694 | 0.118 |
| rrf+REFERENCES/n10/h1/d0.5/full | 93 | 0.604 (0.528–0.682) | 0.500 | 0.718 | 0.855 | 0.527 | 0.823 | 0.134 |
| rrf+REFERENCES/n10/h1/d0.5/diff | 93 | 0.641 (0.559–0.719) | 0.532 | 0.809 | 0.914 | 0.605 | 0.808 | 0.141 |
| rrf+REFERENCES/n10/h2/d0.5/full | 93 | 0.604 (0.528–0.682) | 0.500 | 0.718 | 0.855 | 0.527 | 0.823 | 0.134 |
| rrf+REFERENCES/n10/h2/d0.5/diff | 93 | 0.641 (0.559–0.719) | 0.532 | 0.809 | 0.914 | 0.605 | 0.808 | 0.141 |
| bm25+RELATED/n10/h1/d0.5/full | 93 | 0.509 (0.427–0.594) | 0.460 | 0.656 | 0.805 | 0.502 | 0.772 | 0.112 |
| bm25+RELATED/n10/h1/d0.5/diff | 93 | 0.611 (0.532–0.689) | 0.540 | 0.737 | 0.864 | 0.591 | 0.812 | 0.127 |
| bm25+RELATED/n10/h2/d0.5/full | 93 | 0.509 (0.427–0.594) | 0.460 | 0.656 | 0.805 | 0.502 | 0.772 | 0.112 |
| bm25+RELATED/n10/h2/d0.5/diff | 93 | 0.611 (0.532–0.689) | 0.540 | 0.737 | 0.864 | 0.591 | 0.812 | 0.127 |
| e5+RELATED/n10/h1/d0.5/full | 93 | 0.447 (0.361–0.534) | 0.366 | 0.568 | 0.680 | 0.402 | 0.694 | 0.105 |
| e5+RELATED/n10/h1/d0.5/diff | 93 | 0.527 (0.440–0.615) | 0.431 | 0.616 | 0.723 | 0.457 | 0.694 | 0.118 |
| e5+RELATED/n10/h2/d0.5/full | 93 | 0.447 (0.361–0.534) | 0.366 | 0.568 | 0.680 | 0.402 | 0.694 | 0.105 |
| e5+RELATED/n10/h2/d0.5/diff | 93 | 0.527 (0.440–0.615) | 0.431 | 0.616 | 0.723 | 0.457 | 0.694 | 0.118 |
| rrf+RELATED/n10/h1/d0.5/full | 93 | 0.604 (0.528–0.682) | 0.500 | 0.718 | 0.842 | 0.527 | 0.823 | 0.134 |
| rrf+RELATED/n10/h1/d0.5/diff | 93 | 0.641 (0.559–0.719) | 0.532 | 0.809 | 0.911 | 0.605 | 0.808 | 0.141 |
| rrf+RELATED/n10/h2/d0.5/full | 93 | 0.604 (0.528–0.682) | 0.500 | 0.718 | 0.842 | 0.527 | 0.823 | 0.134 |
| rrf+RELATED/n10/h2/d0.5/diff | 93 | 0.641 (0.559–0.719) | 0.532 | 0.809 | 0.911 | 0.605 | 0.808 | 0.141 |
| bm25+REFERENCES+RELATED/n10/h1/d0.5/full | 93 | 0.509 (0.427–0.594) | 0.460 | 0.656 | 0.805 | 0.502 | 0.772 | 0.112 |
| bm25+REFERENCES+RELATED/n10/h1/d0.5/diff | 93 | 0.611 (0.532–0.689) | 0.540 | 0.737 | 0.864 | 0.591 | 0.812 | 0.127 |
| bm25+REFERENCES+RELATED/n10/h2/d0.5/full | 93 | 0.509 (0.427–0.594) | 0.460 | 0.656 | 0.805 | 0.502 | 0.772 | 0.112 |
| bm25+REFERENCES+RELATED/n10/h2/d0.5/diff | 93 | 0.611 (0.532–0.689) | 0.540 | 0.737 | 0.864 | 0.591 | 0.812 | 0.127 |
| e5+REFERENCES+RELATED/n10/h1/d0.5/full | 93 | 0.447 (0.361–0.534) | 0.366 | 0.568 | 0.680 | 0.402 | 0.694 | 0.105 |
| e5+REFERENCES+RELATED/n10/h1/d0.5/diff | 93 | 0.527 (0.440–0.615) | 0.431 | 0.616 | 0.723 | 0.457 | 0.694 | 0.118 |
| e5+REFERENCES+RELATED/n10/h2/d0.5/full | 93 | 0.447 (0.361–0.534) | 0.366 | 0.568 | 0.680 | 0.402 | 0.694 | 0.105 |
| e5+REFERENCES+RELATED/n10/h2/d0.5/diff | 93 | 0.527 (0.440–0.615) | 0.431 | 0.616 | 0.723 | 0.457 | 0.694 | 0.118 |
| rrf+REFERENCES+RELATED/n10/h1/d0.5/full | 93 | 0.604 (0.528–0.682) | 0.500 | 0.718 | 0.842 | 0.527 | 0.823 | 0.134 |
| rrf+REFERENCES+RELATED/n10/h1/d0.5/diff | 93 | 0.641 (0.559–0.719) | 0.532 | 0.809 | 0.911 | 0.605 | 0.808 | 0.141 |
| rrf+REFERENCES+RELATED/n10/h2/d0.5/full | 93 | 0.604 (0.528–0.682) | 0.500 | 0.718 | 0.842 | 0.527 | 0.823 | 0.134 |
| rrf+REFERENCES+RELATED/n10/h2/d0.5/diff | 93 | 0.641 (0.559–0.719) | 0.532 | 0.809 | 0.911 | 0.605 | 0.808 | 0.141 |

## Human-checked labels only

| method / query | events | recall@10 (95%) | recall@5 | recall@20 | recall@50 | MRR | doc_recall@10 | precision@10 |
|---|---|---|---|---|---|---|---|---|
| bm25/full | 17 | 0.613 (0.456–0.765) | 0.578 | 0.760 | 0.897 | 0.596 | 0.804 | 0.135 |
| bm25/diff | 17 | 0.701 (0.559–0.838) | 0.667 | 0.819 | 0.897 | 0.645 | 0.833 | 0.147 |
| e5/full | 17 | 0.436 (0.240–0.647) | 0.402 | 0.578 | 0.681 | 0.383 | 0.686 | 0.100 |
| e5/diff | 17 | 0.524 (0.319–0.716) | 0.490 | 0.608 | 0.740 | 0.440 | 0.657 | 0.112 |
| rrf/full | 17 | 0.662 (0.480–0.824) | 0.598 | 0.750 | 0.877 | 0.563 | 0.804 | 0.147 |
| rrf/diff | 17 | 0.662 (0.480–0.824) | 0.627 | 0.809 | 0.936 | 0.672 | 0.804 | 0.147 |
| bm25+REFERENCES/n10/h1/d0.5/full | 17 | 0.613 (0.456–0.765) | 0.578 | 0.760 | 0.897 | 0.596 | 0.804 | 0.135 |
| bm25+REFERENCES/n10/h1/d0.5/diff | 17 | 0.701 (0.559–0.838) | 0.667 | 0.819 | 0.897 | 0.645 | 0.833 | 0.147 |
| bm25+REFERENCES/n10/h2/d0.5/full | 17 | 0.613 (0.456–0.765) | 0.578 | 0.760 | 0.897 | 0.596 | 0.804 | 0.135 |
| bm25+REFERENCES/n10/h2/d0.5/diff | 17 | 0.701 (0.559–0.838) | 0.667 | 0.819 | 0.897 | 0.645 | 0.833 | 0.147 |
| e5+REFERENCES/n10/h1/d0.5/full | 17 | 0.436 (0.240–0.647) | 0.402 | 0.578 | 0.681 | 0.383 | 0.686 | 0.100 |
| e5+REFERENCES/n10/h1/d0.5/diff | 17 | 0.524 (0.319–0.716) | 0.490 | 0.608 | 0.740 | 0.440 | 0.657 | 0.112 |
| e5+REFERENCES/n10/h2/d0.5/full | 17 | 0.436 (0.240–0.647) | 0.402 | 0.578 | 0.681 | 0.383 | 0.686 | 0.100 |
| e5+REFERENCES/n10/h2/d0.5/diff | 17 | 0.524 (0.319–0.716) | 0.490 | 0.608 | 0.740 | 0.440 | 0.657 | 0.112 |
| rrf+REFERENCES/n10/h1/d0.5/full | 17 | 0.662 (0.480–0.824) | 0.598 | 0.750 | 0.877 | 0.563 | 0.804 | 0.147 |
| rrf+REFERENCES/n10/h1/d0.5/diff | 17 | 0.662 (0.480–0.824) | 0.627 | 0.809 | 0.936 | 0.672 | 0.804 | 0.147 |
| rrf+REFERENCES/n10/h2/d0.5/full | 17 | 0.662 (0.480–0.824) | 0.598 | 0.750 | 0.877 | 0.563 | 0.804 | 0.147 |
| rrf+REFERENCES/n10/h2/d0.5/diff | 17 | 0.662 (0.480–0.824) | 0.627 | 0.809 | 0.936 | 0.672 | 0.804 | 0.147 |
| bm25+RELATED/n10/h1/d0.5/full | 17 | 0.613 (0.456–0.765) | 0.578 | 0.760 | 0.917 | 0.596 | 0.804 | 0.135 |
| bm25+RELATED/n10/h1/d0.5/diff | 17 | 0.701 (0.559–0.838) | 0.667 | 0.819 | 0.917 | 0.645 | 0.833 | 0.147 |
| bm25+RELATED/n10/h2/d0.5/full | 17 | 0.613 (0.456–0.765) | 0.578 | 0.760 | 0.917 | 0.596 | 0.804 | 0.135 |
| bm25+RELATED/n10/h2/d0.5/diff | 17 | 0.701 (0.559–0.838) | 0.667 | 0.819 | 0.917 | 0.645 | 0.833 | 0.147 |
| e5+RELATED/n10/h1/d0.5/full | 17 | 0.436 (0.240–0.647) | 0.402 | 0.578 | 0.681 | 0.383 | 0.686 | 0.100 |
| e5+RELATED/n10/h1/d0.5/diff | 17 | 0.524 (0.319–0.716) | 0.490 | 0.608 | 0.740 | 0.440 | 0.657 | 0.112 |
| e5+RELATED/n10/h2/d0.5/full | 17 | 0.436 (0.240–0.647) | 0.402 | 0.578 | 0.681 | 0.383 | 0.686 | 0.100 |
| e5+RELATED/n10/h2/d0.5/diff | 17 | 0.524 (0.319–0.716) | 0.490 | 0.608 | 0.740 | 0.440 | 0.657 | 0.112 |
| rrf+RELATED/n10/h1/d0.5/full | 17 | 0.662 (0.480–0.824) | 0.598 | 0.750 | 0.877 | 0.563 | 0.804 | 0.147 |
| rrf+RELATED/n10/h1/d0.5/diff | 17 | 0.662 (0.480–0.824) | 0.627 | 0.809 | 0.936 | 0.672 | 0.804 | 0.147 |
| rrf+RELATED/n10/h2/d0.5/full | 17 | 0.662 (0.480–0.824) | 0.598 | 0.750 | 0.877 | 0.563 | 0.804 | 0.147 |
| rrf+RELATED/n10/h2/d0.5/diff | 17 | 0.662 (0.480–0.824) | 0.627 | 0.809 | 0.936 | 0.672 | 0.804 | 0.147 |
| bm25+REFERENCES+RELATED/n10/h1/d0.5/full | 17 | 0.613 (0.456–0.765) | 0.578 | 0.760 | 0.917 | 0.596 | 0.804 | 0.135 |
| bm25+REFERENCES+RELATED/n10/h1/d0.5/diff | 17 | 0.701 (0.559–0.838) | 0.667 | 0.819 | 0.917 | 0.645 | 0.833 | 0.147 |
| bm25+REFERENCES+RELATED/n10/h2/d0.5/full | 17 | 0.613 (0.456–0.765) | 0.578 | 0.760 | 0.917 | 0.596 | 0.804 | 0.135 |
| bm25+REFERENCES+RELATED/n10/h2/d0.5/diff | 17 | 0.701 (0.559–0.838) | 0.667 | 0.819 | 0.917 | 0.645 | 0.833 | 0.147 |
| e5+REFERENCES+RELATED/n10/h1/d0.5/full | 17 | 0.436 (0.240–0.647) | 0.402 | 0.578 | 0.681 | 0.383 | 0.686 | 0.100 |
| e5+REFERENCES+RELATED/n10/h1/d0.5/diff | 17 | 0.524 (0.319–0.716) | 0.490 | 0.608 | 0.740 | 0.440 | 0.657 | 0.112 |
| e5+REFERENCES+RELATED/n10/h2/d0.5/full | 17 | 0.436 (0.240–0.647) | 0.402 | 0.578 | 0.681 | 0.383 | 0.686 | 0.100 |
| e5+REFERENCES+RELATED/n10/h2/d0.5/diff | 17 | 0.524 (0.319–0.716) | 0.490 | 0.608 | 0.740 | 0.440 | 0.657 | 0.112 |
| rrf+REFERENCES+RELATED/n10/h1/d0.5/full | 17 | 0.662 (0.480–0.824) | 0.598 | 0.750 | 0.877 | 0.563 | 0.804 | 0.147 |
| rrf+REFERENCES+RELATED/n10/h1/d0.5/diff | 17 | 0.662 (0.480–0.824) | 0.627 | 0.809 | 0.936 | 0.672 | 0.804 | 0.147 |
| rrf+REFERENCES+RELATED/n10/h2/d0.5/full | 17 | 0.662 (0.480–0.824) | 0.598 | 0.750 | 0.877 | 0.563 | 0.804 | 0.147 |
| rrf+REFERENCES+RELATED/n10/h2/d0.5/diff | 17 | 0.662 (0.480–0.824) | 0.627 | 0.809 | 0.936 | 0.672 | 0.804 | 0.147 |

## recall@10 by event type (source | upload_as | classification)

| method / query | git|existing_knowledge_update|None | git|new_knowledge|None | synthetic|existing_knowledge_update|superseding | synthetic|new_knowledge|conflicting | synthetic|new_knowledge|superseding |
|---|---|---|---|---|---|
| (events) | 3 | 1 | 26 | 29 | 34 |
| bm25/full | 0.333 | 0.000 | 0.500 | 0.569 | 0.495 |
| bm25/diff | 0.333 | 0.000 | 0.865 | 0.569 | 0.495 |
| e5/full | 0.346 | 0.000 | 0.231 | 0.480 | 0.605 |
| e5/diff | 0.346 | 0.000 | 0.519 | 0.480 | 0.605 |
| rrf/full | 0.346 | 0.000 | 0.538 | 0.661 | 0.645 |
| rrf/diff | 0.333 | 0.000 | 0.673 | 0.661 | 0.645 |
| bm25+REFERENCES/n10/h1/d0.5/full | 0.333 | 0.000 | 0.500 | 0.569 | 0.495 |
| bm25+REFERENCES/n10/h1/d0.5/diff | 0.333 | 0.000 | 0.865 | 0.569 | 0.495 |
| bm25+REFERENCES/n10/h2/d0.5/full | 0.333 | 0.000 | 0.500 | 0.569 | 0.495 |
| bm25+REFERENCES/n10/h2/d0.5/diff | 0.333 | 0.000 | 0.865 | 0.569 | 0.495 |
| e5+REFERENCES/n10/h1/d0.5/full | 0.346 | 0.000 | 0.231 | 0.480 | 0.605 |
| e5+REFERENCES/n10/h1/d0.5/diff | 0.346 | 0.000 | 0.519 | 0.480 | 0.605 |
| e5+REFERENCES/n10/h2/d0.5/full | 0.346 | 0.000 | 0.231 | 0.480 | 0.605 |
| e5+REFERENCES/n10/h2/d0.5/diff | 0.346 | 0.000 | 0.519 | 0.480 | 0.605 |
| rrf+REFERENCES/n10/h1/d0.5/full | 0.346 | 0.000 | 0.538 | 0.661 | 0.645 |
| rrf+REFERENCES/n10/h1/d0.5/diff | 0.333 | 0.000 | 0.673 | 0.661 | 0.645 |
| rrf+REFERENCES/n10/h2/d0.5/full | 0.346 | 0.000 | 0.538 | 0.661 | 0.645 |
| rrf+REFERENCES/n10/h2/d0.5/diff | 0.333 | 0.000 | 0.673 | 0.661 | 0.645 |
| bm25+RELATED/n10/h1/d0.5/full | 0.333 | 0.000 | 0.500 | 0.569 | 0.495 |
| bm25+RELATED/n10/h1/d0.5/diff | 0.333 | 0.000 | 0.865 | 0.569 | 0.495 |
| bm25+RELATED/n10/h2/d0.5/full | 0.333 | 0.000 | 0.500 | 0.569 | 0.495 |
| bm25+RELATED/n10/h2/d0.5/diff | 0.333 | 0.000 | 0.865 | 0.569 | 0.495 |
| e5+RELATED/n10/h1/d0.5/full | 0.346 | 0.000 | 0.231 | 0.480 | 0.605 |
| e5+RELATED/n10/h1/d0.5/diff | 0.346 | 0.000 | 0.519 | 0.480 | 0.605 |
| e5+RELATED/n10/h2/d0.5/full | 0.346 | 0.000 | 0.231 | 0.480 | 0.605 |
| e5+RELATED/n10/h2/d0.5/diff | 0.346 | 0.000 | 0.519 | 0.480 | 0.605 |
| rrf+RELATED/n10/h1/d0.5/full | 0.346 | 0.000 | 0.538 | 0.661 | 0.645 |
| rrf+RELATED/n10/h1/d0.5/diff | 0.333 | 0.000 | 0.673 | 0.661 | 0.645 |
| rrf+RELATED/n10/h2/d0.5/full | 0.346 | 0.000 | 0.538 | 0.661 | 0.645 |
| rrf+RELATED/n10/h2/d0.5/diff | 0.333 | 0.000 | 0.673 | 0.661 | 0.645 |
| bm25+REFERENCES+RELATED/n10/h1/d0.5/full | 0.333 | 0.000 | 0.500 | 0.569 | 0.495 |
| bm25+REFERENCES+RELATED/n10/h1/d0.5/diff | 0.333 | 0.000 | 0.865 | 0.569 | 0.495 |
| bm25+REFERENCES+RELATED/n10/h2/d0.5/full | 0.333 | 0.000 | 0.500 | 0.569 | 0.495 |
| bm25+REFERENCES+RELATED/n10/h2/d0.5/diff | 0.333 | 0.000 | 0.865 | 0.569 | 0.495 |
| e5+REFERENCES+RELATED/n10/h1/d0.5/full | 0.346 | 0.000 | 0.231 | 0.480 | 0.605 |
| e5+REFERENCES+RELATED/n10/h1/d0.5/diff | 0.346 | 0.000 | 0.519 | 0.480 | 0.605 |
| e5+REFERENCES+RELATED/n10/h2/d0.5/full | 0.346 | 0.000 | 0.231 | 0.480 | 0.605 |
| e5+REFERENCES+RELATED/n10/h2/d0.5/diff | 0.346 | 0.000 | 0.519 | 0.480 | 0.605 |
| rrf+REFERENCES+RELATED/n10/h1/d0.5/full | 0.346 | 0.000 | 0.538 | 0.661 | 0.645 |
| rrf+REFERENCES+RELATED/n10/h1/d0.5/diff | 0.333 | 0.000 | 0.673 | 0.661 | 0.645 |
| rrf+REFERENCES+RELATED/n10/h2/d0.5/full | 0.346 | 0.000 | 0.538 | 0.661 | 0.645 |
| rrf+REFERENCES+RELATED/n10/h2/d0.5/diff | 0.333 | 0.000 | 0.673 | 0.661 | 0.645 |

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

### e5 / diff

- **k8s-826a91fe9a47843d1ff983de1a0633c5e916b14b-0** (existing_knowledge_update, None, silver): recall@10 0.000, RR 0.001, 1 labelled sections
  - missed in top 10: `content/en/docs/tasks/tls/managing-tls-in-a-cluster.md#download-and-install-cfssl` (rank 877)
  - top 3: `content/en/docs/setup/release/notes.md#v1200-beta2/dependencies/added`, `content/en/docs/setup/release/notes.md#v1200-alpha1/downloads-for-v1200-alpha1/node-binaries`, `content/en/docs/setup/release/notes.md#v1200-alpha2/downloads-for-v1200-alpha2/node-binaries`
- **syn-fccfb3367a8d078a-superseding** (existing_knowledge_update, superseding, human-verified): recall@10 0.000, RR 0.001, 1 labelled sections
  - fact: system:unauthenticated is the group matching all unauthenticated requests. [system:unauthenticated -> system:unauthenticated-clients]
  - missed in top 10: `content/en/docs/reference/access-authn-authz/authentication.md#anonymous-requests` (rank 846)
  - top 3: `content/en/docs/reference/setup-tools/kubeadm/_index.md#whats-next`, `content/en/docs/concepts/storage/persistent-volumes.md#writing-portable-configuration/reference`, `content/en/docs/tasks/configure-pod-container/configure-persistent-volume-storage.md#whats-next/reference`
- **syn-0050879d88b95c30-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.002, 1 labelled sections
  - fact: The --kubernetes-version flag sets the Kubernetes version used by kubeadm. [--kubernetes-version -> --k8s-release]
  - missed in top 10: `content/en/docs/setup/production-environment/tools/kubeadm/high-availability.md#stacked-control-plane-and-etcd-nodes/steps-for-the-first-control-plane-node` (rank 593)
  - top 3: `content/en/docs/setup/release/notes.md#v1200/whats-new-major-themes/runtimeclass-feature-graduates-to-general-availability`, `content/en/docs/setup/release/version-skew-policy.md#supported-versions`, `content/en/docs/tasks/administer-cluster/out-of-resource.md#deprecation-of-existing-feature-flags-to-reclaim-disk`
- **syn-0fb785d299c0c13f-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.002, 1 labelled sections
  - fact: The kubeconfig field holding the cluster CA data is `certificate-authority-data`. [certificate-authority-data -> certificate-authority-bundle]
  - missed in top 10: `content/en/docs/tasks/access-application-cluster/configure-access-multiple-clusters.md#define-clusters-users-and-contexts` (rank 481)
  - top 3: `content/en/docs/reference/setup-tools/kubeadm/kubeadm-upgrade.md#kubeadm-upgrade-guidance`, `content/en/docs/setup/production-environment/tools/kubeadm/troubleshooting-kubeadm.md#tls-certificate-errors`, `content/en/docs/reference/setup-tools/kubeadm/implementation-details.md#kubeadm-init-workflow-internal-design/generate-kubeconfig-files-for-control-plane-components`
- **syn-9c98278a38eb1d98-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.005, 1 labelled sections
  - fact: The kubelet is passed the cluster DNS address using the --cluster-dns flag. [--cluster-dns -> --cluster-nameserver]
  - missed in top 10: `content/en/docs/tasks/debug-application-cluster/debug-service.md#does-the-service-work-by-dns-name` (rank 191)
  - top 3: `content/en/docs/reference/setup-tools/kubeadm/kubeadm-init.md#setting-the-node-name`, `content/en/docs/tasks/access-application-cluster/configure-dns-cluster.md#_intro`, `content/en/docs/reference/setup-tools/kubeadm/implementation-details.md#kubeadm-init-workflow-internal-design/install-addons/dns`
- **syn-cc133b147f03a45c-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.006, 3 labelled sections
  - fact: Ubuntu 16.04 is a supported operating system for Kubernetes installation tools. [16.04 -> 18.04, 20.04 (16.04 dropped)]
  - missed in top 10: `content/en/docs/setup/production-environment/tools/kops.md#_intro` (rank 579), `content/en/docs/setup/production-environment/tools/kubeadm/install-kubeadm.md#before-you-begin` (rank 254), `content/en/docs/setup/production-environment/tools/kubespray.md#_intro` (rank 158)
  - top 3: `content/en/docs/setup/production-environment/tools/kubeadm/install-kubeadm.md#installing-kubeadm-kubelet-and-kubectl`, `content/en/docs/reference/setup-tools/kubeadm/kubeadm-alpha.md#whats-next`, `content/en/docs/reference/setup-tools/kubeadm/kubeadm-certs.md#whats-next`
- **syn-7aaa8cd36af8004d-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.011, 1 labelled sections
  - fact: Admission controllers are enabled using the --enable-admission-plugins flag. [--enable-admission-plugins -> --enable-admission-controllers]
  - missed in top 10: `content/en/docs/concepts/storage/persistent-volumes.md#lifecycle-of-a-volume-and-claim/provisioning/dynamic` (rank 94)
  - top 3: `content/en/docs/setup/production-environment/tools/kubeadm/troubleshooting-kubeadm.md#not-possible-to-pass-a-comma-separated-list-of-values-to-arguments-inside-a---component-extra-args-flag`, `content/en/docs/setup/production-environment/tools/kubeadm/control-plane-flags.md#apiserver-flags`, `content/en/docs/concepts/policy/pod-security-policy.md#enabling-pod-security-policies`
- **syn-86a681c8352a0d56-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.011, 1 labelled sections
  - fact: By default, pod deletes are graceful with a grace period of 30 seconds. [30 seconds -> 60 seconds]
  - missed in top 10: `content/en/docs/concepts/configuration/pod-priority-preemption.md#troubleshooting/pods-are-preempted-but-the-preemptor-is-not-scheduled` (rank 93)
  - top 3: `content/en/docs/tasks/run-application/force-delete-stateful-set-pod.md#delete-pods`, `content/en/docs/tasks/run-application/delete-stateful-set.md#deleting-a-statefulset/complete-deletion-of-a-statefulset`, `content/en/docs/tasks/inject-data-application/podpreset.md#deleting-a-podpreset`
- **syn-4933916b9f082a95-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.013, 2 labelled sections
  - fact: A Pod stuck in the Waiting state has been scheduled to a worker node but can't run on that machine. [Waiting -> ContainerCreating]
  - missed in top 10: `content/en/docs/tasks/debug-application-cluster/debug-application.md#diagnosing-the-problem/debugging-pods/my-pod-stays-waiting` (rank 77), `content/en/docs/tasks/debug-application-cluster/debug-pod-replication-controller.md#debugging-pods/my-pod-stays-waiting` (rank 85)
  - top 3: `content/en/docs/tasks/access-application-cluster/create-external-load-balancer.md#before-you-begin`, `content/en/docs/tasks/administer-cluster/limit-storage-consumption.md#before-you-begin`, `content/en/docs/tasks/administer-cluster/securing-a-cluster.md#before-you-begin`
- **syn-43171730a3d71b85-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.014, 2 labelled sections
  - fact: Kubeconfig user client keys are stored in the `client-key-data` field. [client-key-data -> client-private-key-data]
  - missed in top 10: `content/en/docs/tasks/access-application-cluster/configure-access-multiple-clusters.md#define-clusters-users-and-contexts` (rank 76), `content/en/docs/tasks/administer-cluster/kubeadm/kubeadm-certs.md#check-certificate-expiration` (rank 72)
  - top 3: `content/en/docs/concepts/cluster-administration/certificates.md#distributing-self-signed-ca-certificate`, `content/en/docs/setup/best-practices/certificates.md#how-certificates-are-used-by-your-cluster`, `content/en/docs/tasks/administer-cluster/kubeadm/kubeadm-certs.md#manual-certificate-renewal`

### rrf / diff

- **syn-0050879d88b95c30-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.007, 1 labelled sections
  - fact: The --kubernetes-version flag sets the Kubernetes version used by kubeadm. [--kubernetes-version -> --k8s-release]
  - missed in top 10: `content/en/docs/setup/production-environment/tools/kubeadm/high-availability.md#stacked-control-plane-and-etcd-nodes/steps-for-the-first-control-plane-node` (rank 141)
  - top 3: `content/en/docs/setup/release/version-skew-policy.md#supported-versions`, `content/en/docs/tasks/administer-cluster/configure-upgrade-etcd.md#upgrading-and-rolling-back-etcd-clusters`, `content/en/docs/concepts/configuration/overview.md#container-images`
- **k8s-826a91fe9a47843d1ff983de1a0633c5e916b14b-0** (existing_knowledge_update, None, silver): recall@10 0.000, RR 0.010, 1 labelled sections
  - missed in top 10: `content/en/docs/tasks/tls/managing-tls-in-a-cluster.md#download-and-install-cfssl` (rank 97)
  - top 3: `content/en/docs/setup/release/notes.md#v1200-alpha1/downloads-for-v1200-alpha1/node-binaries`, `content/en/docs/setup/release/notes.md#v1200-beta1/downloads-for-v1200-beta1/node-binaries`, `content/en/docs/setup/release/notes.md#v1200-beta2/dependencies/added`
- **syn-cc133b147f03a45c-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.024, 3 labelled sections
  - fact: Ubuntu 16.04 is a supported operating system for Kubernetes installation tools. [16.04 -> 18.04, 20.04 (16.04 dropped)]
  - missed in top 10: `content/en/docs/setup/production-environment/tools/kops.md#_intro` (rank 167), `content/en/docs/setup/production-environment/tools/kubeadm/install-kubeadm.md#before-you-begin` (rank 50), `content/en/docs/setup/production-environment/tools/kubespray.md#_intro` (rank 41)
  - top 3: `content/en/docs/setup/production-environment/tools/kubeadm/install-kubeadm.md#installing-kubeadm-kubelet-and-kubectl`, `content/en/docs/tasks/administer-cluster/kubeadm/kubeadm-upgrade.md#upgrading-control-plane-nodes/call-kubeadm-upgrade`, `content/en/docs/reference/setup-tools/kubeadm/kubeadm-init.md#init-workflow`
- **k8s-d342d4d9fe9e8b66aa2f117d83ca1d0debe608f9-0** (new_knowledge, None, gold): recall@10 0.000, RR 0.030, 1 labelled sections
  - missed in top 10: `content/en/docs/tasks/administer-cluster/declare-network-policy.md#before-you-begin` (rank 33)
  - top 3: `content/en/docs/tasks/administer-cluster/network-policy-provider/calico-network-policy.md#whats-next`, `content/en/docs/tasks/administer-cluster/network-policy-provider/cilium-network-policy.md#whats-next`, `content/en/docs/tasks/administer-cluster/network-policy-provider/weave-network-policy.md#before-you-begin`
- **syn-2942479a8a6ccbc2-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.031, 2 labelled sections
  - fact: The externalIPs field of a Service is managed independently of the configuration and updated by the system or cloud. [externalIPs field is managed independently from the configuration -> externalIPs field is managed through the configuration file]
  - missed in top 10: `content/en/docs/concepts/overview/working-with-objects/object-management.md#imperative-object-configuration` (rank 37), `content/en/docs/tasks/manage-kubernetes-objects/imperative-config.md#how-to-update-objects` (rank 32)
  - top 3: `content/en/docs/concepts/services-networking/service.md#publishing-services-servicetypes/type-loadbalancer`, `content/en/docs/tutorials/services/source-ip.md#source-ip-for-services-with-typeloadbalancer`, `content/en/docs/concepts/services-networking/service.md#publishing-services-servicetypes`
- **syn-0fb785d299c0c13f-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.032, 1 labelled sections
  - fact: The kubeconfig field holding the cluster CA data is `certificate-authority-data`. [certificate-authority-data -> certificate-authority-bundle]
  - missed in top 10: `content/en/docs/tasks/access-application-cluster/configure-access-multiple-clusters.md#define-clusters-users-and-contexts` (rank 31)
  - top 3: `content/en/docs/tasks/administer-cluster/kubeadm/kubeadm-certs.md#check-certificate-expiration`, `content/en/docs/setup/best-practices/certificates.md#configure-certificates-for-user-accounts`, `content/en/docs/setup/production-environment/tools/kubeadm/troubleshooting-kubeadm.md#tls-certificate-errors`
- **syn-9c98278a38eb1d98-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.053, 1 labelled sections
  - fact: The kubelet is passed the cluster DNS address using the --cluster-dns flag. [--cluster-dns -> --cluster-nameserver]
  - missed in top 10: `content/en/docs/tasks/debug-application-cluster/debug-service.md#does-the-service-work-by-dns-name` (rank 19)
  - top 3: `content/en/docs/tasks/administer-cluster/dns-custom-nameservers.md#introduction`, `content/en/docs/tasks/administer-cluster/reconfigure-kubelet.md#before-you-begin`, `content/en/docs/reference/setup-tools/kubeadm/kubeadm-init.md#setting-the-node-name`
- **syn-fccfb3367a8d078a-superseding** (existing_knowledge_update, superseding, human-verified): recall@10 0.000, RR 0.056, 1 labelled sections
  - fact: system:unauthenticated is the group matching all unauthenticated requests. [system:unauthenticated -> system:unauthenticated-clients]
  - missed in top 10: `content/en/docs/reference/access-authn-authz/authentication.md#anonymous-requests` (rank 18)
  - top 3: `content/en/docs/reference/access-authn-authz/authentication.md#authentication-strategies`, `content/en/docs/reference/access-authn-authz/rbac.md#default-roles-and-role-bindings/api-discovery-roles`, `content/en/docs/concepts/security/controlling-access.md#authorization`
- **syn-7aaa8cd36af8004d-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.059, 1 labelled sections
  - fact: Admission controllers are enabled using the --enable-admission-plugins flag. [--enable-admission-plugins -> --enable-admission-controllers]
  - missed in top 10: `content/en/docs/concepts/storage/persistent-volumes.md#lifecycle-of-a-volume-and-claim/provisioning/dynamic` (rank 17)
  - top 3: `content/en/docs/setup/production-environment/tools/kubeadm/troubleshooting-kubeadm.md#not-possible-to-pass-a-comma-separated-list-of-values-to-arguments-inside-a---component-extra-args-flag`, `content/en/docs/setup/production-environment/tools/kubeadm/control-plane-flags.md#apiserver-flags`, `content/en/docs/concepts/extend-kubernetes/_index.md#configuration`
- **syn-f414a5a73fc1c6b9-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.062, 4 labelled sections
  - fact: kubectl supports kustomization.yaml since version 1.14. [1.14 -> 1.16]
  - missed in top 10: `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#create-a-configmap` (rank 44), `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#create-a-configmap/create-a-configmap-from-generator` (rank 81), `content/en/docs/tasks/manage-kubernetes-objects/kustomization.md#_intro` (rank 16), `content/en/docs/tutorials/stateful-application/mysql-wordpress-persistent-volume.md#create-a-kustomizationyaml/add-a-secret-generator` (rank 49)
  - top 3: `content/en/docs/concepts/configuration/configmap.md#configmaps-and-pods`, `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#understanding-configmaps-and-pods/restrictions`, `content/en/docs/tutorials/configuration/configure-java-microservice/configure-java-microservice.md#before-you-begin/creating-kubernetes-configmaps-secrets`

### bm25+RELATED/n10/h2/d0.5 / diff

- **syn-2942479a8a6ccbc2-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.015, 2 labelled sections
  - fact: The externalIPs field of a Service is managed independently of the configuration and updated by the system or cloud. [externalIPs field is managed independently from the configuration -> externalIPs field is managed through the configuration file]
  - missed in top 10: `content/en/docs/concepts/overview/working-with-objects/object-management.md#imperative-object-configuration` (rank 69), `content/en/docs/tasks/manage-kubernetes-objects/imperative-config.md#how-to-update-objects` (rank 75)
  - top 3: `content/en/docs/tutorials/services/source-ip.md#source-ip-for-services-with-typeloadbalancer`, `content/en/docs/concepts/services-networking/service.md#publishing-services-servicetypes/type-loadbalancer`, `content/en/docs/concepts/services-networking/service.md#publishing-services-servicetypes/type-loadbalancer/network-load-balancer-support-on-aws`
- **syn-0050879d88b95c30-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.015, 1 labelled sections
  - fact: The --kubernetes-version flag sets the Kubernetes version used by kubeadm. [--kubernetes-version -> --k8s-release]
  - missed in top 10: `content/en/docs/setup/production-environment/tools/kubeadm/high-availability.md#stacked-control-plane-and-etcd-nodes/steps-for-the-first-control-plane-node` (rank 69)
  - top 3: `content/en/docs/reference/using-api/deprecation-policy.md#deprecating-a-flag-or-cli`, `content/en/docs/reference/using-api/deprecation-policy.md#deprecating-parts-of-the-api/rest-resources-aka-api-objects`, `content/en/docs/tasks/administer-cluster/reconfigure-kubelet.md#before-you-begin`
- **k8s-826a91fe9a47843d1ff983de1a0633c5e916b14b-0** (existing_knowledge_update, None, silver): recall@10 0.000, RR 0.020, 1 labelled sections
  - missed in top 10: `content/en/docs/tasks/tls/managing-tls-in-a-cluster.md#download-and-install-cfssl` (rank 51)
  - top 3: `content/en/docs/tasks/configure-pod-container/translate-compose-kubernetes.md#install-kompose`, `content/en/docs/setup/production-environment/tools/kops.md#creating-a-cluster/15-install-kops/installation`, `content/en/docs/setup/production-environment/tools/kubeadm/install-kubeadm.md#installing-kubeadm-kubelet-and-kubectl`
- **syn-f414a5a73fc1c6b9-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.020, 4 labelled sections
  - fact: kubectl supports kustomization.yaml since version 1.14. [1.14 -> 1.16]
  - missed in top 10: `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#create-a-configmap` (rank 970), `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#create-a-configmap/create-a-configmap-from-generator` (rank 502), `content/en/docs/tasks/manage-kubernetes-objects/kustomization.md#_intro` (rank 91), `content/en/docs/tutorials/stateful-application/mysql-wordpress-persistent-volume.md#create-a-kustomizationyaml/add-a-secret-generator` (rank 50)
  - top 3: `content/en/docs/concepts/configuration/configmap.md#configmaps-and-pods`, `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#create-a-configmap/create-a-configmap-from-generator/generate-configmaps-from-files`, `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#create-a-configmap/create-a-configmap-using-kubectl-create-configmap/create-configmaps-from-directories`
- **k8s-d342d4d9fe9e8b66aa2f117d83ca1d0debe608f9-0** (new_knowledge, None, gold): recall@10 0.000, RR 0.021, 1 labelled sections
  - missed in top 10: `content/en/docs/tasks/administer-cluster/declare-network-policy.md#before-you-begin` (rank 47)
  - top 3: `content/en/docs/tasks/administer-cluster/network-policy-provider/cilium-network-policy.md#whats-next`, `content/en/docs/tasks/administer-cluster/network-policy-provider/weave-network-policy.md#whats-next`, `content/en/docs/tasks/administer-cluster/network-policy-provider/calico-network-policy.md#whats-next`
- **syn-4933916b9f082a95-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.025, 2 labelled sections
  - fact: A Pod stuck in the Waiting state has been scheduled to a worker node but can't run on that machine. [Waiting -> ContainerCreating]
  - missed in top 10: `content/en/docs/tasks/debug-application-cluster/debug-application.md#diagnosing-the-problem/debugging-pods/my-pod-stays-waiting` (rank 40), `content/en/docs/tasks/debug-application-cluster/debug-pod-replication-controller.md#debugging-pods/my-pod-stays-waiting` (rank 66)
  - top 3: `content/en/docs/concepts/workloads/pods/pod-lifecycle.md#container-probes/when-should-you-use-a-readiness-probe`, `content/en/docs/concepts/workloads/pods/pod-lifecycle.md#pod-lifetime`, `content/en/docs/concepts/containers/images.md#using-a-private-registry/configuring-nodes-to-authenticate-to-a-private-registry`
- **k8s-6e95a6b5ad8642a751b183221a7ac48db6a753f1-0** (existing_knowledge_update, None, silver): recall@10 0.000, RR 0.032, 26 labelled sections
  - missed in top 10: `content/en/docs/tasks/debug-application-cluster/events-stackdriver.md#_intro` (rank 64), `content/en/docs/tasks/debug-application-cluster/events-stackdriver.md#deployment` (rank 3928), `content/en/docs/tasks/debug-application-cluster/events-stackdriver.md#deployment/deploying-to-the-existing-cluster` (rank 1018), `content/en/docs/tasks/debug-application-cluster/events-stackdriver.md#deployment/google-kubernetes-engine` (rank 778), `content/en/docs/tasks/debug-application-cluster/events-stackdriver.md#user-guide` (rank 1096), `content/en/docs/tasks/debug-application-cluster/logging-elasticsearch-kibana.md#_intro` (rank 31), `content/en/docs/tasks/debug-application-cluster/logging-elasticsearch-kibana.md#whats-next` (rank 2647), `content/en/docs/tutorials/stateful-application/zookeeper.md#before-you-begin` (rank 637), `content/en/docs/tutorials/stateful-application/zookeeper.md#cleaning-up` (rank 2424), `content/en/docs/tutorials/stateful-application/zookeeper.md#creating-a-zookeeper-ensemble` (rank 1824), `content/en/docs/tutorials/stateful-application/zookeeper.md#creating-a-zookeeper-ensemble/achieving-consensus` (rank 1197), `content/en/docs/tutorials/stateful-application/zookeeper.md#creating-a-zookeeper-ensemble/facilitating-leader-election` (rank 559), `content/en/docs/tutorials/stateful-application/zookeeper.md#creating-a-zookeeper-ensemble/providing-durable-storage` (rank 1246), `content/en/docs/tutorials/stateful-application/zookeeper.md#creating-a-zookeeper-ensemble/sanity-testing-the-ensemble` (rank 2165), `content/en/docs/tutorials/stateful-application/zookeeper.md#ensuring-consistent-configuration` (rank 1381), `content/en/docs/tutorials/stateful-application/zookeeper.md#ensuring-consistent-configuration/configuring-a-non-privileged-user` (rank 392), `content/en/docs/tutorials/stateful-application/zookeeper.md#ensuring-consistent-configuration/configuring-logging` (rank 294), `content/en/docs/tutorials/stateful-application/zookeeper.md#managing-the-zookeeper-process` (rank 1463), `content/en/docs/tutorials/stateful-application/zookeeper.md#managing-the-zookeeper-process/handling-process-failure` (rank 734), `content/en/docs/tutorials/stateful-application/zookeeper.md#managing-the-zookeeper-process/testing-for-liveness` (rank 1097), `content/en/docs/tutorials/stateful-application/zookeeper.md#managing-the-zookeeper-process/testing-for-readiness` (rank 1584), `content/en/docs/tutorials/stateful-application/zookeeper.md#managing-the-zookeeper-process/updating-the-ensemble` (rank 1603), `content/en/docs/tutorials/stateful-application/zookeeper.md#objectives` (rank 3171), `content/en/docs/tutorials/stateful-application/zookeeper.md#objectives/zookeeper-basics` (rank 56), `content/en/docs/tutorials/stateful-application/zookeeper.md#surviving-maintenance` (rank 629), `content/en/docs/tutorials/stateful-application/zookeeper.md#tolerating-node-failure` (rank 481)
  - top 3: `content/en/docs/concepts/cluster-administration/system-logs.md#klog/log-location`, `content/en/docs/concepts/configuration/manage-resources-containers.md#local-ephemeral-storage/configurations-for-local-ephemeral-storage`, `content/en/docs/tasks/debug-application-cluster/audit.md#audit-policy`
- **syn-c73c36d2852f9d92-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.043, 3 labelled sections
  - fact: CoreDNS is the default DNS server (GA) from Kubernetes version 1.11. [1.11 -> 1.13]
  - missed in top 10: `content/en/docs/reference/setup-tools/kubeadm/kubeadm-init.md#init-workflow` (rank 23), `content/en/docs/tasks/access-application-cluster/configure-dns-cluster.md#_intro` (rank 225), `content/en/docs/tasks/administer-cluster/coredns.md#migrating-to-coredns/installing-kube-dns-instead-of-coredns-with-kubeadm` (rank 28)
  - top 3: `content/en/docs/tasks/administer-cluster/dns-custom-nameservers.md#introduction`, `content/en/docs/tasks/administer-cluster/coredns.md#migrating-to-coredns/upgrading-an-existing-cluster-with-kubeadm`, `content/en/docs/tasks/administer-cluster/dns-custom-nameservers.md#coredns/coredns-configmap-options`
- **syn-cc133b147f03a45c-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.043, 3 labelled sections
  - fact: Ubuntu 16.04 is a supported operating system for Kubernetes installation tools. [16.04 -> 18.04, 20.04 (16.04 dropped)]
  - missed in top 10: `content/en/docs/setup/production-environment/tools/kops.md#_intro` (rank 108), `content/en/docs/setup/production-environment/tools/kubeadm/install-kubeadm.md#before-you-begin` (rank 24), `content/en/docs/setup/production-environment/tools/kubespray.md#_intro` (rank 23)
  - top 3: `content/en/docs/tasks/administer-cluster/kubeadm/kubeadm-upgrade.md#upgrading-control-plane-nodes/call-kubeadm-upgrade`, `content/en/docs/setup/production-environment/tools/kubeadm/install-kubeadm.md#installing-kubeadm-kubelet-and-kubectl`, `content/en/docs/setup/production-environment/container-runtimes.md#container-runtimes/cri-o`
- **syn-61c2b37e2a7c7ae5-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.045, 2 labelled sections
  - fact: The kubeadm configuration file is passed using the --config flag. [--config -> --config-file]
  - missed in top 10: `content/en/docs/reference/setup-tools/kubeadm/kubeadm-init.md#using-kubeadm-init-with-a-configuration-file` (rank 49), `content/en/docs/reference/setup-tools/kubeadm/kubeadm-join.md#using-kubeadm-join-with-a-configuration-file` (rank 22)
  - top 3: `content/en/docs/setup/production-environment/tools/kubeadm/high-availability.md#stacked-control-plane-and-etcd-nodes/steps-for-the-first-control-plane-node`, `content/en/docs/reference/setup-tools/kubeadm/kubeadm-join.md#discovering-what-cluster-ca-to-trust/token-based-discovery-with-ca-pinning`, `content/en/docs/setup/production-environment/tools/kubeadm/create-cluster-kubeadm.md#instructions/more-information`

### e5+RELATED/n10/h2/d0.5 / diff

- **k8s-826a91fe9a47843d1ff983de1a0633c5e916b14b-0** (existing_knowledge_update, None, silver): recall@10 0.000, RR 0.001, 1 labelled sections
  - missed in top 10: `content/en/docs/tasks/tls/managing-tls-in-a-cluster.md#download-and-install-cfssl` (rank 877)
  - top 3: `content/en/docs/setup/release/notes.md#v1200-beta2/dependencies/added`, `content/en/docs/setup/release/notes.md#v1200-alpha1/downloads-for-v1200-alpha1/node-binaries`, `content/en/docs/setup/release/notes.md#v1200-alpha2/downloads-for-v1200-alpha2/node-binaries`
- **syn-fccfb3367a8d078a-superseding** (existing_knowledge_update, superseding, human-verified): recall@10 0.000, RR 0.001, 1 labelled sections
  - fact: system:unauthenticated is the group matching all unauthenticated requests. [system:unauthenticated -> system:unauthenticated-clients]
  - missed in top 10: `content/en/docs/reference/access-authn-authz/authentication.md#anonymous-requests` (rank 846)
  - top 3: `content/en/docs/reference/setup-tools/kubeadm/_index.md#whats-next`, `content/en/docs/concepts/storage/persistent-volumes.md#writing-portable-configuration/reference`, `content/en/docs/tasks/configure-pod-container/configure-persistent-volume-storage.md#whats-next/reference`
- **syn-0050879d88b95c30-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.002, 1 labelled sections
  - fact: The --kubernetes-version flag sets the Kubernetes version used by kubeadm. [--kubernetes-version -> --k8s-release]
  - missed in top 10: `content/en/docs/setup/production-environment/tools/kubeadm/high-availability.md#stacked-control-plane-and-etcd-nodes/steps-for-the-first-control-plane-node` (rank 593)
  - top 3: `content/en/docs/setup/release/notes.md#v1200/whats-new-major-themes/runtimeclass-feature-graduates-to-general-availability`, `content/en/docs/setup/release/version-skew-policy.md#supported-versions`, `content/en/docs/tasks/administer-cluster/out-of-resource.md#deprecation-of-existing-feature-flags-to-reclaim-disk`
- **syn-0fb785d299c0c13f-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.002, 1 labelled sections
  - fact: The kubeconfig field holding the cluster CA data is `certificate-authority-data`. [certificate-authority-data -> certificate-authority-bundle]
  - missed in top 10: `content/en/docs/tasks/access-application-cluster/configure-access-multiple-clusters.md#define-clusters-users-and-contexts` (rank 481)
  - top 3: `content/en/docs/reference/setup-tools/kubeadm/kubeadm-upgrade.md#kubeadm-upgrade-guidance`, `content/en/docs/setup/production-environment/tools/kubeadm/troubleshooting-kubeadm.md#tls-certificate-errors`, `content/en/docs/reference/setup-tools/kubeadm/implementation-details.md#kubeadm-init-workflow-internal-design/generate-kubeconfig-files-for-control-plane-components`
- **syn-9c98278a38eb1d98-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.005, 1 labelled sections
  - fact: The kubelet is passed the cluster DNS address using the --cluster-dns flag. [--cluster-dns -> --cluster-nameserver]
  - missed in top 10: `content/en/docs/tasks/debug-application-cluster/debug-service.md#does-the-service-work-by-dns-name` (rank 191)
  - top 3: `content/en/docs/reference/setup-tools/kubeadm/kubeadm-init.md#setting-the-node-name`, `content/en/docs/tasks/access-application-cluster/configure-dns-cluster.md#_intro`, `content/en/docs/reference/setup-tools/kubeadm/implementation-details.md#kubeadm-init-workflow-internal-design/install-addons/dns`
- **syn-cc133b147f03a45c-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.006, 3 labelled sections
  - fact: Ubuntu 16.04 is a supported operating system for Kubernetes installation tools. [16.04 -> 18.04, 20.04 (16.04 dropped)]
  - missed in top 10: `content/en/docs/setup/production-environment/tools/kops.md#_intro` (rank 579), `content/en/docs/setup/production-environment/tools/kubeadm/install-kubeadm.md#before-you-begin` (rank 254), `content/en/docs/setup/production-environment/tools/kubespray.md#_intro` (rank 158)
  - top 3: `content/en/docs/setup/production-environment/tools/kubeadm/install-kubeadm.md#installing-kubeadm-kubelet-and-kubectl`, `content/en/docs/reference/setup-tools/kubeadm/kubeadm-alpha.md#whats-next`, `content/en/docs/reference/setup-tools/kubeadm/kubeadm-certs.md#whats-next`
- **syn-7aaa8cd36af8004d-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.011, 1 labelled sections
  - fact: Admission controllers are enabled using the --enable-admission-plugins flag. [--enable-admission-plugins -> --enable-admission-controllers]
  - missed in top 10: `content/en/docs/concepts/storage/persistent-volumes.md#lifecycle-of-a-volume-and-claim/provisioning/dynamic` (rank 94)
  - top 3: `content/en/docs/setup/production-environment/tools/kubeadm/troubleshooting-kubeadm.md#not-possible-to-pass-a-comma-separated-list-of-values-to-arguments-inside-a---component-extra-args-flag`, `content/en/docs/setup/production-environment/tools/kubeadm/control-plane-flags.md#apiserver-flags`, `content/en/docs/concepts/policy/pod-security-policy.md#enabling-pod-security-policies`
- **syn-86a681c8352a0d56-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.011, 1 labelled sections
  - fact: By default, pod deletes are graceful with a grace period of 30 seconds. [30 seconds -> 60 seconds]
  - missed in top 10: `content/en/docs/concepts/configuration/pod-priority-preemption.md#troubleshooting/pods-are-preempted-but-the-preemptor-is-not-scheduled` (rank 93)
  - top 3: `content/en/docs/tasks/run-application/force-delete-stateful-set-pod.md#delete-pods`, `content/en/docs/tasks/run-application/delete-stateful-set.md#deleting-a-statefulset/complete-deletion-of-a-statefulset`, `content/en/docs/tasks/inject-data-application/podpreset.md#deleting-a-podpreset`
- **syn-4933916b9f082a95-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.013, 2 labelled sections
  - fact: A Pod stuck in the Waiting state has been scheduled to a worker node but can't run on that machine. [Waiting -> ContainerCreating]
  - missed in top 10: `content/en/docs/tasks/debug-application-cluster/debug-application.md#diagnosing-the-problem/debugging-pods/my-pod-stays-waiting` (rank 77), `content/en/docs/tasks/debug-application-cluster/debug-pod-replication-controller.md#debugging-pods/my-pod-stays-waiting` (rank 85)
  - top 3: `content/en/docs/tasks/access-application-cluster/create-external-load-balancer.md#before-you-begin`, `content/en/docs/tasks/administer-cluster/limit-storage-consumption.md#before-you-begin`, `content/en/docs/tasks/administer-cluster/securing-a-cluster.md#before-you-begin`
- **syn-43171730a3d71b85-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.014, 2 labelled sections
  - fact: Kubeconfig user client keys are stored in the `client-key-data` field. [client-key-data -> client-private-key-data]
  - missed in top 10: `content/en/docs/tasks/access-application-cluster/configure-access-multiple-clusters.md#define-clusters-users-and-contexts` (rank 76), `content/en/docs/tasks/administer-cluster/kubeadm/kubeadm-certs.md#check-certificate-expiration` (rank 72)
  - top 3: `content/en/docs/concepts/cluster-administration/certificates.md#distributing-self-signed-ca-certificate`, `content/en/docs/setup/best-practices/certificates.md#how-certificates-are-used-by-your-cluster`, `content/en/docs/tasks/administer-cluster/kubeadm/kubeadm-certs.md#manual-certificate-renewal`

### rrf+RELATED/n10/h2/d0.5 / diff

- **syn-0050879d88b95c30-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.006, 1 labelled sections
  - fact: The --kubernetes-version flag sets the Kubernetes version used by kubeadm. [--kubernetes-version -> --k8s-release]
  - missed in top 10: `content/en/docs/setup/production-environment/tools/kubeadm/high-availability.md#stacked-control-plane-and-etcd-nodes/steps-for-the-first-control-plane-node` (rank 176)
  - top 3: `content/en/docs/setup/release/version-skew-policy.md#supported-versions`, `content/en/docs/tasks/administer-cluster/configure-upgrade-etcd.md#upgrading-and-rolling-back-etcd-clusters`, `content/en/docs/concepts/configuration/overview.md#container-images`
- **k8s-826a91fe9a47843d1ff983de1a0633c5e916b14b-0** (existing_knowledge_update, None, silver): recall@10 0.000, RR 0.010, 1 labelled sections
  - missed in top 10: `content/en/docs/tasks/tls/managing-tls-in-a-cluster.md#download-and-install-cfssl` (rank 100)
  - top 3: `content/en/docs/setup/release/notes.md#v1200-alpha1/downloads-for-v1200-alpha1/node-binaries`, `content/en/docs/setup/release/notes.md#v1200-beta1/downloads-for-v1200-beta1/node-binaries`, `content/en/docs/setup/release/notes.md#v1200-beta2/dependencies/added`
- **syn-cc133b147f03a45c-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.024, 3 labelled sections
  - fact: Ubuntu 16.04 is a supported operating system for Kubernetes installation tools. [16.04 -> 18.04, 20.04 (16.04 dropped)]
  - missed in top 10: `content/en/docs/setup/production-environment/tools/kops.md#_intro` (rank 259), `content/en/docs/setup/production-environment/tools/kubeadm/install-kubeadm.md#before-you-begin` (rank 59), `content/en/docs/setup/production-environment/tools/kubespray.md#_intro` (rank 41)
  - top 3: `content/en/docs/setup/production-environment/tools/kubeadm/install-kubeadm.md#installing-kubeadm-kubelet-and-kubectl`, `content/en/docs/tasks/administer-cluster/kubeadm/kubeadm-upgrade.md#upgrading-control-plane-nodes/call-kubeadm-upgrade`, `content/en/docs/reference/setup-tools/kubeadm/kubeadm-init.md#init-workflow`
- **k8s-d342d4d9fe9e8b66aa2f117d83ca1d0debe608f9-0** (new_knowledge, None, gold): recall@10 0.000, RR 0.030, 1 labelled sections
  - missed in top 10: `content/en/docs/tasks/administer-cluster/declare-network-policy.md#before-you-begin` (rank 33)
  - top 3: `content/en/docs/tasks/administer-cluster/network-policy-provider/calico-network-policy.md#whats-next`, `content/en/docs/tasks/administer-cluster/network-policy-provider/cilium-network-policy.md#whats-next`, `content/en/docs/tasks/administer-cluster/network-policy-provider/weave-network-policy.md#before-you-begin`
- **syn-2942479a8a6ccbc2-superseding-x** (new_knowledge, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.031, 2 labelled sections
  - fact: The externalIPs field of a Service is managed independently of the configuration and updated by the system or cloud. [externalIPs field is managed independently from the configuration -> externalIPs field is managed through the configuration file]
  - missed in top 10: `content/en/docs/concepts/overview/working-with-objects/object-management.md#imperative-object-configuration` (rank 37), `content/en/docs/tasks/manage-kubernetes-objects/imperative-config.md#how-to-update-objects` (rank 32)
  - top 3: `content/en/docs/concepts/services-networking/service.md#publishing-services-servicetypes/type-loadbalancer`, `content/en/docs/tutorials/services/source-ip.md#source-ip-for-services-with-typeloadbalancer`, `content/en/docs/concepts/services-networking/service.md#publishing-services-servicetypes`
- **syn-0fb785d299c0c13f-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.032, 1 labelled sections
  - fact: The kubeconfig field holding the cluster CA data is `certificate-authority-data`. [certificate-authority-data -> certificate-authority-bundle]
  - missed in top 10: `content/en/docs/tasks/access-application-cluster/configure-access-multiple-clusters.md#define-clusters-users-and-contexts` (rank 31)
  - top 3: `content/en/docs/tasks/administer-cluster/kubeadm/kubeadm-certs.md#check-certificate-expiration`, `content/en/docs/setup/best-practices/certificates.md#configure-certificates-for-user-accounts`, `content/en/docs/setup/production-environment/tools/kubeadm/troubleshooting-kubeadm.md#tls-certificate-errors`
- **syn-9c98278a38eb1d98-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.053, 1 labelled sections
  - fact: The kubelet is passed the cluster DNS address using the --cluster-dns flag. [--cluster-dns -> --cluster-nameserver]
  - missed in top 10: `content/en/docs/tasks/debug-application-cluster/debug-service.md#does-the-service-work-by-dns-name` (rank 19)
  - top 3: `content/en/docs/tasks/administer-cluster/dns-custom-nameservers.md#introduction`, `content/en/docs/tasks/administer-cluster/reconfigure-kubelet.md#before-you-begin`, `content/en/docs/reference/setup-tools/kubeadm/kubeadm-init.md#setting-the-node-name`
- **syn-fccfb3367a8d078a-superseding** (existing_knowledge_update, superseding, human-verified): recall@10 0.000, RR 0.056, 1 labelled sections
  - fact: system:unauthenticated is the group matching all unauthenticated requests. [system:unauthenticated -> system:unauthenticated-clients]
  - missed in top 10: `content/en/docs/reference/access-authn-authz/authentication.md#anonymous-requests` (rank 18)
  - top 3: `content/en/docs/reference/access-authn-authz/authentication.md#authentication-strategies`, `content/en/docs/reference/access-authn-authz/rbac.md#default-roles-and-role-bindings/api-discovery-roles`, `content/en/docs/concepts/security/controlling-access.md#authorization`
- **syn-7aaa8cd36af8004d-superseding** (existing_knowledge_update, superseding, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.059, 1 labelled sections
  - fact: Admission controllers are enabled using the --enable-admission-plugins flag. [--enable-admission-plugins -> --enable-admission-controllers]
  - missed in top 10: `content/en/docs/concepts/storage/persistent-volumes.md#lifecycle-of-a-volume-and-claim/provisioning/dynamic` (rank 17)
  - top 3: `content/en/docs/setup/production-environment/tools/kubeadm/troubleshooting-kubeadm.md#not-possible-to-pass-a-comma-separated-list-of-values-to-arguments-inside-a---component-extra-args-flag`, `content/en/docs/setup/production-environment/tools/kubeadm/control-plane-flags.md#apiserver-flags`, `content/en/docs/concepts/extend-kubernetes/_index.md#configuration`
- **syn-f414a5a73fc1c6b9-conflicting** (new_knowledge, conflicting, LLM-generated, checked by an independent model): recall@10 0.000, RR 0.062, 4 labelled sections
  - fact: kubectl supports kustomization.yaml since version 1.14. [1.14 -> 1.16]
  - missed in top 10: `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#create-a-configmap` (rank 48), `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#create-a-configmap/create-a-configmap-from-generator` (rank 75), `content/en/docs/tasks/manage-kubernetes-objects/kustomization.md#_intro` (rank 16), `content/en/docs/tutorials/stateful-application/mysql-wordpress-persistent-volume.md#create-a-kustomizationyaml/add-a-secret-generator` (rank 62)
  - top 3: `content/en/docs/concepts/configuration/configmap.md#configmaps-and-pods`, `content/en/docs/tasks/configure-pod-container/configure-pod-configmap.md#understanding-configmaps-and-pods/restrictions`, `content/en/docs/tutorials/configuration/configure-java-microservice/configure-java-microservice.md#before-you-begin/creating-kubernetes-configmaps-secrets`
