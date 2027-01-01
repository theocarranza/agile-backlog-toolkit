"""Behavioral tests through the same read-only routing tool the native driver uses.

The fixture worker below stands in for the host's generative native skills: it writes
their documented output shapes. No next stage is supplied by the fixture worker.
A real installed-agent test is still required to qualify the host following SKILL.md.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from orchestrator_core.engine import OrchestratorEngine
from orchestrator_core.mcp_server import process_message

ROOT = Path(__file__).resolve().parents[1]
TICKETS = "AI_Codex/Tickets/Ready"
FEATURE = f"{TICKETS}/feature-task-counts.md"
EPIC = f"{TICKETS}/epic-personal-productivity.md"
STORY = f"{TICKETS}/story-task-counts.md"
PLAN = "AI_Codex/Implementation_Plans/2026-12-30-task-counts.md"
TASKS = tuple(f"{TICKETS}/task-{role}-counts.md" for role in ("delivery", "staging", "review", "breakdown"))
ROLES = ("delivery", "staging", "review", "breakdown")
IDEA = "Show both active and completed task counts."
AC = "Show counts for the full task list"
AC2 = "Update both counts when a task changes status"
RAW = f"# Show active and completed task counts\n\n[[Specs/task-counts-spec]]\n\n## Requirements\n\n- {IDEA}\n\n## Acceptance Criteria\n\n- [ ] {AC}\n- [ ] {AC2}\n"
STORY_BODY = f"""# Show active and completed task counts

## 🎯 What

Show counts for the full task list.

## 💡 Why

Users can monitor their progress.

## 📋 Expected Behavior

Both totals reflect the full list.

Both totals stay accurate.

## ✅ Acceptance Criteria

- [ ] {AC}
- [ ] {AC2}

## 🔧 Technical Notes

Use existing task state.

## 📊 Complexity

**2 points** — Scope=2, Uncertainty=2, Integrations=1, Data=1, QA=2, Rollout=1.

## 📄 Original Description

{RAW}"""
FEATURE_BODY = """# Show both counts for every task

## 🎯 Objective

Make progress visible.

Users can view task counts.

## 📦 Scope

### Included

- Show both totals.

### Excluded (Out of Scope)

- New accounts or storage.

## ✅ Success Criteria

- [ ] Both totals stay accurate.

## 🔧 Areas/Modules Involved

- Task screen.

## Definition of Done

- [ ] Verify both totals.

## 📄 Original Description

Show both active and completed task totals.
"""
EPIC_BODY = """# Improve visibility of personal task progress

## 🎯 Strategic Vision

Users understand their progress.

## 📊 Business Problem

They cannot see how much they have accomplished.

## 🎯 Strategic Objectives

- Make progress visible.

## 📈 Success Metrics (KPIs/OKRs)

- Users can view task counts.

## 📦 Strategic Scope

### Included

- Task totals.

### Excluded (Out of Scope)

- New accounts.

## 🔧 Areas/Projects Involved

- Task screen.

## 🔗 Strategic Dependencies and Risks

- Existing task state.

## Definition of Done

- [ ] Verify totals.

## 📄 Original Description

