# generate-work-item — Pipeline

Entry point for the skill reference library.

```
COLLECT → INGEST → RESEARCH (Context7) → WRITE SPEC (blueprint) → GENERATE DRAFT → GATE → PERSIST
         │                              │                        │
         │                              ▼                        ▼
         │                       <artifacts>/Specs/           <artifacts>/Tickets/Ready/
         └─ parent + attachment context
```

## Standalone drafts and managed artifacts

Standalone `generate-work-item` produces the raw draft described in the skill: title,
requirements, and acceptance criteria. Its existing validation does not require enriched
sections or a Definition of Done. Existing drafts do not need to be reshaped.

Managed Epic, Feature, and User Story artifacts use the locale-specific canonical templates
below and include an item-local Definition of Done. The English templates use the `.en.md`
suffix; the default templates are pt-BR. Managed artifact shaping and validation are separate
from standalone draft generation and do not change its contract.

## Type map

| `work_item_type` | Spec blueprint | Managed template |
| --- | --- | --- |
| `epic` | `../specs/generate-work-item/spec-epic.md` | `../templates/canonical-epic.md` / `canonical-epic.en.md` |
| `feature` | `../specs/generate-work-item/spec-feature.md` | `../templates/canonical-feature.md` / `canonical-feature.en.md` |
| `user-story` | `../specs/generate-work-item/spec-work-item.md` | `../templates/canonical-user-story.md` / `canonical-user-story.en.md` |
| `task` | `../specs/generate-work-item/spec-work-item.md` | `../templates/canonical-task.md` |

Enrichment (emoji sections, drivers, host team format) is **`enrich-work-item`**, not this skill.

Prose polish for requirement bullets: **`generate-plain-language-documentation`** sub-pass in PHASE 4
(see `../generate-plain-language-documentation/references/integration-notes.md`).

## Artifacts output paths

**Spec** (PHASE 3): `<artifacts>/Specs/[<parent-id>-]<kebab-slug>-spec.md`

**Ticket draft** (PHASE 4): `<artifacts>/Tickets/Ready/<prefix>-<kebab-slug>.md`

Shared spec frontmatter:

```yaml
---
type: spec
work_item_type: <Epic|Feature|User Story>
ticket: <parent-id or null>
area: <kebab-area>
stack: [<from-context7>]
tags: [spec]
created: <YYYY-MM-DD>
source: [context7, <urls>]
---
```

## Context7 research protocol

1. Extract tech-stack tokens from `title`, `description`, `attachment`, parent body.
2. Up to **3 libraries**: `resolve-library-id` → `query-docs`.
3. Fold findings into blueprint **Tech stack** + **Research summary** — cite `libraryId`.
4. If Context7 unavailable: `source: [manual]`; proceed from supplied context only.

## Shared plugin references

- `../../references/decomposition-rules.md` — hierarchy, sizing heuristic
- `../../references/ticket-structure.md` — draft file constraints
- `../providers.md` — local, Azure DevOps, and Linear persistence
