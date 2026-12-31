from __future__ import annotations

import json
import os
import sys
from pathlib import Path
import uuid

from .engine import OrchestratorEngine
from .native_worker import NATIVE_ORCHESTRATOR_SERVER
from . import review_app

INSPECT_ARTIFACT_TOOL = {
    "name": "inspect-artifact",
    "description": "Read the local backlog artifacts and report the first unfinished native refinement skill, completion, or actionable failure. Never writes or advances a separate workflow state.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "source": {"type": "string", "description": "Idea text or local Markdown artifact path"},
            "source_kind": {"type": "string", "enum": ["auto", "idea", "path"], "default": "auto"},
            "destination": {"type": "string", "description": "Destination (defaults to configured provider)"},
        },
        "required": ["source"],
    },
}


REFINE_BACKLOG_TOOL_NAME = "refine-backlog"


def default_skills_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "skills"


def resolve_skills_dir() -> Path:
    env = os.environ.get("ORCHESTRATOR_SKILLS_DIR", "").strip()
    if env:
        path = Path(env)
        return path.resolve()
    return default_skills_dir()


def resolve_project_root() -> Path:
    for key in ("CODEX_PROJECT_ROOT", "CURSOR_PROJECT_DIR", "CLAUDE_PROJECT_DIR"):
        value = os.environ.get(key, "").strip()
        if value:
            return Path(value)
    return Path.cwd()


def resolve_state_dir(project_root: Path) -> Path:
    """`.agile-backlog-toolkit/` -- the plugin's own state directory, never a user location."""
    from .project_config import plugin_dir

    return plugin_dir(project_root)


def process_message(line: str, engine: OrchestratorEngine, refine=None, app=None) -> str:
    try:
        msg = json.loads(line)
    except json.JSONDecodeError:
        return ""
    if not isinstance(msg, dict) or "id" not in msg or "method" not in msg:
        return ""
    msg_id = msg["id"]
    method = msg["method"]
    response: dict = {"jsonrpc": "2.0", "id": msg_id}
    try:
        if method == "initialize":
            response["result"] = {
                "protocolVersion": msg.get("params", {}).get("protocolVersion", "2024-11-05")
                if msg.get("params", {}).get("protocolVersion") in {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}
                else "2025-11-25",
                "capabilities": {"tools": {}, **({"resources": {}, "extensions": {"io.modelcontextprotocol/ui": {"mimeTypes": [review_app.MIME]}}} if app else {})},
                "serverInfo": {"name": NATIVE_ORCHESTRATOR_SERVER, "version": "0.1.0"},
            }
        elif method == "tools/list":
            response["result"] = {"tools": [] if os.environ.get("AGILE_WORKER_MODE") == "1"
                                  else review_app.tools_with_ui([*engine.list_tools(), INSPECT_ARTIFACT_TOOL]) if app else [*engine.list_tools(), INSPECT_ARTIFACT_TOOL]}
        elif method == "resources/list" and app:
            response["result"] = {"resources": [review_app.RESOURCE]}
        elif method == "resources/templates/list" and app:
            response["result"] = {"resourceTemplates": []}
        elif method == "resources/read" and app:
            if msg.get("params", {}).get("uri") != review_app.URI:
                raise ValueError("Unknown review resource")
            response["result"] = review_app.resource_content()
        elif method == "tools/call" and os.environ.get("AGILE_WORKER_MODE") == "1":
            response["result"] = {"isError": True, "content": [{"type": "text", "text": (
                "ABT controller owns native validation and persistence. "
                "The read-only worker must return the structured artifact proposal or clarification.")}]}
        elif method == "tools/call":
            params = msg.get("params", {})
            name = params.get("name")
            args = params.get("arguments") or {}
            if app and name == review_app.DECISION_TOOL["name"]:
                response["result"] = review_app.tool_result(app.decide(**args))
            elif app and name == review_app.STATE_TOOL["name"]:
                response["result"] = review_app.tool_result(app.state(**args))
            elif app and app.active and name != INSPECT_ARTIFACT_TOOL["name"] and name != REFINE_BACKLOG_TOOL_NAME:
                response["result"] = review_app.tool_result({"status": "blocked", "reason": "Refinement review in progress", "recovery": "Finish the pending native review before modifying artifacts."})
            elif name == REFINE_BACKLOG_TOOL_NAME:
                result = (refine(args) if refine else {
                    "status": "blocked", "reason": "Native host interaction is unavailable",
                    "recovery": "Invoke native refinement through an initialized MCP connection."})
                response["result"] = review_app.tool_result(result) if app else {
                    "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, indent=2)}],
                    **({"isError": True} if result.get("status") == "blocked" else {}),
                }
            elif name == INSPECT_ARTIFACT_TOOL["name"]:
                from .refinement import inspect_artifact

                result = inspect_artifact(
                    engine.project_root, args["source"],
                    source_kind=args.get("source_kind", "auto"),
                    destination=args.get("destination"),
                )
                response["result"] = {
                    "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, indent=2)}],
                }
            else:
                result = engine.run_tool_call(name, args)
                response["result"] = {
                    "content": result.to_mcp_content(),
                    **({} if result.ok else {"isError": True}),
                }
        elif method == "ping":
            response["result"] = {}
        elif method == "notifications/initialized":
            return ""
        else:
            response["error"] = {"code": -32601, "message": f"Method not found: {method}"}
    except Exception as exc:
        response["error"] = {"code": -32603, "message": str(exc)}
    return json.dumps(response)