Improve task progress visibility.
"""


def fm(meta):
    def yaml(value):
        return json.dumps(value, ensure_ascii=False) if isinstance(value, (list, str)) else str(value)
    return "---\n" + "".join(f"{key}: {yaml(value)}\n" for key, value in meta.items()) + "---\n\n"


class Fixture:
    def __init__(self, root):
        self.root = root
        self.write(".agile-backlog-toolkit/config.json", json.dumps({"provider_mode": "local", "artifacts_path": "AI_Codex"}))

    def write(self, ref, content):
        path = self.root / ref
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def ticket(self, ref, kind, body, **metadata):
        self.write(ref, fm({"type": "ticket", "work_item_type": kind, "provider": "local", "language": "en", **metadata}) + body)

    def story(self, *, raw=False, parent=None, source_ref=None, source_digest=None):
        data = {**({"parent_id": parent} if parent else {}), **({"source_ref": source_ref} if source_ref else {}),
                **({"source_digest": source_digest} if source_digest else {})}
        self.ticket(STORY, "User Story", RAW if raw else STORY_BODY, story_points=2, **data)

    def feature(self, *, raw=False, children=None, parent=None):
        self.ticket(FEATURE, "Feature", RAW if raw else FEATURE_BODY,
                    **({"child_refs": children} if children is not None else {}),
                    **({"parent_id": parent} if parent else {}))

    def epic(self, *, children=None):
        self.ticket(EPIC, "Epic", EPIC_BODY, **({"child_refs": children} if children is not None else {}))

    def plan(self, selected=TASKS, *, missing_criterion=False):
        self.write(PLAN, fm({"type": "implementation-plan", "story": STORY, "status": "draft",
                             **({"task_refs": list(selected)} if selected is not None else {})}) +
                   f"# Implementation plan\n\n## Acceptance criteria coverage\n\n1. **{AC}** — derive totals.\n" +
                   ("" if missing_criterion else f"2. **{AC2}** — verify transitions.\n") +
                   "\n## Delivery steps\n\nUse the task state and verify display.\n")

    def task(self, ref, *, enriched=False, role=None, parent=STORY, placeholder=False, coverage_gap=False):
        role = role or ROLES[TASKS.index(ref)]
        title = {"delivery": "Deliver and verify full-list task counts", "staging": "Staging",
                 "review": "Review", "breakdown": "Breakdown"}[role]
        action = {"delivery": AC, "staging": "Verify the test environment is available",
                 "review": "Review the Story acceptance criteria", "breakdown": "Verify the planned Tasks exist"}[role]
        raw = f"# {title}\n\n{action}.\n\nParent Story: {parent}\n\nImplementation Plan: {PLAN}\n"
        state = "\nState: Done\n" if role == "breakdown" else ""
        check = "x" if role == "breakdown" else " "
        extra_criterion = f"- [ ] {AC2}" if role == "delivery" and not coverage_gap else ""
        body = raw + state if not enriched else f"""# {title}

## 🎯 What

{action}.

## 📋 Expected Behavior

{action}.

## ✅ Acceptance Criteria

- [{check}] {action}
{extra_criterion}

## 🔧 Technical Notes

Use the existing implementation plan.
{state}
{"@TODO" if placeholder else ""}

## 📄 Original Description

