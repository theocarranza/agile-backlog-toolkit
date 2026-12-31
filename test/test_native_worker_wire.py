"""Real MCP and App Server wire exchange against a deterministic fake native host."""
import io
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import unittest

from test_refinement_driver import Fixture, STORY, PLAN, TASKS

ROOT = Path(__file__).resolve().parents[1]
FAKE = r'''
import json, os, sys
from pathlib import Path
sys.path[:0] = [os.environ["ABT_TEST_ROOT"], os.environ["ABT_TEST_ROOT"] + "/test"]
from test_native_refinement import ScriptWorker
from test_refinement_driver import Fixture
fixture = Fixture.__new__(Fixture)
fixture.root = Path.cwd()
worker = ScriptWorker(fixture)
assert os.environ["AGILE_WORKER_MODE"] == "1"
def send(message):
    print(json.dumps(message), flush=True)
for line in sys.stdin:
    req = json.loads(line)
    method = req["method"]
    if method == "initialized":
        continue
    args = req["params"]
    if method == "initialize":
        send({"id":req["id"], "result":{}})
    elif method == "thread/start":
        assert args["sandbox"] == "read-only"
        assert args["config"]["mcp_servers"]["agile-backlog-toolkit-orchestrator"]["enabled"] is False
        assert args["config"]["mcp_servers"]["agile-backlog-toolkit-orchestrator"]["args"] == ["-m","orchestrator_core","mcp"]
        send({"id":req["id"], "result":{"thread":{"id":"worker-1"}}})
    elif method == "turn/start":
        assert args["threadId"] == "worker-1"
        assert args["sandboxPolicy"] == {"type":"readOnly","networkAccess":False}
        assert args["outputSchema"]["required"] == ["status","summary","writes","question","options","scope_changed"]
        prompt, skill = args["input"]
        assert skill["type"] == "skill"
        assert Path(skill["path"]).is_file()
        assert Path(skill["path"]).parent.name == skill["name"]
        payload = json.loads(prompt["text"].split("Native phase and inputs: ",1)[1])
        assert payload["inputs"]["artifacts_path"] == "AI_Codex"
        result = worker.propose(skill["name"], payload["inputs"], payload["phase"], payload["feedback"])
        with open(os.environ["ABT_TEST_TRACE"],"a") as trace:
            trace.write(json.dumps({"thread":args["threadId"],"skill":skill["name"],"phase":payload["phase"]})+"\n")
        turn = str(req["id"])
        send({"id":req["id"], "result":{"turn":{"id":turn}}})
        send({"method":"item/completed","params":{"threadId":"worker-1","turnId":turn,"item":{"type":"agentMessage","text":json.dumps(result)}}})
        send({"method":"turn/completed","params":{"threadId":"worker-1","turn":{"id":turn,"status":"completed"}}})
    else:
        raise AssertionError(method)
'''

