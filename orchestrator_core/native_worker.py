"""Exact native skill invocation via the working Codex App Server transport."""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

NATIVE_ORCHESTRATOR_SERVER = "agile-backlog-toolkit-orchestrator"

RESULT_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "status": {"type": "string", "enum": ["proposal", "clarification", "blocked"]},
        "summary": {"type": "string"},
        "writes": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
            "required": ["path", "content"],
        }},
        "question": {"type": "string"},
        "options": {"type": "array", "items": {"type": "string"}},
        "scope_changed": {"type": "boolean"},
    },
    "required": ["status", "summary", "writes", "question", "options", "scope_changed"],
}


class WorkerFailure(RuntimeError):
    """Actionable boundary failure; not a completed skill."""


def decode_result(text: str) -> dict[str, Any]:
    try:
        result = json.loads(text)
    except (TypeError, ValueError) as error:
        raise WorkerFailure("Native worker did not return a structured result") from error
    required = set(RESULT_SCHEMA["required"])
    if (not isinstance(result, dict) or set(result) != required
            or result["status"] not in ("proposal", "clarification", "blocked")
            or not isinstance(result["summary"], str)
            or not isinstance(result["question"], str)
            or not isinstance(result["scope_changed"], bool)
            or not isinstance(result["options"], list)
            or any(not isinstance(x, str) for x in result["options"])
            or not isinstance(result["writes"], list)
            or any(not isinstance(w, dict) or set(w) != {"path", "content"}
                   or not all(isinstance(v, str) and v.strip() for v in w.values())
                   for w in result["writes"])):
        raise WorkerFailure("Native worker returned an invalid result contract")
    if result["status"] != "proposal" and result["writes"]:
        raise WorkerFailure("A blocked or clarification result cannot authorize artifact writes")
    return result


