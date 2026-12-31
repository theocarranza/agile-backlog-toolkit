#!/usr/bin/env python3
"""Qualify actual installed ABT workers using a synthetic interactive MCP client.

The fixtures and choices are disposable test data, never real user approvals.
The signed-in native host is real; the client is a test harness, not a UI renderer.
No host credentials are copied or installed. Run explicitly, not in CI.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import threading
import tomllib

from qualify_refinement import ROOT, CASES, prepare, work_snapshot
from test_refinement_driver import Fixture, IDEA

ENTRIES = (*CASES, "inline-idea", "open-decisions", "feature-idea")


def choose(properties: dict, message: str) -> dict:
    if "selection" in properties:
        assert properties["selection"]["type"] == "array" and "Breakdown" in message
        return {"selection": ["all"]}
    if "decision" in properties:
        return {"decision": "approve"}
    if "answer" in properties:
        raise RuntimeError("Unexpected product or technical clarification")
    raise RuntimeError("Unexpected native question schema")


def qualify(workspace: Path, case: str, timeout: int, *, mcp_app: bool = False) -> dict:
    project, evidence = workspace / case, workspace / (case + "-evidence")
    evidence.mkdir()
    if case == "inline-idea":
        project.mkdir()
        Fixture(project)
        source = IDEA + " Include the full task list and update totals on status change."
    elif case == "open-decisions":
        project.mkdir()
        fixture = Fixture(project)
        source = "idea.md"
        fixture.write(source, "# Story: Manage a task due date\n\nAdd, edit and clear an optional due date. Tasks without due dates continue to work.\n\n## Acceptance criteria\n- [ ] Users can add, edit and clear an optional due date.\n- [ ] Existing tasks without a due date remain usable.\n\n## Open decisions\n- @TODO (product/design): Choose the date display format.\n- @TODO (implementation planning): Choose the date storage representation.\n")
    elif case == "feature-idea":
        project.mkdir()
        fixture = Fixture(project)
        source = "idea.md"
        fixture.write(source, "# Feature request: Add due dates\n\nGive tasks an optional due date and find overdue tasks.\n\n## Acceptance criteria\n- [ ] Users can add, edit and clear an optional due date.\n- [ ] Existing tasks without a due date remain usable.\n- [ ] Show incomplete tasks whose due date precedes the user's local calendar day.\n\n## Open decisions\n- @TODO (product/design): Choose the date display format.\n- @TODO (implementation planning): Choose the date storage representation.\n")
    else:
        source = prepare(project, case)
    home = evidence / "home"
    (home / ".codex").mkdir(parents=True)
    install_env = {**os.environ, "HOME": str(home), "CODEX_HOME": str(home / ".codex"),
                   "AGENTS_HOME": str(home / ".agents")}
    installed = subprocess.run([sys.executable, str(ROOT / "scripts/install.py"),
        "--project-dir", str(project), "--install-dir", str(evidence / "installed"),
        "--target", "codex", "--provider", "local", "--artifacts-path", "AI_Codex", "--yes"],
        env=install_env, capture_output=True, text=True, timeout=120)
    (evidence / "install.log").write_text(installed.stdout + installed.stderr, encoding="utf-8")
    if installed.returncode:
        return {"case": case, "status": "blocked", "reason": "candidate installation failed"}
    server = tomllib.loads((project / ".codex/config.toml").read_text())["mcp_servers"][
        "agile-backlog-toolkit-orchestrator"]
    env = {**os.environ, **server["env"]}
    env.pop("AGILE_WORKER_MODE", None)
    env.pop("ORCHESTRATOR_SKILLS_DIR", None)
    before = work_snapshot(project)
    messages: queue.Queue = queue.Queue()
    with (evidence / "mcp-wire.jsonl").open("w", encoding="utf-8") as wire, \
            (evidence / "stderr.log").open("w", encoding="utf-8") as errors, \
            subprocess.Popen([server["command"], *server["args"]], cwd=project, env=env,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, text=True,
                bufsize=1) as process:
        def pump():
            try:
                for line in process.stdout:
                    messages.put(json.loads(line))
            finally:
                messages.put(None)
        threading.Thread(target=pump, daemon=True).start()
        def send(message):
            message = {"jsonrpc": "2.0", **message}
            wire.write(json.dumps({"direction": "send", "message": message}) + "\n")
            wire.flush()
            process.stdin.write(json.dumps(message) + "\n")
            process.stdin.flush()
        def receive():
            message = messages.get(timeout=timeout)
            wire.write(json.dumps({"direction": "receive", "message": message}) + "\n")
            wire.flush()
            if message is None:
                raise RuntimeError("MCP disconnected")
            return message
        def call(identifier, tool, arguments):
            send({"id": identifier, "method": "tools/call",
                  "params": {"name": tool, "arguments": arguments}})
            decisions = 0
            while True:
                message = receive()
                if message.get("method") == "elicitation/create":
                    params = message["params"]
                    content = choose(params["requestedSchema"]["properties"], params["message"])
                    decisions += 1
                    send({"id": message["id"], "result": {"action": "accept", "content": content}})
                elif message.get("id") == identifier:
                    if "error" in message:
                        raise RuntimeError(message["error"])
                    return (message["result"].get("structuredContent") or json.loads(message["result"]["content"][0]["text"])), decisions
        try:
            capabilities = {"elicitation": {"form": {}}}
            if mcp_app:
                capabilities["extensions"] = {"io.modelcontextprotocol/ui": {"mimeTypes": ["text/html;profile=mcp-app"]}}
            send({"id": 1, "method": "initialize", "params": {
                "protocolVersion": "2025-11-25", "capabilities": capabilities}})
            assert receive()["result"]["protocolVersion"] == "2025-11-25"
            send({"method": "notifications/initialized"})
            args = {"source": source, "source_kind": "idea" if case == "inline-idea" else "path"}
            result, decisions = call(2, "refine-backlog", args)
            stages = []
            if mcp_app:
                if decisions:
                    raise RuntimeError("UI host unexpectedly received a plaintext native question")
                send({"id": 1000, "method": "resources/read", "params": {"uri": "ui://agile-backlog-toolkit/review-v3.html"}})
                resource = receive()["result"]["contents"][0]
                assert resource["mimeType"] == "text/html;profile=mcp-app"
                while result["status"] == "review_required":
                    stages.append(result["stage"])
                    if case == "feature-idea" and len(stages) == 1:
                        assert stages[0] == "hierarchy"
                        assert any(doc["type"] == "Feature" and doc["proposed"] for doc in result["documents"])
                        assert any(doc["type"] == "User Story" and doc["proposed"] for doc in result["documents"])
                        assert work_snapshot(project) == before, "Hierarchy proposal wrote draft files before approval"
                    assert result["documents"] and len(result["revision"]) == 64
                    fields = result["schema"]["properties"]
                    answer = {"selection": ["all"]} if "selection" in fields else {"decision": "approve"}
                    result, extra = call(1001 + decisions, "refinement-review-decision", {
                        "run_id": result["run_id"], "revision": result["revision"], "answer": answer})
                    if extra:
                        raise RuntimeError("UI decision unexpectedly invoked plaintext elicitation")
                    decisions += 1
            after = work_snapshot(project)
            inspected, _ = call(3, "inspect-artifact", args)
            record = {"case": case, "status": result["status"], "result": result, "decisions": decisions,
                      "readback": inspected, "before": before, "after": after, "review_stages": stages}
            if result["status"] == "complete":
                repeated, repeated_decisions = call(4, "refine-backlog", args)
                if case == "feature-idea" and mcp_app and (stages[:3] != ["hierarchy", "drafts", "refined"] or any(stage != "breakdown" for stage in stages[3:])):
                    record["status"] = "failed"
                    record["reason"] = "New Feature review stages were not in the agreed order"
                record["reentry"] = repeated
                record["reentry_decisions"] = repeated_decisions
                if case in ("open-decisions", "feature-idea"):
                    pending = ("Choose the date display format", "Choose the date storage representation")
                    docs = [project / p for p in [*result["work_items"], *result["plans"]]]
                    notes = [path.read_text().split("## 📄 Original Description")[0] for path in docs]
                    record["open_decisions_preserved"] = all(
                        any("@TODO" in line and question in line for doc in notes for line in doc.splitlines())
                        for question in pending)
                    if not record["open_decisions_preserved"]:
                        record["status"] = "failed"
                        record["reason"] = "Open decisions were dropped or silently resolved"
                if (inspected["status"] != "complete" or repeated["status"] != "complete"
                        or repeated_decisions != 0 or work_snapshot(project) != after):
                    record["status"] = "failed"
                    record["reason"] = "completion or idempotent re-entry was not verified"
            return record
        except (queue.Empty, RuntimeError, AssertionError, OSError, ValueError, KeyError) as error:
            return {"case": case, "status": "blocked", "reason": str(error) or type(error).__name__}
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=10)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--case", choices=ENTRIES, action="append")
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--mcp-app", action="store_true", help="Use the real MCP Apps review protocol with synthetic test-only decisions.")
    args = parser.parse_args()
    if not shutil.which("codex"):
        parser.error("A signed-in native Codex CLI must be on PATH")
    directory = args.work_dir.resolve()
    directory.mkdir(parents=True, exist_ok=False)
    results = []
    for case in args.case or ENTRIES:
        result = qualify(directory, case, args.timeout, mcp_app=args.mcp_app)
        results.append(result)
        (directory / "results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False))
        print(case, result["status"], flush=True)
        if result["status"] != "complete":
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
