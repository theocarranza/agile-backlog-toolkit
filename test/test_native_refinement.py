"""Exercise the real dispatcher, including proposal/decision order, with a scripted worker."""
from pathlib import Path
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from orchestrator_core.native_refinement import NativeRefinement
from orchestrator_core.native_worker import decode_result, WorkerFailure
from orchestrator_core.engine import OrchestratorEngine
from orchestrator_core.mcp_server import process_message
from orchestrator_core.ingest import ingest_file, parse_frontmatter, replace_frontmatter_fields
from test_refinement_driver import (
    Fixture, IDEA, STORY, FEATURE, EPIC, PLAN, TASKS, ROLES, TICKETS
)


def result(writes, *, summary="Native proposal", changed=False):
    return {"status":"proposal","summary":summary,"writes":writes,
            "question":"","options":[],"scope_changed":changed}


def output(fixture, paths):
    return [{"path":p,"content":(fixture.root/p).read_text()} for p in paths]


class ScriptWorker:
    def __init__(self, fixture, *, omit_breakdown=False, empty=False):
        self.fixture=fixture
        self.omit_breakdown=omit_breakdown
        self.empty=empty
        self.events=[]

    def propose(self, skill, inputs, phase, feedback=None):
        self.events.append((skill,phase))
        with tempfile.TemporaryDirectory() as tmp:
            draft=Fixture(Path(tmp))
            live=self.fixture
            if self.empty:
                return result([])
            if skill=="generate-work-item":
                draft.story(raw=True, source_ref=inputs["source_ref"],source_digest=inputs["source_digest"])
                spec="AI_Codex/Specs/task-counts-spec.md"
                draft.write(spec,"# Specification\nShow active and completed counts.")
                return result(output(draft,[STORY,spec]))
            if skill=="enrich-work-item":
                source=inputs.get("source")
                if source==STORY:
                    old=ingest_file(live.root/STORY)
                    draft.story(parent=old.parent_id, source_ref=old.frontmatter.get("source_ref"),
                                source_digest=old.frontmatter.get("source_digest"))
                elif source==FEATURE:
                    old=ingest_file(live.root/FEATURE)
                    draft.feature(parent=old.parent_id,children=old.frontmatter.get("child_refs"))
                    p=draft.root/FEATURE
                    p.write_text(replace_frontmatter_fields(p.read_text(),{k:v for k,v in old.frontmatter.items() if k in ("source_ref","source_digest","refinement_maturity")}))
                    from orchestrator_core.refinement import Ticket, _parent_requirements
                    criteria = _parent_requirements(Ticket(live.root/FEATURE,old))
                    if criteria:
                        body = p.read_text().replace("- [ ] Both totals stay accurate.", "\n".join("- [ ] "+criterion for criterion in criteria))
                        p.write_text(body)
                elif source==EPIC:
                    old=ingest_file(live.root/EPIC)
                    draft.epic(children=old.frontmatter.get("child_refs"))
                elif source in TASKS:
                    draft.task(source,enriched=True)
                    original=ingest_file(live.root/source)
                    p=draft.root/source
                    p.write_text(p.read_text().replace("effort_hours: 1",f"effort_hours: {original.effort_hours:g}"))
                else:
                    raise AssertionError(inputs)
                return result(output(draft,[source]))
            if skill=="decompose-backlog":
                parent=inputs["parent"]
                before=inputs.get("parent_proposal") or (live.root/parent).read_text()
                if parent==EPIC:
                    draft.write(parent,replace_frontmatter_fields(before,{"child_refs":[FEATURE]}));draft.feature(parent=EPIC)
                    return result(output(draft,[EPIC,FEATURE]))
                draft.write(parent,replace_frontmatter_fields(before,{"child_refs":[STORY]}))
                draft.story(parent=FEATURE)
                return result(output(draft,[FEATURE,STORY]))
            if skill=="generate-breakdown-work-items":
                if phase=="plan":
                    draft.plan(selected=None)
                    return result(output(draft,[PLAN]))
                # The worker is not allowed to present a Task proposal before the actual plan exists.
                assert (live.root/PLAN).is_file()
                assert not any((live.root/p).exists() for p in TASKS) or inputs.get("existing_tasks")
                paths=inputs.get("missing_tasks") or list(TASKS)
                if self.omit_breakdown:
                    paths=[p for p in paths if p!=TASKS[-1]]
                for p in paths:
                    draft.task(p)
                return result(output(draft,paths))
            raise AssertionError(skill)


