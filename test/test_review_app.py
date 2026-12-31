"""The native controller remains authoritative behind the MCP Apps presentation."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from orchestrator_core.engine import OrchestratorEngine
from orchestrator_core.mcp_server import process_message
from orchestrator_core.native_refinement import NativeRefinement
from orchestrator_core.review_app import AppReviewSession, MIME, URI, supports_ui, tool_result
from test_native_refinement import ScriptWorker
from test_refinement_driver import Fixture, IDEA, STORY, PLAN, TASKS


class ReviewAppTest(unittest.TestCase):
    def test_full_real_controller_review_sequence(self):
        with TemporaryDirectory() as directory:
            fixture = Fixture(Path(directory))
            worker = ScriptWorker(fixture)
            app = AppReviewSession()
            first = app.start(lambda ask: NativeRefinement(fixture.root, worker, ask).run(IDEA, source_kind="idea"))
            self.assertEqual(first["stage"], "hierarchy")
            self.assertEqual(first["status"], "review_required")
            self.assertFalse((fixture.root / STORY).exists())
            self.assertEqual(app.start(lambda _: self.fail("Parallel controller"))["status"], "blocked")
            self.assertEqual(app.decide(first["run_id"], "wrong", {"decision": "approve"})["status"], "blocked")
            self.assertFalse((fixture.root / STORY).exists())
            self.assertEqual(app.decide(first["run_id"], first["revision"], {"decision": "review_details"})["status"], "blocked")
            second = app.decide(first["run_id"], first["revision"], {"decision": "approve"})
            self.assertEqual(second["stage"], "drafts")
            self.assertFalse((fixture.root / STORY).exists())
            # Both live screens show identical proposed bytes. The approval is
            # bound to a unique stage revision, not to a model-supplied title.
            self.assertEqual(first["documents"], second["documents"])
            self.assertNotEqual(first["revision"], second["revision"])
            self.assertEqual(app.decide(first["run_id"], first["revision"], {"decision": "approve"}), second)
            third = app.decide(second["run_id"], second["revision"], {"decision": "approve"})
            self.assertEqual(third["stage"], "refined")
            self.assertTrue((fixture.root / STORY).is_file())
            self.assertFalse((fixture.root / PLAN).exists())
            fourth = app.decide(third["run_id"], third["revision"], {"decision": "approve"})
            self.assertEqual(fourth["stage"], "breakdown")
            self.assertTrue((fixture.root / PLAN).is_file())
            self.assertFalse(any((fixture.root / task).exists() for task in TASKS))
            self.assertTrue(any(d["type"] == "Implementation plan" for d in fourth["documents"]))
            self.assertEqual(app.decide(fourth["run_id"], fourth["revision"], {"selection": ["unknown"]})["status"], "blocked")
            done = app.decide(fourth["run_id"], fourth["revision"], {"selection": ["all"]})
            self.assertEqual(done["status"], "complete", done)
            self.assertEqual(set(done["work_items"]), {STORY, *TASKS})
            self.assertEqual(done["work_item_tree"]["path"], STORY)
            self.assertEqual({c["path"] for c in done["work_item_tree"]["children"]},set(TASKS))
            before = fixture.snapshot()
            self.assertEqual(app.decide(fourth["run_id"], fourth["revision"], {"selection": ["all"]}), done)
            self.assertEqual(fixture.snapshot(), before)
            self.assertEqual(app.state("unrelated")["status"], "blocked")

    def test_cancel_at_draft_keeps_source_and_never_writes(self):
        with TemporaryDirectory() as directory:
            fixture = Fixture(Path(directory))
            before = fixture.snapshot()
            app = AppReviewSession()
            first = app.start(lambda ask: NativeRefinement(fixture.root, ScriptWorker(fixture), ask).run(IDEA, source_kind="idea"))
            second = app.decide(first["run_id"], first["revision"], {"decision": "approve"})
            done = app.decide(second["run_id"], second["revision"], {"decision": "decline"})
            self.assertEqual(done["status"], "cancelled")
            self.assertEqual(fixture.snapshot(), before)

    def test_request_changes_returns_to_same_native_phase_without_writing(self):
        with TemporaryDirectory() as directory:
            fixture = Fixture(Path(directory))
            class Worker(ScriptWorker):
                def __init__(self, f):
                    super().__init__(f)
                    self.feedback = []
                def propose(self, skill, inputs, phase, feedback=None):
                    self.feedback.append(feedback)
                    proposal = super().propose(skill, inputs, phase, feedback)
                    if feedback and feedback.get("requested_review_change"):
                        proposal["summary"] = "Corrected native proposal"
                    return proposal
            worker = Worker(fixture)
            app = AppReviewSession()
            first = app.start(lambda ask: NativeRefinement(fixture.root, worker, ask).run(IDEA, source_kind="idea"))
            second = app.decide(first["run_id"], first["revision"],
                               {"decision": "request_changes", "feedback": "Keep existing tasks usable."})
            self.assertEqual(second["stage"], "hierarchy")
            self.assertNotEqual(first["revision"], second["revision"])
            self.assertEqual(worker.feedback[-1], {"requested_review_change": "Keep existing tasks usable."})
            self.assertFalse((fixture.root / STORY).exists())
            self.assertEqual(app.decide(second["run_id"], second["revision"], {"decision": "decline"})["status"], "cancelled")

    def test_exact_bytes_changed_during_review_are_rejected(self):
        with TemporaryDirectory() as directory:
            fixture = Fixture(Path(directory))
            fixture.story(raw=True)
            app = AppReviewSession()
            first = app.start(lambda ask: NativeRefinement(fixture.root, ScriptWorker(fixture), ask).run(STORY))
            self.assertEqual(first["stage"], "refined")
            with (fixture.root / STORY).open("a") as f:
                f.write("\nConcurrent user change.\n")
            done = app.decide(first["run_id"], first["revision"], {"decision": "approve"})
            self.assertEqual(done["status"], "blocked")
            self.assertIn("changed", done["reason"])
            self.assertFalse((fixture.root / PLAN).exists())

    def test_resource_and_app_only_decision_negotiation(self):
        with TemporaryDirectory() as directory:
            fixture = Fixture(Path(directory))
            engine = OrchestratorEngine(Path(__file__).resolve().parents[1] / "skills",
                project_root=fixture.root,state_dir=fixture.root/"state",quiet=True)
            self.assertFalse(supports_ui({}))
            self.assertTrue(supports_ui({"extensions": {"io.modelcontextprotocol/ui": {"mimeTypes":[MIME]}}}))
            def call(method, params=None, app=None):
                return json.loads(process_message(json.dumps({"id":1,"method":method,"params":params or {}}),engine,app=app))["result"]
            plain=call("tools/list")["tools"]
            self.assertNotIn("_meta", next(t for t in plain if t["name"]=="refine-backlog"))
            app=AppReviewSession()
            tools=call("tools/list",app=app)["tools"]
            self.assertEqual(next(t for t in tools if t["name"]=="refine-backlog")["_meta"]["ui"]["resourceUri"], URI)
            self.assertEqual(next(t for t in tools if t["name"]=="refinement-review-decision")["_meta"]["ui"]["visibility"], ["app"])
            contents=call("resources/read",{"uri":URI},app)["contents"][0]
            self.assertEqual(contents["mimeType"], MIME)
            self.assertIn("ui/initialize", contents["text"])
            result=tool_result({"status":"review_required","stage":"drafts","summary":"Review","documents":[{"content":"example"}]})
            self.assertNotIn("example",result["content"][0]["text"])
            self.assertEqual(result["structuredContent"]["documents"][0]["content"],"example")
