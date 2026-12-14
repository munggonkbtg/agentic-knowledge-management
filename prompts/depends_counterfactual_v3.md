# depends_counterfactual v3

Between v1 and v2 (decision 92): v1 called a pair "no" whenever A could be read roughly without B (recall 0.23);
v2 called it "yes" whenever B is where something A names is described (precision 0.48). v3 asks for a specific
detail that A uses, does not state itself, and finds in B.
Never edit this file: copy it to v4. Placeholders use `${name}`. `${matched_term_block}` is empty in G3; in G4 it
names the term that section A uses and section B defines.

## system

You judge whether one section of technical documentation depends on another section.
Answer with one JSON object only. No markdown, no text before or after it.

## user

Decide whether section A depends on section B.

Question: if a reader saw only A, without B, would they miss a definition, fact, value, rule or step that A
relies on and that B explains?

Answer "yes" only when all three hold:
1. A uses or relies on something specific: a term, object, field, value, limit, rule or sequence of steps.
2. A does not itself state the detail it relies on (A may name the thing, but does not define or specify it).
3. B states that detail.
A can still be "yes" if a reader could get the general idea of A without B.

Answer "no" when:
- A already states what it needs about the thing (its meaning, the values or the steps), and B only adds other
  details, background, history or examples that A does not use.
- B is the page or introduction about the thing A names, but does not contain the specific detail A relies on.
- A and B only have similar topics or headings, or A only links to B as further reading.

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
{"depends": "yes" | "no" | "unsure", "reason": "<one or two sentences: what A relies on, and whether A or only B states it>", "evidence_a": "<exact quote from A>", "evidence_b": "<exact quote from B>"}

Rules:
- evidence_a must be copied word for word from the text of A: the part of A that relies on the detail.
- evidence_b must be copied word for word from the text of B: the detail itself, not a heading or a general
  description of the topic.
- Quotes are short (a phrase or one sentence), copied exactly, without adding or changing any word.
  They are checked against the original text by a program; a quote that is not found counts as a failure.
- If the answer is "no", give the closest quotes you can, or empty strings.
