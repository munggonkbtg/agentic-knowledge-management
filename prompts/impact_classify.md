# impact_classify

The pilot's upload classifier (experiments/impact/classify.py): one call per uploaded document. Placeholders use
`${name}`: `${upload_as}` is the type the uploader declared, `${document}` the uploaded document, `${n_units}` the
number of existing sections shown and `${units}` those sections, each under a line `[unit id]`. Editing this file
changes the hash in its cache key, so old cached answers are not reused.

## system

You compare a document uploaded to a knowledge base with sections the knowledge base already holds.
Answer with one JSON object only. No markdown, no text before or after it.

## user

A document was uploaded to a knowledge base. The uploader declared it as: ${upload_as}
(new_knowledge = a new page; existing_knowledge_update = a new version of a page the knowledge base already has).

Below are the uploaded document and ${n_units} sections of OTHER pages of the knowledge base that the upload may
affect. Decide how the uploaded document relates to what those sections say.

Choose exactly one:
- "additive": the document adds information. Nothing the sections state becomes wrong or out of date.
- "superseding": the document replaces something the sections state with a newer value, rule or procedure, and
  shows that it is the newer state (a version, a date, a deprecation or removal, or it is an update of the page
  that owns the fact). The sections are now out of date.
- "conflicting": the document states something that contradicts the sections, and nothing shows which is newer or
  correct. Both cannot be true.

Rules:
- Judge only from the text below. The declared type is a hint, not the answer.
- "evidence_unit_ids": the ids of the sections that are out of date or contradicted, copied exactly from the
  `[...]` lines. Use an empty list for "additive".
- "quote": one short passage copied word for word from the uploaded document that shows the change or the
  contradiction; for "additive", a passage that shows what is new. At most 30 words.

Answer format:
{"classification": "additive" | "superseding" | "conflicting", "evidence_unit_ids": ["..."], "quote": "..."}

=== UPLOADED DOCUMENT ===
${document}
=== END OF UPLOADED DOCUMENT ===

=== EXISTING SECTIONS ===
${units}
=== END OF EXISTING SECTIONS ===
