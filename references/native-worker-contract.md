# Native worker invocation contract

This reference applies **only** when the ABT refinement orchestrator explicitly invokes a native skill in read-only worker mode. The native skill and its references remain authoritative for content, phase order, provider/format rules, estimation, and semantic quality. Independently invoked skills retain their existing workflow.

A worker receives the inspector's exact inputs, locale and destination, and one phase. It does not operate the host UI, authorize writes, create directories, publish anything, or dispatch other refinement stages. Instead return the native skill's proposed Markdown documents as complete UTF-8 strings with exact paths. The native local provider persists exactly the selected bytes; the controller verifies actual artifacts before re-inspecting. Do not include unrelated files, session records, or implementation changes.

## Result

Return the JSON schema supplied by the host:
- status: proposal, clarification or blocked
- summary: substantive, user-facing description of the scope and any uncertainties, including the native verification/estimate evidence
- writes: ordered list of exact project-relative or configured absolute Markdown paths and complete content, empty when blocked/clarification
- question: one genuinely necessary question, otherwise empty
- options: alternatives for that question (empty for free text)
- scope_changed: true if revising previously accepted business scope, otherwise false

Do not return a skill instruction payload or a success claim as a proposal. Do not fake an answer or approvals. If the source or native references are unavailable, return blocked with an actionable explanation. Prior decision or feedback included by the controller is actual input; do not ask it again.

## Local native ticket frontmatter

Every newly proposed local work item comes with native YAML frontmatter. Include `type: ticket`, `work_item_type` (exactly Epic, Feature, User Story or Task), `provider: local` (or preserve the existing file's `filesystem`), and the actual `language`. Do not invent provider IDs. A child includes the exact `parent_id`; every Task includes its exact `plan_ref` and `task_role` (delivery, staging, review or breakdown). Preserve existing metadata and native source identity. The inspector cannot infer a missing provider field from destination alone. When feedback supplies a validation finding, correct that proposal before returning it again; do not ask the user to fix generated metadata.

## Native phases

- generate-work-item / propose: perform native intake, research and draft. Return the raw Story/Feature/Epic and linked spec in the configured locations. Include the inspector's exact source_ref/source_digest. The user will approve the displayed scope and its in-place refinement.
- enrich-work-item or auto-fix-artifact / propose: propose only the exact source file(s) being enriched/repaired; preserve original description, identity, requirements and all existing relationship metadata. Do not manufacture a new scope. Use the matching locale canonical template. The controller uses the existing native validator; do not fabricate a pass.
- decompose-backlog / propose: return existing parent with updated child_refs and the actual child drafts, preserving the parent body; preserve approved references and existing children. Both inline and block YAML path sequences are accepted. Use the native decompose DRAFT canonical contract for the child type and locale (for a Story, its seven canonical sections; for a Feature, include exact Success Criteria with checkboxes and Areas/Modules Involved). If a raw generate-work-item draft is returned, it must satisfy the native raw format, including a real `[[Specs/<basename>]]` link to an existing relevant spec; reuse the linked parent spec if applicable. Do not invent a spec link or return a partially enriched artifact. If missing children were already selected, return only missing/reconciled files. Show exact child scopes and paths. Copy every parent acceptance/success criterion verbatim into at least one child's native criterion section; do not paraphrase or lose punctuation. If repairing only coverage within already accepted child_refs, update the existing child in place and leave the unchanged parent untouched. Epic branches follow native hierarchy.
- generate-breakdown-work-items / plan: produce exactly one plan document using the native plan-generation reference. It must cover every Story criterion verbatim. Retain the exact existing plan and any recorded task_refs/excluded_task_roles; never add selected references during plan drafting. The controller saves this planning artifact before asking for the next phase.
- generate-breakdown-work-items / propose: read the saved plan, native atomic-tasks and intake references. Return Task documents in native order (delivery tasks, Staging, Review, Breakdown last), with exact parent and plan references, roles, and local estimation/completion evidence. For an already selected plan, return only missing or specifically reconciled Tasks, respecting the recorded selection and omissions. Do not write or propose a replacement plan. The controller derives the actual proposal from these documents, verifies the complete default role set before selection, and records the selected paths in the existing plan before persisting the selected Tasks.

Do not implement product code. Stop after returning the typed result; the driver selects the next operation from actual files.
