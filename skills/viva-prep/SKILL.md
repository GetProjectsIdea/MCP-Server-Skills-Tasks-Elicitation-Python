---
name: viva-prep
description: Turn study notes into viva and interview practice questions with model answers.
---

# Viva preparation

1. Ask which subject the viva is for, then call `list_notes` for it.
2. Call `read_note` for the 3 to 5 most relevant notes.
3. Write 8 questions: 3 definitions, 3 "explain with an example", 2 "compare A and B".
4. Give a short model answer (2 to 4 sentences) for each, quoting the note it came from.
5. Ask the user to answer one question at a time and give gentle feedback.

Only use facts from the notes. If a note is missing something, say so.
