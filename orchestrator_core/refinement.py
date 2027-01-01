"""Read the backlog, not the conversation, to select the next native Agile action.

The inspection is deliberately read-only. The native controller runs the returned skill and
inspects again. The living documents carry their source, parent and selected child
references; no workflow ledger, provider write, or inferred approval is created here.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .artifact_validator import (
    SECTION_LABELS_BY_LANGUAGE, detect_body_format, resolve_language,
    resolve_local_parent, validate_artifact,
)
from .output_formats import EPIC_SECTIONS_BY_LANGUAGE, FEATURE_SECTIONS_BY_LANGUAGE, GENERATE_SECTIONS_BY_LANGUAGE, enriched_content
from .ingest import ArtifactRecord, ingest_file, parse_frontmatter
from .project_config import load_project_config

WORK_ITEM_TYPES = frozenset(("Epic", "Feature", "User Story", "Task"))
ENRICHED_FORMATS = {
    "Epic": "enriched_epic", "Feature": "enriched_feature",
    "User Story": "enriched_story", "Task": "enriched_task",
}
CHILD_TYPES = {"Epic": "Feature", "Feature": "User Story", "User Story": "Task"}
PARENT_TYPES = {child: parent for parent, child in CHILD_TYPES.items()}
DEFAULT_TASK_ROLES = ("staging", "review", "breakdown")
TASK_ROLES = frozenset(("delivery", *DEFAULT_TASK_ROLES))


def complete_task_roles(roles: tuple[str, ...], excluded: frozenset[str] = frozenset()) -> bool:
    """Native breakdown role invariant, shared by proposal and read-back."""
    return (bool(roles) and "delivery" in roles
            and all(role in TASK_ROLES for role in roles)
            and excluded.issubset(DEFAULT_TASK_ROLES)
            and (frozenset(DEFAULT_TASK_ROLES) - excluded).issubset(roles)
            and not excluded.intersection(roles)
            and all(roles.count(role) <= 1 for role in DEFAULT_TASK_ROLES))
ITEM_REFERENCE = re.compile(r"^(?:#?\d+|[A-Za-z][A-Za-z0-9_-]*-\d+)$")
TEMPLATE_PLACEHOLDER = re.compile(r"\{\{[^}]+\}\}")
META_PLACEHOLDER = re.compile(r"(?i)\b(?:TBD|to be defined|a definir)\b")
EMPTY_TODO = re.compile(r"(?i)^\s*(?:[-*]\s*)?(?:\[[ x]\]\s*)?@TODO\s*[:.]?\s*$")


def has_unfilled_content(body: str) -> bool:
    """An annotated open decision is valid backlog content, not a template gap."""
    return bool(TEMPLATE_PLACEHOLDER.search(body) or any(
        EMPTY_TODO.fullmatch(line) or ("@TODO" not in line.upper() and META_PLACEHOLDER.search(line))
        for line in body.splitlines()
    ))


@dataclass(frozen=True)
class Ticket:
    path: Path
    record: ArtifactRecord


@dataclass(frozen=True)
class Plan:
    path: Path
    metadata: dict[str, Any]
    body: str


def _normalized(value: object) -> str:
    return str(value or "").strip().strip('"\'')


def _refs(value: object) -> tuple[str, ...]:
    return tuple(_normalized(item) for item in value if _normalized(item)) if isinstance(value, list) else ()


def _canonical_path(project: Path, value: str) -> Path:
    path = Path(value).expanduser()
    return (path if path.is_absolute() else project / path).resolve()


def _reference(project: Path, path: Path) -> str:
    return path.relative_to(project).as_posix() if path.is_relative_to(project) else str(path)


def _typed(record: ArtifactRecord) -> bool:
    return record.type in WORK_ITEM_TYPES and (
        "work_item_type" in record.frontmatter or
        _normalized(record.frontmatter.get("type")).lower() in {"epic", "feature", "story", "user story", "task"}
    )


def _read_ticket(path: Path) -> Ticket | None:
    record = ingest_file(path)
    return Ticket(path, record) if _typed(record) else None


def _files(artifacts: Path, folder: str) -> tuple[Path, ...]:
    # Only the nominated artifact store is searched. Never follow a symlink out of it.
    directory = artifacts / folder
    nested = tuple(directory.rglob("*.md")) if directory.is_dir() else ()
    direct = tuple(artifacts.glob("*.md")) if folder == "Tickets" else ()
    return tuple(sorted({path.resolve() for path in (*nested, *direct)
                         if path.is_file() and path.resolve().is_relative_to(artifacts)}))


def _read_plan(path: Path) -> Plan | None:
    metadata, body = parse_frontmatter(path.read_text(encoding="utf-8"))
    return Plan(path, metadata, body) if metadata.get("type") == "implementation-plan" else None


@dataclass(frozen=True)
class Backlog:
    project: Path
    artifacts: Path
    tickets: tuple[Ticket, ...]
    plans: tuple[Plan, ...]

    def ref(self, path: Path) -> str:
        return _reference(self.project, path)

    def matches(self, value: str | None, ticket: Ticket) -> bool:
        return bool(value) and (
            _canonical_path(self.project, str(value)) == ticket.path
            or (ticket.record.provider_id is not None and value == ticket.record.provider_id)
        )

    def resolve(self, ref: str) -> tuple[Ticket, ...]:
        return tuple(ticket for ticket in self.tickets if self.matches(ref, ticket))

    def parents(self, child: Ticket) -> tuple[Ticket, ...]:
        reference = child.record.parent_id
        if not reference:
            return ()
        if child.record.provider in (None, "local", "filesystem") and reference.endswith(".md"):
            # Use the validator's exact path resolution rather than guessing from a
            # filename. An explicitly linked parent need not occupy a Tickets lane.
            record = resolve_local_parent(child.record, self.project)
            return (Ticket(record.source_path, record),) if record is not None and record.source_path else ()
        return self.resolve(reference)

    def children(self, parent: Ticket) -> tuple[Ticket, ...]:
        related = tuple(ticket for ticket in self.tickets if self.matches(ticket.record.parent_id, parent))
        declared = _refs(parent.record.frontmatter.get("child_refs"))
        if parent.record.type == "User Story":
            plans = self.story_plans(parent)
            declared = _refs(plans[0].metadata.get("task_refs")) if len(plans) == 1 else declared
        ordered = {_canonical_path(self.project, reference): index for index, reference in enumerate(declared)}
        return tuple(sorted(related, key=lambda child: (ordered.get(child.path, len(ordered)), str(child.path))))

    def story_plans(self, story: Ticket) -> tuple[Plan, ...]:
        return tuple(plan for plan in self.plans if self.matches(_normalized(plan.metadata.get("story")), story))


def _next(skill: str, reason: str, **inputs: Any) -> dict[str, Any]:
    return {"status": "next", "skill": skill, "reason": reason, "inputs": inputs}


def _blocked(reason: str, recovery: str, **evidence: Any) -> dict[str, Any]:
    return {"status": "blocked", "reason": reason, "recovery": recovery, **evidence}


def _validation(backlog: Backlog, node: Ticket) -> tuple[dict[str, str], ...]:
    return tuple({"name": check.name, "result": check.result, "detail": check.detail}
                 for check in validate_artifact(node.record, project_root=backlog.project))


def _current_body(node: Ticket) -> str:
    # Original Description is historical evidence; it can legitimately contain literal
    # placeholders. Only the current, executable content determines completion.
    return re.split(r"(?im)^##\s+(?:📄\s*)?(?:Original Description|Descrição Original)\s*$",
                    node.record.body, maxsplit=1)[0]


def _text(value: str) -> str:
    return " ".join(value.replace("**", "").split()).casefold()


def _acceptance_section(ticket: Ticket) -> str:
    language = resolve_language(ticket.record.frontmatter)
    label = GENERATE_SECTIONS_BY_LANGUAGE[language][1] if detect_body_format(ticket.record) == "raw_generate" else SECTION_LABELS_BY_LANGUAGE[language]["acceptance_criteria"]
    return enriched_content(ticket.record.body, label)


NO_TASK_SELECTION = "No Task selection is recorded in this draft plan."
RECORDED_TASK_SELECTION = "The approved Task selection is recorded in task_refs, task_roles and excluded_task_roles above."
GENERATED_SELECTION_NOTE = (
    "Task decomposition will add Staging, Review, and Breakdown after the delivery Tasks. "
    + NO_TASK_SELECTION
)
_SELECTION_NOTE_RE = re.compile(
    r"(?m)^## Default operational Tasks[ \t]*\r?\n\r?\n"
    + re.escape(GENERATED_SELECTION_NOTE) + r"[ \t]*(?=\r?$)"
)


def generated_selection_notes(body: str) -> tuple[re.Match, ...]:
    """Only the exact native draft paragraph, not quoted or arbitrary source text."""
    result = []
    for match in _SELECTION_NOTE_RE.finditer(body):
        prefix = body[:match.start()]
        if len(re.findall(r"(?m)^[ \t]*(?:```|~~~)", prefix)) % 2 == 0:
            result.append(match)
    return tuple(result)


def reconcile_generated_selection_note(text: str) -> str:
    _, body = parse_frontmatter(text)
    matches = generated_selection_notes(body)
    if len(matches) > 1:
        raise ValueError("Multiple generated Task selection notes require reconciliation")
    if not matches:
        return text
    match = matches[0]
    offset = len(text)-len(body)
    replacement = match.group().replace(GENERATED_SELECTION_NOTE, RECORDED_TASK_SELECTION)
    return text[:offset+match.start()]+replacement+text[offset+match.end():]

STANDARD_BREAKDOWN_CHECKS = frozenset((
    "confirm the selected tasks and their relationship to the story and plan are recorded.",
    "verify the planned tasks exist",
    "verify the planned tasks exist.",
    "confirmar que as tarefas selecionadas e sua relação com a história e o plano estão registradas.",
))


def unchecked_breakdown_criteria(ticket: Ticket) -> tuple[str, ...]:
    return tuple(re.findall(r"(?m)^\s*- \[ \]\s+(.+)$", _acceptance_section(ticket)))


def standard_breakdown_criteria(criteria: tuple[str, ...]) -> bool:
    return all(_text(criterion) in STANDARD_BREAKDOWN_CHECKS for criterion in criteria)


def _criteria(story: Ticket) -> tuple[str, ...]:
    return tuple(re.findall(r"(?m)^\s*- \[[ xX]\]\s+(.+)$", _acceptance_section(story)))


def _missing_criteria(story: Ticket, body: str) -> tuple[str, ...]:
    return tuple(criterion for criterion in _criteria(story) if _text(criterion) not in _text(body))


def _parent_requirements(parent: Ticket) -> tuple[str, ...]:
    # The native Feature Success Criteria and Epic objectives/metrics are the
    # explicit measurable parent requirements. Original Description is excluded.
    language = resolve_language(parent.record.frontmatter)
    labels = (GENERATE_SECTIONS_BY_LANGUAGE[language][1],) if detect_body_format(parent.record) == "raw_generate" else (
        (FEATURE_SECTIONS_BY_LANGUAGE[language][2],) if parent.record.type == "Feature" else (
            EPIC_SECTIONS_BY_LANGUAGE[language][2], EPIC_SECTIONS_BY_LANGUAGE[language][3],
        )
    )
    sections = "\n".join(enriched_content(parent.record.body, label) for label in labels)
    return tuple(re.findall(r"(?m)^\s*(?:[-*]|\d+\.)\s+(?:\[[ xX]\]\s+)?(.+)$", sections))


def _parent_coverage(backlog: Backlog, parent: Ticket, children: tuple[Ticket, ...]) -> dict[str, Any] | None:
    active_content = "\n".join(_current_body(child) for child in children)
    missing = tuple(requirement for requirement in _parent_requirements(parent)
                    if _text(requirement) not in _text(active_content))
    return _next("decompose-backlog", "Existing children do not trace every parent requirement",
                 parent=backlog.ref(parent.path), expected_child_type=CHILD_TYPES[parent.record.type],
                 existing_children=[backlog.ref(child.path) for child in children],
                 missing_criteria=list(missing), preserve_path=True) if missing else None


def _validate_ancestry(backlog: Backlog, node: Ticket, seen: frozenset[Path] = frozenset()) -> dict[str, Any] | None:
    if node.path in seen:
        return _blocked("Cycle in local hierarchy", "Correct the parent links before refining.", artifact=backlog.ref(node.path))
    parents = backlog.parents(node)
    if node.record.parent_id and (len(parents) != 1 or parents[0].record.type != PARENT_TYPES.get(node.record.type)):
        return _blocked("Artifact parent cannot be resolved to its required type",
                        "Repair the local parent reference; do not invent an ancestor.", artifact=backlog.ref(node.path))
    if node.record.type == "Task" and not parents:
        return _blocked("A Task requires an existing User Story parent", "Provide or repair the Task's Story reference.")
    return _validate_ancestry(backlog, parents[0], seen | {node.path}) if parents else None


def _enrich_or_validate(backlog: Backlog, node: Ticket) -> dict[str, Any] | None:
    wanted = ENRICHED_FORMATS[node.record.type]
    actual = detect_body_format(node.record)
    if actual != wanted or node.record.frontmatter.get("refinement_maturity") == "draft":
        return _next("enrich-work-item", f"{node.record.type} requires native refinement",
                     source=backlog.ref(node.path), work_item_type=node.record.type.lower().replace(" ", "-"),
                     parent=node.record.parent_id, preserve_path=True)
    failures = tuple(check for check in _validation(backlog, node) if check["result"] == "FAIL")
    unfilled = has_unfilled_content(_current_body(node))
    if failures or unfilled:
        return _next("auto-fix-artifact", "The enriched artifact has unfilled template content or native validation failures",
                     file_path=backlog.ref(node.path), findings=list(failures), preserve_path=True,
                     unresolved_placeholder=unfilled)
    return None


def _declared_children(backlog: Backlog, parent: Ticket, children: tuple[Ticket, ...]) -> dict[str, Any] | None:
    declared = _refs(parent.record.frontmatter.get("child_refs"))
    if not declared:
        # A native legacy parent may already have children; let decomposition reconcile
        # their coverage, not create a second hierarchy. Its accepted child set is stored
        # in the parent artifact as relationship metadata.
        return _next("decompose-backlog", "Resolve the approved child set and verify its coverage",
                     parent=backlog.ref(parent.path), expected_child_type=CHILD_TYPES[parent.record.type],
                     existing_children=[backlog.ref(child.path) for child in children])
    selected = tuple(_canonical_path(backlog.project, ref) for ref in declared)
    if any(not path.is_relative_to(backlog.artifacts) or path.suffix.lower() != ".md" for path in selected):
        return _blocked("Child references leave the configured artifact store", "Use exact Markdown paths within the selected artifact store.")
    observed = tuple(child.path for child in children)
    if len(set(selected)) != len(selected):
        return _blocked("Duplicate entries in child_refs", "Reconcile the parent's approved child references.")
    if set(observed) - set(selected):
        return _blocked("Unlisted child work item is linked to the parent",
                        "Reconcile the existing child links with the approved parent scope; do not create replacements.",
                        paths=[backlog.ref(path) for path in set(observed) - set(selected)])
    if set(selected) - set(observed):
        missing = tuple(path for path in selected if path not in observed)
        if any(path.exists() for path in missing):
            return _blocked("A selected child exists with an invalid or conflicting parent",
                            "Correct the existing child's parent/type; do not recreate it.",
                            paths=[backlog.ref(path) for path in missing])
        return _next("decompose-backlog", "Some approved children have not been created",
                     parent=backlog.ref(parent.path), expected_child_type=CHILD_TYPES[parent.record.type],
                     existing_children=[backlog.ref(child.path) for child in children],
                     missing_children=[backlog.ref(path) for path in missing])
    return None


def _inspect_story(backlog: Backlog, story: Ticket, children: tuple[Ticket, ...]) -> dict[str, Any] | None:
    plans = backlog.story_plans(story)
    if len(plans) > 1:
        return _blocked("Multiple plans refer to the same Story",
                        "Identify the authoritative plan and reconcile its links; never generate another plan.",
                        plans=[backlog.ref(plan.path) for plan in plans])
    plan = plans[0] if plans else None
    base = {"work_item_ref": backlog.ref(story.path),
            "existing_tasks": [backlog.ref(child.path) for child in children],
            "plan_path": backlog.ref(plan.path) if plan else None}
    if not plan:
        if children:
            return _blocked("Story has Tasks but no linked implementation plan",
                            "Locate or recover the exact plan linked by the Tasks before continuing.", **base)
        return _next("generate-breakdown-work-items", "Story has no implementation plan or Tasks", **base)
    if not plan.body.strip() or has_unfilled_content(plan.body):
        return _next("generate-breakdown-work-items", "Reconcile the existing incomplete plan, not a replacement", **base)
    missing_criteria = _missing_criteria(story, plan.body)
    if missing_criteria:
        return _next("generate-breakdown-work-items", "The existing plan does not cover every Story criterion verbatim", **base,
                     missing_criteria=list(missing_criteria))
    selected = _refs(plan.metadata.get("task_refs"))
    if not selected:
        return _next("generate-breakdown-work-items", "Reconcile the plan's selected Task set in place", **base)
    selected_paths = tuple(_canonical_path(backlog.project, ref) for ref in selected)
    if any(not path.is_relative_to(backlog.artifacts) or path.suffix.lower() != ".md" for path in selected_paths):
        return _blocked("Selected Task references leave the configured artifact store",
                        "Correct the selected Task paths in the existing plan.", **base)
    actual_paths = tuple(child.path for child in children)
    if len(set(selected_paths)) != len(selected_paths):
        return _blocked("Duplicate entries in plan task_refs", "Reconcile the approved Task references in the existing plan.", **base)
    if set(actual_paths) - set(selected_paths):
        return _blocked("Story has Tasks outside its approved plan selection",
                        "Reconcile the linked Task set with the existing plan before advancing.", **base)
    missing = tuple(path for path in selected_paths if path not in actual_paths)
    if missing:
        if any(path.exists() for path in missing):
            return _blocked("An approved Task path exists but has an invalid parent/type",
                            "Repair the exact existing Task reference and relationship.", **base,
                            missing_tasks=[backlog.ref(path) for path in missing])
        return _next("generate-breakdown-work-items", "Create only the missing approved Tasks from the saved plan",
                     **base, missing_tasks=[backlog.ref(path) for path in missing])
    task_roles = tuple(_normalized(child.record.frontmatter.get("task_role")) for child in children)
    excluded_roles = frozenset(_refs(plan.metadata.get("excluded_task_roles")))
    selected_roles = _refs(plan.metadata.get("task_roles"))
    selected_role_map = dict(zip(selected_paths, selected_roles))
    if selected_roles and (len(selected_roles) != len(selected_paths) or
                           any(selected_role_map.get(child.path) != role for child, role in zip(children, task_roles))):
        return _blocked("Task roles differ from the approved plan selection",
                        "Reconcile the selected paths and roles using native breakdown rules.", **base)
    if not complete_task_roles(task_roles, excluded_roles):
        return _blocked("Task roles are invalid or the selected breakdown is incomplete",
                        "Reconcile the selected Task roles using the native breakdown rules.", **base)
    for child in children:
        plan_ref = _normalized(child.record.frontmatter.get("plan_ref"))
        matching_plan = (_canonical_path(backlog.project, plan_ref) == plan.path if plan_ref else
                         bool(re.search(r"(?m)^Implementation Plan:\s*" + re.escape(backlog.ref(plan.path)) + r"\s*$", child.record.body)))
        if not matching_plan:
            return _next("generate-breakdown-work-items", "Verify the existing Task's exact plan reference",
                         **base, reconcile_task=backlog.ref(child.path))
        issue = _inspect_tree(backlog, child)
        if issue:
            return issue
        if _normalized(child.record.frontmatter.get("task_role")) == "breakdown" and not re.search(
            r"(?im)^\s*(?:State|Estado):\s*(?:Done|Concluído)\s*$", _current_body(child)
        ):
            return _next("generate-breakdown-work-items", "Reconcile the Breakdown Task completion evidence", **base,
                         reconcile_task=backlog.ref(child.path))
    delivery = tuple(child for child in children if child.record.frontmatter.get("task_role") == "delivery")
    missing_criteria = _missing_criteria(story, "\n".join(_acceptance_section(child) for child in delivery))
    if missing_criteria:
        return _next("enrich-work-item", "Selected delivery Tasks do not trace every Story acceptance criterion in their current acceptance sections",
                     **base, candidate_tasks=[backlog.ref(child.path) for child in delivery],
                     missing_criteria=list(missing_criteria), preserve_path=True)
    breakdowns = tuple(child for child in children
                       if _normalized(child.record.frontmatter.get("task_role")) == "breakdown")
    unchecked = tuple(criterion for child in breakdowns for criterion in unchecked_breakdown_criteria(child))
    if unchecked and not standard_breakdown_criteria(unchecked):
        return _blocked("Breakdown has unverified nonstandard completion criteria",
                        "Verify the exact unchecked Breakdown criteria with their native owner; do not mark them Done without evidence.",
                        **base, unchecked_criteria=list(unchecked))
    notes = generated_selection_notes(plan.body)
    if len(notes) > 1:
        return _blocked("Multiple generated Task selection notes require reconciliation",
                        "Identify the exact native plan selection note; preserve quoted source content.", **base)
    if notes or unchecked:
        return _next("generate-breakdown-work-items",
                     "Reconcile recorded Task selection and verified Breakdown relationship evidence",
                     **base, reconcile_selection_evidence=True,
                     breakdown_paths=[backlog.ref(child.path) for child in breakdowns
                                      if unchecked_breakdown_criteria(child)])
    return None


def _inspect_tree(backlog: Backlog, node: Ticket) -> dict[str, Any] | None:
    """Validate and decompose the hierarchy before enriching or planning its items."""
    issue = _validate_ancestry(backlog, node)
    if issue:
        return issue
    children = backlog.children(node)
    expected = CHILD_TYPES.get(node.record.type)
    if any(child.record.type != expected for child in children):
        return _blocked("Unexpected child type in the backlog hierarchy", "Repair the exact parent relationship.",
                        artifact=backlog.ref(node.path))
    if node.record.type in {"Epic", "Feature"}:
        issue = _declared_children(backlog, node, children)
        if issue:
            return issue
        issue = _parent_coverage(backlog, node, children)
        if issue:
            return issue
        for child in children:
            issue = _inspect_tree(backlog, child)
            if issue:
                return issue
    # Tasks are inspected by the Story breakdown phase; never refine delivery
    # Tasks or construct plans before the full non-Task hierarchy is prepared.
    if node.record.type == "Task":
        return _enrich_or_validate(backlog, node)
    return None


def _refinement_candidates(backlog: Backlog, items: tuple[Ticket, ...]) -> tuple[dict[str, Any], ...]:
    return tuple(issue for node in items if node.record.type != "Task"
                 if (issue := _enrich_or_validate(backlog, node)))


def _descendants(backlog: Backlog, node: Ticket) -> tuple[Ticket, ...]:
    return (node,) + tuple(desc for child in backlog.children(node) for desc in _descendants(backlog, child))


def _work_item_tree(backlog: Backlog, item: Ticket) -> dict[str, Any]:
    """Linked results preserve the exact native hierarchy; paths remain compatible."""
    return {"path": backlog.ref(item.path), "title": item.record.title,
            "type": item.record.type, "role": item.record.frontmatter.get("task_role"),
            "plans": [backlog.ref(plan.path) for plan in backlog.story_plans(item)] if item.record.type == "User Story" else [],
            "children": [_work_item_tree(backlog, child) for child in backlog.children(item)]}


def _inspect(backlog: Backlog, source: str, kind: str) -> dict[str, Any]:
    if kind not in {"auto", "idea", "path"}:
        return _blocked("Unknown source kind", "Use idea for inline text or path for a local Markdown artifact.")
    if not source.strip():
        return _blocked("No starting artifact or idea", "Supply an idea, design document, or existing work-item path.")
    path = None
    if kind != "idea" and "\n" not in source and len(source) < 4096:
        try:
            path = _canonical_path(backlog.project, source)
            is_file = path.is_file()
        except OSError:
            is_file = False
    else:
        is_file = False
    if not is_file and (kind == "path" or
                        (kind == "auto" and source.strip().endswith(".md") and "\n" not in source)):
        return _blocked("Artifact path does not exist", "Supply the exact existing path; do not generate a replacement.", source=source)
    if kind == "auto" and not is_file and ITEM_REFERENCE.fullmatch(source.strip()):
        matches = backlog.resolve(source.strip())
        if len(matches) == 1:
            return _inspect(backlog, backlog.ref(matches[0].path), "path")
        return _blocked("Work-item reference has no unique local artifact",
                        "Resolve the exact reference through the selected native source or tracker and inspect its existing Markdown path; use idea explicitly only for a new idea.",
                        source=source, candidates=[backlog.ref(item.path) for item in matches])
    if is_file and kind != "idea":
        if path.suffix.lower() != ".md":
            return _blocked("Expected Markdown artifact", "Provide a Markdown idea, design, or work item.")
        metadata, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
        if metadata.get("type") == "implementation-plan":
            matches = backlog.resolve(_normalized(metadata.get("story")))
            if len(matches) != 1 or matches[0].record.type != "User Story":
                return _blocked("Implementation plan has no uniquely linked Story", "Repair the exact plan and Story reference.")
            return _inspect(backlog, backlog.ref(matches[0].path), "path")
        ticket = _read_ticket(path)
        if not ticket and (metadata.get("type") == "ticket" or "work_item_type" in metadata):
            return _blocked("Work item declares an unknown or missing work_item_type", "Correct the existing artifact type before refinement.")
        if ticket:
            # Explicit input paths may be outside the default Tickets lane, but are still
            # read only; linked artifacts must be in the configured store.
            if not any(item.path == ticket.path for item in backlog.tickets):
                backlog = Backlog(backlog.project, backlog.artifacts, (*backlog.tickets, ticket), backlog.plans)
            root = ticket
            if root.record.type == "Task":
                parents = backlog.parents(root)
                if len(parents) != 1 or parents[0].record.type != "User Story":
                    return _blocked("Task parent is missing or ambiguous", "Provide the Task's exact existing Story path.")
                root = parents[0]
                if not any(item.path == root.path for item in backlog.tickets):
                    backlog = Backlog(backlog.project, backlog.artifacts, (*backlog.tickets, root), backlog.plans)
            issue = _inspect_tree(backlog, root)
            if issue:
                return {"root": backlog.ref(root.path), **issue}
            items = _descendants(backlog, root)
            candidates = _refinement_candidates(backlog, items)
            if candidates:
                first = candidates[0]
                return {"root": backlog.ref(root.path), **first,
                        "inputs": {**first["inputs"], "review_candidates": candidates}}
            for story in (item for item in items if item.record.type == "User Story"):
                issue = _inspect_story(backlog, story, backlog.children(story))
                if issue:
                    return {"root": backlog.ref(root.path), **issue}
            plans = tuple(plan for item in items if item.record.type == "User Story" for plan in backlog.story_plans(item))
            return {"status": "complete", "root": backlog.ref(root.path),
                    "work_items": [backlog.ref(item.path) for item in items],
                    "work_item_tree": _work_item_tree(backlog, root),
                    "plans": [backlog.ref(plan.path) for plan in plans],
                    "validated": [backlog.ref(item.path) for item in items]}
        source_ref = backlog.ref(path)
        source_digest = hashlib.sha256(path.read_bytes()).hexdigest()
    else:
        source_digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
        source_ref = "idea:sha256:" + source_digest
    candidates = tuple(item for item in backlog.tickets
                       if _normalized(item.record.frontmatter.get("source_ref")) == source_ref)
    if len(candidates) > 1:
        return _blocked("Multiple work items claim the same source", "Choose and reconcile the existing root; do not generate again.",
                        paths=[backlog.ref(item.path) for item in candidates])
    if candidates:
        recorded_digest = _normalized(candidates[0].record.frontmatter.get("source_digest"))
        if recorded_digest and recorded_digest != source_digest:
            return _blocked("The source has changed since this root was generated",
                            "Review the changed source against the existing root and incorporate the approved amendments in place; do not generate another root.",
                            root=backlog.ref(candidates[0].path))
        return _inspect(backlog, backlog.ref(candidates[0].path), "path")
    return _next("generate-work-item", "No existing work item refers to this idea or design",
                 source=source, source_kind="path" if is_file and kind != "idea" else "idea",
                 source_ref=source_ref, source_digest=source_digest)


def inspect_artifact(project_root: Path, source: str, *, source_kind: str = "auto",
                     destination: str | None = None) -> dict[str, Any]:
    """Inspect a local artifact tree and return its first unfinished native operation.

    No command is executed and no file is changed. Remote records are resolved through
    their existing provider tools by the host, not by this local inspection function.
    """
    project = project_root.resolve()
    config = load_project_config(project)
    directory = config.resolve_artifacts_dir(project)
    selected = destination or config.provider_mode
    if selected not in {"local", "filesystem", "azure", "azure-devops", "linear", "both"}:
        return _blocked("Unknown destination", "Select local, Azure, Linear or the configured combination.")
    if directory is None:
        return _blocked("No artifacts path configured",
                        "Choose where local work-item documents belong and save artifacts_path in project configuration.")
    if source.startswith(("https://", "http://")) and source_kind != "idea":
        return _blocked("Provider item requires native resolution",
                        "Read the exact provider item with its native connector and resolve its existing local artifact; inspect that path. Do not create a duplicate.",
                        destination=selected)
    try:
        artifacts = directory.resolve()
        tickets = tuple(item for path in _files(artifacts, "Tickets") if (item := _read_ticket(path)) is not None)
        plans = tuple(item for path in _files(artifacts, "Implementation_Plans") if (item := _read_plan(path)) is not None)
        backlog = Backlog(project, artifacts, tickets, plans)
        return {"destination": selected, **_inspect(backlog, source, source_kind)}
    except (OSError, UnicodeError, ValueError, RuntimeError) as error:
        return _blocked("Cannot inspect the artifact or its related files", str(error), destination=selected)
