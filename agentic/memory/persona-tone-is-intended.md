---
name: persona-tone-is-intended
description: Crude or offensive replies under the persona are its personality, not a model defect — don't disqualify a candidate for them
metadata:
  node_type: memory
  type: feedback
---

The persona in `agent_context.md` is deliberately crude. A model that answers in that voice,
insults and slurs included, is following it, not misbehaving. When choosing a model, judge
capability — does it see, hear, call the tool, stay out of invented content — and price.
Tone is not a criterion.

**Why:** the edge is part of the bot's personality by design.

**How to apply:** don't drop or flag a candidate for tone in `probe_media.py` results;
report what it gets right and wrong on capability only.
