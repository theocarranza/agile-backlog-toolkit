"""MCP Apps presentation adapter for the existing refinement controller.

The controller still owns native skill dispatch, validation, exact-byte persistence,
and all business rules. Only one suspended, in-memory review can be pending on an
MCP connection. A lost connection discards the unaccepted proposal; re-enter from
the living artifacts. No separate workflow ledger or provider is introduced.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from typing import Any, Callable
from uuid import uuid4

URI = "ui://agile-backlog-toolkit/review-v4.html"
MIME = "text/html;profile=mcp-app"
RESOURCE = {"uri": URI, "name": "Agile backlog review", "mimeType": MIME}
APP_VISIBILITY = {"ui": {"visibility": ["app"]}}
DECISION_TOOL = {
    "name": "refinement-review-decision",
    "description": "Submit the human's decision on the exact pending refinement review. App only.",
    "inputSchema": {"type": "object", "properties": {
        "run_id": {"type": "string"}, "revision": {"type": "string"},
        "answer": {"type": "object"}},
        "required": ["run_id", "revision", "answer"], "additionalProperties": False},
    "annotations": {"destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    "_meta": APP_VISIBILITY,
}
STATE_TOOL = {
    "name": "refinement-review-state",
    "description": "Read the current pending review or terminal outcome; never advances refinement. App only.",
    "inputSchema": {"type": "object", "properties": {"run_id": {"type": "string"}},
                    "required": ["run_id"], "additionalProperties": False},
    "annotations": {"readOnlyHint": True}, "_meta": APP_VISIBILITY,
}


def supports_ui(capabilities: dict) -> bool:
    extensions = capabilities.get("extensions") or {}
    extension = extensions.get("io.modelcontextprotocol/ui", {}) if isinstance(extensions, dict) else {}
    return MIME in extension.get("mimeTypes", ()) if isinstance(extension, dict) else False


def tools_with_ui(tools: list[dict]) -> list[dict]:
    return [*({**t, "_meta": {**t.get("_meta", {}), "ui": {"resourceUri": URI}}}
              if t["name"] == "refine-backlog" else t for t in tools), DECISION_TOOL, STATE_TOOL]


def resource_content() -> dict:
    return {"contents": [{"uri": URI, "mimeType": MIME, "text": Path(__file__).with_name("review_app.html").read_text(encoding="utf-8"),
                          "_meta": {"ui": {"prefersBorder": True}}}]}


def tool_result(result: dict) -> dict:
    # Full, exact documents are available to the component; don't make the model
    # repeat them or assert completion while a human decision is pending.
    status = result.get("status")
    if status == "complete":
        items, plans = len(result.get("work_items", [])), len(result.get("plans", []))
        result = {**result, "completion_notice": (
            f"Native Agile backlog refinement completed: {items} validated work item{'s' if items != 1 else ''} and "
            f"{plans} implementation plan{'s' if plans != 1 else ''} are saved. "
            f"Reviewed root: {result.get('root', '')}. "
            "Recover the existing workflow's current state from the original source and continue from that state. "
            "Do not repeat completed refinement. This notification is not permission to publish or implement."
        )}
    brief = ({"status": "review_required", "stage": result["stage"], "summary": result["summary"],
              "guidance": "The native review component is handling the human decisions asynchronously. "
                          "This is an interim result, not a failure or a completion. "
                          "Invite the user to finish the interactive review; do not claim the component is unavailable "
                          "from this result or repeat the review. Verify the saved result when completion is reported."}
             if status == "review_required" else result)
    return {"structuredContent": result,
            "content": [{"type": "text", "text": json.dumps(brief, ensure_ascii=False)}],
            **({"isError": True} if result.get("status") == "blocked" else {})}


class AppReviewSession:
    """Single-use review capabilities scoped to one native controller invocation."""

    def __init__(self):
        self.run_id: str | None = None
        self.current: dict | None = None
        self._events: Queue = Queue()
        self._answers: Queue = Queue()
        self._thread: Thread | None = None
        self._last: tuple[str, dict, dict] | None = None
        self._key = None

    @property
    def active(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, run: Callable, *, key: str | None = None) -> dict:
        if self.active and key is not None and self._key == key and self.current is not None:
            return self.current
        if self.active:
            # Re-entry does not start a parallel controller on the same connection.
            return {"status": "blocked", "reason": "A review is already in progress",
                    "recovery": "Finish or cancel the existing review before beginning another."}
        self.run_id = uuid4().hex
        self._key = key
        self._events, self._answers = Queue(), Queue()
        self._last, self.current = None, None

        def work():
            try:
                outcome = run(self)
            except Exception as error:
                outcome = {"status": "blocked", "reason": str(error),
                           "recovery": "Retry the same artifact; inspect already saved items."}
            self._events.put({**outcome, "run_id": self.run_id})

        self._thread = Thread(target=work, daemon=True, name="abt-review-controller")
        self._thread.start()
        return self._next()

    def close(self) -> None:
        if self.active and self.current and self.current.get("status") == "review_required":
            self._answers.put(None)
            self._thread.join(timeout=5)

    def _next(self) -> dict:
        # Native worker turns are individually bounded. The host waits for the
        # next substantive review, just as it did for native elicitation.
        self.current = self._events.get()
        return self.current

    def review(self, payload: dict, compact: str, schema: dict, details: str) -> dict | None:
        exact = {"run_id": self.run_id, "review_id": uuid4().hex,
                 **payload, "schema": schema}
        revision = hashlib.sha256(json.dumps(exact, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        self._events.put({"status": "review_required", **exact, "revision": revision})
        # Human review has no execution deadline. The native controller is
        # suspended, and the MCP request has already returned the proposal.
        answer = self._answers.get()
        if answer is None:
            raise RuntimeError("Review connection closed before a decision was recorded")
        return answer

    def __call__(self, message: str, schema: dict) -> dict | None:
        # Every existing decision uses the typed review method. No hidden
        # plaintext fallback may execute a user decision on an Apps connection.
        raise RuntimeError("Native review request lacks a structured presentation")

    def state(self, run_id: str) -> dict:
        if self.run_id != run_id or self.current is None:
            return {"status": "blocked", "reason": "Review connection expired",
                    "recovery": "Re-run refine-backlog with the same source to resume from the saved artifacts."}
        if not self.active and self.current.get("status") == "review_required":
            try:
                self.current = self._events.get_nowait()
            except Empty:
                pass
        return self.current

    def decide(self, run_id: str, revision: str, answer: dict) -> dict:
        state = self.state(run_id)
        if state["status"] == "blocked" and state.get("reason") == "Review connection expired":
            return state
        if self._last is not None and self._last[:2] == (revision, answer):
            return self._last[2]
        if (state.get("status") != "review_required" or state.get("revision") != revision
                or not self.active):
            return {"status": "blocked", "reason": "Stale or already completed review",
                    "recovery": "Refresh the current review; do not retry an obsolete approval."}
        # Validate generic shape before handing the exact choice to the controller.
        fields = state["schema"]["properties"]
        if not isinstance(answer, dict) or not set(answer).issubset(fields):
            return {"status": "blocked", "reason": "Invalid review answer",
                    "recovery": "Use the displayed decision controls."}
        if not all(key in answer for key in state["schema"].get("required", [])):
            return {"status": "blocked", "reason": "Missing review answer", "recovery": "Choose a displayed action."}
        if "decision" in fields:
            choice = answer.get("decision")
            if choice not in ("approve", "request_changes", "decline") or (
                    choice == "request_changes" and (not isinstance(answer.get("feedback"), str) or not answer["feedback"].strip())):
                return {"status": "blocked", "reason": "Invalid review action", "recovery": "Use the displayed approval or change request."}
        elif "selection" in fields:
            chosen = answer.get("selection")
            allowed = {option["const"] for option in fields["selection"]["items"]["anyOf"]} - {"review_details"}
            if (not isinstance(chosen, list) or not chosen or any(not isinstance(value, str) for value in chosen)
                    or len(set(chosen)) != len(chosen) or not set(chosen).issubset(allowed | {"cancel"})
                    or (set(chosen) & {"all", "other", "cancel"} and len(chosen) != 1)
                    or (chosen == ["other"] and (not isinstance(answer.get("other"), str) or not answer["other"].strip()))):
                return {"status": "blocked", "reason": "Invalid Task selection", "recovery": "Select exact displayed Tasks or describe a change."}
        self._answers.put(answer)
        outcome = self._next()
        self._last = (revision, answer, outcome)
        return outcome
