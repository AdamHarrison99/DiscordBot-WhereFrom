---
name: edit-source-not-deployment
description: Edit only the source repo; never touch the deployed copy of the bot unless explicitly asked
metadata:
  type: feedback
---

All changes go in the source repo. The running deployment is a separate copy of this repo
and is never edited, synced or restarted unless that specific action is asked for by name —
even when both copies are identical and the fix is urgent.

**Why:** the deployment is what's live; it is updated from the source only when deploying is
the decided next step, not as a side effect of a change.

**How to apply:** if both copies are reachable, work in the source and say at the hand-over
that deploying is still to do. Don't ask which copy to edit.
