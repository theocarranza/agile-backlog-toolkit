---
name: refine-backlog
description: >-
  Refine an idea, design document, or existing Agile work item into a validated backlog.
  Use for backlog refinement, preparing work items for delivery, or resuming incomplete
  refinement from an existing artifact. The native orchestrator selects and invokes
  the next native skill; this entry never implements product code.
license: MIT
---

# Refine Backlog

## Input
- Exact idea text, design document path, or existing work-item path.
- Existing configured destination, unless explicitly selected by the user.
- Optional requested language; otherwise use the source locale.

## Execution

1. Invoke the native MCP **refine-backlog** tool exactly once with the source.
   Supply source_kind=idea for inline text, path for an exact artifact, or auto for
   an existing reference. Include destination or language only if specified.
2. Allow the native orchestrator to perform the workflow and present any required
   user choices through the host. Do not generate, enrich, decompose, or select
   Tasks in this entry skill. Do not duplicate or imitate native worker decisions.
3. Interpret the returned result:
   - review_required: the native interactive component now owns presentation. Tell the user to review it, then stop; do not call the app-only decision or state tools, repeat the tool call, or select or approve anything on the user's behalf. The human button resumes the same controller and displays the next review or verified terminal result. The intermediate response does not establish that the component is unavailable. When the completion notice arrives, re-read the existing native result or the containing workflow's current state; do not re-run completed refinement or interpret the notice as permission for later writes.
   - complete: present actual returned work-item and plan paths, and validation status.
   - blocked: present the concrete reason and recovery instruction. Do not claim
     completion or create replacement work items.
   - cancelled: stop; retain existing artifacts and accepted scope.

The tool owns execution. The read-only inspect-artifact tool is for inspection only,
not an execution substitute. If native controlled dispatch is unavailable on the
host or provider, report the exact limitation. Native standalone skills remain
usable independently. Do not silently improvise an alternative composite driver.

On restart, invoke the same tool using the same source or exact artifact path.
Existing artifacts determine the next incomplete native operation; do not create
a parallel checkpoint or duplicate work items. Never implement or publish work
without the relevant native authorization.
