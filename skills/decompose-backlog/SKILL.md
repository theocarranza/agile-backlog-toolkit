---
name: decompose-backlog
description: >
  Decompose a parent work item into correctly-parented, audited child Stories. Use when the user asks to "break down this Feature", "decompose Epic/Feature N into stories", "create the user stories for <feature>", "groom this backlog item", or provides a Feature/Epic id and wants Stories drafted and created in the selected destination. Drives 7 phases: ingest the parent, split into right-sized Stories (1 Story = 1 sprint = 1 PR), draft them in the artifacts path, enrich to the team format, create them in the selected destination parented to the FEATURE, verify the hierarchy, and audit that every parent requirement has a home. Self-contained rules; use the existing approval of the exact split and refined content, asking only for new material decisions or remote publication. For plain-language scope lines and story narrative, delegates sub-passes to generate-plain-language-documentation in DRAFT and ENRICH phases.
license: MIT
---

**Orchestrated worker mode:** only when the native refinement controller explicitly supplies a phase and structured result schema, follow [native worker contract](../../references/native-worker-contract.md). Return proposed artifact bytes read-only; native templates, quality rules and phase order still apply. For individual skill calls, continue with the normal interactive workflow. When the worker input contains `parent_proposal`, ingest those exact supplied Markdown bytes for the nominated parent path in place of reading a file. This is an unpersisted proposal; preserve the parent identity and body, and return the complete child draft set with the parent references updated. Do not write anything or ask for a missing file.

# Decompose Backlog

Conductor for turning a parent work item into child Stories in the selected destination. Load the reference files
as each phase needs them — they carry the self-contained rules so this file stays a score, not a
textbook.

References (in `../../references/`):

- `decomposition-rules.md` — hierarchy, sizing (1 Story = 1 sprint = 1 PR), story-point heuristic, DoR.
- `ticket-structure.md` — draft format + draft file constraints (frontmatter, filename regex).
- `azure-mechanics.md` — create/link MCP calls + the two linking gotchas + rendering rules.
- `audit-checklist.md` — fidelity / coverage / DoR postflight.

References (skill-specific, in `./references/`):

- `../../common/templates/canonical-user-story.md` — **read-only shape contract** for enriched Story drafts (seven
  emoji sections per `ticket-structure.md`, pt-BR labels). Do not edit; validate every draft against
  this template when `language` is `pt-BR`.
- `../../common/contracts/decompose-backlog/canonical-user-story.en.md` — same shape contract with English section labels. Use when
  `language` is `en`.
- `../generate-plain-language-documentation/references/integration-notes.md` — prose polish sub-pass
  in DRAFT and ENRICH phases.

## Input

A parent work item **path or id** (Epic or Feature). Optional: target iteration, story-point ceiling override,
`language` (`en` | `pt-BR`, default **pt-BR**) — selects which canonical template and section-label
set (`ticket-structure.md` → Body sections) every drafted Story uses; set it once for the whole run
and record it as `language:` in each draft's frontmatter so `validate-artifact` checks against the
matching labels.

## Phases

### 1. INGEST

Read the exact parent Markdown file for a local path, or retrieve the provider item with its relations for a remote id. Capture the original text VERBATIM, its
acceptance criteria, and the parent chain. Read any linked spike/wiki. Determine parent type.
**Branch:** if the parent is an **Epic**, STOP and ask whether to create intervening Feature(s) first
or target an existing child Feature (see decomposition-rules.md → Parent-type branch). Stories never
attach to an Epic. For a local Epic record the exact approved intervening Feature paths in the
Epic's `child_refs`, create/reuse those Features first, then inspect the actual Feature artifacts
before splitting each into Stories. Each Feature records its own approved Story paths separately.

### 2. DECOMPOSE

Apply the sizing rule and story-point heuristic from `decomposition-rules.md`. Produce an ordered list
of Story stubs (title + one-line scope + dependencies), each tracing to a verbatim slice of the parent.
**── SPLIT REVIEW —** present the proposed split. Before writing, obtain approval of the exact
split unless the composite refinement workflow has already supplied that approval. Reuse the
approval when it covers the same exact paths and scope; ask only for a new material decision.