class NativeWireTests(unittest.TestCase):
    def run_wire(self, accept, *, protocol="2025-11-25", capabilities=None, discover=False, review_details=False):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            fixture = Fixture(base / "project")
            fixture.story()
            fake = base / "fake-codex"
            fake.write_text("#!" + sys.executable + "\n" + FAKE)
            fake.chmod(0o700)
            trace = base / "trace"
            env = {**os.environ, "PYTHONPATH":str(ROOT), "ABT_TEST_ROOT":str(ROOT),
                   "ABT_TEST_TRACE":str(trace), "CODEX_PROJECT_ROOT":str(fixture.root),
                   "ORCHESTRATOR_SKILLS_DIR":str(ROOT/"skills"), "AGILE_NATIVE_HOST":"codex",
                   "AGILE_CODEX_EXECUTABLE":str(fake)}
            env.pop("AGILE_WORKER_MODE",None)
            with subprocess.Popen([sys.executable, "-m", "orchestrator_core", "mcp"],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True, env=env, cwd=fixture.root) as process:
                def send(message):
                    process.stdin.write(json.dumps({"jsonrpc":"2.0",**message})+"\n")
                    process.stdin.flush()
                def read():
                    self.assertTrue(select.select([process.stdout],[],[],20)[0], "MCP response timeout")
                    line = process.stdout.readline()
                    self.assertTrue(line,"MCP disconnected")
                    return json.loads(line)
                try:
                    if discover:
                        send({"id":0,"method":"server/discover","params":{"_meta":{
                            "io.modelcontextprotocol/protocolVersion":"2026-07-28",
                            "io.modelcontextprotocol/clientInfo":{"name":"codex-mcp-client","version":"0.179.0"},
                            "io.modelcontextprotocol/clientCapabilities":{"elicitation":{"form":{},"url":{}}}}}})
                        self.assertEqual(read()["error"]["code"],-32601)
                    send({"id":1,"method":"initialize","params":{"protocolVersion":protocol,"capabilities":capabilities or {"elicitation":{"form":{}}}}})
                    self.assertEqual(read()["result"]["protocolVersion"], protocol)
                    send({"method":"notifications/initialized"})
                    send({"id":2,"method":"tools/call","params":{"name":"refine-backlog","arguments":{"source":STORY}}})
                    choice=read()
                    self.assertEqual(choice.get("method"), "elicitation/create",choice)
                    props=choice["params"]["requestedSchema"]["properties"]
                    self.assertEqual(props["selection"]["type"],"array")
                    self.assertEqual(set(props["selection"]["items"]),{"anyOf"})
                    self.assertIn("Breakdown",choice["params"]["message"])
                    self.assertTrue((fixture.root/PLAN).is_file())
                    self.assertFalse(any((fixture.root/task).exists() for task in TASKS))
                    if review_details:
                        original = choice["params"]["requestedSchema"]
                        send({"id":choice["id"],"result":{"action":"accept","content":{"selection":["all","review_details"]}}})
                        details=read()
                        self.assertEqual(details["method"],"elicitation/create")
                        self.assertIn("Proposed details 1/",details["params"]["message"])
                        self.assertFalse(any((fixture.root/task).exists() for task in TASKS))
                        send({"id":details["id"],"result":{"action":"accept","content":{"decision":"return_to_review"}}})
                        choice=read()
                        self.assertEqual(choice["params"]["requestedSchema"],original)
                        self.assertFalse(any((fixture.root/task).exists() for task in TASKS))
                    # An unrelated response must not become this approval.
                    send({"id":"old","result":{"action":"accept","content":{"selection":["all"]}}})
                    send({"method":"notifications/cancelled","params":{"requestId":"old"}})
                    send({"id":choice["id"],"result":{"action":"accept","content":{"selection":["all"]}} if accept else {"action":"decline"}})
                    response=read()
                    self.assertEqual(response["id"],2)
                    result=json.loads(response["result"]["content"][0]["text"])
                    self.assertEqual(result["status"], "complete" if accept else "cancelled",result)
                    self.assertEqual(all((fixture.root/task).exists() for task in TASKS),accept)
                    if accept:
                        rows=[json.loads(line) for line in trace.read_text().splitlines()]
                        self.assertEqual({row["thread"] for row in rows},{"worker-1"})
                        self.assertEqual([row["phase"] for row in rows[:2]],["plan","propose"])
                finally:
                    process.stdin.close()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()

    def test_worker_mode_cannot_call_its_own_orchestrator(self):
        from orchestrator_core.engine import OrchestratorEngine
        from orchestrator_core.mcp_server import process_message
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            fixture=Fixture(Path(tmp));fixture.story()
            engine=OrchestratorEngine(ROOT/"skills",project_root=fixture.root,state_dir=fixture.root/"state",quiet=True)
            with patch.dict(os.environ,{"AGILE_WORKER_MODE":"1"}), patch.object(engine,"run_tool_call",side_effect=AssertionError("Recursive handler ran")):
                listing=json.loads(process_message(json.dumps({"id":1,"method":"tools/list"}),engine))
                self.assertEqual(listing["result"]["tools"],[])
                for name in ("auto-fix-artifact","validate-artifact","generate-breakdown-work-items","refine-backlog"):
                    output=json.loads(process_message(json.dumps({"id":2,"method":"tools/call","params":{"name":name,"arguments":{}}}),engine))
                    self.assertTrue(output["result"]["isError"])
                    self.assertIn("controller owns",output["result"]["content"][0]["text"])

    def test_genuine_host_request_is_not_approved_and_reports_exact_tool(self):
        from orchestrator_core.native_worker import CodexWorker, WorkerFailure
        import time
        worker=CodexWorker(ROOT,ROOT/"skills")
        worker.messages.put({"id":42,"method":"mcpServer/elicitation/request","params":{
            "serverName":"example","_meta":{"tool_name":"external-read"}}})
        with self.assertRaisesRegex(WorkerFailure,"example/external-read.*No worker permission was granted"):
            worker._receive(time.monotonic()+1)

    def test_unqualified_form_clients_fail_before_model_or_writes(self):
        from orchestrator_core.engine import OrchestratorEngine
        from orchestrator_core.mcp_server import serve
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            fixture=Fixture(Path(tmp))
            fixture.story()
            engine=OrchestratorEngine(ROOT/"skills",project_root=fixture.root,state_dir=fixture.root/"state",quiet=True)
            baseline=fixture.snapshot()
            for version,capabilities in (("2025-11-25",{}), ("2025-06-18",{"elicitation":{}})):
                inbound=io.StringIO("\n".join(map(json.dumps,(
                    {"id":1,"method":"initialize","params":{"protocolVersion":version,"capabilities":capabilities}},
                    {"id":2,"method":"tools/call","params":{"name":"refine-backlog","arguments":{"source":STORY}}},
                )))+"\n")
                outbound=io.StringIO()
                with patch.object(engine,"refine_backlog",side_effect=AssertionError("Worker must not start")):
                    serve(engine,inbound,outbound)
                response=json.loads(outbound.getvalue().splitlines()[-1])
                result=json.loads(response["result"]["content"][0]["text"])
                self.assertEqual(result["status"],"blocked",result)
                self.assertEqual(fixture.snapshot(),baseline)

    def test_native_mcp_app_server_accept_and_readback(self):
        self.run_wire(True)

    def test_codex_desktop_negotiated_extension_multiselect(self):
        self.run_wire(True, protocol="2025-06-18", capabilities={
            "elicitation":{"form":{},"url":{}},
            "extensions":{"openai/elicitation":{"form":{}},"openai/form":{}}})

    def test_codex_app_server_legacy_initialize_after_modern_discovery(self):
        self.run_wire(True, protocol="2025-06-18", discover=True,
                      capabilities={"elicitation":{"form":{},"url":{}}})

    def test_optional_detail_navigation_does_not_write_or_change_the_selection(self):
        self.run_wire(True, review_details=True)

    def test_native_mcp_app_server_decline_and_no_task_writes(self):
        self.run_wire(False)
