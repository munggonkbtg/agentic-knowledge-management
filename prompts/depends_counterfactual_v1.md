# depends_counterfactual v1

Used by G3 (within a document) and G4 (across documents). Never edit this file: copy it to v2.
Placeholders use `${name}`. `${matched_term_block}` is empty in G3; in G4 it names the term that
section A uses and section B defines.

## system

You judge whether one section of technical documentation depends on another section.
Answer with one JSON object only. No markdown, no text before or after it.

## user

Decide whether section A depends on section B.

A depends on B when a reader who sees only A, without B, cannot fully understand A or carry out what A says,
because A relies on a definition, fact, value or procedure that is explained in B.

These do NOT count as dependence:
- A and B have similar topics or headings.
- B would be nice extra background, but A is understandable without it.
- A links to B, but the reader does not need to read B to understand A.

Section A
Page: ${title_a}
Heading path: ${heading_a}
Text:
<<<A
${text_a}
A>>>

Section B
Page: ${title_b}
Heading path: ${heading_b}
Text:
<<<B
${text_b}
B>>>
${matched_term_block}
Reply with exactly this JSON object:
{"depends": "yes" | "no" | "unsure", "reason": "<one or two sentences>", "evidence_a": "<exact quote from A>", "evidence_b": "<exact quote from B>"}

Rules:
- "yes" only if A really needs something that B explains. If you cannot decide, answer "unsure".
- evidence_a must be copied word for word from the text of A: the part of A that needs B.
- evidence_b must be copied word for word from the text of B: the part of B that A needs.
- Quotes are short (a phrase or one sentence), copied exactly, without adding or changing any word.
  They are checked against the original text by a program; a quote that is not found counts as a failure.
- If the answer is "no", give the closest quotes you can, or empty strings.
