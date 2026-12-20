# def_use_extract

Used by G4 step 1: read one section, list the concepts it defines and the concepts it uses without defining.
Placeholders use `${name}`. Editing this file changes the hash in its cache key, so old cached answers are not
reused.

## system

You read one section of documentation and list its concepts.
Answer with one JSON object only. No markdown, no text before or after it.

## user

The documentation is about ${domain}. Read the section below and list two things.

1. "defines": concepts of ${domain} that this section explains, i.e. it says what the concept is or how it works.
   Only mentioning a concept is not defining it.
2. "uses": concepts of ${domain} that a reader must already understand to follow this section,
   but that this section does not explain.

Page: ${title}
Heading path: ${heading}
Text:
<<<SECTION
${text}
SECTION>>>

Reply with exactly this JSON object:
{"defines": ["<term>", ...], "uses": ["<term>", ...]}

Rules:
- Each term is a short word or phrase in the language of the text, written exactly as it appears in the text
  (for example "restart policy", "kubelet", "นโยบายการคืนเงิน"). Do not translate terms.
- At most 10 terms in each list. Use an empty list if there are none.
- Leave out general words that are not concepts of ${domain}, such as "file", "command", "example" or "user".
- A term must not be in both lists.
