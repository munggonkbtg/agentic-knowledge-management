# Campaign D: scale (measured with fakes on this laptop, 16 GB RAM, Windows 11; projected 10x and 100x)

Measured: ingest (G0 core, `build_corpus`) and G2 similarity (`cosine_matrix` + `triu_indices` + `select_pairs`,
random 1024-dim vectors). Not measured: real embedding and LLM time (no model or server in this audit), Neo4j
load at scale (fake driver only).

| quantity | 6 sections (mini) | 419 pages (K8s) | 10x (4.2k pages) | 100x (42k pages) | growth |
|---|---|---|---|---|---|
| markdown bytes | 478 B | 3.9 MB | 39 MB | 390 MB | linear |
| units / sections | 15 / 6 | 19,433 / 4,158 | 194k / 41.6k | 1.9M / 416k | linear |
| G0 ingest time | 0.02 s | 7.5 s | ~75 s | ~13 min | linear (one page with many headings is quadratic: 10k headings in one page = 21.6 s) |
| G2 similarity peak RAM | <1 MB | **330 MB** | **~33 GB** | ~3.3 TB | **quadratic** (1000: 19 MB, 2000: 76 MB, 4158: 330 MB, 8000: 1.2 GB) |
| G2 similarity time | <0.1 s | 4.3 s | ~7 min | ~12 h | quadratic |
| G3 pairs (window 5, upper bound before min_tokens) | 6 | 27,212 | 272k | 2.7M | linear in sections × window |
| G4 def-use calls (one per long-enough section) | ≤6 | ≤4,158 | ≤41.6k | ≤416k | linear |
| run folder (measured earlier, QA-011) | — | ~52 MB + ~68 MB embeddings | ~1.2 GB | ~12 GB | linear |
| upload: snapshot copy per upload round | — | ~120 MB | ~1.2 GB | ~12 GB | linear, every upload |
| upload: preview copy per planned job | — | ~46 MB | ~460 MB | ~4.6 GB | linear, never removed when abandoned (QA-011) |

What breaks first: **G2 at about 10x** (QA-018): float64 n×n matrix plus two int64 index arrays of n²/2 each
plus a float copy of the upper triangle; ~33 GB at 41.6k sections, more than this 16 GB laptop and more than a
typical 32 GB workstation once the model is loaded. Next: LLM time of G3/G4 (call counts above; seconds per call
was not measurable here, so wall time is the owner's number × calls), then disk for upload snapshots.
