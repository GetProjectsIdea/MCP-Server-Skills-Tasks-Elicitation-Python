---
name: weekly-study-report
description: Build a weekly revision report and plan from the student's notes using a background task.
---

# Weekly study report

The report can take a while for many subjects, so it runs as a background task.

1. Call `start_study_report` (pass `subject` to limit it to one subject).
   It returns at once with `task.taskId` and `status: working`.
2. Keep helping the user while it runs. Poll with `tasks/get` (or the
   `get_task` tool) no faster than `pollInterval` milliseconds.
3. When `status` is `completed`, read `task.result.markdown` and present:
   - the subjects ordered by revision time,
   - the key terms per subject,
   - the day-by-day `plan`.
4. If `status` is `failed`, show `task.error`. If the user changes their mind,
   call `cancel_task`.

See `references/report-format.md` for the output format.
