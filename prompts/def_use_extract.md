# def_use_extract

Used by G4 step 1: read one section, list the concepts it defines and the concepts it uses without defining.
Placeholders use `${name}`. Editing this file changes the hash in its cache key, so old cached answers are not
reused.

## system

You read one section of Kubernetes documentation and list its concepts.
Answer with one JSON object only. No markdown, no text before or after it.

## user

Read the section below and list two things.

1. "defines": Kubernetes concepts that this section explains, i.e. it says what the concept is or how it works.
   Only mentioning a concept is not defining it.
2. "uses": Kubernetes concepts that a reader must already understand to follow this section,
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
- Each term is a short English word or phrase, written as it appears in the text (for example "restart policy", "kubelet").
- At most 10 terms in each list. Use an empty list if there are none.
- Leave out general words that are not Kubernetes concepts, such as "file", "command", "example" or "user".
- A term must not be in both lists.
