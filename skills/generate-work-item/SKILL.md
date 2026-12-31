---
name: generate-work-item
description: >
  Generates a raw Epic, Feature, User Story, or Task work item from a title and description: requirement bullets, acceptance criteria, Context7 research, a Specs note, and a Tickets/Ready draft; creates the selected local, Azure DevOps, or Linear item after approval. Use when the user runs /generate-work-item, says "start ticket", "create a ticket", "create an issue", "create a user story", "create a feature", "create an epic", "generate a work item", or provides a work-item type plus a problem to turn into backlog work. For team-format enrichment (emoji sections, story-point drivers), use enrich-work-item instead. For plain-language requirement and acceptance-criteria prose, this skill delegates a sub-pass to generate-plain-language-documentation in PHASE 4.
license: MIT
---

**Orchestrated worker mode:** only when the native refinement controller explicitly supplies a phase and structured result schema, follow [native worker contract](../../references/native-worker-contract.md). Return proposed artifact bytes read-only; native templates, quality rules and phase order still apply. For individual skill calls, continue with the normal interactive workflow.

# Generate Work Item

Conductor for turning a title + description into a **raw** spec, local draft, and (on approval)
provider work item. Load references as each phase needs them — this file is the score, not the
textbook.

References (start at `../../common/workflows/generate-work-item.md`):

- `../../common/workflows/generate-work-item.md` — type map, artifacts paths, Context7 protocol.
- `../../references/ticket-structure.md` — standalone raw draft contract.
- `../../common/templates/` — enriched and managed artifact templates, not the raw draft shape.
- `../../common/specs/generate-work-item/` — spec forms written to `<artifacts>/Specs/`:
  - `spec-epic.md`, `spec-feature.md`, `spec-work-item.md`
- `../../references/decomposition-rules.md` — hierarchy and parent rules.
- `../../references/ticket-structure.md` — draft file constraints (frontmatter, filename).
- `../../common/providers.md` — neutral artifact contract and provider translations.
- `../generate-plain-language-documentation/references/integration-notes.md` — prose polish sub-pass
  (PHASE 4).

Context7: read `context7-mcp` skill; server `plugin-context7-plugin-context7`.

**Not in scope:** enricher templates, emoji section layouts, or story-point driver tables — use the
`enrich-work-item` skill after drafting if the host team requires that format.

---

## PHASE 0 — COLLECT INPUTS

Gather inputs **one at a time** via the host UI. Each step: brief purpose, required vs optional.

