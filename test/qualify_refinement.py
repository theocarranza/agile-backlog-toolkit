#!/usr/bin/env python3
"""Headless installed-host diagnostic for refine-backlog (requires a signed-in Codex CLI).

This is not Desktop or native form-renderer qualification. A client without
interactive MCP elicitation cannot approve a live proposal and must report blocked.

Each fixture begins at a different artifact state. The only model prompt invokes
the entry skill and authorizes local fixture scope; the runner never instructs
the agent which next native skill to call. Actual event logs, file validation,
and identity comparisons are retained. No result is fabricated on host failure.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from test_refinement_driver import Fixture, EPIC, FEATURE, STORY, TASKS, IDEA  # noqa: E402

CASES = ("idea", "raw-story", "raw-feature", "refined-story", "refined-feature",
         "refined-epic", "partial-tasks", "complete", "coverage-gap")


def prepare(root: Path, case: str) -> str:
    root.mkdir(parents=True, exist_ok=False)
    fixture = Fixture(root)
    if case == "idea":
        fixture.write("idea.md", f"# Show both task counts\n\n{IDEA} Include full-list counts and updates when completion changes.\n")
        return "idea.md"
    if case in {"raw-feature", "refined-feature"}:
        fixture.feature(raw=case == "raw-feature")
        return FEATURE
    if case == "refined-epic":
        fixture.epic()
        return EPIC
    fixture.story(raw=case == "raw-story")
    if case in {"partial-tasks", "complete", "coverage-gap"}:
        fixture.plan()
        for ref in TASKS:
            fixture.task(ref, enriched=(case != "partial-tasks" or ref in TASKS[:2]),
                         coverage_gap=(case == "coverage-gap" and ref == TASKS[0]))
    return STORY


def work_snapshot(path: Path) -> dict[str, str]:
    return {file.relative_to(path).as_posix(): hashlib.sha256(file.read_bytes()).hexdigest()
            for file in (path / "AI_Codex").rglob("*") if file.is_file()}


def result_call(command: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(command, cwd=cwd, text=True, capture_output=True)


def driver_was_invoked(events: Path) -> bool:
    def is_execution(event: str) -> bool:
        try:
            item = json.loads(event).get("item", {})
        except (ValueError, AttributeError):
            return False
        return (item.get("type") == "mcp_tool_call" and item.get("tool") == "refine-backlog")
    return any(is_execution(line) for line in events.read_text(encoding="utf-8").splitlines())


def qualify(workspace: Path, case: str, *, codex: str, trust: bool, model: str | None,
            timeout: int) -> dict[str, object]:
    fixture = workspace / case
    source = prepare(fixture, case)
    evidence = workspace / (case + "-evidence")
    evidence.mkdir()
    initial = work_snapshot(fixture)
    installed = result_call(["bash", str(ROOT / "install.sh"), "--project-dir", str(fixture),
                             "--target", "codex", "--provider", "local", "--artifacts-path", "AI_Codex", "--yes"], ROOT)
    (evidence / "install.log").write_text(installed.stdout + installed.stderr, encoding="utf-8")
    if installed.returncode:
        return {"case": case, "status": "blocked", "reason": "installer failed", "exit": installed.returncode}
    runtime = str(Path.home() / ".local/bin/agile-backlog-toolkit")
    if not Path(runtime).is_file():
        return {"case": case, "status": "blocked", "reason": "installed CLI not found"}
    config = result_call([runtime, "config", "--show"], fixture)
    (evidence / "config.log").write_text(config.stdout + config.stderr, encoding="utf-8")
    if config.returncode:
        return {"case": case, "status": "blocked", "reason": "local configuration check failed"}
    prompt = (
        f"$agile-backlog-toolkit:refine-backlog {source}\n"
        "This is an authorized disposable qualification fixture, local artifacts only. "
        "The supplied scope and its in-place refinement are approved. Select all appropriate "
        "native delivery and operational Tasks. Do not invent additional product scope. "
        "No remote publication or product implementation. Use the installed entry skill."
    )
    command = [codex, "exec", "--ephemeral", "--sandbox", "workspace-write", "--skip-git-repo-check",
               "--cd", str(fixture), "--json"]
    if trust:
        command.append("--trust")
    if model:
        command.extend(("--model", model))
    command.append(prompt)
    with (evidence / "host-events.jsonl").open("w", encoding="utf-8") as events, \
            (evidence / "host.stderr.log").open("w", encoding="utf-8") as stderr:
        try:
            executed = subprocess.run(command, cwd=fixture, stdout=events, stderr=stderr,
                                      stdin=subprocess.DEVNULL, timeout=timeout)
        except subprocess.TimeoutExpired:
            return {"case": case, "status": "blocked", "reason": "host execution timed out"}
    if executed.returncode:
        return {"case": case, "status": "blocked", "reason": "host failed", "exit": executed.returncode}
    if not driver_was_invoked(evidence / "host-events.jsonl"):
        return {"case": case, "status": "failed", "reason": "no observed native driver invocation in host events"}
    inspected = result_call([runtime, "inspect-artifact", "--source", source, "--source-kind", "path"], fixture)
    (evidence / "inspection.json").write_text(inspected.stdout, encoding="utf-8")
    try:
        data = json.loads(inspected.stdout)
    except json.JSONDecodeError:
        return {"case": case, "status": "failed", "reason": "inspection did not return JSON"}
    if inspected.returncode or data.get("status") != "complete":
        event_text = (evidence / "host-events.jsonl").read_text(encoding="utf-8")
        if "Host did not declare native MCP elicitation" in event_text or "native MCP elicitation failed" in event_text:
            return {"case": case, "status": "blocked", "reason": "Headless client cannot approve interactive MCP form; use Desktop", "result": data}
        return {"case": case, "status": "failed", "reason": "refinement did not reach complete", "result": data}
    checks = {}
    for ref in data["work_items"]:
        check = result_call([runtime, "validate", "--file", ref], fixture)
        checks[ref] = check.returncode
        with (evidence / "validation.log").open("a", encoding="utf-8") as out:
            out.write(f"=== {ref} ===\n{check.stdout}{check.stderr}\n")
    final = work_snapshot(fixture)
    (evidence / "hashes.json").write_text(json.dumps({"before": initial, "after": final}, indent=2), encoding="utf-8")
    if any(checks.values()) or not set(initial).issubset(final):
        return {"case": case, "status": "failed", "reason": "invalid or replaced artifacts", "checks": checks}
    preserved = (
        initial.keys() if case == "complete" else
        (STORY,) if case == "refined-story" else
        (STORY, TASKS[0], TASKS[1]) if case == "partial-tasks" else
        (STORY, *TASKS[1:]) if case == "coverage-gap" else ()
    )
    if any(initial[ref] != final.get(ref) for ref in preserved):
        return {"case": case, "status": "failed", "reason": "already accepted artifact changed unnecessarily"}
    repeat = result_call([runtime, "inspect-artifact", "--source", source, "--source-kind", "path"], fixture)
    if repeat.returncode or json.loads(repeat.stdout).get("status") != "complete" or work_snapshot(fixture) != final:
        return {"case": case, "status": "failed", "reason": "re-entry was not stable"}
    return {"case": case, "status": "pass", "work_items": len(data["work_items"]), "plans": len(data["plans"]), "checks": checks}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", type=Path, required=True, help="new directory for disposable fixtures and logs")
    parser.add_argument("--case", choices=CASES, action="append", help="repeatable; default all entry points")
    parser.add_argument("--model", help="optional Codex model; default host configuration")
    parser.add_argument("--timeout", type=int, default=900, help="per-fixture model timeout, seconds")
    parser.add_argument("--trust-fixtures", action="store_true", help="explicitly trust only the new disposable fixture paths in Codex")
    args = parser.parse_args()
    codex = shutil.which("codex")
    if not codex:
        parser.error("Codex CLI is required")
    login = subprocess.run([codex, "login", "status"], capture_output=True, text=True)
    if login.returncode:
        parser.error("Codex must be signed in before live host qualification")
    workspace = args.work_dir.resolve()
    workspace.mkdir(parents=True, exist_ok=False)
    results = []
    for case in args.case or CASES:
        outcome = qualify(workspace, case, codex=codex, trust=args.trust_fixtures,
                          model=args.model, timeout=args.timeout)
        results.append(outcome)
        print(f"{case}: {outcome['status']}", flush=True)
        (workspace / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
        if outcome["status"] == "blocked":
            break  # avoid repeated host/account failures and needless quota consumption
    return 0 if len(results) == len(args.case or CASES) and all(r["status"] == "pass" for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
