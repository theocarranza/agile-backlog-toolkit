# enrich-work-item — Output Formats

Each work-item type uses the **enricher** as the authoritative output contract. This file routes to
the right enricher section — do not invent alternate layouts.

`generate-work-item` delegates requirement and acceptance-criteria prose to
`generate-plain-language-documentation` using the `work-item-prose` format before it presents a draft.

## Canonical templates (read-only)

Enriched and managed templates are the sibling files in this directory. Managed Epic, Feature,
and User Story artifacts include an item-local Definition of Done. Their `.en.md` siblings provide
the English managed shape. Task uses the canonical five-section contract
(`canonical-task.md` in pt-BR, `canonical-task.en.md` in English). The enriched draft contract does
not require a Definition of Done in existing drafts. Standalone `generate-work-item` raw drafts
follow `../../references/ticket-structure.md` and do not use these enriched headings:

| Type | Template |
| --- | --- |
| `epic` | `canonical-epic.md` |
| `feature` | `canonical-feature.md` |
| `user-story` | `canonical-user-story.md` |
| `task` | `canonical-task.md` |

Use the matching template for new managed artifacts; validate standalone and legacy enriched
drafts against their existing contracts.

## Routing table

| Type | Enricher file | Output section | Word budget (excl. Descrição Original) |
| --- | --- | --- | --- |
| `epic` | `enrichers/epic-enricher.prompt.md` | §4 Formato de Saída | 400 |
| `feature` | `enrichers/feature-enricher.prompt.md` | §4 Formato de Saída | 300 |
| `user-story` | `enrichers/work-item-enricher.prompt.md` | §6 Formato de Saída | 200 (+ Comportamento esperado, Anexos) |
| `task` | `../../workflows/enrichers/task-enricher.prompt.md` | §4 Formato de Saída | 150 |

## Epic sections (from enricher)

`## 🎯 Visão Estratégica`, `## 📊 Problema de Negócio`, `## 🎯 Objetivos Estratégicos`,
`## 📈 Métricas de Sucesso (KPIs/OKRs)`, `## 📦 Escopo Estratégico`, `## 🔧 Áreas/Projetos Envolvidos`,
`## 🔗 Dependências e Riscos Estratégicos`, `## 📄 Descrição Original`

## Feature sections (from enricher)

`## 🎯 Objetivo`, `## 📦 Escopo`, `## ✅ Critérios de Sucesso`, `## 🔧 Áreas/Módulos Envolvidos`,
`## 📄 Descrição Original`

## User Story sections (from enricher)

`## 🎯 O quê`, `## 💡 Por quê`, optional `## 📋 Comportamento esperado`, `## ✅ Critérios de Aceite`,
optional `## 🔧 Notas Técnicas`, optional `## 🔄 Como Reproduzir` (bugs), `## 📊 Complexidade`,
optional `## 📎 Anexos / Referências`, `## 📄 Descrição Original`

## Task sections (from enricher)

`## 🎯 O quê`, `## 📋 Comportamento esperado`, `## ✅ Critérios de Aceite`,
`## 🔧 Notas Técnicas`, `## 📄 Descrição Original`

English: `## 🎯 What`, `## 📋 Expected Behavior`, `## ✅ Acceptance Criteria`,
`## 🔧 Technical Notes`, `## 📄 Original Description`.

For a refinement delivery Task, the current acceptance section traces the verbatim
Story criteria it addresses and supplies its own observable checks; that trace is not
permission to broaden the atomic Task or proof of semantic coverage on its own.

## Quality gates (all types)

- Run enricher **Checklist de Auto-Revisão** before presenting.
- Do not invent content. Required enriched sections must contain meaningful content;
  omit only optional, inapplicable sections.
- ASCII diagrams in Comportamento esperado or Notas Técnicas when the enricher calls for them.
- Story points: 6-driver MAX heuristic from `decomposition-rules.md` in `## 📊 Complexidade`.

## Canonical examples

Illustrative dummy outputs (content patterns only — **not** the shape contract):

- `examples/example-epic.md`
- `examples/example-feature.md`
- `examples/example-user-story.md`

Shape contracts: `canonical-*.md` (read-only; see above).

## Provider description

When persisting to Azure DevOps or Linear, the enriched body becomes the provider item description
in **Markdown** format.

## Managed artifact integration

A tracker can call `bin/agile-backlog-toolkit managed-artifact` with one JSON object on
stdin. It returns one JSON object on stdout and does not write the artifact. For example:

```json
{
  "operation": "shape",
  "item": {
    "id": 42,
    "type": "User Story",
    "title": "Sign in",
    "state": "Ready",
    "language": "en",
    "fields": {"WHAT": "Sign in to the application."}
  }
}
```

`shape` returns `ok`, `errors`, `filename`, and `document` on success. `validate` takes the
same item and template selection plus a `document` string, and returns `ok` and `errors`.
Both return exit code 0 on success or 1 for a rejected request or failed validation. A caller
must inspect the result before using it.

Omit `template` to select the bundled canonical template for the item type and language
(`en` or `pt-br`), or provide the selected template's Markdown as a string. `item.fields` maps
field names to values; optional `aliases` maps template placeholder names to those field names.
`required_fields` can name fields the caller requires; validation also checks their document
content. On creation, missing mapped values render as `@TODO`. On reshape, existing section
content is preserved; supplied mapped values absent from that section are appended. Earlier
values may remain alongside updates because local edits cannot be reliably mapped back to fields.
New Definition of Done items are unchecked, and existing checks are retained. The item ID may
be a positive integer or a positive numeric string, including a zero-padded string.
Optional `metadata_aliases` maps logical metadata fields to frontmatter keys. During a profile
migration, supply the old mapping as `previous_metadata_aliases` and the new mapping as
`metadata_aliases`, so shaping reads old keys and writes new ones.

Supply imported material separately as `item.source` with `provenance` and `text` strings; it
is preserved as quoted, untrusted source; changed source is appended while earlier source is
retained. Use `existing_document` only for the trusted local
artifact being reshaped, not as a way to import untrusted text. The caller is responsible for
establishing that trust and matching the artifact to the tracker item. An optional `filename`
preserves a valid existing filename; otherwise shaping derives one from the identity and title.

The tracker retains ownership of identity allocation, state and lane policy, import matching,
file writes and transactions, attachments, and permission to enter Done. Managed validation
checks the artifact contract; it does not make the tracker's completion decision.