{raw}"""
        self.ticket(ref, "Task", body, parent_id=parent, plan_ref=PLAN, task_role=role, effort_hours=1)

    def snapshot(self):
        return {str(p.relative_to(self.root)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.root.rglob("*") if p.is_file()}

    def inspect(self, source=STORY, *, kind="auto"):
        before = self.snapshot()
        env = {**os.environ, "CODEX_PROJECT_ROOT": str(self.root), "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"}
        result = subprocess.run([sys.executable, "-m", "orchestrator_core", "inspect-artifact",
                                 "--source", source, "--source-kind", kind],
                                cwd=self.root, env=env, text=True, capture_output=True)
        assert before == self.snapshot(), "inspection must not alter the project"
        output = json.loads(result.stdout)
        assert result.returncode == (1 if output["status"] == "blocked" else 0), result.stderr
        return output


def drive(fixture, source, *, kind="path"):
    """Exercise the driver at every step; the fixture worker responds only to chosen actions."""
    actions = []
    for _ in range(20):
        result = fixture.inspect(source, kind=kind)
        if result["status"] == "complete":
            return actions, result
        assert result["status"] == "next", result
        skill, inputs = result["skill"], result["inputs"]
        actions.append(skill)
        if skill == "generate-work-item":
            fixture.story(raw=True, source_ref=inputs["source_ref"], source_digest=inputs["source_digest"])
        elif skill == "enrich-work-item":
            ref = inputs["source"]
            if ref == FEATURE:
                from orchestrator_core.ingest import ingest_file
                old=ingest_file(fixture.root / FEATURE)
                fixture.feature(parent=old.parent_id,children=old.frontmatter.get("child_refs"))
            elif ref == STORY:
                from orchestrator_core.ingest import ingest_file
                old = ingest_file(fixture.root / ref)
                fixture.story(parent=old.parent_id, source_ref=old.frontmatter.get("source_ref"),
                              source_digest=old.frontmatter.get("source_digest"))
            else:
                assert ref in TASKS and inputs["preserve_path"], inputs
                fixture.task(ref, enriched=True)
        elif skill == "decompose-backlog":
            if inputs["parent"] == EPIC:
                from orchestrator_core.ingest import replace_frontmatter_fields
                root=fixture.root / EPIC
                root.write_text(replace_frontmatter_fields(root.read_text(),{"child_refs":[FEATURE]}))
                fixture.feature(parent=EPIC)
            else:
                from orchestrator_core.ingest import ingest_file
                from orchestrator_core.ingest import replace_frontmatter_fields
                root=fixture.root / FEATURE
                root.write_text(replace_frontmatter_fields(root.read_text(),{"child_refs":[STORY]}))
                fixture.story(parent=FEATURE)
        elif skill == "generate-breakdown-work-items":
            fixture.plan()
            for ref in TASKS:
                if not (fixture.root / ref).exists():
                    fixture.task(ref)
        else:
            raise AssertionError(f"Unexpected native action: {result}")
    raise AssertionError("Driver failed to reach completion")


class TestRefinementEntryPoints(unittest.TestCase):
    def scenario(self, prepare, start=STORY, kind="path"):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(Path(tmp))
            prepare(fixture)
            actions, result = drive(fixture, start, kind=kind)
            self.assertEqual(len(result["work_items"]), len(set(result["work_items"])))
            self.assertEqual(set(result["work_items"]) - {FEATURE, EPIC}, {STORY, *TASKS})
            self.assertEqual(result["plans"], [PLAN])
            before = fixture.snapshot()
            self.assertEqual(fixture.inspect(start, kind=kind)["status"], "complete")
            self.assertEqual(before, fixture.snapshot())
            return actions

    def test_idea_to_complete(self):
        actions = self.scenario(lambda _: None, IDEA, "idea")
        self.assertEqual(actions, ["generate-work-item", "enrich-work-item", "generate-breakdown-work-items"] + ["enrich-work-item"] * 4)

    def test_idea_file_to_existing_root(self):
        actions = self.scenario(lambda f: f.write("idea.md", IDEA), "idea.md")
        self.assertEqual(actions[0], "generate-work-item")

    def test_raw_feature_to_complete(self):
        actions = self.scenario(lambda f: f.feature(raw=True), FEATURE)
        self.assertEqual(actions[:3], ["decompose-backlog", "enrich-work-item", "generate-breakdown-work-items"])

    def test_refined_feature_to_complete(self):
        actions = self.scenario(lambda f: f.feature(), FEATURE)
        self.assertEqual(actions[0], "decompose-backlog")

    def test_refined_epic_requires_feature_then_story(self):
        actions = self.scenario(lambda f: f.epic(), EPIC)
        self.assertEqual(actions[:3], ["decompose-backlog", "decompose-backlog", "generate-breakdown-work-items"])

    def test_raw_story_skips_generation_and_decomposition(self):
        self.assertEqual(self.scenario(lambda f: f.story(raw=True))[0:2], ["enrich-work-item", "generate-breakdown-work-items"])

    def test_enriched_story_skips_generation_and_enrichment(self):
        self.assertEqual(self.scenario(lambda f: f.story())[0], "generate-breakdown-work-items")

    def test_existing_raw_tasks_take_only_enrichment(self):
        def prepare(f):
            f.story()
            f.plan()
            for ref in TASKS:
                f.task(ref)
        self.assertEqual(self.scenario(prepare), ["enrich-work-item"] * 4)
        self.assertEqual(self.scenario(prepare, PLAN), ["enrich-work-item"] * 4)
        self.assertEqual(self.scenario(prepare, TASKS[0]), ["enrich-work-item"] * 4)

    def test_partial_enrichment_is_resumed(self):
        def prepare(f):
            f.story()
            f.plan()
            for ref in TASKS:
                f.task(ref, enriched=ref != TASKS[1])
        self.assertEqual(self.scenario(prepare), ["enrich-work-item"])

    def test_complete_set_is_read_only(self):
        def prepare(f):
            f.story()
            f.plan()
            for ref in TASKS:
                f.task(ref, enriched=True)
        self.assertEqual(self.scenario(prepare), [])

    def test_missing_selected_task_is_only_missing_operation(self):
        def prepare(f):
            f.story()
            f.plan()
            for ref in TASKS[:-1]:
                f.task(ref, enriched=True)
        self.assertEqual(self.scenario(prepare), ["generate-breakdown-work-items", "enrich-work-item"])

    def test_no_invented_parent(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fixture(Path(tmp))
            f.story(parent=FEATURE)
            result = f.inspect()
            self.assertEqual(result["status"], "blocked")
            self.assertIn("parent", result["reason"])

    def test_standalone_story_with_yaml_null_parent(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fixture(Path(tmp))
            f.story()
            path = f.root / STORY
            body = path.read_text()
            path.write_text(body.replace("type: ", "parent_id: null\ntype: ", 1))
            self.assertEqual(f.inspect()["skill"], "generate-breakdown-work-items")

    def test_exact_parent_outside_ticket_lane(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fixture(Path(tmp))
            parent = "other-docs/feature-task-counts.md"
            f.ticket(parent, "Feature", FEATURE_BODY)
            f.story(parent=parent)
            self.assertEqual(f.inspect()["skill"], "generate-breakdown-work-items")

    def test_plan_missing_criterion_is_not_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fixture(Path(tmp))
            f.story()
            f.plan(missing_criterion=True)
            self.assertEqual(f.inspect()["inputs"]["missing_criteria"], [AC2])

    def test_placeholder_not_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fixture(Path(tmp))
            f.story()
            f.plan()
            for ref in TASKS:
                f.task(ref, enriched=True, placeholder=(ref == TASKS[0]))
            result = f.inspect()
            self.assertEqual(result["skill"], "auto-fix-artifact")
            self.assertEqual(result["inputs"]["file_path"], TASKS[0])

    def test_open_decisions_do_not_trigger_auto_fix_or_plan_reconciliation(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fixture(Path(tmp))
            f.story()
            f.plan()
            for ref in TASKS:
                f.task(ref, enriched=True)
            for ref in (STORY, PLAN, TASKS[0]):
                path = f.root / ref
                text = path.read_text()
                note = "@TODO (implementation planning): choose the display format."
                # The note must be active content, not historical Original Description.
                text = text.replace("## 📄 Original Description", note + "\n\n## 📄 Original Description") if "## 📄 Original Description" in text else text + "\n" + note
                path.write_text(text)
            self.assertEqual(f.inspect()["status"], "complete", f.inspect())

    def test_unlisted_task_is_not_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fixture(Path(tmp))
            f.story()
            f.plan()
            for ref in TASKS:
                f.task(ref, enriched=True)
            f.task(f"{TICKETS}/task-extra.md", role="delivery", enriched=True)
            self.assertEqual(f.inspect()["status"], "blocked")

    def test_missing_delivery_trace_is_not_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fixture(Path(tmp))
            f.story()
            f.plan()
            for ref in TASKS:
                f.task(ref, enriched=True, coverage_gap=ref == TASKS[0])
            result = f.inspect()
            self.assertEqual(result["skill"], "enrich-work-item")
            self.assertEqual(result["inputs"]["missing_criteria"], [AC2])
            self.assertEqual(result["inputs"]["candidate_tasks"], [TASKS[0]])
            f.task(TASKS[0], enriched=True)
            self.assertEqual(f.inspect()["status"], "complete")

    def test_task_cannot_have_unvalidated_children(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fixture(Path(tmp))
            f.story()
            f.plan()
            for ref in TASKS:
                f.task(ref, enriched=True)
            f.task(f"{TICKETS}/task-illegal-nested.md", role="delivery", parent=TASKS[0])
            result = f.inspect()
            self.assertEqual(result["status"], "blocked")
            self.assertEqual(result["artifact"], TASKS[0])

    def test_feature_coverage_gap_routes_to_existing_decomposition(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fixture(Path(tmp))
            f.ticket(FEATURE, "Feature", FEATURE_BODY.replace("Both totals stay accurate.", "Export all counts to CSV."), child_refs=[STORY])
            f.story(parent=FEATURE)
            f.plan()
            for ref in TASKS:
                f.task(ref, enriched=True)
            result = f.inspect(FEATURE)
            self.assertEqual(result["skill"], "decompose-backlog")
            self.assertEqual(result["inputs"]["existing_children"], [STORY])
            self.assertEqual(result["inputs"]["missing_criteria"], ["Export all counts to CSV."])

    def test_missing_ancestor_cannot_complete_existing_story(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fixture(Path(tmp))
            f.feature(children=[STORY], parent=EPIC)
            f.story(parent=FEATURE)
            f.plan()
            for ref in TASKS:
                f.task(ref, enriched=True)
            result = f.inspect()
            self.assertEqual(result["status"], "blocked")
            self.assertEqual(result["artifact"], FEATURE)

    def test_missing_path_is_not_regenerated(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fixture(Path(tmp))
            self.assertEqual(f.inspect()["status"], "blocked")

    def test_unresolved_identifier_is_not_a_new_idea(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fixture(Path(tmp))
            for reference in ("DAY-001", "12345", "#123"):
                self.assertEqual(f.inspect(reference)["status"], "blocked")

    def test_exact_source_collision(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fixture(Path(tmp))
            ref = "idea:sha256:" + hashlib.sha256(IDEA.encode()).hexdigest()
            f.story(source_ref=ref)
            f.ticket(FEATURE, "Feature", FEATURE_BODY, source_ref=ref)
            self.assertEqual(f.inspect(IDEA, kind="idea")["status"], "blocked")

    def test_changed_idea_file_reconciles_existing_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fixture(Path(tmp))
            path = f.write("idea.md", IDEA)
            f.story(source_ref="idea.md", source_digest=hashlib.sha256(path.read_bytes()).hexdigest())
            f.write("idea.md", IDEA + " Now add a completely different feature.")
            result = f.inspect("idea.md")
            self.assertEqual(result["status"], "blocked")
            self.assertEqual(result["root"], STORY)

    def test_mcp_and_cli_inspect_same_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f = Fixture(root)
            f.story(raw=True)
            engine = OrchestratorEngine(ROOT / "skills", project_root=root,
                                        state_dir=root / ".agile-backlog-toolkit", quiet=True)
            listed = json.loads(process_message(json.dumps({"id": 1, "method": "tools/list"}), engine))
            self.assertIn("inspect-artifact", [tool["name"] for tool in listed["result"]["tools"]])
            call = {"id": 2, "method": "tools/call",
                    "params": {"name": "inspect-artifact", "arguments": {"source": STORY}}}
            result = json.loads(process_message(json.dumps(call), engine))
            data = json.loads(result["result"]["content"][0]["text"])
            self.assertEqual(data, f.inspect())
            self.assertEqual(data["status"], "next")


if __name__ == "__main__":
    unittest.main()
