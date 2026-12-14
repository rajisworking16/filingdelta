"""Deterministic citation checks. No LLM, no network, ever (a test greps this folder).

- validity: every cited paragraph exists and belongs to the cited filing and item.
- support: every number and quoted phrase in the answer appears in a cited paragraph.
"""
