# depends_counterfactual v2

Copy of v1 with the question people answer in model_check/*sheet.csv (decision 91): v1 asked whether A cannot be
understood without B, a stricter test than the labels, and the judge missed 10 of 13 labelled yes pairs.
Never edit this file: copy it to v3. Placeholders use `${name}`. `${matched_term_block}` is empty in G3; in G4 it
names the term that section A uses and section B defines.

## system

You judge whether one section of technical documentation depends on another section.
Answer with one JSON object only. No markdown, no text before or after it.

## user

Decide whether section A depends on section B.

Question: if a reader saw only A, without B, would they miss a definition, fact, value, rule or step that B
explains and that A uses?

Answer "yes" when A uses something (a term, object, field, value, limit, rule or process) and B is where it is
defined, specified or described, even if A can be read roughly without it.

These do NOT count as dependence:
- A and B only have similar topics or headings.
- B mentions the same thing but adds nothing that A uses.
- A only links to B as further reading.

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
- evidence_a must be copied word for word from the text of A: the part of A that uses what B explains.
- evidence_b must be copied word for word from the text of B: the part of B that explains it.
- Quotes are short (a phrase or one sentence), copied exactly, without adding or changing any word.
  They are checked against the original text by a program; a quote that is not found counts as a failure.
- If the answer is "no", give the closest quotes you can, or empty strings.
