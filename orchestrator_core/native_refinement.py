"""Native local refinement controller. The inspector alone decides the next action."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable

from .ingest import ingest_from_text, ingest_file, parse_frontmatter, replace_frontmatter_fields
from .project_config import load_project_config
from .refinement import (WORK_ITEM_TYPES, DEFAULT_TASK_ROLES, has_unfilled_content, complete_task_roles,
                         inspect_artifact, Ticket, _missing_criteria, _refs, _normalized,
                         _parent_requirements, _current_body, _text, _criteria, ENRICHED_FORMATS,
                         reconcile_generated_selection_note, unchecked_breakdown_criteria,
                         standard_breakdown_criteria)
from .providers.filesystem import persist_approved_markdown
from .native_worker import WorkerFailure
from .artifact_validator import resolve_language, SECTION_LABELS_BY_LANGUAGE, detect_body_format
from .output_formats import (enriched_content, enriched_headings, GENERATE_SECTIONS_BY_LANGUAGE,
                             FEATURE_SECTIONS_BY_LANGUAGE, EPIC_SECTIONS_BY_LANGUAGE)

INSPECTOR_SKILLS = frozenset(("generate-work-item", "enrich-work-item", "decompose-backlog",
                              "generate-breakdown-work-items", "auto-fix-artifact"))
IDENTITY = ("type", "work_item_type", "provider", "provider_id", "source_ref", "source_digest",
            "parent_id", "child_refs", "task_role", "plan_ref", "effort_hours")


@dataclass(frozen=True)
class Change:
    path: Path
    content: str
    before: str | None

    @property
    def metadata(self):
        return parse_frontmatter(self.content)[0]

    @property
    def record(self):
        return ingest_from_text(self.content, filename=self.path.stem)


def digest(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def resolve(project: Path, ref: str) -> Path:
    p = Path(ref)
    return (p if p.is_absolute() else project / p).resolve()


def ref(project: Path, path: Path) -> str:
    return path.relative_to(project).as_posix() if path.is_relative_to(project) else str(path)


def blocked(reason: str, recovery: str) -> dict[str, Any]:
    return {"status": "blocked", "reason": reason, "recovery": recovery}


def snapshot(root: Path) -> dict[Path, str]:
    return {path.resolve(): digest(path) for path in root.rglob("*.md")
            if path.is_file() and path.resolve().is_relative_to(root)}


class ArtifactLaneFailure(WorkerFailure):
    """A proposed path violated the native controller’s configured write lanes."""


def changes_from_result(project: Path, artifacts: Path, result: dict) -> tuple[Change, ...]:
    # Reject symbolic aliases presented as distinct writable paths.
    paths = tuple((Path(item["path"]) if Path(item["path"]).is_absolute() else project / item["path"])
                  for item in result["writes"])
    if any(".." in path.parts or path != path.resolve() for path in paths):
        raise WorkerFailure("Worker proposed an ambiguous or symbolic artifact path")
    if not paths or len(set(paths)) != len(paths):
        raise WorkerFailure("Worker proposal is empty or repeats artifact paths")
    invalid = tuple(path for path in paths
                    if not path.is_relative_to(artifacts) or path == artifacts or path.suffix != ".md"
                    or path.parent == artifacts
                    or path.relative_to(artifacts).parts[0] not in {"Tickets", "Specs", "Implementation_Plans"})
    if invalid:
        raise ArtifactLaneFailure(
            "Worker proposed paths outside the configured artifact lanes: "
            + ", ".join(ref(project, path) for path in invalid)
            + ". Use only " + ref(project, artifacts)
            + "/{Tickets,Specs,Implementation_Plans}/*.md (including native nested lanes)."
        )
    return tuple(Change(path, item["content"], digest(path)) for path, item in zip(paths, result["writes"]))


def same_identity(change: Change, *, except_keys: tuple[str, ...] = ()):
    if change.before is not None:
        previous, _ = parse_frontmatter(change.path.read_text(encoding="utf-8"))
        if any(previous.get(k) != change.metadata.get(k) for k in IDENTITY if k not in except_keys):
            raise WorkerFailure(f"Worker attempted to change accepted artifact identity: {change.path.name}")


def _local_ticket(change: Change, project: Path | None = None, proposals: dict[Path, Change] | None = None):
    if (change.metadata.get("type") != "ticket" or change.record.type not in WORK_ITEM_TYPES
            or change.record.provider not in ("local", "filesystem")):
        raise WorkerFailure(f"Expected native ticket frontmatter: type=ticket, work_item_type=Epic/Feature/User Story/Task, provider=local (or filesystem): {change.path.name}; observed provider={change.record.provider!r}")
    if project is not None:
        from .artifact_validator import validate_artifact, resolve_local_parent
        def lookup(record, root):
            parent = (proposals or {}).get(resolve(root, record.parent_id or ""))
            return replace(parent.record, source_path=parent.path) if parent else resolve_local_parent(record, root)
        failures = [check.detail for check in validate_artifact(
            replace(change.record, source_path=change.path), project_root=project,
            local_parent_lookup=lookup) if check.result == "FAIL"]
        if failures:
            raise WorkerFailure(f"Invalid proposed native artifact {change.path.name}: {'; '.join(failures)}")


def validate_plan(project: Path, artifacts: Path, story: Path, change: Change):
    lane = artifacts / "Implementation_Plans"
    if (not change.path.is_relative_to(lane)
            or not re.fullmatch(r"\d{4}-\d{2}-\d{2}-[a-z0-9-]+\.md", change.path.name)
            or change.metadata.get("type") != "implementation-plan"
            or resolve(project, str(change.metadata.get("story", ""))) != story):
        raise WorkerFailure("Proposal must be the exact Story-linked implementation plan")
    _, body = parse_frontmatter(change.content)
    story_record = Ticket(story, ingest_file(story))
    if not body.strip() or has_unfilled_content(body):
        raise WorkerFailure("Implementation plan contains unfilled template content")
    if _missing_criteria(story_record, body):
        raise WorkerFailure("Implementation plan does not cover every Story acceptance criterion")
    previous, _ = parse_frontmatter(change.path.read_text(encoding="utf-8")) if change.before else ({}, "")
    for key in ("task_refs", "task_roles", "excluded_task_roles"):
        if _refs(previous.get(key)) != _refs(change.metadata.get(key)):
            raise WorkerFailure("The planning phase may not invent or change the accepted Task selection")



def _body(change: Change) -> str:
    return parse_frontmatter(change.content)[1]


def _proposal_text(project: Path, summary: str, changes: tuple[Change, ...]) -> str:
    # Exact proposed bytes remain reviewable, including supporting documents.
    return "\n\n".join((summary, *(f"{ref(project,c.path)}\n{c.content}" for c in changes))).strip()


def _compact_proposal_text(project: Path, summary: str, changes: tuple[Change, ...], *, limit: int = 1400) -> str:
    """Present a short decision, not a scrollable dump of whole documents."""
    tickets = tuple(c for c in changes if c.metadata.get("type") == "ticket")
    headers = [f"Review {len(tickets)} work item(s). Choose review_details for full proposed documents."]
    sections = []
    for c in tickets:
        record = c.record
        estimate = f" · {record.story_points:g} points" if record.story_points is not None else (
                   f" · {record.effort_hours:g}h" if record.effort_hours is not None else "")
        headers.append(f"• {record.title} ({c.metadata.get('task_role') or record.type}{estimate}) — {c.path.name}")
        if c.before is not None and _body(c) == parse_frontmatter(c.path.read_text(encoding="utf-8"))[1]:
            continue
        relevant = []
        lang = resolve_language(record.frontmatter)
        labels = SECTION_LABELS_BY_LANGUAGE[lang]
        wanted = {*GENERATE_SECTIONS_BY_LANGUAGE[lang], labels["what"], labels["acceptance_criteria"],
                  *FEATURE_SECTIONS_BY_LANGUAGE[lang][:3], *EPIC_SECTIONS_BY_LANGUAGE[lang][2:5]}
        for heading in enriched_headings(record.body):
            if heading in wanted:
                content = enriched_content(record.body,heading)
                if content:
                    relevant.append(content.strip())
        if relevant:
            sections.append("\n".join((record.title + ":", *relevant)))
    text = "\n".join((*headers, *sections))
    if len(text) <= limit:
        return text
    ending = "\n… Additional scope and full documents are available under review_details."
    # Never imply the compact view is complete when the screen budget is exceeded.
    return text[:limit-len(ending)].rsplit("\n",1)[0].rstrip()+ending


def _detail_pages(text: str, *, size: int = 1100) -> tuple[str, ...]:
    return tuple(text[i:i+size] for i in range(0,len(text),size)) or ("",)


def approve_schema():
    return {"type": "object", "properties": {"decision": {"type": "string",
                "title": "Approve review", "enum": ["approve", "review_details", "request_changes", "decline"]},
                "feedback": {"type": "string", "title": "Requested changes (if applicable)"}},
            "required": ["decision"]}


def selection_schema(project: Path, tasks: tuple[Change, ...]):
    choices = [{"const": "all", "title": "All (recommended)"},
               *({"const": ref(project, c.path), "title": c.record.title} for c in tasks),
               {"const": "other", "title": "Other (describe)"},
               {"const": "review_details", "title": "Review full proposed documents"}]
    return {"type": "object", "properties": {
        "selection": {"type": "array", "title": "Select Tasks", "minItems": 1,
                      "items": {"anyOf": choices}, "default": ["all"]},
        "other": {"type": "string", "title": "Describe other scope (only if selected)"},
        "confirm_omissions": {"type": "boolean", "title": "Explicitly allow omitted default operational Tasks",
                              "default": False}}, "required": ["selection"]}


def pick_tasks(decision: dict, roles: tuple[str, ...], paths: tuple[str, ...]) -> tuple[int, ...]:
    choices = decision.get("selection")
    if choices == ["all"]:
        return tuple(range(len(roles)))
    if (not isinstance(choices, list) or not choices or any(not isinstance(v, str) or v not in paths for v in choices)
            or len(set(choices)) != len(choices)):
        raise WorkerFailure("Selection must be all or the exact displayed Task IDs")
    selected = tuple(i for i, path in enumerate(paths) if path in choices)
    retained = tuple(roles[index] for index in selected)
    omitted = frozenset(DEFAULT_TASK_ROLES) - set(retained)
    if omitted and decision.get("confirm_omissions") is not True:
        raise WorkerFailure("Default operational Task omission was not explicitly confirmed")
    if not complete_task_roles(retained, omitted):
        raise WorkerFailure("Selected Task set does not satisfy native role rules")
    return selected


class UserCancelled(WorkerFailure):
    pass


class NativeRefinement:
    """Sequential, native-owned local refinement with injected host effects."""

    def __init__(self, project: Path, worker, ask: Callable[[str, dict], dict | None]):
        self.project = project.resolve()
        self.worker = worker
        self.ask = ask
        self.approved: set[Path] = set()
        self.reports: list[str] = []
        self.artifacts = None
        self.root = None

    def _persist(self, changes):
        persist_approved_markdown(self.artifacts,
                                   tuple((c.path,c.content,c.before) for c in changes))
        self.approved.update(c.path for c in changes)

    def _propose(self, skill, inputs, phase="propose", feedback=None):
        before = snapshot(self.artifacts)
        # The controller has already resolved environment/config precedence. The
        # worker may not see that environment, so pass the same lane explicitly.
        inputs = {**inputs, "artifacts_path": ref(self.project, self.artifacts)}
        for attempt in range(3):
            result = self.worker.propose(skill, inputs, phase, feedback=feedback)
            if snapshot(self.artifacts) != before:
                raise WorkerFailure("Read-only worker changed artifacts before approval")
            if result["status"] == "clarification":
                if attempt == 2:
                    raise WorkerFailure("Native worker cannot produce a faithful proposal without resolving: "
                                        + result["question"] + ". Supply the missing decision in the source or return it to its owner; ABT does not resolve it.")
                # ABT transforms decisions into work items. Preserve gaps instead
                # of interviewing the user.
                feedback = {
                    "repair": "Do not ask or answer product/technical questions. Preserve the unresolved decision as a meaningful @TODO for its downstream owner in the proposed artifacts. Do not invent requirements or acceptance criteria. If a faithful proposal is impossible, return blocked with the exact missing source input.",
                    "unresolved_question": result["question"],
                    **({"prior_feedback": feedback} if feedback else {}),
                }
                continue
            if result["status"] != "proposal":
                raise WorkerFailure(result["summary"] or "Native worker did not return an executable proposal")
            try:
                return result, changes_from_result(self.project, self.artifacts, result), before
            except ArtifactLaneFailure as error:
                if attempt == 2:
                    raise
                # Reject every proposed byte, then ask the same worker to correct
                # its paths and cross-references before any review or persistence.
                feedback = {"repair": str(error) + " Correct the proposal paths and all affected references without changing its scope.",
                            "prior_feedback": feedback}

    def _review_payload(self, stage, summary, changes, plan=None):
        """Project exact native artifacts into one read-only review document tree."""
        proposed = {c.path: c for c in changes}
        roots = [c.path for c in changes if c.record.type in WORK_ITEM_TYPES and not c.record.parent_id]
        root = self.root or (roots[0] if roots else None)
        candidates = {path: Change(path, path.read_text(encoding="utf-8"), digest(path))
                      for path in (self.artifacts / "Tickets").rglob("*.md")
                      if path.is_file() and path.resolve().is_relative_to(self.artifacts)}
        candidates.update(proposed)

        def belongs(path, seen=frozenset()):
            if path in seen or path not in candidates:
                return False
            if path == root or path in proposed:
                return True
            parent = candidates[path].record.parent_id
            return bool(parent and belongs(resolve(self.project, parent), seen | {path}))

        related = {path: c for path, c in candidates.items() if belongs(path)}
        if plan is not None:
            related[plan] = Change(plan, plan.read_text(encoding="utf-8"), digest(plan))

        def document(c):
            md, body = parse_frontmatter(c.content)
            is_ticket = md.get("type") == "ticket"
            return {"path": ref(self.project, c.path),
                    "title": c.record.title if is_ticket else (next((line[2:] for line in body.splitlines() if line.startswith("# ")), c.path.stem)),
                    "type": c.record.type if is_ticket else ("Implementation plan" if md.get("type") == "implementation-plan" else "Specification"),
                    "parent": c.record.parent_id if is_ticket else md.get("story"),
                    "role": md.get("task_role"), "body": body, "content": c.content,
                    "proposed": c.path in proposed, "prior_revision": c.before}
        def order(parent):
            children = tuple(c for c in related.values() if c.record.parent_id and resolve(self.project, c.record.parent_id) == parent)
            declared = _refs(related[parent].metadata.get("child_refs"))
            if plan is not None and related[parent].record.type == "User Story":
                declared = _refs(related[plan].metadata.get("task_refs")) or tuple(ref(self.project,c.path) for c in changes if c.record.type=="Task")
            rank = {resolve(self.project,path): index for index,path in enumerate(declared)}
            return tuple(sorted(children,key=lambda c: (rank.get(c.path,len(rank)),str(c.path))))

        def walk(path, visited):
            if path not in related or path in visited:
                return ()
            return (related[path], *(desc for child in order(path) for desc in walk(child.path, visited | {path})))
        tree = walk(root, frozenset())
        included = {c.path for c in tree}
        ordered = (*tree, *(c for c in related.values() if c.path not in included))
        return {"stage": stage, "summary": summary, "root": ref(self.project, root) if root else None,
                "documents": [document(c) for c in ordered]}

    def _ask_with_details(self, compact, schema, details, field, *, payload=None):
        if hasattr(self.ask, "review") and payload is not None:
            return self.ask.review(payload, compact, schema, details)
        while True:
            answer = self.ask(compact,schema)
            choice = answer.get(field) if answer else None
            if not (choice == "review_details" or (isinstance(choice,list) and "review_details" in choice)):
                return answer
            pages = _detail_pages(details)
            for index, page in enumerate(pages):
                options = (["next_page"] if index+1<len(pages) else []) + ["return_to_review","decline"]
                selected = self.ask(f"Proposed details {index+1}/{len(pages)}\n\n{page}",
                    {"type":"object","properties":{"decision":{"type":"string","enum":options}},"required":["decision"]})
                if not selected or selected.get("decision") == "decline":
                    return None
                if selected.get("decision") == "return_to_review":
                    break
                if selected.get("decision") != "next_page" or "next_page" not in options:
                    raise WorkerFailure("Invalid review navigation choice")

    def _approve(self, summary, changes, before, *, stage="drafts"):
        compact = _compact_proposal_text(self.project, summary, changes)
        answer = self._ask_with_details(compact, approve_schema(),
                                        _proposal_text(self.project, summary, changes),"decision",
                                        payload=self._review_payload(stage, summary, changes))
        if snapshot(self.artifacts) != before:
            raise WorkerFailure("Artifacts changed while approval was pending; inspect again")
        if answer and answer.get("decision") == "request_changes":
            feedback = answer.get("feedback")
            if not isinstance(feedback, str) or not feedback.strip():
                raise WorkerFailure("Describe requested changes before revising the proposal")
            return feedback
        if not answer or answer.get("decision") != "approve":
            raise UserCancelled("User did not approve the proposed scope")
        return None

    def _already_accepted(self, path: Path) -> bool:
        if path in self.approved:
            return True
        if not path.is_file():
            return False
        metadata, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
        # The living approved root, parent child set, and plan selection are
        # native evidence. Never infer permission for unrelated scope.
        if metadata.get("source_ref") and metadata.get("source_digest"):
            return True
        candidates = (metadata.get("parent_id"), metadata.get("plan_ref"))
        for candidate in (c for c in candidates if c):
            parent = resolve(self.project, str(candidate))
            if not parent.is_file() or not parent.is_relative_to(self.artifacts):
                continue
            body, _ = parse_frontmatter(parent.read_text(encoding="utf-8"))
            if path in {resolve(self.project, r) for r in (*_refs(body.get("child_refs")), *_refs(body.get("task_refs")))}:
                return True
        return False

    def _validate_ordinary(self, skill, inputs, result, changes, *, proposals=None):
        needs_approval = False
        if skill == "generate-work-item":
            tickets = tuple(c for c in changes if c.path.is_relative_to(self.artifacts / "Tickets" / "Ready"))
            specs = tuple(c for c in changes if c.path.is_relative_to(self.artifacts / "Specs"))
            if len(tickets) != 1 or len(specs) != 1 or len(changes) != 2:
                raise WorkerFailure("Native generation must return one root draft and its linked specification")
            ticket = tickets[0]
            _local_ticket(ticket,self.project)
            if ticket.before is not None or ticket.record.type == "Task" or ticket.record.parent_id or _refs(ticket.metadata.get("child_refs")):
                raise WorkerFailure("Generation must produce one new proportionate root, not overwrite or invent a parent")
            if any(ticket.metadata.get(k) != inputs.get(k) for k in ("source_ref", "source_digest")):
                raise WorkerFailure("Root proposal lost native source identity")
            if specs[0].path.stem not in ticket.record.body:
                raise WorkerFailure("Root proposal does not link its supporting specification")
            if specs[0].before is not None and specs[0].path.read_text(encoding="utf-8") != specs[0].content:
                raise WorkerFailure("Existing specification conflicts with new root; reconcile it instead of replacing it")
            changes = (*specs,*tickets)
            needs_approval = True
        elif skill == "decompose-backlog":
            parent = resolve(self.project, inputs["parent"])
            parents = tuple(c for c in changes if c.path == parent)
            children = tuple(c for c in changes if c.path != parent)
            prior_proposal = (proposals or {}).get(parent)
            prior_content = prior_proposal.content if prior_proposal else parent.read_text(encoding="utf-8")
            prior, parent_body = parse_frontmatter(prior_content)
            observed = {resolve(self.project,r) for r in inputs.get("existing_children", [])}
            proposed = {c.path for c in children}
            # A coverage-only repair may leave the already accepted parent
            # untouched, but it must not silently add or replace a child.
            if len(parents) == 0 and inputs.get("missing_criteria") and proposed and proposed.issubset(observed):
                actual_refs = _refs(prior.get("child_refs"))
            elif len(parents) == 1:
                parent_change = parents[0]
                if any(prior.get(key) != parent_change.metadata.get(key) for key in (*IDENTITY, "refinement_maturity") if key != "child_refs"):
                    raise WorkerFailure("Decomposition changed the exact parent identity")
                if _body(parent_change) != parent_body:
                    raise WorkerFailure("Decomposition may not rewrite the accepted parent content")
                actual_refs = _refs(parent_change.metadata.get("child_refs"))
            else:
                raise WorkerFailure("Decomposition must return the same parent with exact child references")
            declared = {resolve(self.project,r) for r in actual_refs}
            if not declared or len(declared) != len(actual_refs) or declared != observed | proposed:
                raise WorkerFailure(
                    f"Child proposal and exact selected references do not match: "
                    f"parent child_refs={list(actual_refs)}, observed children={sorted(ref(self.project,p) for p in observed)}, "
                    f"proposed children={sorted(ref(self.project,p) for p in proposed)}. "
                    "Return all exact observed and proposed child paths in child_refs; preserve any already approved child references.")
            findings = []
            for child in children:
                try:
                    _local_ticket(child,self.project,proposals)
                    same_identity(child)
                    if child.before is None and _refs(child.metadata.get("child_refs")):
                        raise WorkerFailure("An unsaved child cannot declare an unreviewed descendant set")
                    if child.record.type != inputs["expected_child_type"] or resolve(self.project,child.record.parent_id or "") != parent:
                        raise WorkerFailure(f"{child.path.name}: proposed child has incorrect native type or immediate parent")
                except WorkerFailure as error:
                    findings.append(str(error))
            if findings:
                raise WorkerFailure("Invalid child proposals: " + "; ".join(findings))
            child_by_path = {c.path: c for c in children}
            scope = "\n".join(_current_body(Ticket(path, child_by_path[path].record if path in child_by_path else ingest_file(path))) for path in declared)
            parent_record = ingest_from_text(prior_content, filename=parent.stem)
            missing = [criterion for criterion in _parent_requirements(Ticket(parent, parent_record)) if _text(criterion) not in _text(scope)]
            if missing:
                raise WorkerFailure("Child draft scope omits exact parent requirements: " + "; ".join(missing))
            previously_selected = {resolve(self.project,r) for r in _refs(prior.get("child_refs"))}
            if inputs.get("missing_children") and declared != previously_selected:
                raise WorkerFailure("Resume must retain the already approved child paths")
            needs_approval = declared != previously_selected or result["scope_changed"]
            changes = (*parents,*children)
        else:
            refs = inputs.get("candidate_tasks") or [inputs.get("source") or inputs.get("file_path")]
            targets = {resolve(self.project,r) for r in refs if r}
            if not {c.path for c in changes}.issubset(targets):
                raise WorkerFailure("Native repair or enrichment attempted to change an unrelated artifact")
            for c in changes:
                _local_ticket(c,self.project)
                if c.before is None:
                    raise WorkerFailure("Enrichment or repair must edit the exact existing artifact")
                same_identity(c)
                if c.record.type != "Task":
                    old = Ticket(c.path, ingest_file(c.path))
                    new = Ticket(c.path, c.record)
                    if detect_body_format(c.record) != ENRICHED_FORMATS[c.record.type]:
                        raise WorkerFailure(f"{c.path.name}: native refinement must produce the actual enriched format")
                    requirements = _criteria if c.record.type == "User Story" else _parent_requirements
                    previous, current = requirements(old), requirements(new)
                    missing = [criterion for criterion in previous if criterion not in current]
                    if missing:
                        raise WorkerFailure(f"{c.path.name}: preserve exact previously supplied criteria: " + "; ".join(missing))
            needs_approval = (result["scope_changed"] or any(c.record.type != "Task" for c in changes)
                              or not all(self._already_accepted(c.path) for c in changes))
        return changes, needs_approval

    def _collect_proposal(self, skill, inputs, feedback=None, *, proposals=None):
        """Run the existing native skill and validate the returned bytes before review."""
        for attempt in range(3):
            result, changes, before = self._propose(skill, inputs, feedback=feedback)
            try:
                changes, needs_approval = self._validate_ordinary(skill, inputs, result, changes, proposals=proposals)
                return result, changes, needs_approval, before
            except WorkerFailure as error:
                if attempt == 2:
                    raise
                feedback = {"repair": str(error), "prior_feedback": feedback}
        raise WorkerFailure("Native proposal did not converge")

    def _maturity(self, change, value):
        if change.metadata.get("type") != "ticket" or change.record.type not in ("Epic", "Feature", "User Story"):
            return change
        return replace(change, content=replace_frontmatter_fields(change.content, {"refinement_maturity": value}))

    def _expand_hierarchy(self, initial, feedback):
        """Expand an unsaved hierarchy by calling the native decomposition skill for each proposed parent."""
        proposals = {c.path: c for c in initial}
        from .refinement import CHILD_TYPES
        pending = [path for path, c in proposals.items()
                   if c.metadata.get("type") == "ticket" and c.record.type in ("Epic", "Feature") and not _refs(c.metadata.get("child_refs"))]
        while pending:
            parent = pending.pop(0)
            if len(proposals) > 120:
                raise WorkerFailure("Proposed hierarchy exceeds the native artifact limit")
            parent_change = proposals[parent]
            args = {"parent": ref(self.project,parent), "expected_child_type": CHILD_TYPES[parent_change.record.type],
                    "existing_children": [], "parent_proposal": parent_change.content,
                    "proposed_artifacts": [ref(self.project, path) for path in proposals]}
            _, children, _, _ = self._collect_proposal("decompose-backlog", args, feedback, proposals=proposals)
            for child in children:
                if child.path != parent and (child.path in proposals or child.before is not None):
                    raise WorkerFailure("Proposed hierarchy duplicates an existing or already proposed child")
                proposals[child.path] = child
                if child.path != parent and child.record.type in ("Epic", "Feature"):
                    pending.append(child.path)
        return tuple(proposals.values())

    def _ordinary(self, skill, inputs):
        feedback = None
        for attempt in range(3):
            result, changes, needs_approval, before = self._collect_proposal(skill, inputs, feedback)
            if skill in ("generate-work-item", "decompose-backlog") and needs_approval:
                # The proposal remains in memory until both substantive reviews
                # succeed. No parent or child draft is written ahead of approval.
                changes = self._expand_hierarchy(changes, feedback)
                changes = tuple(self._maturity(c, "draft") if c.before is None else c for c in changes)
            elif skill in ("enrich-work-item", "auto-fix-artifact"):
                changes = tuple(self._maturity(c, "refined") for c in changes)
            if needs_approval:
                stages = ("hierarchy", "drafts") if skill in ("generate-work-item", "decompose-backlog") else ("refined",)
                feedback_request = None
                for stage in stages:
                    feedback_request = self._approve(result["summary"], changes, before, stage=stage)
                    if feedback_request:
                        break
                if feedback_request:
                    feedback = {"requested_review_change": feedback_request}
                    continue
            if (skill == "generate-work-item" and inputs.get("source_kind") == "path"
                    and digest(resolve(self.project, inputs["source_ref"])) != inputs["source_digest"]):
                raise WorkerFailure("Source document changed during proposal approval")
            self._persist(changes)
            return
        raise WorkerFailure("Review changes did not converge; retry the same source")

    def _refine_group(self, candidates):
        """Prepare all native refined artifacts, then present one exact review."""
        feedback = None
        for _ in range(3):
            before = snapshot(self.artifacts)
            proposals = []
            summaries = []
            for action in candidates:
                result, changes, _, _ = self._collect_proposal(action["skill"], action["inputs"], feedback)
                proposals.extend(self._maturity(c, "refined") for c in changes)
                summaries.append(result["summary"])
            if len({c.path for c in proposals}) != len(proposals):
                raise WorkerFailure("Refined proposal repeated an artifact path")
            if snapshot(self.artifacts) != before:
                raise WorkerFailure("Artifacts changed while preparing the refined work items")
            requested = self._approve("\n".join(summaries), tuple(proposals), before, stage="refined")
            if requested:
                feedback = {"requested_review_change": requested}
                continue
            self._persist(tuple(proposals))
            return
        raise WorkerFailure("Refined review changes did not converge; retry the same source")

    def _reconcile_selection_evidence(self, story: Path, plan: Path, inputs: dict):
        """Record only proven native selected-path relationships; preserve historical source."""
        # Re-read the authoritative inspector before recording completion evidence.
        action = inspect_artifact(self.project, ref(self.project, story), source_kind="path")
        current = action.get("inputs", {})
        if (action.get("skill") != "generate-breakdown-work-items"
                or not current.get("reconcile_selection_evidence")
                or current.get("plan_path") != inputs.get("plan_path")
                or current.get("breakdown_paths") != inputs.get("breakdown_paths")):
            raise WorkerFailure("Selected Task evidence changed before reconciliation")
        changes = []
        plan_text = plan.read_text(encoding="utf-8")
        updated = reconcile_generated_selection_note(plan_text)
        if updated != plan_text:
            changes.append(Change(plan, updated, digest(plan)))
        for reference in current.get("breakdown_paths", []):
            path = resolve(self.project, reference)
            record = ingest_file(path)
            criteria = unchecked_breakdown_criteria(Ticket(path, record))
            if not criteria or not standard_breakdown_criteria(criteria):
                raise WorkerFailure("Cannot verify nonstandard Breakdown completion criteria")
            text = path.read_text(encoding="utf-8")
            # Only the active acceptance section is updated; Original Description remains verbatim.
            label = SECTION_LABELS_BY_LANGUAGE[resolve_language(record.frontmatter)]["acceptance_criteria"]
            pattern = r"(?m)(^##[ \t]+" + re.escape(label) + r"[ \t]*$\n)(.*?)(?=^##[ \t]|\Z)"
            def mark(match):
                content = re.sub(r"(?m)^(\s*- )\[ \](\s+)(.+)$",
                                 lambda line: line.group(1)+"[x]"+line.group(2)+line.group(3)
                                 if line.group(3) in criteria else line.group(0), match.group(2))
                return match.group(1)+content
            updated = re.sub(pattern, mark, text, count=1, flags=re.DOTALL)
            if updated == text:
                raise WorkerFailure("Cannot record active Breakdown evidence")
            changes.append(Change(path,updated,digest(path)))
        self._persist(tuple(changes))

    def _breakdown(self, inputs):
        story = resolve(self.project,inputs["work_item_ref"])
        plan = resolve(self.project,inputs["plan_path"]) if inputs.get("plan_path") else None
        if inputs.get("reconcile_selection_evidence"):
            if plan is None:
                raise WorkerFailure("Missing plan for selected Task evidence")
            self._reconcile_selection_evidence(story, plan, inputs)
            return
        initial_plan = plan
        plan_missing = (plan is None or not plan.is_file()
                        or _missing_criteria(Ticket(story,ingest_file(story)),parse_frontmatter(plan.read_text(encoding="utf-8"))[1])
                        or not parse_frontmatter(plan.read_text(encoding="utf-8"))[1].strip()
                        or has_unfilled_content(parse_frontmatter(plan.read_text(encoding="utf-8"))[1]))
        if plan_missing:
            _,drafts,_ = self._propose("generate-breakdown-work-items",inputs,"plan")
            if len(drafts)!=1 or (initial_plan and drafts[0].path != initial_plan):
                raise WorkerFailure("Plan phase must return one exact Story-linked plan, not Task drafts")
            validate_plan(self.project,self.artifacts,story,drafts[0])
            self._persist(drafts)
            plan = drafts[0].path
        plan_text = plan.read_text(encoding="utf-8")
        validate_plan(self.project,self.artifacts,story,Change(plan,plan_text,digest(plan)))
        plan_meta,_ = parse_frontmatter(plan_text)
        prior = _refs(plan_meta.get("task_refs"))
        prior_paths = {resolve(self.project,r) for r in prior}
        excluded = frozenset(_refs(plan_meta.get("excluded_task_roles")))
        feedback = None
        for _ in range(3):
            result,tasks,before = self._propose("generate-breakdown-work-items",
                                               {**inputs,"plan_path":ref(self.project,plan)},"propose",feedback)
            try:
                for task in tasks:
                    _local_ticket(task,self.project)
                    same_identity(task)
                    if (task.record.type!="Task" or resolve(self.project,task.record.parent_id or "")!=story
                            or resolve(self.project,str(task.metadata.get("plan_ref","")))!=plan
                            or not task.path.is_relative_to(self.artifacts / "Tickets" / "Ready")):
                        raise WorkerFailure("Task proposal is not a native child of the exact Story and saved plan")
                    if task.metadata.get("task_role") == "breakdown" and not re.search(
                            r"(?im)^\s*(?:State|Estado):\s*(?:Done|Concluído)\s*$",task.record.body):
                        raise WorkerFailure("The native Breakdown Task must record Done")
            except WorkerFailure as error:
                # The worker owns the proposed content. Return the exact validation
                # finding for correction without presenting or writing invalid bytes.
                if _ == 2:
                    raise
                feedback = {"repair": str(error), "previous_request": feedback}
                continue
            roles = tuple(_normalized(c.metadata.get("task_role")) for c in tasks)
            if prior:
                if not {c.path for c in tasks}.issubset(prior_paths):
                    raise WorkerFailure("Worker proposed a replacement or unselected Task")
                recorded_roles = dict(zip((resolve(self.project,r) for r in prior),_refs(plan_meta.get("task_roles"))))
                if recorded_roles and any(recorded_roles.get(c.path)!=role for c,role in zip(tasks,roles)):
                    raise WorkerFailure("Proposed Task role differs from its recorded selected role")
                existing = tuple(ingest_file(p).frontmatter.get("task_role","") for p in prior_paths
                                 if p.is_file() and p not in {c.path for c in tasks})
                if not complete_task_roles((*existing,*roles),excluded):
                    raise WorkerFailure("Existing and proposed Tasks do not satisfy the recorded native role selection")
                if result["scope_changed"]:
                    requested = self._approve(result["summary"],tasks,before,stage="breakdown")
                    if requested:
                        feedback = {"requested_task_change": requested}
                        continue
                self._persist(self._estimate(story,tasks,prior_paths))
                return
            if inputs.get("existing_tasks"):
                raise WorkerFailure("Existing Tasks have no approved plan selection; reconcile exact links before proposing replacements")
            if any(c.before is not None for c in tasks) or not complete_task_roles(roles) or roles[-3:] != DEFAULT_TASK_ROLES:
                reason = "Proposal missing, duplicating or ordering native operational Tasks incorrectly; do not present selection"
                # Native worker repairs its own proposal before the user sees it.
                # No Task writes or additional approval happen during this recovery.
                if _ == 2:
                    raise WorkerFailure(reason)
                feedback = {"repair": reason, "required_roles": ["delivery", *DEFAULT_TASK_ROLES],
                            "previous_request": feedback}
                continue
            choice = self._ask_with_details(
                f"Saved and verified plan: {ref(self.project,plan)}\n"
                + _compact_proposal_text(self.project,result["summary"],tasks)
                + "\n\nApprove all or select exact Tasks. Explicitly confirm omitted operational roles.",
                selection_schema(self.project,tasks),_proposal_text(self.project,result["summary"],tasks),"selection",
                payload=self._review_payload("breakdown",result["summary"],tasks,plan=plan))
            if choice is None or choice.get("selection") == ["cancel"]:
                raise UserCancelled("No Task selection approved")
            if snapshot(self.artifacts) != before:
                raise WorkerFailure("Plan or Task artifacts changed while selection was pending")
            if choice.get("selection") == ["other"]:
                if not isinstance(choice.get("other"),str) or not choice["other"].strip():
                    raise WorkerFailure("Describe the requested change before proposing another Task set")
                feedback={"requested_task_change":choice["other"]}
                continue
            indices = pick_tasks(choice,roles,tuple(ref(self.project,c.path) for c in tasks))
            selected = tuple(tasks[i] for i in indices)
            omissions = sorted(set(DEFAULT_TASK_ROLES)-{roles[i] for i in indices})
            updated = replace_frontmatter_fields(plan_text, {"task_refs":[ref(self.project,c.path) for c in selected],
                                                      "task_roles":[roles[i] for i in indices],
                                                      "excluded_task_roles":omissions})
            updated = reconcile_generated_selection_note(updated)
            estimated = self._estimate(story,selected,set(c.path for c in selected))
            self._persist((Change(plan,updated,digest(plan)),*estimated))
            return
        raise WorkerFailure("Task scope changed repeatedly; reconsider the exact saved plan before retrying")

    def _estimate(self, story: Path, changes: tuple[Change, ...], selected: set[Path]):
        """Reuse ABT's authoritative estimation handler after the accepted selection."""
        from .handlers import handle_estimate_breakdown
        from .project_config import plugin_dir
        record=ingest_file(story)
        proposed={c.path:c for c in changes}
        # Preserve the exact selected set on interrupted re-entry.
        candidates=tuple(proposed.get(p) or Change(p,p.read_text(encoding="utf-8"),digest(p))
                         for p in sorted(selected))
        result=handle_estimate_breakdown({"provider":"local","story_id":ref(self.project,story),
                    "story_points":record.story_points,"assignee":record.frontmatter.get("assigned_to"),
                    "tasks":[{"id":ref(self.project,c.path),"title":c.record.title,
                              "task_role":c.metadata.get("task_role"),"current_hours":c.record.effort_hours,
                              "weight":c.metadata.get("weight")} for c in candidates]},
                    skills_dir=Path(__file__).resolve().parent.parent/"skills",
                    state_dir=plugin_dir(self.project),instructions="")
        if not result.get("ok") or result.get("blocked"):
            raise WorkerFailure(result.get("report") or result.get("error") or "Native estimation blocked")
        self.reports.append(result.get("report") or result.get("reason") or "No capacity estimate available")
        hours={entry["item_id"]:entry["fields"]["effort_hours"] for entry in result.get("write_ops",[])}
        adjusted=tuple(Change(c.path,replace_frontmatter_fields(c.content,{"effort_hours":hours[ref(self.project,c.path)]}),c.before)
                       if ref(self.project,c.path) in hours else c for c in candidates)
        return tuple(c for c in adjusted if c.path in proposed or digest(c.path)!=hashlib.sha256(c.content.encode()).hexdigest())

    def run(self, source: str, *, source_kind="auto", destination=None, language=None):
        config=load_project_config(self.project)
        selected=destination or config.provider_mode
        directory=config.resolve_artifacts_dir(self.project)
        if selected not in {"local","filesystem"}:
            return blocked("Controlled native refinement currently requires local artifacts",
                           "Use the selected provider's native individual skills; no remote publication was attempted.")
        if directory is None:
            return blocked("No artifacts path configured","Set the artifact directory in native project configuration.")
        self.artifacts=directory.resolve()
        if not self.artifacts.is_relative_to(self.project):
            return blocked("Artifact path is outside this controlled project","Use an explicitly configured project-local Markdown store for this adapter.")
        try:
            previous_action = None
            repeated = 0
            for _ in range(120):
                action=inspect_artifact(self.project,source,source_kind=source_kind,destination=selected)
                if action["status"] != "next":
                    return {**action, **({"estimation_reports":self.reports} if self.reports else {})}
                signature = json.dumps(action, ensure_ascii=False, sort_keys=True)
                repeated = repeated + 1 if signature == previous_action else 0
                previous_action = signature
                if repeated >= 2:
                    raise WorkerFailure("Native operation still reports the same unfinished contract after two attempts")
                if action.get("root"):
                    self.root = resolve(self.project, action["root"])
                skill=action["skill"]
                if skill not in INSPECTOR_SKILLS:
                    raise WorkerFailure(f"Unknown native refinement action: {skill}")
                before=snapshot(self.artifacts)
                inputs={**action["inputs"],"destination":"filesystem",**({"language":language} if language else {})}
                if skill=="generate-breakdown-work-items":
                    self._breakdown(inputs)
                elif inputs.get("review_candidates"):
                    candidates = inputs["review_candidates"]
                    self._refine_group(tuple({**action, "inputs": {**action["inputs"], "destination": "filesystem", **({"language":language} if language else {})}} for action in candidates))
                else:
                    self._ordinary(skill,inputs)
                after=snapshot(self.artifacts)
                if before==after:
                    raise WorkerFailure(f"{skill} made no verifiable artifact progress")
            raise WorkerFailure("Native refinement exceeded the bounded operation limit")
        except UserCancelled as error:
            return {"status": "cancelled", "reason": str(error)}
        except (WorkerFailure, OSError, ValueError, KeyError, TypeError) as error:
            return blocked(str(error),"Inspect the exact current artifacts, resolve the reported issue, and retry the same source; do not generate replacements.")
