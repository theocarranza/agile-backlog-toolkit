# Orchestrator — deterministic skill runtime

The `agile-backlog-toolkit` plugin includes a Python orchestrator that enforces **Actor-Critic**
discipline for quality-gate skills. The LLM drafts artifacts; Python judges them with
rule-based checks — no LLM self-judgment on pass/fail.

## Architecture

```
bin/agile-backlog-toolkit CLI ──┐
MCP (agile-backlog-toolkit-orchestrator) ──┤
                                    ▼
                          OrchestratorEngine
                                    │
                    ┌───────────────┼───────────────┐
                    ▼               ▼               ▼
            artifact_validator   OrchestratorStream   mailbox
            (rule-based critic)  (event + reducers)   (.agentic/workflow_prompts/)
```

| Layer | Responsibility |
| --- | --- |
| **Actor** | LLM agent following `SKILL.md` — drafts or revises artifacts |
| **Critic** | `artifact_validator.py` — implements `validation-checks.md` |
| **Stream** | `OrchestratorStream` — immutable state, pure reducers, queued dispatch |
| **Circuit breaker** | 3 retries or identical critiques → `BLOCKED_REQUIRES_REVIEW` |
| **Recovery** | Human types `IMPLEMENTATION APPROVED` to reset retries |
| **Mailbox** | Compiled prompts + error logs for harness-agnostic IPC |

## Bootstrap

Run the single full-stack installer described in the [README](../README.md).
Both interactive and unattended installation use the same implementation. The
installer registers the selected hosts, CLI, one orchestrator server, project
mailbox and configuration, and the selected provider integration; local mode
does not depend on Azure or Linear. Restart the host or open a new session.

## CLI commands

| Command | Purpose |
| --- | --- |
| `inspect-artifact --source <idea-or-path>` | Read artifacts and return the first unfinished refinement action or validated artifact references |
| `validate --file <path> [--persist]` | Run rule-based critic; print report; optional artifacts path persist |
| `evaluate --skill <name> --file <path>` | Quality gate; writes `<skill>.error.log` on failure |
| `compile --skill <name> --file <path> [--mode novo\|correcao]` | Write compiled prompt to mailbox |
| `resume --skill <name> --file <path>` | `correcao` if error.log exists, else `novo` |
| `mcp` | Stdio JSON-RPC server for MCP clients |

Environment:

- `CODEX_PROJECT_ROOT` / `CURSOR_PROJECT_DIR` / `CLAUDE_PROJECT_DIR` — project root, in that
  precedence (default: cwd). Claude Code sets the third one itself, so a plugin install needs none
  of them configured.
- `ORCHESTRATOR_INTERACTIVE=1` — prompt for `IMPLEMENTATION APPROVED` on circuit breaker

## Native refinement driver

`refine-backlog` is one MCP operation. The native driver selects the next
skill from actual Markdown artifacts through the existing read-only inspector,
invokes the exact installed native skill through a host worker, validates its
structured proposal, and asks the host for a material user decision when required.
The local writer applies the accepted bytes; the inspector verifies the result
before selecting the next action. Instruction-only responses are not completion.

The root source reference, ordinary parent relationships, selected child references
and plan Task references allow re-entry without creating duplicates or maintaining
another persistent workflow pointer. The shared native role and quality checks
reject incomplete proposals before selection. Unsupported hosts, unavailable
native interaction, conflicts and incomplete work return actionable failures.

The controlled adapter currently targets Codex with the local destination.
Individual skills retain their existing use on other hosts/providers.
See [native worker execution](native-worker-execution.md) for the contract and
qualification boundaries.

## MCP registration

The installer writes the host-specific registration for
`agile-backlog-toolkit-orchestrator`; installs and upgrades reconcile existing
Agile registrations to avoid a second server. Install only via the root entry
point. The inspector and rule-based validators are native deterministic tools;
other skill tools may return instructions for the host agent to execute.
There is no secondary user-facing registration or MCP setup step.

## Wired skills

### `validate-artifact`

MCP tool / CLI runs the full check catalog (STRUCTURAL, HIERARCHY, CONTENT, DoR).
Hierarchy checks accept optional `hierarchy_parent_is_feature` when Azure MCP is unavailable.

### `auto-fix-artifact`

Reflection loop: Actor submits `draft_content` → critic evaluates → critiques injected
into next prompt via mailbox `correcao` mode. On circuit breaker trip, flaws are appended
to `_mistakes/mistakes.json`.

## Tests

```bash
PYTHONPATH=. python3 -m unittest discover -s test -v
```

## Related

- [orchestrator-core feature note](../<artifacts>/Features/orchestrator-core.md)
- [validation-checks.md](../skills/validate-artifact/references/validation-checks.md)
