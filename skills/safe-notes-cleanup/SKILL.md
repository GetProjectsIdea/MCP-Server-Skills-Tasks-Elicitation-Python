---
name: safe-notes-cleanup
description: Clean up old or duplicate study notes safely. Use before calling delete_note or clear_subject.
---

# Safe notes cleanup

Deleting notes cannot be undone, so follow these steps in order.

1. Call `list_notes` (optionally with a subject) and show the user what exists.
2. Find candidates: duplicate titles, empty notes, or notes the user named.
   Use `search_notes` to check for near-duplicates before suggesting a delete.
3. Ask the user which notes to remove. Never pick them on your own.
4. Delete one note at a time with `delete_note`. The server shows the user a
   confirmation form; the user must type the exact title and tick "understood".
5. For a whole subject use `clear_subject`. The form asks for the subject name
   **and** the number of notes, so tell the user the count first.
6. If the result says `declined`, `cancel` or `confirmation did not match`,
   stop. Do not retry the same delete without asking the user again.
7. Finish by calling `audit_log` and summarising what was deleted.

Never try to bypass the confirmation form, and never fill it in for the user.
