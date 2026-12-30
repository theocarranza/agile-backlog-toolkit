---
name: refine-backlog
description: >
  Turn an idea, design document, or existing Agile work item into an approved,
  enriched, validated backlog. Use when asked to refine a backlog, work on a
  backlog idea, prepare existing work items for delivery, or resume incomplete
  refinement. Infers the next operation from the actual related artifacts and
  runs the native Agile skills in order until the backlog is complete.
license: MIT
---

# Refine Backlog

One entry point for the complete Agile refinement journey. The existing skills own
their content, formatting, validation and provider operations. This skill owns
their sequencing. It never implements product code or creates a second tracker.

## Input

- The user's idea, design document, or exact existing work-item path. An existing
  Task resolves to its Story; an existing implementation plan resolves to its
  Story. Never invent a parent to make a standalone Story fit a hierarchy.
- Destination from the user's request or existing project configuration. Use it
  without asking again. If genuinely unset, ask once and retain that choice.
- Language from the source or user; use it consistently.

## Drive the workflow

Use the native read-only `inspect-artifact` MCP tool, or the same CLI action:

```bash
agile-backlog-toolkit inspect-artifact --source "<exact path or idea>"
```

Supply `--source-kind idea` for inline idea text and `--source-kind path` for
an exact artifact. Use the installed CLI; if invoked from the plugin's own
directory, its `bin/agile-backlog-toolkit` is the equivalent entry point.
The tool returns `status`, the next native `skill`, its inputs and reason,
or the exact existing artifacts on completion. **The tool is inspection, not
execution or approval.** A skill instruction payload or printed briefing is
not proof that an artifact exists.

Repeat this procedure automatically until complete:

1. Inspect the same starting artifact or the returned root work item. For
   `status: next`, read and execute the exact named native skill with its
   supplied references. Carry the selected destination and language forward.
   Use these native skills:
   - `../generate-work-item/SKILL.md`: idea/design → draft. Preserve the
     returned `source_ref` on the root document's frontmatter so repeating the
     original source resolves the existing root.
   - `../enrich-work-item/SKILL.md`: enrich the existing file in place. Keep
     its original text, path, parent, roles, estimate and related references.
     If inspection supplies `candidate_tasks` and `missing_criteria`, read
     the saved plan and match each missing Story criterion to its actual
     delivery Task(s). Enrich only those files, preserving their atomic scope.
     Include the verbatim parent criterion in the active acceptance section
     as a trace alongside the Task-specific, observable acceptance checks.
     Do not add tasks, invent requirements, or claim a criterion is solved
     merely by quoting it. If a previously approved Task already covers it
     semantically, retain its content and add the missing trace; this is not
     a new approval decision.
   - `../decompose-backlog/SKILL.md`: decompose only an Epic/Feature that needs
     children. Record approved exact child references in the parent artifact;
     reuse children that already exist and reconcile missing selected children,
     not a second hierarchy. If `missing_criteria` is supplied, audit the
     existing approved children first. Preserve their scope and paths; trace
     each parent criterion in the corresponding child's active content. If
     the gap is real rather than a missing trace, propose only the necessary
     scope correction and obtain approval once before writing it.
   - `../generate-breakdown-work-items/SKILL.md`: for a Story, save or reuse
     its implementation plan, record the selected Task references in that
     plan and persist only missing selected Tasks. If all exist, reconcile the
     plan and Task relationships without regenerating them.
   - `../auto-fix-artifact/SKILL.md`: repair actual validation failures or
     unresolved placeholders in place using the native critic and original
     source. Do not create a replacement.
2. Read back every actual changed file. Preserve the existing identity and
   accepted scope. If an expected output is missing, incomplete or invalid,
   resolve that failure under the owning native skill, then inspect again.
   Never advance merely because MCP returned instructions or a skill reported
   completion. If repeated repair makes no change, report the exact blocker
   and what must be resolved; never spin or fabricate progress.
3. Continue through the returned next action immediately; do not stop to ask
   the user which skill to use. For `status: blocked`, perform the specified
   repair when unambiguous and within approved scope; otherwise ask only for
   the one missing decision. Re-inspect after recovery. Never create a new
   work item to bypass a missing file or conflicting reference.
4. On `status: complete`, run the native
   `../validate-artifact/SKILL.md` rules for the actual returned work items
   and review the plan's coverage of Story acceptance criteria and the
   selected Tasks' observable acceptance checks. For Epic/Feature roots also
   run the native decomposition coverage audit. Fix or report any remaining
   failure. Present the final work-item tree and plan references, noting
   estimates and any unverified capacity. Never report unrefined or placeholder
   Task drafts as finished or silently publish copies.

## Decisions and approval

For this composite workflow, show each substantive proposal once: the proposed
root and scope, any new hierarchy split, and the Task selection/plan. Ask the
user to approve the scope and the following in-place refinements together.
An explicit response authorizing the displayed scope, destination and
resulting in-place refinement permits the native formatting/enrichment and
readback steps for that same scope. It does not authorize different
requirements, an unselected work item, remote publication, a changed
destination, deletion, or implementation.

Do not repeat a native intake/confirmation question that has already been
answered for the exact same source, destination and scope. Where separate
native decisions are genuinely necessary (for example, an Epic requires an
intervening Feature, or the user changes the proposed Task list), present them
once; do not ask one approval per mechanical refinement or file. A persisted
approved draft, parent child set or selected Task list is the evidence of that
accepted scope; reuse it when the user resumes. Never infer user approval from
a validation PASS, an arbitrary file, or instruction text returned by MCP.
Existing independently invoked skills retain their usual approval gates.

## Recovery and ownership

The artifact and its related documents are the source of truth. Reinvocation
from an idea with a linked root, a raw draft, an enriched Story, a saved plan or
a partly enriched Task set must start from the first unfinished operation.
Do not store a parallel stage pointer or session checkpoint. Preserve the
original description and explicit relationship fields; reconcile incomplete
writes through the exact accepted references. Local artifacts require no
remote provider or remote ID. Provider URLs/IDs must be resolved through
the selected native provider's existing read operations; use the exact local
artifact when present, never copy it into a second active item.

The final output is the refined work-item paths, plan paths, and validated
relationships. Tracker adoption and implementation are downstream concerns.
Do not perform them unless explicitly requested through their native tools.