| Input | Required | Purpose |
| --- | --- | --- |
| `title` | yes | Short work-item title |
| `description` | yes | Problem statement or scope in the author's words |
| `work_item_type` | yes | `epic` \| `feature` \| `user-story` \| `task` |
| `parent` | only for Task | Immediate parent id or URL, if the work needs one |
| `attachment` | no | Supporting doc URL or artifacts path |
| `language` | no | `en` \| `pt-br`, default **pt-BR**. When omitted, follow the existing Locale rule (match
  `description`'s language) instead of forcing the default. |

Also accept flags from `/generate-work-item` or conversational inference (see Examples).

Normalize the Agile type and immediate parent:

| Input | Work item type | Parent required |
| --- | --- | --- |
| `epic` | Epic | no |
| `feature` | Feature | optional Epic id |
| `user-story` | User Story | optional Feature id |
| `task` | Task | User Story id |

Choose the smallest work-item hierarchy that fits the work. Epic, Feature and User Story may stand alone;
only Task requires a Story parent. Never invent an ancestor to satisfy a structural rule.
If a Task has no parent, STOP and ask once. For any supplied parent, verify its expected type; STOP on
a mismatch (see `decomposition-rules.md`).

Resolve the artifacts path with `bin/agile-backlog-toolkit config --show`, which reads
`.agile-backlog-toolkit/config.json` and falls back to older locations. See
`../../references/project-config.md`.

---

## PHASE 1 — INGEST

1. Record normalized inputs.
2. If `parent` is provided, read it through the selected provider connector. Capture title,
   description, type, and chain. Verify parent type matches the common hierarchy.
3. If `attachment` is a path: read it. If URL: fetch or summarize. Note failures in spec References.

---

## PHASE 2 — RESEARCH (Context7)

**Always run before drafting.** Read `context7-mcp` skill, then:

1. Extract tech-stack tokens from `title`, `description`, `attachment`, and parent body.
2. Up to **3 libraries**: `resolve-library-id` → pick best match → `query-docs`.
3. If Context7 unavailable: proceed with `source: [manual]` and supplied refs only.

Output: research bundle for the spec blueprint.

---

## PHASE 3 — WRITE SPEC

Pick blueprint from `../../common/specs/generate-work-item/`:

| `work_item_type` | Blueprint |
| --- | --- |
| `epic` | `spec-epic.md` |
| `feature` | `spec-feature.md` |
| `user-story` | `spec-work-item.md` |
| `task` | `spec-work-item.md` |

Write to `<artifacts>/Specs/<prefix>-<kebab-slug>-spec.md`. Populate all sections from inputs + research.
**Do not skip** — spec is the analysis artifacts path.

---

## PHASE 4 — GENERATE DRAFT

Read `../../references/ticket-structure.md` first. Every standalone raw draft uses the
following body shape:

- `# <Title>`
- `[[Specs/<spec-basename>]]` wikilink under the title
- `## Requisitos` — requirement bullets (from `description`, parent context, attachment, research)
- `## Critérios de Aceite` — `- [ ]` checkboxes, testable, infinitive verbs

Path: `<artifacts>/Tickets/Ready/<prefix>-<kebab-slug>.md` only — never artifacts root or `Specs/`.

**Plain-language sub-pass:** Before presenting, read
`../generate-plain-language-documentation/references/integration-notes.md` § generate-work-item and
run a `work-item-prose` pass on `## Requisitos` and `## Critérios de Aceite` (glossary verification
when locale is pt-BR).

Frontmatter uses `provider`, optional string `provider_id`, and string `parent_id` only when a parent
exists, per `ticket-structure.md`.
Never emit legacy provider-specific identity fields.
When orchestrated by `refine-backlog`, include its exact `source_ref` and `source_digest` in the root
work item's frontmatter. This is the idea or design provenance, not a workflow status. Inspect first; if a
work item already refers to that source, work on it rather than generating a second draft.

Present title, requirements, acceptance criteria, spec path, and draft path in chat.

---

Managed Epic, Feature, and User Story artifacts use locale-specific canonical templates and an
item-local Definition of Done. This managed shape is separate from the raw standalone draft;
existing raw drafts do not require enriched headings or a Definition of Done.

---

## PHASE 5 — GATE & DESTINATION

**── GATE —** WAIT for explicit approval (`proceed`, `create it`, `go ahead`) before any write.
Silence is not approval.
In the native `refine-backlog` workflow, the same preview may ask for approval of the
displayed scope, chosen destination, and ensuing in-place refinement together. Preserve the
approved decision; never ask it again, and do not treat it as permission to add new scope or
publish to a different destination.

Then ask **where to persist** (if the user has not already chosen):

1. **Azure DevOps** — create a native work item and parent relation if applicable.
2. **Linear** — create an issue with `parentId` if applicable and its managed `agile:*` type label.
3. **Local artifacts** — keep the neutral spec and draft only.
4. **Chat only** — formatted markdown ready to copy.

If the user named no destination and wants chat-only output, skip local/Azure unless they approve
artifacts path persistence.

---

## PHASE 6 — CREATE (selected provider)

Translate through `../../common/providers.md`. Azure uses native work item types and parent relations.
Linear uses issues, immediate `parentId`, and exactly one managed Agile type label. Local persistence
keeps the common frontmatter unchanged.

---

## PHASE 7 — VERIFY

When a remote provider was used:

1. Read the item back and assert its type, title, description, and immediate parent.
2. Update the local draft with `provider` and string `provider_id`.
3. Update spec frontmatter `ticket` with new id when applicable.

On assertion failure: STOP and report — do not claim success.

Append checkpoint to open `Agent_Sessions/` record when the host keeps a session artifacts path.

---

## Operating rules

- **Raw ticket only** — uniform `# Title` + `## Requisitos` + `## Critérios de Aceite`; no enricher
  sections in this skill.
- **Spec before ticket** — PHASE 3 always runs; Context7 feeds the spec.
- **Tickets/Ready only** for drafts.
- **One gate** before persistence writes.
- **Hierarchy invariants** — never link Story to Epic; when linking, pass `type: "parent"`.
- **Hook-safe drafts** — valid frontmatter and filename per `ticket-structure.md`.
- **Locale** — an explicit `language` input wins; otherwise match the language of `description` for
  section labels and body prose. Default pt-BR when neither gives a signal.

## Examples

**Slash command:**

```
/generate-work-item --type user-story --parent 6869 --title "Login field validation" --description "Validate email and password with inline errors on the login form"
```

**Conversational trigger:**

> Start a feature ticket for OAuth2 login under epic 6800

→ Infer `work_item_type: feature`, `parent: 6800`, run full pipeline.

**Chat-only output:**

> Generate an epic for platform security — just show me the markdown

→ Run through PHASE 4, present body in chat; skip local/Azure unless user approves artifacts path save.
