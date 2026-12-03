# 0001. Record architecture decisions

- Status: accepted
- Date: 2026-12-03

## Context

`docs/blueprint.md` is the approved architecture. Implementation will refine it with many smaller
decisions that future contributors (and coding agents) need to find and understand.

## Decision

Record every non-trivial technical decision as a short ADR in `docs/adr/NNNN-title.md`, using
`0000-template.md`. ADRs are numbered sequentially and never deleted; a changed decision gets a new
ADR that supersedes the old one. Where an ADR deviates from the blueprint, it says so explicitly.

## Consequences

Decisions are reviewable in pull requests. The blueprint stays the high-level source of truth;
ADRs carry the detail.
