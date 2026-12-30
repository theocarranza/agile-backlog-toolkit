# Audit Checklist (Phase 7)

Run AFTER the selected Stories are saved and structurally verified. Read the actual work items
fresh from the chosen destination. In local mode, re-read each exact Markdown file and resolve
its project-relative (or configured external artifacts root) parent reference. For Azure DevOps
or Linear, read the created item and its parent through that provider's native read operation;
the draft is what you meant to send, the provider item is what landed.

## a) Fidelity
- [ ] The persisted description matches the approved enriched draft (no truncation, duplication or re-encoding).
- [ ] ASCII diagrams render intact.
- [ ] Story points and tags persisted.

## b) Coverage (the safeguard against silent requirement loss)
Build a parent-requirement → Story map:
- [ ] Every requirement / acceptance criterion in the PARENT text maps to ≥1 child Story.
- [ ] Flag any **orphan requirement** (in the parent, in no Story) — a dropped requirement.
- [ ] Flag any **unanchored Story scope** (in a Story, not in the parent) — scope creep.

Emit the map as a requirement-by-requirement pass/gap report.

## c) Definition of Ready
For each Story:
- [ ] Clear-objective title.
- [ ] Detailed description.
- [ ] Story points set.
- [ ] For decomposed Stories, linked to the exact intended Feature; a legitimate standalone Story has no parent.

## Outcome
- All pass → report the coverage map and stop.
- Any gap → STOP and report; do not patch silently.
