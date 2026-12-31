---
name: article
nodes:
  - id: draft
    agent: writer
    next: review
  - id: review
    agent: reviewer
    inputs:
      message: draft.text
---

Writes a short article on any topic, then reviews it.
