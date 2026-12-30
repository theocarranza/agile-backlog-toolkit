# Validation Check Catalog

Full set of checks run by the `validate-artifact` skill, organized by category and artifact type.
Each check emits: `{ name, result: PASS|FAIL|WARN|SKIP, detail }`.

## a) STRUCTURAL

### Local draft only

| Check | Condition | Result |
|---|---|---|
| `frontmatter-type-present` | `type:` key exists in frontmatter | FAIL if absent |
| `frontmatter-status-absent` | `status:` key NOT present in frontmatter | FAIL if present |
| `filename-regex` | Filename matches `^(\d+|epic|feature|story|tech-debt|bug|task|spike)-[a-z0-9-]+` | FAIL if no match |

### All sources — body sections

The declared type and body shape determine which format is checked. A passing raw draft is not
an enriched, ready work item. Raw generated Epics, Features and Stories use plain Requirements and
Acceptance Criteria headings (English or pt-BR) and a linked spec. Raw Tasks can be brief drafts.
An enriched User Story uses the canonical seven-section template or the native enricher’s five
mandatory sections (What, Why, Acceptance Criteria, Complexity, Original Description).

Required sections are **language-aware**: resolved from the artifact's `language:` frontmatter
(`en` or `pt-BR`; default **pt-BR** when the key is absent or unrecognized — see
`ticket-structure.md`). A draft's headings must match the label set for its declared language;
mixing labels from both columns fails the check the same as a missing section.

| pt-BR (default) | en |
|---|---|
| `🎯 O quê` | `🎯 What` |
| `💡 Por quê` | `💡 Why` |
| `📋 Comportamento esperado` | `📋 Expected Behavior` |
| `✅ Critérios de Aceite` | `✅ Acceptance Criteria` |
| `🔧 Notas Técnicas` | `🔧 Technical Notes` |
| `📊 Complexidade` | `📊 Complexity` |
| `📄 Descrição Original` | `📄 Original Description` |

**Enriched Feature / Epic / Task** — check the corresponding type-specific canonical template
and declared language, in section order. All required sections must contain content; the Original
Description is read as a preserved tail, not as additional headings. Enriched Features and Tasks
require substantive checkbox criteria. Enriched Tasks require What, Expected Behavior, Acceptance
Criteria, Technical Notes and Original Description. Template placeholders in new sections FAIL.

## b) HIERARCHY

For local work items, resolve the exact project-relative `parent_id` path (or an explicitly
configured external artifacts location); inspect its actual work-item type. Missing parent files,
self-links and incorrect types FAIL; no remote provider ID is needed. Root Epic, Feature and Story
are permitted. Task requires a Story. Remote provider relations use the selected provider; when
not available, report unverified rather than treating the missing evidence as established.

Failures are logged and validation continues to the next check.

| Artifact | Assertion | Check name | Result |
|---|---|---|---|
| User Story | If a parent exists, its `WorkItemType == "Feature"` | `hierarchy-story-parent-is-feature` | FAIL if supplied parent is not a Feature |
| Feature | If a parent exists, its `WorkItemType == "Epic"` | `hierarchy-feature-parent-is-epic` | FAIL if supplied parent has wrong type |
| Task | Parent exists, is a Story | `hierarchy-task-parent-is-story` | FAIL if missing or wrong |
| Epic | No child items with `WorkItemType == "User Story"` | `hierarchy-epic-no-direct-stories` | FAIL if any direct Story children found |

## c) CONTENT

### User Story only

| Check | Condition | Result |
|---|---|---|
| `content-complexidade-breakdown` | Complexity section (`📊 Complexidade` / `📊 Complexity` per declared language) contains per-driver scores — keywords: Escopo/Scope, Incerteza/Uncertainty, Integrações/Integrations, Dados/Data, QA, Rollout | FAIL if absent |
| `content-story-points-set` | Story points field > 0 (frontmatter `story_points` or Azure `Microsoft.VSTS.Scheduling.StoryPoints`) | FAIL if unset or 0 |
| `content-effort-hours-plausible` | Declared `effort_hours` sits inside the reference band for its story points | SKIP if unestimated; WARN if outside the band or ≤ 0; never FAIL |
| `content-descricao-original-present` | Original-description section (`📄 Descrição Original` / `📄 Original Description` per declared language) is non-empty | FAIL if empty |

### All artifact types

| Check | Condition | Result |
|---|---|---|
| `content-no-machine-paths` | Body does not contain absolute filesystem paths — pattern: `/home/`, `/Users/`, `C:\`, `D:\` | WARN if found |
| `content-no-meta-prose` | Body does not contain placeholder prose (`TBD`, `to be defined`, `a definir`) outside `@TODO` annotation context | WARN if found |

## d) DoR (Definition of Ready)

Applied to all artifact types unless noted.

| Check | Condition | Result |
|---|---|---|
| `dor-title-clear` | Title non-empty (short names such as Staging are legitimate) | FAIL if not met |
| `dor-description-present` | Body / description field non-empty | FAIL if not met |
| `dor-story-points-set` *(User Story only)* | Story points > 0 | FAIL if not met |
| `dor-linked-to-story` *(Task only)* | Parent is a verified Story | FAIL on incorrect parent |
| `dor-valid-root-story` or `dor-linked-to-feature` *(User Story only)* | Root Story or validated supplied Feature; reuse hierarchy result | FAIL on incorrect supplied parent |