def main() -> None:
    project_root = resolve_project_root()
    skills_dir = resolve_skills_dir()
    state_dir = resolve_state_dir(project_root)
    engine = OrchestratorEngine(
        skills_dir,
        project_root=project_root,
        state_dir=state_dir,
        quiet=True,
    )
    serve(engine, sys.stdin, sys.stdout)


def supports_multiselect(version: str, capabilities: dict, native_discovery: bool = False) -> bool:
    # Current Codex Desktop offers the typed modern form extension even when
    # its MCP client falls back to the older base protocol during initialize.
    extensions = capabilities.get("extensions") or {}
    native_form = extensions.get("openai/elicitation", {}) if isinstance(extensions, dict) else {}
    return version == "2025-11-25" or native_discovery or (isinstance(native_form, dict) and "form" in native_form)


def serve(engine: OrchestratorEngine, reader, writer) -> None:
    """MCP session owns native elicitation, not the agent or workflow core."""
    capabilities: dict = {}
    protocol_version = "2024-11-05"
    active_request = None
    native_discovery = False
    app = None

    def send(payload: dict) -> None:
        writer.write(json.dumps({"jsonrpc": "2.0", **payload}, ensure_ascii=False) + "\n")
        writer.flush()

    def ask(message: str, schema: dict) -> dict | None:
        if any(field.get("type") == "array" for field in schema.get("properties", {}).values()) and not supports_multiselect(protocol_version, capabilities, native_discovery):
            from .native_worker import WorkerFailure
            raise WorkerFailure("Host negotiated an older MCP protocol without multi-select elicitation; use a compatible interactive host.")
        request_id = "abt-choice-" + uuid.uuid4().hex
        send({"id": request_id, "method": "elicitation/create",
              "params": {"message": message, "requestedSchema": schema}})
        for raw in reader:
            try:
                reply = json.loads(raw)
            except ValueError:
                continue
            if reply.get("id") == request_id and "method" not in reply:
                result = reply.get("result", {})
                if "error" in reply:
                    from .native_worker import WorkerFailure
                    raise WorkerFailure("Native MCP elicitation failed; verify host question capability.")
                content = result.get("content")
                return content if result.get("action") == "accept" and isinstance(content, dict) else None
            if reply.get("method") == "ping":
                send({"id": reply["id"], "result": {}})
            elif reply.get("method") == "notifications/cancelled":
                if reply.get("params", {}).get("requestId") in (request_id, active_request):
                    return None
            elif "id" in reply and "method" in reply:
                send({"id": reply["id"], "error": {"code": -32000, "message": "Native refinement is awaiting a user decision."}})
        return None

    def refine(args: dict) -> dict:
        # Completed read-only re-entry does not require an interactive capability.
        from .refinement import inspect_artifact
        initial = inspect_artifact(engine.project_root, args.get("source", ""),
                                   source_kind=args.get("source_kind", "auto"),
                                   destination=args.get("destination"))
        if initial["status"] != "next":
            return initial
        if app:
            return app.start(lambda presentation: engine.refine_backlog(args, presentation),
                             key=json.dumps(args, sort_keys=True, ensure_ascii=False))
        modes = capabilities.get("elicitation")
        if not isinstance(modes, dict) or (modes and "form" not in modes):
            return {"status": "blocked", "reason": "Host did not declare native MCP elicitation",
                    "recovery": "Open a trusted interactive host session with native question controls; no artifacts were changed."}
        if not supports_multiselect(protocol_version, capabilities, native_discovery):
            return {"status": "blocked", "reason": "Host MCP protocol does not support native Task multi-select",
                    "recovery": "Use a host with MCP 2025-11-25 form support; no artifacts were changed."}
        return engine.refine_backlog(args, ask)

    for line in reader:
        if not line.strip():
            continue
        try:
            msg = json.loads(line)
            if msg.get("method") == "server/discover":
                # Codex 0.179 advertises a newer discovery protocol and native
                # forms before falling back to the legacy initialize handshake.
                meta = msg.get("params", {}).get("_meta", {})
                client = meta.get("io.modelcontextprotocol/clientInfo", {})
                discovery = meta.get("io.modelcontextprotocol/clientCapabilities", {})
                modes = discovery.get("elicitation", {})
                native_discovery = (client.get("name") == "codex-mcp-client"
                                    and meta.get("io.modelcontextprotocol/protocolVersion") == "2026-07-28"
                                    and isinstance(modes, dict) and "form" in modes)
            if msg.get("method") == "initialize":
                capabilities = msg.get("params", {}).get("capabilities", {})
                app = review_app.AppReviewSession() if review_app.supports_ui(capabilities) and os.environ.get("AGILE_WORKER_MODE") != "1" else None
                requested = msg.get("params", {}).get("protocolVersion")
                protocol_version = requested if requested in {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"} else "2025-11-25"
        except (ValueError, AttributeError):
            continue
        active_request = msg.get("id")
        res = process_message(line, engine, refine, app)
        active_request = None
        if res:
            writer.write(res + "\n")
            writer.flush()
    if app:
        app.close()


if __name__ == "__main__":
    main()