class TestNativeRefinement(unittest.TestCase):
    def scenario(self, setup, source=STORY, kind="path"):
        with tempfile.TemporaryDirectory() as tmp:
            fixture=Fixture(Path(tmp));setup(fixture)
            worker=ScriptWorker(fixture)
            decisions=[]
            def ask(message,schema):
                decisions.append(message)
                if "selection" in schema["properties"]:
                    self.assertTrue((fixture.root/PLAN).is_file())
                    self.assertFalse((fixture.root/TASKS[-1]).exists())
                    self.assertIn("Breakdown",message)
                    return {"selection":["all"]}
                return {"decision":"approve"}
            controller=NativeRefinement(fixture.root,worker,ask)
            value=controller.run(source,source_kind=kind)
            self.assertEqual(value["status"],"complete",value)
            self.assertEqual(set(value["work_items"])-{FEATURE,EPIC},{STORY,*TASKS})
            self.assertEqual(value["plans"],[PLAN])
            before=fixture.snapshot()
            seen=len(worker.events)
            self.assertEqual(controller.run(source,source_kind=kind)["status"],"complete")
            self.assertEqual(fixture.snapshot(),before)
            self.assertEqual(len(worker.events),seen)
            return worker.events,decisions

    def test_live_trial_selection_evidence_repaired_without_new_approval(self):
        """Observed 0.16.2 plan prose/Breakdown checkbox contradicted approved task_refs."""
        from orchestrator_core.refinement import NO_TASK_SELECTION, RECORDED_TASK_SELECTION
        with tempfile.TemporaryDirectory() as tmp:
            fixture=Fixture(Path(tmp))
            fixture.story()
            fixture.plan()
            for path in TASKS:
                fixture.task(path,enriched=True)
            plan=fixture.root/PLAN
            plan.write_text(replace_frontmatter_fields(plan.read_text(),{"task_roles":list(ROLES),"excluded_task_roles":[]})
                            + "\n## Default operational Tasks\n\nTask decomposition will add Staging, Review, and Breakdown after the delivery Tasks. " + NO_TASK_SELECTION + "\n")
            breakdown=fixture.root/TASKS[-1]
            criterion="Confirm the selected Tasks and their relationship to the Story and plan are recorded."
            breakdown.write_text(breakdown.read_text().replace("- [x] Verify the planned Tasks exist","- [ ] "+criterion)
                                 +"\n## Completion evidence\n\n- [ ] "+criterion+"\n")
            historic=breakdown.read_text().split("## 📄 Original Description",1)[1]
            worker=ScriptWorker(fixture)
            def unexpected(*_): self.fail("Existing verified selection must not repeat approval")
            initial=fixture.inspect()
            self.assertEqual(initial["status"],"next")
            self.assertTrue(initial["inputs"]["reconcile_selection_evidence"])
            controller=NativeRefinement(fixture.root,worker,unexpected)
            self.assertEqual(controller.run(STORY,source_kind="path")["status"],"complete")
            self.assertFalse(worker.events)
            self.assertNotIn(NO_TASK_SELECTION,plan.read_text())
            self.assertIn(RECORDED_TASK_SELECTION,plan.read_text())
            self.assertIn("- [x] "+criterion,breakdown.read_text().split("## 📄 Original Description",1)[0])
            self.assertEqual(breakdown.read_text().split("## 📄 Original Description",1)[1],historic)
            before=fixture.snapshot()
            self.assertEqual(controller.run(STORY,source_kind="path")["status"],"complete")
            self.assertEqual(fixture.snapshot(),before)

    def test_selection_note_repair_preserves_quoted_and_historical_content(self):
        from orchestrator_core.refinement import GENERATED_SELECTION_NOTE, reconcile_generated_selection_note
        header="---\ntype: implementation-plan\n---\n\n"
        paragraph="## Default operational Tasks\n\n"+GENERATED_SELECTION_NOTE+"\n"
        quoted="```md\n"+paragraph+"```\n"
        self.assertEqual(reconcile_generated_selection_note(header+quoted),header+quoted)
        self.assertTrue(reconcile_generated_selection_note(header+quoted+"\n"+paragraph).startswith(header+quoted))
        with self.assertRaises(ValueError):
            reconcile_generated_selection_note(header+paragraph+"\n"+paragraph)

    def test_unproven_breakdown_criterion_is_not_completed(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture=Fixture(Path(tmp)); fixture.story(); fixture.plan()
            for path in TASKS: fixture.task(path,enriched=True)
            path=fixture.root/TASKS[-1]
            path.write_text(path.read_text().replace("- [x] Verify the planned Tasks exist","- [ ] Verify external acceptance"))
            before=fixture.snapshot()
            worker=ScriptWorker(fixture)
            controller=NativeRefinement(fixture.root,worker,lambda *_: self.fail("Do not invent approval"))
            result=controller.run(STORY,source_kind="path")
            self.assertEqual(result["status"],"blocked",result)
            self.assertIn("unverified nonstandard",result["reason"])
            self.assertEqual(fixture.snapshot(),before)
            self.assertFalse(worker.events)

    def test_idea_with_one_root_and_task_decision(self):
        events,decisions=self.scenario(lambda f:None,IDEA,"idea")
        self.assertEqual(len(decisions),4)
        self.assertEqual(events[:4],[("generate-work-item","propose"),("enrich-work-item","propose"),
                                       ("generate-breakdown-work-items","plan"),("generate-breakdown-work-items","propose")])

    def test_effective_artifact_root_is_authoritative_and_wrong_lane_recovers(self):
        staging = ".upf-tools/staging/agile"
        for recovers in (True, False):
            with self.subTest(recovers=recovers), tempfile.TemporaryDirectory() as tmp:
                fixture = Fixture(Path(tmp))
                source = "_bmad-output/prd-day-002/prd-day-002.md"
                fixture.write(source, "# Product requirements\n" + IDEA)
                baseline = fixture.snapshot()
                proposals = []
                decisions = []
                class LaneWorker(ScriptWorker):
                    def propose(self, skill, inputs, phase, feedback=None):
                        self_test.assertEqual(inputs["artifacts_path"], staging)
                        self_test.assertEqual(fixture.snapshot(), baseline)
                        proposal = super().propose(skill, inputs, phase, feedback)
                        proposals.append(feedback)
                        if feedback:
                            self_test.assertIn(STORY, feedback["repair"])
                            self_test.assertIn(staging, feedback["repair"])
                            if recovers:
                                return {**proposal, "writes": [
                                    {**item, "path": item["path"].replace("AI_Codex/", staging + "/"),
                                     "content": item["content"].replace("AI_Codex/", staging + "/")}
                                    for item in proposal["writes"]]}
                        return proposal
                self_test = self
                def ask(message, schema):
                    decisions.append(message)
                    self.assertEqual(fixture.snapshot(), baseline)
                    return {"decision": "decline"}
                with patch.dict(os.environ, {"AGILE_WORKFLOW_ARTIFACTS_PATH": str(fixture.root / staging)}):
                    value = NativeRefinement(fixture.root, LaneWorker(fixture), ask).run(source, source_kind="path")
                self.assertEqual(fixture.snapshot(), baseline)
                self.assertFalse((fixture.root / staging).exists())
                if recovers:
                    self.assertEqual(value["status"], "cancelled", value)
                    self.assertEqual(len(proposals), 2)
                    self.assertEqual(len(decisions), 1)
                else:
                    self.assertEqual(value["status"], "blocked", value)
                    self.assertEqual(len(proposals), 3)
                    self.assertEqual(decisions, [])
                    self.assertIn(STORY, value["reason"])
                    self.assertIn(staging, value["reason"])

    def test_full_native_driver_respects_overridden_root_from_prd(self):
        staging = ".upf-tools/staging/agile"
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(Path(tmp))
            source = "_bmad-output/prd-day-002/prd-day-002.md"
            fixture.write(source, "# Product requirements\n" + IDEA)
            approved = fixture.write("AI_Codex/Tickets/Ready/unrelated.md", "# Existing owner artifact")
            stages = []
            class LaneWorker:
                def propose(self, skill, inputs, phase, feedback=None):
                    self_test.assertEqual(inputs["artifacts_path"], staging)
                    stages.append((skill, phase))
                    # Adapt only the scripted test fixture; the real controller
                    # and its paths, validations, decisions and writes are untouched.
                    with tempfile.TemporaryDirectory() as mirror:
                        default = Fixture(Path(mirror))
                        lane = fixture.root / staging
                        for artifact in lane.rglob("*.md"):
                            default.write("AI_Codex/" + artifact.relative_to(lane).as_posix(),
                                          artifact.read_text().replace(staging + "/", "AI_Codex/"))
                        normalized = json.loads(json.dumps(inputs).replace(staging + "/", "AI_Codex/"))
                        proposal = ScriptWorker(default).propose(skill, normalized, phase, feedback)
                        return json.loads(json.dumps(proposal).replace("AI_Codex/", staging + "/"))
            self_test = self
            def ask(message, schema):
                return {"selection": ["all"]} if "selection" in schema["properties"] else {"decision": "approve"}
            with patch.dict(os.environ, {"AGILE_WORKFLOW_ARTIFACTS_PATH": str(fixture.root / staging)}):
                controller = NativeRefinement(fixture.root, LaneWorker(), ask)
                value = controller.run(source, source_kind="path")
                self.assertEqual(value["status"], "complete", value)
                self.assertEqual(set(value["work_items"]), {path.replace("AI_Codex", staging) for path in (STORY, *TASKS)})
                self.assertEqual(value["plans"], [PLAN.replace("AI_Codex", staging)])
                before = fixture.snapshot()
                count = len(stages)
                self.assertEqual(controller.run(source, source_kind="path")["status"], "complete")
                self.assertEqual(fixture.snapshot(), before)
                self.assertEqual(len(stages), count)
            self.assertEqual(list((fixture.root / "AI_Codex").rglob("*.md")), [approved])
            self.assertEqual(approved.read_text(), "# Existing owner artifact")
            self.assertIn(("generate-work-item", "propose"), stages)
            self.assertIn(("enrich-work-item", "propose"), stages)
            self.assertIn(("generate-breakdown-work-items", "plan"), stages)

    def test_worker_clarification_is_retried_without_user_interview(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Fixture(Path(tmp))
            class ClarifyingWorker(ScriptWorker):
                def propose(self, skill, inputs, phase, feedback=None):
                    if skill == "generate-work-item" and not feedback:
                        return {"status":"clarification", "summary":"Open design", "writes":[],
                                "question":"What format should the totals use?", "options":["A","B"],
                                "scope_changed":False}
                    if skill == "generate-work-item":
                        assert "Preserve the unresolved decision" in feedback["repair"]
                        proposal = super().propose(skill,inputs,phase,feedback)
                        for item in proposal["writes"]:
                            if item["path"].endswith("-spec.md"):
                                item["content"] += "\n@TODO (product/design): What format should the totals use?\n"
                        return proposal
                    return super().propose(skill,inputs,phase,feedback)
            questions = []
            def ask(message,schema):
                fields = schema["properties"]
                questions.append(tuple(fields))
                self.assertNotIn("answer",fields)
                return {"selection":["all"]} if "selection" in fields else {"decision":"approve"}
            controller = NativeRefinement(fixture.root,ClarifyingWorker(fixture),ask)
            outcome=controller.run(IDEA,source_kind="idea")
            self.assertEqual(outcome["status"],"complete",outcome)
            self.assertEqual([fields[0] for fields in questions],["decision","decision","decision","selection"])
            self.assertIn("@TODO (product/design)",(fixture.root/"AI_Codex/Specs/task-counts-spec.md").read_text())

    def test_repeated_clarification_fails_without_asking_or_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture=Fixture(Path(tmp))
            class ClarifyingWorker:
                def propose(self,*args,**kwargs):
                    return {"status":"clarification","summary":"Open design","writes":[],
                            "question":"Which display format?","options":[],"scope_changed":False}
            before=fixture.snapshot()
            def unexpected(*args):
                self.fail("User must not receive a product interview")
            outcome=NativeRefinement(fixture.root,ClarifyingWorker(),unexpected).run(IDEA,source_kind="idea")
            self.assertEqual(outcome["status"],"blocked")
            self.assertIn("Which display format?",outcome["reason"])
            self.assertEqual(before,fixture.snapshot())

    def test_raw_story_and_enriched_story(self):
        raw,_=self.scenario(lambda f:f.story(raw=True))
        refined,_=self.scenario(lambda f:f.story())
        self.assertEqual(raw[0],("enrich-work-item","propose"))
        self.assertEqual(refined[0],("generate-breakdown-work-items","plan"))

    def test_raw_and_enriched_feature(self):
        raw,_=self.scenario(lambda f:f.feature(raw=True),FEATURE)
        refined,_=self.scenario(lambda f:f.feature(),FEATURE)
        self.assertEqual(raw[0][0],"decompose-backlog")
        self.assertEqual(refined[0][0],"decompose-backlog")

    def test_epic(self):
        events,_=self.scenario(lambda f:f.epic(),EPIC)
        self.assertEqual([a for a,b in events[:2]],["decompose-backlog","decompose-backlog"])

    def test_recovery_does_not_repeat_task_selection(self):
        def setup(f):
            f.story();f.plan()
            for path in TASKS[:-1]:
                f.task(path,enriched=True)
        events,decisions=self.scenario(setup)
        self.assertEqual(decisions,[])
        self.assertEqual(events,[("generate-breakdown-work-items","propose"),("enrich-work-item","propose")])

    def test_missing_breakdown_rejected_before_user_sees_proposal(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=Fixture(Path(tmp));f.story()
            w=ScriptWorker(f,omit_breakdown=True)
            def ask(*_): self.fail("Incomplete proposal reached the user")
            r=NativeRefinement(f.root,w,ask).run(STORY)
            self.assertEqual(r["status"],"blocked",r)
            self.assertIn("operational Tasks",r["reason"])
            self.assertTrue((f.root/PLAN).is_file())
            self.assertFalse(any((f.root/task).exists() for task in TASKS))

    def test_worker_repairs_missing_role_before_first_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=Fixture(Path(tmp));f.story()
            class RepairWorker(ScriptWorker):
                def propose(self,skill,inputs,phase,feedback=None):
                    if feedback and feedback.get("repair"):
                        self.omit_breakdown=False
                    return super().propose(skill,inputs,phase,feedback)
            w=RepairWorker(f,omit_breakdown=True)
            calls=[]
            def ask(message,schema):
                calls.append(message)
                self.assertIn("Breakdown",message)
                self.assertFalse(any((f.root/task).exists() for task in TASKS))
                return {"selection":["all"]}
            r=NativeRefinement(f.root,w,ask).run(STORY)
            self.assertEqual(r["status"],"complete",r)
            self.assertEqual(len(calls),1)
            self.assertEqual(w.events.count(("generate-breakdown-work-items","propose")),2)

    def test_worker_repairs_missing_provider_before_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture=Fixture(Path(tmp));fixture.story()
            class MissingProviderWorker(ScriptWorker):
                def propose(self, skill, inputs, phase, feedback=None):
                    proposal=super().propose(skill,inputs,phase,feedback)
                    if skill=="generate-breakdown-work-items" and phase=="propose" and not feedback:
                        proposal["writes"][0]["content"]=proposal["writes"][0]["content"].replace('provider: "local"\n',"")
                    if feedback:
                        assert "provider" in feedback["repair"]
                    return proposal
            worker=MissingProviderWorker(fixture)
            decisions=[]
            def ask(message,schema):
                assert not any((fixture.root/task).exists() for task in TASKS)
                decisions.append(message)
                return {"selection":["all"]}
            outcome=NativeRefinement(fixture.root,worker,ask).run(STORY)
            self.assertEqual(outcome["status"],"complete",outcome)
            self.assertEqual(len(decisions),1)
            self.assertEqual(worker.events.count(("generate-breakdown-work-items","propose")),2)

    def test_decomposition_validation_repaired_before_approval(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture=Fixture(Path(tmp));fixture.epic()
            class WrongFeatureWorker(ScriptWorker):
                def propose(self,skill,inputs,phase,feedback=None):
                    proposal=super().propose(skill,inputs,phase,feedback)
                    if skill=="decompose-backlog" and not feedback:
                        for item in proposal["writes"]:
                            if item["path"]==FEATURE:
                                item["content"]=item["content"].replace("✅ Success Criteria","✅ Acceptance Criteria")
                    return proposal
            worker=WrongFeatureWorker(fixture)
            approvals=[]
            controller=NativeRefinement(fixture.root,worker,lambda m,s: approvals.append(m) or {"decision":"approve"})
            controller.artifacts=fixture.root/"AI_Codex"
            controller._ordinary("decompose-backlog",{"parent":EPIC,"expected_child_type":"Feature","existing_children":[]})
            self.assertEqual(len(worker.events),4)
            self.assertEqual(len(approvals),2)
            self.assertTrue((fixture.root/FEATURE).exists())

    def test_coverage_only_child_repair_preserves_parent_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture=Fixture(Path(tmp));fixture.feature(children=[STORY]);fixture.story(parent=FEATURE)
            parent_before=(fixture.root/FEATURE).read_bytes()
            class CoverageWorker(ScriptWorker):
                def propose(self,skill,inputs,phase,feedback=None):
                    original=(fixture.root/STORY).read_text()
                    return result([{"path":STORY,"content":original.replace("## 🔧 Technical Notes","- [ ] Both totals stay accurate.\n\n## 🔧 Technical Notes")}])
            controller=NativeRefinement(fixture.root,CoverageWorker(fixture),lambda *_: self.fail("No repeated approval"))
            controller.artifacts=fixture.root/"AI_Codex"
            controller._ordinary("decompose-backlog",{"parent":FEATURE,"expected_child_type":"User Story",
                "existing_children":[STORY],"missing_criteria":["Both totals stay accurate."],"preserve_path":True})
            self.assertEqual((fixture.root/FEATURE).read_bytes(),parent_before)
            self.assertIn("Both totals stay accurate.",(fixture.root/STORY).read_text())

    def test_compact_review_keeps_item_list_and_full_details_available(self):
        from orchestrator_core.native_refinement import (Change, _compact_proposal_text,
            _proposal_text, _detail_pages, snapshot)
        with tempfile.TemporaryDirectory() as tmp:
            f=Fixture(Path(tmp));f.story()
            artifacts=f.root/"AI_Codex"
            with tempfile.TemporaryDirectory() as draftdir:
                draft=Fixture(Path(draftdir))
                changes=[]
                for path in TASKS:
                    draft.task(path,enriched=True)
                    content=(draft.root/path).read_text()+"\n"+"Original historical detail. "*300
                    changes.append(Change(f.root/path,content,None))
            changes=tuple(changes)
            compact=_compact_proposal_text(f.root,"Review these Tasks",changes)
            details=_proposal_text(f.root,"Review these Tasks",changes)
            self.assertLessEqual(len(compact),1400)
            self.assertIn("Breakdown",compact)
            self.assertNotIn("Original historical detail",compact)
            self.assertGreater(len(details),len(compact)*4)
            self.assertEqual("".join(_detail_pages(details)),details)
            self.assertTrue(all(len(page)<=1100 for page in _detail_pages(details)))
            # Details are navigation only. No files are written or approvals
            # implied until the one final, actual scope approval.
            before=snapshot(artifacts)
            answers=iter([{"decision":"review_details"},{"decision":"return_to_review"},{"decision":"approve"}])
            seen=[]
            def ask(message,schema):
                self.assertEqual(snapshot(artifacts),before)
                seen.append(message)
                return next(answers)
            controller=NativeRefinement(f.root,None,ask);controller.artifacts=artifacts
            controller._approve("Review these Tasks",changes,before)
            self.assertEqual(len(seen),3)
            self.assertEqual(seen[0],seen[-1])
            self.assertIn("Proposed details 1/",seen[1])
            self.assertEqual(snapshot(artifacts),before)

    def test_cancel_never_writes_tasks(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=Fixture(Path(tmp));f.story()
            r=NativeRefinement(f.root,ScriptWorker(f),lambda *_:None).run(STORY)
            self.assertEqual(r["status"],"cancelled",r)
            self.assertFalse(any((f.root/task).exists() for task in TASKS))

    def test_stale_plan_rejects_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=Fixture(Path(tmp));f.story()
            def ask(*_):
                with (f.root/PLAN).open("a") as p:p.write("\nNew change while waiting.\n")
                return {"selection":["all"]}
            r=NativeRefinement(f.root,ScriptWorker(f),ask).run(STORY)
            self.assertEqual(r["status"],"blocked",r)
            self.assertIn("changed while selection",r["reason"])
            self.assertFalse(any((f.root/task).exists() for task in TASKS))

    def test_empty_worker_is_failure_not_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=Fixture(Path(tmp));f.story()
            r=NativeRefinement(f.root,ScriptWorker(f,empty=True),lambda *_:self.fail("Unexpected approval")).run(STORY)
            self.assertEqual(r["status"],"blocked",r)
            self.assertFalse((f.root/PLAN).exists())

    def test_tool_is_unique_and_instruction_output_is_not_successful_execution(self):
        repo=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            f=Fixture(Path(tmp))
            engine=OrchestratorEngine(repo/"skills",project_root=f.root,state_dir=f.root/"state",quiet=True)
            listed=json.loads(process_message(json.dumps({"id":1,"method":"tools/list"}),engine))
            names=[x["name"] for x in listed["result"]["tools"]]
            self.assertEqual(names.count("refine-backlog"),1)
            raw=engine.run_tool_call("generate-work-item",{"source":IDEA})
            self.assertEqual(json.loads(raw.to_mcp_content()[0]["text"])["status"],"instructions")

    def test_subset_requires_explicit_omission_and_persists_exact_roles(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=Fixture(Path(tmp));f.story()
            selected=[TASKS[0],TASKS[2],TASKS[3]]
            def reject_omission(*_): return {"selection":selected}
            r=NativeRefinement(f.root,ScriptWorker(f),reject_omission).run(STORY)
            self.assertEqual(r["status"],"blocked",r)
            self.assertFalse(any((f.root/task).exists() for task in TASKS))
            def select(*args):
                schema=args[1]
                self.assertEqual(schema["properties"]["selection"]["type"],"array")
                return {"selection":selected,"confirm_omissions":True}
            r=NativeRefinement(f.root,ScriptWorker(f),select).run(STORY)
            self.assertEqual(r["status"],"complete",r)
            meta,_=parse_frontmatter((f.root/PLAN).read_text())
            self.assertEqual(meta["task_refs"],selected)
            self.assertEqual(meta["task_roles"],["delivery","review","breakdown"])
            self.assertEqual(meta["excluded_task_roles"],["staging"])
            self.assertFalse((f.root/TASKS[1]).exists())
            self.assertEqual(set(r["work_items"]),{STORY,*selected})

    def test_invalid_or_late_selection_cannot_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=Fixture(Path(tmp));f.story()
            for invalid in ({"selection":["all",TASKS[0]]},{"selection":["unexpected-task"]},
                            {"selection":[TASKS[0],TASKS[0]]}, {"selection":["other"],"other":""}):
                r=NativeRefinement(f.root,ScriptWorker(f),lambda *_:invalid).run(STORY)
                self.assertEqual(r["status"],"blocked",r)
                self.assertFalse(any((f.root/task).exists() for task in TASKS))

    def test_lost_final_response_reinspect_does_not_write_or_ask_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=Fixture(Path(tmp));f.story()
            w=ScriptWorker(f)
            r=NativeRefinement(f.root,w,lambda *_:{"selection":["all"]}).run(STORY)
            self.assertEqual(r["status"],"complete",r)
            before=f.snapshot()
            retry=ScriptWorker(f)
            r=NativeRefinement(f.root,retry,lambda *_:self.fail("Repeated accepted decision")).run(STORY)
            self.assertEqual(r["status"],"complete",r)
            self.assertFalse(retry.events)
            self.assertEqual(f.snapshot(),before)

    def test_invalid_structured_result_is_rejected(self):
        for value in ("instructions","{}",'{"status":"completed"}'):
            with self.assertRaises(WorkerFailure): decode_result(value)
        with self.assertRaises(WorkerFailure):
            decode_result(json.dumps({**result([]),"status":"blocked","writes":[{"path":"x","content":"y"}]}))


if __name__=="__main__":
    unittest.main()