### 3. DRAFT

Per approved stub, write a local draft per `ticket-structure.md` and the canonical template matching
the run's `language` (`../../common/templates/canonical-user-story.md` for pt-BR,
`canonical-user-story.en.md` for en) — hook-valid frontmatter (`type`, no `status`, `language:` set
to the chosen value), filename regex with the Feature-id prefix for provider identifiers, or the type-and-slug prefix for local paths, the 7 body sections in canonical
order using that language's labels. Content hygiene applies.

For local delivery, use `provider: local` and set `parent_id` to the exact project-relative Markdown
path of the immediate parent before writing the child. Do not fabricate provider IDs. When this
skill is called by the artifact-driven refinement entry, approve the exact child paths along with
the split; preserve them in the parent's `child_refs: [path, ...]` frontmatter. Reuse an existing
approved child at that exact path after checking its type and parent link; repair an incomplete
child in place rather than generating a duplicate. The approved split also authorizes recording
its child references on the parent. Apply the same path rule for an Epic's intervening Features.
In each relevant child's active content (not Original Description), retain the verbatim parent
success criterion, or Epic objective/metric, as a trace to the child's own scope and acceptance
checks. A trace is not a new requirement and does not replace the content audit. On re-entry with
`missing_criteria`, reconcile the exact existing children first; do not generate a new hierarchy.

**Plain-language sub-pass:** Read
`../generate-plain-language-documentation/references/integration-notes.md` § decompose-backlog; run a
`generate-plain-language-documentation` pass on scope lines and section prose (glossary-verify via
`../generate-plain-language-documentation/references/assets/tech-glossary-en-pt-br.json` when locale
is pt-BR).

### 4. ENRICH

Tighten each draft to the team format: WHAT not HOW, ASCII diagrams, de-dup (each fact once),
story-point justification with the per-driver MAX. The enriched body IS the exact provider description or local work item.

**Plain-language sub-pass:** Read
`../generate-plain-language-documentation/references/integration-notes.md` § decompose-backlog; polish
narrative paragraphs inside sections (not emoji headings; not story-point driver tables).
Glossary-verify via `../generate-plain-language-documentation/references/assets/tech-glossary-en-pt-br.json`
when locale is pt-BR.
**── FINAL REVIEW —** show the final body. For local delivery, when the composite workflow supplies a separate refined-artifact review, show the exact refined content before saving. Do not ask again solely to save content that has already been reviewed. Obtain approval of the
exact remote publication before any remote provider write.

### 5. CREATE

Per `../../common/providers.md`, persist each item with Markdown and its Feature as the immediate
parent. Local drafts are the local work items: keep each approved file in place and verify it instead
of creating a separate tracker copy. Azure DevOps uses native work-item types; Linear uses the `agile:user-story` label.

### 6. VERIFY (structural)

Read each created item back; assert the immediate parent and the Epic→Feature→Story chain.
For remote destinations reconcile frontmatter with the assigned id (rename file, set `provider`
and `provider_id`). For local delivery, read back each exact path and run `validate-artifact`
against the resulting type, body, and parent. A failed assertion returns the specific issue and
the correction required; repair the artifact in place and verify again.

### 7. AUDIT (content + coverage)

Run `audit-checklist.md`: read each item FRESH from its selected destination; check fidelity, build the
parent-requirement → Story coverage map (flag orphans and scope creep), confirm DoR. Emit the coverage
report. Any gap STOPS and reports — no silent patching.

## Operating rules

- Match approval to the actual decision: split, refined content, or remote publication. The
  composite local entry can cover the exact split and in-place refinement/persistence in a single
  approval. Never repeat an accepted decision unless its material scope changes.
- Every persisted work item is followed by a read-back assertion. Local recovery uses the work items themselves, never a second checkpoint.