class CodexWorker:
    """One process per refinement run; native skill authoring stays read-only.

    The user-approved bytes are persisted by ABT's local writer, not by a second
    generative turn that could silently change the accepted proposal.
    """

    def __init__(self, project: Path, skills: Path, executable: str | None = None,
                 *, timeout: float = 240, process_factory: Callable[..., Any] = subprocess.Popen):
        self.project = project.resolve()
        self.skills = skills.resolve()
        self.executable = executable or shutil.which("codex")
        self.timeout = timeout
        self.process_factory = process_factory
        self.process = None
        self.thread_id = None
        self.serial = 0
        self.messages: queue.Queue = queue.Queue()
        self.diagnostics: list[str] = []

    def __enter__(self):
        if not self.executable:
            raise WorkerFailure("Codex CLI is unavailable; install/sign in to the native host before retrying.")
        self.process = self.process_factory(
            [self.executable, "app-server", "--stdio"], cwd=self.project,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, bufsize=1, env={**os.environ, "AGILE_WORKER_MODE": "1"})
        threading.Thread(target=self._read_stderr, daemon=True).start()
        threading.Thread(target=self._read, daemon=True).start()
        try:
            self._call("initialize", {"clientInfo": {"name": "agile-backlog-toolkit", "version": "0.1"},
                                      "capabilities": {"experimentalApi": True}})
            self._send({"method": "initialized"})
            self.thread_id = self._call("thread/start", {
                "cwd": str(self.project), "sandbox": "read-only", "ephemeral": False,
                # The outer ABT controller owns validation and persistence. A
                # child must not invoke its own workflow server recursively.
                "config": {"mcp_servers": {NATIVE_ORCHESTRATOR_SERVER: {
                    "command": sys.executable, "args": ["-m", "orchestrator_core", "mcp"], "enabled": False}}},
            })["thread"]["id"]
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, *_):
        process = self.process
        if process is not None:
            process.stdin.close()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            process.stdout.close()
            process.stderr.close()
        return False

    def _read_stderr(self):
        for line in self.process.stderr:
            self.diagnostics = [*self.diagnostics[-15:], line.lower()[:2000]]

    def _disconnection(self):
        # Return actionable known classes, not raw host logs (which may contain secrets).
        diagnostic = " ".join(self.diagnostics)
        if "unable to open database file" in diagnostic or "readonly database" in diagnostic:
            return "Native App Server cannot open its state database; use a host with a writable native runtime and retry."
        if "not logged in" in diagnostic or "authentication required" in diagnostic:
            return "Native App Server is not signed in; sign in to Codex and retry."
        return "Native App Server disconnected or returned malformed JSON; check the native host startup before retrying."

    def _read(self):
        for line in self.process.stdout:
            try:
                self.messages.put(json.loads(line))
            except ValueError:
                self.messages.put({"invalid": True})
        self.messages.put(None)

    def _send(self, message: dict):
        self.process.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
        self.process.stdin.flush()

    def _receive(self, deadline: float):
        try:
            message = self.messages.get(timeout=max(0, deadline - time.monotonic()))
        except queue.Empty as error:
            raise WorkerFailure("Native worker timed out; inspect the existing artifacts and retry.") from error
        if not isinstance(message, dict) or message.get("invalid"):
            raise WorkerFailure(self._disconnection())
        if "id" in message and "method" in message:
            # No implicit bypass of genuine host permission or interactive requests.
            params = message.get("params") or {}
            meta = params.get("_meta") or {}
            server = params.get("serverName")
            tool = meta.get("tool_name")
            target = "/".join(str(value) for value in (server,tool) if value)[:200]
            detail = f" for {target}" if target else ""
            raise WorkerFailure(f"Native worker requested {message['method']}{detail}; "
                                "this boundary requires host authorization. "
                                "No worker permission was granted.")
        return message

    def _call(self, method: str, params: dict):
        self.serial += 1
        self._send({"id": self.serial, "method": method, "params": params})
        deadline = time.monotonic() + self.timeout
        while True:
            message = self._receive(deadline)
            if message.get("id") == self.serial:
                if "error" in message:
                    raise WorkerFailure(f"{method}: {message['error'].get('message', 'host error')}")
                return message["result"]

    def propose(self, skill: str, inputs: dict[str, Any], phase: str,
                *, feedback: dict | None = None) -> dict[str, Any]:
        path = (self.skills / skill / "SKILL.md").resolve()
        if not path.is_relative_to(self.skills) or not path.is_file():
            raise WorkerFailure(f"Native skill is not installed: {skill}")
        contract = self.skills.parent / "references" / "native-worker-contract.md"
        prompt = (
            f"${skill} Execute this exact native skill as a read-only ABT worker. "
            f"Read and follow the worker-mode contract at {contract}. "
            "Do not write files, request user input yourself, or call ABT orchestrator MCP/CLI operations. "
            "The controller supplies native findings and owns validation and persistence. Return the structured artifact proposal. "
            f"Native phase and inputs: {json.dumps({'phase': phase, 'inputs': inputs, 'feedback': feedback}, ensure_ascii=False)}"
        )
        started = self._call("turn/start", {
            "threadId": self.thread_id,
            "input": [{"type": "text", "text": prompt},
                      {"type": "skill", "name": skill, "path": str(path)}],
            "outputSchema": RESULT_SCHEMA,
            "sandboxPolicy": {"type": "readOnly", "networkAccess": False},
        })
        turn = started["turn"]["id"]
        deadline = time.monotonic() + self.timeout
        final = None
        while True:
            msg = self._receive(deadline)
            params = msg.get("params", {})
            if params.get("threadId") != self.thread_id:
                continue
            if msg.get("method") == "item/completed" and params.get("turnId") == turn:
                item = params.get("item", {})
                if item.get("type") == "agentMessage":
                    final = item.get("text")
            if msg.get("method") == "turn/completed" and params.get("turn", {}).get("id") == turn:
                completed = params["turn"]
                if completed.get("status") != "completed":
                    raise WorkerFailure(f"Native skill turn failed: {completed.get('status')}")
                return decode_result(final)
